# ReFragmented Linux Toolkit

An unofficial Linux companion for [.hack//Re-Fragment](https://discord.gg/nSXtMQHRjs). It helps you set the game up under Wine, Proton, or Proton-GE, starts the launcher, creates desktop and Steam shortcuts, and adds mouse and keyboard controls: a single-script X11 backend, and an optional installed input worker for Wayland.

It never modifies the game's files, and it does not distribute the game or its assets.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Controls](#controls)
- [Saved defaults](#saved-defaults)
- [Desktop and Steam shortcuts](#desktop-and-steam-shortcuts)
- [First-time runner setup](#first-time-runner-setup)
- [Wayland input worker](#wayland-input-worker)
- [Command-line options](#command-line-options)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing) and [tests](tests/README.md)

## Features

- **Mouse look:** mouse movement turns the camera through the game's own camera keys (`I`/`J`/`K`/`L`), with adjustable sensitivity and optional vertical inversion.
- **Scroll zoom:** optionally moves vertical camera movement (`I`/`K`) to the scroll wheel, with in-game toggling and speed keys.
- **Mouse buttons and extra keys** for the Circle, Cross, Square, and Triangle buttons.
- **Remappable controls:** move any of the helper's controls to other keys or mouse buttons, including the side buttons. Keys the game uses are blocked, and controllers are never touched.
- **Optional real-key blocking:** stop your physical `I J K L X Z F M` presses from reaching the game while the helper's own presses still work.
- **Locked to the game:** the game window is found from `Re-Fragment.exe` (by window class, process ID, and your Wine/Proton prefix), so title changes between patches don't matter. The mouse is released automatically when the game loses focus or exits.
- **Wayland support** through a separately authorized, focus-locked evdev/uinput worker, with an optional scoped passwordless launch.
- **Runner and prefix discovery:** System Wine, Valve Proton, Proton-GE, Lutris, Bottles, and Heroic runners (newest Proton-GE first), and any prefix that contains the game. When several are found, you pick from a numbered list.
- **Remembers your settings** in `~/.config/refragmented-linux/config.json`: options you type are kept for the next run, and the first run offers to save everything it detected.
- **Shortcuts:** an application menu entry and a Steam non-Steam game shortcut, with a launcher wrapper that opens a terminal only when it needs one.
- **Installation checks** with setup commands tailored to your runner, automatic exit when the game's prefix closes, and a full `--cleanup`.

## Requirements

- Linux with an X11 or Wayland desktop session.
- Python 3.10 or newer.
- **Wine**, **Valve Proton**, or **Proton-GE**. Wine must be on your `PATH`; Proton and the Lutris, Bottles, and Heroic runners are found in their standard locations.
- Your own extracted, working .hack//Re-Fragment installation.

Packages on Ubuntu, Debian, or Pop!_OS (use your distribution's equivalents elsewhere):

```bash
# X11
sudo apt install python3 python3-xlib

# Wayland (the worker needs the system Python; python3-xlib lets the companion check game focus under XWayland)
sudo apt install python3 python3-evdev python3-xlib sudo
```

The X11 backend needs the XTEST extension but no special permissions. For the Wayland worker, install the distribution's `python3-evdev` package, not a user-local copy. The worker's installer also needs udev, an `input` group, and the `sudo`, `useradd`, `runuser`, `pgrep`, `udevadm`, and `modprobe` tools.

## Quick start

Put `refragmented-linux.py` in a folder, plus `wayland-worker.sh` in the same folder if you use Wayland. Then run:

```bash
python3 refragmented-linux.py
```

The companion finds your prefixes and runners, offers to save what it found as your defaults, checks your installation, and starts the launcher. On Wayland it first offers to install the worker if it is missing.

When the game is running, focus its window and press **F8** to turn on mouse look; press F8 again to release the mouse. Press **F9** to switch `I`/`K` between vertical mouse movement and the scroll wheel.

If the installation check fails, the companion prints setup commands for your runner and prefix; see [First-time runner setup](#first-time-runner-setup).

## Controls

| Input | Action |
| --- | --- |
| W / A / S / D | Movement (the game's own keys) |
| Mouse movement | Camera (only horizontal while scroll zoom is on) |
| Mouse scroll wheel | Vertical camera / zoom (`I` / `K`) while scroll zoom is on |
| Left mouse button | Circle / confirm (sends `X`) |
| Right mouse button, Space | Cross / cancel (sends `Z`) |
| Middle mouse button | Square (sends `F`) |
| Tab | Triangle / menu (sends `M`) |
| F8 | Toggle mouse look |
| F9 | Toggle scroll zoom |
| Shift+F9 / Ctrl+F9 | Scroll faster / slower (×1.25 per press, from 0.1 to 10) |

Everything from the left mouse button down to F9 can be remapped; see [Remapping controls](#remapping-controls).

When each input works:

- Mouse buttons and the scroll wheel work only while mouse look is on.
- On X11, the keyboard inputs (Tab and Space by default) work whenever the game window has focus. On Wayland, they work only while mouse look is on.
- Switching away from the game, or the game exiting, turns mouse look off and releases every key. Your normal keyboard and any controller keep working the whole time.

**Camera keys are tapped, not held.** The game turns the camera once per key press, so the helper taps `I`/`J`/`K`/`L` (30 ms down, 30 ms up) for as long as mouse or scroll movement is pending. This turns smoothly without your system's key-repeat delay, and even a tiny movement gives at least one full tap. The helper turns mouse motion into key presses; it is not native analog aiming.

**Scroll speed** follows your mouse sensitivity: at the defaults, spinning the wheel steadily turns the camera about as fast as moving the mouse steadily, and one notch is a short nudge. `--scroll-step` (or Shift+F9 / Ctrl+F9 in game) scales scrolling on top of that: `1.0` matches the mouse, `2.0` is twice as fast, and `0.5` is half. Changing `--sensitivity` changes both. In-game changes are saved to `config.json` right away if you have saved defaults; otherwise the terminal shows the command to keep the value. A `--scroll-step` on the command line, or built into a shortcut, still wins for that launch.

**Stopping:** press Ctrl+C in the helper's terminal to stop it and release all input. This deliberately leaves the game running. Normally the helper exits by itself once the launcher and every Wine program in the selected prefix have closed. `--no-auto-exit` keeps it running, and with `--no-launch` it doesn't watch the prefix at all.

### Blocking real game keys

The helper drives the game through eight keys: `I`/`J`/`K`/`L` for the camera and `X`/`Z`/`F`/`M` for the face buttons. With `--block-real-keys`, your own presses of those eight keys on the keyboard stop reaching the game, while the helper's presses still do. Every other key, and any controller, works as normal.

| Mode | Real presses of the eight keys are blocked |
| --- | --- |
| `off` (default) | Never |
| `mouselook` | While mouse look is on |
| `always` | Whenever the game window has focus |

```bash
python3 refragmented-linux.py --block-real-keys mouselook    # remembered for the next runs too
```

`mouselook` is a good choice if you type in the game's chat: turn mouse look off and those letters work again. Blocking applies only to the game window, so other programs are never affected, and it ends as soon as the helper stops.

- **X11:** the helper takes the eight keys only on the game window, and lets go of a key for the moment it presses that key itself.
- **Wayland:** while blocking is active, the worker takes over your keyboard and passes every other key on through a virtual keyboard. It waits until no key is held before it starts, so no key gets stuck, and releases the keyboard again when the game loses focus, mouse look turns off (in `mouselook` mode), or the helper stops. This needs worker version 4.4.

### Remapping controls

Bindings are saved in `config.json` (only the actions you change) and work on both X11 and Wayland.

```bash
python3 refragmented-linux.py --show-bindings                    # current bindings, defaults, and every input you can use
python3 refragmented-linux.py --bind triangle=q,mouse_back       # Triangle on Q and the back side button
python3 refragmented-linux.py --bind capture=f7 --bind circle=mouse_forward
python3 refragmented-linux.py --bind square=none                 # unbind a face button
python3 refragmented-linux.py --reset-bindings triangle          # one action back to its default
python3 refragmented-linux.py --reset-bindings                   # everything back to the defaults
```

| Action | Does | Default inputs |
| --- | --- | --- |
| `capture` | Toggles mouse look | `f8` |
| `scroll_mode` | Toggles scroll zoom; with Shift / Ctrl, faster / slower | `f9` |
| `circle` | Sends `X` | `mouse_left` |
| `cross` | Sends `Z` | `mouse_right`, `space` |
| `square` | Sends `F` | `mouse_middle` |
| `triangle` | Sends `M` | `tab` |

- **Blocked automatically:** every keyboard key the game uses. That is `w a s d` (movement), `i j k l` (camera), `x z f m` (actions), and the game's hotkeys `f2` (notifications), `f12` (hide HUD), `enter` (chat), Escape, and Print Screen. Shift and Ctrl are not offered either, because they change scroll speed together with the `scroll_mode` key. `--bind` refuses blocked keys, and a saved binding that uses one is dropped with a warning.
- **Controllers are left alone.** Only keyboard keys and mouse buttons can be bound, and the Wayland worker never opens a gamepad, so you can play with a controller and the helper at the same time.
- **Available inputs:** the letters that aren't blocked, `0`–`9`, keypad `kp0`–`kp9`, `f1`, `f3`–`f11`, `tab`, `space`, `backspace`, `capslock`, the punctuation keys (`grave`, `minus`, `equal`, `bracketleft`, `bracketright`, `backslash`, `semicolon`, `apostrophe`, `comma`, `period`, `slash`), `insert`, `delete`, `home`, `end`, `pageup`, `pagedown`, the arrow keys (`up`, `down`, `left`, `right`), `alt_l`, `alt_r`, and the mouse buttons `mouse_left`, `mouse_middle`, `mouse_right`, `mouse_back`, `mouse_forward`.
- Each input can belong to only one action. To move an input to another action, change both actions in one command (for example `--bind circle=mouse_right --bind cross=mouse_left,space`). A refused change leaves your bindings as they were.
- `capture` and `scroll_mode` must be keyboard keys and can't be unbound, because mouse buttons are only read while mouse look is on.
- A bound key also still reaches the game. If you find another key the game reacts to, pick a different one; the free function keys, `q`, `e`, `r`, and the keypad are good choices.
- An invalid saved binding is ignored with a warning, and saved bindings that conflict fall back to the defaults.

## Saved defaults

The first time you run the companion interactively, it shows the runner, prefix, and control settings it picked and asks **`Save this configuration as your default for future launches? [Y/n]:`**. Press Enter or `Y` to save.

Later runs use the saved runner, prefix, Proton build, Steam path, backend, sensitivity, inversion, scroll, and key-blocking settings without asking.

**Options you type are remembered.** When the helper exits (the game closes, or you press Ctrl+C), every control, runner, and prefix option you gave on the command line is written to `config.json`, replacing the old value, and the terminal lists what it saved. For example, after `python3 refragmented-linux.py --sensitivity 1.5 --block-real-keys mouselook`, plain `python3 refragmented-linux.py` uses both next time, until you run it with a different value. Details:

- Only options you actually typed are saved; detected values and built-in defaults are not.
- Launch options are never saved: `--no-launch`, `--check-only`, `--no-auto-exit`, and `--non-interactive`.
- If the run stops with an error, nothing is saved, so a setting that didn't work isn't kept.
- A scroll speed you change in game with Shift/Ctrl+F9 is saved right away and wins over a `--scroll-step` you typed for that run.
- Options built into a shortcut with `--create-shortcuts` are passed on every launch, so they always apply when you start the game from that shortcut.

To save everything at once, including what was detected (runner, prefix, backend), add `--save-defaults` (or `--save-config`):

```bash
# Save Wine as your default runner and launch
python3 refragmented-linux.py --runner wine --save-defaults

# Save a specific Proton-GE build, prefix, and scroll zoom without launching
python3 refragmented-linux.py \
    --proton-path "$HOME/.local/share/Steam/compatibilitytools.d/GE-Proton9-27" \
    --wine-prefix "$HOME/.proton-refragmented" \
    --scroll-zoom --save-defaults --check-only
```

`--show-defaults` prints what is saved. `--clear-defaults` forgets it, so the save prompt returns on the next run; your key bindings are kept (use `--reset-bindings` for those). `--cleanup` removes `config.json` completely, along with everything else the toolkit created. If a saved runner was uninstalled, the companion warns you and detects runners again. Config files from earlier releases still load.

## Desktop and Steam shortcuts

To add **ReFragmented** to your application menu and to your Steam Library as a non-Steam game:

```bash
python3 refragmented-linux.py --create-shortcuts                 # add --desktop-icon for a ~/Desktop icon too
python3 refragmented-linux.py --remove-shortcuts                 # remove them again
```

Launch flags given together with `--create-shortcuts` (for example `--sensitivity 1.5`, `--runner`, `--wine-prefix`, or `--backend evdev`) are built into the launcher wrapper at `~/.local/share/refragmented-linux/launch-refragmented.sh`. Everything else comes from your saved defaults at launch time.

The wrapper opens a terminal only when it needs one:

- **First run** (no saved runner and prefix yet), so you can choose them and answer the save prompt.
- **Password needed** (Wayland without the passwordless rule), so you can type your sudo password.

Otherwise it starts without a terminal. It uses `$TERMINAL` if you set one, then `cosmic-term` on COSMIC, then the first installed of `x-terminal-emulator`, kitty, alacritty, wezterm, konsole, gnome-terminal, xfce4-terminal, mate-terminal, lxterminal, cosmic-term, and xterm. Re-run `--create-shortcuts` after updating the toolkit so the wrapper stays current.

The Steam shortcut is identified by the wrapper path it launches, so your own shortcuts are never changed, even one with the same name. Updating keeps Steam's data for it, such as artwork, play time, and collections. Before the first change, your original `shortcuts.vdf` is kept as `shortcuts.vdf.refragmented-orig.bak`, and `shortcuts.vdf.bak` holds the version before the latest change. Close Steam first, because it can overwrite `shortcuts.vdf` when it exits, and start it again afterwards to see the shortcut.

## First-time runner setup

If the installation check fails, the companion prints these steps with your own runner and paths filled in.

Use a real folder inside the prefix's `drive_c` for the game: the launcher rejects installations that are linked into place. Links above `drive_c` are fine, such as a symlinked `/home` on Fedora Atomic, Bazzite, or Silverblue, or a Steam library reached through a link. The `cp -rL` commands below copy through links and leave the original untouched. Copying into an existing folder can overwrite files, so back up an existing installation first. The toolkit never downloads or copies the game, Wine, Proton, or .NET for you.

### Wine

The default prefix is `~/.wine-refragmented`, with the game here (the tree shows only the two files the companion checks):

```text
~/.wine-refragmented/drive_c/Games/Re-Fragmented/
├── Re-Fragment Launcher.exe
└── Data/
    └── Re-Fragment.exe
```

With your extracted game in `~/Downloads/Re-Fragmented`:

```bash
export WINEPREFIX="$HOME/.wine-refragmented"
wineboot -u
winetricks -q dotnet48          # the launcher is a .NET Framework 4.8 program; Wine Mono isn't enough
mkdir -p "$WINEPREFIX/drive_c/Games/Re-Fragmented"
cp -rL "$HOME/Downloads/Re-Fragmented/." "$WINEPREFIX/drive_c/Games/Re-Fragmented/"
```

Then run `python3 refragmented-linux.py`. The game client itself (`Data/Re-Fragment.exe`) doesn't need .NET.

### Proton or Proton-GE

Proton keeps its Wine prefix in a `pfx/` subfolder of the compatdata folder:

```text
~/.proton-refragmented/
└── pfx/drive_c/Games/Re-Fragmented/
    ├── Re-Fragment Launcher.exe
    └── Data/
        └── Re-Fragment.exe
```

1. **Install Proton.** Valve Proton installs through Steam. For Proton-GE, extract a release (by hand or with ProtonUp-Qt) into `~/.local/share/Steam/compatibilitytools.d/`. `python3 refragmented-linux.py --list-runners` shows everything that was found.
2. **Copy the game into the prefix:**

   ```bash
   mkdir -p "$HOME/.proton-refragmented/pfx/drive_c/Games/Re-Fragmented"
   cp -rL "$HOME/Downloads/Re-Fragmented/." "$HOME/.proton-refragmented/pfx/drive_c/Games/Re-Fragmented/"
   ```

3. **Launch.** The companion sets `STEAM_COMPAT_DATA_PATH` and `STEAM_COMPAT_CLIENT_INSTALL_PATH` and creates the folders Proton needs; Proton sets up the prefix on the first launch.

   ```bash
   python3 refragmented-linux.py --runner proton --wine-prefix "$HOME/.proton-refragmented"
   ```

   `--wine-prefix` accepts the compatdata folder or its `pfx` folder. `--runner proton` uses your saved Proton build if you have one; otherwise it lists the Proton builds it found, newest Proton-GE first. Use `--proton-path` for a specific build and `--steam-path` if Steam is not in a standard location.

## Wayland input worker

On Wayland, a desktop program can't capture the mouse or send keys to another window, so the toolkit uses a small worker that reads your mouse and keyboard through evdev and sends the game keys through uinput. It runs as its own restricted service account, never as root and never as you.

### Installing

Keep `wayland-worker.sh` next to `refragmented-linux.py`. The companion offers to run the installer through `sudo` when the worker is missing; it only looks next to itself, never in the current folder, because the installer runs as root. You can also review the script and install it yourself:

```bash
sudo sh wayland-worker.sh --install
```

This creates the non-login `refragmented-input` service account and gives it (not you) access to the `input` group, writes the root-owned worker to `/usr/local/libexec/refragmented/input-worker.py`, and gives that account's group access to `/dev/uinput`. It adds no sudoers rule and no group membership for your user, so `sudo` asks for your password at each launch.

### Optional: passwordless launch

To skip the password, opt into a narrowly scoped sudoers rule, either from the companion's install prompt or with:

```bash
sudo sh wayland-worker.sh --install-passwordless
```

It shows a security notice with the exact rule and the risks, and asks you to confirm before writing `/etc/sudoers.d/refragmented-worker` (checked with `visudo -cf`). The rule lets only your user run `/usr/bin/python3 -I -u /usr/local/libexec/refragmented/input-worker.py`, and only as `refragmented-input`. Declining, or running `--install` again, removes the rule.

The companion asks `sudo -n -l` whether the rule is in place and uses `sudo -n` if it is; otherwise it uses `sudo -k -u refragmented-input`, which asks for your password.

### Updating

When the companion finds a worker that doesn't match its version, it says so and offers to reinstall it. You can also reinstall at any time:

```bash
python3 refragmented-linux.py --reinstall-worker     # or: sudo sh wayland-worker.sh --reinstall
```

Quit the companion first: `--reinstall` and `--uninstall` refuse to run while the worker is running. `--reinstall` checks the requirements, removes the old installation, and installs again, offering the passwordless rule again if you had it.

### Security and limits

The worker fails closed and is locked to the game. Several times a second, the companion checks that `Re-Fragment.exe` is running in your prefix and that its window has focus, and tells the worker. The worker only captures the mouse and sends keys while that is true, can only send the eight game keys (`I J K L X Z F M`), and releases everything when the game loses focus or exits. The one exception is the optional `--block-real-keys`: while it is active, the worker also passes your other keyboard keys on, still only while the game has focus. If the companion goes silent for ten seconds, the worker closes its devices and exits. Wine and Proton run as your normal user and never inherit the worker's access.

While it runs, the worker can read raw input, so only install trusted releases. Other group memberships, ACLs, and sudo rules on your system can still grant input access on their own. Never run the companion, Wine, or Proton as root.

The worker needs a separate keyboard device and a relative mouse; a device that reports both keyboard and mouse events on one node isn't used as the keyboard. Controllers are never opened.

### Uninstalling and full cleanup

```bash
sudo sh wayland-worker.sh --uninstall         # just the worker
python3 refragmented-linux.py --cleanup       # the worker, config.json, and all shortcuts
```

`--uninstall` removes the service account, the worker, the sudoers rule, and the project's udev and module-load files, without touching unrelated input permissions. Reboot if device permissions don't update. `--cleanup` lists everything it will remove and asks before changing anything; your prefix and game files are never deleted.

### Migrating from older instructions

The installer removes the old broad passwordless rule at `/etc/sudoers.d/refragmented` automatically. If earlier instructions had you add your user to the `input` group, or create `/etc/udev/rules.d/99-refragmented-uinput.rules` (or `99-uinput.rules`), undo those only if they were made just for this project:

```bash
sudo gpasswd -d "$USER" input
sudo rm -f /etc/udev/rules.d/99-refragmented-uinput.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput
```

Then reinstall the worker and log out of every session (or reboot), because running programs keep their old groups. Afterwards, `/dev/uinput` should belong to the `refragmented-input` group with mode `0660`.

## Command-line options

### `refragmented-linux.py`

Options in the first twelve rows (`--sensitivity` to `--install-dir`) are remembered when the helper exits; see [Saved defaults](#saved-defaults).

| Option | Description | Default |
| --- | --- | --- |
| `--sensitivity FLOAT` | Mouse sensitivity, greater than 0 and at most 100 | Saved, or `1.0` |
| `--invert-y` / `--no-invert-y` | Reverse vertical camera and scroll direction | Saved, or off |
| `--scroll-zoom` / `--no-scroll-zoom` | Start with `I`/`K` on the scroll wheel (F9 toggles in game) | Saved, or off |
| `--scroll-step FLOAT` | Scroll speed relative to the mouse (`1.0` matches it), greater than 0 and at most 10 | Saved, or `1.0` |
| `--title TEXT` | Also match windows whose title contains this text | Saved, or none |
| `--block-real-keys {off,mouselook,always}` | Stop your real `I J K L X Z F M` presses from reaching the game; see [Blocking real game keys](#blocking-real-game-keys) | Saved, or `off` |
| `--backend {auto,x11,evdev}` | Input backend; `auto` follows your session | Saved, or `auto` |
| `--runner SPEC` | `auto`, `wine`, `proton`, a name from `--list-runners`, or a path to a `wine` binary, `proton` script, or runner folder | Saved, or detected |
| `--proton-path PATH` | A Proton build folder or its `proton` script; can't be combined with `--runner` | Saved, or detected |
| `--steam-path PATH` | Steam client folder | Saved, or detected |
| `--wine-prefix PATH` | Wine prefix or Proton compatdata folder | Saved, detected, or `~/.wine-refragmented` |
| `--install-dir PATH` | Game folder inside the prefix's `drive_c` | Saved, or `drive_c/Games/Re-Fragmented` |
| `--list-runners` | List detected runners and exit | |
| `--save-defaults` | Save everything now, including detected values (alias `--save-config`) | |
| `--show-defaults` | Print the saved defaults and exit | |
| `--clear-defaults` | Forget the saved defaults (key bindings are kept) and exit | |
| `--bind ACTION=INPUT[,INPUT...]` | Change an action's inputs and save; repeatable | |
| `--show-bindings` | Show bindings, blocked keys, and available inputs, then exit | |
| `--reset-bindings [ACTION ...]` | Reset some or all bindings to the defaults, then exit | |
| `--non-interactive` | Never prompt: use the first runner and prefix found, skip the save prompt | |
| `--no-launch` | Run only the input helper (skips the installation check unless `--check-only` is also given) | |
| `--check-only` | Check the installation and runner, then exit | |
| `--no-auto-exit` | Keep running after the prefix exits | |
| `--create-shortcuts` | Create the menu entry, wrapper, and Steam shortcut, then exit | |
| `--desktop-icon` | With `--create-shortcuts`, also put an icon in `~/Desktop` | |
| `--remove-shortcuts` | Remove the menu entries, wrapper, and Steam shortcut, then exit | |
| `--reinstall-worker` | Run `sudo sh wayland-worker.sh --reinstall`, then exit | |
| `--cleanup` | After confirmation, uninstall the worker and remove `config.json` and all shortcuts | |

Only one of the options that "exit" can be used at a time (`--bind` itself can be repeated). `python3 refragmented-linux.py --help` shows every option by group, the in-game keys, examples, and the exit codes.

### `wayland-worker.sh`

Run with `sudo sh wayland-worker.sh OPTION`; without an option it prints its help.

| Option | Description |
| --- | --- |
| `--install` | Install the worker, its service account, and the udev/module rules (password at each launch) |
| `--install-passwordless` | Same, then offer the scoped passwordless rule |
| `--reinstall` | Check requirements, uninstall, and install again (offers the passwordless rule again if you had it) |
| `--reinstall-passwordless` | Same, and set up the passwordless rule |
| `--uninstall` | Remove the worker, service account, rules, and sudoers files |
| `--help` | Show usage |

## Troubleshooting

### Messages you may see

Wine and Proton print a lot to the terminal, and most of it is harmless. These are the messages people ask about most often:

| Message | Meaning | What to do |
| --- | --- | --- |
| `Xlib.xauth: warning, no xauthority details available` | Python Xlib found no X authorization cookie. XWayland and most local X servers accept the connection anyway. | Nothing. The companion now hides it; if the connection really needs a cookie, you get a clear "Cannot connect" error instead. |
| `Proton: Error while copying to ".../system32/amdxcffx64.dll": No such file or directory` | Newer Proton versions try to copy an optional AMD FSR 4 upgrade file that isn't on your system. The game doesn't use FSR 4. | Nothing. The companion prints a note about it when it starts Proton. |
| `ntsync: up and running.` | Proton is using the kernel's fast Windows-style synchronization. | Nothing; it's good news. |
| `Waiting for the game (Re-Fragment.exe) to start` | Shown on Wayland while only the launcher is open. | Click Play in the launcher. Mouse look works once the game window has focus. |
| `Game window focused: False` | The game is running but another window has focus. | Click the game window. |
| `fixme:...` or `err:...` lines from Wine | Wine noting things it doesn't fully implement. | Usually nothing. Look only if the launcher or game actually fails. |
| `CoGetContextToken apartment not initialised` | Usually a side effect of another launcher error. | Check the launcher's own dialog and the rest of the output first. |
| `mscoree.dll not found`, or the launcher closes at once | .NET Framework is missing from the prefix. | Install .NET 4.8; see [The launcher doesn't open](#the-launcher-doesnt-open-under-wine-net-or-wine-mono-errors). |
| `Cannot check the patcher update service` | The launcher can't reach the update server. | Check your internet connection, then click Play again. |
| `The installed Wayland worker is version ...` | You updated the companion but not the worker. | Accept the offered reinstall, or run `python3 refragmented-linux.py --reinstall-worker`. |
| `Wayland input worker did not initialize` | sudo refused the worker, or it couldn't start. | `a password is required` or `not allowed`: run `--reinstall-worker`. `No module named evdev`: install `python3-evdev`. |
| `Mouse look: False (missing keyboard or mouse)` | The worker found no separate keyboard or relative mouse. | Check both are plugged in. A device that is keyboard and mouse in one isn't used as the keyboard. |
| `Mouse look: False (mouse grab failed)` or `Pointer grab failed` | Another program has the mouse, such as a screenshot tool, an open menu, or an input remapper. | Close it and press the capture key again. |
| `Mouse look: False (game window lost focus)` | You switched windows, so the helper released the mouse. | Click the game and turn mouse look on again. |
| `Mouse look: False (capture timed out)` (X11) | Another program held the pointer for three seconds. | Close it and try again. |
| `the keyboard layout has no key for '...'` | A bound key doesn't exist in your keyboard layout. | Bind another key with `--bind`, or `--reset-bindings`. |
| `Steam is running and may overwrite shortcuts.vdf` | Steam rewrites its shortcut file when it exits. | Close Steam and run `--create-shortcuts` again. |
| `Linked directory: ...` / `Missing required file: ...` | The installation check failed. | Follow the setup commands it prints, and see [First-time runner setup](#first-time-runner-setup). |

The companion adds a `Hint:` line under its own messages when there's a likely fix.

### `No module named 'Xlib'`

Install `python3-xlib` for the Python you run the companion with. The Wayland backend needs it too.

### Runner not found or ambiguous

Run `python3 refragmented-linux.py --list-runners`. A partial name must match exactly one runner; otherwise use the full name, `--runner wine` / `--runner proton`, `--proton-path`, or a full path.

### "Linked installation paths are unsupported"

Copy the game into a real folder inside the prefix's `drive_c`; see [First-time runner setup](#first-time-runner-setup).

### The launcher doesn't open under Wine (.NET or Wine Mono errors)

The launcher needs .NET Framework 4.8. Install it into the same prefix, then run the companion again:

```bash
WINEPREFIX="$HOME/.wine-refragmented" winetricks -q dotnet48
```

### Mouse look doesn't turn on

- Make sure the game window has focus, not the launcher, then press and release F8 (or the key you bound to `capture`; `--show-bindings` shows it).
- If the game was started some other way (for example with `--no-launch`) and isn't recognized, pass `--title` with part of its window title.
- On X11, the helper retries for up to three seconds if another program holds the pointer.
- On Wayland, the terminal prints `Game window focused: True/False` as focus changes. If a keyboard or mouse is unplugged, mouse look turns off; plug it back in and press F8 again.

### Cannot connect to X11 / XTEST unavailable

Run the companion from your graphical session. On a Wayland session use the Wayland backend (`--backend evdev` if detection picks the wrong one).

### Permission denied on input devices or uinput

Install or reinstall the worker (`python3 refragmented-linux.py --reinstall-worker`) and remove old rules as described in [Migrating from older instructions](#migrating-from-older-instructions). Don't run the companion with sudo to get around permission errors.

### The launcher opens but the game doesn't start

Test the launcher on its own in the same prefix, using the commands the companion prints when the installation check fails. The toolkit can't repair missing game files or launcher configuration.

## Contributing

Bug reports and improvements are welcome. Please include your distribution, Wine/Proton version, session type (X11 or Wayland), Python version, and the relevant terminal output, with personal paths removed.

The tests in `tests/` never touch your real configuration, shortcuts, or Steam files. [tests/README.md](tests/README.md) explains what each one checks, and every script has `--help`.

```bash
python3 tests/test_companion.py                  # companion logic and command line
python3 tests/test_worker.py                     # the Wayland worker, with fake devices (needs python3-evdev)
DISPLAY=:1 python3 tests/test_x11.py             # X11 backend (needs an X server, such as Xvfb :1)
```

## Disclaimer

This is an unofficial community utility, not affiliated with the developers or rights holders of .hack or Re-Fragment. Game files and runtimes are not included. Compatibility may vary between Wine/Proton versions and desktop environments.
