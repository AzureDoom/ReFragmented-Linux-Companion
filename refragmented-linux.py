#!/usr/bin/env python3
"""X11 and Wayland (evdev) mouse-to-key camera helper for Re-Fragmented under Wine."""
import argparse, time, sys, os, subprocess, shutil, shlex, threading, select
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--sensitivity',type=float,default=1.0)
p.add_argument('--invert-y',action='store_true')
p.add_argument('--title',default='re-fragment')
p.add_argument('--wine-prefix', type=Path, default=Path.home() / '.wine-refragmented')
p.add_argument('--install-dir', type=Path, help='Override the game installation directory')
p.add_argument('--backend', choices=('auto', 'x11', 'evdev'), default='auto',
               help='Input backend to use (default: auto-detect graphical session)')
p.add_argument('--no-launch', action='store_true', help='Only run the mouse helper')
p.add_argument('--check-only', action='store_true', help='Check installation without launching or opening display/input')
p.add_argument('--no-auto-exit', action='store_true', help='Keep running after the Wine prefix exits')
a=p.parse_args()
if a.sensitivity <= 0: p.error('sensitivity must be positive')

prefix = a.wine_prefix.expanduser().absolute()
install = (a.install_dir or prefix / 'drive_c/Games/Re-Fragmented').expanduser().absolute()
executable = install / 'Re-Fragment Launcher.exe'

def setup_help():
    q = shlex.quote
    candidates = [Path.cwd(), Path(__file__).resolve().parent,
                  Path.home() / 'Downloads/Re-Fragmented',
                  Path.home() / 'Downloads/Client']
    source = next((x for x in candidates if x != install and
                   (x / executable.name).is_file()), None)
    print('\nSetup instructions (run in a terminal):')
    print(f'export WINEPREFIX={q(str(prefix))}')
    print(f'mkdir -p {q(str(install))}')
    if source is not None:
        print(f'cp -rL {q(str(source) + "/.")} {q(str(install) + "/")}')
    else:
        print('# Change this path to the folder containing Re-Fragment Launcher.exe:')
        print('SOURCE="$HOME/Downloads/Re-Fragmented"')
        print(f'cp -rL "$SOURCE/." {q(str(install) + "/")}')
    print('# If this is a new Wine prefix, initialize it with wineboot -u.')
    print('# Retain your working launcher configuration when copying the game.')
    print(f'cd {q(str(install))}')
    print('wine "Re-Fragment Launcher.exe"')
    print('# Once the launcher works, close it and rerun this script.')
    print('The copy command dereferences symlinks; it does not delete the original.\n'
          'If the destination is itself linked, choose a real directory inside drive_c first.')

if not a.no_launch or a.check_only:
    print(f'Checking installation: {install}', flush=True)
    problems = []

    try:
        relative = install.relative_to(prefix / 'drive_c')
        install.resolve().relative_to((prefix / 'drive_c').resolve())
    except ValueError:
        problems.append('Installation must be inside the selected Wine prefix drive_c.')
    for path in (install, *install.parents):
        if path.is_symlink():
            problems.append(f'Linked directory: {path}')
    for path in (executable, install / 'Data/Re-Fragment.exe'):
        if not path.is_file():
            problems.append(f'Missing required file: {path}')
    if install.is_dir():
        for folder, dirs, files in os.walk(install, followlinks=False):
            for name in dirs + files:
                path = Path(folder) / name
                if path.is_symlink():
                    problems.append(f'Linked installation entry: {path}')
    if problems:
        for problem in problems[:15]: print(f'  ERROR: {problem}', file=sys.stderr)
        if len(problems) > 15: print(f'  ... plus {len(problems)-15} more.')
        setup_help()
        sys.exit(1)
    print('Installation check passed.', flush=True)
    if not shutil.which('wine'):
        p.error('Wine not found in PATH. Install Wine first, then rerun this script.')
    if a.check_only:
        sys.exit(0)

