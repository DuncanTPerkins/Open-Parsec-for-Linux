"""Check the native sign-in window without authenticating or changing the host."""
import importlib.util
import os
from pathlib import Path
import tempfile
from unittest.mock import Mock
import zipfile

temp = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = temp.name
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['QT_QUICK_BACKEND'] = 'software'
os.environ['QML_DISABLE_DISK_CACHE'] = '1'

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtQuick import QQuickWindow

bundle = Path('/app/libexec/host.zip')
if bundle.is_file():
    with zipfile.ZipFile(bundle) as archive:
        archive.extractall(temp.name)
    root = Path(temp.name)
else:
    root = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('login', root / 'scripts/open-parsec-login.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
helper.authenticate = Mock(return_value='fixture-token')
helper.subprocess = Mock()
seen = []


def exercise():
    window, = [w for w in QApplication.topLevelWindows() if w.objectName() == 'signInWindow']
    assert isinstance(window, QQuickWindow)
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
assert helper.graphical_login(True) == 0 and seen
helper.authenticate.assert_called_once_with('test@example.org', 'example', '123456')
helper.subprocess.run.assert_called_once_with(
    ['/usr/bin/pkexec', '--disable-internal-agent', str(Path(helper.__file__).resolve()),
     '--install-stdin', '--no-start'], input=b'fixture-token', check=True)
print('Qt Quick sign-in, field clearing and session handoff passed with a simulated account.')
temp.cleanup()
