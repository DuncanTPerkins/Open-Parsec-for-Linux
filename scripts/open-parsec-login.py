#!/usr/bin/python3 -I
"""Sign in to Parsec in a separate process. Passwords stay in this process."""
import argparse
import getpass
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

API = "https://kessel-api.parsec.app"
ENV_FILE = Path("/etc/openparsec/session.env")
UNIT = "open-parsecd.service"
SCOPES = ["ws.host", "ws.client", "api.writer"]
MAX_TOKEN = 8192


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        # Never forward the login body or Authorization header.
        return None


def call(method, path, body=None, token=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(API + path, json.dumps(body).encode() if body else None,
                                     headers, method=method)
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
            if response.status == 204:
                return None
            return json.loads(response.read(65536))
    except urllib.error.HTTPError as error:
        if error.code == 403 and b"ip_unverified" in error.read(65536):
            raise ValueError("Confirm this address in the email from Parsec, then try again.") from None
        raise ValueError(f"Parsec declined the request (HTTP {error.code}). Check your account and code.") from None
    except (OSError, ValueError):
        raise ValueError("Could not contact Parsec securely or read its reply.") from None


def valid_token(token):
    if not isinstance(token, str) or not 0 < len(token) <= MAX_TOKEN or not token.isascii() \
            or not token.isprintable() or ' ' in token:
        raise ValueError("Invalid session returned by Parsec.")
    return token


def authenticate(email, password, code):
    if not email.strip() or not password:
        raise ValueError("Email and password are required.")
    body = {"email": email.strip(), "password": password, "session_scopes": SCOPES}
    if code.strip():
        body["tfa"] = code.strip()
    answer = call("POST", "/v2/auth", body)
    return valid_token(answer.get("session_id") if isinstance(answer, dict) else None)


DROP_IN = Path("/etc/systemd/system/open-parsecd.service.d/20-openparsec-credential.conf")


def private_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def credential(operation, data):
    args = ["/usr/bin/systemd-creds", "--name=session.env"]
    if operation == "encrypt":
        args.append("--with-key=host")
    return subprocess.run([*args, operation, "-", "-"], input=data, check=True,
                          capture_output=True, timeout=30).stdout


def read_session():
    encrypted = ENV_FILE.with_suffix(".cred")
    data = credential("decrypt", encrypted.read_bytes()).decode() if encrypted.exists() else ENV_FILE.read_text()
    return next((line.partition("=")[2] for line in reversed(data.splitlines())
                 if line.startswith("KESSEL_SESSION=")), "")


def install(token, restart):
    # Verify the host can decrypt before replacing a working login. Never
    # write the new plaintext to disk, including during a key migration.
    sealed = ENV_FILE.with_suffix(".cred")
    if token:
        data = ("KESSEL_SESSION=" + valid_token(token) + "\n").encode()
        payload = credential("encrypt", data)
        if not payload or credential("decrypt", payload) != data:
            raise ValueError("Could not verify the encrypted session.")
        private_write(sealed, payload)
        private_write(DROP_IN, (f"[Service]\nLoadCredential=\nLoadCredentialEncrypted=session.env:{sealed}\n").encode())
        subprocess.run(["/usr/bin/systemctl", "daemon-reload"], check=True)
    # Keep the empty legacy path for upgrades and for the signed-out service.
    lines = [line for line in ENV_FILE.read_text().splitlines() if not line.startswith("KESSEL_SESSION=")]
    private_write(ENV_FILE, ("\n".join([*lines, "KESSEL_SESSION="]) + "\n").encode())
    if not token:
        DROP_IN.unlink(missing_ok=True)
        sealed.unlink(missing_ok=True)
        subprocess.run(["/usr/bin/systemctl", "daemon-reload"], check=True)
    if restart:
        subprocess.run(["/usr/bin/systemctl", "restart", UNIT], check=True)


def login_ui_dir():
    # The privileged token installation path never imports a UI module.
    here = Path(__file__).resolve()
    if here in (Path("/usr/bin/open-parsec-login"), Path("/usr/local/bin/open-parsec-login")):
        root = Path("/usr/lib/open-parsec" if here.parent == Path("/usr/bin") else "/opt/open-parsec")
        runtime = root / "qt"
        if runtime.is_dir():
            sys.path.insert(0, str(runtime))
        return root / "apps/control"
    if here.parent == Path("/app/lib/openparsec"):
        return here.parent
    return here.parents[1] / "apps/control"


def graphical_login(no_start, standard_fd=None):
    import threading
    ui = login_ui_dir()
    sys.path.insert(0, str(ui))
    from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from qt_theme import Appearance
    from i18n import _

    class Login(QObject):
        changed = Signal()
        finished = Signal(str)

        def __init__(self):
            super().__init__()
            self.pending = self.success = False
            self.message = ""
            self.finished.connect(self.done, Qt.QueuedConnection)

        @Property(bool, constant=True)
        def standard(self):
            return standard_fd is not None

        @Property(bool, constant=True)
        def restart(self):
            return not no_start

        @Property(bool, notify=changed)
        def busy(self):
            return self.pending

        @Property(str, notify=changed)
        def error(self):
            return self.message

        @Slot(str, result=str)
        def trText(self, text):
            return _(text)

        @Slot(str, str, str)
        def submit(self, email, password, code):
            if not self.pending:
                self.pending = True
                self.message = ""
                self.changed.emit()
                threading.Thread(target=self.sign_in, args=(email, password, code), daemon=True).start()

        def sign_in(self, email, password, code):
            try:
                token = authenticate(email, password, code)
                del password, code
                if standard_fd is not None:
                    import socket
                    with socket.socket(fileno=standard_fd) as channel:
                        channel.sendall(token.encode("ascii"))
                else:
                    argv = ["/usr/bin/pkexec", "--disable-internal-agent", str(Path(__file__).resolve()), "--install-stdin"]
                    if no_start:
                        argv.append("--no-start")
                    subprocess.run(argv, input=token.encode("ascii"), check=True)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                self.finished.emit(str(error) if isinstance(error, ValueError)
                                   else _("Approval cancelled or session installation failed."))
                return
            self.finished.emit("")

        @Slot(str)
        def done(self, error):
            self.pending = False
            self.message = error
            self.changed.emit()
            if not error:
                self.success = True
                QApplication.quit()

    QQuickStyle.setStyle("Fusion")
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Parallax")
    app.setWindowIcon(QIcon(str(ui / "assets/openparsec.svg")))
    login = Login()
    plasma = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
    look = Appearance(app, plasma and not Path("/.flatpak-info").exists())
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("login", login)
    engine.rootContext().setContextProperty("look", look)
    engine.load(str(ui / "qml/Login.qml"))
    if not engine.rootObjects():
        return 1
    engine.rootObjects()[0].show()
    app.exec()
    return 0 if login.success else 1


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--standard-fd", type=int, help=argparse.SUPPRESS)
    group.add_argument("--gui", action="store_true", help="open the desktop sign-in window (default)")
    group.add_argument("--install", action="store_true", help="sign in interactively from a terminal as root")
    group.add_argument("--install-stdin", action="store_true", help=argparse.SUPPRESS)
    group.add_argument("--migrate", action="store_true", help=argparse.SUPPRESS)
    group.add_argument("--logout", action="store_true", help="revoke the session and stop hosting")
    parser.add_argument("--no-start", action="store_true", help="save without restarting hosting")
    args = parser.parse_args()
    if not (args.install or args.install_stdin or args.logout or args.migrate):
        if not os.geteuid():
            parser.error("Run the graphical helper as your desktop user.")
        if args.standard_fd is not None:
            if args.standard_fd < 3:
                parser.error("Expected a private sign-in socket.")
            return graphical_login(True, args.standard_fd)
        return graphical_login(args.no_start)
    if os.geteuid():
        parser.error("This operation requires administrator privileges.")
    if "PKEXEC_UID" in os.environ:
        owner = int(os.environ["PKEXEC_UID"])
        settings = ENV_FILE.with_name("settings.env").read_text().splitlines()
        if owner <= 0 or f"OPEN_PARSEC_OWNER_UID={owner}" not in settings:
            raise ValueError("Only the host owner can change this session.")
    if args.migrate:
        token = read_session()
        if token:
            install(token, False)
        return 0
    if args.logout:
        call("DELETE", "/auth/sessions", token=valid_token(read_session()))
        subprocess.run(["/usr/bin/systemctl", "stop", UNIT], check=True)
        install("", False)
        return 0
    if args.install_stdin:
        token = valid_token(sys.stdin.buffer.read(MAX_TOKEN + 1).decode("ascii"))
    else:
        if not sys.stdin.isatty():
            parser.error("Interactive sign-in requires a terminal.")
        token = authenticate(input("Email: "), getpass.getpass("Password: "), getpass.getpass("2FA code (optional): "))
    install(token, not args.no_start)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else "Session installation or service operation failed.")
