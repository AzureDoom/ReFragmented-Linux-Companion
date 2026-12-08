# ReFragmented Linux Toolkit

An unofficial Linux companion utility for [.hack//Re-Fragment](https://discord.gg/nSXtMQHRjs) that combines guided Wine installation setup, automatic launcher startup, and improved mouse and keyboard controls in a single Python script.

No game executable modifications are required. The toolkit does not distribute the game or its assets.

## Features

- Mouse-controlled camera using the game's existing camera key bindings.
- Left, right, and middle mouse button mappings, plus Tab and Space aliases.
- F8 mouse capture toggle with automatic capture retries and debouncing.
- Automatic mouse release when the game loses focus.
- Configurable mouse sensitivity and vertical inversion.
- Wine launcher startup using the correct installation directory.
- Installation validation, symbolic link detection, and guided setup commands.
- Dependency checks for Wine, Python Xlib, Pythpn evdev and X11 XTEST support.

## Requirements

- Linux with an X11 desktop session (recommended) or Wayland.
- Python 3 and Python Xlib or Python EvDev.
- Wine installed and available on your PATH.
- Your own extracted, functional .hack//Re-Fragment installation.

On Ubuntu or Debian install the Python dependency with:

```bash
sudo apt install -y python3 python3-xlib python3-evdev
```

On other distributions, install Python Xlib using your package manager, or use a Python virtual environment and install `python-xlib` with pip. Wayland is supported with evdev; XWayland may work but mouse capture is not guaranteed.

## Quick start

Download `refragmented-linux.py` from this repository and run it from a terminal:

```bash
python3 refragmented-linux.py
```

Alternatively:

```bash
chmod +x refragmented-linux.py
./refragmented-linux.py
```

The script checks your installation and starts the Wine launcher automatically if validation passes. Once the game opens, focus the game window and press **F8** to enable mouse look. Press F8 again to release the mouse.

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

Complete any required Wine runtime and game launcher setup, then close the launcher and rerun the helper. The toolkit does not install Wine, download the game, install .NET runtimes, or automatically copy files.

## Controls

| Input | Action |
| --- | --- |
| W / A / S / D | Movement |
| Mouse movement | Camera (while captured) |
| Left mouse button | Circle / confirm (X) |
| Right mouse button | Cross / cancel (Z) |
| Middle mouse button | Square (F) |
| Tab | Triangle / menu (M) |
| Space | Cross (Z) |
| F8 | Toggle mouse capture |

Tab and Space aliases also work when mouse capture is disabled, provided the game is focused. The original keyboard bindings remain available. The helper translates mouse motion into I/J/K/L camera inputs rather than implementing native analog mouse aiming.

Press Ctrl+C in the helper's terminal to stop it and release captured input. This does not intentionally close the game. The helper stays running after the launcher exits so it can continue handling controls.

## Command-line options

| Option | Description | Default |
| --- | --- | --- |
| `--sensitivity FLOAT` | Positive mouse sensitivity multiplier | `1.0` |
| `--invert-y` | Reverse vertical camera movement | Off |
| `--wine-prefix PATH` | Select a Wine prefix | `~/.wine-refragmented` |
| `--install-dir PATH` | Override installation directory (inside prefix `drive_c`) | `drive_c/Games/Re-Fragmented` within the prefix |
| `--no-launch` | Run only the input helper; skips installation validation unless combined with `--check-only` | Off |
| `--check-only` | Validate installation and Wine availability without opening X11 or launching | Off |
| `--title TEXT` | Case-insensitive game window title substring | `re-fragment` |
| `--help` | Display available arguments | — |
| `--no-auto-exit` | Keep running after the Wine prefix exits | — |
| `--backend evdev` | force evdev backend if not detected | auto |
| `--backend x11` | force x11 backend if not detected | auto |
Examples:

```bash
python3 refragmented-linux.py --sensitivity 1.5
python3 refragmented-linux.py --invert-y
python3 refragmented-linux.py --check-only
python3 refragmented-linux.py --no-launch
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

Make sure the actual game window is focused, not the launcher. Press and release F8. The helper waits for a stable release and retries temporary pointer-grab failures for up to three seconds. If capture still fails, try an X11 desktop session and check whether another application holds the pointer. If the game title differs, use `--title` with the appropriate substring.

### Cannot connect to X11 / XTEST unavailable

Run the helper from your graphical desktop session. It requires access to an X11 display with the XTEST extension; native Wayland is unsupported.

### The launcher opens but the game does not start

Test the launcher independently using the same Wine prefix. The toolkit cannot repair missing game files, runtime dependencies, or launcher configuration errors.

## Contributing

Bug reports and improvements are welcome. When reporting a problem, include your Linux distribution, Wine version, desktop session type (X11 or Wayland), Python version, and relevant terminal output. Remove personal paths or sensitive information if necessary.

## Disclaimer

This is an unofficial community utility and is not affiliated with the developers or rights holders of .hack or Re-Fragment. Game files and required runtimes are not included. Compatibility may vary with Wine versions and desktop environments.

## Extra Steps by XeroOmega
Script now auto exits when game closes

For Evdev
Grant input Group Access Only to refragmented-linux.py

Create a dedicated sudoers drop-in file that allows YOURUSERNAME to run only this exact Python script with primary group input (while remaining user YOURUSERNAME, so Wine still uses your home prefix and never runs as root) Also adds wildcard so launch flags still work. Edit if you use an alternative install location
```bash
echo "$USER ALL=($USER:input) NOPASSWD: /usr/bin/python3 /home/$USER/.wine-refragmented/refragmented-linux.py, /usr/bin/python3 /home/$USER/.wine-refragmented/refragmented-linux.py *" | sudo tee /etc/sudoers.d/refragmented
```
```bash
sudo chmod 0440 /etc/sudoers.d/refragmented
```
```bash
sudo visudo -c
```
(Make sure visudo -c reports refragmented parsed OK.)

Launch with:
```bash
sudo -u "$USER" -g input /usr/bin/python3 /home/$USER/.wine-refragmented/refragmented-linux.py
```
NOTE: toggling evdev (with f8) disables all custom controls(but still allows normal controls in game) Game controllers are unaffected and function in either mode. you may need to adjust your sensitivity.

```bash
WINEPREFIX="$HOME/.wine-refragmented" winetricks -q dotnet48
```
from here your good to go

> **Security notes for `sudoers`:**
> * **Does not run as `root`:** `sudo -u "$USER" -g input` keeps your normal user UID and only attaches the `input` group to this single process, isolating raw input access from browsers and other desktop apps.
> * **Protect script ownership:** Because `NOPASSWD` allows executing `/path/to/refragmented-linux.py` with `input` privileges without a password prompt, ensure the script and its parent directory are owned by your user and **not** world-writable (`chmod 755`), otherwise any process able to modify the script could gain `input` group access.
> * **Wildcard arguments (`*`):** Including the `*` entry allows passing CLI flags (such as `--sensitivity` or `--invert-y`). Remove the `*` rule if you want `sudo` to enforce zero arguments.
