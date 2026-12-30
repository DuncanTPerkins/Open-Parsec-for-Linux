"""No desktop, uinput, live service, or account is accessed by these tests."""
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import portal_input as portal


class PortalInputTests(unittest.TestCase):
    def test_standard_requires_the_current_child_pid_and_runtime(self):
        peer = mock.Mock()
        peer.getsockopt.return_value = portal.CRED.pack(42, 1000, 1000)
        self.addCleanup(portal.standard_worker, None)
        expected = '/tmp/mock/app/io.github.DuncanTPerkins.OpenParsec/host'
        with mock.patch.dict(portal.os.environ, OPEN_PARSEC_STANDARD='1', XDG_RUNTIME_DIR='/tmp/mock',
                             OPEN_PARSEC_RUNTIME_DIR=expected), mock.patch.object(portal.os, 'geteuid', return_value=1000):
            portal.standard_worker(42)
            self.assertTrue(portal.service_peer(peer))
            self.assertEqual(portal._runtime(1000), Path(expected))
            portal.standard_worker(43)
            self.assertFalse(portal.service_peer(peer))
            portal.standard_worker(None)
            self.assertFalse(portal.service_peer(peer))
            portal.os.environ['OPEN_PARSEC_RUNTIME_DIR'] = '/tmp/not-the-standard-app'
            with self.assertRaises(PermissionError):
                portal._runtime(1000)

    def test_only_network_worker_pid_can_take_grant(self):
        peer = mock.Mock()
        peer.getsockopt.return_value = portal.CRED.pack(42, 1000, 1000)
        with mock.patch.object(portal.os, 'geteuid', return_value=1000), mock.patch.object(portal.socket, 'socket') as sock:
            control = sock.return_value.__enter__.return_value
            for pid, uid, allowed in ((42, 0, True), (43, 0, False), (42, 1000, False)):
                control.getsockopt.return_value = portal.CRED.pack(pid, uid, 0)
                self.assertEqual(portal.service_peer(peer), allowed)
            peer.getsockopt.return_value = portal.CRED.pack(42, 1001, 1001)
            self.assertFalse(portal.service_peer(peer))

    def test_listener_checks_directory_and_never_follows_symlinks(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(portal, 'Path', return_value=Path(directory)):
            with self.assertRaises(PermissionError):
                portal.listener('../other.sock')
            endpoint = Path(directory) / 'open-parsec-input.sock'
            endpoint.symlink_to('absent')
            with self.assertRaises(PermissionError):
                portal.listener(endpoint.name)
            self.assertTrue(endpoint.is_symlink())
            endpoint.unlink()
            Path(directory).chmod(0o755)
            with self.assertRaises(PermissionError):
                portal.listener(endpoint.name)

    def test_fragmented_coalesced_and_invalid_event_packets(self):
        event = (1, 30, 1)
        encoded = bytes([1]) + portal.EVENT.pack(*event)
        partial = bytearray(encoded[:4])
        self.assertEqual(list(portal._events(partial)), [])
        partial.extend(encoded[4:] + encoded)
        self.assertEqual([list(batch) for batch in portal._events(partial)], [[event], [event]])
        self.assertFalse(partial)
        for n in (0, 65, 255):
            with self.assertRaises(ValueError):
                list(portal._events(bytearray([n])))

    def test_absolute_motion_uses_the_selected_screen_only(self):
        api = mock.Mock()
        api.ei_device_get_region.side_effect = lambda _, i: (5, 8, None)[i]
        api.ei_region_get_mapping_id.side_effect = lambda region: {5: b'first', 8: b'second'}[region]
        api.ei_region_get_x.side_effect = lambda region: 800 if region == 8 else 0
        api.ei_region_get_y.return_value = 0
        api.ei_region_get_width.return_value = 800
        api.ei_region_get_height.return_value = 600
        stream = dict(position=(0, 0), size=(800, 600), mapping_id='second')
        self.assertEqual(portal._region(api, 99, stream), (800, 0, 800, 600))
        self.assertIsNone(portal._region(api, 99, dict(stream, mapping_id='wrong')))
        self.assertIsNone(portal._region(api, 99, {}))
        del stream['mapping_id']
        self.assertEqual(portal._region(api, 99, stream), (0, 0, 800, 600))

    def test_resize_rebinds_only_the_selected_absolute_device(self):
        api = mock.Mock()
        api.ei_setup_backend_fd.return_value = 0
        api.ei_device_ref.side_effect = lambda device: device
        api.ei_device_get_region.side_effect = lambda device, i: 4 if i == 0 else None
        api.ei_region_get_x.return_value = api.ei_region_get_y.return_value = 0
        api.ei_region_get_width.return_value = 1280
        api.ei_region_get_height.return_value = 720
        api.ei_device_has_capability.side_effect = lambda _, cap: cap in (portal.ABS, portal.BUTTON, portal.SCROLL)
        sender = portal.Sender(api, -1, dict(position=(0, 0), size=(1920, 1080),
                                           resizing=(float('inf'), (1280, 720))))
        sender.devices = {portal.KEY: 5, portal.REL: 6, portal.BUTTON: 7, portal.SCROLL: 7, portal.ABS: 7}
        sender.begin()
        api.ei_get_event.side_effect = [11, 12, None]
        api.ei_event_get_type.side_effect = [portal.REMOVED, portal.RESUMED]
        api.ei_event_get_device.side_effect = [7, 8]
        sender.dispatch(True)
        self.assertEqual(sender.rect, (0, 0, 1280, 720))
        self.assertEqual(sender.devices[portal.ABS], 8)
        self.assertEqual(sender.devices[portal.KEY], 5)
        sender.emit([(3,0,65535),(3,1,65535),(0,0,0)])
        api.ei_device_pointer_motion_absolute.assert_called_with(8,1279,719)
        sender.close()

    def test_two_regions_one_device_or_separate_devices(self):
        for separate in (False, True):
            with self.subTest(separate=separate):
                api = mock.Mock()
                api.ei_setup_backend_fd.return_value = 0
                api.ei_device_ref.side_effect = lambda dev: dev
                api.ei_region_get_mapping_id.side_effect = lambda n: (b'wide', b'tall')[n-1]
                api.ei_region_get_x.side_effect = lambda n: (0, 1720)[n-1]
                api.ei_region_get_y.side_effect = lambda n: (440, 0)[n-1]
                api.ei_region_get_width.side_effect = lambda n: (1720, 720)[n-1]
                api.ei_region_get_height.side_effect = lambda n: (720, 1280)[n-1]
                api.ei_device_get_region.side_effect = lambda dev, i: (
                    (dev, None)[i] if separate else (1, 2, None)[i])
                sender = portal.Sender(api, -1, (dict(mapping_id='tall'), dict(mapping_id='wide')))
                sender._bind_regions(1)
                if separate:
                    self.assertNotIn(portal.ABS, sender.devices)
                    sender._bind_regions(2)
                sender.begin()
                def mouse(value):
                    return [(3, 0, value), (3, 1, value), (0, 0, 0)]
                sender.emit(mouse(0))
                sender.emit(mouse(65535), secondary=True)
                sender.emit(mouse(65535))
                self.assertEqual(api.ei_device_pointer_motion_absolute.call_args_list,
                                 [mock.call(2 if separate else 1, 1720, 0),
                                  mock.call(1, 1719, 1159),
                                  mock.call(2 if separate else 1, 2439, 1279)])
                sender.close()
                self.assertEqual(api.ei_device_unref.call_count, 2)
                self.assertEqual(api.ei_device_stop_emulating.call_count, 2 if separate else 1)

    def test_secondary_tag_requires_dual_grant(self):
        data = bytes([129]) + portal.EVENT.pack(3, 0, 65535)
        with self.assertRaises(ValueError):
            list(portal._packets(bytearray(data), False))
        stream = bytearray(data[:-1])
        self.assertEqual(list(portal._packets(stream, True)), [])
        stream.extend(data[-1:] + bytes([1]) + data[1:])
        self.assertEqual([(secondary, list(events)) for secondary, events in portal._packets(stream, True)],
                         [(True, [(3, 0, 65535)]), (False, [(3, 0, 65535)])])

    def test_sender_tracks_pressed_state_releases_and_high_resolution_scroll(self):
        api = mock.Mock()
        api.ei_setup_backend_fd.return_value = 0
        sender = portal.Sender(api, -1, {})
        sender.devices = {cap: cap for cap in portal.CAPS}
        sender.rect = (100, 0, 800, 600)
        sender.begin()
        sender.emit([(3, 0, 65535), (3, 1, 65535), (0, 0, 0),
                     (2, 8, 1), (2, 11, 120), (0, 0, 0),
                     (1, 30, 1), (0, 0, 0), (1, 272, 1), (0, 0, 0)])
        api.ei_device_pointer_motion_absolute.assert_called_once_with(portal.ABS, 899, 599)
        api.ei_device_scroll_discrete.assert_called_once_with(portal.SCROLL, 0, -120)
        sender.close()
        self.assertEqual(api.ei_device_keyboard_key.call_args_list, [
            mock.call(portal.KEY, 30, True), mock.call(portal.KEY, 30, False)])
        self.assertEqual(api.ei_device_button_button.call_args_list, [
            mock.call(portal.BUTTON, 272, True), mock.call(portal.BUTTON, 272, False)])
        api.ei_unref.assert_called_once()

    def test_remembered_input_releases_device_state_between_clients(self):
        event, notify = socket.socketpair()
        self.addCleanup(event.close)
        self.addCleanup(notify.close)
        sender = mock.Mock(fd=event.fileno(), devices=portal.CAPS)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.sock'
            server = socket.socket(socket.AF_UNIX)
            self.addCleanup(server.close)
            server.bind(str(path))
            server.listen(1)
            with mock.patch.object(portal, 'Sender', return_value=sender), \
                 mock.patch.object(portal, 'listener', return_value=(server, path)), \
                 mock.patch.object(portal, 'service_peer', return_value=True):
                grant = portal.Grant(None, -1, {}, repeat=True)
                try:
                    for attempt in range(2):
                        with socket.socket(socket.AF_UNIX) as client:
                            client.settimeout(1)
                            client.connect(str(path))
                            self.assertEqual(client.recv(4), b'OEI1')
                            self.assertEqual(sender.end.call_count, attempt)
                    self.assertEqual(sender.begin.call_count, 2)
                finally:
                    grant.close()

    def test_revocation_closes_the_input_stream(self):
        event, notify = socket.socketpair()
        self.addCleanup(event.close)
        self.addCleanup(notify.close)
        sender = mock.Mock(fd=event.fileno(), devices=portal.CAPS)
        sender.dispatch.side_effect = RuntimeError('revoked')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.sock'
            server = socket.socket(socket.AF_UNIX)
            self.addCleanup(server.close)
            server.bind(str(path))
            server.listen(1)
            with mock.patch.object(portal, 'Sender', return_value=sender), \
                 mock.patch.object(portal, 'listener', return_value=(server, path)), \
                 mock.patch.object(portal, 'service_peer', return_value=True):
                grant = portal.Grant(None, -1, {})
                try:
                    with socket.socket(socket.AF_UNIX) as client:
                        client.settimeout(1)
                        client.connect(str(path))
                        self.assertEqual(client.recv(4), b'OEI1')
                        notify.sendall(b'x')
                        self.assertEqual(client.recv(1), b'')
                finally:
                    grant.close()
                self.assertIn('revoked', grant.status())
                sender.close.assert_called_once()
                self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
