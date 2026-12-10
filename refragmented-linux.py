#!/usr/bin/env python3
"""X11 and Wayland (evdev) mouse-to-key camera helper for Re-Fragmented under Wine."""
import argparse, time, sys, os, subprocess, shutil, shlex, threading
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--sensitivity',type=float,default=1.0)
p.add_argument('--invert-y',action='store_true')
p.add_argument('--scroll-zoom',action='store_true',help='Map I/K keys to the mouse scroll wheel instead of vertical mouse movement (also toggleable in-game with F9)')
p.add_argument('--scroll-step',type=float,default=1.0,help='Multiplier for scroll wheel I/K key hold duration (default: 1.0)')
p.add_argument('--title',default=None,help='Optional window title substring override (auto-detected from Re-Fragment.exe by default)')
p.add_argument('--wine-prefix', type=Path, default=Path.home() / '.wine-refragmented')
p.add_argument('--install-dir', type=Path, help='Override the game installation directory')
p.add_argument('--backend', choices=('auto', 'x11', 'evdev'), default='auto',
               help='Input backend to use (default: auto-detect graphical session)')
p.add_argument('--no-launch', action='store_true', help='Only run the mouse helper')
p.add_argument('--check-only', action='store_true', help='Check installation without launching or opening display/input')
p.add_argument('--no-auto-exit', action='store_true', help='Keep running after the Wine prefix exits')
a=p.parse_args()
if a.sensitivity <= 0: p.error('sensitivity must be positive')
if a.scroll_step <= 0: p.error('scroll-step must be positive')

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

def get_game_pids():
    """Return PIDs of Re-Fragment.exe running inside the target Wine prefix."""
    target_prefix = str(prefix.resolve())
    target_cwd = str(install.resolve())
    pids = set()
    for entry in os.scandir('/proc'):
        if not entry.name.isdigit():
            continue
        try:
            cmdline = Path(entry.path, 'cmdline').read_bytes().decode(errors='replace')
            if 're-fragment.exe' not in cmdline.lower():
                continue
            environ = Path(entry.path, 'environ').read_bytes().split(b'\0')
            proc_prefix = next(
                (item[11:].decode(errors='replace') for item in environ if item.startswith(b'WINEPREFIX=')),
                None
            )
            if proc_prefix is not None:
                if str(Path(proc_prefix).expanduser().resolve()) == target_prefix:
                    pids.add(int(entry.name))
                continue
            try:
                cwd = os.readlink(os.path.join(entry.path, 'cwd'))
                if cwd == target_cwd or cwd.startswith(target_prefix + os.sep):
                    pids.add(int(entry.name))
                    continue
            except OSError:
                pass
            fd_dir = os.path.join(entry.path, 'fd')
            for fd_entry in os.scandir(fd_dir):
                try:
                    target = os.readlink(fd_entry.path)
                    if target.startswith(target_prefix + os.sep):
                        pids.add(int(entry.name))
                        break
                except OSError:
                    continue
        except OSError:
            continue
    return pids

def get_window_title(x11_disp, win):
    try:
        name = win.get_wm_name()
        if name:
            return name.decode(errors='replace') if isinstance(name, bytes) else name
    except Exception:
        pass
    try:
        net_wm_name = x11_disp.intern_atom('_NET_WM_NAME')
        utf8_string = x11_disp.intern_atom('UTF8_STRING')
        prop = win.get_full_property(net_wm_name, utf8_string)
        if prop and prop.value:
            val = prop.value
            return val.decode(errors='replace') if isinstance(val, bytes) else str(val)
    except Exception:
        pass
    return ''

def is_x11_window_game(x11_disp, win, game_pids):
    """Match an X11/XWayland window by Re-Fragment.exe PID, WM_CLASS, or optional --title."""
    wtitle = get_window_title(x11_disp, win).lower()
    if 'launcher' in wtitle:
        return False
    if a.title and a.title.lower() in wtitle:
        return True
    try:
        net_wm_pid = x11_disp.intern_atom('_NET_WM_PID')
        prop = win.get_full_property(net_wm_pid, 0)
        if prop and prop.value and int(prop.value[0]) in game_pids:
            return True
    except Exception:
        pass
    try:
        wm_class = win.get_wm_class()
        if wm_class and any('re-fragment.exe' in c.lower() for c in wm_class):
            return True
    except Exception:
        pass
    return False

