# ReFragmented Linux Toolkit

An unofficial Linux companion utility for [.hack//Re-Fragment](https://discord.gg/nSXtMQHRjs) that combines guided Wine installation setup, automatic launcher startup, and improved mouse and keyboard controls with a single-script X11 backend and an optional installed Wayland input worker.

No game executable modifications are required. The toolkit does not distribute the game or its assets.

## Features

- Mouse-controlled camera using the game's existing camera key bindings.
- Optional `--scroll-zoom` mode (and in-game **F9** hotkey toggle) to detach vertical camera keys (`I`/`K`) from vertical mouse motion and bind them to the mouse scroll wheel instead, tunable via `--scroll-step`.
- Left, right, and middle mouse button mappings, plus Tab and Space aliases.
- F8 mouse capture toggle with automatic capture retries and debouncing on X11.
- Automatic game process and window detection from `Re-Fragment.exe` (via `WM_CLASS`, `_NET_WM_PID`, and Wine prefix `/proc` matching, surviving version/title changes across patches).
- Automatic mouse release and input lockdown when the game loses focus or exits on both X11 and Wayland.
- Native Wayland support through a separately authorized, focus-locked evdev/uinput worker, with device reconnection and capture release if the last keyboard or captured mouse is lost.
- Optional opt-in scoped passwordless worker authorization (`--install-passwordless`) with interactive security confirmation, defaulting to standard password-prompted `sudo` (`--install`).
- Automatic helper shutdown when the Wine prefix exits.
- Configurable mouse sensitivity and vertical inversion.
- Wine launcher startup using the correct installation directory.
- Installation validation, symbolic link detection, and guided setup commands.
- Backend-specific dependency checks for Wine, Python Xlib/XTEST or Python evdev.

## Requirements

- Linux with an X11 or Wayland desktop session.
- Python 3 and the dependency for your selected backend.
- Wine installed and available on your PATH.
- Your own extracted, functional .hack//Re-Fragment installation.

### X11 setup

On Ubuntu or Debian:

```bash
sudo apt install python3 python3-xlib
```

The X11 backend requires XTEST but no raw input device permissions. On other distributions, install Python Xlib using your package manager or install `python-xlib` in a virtual environment.

### Wayland setup

On Ubuntu, Debian, or Pop!_OS (system Python is required for the installed worker, and `python3-xlib` is required so the companion can verify XWayland game window focus):

```bash
sudo apt install python3 python3-evdev python3-xlib sudo
```

On other distributions, install the equivalent system packages. The installer targets Linux systems with udev, an `input` group for physical input devices, and standard `sudo`, `useradd`, `runuser`, `pgrep` and `modprobe` utilities. Install the system package rather than a user-local Python package for the worker.

Download or extract the toolkit, review the script code, then run from its directory:

```bash
sudo sh wayland-worker.sh --install
```

The default `--install` creates a dedicated non-login `refragmented-input` service account, grants that account (not your desktop user) access to the `input` group, installs administrator-owned worker code under `/usr/local/libexec/refragmented`, and configures `/dev/uinput` for the worker's private primary group. It does **not** install a sudoers rule or grant your desktop user any new group membership, so `sudo` will prompt for your password at each launch. Re-run `sudo sh wayland-worker.sh --install` after updating the script; stop any running worker first.

#### Optional: Scoped passwordless launch (`--install-passwordless`)

If you prefer not to type your password every time you launch the game on Wayland, you can opt into a narrowly scoped `sudoers` rule (`/etc/sudoers.d/refragmented-worker`):

```bash
sudo sh wayland-worker.sh --install-passwordless
```

This displays a security notice explaining the exact rule and residual risks, and requires interactive confirmation (`[y/N]`) before writing `/etc/sudoers.d/refragmented-worker` (validated with `visudo -cf`). Your desktop user still receives **no** direct `input` group membership or `/dev/uinput` permissions, and the rule permits running **only** `/usr/bin/python3 -I -u /usr/local/libexec/refragmented/input-worker.py` as `refragmented-input`. Declining the prompt—or re-running `sudo sh wayland-worker.sh --install`—removes the drop-in and returns to standard password-prompted mode.

Launch normally from a terminal in your graphical session:

```bash
python3 refragmented-linux.py --backend evdev
```

By default, the companion invokes the protected worker using `sudo -k -u refragmented-input`, requesting fresh authorization under the system's sudo policy. If you opted into `--install-passwordless` and `sudo -n -l` verifies the scoped rule is active, the companion automatically uses `sudo -n` instead. The worker never runs as root, launches Wine, or accepts arbitrary input-injection commands. Wine starts from the normal desktop process after the worker is ready and does not inherit the worker's group credentials. The worker closes its devices when the companion disconnects or its heartbeat expires (normally within ten seconds of the last heartbeat).

**Security and limitations:** The Wayland worker is fail-closed and locked to the game: the companion verifies that `Re-Fragment.exe` is running in the target Wine prefix and that the game window (`re-fragment.exe`) is actively focused before allowing mouse capture or virtual key injection. If the game loses focus or exits, the worker immediately releases the mouse and all virtual keys. However, while authorized, the worker still has raw device permissions; only install trusted releases and authorize the worker when you intend to use it. Existing group memberships, ACLs, sudo policy and other tools can independently grant input access. X11 users do not need the worker or any of these permissions. Do not run the companion or Wine as root.

#### Migrating from older Wayland instructions

If you previously installed an older, broad passwordless sudoers drop-in, remove it and validate the remaining sudo configuration:

```bash
sudo rm -f /etc/sudoers.d/refragmented
sudo visudo -c
```

If you previously added your desktop user to the `input` group solely for this helper, remove that membership:

```bash
sudo gpasswd -d "$USER" input
```

If you created the old `/etc/udev/rules.d/99-refragmented-uinput.rules` solely for this helper, remove it. An even earlier setup used `/etc/udev/rules.d/99-uinput.rules`; inspect that file and remove it only if it was created solely for this project. Do not remove another application's rules or group grants.

```bash
sudo rm -f /etc/udev/rules.d/99-refragmented-uinput.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput
```

Install or reinstall the new worker after removing old rules. Fully log out of all sessions and back in (or reboot) after removing group membership: already-running processes retain their old supplementary groups. Check `id -nG` in a new terminal and inspect `/dev/uinput` permissions. The worker's group should be `refragmented-input` and its mode should be `0660`; if other rules override this, consult your administrator.

#### Removing the worker

Stop the companion and run:

```bash
sudo sh wayland-worker.sh --uninstall
```

This removes the dedicated account, installed worker, optional `/etc/sudoers.d/refragmented-worker` rule, and the project's udev and module-load configuration. It does not modify unrelated input grants. Reboot if needed to ensure device permissions reflect your distribution's remaining rules. X11 can still run without any installed worker.

Wayland capture automatically ungrabs the mouse and disables custom controls whenever the game window loses focus, closes, or is not running. Use a relative mouse and a separate F8-capable keyboard event device; devices combining keyboard and relative mouse events on one node are not used as the F8 keyboard. XWayland may work with the X11 backend, but mouse capture is not guaranteed.

## Quick start

For X11, download `refragmented-linux.py`; for Wayland, install the worker as described above first. Run the companion from a terminal:

```bash
python3 refragmented-linux.py
```

Alternatively:

```bash
chmod +x refragmented-linux.py
./refragmented-linux.py
```

The script checks your installation and starts the Wine launcher automatically if validation passes. Once the game opens, focus the game window and press **F8** to enable mouse look. Press F8 again to release the mouse. Press **F9** while focused in-game to toggle whether `I` and `K` are controlled by vertical mouse movement or the mouse scroll wheel.

## First-time Wine setup

The default Wine prefix is `~/.wine-refragmented`, and the expected installation is:

```text
~/.wine-refragmented/drive_c/Games/Re-Fragmented/
├── Re-Fragment Launcher.exe
└── Data/
    └── Re-Fragment.exe
```

Other game files must also be present; the tree only shows the two executables checked by the script.

If the launcher reports **Linked installation paths are unsupported**, or your game is installed outside the prefix, copy the complete extracted installation into the Wine C: drive. The helper prints tailored commands when validation fails. For example, assuming the source is in `~/Downloads/Re-Fragmented`:

```bash
export WINEPREFIX="$HOME/.wine-refragmented"
wineboot -u
mkdir -p "$WINEPREFIX/drive_c/Games/Re-Fragmented"
cp -rL "$HOME/Downloads/Re-Fragmented/." \
    "$WINEPREFIX/drive_c/Games/Re-Fragmented/"
cd "$WINEPREFIX/drive_c/Games/Re-Fragmented"
wine 'C:\Games\Re-Fragmented\Re-Fragment Launcher.exe'
```

Adjust the source path as needed. Use a real, non-symlinked destination directory. The `-L` option follows symbolic links while copying; the original installation remains intact. Copying into an existing directory can overwrite files, so back up any existing installation or configuration first.

Complete any required Wine runtime and game launcher setup, then close the launcher and rerun the helper. If a fresh Wine prefix needs .NET Framework 4.8 for the launcher, you can try the following with Winetricks installed:

```bash
WINEPREFIX="$HOME/.wine-refragmented" winetricks -q dotnet48
```

Adjust the prefix if you use a custom one. This is a launcher runtime workaround, not a requirement for the input helper. The toolkit does not install Wine, download the game, install .NET runtimes, or automatically copy files.

## Controls

| Input | Action |
| --- | --- |
| W / A / S / D | Movement |
| Mouse movement | Camera (horizontal & vertical by default; horizontal only when scroll zoom mode is active) |
| Mouse scroll wheel | Vertical camera / zoom (`I` / `K`) when scroll zoom mode is active |
| Left mouse button | Circle / confirm (X) |
| Right mouse button | Cross / cancel (Z) |
| Middle mouse button | Square (F) |
| Tab | Triangle / menu (M) |
| Space | Cross (Z) |
| F8 | Toggle mouse capture |
| F9 | Toggle scroll wheel mode (`I`/`K` on scroll wheel vs. vertical mouse movement) |

On X11, Tab and Space aliases also work when mouse capture is disabled, provided the game is focused. On evdev, all custom mappings are active only while capture is enabled and the game window is focused; F8 or switching away from the game releases the mouse and disables them. Normal keyboard and game controller inputs remain available. The helper translates mouse motion into I/J/K/L camera inputs rather than implementing native analog mouse aiming.

Press Ctrl+C in the helper's terminal to stop it and release captured input. This does not intentionally close the game. By default, the helper waits for the launcher process and then for the selected Wine prefix to exit, including any other Wine programs running in that prefix. Use `--no-auto-exit` to keep the helper running. With `--no-launch`, automatic exit monitoring is disabled.

## Command-line options

| Option | Description | Default |
| --- | --- | --- |
| `--sensitivity FLOAT` | Positive mouse sensitivity multiplier | `1.0` |
| `--invert-y` | Reverse vertical camera / scroll direction | Off |
| `--scroll-zoom` | Start with `I`/`K` keys detached from vertical mouse movement and mapped to the scroll wheel instead (toggleable in-game with `F9`) | Off |
| `--scroll-step FLOAT` | Positive multiplier for scroll wheel `I`/`K` key hold duration | `1.0` |
| `--wine-prefix PATH` | Select a Wine prefix | `~/.wine-refragmented` |
| `--install-dir PATH` | Override installation directory (inside prefix `drive_c`) | `drive_c/Games/Re-Fragmented` within the prefix |
| `--no-launch` | Run only the input helper; skips installation validation unless combined with `--check-only` | Off |
| `--check-only` | Validate installation and Wine availability without opening an input backend or launching | Off |
| `--title TEXT` | Optional case-insensitive window title substring override (auto-detected from `Re-Fragment.exe` PID and `WM_CLASS` by default) | `None` |
| `--help` | Display available arguments | — |
| `--no-auto-exit` | Keep running after the Wine prefix exits | Off |
| `--backend {auto,x11,evdev}` | Automatically detect the session or force a specific input backend | `auto` |

Examples:

```bash
python3 refragmented-linux.py --sensitivity 1.5
python3 refragmented-linux.py --invert-y
python3 refragmented-linux.py --scroll-zoom --scroll-step 1.5
python3 refragmented-linux.py --check-only
python3 refragmented-linux.py --no-launch
python3 refragmented-linux.py --backend evdev
python3 refragmented-linux.py --backend x11 --no-auto-exit
python3 refragmented-linux.py --wine-prefix "$HOME/.wine-custom"
```

## Troubleshooting

### Python reports `No module named 'Xlib'`

Install Python Xlib for the Python interpreter you are using. On Ubuntu-based distributions, use `sudo apt install python3-xlib` with the system Python.

### Linked installation paths are unsupported

Follow the first-time Wine setup above. The launcher may reject linked directories or files; placing the installation directly inside the Wine C: drive resolved this issue in the original setup.

### Wine logs `CoGetContextToken apartment not initialised`

This COM message may be secondary to another launcher error. Check the launcher dialog and other terminal output before treating it as the root cause.

### Mouse capture fails or F8 does nothing

Make sure the actual game window is focused, not the launcher. Press and release F8.

On X11, the helper waits for a stable release and retries temporary pointer-grab failures for up to three seconds. Check whether another application holds the pointer. The helper automatically detects the window via `Re-Fragment.exe` PID and `WM_CLASS`; if automatic detection fails, use `--title` with a window title substring.

On evdev, check the terminal for capture errors and verify mouse, keyboard and uinput permissions. Ensure `Re-Fragment.exe` is running in the configured Wine prefix and the game window (`re-fragment.exe`) is actively focused (the worker will refuse to capture if unfocused). Make sure `python3-xlib` is installed so the companion can read XWayland window focus. The helper requires a separate F8-capable keyboard event device and a relative mouse. If the last keyboard or captured mouse disconnects, capture is released; reconnect the devices and press F8 again. A newly connected mouse whose grab fails will not generate custom input. Toggle capture off and on to retry a failed grab.

### Cannot connect to X11 / XTEST unavailable

Run the helper from your graphical desktop session. The X11 backend requires an X11 display with XTEST. On a native Wayland session, configure the evdev backend and use `--backend evdev` if automatic detection is incorrect.

### Permission denied opening input devices / uinput

Follow the Wayland setup above, confirm the worker is installed, and check its service-account permissions and your sudo authorization. If migrating, remove old grants and conflicting rules as documented. Do not launch the companion with sudo to work around permission errors.

### The launcher opens but the game does not start

Test the launcher independently using the same Wine prefix. The toolkit cannot repair missing game files, runtime dependencies, or launcher configuration errors.

## Contributing

Bug reports and improvements are welcome. When reporting a problem, include your Linux distribution, Wine version, desktop session type (X11 or Wayland), Python version, and relevant terminal output. Remove personal paths or sensitive information if necessary.

## Disclaimer

This is an unofficial community utility and is not affiliated with the developers or rights holders of .hack or Re-Fragment. Game files and required runtimes are not included. Compatibility may vary with Wine versions and desktop environments.
