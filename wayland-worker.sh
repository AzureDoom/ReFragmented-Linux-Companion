#!/bin/sh
set -eu

account=refragmented-input
worker_dir=/usr/local/libexec/refragmented
worker_file="$worker_dir/input-worker.py"
rule=/etc/udev/rules.d/99-refragmented-worker-uinput.rules
module=/etc/modules-load.d/refragmented-uinput.conf

show_help() {
    cat <<EOF
Usage: sudo ./$(basename "$0") [OPTION]

Manage the isolated Wayland evdev/uinput input worker for Re-Fragmented.

Options:
  --install     Create the dedicated '$account' system user, configure udev/uinput
                permissions, and install the focus-locked input worker script.
  --uninstall   Remove the input worker script, udev/module rules, and the
                '$account' system user and group.
  -h, --help    Show this help message and exit.
EOF
}

require_root() {
    if [ "$(id -u)" -ne 0 ]; then
        echo "Run this command with sudo (e.g., sudo ./$(basename "$0") $1)." >&2
        exit 1
    fi
}

verify_account_safety() {
    if [ "$(id -u "$account")" -eq 0 ] || [ "$(id -gn "$account")" != "$account" ] || \
       [ "$(getent passwd "$account" | cut -d: -f6)" != /nonexistent ] || \
       [ "$(getent passwd "$account" | cut -d: -f7)" != /usr/sbin/nologin ]; then
        echo 'Existing worker account does not match the expected dedicated service account; refusing to modify it.' >&2
        exit 1
    fi
}

do_install() {
    require_root '--install'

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
    verify_account_safety

    case " $(id -nG "$account") " in
        *' input '*) ;;
        *) echo 'Worker account is missing its input group; ask an administrator to inspect it.' >&2; exit 1 ;;
    esac
    if pgrep -u "$account" >/dev/null; then
        echo 'Stop the running Wayland worker before installing or updating it.' >&2
        exit 1
    fi

    install -d -o root -g root -m 0755 "$worker_dir"
    cat <<'EOF' > "$worker_file"
#!/usr/bin/python3 -I -u
import argparse, os, select, signal, sys, time, evdev
from evdev import InputDevice, UInput, ecodes as e

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument('--sensitivity', type=float, default=1.0)
    p.add_argument('--invert-y', action='store_true')
    p.add_argument('--scroll-zoom', action='store_true')
    p.add_argument('--scroll-step', type=float, default=1.0)
    return p.parse_args()

def is_keyboard(dev):
    caps = dev.capabilities(); keys = caps.get(e.EV_KEY, []); rel = caps.get(e.EV_REL, [])
    if e.REL_X in rel or e.REL_Y in rel: return False
    return e.KEY_F8 in keys and e.KEY_A in keys

def is_mouse(dev):
    caps = dev.capabilities(); rel = caps.get(e.EV_REL, []); keys = caps.get(e.EV_KEY, [])
    return e.REL_X in rel and e.REL_Y in rel and e.BTN_LEFT in keys

