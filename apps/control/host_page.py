"""Read-only host checks for the setup and maintenance page."""
from i18n import _


def checks(info, connected, companion, portal=False):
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
    if portal:
        available = 'portal-capture' in info.get('features', [])
        yield _('Desktop sharing dialog'), available, _('Available') if available else _('Unavailable')
        return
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
def stream_issues(ui, live, config):
    """Only require the capabilities selected for this hosting mode."""
    if not ui['loaded']:
        return []
    if not ui['available'] or ui['step'] in ('install', 'configure', 'removed'):
        return [_('Finish host setup.')]
    health = ui['health']
    issues = []
    if ui.get('healthFailed') or health.get('kind') == 'missing' or health.get('files') is False:
        issues.append(_('Check the host installation.'))
    if ui['step'] == 'login' or (not live['online'] and
            (health.get('signed_in') is False or health.get('sealed') is False)):
        issues.append(_('Sign in to Parsec.'))
    elif not live['online']:
        issues.append(_('Start hosting.'))
    elif live['policyMismatch']:
        issues.append(_('Restart the host to apply capture and approval settings.'))
    elif live['signaling'] and live['signaling'] != 'online':
        issues.append(_('Waiting for a connection to Parsec.'))
    if not config.get('portal_capture'):
        if health.get('outputs') == 0:
            issues.append(_('Enable a display.'))
        if health.get('input') is False:
            issues.append(_('Check the uinput device for remote input.'))
        return issues
    if 'portal-capture' not in ui['features'] or health.get('portal') is False:
        issues.append(_('The screen sharing portal is unavailable.'))
    elif ui['choices']:
        issues.append(_('Confirm which monitors to share.'))
    elif not ui['sharing']:
        issues.append(_('Grant screen sharing access.'))
    request = ui['requested']
    if request.get('input') and not ui['remoteInput']:
        issues.append(_('Grant keyboard and mouse access.'))
    if request.get('audio') and (not ui['sharedAudio'] or health.get('audio') is False):
        issues.append(_('Check desktop audio access.'))
    if request.get('clipboard') and not ui['sharedClipboard']:
        issues.append(_('Grant text clipboard access.'))
    if (request.get('remember') or (ui['standard'] and ui['background'])) and not ui['remembered'] and ui['sharing']:
        issues.append(_('Sharing permission is temporary. The desktop may ask again.'))
    if ui['standard'] and ui['background'] and health.get('saved') is False:
        issues.append(_('Save your sign-in to host at login.'))
    return issues
