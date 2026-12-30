"""Stage exact-version CI packages and immutable checksums in a Flatpak."""
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'apps/control'))
import enhanced_install
import host_setup


def stage(source, destination):
    destination.mkdir(parents=True, exist_ok=True)
    for kind, template in enhanced_install.FILENAMES.items():
        name = template.format(version=host_setup.VERSION)
        for filename in (name, name + '.sha256'):
            package = source / filename
            if not package.is_file() or package.is_symlink():
                raise SystemExit(f'Missing release file {package}. Build matching packages or use --standalone-only.')
            shutil.copyfile(package, destination / filename)
            (destination / filename).chmod(0o644)
        with (destination / name).open('rb') as file:
            enhanced_install.verify(file, kind, destination)


if __name__ == '__main__':
    stage(*map(Path, sys.argv[1:]))
