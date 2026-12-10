#!/usr/bin/env python3
"""X11 and Wayland (evdev) mouse-to-key camera helper for Re-Fragmented under Wine, Proton, or Proton-GE."""
import argparse, json, time, sys, os, subprocess, shutil, shlex, threading
from pathlib import Path

CONFIG_PATH = Path.home() / '.config/refragmented-linux/config.json'


def load_saved_defaults():
    if not CONFIG_PATH.is_file():
        return {}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError) as exc:
        print(f'Warning: unable to read {CONFIG_PATH}: {exc}', file=sys.stderr, flush=True)
        return {}


def save_defaults(data):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def find_wayland_helper_script():
    """Locate wayland-worker.sh (or worker-helper.sh) beside this script or in cwd."""
    script_dir = Path(__file__).resolve().parent
    for directory in (script_dir, Path.cwd()):
        for name in ('wayland-worker.sh', 'worker-helper.sh', 'wayland-worker', 'worker-helper'):
            cand = directory / name
            if cand.is_file():
                return cand
    return None


config_exists = CONFIG_PATH.is_file()
saved = load_saved_defaults()

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--sensitivity', type=float, default=saved.get('sensitivity', 1.0))
p.add_argument('--invert-y', action='store_true', default=bool(saved.get('invert_y', False)))
p.add_argument('--no-invert-y', action='store_false', dest='invert_y',
               help='Override a saved --invert-y default')
p.add_argument('--scroll-zoom', action='store_true', default=bool(saved.get('scroll_zoom', False)),
               help='Map I/K keys to the mouse scroll wheel instead of vertical mouse movement (also toggleable in-game with F9)')
p.add_argument('--no-scroll-zoom', action='store_false', dest='scroll_zoom',
               help='Override a saved --scroll-zoom default')
p.add_argument('--scroll-step', type=float, default=saved.get('scroll_step', 1.0),
               help='Multiplier for scroll wheel I/K key hold duration (default: 1.0)')
p.add_argument('--title', default=saved.get('title', None),
               help='Optional window title substring override (auto-detected from Re-Fragment.exe by default)')
p.add_argument('--wine-prefix', type=Path,
               default=Path(saved['wine_prefix']) if saved.get('wine_prefix') else None,
               help='Wine prefix or Proton compatdata directory (auto-detected if omitted)')
p.add_argument('--install-dir', type=Path,
               default=Path(saved['install_dir']) if saved.get('install_dir') else None,
               help='Override the game installation directory')
p.add_argument('--runner', choices=('auto', 'wine', 'proton'),
               default=saved.get('runner', 'auto'),
               help='Compatibility runner to use (default: saved default or auto-detect)')
p.add_argument('--proton-path', type=Path,
               default=Path(saved['proton_path']) if saved.get('proton_path') else None,
               help='Path to Proton or Proton-GE directory containing the "proton" script')
p.add_argument('--steam-path', type=Path,
               default=Path(saved['steam_path']) if saved.get('steam_path') else None,
               help='Path to Steam installation directory for STEAM_COMPAT_CLIENT_INSTALL_PATH (auto-detected by default)')
p.add_argument('--backend', choices=('auto', 'x11', 'evdev'),
               default=saved.get('backend', 'auto'),
               help='Input backend to use (default: saved default or auto-detect graphical session)')
p.add_argument('--non-interactive', action='store_true',
               help='Automatically pick the first detected runner/prefix without prompting when multiple are found')
p.add_argument('--save-defaults', action='store_true',
               help=f'Save the resolved runner/prefix/options as defaults in {CONFIG_PATH} for unattended launches')
p.add_argument('--clear-defaults', action='store_true',
               help=f'Remove saved defaults from {CONFIG_PATH} and exit')
p.add_argument('--show-defaults', action='store_true',
               help=f'Display currently saved defaults in {CONFIG_PATH} and exit')
p.add_argument('--reinstall-worker', action='store_true',
               help='Reinstall the isolated Wayland input worker via wayland-worker.sh --reinstall and exit')