def detect_session():
    session = os.environ.get('XDG_SESSION_TYPE', '').lower()
    if session in ('x11', 'wayland'):
        return session
    if os.environ.get('WAYLAND_DISPLAY'):
        return 'wayland'
    if os.environ.get('DISPLAY'):
        return 'x11'
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')
    return 'wayland' if any(path.is_socket() for path in runtime.glob('wayland-*')) else 'x11'


session_type = detect_session()
backend = ('evdev' if session_type == 'wayland' else 'x11') if a.backend == 'auto' else a.backend

wine_exited = threading.Event()
def watch_wine(wine_env, launcher):
    wineserver = shutil.which('wineserver')
    if not wineserver:
        print('Warning: wineserver not found; automatic exit disabled.', file=sys.stderr, flush=True)
        return
    try:
        launcher.wait()
        res = subprocess.run([wineserver, '-w'], env=wine_env)
        if res.returncode == 0:
            wine_exited.set()
        else:
            print(f'Warning: wineserver -w returned {res.returncode}; automatic exit disabled.', file=sys.stderr, flush=True)
    except OSError as exc:
        print(f'Warning: unable to wait for Wine: {exc}; automatic exit disabled.', file=sys.stderr, flush=True)

def start_launcher():
    if a.no_launch:
        return None
    env = os.environ.copy()
    env['WINEPREFIX'] = str(prefix)
    env.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
    try:
        proc = subprocess.Popen(['wine', 'C:\\' + str(install.relative_to(prefix / 'drive_c')).replace('/', '\\') + '\\' + executable.name],
            cwd=install, env=env, start_new_session=True)
    except OSError as exc:
        p.error(f'Unable to start Wine: {exc}')
    print(f'Launcher started (PID {proc.pid}).', flush=True)
    if not a.no_auto_exit:
        threading.Thread(target=watch_wine, args=(env, proc), daemon=True).start()
    return proc


