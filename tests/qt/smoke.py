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
d.SANDBOX = True
panel = d.Panel(app)
panel.directory = Path(temp.name)
d.i18n.FILE = panel.directory / 'ui.json'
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
responses = {'describe': dict(major=1, minor=2, version=d.host_setup.VERSION, features=['managed-setup', 'direct-setup', 'approval', 'logout', 'app-audio'], backends={}),
             'version': info['version'], 'setup': (d.control.DEFAULT.copy(), False, True),
             'displays': outputs, 'audio-list': (['Browser'], []), 'journal': 'Visible\nsuppressed',
             'try-modes': 'trial-id', 'hardware': [('NVENC', 'H.264', '')], 'gpu': '24,1,500',
             'stats': 'guest: attempt=x stream codec=h264 mbps=22.1 encode_ms=1.2 srtt=9.6'}


def host_reply(key, *args):
    # The periodic status poll can run between a click and its assertion.
    return responses.get(key)


def test_existing_installations():
    with patch.object(d.i18n, 'FILE', Path(temp.name) / 'upgrade.json'):
        d.i18n.save_settings(dict(share_standard={'input': True}, paused_enhanced=True, host_step='start',
                                  start_at_login=True, hosting_mode='standard'))
        old = d.Panel()
        assert old.status['step'] == 'install'
        assert 'standard' not in old.status and 'background' not in old.status
        d.i18n.save_settings(dict(hosting_mode='enhanced', host_step=''))
        active = d.Panel()
        assert active.status['step'] == ''
        old.deleteLater()
        active.deleteLater()


def test_first_launch():
    assert panel.status['step'] == 'install'
    assert not any(win.findChild(QObject, name) for name in
                   ('chooseStandard', 'chooseEnhanced', 'switchMode', 'portalMode', 'wizardPortal', 'startAtLogin'))
    panel.reopen = Mock()
    package = dict(available=True, format='pacman', package='fixture.pkg.tar.zst')
    installed = dict(info, service='inactive', boot=False, kind='pacman', sealed=False)
    d.bridge.manage.return_value = installed.copy()
    d.host.side_effect = OSError(d.bridge.MISSING)
    with patch('enhanced_install.status', return_value=package), patch(
            'enhanced_install.install', side_effect=OSError('Administrator approval was cancelled.')) as installer:
        panel.initialize()
        wait_for_jobs()
        assert panel.page == 'host' and control('setupButton').isVisible(), panel.status
        assert not control('wizardNext').isVisible()
        click('setupButton')
        wait_for_jobs()
        installer.assert_called_once_with()
        assert panel.status['message'] == 'Administrator approval was cancelled.'
        assert panel.status['step'] == 'install' and not panel.status['busy']
        assert control('setupButton').property('text') == 'Install host'
        panel.reopen.assert_not_called()
        installer.reset_mock()
        installer.side_effect = None
        d.host.side_effect = host_reply
        click('setupButton')
        wait_for_jobs()
        installer.assert_called_once_with()
        panel.reopen.assert_not_called()
        assert not panel.status['message']
    assert panel.status['step'] == 'configure' and control('configureHost').isVisible()
    assert not control('bootHosting').property('checked')
    panel.service('start')
    panel.login(True)
    wait_for_jobs()
    assert not any(c.args[0] in ('setup-login', 'service') for c in d.host.call_args_list)
    d.control.save(panel.directory / 'standard', dict(bitrate=72, trusted_users=['123'], allow_guests=True,
                                                      portal_capture=True, require_approval=True))

    def cancelled(key, *args):
        if key == 'configure-direct':
            raise OSError('Cancelled')
        return host_reply(key, *args)
    d.host.side_effect = cancelled
    click('configureHost')
    wait_for_jobs()
    assert panel.status['message'] == 'Cancelled'
    panel.reopen.assert_not_called()
    assert not d.i18n.saved('hosting_mode')
    d.host.side_effect = host_reply
    responses['configure-direct'] = dict(signed_in=False, running=False)
    click('configureHost')
    wait_for_jobs()
    panel.reopen.assert_called_once()
    config = [c.args for c in d.host.call_args_list if c.args[0] == 'configure-direct'][-1]
    assert config[1] == 'on-demand' and config[2]['bitrate'] == 72 and config[2]['require_approval']
    assert set(config[2]) == set(d.control.IMPORT_KEYS)
    assert d.i18n.saved('hosting_mode') == 'enhanced' and d.i18n.saved('host_step') == 'login'
    panel.update(step='login', message='')
    assert control('wizardNext').property('text') == 'Sign in'
    d.bridge.manage.return_value = dict(installed, sealed=True)
    click('wizardNext')
    wait_for_jobs()
    d.host.assert_any_call('setup-login')
    assert control('wizardNext').property('text') == 'Start host'
    click('wizardNext')
    wait_for_jobs()
    d.host.assert_any_call('service', 'start')
    panel.render(True, dict(capture_backend='drm', signaling='online'))
    wait_for_jobs()
    assert panel.page == 'home' and not panel.status['step']
    assert panel.access['headline'] == 'Ready to stream'
    assert not control('permissionWarning').isVisible()
    panel.render(False, {})
    wait_for_jobs()
    # A previously installed portal service cannot be resumed implicitly.
    responses['setup'] = (dict(d.control.DEFAULT, portal_capture=True), True, True)
    d.host.reset_mock()
    panel.initialize()
    wait_for_jobs()
    panel.service('start')
    panel.watch()
    panel.change('portal_capture', False)
    assert not panel.dirty and panel.status['step'] == 'configure'
    assert control('configureHost').isVisible() and not control('wizardNext').isVisible()
    assert not any(c.args[0].startswith('portal-') or c.args[0] in ('service', 'apply', 'configure-direct')
                   for c in d.host.call_args_list)
    responses['setup'] = (d.control.DEFAULT.copy(), False, True)
    panel.finishSetup()
    QTest.qWait(200)
    print('Direct setup, host installation, cancelled approval, sign-in and legacy migration passed.')


