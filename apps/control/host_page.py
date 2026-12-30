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


def streaming_access(ui, live, config, dirty=False):
    """One next step for the wizard, dashboard, Screens and title bar."""
    def state(phase, *issues):
        return dict(phase=phase, issues=list(issues))

    if not ui['loaded']:
        return state('loading')
    if not ui['available'] or ui['step'] in ('install', 'configure', 'removed'):
        return state('setup', _('Finish host setup.'))
    health = ui['health']
    if health.get('kind') == 'missing' or health.get('files') is False:
        return state('setup', _('Check the host installation.'))
    if ui['step'] == 'login' or (not live['online'] and
            (health.get('signed_in') is False or health.get('sealed') is False)):
        return state('login', _('Sign in to Parsec.'))
    if live['policyMismatch']:
        return state('restart', _('Restart the host to apply capture and approval settings.'))
    issues = []
    if ui.get('healthFailed'):
        issues.append(_('Check the host installation.'))
    if live['online'] and live['signaling'] and live['signaling'] != 'online':
        issues.append(_('Waiting for a connection to Parsec.'))
    if not config.get('portal_capture'):
        if not live['online']:
            return state('start', _('Start hosting.'))
        if health.get('outputs') == 0:
            issues.append(_('Enable a display.'))
        if health.get('input') is False:
            issues.append(_('Check the uinput device for remote input.'))
        return state('direct', *issues)

    if ui.get('restoring'):
        return state('restoring')
    if ui['sharing']:
        request = ui['requested']
        if request.get('input') and not ui['remoteInput']:
            issues.append(_('Grant keyboard and mouse access.'))
        if request.get('audio') and (not ui['sharedAudio'] or health.get('audio') is False):
            issues.append(_('Check desktop audio access.'))
        if request.get('clipboard') and not ui['sharedClipboard']:
            issues.append(_('Grant text clipboard access.'))
        if (request.get('remember') or (ui['standard'] and ui['background'])) and not ui['remembered']:
            issues.append(_('Sharing permission is temporary. The desktop may ask again.'))
        if ui['standard'] and ui['background'] and health.get('saved') is False:
            issues.append(_('Save your sign-in to host at login.'))
        return state('sharing', *issues)
    if dirty:
        return state('pending', _('Apply or discard your changes first.'))
    if 'portal-capture' not in ui['features'] or health.get('portal') is False:
        return state('unavailable', _('The screen sharing portal is unavailable.'))
    if ui['choices']:
        return state('confirm', _('Confirm which monitors to share.'))
    if not live['online']:
        return state('request', _('Start hosting and choose screens.'))
    if ui['remembered']:
        return state('request', _('Resume screen sharing.'), *issues)
    return state('request', _('Grant screen sharing access.'), *issues)


def readiness(ui, live, config, dirty=False):
    """Use one status for the window, setup, dashboard and tray.

    A desktop permission belongs to the local session. Losing signaling
    does not revoke it or end an existing media path.
    """
    access = streaming_access(ui, live, config, dirty)
    phase = access['phase']
    guests = live.get('guests', [])
    clients = [g for g in guests if g.get('connected')]
    missing = (phase == 'sharing' and any((
        ui['requested'].get('input') and not ui['remoteInput'],
        ui['requested'].get('audio') and not ui['sharedAudio'],
        ui['requested'].get('clipboard') and not ui['sharedClipboard'],
    )))
    permission = (missing or phase == 'confirm' or
                  (phase == 'request' and not ui['remembered'] and not ui.get('paused') and
                   (live['online'] or ui['step'] in ('start', 'verify'))))
    signal = live.get('signaling')
    offline = signal in ('offline', 'connecting')

    def result(title, badge='connecting', action=''):
        return dict(access, headline=title, badge=badge, action=action,
                    permission=permission, count=len(clients))

    if live.get('pending'):
        return result(_('Connection request'), 'connecting', 'home')
    if clients:
        if offline:
            return result(_('Streaming · reconnecting to Parsec'), 'active', 'sessions')
        if len(clients) == 1:
            name = ' '.join(str(clients[0].get('name') or '').split())[:36]
            name = name.translate(str.maketrans('<>&', '‹›＆'))
            return result(_('Connected') + (' · ' + name if name else ''), 'active', 'sessions')
        return result(_('{} active sessions').format(len(clients)), 'active', 'sessions')
    if ui.get('needsReview'):
        return result(_('Review recovered settings'), 'offline', 'access')
    if phase in ('setup', 'login', 'loading'):
        return result({'setup': _('Host setup'), 'login': _('Sign in to Parsec'),
                       'loading': _('Starting…')}[phase], 'offline', 'host')
    if phase == 'restart':
        return result(_('Restart required'), action='restart')
    if phase == 'restoring':
        return result(_('Waiting for displays…') if ui.get('waitingDisplays') else _('Restoring screen access…'))
    if not live['online']:
        return result(_('Hosting stopped'), 'offline', 'start')
    if offline:
        return result(_('Connecting to Parsec…') if signal == 'connecting' else _('Parsec offline'),
                      'connecting' if signal == 'connecting' else 'offline', 'diagnostics')
    if phase == 'confirm':
        return result(_('Confirm monitors'), action='share')
    if phase == 'request':
        if ui["remembered"]:
            return result(_('Sharing paused'), action='share')
        return result(_('Choose a screen to share'), action='share')
    if phase == 'pending':
        return result(_('Unapplied changes'))
    if phase == 'unavailable':
        return result(_('Screen sharing unavailable'), action='diagnostics')
    if missing:
        return result(_('Check access'), action='share')
    if ui.get('healthFailed') or (phase == 'direct' and access['issues']):
        return result(_('Check host'), action='diagnostics')
    if guests:
        return result(_('Connecting…'))
    return result(_('Ready to stream'), 'idle', 'share' if phase == 'sharing' else 'access')
