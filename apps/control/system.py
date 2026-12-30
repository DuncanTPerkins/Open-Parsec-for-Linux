"""What the panel reads for the Wi-Fi and update cards. Changes go through openparsec-system."""
import json, re, subprocess, urllib.request
from pathlib import Path

HELPER = Path('/usr/lib/open-parsec/openparsec-system')
if not HELPER.exists():
    HELPER = Path('/usr/local/libexec/openparsec-system')
NET = Path('/sys/class/net')
RELEASES = 'https://api.github.com/repos/DuncanTPerkins/Open-Parsec-for-Linux/releases?per_page=30'
TAG = re.compile(r'v(\d{1,4}(?:\.\d{1,4}){2}-\d{1,4})')


def output(*argv):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def wifi_power_saving():
    """True or False for the Wi-Fi link in use, None without one or when it does not say."""
    states = set()
    for path in NET.glob('*'):
        try:
            if (path / 'wireless').is_dir() and (path / 'operstate').read_text().strip() == 'up':
                states.add(output('iw', 'dev', path.name, 'get', 'power_save').rpartition(' ')[2])
        except OSError:
            continue
    return True if 'on' in states else False if 'off' in states else None


def installed():
    """The package's version, empty when pacman did not install it."""
    return output('pacman', '-Q', 'open-parsec').rpartition(' ')[2]


def versions(releases):
    """Versions that can be installed: published, with a package and its checksum."""
    for release in releases:
        match = TAG.fullmatch(release.get('tag_name') or '')
        name = match and f'open-parsec-{match[1]}-x86_64.pkg.tar.zst'
        if match and not release.get('draft') and any(
                asset.get('name') == name and asset.get('digest') for asset in release.get('assets', [])):
            yield match[1]


def latest():
    """The newest version on GitHub that is newer than this one, or None."""
    request = urllib.request.Request(RELEASES, headers={'User-Agent': 'open-parsec'})
    with urllib.request.urlopen(request, timeout=15) as reply:
        found = list(versions(json.load(reply)))
    if not found:
        raise ValueError('no packages found')
    best = installed()
    for version in found:
        if int(output('vercmp', version, best) or 0) > 0:
            best = version
    return best if best != installed() else None
