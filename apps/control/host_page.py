"""Read-only host checks for the setup and maintenance page."""
from i18n import _


def checks(info, connected, companion):
    """None means idle by choice, distinct from an unhealthy service."""
    installed = info['kind'] != 'missing'
    idle = not info['boot'] and info['service'] == 'inactive'
    version = info['version'] or (_('Older installation') if installed else _('Not installed'))
    yield _('Host files'), info['files'], version
    if info.get('sealed') is not None:
        yield _('Saved session'), info['sealed'], _('Encrypted') if info['sealed'] else _('Sign in to save a session')
    yield _('Desktop companion'), companion, _('Connected') if companion else _('Unavailable')
    for key, title in [('service', _('Hosting service')), ('session', _('Session helper'))]:
        state = info[key]
        if state == 'inactive' and idle:
            yield title, None, _('Stopped on demand')
        else:
            yield title, state == 'active', _(state.capitalize())
    yield _('Host connection'), True if connected else None if idle else False, (
        _('Connected') if connected else _('Waiting for start') if idle else _('Unreachable'))
    yield _('Wayland session'), info['wayland'], _('Active') if info['wayland'] else _('Unavailable')
    yield _('Active displays'), info['outputs'] > 0, str(info['outputs'])
    yield _('Desktop audio'), info['audio'], _('Socket available') if info['audio'] else _('Check PipeWire or PulseAudio')
    yield _('Remote input'), info['input'], _('Device present') if info['input'] else _('Check the uinput module')
def standard_checks(info):
    yield _('Host files'), info['files'], info['version']
    yield _('Sign in'), info['signed_in'], (_('Encrypted') if info['saved'] else
                                            _('This run only') if info['signed_in'] else _('Sign in'))
    yield _('Desktop sharing dialog'), info['portal'], _('Available') if info['portal'] else _('Unavailable')
    yield _('Hosting service'), True if info['running'] else None, _('Active') if info['running'] else _('Stopped on demand')
    yield _('Shared screen'), True if info['sharing'] else None, _('Active') if info['sharing'] else _('Choose screen')
