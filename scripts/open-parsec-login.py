#!/usr/bin/python3 -I
"""Sign in using the native helper. No credentials go through the control panel."""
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


def install(token, restart):
    lines = [line for line in ENV_FILE.read_text().splitlines() if not line.startswith("KESSEL_SESSION=")]
    lines.append("KESSEL_SESSION=" + token)
    fd, name = tempfile.mkstemp(dir=ENV_FILE.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write("\n".join(lines) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, ENV_FILE)
    finally:
        Path(name).unlink(missing_ok=True)
    if restart:
        subprocess.run(["/usr/bin/systemctl", "restart", UNIT], check=True)


def graphical_login(no_start):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    dialog = Gtk.Dialog(title="Open Parsec • Sign in", modal=True)
    dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Sign in", Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.OK)
    grid = Gtk.Grid(column_spacing=14, row_spacing=12, margin=20)
    dialog.get_content_area().add(grid)
    note = Gtk.Label(xalign=0, wrap=True, max_width_chars=52, label=(
        "This unofficial native helper sends your details directly to " + API +
        ". It saves only a session on this PC. You will need administrator approval."
        + ("" if no_start else " Signing in restarts hosting and disconnects clients.")))
    grid.attach(note, 0, 0, 2, 1)
    entries = []
    for row, label in enumerate(("Email", "Password", "2FA code (optional)"), 1):
        field = Gtk.Entry(visibility=row == 1, activates_default=True, hexpand=True)
        if row != 1:
            field.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
        grid.attach(field, 1, row, 1, 1)
        entries.append(field)
    dialog.show_all()
    if dialog.run() != Gtk.ResponseType.OK:
        dialog.destroy()
        return 1
    values = [entry.get_text() for entry in entries]
    for entry in entries:
        entry.set_text("")
    dialog.destroy()
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)
    try:
        token = authenticate(*values)
        values.clear()
        argv = ["/usr/bin/pkexec", "--disable-internal-agent", str(Path(__file__).resolve()), "--install-stdin"]
        if no_start:
            argv.append("--no-start")
        subprocess.run(argv, input=token.encode("ascii"), check=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        reason = str(error) if isinstance(error, ValueError) else "Approval cancelled or session installation failed."
        alert = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE, text=reason)
        alert.run()
        alert.destroy()
        return 1
    return 0


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--gui", action="store_true", help="open the desktop sign-in window (default)")
    group.add_argument("--install", action="store_true", help="sign in interactively from a terminal as root")
    group.add_argument("--install-stdin", action="store_true", help=argparse.SUPPRESS)
    group.add_argument("--logout", action="store_true", help="revoke the session and stop hosting")
    parser.add_argument("--no-start", action="store_true", help="save without restarting hosting")
    args = parser.parse_args()
    if not (args.install or args.install_stdin or args.logout):
        if not os.geteuid():
            parser.error("Run the graphical helper as your desktop user.")
        return graphical_login(args.no_start)
    if os.geteuid():
        parser.error("This operation requires administrator privileges.")
    if args.logout:
        lines = ENV_FILE.read_text().splitlines()
        token = next((line.partition("=")[2] for line in reversed(lines) if line.startswith("KESSEL_SESSION=")), "")
        call("DELETE", "/auth/sessions", token=valid_token(token))
        install("", False)
        subprocess.run(["/usr/bin/systemctl", "stop", UNIT], check=True)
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
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else "Session installation or service operation failed.")
