#!/bin/sh
set -eu

account=refragmented-input
worker_dir=/usr/local/libexec/refragmented
worker_file="$worker_dir/input-worker.py"
rule=/etc/udev/rules.d/99-refragmented-worker-uinput.rules
module=/etc/modules-load.d/refragmented-uinput.conf
sudoers_file=/etc/sudoers.d/refragmented-worker
# Broad passwordless rule installed by some older releases; always removed.
legacy_sudoers_file=/etc/sudoers.d/refragmented

show_help() {
    cat <<EOF
Usage: sudo sh $(basename "$0") [OPTION]

Manage the isolated Wayland evdev/uinput input worker for Re-Fragmented.

Options:
  --install               Create the dedicated '$account' system user, configure
                          udev/uinput permissions, and install the focus-locked
                          input worker script (password required at each launch).
  --install-passwordless  Same as --install, plus prompt to configure a scoped
                          sudoers rule ($sudoers_file) allowing the invoking
                          user to launch only this worker without a password.
  --reinstall             Uninstall the existing worker/rules/account and run a
                          clean --install. If the passwordless rule was set up,
                          it is offered again.
  --reinstall-passwordless
                          Uninstall the existing worker/rules/account and run a
                          clean --install-passwordless.
  --remove-passwordless   Remove only the scoped sudoers rule (and any legacy
                          /etc/sudoers.d/refragmented rule). The worker stays
                          installed; sudo asks for your password at each launch.
  --uninstall             Remove the input worker script, udev/module rules,
                          optional scoped sudoers rule (and any legacy
                          /etc/sudoers.d/refragmented rule), and the
                          '$account' user/group.
  -h, --help              Show this help message and exit.
EOF
}

