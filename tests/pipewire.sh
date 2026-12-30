#!/bin/sh
# Run the audio test executable in an isolated graph with no physical devices.
set -eu
[ "$#" = 1 ] || { echo "Usage: $0 /path/to/lowlat_audio-test-binary" >&2; exit 2; }
exec bwrap --unshare-all --die-with-parent --ro-bind /usr /usr --symlink usr/bin /bin \
    --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /etc /etc \
    --dev /dev --proc /proc --tmpfs /tmp --ro-bind "$1" /audio-test \
    --clearenv --setenv HOME /tmp --setenv PATH /usr/bin \
    --setenv XDG_RUNTIME_DIR /tmp/session --setenv OPEN_PARSEC_TEST_PIPEWIRE /tmp/session \
    /bin/sh -ec '
        mkdir -m700 /tmp/session
        exec dbus-run-session -- sh -ec "
            pipewire >/tmp/pipewire.log 2>&1 &
            sleep 0.3
            wireplumber >/tmp/wp.log 2>&1 &
            sleep 0.5
            pw-cli create-node adapter \"{ factory.name=support.null-audio-sink node.name=TestOutput media.class=Audio/Sink object.linger=true audio.position=[ FL FR ] }\"
            sleep 0.6
            wpctl inspect @DEFAULT_AUDIO_SINK@ | grep -q TestOutput
            /audio-test --ignored isolated_output
        "
    '