def test_panel():
    assert win.title().startswith('Parallax')
    with patch.object(d.socket, 'gethostname', return_value='test-machine'):
        for name in ('Open Parsec', 'Parallax', 'Studio'):
            with patch.dict(panel.applied, name=name):
                assert panel.live['hostname'] == ('Studio' if name == 'Studio' else 'test-machine')
    panel.update(step='', health={}, message='')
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
    test_tray(state)
    click('nav-host')
    wait_for_jobs()
    assert panel.status['health']['current']
    with patch('enhanced_install.install') as installer:
        assert not control('reinstallHost').isEnabled()
        panel.installHost()
        installer.assert_not_called()
        panel.render(False, {})
        wait_for_jobs()
        d.bridge.manage.return_value = dict(info, service='inactive')
        panel.check_host()
        wait_for_jobs()
        panel.reopen.reset_mock()
        click('reinstallHost')
        wait_for_jobs()
        installer.assert_called_once_with()
        panel.reopen.assert_called_once()
    panel.render(False, {})
    wait_for_jobs()
    d.bridge.manage.return_value = info.copy()
    d.bridge.manage.reset_mock()
    control('removeHost').click()
    QTest.qWait(170)
    assert control('confirmation').property('visible') and control('cancelAction').hasActiveFocus()
    QTest.keyClick(win, Qt.Key_Escape)
    QTest.qWait(170)
    assert not control('confirmation').property('visible')
    d.bridge.manage.assert_not_called()
    panel.reopen.reset_mock()
    panel.manage('uninstall', False)
    wait_for_jobs()
    d.bridge.manage.assert_called_once_with('uninstall', 'on-demand')
    panel.reopen.assert_called_once()
    assert d.i18n.saved('host_step') == 'install'
    assert d.i18n.saved('start_at_login') is False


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
    test_existing_installations()
    test_first_launch()
    test_panel()
    assert not warnings, warnings
    print('Qt Quick panel, live theme switching, settings, rollback and host confirmation passed.')
finally:
    engine.deleteLater()
    QTest.qWait(30)
    temp.cleanup()
