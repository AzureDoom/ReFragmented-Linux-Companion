#!/bin/sh
set -eu

account=refragmented-input
worker_dir=/usr/local/libexec/refragmented
rule=/etc/udev/rules.d/99-refragmented-worker-uinput.rules
module=/etc/modules-load.d/refragmented-uinput.conf
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if [ "$(id -u)" -ne 0 ]; then
    echo 'Run this installer with sudo after reviewing the source.' >&2
    exit 1
fi
if ! getent group input >/dev/null; then
    echo 'This installer requires a distribution with an input group for evdev devices.' >&2
    exit 1
fi
if ! /usr/bin/python3 -I -c 'import evdev' >/dev/null 2>&1; then
    echo 'Install the distribution-provided python3-evdev package first.' >&2
    exit 1
fi
if ! getent passwd "$account" >/dev/null; then
    useradd --system --user-group --groups input --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$account"
fi
if [ "$(id -u "$account")" -eq 0 ] || [ "$(id -gn "$account")" != "$account" ] || \
   [ "$(getent passwd "$account" | cut -d: -f6)" != /nonexistent ] || \
   [ "$(getent passwd "$account" | cut -d: -f7)" != /usr/sbin/nologin ]; then
    echo 'Existing worker account does not match the expected dedicated service account; refusing to modify it.' >&2
    exit 1
fi
case " $(id -nG "$account") " in
    *' input '*) ;;
    *) echo 'Worker account is missing its input group; ask an administrator to inspect it.' >&2; exit 1 ;;
esac
if pgrep -u "$account" >/dev/null; then
    echo 'Stop the running Wayland worker before installing or updating it.' >&2
    exit 1
fi
install -d -o root -g root -m 0755 "$worker_dir"
install -o root -g root -m 0644 "$source_dir/refragmented-input-worker.py" "$worker_dir/input-worker.py"
printf '%s\n' 'KERNEL=="uinput", SUBSYSTEM=="misc", MODE="0660", GROUP="refragmented-input", OPTIONS+="static_node=uinput"' > "$rule"
chmod 0644 "$rule"
printf '%s\n' uinput > "$module"
chmod 0644 "$module"
if [ ! -c /dev/uinput ]; then
    modprobe uinput
fi
udevadm control --reload-rules
udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput
udevadm settle
if ! runuser -u "$account" -- /usr/bin/python3 -I -c 'import os; raise SystemExit(0 if os.access("/dev/uinput", os.W_OK) else 1)'; then
    echo 'Worker cannot access /dev/uinput. Check conflicting udev rules and see the README.' >&2
    exit 1
fi
echo 'Wayland worker installed. Run refragmented-linux.py as your normal desktop user.'
