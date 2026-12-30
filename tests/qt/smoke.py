"""Exercise real Qt Quick controls, with private settings and simulated host operations."""
import os
from pathlib import Path
import tempfile
from unittest.mock import Mock, patch

temp = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = temp.name
os.environ['XDG_CURRENT_DESKTOP'] = 'GNOME'
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['QT_QUICK_BACKEND'] = 'software'
os.environ['QML_DISABLE_DISK_CACHE'] = '1'

from PySide6.QtCore import QObject, Qt, QPoint, QPointF
from PySide6.QtGui import QAccessible, QIcon, QPalette
from PySide6.QtWidgets import QSystemTrayIcon
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
import desktop_app as d
import theme

d.QQuickStyle.setStyle('Fusion')
app = d.QApplication([])
app.setQuitOnLastWindowClosed(False)
panel = d.Panel(app)
panel.directory = Path(temp.name)
d.i18n.FILE = panel.directory / 'ui.json'
d.SANDBOX = True
d.Channel = Mock()
d.bridge.manage = Mock()
d.host = Mock()
with patch.object(d.Gio, 'bus_get_sync', return_value=Mock()), patch.object(d.Gio, 'bus_watch_name_on_connection'):
    portal = Mock(return_value={theme.APPEARANCE: {'color-scheme': 1}})
    theme.read_portal = portal
    look = d.Appearance(app)
engine = d.QQmlApplicationEngine()
warnings = []
engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
engine.rootContext().setContextProperty('panel', panel)
engine.rootContext().setContextProperty('look', look)
engine.load(str(d.HERE / 'qml/Main.qml'))
win, = engine.rootObjects()
assert isinstance(win, QQuickWindow)
win.resize(1060, 735)
win.show()
QTest.qWait(60)


def control(name):
    item = win.findChild(QObject, name)
    if item is None:
        pending = [win.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                break
            pending.extend(item.childItems())
        else:
            raise AssertionError(name)
    return item


def click(name):
    groups = {'screens': 'stream', 'profiles': 'stream', 'audio': 'stream', 'sessions': 'access',
              'host': 'settings', 'journal': 'settings', 'diagnostics': 'settings'}
    if name.startswith('nav-') and name[4:] in groups:
        click('nav-' + groups[name[4:]])
        name = 'tab-' + name[4:]
    item = control(name)
    assert item.isVisible() and item.isEnabled(), name
    pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pos.toPoint())
    QTest.qWait(40)


def wait_for_jobs():
    for _ in range(100):
        QTest.qWait(15)
        if not panel.active_jobs:
            return
    raise AssertionError(panel.active_jobs)


def test_theme():
    assert look.mode == 'system'
    for scheme, accent in [(2, '#ff8000'), (1, '#ff8000')]:
        portal.return_value = {theme.APPEARANCE: {'color-scheme': scheme, 'accent-color': (1., .5, 0.)}}
        args = d.GLib.Variant('(ssv)', (theme.APPEARANCE, 'color-scheme', d.GLib.Variant('u', scheme)))
        look.setting_changed(None, None, None, None, None, args)
        QTest.qWait(240)
        expected = theme.colours(portal.return_value)
        assert win.color().name() == expected['window']
        assert app.palette().color(QPalette.Highlight).name() == accent
        assert win.grabWindow().pixelColor(4, 4).name() == expected['window']
    look.choose('light')
    look.reload()
    assert win.color().name() == theme.colours({}, 'light')['window']
    look.choose('system')


mode = dict(id='1920x1080@120', width=1920, height=1080, refresh=120., current=True, preferred=True, vrr=False)
outputs = [dict(name=port, connector=port, drm=port, card='card1', enabled=True, primary=i == 0,
                configurable=True, hdr=True, current=mode, modes=[mode], x=i * 1920, y=0)
           for i, port in enumerate(['DP-2', 'DP-3'])]
info = dict(kind='native', boot=True, files=True, version=d.host_setup.VERSION, wayland=True,
            service='active', session='active', audio=True, input=True, outputs=2, blocked='')
responses = {'describe': dict(major=1, minor=2, version=d.host_setup.VERSION, features=['managed-setup', 'approval', 'logout', 'app-audio'], backends={}),
             'version': info['version'], 'setup': (d.control.DEFAULT.copy(), False, True),
             'displays': outputs, 'audio-list': (['Browser'], []), 'journal': 'Visible\nsuppressed',
             'try-modes': 'trial-id', 'hardware': [('NVENC', 'H.264', '')], 'gpu': '24,1,500',
             'stats': 'guest: attempt=x stream codec=h264 mbps=22.1 encode_ms=1.2 srtt=9.6'}