def is_game_focused_wayland(x11_disp, game_pids):
    if x11_disp is not None:
        try:
            root = x11_disp.screen().root
            net_active = x11_disp.intern_atom('_NET_ACTIVE_WINDOW')
            prop = root.get_full_property(net_active, 0)
            if prop and prop.value and prop.value[0]:
                active_win = x11_disp.create_resource_object('window', prop.value[0])
                if is_x11_window_game(x11_disp, active_win, game_pids):
                    return True
            w = x11_disp.get_input_focus().focus
            while hasattr(w, 'id') and w.id != root.id:
                if is_x11_window_game(x11_disp, w, game_pids):
                    return True
                w = w.query_tree().parent
            return False
        except Exception:
            pass
    return False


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
    keys = {k: d.keysym_to_keycode(XK.string_to_keysym(k)) for k in ['i', 'j', 'k', 'l', 'F8', 'F9', 'Tab', 'space', 'm', 'z', 'x', 'f']}
    held = set(); enabled = False; buttons=0; rem = [0., 0.]
    scroll_zoom = a.scroll_zoom
    retry_until = 0.; next_retry = 0.
    
    f8_armed = True; f8_released_at=None
    f9_armed = True; f9_released_at=None
    game_pids = set(); last_pid_scan = 0.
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
            while hasattr(w,'id') and w.id != root.id:
                if is_x11_window_game(d, w, game_pids): return w
                w=w.query_tree().parent
        except Exception: pass
        return None
    def down(k,bitmap):
        n=keys[k]; return bool(bitmap[n//8] & (1<<(n%8)))
    launcher = start_launcher()
    print('X11 backend active. Focus the game and press F8 to toggle mouse look, F9 to toggle scroll wheel mode (I/K). Left click: Circle, right click: Cross, middle click: Square. Tab: Triangle, Space: Cross. Ctrl+C here exits.', flush=True)
    try:
        while True:
            if wine_exited.is_set():
                print('Wine prefix closed. Exiting helper.', flush=True)
                break
            if launcher is not None:
                launcher.poll()
            now = time.monotonic()
            if now - last_pid_scan >= 1.0:
                game_pids = get_game_pids()
                last_pid_scan = now
            w=focused(); bitmap=d.query_keymap()
            toggle=down('F8',bitmap); toggle_scroll=down('F9',bitmap)
            if toggle:
                f8_released_at=None
                pressed=f8_armed
                f8_armed=False          
            else:
                pressed = False
                if f8_released_at is None: f8_released_at=now
                if now-f8_released_at >= 0.25: f8_armed=True
            if toggle_scroll:
                f9_released_at=None
                f9_pressed=f9_armed
                f9_armed=False
            else:
                f9_pressed = False
                if f9_released_at is None: f9_released_at=now
                if now-f9_released_at >= 0.25: f9_armed=True
            if w and f9_pressed:
                scroll_zoom = not scroll_zoom
                rem[1] = 0.
                key('i', False)
                key('k', False)
                print(f'Scroll zoom (I/K on wheel): {scroll_zoom}', flush=True)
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
                        if scroll_zoom and event.detail in (4, 5) and event.type == X.ButtonPress:
                            step = 0.05 * a.scroll_step
                            direction = -1 if (event.detail == 4) ^ a.invert_y else 1
                            rem[1] = max(-0.12, min(0.12, rem[1] + direction * step))
                            continue
                        binding = {1: 'x', 2: 'f', 3: 'z'}.get(event.detail)
                        if binding:
                            pressed = event.type == X.ButtonPress
                            if pressed: buttons |= 1 << (event.detail - 1)
                            else: buttons &= ~(1 << (event.detail - 1))
                            key(binding, pressed or (binding == 'z' and down('space', bitmap)))
                q=w.query_pointer(); dx=q.win_x-cx; dy=q.win_y-cy
                if dx or dy: w.warp_pointer(cx,cy); d.sync()
                rem[0]=max(-0.12,min(0.12,rem[0]+dx*a.sensitivity*.003))
                if not scroll_zoom:
                    rem[1]=max(-0.12,min(0.12,rem[1]+dy*a.sensitivity*.003*(-1 if a.invert_y else 1)))
                for index, neg, pos in [(0, 'j', 'l'), (1, 'i', 'k')]:
                    v=rem[index]; key(neg,v<-.001); key(pos,v>.001)
                    rem[index]=max(0,v-.01) if v>0 else min(0,v+.01)
            time.sleep(.01)
    except KeyboardInterrupt: pass
    finally:
        release(); d.ungrab_pointer(X.CurrentTime); d.sync(); d.close()

def run_evdev():
    if os.geteuid() == 0:
        p.error('Run the companion as your normal desktop user, not root.')
    worker_path = Path('/usr/local/libexec/refragmented/input-worker.py')
    if not worker_path.is_file():
        p.error('Wayland input worker not installed. Run: sudo sh wayland-worker.sh --install')
    sudo = shutil.which('sudo')
    if not sudo:
        p.error('sudo is required to authorize the Wayland input worker.')
    x11_disp = None
    if os.environ.get('DISPLAY'):
        try:
            from Xlib import display
            x11_disp = display.Display()
        except Exception:
            x11_disp = None
    if x11_disp is None:
        p.error('Cannot verify game window focus on Wayland. Install python3-xlib (sudo apt install python3-xlib).')

    worker_args = ['/usr/bin/python3', '-I', '-u', str(worker_path),
                   '--sensitivity', str(a.sensitivity),
                   '--scroll-step', str(a.scroll_step)]
    if a.invert_y:
        worker_args.append('--invert-y')
    if a.scroll_zoom:
        worker_args.append('--scroll-zoom')

    # Use non-interactive sudo (-n) if scoped passwordless sudoers rule is active;
    # otherwise fall back to standard password-prompted sudo (-k).
    can_run_passwordless = subprocess.run(
        [sudo, '-n', '-l', '-u', 'refragmented-input', '--', *worker_args],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0

    sudo_flag = '-n' if can_run_passwordless else '-k'
    command = [sudo, sudo_flag, '-u', 'refragmented-input', '-H', '--', *worker_args]
    if can_run_passwordless:
        print('Starting the isolated Wayland input worker via scoped passwordless rule. Wine will run as your normal user.', flush=True)
    else:
        print('Authorizing the isolated Wayland input worker (password required). Wine will run as your normal user.', flush=True)
    try:
        worker = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    except OSError as exc:
        p.error(f'Unable to start the Wayland input worker: {exc}')

    def drain_worker():
        try:
            for line in iter(worker.stdout.readline, b''):
                print(line.decode(errors='replace').rstrip(), flush=True)
        except OSError:
            pass

    def send_cmd(msg):
        try:
            os.write(worker.stdin.fileno(), msg)
            return True
        except OSError:
            return False

    try:
        for line in iter(worker.stdout.readline, b''):
            if line.rstrip(b'\r\n') == b'REFRAGMENTED_INPUT_READY':
                break
            print(line.decode(errors='replace').rstrip(), flush=True)
        else:
            p.error('Wayland input worker did not initialize. Check the authorization and setup above.')
        threading.Thread(target=drain_worker, daemon=True).start()
        os.set_blocking(worker.stdin.fileno(), False)
        if not send_cmd(b'FOCUS:0\n'):
            p.error('Wayland input worker exited during startup.')
        launcher = start_launcher()
        print('Wayland backend active. Focus the game and press F8 to toggle mouse look, F9 to toggle scroll wheel mode (I/K).', flush=True)
        last_proc_check = 0.0
        game_pids = set()
        last_focus = None
        last_pids = None
        while True:
            if wine_exited.is_set():
                print('Wine prefix closed. Exiting helper.', flush=True)
                break
            if worker.poll() is not None:
                p.error('Wayland input worker stopped. The game has not been terminated.')
            if launcher is not None:
                launcher.poll()
            now = time.monotonic()
            if now - last_proc_check >= 1.0:
                game_pids = get_game_pids()
                last_proc_check = now
            focused_now = bool(game_pids) and is_game_focused_wayland(x11_disp, game_pids)
            if focused_now != last_focus or game_pids != last_pids:
                print(f'Game window focused: {focused_now} (PIDs: {sorted(game_pids)})', flush=True)
                last_focus = focused_now
                last_pids = set(game_pids)
            if not send_cmd(b'FOCUS:1\n' if focused_now else b'FOCUS:0\n'):
                p.error('Lost connection to Wayland input worker.')
            wine_exited.wait(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        if x11_disp is not None:
            try:
                x11_disp.close()
            except Exception:
                pass
        try:
            os.write(worker.stdin.fileno(), b'FOCUS:0\n')
        except OSError:
            pass
        worker.stdin.close()
        try:
            worker.wait(timeout=12)
        except subprocess.TimeoutExpired:
            try:
                worker.terminate()
                worker.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                print('Warning: worker did not exit promptly; its input lease expires without heartbeats.', file=sys.stderr, flush=True)
        finally:
            worker.stdout.close()


if backend == 'evdev':
    run_evdev()
else:
    run_x11()
