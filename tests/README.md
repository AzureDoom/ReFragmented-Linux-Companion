# Tests

These scripts check the toolkit without touching your real setup. None of them needs root, Wine, Steam, or the game, and none installs anything. Each one prints one `PASS` or `FAIL` line per check, then the number of failures, and exits with status 0 when everything passes and 1 otherwise. Run any of them with `--help` for details.

By default each script tests the `refragmented-linux.py` and `wayland-worker.sh` in the folder above `tests/`. Pass other paths as arguments to test different copies.

| Script | What it tests | Needs |
| --- | --- | --- |
| `test_companion.py` | The companion's logic and command line | Python 3.10+ |
| `test_worker.py` | The Wayland input worker inside `wayland-worker.sh` | `python3-evdev` |
| `test_x11.py` | Window detection and the X11 backend | `python3-xlib` and an X server, such as Xvfb |
| `test_gui.py` | The optional settings window, `refragmented-gui.py` | Python 3.10+; for the window part, `tkinter` and an X server such as Xvfb |
| `test_game_settings.py` | Reading and changing the game's `settings.xml` | Python 3.10+ |
| `test_chaosgate.py` | ChaosGate support (and, again, the settings and version checks it builds on) | Python 3.10+ |

## Running them

```bash
python3 tests/test_companion.py
python3 tests/test_worker.py
python3 tests/test_game_settings.py
python3 tests/test_chaosgate.py
Xvfb :1 -screen 0 1280x800x24 &        # a separate, invisible X server
DISPLAY=:1 python3 tests/test_x11.py
DISPLAY=:1 python3 tests/test_gui.py    # without tkinter or a display, the window part is skipped
```