p.add_argument('--no-launch', action='store_true', help='Only run the mouse helper')
p.add_argument('--check-only', action='store_true', help='Check installation without launching or opening display/input')
p.add_argument('--no-auto-exit', action='store_true', help='Keep running after the Wine/Proton prefix exits')
a = p.parse_args()

if a.reinstall_worker:
    if os.geteuid() == 0:
        p.error('Run the companion as your normal desktop user, not root (it will invoke sudo automatically).')
    sudo = shutil.which('sudo')
    if not sudo:
        p.error('sudo is required to reinstall the Wayland input worker.')
    helper = find_wayland_helper_script()
    if helper is None:
        p.error('wayland-worker.sh was not found beside refragmented-linux.py or in the current directory.')
    print(f'Invoking {helper.name} --reinstall via sudo...', flush=True)
    res = subprocess.run([sudo, '/bin/sh', str(helper), '--reinstall'])
    sys.exit(res.returncode)

if a.clear_defaults:
    if CONFIG_PATH.exists():
        CONFIG_PATH.unlink()
        print(f'Cleared saved defaults ({CONFIG_PATH}).')
    else:
        print('No saved defaults file found.')
    sys.exit(0)

if a.show_defaults:
    if saved:
        print(f'Saved defaults ({CONFIG_PATH}):')
        print(json.dumps(saved, indent=2))
    else:
        print(f'No saved defaults configured ({CONFIG_PATH}).')
    sys.exit(0)

if a.sensitivity <= 0:
    p.error('sensitivity must be positive')
if a.scroll_step <= 0:
    p.error('scroll-step must be positive')


def find_steam_root():
    if a.steam_path:
        return a.steam_path.expanduser().absolute()
    candidates = [
        Path.home() / '.local/share/Steam',
        Path.home() / '.steam/steam',
        Path.home() / '.steam/debian-installation',
        Path.home() / '.var/app/com.valvesoftware.Steam/.local/share/Steam',
        Path.home() / '.var/app/com.valvesoftware.Steam/.steam/steam',
    ]
    for c in candidates:
        if c.is_dir():
            return c.resolve()
    return Path.home() / '.local/share/Steam'


def find_proton_installations(steam_root):
    """Discover Proton-GE and official Valve Proton directories, sorted newest/GE first."""
    search_dirs = [
        steam_root / 'compatibilitytools.d',
        Path.home() / '.steam/root/compatibilitytools.d',
        Path.home() / '.steam/compatibilitytools.d',
        Path.home() / '.var/app/com.valvesoftware.Steam/.local/share/Steam/compatibilitytools.d',
        Path('/usr/share/steam/compatibilitytools.d'),
        steam_root / 'steamapps/common',
    ]
    found = []
    seen = set()
    for base in search_dirs:
        if not base.is_dir():
            continue
        try:
            entries = sorted(base.iterdir(), key=lambda x: x.name, reverse=True)
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir():
                continue
            proton_bin = entry / 'proton'
            if proton_bin.is_file():
                resolved = entry.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(entry)
    found.sort(key=lambda x: ('ge-proton' in x.name.lower() or 'proton-ge' in x.name.lower(), x.name), reverse=True)
    return found


def prompt_choice(title, options, format_item):
    """Prompt user with a 1, 2, 3... numbered menu when multiple options are available."""
    if len(options) == 1:
        return options[0]
    if a.non_interactive or not sys.stdin.isatty():
        print(f'{title}: multiple options found; auto-selecting #1 ({format_item(options[0])}).', flush=True)
        return options[0]

    print(f'\n{title}:', flush=True)
    for idx, opt in enumerate(options, start=1):
        print(f'  {idx}) {format_item(opt)}', flush=True)

    while True:
        try:
            raw = input(f'Select an option [1-{len(options)}] (default: 1): ').strip()
        except EOFError:
            return options[0]
        if raw == '':
            return options[0]
        if raw.isdigit():
            choice = int(raw)
            if 1 <= choice <= len(options):
                return options[choice - 1]
        print(f'Invalid selection. Enter a number between 1 and {len(options)}.', flush=True)


