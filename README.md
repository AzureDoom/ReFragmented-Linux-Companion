# ReFragmented Linux Toolkit

An unofficial Linux companion utility for [.hack//Re-Fragment](https://discord.gg/nSXtMQHRjs) that combines guided Wine installation setup, automatic launcher startup, and improved mouse and keyboard controls in a single Python script.

No game executable modifications are required. The toolkit does not distribute the game or its assets.

## Features

- Mouse-controlled camera using the game's existing camera key bindings.
- Left, right, and middle mouse button mappings, plus Tab and Space aliases.
- F8 mouse capture toggle with automatic capture retries and debouncing on X11.
- Automatic mouse release when the game loses focus on X11.
- Native Wayland support through evdev/uinput, with device reconnection and capture release if the last keyboard or captured mouse is lost.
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

On Ubuntu or Debian:

```bash
sudo apt install python3 python3-evdev
```

On other distributions, install Python evdev using your package manager or install `evdev` in a virtual environment. This backend requires access to the physical mouse and keyboard event devices, plus write access to `/dev/uinput`.

Check your distribution's input device permissions first:

```bash
ls -l /dev/input/event* /dev/uinput
id
```

If your distribution uses the `input` group for its event devices and you accept the security implications below, configure group membership and uinput access:

```bash
sudo usermod -aG input "$USER"
sudo modprobe uinput
echo 'KERNEL=="uinput", SUBSYSTEM=="misc", MODE="0660", GROUP="input", OPTIONS+="static_node=uinput"' | sudo tee /etc/udev/rules.d/99-refragmented-uinput.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput
```

Log out completely and log back in for the new group membership to take effect. Check the device permissions again. If your distribution does not use the `input` group or does not load uinput automatically, follow its device permission and module-loading documentation. Do not make the devices world-writable.

**Security:** Membership in the input group can expose raw keyboard and mouse input across your desktop to every process running as your user. Access to uinput also permits synthetic input. This is not isolated to the helper or the game. Only grant these permissions if you accept that risk. Do not run the helper or Wine as root, and do not add a passwordless sudoers rule for the script. X11 users do not need these permissions.

If you previously created the `/etc/sudoers.d/refragmented` rule from an earlier version of these instructions, remove that specific rule with `sudo rm /etc/sudoers.d/refragmented` and validate the remaining configuration with `sudo visudo -c`. If you no longer use evdev and added the input group or udev rule solely for this helper, remove those grants as well.

Wayland capture operates globally, not just in the game. Press F8 to release the mouse and disable custom controls before switching applications. Use a relative mouse and a separate F8-capable keyboard event device; devices combining keyboard and relative mouse events on one node are not used as the F8 keyboard. XWayland may work with the X11 backend, but mouse capture is not guaranteed.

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

Complete any required Wine runtime and game launcher setup, then close the launcher and rerun the helper. If a fresh Wine prefix needs .NET Framework 4.8 for the launcher, you can try the following with Winetricks installed:

```bash
WINEPREFIX="$HOME/.wine-refragmented" winetricks -q dotnet48
```

Adjust the prefix if you use a custom one. This is a launcher runtime workaround, not a requirement for the input helper. The toolkit does not install Wine, download the game, install .NET runtimes, or automatically copy files.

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

On X11, Tab and Space aliases also work when mouse capture is disabled, provided the game is focused. On evdev, all custom mappings are active only while capture is enabled; F8 releases the mouse and disables them. Normal keyboard and game controller inputs remain available. The helper translates mouse motion into I/J/K/L camera inputs rather than implementing native analog mouse aiming.

Press Ctrl+C in the helper's terminal to stop it and release captured input. This does not intentionally close the game. By default, the helper waits for the launcher process and then for the selected Wine prefix to exit, including any other Wine programs running in that prefix. Use `--no-auto-exit` to keep the helper running. With `--no-launch`, automatic exit monitoring is disabled.

## Command-line options

| Option | Description | Default |
| --- | --- | --- |
| `--sensitivity FLOAT` | Positive mouse sensitivity multiplier | `1.0` |
| `--invert-y` | Reverse vertical camera movement | Off |
| `--wine-prefix PATH` | Select a Wine prefix | `~/.wine-refragmented` |
| `--install-dir PATH` | Override installation directory (inside prefix `drive_c`) | `drive_c/Games/Re-Fragmented` within the prefix |
| `--no-launch` | Run only the input helper; skips installation validation unless combined with `--check-only` | Off |
| `--check-only` | Validate installation and Wine availability without opening an input backend or launching | Off |
| `--title TEXT` | Case-insensitive game window title substring (X11 only) | `re-fragment` |
| `--help` | Display available arguments | — |
| `--no-auto-exit` | Keep running after the Wine prefix exits | Off |
| `--backend {auto,x11,evdev}` | Automatically detect the session or force a specific input backend | `auto` |

Examples:

```bash
python3 refragmented-linux.py --sensitivity 1.5
python3 refragmented-linux.py --invert-y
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

On X11, the helper waits for a stable release and retries temporary pointer-grab failures for up to three seconds. Check whether another application holds the pointer. If the game title differs, use `--title` with the appropriate substring.

On evdev, check the terminal for capture errors and verify mouse, keyboard and uinput permissions. The helper requires a separate F8-capable keyboard event device and a relative mouse. If the last keyboard or captured mouse disconnects, capture is released; reconnect the devices and press F8 again. A newly connected mouse whose grab fails will not generate custom input. Toggle capture off and on to retry a failed grab.

### Cannot connect to X11 / XTEST unavailable

Run the helper from your graphical desktop session. The X11 backend requires an X11 display with XTEST. On a native Wayland session, configure the evdev backend and use `--backend evdev` if automatic detection is incorrect.

### Permission denied opening input devices / uinput

Follow the Wayland setup above. Make sure the permission changes have taken effect in your current login session. Do not launch the helper with sudo to work around permission errors.

### The launcher opens but the game does not start

Test the launcher independently using the same Wine prefix. The toolkit cannot repair missing game files, runtime dependencies, or launcher configuration errors.

## Contributing

Bug reports and improvements are welcome. When reporting a problem, include your Linux distribution, Wine version, desktop session type (X11 or Wayland), Python version, and relevant terminal output. Remove personal paths or sensitive information if necessary.

## Disclaimer

This is an unofficial community utility and is not affiliated with the developers or rights holders of .hack or Re-Fragment. Game files and required runtimes are not included. Compatibility may vary with Wine versions and desktop environments.