`test_gui.py` expects a Tk that draws with Xft (any distribution's python3-tk). Under the AppImage's own Python, which uses plain X fonts, the window shows plain text in place of symbols, so the two checks that look for the ↺ and ● symbols fail there on purpose.

## `test_companion.py`

Unit and end-to-end tests for `refragmented-linux.py`. It runs inside a throwaway home folder: if `HOME` isn't already a temporary folder, the script creates one and restarts itself there. Fake Steam, Proton, Wine, Lutris, and Bottles folders are built inside it.

It checks:

- **Command line:** option parsing, invalid values, options that can't be combined.
- **Saved defaults:** loading and validating `config.json`, flags overriding saved values, file permissions (`0600`), `--clear-defaults` keeping key bindings, `--show-defaults`, and remembering typed options at exit (only typed options, overwriting old values, keeping everything else, in-game scroll speed winning).
- **Scroll speed and camera taps:** Shift/Ctrl+F9 steps and limits, scroll hold times, and the 30 ms tap pattern (tiny nudges, finishing a started press, reversals).
- **Runners and prefixes:** discovery, Proton-GE version ordering, name and path matching, the saved Proton build winning for `--runner proton`, older config formats.
- **Worker version:** the version in `wayland-worker.sh` matches the companion's.
- **Installation check:** links inside `drive_c` are reported, links above it are allowed.
- **Process matching:** a process in another prefix (such as `~/.wine` versus `~/.wine-refragmented`) is never mistaken for the game.
- **4.23:** the plugin manager key parser (F7 to F9 and the mouse buttons refused), on/off for overlay settings, ChaosGate plugin packages (both layouts, checksums, core files skipped, path escapes), AppImage updates with fake GitHub answers (version compare, foreign files and odd tags ignored, digest mismatch, missing digest, a non-AppImage file, a good update), .NET 4.8 detection and the winetricks command for Proton, Flatpak protontricks and System Wine, the first-run steps, and the bindings switches. Nothing is downloaded.
- **Steam shortcuts:** reading and writing `shortcuts.vdf`, keeping Steam's own fields, backups, and never touching your own shortcuts.
- **Launcher wrapper and `.desktop` entry:** `bash -n` and (if installed) `shellcheck` on the wrapper, and quoting of unusual paths.
- **Runner hints:** the `ntlm_auth` / winbind hint appears for Wine when it is missing, and not for Proton or when it is installed.
- **Key bindings:** defaults, reserved keys, duplicates, saving only changes, resetting, and the arguments passed to the worker.
- **`--camera-feel stick`:** with a fake `/sys/class/hidraw` tree and a FIFO standing in for the Deck controller: only the Deck (28DE:1205) is picked, an untouched pad doesn't turn, a touch right or left of centre holds L or J (also while the finger rests), returning to the centre or lifting releases, the deadzone holds, other report types are ignored, and only the newest report counts. Also parsing, saving and validating the option.
- **`--game-camera-speed`:** reading and writing the game's `camera_rotation_sensitivity` in a sample `settings.xml` (only that value changes, Windows line endings kept, the first original kept as a backup, the value added when missing, nothing created when the file is missing), range checks, and saving.
- **`--block-real-keys`:** loading, validation, command-line override, shortcuts, worker arguments.
- **Game file names:** the installation check, launcher lookup and setup help accept both `Epitaph Launcher.exe` / `Data/Epitaph.exe` and the older `Re-Fragment` names.
- **Runner choice and Steam account:** runner ranking (System Wine, then GE-Proton and stable Proton newest first, then Experimental, then the rest), a saved system Wine path keeping the name System Wine, and the Steam shortcut going to the most recently signed-in account from `loginusers.vdf`.
- **Renderer hint:** DirectX 12 is flagged for every runner, Automatic only for Proton, and nothing without a settings file.
- **Steam Deck:** SteamOS detection from an `os-release` file (with and without quotes, in Python and in the wrapper), Gaming Mode (gamescope) detection, `auto` choosing the X11 backend on SteamOS and in gamescope, the Wayland worker being refused on SteamOS, the wrapper running without a terminal in Gaming Mode and writing `last-run.log`, python-xlib being found in the `--install-xlib` folder, and `--cleanup` removing that folder and the log. It doesn't download anything; a real `--install-xlib` run is described under [Testing with the real game](#testing-with-the-real-game).
- **File checker (`--check-files`):** a good install passes and changes nothing, a missing game fails with status 1, every area is reported, invalid or unreadable `config.json` is flagged, a missing runner is an error, and a wrapper that points at a moved companion is caught.
- **`--save-only`, `--game-camera-speed off`, `--cleanup --yes`:** only the given options are saved (privately) without checking or launching, `off` removes the saved camera speed, `--yes` only goes with `--cleanup` and lets it run without a terminal, and `--create-shortcuts` adds the Settings menu entry when the window's script is present (removed again by the cleanup). `--bind square=none` survives saving and loading.
- **Run logs:** a terminal run logs too and the newest three are kept in order, the output still reaches the terminal, the log is private, log-only mode (wrapper and window) prints nothing, `--no-logs` keeps nothing (also without a terminal), one-shot actions don't rotate the logs, a child process's output (as Wine's) reaches both the terminal and the log, and the wrapper tells the companion to log only and removes an empty startup log.
- **Shortcuts one at a time:** listing, no target without a terminal, one game shortcut alone, settings shortcuts needing the window's script, the Steam shortcut alone, the wrapper staying while another game shortcut needs it and going with the last one, unknown targets.
- **Suggested fixes (4.17):** distribution families and their package names, the exact companion command, saved bindings that are no longer allowed, the last run's error or traceback, shortcuts that start a missing script, a game shortcut without its wrapper, a private settings file, logs turned off, startup errors, every problem having a fix, root fixes only in a terminal, the numbered fix list, and `--cleanup` listing what is left behind.
- **Checklists:** the X11 and Wayland groups, a missing DISPLAY as a warning, the unused backend's parts never failing, a missing worker counting when it is the backend, and the groups in `--check-files`.
- **Shoulder and stick buttons:** L1-R3 send Q/E/1/2/C/V, start unbound, take mouse buttons and keys, are never blocked, and the newly found game keys are reserved.
- **Saving (4.15):** `--check-only` never saves, also with `--save-defaults` or a terminal; a failed check saves nothing and asks nothing.
- **Worker startup and shutdown:** stand-in worker programs that get ready, hang after starting, never start (passwordless), exit, ignore SIGTERM, or are older and print no start line; a scroll speed reported just before exit is kept; and concurrent config writers (threads and another process) lose nothing.
- **Key probe:** which keys are probed (known game keys and the helper's bindings skipped), matching answers to controller buttons, saving privately and recovering from a damaged file, ask mode stopping with q, the start gate offering to start the game and waiting for it, `results`, `reset`, and refusing ask mode without a terminal.
- **End to end:** real runs of the CLI for `--check-only`, `--create-shortcuts`, `--remove-shortcuts`, `--bind`, `--reset-bindings`, `--show-bindings`, `--cleanup` (refused without a terminal or `--yes`), and the setup help printed when the check fails.

## `test_worker.py`

Takes the worker program out of `wayland-worker.sh` and runs it for real, but with fake keyboard and mouse devices and a fake uinput device that records every key the worker would send. It uses `python3-evdev` only for its key code tables; it doesn't open `/dev/input` or `/dev/uinput`. Without `python3-evdev` it prints `SKIP` and exits 0.

It checks:

- The default controls send the right game keys (Tab → `M`, Space and right button → `Z` held as one press, left → `X`, middle → `F`).
- Remapped controls work, and the old inputs no longer do.
- Several devices: a key held on two keyboards stays down until both release it; unplugging a keyboard (read error) or a mouse (gone from the device list) releases what it held; Shift on an unplugged keyboard no longer counts; passed-on keys are aggregated across keyboards.
- L1, R1, L2, R2, L3 and R3 bound to mouse buttons and keys send `Q`, `E`, `1`, `2`, `C` and `V`.
- `--bind` refuses reserved keys, mouse buttons for `capture`, typing keys for the toggles (only F3 to F11 and navigation keys), unknown or unsafe codes, and duplicates.
- Only one worker runs at a time, and its lock goes with it.
- Every key the companion reserves is also reserved in the worker, and the worker knows every input the companion offers.
- Controllers are never treated as a keyboard or mouse.
- `--block-real-keys`: the keyboard is grabbed only once no key is held, real `I J K L X Z F M` presses are dropped, other keys are passed on, keys still held are released when blocking ends, `always` works without mouse look, and `off` grabs nothing.
- Focus flicker: a 0.1 s loss of focus keeps mouse look on (movement still turns), a 0.5 s loss ends it. The mouse grab ends the moment focus is lost, comes back after a flicker, and doesn't once mouse look has ended (worker 4.18). The test repeats the focus state every 50 ms, as the helper does; when that stops for over a second the keyboard grab for `--block-real-keys` ends, and it comes back once confirmations resume (worker 4.19).
- `--camera-keys`: steady mouse movement gives many taps in tap mode and one held press (released afterwards) in hold mode, and the companion passes `--camera-keys hold` (the default) to the worker, but nothing for tap.

You may see worker status lines such as `Mouse look: True` between the results; that's normal.

## `test_x11.py`

Runs against a real X server. It creates its own windows and sends fake key and mouse events there, so use a separate server such as Xvfb rather than your desktop. Like `test_companion.py`, it restarts itself in a throwaway home folder if needed.

It checks:

- **Window detection:** by `WM_CLASS`, by `_NET_WM_PID` together with the game's `WM_CLASS` (the PID number alone never counts, since another PID namespace can reuse it), and by `--title`; the launcher window is ignored, and the EWMH active window is used.
- **Backend:** the X11 helper starts and exits cleanly on Ctrl+C, remembers the options it was given, and a rerun overwrites them.
- **`--block-real-keys`:** with a test window that records the keys it receives, real `I` and `L` presses are blocked and `Q` gets through, the helper's own camera presses still arrive, `mouselook` blocks only while mouse look is on, and keys work normally again once the helper exits.
- **Pointer held by another client:** with a second connection holding a pointer grab (as the game did through Wine on a Steam Deck), mouse look starts without a grab, mouse movement still sends camera keys, a left click still sends Circle and the wheel still drives scroll zoom (read through XInput2 raw events), and mouse look turns off cleanly. With the normal grab, one click is one Circle press (no double count from the raw events).
- **PID namespaces:** a stand-in game started in its own PID namespace (as root, with `unshare`; skipped otherwise) whose window names PID 1 and the game's WM_CLASS counts as the game, and doesn't without that process. With a non-game WM_CLASS (even with a matching `--title`), a near-miss WM_CLASS or another PID inside the container, it doesn't count.
- **Strict focus:** with a stand-in game process in the selected prefix (and one in another prefix): nothing counts without it; an unrelated program's window and the other prefix's game never count despite the game's title and WM_CLASS; an unknown PID, or the game's PID with another program's WM_CLASS, doesn't count; `_NET_ACTIVE_WINDOW` decides over the X focus (none active, another program active) unless the X focus is trusted, and without it strict checking gives no focus. On a Wayland desktop the X11 backend warns once and stays off without `_NET_ACTIVE_WINDOW`, releases the pointer at once when another window is active, and keeps mouse look after a quick return.
- **X-Resource:** a stand-in game process (a Python recorder with `Epitaph.exe` on its command line) creates the windows the helper must accept. The server names it as their creator; its window counts, but not with a disagreeing `_NET_WM_PID`, and windows this test creates itself never count, whatever PID, WM_CLASS or title they claim. Skipped if the server doesn't report client PIDs. The server must name this test's own connection with this process's PID before its answers count; when it seemingly doesn't (as from another PID namespace), they are ignored and the window needs the game's WM_CLASS.
- **Blocking limits:** the helper's L reaches the game while a real blocked I is held (and the I doesn't), and a key grabbed by another program is reported as partial blocking.
- **Shoulder buttons:** a key bound to `l1` makes the helper press `Q`, even with `--block-real-keys always`.
- **`--probe-keys watch`:** waits until the game window has focus, then taps each key (including Escape and Shift) once into it.

If python-xlib was installed with `--install-xlib` (as on a Steam Deck, where there is no system package), the test finds that copy too.

## `test_gui.py`

Tests for the optional settings window, `refragmented-gui.py`, in a throwaway home folder.

Without a window, it checks the light/dark detection with fake desktop answers (portal dark and light, the GNOME setting when the portal has no preference, COSMIC, KDE colours, `GTK_THEME`, light when nothing is known) and the settings logic: loading defaults and older configs, slider limits taken from the companion, validation of typed values, what Save writes (including removing values that are switched off, and runners stored the way the command line stores them), the matching command-line options (parsed back with the companion's own parser), a round trip in both directions with the command line, and how pressed keys and mouse buttons map to input names (reserved keys, Shift/Ctrl, keypad without Num Lock).

With tkinter and a display (for example Xvfb) it opens the real window and drives it: the seven tabs, the Game settings tab filled only when shown and page by page, the server indicator turning green and red, the worker warning, the passwordless card, the Home tab (Launch game, the setup summary, the client version and server status without the address), scrolling on a small screen, sliders following typed values and the other way round, invalid values blocking Save, the camera speed slider following its switch, remapping by pressing a key, clicking a mouse button and picking from the list, moving an input between actions after asking, refusing to leave a toggle without a key, unbinding a face button, Save and Revert, the runner choice, the file checker table, command output in the pane, unsaved edits surviving a command, launching with and without a terminal app, and the confirmed full cleanup. Also the grouped Checks list, launching without a terminal app (following only the new log), the Keep logs switch, creating and removing one shortcut, switching between light and dark while keeping unsaved edits, and the Checks tab's fixes: a selected problem shows its fix, Copy fix copies it, Run fix applies a fix that needs no root and checks again, and rows without a fix offer nothing to run. Message boxes are answered automatically.

## `test_game_settings.py`

Tests for `--game-settings`, `--set-game-setting` and the Game settings tab's engine, in a throwaway home folder: reading values and nested groups; refusing broken, oversized and DOCTYPE files; every option's default passing its own check; the client's validated keys all covered; bools, choices by value or label, resolutions, colours, whole numbers and ranges; combined choices (Window mode, CRT preset); `default`; unknown keys with a suggestion; the game's own keys refused; editing in place with comments, layout and Windows line endings kept; missing groups created; the backup kept once; a broken file never rewritten; the command line; the file checker's report; and `--game-status`: the client's version read from the program, matching or not, an interrupted update, a client path leaving the game folder refused, and the server reachable, closed or unusable, never printing its address.

## `test_chaosgate.py`

Unit and command-line tests for the game-settings, version and ChaosGate parts of `refragmented-linux.py`, in a throwaway home folder. Nothing needs Wine, the game, the network or root: a local socket stands in for the game server, and fake answers stand in for GitHub and Microsoft.

It checks:

- **`settings.xml`:** reading values and nested groups; refusing broken, oversized and DOCTYPE files; every option's default passing its own check; the client's validated keys all covered; bools, choices by value or label, resolutions, colours, whole numbers and ranges; combined choices (Window mode, CRT preset); `default`; unknown keys with a suggestion; the game's own keys refused; editing in place with comments, layout and Windows line endings kept; missing groups created; the backup kept once; a broken file never rewritten; `--game-settings` and `--set-game-setting`.
- **Version and server:** the version resource, current, changed and unfinished-update states, a client path leaving the game folder ignored, the server from `connection.xml`, reachable, closed and unusable addresses, and `--game-status` never printing the address.
- **ChaosGate:** finding it, its data folder, Windows paths, setting its game folder without replacing one you set, lenient JSON, plugins (installed, waiting, third-party, case-insensitive state, switching on and off), third-party list rules, `overlay.ini` editing, plugin zips (good ones, one top folder, replacing, and refusing paths leaving the folder, absolute paths, links, missing `plugin.json`, bad names, a missing program, too many files, non-zips), installing ChaosGate from a zip (program replaced, data kept, never into the game folder) and from a fake GitHub release (a wrong or missing digest installs nothing), refused download hosts, the .NET installer (checked hash, quiet install, a wrong hash runs nothing), the checks, the command-line options, remembering `--launch-with` and `--chaosgate-dir`, and `start_launcher` starting ChaosGate.

## Testing with the real game

These scripts don't need the game. To check the controls against the real game window, run the companion under Xvfb with your prefix, start `Data/Re-Fragment.exe`, and watch the key state with `xdotool` or a small Xlib script. Keep the network off for such tests (for example with `unshare -n`) so the launcher can't update anything.

To check `--install-xlib` for real, run it with `HOME` and `XDG_DATA_HOME` pointing at a temporary folder (it needs internet access to PyPI), then confirm that `python3 -I -S` (which hides your system packages) can still load Xlib through the companion's `import_xlib()`. Nothing here can stand in for a real Steam Deck: Gaming Mode, gamescope's XWayland, and Steam Input layouts have to be checked on the device.
