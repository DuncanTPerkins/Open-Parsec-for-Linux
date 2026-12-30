"""Stage the release host alongside the panel. No credentials, checkout or downloads."""
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

FILES = [
    'bin/open-parsecd', 'bin/open-parsec-probe', 'open-parsec', 'LICENSE', 'UPSTREAM.md',
    'packaging/native/OpenH264-LICENSE.txt', 'packaging/native/openh264-rs-LICENSE.txt',
    'scripts/qt-runtime.py', 'packaging/flatpak/LGPL-3.0.txt', 'packaging/flatpak/Qt-NOTICE.md',
    'scripts/install-openparsec.sh', 'scripts/uninstall-openparsec.sh', 'scripts/open-parsec-login.py',
    'apps/control/app.js', 'apps/control/index.html', 'apps/control/style.css',
    'apps/control/assets/LICENSE.GPL-3.0', 'apps/control/assets/NOTICE.md', 'apps/control/assets/openparsec.png',
    'apps/control/assets/openparsec.svg', 'apps/control/assets/openparsec-symbolic.svg', 'scripts/install-icons.sh',
]
FILES += ['packaging/openparsec/' + name for name in (
    'openparsec-apply', 'openparsec-system', '49-openparsec.rules', 'org.openparsec.apply.policy',
    'org.openparsec.Desktop.desktop', 'io.github.DuncanTPerkins.OpenParsecHost.service',
    'open-parsecd.service', 'open-parsec-session.service', 'openparsec-clipboard.service')]
FILES += ['apps/control/' + name + '.py' for name in (
    'audio', 'bridge', 'clipboard_gnome', 'companion', 'control', 'desktop_app', 'desktop_icons',
    'display_mode', 'displays', 'displays_kde', 'displays_wlr', 'backends', 'gnome_mode', 'host_channel', 'host_setup',
    'host_page', 'i18n', 'portal', 'portal_input', 'portal_media', 'portal_restore', 'portal_clipboard', 'system', 'theme', 'qt_theme', 'telemetry', 'tray', 'video')]
FILES += sorted(str(p) for pattern in ('*.qml', 'icons/*.svg') for p in Path('apps/control/qml').glob(pattern))


def bundle(dest):
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / 'host.zip'
    with ZipFile(archive, 'w', ZIP_DEFLATED) as out:
        for name in FILES:
            out.write(name)
    setup = dest / 'open-parsec-setup'
    template = Path('apps/control/host_setup.py').read_text()
    digest = sha256(archive.read_bytes()).hexdigest()
    assert template.count('DIGEST = None') == 1
    setup.write_text(template.replace('DIGEST = None', f'DIGEST = "{digest}"'))
    setup.chmod(0o755)


if __name__ == '__main__':
    bundle(Path(sys.argv[1]))
