"""Exercise consent and frame transport without a live desktop or a client."""
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'apps/control'))
import portal
import companion


class PortalTests(unittest.TestCase):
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
            share.ready.set()
            with patch.object(share, '_frame', return_value=b'NV12') as frame, patch.object(portal, '_share', share):
                worker = threading.Thread(target=share.run, daemon=True)
                worker.start()
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                    peer.settimeout(1)
                    peer.connect(str(share.path))
                    peer.sendall(b'R')
                    self.assertEqual(peer.recv(1), b'A')
                    self.assertEqual(portal.status(), {'active':True,'input':False,'audio':True})
                    frame.assert_not_called()
                    peer.sendall(b'F')
                    self.assertEqual(peer.recv(5, socket.MSG_WAITALL), b'FNV12')
                worker.join(2)
                self.assertTrue(share.finished.is_set())
                self.assertFalse(portal.status()['active'])
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as other, self.assertRaises(OSError):
                    other.connect(str(share.path))

    def test_gstreamer_produces_packed_nv12_from_synthetic_frames(self):
        try:
            gst = portal._gst()
        except (ImportError, ValueError) as error:
            self.skipTest(str(error))
        if not gst.ElementFactory.find('videotestsrc'):
            self.skipTest('videotestsrc not installed')
        share = portal.Share(False)
        share.gst = gst
        share.pipeline = gst.parse_launch('videotestsrc is-live=true pattern=black' + portal.CONVERT)
        share.sink = share.pipeline.get_by_name('frames')
        try:
            frame = share._frame()
            self.assertEqual(len(frame), 1280 * 720 * 3 // 2)
            self.assertEqual(frame[:8], bytes([16] * 8))
            self.assertEqual(frame[-8:], bytes([128] * 8))
        finally:
            share.close()


if __name__ == '__main__':
    unittest.main()
