"""Stage an ABI-matched Qt Quick runtime for Flatpak and Ubuntu without PySide6."""
import hashlib
import io
from pathlib import Path
import sys
import urllib.request
import zipfile

WHEELS = {
    '91/23/9692f9b9a7cf89c0e8b99da228a728064aa827dc115b5dc974156bcf14fc/pyside6_essentials-6.11.3-cp310-abi3-manylinux_2_34_x86_64.whl':
        'c6a5c3b58bf55aef6e09a7de690ff6133335014ab81a7f22f56363ea08e8f6a3',
    '7c/4a/696e3a9ed26436b1b41ca22dd21e7bce214ba1a1e1dea5c84b5627444c65/shiboken6-6.11.3-cp310-abi3-manylinux_2_34_x86_64.whl':
        'e601c957011345c741b88f661a12486f478db881d6777bdf37e3dc7a8d3387c6',
}
BINDINGS = {'QtCore', 'QtGui', 'QtNetwork', 'QtWidgets', 'QtDBus', 'QtOpenGL', 'QtQml',
            'QtQuick', 'QtQuickControls2', 'QtSvg', 'QtTest'}


def needed(name):
    if '.dist-info/' in name or name.startswith('shiboken6/'):
        return True
    if name.startswith('PySide6/Qt/'):
        return name.startswith(('PySide6/Qt/lib/', 'PySide6/Qt/qml/', 'PySide6/Qt/plugins/',
                                'PySide6/Qt/translations/')) and 'Designer' not in name
    return (name.startswith('PySide6/') and
            (name.endswith('.py') or '/libpyside' in name or Path(name).name.split('.')[0] in BINDINGS))


def stage(dest, cache=None):
    for path, expected in WHEELS.items():
        local = cache / Path(path).name if cache else None
        if local and local.exists():
            wheel = local.read_bytes()
        else:
            with urllib.request.urlopen('https://files.pythonhosted.org/packages/' + path, timeout=120) as r:
                wheel = r.read()
        if hashlib.sha256(wheel).hexdigest() != expected:
            raise ValueError(f'Invalid checksum for {Path(path).name}')
        if local and not local.exists():
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(wheel)
        with zipfile.ZipFile(io.BytesIO(wheel)) as z:
            for name in z.namelist():
                if needed(name):
                    z.extract(name, dest)


if __name__ == '__main__':
    stage(*map(Path, sys.argv[1:]))