def host_reply(key, *args):
    # The periodic status poll can run between a click and its assertion.
    if key in ('portal-start', 'portal-stop'):
        responses['portal-status'] = responses[key]
    return responses.get(key)


def test_panel():
    assert win.title().startswith('Parallax')
    with patch.object(d.socket, 'gethostname', return_value='test-machine'):
        for name in ('Open Parsec', 'Parallax', 'Studio'):
            with patch.dict(panel.applied, name=name):
                assert panel.live['hostname'] == ('Studio' if name == 'Studio' else 'test-machine')
    panel.update(sandbox=True, mode='enhanced')
    d.host.side_effect = host_reply
    d.bridge.manage.return_value = info.copy()
    panel.initialize()
    wait_for_jobs()
    assert len(panel.screens) == 2 and panel.metrics['mbps'] == 22.1
    guest = dict(id=17, owner=True, name='Guest', connected=True, perms={'keyboard': True, 'mouse': True})
    state = dict(guests=[guest], width=1920, height=1080, fps=60, codec='hevc', clipboard_ready=True)
    panel.render(True, state)
    for key in ['screens', 'profiles', 'sessions', 'audio', 'journal', 'host', 'settings', 'home']:
        click('nav-' + key)
        wait_for_jobs()
        assert panel.page == key
    assert control('journalOutput').property('text') == 'Visible'
    panel.permission(17, 'mouse', False)
    panel.channel.request.assert_called_with({'permissions': dict(guest=17, keyboard=True, pointer=False, gamepad=False)})
    panel.kick(17)
    panel.channel.request.assert_called_with({'kick': 17})

    click('nav-screens')
    control('toneMapping').click()
    assert panel.settings['hdr_tonemap'] is False and panel.dirty
    panel.render(True, state)
    assert not control('toneMapping').property('checked')
    panel.discard()
    assert control('toneMapping').property('checked') and not panel.dirty
    panel.hardware()
    wait_for_jobs()
    assert 'NVENC' in panel.status['hardware']
    click('nav-audio')
    click('selectAudio')
    wait_for_jobs()
    assert panel.settings['audio_device'] == d.audio.MONITOR and panel.applications[0]['name'] == 'Browser'
    panel.discard()

    click('nav-screens')
    spin = control('bitrate')
    spin.setProperty('value', 44)
    spin.valueModified.emit()
    assert panel.settings['bitrate'] == 44 and type(panel.settings['bitrate']) is int
    panel.apply()
    wait_for_jobs()
    assert not panel.dirty and panel.activeSettings['bitrate'] == 44, panel.status['message']
    panel.tryMode('DP-2', mode['id'])
    wait_for_jobs()
    dialog = control('modeTrial')
    assert dialog.property('remaining') == 15 and dialog.property('visible')
    dialog.setProperty('remaining', 1)
    QTest.qWait(1150)
    wait_for_jobs()
    d.host.assert_any_call('finish-modes', 'trial-id', False)
    assert not panel.mode_trial
    assert panel.saveProfile('Sample', True)
    assert panel.custom_profiles()['Sample']['modes']['DP-3'] == mode['id']
    panel.deleteProfile('Sample')
    assert not panel.custom_profiles()

    now = int(d.time.time() * 1000)
    request = dict(name='Test client', id='unique-id', account='12345', owner=False, expires_ms=now + 20000)
    event = dict(timestamp_ms=now, stage='admission', event='request', message='Connection requested')
    stats = dict(version=1, timestamp_ms=now, clients=[dict(id=17, mbps=12.5, encode_ms=1.2, rtt=20)])
    rich = dict(state, guests=[dict(guest, account='12345')], signaling='online',
                telemetry=stats, pending=[request], diagnostics=[event])
    wait_for_jobs()
    d.host.reset_mock()
    panel.render(True, rich)
    panel.sample()
    wait_for_jobs()
    QTest.qWait(300)
    assert not any(entry.args[0] == 'stats' for entry in d.host.call_args_list)
    assert panel.metrics['mbps'] == 12.5 and panel.page == 'home'
    assert panel.events[0]['stage'] == 'admission'
    click('acceptOnce')
    panel.channel.request.assert_called_with({'approval': {'id': 'unique-id', 'allow': True}})
    panel.render(True, dict(rich, pending=[]))
    panel.channel.request.reset_mock()
    panel.decide('unique-id', True)
    panel.channel.request.assert_not_called()
    panel.clearHistory()
    panel.render(True, dict(rich, pending=[]))
    assert not panel.events
    panel.trustAccount('99999', True)
    assert not panel.dirty
    panel.trustAccount('12345', True)
    assert panel.config['trusted_users'] == ['12345'] and panel.dirty
    panel.trustAccount('12345', False)
    assert not panel.dirty
    click('nav-access')
    control('requireApproval').click()
    assert panel.config['require_approval'] and panel.dirty
    d.host.reset_mock()
    panel.applyProfile('Gaming')
    assert panel.dirty and not panel.activeSettings['require_approval']
    assert not any(c.args[0] == 'apply' for c in d.host.call_args_list)
    QTest.qWait(80)
    assert panel.access['count'] == 1
    click('applyChanges')
    assert control('confirmation').property('visible')
    click('cancelAction')
    QTest.qWait(150)
    assert panel.dirty
    panel.discard()
    panel.render(True, state)
    for route, names in [('settings', ('themeChoice', 'hostName', 'minimizeToTray')),
                         ('access', ('requireApproval',)), ('screens', ('bitrate', 'toneMapping'))]:
        click('nav-' + route)
        for name in names:
            item = control(name)
            assert item.isVisible(), name
            assert QAccessible.queryAccessibleInterface(item).text(QAccessible.Text.Name), name
    click('nav-home')
    wait_for_jobs()
    test_portal()
    test_tray(state)
    click('nav-host')
    wait_for_jobs()
    assert panel.status['health']['current']
    panel.render(False, {})
    wait_for_jobs()
    d.bridge.manage.return_value = dict(info, boot=True, service='inactive')
    with patch.object(panel, 'reopen') as restart:
        panel.chooseHosting('standard')
        wait_for_jobs()
        assert control('confirmation').property('visible')
        click('cancelAction')
        QTest.qWait(160)
        restart.assert_not_called()
        assert d.i18n.saved('hosting_mode') != 'standard'
    d.bridge.manage.return_value = info.copy()
    d.bridge.manage.reset_mock()
    control('removeHost').click()
    QTest.qWait(170)
    assert control('confirmation').property('visible') and control('cancelAction').hasActiveFocus()
    QTest.keyClick(win, Qt.Key_Escape)
    QTest.qWait(170)
    assert not control('confirmation').property('visible')
    d.bridge.manage.assert_not_called()
    panel.update(available=False, mode='', health={})
    panel.reopen = Mock() # simulate restarting into the selected mode
    QTest.qWait(80)
    assert control('chooseStandard').isVisible() and control('chooseEnhanced').isVisible()
    panel.render(False, {})
    control('chooseStandard').click()
    assert d.i18n.saved('hosting_mode') == 'standard'
    control('chooseEnhanced').click()
    assert d.i18n.saved('hosting_mode') == 'enhanced'
    panel.update(mode='enhanced', health=dict(kind='missing', current=False, boot=False),
                 installer=dict(available=True, format='pacman', package='fixture.pkg.tar.zst'))
    panel.openInstaller = Mock()
    win.resize(760, 580)
    QTest.qWait(50)
    assert control('setupButton').isVisible()
    control('setupButton').click()
    QTest.qWait(160)
    panel.openInstaller.assert_called_once_with(False)
    d.bridge.manage.assert_not_called()

    panel.update(available=True, step='configure', health=dict(info, kind='pacman'))
    d.bridge.manage.return_value = dict(signed_in=False, running=False)
    QTest.qWait(70)
    assert control('configureHost').isVisible()
    control('configureHost').click()
    wait_for_jobs()
    d.bridge.manage.assert_called_once_with('install', 'boot')
    assert panel.status['step'] == 'login'
    d.bridge.manage.return_value = info.copy()
    control('wizardNext').click()
    wait_for_jobs()
    d.host.assert_any_call('setup-login')
    assert panel.status['step'] == 'start'
    assert not control('permissionWarning').isVisible()
    control('wizardNext').click()
    wait_for_jobs()
    assert not control('accessDetails').property('visible')
    d.host.assert_any_call('service', 'start')
    assert panel.status['step'] == 'verify'
    panel.update(mode='standard', standard=True, paused=False, requested={}, features=['portal-video', 'portal-capture',
                 'portal-multi', 'portal-input', 'portal-restore', 'portal-clipboard'])
    responses['describe']['features'] = panel.status['features']
    panel.applied = dict(d.control.DEFAULT, portal_capture=True, fps=0)
    panel.config = dict(panel.applied)
    panel.configChanged.emit()
    panel.render(False, {})
    QTest.qWait(60)
    assert panel.page == 'host' and control('permissionWarning').isVisible()
    assert control('wizard-portalShare').property('text') == 'Start and share'
    assert control('wizard-requestInput').property('checked')
    assert control('wizard-rememberShare').property('checked')
    control('wizard-shareClipboard').click()
    click('permissionWarning')
    wait_for_jobs()
    QTest.qWait(150)
    assert control('accessDetails').property('visible')
    assert control('access-shareClipboard').property('checked')
    assert control('access-portalShare').property('text') == 'Start and share'
    click('access-requestInput')
    assert not control('access-shareClipboard').isEnabled()
    assert not control('access-shareClipboard').property('checked')
    assert not control('wizard-requestInput').property('checked')
    responses['portal-status'] = dict(active=False, input=False)
    def deny_access(key, *args):
        if key == 'portal-start':
            raise ValueError('Screen sharing was cancelled or denied by the desktop.')
        return responses.get(key)
    with patch.object(d, 'host', side_effect=deny_access) as denied:
        click('access-portalShare')
        wait_for_jobs()
        denied.assert_any_call('service', 'start')
        assert panel.share_on_connect is not None and not control('access-portalShare').isEnabled()
        assert 'portal-start' not in [c.args[0] for c in denied.call_args_list]
        panel.render(True, dict(capture_backend='portal', signaling='online'))
        panel.render(True, dict(capture_backend='portal', signaling='online'))
        wait_for_jobs()
        denied.assert_any_call('portal-start', False, False, True, False)
        assert [c.args[0] for c in denied.call_args_list if c.args[0].startswith('portal-')] == [
            'portal-start', 'portal-status']
    assert control('access-portalShare').property('text') == 'Request access'
    assert control('accessDetails').property('visible') and control('accessFeedback').isVisible()
    assert 'denied' in control('accessFeedback').property('text')
    assert panel.status['step'] == 'verify' and not panel.status['sharing']
    click('access-requestInput')
    assert control('access-shareClipboard').isEnabled()
    assert not control('access-shareClipboard').property('checked')
    click('access-shareClipboard')
    responses['portal-status'] = responses['portal-start'] = dict(active=False, input=False,
        choices=[dict(id='left', label='Portrait'), dict(id='wide', label='Ultrawide')])
    click('access-portalShare')
    wait_for_jobs()
    assert not control('accessFeedback').isVisible()
    d.host.assert_any_call('portal-start', True, False, True, True)
    assert panel.status['step'] == 'verify'
    assert 'Confirm which monitors' in ' '.join(panel.issues)
    main, other = control('access-mainMonitor'), control('access-secondMonitor')
    assert main.isVisible() and other.isVisible()
    main.setProperty('currentIndex', 1)
    main.activated.emit(1)
    QTest.qWait(25)
    assert other.property('count') == 2
    other.setProperty('currentIndex', 1)
    other.activated.emit(1)
    QTest.qWait(25)
    screens = [dict(label='Ultrawide', width=3440, height=1440, fps=144, source_memory='dma-buf',
                    current=dict(width=3440, height=1440, refresh=143.98), mode_available=True,
                    mode_requested=dict(width=1920, height=1080), mode_error='Rejected size'),
               dict(label='Portrait', width=1080, height=1920, fps=60, source_memory='system-memory')]
    responses['portal-status'] = responses['portal-select'] = dict(active=True, input=True, audio=False, remembered=True,
                                     clipboard=True, width=3440, height=1440, fps=144, screens=screens)
    click('access-confirmMonitors')
    wait_for_jobs()
    QTest.qWait(170)
    assert not control('accessDetails').property('visible')
    d.host.assert_any_call('portal-select', 'wide', 'left')
    assert panel.status['source'] == '3440 × 1440  ·  144 FPS'
    assert panel.status['step'] == '' and panel.status['sharedClipboard']
    assert panel.page == 'home' and control('dashboardAccess').isVisible()
    assert not control('permissionWarning').isVisible(), panel.issues
    assert len(panel.status['portalScreens']) == 2
    assert panel.status['portalScreens'][0]['current']['refresh'] == 143.98
    assert panel.status['portalScreens'][0]['mode_error'] == 'Rejected size'
    assert not panel.tray.client.isVisible()
    assert panel.saveProfile('Portal test', True)
    assert 'modes' not in panel.custom_profiles()['Portal test']
    assert 'Single screen' not in {p['name'] for p in panel.savedProfiles}
    panel.deleteProfile('Portal test')
    previous = panel.state
    idle = dict(capture_backend='portal', signaling='online', guests=[])
    panel.render(True, idle)
    QTest.qWait(60)
    panel.render(True, dict(idle, signaling='offline'))
    assert not control('permissionWarning').isVisible()
    assert panel.tray.badge == 'offline' and panel.tray.status.text() == 'Parsec offline'
    assert control('readinessHeadline').property('text') == panel.tray.status.text()
    panel.render(True, idle)
    assert control('dashboardTransport0').isVisible()
    assert control('dashboardTransport0').property('text') == 'DMA-BUF available · Idle'
    assert control('dashboardTransport1').property('text') == 'System memory · Idle'
    active = dict(idle, guests=[guest], width=3440, height=1440, fps=144, codec='hevc',
                  secondary=dict(frame_transport='system-memory', width=1080, height=1920, fps=60, codec='h264'))
    for fields, expected in [({}, 'DMA-BUF status unavailable'),
                             (dict(frame_transport=None), 'Checking DMA-BUF…'),
                             (dict(frame_transport='dma-buf'), 'DMA-BUF active'),
                             (dict(frame_transport='system-memory'), 'DMA-BUF off · System memory')]:
        panel.render(True, dict(active, **fields))
        QTest.qWait(50)
        assert control('dashboardTransport0').property('text') == expected
        assert control('dashboardTransport1').property('text') == 'DMA-BUF off · System memory'
    panel.render(True, idle)
    QTest.qWait(50)
    assert control('dashboardTransport0').property('text') == 'DMA-BUF available · Idle'
    panel.render(True, previous)
    click('dashboardAccess')
    QTest.qWait(150)
    assert control('access-forgetShare').isVisible()
    click('access-forgetShare')
    QTest.qWait(160)
    assert control('confirmation').property('visible')
    click('cancelAction')
    QTest.qWait(150)
    assert control('accessDetails').property('visible') and panel.status['sharing']
    assert 'portal-forget' not in [call.args[0] for call in d.host.call_args_list]
    QTest.keyClick(win, Qt.Key_Escape)
    QTest.qWait(170)
    click('nav-screens')
    assert not control('portalMode').isVisible()
    panel.render(True, dict(active, frame_transport='dma-buf'))
    QTest.qWait(50)
    assert control('screenTransport0').isVisible()
    assert control('screenTransport0').property('text') == 'DMA-BUF active'
    assert control('screenTransport1').property('text') == 'DMA-BUF off · System memory'
    panel.render(True, previous)
    responses['portal-status'] = dict(responses['portal-select'], input=False, clipboard=False)
    panel.portal_result(responses['portal-status'])
    assert control('permissionWarning').isVisible() and '!' in win.title()
    QTest.qWait(60)
    click('permissionWarning')
    assert control('accessDetails').property('visible')
    assert control('access-portalShare').property('text') == 'Stop sharing'
    QTest.keyClick(win, Qt.Key_Escape)
    QTest.qWait(170)
    responses['portal-status'] = dict(active=False, input=False, remembered=True)
    panel.portal_result(responses['portal-status'])
    assert not control('permissionWarning').isVisible() and not panel.status['portalScreens']
    panel.update(requested={})
    responses['portal-status'] = dict(active=True, input=False)
    panel.portal_result(responses['portal-status'])
    assert not control('permissionWarning').isVisible(), panel.issues
    recovered = dict(active=True, input=False, remembered=True, width=1920, height=1080)
    panel.portal_result(recovered)
    interrupted = dict(active=False, input=False, remembered=True, interrupted=True)
    panel.render(True, idle)
    click('nav-home')

    def settle():
        # Drive each quiet interval without sleeping through a real suspend.
        assert panel.display_timer.isActive()
        panel.display_timer.stop()
        panel.display_timer.timeout.emit()

    output = (('DP-1', (0, 0, 3440, 1440)),)
    with patch.object(d, 'QApplication') as qt:
        qt.platformName.return_value = 'wayland'
        placeholder, monitor = Mock(), Mock()
        for screen, name in [(placeholder, ''), (monitor, 'DP-1')]:
            screen.name.return_value = name
            screen.geometry.return_value.isEmpty.return_value = False
            screen.geometry.return_value.getRect.return_value = output[0][1]
        qt.screens.return_value = [placeholder]
        assert d.display_state()[0] == ()
        qt.screens.return_value = [placeholder, monitor]
        assert d.display_state()[0] == output
    with patch.object(d, 'host', return_value=recovered) as reconnect, \
            patch.object(d, 'display_state', return_value=(output, 0)) as desktop:
        panel.portal_result(interrupted)
        assert panel.access['phase'] == 'restoring' and not panel.issues
        assert panel.access['headline'] == 'Waiting for displays…'
        assert control('homeStopSharing').isVisible() and not control('permissionWarning').isVisible()
        # A pre-suspend timeout arrives before the compositor updates Qt.
        desktop.return_value = output, 497
        settle()
        desktop.return_value = (), 497
        panel.display_changed()
        settle()
        panel.render(True, idle)
        panel.watch()
        panel.portal_result(interrupted)
        desktop.return_value = output, 497
        settle()
        assert not any(c.args[0] in ('portal-start', 'portal-resume') for c in reconnect.call_args_list)
        settle()
        wait_for_jobs()
        assert panel.status['sharing'] and panel.status['remembered']
        panel.portal_result(interrupted)
        wait_for_jobs()
        assert [c.args[0] for c in reconnect.call_args_list].count('portal-resume') == 1
        assert not any(c.args[0] == 'portal-start' for c in reconnect.call_args_list)
        panel.portal_result(dict(recovered, width=3440, height=1440))
        panel.portal_result(dict(active=False, input=False, remembered=True, releasing=True))
        assert panel.access['phase'] == 'restoring' and not panel.issues
        panel.portal_result(interrupted)
        settle()
        wait_for_jobs()
        assert panel.status['sharing']
        assert [c.args[0] for c in reconnect.call_args_list].count('portal-resume') == 2
    responses['portal-status'] = dict(active=False, input=False, remembered=False)
    panel.portal_result(dict(recovered, width=3440, height=1440))
    panel.portal_result(interrupted)
    assert panel.display_timer.isActive()
    panel.portal_result(responses['portal-status'])
    assert not panel.display_timer.isActive() and not panel.resume_pending
    panel.share_error('GDBus.Error:org.freedesktop.DBus.Error.AccessDenied: Invalid session (9)')
    wait_for_jobs()
    assert panel.status['message'] == 'The desktop ended screen sharing. Choose a screen again.'
    assert panel.access['permission'] and panel.access['phase'] == 'request'
    panel.portal_result(recovered)
    # The service reply and the worker channel are independent. An old
    # queued update cannot authorize restoration on a superseded worker.
    panel.render(True, idle)
    panel.update(features=['portal-restore', 'portal-capture', 'portal-video'])
    responses['portal-resume'] = responses['portal-status'] = recovered
    for reconnect_first in (False, True):
        wait_for_jobs()
        d.host.reset_mock()
        panel.change('bitrate', 52 if reconnect_first else 51)
        panel.apply()
        if reconnect_first:
            panel.render(False, {})
            panel.render(True, idle)
        wait_for_jobs()
        if not reconnect_first:
            panel.render(True, idle)
            wait_for_jobs()
            assert not any(c.args[0] == 'portal-resume' for c in d.host.call_args_list)
            panel.render(False, {})
            panel.render(True, idle)
        wait_for_jobs()
        panel.render(True, idle)
        assert [c.args[0] for c in d.host.call_args_list].count('portal-resume') == 1
        assert panel.status['sharing']
    responses['portal-stop'] = responses['portal-status'] = dict(
        active=False, input=False, remembered=True, mode_restores=[dict(ok=False, error='Restore DP-2')])
    panel.portal_result(interrupted)
    assert panel.display_timer.isActive()
    d.host.reset_mock()
    click('homeStopSharing')
    wait_for_jobs()
    assert not panel.display_timer.isActive()
    panel.displays_settled()
    panel.render(True, idle)
    assert not any(c.args[0] == 'portal-resume' for c in d.host.call_args_list)
    assert panel.status['paused'] and panel.status['restoreFailure'] == 'Restore DP-2'
    assert d.i18n.saved('paused_standard')
    d.host.reset_mock()
    panel.change('bitrate', 57)
    panel.apply()
    wait_for_jobs()
    assert panel.activeSettings['bitrate'] == 57 and not panel.dirty
    assert panel.status['paused'] and panel.status['remembered'] and not panel.status['sharing']
    assert not any(c.args[0] in ('portal-resume', 'portal-start') for c in d.host.call_args_list)
    panel.language('fr')
    assert not any(c.args[0] == 'service' for c in d.host.call_args_list)
    panel.language('en')
    print('Standard and Enhanced first-run wizard and ultrawide sharing controls passed.')
    test_access_startup()


