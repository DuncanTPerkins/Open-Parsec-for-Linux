"""Build and verify the Linux archive from committed sources and two binaries."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BINARIES = {'bin/open-parsecd', 'bin/open-parsec-probe'}
REQUIRED = BINARIES | {
    'install.sh', 'LICENSE', 'UPSTREAM.md', 'Cargo.toml', 'Cargo.lock',
    'apps/control/desktop_app.py', 'scripts/install-openparsec.sh',
    'scripts/uninstall-openparsec.sh', 'scripts/package-release.sh', 'scripts/verify_archive.py',
    'apps/control/assets/NOTICE.md', 'apps/control/assets/LICENSE.GPL-3.0',
    'apps/control/assets/openparsec.svg', 'apps/control/assets/openparsec-symbolic.svg',
    'apps/control/assets/openparsec.png', 'scripts/install-icons.sh',
    'packaging/native/OpenH264-LICENSE.txt', 'packaging/native/openh264-rs-LICENSE.txt',
    'packaging/flatpak/LGPL-3.0.txt', 'packaging/flatpak/Qt-NOTICE.md',
}
METAINFO = 'packaging/flatpak/io.github.DuncanTPerkins.OpenParsec.metainfo.xml'


def release_version(root=ROOT):
    """The wizard names the shipped installers. Reject inconsistent package metadata."""
    setup = (root / 'apps/control/host_setup.py').read_text()
    match = re.search(r"^VERSION = '(\d+\.\d+\.\d+)-(\d+)'$", setup, re.M)
    if not match:
        raise ValueError('Invalid host version')
    version, release = match.groups()
    full = f'{version}-{release}'
    recipe = (root / 'arch/PKGBUILD').read_text().splitlines()
    if f'pkgver={version}' not in recipe or f'pkgrel={release}' not in recipe:
        raise ValueError('Arch package and host versions disagree')
    latest = ET.parse(root / METAINFO).find('releases/release')
    if latest is None or latest.get('version') != full:
        raise ValueError('Latest AppStream release and host versions disagree')
    if not re.search(r'"version"\s*:\s*"' + re.escape(version) + '"', (root / 'apps/control/control.py').read_text()):
        raise ValueError('Web control and host versions disagree')
    return full


def include(path):
    return not (
        {'.git', '__pycache__', 'node_modules'} & set(path.parts)
        or path.parts[0] in {'bin', 'dist', 'local', 'target'}
        or path.parts[:2] in {('arch', 'src'), ('arch', 'pkg')}
        or path.parts[:3] == ('packaging', 'openparsec', 'edid')
        or str(path) in {'SHA256SUMS', 'scripts/install-gnome-ipad.sh', 'scripts/rollback-gnome-ipad.sh'}
        or path.name in {'settings.json', 'desktop-layouts.json'}
        or any(path.match(p) for p in ('*.pkg.tar.*', '*.env', '*.log', '*.tar.gz', '*.sha256'))
    )


def sources(root, version, revision='HEAD'):
    if not (root / '.git').exists():
        # A minimal, explicitly labelled layout check can run in an isolated
        # staging directory. Never create a numbered release without Git.
        if not re.fullmatch(r'\d+\.\d+\.\d+-[a-zA-Z][\w.-]*', version):
            raise ValueError('A release requires a Git checkout')
        return dict.fromkeys(REQUIRED - BINARIES)
    if version != release_version(root):
        raise ValueError('Requested version differs from host version')
    revision = subprocess.check_output(['git', 'rev-parse', revision], cwd=root, text=True).strip()
    committed = subprocess.check_output(['git', 'show', revision + ':apps/control/host_setup.py'], cwd=root, text=True)
    if f"VERSION = '{version}'" not in committed.splitlines():
        raise ValueError('Commit the version change before packaging')
    records = subprocess.check_output(['git', 'ls-tree', '-rz', revision], cwd=root)
    files = {}
    for record in records.decode().split('\0'):
        if not record:
            continue
        info, name = record.split('\t', 1)
        mode, kind, oid = info.split()
        if kind == 'blob' and mode in ('100644', '100755') and include(PurePosixPath(name)):
            files[name] = (oid, int(mode[-3:], 8))
    return files


def validate_members(members, expected=None):
    names = set()
    roots = set()
    files = set()
    for member in members:
        path = PurePosixPath(member.name)
        if path.is_absolute() or '..' in path.parts or not path.parts or str(path) != member.name:
            raise ValueError(f'Unsafe archive path: {member.name}')
        if not (member.isfile() or member.isdir()):
            raise ValueError(f'Unsupported archive entry: {member.name}')
        if member.name in names:
            raise ValueError(f'Duplicate archive entry: {member.name}')
        names.add(member.name)
        roots.add(path.parts[0])
        if member.isfile():
            files.add(str(path.relative_to(path.parts[0])))
    if len(roots) != 1:
        raise ValueError('Expected one top-level distribution directory')
    missing = REQUIRED - files
    if missing:
        raise ValueError('Missing required files: ' + ', '.join(sorted(missing)))
    if expected is not None and (expected != files or len(names) != len(files)):
        raise ValueError('Archive differs from the release file list')
    return roots.pop()


def write_archive(root, target, version, files):
    # Request only the selected blobs. Neither ignored files nor unstaged
    # changes to tracked paths are read from the working directory.
    with tarfile.open(target, 'w:gz') as archive:
        if (root / '.git').exists():
            with subprocess.Popen(['git', 'cat-file', '--batch'], cwd=root,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as git:
                for name, (oid, mode) in files.items():
                    git.stdin.write((oid + '\n').encode())
                    git.stdin.flush()
                    digest, kind, size = git.stdout.readline().decode().split()
                    if digest != oid or kind != 'blob':
                        raise ValueError(f'Unexpected Git object for {name}')
                    entry = tarfile.TarInfo(f'open-parsec-{version}/{name}')
                    entry.size, entry.mode = int(size), mode
                    archive.addfile(entry, git.stdout)
                    if git.stdout.read(1) != b'\n':
                        raise ValueError(f'Truncated Git object for {name}')
                git.stdin.close()
                if git.wait():
                    raise ValueError('Failed to read release sources')
            local = BINARIES
        else:
            local = REQUIRED
        for name in sorted(local):
            path = root / name
            if not path.is_file() or path.resolve() != path.absolute():
                raise ValueError(f'Expected a regular file: {name}')
            if name in BINARIES and not path.stat().st_mode & 0o111:
                raise ValueError(f'Build the executable first: {name}')
            archive.add(path, f'open-parsec-{version}/{name}', recursive=False)


def checksum(archive):
    with archive.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() + '  ' + archive.name + '\n'


def verify(archive, version, expected):
    if archive.with_suffix('.gz.sha256').read_text() != checksum(archive):
        raise ValueError('Archive checksum mismatch')
    with tarfile.open(archive, 'r:gz') as stream:
        directory = validate_members(stream.getmembers(), expected)
    if directory != 'open-parsec-' + version:
        raise ValueError('Archive version mismatch')
    print(f'OK: SHA-256, version and {len(expected)} files verified ({archive.name})')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--build', action='store_true')
    action.add_argument('--version', action='store_true')
    parser.add_argument('label', nargs='?')
    args = parser.parse_args()
    if args.version:
        print(release_version())
        return
    version = args.label or release_version()
    files = sources(ROOT, version)
    target = ROOT / 'dist' / f'open-parsec-{version}-linux-x86_64.tar.gz'
    if args.build:
        target.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            archive = Path(tmp) / target.name
            write_archive(ROOT, archive, version, files)
            digest = archive.with_suffix('.gz.sha256')
            digest.write_text(checksum(archive))
            verify(archive, version, files.keys() | BINARIES)
            archive.replace(target)
            digest.replace(target.with_suffix('.gz.sha256'))
    else:
        verify(target, version, files.keys() | BINARIES)


if __name__ == '__main__':
    main()
