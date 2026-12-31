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


def streaming_access(ui, live, config, dirty=False):
    """One next step for the wizard, dashboard, Screens and title bar."""
    def state(phase, *issues):
        return dict(phase=phase, issues=list(issues))

    if not ui['loaded']:
        return state('loading')
    if (not ui['available'] or ui['step'] in ('install', 'configure', 'removed')
            or config.get('portal_capture') or live.get('portal')):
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
    if not live['online']:
        return state('start', _('Start hosting.'))
    if health.get('outputs') == 0:
        issues.append(_('Enable a display.'))
    if health.get('input') is False:
        issues.append(_('Check the uinput device for remote input.'))
    return state('direct', *issues)


def readiness(ui, live, config, dirty=False):
    """Use one status for the window, setup, dashboard and tray."""
    access = streaming_access(ui, live, config, dirty)
    phase = access['phase']
    guests = live.get('guests', [])
    clients = [g for g in guests if g.get('connected')]
    health = ui['health']
    permission = phase == 'direct' and (health.get('outputs') == 0 or health.get('input') is False)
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
    if phase in ('setup', 'login', 'loading'):
        return result({'setup': _('Host setup'), 'login': _('Sign in to Parsec'),
                       'loading': _('Starting…')}[phase], 'offline', 'host')
    if phase == 'restart':
        return result(_('Restart required'), action='restart')
    if not live['online']:
        return result(_('Hosting stopped'), 'offline', 'start')
    if offline:
        return result(_('Connecting to Parsec…') if signal == 'connecting' else _('Parsec offline'),
                      'connecting' if signal == 'connecting' else 'offline', 'diagnostics')
    if ui.get('healthFailed') or (phase == 'direct' and access['issues']):
        return result(_('Check host'), action='diagnostics')
    if guests:
        return result(_('Connecting…'))
    return result(_('Ready to stream'), 'idle', 'access')
