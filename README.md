# ReFragmented Linux Toolkit

An unofficial Linux companion utility for [.hack//Re-Fragment](https://discord.gg/nSXtMQHRjs) that combines guided Wine, Proton, and Proton-GE installation setup, automatic launcher startup, desktop/Steam shortcut creation, and improved mouse and keyboard controls with a single-script X11 backend and an optional installed Wayland input worker.

No game executable modifications are required. The toolkit does not distribute the game or its assets.

## Features

- Mouse-controlled camera using the game's existing camera key bindings (`I`/`J`/`K`/`L`).
- Optional scroll zoom mode (`--scroll-zoom`, toggled in game with **F9**) that moves the vertical camera keys (`I`/`K`) from vertical mouse movement to the scroll wheel. Scroll speed follows your mouse sensitivity, and you can change it in game with **Shift+F9** / **Ctrl+F9** (saved automatically) or with `--scroll-step`.
- Left, right, and middle mouse button mappings, plus Tab and Space aliases.
- F8 mouse capture toggle with automatic capture retries and debouncing on X11.
- Remappable controls (`--bind`, `--show-bindings`, `--reset-bindings`): move mouse look, scroll zoom, and the four face buttons to other keys or mouse buttons, including the side buttons. The game's own keys stay reserved, and the defaults are unchanged.
- Automatic game window detection from `Re-Fragment.exe` through `WM_CLASS`, `_NET_WM_PID`, and matching the game process to your Wine/Proton prefix in `/proc`, so title changes between patches don't matter. `--title` remains available as an extra match.
- Automatic mouse release when the game loses focus or exits, on both X11 and Wayland.
- Native Wayland support through a separately authorized, focus-locked evdev/uinput worker. `wayland-worker.sh` contains the worker and installs it; the companion offers to run it when the worker is missing.
- Optional scoped passwordless worker launch (`wayland-worker.sh --install-passwordless`) after an interactive security confirmation. The default stays password-prompted `sudo`.
- Automatic helper shutdown when the Wine or Proton prefix exits.
- Configurable mouse sensitivity and vertical inversion.
- Automatic discovery of **System Wine**, **Valve Proton**, **Proton-GE**, **Lutris**, **Bottles**, and **Heroic** runners (newest Proton-GE builds listed first), and of prefixes containing `drive_c/Games/Re-Fragmented`, with a numbered selection prompt when several are found.
- Saved defaults in `~/.config/refragmented-linux/config.json`: runner, prefix, Proton build, Steam path, backend, sensitivity, inversion, and scroll settings. Offered automatically on the first interactive run, and managed with `--save-defaults`, `--show-defaults`, and `--clear-defaults`.
- `.desktop` application menu entry and Steam non-Steam game shortcut (`--create-shortcuts`, `--desktop-icon`, `--remove-shortcuts`), with a launcher wrapper that opens a terminal only when it is needed.
- Full interactive toolkit cleanup (`--cleanup`) and worker reinstall (`--reinstall-worker`).
- Installation validation, symbolic link detection, and guided setup commands.

## Requirements

- Linux with an X11 or Wayland desktop session.
- Python 3.10 or newer and the dependency for your selected backend.
- **Wine**, **Valve Proton**, or **Proton-GE** (Wine on your `PATH`, or Proton/Proton-GE/Lutris/Bottles/Heroic runners in their standard locations).
- Your own extracted, functional .hack//Re-Fragment installation.

### X11 setup

On Ubuntu or Debian:

```bash
sudo apt install python3 python3-xlib
```

The X11 backend requires XTEST but no raw input device permissions. On other distributions, install Python Xlib using your package manager or install `python-xlib` in a virtual environment.

### Wayland setup

On Ubuntu, Debian, or Pop!_OS (system Python is required for the installed worker, and `python3-xlib` lets the companion check that the game window has focus under XWayland):

```bash
sudo apt install python3 python3-evdev python3-xlib sudo
```

On other distributions, install the equivalent system packages. `wayland-worker.sh` targets Linux systems with udev, an `input` group for physical input devices, and standard `sudo`, `useradd`, `runuser`, `pgrep`, `udevadm` and `modprobe` utilities. Install the system package rather than a user-local Python package for the worker.

#### Installing the worker

Keep `wayland-worker.sh` in the same folder as `refragmented-linux.py`. If you launch the companion on Wayland (or with `--backend evdev`) before the worker is installed, it offers to run the installer through `sudo`, with or without the passwordless option. It only looks for the installer next to `refragmented-linux.py`, never in the current directory, because the installer runs as root.

You can also review the script and install the worker yourself from its folder:

```bash
sudo sh wayland-worker.sh --install
```

Running `wayland-worker.sh` without an option only prints its help.

`--install` creates a dedicated non-login `refragmented-input` service account, grants that account (not your desktop user) access to the `input` group, writes the administrator-owned worker to `/usr/local/libexec/refragmented/input-worker.py`, and configures `/dev/uinput` for the worker's private primary group. It does **not** install a sudoers rule or give your desktop user any new group membership, so `sudo` asks for your password at each launch.

#### Updating or reinstalling the worker

Stop any running worker first, then run either of these:

```bash
python3 refragmented-linux.py --reinstall-worker
sudo sh wayland-worker.sh --reinstall
```

If you update the companion but not the worker, the companion notices the version difference at launch and offers to reinstall it.

`--reinstall` and `--uninstall` refuse to run while the worker is running and change nothing; quit the companion first. `--reinstall` checks the requirements first, then removes the existing worker, udev/module rules, service account, and any legacy `/etc/sudoers.d/refragmented` drop-in, and runs a fresh `--install`. If the scoped passwordless rule was set up, it is offered again. `sudo sh wayland-worker.sh --reinstall-passwordless` reinstalls and sets up (or re-confirms) the passwordless rule.

#### Optional: scoped passwordless launch

If you don't want to type your password each time you launch on Wayland, you can opt into a narrowly scoped sudoers rule, either from the companion's install prompt or with:

```bash
sudo sh wayland-worker.sh --install-passwordless
```

The script shows a security notice with the exact rule and the risks you accept, and asks for `y/N` confirmation before it writes `/etc/sudoers.d/refragmented-worker` (validated with `visudo -cf`). The rule lets only your user run `/usr/bin/python3 -I -u /usr/local/libexec/refragmented/input-worker.py` with any worker arguments, only as `refragmented-input`. Your desktop user still gets no `input` group membership or `/dev/uinput` access. Declining, or running `sudo sh wayland-worker.sh --install` again, removes the rule.

Then launch normally from your graphical session:

```bash
python3 refragmented-linux.py --backend evdev
```

The companion asks `sudo -n -l` whether the worker command is allowed without a password. If it is, it starts the worker with `sudo -n`. Otherwise it uses `sudo -k -u refragmented-input`, which asks for your password under your system's sudo policy. The worker never runs as root, never launches Wine/Proton, and never accepts arbitrary input-injection commands. Wine or Proton starts from your normal desktop process after the worker is ready and does not inherit the worker's group credentials.

**Security and limitations:** The worker fails closed and is locked to the game. Several times a second, the companion checks that `Re-Fragment.exe` is running in your selected prefix and that its window has focus, and tells the worker. The worker only captures the mouse and sends keys while that is true. When the game loses focus or exits, the worker releases the mouse and all keys. If the companion stops talking to it for ten seconds, the worker closes its devices and exits. While authorized, the worker still has raw device access, so only install trusted releases and authorize the worker when you mean to use it. Existing group memberships, ACLs, sudo policy, and other tools can grant input access independently. X11 users need neither the worker nor any of these permissions. Do not run the companion, Wine, or Proton as root.

Use a relative mouse and a separate keyboard event device; devices that combine keyboard and relative mouse events on one node are not used as the F8 keyboard. XWayland may work with the X11 backend, but mouse capture is not guaranteed there.

#### Migrating from older Wayland instructions

`--install`, `--reinstall`, and `--uninstall` remove an older broad passwordless drop-in at `/etc/sudoers.d/refragmented` automatically. To remove it by hand and validate the remaining sudo configuration:

```bash
sudo rm -f /etc/sudoers.d/refragmented
sudo visudo -c
```

If you added your desktop user to the `input` group only for this helper, remove that membership:

```bash
sudo gpasswd -d "$USER" input
```

If you created the old `/etc/udev/rules.d/99-refragmented-uinput.rules` only for this helper, remove it. An even earlier setup used `/etc/udev/rules.d/99-uinput.rules`; inspect that file and remove it only if it was created solely for this project. Do not remove another application's rules or group grants.

```bash
sudo rm -f /etc/udev/rules.d/99-refragmented-uinput.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput
```

Install or reinstall the worker after removing old rules. Fully log out of all sessions and back in (or reboot) after removing group membership, because running processes keep their old supplementary groups. Check `id -nG` in a new terminal and inspect `/dev/uinput`: its group should be `refragmented-input` and its mode `0660`. If other rules override this, consult your administrator.

#### Removing the worker and full cleanup

Stop the companion and run:

```bash
sudo sh wayland-worker.sh --uninstall
```

This removes the service account, the installed worker, the scoped `/etc/sudoers.d/refragmented-worker` rule, any legacy `/etc/sudoers.d/refragmented` drop-in, and the project's udev and module-load configuration. It does not modify unrelated input grants. Reboot if needed so device permissions reflect your distribution's remaining rules. X11 still works without the worker.

To clean up everything at once (uninstall the worker, delete `config.json`, and remove all `.desktop` entries, the wrapper script, and the Steam shortcut):

```bash
python3 refragmented-linux.py --cleanup
```

`--cleanup` lists everything it will remove, notes that your Wine/Proton prefix and game files are left untouched, and asks for `y/N` confirmation before changing anything. It must run in a terminal.

## Quick start

Download `refragmented-linux.py`, plus `wayland-worker.sh` in the same folder if you use Wayland. Run the companion from a terminal:

```bash
python3 refragmented-linux.py
```

Alternatively:

```bash
chmod +x refragmented-linux.py
./refragmented-linux.py
```

The script finds your prefixes and runners (showing a numbered menu when there are several), offers to save the result if `~/.config/refragmented-linux/config.json` does not exist yet, validates your installation, and starts the launcher. On Wayland it first offers to install the worker if it is missing. Once the game opens, focus the game window and press **F8** to enable mouse look; press F8 again to release the mouse. Press **F9** in game to switch `I`/`K` between vertical mouse movement and the scroll wheel.

### Saving defaults for unattended launches

The first time you run the companion interactively (no `config.json` yet, and no `--non-interactive`), it shows the resolved runner, prefix, and control settings and asks **`Save this configuration as your default for future launches? [Y/n]:`**. Enter or `Y` saves it.

You can also save or overwrite your defaults at any time with `--save-defaults` (`--save-config` still works):

```bash
# Save Wine as your default runner and launch
python3 refragmented-linux.py --runner wine --save-defaults

# Save a specific Proton-GE build, prefix, and scroll zoom without launching yet
python3 refragmented-linux.py \
    --proton-path "$HOME/.local/share/Steam/compatibilitytools.d/GE-Proton9-27" \
    --wine-prefix "$HOME/.proton-refragmented" \
    --scroll-zoom --save-defaults --check-only
```

Later runs load your saved runner, prefix, Proton build, Steam path, backend, sensitivity, inversion, and scroll settings without prompting. Command-line flags always override saved defaults for that run. `--show-defaults` prints what is saved and `--clear-defaults` deletes it (the save prompt then returns on the next interactive run). If a saved runner has been uninstalled, the companion warns you and detects runners again instead of stopping. Config files written by earlier releases (`"runner": "wine"` or `"proton"` with `proton_path`) still load.

### Creating desktop and Steam shortcuts

You can add **ReFragmented** to your desktop application menu (`~/.local/share/applications/refragmented-linux.desktop`) and to your Steam Library as a non-Steam game in one step:

```bash
python3 refragmented-linux.py --create-shortcuts
```

To also place a launcher icon in `~/Desktop`, add `--desktop-icon`:

```bash
python3 refragmented-linux.py --create-shortcuts --desktop-icon
```

Launch flags given together with `--create-shortcuts` (such as `--sensitivity 1.5`, `--invert-y`, `--scroll-zoom`, `--scroll-step`, `--runner`, `--proton-path`, `--steam-path`, `--wine-prefix`, `--install-dir`, `--backend evdev`, `--title`, or `--no-auto-exit`) are written into the launcher wrapper (`~/.local/share/refragmented-linux/launch-refragmented.sh`). Settings you don't pass come from your saved defaults at launch time.

When launched from the menu or Steam, the wrapper decides whether to open a terminal:
- **First run** (no `config.json` yet): opens a terminal so you can pick a runner and prefix and answer the save prompt.
- **Password required** (Wayland `evdev` backend without the passwordless rule): opens a terminal so you can type your password.
- **Otherwise** (X11, or Wayland with the passwordless rule, and a saved config): launches without a terminal.

The wrapper opens the terminal set in `$TERMINAL` if there is one, then `cosmic-term` on COSMIC, then the first of `x-terminal-emulator`, kitty, alacritty, wezterm, konsole, gnome-terminal, xfce4-terminal, mate-terminal, lxterminal, cosmic-term, or xterm that is installed. Re-run `--create-shortcuts` after updating so the wrapper picks up these changes.

The Steam shortcut is found and updated by its launch command (the wrapper path), so a shortcut of your own that happens to be called "ReFragmented" is never changed or removed. Updating keeps Steam's own data for the shortcut, such as its artwork, play time, and collections. Before the first change, the tool keeps a copy of your original `shortcuts.vdf` as `shortcuts.vdf.refragmented-orig.bak`; `shortcuts.vdf.bak` holds the version before the latest change. Close Steam before creating or removing shortcuts, because Steam can overwrite `shortcuts.vdf` when it exits. Restart Steam afterwards so the shortcut appears.

To remove the `.desktop` files, wrapper script, and Steam shortcut:

```bash
python3 refragmented-linux.py --remove-shortcuts
```

## First-time runner setup (Wine, Proton, or Proton-GE)

You can run the game with standalone **Wine** or with **Valve Proton / Proton-GE**. If the installation check fails, the companion prints setup commands tailored to your runner and prefix.

### Option A: Standalone Wine setup

The default Wine prefix is `~/.wine-refragmented`, and the expected installation is:

```text
~/.wine-refragmented/drive_c/Games/Re-Fragmented/
├── Re-Fragment Launcher.exe
└── Data/
    └── Re-Fragment.exe
```

Other game files must also be present; the tree only shows the two executables the script checks.

If the launcher reports **Linked installation paths are unsupported**, or your game is installed outside the prefix, copy the complete extracted installation into the Wine C: drive. For example, with the source in `~/Downloads/Re-Fragmented`:

```bash
export WINEPREFIX="$HOME/.wine-refragmented"
wineboot -u
mkdir -p "$WINEPREFIX/drive_c/Games/Re-Fragmented"
cp -rL "$HOME/Downloads/Re-Fragmented/." \
    "$WINEPREFIX/drive_c/Games/Re-Fragmented/"
cd "$WINEPREFIX/drive_c/Games/Re-Fragmented"
wine 'C:\Games\Re-Fragmented\Re-Fragment Launcher.exe'
```

The launcher (`Re-Fragment Launcher.exe`) is a .NET Framework 4.8 program, so a fresh Wine prefix needs .NET 4.8 before the launcher will open. Install it once with Winetricks:

```bash
WINEPREFIX="$HOME/.wine-refragmented" winetricks -q dotnet48
```

The game client (`Data/Re-Fragment.exe`) doesn't need .NET.

### Option B: Valve Proton or Proton-GE setup

Proton keeps its Wine prefix in a `pfx/` subfolder of the `STEAM_COMPAT_DATA_PATH` folder. The expected layout is:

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
   - **Valve Proton:** install any Proton version through Steam (stored under `steamapps/common/Proton *`).
   - **Proton-GE (`GE-Proton`):** extract a release (with ProtonUp-Qt or by hand) into `~/.local/share/Steam/compatibilitytools.d/`, for example `~/.local/share/Steam/compatibilitytools.d/GE-Proton9-27`.
   - Run `python3 refragmented-linux.py --list-runners` to see every detected Wine, Proton, Proton-GE, Lutris, Bottles, and Heroic runner. `--runner proton` picks among Proton builds only, with the newest Proton-GE first.
2. **Copy the game into the Proton prefix**, assuming your extracted game is in `~/Downloads/Re-Fragmented`:

   ```bash
   mkdir -p "$HOME/.proton-refragmented/pfx/drive_c/Games/Re-Fragmented"
   cp -rL "$HOME/Downloads/Re-Fragmented/." \
       "$HOME/.proton-refragmented/pfx/drive_c/Games/Re-Fragmented/"
   ```

3. **Launch with the helper.** It sets `STEAM_COMPAT_DATA_PATH` and `STEAM_COMPAT_CLIENT_INSTALL_PATH`, creates the prefix folders Proton needs, and Proton initializes the prefix on first launch:

   ```bash
   # Auto-detect, prompt if several options exist, and offer to save defaults
   python3 refragmented-linux.py

   # Or target a specific Proton build and prefix (add --save-defaults to remember them)
   python3 refragmented-linux.py \
       --proton-path "$HOME/.local/share/Steam/compatibilitytools.d/GE-Proton9-27" \
       --wine-prefix "$HOME/.proton-refragmented"
   ```

   You can pass either the `compatdata` folder or its inner `pfx` folder to `--wine-prefix`. If Steam is not in a standard location, pass `--steam-path`.

> **Notes for both Wine and Proton:** use a real, non-symlinked destination folder inside `drive_c`. Links above `drive_c` are fine, such as a symlinked `/home` on Fedora Atomic, Bazzite, or Silverblue, or a Steam library reached through a link. The `-L` option follows symbolic links while copying, and the original installation stays intact. Copying into an existing folder can overwrite files, so back up any existing installation or configuration first. The toolkit does not install Wine, Proton, or .NET runtimes, download the game, or copy files for you.

## Controls

| Input | Action |
| --- | --- |
| W / A / S / D | Movement |
| Mouse movement | Camera (horizontal and vertical; horizontal only while scroll zoom is on) |
| Mouse scroll wheel | Vertical camera / zoom (`I` / `K`) while scroll zoom is on |
| Left mouse button | Circle / confirm (X) |
| Right mouse button | Cross / cancel (Z) |
| Middle mouse button | Square (F) |
| Tab | Triangle / menu (M) |
| Space | Cross (Z) |
| F8 | Toggle mouse capture |
| F9 | Toggle scroll zoom (`I`/`K` on the scroll wheel instead of vertical mouse movement) |
| Shift+F9 / Ctrl+F9 | Scroll faster / slower (×1.25 per press, from 0.1 to 10), saved to your defaults |

**Camera keys are tapped, not held.** The game turns the camera once per key press, so the helper taps `I`/`J`/`K`/`L` (30 ms down, 30 ms up) for as long as mouse or scroll movement is pending, instead of holding them. This gives smooth turning without the pause from your system's key-repeat delay. Even a tiny movement produces at least one full tap.

**Scroll speed:** scrolling uses the same sensitivity as the mouse. At the defaults, spinning the wheel steadily turns the camera about as fast as moving the mouse steadily, and one notch is a short nudge. `--scroll-step` (or Shift+F9 / Ctrl+F9 in game) scales scrolling on top of that: `1.0` matches the mouse, `2.0` is twice as fast, `0.5` half. Changing `--sensitivity` changes both. Hotkey changes are written to `config.json` right away if you have saved defaults; otherwise the terminal shows the `--save-defaults --scroll-step` command to keep the value. A `--scroll-step` passed on the command line, or built into a shortcut with `--create-shortcuts`, still overrides the saved value for that launch. On Wayland, the hotkeys need the updated worker, so run `python3 refragmented-linux.py --reinstall-worker` once after updating.

These are the defaults. Every row from Left mouse button down to F9 can be changed; see [Remapping controls](#remapping-controls).

On X11, Tab and Space aliases also work when mouse capture is off, as long as the game is focused. On Wayland, all custom mappings work only while capture is on and the game window has focus; F8, switching away from the game, or the game exiting releases the mouse and turns them off. Normal keyboard and controller input keeps working. The helper turns mouse motion into I/J/K/L camera key presses rather than native analog mouse aiming.

### Remapping controls

You can move the helper's controls to other keys or mouse buttons. The bindings are saved in `~/.config/refragmented-linux/config.json` (only the ones you change are stored) and used on X11 and Wayland.

```bash
python3 refragmented-linux.py --show-bindings                         # current bindings, defaults, and every input you can use
python3 refragmented-linux.py --bind triangle=q,mouse_back            # Triangle on Q and the back side button
python3 refragmented-linux.py --bind capture=f7 --bind circle=mouse_forward
python3 refragmented-linux.py --bind square=none                      # unbind a face button
python3 refragmented-linux.py --reset-bindings triangle               # one action back to its default
python3 refragmented-linux.py --reset-bindings                        # everything back to the defaults
```

| Action | Sends to the game | Default inputs |
| --- | --- | --- |
| `capture` | (toggles mouse look) | `f8` |
| `scroll_mode` | (toggles scroll zoom; with Shift / Ctrl, faster / slower) | `f9` |
| `circle` | `X` | `mouse_left` |
| `cross` | `Z` | `mouse_right`, `space` |
| `square` | `F` | `mouse_middle` |
| `triangle` | `M` | `tab` |

Rules:

- **Reserved (blocked automatically):** every keyboard key the game uses: `w a s d` (movement), `i j k l` (camera), `x z f m` (actions), and the client's hotkeys `f2` (notifications), `f12` (hide HUD), `enter` (chat), Escape, and Print Screen. `--bind` refuses them, and a saved binding that uses one is dropped with a warning. Shift and Ctrl are not offered either, because they change scroll speed together with the `scroll_mode` key.
- **Controllers are left alone.** Only keyboard keys and mouse buttons can be bound, and the Wayland worker never opens a gamepad, so you can play with a controller and the mouse/keyboard helper at the same time.
- **Available inputs:** letters (except the reserved ones), `0`–`9`, keypad `kp0`–`kp9`, `f1`, `f3`–`f11`, `tab`, `space`, `backspace`, `capslock`, punctuation keys (`grave`, `minus`, `equal`, `bracketleft`, `bracketright`, `backslash`, `semicolon`, `apostrophe`, `comma`, `period`, `slash`), `insert`, `delete`, `home`, `end`, `pageup`, `pagedown`, arrow keys (`up`, `down`, `left`, `right`), `alt_l`, `alt_r`, and the mouse buttons `mouse_left`, `mouse_middle`, `mouse_right`, `mouse_back`, `mouse_forward`. `--show-bindings` prints the full list.
- An input can belong to only one action. To move one, free it first, or change both actions in one command (for example `--bind circle=mouse_right --bind cross=mouse_left,space`). A refused change leaves your bindings as they were.
- `capture` and `scroll_mode` must be keyboard keys and can't be left unbound, because mouse buttons are only read while mouse look is on.
- Mouse buttons work only while mouse look is on. Keyboard inputs for the face buttons follow the same rules as Tab and Space above.
- A bound key still reaches the game as well, so the keys the helper knows the game uses are blocked, but if you find another key the game reacts to, pick a different one (the free function keys, `q`, `e`, `r`, or the keypad are good choices).
- If `config.json` holds a binding that is no longer valid, it is ignored with a warning, and if the saved bindings conflict, the defaults are used.
- **Wayland:** custom bindings need worker version 4.2. Run `python3 refragmented-linux.py --reinstall-worker` once (the companion offers it at launch). Until then, the default bindings are used.

Press Ctrl+C in the helper's terminal to stop it and release captured input. This does not close the game on purpose. By default, the helper waits for the launcher process and then for the selected Wine or Proton prefix to exit, including any other Wine programs running in that prefix. Use `--no-auto-exit` to keep the helper running. With `--no-launch`, automatic exit monitoring is off.

## Command-line options

### `refragmented-linux.py` options

| Option | Description | Default |
| --- | --- | --- |
| `--sensitivity FLOAT` | Mouse sensitivity multiplier, greater than 0 and at most 100 | Saved default or `1.0` |
| `--invert-y` / `--no-invert-y` | Reverse vertical camera and scroll direction (`--no-invert-y` overrides a saved default) | Saved default or off |
| `--scroll-zoom` / `--no-scroll-zoom` | Start with `I`/`K` on the scroll wheel instead of vertical mouse movement (F9 toggles in game) | Saved default or off |
| `--scroll-step FLOAT` | Scroll speed relative to mouse sensitivity (`1.0` matches the mouse), greater than 0 and at most 10. Shift+F9 / Ctrl+F9 change it in game | Saved default or `1.0` |
| `--title TEXT` | Extra case-insensitive window title substring to match | Saved default or none (window found from `Re-Fragment.exe`) |
| `--backend {auto,x11,evdev}` | Detect the session or force an input backend | Saved default or `auto` |
| `--runner SPEC` | `auto`, `wine`, `proton`, a name from `--list-runners` (such as `GE-Proton9-27` or `System Wine`), or a path to a `wine` binary, `proton` script, or runner folder. `wine` / `proton` use your saved build of that kind when there is one | Saved default or auto-detected |
| `--proton-path PATH` | Proton or Proton-GE build to use (its folder or its `proton` script). Can't be combined with `--runner` | Saved default or auto-detected |
| `--steam-path PATH` | Steam client folder, used for `STEAM_COMPAT_CLIENT_INSTALL_PATH`, runner discovery, and Steam shortcuts | Saved default or auto-detected |
| `--wine-prefix PATH` | Wine prefix or Proton `compatdata` folder | Saved default, auto-detected, or `~/.wine-refragmented` |
| `--install-dir PATH` | Installation folder (inside `drive_c`, or `pfx/drive_c` for Proton) | Saved default or `drive_c/Games/Re-Fragmented` in the prefix |
| `--list-runners` | List detected Wine and Proton runners and exit | Off |
| `--save-defaults` (alias `--save-config`) | Save the resolved runner, prefix, Proton build, backend, and control settings | Off |
| `--show-defaults` | Print the saved defaults and exit | Off |
| `--clear-defaults` | Delete the saved defaults and exit | Off |
| `--bind ACTION=INPUT[,INPUT...]` | Change the inputs for one action and save them (repeat for several actions; `none` unbinds a face button). See [Remapping controls](#remapping-controls) | Defaults in the Controls table |
| `--show-bindings` | Print the current bindings, the reserved keys, and every available input, then exit | Off |
| `--reset-bindings [ACTION ...]` | Put the named actions (or all of them) back to the defaults, then exit | Off |
| `--non-interactive` | Never prompt: pick the first detected runner/prefix and skip the save prompt | Off |
| `--no-launch` | Run only the input helper; skips installation validation unless combined with `--check-only` | Off |
| `--check-only` | Check the installation and runner without launching or opening display/input | Off |
| `--no-auto-exit` | Keep running after the Wine/Proton prefix exits | Off |
| `--create-shortcuts` | Create the `.desktop` entry, launcher wrapper, and Steam non-Steam shortcut, then exit | Off |
| `--desktop-icon` | With `--create-shortcuts`, also copy the `.desktop` entry to `~/Desktop` | Off |
| `--remove-shortcuts` | Remove the `.desktop` entries, launcher wrapper, and Steam shortcut, then exit | Off |
| `--reinstall-worker` | Run `sudo sh wayland-worker.sh --reinstall` from this script's folder, then exit | Off |
| `--cleanup` | After `y/N` confirmation, uninstall the Wayland worker and remove `config.json` and all created shortcuts | Off |
| `--help` | Show all options | — |

Only one of `--cleanup`, `--remove-shortcuts`, `--create-shortcuts`, `--reinstall-worker`, `--show-defaults`, `--clear-defaults`, `--bind`, `--show-bindings`, `--reset-bindings`, and `--list-runners` can be used at a time (`--bind` itself can be repeated).

### `wayland-worker.sh` options

| Option | Description |
| --- | --- |
| `--install` | Install the worker, the `refragmented-input` service account, and the udev/module rules (password asked at each launch) |
| `--install-passwordless` | Same as `--install`, then offer the scoped passwordless sudoers rule after a security notice |
| `--reinstall` | Check requirements, uninstall everything, then run a clean `--install` (offers the passwordless rule again if it was set up) |
| `--reinstall-passwordless` | Check requirements, uninstall everything, then run a clean `--install-passwordless` |
| `--uninstall` | Remove the worker, service account, udev/module rules, the scoped sudoers rule, and any legacy `/etc/sudoers.d/refragmented` |
| `--help` | Show usage (also shown when no option is given) |

Examples:

```bash
python3 refragmented-linux.py
python3 refragmented-linux.py --list-runners
python3 refragmented-linux.py --runner wine --save-defaults
python3 refragmented-linux.py --runner "GE-Proton9-27" --wine-prefix "$HOME/.proton-refragmented" --save-defaults --check-only
python3 refragmented-linux.py --proton-path "$HOME/.local/share/Steam/compatibilitytools.d/GE-Proton9-27"
python3 refragmented-linux.py --show-defaults
python3 refragmented-linux.py --clear-defaults
python3 refragmented-linux.py --non-interactive
python3 refragmented-linux.py --sensitivity 1.5 --invert-y
python3 refragmented-linux.py --scroll-zoom --scroll-step 1.5
python3 refragmented-linux.py --check-only
python3 refragmented-linux.py --no-launch
python3 refragmented-linux.py --backend evdev
python3 refragmented-linux.py --backend x11 --no-auto-exit
python3 refragmented-linux.py --create-shortcuts --desktop-icon
python3 refragmented-linux.py --remove-shortcuts
python3 refragmented-linux.py --reinstall-worker
python3 refragmented-linux.py --cleanup
sudo sh wayland-worker.sh --install
sudo sh wayland-worker.sh --install-passwordless
sudo sh wayland-worker.sh --reinstall
sudo sh wayland-worker.sh --uninstall
```

## Troubleshooting

### Python reports `No module named 'Xlib'`

Install Python Xlib for the Python interpreter you are using. On Ubuntu-based distributions, use `sudo apt install python3-xlib` with the system Python. The Wayland backend needs it too, to check game window focus under XWayland.

### Runner not found or ambiguous

Run `python3 refragmented-linux.py --list-runners` to see every detected Wine, Proton, Proton-GE, Lutris, Bottles, and Heroic runner. A partial name must match exactly one runner; otherwise use the full name, `--runner wine` / `--runner proton`, `--proton-path`, or the full path to the `wine` binary or `proton` script.

### Linked installation paths are unsupported

Follow the first-time runner setup above. The launcher may reject linked folders or files inside `drive_c`; placing the installation directly inside the Wine or Proton `drive_c` fixed this in the original setup.

### The launcher does not open under Wine (.NET or Wine Mono errors)

The launcher needs .NET Framework 4.8, and Wine Mono is not enough. Install .NET 4.8 into the same prefix (users have confirmed this fixes it), then run the companion again:

```bash
WINEPREFIX="$HOME/.wine-refragmented" winetricks -q dotnet48
```

Use your own prefix path if it's different. The companion prints this command with your prefix filled in when the installation check fails.

### Wine logs `CoGetContextToken apartment not initialised`

This COM message may be secondary to another launcher error. Check the launcher dialog and other terminal output before treating it as the root cause.

### Mouse capture fails or F8 does nothing

Make sure the game window has focus, not the launcher, and press and release F8.

The game window is found from the running `Re-Fragment.exe` process and its window class. If it still isn't recognized (for example, the game was started outside this prefix with `--no-launch`), pass `--title` with part of the window title.

On X11, the helper waits for a stable release and retries temporary pointer-grab failures for up to three seconds. Check whether another application holds the pointer.

On Wayland, the terminal shows `Game window focused: True/False` as focus changes. Check it for capture errors, and verify the worker is installed and has uinput access. The worker needs a separate keyboard event device and a relative mouse. If the last keyboard or captured mouse disconnects, capture is released; reconnect and press F8 again. If you moved mouse look to another key with `--bind`, press that key instead (`--show-bindings` lists it). A newly connected mouse whose grab fails won't send custom input; toggle capture off and on to retry.

### Cannot connect to X11 / XTEST unavailable

Run the helper from your graphical desktop session. The X11 backend needs an X11 display with XTEST. On a native Wayland session, use the evdev backend (`--backend evdev` if detection is wrong).

### Permission denied opening input devices / uinput

Follow the Wayland setup above, confirm the worker is installed (`python3 refragmented-linux.py --reinstall-worker` if needed), and check its service-account permissions and your sudo authorization. If migrating, remove old grants and conflicting rules as documented. Do not launch the companion with sudo to work around permission errors.

### The launcher opens but the game does not start

Test the launcher on its own with the same Wine or Proton prefix (the commands the companion prints when the installation check fails show how). The toolkit cannot repair missing game files, runtime dependencies, or launcher configuration errors.

## Contributing

Bug reports and improvements are welcome. When reporting a problem, include your Linux distribution, Wine/Proton version, desktop session type (X11 or Wayland), Python version, and relevant terminal output. Remove personal paths or sensitive information if necessary.

The `tests/` folder has a self-contained test script. Run it with a throwaway home folder so it never touches your real configuration or Steam files:

```bash
HOME="$(mktemp -d)" python3 tests/test_companion.py refragmented-linux.py
python3 tests/test_worker.py wayland-worker.sh refragmented-linux.py   # needs python3-evdev; uses fake input devices
DISPLAY=:1 python3 tests/test_x11.py refragmented-linux.py              # needs an X server, such as Xvfb :1
```

## Disclaimer

This is an unofficial community utility and is not affiliated with the developers or rights holders of .hack or Re-Fragment. Game files and required runtimes are not included. Compatibility may vary with Wine/Proton versions and desktop environments.
