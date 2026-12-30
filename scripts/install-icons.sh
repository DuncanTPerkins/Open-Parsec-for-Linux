#!/bin/sh
# Run from the project root with the destination hicolor directory and desktop ID.
set -eu
icons=$1
app=$2
install -Dm644 apps/control/assets/openparsec.png "$icons/256x256/apps/$app.png"
install -Dm644 apps/control/assets/openparsec.svg "$icons/scalable/apps/$app.svg"
install -Dm644 apps/control/assets/openparsec-symbolic.svg "$icons/symbolic/apps/$app-symbolic.svg"
