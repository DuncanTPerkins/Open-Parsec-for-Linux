#!/bin/sh
# Exercise the typed agent and a pre-Describe agent on disposable session buses.
set -eu
cd "$(dirname "$0")/.."
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
export HOME="$temp" XDG_CONFIG_HOME="$temp/config" PYTHONPATH="$PWD/apps/control"
for mode in legacy current; do
    dbus-run-session -- sh -ec '
        python3 -B -c "
import companion, re, sys
if sys.argv[1] == \"legacy\":
    companion.XML = re.sub(r\"<method name=.Describe.>.*?</method>\", \"\", companion.XML, flags=re.S)
    companion.host_setup.VERSION = \"0.2.0-15\"
companion.serve()
" "$1" &
        worker=$!
        trap "kill $worker 2>/dev/null || true" EXIT
        timeout 6 gdbus wait --session io.github.DuncanTPerkins.OpenParsecHost
        python3 -B -c "
import bridge, sys
api = bridge.call(\"describe\")
assert api[\"major\"] == 1
if sys.argv[1] == \"legacy\":
    assert api[\"version\"] == \"0.2.0-15\" and api[\"minor\"] == 0 and not api[\"features\"], api
else:
    assert api[\"minor\"] >= 1 and \"approval\" in api[\"features\"], api
    assert \"require_approval\" in bridge.call(\"setup\", 1)[0]
assert \"require_approval\" not in bridge.call(\"setup\")[0]
print(\"Session bus API\", api[\"major\"], api[\"minor\"], \"passed\")
" "$1"
    ' sh "$mode"
done
