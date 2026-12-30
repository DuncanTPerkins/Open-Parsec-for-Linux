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

from PySide6.QtCore import QObject, Qt, QPointF
from PySide6.QtGui import QPalette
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
responses = {'version': info['version'], 'setup': (d.control.DEFAULT.copy(), False, True),
             'displays': outputs, 'audio-list': (['Browser'], []), 'journal': 'Visible\nsuppressed',
             'try-modes': 'trial-id', 'hardware': [('NVENC', 'H.264', '')], 'gpu': '24,1,500',
             'stats': 'guest: attempt=x stream codec=h264 mbps=22.1 encode_ms=1.2 srtt=9.6'}


def test_panel():
    panel.update(sandbox=True)
    d.host.side_effect = lambda key, *args: responses.get(key)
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

    click('nav-settings')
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

    click('nav-host')
    wait_for_jobs()
    assert panel.status['health']['current']
    d.bridge.manage.reset_mock()
    control('removeHost').click()
    QTest.qWait(170)
    assert control('confirmation').property('visible') and control('cancelAction').hasActiveFocus()
    QTest.keyClick(win, Qt.Key_Escape)
    QTest.qWait(170)
    assert not control('confirmation').property('visible')
    d.bridge.manage.assert_not_called()
    panel.update(available=False, health=dict(kind='missing', current=False, boot=False))
    win.resize(760, 580)
    QTest.qWait(50)
    assert control('setupButton').isVisible()
    control('setupButton').click()
    QTest.qWait(160)
    assert control('cancelAction').hasActiveFocus()
    control('cancelAction').click()
    d.bridge.manage.assert_not_called()


try:
    test_theme()
    test_panel()
    assert not warnings, warnings
    print('Qt Quick panel, live theme switching, settings, rollback and host confirmation passed.')
finally:
    engine.deleteLater()
    QTest.qWait(30)
    temp.cleanup()
