"""Check the sign-in window without authenticating or changing the host."""
import importlib.util
import os
from pathlib import Path
import tempfile
from unittest.mock import Mock
import socket
import sys

temp = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = temp.name
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['QT_QUICK_BACKEND'] = 'software'
os.environ['QML_DISABLE_DISK_CACHE'] = '1'

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtQuick import QQuickWindow

script = Path('/app/lib/openparsec/login.py')
standard = script.is_file() or os.getenv('OPEN_PARSEC_TEST_STANDARD') == '1'
if not script.is_file():
    script = Path(__file__).resolve().parents[2] / 'scripts/open-parsec-login.py'
spec = importlib.util.spec_from_file_location('login', script)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
helper.authenticate = Mock(return_value='fixture-token')
helper.subprocess = Mock()
seen = []


def exercise():
    window, = [w for w in QApplication.topLevelWindows() if w.objectName() == 'signInWindow']
    assert isinstance(window, QQuickWindow)
    assert window.title().startswith('Parallax') and window.flags() & Qt.FramelessWindowHint
    assert window.findChild(QObject, 'windowClose').isVisible()
    email, password, code, submit = [window.findChild(QObject, name)
                                     for name in ('email', 'password', 'code', 'submitLogin')]
    assert not submit.isEnabled()
    email.setProperty('text', 'test@example.org')
    password.setProperty('text', 'example')
    code.setProperty('text', '123456')
    assert submit.isEnabled()
    assert password.property('displayText') != 'example' and code.property('displayText') != '123456'
    submit.click()
    assert not password.property('text') and not code.property('text')
    seen.append(True)


execute = QApplication.exec


def run(self):
    QTimer.singleShot(80, exercise)
    QTimer.singleShot(4000, lambda: self.exit(2))
    return execute()


QApplication.exec = run
if standard:
    receiver, child = socket.socketpair()
    with receiver:
        receiver.settimeout(2)
        sys.argv = [str(script), '--standard-fd', str(child.detach())]
        assert helper.main() == 0 and seen
        assert receiver.recv(4096) == b'fixture-token'
        assert receiver.recv(1) == b''
    helper.subprocess.run.assert_not_called()
else:
    assert helper.graphical_login(True) == 0 and seen
    helper.subprocess.run.assert_called_once_with(
        ['/usr/bin/pkexec', '--disable-internal-agent', str(Path(helper.__file__).resolve()),
         '--install-stdin', '--no-start'], input=b'fixture-token', check=True)
helper.authenticate.assert_called_once_with('test@example.org', 'example', '123456')
print('Qt Quick sign-in, field clearing and session handoff passed with a simulated account.')
temp.cleanup()