def test_access_startup():
    # A failed startup must never trigger a late desktop prompt.
    responses['portal-status'] = dict(active=False, input=False)
    panel.portal_result(responses['portal-status'])
    panel.render(False, {})
    panel.update(requested=dict(input=True, clipboard=True, audio=True, remember=True))
    wait_for_jobs()
    with patch.object(d, 'host', side_effect=lambda key, *args: responses.get(key)) as calls:
        panel.requestAccess()
        wait_for_jobs()
        assert panel.start_timeout.isActive()
        panel.finish_share_start()
        assert not panel.status['busy'] and 'did not connect' in panel.status['message']
        panel.render(True, dict(capture_backend='portal', signaling='online'))
        wait_for_jobs()
        assert not panel.start_timeout.isActive()
        assert not any(c.args[0] in ('portal-resume', 'portal-start') for c in calls.call_args_list)
        panel.update(features=['portal-video', 'portal-capture'])
        assert panel.shareOptions == dict(input=False, audio=True, clipboard=False, remember=False)
        panel.update(features=[])
        assert panel.access['phase'] == 'unavailable'
        panel.requestAccess()
        assert not panel.status['busy']
    print('Timed-out startup, late connection and unsupported permissions passed.')


def test_portal():
    features = panel.ui['features']
    panel.update(features=features + ['portal-capture', 'portal-input'])
    responses["describe"]["features"] = panel.ui["features"]
    responses.update({'portal-status': dict(active=False, input=False),
                      'portal-start': dict(active=True, input=False),
                      'portal-stop': dict(active=False, input=False)})
    click('nav-access')
    wait_for_jobs()
    control('portalMode').click()
    QTest.qWait(50)
    assert panel.settings['portal_capture'] and not control('portalShare').isEnabled()
    panel.apply()
    wait_for_jobs()
    assert not control('portalShare').isEnabled() and panel.live['policyMismatch']
    previous = panel.state
    panel.render(True, dict(previous, capture_backend='portal', approval_required=False))
    QTest.qWait(50)
    assert control('portalShare').isEnabled()
    click('portalShare')
    wait_for_jobs()
    d.host.assert_any_call('portal-start', False, False)
    panel.refresh_portal()
    wait_for_jobs()
    assert panel.ui['sharing'] and not panel.ui['remoteInput']
    click('portalShare')
    wait_for_jobs()
    d.host.assert_any_call('portal-stop')
    panel.refresh_portal()
    wait_for_jobs()
    assert not panel.ui['sharing']
    control('portalMode').click()
    panel.apply()
    wait_for_jobs()
    assert not panel.config['portal_capture']
    panel.render(True, previous)
    panel.update(features=features)
    responses["describe"]["features"] = features
    click('nav-home')
    wait_for_jobs()