require_root() {
    if [ "$(id -u)" -ne 0 ]; then
        echo "Run this command with sudo (e.g., sudo sh $(basename "$0") $1)." >&2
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

configure_passwordless_sudo() {
    target_user="${SUDO_USER:-}"
    if [ -z "$target_user" ] || [ "$target_user" = root ]; then
        echo 'Unable to determine non-root desktop user from SUDO_USER; skipping passwordless sudoers setup.' >&2
        exit 1
    fi
    # Only plain user names may go into a sudoers rule.
    case "$target_user" in
        *[!A-Za-z0-9._-]*|-*)
            echo "User name '$target_user' contains characters not allowed in a sudoers rule; refusing." >&2
            exit 1
            ;;
    esac
    if ! getent passwd "$target_user" >/dev/null; then
        echo "Target user '$target_user' does not exist; refusing to create sudoers rule." >&2
        exit 1
    fi
    if ! command -v visudo >/dev/null 2>&1; then
        echo 'visudo is required to safely validate sudoers rules; install sudo first.' >&2
        exit 1
    fi

    cat <<EOF

================================================================================
SECURITY NOTICE: Optional Scoped Passwordless Worker Authorization
================================================================================
You requested --install-passwordless for user '$target_user'.

What this changes:
  * Creates '$sudoers_file' allowing '$target_user' to run ONLY:
      /usr/bin/python3 -I -u $worker_file *
    as the restricted '$account' service user without a password prompt.

Protections kept in place:
  * '$target_user' is NOT added to the 'input' group and gets NO direct access
    to /dev/input/* or /dev/uinput.
  * The worker is owned by root (0644), runs with Python isolated mode (-I),
    only emits 8 game keys (I/J/K/L/X/Z/F/M), and refuses capture unless
    the game (Epitaph.exe) is running and focused. Only if you turn on the optional
    --block-real-keys does it also pass your other keyboard keys on, and only
    while the game is focused.

Residual risks to accept:
  * Any process running as '$target_user' can invoke this specific worker command
    without a password prompt. The worker then still works only for '$target_user'
    (it refuses any other caller) AND only while that user's game, its launcher or
    ChaosGate runs: before that it opens no keyboard or mouse, and it stops on its own
    once the game has closed. A program running as '$target_user' could still fake
    the game's process name, so this narrows misuse; it can't rule it out.
  * While the game window is focused and mouse look is on (F8 by default), the
    worker reads raw mouse/keyboard events and injects those 8 game keys.
    Controllers are never opened.
  * If you prefer prompting for your password at each launch, answer 'N' below
    (or run 'sudo sh $(basename "$0") --install' instead).
================================================================================
EOF

    if [ ! -t 0 ]; then
        echo 'No interactive terminal available to confirm security prompt; aborting passwordless setup.' >&2
        exit 1
    fi

    printf "Accept these risks and enable passwordless launch for '%s'? [y/N]: " "$target_user"
    read -r answer
    case "$answer" in
        [yY]|[yY][eE][sS])
            tmp_sudoers=$(mktemp)
            trap 'rm -f -- "$tmp_sudoers"' EXIT HUP INT TERM
            printf '%s ALL=(%s) NOPASSWD: /usr/bin/python3 -I -u %s *\n' \
                "$target_user" "$account" "$worker_file" > "$tmp_sudoers"
            chmod 0440 "$tmp_sudoers"
            if ! visudo -cf "$tmp_sudoers" >/dev/null; then
                echo 'Generated sudoers rule failed visudo validation; aborting.' >&2
                exit 1
            fi
            install -o root -g root -m 0440 "$tmp_sudoers" "$sudoers_file"
            rm -f -- "$tmp_sudoers"
            trap - EXIT HUP INT TERM
            echo "Scoped passwordless sudoers rule installed at $sudoers_file."
            ;;
        *)
            rm -f -- "$sudoers_file"
            echo 'Declined. Standard password-prompted mode remains active.'
            ;;
    esac
}

preflight_install() {
    if ! getent group input >/dev/null; then
        echo 'This installer requires a distribution with an input group for evdev devices.' >&2
        exit 1
    fi
    if ! /usr/bin/python3 -I -c 'import evdev' >/dev/null 2>&1; then
        echo 'Install the distribution-provided python3-evdev package first.' >&2
        exit 1
    fi
    for tool in useradd runuser pgrep udevadm modprobe; do
        if ! command -v "$tool" >/dev/null 2>&1; then
            echo "Required tool '$tool' was not found." >&2
            exit 1
        fi
    done
}

do_install() {
    mode="$1"
    require_root "$mode"
    preflight_install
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
    # Write to a temporary file first, so a failed write never leaves a half-written worker.
    cat <<'EOF' > "$worker_file.tmp"
#!/usr/bin/python3 -I -u
import argparse, os, select, signal, socket, sys, time
# Printed before anything can fail or block, so the companion knows sudo has let the worker start
# and can time the rest of the startup (see WORKER_INIT_TIMEOUT in refragmented-linux.py).
print('REFRAGMENTED_WORKER_STARTED', flush=True)
import evdev
from evdev import InputDevice, UInput, ecodes as e

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument('--sensitivity', type=float, default=1.0)
    p.add_argument('--invert-y', action='store_true')
    p.add_argument('--scroll-zoom', action='store_true')
    p.add_argument('--scroll-step', type=float, default=1.0)
    p.add_argument('--bind', action='append', default=[], metavar='ACTION=CODE[,CODE...]')
    p.add_argument('--block-real-keys', choices=('off', 'mouselook', 'always'), default='off')
    p.add_argument('--camera-keys', choices=('tap', 'hold'), default='tap')
    args = p.parse_args()
    if args.sensitivity <= 0:
        p.error('sensitivity must be positive')
    if not 0 < args.scroll_step <= MAX_SCROLL_STEP:
        p.error('scroll-step must be greater than 0 and at most 10')
    try:
        args.bindings = parse_bindings(args.bind)
    except ValueError as exc:
        p.error(str(exc))
    return args

# Action -> key sent to the game (None: a companion hotkey). Defaults match refragmented-linux.py.
ACTION_OUTPUT = {'capture': None, 'scroll_mode': None,
                 'circle': 'KEY_X', 'cross': 'KEY_Z', 'square': 'KEY_F', 'triangle': 'KEY_M',
                 'l1': 'KEY_Q', 'r1': 'KEY_E', 'l2': 'KEY_1', 'r2': 'KEY_2', 'l3': 'KEY_C', 'r3': 'KEY_V'}
DEFAULT_BINDINGS = {'capture': ['KEY_F8'], 'scroll_mode': ['KEY_F9'], 'circle': ['BTN_LEFT'],
                    'cross': ['BTN_RIGHT', 'KEY_SPACE'], 'square': ['BTN_MIDDLE'], 'triangle': ['KEY_TAB'],
                    'l1': [], 'r1': [], 'l2': [], 'r2': [], 'l3': [], 'r3': []}
MOUSE_BUTTONS = ('BTN_LEFT', 'BTN_RIGHT', 'BTN_MIDDLE', 'BTN_SIDE', 'BTN_EXTRA')
# The game's own keymap keys and the scroll-speed modifiers can never be bound.
RESERVED_CODES = ('KEY_I', 'KEY_J', 'KEY_K', 'KEY_L', 'KEY_X', 'KEY_Z', 'KEY_F', 'KEY_M',
                  'KEY_W', 'KEY_A', 'KEY_S', 'KEY_D', 'KEY_F2', 'KEY_F12', 'KEY_ENTER', 'KEY_KPENTER',
                  'KEY_Q', 'KEY_E', 'KEY_1', 'KEY_2', 'KEY_C', 'KEY_V',
                  'KEY_UP', 'KEY_DOWN', 'KEY_LEFT', 'KEY_RIGHT', 'KEY_BACKSPACE', 'KEY_LEFTALT', 'KEY_F1',
                  'KEY_ESC', 'KEY_SYSRQ',
                  'KEY_LEFTSHIFT', 'KEY_RIGHTSHIFT', 'KEY_LEFTCTRL', 'KEY_RIGHTCTRL')

# The helper toggles (capture, scroll_mode) only on keys nobody types text with: this program reads
# every keyboard, and whoever starts it sees when a toggle changes. Keep in step with TOGGLE_KEYS.
TOGGLE_CODES = tuple(f'KEY_F{n}' for n in range(3, 12)) + ('KEY_INSERT', 'KEY_DELETE', 'KEY_HOME', 'KEY_END',
                                                          'KEY_PAGEUP', 'KEY_PAGEDOWN')

def parse_bindings(specs):
    """Return action -> list of (code, is_mouse), with --bind overrides applied and checked."""
    names = {a: list(v) for a, v in DEFAULT_BINDINGS.items()}
    for spec in specs:
        action, sep, text = spec.partition('=')
        if not sep or action not in ACTION_OUTPUT:
            raise ValueError(f'bad --bind {spec!r}')
        items = [t.strip() for t in text.split(',') if t.strip()]
        if items == ['none'] and ACTION_OUTPUT[action] is not None:
            items = []
        elif not items:
            raise ValueError(f'--bind {action}: no inputs')
        for name in items:
            if not ((name.startswith('KEY_') and name[4:].replace('_', '').isalnum()) or name in MOUSE_BUTTONS):
                raise ValueError(f'--bind {action}: {name!r} is not allowed')
            if not isinstance(getattr(e, name, None), int):
                raise ValueError(f'--bind {action}: unknown code {name!r}')
            if name in RESERVED_CODES:
                raise ValueError(f'--bind {action}: {name} is reserved for the game')
            if ACTION_OUTPUT[action] is None and not name.startswith('KEY_'):
                raise ValueError(f'--bind {action}: must be a keyboard key')
            if ACTION_OUTPUT[action] is None and name not in TOGGLE_CODES:
                raise ValueError(f'--bind {action}: {name} is a typing key; use F3-F11 or a navigation key')
        if len(set(items)) != len(items):
            raise ValueError(f'--bind {action}: repeated input')
        names[action] = items
    seen = {}
    for action, items in names.items():
        for name in items:
            if name in seen:
                raise ValueError(f'{name} is bound to both {seen[name]} and {action}')
            seen[name] = action
    return {a: [(getattr(e, n), n in MOUSE_BUTTONS) for n in items] for a, items in names.items()}

# Keep these in step with refragmented-linux.py. The companion reads WORKER_VERSION from the
# installed file and offers a reinstall when it differs from its own.
WORKER_VERSION = '4.23'
SCROLL_NOTCH_HOLD = 0.10   # seconds of I/K hold per notch at sensitivity 1.0 and scroll step 1.0
SCROLL_MAX_HOLD = 0.5      # notches add up to this, so steady scrolling keeps the key held
MIN_SCROLL_STEP = 0.1
MAX_SCROLL_STEP = 10.0
SCROLL_STEP_FACTOR = 1.25  # Shift+F9 faster, Ctrl+F9 slower
# The game turns the camera once per key-press message, so camera keys are tapped, not held.
CAMERA_TAP_HALF = 0.03     # seconds down, then as long up, while movement is pending
CAMERA_MIN_MOVE = 0.05     # every movement taps for at least this long, so small nudges count
CAMERA_HOLD_GRACE = 0.04   # --camera-keys hold: release only after 40 ms without pending movement
FOCUS_LOSS_GRACE = 0.3     # mouse look ends only after the game has been unfocused this long
FOCUS_STALE = 1.0          # focus is lost when the helper hasn't confirmed it for this long (fail closed)

# --block-real-keys: real presses of these keys never reach the game; the worker's own do.
BLOCKED_CODES = (e.KEY_I, e.KEY_J, e.KEY_K, e.KEY_L, e.KEY_X, e.KEY_Z, e.KEY_F, e.KEY_M)
VIRTUAL_NAMES = ('refragmented-virtual-input', 'refragmented-keyboard-passthrough')

def is_gamepad(keys):
    # Controllers are never opened, read or grabbed, so they keep working alongside the helper.
    return any(c in keys for c in (e.BTN_GAMEPAD, e.BTN_JOYSTICK, e.BTN_THUMBL, e.BTN_TRIGGER_HAPPY1))

def is_keyboard(dev):
    caps = dev.capabilities(); keys = caps.get(e.EV_KEY, []); rel = caps.get(e.EV_REL, [])
    if e.REL_X in rel or e.REL_Y in rel or is_gamepad(keys): return False
    return e.KEY_A in keys and e.KEY_SPACE in keys

def is_mouse(dev):
    caps = dev.capabilities(); rel = caps.get(e.EV_REL, []); keys = caps.get(e.EV_KEY, [])
    return e.REL_X in rel and e.REL_Y in rel and e.BTN_LEFT in keys and not is_gamepad(keys)

# Only the registered user, and only while that user's game runs: the worker opens no keyboard or
# mouse until it sees the game (or its launcher, or ChaosGate) running as the user who started it
# through sudo, and stops on its own after the game closes. Keep GAME_PROGRAMS in step with
# GAME_EXES, LAUNCHER_EXES and CHAOSGATE_EXES in refragmented-linux.py.
ALLOWED_UID_FILE = '/usr/local/libexec/refragmented/allowed-uid'
GAME_PROGRAMS = frozenset(('epitaph.exe', 're-fragment.exe', 'epitaph launcher.exe', 're-fragment launcher.exe',
                           'chaosgate.exe', 'chaosgate launcher.exe'))
GAME_CHECK_EVERY = 2.0     # seconds between looks for the game
GAME_WAIT_FIRST = 600.0    # stop if the game hasn't started within 10 minutes
GAME_GONE_EXIT = 20.0      # stop this long after the game has closed

def caller_uid():
    """The user who started the worker through sudo, checked against the user registered at install."""
    text = os.environ.get('SUDO_UID', '')
    if not text.isdigit():
        print('The worker only starts through sudo, for the user it was installed for.', file=sys.stderr, flush=True)
        sys.exit(1)
    uid = int(text)
    try:
        with open(ALLOWED_UID_FILE) as handle:
            allowed = {int(x) for x in handle.read().split() if x.isdigit()}
    except FileNotFoundError:
        allowed = None  # installed by an older release: any sudo user the rules allow
    except (OSError, ValueError):
        allowed = set()
    if allowed is not None and uid not in allowed:
        print('This worker is registered for another user; reinstall it as yourself (sudo sh wayland-worker.sh '
              '--reinstall).', file=sys.stderr, flush=True)
        sys.exit(1)
    return uid

def game_running(uid):
    """True while the game, its launcher or ChaosGate runs as uid (seen through /proc)."""
    try:
        entries = os.listdir('/proc')
    except OSError:
        return False
    for pid in entries:
        if not pid.isdigit():
            continue
        try:
            if os.stat(f'/proc/{pid}').st_uid != uid:
                continue
            with open(f'/proc/{pid}/cmdline', 'rb') as handle:
                args = handle.read(4096).split(b'\0')
        except OSError:
            continue
        for arg in args[:4]:
            name = arg.decode('utf-8', 'replace').replace('\\', '/').rsplit('/', 1)[-1].strip().lower()
            if name in GAME_PROGRAMS:
                return True
    return False

def single_instance():
    """Hold the one-worker lock (an abstract socket, gone with the process), or exit.

    Only one worker may read the keyboards at a time, so a second copy can't be started alongside
    the helper's to watch other keys."""
    lock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        lock.bind('\0refragmented-input-worker')
    except OSError:
        print('Another ReFragmented input worker is already running; only one can run at a time.',
              file=sys.stderr, flush=True)
        sys.exit(1)
    return lock

def main():
    args = parse_args()
    uid = caller_uid()
    lock = single_instance()
    scroll_zoom = args.scroll_zoom
    scroll_step = args.scroll_step
    modifiers = set()
    key_actions = {}; button_actions = {}
    for action, inputs in args.bindings.items():
        for code, is_button in inputs:
            (button_actions if is_button else key_actions)[code] = action
    action_output = {a: getattr(e, o) for a, o in ACTION_OUTPUT.items() if o}
    os.set_blocking(sys.stdin.fileno(), False)
    ui = UInput({e.EV_KEY: [e.KEY_I, e.KEY_J, e.KEY_K, e.KEY_L, e.KEY_X, e.KEY_Z, e.KEY_F, e.KEY_M,
                            e.KEY_Q, e.KEY_E, e.KEY_1, e.KEY_2, e.KEY_C, e.KEY_V]},
                name='refragmented-virtual-input')
    # With --block-real-keys, keyboards are grabbed while blocking is active, and every key except
    # BLOCKED_CODES is passed on through this device, so typing keeps working.
    block_mode = args.block_real_keys
    passthrough = None
    if block_mode != 'off':
        passthrough = UInput({e.EV_KEY: [c for c in range(e.KEY_ESC, e.KEY_MICMUTE + 1) if c not in BLOCKED_CODES]},
                             name='refragmented-keyboard-passthrough')
    # Every held input is tracked with the device it came from, so two keyboards or mice holding
    # the same key or button never release each other's press, and unplugging a device releases
    # exactly what it was holding. passed_down: key code -> paths of grabbed keyboards holding it.
    grabbed_kbds = set(); passed_down = {}

    keyboards = {}; mice = {}; grabbed_mice = set()
    captured = False; game_focused = False; pressed_keys = set(); sources = {a: set() for a in action_output}
    focus_lost_at = 0.; focus_confirmed_at = 0.
    tap_key = [None, None]; tap_down = [False, False]; tap_next = [0., 0.]
    rem = [0., 0.]; last_heartbeat = time.monotonic(); last_tick = last_heartbeat; last_scan = 0.
    stdin_buf = b''; running = True
    started_at = last_heartbeat; game_checked = 0.; game_seen_at = None; game_now = False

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

    def set_source(action, source, down):
        # An action's game key stays down while any of its inputs is held.
        if down and not game_focused: return
        if down: sources[action].add(source)
        else: sources[action].discard(source)
        send_key(action_output[action], bool(sources[action]))

    def forget_device(path):
        """Release everything a device that is gone (or no longer read) was holding."""
        for name in [m for m in modifiers if m[1] == path]: modifiers.discard(name)
        for action, held in sources.items():
            mine = {src for src in held if src[0] == path}
            if mine:
                held -= mine
                send_key(action_output[action], bool(held))
        if passthrough is not None:
            released = []
            for code, paths in list(passed_down.items()):
                paths.discard(path)
                if not paths:
                    del passed_down[code]; passthrough.write(e.EV_KEY, code, 0); released.append(code)
            if released: passthrough.syn()

    def drop_device(kind, path):
        dev = (keyboards if kind == 'kbd' else mice).pop(path, None)
        if dev is not None:
            try: dev.close()
            except OSError: pass
        forget_device(path)
        if kind == 'kbd':
            grabbed_kbds.discard(path)
            if not keyboards and captured: set_capture(False)
        elif path in grabbed_mice:
            grabbed_mice.discard(path)
            if not grabbed_mice and captured: set_capture(False)

    def release_all():
        for code in list(pressed_keys): ui.write(e.EV_KEY, code, 0)
        if pressed_keys: ui.syn()
        pressed_keys.clear(); rem[0] = 0.; rem[1] = 0.
        for held in sources.values(): held.clear()
        tap_key[:] = [None, None]; tap_down[:] = [False, False]; tap_next[:] = [0., 0.]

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

    def suspend_mice():
        # Focus lost: the mouse goes back to the desktop at once, mouse look stays armed.
        for path in list(grabbed_mice):
            dev = mice.get(path)
            if dev:
                try: dev.ungrab()
                except OSError: pass
        grabbed_mice.clear()

    def resume_mice():
        for path, dev in list(mice.items()):
            try: dev.grab(); grabbed_mice.add(path)
            except OSError: pass
        if not grabbed_mice: set_capture(False)

    def scan_devices():
        known = set(keyboards.keys()) | set(mice.keys())
        present = set(evdev.list_devices())
        for path in known - present:  # unplugged without a read error (yet)
            drop_device('kbd' if path in keyboards else 'mouse', path)
        for path in present:
            if path in known: continue
            try:
                dev = InputDevice(path)
                if dev.name in VIRTUAL_NAMES: dev.close(); continue
                if is_keyboard(dev): keyboards[path] = dev
                elif is_mouse(dev): mice[path] = dev
                else: dev.close()
            except OSError: pass

    def release_passthrough():
        for code in list(passed_down): passthrough.write(e.EV_KEY, code, 0)
        if passed_down: passthrough.syn()
        passed_down.clear()

    def update_keyboard_grabs():
        if passthrough is None: return
        want = game_focused and (block_mode == 'always' or captured)
        if want:
            for path, dev in list(keyboards.items()):
                if path in grabbed_kbds: continue
                try:
                    # Wait until no key is held, so no press is left without its release.
                    if dev.active_keys(): continue
                    dev.grab(); grabbed_kbds.add(path)
                except OSError: pass
        elif grabbed_kbds:
            release_passthrough()
            for path in list(grabbed_kbds):
                dev = keyboards.get(path)
                if dev:
                    try: dev.ungrab()
                    except OSError: pass
            grabbed_kbds.clear()

    def pass_through(ev, path):
        # The virtual key is down while any grabbed keyboard holds it.
        if ev.code in BLOCKED_CODES: return
        holders = passed_down.get(ev.code, set())
        if ev.value == 1:
            if not holders: passthrough.write(e.EV_KEY, ev.code, 1); passthrough.syn()
            passed_down[ev.code] = holders | {path}
        elif ev.value == 0:
            if path not in holders: return
            holders = holders - {path}
            if holders: passed_down[ev.code] = holders
            else:
                passed_down.pop(ev.code, None); passthrough.write(e.EV_KEY, ev.code, 0); passthrough.syn()
        elif path in holders:  # autorepeat
            passthrough.write(e.EV_KEY, ev.code, 2); passthrough.syn()

    scan_devices()
    print('REFRAGMENTED_INPUT_READY', flush=True)

    try:
        while running:
            now = time.monotonic()
            if now - game_checked >= GAME_CHECK_EVERY:
                game_checked = now
                was = game_now
                game_now = game_running(uid)
                if game_now:
                    game_seen_at = now
                    if not was: print('Game found: input devices opened', flush=True)
                else:
                    if was:
                        # Not running any more: nothing is read or sent until it is back.
                        game_focused = False; focus_lost_at = now
                        release_all(); suspend_mice(); set_capture(False)
                        for path in list(keyboards): drop_device('kbd', path)
                        for path in list(mice): drop_device('mouse', path)
                        print('Game closed: input devices released', flush=True)
                    if game_seen_at is not None and now - game_seen_at >= GAME_GONE_EXIT:
                        print('The game has closed; the worker stops.', flush=True); break
                    if game_seen_at is None and now - started_at >= GAME_WAIT_FIRST:
                        print('The game did not start within 10 minutes; the worker stops.', flush=True); break
            if game_now and now - last_scan >= 1.5: scan_devices(); last_scan = now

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
                            if line == b'FOCUS:1' and game_now:
                                focus_confirmed_at = now
                                if not game_focused:
                                    game_focused = True
                                    if captured: resume_mice()
                            elif line == b'FOCUS:0' and game_focused:
                                # Keys and grabs are released at once; mouse look itself ends only if
                                # focus stays away for FOCUS_LOSS_GRACE (a brief flicker is ignored).
                                game_focused = False; focus_lost_at = now
                                release_all(); suspend_mice()
                    except BlockingIOError: pass
                    except OSError: running = False; break
                    continue

                kind, path, dev = fd_map[fd]
                try:
                    for ev in dev.read():
                        if kind == 'kbd' and ev.type == e.EV_KEY:
                            if path in grabbed_kbds: pass_through(ev, path)
                            if ev.code in (e.KEY_LEFTSHIFT, e.KEY_RIGHTSHIFT, e.KEY_LEFTCTRL, e.KEY_RIGHTCTRL):
                                name = 'shift' if ev.code in (e.KEY_LEFTSHIFT, e.KEY_RIGHTSHIFT) else 'ctrl'
                                if ev.value: modifiers.add((name, path, ev.code))
                                else: modifiers.discard((name, path, ev.code))
                            shift = any(m[0] == 'shift' for m in modifiers)
                            ctrl = any(m[0] == 'ctrl' for m in modifiers)
                            action = key_actions.get(ev.code)
                            if action == 'scroll_mode' and ev.value == 1 and game_focused and (shift or ctrl):
                                factor = SCROLL_STEP_FACTOR if shift else 1 / SCROLL_STEP_FACTOR
                                scroll_step = round(min(MAX_SCROLL_STEP, max(MIN_SCROLL_STEP, scroll_step * factor)), 2)
                                print(f'REFRAGMENTED_SCROLL_STEP={scroll_step}', flush=True)
                            elif action == 'capture' and ev.value == 1:
                                if game_focused: set_capture(not captured)
                                elif captured: set_capture(False)
                            elif action == 'scroll_mode' and ev.value == 1 and game_focused:
                                scroll_zoom = not scroll_zoom
                                rem[1] = 0.
                                send_key(e.KEY_I, False)
                                send_key(e.KEY_K, False)
                                print(f'Scroll zoom (I/K on wheel): {scroll_zoom}', flush=True)
                            elif action in action_output and ev.value in (0, 1):
                                if ev.value == 0 or (captured and game_focused):
                                    set_source(action, (path, 'key', ev.code), ev.value == 1)
                        elif kind == 'mouse' and captured and game_focused and path in grabbed_mice:
                            if ev.type == e.EV_REL:
                                if ev.code == e.REL_X: dx += ev.value
                                elif ev.code == e.REL_Y: dy += ev.value
                                elif ev.code == e.REL_WHEEL: wheel += ev.value
                            elif ev.type == e.EV_KEY and ev.value in (0, 1):
                                action = button_actions.get(ev.code)
                                if action in action_output:
                                    set_source(action, (path, 'button', ev.code), ev.value == 1)
                except OSError:  # unplugged: release what it held
                    drop_device(kind, path)

            if now - last_heartbeat > 10.: break
            if game_focused and now - focus_confirmed_at > FOCUS_STALE:
                # The helper stopped confirming focus (stalled, stopped, or its X checks hang): the
                # game may no longer be in front, so keys and grabs are released as for FOCUS:0.
                game_focused = False; focus_lost_at = now
                release_all(); suspend_mice()
                print('Game focus not confirmed for a while: input released', flush=True)
            update_keyboard_grabs()

            if captured and game_focused:
                rem[0] = max(-0.12, min(0.12, rem[0] + dx * args.sensitivity * .003))
                if scroll_zoom:
                    hold = SCROLL_NOTCH_HOLD * args.sensitivity * scroll_step
                    rem[1] = max(-SCROLL_MAX_HOLD, min(SCROLL_MAX_HOLD, rem[1] - wheel * hold * (-1 if args.invert_y else 1)))
                else:
                    rem[1] = max(-0.12, min(0.12, rem[1] + dy * args.sensitivity * .003 * (-1 if args.invert_y else 1)))
                decay = dt * 1.0
                for idx, neg, pos in [(0, e.KEY_J, e.KEY_L), (1, e.KEY_I, e.KEY_K)]:
                    v = rem[idx]
                    if v > .001 and tap_key[idx] != pos: v = rem[idx] = max(v, CAMERA_MIN_MOVE)
                    elif v < -.001 and tap_key[idx] != neg: v = rem[idx] = min(v, -CAMERA_MIN_MOVE)
                    wanted = pos if v > .001 else neg if v < -.001 else None
                    if args.camera_keys == 'hold':
                        # Hold the key while movement is pending, through short gaps between
                        # mouse events, like holding it on a keyboard.
                        if wanted is not None:
                            if tap_key[idx] != wanted:
                                for code in (neg, pos):
                                    if code != wanted: send_key(code, False)
                                send_key(wanted, True)
                            tap_key[idx] = wanted; tap_down[idx] = True; tap_next[idx] = now + CAMERA_HOLD_GRACE
                        elif tap_down[idx] and now >= tap_next[idx]:
                            send_key(tap_key[idx], False)
                            tap_key[idx] = None; tap_down[idx] = False
                        rem[idx] = max(0., v - decay) if v > 0 else min(0., v + decay)
                        continue
                    # Let a press that has started last its full CAMERA_TAP_HALF before
                    # stopping or reversing, so the game never sees a cut-short tap.
                    if not (tap_down[idx] and now < tap_next[idx]):
                        if wanted != tap_key[idx]:  # started, stopped or reversed: start the taps over
                            for code in (neg, pos):
                                if code != wanted: send_key(code, False)
                            tap_key[idx] = wanted; tap_down[idx] = False; tap_next[idx] = 0.
                        if wanted is not None and now >= tap_next[idx]:
                            tap_down[idx] = not tap_down[idx]
                            send_key(wanted, tap_down[idx])
                            tap_next[idx] = now + CAMERA_TAP_HALF
                    rem[idx] = max(0., v - decay) if v > 0 else min(0., v + decay)
            elif captured and not game_focused and now - focus_lost_at >= FOCUS_LOSS_GRACE:
                set_capture(False)
    finally:
        set_capture(False)
        game_focused = False
        update_keyboard_grabs()
        if passthrough is not None:
            try: passthrough.close()
            except OSError: pass
        for dev in list(keyboards.values()) + list(mice.values()):
            try: dev.close()
            except OSError: pass
        try: ui.close()
        except OSError: pass
        lock.close()

if __name__ == '__main__':
    main()
EOF
    chown root:root "$worker_file.tmp"
    chmod 0644 "$worker_file.tmp"
    # The one user this worker works for: the one who installed it with sudo.
    if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != root ] && id -u "$SUDO_USER" >/dev/null 2>&1; then
        id -u "$SUDO_USER" > "$worker_dir/allowed-uid.tmp"
        chown root:root "$worker_dir/allowed-uid.tmp"
        chmod 0644 "$worker_dir/allowed-uid.tmp"
        mv -f "$worker_dir/allowed-uid.tmp" "$worker_dir/allowed-uid"
    else
        echo 'Run this with sudo from your own account, so the worker is registered for you.' >&2
        rm -f "$worker_dir/allowed-uid"
    fi
    mv -f -- "$worker_file.tmp" "$worker_file"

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

    rm -f -- "$legacy_sudoers_file"
    if [ "$mode" = '--install-passwordless' ]; then
        configure_passwordless_sudo
    else
        rm -f -- "$sudoers_file"
    fi

    echo 'Wayland worker installed. Run refragmented-linux.py as your normal desktop user.'
}

worker_running() {
    # Match by effective user, real user, or the worker's path, so a worker started through
    # sudo is found however it was launched.
    if getent passwd "$account" >/dev/null; then
        pgrep -u "$account" >/dev/null 2>&1 && return 0
        pgrep -U "$account" >/dev/null 2>&1 && return 0
    fi
    pgrep -f "$worker_file" >/dev/null 2>&1
}

refuse_if_running() {
    if worker_running; then
        echo 'The Wayland worker is running. Quit refragmented-linux.py (or press Ctrl+C in its terminal),' >&2
        echo 'wait a few seconds for the worker to exit, then run this command again. Nothing was changed.' >&2
        exit 1
    fi
}

do_remove_passwordless() {
    require_root '--remove-passwordless'
    removed=0
    for file in "$sudoers_file" "$legacy_sudoers_file"; do
        if [ -e "$file" ] || [ -L "$file" ]; then
            rm -f -- "$file"
            echo "Removed $file."
            removed=1
        fi
    done
    if [ "$removed" -eq 0 ]; then
        echo 'No passwordless sudoers rule was installed; nothing to remove.'
    else
        echo 'The worker now asks for your password at each launch.'
    fi
}

do_uninstall() {
    require_root '--uninstall'

    if getent passwd "$account" >/dev/null; then
        verify_account_safety
    fi
    refuse_if_running

    # Remove the account first: if that fails, nothing else has been changed yet.
    if getent passwd "$account" >/dev/null; then
        if ! userdel "$account"; then
            echo "Could not remove the '$account' account (is a worker still running?). Nothing else was changed." >&2
            exit 1
        fi
    fi
    if getent group "$account" >/dev/null; then
        groupdel "$account" || echo "Warning: could not remove the '$account' group." >&2
    fi
    rm -f -- "$worker_file" "$worker_file.tmp" "$worker_dir/allowed-uid" "$rule" "$module" "$sudoers_file" "$legacy_sudoers_file"
    if [ -d "$worker_dir" ]; then
        rmdir "$worker_dir" || true
    fi

    udevadm control --reload-rules
    udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput
    udevadm settle
    echo 'Wayland worker removed. Existing unrelated input permissions were not modified.'
}

do_reinstall() {
    reinstall_flag="$1"
    require_root "$reinstall_flag"

    # Check requirements first so a failed install never leaves the old worker removed.
    preflight_install
    refuse_if_running

    had_passwordless=0
    if [ -f "$sudoers_file" ]; then
        had_passwordless=1
    fi

    echo 'Uninstalling existing Wayland worker components...'
    do_uninstall

    if [ "$reinstall_flag" = '--reinstall-passwordless' ] || [ "$had_passwordless" -eq 1 ]; then
        echo 'Reinstalling Wayland worker with passwordless sudoers setup...'
        do_install '--install-passwordless'
    else
        echo 'Reinstalling Wayland worker...'
        do_install '--install'
    fi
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
    --install|--install-passwordless)
        if [ "$#" -gt 1 ]; then
            echo "Unexpected argument: $2" >&2
            exit 1
        fi
        do_install "$1"
        ;;
    --reinstall|--reinstall-passwordless)
        if [ "$#" -gt 1 ]; then
            echo "Unexpected argument: $2" >&2
            exit 1
        fi
        do_reinstall "$1"
        ;;
    --remove-passwordless)
        if [ "$#" -gt 1 ]; then
            echo "Unexpected argument: $2" >&2
            exit 1
        fi
        do_remove_passwordless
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
        echo "Run 'sh $(basename "$0") --help' for usage." >&2
        exit 1
        ;;
esac