def run_x11():
    try:
        from Xlib import X, XK, display
        from Xlib.ext import xtest
    except ImportError:
        p.error('Python Xlib is missing. On Ubuntu/Debian/Pop!_OS: sudo apt install python3-xlib. Alternatively install python-xlib in a virtual environment.')
    try:
        d = display.Display()
    except Exception as exc:
        p.error(f'Cannot connect to X11: {exc}. Run from your graphical desktop (X11 recommended; Try --backend evdev if running on Wayland.)')
    if not d.has_extension('XTEST'):
        d.close()
        p.error('The X11 server does not support XTEST.')
    if session_type == 'wayland':
        print('Warning: Wayland detected with X11 backend. Mouse capture may require --backend evdev or an X11 session.', flush=True)
    root = d.screen().root
    keys = {k: d.keysym_to_keycode(XK.string_to_keysym(k)) for k in ['i', 'j', 'k', 'l', 'F8', 'Tab', 'space', 'm', 'z', 'x', 'f']}
    held = set(); enabled = False; buttons=0; rem = [0., 0.]
    retry_until = 0.; next_retry = 0.
  
    f8_armed = True; f8_released_at=None
    def key(k, on):
        if on == (k in held): return
        xtest.fake_input(d,X.KeyPress if on else X.KeyRelease,keys[k]); d.sync()
        if on: held.add(k)
        else: held.discard(k)
    def release():
        for k in list(held): key(k,False)
    def focused():
        try:
            w=d.get_input_focus().focus
            while hasattr(w,'get_wm_name') and w.id != root.id:
                name=w.get_wm_name() or ''
                if isinstance(name,bytes): name=name.decode(errors='replace')
                if a.title.lower() in name.lower() and 'launcher' not in name.lower(): return w
                w=w.query_tree().parent
        except Exception: pass
        return None
    def down(k,bitmap):
        n=keys[k]; return bool(bitmap[n//8] & (1<<(n%8)))
    launcher = start_launcher()
    print('X11 backend active. Focus the game and press F8 to toggle mouse look. Left click: Circle, right click: Cross, middle click: Square. Tab: Triangle, Space: Cross. Ctrl+C here exits.', flush=True)
    try:
        while True:
            if wine_exited.is_set():
                print('Wine prefix closed. Exiting helper.', flush=True)
                break
            if launcher is not None:
                launcher.poll()
            w=focused(); bitmap=d.query_keymap(); toggle=down('F8',bitmap)
            now = time.monotonic()
            if toggle:
                f8_released_at=None
                pressed=f8_armed
                f8_armed=False
            else:
                pressed = False
                if f8_released_at is None: f8_released_at=now
                if now-f8_released_at >= 0.25: f8_armed=True
            if not w:
                retry_until=0.
                release()
                if enabled: enabled = False;  d.ungrab_pointer(X.CurrentTime); d.sync()
                buttons = 0
            elif pressed:
                if enabled or retry_until:
                    retry_until=0.
                    release(); buttons=0; d.ungrab_pointer(X.CurrentTime); d.sync(); enabled=False
                    print('Mouse look: False', flush=True)
                else:
                    retry_until=now+3.0
                    next_retry=now
            if w and retry_until and now >= next_retry and f8_armed and not toggle:
                result=w.grab_pointer(False, X.PointerMotionMask|X.ButtonPressMask|X.ButtonReleaseMask,X.GrabModeAsync,X.GrabModeAsync,w,X.NONE,X.CurrentTime)
                if result==X.GrabSuccess:
                    retry_until=0.
                    enabled=True; g=w.get_geometry(); cx=g.width//2; cy=g.height//2; w.warp_pointer(cx,cy); d.sync(); rem=[0.,0.]
                    print('Mouse look: True', flush=True)
                elif result in (X.AlreadyGrabbed, X.GrabFrozen) and now < retry_until:
                    next_retry=now+0.1
                else:
                    retry_until=0.
                    print('Pointer grab failed:',result,flush=True)
                    print('Mouse look: False',flush=True)
            if retry_until and now >= retry_until:
                retry_until=0.
                print('Mouse look: False (capture timed out)', flush=True)

            if w:
                key('m', down('Tab', bitmap))
                key('z', down('space', bitmap) or bool(buttons & 4))
            else:
                buttons = 0
            if enabled and w:
                while d.pending_events():
                    event = d.next_event()
                    if event.type in (X.ButtonPress, X.ButtonRelease):
                        binding = {1: 'x', 2: 'f', 3: 'z'}.get(event.detail)
                        if binding:
                            pressed = event.type == X.ButtonPress
                            if pressed: buttons |= 1 << (event.detail - 1)
                            else: buttons &= ~(1 << (event.detail - 1))
                            key(binding, pressed or (binding == 'z' and down('space', bitmap)))
                q=w.query_pointer(); dx=q.win_x-cx; dy=q.win_y-cy
                if dx or dy: w.warp_pointer(cx,cy); d.sync()
                rem[0]=max(-0.12,min(0.12,rem[0]+dx*a.sensitivity*.003))
                rem[1]=max(-0.12,min(0.12,rem[1]+dy*a.sensitivity*.003*(-1 if a.invert_y else 1)))
                for index, neg, pos in [(0, 'j', 'l'), (1, 'i', 'k')]:
                    v=rem[index]; key(neg,v<-.001); key(pos,v>.001)
                    rem[index]=max(0,v-.01) if v>0 else min(0,v+.01)
            time.sleep(.01)
    except KeyboardInterrupt: pass
    finally:
        release(); d.ungrab_pointer(X.CurrentTime); d.sync(); d.close()

def run_evdev():
    try:
        import evdev
        from evdev import ecodes as e
        from evdev.uinput import UInputError
    except ImportError:
        p.error('python3-evdev is missing. On Ubuntu/Debian/Pop!_OS: sudo apt install python3-evdev')

    try:
        ui = evdev.UInput(
            {e.EV_KEY: [e.KEY_I, e.KEY_J, e.KEY_K, e.KEY_L, e.KEY_M, e.KEY_Z, e.KEY_X, e.KEY_F]},
            name='ReFragmented-Virtual-Keyboard'
        )
    except (OSError, UInputError) as exc:
        p.error(f'Cannot open /dev/uinput: {exc}. Check the Wayland permission setup in the README.')

    devices = {}
    mouse_fds = set()
    keyboard_fds = set()
    grabbed_fds = set()
    keyboard_down = {}
    mouse_down = {}
    held = set()
    enabled = False
    rem = [0.0, 0.0]

    def key(code, on):
        if on == (code in held):
            return
        ui.write(e.EV_KEY, code, 1 if on else 0)
        ui.syn()
        if on:
            held.add(code)
        else:
            held.discard(code)

    def sync_buttons():
        if not enabled:
            return
        key(e.KEY_M, any(e.KEY_TAB in keys for keys in keyboard_down.values()))
        key(e.KEY_X, any(e.BTN_LEFT in keys for keys in mouse_down.values()))
        key(e.KEY_F, any(e.BTN_MIDDLE in keys for keys in mouse_down.values()))
        key(e.KEY_Z, any(e.KEY_SPACE in keys for keys in keyboard_down.values())
            or any(e.BTN_RIGHT in keys for keys in mouse_down.values()))

    def remove_device(fd):
        dev = devices.pop(fd, None)
        mouse_fds.discard(fd)
        keyboard_fds.discard(fd)
        grabbed_fds.discard(fd)
        keyboard_down.pop(fd, None)
        mouse_down.pop(fd, None)
        if dev is not None:
            try:
                dev.close()
            except OSError:
                pass

    def grab_mouse(fd):
        dev = devices.get(fd)
        if dev is None:
            return
        try:
            dev.grab()
        except OSError as exc:
            print(f'Warning: cannot capture {dev.path}: {exc}', file=sys.stderr, flush=True)
            return
        grabbed_fds.add(fd)
        mouse_down[fd] = set()

    def set_capture(state):
        nonlocal enabled, rem
        if state == enabled:
            return
        rem = [0.0, 0.0]
        if state:
            if not keyboard_fds:
                print('Mouse look: False (no usable F8 keyboard)', flush=True)
                return
            for fd in list(mouse_fds):
                grab_mouse(fd)
            enabled = bool(grabbed_fds)
            if enabled:
                sync_buttons()
                print('Mouse look: True', flush=True)
            else:
                print('Mouse look: False (no mouse could be captured)', flush=True)
        else:
            enabled = False
            try:
                for code in list(held):
                    key(code, False)
            finally:
                for fd in list(grabbed_fds):
                    dev = devices.get(fd)
                    if dev is not None:
                        try:
                            dev.ungrab()
                        except OSError:
                            remove_device(fd)
                    grabbed_fds.discard(fd)
                mouse_down.clear()
            print('Mouse look: False', flush=True)

    def check_capture():
        if not enabled:
            return
        if not keyboard_fds or not grabbed_fds:
            print('Input device lost; releasing mouse capture. Press F8 after reconnecting.', flush=True)
            set_capture(False)
        else:
            sync_buttons()

    def scan_devices():
        paths = set(evdev.list_devices())
        for fd, dev in list(devices.items()):
            if dev.path not in paths:
                remove_device(fd)
        check_capture()
        known_paths = {dev.path for dev in devices.values()}
        for path in sorted(paths - known_paths):
            dev = None
            try:
                dev = evdev.InputDevice(path)
                if 'ReFragmented-Virtual-Keyboard' in dev.name:
                    dev.close()
                    continue
                caps = dev.capabilities()
                rel = caps.get(e.EV_REL, ())
                keys = caps.get(e.EV_KEY, ())
                is_mouse = e.REL_X in rel and e.REL_Y in rel
                is_kbd = not is_mouse and e.KEY_F8 in keys
                if not is_mouse and not is_kbd:
                    dev.close()
                    continue
                if is_kbd:
                    keyboard_down[dev.fd] = set(dev.active_keys()) & {e.KEY_TAB, e.KEY_SPACE}
                    keyboard_fds.add(dev.fd)
                devices[dev.fd] = dev
                if is_mouse:
                    mouse_fds.add(dev.fd)
                    if enabled:
                        grab_mouse(dev.fd)
            except OSError:
                if dev is not None:
                    remove_device(dev.fd)
                    try:
                        dev.close()
                    except OSError:
                        pass
        check_capture()

    try:
        scan_devices()
        if not mouse_fds or not keyboard_fds:
            p.error('Could not open a relative mouse and a separate F8-capable keyboard via /dev/input. Check device permissions.')

        launcher = start_launcher()
        print('evdev backend active. Capture is global: disable with F8 before switching applications.', flush=True)
        print('Focus the game and press F8 to toggle mouse look and custom controls. Left click: Circle, right click: Cross, middle click: Square. Tab: Triangle, Space: Cross. Ctrl+C here exits.', flush=True)

        last_tick = time.monotonic()
        next_rescan = last_tick + 2.0

        while True:
            if wine_exited.is_set():
                print('Wine prefix closed. Exiting helper.', flush=True)
                break
            if launcher is not None:
                launcher.poll()

            now = time.monotonic()
            if now >= next_rescan:
                scan_devices()
                next_rescan = now + 2.0

            r, _, _ = select.select(list(devices.keys()), [], [], 0.01)
            dx = 0
            dy = 0
            for fd in r:
                dev = devices.get(fd)
                if dev is None:
                    continue
                try:
                    events = list(dev.read())
                except BlockingIOError:
                    continue
                except OSError:
                    remove_device(fd)
                    check_capture()
                    if not enabled:
                        dx = dy = 0
                    continue

                for ev in events:
                    if ev.type == e.EV_SYN and ev.code == e.SYN_DROPPED:
                        set_capture(False)
                        dx = dy = 0
                        if fd in keyboard_fds:
                            try:
                                keyboard_down[fd] = set(dev.active_keys()) & {e.KEY_TAB, e.KEY_SPACE}
                            except OSError:
                                remove_device(fd)
                        print('Input events lost; press F8 to resume capture.', flush=True)
                        break
                    if ev.type == e.EV_KEY:
                        if fd in keyboard_fds:
                            if ev.code == e.KEY_F8 and ev.value == 1:
                                set_capture(not enabled)
                                dx = dy = 0
                            elif ev.code in (e.KEY_TAB, e.KEY_SPACE):
                                if ev.value:
                                    keyboard_down[fd].add(ev.code)
                                else:
                                    keyboard_down[fd].discard(ev.code)
                                sync_buttons()
                        elif enabled and fd in grabbed_fds and ev.code in (e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE):
                            if ev.value:
                                mouse_down[fd].add(ev.code)
                            else:
                                mouse_down[fd].discard(ev.code)
                            sync_buttons()
                    elif enabled and fd in grabbed_fds and ev.type == e.EV_REL:
                        if ev.code == e.REL_X:
                            dx += ev.value
                        elif ev.code == e.REL_Y:
                            dy += ev.value

            now = time.monotonic()
            dt = min(0.05, now - last_tick)
            last_tick = now

            if enabled:
                rem[0] = max(-0.12, min(0.12, rem[0] + dx * a.sensitivity * 0.003))
                rem[1] = max(-0.12, min(0.12, rem[1] + dy * a.sensitivity * 0.003 * (-1 if a.invert_y else 1)))
                for idx, neg, pos in [(0, e.KEY_J, e.KEY_L), (1, e.KEY_I, e.KEY_K)]:
                    v = rem[idx]
                    key(neg, v < -0.001)
                    key(pos, v > 0.001)
                    rem[idx] = max(0.0, v - dt) if v > 0 else min(0.0, v + dt)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            set_capture(False)
        finally:
            for fd in list(devices):
                remove_device(fd)
            ui.close()


if backend == 'evdev':
    run_evdev()
else:
    run_x11()
