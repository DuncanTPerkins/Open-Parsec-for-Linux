"""Exercise consent and frame transport without a live desktop or a client."""
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import portal
import portal_media
import portal_restore
import companion


class PortalTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(portal.portal_modes, 'outputs', return_value=[]))
        self.enterContext(patch.object(portal, '_last_restores', ()))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.permission = Path(folder.name) / 'permission.json'
        saved = patch.object(portal_restore, '_path', return_value=self.permission)
        saved.start()
        self.addCleanup(saved.stop)

    def multi(self, streams):
        self.enterContext(patch.object(portal, '_share', None))
        self.enterContext(patch.object(portal, '_gst'))
        self.enterContext(patch.object(portal, '_properties', return_value={}))
        self.enterContext(patch.object(portal, 'capabilities', return_value=[
            'portal-capture', 'portal-restore', 'portal-input']))
        bus = Mock(is_closed=lambda: False)
        bus.call_with_unix_fd_list_sync.return_value = (
            Mock(unpack=lambda: [0]), Mock(get=lambda _: os.open('/dev/null', os.O_RDONLY)))
        self.enterContext(patch.object(portal.Gio, 'bus_get_sync', return_value=bus))
        self.enterContext(patch.object(portal.portal_input, 'service_peer', return_value=True))
        self.input = self.enterContext(patch.object(portal.portal_input, 'start'))
        self.input.return_value.status.return_value = 'ready'
        def request(_, method, *args, **options):
            if method == 'CreateSession':
                return dict(session_handle='/share')
            if method == 'SelectSources':
                self.assertTrue(options['multiple'].unpack())
            if method == 'Start':
                return dict(streams=list(streams), restore_token='rotated', devices=3)
            return {}
        self.enterContext(patch.object(portal.Share, '_request', side_effect=request))
        def listener(name):
            path = self.permission.parent / name
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(str(path))
            server.listen(1)
            return server, path
        self.enterContext(patch.object(portal.portal_input, 'listener', listener))
        def video(_, fps, encoder):
            output = Mock(width=1920, height=1080, fps=fps)
            output.header.side_effect = lambda flags: portal_media.HEADER.pack(
                b'OPV2', flags, 1920, 1080, fps, 1)
            output.pull.return_value = bytes([fps])
            return output
        self.video = self.enterContext(patch.object(portal, 'Video', side_effect=video))
        self.addCleanup(portal.stop)

    def test_single_cursor_for_input_and_viewers(self):
        self.assertEqual(portal.cursor_mode(7, True), 1)
        self.assertEqual(portal.cursor_mode(7, False), 2)
        self.assertEqual(portal.cursor_mode(6, True), 4)
        self.assertEqual(portal.cursor_mode(2, True), 2)
        self.assertIsNone(portal.cursor_mode(0, False))

    def test_monitor_mode_follows_owner_and_restores_original_on_disconnect(self):
        self.multi([(7, dict(position=(0, 0)))])
        original = [1920, 1080, 144000]
        smaller = [1280, 720, 120000]
        screen = dict(name='DP-2', uuid='display-id', position=[0, 0], current=original,
                      modes=[original, smaller, [1280, 720, 60000]], scale=1.0, transform=0)
        portal.portal_modes.outputs.return_value = [screen]
        probe = self.enterContext(patch.object(portal.portal_modes, '_probe', return_value={'ok': True}))
        portal.start(True, fps=144, remember=True)
        share = portal._share
        attempts = []
        def capture(index, formats):
            self.assertEqual(index, 0)
            attempts.append(index)
            if len(attempts) == 1:
                raise ValueError('PipeWire is still renegotiating the previous mode.')
            w, h, hz = share.monitors[0].current
            video = Mock(width=w, height=h, fps=hz // 1000)
            video.header.side_effect = lambda bits: portal_media.HEADER.pack(b'OPV2', bits, w, h, hz, 1000)
            video.pull.return_value = b'pixels'
            return video, os.open(os.devnull, os.O_RDONLY)
        share._capture = capture
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(2)
            peer.connect(str(share.path))
            peer.sendall(b'S')
            self.assertTrue(portal_media.HEADER.unpack(peer.recv(24, socket.MSG_WAITALL))[1] & 16)
            peer.sendall(b'M' + struct.pack('<HH', 720, 1280))
            self.assertEqual(portal_media.HEADER.unpack(peer.recv(24, socket.MSG_WAITALL))[2:4], (1280, 720))
            self.assertEqual(share.monitors[0].current, smaller)
            peer.sendall(b'M' + struct.pack('<HH', 600, 800))
            self.assertEqual(portal_media.HEADER.unpack(peer.recv(24, socket.MSG_WAITALL))[2:4], (1280, 720))
            self.assertIn('cannot switch', share.mode_error)
            details = portal.status()['screens'][0]
            self.assertTrue(details['mode_available'])
            self.assertEqual(details['mode_requested'], dict(width=800, height=600))
            self.assertEqual(details['mode_applied'], dict(width=1280, height=720, refresh=120))
            self.assertEqual(details['current'], details['mode_applied'])
            self.assertIn('cannot switch', details['mode_error'])
            peer.sendall(b'K')
            self.assertEqual(peer.recv(7, socket.MSG_WAITALL), b'Fpixels')
        for _ in range(100):
            if share.video.width == 1920:
                break
            threading.Event().wait(.01)
        self.assertEqual((share.video.width, share.video.height), (1920, 1080))
        self.assertEqual(share.monitors[0].current, original)
        self.assertTrue(portal.status()['mode_restores'][0]['ok'])
        self.assertEqual(attempts, [0, 0, 0])
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(probe.call_args.args[1:3], ('DP-2', 'display-id'))
        self.assertEqual(probe.call_args.args[3:], (str(smaller), str(original)))

    def test_failed_restore_survives_cancellation_revoke_and_monitor_removal(self):
        original, remote = [3440, 1440, 240000], [1920, 1080, 120000]
        screen = dict(name='DP-2', uuid='display-id', position=[0, 0], current=original,
                      modes=[original, remote], scale=1.0, transform=0)
        for unplugged in (False, True):
            with self.subTest(unplugged=unplugged), patch.object(portal, '_share', portal.Share(True)):
                active = portal._share
                active.input = Mock()
                monitor = portal.portal_modes.Monitor(screen)
                monitor.current = remote
                active.monitors[0] = monitor
                active.repeat = True
                if unplugged:
                    active.revoke()
                else:
                    active.cancel()
                manual = [1280, 720, 60000]
                portal.portal_modes.outputs.return_value = [] if unplugged else [dict(screen, current=manual)]
                with patch.object(portal.portal_modes, '_probe', return_value=None) as probe:
                    active._restore_modes()
                probe.assert_called_once_with('kde-mode', 'DP-2', 'display-id', str(remote), str(original))
                self.assertFalse(active.repeat)
                self.assertEqual(monitor.current, remote)
                for current in (active, None):
                    with patch.object(portal, '_share', current):
                        status = portal.status()
                    self.assertFalse(status['active'])
                    self.assertIn('DP-2', status['mode_error'])
                    result = status['mode_restores'][0]
                    self.assertFalse(result['ok'])
                    self.assertEqual(result['original'], dict(width=3440, height=1440, refresh=240))
                    self.assertEqual(result['current'], None if unplugged else dict(width=1280, height=720, refresh=60))

    def test_mode_capability_requires_input_and_an_unambiguous_screen(self):
        self.assertIn('View-only', portal.portal_modes.unavailable(False, None))
        with patch.dict(os.environ, XDG_CURRENT_DESKTOP='GNOME'):
            self.assertIn('KDE', portal.portal_modes.unavailable(True, None))
        with patch.dict(os.environ, XDG_CURRENT_DESKTOP='KDE'):
            self.assertIn('unique monitor', portal.portal_modes.unavailable(True, None))
        monitor = portal.portal_modes.Monitor(dict(
            name='DP-1', uuid='screen', scale=1, transform=1, current=[1920, 1080, 59940],
            modes=[[1920, 1080, 59940], [1280, 720, 120000], [1280, 720, 59940]]))
        self.assertFalse(portal.portal_modes.unavailable(True, monitor))
        self.assertFalse(portal.portal_modes.fits((5120, 1440), 'software'))
        self.assertTrue(portal.portal_modes.fits((5120, 1440), 'nvenc'))
        self.assertEqual(portal.portal_modes.describe(monitor, monitor.select((720, 1280))),
                         dict(width=720, height=1280, refresh=59.94))

    def test_slow_secondary_never_holds_the_primary_or_blocks_revocation(self):
        self.multi([(1, dict(mapping_id='A')), (2, dict(mapping_id='B'))])
        a, b = [x['id'] for x in portal.start(fps=120, fps2=30)['choices']]
        portal.choose(a, b)
        share = portal._share
        waiting, release = threading.Event(), threading.Event()

        def slow(force):
            waiting.set()
            release.wait(2)
            return bytes(3440 * 1440 * 3 // 2)

        share.other.pull.side_effect = slow
        with socket.socket(socket.AF_UNIX) as first, socket.socket(socket.AF_UNIX) as second:
            for peer, command in ((first, b'S'), (second, b'2')):
                peer.settimeout(1)
                peer.connect(str(share.path))
                peer.sendall(command)
                self.assertEqual(len(peer.recv(24, socket.MSG_WAITALL)), 24)
            second.sendall(b'K')
            self.assertTrue(waiting.wait(1))
            try:
                first.sendall(b'K')
                self.assertEqual(first.recv(2), b'Fx')
            finally:
                release.set()
            # Leave the secondary response unread so sendall fills its
            # socket. The next primary frame must still pass.
            self.assertEqual(second.recv(1), b'F')
            first.sendall(b'F')
            self.assertEqual(first.recv(2), b'Fx')
            status = portal.status()['screens']
            self.assertIn('source_ms', status[0]['frame_timings'])
            self.assertIn('transfer_ms', status[0]['frame_timings'])
            self.assertFalse(status[1]['frame_timings'])
            share.revoke()
            self.assertTrue(share.finished.wait(1))
            self.assertEqual(first.recv(1), b'')

    def test_matching_never_picks_a_monitor_by_size_alone(self):
        screen = dict(name='HDMI-1', uuid='abc', current=[1920, 1080, 60000],
                      position=[0, 0], transform=0, scale=1, modes=[])
        other = dict(screen, uuid='xyz', name='DP-1', position=[1920, 0])
        portal.portal_modes.outputs.return_value = [screen, other]
        videos = [Mock(width=1920,height=1080)]
        self.assertEqual(portal.portal_modes.bind([(3, {})], videos), {})
        matched = portal.portal_modes.bind([(3, dict(position=[1920, 0]))], videos)
        self.assertEqual(matched[0].uuid, 'xyz')
        other['position'] = [0, 0]
        self.assertEqual(portal.portal_modes.bind([(3, dict(position=[0, 0]))], videos), {})

    def test_multi_waits_for_choice_and_routes_only_selected_video(self):
        streams = [(1, dict(mapping_id='A')), (2, dict(mapping_id='B')), (3, dict(mapping_id='C'))]
        self.multi(streams)
        pending = portal.start(True, True, fps=120, fps2=30)
        self.assertFalse(pending['active'])
        self.video.assert_not_called()
        self.input.assert_not_called()
        a, b, c = [x['id'] for x in pending['choices']]
        for pair in ((a, a), ('stale', b), (a, 'stale')):
            with self.assertRaises(ValueError):
                portal.choose(*pair)
        status = portal.choose(c, a)
        self.assertTrue(status['active'])
        self.assertEqual([v['fps'] for v in status['screens']], [120, 30])
        self.assertEqual([target['node_id'] for target in self.input.call_args.args[2]], [3, 1])
        share = portal._share
        self.assertNotEqual(share.fd, share.other_fd)
        self.assertEqual(share.video.configure.call_args.args[1], 3)
        self.assertEqual(share.other.configure.call_args.args[1], 1)
        with self.assertRaises(ValueError):
            portal.choose(b)
        with socket.socket(socket.AF_UNIX) as first, socket.socket(socket.AF_UNIX) as second:
            for peer, command, flags, fps in ((first, b'S', 11, 120), (second, b'2', 0, 30)):
                peer.settimeout(2)
                peer.connect(str(share.path))
                peer.sendall(command)
                self.assertEqual(portal_media.HEADER.unpack(peer.recv(24, socket.MSG_WAITALL)),
                                 (b'OPV2', flags, 1920, 1080, fps, 1))
            for peer, fps in ((second, 30), (first, 120), (second, 30)):
                peer.sendall(b'K')
                self.assertEqual(peer.recv(2, socket.MSG_WAITALL), bytes([70, fps]))
            share.revoke()
            self.assertFalse(portal.status()['active'])
            self.assertEqual(second.recv(1), b'')
        self.assertTrue(share.finished.wait(2))
        share.video.close.assert_called_once()
        share.other.close.assert_called_once()

    def test_dma_channel_only_sends_handles_and_falls_back_on_the_selected_monitor(self):
        self.multi([(4, dict(id='left')), (7, dict(id='right'))])
        pending = portal.start(fps=90, fps2=30)
        portal.choose(pending['choices'][1]['id'])
        share = portal._share
        self.addCleanup(portal.stop)
        original = share.video
        with tempfile.TemporaryFile() as file:
            layout = portal_media.DMA_LAYOUT.pack(b'XR24', 0, 0, 7680)
            original.last = portal_media.DmaFrame(object(), file.fileno(), layout)
            self.assertEqual(portal.status()['screens'][0]['source_memory'], 'dma-buf')
            original.pull.side_effect = [original.last, None, portal_media.UnsupportedBuffer()]
            with socket.socket(socket.AF_UNIX) as peer:
                peer.settimeout(2)
                peer.connect(str(share.path))
                peer.sendall(b'S')
                header, rights, _, _ = peer.recvmsg(24, socket.CMSG_SPACE(4))
                self.assertEqual(portal_media.HEADER.unpack(header)[2:4], (1920, 1080))
                self.assertEqual(rights[0][:2], (socket.SOL_SOCKET, socket.SCM_RIGHTS))
                with socket.socket(fileno=struct.unpack('i', rights[0][2])[0]) as channel:
                    channel.settimeout(2)
                    peer.sendall(b'D')
                    body, rights, _, _ = channel.recvmsg(64, socket.CMSG_SPACE(4))
                    self.assertEqual(body, b'D' + layout)
                    with os.fdopen(struct.unpack('i', rights[0][2])[0], 'rb') as received:
                        self.assertTrue(os.path.sameopenfile(file.fileno(), received.fileno()))
                    peer.sendall(b'd')
                    self.assertEqual(channel.recv(64), b'=')
                    peer.sendall(b'd')
                    self.assertEqual(channel.recv(64), b'C')
                    peer.sendall(b'K')
                    self.assertEqual(peer.recv(2, socket.MSG_WAITALL), bytes([70, 90]))
                    self.assertEqual(share.video.configure.call_args.args[1], 7)
                    self.assertEqual(share.video.configure.call_args.kwargs['formats'], ())
                    original.close.assert_called_once()
                    self.assertEqual(portal.status()['screens'][0]['source_memory'], 'system-memory')
        self.assertTrue(share.finished.wait(2))

    def test_unsupported_layout_retries_only_the_same_portal_node(self):
        share = portal.Share(False)
        video = Mock()
        fallback = Mock()
        video.start.side_effect = portal_media.UnsupportedBuffer()
        share.streams = [(81, {'pipewire-serial': 456})]
        share.gst = Mock()
        with patch.object(share, '_remote', side_effect=lambda: os.open('/dev/null', os.O_RDONLY)), \
                patch.object(portal, 'Video', side_effect=[video, fallback]):
            replacement, fd = share._capture(0, ('XR24',))
            os.close(fd)
            self.assertIs(replacement, fallback)
            video.close.assert_called_once()
            for instance in (video, fallback):
                self.assertEqual(instance.configure.call_args.args[1:], share.streams[0])
            self.assertEqual(fallback.configure.call_args.kwargs['formats'], ())

    def test_restore_follows_ids_and_refuses_a_missing_screen(self):
        streams = [(9, dict(id='left')), (18, dict(id='right'))]
        self.multi(streams)
        a, b = [x['id'] for x in portal.start(remember=True)['choices']]
        portal.choose(b, a)
        portal.stop()
        streams[:] = [(12, dict(id='right')), (20, dict(id='left'))]
        self.assertTrue(portal.resume()['active'])
        self.assertEqual(portal._share.selected, [12, 20])
        portal.stop()
        streams.pop(0)
        restored = portal.resume()
        self.assertFalse(restored['active'])
        self.assertEqual(len(restored['choices']), 1)
        with self.assertRaises(ValueError):
            portal.choose(a)
        portal.stop()
        self.assertNotIn('choices', portal.status())

    def test_unknown_ids_need_confirmation_after_resume(self):
        streams = [(4, {}), (5, {})]
        self.multi(streams)
        status = portal.start(remember=True)
        portal.choose(status['choices'][1]['id'])
        self.assertEqual(portal._share.selected, [5])
        portal.stop()
        self.assertIn('choices', portal.resume())
        portal._share.revoke()
        self.assertTrue(portal._share.finished.wait(1))
        self.assertFalse(portal.status()['active'])
        self.assertNotIn('choices', portal.status())

    def test_invalid_multi_grant_never_opens_media(self):
        streams = [(4, {}), (4, {})]
        self.multi(streams)
        with self.assertRaises(ValueError):
            portal.start()
        streams[1] = (5, dict(source_type=2))
        with self.assertRaises(ValueError):
            portal.start()
        self.video.assert_not_called()

    def test_legacy_startup_and_disabled_config_never_launch_a_picker(self):
        with patch.object(portal, 'start') as start, patch.object(companion.control, 'load', return_value={}), \
             patch.object(companion, 'on_demand', return_value=True):
            companion.request('setup', 1)
            with self.assertRaises(ValueError):
                companion.request('portal-start', False, False)
            start.assert_not_called()
        with self.assertRaises(ValueError):
            portal.start('true')
        with self.assertRaises(ValueError):
            portal.start(True, 1)

    def test_dependency_probe_does_not_authorize_or_overpromise(self):
        props = {'AvailableSourceTypes': 1, 'AvailableDeviceTypes': 3, 'version': 2}
        with patch.object(portal.Gio, 'bus_get_sync'), patch.object(portal, '_properties', return_value=props), \
             patch.object(portal.portal_input, 'available', return_value=False), \
             patch.object(portal, '_gst') as plugins, patch.object(portal.Share, '_authorize') as authorize:
            self.assertEqual(portal.capabilities(), ['portal-capture'])
            with self.assertRaises(ValueError):
                portal.start(True)
            plugins.side_effect = ImportError()
            self.assertEqual(portal.capabilities(), [])
            authorize.assert_not_called()

    def test_picker_subscribes_before_method_call_and_cleans_up(self):
        share = portal.Share(False)
        share.bus = bus = Mock()
        bus.get_unique_name.return_value = ':1.123'

        def reply(*_):
            args = bus.signal_subscribe.call_args.args
            path = args[3]
            args[6](None, None, path, None, 'Response', portal.GLib.Variant('(ua{sv})', (0, {})))
            self.assertTrue(path.startswith(portal.PATH + '/request/1_123/'))
            return portal.GLib.Variant('(o)', (path,))

        bus.call_sync.side_effect = reply
        self.assertEqual(share._request(portal.CAST, 'CreateSession', '(a{sv})', ()), {})
        bus.signal_unsubscribe.assert_called_once()

    def test_denial_timeout_and_grant_errors_fail_closed(self):
        share = portal.Share(False)
        share.bus = bus = Mock()
        bus.get_unique_name.return_value = ':1.123'
        share.deadline = portal.time.monotonic() + .025
        bus.call_sync.side_effect = lambda *_: portal.GLib.Variant('(o)', (bus.signal_subscribe.call_args.args[3],))
        with patch.object(portal, '_close') as close, self.assertRaises(ValueError):
            share._request(portal.CAST, 'CreateSession', '(a{sv})', ())
        close.assert_called_once()
        share = portal.Share(True)
        share.bus = Mock()
        with patch.object(portal, '_properties', return_value={}), \
             patch.object(portal.portal_input, 'start') as activate, \
             patch.object(share, '_request', side_effect=[{'session_handle':'/s'}, {}, {},
                    {'streams': [(1, {})], 'devices':1}]) as request:
            with self.assertRaises(ValueError):
                share._authorize()
            self.assertEqual([c.args[:2] for c in request.call_args_list], [
                (portal.REMOTE, 'CreateSession'), (portal.REMOTE, 'SelectDevices'),
                (portal.CAST, 'SelectSources'), (portal.REMOTE, 'Start')])
            activate.assert_not_called()
        share.input = Mock()
        share.bus.is_closed.return_value = False
        share.input.status.return_value = 'error: revoked'
        self.assertFalse(share._valid())
        share.cancel()
        share.input.cancel.assert_called_once()

    def test_grant_closes_on_disconnect_and_is_not_given_to_another_client(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(portal.portal_input, 'service_peer', return_value=True):
            share = portal.Share(False, True)
            share.bus = Mock()
            share.bus.is_closed.return_value = False
            share.path = Path(tmp) / 'test.sock'
            share.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            share.listener.bind(str(share.path))
            share.listener.listen(1)
            share.video = Mock(width=1366, height=768, fps=60)
            share.video.header.side_effect = lambda flags: portal_media.HEADER.pack(b'OPV2', flags, 1366, 768, 60, 1)
            share.video.pull.side_effect = lambda force: b'NV12' if force else None
            share.ready.set()
            with patch.object(portal, '_share', share):
                worker = threading.Thread(target=share.run, daemon=True)
                worker.start()
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                    peer.settimeout(1)
                    peer.connect(str(share.path))
                    peer.sendall(b'S')
                    header = peer.recv(24, socket.MSG_WAITALL)
                    self.assertEqual(portal_media.HEADER.unpack(header), (b'OPV2', 2, 1366, 768, 60, 1))
                    self.assertEqual(portal.status(), dict(active=True, input=False, audio=True,
                                     clipboard=False, remembered=False, width=1366, height=768, fps=60.0))
                    share.video.pull.assert_not_called()
                    peer.sendall(b'FK')
                    with peer.makefile('rb') as stream:
                        self.assertEqual(stream.read(6), b'=FNV12')
                worker.join(2)
                self.assertTrue(share.finished.is_set())
                self.assertFalse(portal.status()['active'])
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as other, self.assertRaises(OSError):
                    other.connect(str(share.path))

    def test_remembered_grant_outlives_idle_and_reconnects_until_desktop_revokes(self):
        import time
        portal_restore.save('restore', False, False, False)
        share = portal.Share(False, remember=True)
        share.repeat = True
        share.bus = Mock(is_closed=lambda: False)
        share.video = Mock(width=1920, height=1080, fps=60)
        share.video.header.side_effect = lambda flags: portal_media.HEADER.pack(b'OPV2', flags, 1920, 1080, 60, 1)
        share.path = self.permission.parent / 'stream.sock'
        share.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        share.listener.bind(str(share.path))
        share.listener.listen(1)
        share.ready.set()
        with patch.object(portal, '_share', share), patch.object(portal, 'IDLE_SECONDS', .05), \
             patch.object(portal.portal_input, 'service_peer', return_value=True) as peer_check:
            worker = threading.Thread(target=share.run, daemon=True)
            worker.start()
            try:
                for _ in range(2):
                    time.sleep(.1)
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                        peer.settimeout(1)
                        peer.connect(str(share.path))
                        peer.sendall(b'S')
                        with peer.makefile('rb') as stream:
                            self.assertEqual(stream.read(24)[:4], b'OPV2')
                    self.assertTrue(portal.status()['active'])
                self.assertEqual(peer_check.call_count, 2)
                share.revoke()
                worker.join(1)
                self.assertFalse(portal.status()['remembered'])
                self.assertFalse(portal.resume()['active'])
                self.assertFalse(share.path.exists())
            finally:
                share.cancel()
                worker.join(1)

    def test_gstreamer_produces_packed_nv12_from_synthetic_frames(self):
        try:
            gst = portal._gst()
        except (ImportError, ValueError) as error:
            self.skipTest(str(error))
        if not gst.ElementFactory.find('videotestsrc'):
            self.skipTest('videotestsrc not installed')
        for w, h, limit, encoder, target in (
                (1366, 768, 0, 'auto', (1366, 768, 60000, 1001)),
                (1080, 1920, 0, 'auto', (1080, 1920, 60000, 1001)),
                (1281, 721, 0, 'auto', (1280, 720, 60000, 1001)),
                (1920, 1080, 24, 'auto', (1920, 1080, 24, 1)),
                (5120, 1440, 0, 'software', (3840, 1080, 60000, 1001))):
            with self.subTest(target=target):
                source = (f'videotestsrc is-live=true name=source pattern=black ! '
                          f'video/x-raw,format=RGB,width={w},height={h},framerate=60000/1001')
                video = portal_media.Video(gst, limit, encoder, source)
                try:
                    video.start(lambda: True)
                    self.assertEqual(portal_media.HEADER.unpack(video.header(7)), (b'OPV2', 7, *target))
                    self.assertEqual(len(video.last), target[0] * target[1] * 3 // 2)
                    self.assertEqual(video.last[:8], bytes([16] * 8))
                    self.assertEqual(video.last[-8:], bytes([128] * 8))
                finally:
                    video.close()

    def test_idle_monitor_end_is_detected_even_with_a_buffered_sample(self):
        import time
        try:
            gst = portal._gst()
        except (ImportError, ValueError) as error:
            self.skipTest(str(error))
        if not gst.ElementFactory.find('videotestsrc'):
            self.skipTest('videotestsrc not installed')
        source = ('videotestsrc name=source is-live=true num-buffers=2 ! '
                  'video/x-raw,width=640,height=480,framerate=5/1')
        video = portal_media.Video(gst, source=source)
        try:
            video.start(lambda: True)
            with self.assertRaisesRegex(ValueError, 'ended'):
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    video.check()
                    time.sleep(.02)
        finally:
            video.close()

    def test_geometry_and_caps_are_checked_before_sharing(self):
        self.assertEqual(portal_media.geometry(7680, 4320), (7680, 4320))
        self.assertEqual(portal_media.geometry(4320, 7680, True), (2160, 3840))
        self.assertEqual(portal_media.geometry(8192, 8192), (5760, 5760))
        for size in [(63, 200), (65536, 100), (5120, 64)]:
            with self.assertRaises(ValueError):
                portal_media.geometry(*size, software=True)
        caps = Mock()
        caps.get_fraction.return_value = (False, 0, 0)
        self.assertEqual(portal_media.rate(caps), 0)
        caps.get_fraction.side_effect = [(True, 0, 1), (True, 144, 1)]
        self.assertEqual(portal_media.rate(caps), 144)
        with self.assertRaises(ValueError):
            portal_media.packed(Mock(get_size=lambda: 6144, extract_dup=lambda offset, size: bytes(size)), Mock(stride=[1, 1], offset=[0, 1]), 64, 64)

    def test_remote_grant_persistence_and_clipboard_belong_to_remote_desktop(self):
        share = portal.Share(True, remember=True, clipboard=True)
        portal_restore.save('old', True, False, True)
        share.restore = 'old'
        share.bus = Mock()
        responses = [{'session_handle': '/s'}, {}, {}, dict(streams=[(1, {})], devices=3,
                     restore_token='new', clipboard_enabled=True)]
        with patch.object(portal, '_properties', return_value={}), \
             patch.object(portal.portal_input, 'start'), patch.object(share, '_request', side_effect=responses) as request:
            share._authorize()
        calls = request.call_args_list
        self.assertEqual(calls[1].args[1], 'SelectDevices')
        self.assertEqual(calls[1].kwargs['restore_token'].unpack(), 'old')
        self.assertEqual(calls[1].kwargs['persist_mode'].unpack(), 2)
        self.assertNotIn('restore_token', calls[2].kwargs)
        self.assertNotIn('persist_mode', calls[2].kwargs)
        self.assertEqual(share.bus.call_sync.call_args.args[3], 'RequestClipboard')
        self.assertIsNone(share.restore)
        self.assertEqual(share.rotated, 'new')
        responses[-1]['clipboard_enabled'] = False
        with patch.object(portal, '_properties', return_value={}), \
             patch.object(share, '_request', side_effect=responses), self.assertRaises(ValueError):
            share._authorize()

    def test_remember_request_without_a_usable_token_stays_single_use(self):
        for token in (None, 42, '', 'x\0y'):
            share = portal.Share(False, remember=True)
            share.bus = Mock()
            responses = [{'session_handle': '/s'}, {}, dict(streams=[(1, {})], restore_token=token)]
            with patch.object(portal, '_properties', return_value={}), \
                 patch.object(share, '_request', side_effect=responses):
                share._authorize()
                self.assertFalse(share.repeat)

    def test_consent_rotates_once_and_forget_closes_the_session(self):
        import os
        portal_restore.save('old', False, True, False)
        self.assertEqual(self.permission.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('old', str(portal.status()))
        bus = Mock()
        bus.is_closed.return_value = False
        bus.call_with_unix_fd_list_sync.return_value = (Mock(unpack=lambda: [0]), Mock(get=lambda _: os.open('/dev/null', os.O_RDONLY)))
        video = Mock(width=1920, height=1080, fps=60)
        listener = Mock()
        responses = [{'session_handle': '/s'}, {}, dict(streams=[(1, {})], restore_token='new')]
        def inspect_order(_):
            listener.assert_not_called()
            self.assertEqual(portal_restore.read()['token'], 'new')
        video.start.side_effect = inspect_order
        listener.return_value = (Mock(), None)
        with patch.object(portal, '_share', None), patch.object(portal, '_gst'), \
             patch.object(portal.Gio, 'bus_get_sync', return_value=bus), \
             patch.object(portal, '_properties', return_value={}), \
             patch.object(portal, 'capabilities', return_value=['portal-capture', 'portal-restore']), \
             patch.object(portal.Share, '_request', side_effect=responses) as request, \
             patch.object(portal, 'Video', return_value=video), \
             patch.object(portal.portal_input, 'listener', listener), \
             patch.object(portal.Share, '_serve', lambda current: current.cancelled.wait(2)):
            status = portal.resume()
            self.assertTrue(status['remembered'] and status['audio'])
            self.assertEqual(request.call_args_list[1].kwargs['restore_token'].unpack(), 'old')
            self.assertIn('new', self.permission.read_text())
            self.assertFalse(portal.forget()['active'])
            self.assertFalse(self.permission.exists())
            video.close.assert_called_once()
            self.assertEqual(bus.call_sync.call_args.args[3], 'Close')

    def test_restore_preflight_preserves_token_until_the_desktop_request(self):
        portal_restore.save('original', False, False, False)
        self.multi([(41, {})])
        with patch.object(portal, 'capabilities', return_value=[]), self.assertRaises(ValueError):
            portal.resume()
        self.assertEqual(portal_restore.read()['token'], 'original')
        with patch.object(portal.Share, '_request', side_effect=ValueError('no session')), self.assertRaises(ValueError):
            portal.resume()
        self.assertEqual(portal_restore.read()['token'], 'original')
        self.assertTrue(portal.resume()['active'])
        self.assertEqual(portal_restore.read()['token'], 'rotated')

    def test_capture_failure_keeps_rotation_and_preserves_exact_scope(self):
        self.multi([(2, dict(id='main'))])
        portal_restore.save('original', True, True, False, ['id=main'])
        with patch.object(portal.Share, '_capture', side_effect=ValueError('mode change')), self.assertRaises(ValueError):
            portal.resume()
        self.assertEqual(portal_restore.read(), dict(token='rotated', input=True,
                        audio=True, clipboard=False, outputs=['id=main']))
        interrupted = threading.Event()
        self.assertTrue(portal.resume(on_interrupted=interrupted.set)['active'])
        old = portal._share
        old.video.check.side_effect = ValueError('capture renegotiated')
        self.assertTrue(interrupted.wait(2))
        self.assertTrue(old.finished.is_set())
        self.assertTrue(portal.status()['interrupted'])
        self.assertTrue(portal.status()['remembered'])
        self.assertTrue(portal.resume()['active'])
        old.revoke()
        self.assertTrue(portal.status()['remembered'])
        portal.stop()
        self.assertNotIn('interrupted', portal.status())
        self.assertTrue(portal.resume()['active'])
        portal._share.revoke()
        self.assertFalse(portal.status()['remembered'])

    def test_portal_restart_interrupts_only_the_current_saved_share(self):
        self.multi([(2, {})])
        portal_restore.save('old', False, False, False)
        interrupted = threading.Event()
        self.assertTrue(portal.resume(on_interrupted=interrupted.set)['active'])
        old = portal._share
        callback = old.bus.signal_subscribe.call_args_list[0].args[-1]

        def owner_change(previous, current):
            callback(old.bus, None, None, None, None,
                     portal.GLib.Variant('(sss)', (portal.DESKTOP, previous, current)))

        owner_change('', ':1.4')
        self.assertTrue(portal.status()['active'])
        owner_change(':1.4', '')
        self.assertTrue(interrupted.wait(2))
        self.assertTrue(portal.status()['interrupted'])
        self.assertTrue(portal.status()['remembered'])
        self.assertTrue(portal.resume()['active'])
        owner_change(':1.4', ':1.7')
        self.assertTrue(portal.status()['active'])
        portal._share.revoke()
        self.assertFalse(portal.status()['remembered'])
        self.assertNotIn('interrupted', portal.status())

    def test_denied_restore_is_not_prompted_again(self):
        self.multi([(2, {})])
        portal_restore.save('old', False, False, False)
        with patch.object(portal.Share, '_request', side_effect=[
                {'session_handle': '/s'}, {}, ValueError('denied')]), self.assertRaises(ValueError):
            portal.resume()
        self.assertFalse(portal_restore.remembered())
        self.assertFalse(portal.resume()['active'])

    def test_revoked_token_is_not_repeated_or_reused_for_a_different_scope(self):
        portal_restore.save('stale', True, False, True)
        with patch.object(portal, '_share', None), \
             patch.object(portal, 'capabilities', return_value=['portal-capture', 'portal-restore']), \
             patch.object(portal.Share, 'open', autospec=True, side_effect=ValueError()) as opening:
            with self.assertRaises(ValueError):
                portal.start(remember=True)
            self.assertIsNone(opening.call_args.args[0].restore)
            self.assertFalse(portal.resume()['active'])
            opening.assert_called_once()
        portal_restore.save('unused', False, False, False)
        self.permission.chmod(0o644)
        self.assertFalse(portal_restore.remembered())
        with self.assertRaises(ValueError):
            portal_restore.take()
        portal_restore.forget()
        self.assertFalse(self.permission.exists())



if __name__ == '__main__':
    unittest.main()
