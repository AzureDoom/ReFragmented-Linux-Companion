#!/usr/bin/env python3
"""X11 mouse-to-key camera helper for Re-Fragmented under Wine."""
import argparse, time, sys, os, subprocess, shutil, shlex
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--sensitivity',type=float,default=1.0)
p.add_argument('--invert-y',action='store_true')
p.add_argument('--title',default='re-fragment')
p.add_argument('--wine-prefix', type=Path, default=Path.home() / '.wine-refragmented')
p.add_argument('--install-dir', type=Path, help='Override the game installation directory')
p.add_argument('--no-launch', action='store_true', help='Only run the mouse helper')
p.add_argument('--check-only', action='store_true', help='Check installation without launching or opening X11')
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

try:
    from Xlib import X, XK, display
    from Xlib.ext import xtest
except ImportError:
    p.error('Python Xlib is missing. On Ubuntu/Debian/Pop!_OS: sudo apt install python3-xlib. Alternatively install python-xlib in a virtual environment.')
try:
    d=display.Display()
except Exception as exc:
    p.error(f'Cannot connect to X11: {exc}. Run from your graphical desktop (X11 recommended; native Wayland is unsupported).')
if not d.has_extension('XTEST'):
    d.close()
    p.error('The X11 server does not support XTEST.')
if os.environ.get('XDG_SESSION_TYPE') == 'wayland':
    print('Warning: Wayland detected. Mouse capture may require an X11 desktop session.', flush=True)
root=d.screen().root
keys={k:d.keysym_to_keycode(XK.string_to_keysym(k)) for k in ['i','j','k','l','F8','Tab','space','m','z','x','f']}
held=set(); enabled=False; buttons=0; rem=[0.,0.]
retry_until=0.; next_retry=0.

f8_armed=True; f8_released_at=None
def key(k,on):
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
launcher = None
if not a.no_launch:
    env = os.environ.copy()
    env['WINEPREFIX'] = str(prefix)
    try:
        launcher = subprocess.Popen(['wine', 'C:\\' + str(install.relative_to(prefix / 'drive_c')).replace('/', '\\') + '\\' + executable.name], cwd=install, env=env, start_new_session=True)
    except OSError as exc:
        d.close()
        p.error(f'Unable to start Wine: {exc}')
    print(f'Launcher started (PID {launcher.pid}).', flush=True)

print('Focus the game and press F8 to toggle mouse look. Left click: Circle, right click: Cross, middle click: Square. Tab: Triangle, Space: Cross. Ctrl+C here exits.',flush=True)
try:
    while True:

        if launcher is not None:
            launcher.poll()
        w=focused(); bitmap=d.query_keymap(); toggle=down('F8',bitmap)
        now = time.monotonic()
        if toggle:
            f8_released_at=None
            pressed=f8_armed
            f8_armed=False
        else:
            pressed=False
            if f8_released_at is None: f8_released_at=now
            if now-f8_released_at >= 0.25: f8_armed=True
        if not w:
            retry_until=0.
            release()
            if enabled: enabled=False; d.ungrab_pointer(X.CurrentTime); d.sync()
            buttons=0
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
            print("Mouse look: False (capture timed out)", flush=True)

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
            for index,neg,pos in [(0,'j','l'),(1,'i','k')]:
                v=rem[index]; key(neg,v<-.001); key(pos,v>.001)
                rem[index]=max(0,v-.01) if v>0 else min(0,v+.01)
        time.sleep(.01)
except KeyboardInterrupt: pass
finally:
    release(); d.ungrab_pointer(X.CurrentTime); d.sync(); d.close()
