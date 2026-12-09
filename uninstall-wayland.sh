#!/bin/sh
set -eu

account=refragmented-input
worker_dir=/usr/local/libexec/refragmented

if [ "$(id -u)" -ne 0 ]; then
    echo 'Run this uninstaller with sudo.' >&2
    exit 1
fi
if getent passwd "$account" >/dev/null; then
    if [ "$(id -u "$account")" -eq 0 ] || [ "$(id -gn "$account")" != "$account" ] || \
       [ "$(getent passwd "$account" | cut -d: -f6)" != /nonexistent ] || \
       [ "$(getent passwd "$account" | cut -d: -f7)" != /usr/sbin/nologin ]; then
        echo 'Unexpected worker account configuration; refusing to remove it.' >&2
        exit 1
    fi
    if pgrep -u "$account" >/dev/null; then
        echo 'Stop the running Wayland worker before uninstalling.' >&2
        exit 1
    fi
fi
rm -f -- "$worker_dir/input-worker.py" /etc/udev/rules.d/99-refragmented-worker-uinput.rules /etc/modules-load.d/refragmented-uinput.conf
if [ -d "$worker_dir" ]; then
    rmdir "$worker_dir" || true
fi
if getent passwd "$account" >/dev/null; then
    userdel "$account"
fi
if getent group "$account" >/dev/null; then
    groupdel "$account"
fi
udevadm control --reload-rules
udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput
udevadm settle
echo 'Wayland worker removed. Existing unrelated input permissions were not modified.'