def detect_existing_prefixes(steam_root):
    """Find existing Wine and Proton prefixes that look configured or contain Re-Fragmented."""
    candidates = [
        Path.home() / '.wine-refragmented',
        Path.home() / '.proton-refragmented',
        Path.home() / '.wine',
    ]
    compatdata_dir = steam_root / 'steamapps/compatdata'
    if compatdata_dir.is_dir():
        try:
            for entry in sorted(compatdata_dir.iterdir()):
                if entry.is_dir() and (entry / 'pfx/drive_c/Games/Re-Fragmented').is_dir():
                    candidates.append(entry)
        except OSError:
            pass

    discovered = []
    seen = set()
    for path in candidates:
        if not path.is_dir():
            continue
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path.absolute()
        if resolved in seen:
            continue

        is_proton = (path / 'pfx').is_dir() or (path / 'config_info').is_file() or (path / 'version').is_file()
        drive_c = (path / 'pfx/drive_c') if is_proton else (path / 'drive_c')
        has_game = (drive_c / 'Games/Re-Fragmented/Re-Fragment Launcher.exe').is_file()
        if has_game or path.name in ('.wine-refragmented', '.proton-refragmented'):
            seen.add(resolved)
            discovered.append({
                'path': path.absolute(),
                'runner': 'proton' if is_proton else 'wine',
                'has_game': has_game,
            })
    return discovered


def resolve_runner_and_paths():
    steam_root = find_steam_root()
    wine_bin = shutil.which('wine')
    proton_installs = find_proton_installations(steam_root)

    # 1. Determine prefix root if not explicitly passed
    if a.wine_prefix is not None:
        prefix_root = a.wine_prefix.expanduser().absolute()
        inferred_runner = None
        if prefix_root.name == 'pfx' or (prefix_root / 'pfx').is_dir() or (prefix_root / 'config_info').is_file() or (prefix_root / 'version').is_file():
            inferred_runner = 'proton'
        elif (prefix_root / 'drive_c').is_dir():
            inferred_runner = 'wine'
    else:
        existing = detect_existing_prefixes(steam_root)
        if a.runner != 'auto':
            existing = [x for x in existing if x['runner'] == a.runner]
        if a.proton_path is not None:
            existing = [x for x in existing if x['runner'] == 'proton']

        if existing:
            chosen_prefix = prompt_choice(
                'Multiple game prefixes detected',
                existing,
                lambda item: f"{item['path']} [{item['runner'].upper()}{' - game installed' if item['has_game'] else ''}]"
            )
            prefix_root = chosen_prefix['path']
            inferred_runner = chosen_prefix['runner']
        else:
            prefix_root = None
            inferred_runner = None

    # 2. Determine runner ('wine' vs 'proton')
    if a.runner != 'auto':
        runner = a.runner
    elif a.proton_path is not None:
        runner = 'proton'
    elif inferred_runner is not None:
        runner = inferred_runner
    else:
        available_runners = []
        if wine_bin:
            available_runners.append('wine')
        if proton_installs:
            available_runners.append('proton')

        if not available_runners:
            runner = 'wine'
        elif len(available_runners) == 1:
            runner = available_runners[0]
        else:
            runner = prompt_choice(
                'Multiple compatibility runners detected',
                available_runners,
                lambda r: f"Wine ({wine_bin})" if r == 'wine' else f"Proton / Proton-GE ({len(proton_installs)} build{'s' if len(proton_installs) != 1 else ''} found)"
            )

    if prefix_root is None:
        prefix_root = (Path.home() / ('.proton-refragmented' if runner == 'proton' else '.wine-refragmented')).absolute()

    # 3. Resolve prefix layout (Proton stores drive_c inside pfx/)
    if runner == 'proton':
        if prefix_root.name == 'pfx' and (prefix_root / 'drive_c').is_dir():
            compat_data_path = prefix_root.parent
            wine_prefix_dir = prefix_root
        else:
            compat_data_path = prefix_root
            wine_prefix_dir = prefix_root / 'pfx'
    else:
        compat_data_path = prefix_root
        wine_prefix_dir = prefix_root

    # 4. Resolve specific Proton / Proton-GE build if runner == 'proton'
    proton_dir = None
    if runner == 'proton':
        if a.proton_path is not None:
            cand = a.proton_path.expanduser().absolute()
            proton_dir = cand.parent if (cand.is_file() and cand.name == 'proton') else cand
        elif proton_installs:
            proton_dir = prompt_choice(
                'Multiple Proton / Proton-GE builds detected',
                proton_installs,
                lambda p_dir: f"{p_dir.name} ({p_dir})"
            )

    drive_c = wine_prefix_dir / 'drive_c'
    install_dir = (a.install_dir or drive_c / 'Games/Re-Fragmented').expanduser().absolute()
    return runner, compat_data_path, wine_prefix_dir, drive_c, install_dir, proton_dir, steam_root


