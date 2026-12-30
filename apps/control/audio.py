"""Per-application streaming audio.

The host can only capture one output device. To stream just the applications a
person picks, we capture a private null sink (the "mix"), move the selected
applications into it, and loop the mix back to the physical output so the desk
still hears it. Nothing here needs privilege: it is all session-scoped
PipeWire/PulseAudio.
"""
import json, os, re, subprocess
from tempfile import NamedTemporaryFile
from pathlib import Path

MIX = "openparsec_mix"
MONITOR = MIX + ".monitor"
# No spaces: pactl splits sink_properties on them.
DESCRIPTION = MIX
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "openparsec-audio.json"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "openparsec" / "audio.json"


def plain(name):
    """An application name without a trailing process id like 'TeamSpeak [3521]'.

    Persisting the id would forget the choice every time the program restarts.
    """
    return re.sub(r"\s*\[\d+\]$", "", str(name).strip()).strip()


def _pactl(*argv):
    # pactl localizes labels such as "Sink Input" unless the locale is fixed.
    try:
        result = subprocess.run(["pactl", *argv], capture_output=True, text=True,
                                env={**os.environ, "LC_ALL": "C"}, timeout=5)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("pactl timed out") from error
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "pactl failed").strip())
    return result.stdout


def _read(path, fallback):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else fallback
    except (OSError, ValueError):
        return fallback


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(value, stream, indent=2)
            stream.flush()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def selected():
    value = _read(CONFIG, {})
    apps = value.get("apps")
    return [name for name in apps if isinstance(name, str)] if isinstance(apps, list) else []


def set_selected(names):
    value = _read(CONFIG, {})
    value["apps"] = sorted(set(names))
    _write(CONFIG, value)


def _default_sink():
    return _pactl("get-default-sink").strip()


def _sink_index(name):
    for line in _pactl("list", "short", "sinks").splitlines():
        fields = line.split("\t")
        if len(fields) > 1 and fields[1] == name:
            return fields[0]
    return None


def mix_index():
    """The mix sink's current index, or None when it is not loaded."""
    return _sink_index(MIX)


def _sink_exists():
    return _sink_index(MIX) is not None


def _held():
    return _read(RUNTIME, {})


def _modules_matching(kind):
    """Ids of our own modules, found by what they were created with."""
    ids = []
    for line in _pactl("list", "short", "modules").splitlines():
        fields = line.split("\t")
        if len(fields) >= 2 and fields[1] == kind:
            args = fields[2] if len(fields) > 2 else ""
            if ("sink_name=" + MIX) in args.split() or ("source=" + MONITOR) in args.split():
                ids.append(fields[0])
    return ids


def apps():
    """(id, application name, sink id) for every playback stream that names itself."""
    found = []
    for block in _pactl("list", "sink-inputs").split("\n\n"):
        ident = name = sink = None
        for line in block.splitlines():
            line = line.strip()
            if line.startswith("Sink Input #"):
                ident = line.split("#", 1)[1].strip()
            elif line.startswith("application.name = "):
                name = line.split("=", 1)[1].strip().strip('"')
            elif line.startswith("Sink: "):
                sink = line.split(":", 1)[1].strip()
        if ident and name:
            found.append((ident, name, sink))
    return found


def apply():
    """Move selected applications into the mix, and unselected ones back out.

    A stream on some other output is left alone rather than pulled to the
    default: only the mix and the physical target are this module's business.
    """
    chosen = set(selected())
    target = _held().get("target") or _default_sink()
    mix = _sink_index(MIX)
    if mix is None:
        return
    physical = _sink_index(target)
    for ident, name, sink in apps():
        if sink not in (physical, mix):
            continue
        inside = sink == mix
        if plain(name) in chosen:
            if not inside:
                try:
                    _pactl("move-sink-input", ident, MIX)
                except RuntimeError:
                    pass
        elif inside:
            try:
                _pactl("move-sink-input", ident, target)
            except RuntimeError:
                pass


def ensure():
    """Create the mix and its loopback to the physical output, once."""
    held = _held()
    sinks = _modules_matching("module-null-sink")
    loops = _modules_matching("module-loopback")
    target = _default_sink()
    if target == MIX:
        target = held.get("target")
        if not target or target == MIX or not _sink_index(target):
            raise RuntimeError("Select a physical audio output first")
    created = not _sink_exists()
    if created:
        for ident in loops + sinks:
            try:
                _pactl("unload-module", ident)
            except RuntimeError:
                pass
        held = {
            "sink": _pactl(
                "load-module", "module-null-sink",
                "sink_name=" + MIX, "sink_properties=device.description=" + DESCRIPTION,
            ).strip(),
            "loop": None,
            "target": None,
        }
        loops = []
    elif sinks:
        held["sink"] = sinks[0]
    if loops and held.get("target") == target:
        held["loop"] = loops[0]
    else:
        for ident in loops:
            try:
                _pactl("unload-module", ident)
            except RuntimeError:
                pass
        try:
            held["loop"] = _pactl(
                "load-module", "module-loopback",
                "source=" + MONITOR, "sink=" + target, "latency_msec=20",
            ).strip()
        except (RuntimeError, OSError):
            if created:
                _pactl("unload-module", held["sink"])
            raise
        held["target"] = target
    _write(RUNTIME, held)
    apply()
    return held


def teardown():
    """Move applications back to the physical output and remove the mix."""
    held = _held()
    target = held.get("target") or _default_sink()
    mix = _sink_index(MIX)
    if mix is not None:
        for ident, _name, sink in apps():
            if sink == mix:
                try:
                    _pactl("move-sink-input", ident, target)
                except RuntimeError:
                    pass
    # Numeric module IDs can be reused after the sound server restarts.
    for ident in _modules_matching("module-loopback") + _modules_matching("module-null-sink"):
        try:
            _pactl("unload-module", ident)
        except RuntimeError:
            pass
    try:
        RUNTIME.unlink()
    except OSError:
        pass


def toggle(name, on):
    chosen = set(selected())
    if on:
        chosen.add(plain(name))
    else:
        chosen.discard(plain(name))
    set_selected(chosen)
    apply()
