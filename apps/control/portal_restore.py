"""Single-use portal permission. Never expose a token over IPC, in logs or argv."""
import json
import os
from pathlib import Path
import stat
import tempfile

LIMIT = 16384


def _path():
    root = os.environ.get('XDG_CONFIG_HOME')
    base = Path(root) if root and os.path.isabs(root) else Path.home() / '.config'
    return base / 'openparsec' / 'portal-permission.json'


def _safe(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
            and not info.st_mode & 0o077 and 0 < info.st_size <= LIMIT)


def valid_token(token):
    return isinstance(token, str) and bool(token) and '\0' not in token


def remembered():
    try:
        return read() is not None
    except (OSError, ValueError):
        return False


def forget():
    _path().unlink(missing_ok=True)


def read():
    """Inspect the saved scope without consuming a single-use desktop token."""
    path = _path()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as source:
        if not _safe(os.fstat(fd)):
            raise ValueError('Unsafe remembered permission. Forget it and share again.')
        try:
            value = json.loads(source.read(LIMIT + 1))
        except (ValueError, UnicodeError):
            return None
    if (not isinstance(value, dict) or not valid_token(value.get('token'))
            or any(type(value.get(key)) is not bool for key in ('input', 'audio', 'clipboard'))
            or (value['clipboard'] and not value['input'])):
        return None
    outputs = value.get('outputs')
    if outputs is not None and (not isinstance(outputs, list) or len(outputs) > 2
                                or not all(valid_token(key) for key in outputs)
                                or len(set(outputs)) != len(outputs)):
        return None
    return value


def take(expected=None):
    """Consume only the permission selected for this portal request."""
    value = read()
    if value is None or (expected is not None and expected != value['token']):
        return None
    _path().unlink()
    return value


def save(token, enable_input, audio, clipboard, outputs=None):
    if not valid_token(token):
        raise ValueError('The desktop returned an invalid restore token.')
    state = dict(token=token, input=enable_input, audio=audio, clipboard=clipboard)
    if outputs is not None:
        state['outputs'] = outputs
    data = json.dumps(state).encode()
    if len(data) > LIMIT:
        raise ValueError('The desktop returned an invalid restore token.')
    path = _path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    parent = path.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
        raise PermissionError('The remembered permission needs a private configuration folder.')
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.portal-permission.')
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
            output.flush()
            os.fsync(fd)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