runner, compat_data_path, wine_prefix_dir, drive_c, install, proton_dir, steam_root = resolve_runner_and_paths()
executable = install / 'Re-Fragment Launcher.exe'

if config_exists and not a.save_defaults:
    print(f'Using saved configuration from {CONFIG_PATH} (pass --clear-defaults to reset).', flush=True)


def build_defaults_dict():
    new_defaults = {
        'runner': runner,
        'wine_prefix': str(compat_data_path),
        'backend': a.backend,
        'sensitivity': a.sensitivity,
        'invert_y': a.invert_y,
        'scroll_zoom': a.scroll_zoom,
        'scroll_step': a.scroll_step,
    }
    if runner == 'proton' and proton_dir is not None:
        new_defaults['proton_path'] = str(proton_dir)
    if a.steam_path is not None:
        new_defaults['steam_path'] = str(steam_root)
    if a.install_dir is not None:
        new_defaults['install_dir'] = str(install)
    if a.title is not None:
        new_defaults['title'] = a.title
    return new_defaults


should_save = a.save_defaults
if not should_save and not config_exists and not a.non_interactive and sys.stdin.isatty():
    print(f'\nNo saved configuration found at {CONFIG_PATH}.', flush=True)
    print(f'  Runner: {runner}' + (f' ({proton_dir.name})' if runner == 'proton' and proton_dir else ''), flush=True)
    print(f'  Prefix: {compat_data_path}', flush=True)
    while True:
        try:
            ans = input('Save this configuration as your default for future launches? [Y/n]: ').strip().lower()
        except EOFError:
            ans = 'n'
        if ans in ('', 'y', 'yes'):
            should_save = True
            break
        if ans in ('n', 'no'):
            break
        print('Invalid response. Enter Y or N.', flush=True)

if should_save:
    new_defaults = build_defaults_dict()
    save_defaults(new_defaults)
    print(f'Saved default configuration to {CONFIG_PATH}:', flush=True)
    print(json.dumps(new_defaults, indent=2), flush=True)


def get_wineserver_bin():
    if runner == 'proton' and proton_dir is not None:
        for rel in ('files/bin/wineserver', 'dist/bin/wineserver'):
            cand = proton_dir / rel
            if cand.is_file():
                return str(cand)
    return shutil.which('wineserver')


