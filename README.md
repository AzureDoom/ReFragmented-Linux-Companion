# ReFragmented Linux Toolkit

An unofficial Linux companion utility for [.hack//Re-Fragment](https://discord.gg/nSXtMQHRjs) that combines guided Wine, Proton, and Proton-GE installation setup, automatic launcher startup, desktop/Steam shortcut creation, and improved mouse and keyboard controls with a single-script X11 backend and an optional installed Wayland input worker.

No game executable modifications are required. The toolkit does not distribute the game or its assets.

## Features

- Mouse-controlled camera using the game's existing camera key bindings.
- Optional `--scroll-zoom` mode (and in-game **F9** hotkey toggle) to detach vertical camera keys (`I`/`K`) from vertical mouse motion and bind them to the mouse scroll wheel instead, tunable via `--scroll-step`.
- Left, right, and middle mouse button mappings, plus Tab and Space aliases.
- F8 mouse capture toggle with automatic capture retries and debouncing on X11.
- Automatic game process and window detection from `Re-Fragment.exe` (via `WM_CLASS`, `_NET_WM_PID`, and Wine/Proton prefix `/proc` matching, surviving version/title changes across patches).
- Automatic mouse release and input lockdown when the game loses focus or exits on both X11 and Wayland.
- Native Wayland support through a separately authorized, focus-locked evdev/uinput worker, with automatic installation prompting when `wayland-worker.sh` is present alongside `refragmented-linux.py`, clean `--reinstall` / `--reinstall-passwordless` (`--reinstall-worker`) support, and device reconnection and capture release if the last keyboard or captured mouse is lost.
- Optional opt-in scoped passwordless worker authorization (`--install-passwordless`) with interactive security confirmation, defaulting to standard password-prompted `sudo` (`--install`).
- Automatic helper shutdown when the Wine or Proton prefix exits.
- Configurable mouse sensitivity and vertical inversion.
- Automatic detection of **Wine**, **Valve Proton**, and **Proton-GE** (`GE-Proton`), with an interactive `1, 2, 3...` menu when multiple prefixes, runners, or Proton builds are detected.
- Automatic save prompt whenever `~/.config/refragmented-linux/config.json` does not exist yet (plus `--save-defaults`), storing your preferred runner, prefix, Proton build, and input options for unattended future launches.
- Built-in `.desktop` application menu and Steam non-Steam game shortcut creator (`--create-shortcuts`, `--desktop-icon`, `--remove-shortcuts`) with automatic terminal handling for first-time runs and password-protected Wayland authorization.
- Full interactive toolkit cleanup (`--cleanup`) with an itemized warning and confirmation prompt to uninstall the Wayland worker (`wayland-worker.sh --uninstall`), delete `config.json`, and remove all created shortcuts.
- Installation validation, symbolic link detection, and guided setup commands.
- Backend-specific dependency checks for Wine/Proton, Python Xlib/XTEST or Python evdev.

## Requirements

- Linux with an X11 or Wayland desktop session.
- Python 3 and the dependency for your selected backend.
- **Wine**, **Valve Proton**, or **Proton-GE** installed on your system (Wine available on your `PATH`, or Proton/Proton-GE installed via Steam or `compatibilitytools.d`).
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

#### Automatic or manual worker installation

If you launch `refragmented-linux.py` on Wayland (or with `--backend evdev`) before installing the worker, it automatically detects `wayland-worker.sh` in the same directory or current working directory and prompts you to install it via `sudo` (`--install` or `--install-passwordless`) before continuing.

You can also review the script code and install it manually beforehand from its directory:

```bash
sudo sh wayland-worker.sh --install
```

The default `--install` creates a dedicated non-login `refragmented-input` service account, grants that account (not your desktop user) access to the `input` group, installs administrator-owned worker code under `/usr/local/libexec/refragmented`, and configures `/dev/uinput` for the worker's private primary group. It does **not** install a sudoers rule or grant your desktop user any new group membership, so `sudo` will prompt for your password at each launch.

#### Updating or reinstalling the worker (`--reinstall` / `--reinstall-worker`)

Stop any running worker first, then run a clean reinstall either via the companion script:

```bash
python3 refragmented-linux.py --reinstall-worker
```

or directly from the worker helper's directory:

```bash
sudo sh wayland-worker.sh --reinstall
```

`--reinstall` (and `--reinstall-worker`) removes the existing worker script, udev/module rules, `refragmented-input` service account, and any existing `sudoers` drop-in, then runs a fresh `--install` from scratch without preserving prior settings. Use `sudo sh wayland-worker.sh --reinstall-passwordless` to perform a clean reinstall and enable or re-confirm the scoped passwordless `sudoers` rule.

#### Optional: Scoped passwordless launch (`--install-passwordless`)

If you prefer not to type your password every time you launch the game on Wayland, you can opt into a narrowly scoped `sudoers` rule (`/etc/sudoers.d/refragmented-worker`)—either when prompted during first launch or by running:

```bash
sudo sh wayland-worker.sh --install-passwordless
```

This displays a security notice explaining the exact rule and residual risks, and requires interactive confirmation (`[y/N]`) before writing `/etc/sudoers.d/refragmented-worker` (validated with `visudo -cf`). Your desktop user still receives **no** direct `input` group membership or `/dev/uinput` permissions, and the rule permits running **only** `/usr/bin/python3 -I -u /usr/local/libexec/refragmented/input-worker.py` as `refragmented-input`. Declining the prompt—or re-running `sudo sh wayland-worker.sh --install`—removes the drop-in and returns to standard password-prompted mode.

Launch normally from a terminal in your graphical session:

```bash
python3 refragmented-linux.py --backend evdev
```

By default, the companion invokes the protected worker using `sudo -k -u refragmented-input`, requesting fresh authorization under the system's sudo policy. If you opted into `--install-passwordless` and `sudo -n -l` verifies the scoped rule is active, the companion automatically uses `sudo -n` instead. The worker never runs as root, launches Wine/Proton, or accepts arbitrary input-injection commands. Wine or Proton starts from the normal desktop process after the worker is ready and does not inherit the worker's group credentials. The worker closes its devices when the companion disconnects or its heartbeat expires (normally within ten seconds of the last heartbeat).

**Security and limitations:** The Wayland worker is fail-closed and locked to the game: the companion verifies that `Re-Fragment.exe` is running in the target Wine or Proton prefix and that the game window (`re-fragment.exe`) is actively focused before allowing mouse capture or virtual key injection. If the game loses focus or exits, the worker immediately releases the mouse and all virtual keys. However, while authorized, the worker still has raw device permissions; only install trusted releases and authorize the worker when you intend to use it. Existing group memberships, ACLs, sudo policy and other tools can independently grant input access. X11 users do not need the worker or any of these permissions. Do not run the companion, Wine, or Proton as root.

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

Install or reinstall the new worker after removing old rules (`sudo sh wayland-worker.sh --reinstall`). Fully log out of all sessions and back in (or reboot) after removing group membership: already-running processes retain their old supplementary groups. Check `id -nG` in a new terminal and inspect `/dev/uinput` permissions. The worker's group should be `refragmented-input` and its mode should be `0660`; if other rules override this, consult your administrator.

#### Removing the worker & Full Cleanup

Stop the companion and run:

```bash
sudo sh wayland-worker.sh --uninstall
```

This removes the dedicated account, installed worker, optional `/etc/sudoers.d/refragmented-worker` rule, and the project's udev and module-load configuration. It does not modify unrelated input grants. Reboot if needed to ensure device permissions reflect your distribution's remaining rules. X11 can still run without any installed worker.

To perform a complete cleanup of the toolkit in one step—uninstalling the Wayland worker (`sudo sh wayland-worker.sh --uninstall`), deleting `~/.config/refragmented-linux/config.json`, and removing all created `.desktop` entries, wrapper scripts, and Steam shortcuts—run:

```bash
python3 refragmented-linux.py --cleanup
```

`--cleanup` displays an itemized warning of everything that will be removed (noting that your Wine/Proton prefix and game files are left untouched) and requires an interactive `y/N` confirmation before making changes.

Wayland capture automatically ungrabs the mouse and disables custom controls whenever the game window loses focus, closes, or is not running. Use a relative mouse and a separate F8-capable keyboard event device; devices combining keyboard and relative mouse events on one node are not used as the F8 keyboard. XWayland may work with the X11 backend, but mouse capture is not guaranteed.

## Quick start

Download `refragmented-linux.py` (and keep `wayland-worker.sh` in the same folder if using Wayland). Run the companion from a terminal:

```bash
python3 refragmented-linux.py
```

Alternatively:

```bash
chmod +x refragmented-linux.py
./refragmented-linux.py
```

On Wayland, if the input worker is not installed yet, the script will offer to run `wayland-worker.sh` via `sudo` automatically. Next, it detects whether you have Wine, Proton, or Proton-GE installed (presenting a `1, 2, 3...` prompt if multiple options are found), offers to save your resolved configuration if `~/.config/refragmented-linux/config.json` does not exist yet, validates your installation, and starts the launcher. Once the game opens, focus the game window and press **F8** to enable mouse look. Press F8 again to release the mouse. Press **F9** while focused in-game to toggle whether `I` and `K` are controlled by vertical mouse movement or the mouse scroll wheel.

### Creating Desktop & Steam Shortcuts

You can register **ReFragmented** in your desktop application menu (`~/.local/share/applications/refragmented-linux.desktop`) and Steam Library (as a non-Steam game in `shortcuts.vdf`) in one step:

```bash
python3 refragmented-linux.py --create-shortcuts
```

To also place a launcher icon in your `~/Desktop` folder, add `--desktop-icon`:

```bash
python3 refragmented-linux.py --create-shortcuts --desktop-icon
```

Any launch flags passed alongside `--create-shortcuts` (such as `--sensitivity 1.5`, `--invert-y`, `--scroll-zoom`, `--runner`, `--wine-prefix`, or `--backend evdev`) are saved into the launcher wrapper (`~/.local/share/refragmented-linux/launch-refragmented.sh`).

At launch time, the wrapper automatically decides whether to open a terminal window:
- **First-time run** (`~/.config/refragmented-linux/config.json` does not exist yet): Always opens a terminal so you can complete runner/prefix selection and answer the save prompt.
- **Password required** (e.g., Wayland `evdev` backend when `sudo` requires authentication): Opens a terminal so you can enter your password.
- **No password required and `config.json` already exists** (e.g., X11 backend, or Wayland with passwordless `sudo`): Launches silently without opening a terminal window.

Restart Steam if it is running so the new non-Steam shortcut appears in your Library. To remove the generated `.desktop` files, wrapper script, and Steam shortcut later:

```bash
python3 refragmented-linux.py --remove-shortcuts
```

Or to remove the shortcuts, saved `config.json`, and installed Wayland worker together with a confirmation prompt:

```bash
python3 refragmented-linux.py --cleanup
```

### Saving defaults for unattended launches

Whenever `~/.config/refragmented-linux/config.json` does not exist yet (and `--non-interactive` is not passed), `refragmented-linux.py` displays your resolved runner and prefix and automatically prompts **`Save this configuration as your default for future launches? [Y/n]:`**. Answering `Y` (or pressing Enter) writes `~/.config/refragmented-linux/config.json`.

You can also pass `--save-defaults` explicitly at any time to save or overwrite your default configuration:

```bash
# Save Wine as your default runner and launch
python3 refragmented-linux.py --runner wine --save-defaults

# Or save a specific Proton-GE build and prefix without launching yet
python3 refragmented-linux.py --runner proton     --proton-path "$HOME/.local/share/Steam/compatibilitytools.d/GE-Proton9-27"     --wine-prefix "$HOME/.proton-refragmented"     --save-defaults --check-only
```

Once `~/.config/refragmented-linux/config.json` exists, subsequent runs (`python3 refragmented-linux.py`) automatically load and reuse your saved runner, prefix, Proton build, backend, and sensitivity/scroll preferences without prompting again. Explicit command-line flags always override saved defaults for that session. Use `--show-defaults` to inspect the saved config or `--clear-defaults` to reset it (which will trigger the save prompt again on the next interactive run).

## First-time runner setup (Wine, Proton, or Proton-GE)

You can run the game using either standalone **Wine** or **Valve Proton / Proton-GE**.

### Option A: Standalone Wine setup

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
cp -rL "$HOME/Downloads/Re-Fragmented/."     "$WINEPREFIX/drive_c/Games/Re-Fragmented/"
cd "$WINEPREFIX/drive_c/Games/Re-Fragmented"
wine 'C:\Games\Re-Fragmented\Re-Fragment Launcher.exe'
```

If a fresh Wine prefix needs .NET Framework 4.8 for the launcher, you can try the following with Winetricks installed:

```bash
WINEPREFIX="$HOME/.wine-refragmented" winetricks -q dotnet48
```

### Option B: Valve Proton or Proton-GE setup

Proton stores its Wine prefix inside a `pfx/` subdirectory of the `STEAM_COMPAT_DATA_PATH` folder. When using Proton or Proton-GE, the expected layout is:

```text
~/.proton-refragmented/
└── pfx/
    └── drive_c/
        └── Games/
            └── Re-Fragmented/
                ├── Re-Fragment Launcher.exe
                └── Data/
                    └── Re-Fragment.exe
```

1. **Install Proton or Proton-GE:**
   - **Official Valve Proton:** Install any Proton version through Steam (stored under `~/.local/share/Steam/steamapps/common/Proton *`).
   - **Proton-GE (`GE-Proton`):** Extract a release archive (via ProtonUp-Qt or manually) into `~/.local/share/Steam/compatibilitytools.d/` (e.g., `~/.local/share/Steam/compatibilitytools.d/GE-Proton9-27`).
   - When multiple Proton or Proton-GE builds are installed, `refragmented-linux.py` lists them in a `1, 2, 3...` interactive selection menu (sorted with newest **Proton-GE** builds first) and asks whether to save your choice as the default if no config exists yet.
2. **Copy the game into the Proton prefix:**
   Assuming your extracted game files are in `~/Downloads/Re-Fragmented`:

   ```bash
   mkdir -p "$HOME/.proton-refragmented/pfx/drive_c/Games/Re-Fragmented"
   cp -rL "$HOME/Downloads/Re-Fragmented/."        "$HOME/.proton-refragmented/pfx/drive_c/Games/Re-Fragmented/"
   ```

3. **Launch directly with the helper:**
   `refragmented-linux.py` automatically creates the required prefix directories and initializes Proton on first launch:

   ```bash
   # Auto-detect Wine/Proton, prompt if multiple options exist, and offer to save defaults
   python3 refragmented-linux.py

   # Or target a specific Proton prefix / build directly (add --save-defaults to remember it)
   python3 refragmented-linux.py        --proton-path "$HOME/.local/share/Steam/compatibilitytools.d/GE-Proton9-27"        --wine-prefix "$HOME/.proton-refragmented"
   ```

> **Important notes for both Wine and Proton:** Use a real, non-symlinked destination directory inside `drive_c`. The `-L` option follows symbolic links while copying; the original installation remains intact. Copying into an existing directory can overwrite files, so back up any existing installation or configuration first. The toolkit does not install Wine, Proton, or .NET runtimes, download the game, or automatically copy files.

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

Press Ctrl+C in the helper's terminal to stop it and release captured input. This does not intentionally close the game. By default, the helper waits for the launcher process and then for the selected Wine or Proton prefix to exit, including any other programs running in that prefix. Use `--no-auto-exit` to keep the helper running. With `--no-launch`, automatic exit monitoring is disabled.

## Command-line options

| Option | Description | Default |
| --- | --- | --- |
| `--sensitivity FLOAT` | Positive mouse sensitivity multiplier | Saved default or `1.0` |
| `--invert-y` / `--no-invert-y` | Reverse vertical camera / scroll direction (or override a saved `--invert-y` default) | Saved default or Off |
| `--scroll-zoom` / `--no-scroll-zoom` | Start with `I`/`K` keys detached from vertical mouse movement and mapped to the scroll wheel instead (toggleable in-game with `F9`; `--no-scroll-zoom` overrides a saved default) | Saved default or Off |
| `--scroll-step FLOAT` | Positive multiplier for scroll wheel `I`/`K` key hold duration | Saved default or `1.0` |
| `--runner {auto,wine,proton}` | Select compatibility runner (`auto` detects available runners and prompts `1, 2, 3...` if multiple exist) | Saved default or `auto` |
| `--proton-path PATH` | Path to a Proton or Proton-GE directory containing the `proton` executable | Saved default or auto-detected / prompted |
| `--steam-path PATH` | Override Steam installation path used for `STEAM_COMPAT_CLIENT_INSTALL_PATH` | Saved default or auto-detected |
| `--wine-prefix PATH` | Select a Wine prefix or Proton `compatdata` directory | Saved default or auto-detected / prompted |
| `--save-defaults` | Save the resolved runner, prefix, Proton build, backend, and control options to `~/.config/refragmented-linux/config.json` (also offered automatically whenever `config.json` does not exist yet) | Off |
| `--show-defaults` | Display currently saved defaults in `~/.config/refragmented-linux/config.json` and exit | Off |
| `--clear-defaults` | Delete `~/.config/refragmented-linux/config.json` and exit | Off |
| `--create-shortcuts` | Create a `.desktop` application entry and Steam non-Steam game shortcut, then exit | Off |
| `--desktop-icon` | Also copy the `.desktop` shortcut to `~/Desktop` when using `--create-shortcuts` | Off |
| `--remove-shortcuts` | Remove created `.desktop` files, launcher wrapper, and Steam shortcuts, then exit | Off |
| `--cleanup` | Prompt for `y/N` confirmation, uninstall the Wayland worker (`wayland-worker.sh --uninstall`), and remove `config.json` and all created shortcuts | Off |
| `--reinstall-worker` | Reinstall the isolated Wayland input worker via `wayland-worker.sh --reinstall` and exit | Off |
| `--non-interactive` | Automatically choose option #1 without prompting when multiple runners, prefixes, or Proton builds are found | Off |
| `--install-dir PATH` | Override installation directory (inside `drive_c`, or `pfx/drive_c` for Proton) | Saved default or `drive_c/Games/Re-Fragmented` within the prefix |
| `--no-launch` | Run only the input helper; skips installation validation unless combined with `--check-only` | Off |
| `--check-only` | Validate installation and Wine/Proton availability without opening an input backend or launching | Off |
| `--title TEXT` | Optional case-insensitive window title substring override (auto-detected from `Re-Fragment.exe` PID and `WM_CLASS` by default) | Saved default or `None` |
| `--help` | Display available arguments | — |
| `--no-auto-exit` | Keep running after the Wine or Proton prefix exits | Off |
| `--backend {auto,x11,evdev}` | Automatically detect the session or force a specific input backend | Saved default or `auto` |

Examples:

```bash
python3 refragmented-linux.py
python3 refragmented-linux.py --runner wine --save-defaults
python3 refragmented-linux.py --runner proton --proton-path "$HOME/.local/share/Steam/compatibilitytools.d/GE-Proton9-27" --save-defaults --check-only
python3 refragmented-linux.py --show-defaults
python3 refragmented-linux.py --clear-defaults
python3 refragmented-linux.py --create-shortcuts --desktop-icon
python3 refragmented-linux.py --remove-shortcuts
python3 refragmented-linux.py --cleanup
python3 refragmented-linux.py --reinstall-worker
python3 refragmented-linux.py --non-interactive
python3 refragmented-linux.py --sensitivity 1.5
python3 refragmented-linux.py --invert-y
python3 refragmented-linux.py --scroll-zoom --scroll-step 1.5
python3 refragmented-linux.py --check-only
python3 refragmented-linux.py --no-launch
python3 refragmented-linux.py --backend evdev
python3 refragmented-linux.py --backend x11 --no-auto-exit
python3 refragmented-linux.py --wine-prefix "$HOME/.wine-custom"
python3 refragmented-linux.py --runner proton --wine-prefix "$HOME/.proton-refragmented"
```

## Troubleshooting

### Python reports `No module named 'Xlib'`

Install Python Xlib for the Python interpreter you are using. On Ubuntu-based distributions, use `sudo apt install python3-xlib` with the system Python.

### Proton / Proton-GE not found

If `--runner proton` reports that Proton or Proton-GE was not found, verify that Proton is installed in `~/.local/share/Steam/steamapps/common/` or Proton-GE is extracted in `~/.local/share/Steam/compatibilitytools.d/`, or pass `--proton-path /path/to/GE-Proton` explicitly. If Steam is installed in a non-standard location or via Flatpak, pass `--steam-path` as well.

### Linked installation paths are unsupported

Follow the first-time runner setup above. The launcher may reject linked directories or files; placing the installation directly inside the Wine or Proton `drive_c` resolved this issue in the original setup.

### Wine logs `CoGetContextToken apartment not initialised`

This COM message may be secondary to another launcher error. Check the launcher dialog and other terminal output before treating it as the root cause.

### Mouse capture fails or F8 does nothing

Make sure the actual game window is focused, not the launcher. Press and release F8.

On X11, the helper waits for a stable release and retries temporary pointer-grab failures for up to three seconds. Check whether another application holds the pointer. The helper automatically detects the window via `Re-Fragment.exe` PID and `WM_CLASS`; if automatic detection fails, use `--title` with a window title substring.

On evdev, check the terminal for capture errors and verify mouse, keyboard and uinput permissions. Ensure `Re-Fragment.exe` is running in the configured Wine or Proton prefix and the game window (`re-fragment.exe`) is actively focused (the worker will refuse to capture if unfocused). Make sure `python3-xlib` is installed so the companion can read XWayland window focus. The helper requires a separate F8-capable keyboard event device and a relative mouse. If the last keyboard or captured mouse disconnects, capture is released; reconnect the devices and press F8 again. A newly connected mouse whose grab fails will not generate custom input. Toggle capture off and on to retry a failed grab.

### Cannot connect to X11 / XTEST unavailable

Run the helper from your graphical desktop session. The X11 backend requires an X11 display with XTEST. On a native Wayland session, configure the evdev backend and use `--backend evdev` if automatic detection is incorrect.

### Permission denied opening input devices / uinput

Follow the Wayland setup above, confirm the worker is installed, and check its service-account permissions and your sudo authorization. If migrating, remove old grants and conflicting rules as documented. Do not launch the companion with sudo to work around permission errors.

### The launcher opens but the game does not start

Test the launcher independently using the same Wine or Proton prefix. The toolkit cannot repair missing game files, runtime dependencies, or launcher configuration errors.

## Contributing

Bug reports and improvements are welcome. When reporting a problem, include your Linux distribution, Wine/Proton version, desktop session type (X11 or Wayland), Python version, and relevant terminal output. Remove personal paths or sensitive information if necessary.

## Disclaimer

This is an unofficial community utility and is not affiliated with the developers or rights holders of .hack or Re-Fragment. Game files and required runtimes are not included. Compatibility may vary with Wine/Proton versions and desktop environments.
