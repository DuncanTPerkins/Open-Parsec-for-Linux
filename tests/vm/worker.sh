#!/bin/bash
# Boot the built daemon in RAM. No network, host volumes or device passthrough.
set -euo pipefail
cd "$(dirname "$0")/../.."
kernel=$(realpath "$1")
binary=$(realpath "$2")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/root"/{proc,dev,etc,tmp,run/credentials,run/lowlatd}
cc -O2 -Wall -Wextra -static tests/vm/worker.c -o "$tmp/root/init"
install -m755 "$binary" "$tmp/root/host"
strip "$tmp/root/host"
ldd "$binary" | awk '/=> \// {print $3} /^[[:space:]]*\// {print $1}' | while read -r lib; do
    install -Dm755 "$lib" "$tmp/root$lib"
done
cd "$tmp/root"
printf 'root:x:0:0::/:/bin/sh\ntest:x:1000:1000::/:/bin/sh\n' >etc/passwd
printf 'test:x:1000:\nrender:x:995:\nvideo:x:985:\n' >etc/group
echo KESSEL_SESSION=fixture-secret >run/credentials/session.env
chmod 600 run/credentials/session.env
find . -print0 | cpio --quiet --null --create --owner=0:0 --format=newc | gzip -1 >../boot.gz
cpu=max
accel=tcg
if [[ -w /dev/kvm ]]; then cpu=host; accel=kvm; fi
timeout 90 qemu-system-x86_64 -no-user-config -nodefaults -cpu "$cpu" -machine "accel=$accel" \
    -no-reboot -display none -serial stdio -nic none -m 768M -smp 2 -kernel "$kernel" \
    -initrd ../boot.gz -append 'console=ttyS0 quiet panic=1 rdinit=/init -- open-parsec-test' >../result 2>&1 || { tail -30 ../result; exit 1; }
tail -20 ../result
grep -q 'Worker VM PASSED' ../result