def setup_help():
    q = shlex.quote
    candidates = [Path.cwd(), Path(__file__).resolve().parent,
                  Path.home() / 'Downloads/Re-Fragmented',
                  Path.home() / 'Downloads/Client']
    source = next((x for x in candidates if x != install and
                   (x / executable.name).is_file()), None)
    print('\nSetup instructions (run in a terminal):')
    if runner == 'proton':
        print(f'mkdir -p {q(str(install))}')
        if source is not None:
            print(f'cp -rL {q(str(source) + "/.")} {q(str(install) + "/")}')
        else:
            print('# Change this path to the folder containing Re-Fragment Launcher.exe:')
            print('SOURCE="$HOME/Downloads/Re-Fragmented"')
            print(f'cp -rL "$SOURCE/." {q(str(install) + "/")}')
        print('# Then launch directly with this script (Proton initializes automatically):')
        print(f'python3 {q(Path(__file__).name)}')
    else:
        print(f'export WINEPREFIX={q(str(wine_prefix_dir))}')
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
    print(f'Runner: {runner}' + (f' ({proton_dir})' if runner == 'proton' and proton_dir else ''), flush=True)
    print(f'Checking installation: {install}', flush=True)
    problems = []

    try:
        relative = install.relative_to(drive_c)
        install.resolve().relative_to(drive_c.resolve())
    except ValueError:
        problems.append(f'Installation must be inside the selected {"Proton pfx/" if runner == "proton" else "Wine prefix "}drive_c ({drive_c}).')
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
    if runner == 'proton':
        if proton_dir is None or not (proton_dir / 'proton').is_file():
            p.error('Proton / Proton-GE not found. Pass --proton-path /path/to/Proton-or-GE-Proton or install Proton-GE into ~/.local/share/Steam/compatibilitytools.d.')
    else:
        if not shutil.which('wine'):
            p.error('Wine not found in PATH. Install Wine first (or pass --runner proton), then rerun this script.')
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
    wineserver = get_wineserver_bin()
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
        print(f'Warning: unable to wait for Wine/Proton: {exc}; automatic exit disabled.', file=sys.stderr, flush=True)


def start_launcher():
    if a.no_launch:
        return None
    env = os.environ.copy()
    env['WINEPREFIX'] = str(wine_prefix_dir)
    env.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
    win_exe = 'C:\\' + str(install.relative_to(drive_c)).replace('/', '\\') + '\\' + executable.name

    if runner == 'proton':
        if proton_dir is None or not (proton_dir / 'proton').is_file():
            p.error('Proton / Proton-GE not found. Pass --proton-path /path/to/Proton-or-GE-Proton.')
        compat_data_path.mkdir(parents=True, exist_ok=True)
        # Ensure Windows system directories exist before Proton copies runtime DLLs
        (wine_prefix_dir / 'drive_c/windows/system32').mkdir(parents=True, exist_ok=True)
        (wine_prefix_dir / 'drive_c/windows/syswow64').mkdir(parents=True, exist_ok=True)
        env['STEAM_COMPAT_DATA_PATH'] = str(compat_data_path)
        env['STEAM_COMPAT_CLIENT_INSTALL_PATH'] = str(steam_root)
        env.setdefault('SteamAppId', '0')
        env.setdefault('SteamGameId', 'refragmented')
        cmd = [str(proton_dir / 'proton'), 'run', win_exe]
    else:
        cmd = ['wine', win_exe]

    try:
        proc = subprocess.Popen(cmd, cwd=install, env=env, start_new_session=True)
    except OSError as exc:
        p.error(f'Unable to start {runner}: {exc}')
    print(f'Launcher started via {runner} (PID {proc.pid}).', flush=True)
    if not a.no_auto_exit:
        threading.Thread(target=watch_wine, args=(env, proc), daemon=True).start()
    return proc


def get_game_pids():
    """Return PIDs of Re-Fragment.exe running inside the target Wine or Proton prefix."""
    valid_prefixes = {str(wine_prefix_dir.resolve()), str(compat_data_path.resolve())}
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
                if str(Path(proc_prefix).expanduser().resolve()) in valid_prefixes:
                    pids.add(int(entry.name))
                continue
            proc_compat = next(
                (item[23:].decode(errors='replace') for item in environ if item.startswith(b'STEAM_COMPAT_DATA_PATH=')),
                None
            )
            if proc_compat is not None:
                if str(Path(proc_compat).expanduser().resolve()) in valid_prefixes:
                    pids.add(int(entry.name))
                continue
            try:
                cwd = os.readlink(os.path.join(entry.path, 'cwd'))
                if cwd == target_cwd or any(cwd.startswith(vp + os.sep) for vp in valid_prefixes):
                    pids.add(int(entry.name))
                    continue
            except OSError:
                pass
            fd_dir = os.path.join(entry.path, 'fd')
            for fd_entry in os.scandir(fd_dir):
                try:
                    target = os.readlink(fd_entry.path)
                    if any(target.startswith(vp + os.sep) for vp in valid_prefixes):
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