def main():
    args = parse_args()
    scroll_zoom = args.scroll_zoom
    os.set_blocking(sys.stdin.fileno(), False)
    ui = UInput({e.EV_KEY: [e.KEY_I, e.KEY_J, e.KEY_K, e.KEY_L, e.KEY_X, e.KEY_Z, e.KEY_F, e.KEY_M]},
                name='refragmented-virtual-input')

    keyboards = {}; mice = {}; grabbed_mice = set()
    captured = False; game_focused = False; pressed_keys = set(); z_sources = set()
    rem = [0., 0.]; last_heartbeat = time.monotonic(); last_tick = last_heartbeat; last_scan = 0.
    stdin_buf = b''; running = True

    def stop(*_):
        nonlocal running; running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def send_key(code, down):
        if down and not game_focused: return
        if down and code not in pressed_keys:
            pressed_keys.add(code); ui.write(e.EV_KEY, code, 1); ui.syn()
        elif not down and code in pressed_keys:
            pressed_keys.discard(code); ui.write(e.EV_KEY, code, 0); ui.syn()

    def set_z_source(source, down):
        if down and not game_focused: return
        if down: z_sources.add(source)
        else: z_sources.discard(source)
        send_key(e.KEY_Z, bool(z_sources))

    def release_all():
        for code in list(pressed_keys): ui.write(e.EV_KEY, code, 0)
        if pressed_keys: ui.syn()
        pressed_keys.clear(); z_sources.clear(); rem[0] = 0.; rem[1] = 0.

    def set_capture(state):
        nonlocal captured
        if state and not game_focused:
            print('Mouse look: False (game window not focused)', flush=True); return
        if state == captured: return
        if state:
            if not keyboards or not mice:
                print('Mouse look: False (missing keyboard or mouse)', flush=True); return
            grabbed_any = False
            for path, dev in list(mice.items()):
                try: dev.grab(); grabbed_mice.add(path); grabbed_any = True
                except OSError: pass
            if not grabbed_any:
                print('Mouse look: False (mouse grab failed)', flush=True); return
            captured = True; rem[0] = 0.; rem[1] = 0.
            print('Mouse look: True', flush=True)
        else:
            for path in list(grabbed_mice):
                dev = mice.get(path)
                if dev:
                    try: dev.ungrab()
                    except OSError: pass
            grabbed_mice.clear(); captured = False; release_all()
            print('Mouse look: False', flush=True)

    def scan_devices():
        known = set(keyboards.keys()) | set(mice.keys())
        for path in evdev.list_devices():
            if path in known: continue
            try:
                dev = InputDevice(path)
                if dev.name == 'refragmented-virtual-input': dev.close(); continue
                if is_keyboard(dev): keyboards[path] = dev
                elif is_mouse(dev): mice[path] = dev
                else: dev.close()
            except OSError: pass

    scan_devices()
    print('REFRAGMENTED_INPUT_READY', flush=True)

    try:
        while running:
            now = time.monotonic()
            if now - last_scan >= 1.5: scan_devices(); last_scan = now

            watch = [sys.stdin.fileno()]; fd_map = {}
            for path, dev in list(keyboards.items()): watch.append(dev.fd); fd_map[dev.fd] = ('kbd', path, dev)
            for path, dev in list(mice.items()): watch.append(dev.fd); fd_map[dev.fd] = ('mouse', path, dev)

            rlist, _, _ = select.select(watch, [], [], .01)
            now = time.monotonic()
            dt = max(0., min(0.1, now - last_tick))
            last_tick = now
            dx = 0; dy = 0; wheel = 0

            for fd in rlist:
                if fd == sys.stdin.fileno():
                    try:
                        data = os.read(fd, 1024)
                        if not data: running = False; break
                        last_heartbeat = now; stdin_buf += data
                        while b'\n' in stdin_buf:
                            line, stdin_buf = stdin_buf.split(b'\n', 1)
                            line = line.strip()
                            if line == b'FOCUS:1': game_focused = True
                            elif line == b'FOCUS:0':
                                game_focused = False
                                if captured: set_capture(False)
                                else: release_all()
                    except BlockingIOError: pass
                    except OSError: running = False; break
                    continue

                kind, path, dev = fd_map[fd]
                try:
                    for ev in dev.read():
                        if kind == 'kbd' and ev.type == e.EV_KEY:
                            if ev.code == e.KEY_F8 and ev.value == 1:
                                if game_focused: set_capture(not captured)
                                elif captured: set_capture(False)
                            elif ev.code == e.KEY_F9 and ev.value == 1 and game_focused:
                                scroll_zoom = not scroll_zoom
                                rem[1] = 0.
                                send_key(e.KEY_I, False)
                                send_key(e.KEY_K, False)
                                print(f'Scroll zoom (I/K on wheel): {scroll_zoom}', flush=True)
                            elif captured and game_focused and ev.value in (0, 1):
                                if ev.code == e.KEY_TAB: send_key(e.KEY_M, ev.value == 1)
                                elif ev.code == e.KEY_SPACE: set_z_source('space', ev.value == 1)
                        elif kind == 'mouse' and captured and game_focused and path in grabbed_mice:
                            if ev.type == e.EV_REL:
                                if ev.code == e.REL_X: dx += ev.value
                                elif ev.code == e.REL_Y: dy += ev.value
                                elif ev.code == e.REL_WHEEL: wheel += ev.value
                            elif ev.type == e.EV_KEY and ev.value in (0, 1):
                                if ev.code == e.BTN_RIGHT:
                                    set_z_source('btn_right', ev.value == 1)
                                else:
                                    target = {e.BTN_LEFT: e.KEY_X, e.BTN_MIDDLE: e.KEY_F}.get(ev.code)
                                    if target: send_key(target, ev.value == 1)
                except OSError:
                    try: dev.close()
                    except OSError: pass
                    if kind == 'kbd':
                        keyboards.pop(path, None)
                        if not keyboards and captured: set_capture(False)
                    else:
                        mice.pop(path, None)
                        if path in grabbed_mice:
                            grabbed_mice.discard(path)
                            if not grabbed_mice and captured: set_capture(False)

            if now - last_heartbeat > 10.: break

            if captured and game_focused:
                rem[0] = max(-0.12, min(0.12, rem[0] + dx * args.sensitivity * .003))
                if scroll_zoom:
                    rem[1] = max(-0.12, min(0.12, rem[1] - wheel * .05 * args.scroll_step * (-1 if args.invert_y else 1)))
                else:
                    rem[1] = max(-0.12, min(0.12, rem[1] + dy * args.sensitivity * .003 * (-1 if args.invert_y else 1)))
                decay = dt * 1.0
                for idx, neg, pos in [(0, e.KEY_J, e.KEY_L), (1, e.KEY_I, e.KEY_K)]:
                    v = rem[idx]; send_key(neg, v < -.001); send_key(pos, v > .001)
                    rem[idx] = max(0., v - decay) if v > 0 else min(0., v + decay)
            elif captured and not game_focused:
                set_capture(False)
    finally:
        set_capture(False)
        for dev in list(keyboards.values()) + list(mice.values()):
            try: dev.close()
            except OSError: pass
        ui.close()

if __name__ == '__main__':
    main()
EOF
    chown root:root "$worker_file"
    chmod 0644 "$worker_file"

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
}

do_uninstall() {
    require_root '--uninstall'

    if getent passwd "$account" >/dev/null; then
        verify_account_safety
        if pgrep -u "$account" >/dev/null; then
            echo 'Stop the running Wayland worker before uninstalling.' >&2
            exit 1
        fi
    fi

    rm -f -- "$worker_file" "$rule" "$module"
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
}

case "${1:-}" in
    '')
        show_help
        exit 0
        ;;
    -h|--help)
        if [ "$#" -gt 1 ]; then
            echo "Unexpected argument: $2" >&2
            exit 1
        fi
        show_help
        exit 0
        ;;
    --install)
        if [ "$#" -gt 1 ]; then
            echo "Unexpected argument: $2" >&2
            exit 1
        fi
        do_install
        ;;
    --uninstall)
        if [ "$#" -gt 1 ]; then
            echo "Unexpected argument: $2" >&2
            exit 1
        fi
        do_uninstall
        ;;
    *)
        echo "Unknown option: $1" >&2
        echo "Run './$(basename "$0") --help' for usage." >&2
        exit 1
        ;;
esac