def test_tray(state):
    click('nav-settings')
    assert win.flags() & Qt.FramelessWindowHint
    for button in ('windowMinimize', 'windowMaximize', 'windowClose'):
        item = control(button)
        assert item.isVisible() and QAccessible.queryAccessibleInterface(item).text(QAccessible.Text.Name)
    click('systemTitleBar')
    assert not (win.flags() & Qt.FramelessWindowHint) and not control('windowClose').isVisible()
    click('systemTitleBar')
    assert not d.i18n.saved('system_title_bar') and control('windowClose').isVisible()
    QTest.mouseDClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(40, 32))
    QTest.qWait(70)
    assert win.windowState() == Qt.WindowMaximized
    assert control('windowMaximize').property('text') == 'Restore'
    click('windowMaximize')
    assert win.windowState() == Qt.WindowNoState
    assert not control('minimizeToTray').isEnabled()
    from tray import BADGES, status_icon
    logo = QIcon(str(d.LOGO))
    assert not logo.isNull()
    for badge, color in BADGES.items():
        icon = status_icon(logo, badge)
        for size in icon.availableSizes():
            image = icon.pixmap(size, 1.0).toImage()
            edge = size.width()
            center = edge * 25 // 32
            assert image.pixelColor(0, 0).alpha() == 0
            assert image.pixelColor(edge // 3, edge // 2).alpha() == 255
            assert image.pixelColor(center, center).name() == color
    tray = panel.tray = d.Tray(panel, win, logo)
    with patch.object(tray.icon, 'setVisible'):
        tray.set_available(True)
    assert not tray.icon.icon().isNull()
    assert not panel.status['minimizeToTray']
    click('windowMinimize')
    QTest.qWait(60)
    assert win.isVisible() and win.windowState() == Qt.WindowMinimized
    tray.open.trigger()
    QTest.qWait(60)
    assert win.isVisible() and win.windowState() != Qt.WindowMinimized
    click('minimizeToTray')
    assert d.i18n.saved('minimize_to_tray') is True
    assert control('hideToTray').isEnabled()
    click('windowMaximize')
    click('windowMinimize')
    QTest.qWait(60)
    assert not win.isVisible() and not panel.visible
    panel.render(True, dict(guests=[dict(state['guests'][0], connected=False)]))
    assert tray.badge == 'connecting' and 'NVENC' not in tray.icon.toolTip()
    panel.render(True, state)
    wait_for_jobs()
    assert tray.badge == 'active'
    tip = tray.icon.toolTip()
    for part in ('Guest', '1920 × 1080', '60 FPS', 'HEVC', 'NVENC 24%', '1.2 ms', '9.6 ms', '22.1 Mbit/s'):
        assert part in tip, tip
    responses['gpu'] = '0,0,0\n31,1,N/A'
    panel.sample()
    wait_for_jobs()
    assert 'NVENC 31%' in tray.icon.toolTip()
    panel.render(True, dict(guests=[]))
    d.host.reset_mock()
    panel.sample()
    wait_for_jobs()
    assert not any(entry.args[0] in ('gpu', 'stats') for entry in d.host.call_args_list)
    assert tray.badge == 'idle' and 'NVENC' not in tray.icon.toolTip()
    panel.render(False, {})
    assert not tray.restart.isEnabled() and tray.badge == 'offline'
    panel.render(True, dict(guests=[]))
    tray.restart.trigger()
    wait_for_jobs()
    d.host.assert_any_call('service', 'restart')
    tray.activate(QSystemTrayIcon.Trigger)
    QTest.qWait(60)
    assert win.windowState() == Qt.WindowMaximized
    click('windowMaximize')
    assert win.isVisible()
    if not panel.status['closeToTray']:
        click('closeToTray')
    click('windowClose')
    QTest.qWait(60)
    assert not win.isVisible()
    tray.set_available(False)
    QTest.qWait(60)
    assert win.isVisible() and not control('minimizeToTray').isEnabled()
    with patch.object(tray.icon, 'setVisible'):
        tray.set_available(True)
    click('hostMenu')
    click('hideToTray')
    assert not win.isVisible()
    quit_requests = []
    panel.quitRequested.connect(lambda: quit_requests.append(True))
    panel.update(onDemand=True)
    panel.render(True, state)
    tray.quit.trigger()
    QTest.qWait(140)
    assert control('confirmation').property('visible') and not quit_requests
    click('cancelAction')
    QTest.qWait(140)
    assert not quit_requests
    panel.render(True, dict(guests=[]))
    responses['active'] = True
    tray.quit.trigger()
    wait_for_jobs()
    d.host.assert_any_call('service', 'stop')
    assert quit_requests == [True]
    panel.update(onDemand=False)
    tray.quit.trigger()
    assert quit_requests == [True, True]
    tray.open.trigger()
    QTest.qWait(50)
    print('Tray telemetry, activation, restart, minimize, close, missing tray and quit passed.')


try:
    test_theme()
    test_panel()
    assert not warnings, warnings
    print('Qt Quick panel, live theme switching, settings, rollback and host confirmation passed.')
finally:
    engine.deleteLater()
    QTest.qWait(30)
    temp.cleanup()