def ensure_wayland_worker_installed(sudo):
    """Check if the Wayland input worker is installed; if missing, offer to invoke the installer helper."""
    worker_path = Path('/usr/local/libexec/refragmented/input-worker.py')
    if worker_path.is_file():
        return

    helper = find_wayland_helper_script()
    if helper is None:
        p.error('Wayland input worker not installed and wayland-worker.sh was not found nearby. Run: sudo sh wayland-worker.sh --install')

    if a.non_interactive or not sys.stdin.isatty():
        p.error(f'Wayland input worker not installed. Run: sudo sh {shlex.quote(str(helper))} --install')

    print('\nWayland input worker is not installed (/usr/local/libexec/refragmented/input-worker.py).', flush=True)
    print(f'Found installer helper: {helper}', flush=True)
    print('  1) Install Wayland worker now (password required at each launch)', flush=True)
    print('  2) Install Wayland worker with scoped passwordless sudoers rule (interactive prompt)', flush=True)
    print('  3) Cancel and exit', flush=True)

    while True:
        try:
            raw = input('Select an option [1-3] (default: 1): ').strip()
        except EOFError:
            raw = '3'
        if raw in ('', '1'):
            install_flag = '--install'
            break
        if raw == '2':
            install_flag = '--install-passwordless'
            break
        if raw == '3':
            sys.exit(1)
        print('Invalid selection. Enter 1, 2, or 3.', flush=True)

    print(f'Invoking {helper.name} {install_flag} via sudo...', flush=True)
    res = subprocess.run([sudo, '/bin/sh', str(helper), install_flag])
    if res.returncode != 0 or not worker_path.is_file():
        p.error(f'Wayland worker installation failed (exit code {res.returncode}).')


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
    held = set(); enabled = False; buttons = 0; rem = [0., 0.]
    scroll_zoom = a.scroll_zoom
    retry_until = 0.; next_retry = 0.

    f8_armed = True; f8_released_at = None
    f9_armed = True; f9_released_at = None
    game_pids = set(); last_pid_scan = 0.
    def key(k, on):
        if on == (k in held): return
        xtest.fake_input(d, X.KeyPress if on else X.KeyRelease, keys[k]); d.sync()
        if on: held.add(k)
        else: held.discard(k)
    def release():
        for k in list(held): key(k, False)
    def focused():
        try:
            w = d.get_input_focus().focus
            while hasattr(w, 'id') and w.id != root.id:
                if is_x11_window_game(d, w, game_pids): return w
                w = w.query_tree().parent
        except Exception: pass
        return None
    def down(k, bitmap):
        n = keys[k]; return bool(bitmap[n // 8] & (1 << (n % 8)))
    launcher = start_launcher()
    print('X11 backend active. Focus the game and press F8 to toggle mouse look, F9 to toggle scroll wheel mode (I/K). Left click: Circle, right click: Cross, middle click: Square. Tab: Triangle, Space: Cross. Ctrl+C here exits.', flush=True)
    try:
        while True:
            if wine_exited.is_set():
                print('Wine/Proton prefix closed. Exiting helper.', flush=True)
                break
            if launcher is not None:
                launcher.poll()
            now = time.monotonic()
            if now - last_pid_scan >= 1.0:
                game_pids = get_game_pids()
                last_pid_scan = now
            w = focused(); bitmap = d.query_keymap()
            toggle = down('F8', bitmap); toggle_scroll = down('F9', bitmap)
            if toggle:
                f8_released_at = None
                pressed = f8_armed
                f8_armed = False
            else:
                pressed = False
                if f8_released_at is None: f8_released_at = now
                if now - f8_released_at >= 0.25: f8_armed = True
            if toggle_scroll:
                f9_released_at = None
                f9_pressed = f9_armed
                f9_armed = False
            else:
                f9_pressed = False
                if f9_released_at is None: f9_released_at = now
                if now - f9_released_at >= 0.25: f9_armed = True
            if w and f9_pressed:
                scroll_zoom = not scroll_zoom
                rem[1] = 0.
                key('i', False)
                key('k', False)
                print(f'Scroll zoom (I/K on wheel): {scroll_zoom}', flush=True)
            if not w:
                retry_until = 0.
                release()
                if enabled: enabled = False; d.ungrab_pointer(X.CurrentTime); d.sync()
                buttons = 0
            elif pressed:
                if enabled or retry_until:
                    retry_until = 0.
                    release(); buttons = 0; d.ungrab_pointer(X.CurrentTime); d.sync(); enabled = False
                    print('Mouse look: False', flush=True)
                else:
                    retry_until = now + 3.0
                    next_retry = now
            if w and retry_until and now >= next_retry and f8_armed and not toggle:
                result = w.grab_pointer(False, X.PointerMotionMask | X.ButtonPressMask | X.ButtonReleaseMask, X.GrabModeAsync, X.GrabModeAsync, w, X.NONE, X.CurrentTime)
                if result == X.GrabSuccess:
                    retry_until = 0.
                    enabled = True; g = w.get_geometry(); cx = g.width // 2; cy = g.height // 2; w.warp_pointer(cx, cy); d.sync(); rem = [0., 0.]
                    print('Mouse look: True', flush=True)
                elif result in (X.AlreadyGrabbed, X.GrabFrozen) and now < retry_until:
                    next_retry = now + 0.1
                else:
                    retry_until = 0.
                    print('Pointer grab failed:', result, flush=True)
                    print('Mouse look: False', flush=True)
            if retry_until and now >= retry_until:
                retry_until = 0.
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
                q = w.query_pointer(); dx = q.win_x - cx; dy = q.win_y - cy
                if dx or dy: w.warp_pointer(cx, cy); d.sync()
                rem[0] = max(-0.12, min(0.12, rem[0] + dx * a.sensitivity * .003))
                if not scroll_zoom:
                    rem[1] = max(-0.12, min(0.12, rem[1] + dy * a.sensitivity * .003 * (-1 if a.invert_y else 1)))
                for index, neg, pos in [(0, 'j', 'l'), (1, 'i', 'k')]:
                    v = rem[index]; key(neg, v < -.001); key(pos, v > .001)
                    rem[index] = max(0, v - .01) if v > 0 else min(0, v + .01)
            time.sleep(.01)
    except KeyboardInterrupt: pass
    finally:
        release(); d.ungrab_pointer(X.CurrentTime); d.sync(); d.close()


def run_evdev():
    if os.geteuid() == 0:
        p.error('Run the companion as your normal desktop user, not root.')
    sudo = shutil.which('sudo')
    if not sudo:
        p.error('sudo is required to authorize and install the Wayland input worker.')
    ensure_wayland_worker_installed(sudo)
    worker_path = Path('/usr/local/libexec/refragmented/input-worker.py')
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

    can_run_passwordless = subprocess.run(
        [sudo, '-n', '-l', '-u', 'refragmented-input', '--', *worker_args],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0

    sudo_flag = '-n' if can_run_passwordless else '-k'
    command = [sudo, sudo_flag, '-u', 'refragmented-input', '-H', '--', *worker_args]
    if can_run_passwordless:
        print('Starting the isolated Wayland input worker via scoped passwordless rule. Wine/Proton will run as your normal user.', flush=True)
    else:
        print('Authorizing the isolated Wayland input worker (password required). Wine/Proton will run as your normal user.', flush=True)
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
                print('Wine/Proton prefix closed. Exiting helper.', flush=True)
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
