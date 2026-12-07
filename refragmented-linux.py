#!/usr/bin/env python3
"""Wayland/X11 evdev mouse-to-key camera helper for Re-Fragmented under Wine."""
import argparse, time, sys, os, subprocess, shutil, threading, select
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--sensitivity',type=float,default=1.0)
p.add_argument('--invert-y',action='store_true')
p.add_argument('--title',default='re-fragment')
p.add_argument('--wine-prefix', type=Path, default=Path.home() / '.wine-refragmented')
p.add_argument('--install-dir', type=Path, help='Override the game installation directory')
p.add_argument('--no-launch', action='store_true', help='Only run the mouse helper')
p.add_argument('--check-only', action='store_true', help='Check installation without launching or opening X11')
p.add_argument('--no-auto-exit', action='store_true', help='Keep running after launcher and game exit')
a = p.parse_args()
if a.sensitivity <= 0: p.error('sensitivity must be positive')

prefix = a.wine_prefix.expanduser().absolute()
install = (a.install_dir or prefix / 'drive_c/Games/Re-Fragmented').expanduser().absolute()
executable = install / 'Re-Fragment Launcher.exe'

if not a.no_launch or a.check_only:
    print(f'Checking installation: {install}', flush=True)
    problems = []
    try:
        install.relative_to(prefix / 'drive_c')
        install.resolve().relative_to((prefix / 'drive_c').resolve())
    except ValueError:
        problems.append('Installation must be inside the selected Wine prefix drive_c.')
    for path in (executable, install / 'Data/Re-Fragment.exe'):
        if not path.is_file():
            problems.append(f'Missing required file: {path}')
    if problems:
        for problem in problems:
            print(f'  ERROR: {problem}', file=sys.stderr)
        sys.exit(1)
    print('Installation check passed.', flush=True)
    if not shutil.which('wine'):
        p.error('Wine not found in PATH.')
    if a.check_only:
        sys.exit(0)

try:
    import evdev
    from evdev import ecodes as e
except ImportError:
    p.error('python3-evdev is missing. Run: sudo apt install python3-evdev')

try:
    ui = evdev.UInput(
        {e.EV_KEY: [e.KEY_I, e.KEY_J, e.KEY_K, e.KEY_L, e.KEY_M, e.KEY_Z, e.KEY_X, e.KEY_F]},
        name='ReFragmented-Virtual-Keyboard'
    )
except PermissionError:
    p.error('Permission denied opening /dev/uinput. Run the udev/input group setup and log out/back in.')

mice = []
keyboards = []
for path in evdev.list_devices():
    try:
        dev = evdev.InputDevice(path)
        if 'ReFragmented-Virtual-Keyboard' in dev.name:
            dev.close()
            continue
        caps = dev.capabilities()
        if e.EV_REL in caps and e.REL_X in caps[e.EV_REL] and e.REL_Y in caps[e.EV_REL]:
            mice.append(dev)
        if e.EV_KEY in caps and e.KEY_F8 in caps[e.EV_KEY]:
            keyboards.append(dev)
    except Exception:
        pass

if not mice or not keyboards:
    ui.close()
    p.error('Could not open mouse/keyboard via /dev/input. Make sure you are in the "input" group and re-logged in.')

held = set()
enabled = False
buttons = 0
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

def release_all():
    for code in list(held):
        key(code, False)

def set_capture(state):
    global enabled, buttons, rem
    if state == enabled:
        return
    if state:
        grabbed_any = False
        for m in mice:
            try:
                m.grab()
                grabbed_any = True
            except OSError:
                pass
        if grabbed_any:
            enabled = True
            rem = [0.0, 0.0]
            print('Mouse look: True', flush=True)
    else:
        for m in mice:
            try:
                m.ungrab()
            except OSError:
                pass
        release_all()
        buttons = 0
        enabled = False
        print('Mouse look: False', flush=True)

wine_exited = threading.Event()
def watch_wine(wine_env):
    time.sleep(3.0)
    if shutil.which('wineserver'):
        subprocess.run(['wineserver', '-w'], env=wine_env)
    wine_exited.set()

launcher = None
if not a.no_launch:
    env = os.environ.copy()
    env['WINEPREFIX'] = str(prefix)
    try:
        launcher = subprocess.Popen(['wine', 'C:\\' + str(install.relative_to(prefix / 'drive_c')).replace('/', '\\') + '\\' + executable.name],cwd=install, env=env, start_new_session=True
        )
    except OSError as exc:
        ui.close()
        p.error(f'Unable to start Wine: {exc}')
    print(f'Launcher started (PID {launcher.pid}).', flush=True)
    if not a.no_auto_exit:
        threading.Thread(target=watch_wine, args=(env,), daemon=True).start()

print('EVDEV MODE ACTIVE: Focus the game and press F8 to toggle mouse look.', flush=True)

all_devs = {dev.fd: dev for dev in mice + keyboards}
space_down = False

print('Focus the game and press F8 to toggle mouse look. Left click: Circle, right click: Cross, middle click: Square. Tab: Triangle, Space: Cross. Ctrl+C here exits.',flush=True)

try:
    while True:
        if wine_exited.is_set():
            print('Wine session closed. Exiting helper.', flush=True)
            break

        r, _, _ = select.select(all_devs.keys(), [], [], 0.01)
        dx = 0
        dy = 0
        for fd in r:
            dev = all_devs[fd]
            try:
                for ev in dev.read():
                    if ev.type == e.EV_KEY:
                        if ev.code == e.KEY_F8 and ev.value == 1:
                            set_capture(not enabled)
                        elif enabled:
                            if ev.code == e.KEY_TAB:
                                key(e.KEY_M, ev.value > 0)
                            elif ev.code == e.KEY_SPACE:
                                space_down = ev.value > 0
                                key(e.KEY_Z, space_down or bool(buttons & 4))
                            elif ev.code in (e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE):
                                pressed = ev.value > 0
                                bit = {e.BTN_LEFT: 1, e.BTN_MIDDLE: 2, e.BTN_RIGHT: 4}[ev.code]
                                if pressed:
                                    buttons |= bit
                                else:
                                    buttons &= ~bit
                                binding = {e.BTN_LEFT: e.KEY_X, e.BTN_MIDDLE: e.KEY_F, e.BTN_RIGHT: e.KEY_Z}[ev.code]
                                key(binding, pressed or (binding == e.KEY_Z and space_down))
                    elif enabled and ev.type == e.EV_REL:
                        if ev.code == e.REL_X:
                            dx += ev.value
                        elif ev.code == e.REL_Y:
                            dy += ev.value
            except OSError:
                pass

        if enabled:
            rem[0] = max(-0.12, min(0.12, rem[0] + dx * a.sensitivity * 0.003))
            rem[1] = max(-0.12, min(0.12, rem[1] + dy * a.sensitivity * 0.003 * (-1 if a.invert_y else 1)))
            for idx, neg, pos in [(0, e.KEY_J, e.KEY_L), (1, e.KEY_I, e.KEY_K)]:
                v = rem[idx]
                key(neg, v < -0.001)
                key(pos, v > 0.001)
                rem[idx] = max(0.0, v - 0.01) if v > 0 else min(0.0, v + 0.01)
except KeyboardInterrupt:
    pass
finally:
    set_capture(False)
    for dev in all_devs.values():
        try:
            dev.close()
        except Exception:
            pass
    ui.close()
