# Changelog

All notable changes to the **ReFragmented Linux Toolkit** since the Wine-only release are documented in this file.

## [4.24.0] - Xero's mods and the Core Pack

Saved settings carry over. The Wayland worker is unchanged (still 4.23). Server rules: nothing here plays for the player; the editor commands only open or close a mod's editor.

### Changed
- **ChaosGate installs only where it is safe.** `--install-chaosgate` (and **Install or update ChaosGate**) now
  installs only into a new or empty folder, or one positively identified as ChaosGate (a `ChaosGate.exe` that is a
  Windows program), and refuses the game folder, any folder inside it and any folder it is in.
- **ChaosGate updates keep your files and can be undone.** An update no longer deletes the folders the release has
  before unpacking it: the release is unpacked on the same disk, then each of its files replaces the old one, which
  is kept aside until all are in; on any error every file is put back. Files the release doesn't have stay, folders
  or links in the way stop it before anything changes, and `data` and `plugins-available` only get missing files.
- **The AppImage checks for updates from the settings window too.** Opening the AppImage (the settings window, its
  default) runs the daily update check in the background, as starting the game does, and shows what it did in the
  output pane. The check is claimed first, so a game started from the window doesn't check again.
- README: the mouse look section points ChaosGate players to Mouse Look & Buttons.
- **Virtual Hitboxes is part of the HUD Layout Editor** (1.7.3): the helper shows it installed and on when the editor is,
  and its editor commands (Ctrl+F6, reset) still go to its own settings folder.
- **The Wayland worker missing at launch is a question, not a stop.** On a Wayland desktop with the worker not
  installed (for example removed while Mouse Look & Buttons did the input, then the mod switched off in game), Launch
  game (settings window) and the terminal launch offer:
  - **Switch Mouse Look back on** (when it is installed but off in ChaosGate): it does the input in game, no worker;
  - **Install the worker** (as before; the terminal also offers the passwordless rule);
  - **Start without Wayland input handling, once** (new `--no-input-once`, never remembered);
  - **Start without it and keep it off**: saves `wayland_input` off, the same switch as the Controls tab's "Wayland
    key and mouse bindings" (or `--wayland-input` turns it back on).
  Without a terminal it stops as before, naming those options. The Home tab's worker warning has a "Turn off Wayland
  input" button next to Install worker, and no longer shows while the Wayland bindings are off.
- **With Mouse Look & Buttons, no input control outside the game.** While the mod does the input in game (installed
  and on, the game started through ChaosGate):
  - the settings window says once, on the Home tab, that you no longer need input control outside the game, and
    removes an installed Wayland worker (new `--uninstall-worker`; asks for your password in a terminal). After that
    the Home tab offers **Remove worker** while the worker is still installed;
  - the companion's own input control is off: the Controls and Keys tabs are hidden, and **Tools**, **Open input
    controls…** opens them in a window of their own (with a note that they apply only without the mod); the Tools
    tab's python-xlib and worker installs are greyed out, and `--reinstall-worker` and `--install-xlib` say they
    aren't needed (`--helper-input` does them anyway). Without the mod (switched off or removed) the tabs come back in
    their place by themselves and an open window closes. Saved input settings are kept;
  - the checks' **ChaosGate** group shows the mod (on, on but not loaded with the official launcher, off, not
    installed) and an installed worker that isn't needed; the X11 and Wayland groups need nothing. Not installed, the
    checks recommend it from Xero's plugin list (`.../ChaosGateMods-repo/main/repo.json`), with **Run fix** adding the
    list to ChaosGate.
- The terminal windows the GUI opens (setup, installers, cleanup, the game) close by themselves when the command
  succeeds, after a two-second "Finished"; on an error they still wait for Enter so it can be read.

### Added
- **Xero's mods** (UI Suite, HUD Layout Editor, Virtual Hitboxes, Smooth Fields, from XeroOmega/ChaosGateMods-repo): a card on the ChaosGate tab and `--mods`, `--mod NAME --mod-action settings|docs|backup|reset|editor|editor-open|editor-close` and `--add-mod-lists`. Settings folder and readme links, a settings backup (zip in `data/companion-backups`), a reset that backs up first, and the on-screen editors of HUD Layout Editor and Virtual Hitboxes opened or closed while the game runs, through a command file the mod reads (`data/pluginConfigs/<Mod>/companion-command.json`; ignored after 30 s).
- **Core Pack**: `--core-pack-status`, `--core-pack-install [ZIP]` and `--core-pack-uninstall`, and buttons for them. The pack for the ChaosGate files installed now is downloaded from the repository's `core/index.json` and checked against its SHA-256; it is installed the way its own `install-core.sh` does (only over the exact original files, originals kept in `data/core-pack/backup-<version>`), without running anything from the zip.
- `--mods` shows `overlay.ini` `[hudlayout]` and `[smoothfields]` `enabled`, which ChaosGate 0.8.37 sets while a plugin asks for them.
- **Mouse Look & Buttons** (Xero's ChaosGate plugin: this helper's mouse look, scroll zoom and bindings inside the game, Windows too) joins Xero's mods. While the game starts through ChaosGate with it installed and on, the input helper isn't started: no X11 helper, no Wayland worker or password, and nothing pressed twice. The Home tab says so and drops its worker warning, and first-run setup skips python-xlib and the worker. `--helper-input` starts the helper anyway (not remembered).

### Tests
- `test_chaosgate.py`: ChaosGate refused in the game folder, a folder it is in, a folder with other files, or one with
  a fake `ChaosGate.exe`; installed into an empty and a new folder; an update keeps files the release doesn't have,
  leaves no staging folders, is undone after a failure halfway, and stops before any change at a folder in a file's
  place or a link out of the folder. `test_gui.py`: the settings window runs the daily update check once, shows its
  lines, and skips it with Update automatically off.
- `test_chaosgate.py`: Mouse Look & Buttons keeps the helper off only while it is installed and on, through ChaosGate; its check rows (recommended from Xero's repo.json when missing, a worker that isn't needed), the backend checks needing nothing, the input setup commands refused without `--helper-input`, and the one-time notice file. `test_gui.py`: the worker is offered for removal then, the Controls and Keys tabs move to Tools and its window (editable) and come back in place without the mod, and the one-time notice shows once and removes the worker.
- `test_chaosgate.py`: the mods (states, command file, backup, reset online and offline, Smooth Fields' overlay.ini keys) and the Core Pack (index, install from the list and from a zip, backup, plugins copied, a stray file left out, uninstall, refusal over unknown files, a bad SHA-256, a damaged file), and the `--mod` option checks.

## [Patch 4.23.2] - key probe: you press every key

Server rules check (Re-Epitaph modding rules: nothing may play for the player). Saved settings carry over. The Wayland worker is unchanged (still 4.23).

### Removed
- **`--probe-keys watch`.** It tapped one key into the game every 4 seconds with nobody pressing anything, while you were logged in, which is input the player didn't make. `--probe-keys ask` (the default) stays: you press every key yourself and type what it did. `results` and `reset` are unchanged, and results already saved by watch mode still show. The keys it was used to find are already built in.

### Tests
- `test_x11.py`: the watch-mode test is gone with the mode.

## [Patch 4.23.1] - the AppImage starts the game again

### Fixed
- **The AppImage didn't start the game (or ChaosGate).** With no options the AppImage opens the settings window, and that is what the launcher wrapper, the game shortcuts, the Steam shortcut and the window's **Launch game** got: they ran the AppImage with no options, so another settings window opened instead of the game. They now pass `--cli`, which always runs the companion (`--cli` alone starts the game, like `python3 refragmented-linux.py`). Shortcuts made by 4.23 are repaired by themselves: whenever the new AppImage runs (its window or any command) it rewrites a launcher wrapper that started an AppImage without `--cli`, keeping its options, and the game and settings menu entries; and when such a wrapper starts the AppImage without a terminal, the AppImage starts the game instead of the window. The plain scripts were not affected.
- The setup instructions printed for a missing game suggest `--install-dotnet48` for .NET 4.8.

### Changed
- New icon (1024 × 1024, unchanged from the artwork) for the AppImage, the shortcuts and the settings window.

### Tests
- `test_companion.py`: the wrapper and the window's commands pass `--cli` to the AppImage; old wrappers are repaired, current ones and the plain scripts' are left alone.

## [Patch 4.23] - AppImage, first run, .NET 4.8, and a worker locked to you and your game

Built on 4.22-chaosgate.1. Saved settings carry over. **Reinstall the Wayland worker** after updating (the Home tab offers it, or `--reinstall-worker`): its version is now 4.23.

### Added
- **AppImage** (`ReFragmented-Companion-4.23-x86_64.AppImage`): one file with the companion, the settings window, the worker's installer, and its own Python 3.12, Tk and python-xlib. No options opens the window; any options go to the companion. Shortcuts, the launcher wrapper and the Steam shortcut start the AppImage. The window uses the system's Tk when there is one (desktop fonts), otherwise the bundled Tk with plain text in place of symbols. Built with `tools/build-appimage.sh`, where every download is checked against a pinned SHA-256.
- **Self-update for the AppImage**: once a day at launch it checks the latest GitHub release for a `*x86_64.AppImage`, downloads a newer one, checks it against the SHA-256 GitHub publishes (no digest, no install), checks it is an executable, and swaps it in for the next start. Only files from the repository's own releases are accepted. `--check-update`, `--update`, `--auto-update`/`--no-auto-update`, `--update-repo OWNER/NAME` (default `AzureDoom/ReFragmented-Linux-Companion`), and an **Updates** card on the Tools tab.
- **First run** (`--first-run`, and a new **First run** tab, opened by itself when nothing is saved yet): every setup step in order with what's done ticked, for a first time, a new computer, or setting up again: runner, prefix (`--init-prefix`), game files, .NET Framework 4.8, python-xlib or the Wayland worker, ChaosGate and .NET 8 when used, shortcuts, saved settings. **Do it** per step, **Do all missing steps**, terminals where a password or a long install is involved.
- **.NET Framework 4.8 for the official launcher** (`--install-dotnet48`; First run; Game & runner > **Install .NET 4.8**): installed with winetricks into the prefix you set, using your runner: System Wine, or Proton's own Wine with its libraries and the `pfx` prefix. Winetricks comes from the system, Flatpak protontricks, or a pinned copy (winetricks 20250102, SHA-256 checked). Checks for `cabextract` and `unzip` first. `--check-files` has a **.NET Framework 4.8** row (an error when the official launcher is used and it's missing), and a launch with the official launcher offers to install it.
- **X11 and Wayland key and mouse bindings are each optional** (Keys tab switches, `--no-x11-input`, `--no-wayland-input`; both on by default). With one off, the game starts without that input helper.
- **Plugin manager key picker** (ChaosGate tab, **Choose key…**): press a key or choose from a list of keys with their Windows key codes (hex and decimal). **F7, F8 and F9 can't be set** (the helper uses them), nor the left and right mouse buttons; the command line refuses them too. `--chaosgate-keys` lists the keys; `--chaosgate-ini overlay.toggle_key=F10` takes names.
- **Hover help** on the options, with what each does and its command-line equivalent.
- **Game settings:** every number is a **slider** with the game's minimum and maximum shown at each end (plus a box or the game's presets for exact values), and a **↺** appears next to any setting that differs from its default; click it to put that setting back.
- **Game & runner** shows the folders found automatically, **greyed**, and the ones you set normally; **Clear** goes back to automatic. It also shows what Automatic picks for the runner and whether .NET 4.8 is in the prefix.

### Changed
- **The Wayland worker works only for you, and only while your game runs** (worker 4.23). The installer records the installing user (`/usr/local/libexec/refragmented/allowed-uid`); the worker refuses to start for anyone else, opens no keyboard or mouse until that user's game, launcher or ChaosGate is running, gives up after 10 minutes if it never starts, and releases everything and exits 20 seconds after the game closes. Focus reports are ignored while the game isn't running. The passwordless rule's notice, the Tools tab and the README now say so: only you **and** only while the game runs.
- `texswap.enabled` and `texswap.log` are on/off switches on the ChaosGate tab (still stored as 1/0 in `overlay.ini`; the command line takes `on`/`off` too).
- **Every dialog matches the window's theme**: messages, questions, the colour picker (RGB sliders, hex box, swatches), the key picker and the file pickers.
- **ChaosGate plugin zips** in the release layout (`plugins-available/<Name>/plugin.json`, several plugins per zip, optionally in one top folder) install; before, only `plugin.json` at the top was accepted, so most real plugin releases were refused. A `SHA256SUMS` in the package is checked before unpacking, and ChaosGate's own files in a package are left out with a note.
- `--cleanup` also removes the downloaded winetricks copy, the update-check note and the AppImage's icon copy.

### Security
- Worker: caller and game-running checks above. The installer still writes the sudoers rule only for the installing user, checked with `visudo -cf`.
- Updates and winetricks: HTTPS only, to a fixed list of hosts (redirects included), size limits, SHA-256 checked before anything is used, written next to the target and swapped atomically; a leftover file or link at the temporary path is removed first.
- AppImage paths are trusted only when the running companion is inside the AppImage's own folder, so a stray `APPIMAGE` variable can't redirect shortcuts or updates. The worker's installer is copied out of the AppImage before `sudo sh` runs it.
- Plugin packages: the existing limits (32 MB, 256 files, 64 MB unpacked, no links or paths leaving the folder) apply to every plugin in a package, plus the package's own checksums.

### Tests
- `test_companion.py`: the key parser (F7 to F9, mouse buttons, names, codes), on/off for overlay settings, plugin packages (top-level, release layout with several plugins, checksums good and bad, core files skipped, path escapes, source zips), updates (version compare, release parsing, foreign URLs and odd tags ignored, digest mismatch, no digest, non-AppImage file, a good update), .NET 4.8 detection and the winetricks command for Proton, Flatpak protontricks and System Wine, the first-run steps, and the bindings switches.
- `test_worker.py`: no game, nothing read; the game closing releases keys; caller checks; finding the game in `/proc` and ignoring other users' processes.
- `test_gui.py`: nine tabs, First run, the key picker's label and key codes, texture-swap switches, bindings switches, the update repository, auto-detected folders greyed and Clear, game-setting sliders and the reset arrow, the passwordless wording.

## [Patch 4.22-chaosgate.1] - ChaosGate plugin list fix

### Fixed
- **The ChaosGate tab's plugin list was empty while the in-game plugin manager showed plugins.** The tab only listed plugins already downloaded into `data/plugins` (and the local `plugins-available` folder). The plugin manager also offers ChaosGate's official plugins from the list it downloads (`data/plugin-list.json`), before any is installed. The tab and `--chaosgate-plugins` now show those too, marked **install in game**; installed ones come first. Testing-only plugins show when "Receive testing versions" is on. ChaosGate still checks the list's signature itself before installing anything; the helper only reads it for display.
- The ChaosGate tab reads the plugins again each time it is opened, so plugins installed or switched in game while the window was open show up without restarting it.
- The **Plugins** check counts installed plugins separately from the ones offered in game, and the ItemIcons, Fragment Ultrawide and CRT rows say "not installed" until they are.

## [Patch 4.22-chaosgate] - patch 4.22 with ChaosGate launcher support

A fork of patch 4.22 with the optional ChaosGate support from the earlier 4.19 build added back. Everything in 4.22 is unchanged. Saved settings carry over in both directions: plain 4.22 ignores the ChaosGate settings. The worker stays at 4.20.

### Added
- **ChaosGate support** (optional; a new **ChaosGate** tab and options). [ChaosGate](https://github.com/dotChaosGate/ChaosGate) brings the in-game plugin manager, HD texture packs including BC1 and BC3 art, ultrawide, the CRT plugin and UI mods such as ItemIcons (armour slot and weight on armour icons). The helper:
  - installs or updates it from GitHub (`--install-chaosgate`, checked against the SHA-256 GitHub publishes; `--chaosgate-zip` for a downloaded zip), keeping its data;
  - installs the .NET 8 Desktop Runtime it needs into the prefix (`--install-dotnet`, checked against Microsoft's SHA-512);
  - starts the game through it (`--launch-with chaosgate`, remembered), after pointing it at the game folder;
  - lists its plugins and switches them on or off for the next start; adds plugin and texture-pack zips to its local folder (checked like ChaosGate's own downloads: size, file count, no links or paths leaving the folder); manages third-party plugin lists with ChaosGate's rules; and changes `overlay.ini` (plugin manager key, texture swaps);
  - checks it all in a new **ChaosGate** group of `--check-files` and `--chaosgate-status`: version, runtime, game folder, renderer, ItemIcons, Fragment Ultrawide and the CRT plugin, ultrawide with the Widescreen aspect it needs, texture swaps.
- Not possible from Linux: the overlay's in-game features themselves (they need ChaosGate), installing official plugins outside the game (ChaosGate verifies their signatures in game), and converting texture packs to BC1/BC3.
- The Home tab's **Setup** list shows what starts the game: the official launcher or ChaosGate. **Launch game** starts it through ChaosGate when that is chosen on the ChaosGate tab.

### Changed
- The settings window has eight tabs: Home, Controls, Keys, Game settings, Game & runner, **ChaosGate**, Checks and Tools. The Checks tab has a ChaosGate group.
- The client and server status lives only on the Home tab. The earlier ChaosGate build's separate "Game client and server" card on Game & runner is not included.

### Tests
- New `tests/test_chaosgate.py`: finding ChaosGate, its data and game folders, plugins and plugins.json, third-party lists, overlay.ini, plugin and texture-pack zips (including hostile zips), installing ChaosGate from a zip and from a fake GitHub answer, the .NET installer with a fake download, the checks, and launching through ChaosGate.
- `tests/test_gui.py`: the ChaosGate settings saved like the command line, the ChaosGate tab (plugins, lists, switching a plugin on, overlay settings), and the Home tab showing ChaosGate as the launcher.

## [Patch 4.22] - sliders enable Save

### Fixed
- **Moving a slider on the Controls tab didn't enable Save.** Mouse sensitivity, Scroll speed and Camera rotation sensitivity updated their number box, but the window didn't notice the change: Save stayed off and the header still said Saved. Typing in the box or using its arrows worked. Moving a slider now counts as a change, like everything else.

### Tests
- `test_gui.py`: moving the sensitivity and scroll speed sliders enables Save.

## [Patch 4.21] - faster window, worker warning, live server status, removing the sudo rule

Saved settings carry over, and the worker stays at 4.20, so there's nothing to reinstall after 4.20.

### Added
- **Live server status.** The Home tab checks the game server once when the window opens and again every 10 minutes, without hashing the client again, and shows it with a green (online), red (not answering) or grey (unknown) dot and the time of the last check. The same dot and status sit in the window's header, so they show on every tab.
- **Worker warning on the Home tab.** When the installed Wayland input worker is a different version than the companion needs, or missing while Wayland needs it, the Home tab says so with a **Reinstall worker** (or **Install worker**) button. It runs `--reinstall-worker` in a terminal, which keeps the passwordless rule only if it was already set up. The warning is checked again every minute, so it goes away after the reinstall.
- **Removing the passwordless sudo rule.** `--remove-passwordless` (and `sudo sh wayland-worker.sh --remove-passwordless`) removes only the sudo rule, and any old rule from earlier releases. The worker stays installed, and sudo asks for your password at each launch. The Tools tab shows whether the rule is set up and has a **Remove passwordless rule** button.

### Changed
- The Home tab's **Check again** button is gone: the server is checked automatically.
- **The window opens about four times faster.** Most of the time went into building all 115 game settings at once. The Game settings tab is now filled when it's first shown, and each of its pages when it's first opened. The game folder and runner are looked up once at startup instead of three times. Measured with a large Steam library: about 0.85 s before, 0.2 s now.

### Tests
- `test_gui.py`: the Game settings tab filled only when shown, page by page; the green and red indicator and the header; a server check that keeps the client result; the worker warning shown and hidden; the passwordless card on and off; the worker notice for outdated, missing and not needed.
- `test_companion.py`: `--remove-passwordless` in the companion and the worker script.

## [Patch 4.20] - bug, redundancy and security review

A review of 4.19. Saved settings carry over, unless a toggle is bound to a typing key (see Security). **The worker is now 4.20**: on Wayland, accept the offered reinstall once, or run `python3 refragmented-linux.py --reinstall-worker`.

### Security
- **Toggles can't be typing keys any more.** With the optional passwordless rule, any program running as you can start the Wayland worker with its own `--bind` options and read what it prints. Binding `capture` or `scroll_mode` to a letter, and starting one copy per letter, would have shown every press of those letters in any program. Toggles are now limited to F3 to F11, Insert, Delete, Home, End, Page Up and Page Down, in the companion, the settings window and the worker. A saved toggle on another key is ignored with a warning and its default is used.
- **Only one worker at a time.** The worker holds a lock while it runs, so a second copy can't be started alongside the helper's.
- **`--install-xlib` installs exact versions** (python-xlib 0.33 and six 1.17.0), checked against their PyPI hashes, as wheels only, so no setup code runs and a changed or newer upload is refused.
- **The game client is hashed in pieces**, and not at all past 2 GiB, instead of being read into memory whole (a client path or link pointing at a huge file could exhaust memory).

### Fixed
- **Proton game windows.** Proton names the game's windows `steam_app_<id>` instead of the `.exe`. 4.19 required the `.exe` name for a window found by its PID, so where the X server doesn't report window owners (or an older python-xlib can't ask it) a Proton game's window wasn't recognized. `steam_app_<id>` counts again, still only together with a game process's PID.
- **Settings window:** after switching light/dark, the Home tab's Setup list was empty until the next save. At startup, a missing game folder was reported twice in the Output pane.
- `--game-status` said "not installed: not found (... not found)" for a missing client; it now says "not installed" once, with the reason.

### Removed (redundant)
- `game_window_with_focus()` and `active_game_window()`, two thin wrappers around `check_game_focus()` that only the tests used; its docstring now carries their explanation.
- An unused field in the XML reader, an unused import name, and a second `import re` in the settings window.

### Tests
- `test_worker.py`: typing keys refused for toggles, F-keys and navigation keys accepted, the companion's toggle keys all allowed, one worker at a time and the lock released after.
- `test_companion.py`: toggle keys, Proton's window class, the pinned and hash-checked xlib install.
- `test_game_settings.py`: an oversized client isn't read. `test_gui.py`: the Home tab's Setup after a theme switch. `test_x11.py` uses `check_game_focus()` directly.

## [Patch 4.19] - Home tab, game client and server, every game setting, light/dark button

Built on 4.18. Saved settings carry over. **The worker is now 4.19**: on Wayland, accept the offered reinstall once, or run `python3 refragmented-linux.py --reinstall-worker`.

### Added
- **Home tab** at the front of the settings window: a large **Launch game** button, the game client's version and whether it matches what the official launcher installed, whether the game server answers (checked in the background when the window opens), and what Launch game uses (runner, prefix, game folder, input). The server's address is never shown.
- **`--game-status`** prints the same: the client's version (read from the program itself), whether it matches `Data/launcher.json`, whether an update was interrupted, and whether the server accepts a connection. `--check-files` warns when the client differs from what the launcher installed.
- **Every game setting.** A new **Game settings** tab in the settings window, and `--game-settings` / `--set-game-setting KEY=VALUE` on the command line, cover all of the game's `settings.xml`: Display, Graphics, Interface, Retro, Game (including Alternative Notification Routing), Controls, Chat (including colours) and Sound, as the game's Options menu shows them, plus an **Advanced** page for the ones it hides (shader controls, HDR-style tone mapping, shadow distance, distant animation LOD) and **Other** for settings a newer game adds. The list, choices and limits come from the client (v0.1.704a's settings catalog and v0.1.825a's checks).
  - Each value is checked against the range the game accepts, because the game refuses the whole file over one bad value. `--check-files` reports such values with the command that resets them.
  - Only changed values are written; comments, layout and Windows line endings stay, and the first change keeps the original as `settings.xml.refragmented-orig.bak`. Refused while the game runs.
  - Choices the menu changes together stay together (Window mode and `fullscreen`, the CRT preset, the chat window style). **Match my monitor** sets the resolution to your screen, ultrawide included.
- **Light/dark button** in the window's header: switches between the light and dark looks at once, keeps unsaved edits, and is remembered. **Follow desktop** is still under Game & runner > This window.

### Fixed
- **Overlapping PIDs between namespaces.** Recheck of 4.18's window matching found two remaining ways a window could be mistaken for the game:
  - A window naming one of the game's PIDs counted with any window class except another `.exe`. A program in another PID namespace (a Flatpak app, a container) can have the same number as the game here, so a window that names a PID now always needs the game's exact window class (`epitaph.exe` or `re-fragment.exe`), unless the X server itself vouches for it.
  - The X server's answer (X-Resource) was trusted even when the helper runs in another PID namespace than the server, where the same numbers name other processes. The server is now asked about the helper's own connection first; unless it names the helper's own PID, its answers are ignored.
- **Wayland key blocking fails closed.**
  - The worker kept the keyboard grabbed (and mouse look on) for up to 10 seconds if the helper stopped sending focus updates, for example when it hung. It now lets go after one second without a confirmation that the game has focus, and grabs again once confirmations resume.
  - Inside a gamescope window on a desktop, the X keyboard focus was trusted as in Gaming Mode, although it can't show whether that window is in front. The worker's mouse look and key blocking now stay off there, with a warning. Gaming Mode is unchanged.

### Changed
- The settings window is version 4.19, with seven tabs: Home, Controls, Keys (was Key remapping), Game settings, Game & runner, Checks and Tools (was Shortcuts & tools). The header is simpler: the title, then Revert, Save (was Save settings) and the light/dark button. Launch game moved to the Home tab.

### Tests
- New `tests/test_game_settings.py`: reading and editing `settings.xml` (every option's default passes its own check, ranges, labels, combined choices, nested groups, line endings, backups, broken files never rewritten), the command line, the file checker's report, and the client version and server check against a local port (never printing the address).
- `tests/test_x11.py`: a window naming the game's PID without its window class doesn't count; X-Resource answers from another PID namespace are ignored.
- `tests/test_worker.py`: focus is repeated like the helper does; the keyboard grab ends when confirmations stop for over a second and comes back after.
- `tests/test_companion.py`: nested gamescope is never trusted; Gaming Mode is.
- `tests/test_gui.py`: the Home tab (Launch game there, the setup summary, client and server shown without the address, kept across a theme switch), the Game settings tab (pages, values, toggles, a refused value blocking Apply, applying, page defaults), and the light/dark button.

## [Patch 4.18] - stricter game window identity and focus checks

Follow-up to the review of 4.16 and 4.17's PID namespace and focus code. Saved settings carry over. **The worker is now 4.18**: on Wayland, accept the offered reinstall once, or run `python3 refragmented-linux.py --reinstall-worker`.

### Changed
- **Host PIDs and PIDs inside a container are kept apart.** 4.16 put the game's host PIDs and its PIDs inside a PID namespace into one set, so a window naming a namespace-local PID (such as PID 1) counted without further checks, even if it came from another container or an unrelated program with the same local PID. Now:
  - a window naming one of the game's host PIDs counts, unless its WM_CLASS names another Windows program (another `.exe`);
  - a window naming one of the game's PIDs inside its container also needs a WM_CLASS that is exactly `epitaph.exe` or `re-fragment.exe`. `--title` alone is never enough for it, and a PID that is both a host and a container PID is treated the same way;
  - any other PID, including an unknown PID from another namespace (which 4.16 judged by title and WM_CLASS), doesn't count.
- **The X server confirms who created the window.** Where the X server supports X-Resource (Xorg, XWayland and Xvfb do), the helper asks it which process created the window. That process must be one of the game's processes in your prefix, and `_NET_WM_PID`, if set, must agree with it. A window another program created never counts, even with the game's PID, WM_CLASS and title. Without X-Resource, the rules above apply on their own.
- **Strict focus on a Wayland desktop.** When the helper grabs the keyboard or mouse there (the Wayland worker, and the X11 backend outside gamescope), the desktop's active window (`_NET_ACTIVE_WINDOW`) must be the game, verified as above. If the desktop doesn't publish it, the helper no longer falls back to XWayland's keyboard focus, which can stay on the game while another program is in front. Instead it prints a one-time warning explaining why, and mouse look, key blocking and its key presses stay off. X11 sessions and gamescope (Gaming Mode) keep using the X keyboard focus. The key probe's watch mode follows the same rules.
- **Grabs end the moment the game loses focus.** Before, the mouse stayed grabbed for up to 0.3 s after focus left the game, in case focus came straight back. Now the worker (4.18), and the X11 backend on a Wayland desktop, release the mouse at once. Mouse look still survives a brief flicker: if the game is back within 0.3 s, the mouse is grabbed again and mouse look carries on. Keyboard grabs and held keys were already released at once.
- `--check-files` (and the Checks tab): on a Wayland desktop, a missing `_NET_ACTIVE_WINDOW` is now a warning that says what stays off and why, and a new line shows whether the X server offers X-Resource.
- The settings window is version 4.18.

### Tests
- The window PIDs are kept as separate host and container sets, and one local PID can stand for several host PIDs. A WM_CLASS must name the game exactly.
- Strict focus: no `_NET_ACTIVE_WINDOW` gives no focus and a reason; there's no active window, or an unverifiable one; X11 sessions and gamescope still trust the X focus.
- On a real X server:
  - an unknown PID with the game's WM_CLASS doesn't count, and neither does the game's PID with another program's WM_CLASS;
  - a PID that is both a host and a container PID needs the game's WM_CLASS;
  - for a container PID, a non-game WM_CLASS with a matching `--title`, a near-miss WM_CLASS, and another PID inside the container don't count.
- X-Resource: the server names the window's creator. A window created by a stand-in game process counts, but not when its `_NET_WM_PID` disagrees. A window claiming the game's PID, WM_CLASS or title that another program created doesn't count.
- X11 backend on a Wayland desktop: without `_NET_ACTIVE_WINDOW` it warns once and mouse look stays off; when another window becomes active, the pointer is free at once, and a quick return keeps mouse look on.
- Worker: the mouse grab ends the moment focus is lost and returns after a flicker, but not once mouse look has ended.
- The X11 tests now use a stand-in game process to create the windows the helper must accept.

## [Patch 4.17] - checks with fixes, cleanup report, proofreading

Xero confirmed F8 mouse look on COSMIC with 4.16. This patch revamps the tools and proofreads everything. Saved settings carry over, and the worker stays at 4.15, so there's nothing to reinstall.

### Added
- **A fix for every problem.** `--check-files` now gives each problem a `Fix:` line with the exact command, using your distribution's package names (apt, dnf, pacman or zypper), and ends with a numbered list of the fixes in order. Optional items get a tip instead.
- **More checks**, in five groups (Settings, Game, Shortcuts and logs, X11 / XWayland, Wayland worker):
  - a settings file other users can read, and a settings folder that isn't writable;
  - saved key bindings that are no longer allowed (each with its `--reset-bindings ACTION`), and logs turned off;
  - a prefix that belongs to another user or isn't writable, and less than 2 GB of free space;
  - the game's renderer when it can pick DirectX 12, and `ntlm_auth` for Wine;
  - a game shortcut whose wrapper is missing, and shortcuts that start a script that no longer exists;
  - a worker script from another release, and Python's Tk missing for the settings window;
  - the last run's error or traceback, and startup errors from a shortcut launch;
  - a keyboard layout without one of the game's keys, and whether your desktop publishes the active window;
  - leftovers from older instructions: your user in the `input` group, an old sudoers rule, old udev rules.
- **Settings window, Checks tab:** selecting a row shows its fix. **Copy fix** copies the command. **Run fix** runs fixes that need no root, such as `chmod 600`, `--reset-bindings`, `--install-xlib` or recreating a shortcut, then checks again; fixes that need root open in a terminal.
- **`--cleanup` reports what is left behind** (for example a folder that still holds your own files, a Steam shortcut while Steam was running, or the worker if its uninstall failed), each with the command that removes it.

### Changed
- Proofread the help, README, changelog and window text. The help now lists every bindable action and the L1-R3 game keys, says when `--save-defaults` saves and that `--check-only` never changes `config.json`, and describes `--title` and `--cleanup` as they work now. The README's checker, Checks tab, cleanup, features and blocking sections are updated.
- The settings window is version 4.17.

## [Patch 4.16] - regression review of 4.8 to 4.15

A full regression pass over 4.8 to 4.15: the command line, the settings window, X11, Wayland, the Steam Deck paths, logs, shortcuts, bindings, held camera keys and the key probe. All test suites pass and an offline launch with the real launcher works. Saved settings carry over, and the worker stays at 4.15, so there's nothing to reinstall.

### Fixed
- **Games in a container's PID namespace** (possible with Proton under Steam's runtime). 4.15's stricter focus check compared the window's `_NET_WM_PID` only with the game's host PIDs. Wine inside a PID namespace writes its PID from inside the namespace, which can be a different process on the host, such as PID 1, so the game window could have been refused and mouse look not turn on. The game processes' PIDs inside their namespace (`NSpid`) now count too. Windows of other programs are still refused.
- `--cleanup` now also removes the key probe results (`key-probe.json`) and the log of a game started by the probe (`probe-launch.log`). Before, the config and data folders were left behind.
- A run with nothing to remember no longer creates an empty `~/.config/refragmented-linux` folder (a side effect of 4.15's config lock).

### Tests
- A real stand-in game process in a PID namespace whose window names PID 1 counts, and doesn't count without that process. The game window PIDs include namespace PIDs. `--cleanup` removes the probe files and folders. Remembering nothing creates no folder.

## [Patch 4.15] - review fixes: safer saving, devices, focus, blocking and worker startup

Fixes for the upstream review of the pull request. The main aim: the companion must never leave a key stuck or act outside the game. Saved settings carry over. **Wayland users:** the worker is now 4.15; run `python3 refragmented-linux.py --reinstall-worker` once (the companion offers it).

### Fixed
- **Saving only after the checks pass.** `--save-defaults` and the first-run "Save this configuration" question used to save before the installation and runner checks ran. They now come after the checks, so a failed setup is never saved. `--check-only` never changes `config.json`: it no longer asks the question, and `--save-defaults` is ignored with a note (use `--save-only` to save without launching).
- **Several keyboards and mice on Wayland (worker 4.15).** Held keys, mouse buttons, Shift/Ctrl and keys passed on during `--block-real-keys` are now tracked per device. Releasing a key on one keyboard no longer releases it while another keyboard still holds it, and a passed-on key stays down while any keyboard holds it.
- **Unplugging a device on Wayland** releases every key and button it was holding, at once. This works whether the unplug shows up as a read error or only as the device leaving the device list. Mouse look ends only when the last keyboard, or the mouse in use, is gone.
- **Stricter game-window focus.** A window counts as the game only while the game client of the selected prefix runs. A window whose process is known (`_NET_WM_PID`) must belong to that client, so another program's window, or a second game copy in another prefix, never counts, even with a matching title or WM_CLASS (fails closed). Only windows without a process, or from another PID namespace, fall back to WM_CLASS or `--title`. On a Wayland desktop the desktop's active window (`_NET_ACTIVE_WINDOW`) now decides. X keyboard focus left on the game while a native Wayland program is in front no longer counts, so the worker never grabs your keyboard for another program. In an X11 session and in gamescope, X focus still decides.
- **X11 key blocking:** a key grab that fails because another program already holds that key is now detected. The helper prints `blocking is partial` with the keys that still reach the game, and notes when they are all blocked again. While you hold a blocked key, the keyboard grab X starts is ended before each of the helper's own presses, so they still reach the game. The README describes the limits of blocking on X11.
- **Worker startup can no longer hang.** The worker now prints a first line as soon as sudo has started it. From then on it has 15 s to get ready; with the passwordless rule, sudo has 20 s to start it. The password prompt itself is never timed. A worker that exits, hangs or ignores its stop signal is stopped (input closed, then terminate, then kill) and the companion reports it.
- **No lost settings at exit.** Every change to `config.json` now happens under a lock: a thread lock inside the companion and a file lock between programs, such as the settings window. The worker's output thread is joined before the companion saves its settings at exit, so a scroll speed changed in game just before quitting is kept.

### Tests
- New regression tests for each point: check-only and failed checks never save (also with a terminal), two keyboards holding the same key, unplugging a keyboard or mouse while it holds a key or button, Shift held on an unplugged keyboard, passed-on keys across keyboards, unrelated windows and a second game instance with the game's title and class, a PID from another namespace, X focus versus the active window (native Wayland program in front, another X program active), a key grabbed by another program, real and helper key presses at the same time, worker startup timeouts (hung, silent, exiting, ignoring SIGTERM, older worker), a scroll speed reported just before exit, and concurrent config writers in threads and another process.

## [Patch 4.14] - L1, R1, L2, R2, L3 and R3, and a key probe

Xero found the game's keys for the shoulder and stick buttons with the new key probe, on client v0.1.753a. Saved settings carry over. **Wayland users:** the worker is now 4.14; run `python3 refragmented-linux.py --reinstall-worker` once (the companion offers it). Until then your custom bindings fall back to the defaults.

### Added
- **L1, R1, L2, R2, L3 and R3 actions** (`l1`, `r1`, `l2`, `r2`, `l3`, `r3`), which send the game's `Q`, `E`, `1`, `2`, `C` and `V`: L1/R1, L2/R2 (the shortcut sets), L3 (centre camera) and R3 (map size). They start unbound, because the game's own keys already work; bind them to a mouse button or another key with `--bind l1=mouse_back`, or in the window's **Key remapping** tab, which has a new "Shoulder and stick buttons" section. They work with both input backends, and `--block-real-keys` never blocks them. No keyboard key was found for Start or Select.
- **`--probe-keys [ask|watch|results|reset]`** finds the game's keys one key at a time. If the game isn't running, it offers to start it, then waits for Enter so you can log in first. `ask` asks what each controller button and each keyboard key did; `watch` taps the keys into the focused game window (X11/XWayland); `results` matches keys to controller buttons. Answers are kept in `~/.config/refragmented-linux/key-probe.json`.

### Changed
- More of the game's own keys are now reserved and can't be bound: `q e 1 2 c v`, the arrow keys (movement), `backspace` (cancel), `alt_l` (moves the camera) and `f1` (developer console). A saved binding that used one of these is dropped with a warning; bind that action to another key, for example `r`, `g`, `h` or a function key.
- Wayland worker 4.14: knows the new actions and reserved keys.
- The settings window is version 4.14.

## [Patch 4.13] - logs, light and dark themes, shortcuts one at a time, system checklists

Xero confirmed the 4.12 settings window's Launch game button on the real game. Saved settings carry over; the worker stays at 4.11. **Shortcut users:** create your game shortcut again once (`--create-shortcut game-steam`, or Update in the window) so the launcher wrapper uses the new logging.

### Added
- **Run logs, on by default.** Every run of the companion is now logged in `~/.local/share/refragmented-linux/last-run.log`, also when started from a terminal (where the output still appears as usual), including Wine's and Proton's output and the Wayland worker's errors. The newest three are kept: the last log becomes `.1`, that one `.2`, and the oldest is deleted. `--no-logs` turns logging off and is remembered (`--logs` turns it back on); the window has a **Keep logs** switch. One-shot commands (`--check-files`, `--bind`, ...) don't start a new log. Wine writes through a separate `tee` process, so the game never loses its output if the helper stops first.
- **Shortcuts one at a time.** `--create-shortcut [TARGET]` creates one shortcut that opens either the game (through the companion, in a terminal when it needs one) or the settings window, in one place: `game-menu`, `game-desktop`, `game-steam`, `settings-menu`, `settings-desktop`. Without a target it lists them and asks what the shortcut should open, then where. `--remove-shortcut [TARGET]` removes one (the wrapper goes with the last game shortcut) and `--list-shortcuts` shows which exist. `--create-shortcuts` and `--remove-shortcuts` still do everything at once.
- **X11 and Wayland checklists** in `--check-files`, which now prints three groups: Files, X11 / XWayland (DISPLAY, python-xlib, the X server and its XTEST, XInput 2.1 and XFIXES extensions, and on a Deck the trackpad node for the stick feel), and Wayland worker (session, python3-evdev for the system Python, `/dev/uinput`, the `input` group, installer tools, the installed worker and its version, service account, udev rule, uinput at boot, passwordless start). Parts that only the other input backend needs are marked `MISS` and don't count as problems; a missing DISPLAY (for example over SSH) is a warning.
- Settings window:
  - **Light and dark themes** that follow the desktop: the XDG desktop portal first, then COSMIC's, KDE Plasma's, GNOME's or GTK's, and Xfce's own setting. Light, Dark or Follow desktop under Game & runner > This window (saved), or `--theme`.
  - A **Checks** tab with the file and system checks as a grouped list, and a **Shortcuts & tools** tab listing every shortcut with its state and Create/Update and Remove buttons.
  - **Tighter layout:** a one-line header, no footer, a larger default size, and the Output as a resizable pane at the bottom that opens by itself when a command runs.
  - Launch game without a terminal app now follows the run's own log.

### Fixed
- `--check-files` reported XInput 2.1 as missing with some python-xlib versions.

## [Patch 4.12] - optional settings window

A new, optional settings window, plus the command-line options it needs, so everything works from both. No changes to mouse look or the worker: the worker stays at 4.11, and saved settings carry over. **Shortcut users:** re-run `python3 refragmented-linux.py --create-shortcuts` once to add the **ReFragmented Settings** menu entry.

### Added
- **`refragmented-gui.py`, an optional settings window** (Tk, which SteamOS and most desktops include; no other dependencies, no root). It runs separately and you never need it to play. It loads `refragmented-linux.py` from the same folder and uses its own functions to read, check, and write `config.json`, so the window and the command line always agree. Tabs:
  - **Controls:** sliders with their minimum and maximum, plus typed values (validated against the same limits as the command line), on/off switches, and choice buttons with an explanation for each setting. Shows the equivalent command.
  - **Key remapping:** press a key or click a mouse button to add it, or pick it from a list (for a Steam Deck without a keyboard). Reserved keys are refused with the reason, an input used by another action can be moved after asking, and actions reset one at a time or all together.
  - **Game & runner:** runner (automatic, best Wine or Proton, any detected build, or a chosen file), prefix with **Find prefixes**, game and Steam folders, backend, and window title.
  - **Files & tools:** the file checker as a table, and every tool (check installation, shortcuts, python-xlib, worker reinstall, logs, forget settings, full cleanup), each running the matching command-line option with its output shown.
  - Save and Revert, unsaved-change and invalid-value markers, a question before closing or launching with unsaved changes, and **Launch game** in a terminal window when one is installed (or in the background, logged to `gui-launch.log`). Dark theme, sized for the Steam Deck's 1280x800 screen in Desktop Mode, and it scrolls on smaller screens.
  - Without Tk it prints (and shows with kdialog or zenity, when present) how to install it.
- `--check-files`: one read-only report on every file the toolkit uses or creates: `config.json` (unreadable, invalid values, or readable by other users), the runner, the prefix, the launcher and game program under the new or old names, other installation problems, the game's `settings.xml` and camera speed, the launcher wrapper (missing, not executable, or pointing at a companion that moved), menu entries, the Steam shortcut, python-xlib, `wayland-worker.sh`, the installed worker's version, the settings window, and the logs. Exit status 1 when something needs fixing.
- `--save-only`: remember the control, runner, and prefix options given with it, then exit without checking or launching. The window's Save button does the same.
- `--cleanup --yes`: confirm the cleanup in advance, for scripts and the window (which asks in its own dialog first). Without `--yes`, `--cleanup` still asks in a terminal.
- `--game-camera-speed off`: stop setting the game's camera speed (removes the saved value).
- `--create-shortcuts` adds a **ReFragmented Settings** application menu entry when `refragmented-gui.py` is next to the companion; `--remove-shortcuts` and `--cleanup` remove it, and the window's launch log.
- `tests/test_gui.py`: the window's settings logic, and the real window driven under Xvfb.

### Fixed
- `--bind square=none` (unbinding a face button) was saved but ignored with a warning on the next start, so the button kept its default. It now stays unbound.
- Saving a setting as "not set" now removes it from `config.json` instead of writing `null`. Older `null` entries still load, and the file checker doesn't flag them.

### Docs
- README: a Settings window section with a table of command-line equivalents, `--check-files` as the first troubleshooting step, a "settings window doesn't open" entry, Tk in Requirements, the new options (and the missing `--game-camera-speed` row) in the options table, and the window mentioned for the Steam Deck setup and removal. `--help` lists the new options and examples.
- tests/README: `test_gui.py`, and the new command-line tests.

## [Patch 4.11] - smooth camera, trackpad stick and faster turning

Confirmed on a Steam Deck and a desktop PC. **Wayland users:** run `python3 refragmented-linux.py --reinstall-worker` once (worker 4.11). The companion offers it when it finds the old worker; until then it warns and keeps the old behaviour. **Shortcut users:** quit Steam and re-run `python3 refragmented-linux.py --create-shortcuts` once, so the launcher wrapper picks up the new log handling. Saved settings carry over.

### Changed
- **Camera keys are held instead of tapped**, so mouse look and scroll zoom turn smoothly. The helper used to tap `I`/`J`/`K`/`L` (30 ms down, 30 ms up), because an older game build turned the camera once per key press; the current game turns smoothly while a key is held, and the taps looked choppy. The key now stays down while movement is pending and through gaps of up to 40 ms between mouse events, so steady movement is one continuous hold, and a tiny movement still presses for at least 50 ms. On the real game window under X11, 1.5 s of steady movement is one press per axis instead of 22 taps. X11 helper and Wayland worker.
- **Brief focus flicker no longer ends mouse look**: keys are released at once, but mouse look ends only after 0.3 s without focus. On a Steam Deck a short focus flicker turned it off. X11 helper and Wayland worker.
- Docs and help: `I`/`K` zoom the camera in this game rather than tilt it. The README, `--help` and the controls table say so and recommend F9 (or `--scroll-zoom`) to put zoom on the wheel, so the mouse only turns left and right.
- The Steam Deck hint printed at start mentions `--camera-feel stick` and `--game-camera-speed`.

### Added
- `--camera-keys {hold,tap}`: `hold` is the default; `tap` brings back the old taps for older game builds. The X11 helper says at start when taps are in use.
- `--game-camera-speed FLOAT` (0.25 to 3.0): sets the game's own **Camera rotation sensitivity** (its Controls menu; `camera_rotation_sensitivity` in `Settings/Public/settings.xml`) before launch. It also speeds up turning with the helper's held keys, which was confirmed on a Deck. Only that value is changed, the original file is kept as `settings.xml.refragmented-orig.bak` the first time, and nothing is written while the game is running (it saves its own settings when it exits). `--check-only` and launches show the current value.
- `--camera-feel stick` (Steam Deck, X11 backend): the right trackpad turns the camera like an analog stick. Touching left or right of its centre holds `J` or `L` for as long as the finger stays there; lifting or sliding back to the centre releases it at once (10% deadzone). A trackpad set to Mouse sends nothing while the finger rests, so the helper reads the finger position from the Deck controller's hidraw node instead: plain reads, readable by the signed-in user, no root, no Steam Input change, and Steam keeps working. Zoom stays on the wheel (F9). Without a Deck controller the mouse keeps turning the camera, with a note. The first turn each way is logged (`Stick: right (trackpad x = +0.52, holding L)`). The report layout comes from the kernel's hid-steam driver and was checked live on a Deck.
- All three new options are remembered like the other controls and passed on by `--create-shortcuts`.
- The launcher wrapper keeps the previous run's output as `last-run.log.1`, so a crash's log survives the next launch. `--remove-shortcuts` and `--cleanup` remove it too.
- A one-time log line when the pointer reaches the game window's edge during mouse look (re-centring isn't working).

### Fixed
- **Mouse look when the game holds the pointer.** Since game v0.1.758a, the game keeps an X pointer grab on a Steam Deck (Wine turns the game's own mouse capture into one), so every F8 ended in `Pointer grab failed`. If the pointer is still grabbed by someone else half a second after F8 while the game has focus, mouse look now starts without a grab: the cursor is hidden and re-centred as usual and the camera follows the mouse. The grab-failed hint now names the game as a possible holder.
- **Clicks and the wheel in that mode.** The helper now reads mouse buttons and the wheel through XInput2 raw events, which arrive whatever holds the grab, so scroll zoom and the mouse-button bindings keep working (the game also receives the clicks itself). With the normal grab, a click still counts once. Needs XInput 2.1, which current X servers and XWayland have. Confirmed on a Deck.
- `tests/test_companion.py` crashed on a real SteamOS system when not run as root (the Wayland worker check read the settings before refusing). The refusal now comes first, and the test checks it as a normal user.

### Docs
- README (Steam Deck): turn off the Steam Overlay for the ReFragmented shortcut (setup step and troubleshooting): a Deck froze while the game started with the overlay on, and not with it off. What else to try if it still freezes, and how to tell that apart from a freeze when mouse look starts, using `last-run.log`.
- README (Steam Deck): `--camera-feel stick`, the game's Camera rotation sensitivity, and the right trackpad as Joystick for the game's own analog camera.
- README: in mouse look without a grab, a click can count twice (the game's own response plus the helper's Circle or Cross); bind Circle and Cross to keys or back buttons if that gets in the way.
- README: a table of which features work on X11, Wayland and the Steam Deck.

## [Patch 4.10] - Steam Deck Gaming Mode confirmed

No worker reinstall is needed: the worker is unchanged from Patch 4.4. Confirmed working on a Steam Deck in Desktop Mode and Gaming Mode (mouse look, L4/R4 toggles, scroll zoom, Exit game). Rechecked on a desktop: X11 with the real game under both file names, key remapping, `--block-real-keys`, Wine and Proton runner handling, and the Wayland worker's tests.

### Fixed
- Mouse look on XWayland (Steam Deck Desktop and Gaming Mode): the pointer drifted to the screen edge instead of staying centred, because XWayland ignores pointer warps unless the cursor is hidden while the pointer is confined. The helper now hides the cursor with XFixes while mouse look is on, so XWayland locks the pointer and keeps it centred, and shows it again when mouse look ends (the X server also does so if the helper dies). On X11 desktops the cursor is now hidden during mouse look too.
- A runner saved as the real file behind the system `wine` (such as `/usr/bin/wine-stable` reached through Debian/Ubuntu alternatives) was shown as `usr`. It is now shown as **System Wine**. It always ran the right Wine.

### Added
- The helper logs `Scroll wheel input received.` the first time a wheel event arrives, so `last-run.log` shows whether the Deck sends any.
- Turning scroll zoom on while mouse look is off prints a note that the wheel is only read during mouse look.
- Steam Deck advice (in the helper's hint and the README): set the left trackpad to Scroll Wheel for scroll zoom.
- The helper logs `Ignored f9 (scroll zoom): ...` (or the mouse look key) when the key arrives while no game window has focus, and says whether the game is running, so `last-run.log` shows why a toggle did nothing.
- README: the exact Steam Input bindings confirmed on a Deck (trackpad click, left trackpad as Scroll Wheel, L4/R4 = F8/F9), and a note to turn mouse look off before using menus or quitting.
- The helper logs `Sending the first virtual key press (...)` once per run, so a log shows whether a problem started at the first virtual input.

### Changed
- **Gamescope mitigation.** One Deck run froze the whole system at the helper's first virtual input in Gaming Mode (gamescope logged `gamescope_ei: Unhandled libei event!`); the next run was fine, so it looks like an intermittent gamescope bug. Under gamescope the helper now waits 0.5 s after the game window first has focus before sending any virtual input, and warps the pointer back to the centre at most 20 times a second unless it is more than 48 px away. Pointer motion between warps is tracked, so camera movement is unchanged (checked against the real game under X11: the same tap rate with and without the gamescope path). This is a mitigation, not a confirmed fix, but the freeze has not come back in later Deck tests.
- The renderer hint from Patch 4.9 now warns about **Automatic** only with Proton, where it failed on the Deck. Under Wine on desktops Automatic worked, so the hint was noise there. **DirectX 12** is still flagged for every runner.
- Tests: checks for the 4.9 additions (renamed game files, runner ranking, the most recent Steam account, the renderer hint for each runner, a quoted `ID="steamos"`) and the System Wine label.

## [Patch 4.9] - Steam Deck test fixes and the game's new file names

Built during the first Steam Deck test; its changes ship in Patch 4.10.

No worker reinstall is needed: the worker is unchanged from Patch 4.4. Tested on a real Steam Deck (SteamOS, GE-Proton9-5) in Desktop Mode and Gaming Mode.

### Fixed
- **The game's new file names.** Client v0.1.753a renamed `Re-Fragment Launcher.exe` to `Epitaph Launcher.exe` and `Data/Re-Fragment.exe` to `Data/Epitaph.exe`, and the launcher renames them itself when it updates. The installation check, prefix discovery, the launch, the setup help and game window detection now accept both names. Before, an updated install failed `--check-only` and mouse look could not find the game window.
- Runner auto-selection ranked runners in reverse folder order, so a Steam Deck picked **Proton Hotfix** first. Runners are now ranked: System Wine, then GE-Proton and stable Valve Proton (newest first, GE-Proton on a tie), then Proton Experimental, then the rest (Hotfix, betas, tkg, ULWGL, ...).
- The "Wayland detected with X11 backend" warning no longer appears on SteamOS or under gamescope, where X11 is the intended backend.
- `--create-shortcuts` added the Steam shortcut to every account in `userdata`, creating a `shortcuts.vdf` for accounts that never had one. It now uses the account that signed in most recently (from `loginusers.vdf`), and falls back to all accounts only if that is unknown.
- The wrapper's SteamOS check now also matches `ID="steamos"` in `/etc/os-release`.
- `tests/test_x11.py` now finds the python-xlib copy from `--install-xlib`, so it runs on SteamOS.

### Added
- On SteamOS the helper prints how to reach F8/F9 on the Deck (map L4/R4 in the controller layout, or `--bind`), since the Deck has no F-keys.
- The X11 helper logs a line when Steam's **Exit game** or Ctrl+C stops it, so `last-run.log` shows that keys and the pointer were released.
- `--check-only` and the launch print a hint when the game's renderer is Automatic or DirectX 12, which fails under Proton with "Could not start the graphics device ... Parent device is lost". The README has a troubleshooting entry for it.
- README: installing .NET 4.8 into a Proton prefix, including with the Protontricks Flatpak on a Steam Deck.

## [Patch 4.8] - Steam Deck support

No worker reinstall is needed: the worker is unchanged from Patch 4.4. **Untested on real Steam Deck hardware**: tested on desktop Linux imitating SteamOS and Gaming Mode.

### Added
- **Steam Deck (SteamOS) support** for Desktop Mode and Gaming Mode, with no root and no changes to the read-only system. See the new Steam Deck section in the README for setup, the Gaming Mode shortcut, and a suggested Steam Input layout.
- `--install-xlib` installs python-xlib for your user only, into `~/.local/share/refragmented-linux/python-libs`, using a temporary venv and pip. The companion finds it automatically, and `--cleanup` removes it. It also helps on any distribution without root or without a python-xlib package.
- The launcher wrapper's output is saved to `~/.local/share/refragmented-linux/last-run.log` when it runs without a terminal (Gaming Mode, or the application menu). `--remove-shortcuts` and `--cleanup` remove it.

### Changed
- `--backend auto` now picks the X11 backend on SteamOS (in both modes) and in any gamescope session, because the game runs in XWayland there.
- In Gaming Mode the wrapper never tries to open a terminal, even on a first run: it runs without prompts and logs instead.
- Asking for the Wayland worker on SteamOS now stops with an explanation and points to the X11 backend.
- The missing-Xlib error lists the Fedora and Arch packages as well as apt, and mentions `--install-xlib`. On SteamOS it suggests `--install-xlib` only.

## [Patch 4.7] - Wine ntlm_auth check

No worker reinstall is needed: the worker is unchanged from Patch 4.4.

### Added
- When the runner is Wine and `ntlm_auth` is not installed, the companion now prints a hint before launch with the install command for each distribution (`sudo apt install winbind` on Debian, Ubuntu, Linux Mint and Pop!_OS, plus Fedora, Arch and openSUSE). Without it, Wine prints `err:winediag:ntlm_check_version ntlm_auth was not found` and `no NTLM support`. The game normally works anyway, as confirmed on Linux Mint 22.3 Xfce, but installing it removes the error. The hint also appears with `--check-only`, and it isn't shown for Proton.
- README troubleshooting table: entries for the `ntlm_auth` message and for the harmless .NET `AsyncCausalityTracer` / `RoGetActivationFactory` lines. The `CoGetContextToken` entry now says it's harmless when the launcher works.

## [Patch 4.6] - settings are remembered

No worker reinstall is needed: the worker is unchanged from Patch 4.4.

### Added
- **Command-line settings are remembered.** When the helper exits (the game closes, or Ctrl+C), every control, runner and prefix option you typed (`--sensitivity`, `--invert-y`, `--scroll-zoom`, `--scroll-step`, `--block-real-keys`, `--title`, `--backend`, `--runner`, `--proton-path`, `--steam-path`, `--wine-prefix`, `--install-dir`) is written to `config.json`, replacing the previous value, and the terminal lists what was saved. Later runs use them until you give a new value.
  - Only options you actually typed are saved, never detected values or built-in defaults.
  - Launch options (`--no-launch`, `--check-only`, `--no-auto-exit`, `--non-interactive`) are never saved, and `--check-only` runs save nothing.
  - Nothing is saved if the run ends with an error, so a setting that didn't work isn't kept.
  - The file is written atomically with mode 0600, and all other saved values and key bindings are kept.
  - `--cleanup` still removes `config.json` along with everything else; `--clear-defaults` still forgets the saved settings.

### Changed
- Closing the terminal or stopping the helper with `kill` now works like Ctrl+C: input is released cleanly and your settings are remembered.
- A scroll speed changed in game with Shift/Ctrl+F9 is now saved even if you haven't saved defaults yet, and it wins over a `--scroll-step` typed for the same run.
- `--help` explains what is remembered, and each option group says whether its options are saved.

## [Patch 4.5] - clearer messages, help, and test docs

No worker reinstall is needed: the worker is unchanged from Patch 4.4.

### Added
- **Troubleshooting table** in the README listing the messages people see most (from the helper, Wine, and Proton), what each one means, and what to do about it.
- **Hints in the tool:**
  - When starting Proton, a note that `Error while copying ... amdxcffx64.dll` (an optional AMD FSR 4 file) and `ntsync: up and running` are harmless.
  - On Wayland, `Waiting for the game (Re-Fragment.exe) to start ...` instead of `Game window focused: False (PIDs: [])` while only the launcher is open.
  - One-time `Hint:` lines for the worker's `missing keyboard or mouse`, `mouse grab failed` and `game window not focused` messages, and for X11 pointer grab failures.
  - A more specific message when the Wayland worker fails to start (sudo refused, or python3-evdev missing).
- **Detailed `--help`:** an overview, the in-game keys, a description for each option group, examples, the files used, and the exit codes.
- **`tests/README.md`** explains what each test script checks, what it needs, and how to run it. Every test script now has `--help`, finds the toolkit next to the `tests/` folder by default, and sets up its own throwaway home folder, so `python3 tests/test_companion.py` is all it takes.

### Fixed
- The harmless `Xlib.xauth: warning, no xauthority details available` notice is no longer printed. It's only hidden when the connection works; a real authorization problem still reports an error.
- X11: pressing Ctrl+C could interrupt the helper in the middle of an X request, so it hung instead of exiting. Ctrl+C now finishes the current step, then releases keys, key grabs and the mouse, and exits. Found by the new `--block-real-keys` X11 test.

## [Patch 4.4] - real-key blocking

**Wayland users:** this release uses worker version 4.4. Run `python3 refragmented-linux.py --reinstall-worker` once; the companion offers it at launch.

### Added
- **`--block-real-keys {off,mouselook,always}`** stops your physical `I J K L X Z F M` presses from reaching the game, while the helper's own presses of those keys still work. `mouselook` blocks them only while mouse look is on, so chat typing still works with mouse look off; `always` blocks them whenever the game window has focus. It's off by default, saved with `--save-defaults`, and kept in shortcuts made with `--create-shortcuts`. Other keys, mouse buttons, and controllers are never blocked.
  - **X11:** passive key grabs on the game window only, so other programs never lose those keys. The helper lifts a key's grab for the moment it presses that key itself. Tested under Xvfb with a window that records the keys it receives (real presses blocked, other keys passed through, the helper's own presses delivered, everything back to normal after exit) and against the real game window, where camera taps still ran at about 15 per second.
  - **Wayland:** while blocking is active, the worker grabs the keyboard and passes every other key on through a separate virtual keyboard. It grabs only once no key is held and releases any passed-on keys when it lets go, so no key gets stuck. Tested with the worker's fake-device tests.
- The startup message says when real keys are being blocked.

### Changed
- The worker's security notice now describes what changes when `--block-real-keys` is used.

## [Patch 4.3] - review and cleanup

No worker reinstall is needed: the worker program is unchanged from Patch 4.2 (version 4.2).

### Changed
- `--clear-defaults` now keeps your key bindings and only forgets the saved runner, prefix and control settings. `--reset-bindings` resets bindings, and `--cleanup` still removes everything.
- `--show-defaults` no longer prints the raw bindings data; it points to `--show-bindings` instead.
- `--non-interactive` now appears with the other launch options in `--help`.
- The README was proofread and reorganized: there's a table of contents, the Wayland worker has one section instead of being spread over three, repeated explanations (.NET, terminal rules, reinstall notes, examples) appear once, and outdated wording was corrected. It is about a quarter shorter.

### Fixed
- Pressing Ctrl+C at a prompt (choosing a runner, the save question, the sudo password, `--cleanup`) now exits quietly with "Cancelled." instead of a Python traceback.
- X11: mouse-button events still queued when mouse look turned off are now discarded, so they can't count as a held button the next time mouse look turns on.
- The installation check no longer stops with an error if a folder inside the game directory can't be inspected.
- `wayland-worker.sh` writes the worker to a temporary file and then moves it into place, so a failed or interrupted install never leaves a half-written worker.
- `wayland-worker.sh` help and security notice: the `--reinstall` description is clearer, and the notice now mentions remappable mouse look and that controllers are never opened.

### Tests
- New tests check that `--clear-defaults` keeps key bindings and that `--show-defaults` points to `--show-bindings`. The bindings were tested again against the real game window under X11, along with the defaults.

## [Patch 4.2] - remappable controls

### Added
- **Key remapping.** The helper's controls (mouse look, scroll zoom, and the Circle / Cross / Square / Triangle buttons) can be moved to other keys or mouse buttons, including the back and forward side buttons:
  - `--bind ACTION=INPUT[,INPUT...]` changes one action (repeat it for several; `none` unbinds a face button).
  - `--show-bindings` prints the bindings, the reserved keys, and every available input.
  - `--reset-bindings [ACTION ...]` puts some or all actions back to the defaults.
- Bindings are saved in `config.json` under `"bindings"`, and only the changed actions are stored. They work on X11 and in the Wayland worker. The defaults are exactly as before.
- Validation: every keyboard key the game uses is blocked automatically: `W A S D I J K L X Z F M`, the client hotkeys F2 (notifications), F12 (hide HUD), Enter (chat), Escape and Print Screen, plus Shift/Ctrl. Controllers are never touched, so gamepad and helper work together. Also, an input can belong to only one action, and mouse look and scroll zoom must stay on keyboard keys. A refused change leaves the saved bindings untouched. Invalid or conflicting saved bindings fall back to the defaults with a warning.
- The Wayland worker checks bindings again with its own allowlist, so it only accepts keyboard keys and the five mouse buttons, never a reserved key.
- New `tests/test_worker.py` runs the real worker code against fake input devices.

### Changed
- Wayland worker version 4.2: run `python3 refragmented-linux.py --reinstall-worker` once. Until you do, the companion uses the default bindings and says why.
- The Wayland worker explicitly skips gamepads and joysticks, so it never opens or grabs a controller.
- The Wayland worker now recognizes a keyboard by its letter and space keys instead of requiring F8, so a keyboard without F8 works once mouse look is bound to another key.
- On X11, the terminal now prints `Mouse look: False (game window lost focus)` when focus loss releases the mouse, instead of releasing it silently.
- The startup line lists your current bindings.
- A `config.json` that holds only bindings no longer counts as saved defaults, so the first-run prompts and the shortcut's first-run terminal still appear.

## [Patch 4.1] - fixes from real-hardware testing

Tested on Wayland (COSMIC) with Proton 11.0.

### Fixed
- **Camera turning is smooth.** The game turns the camera once per key-press message, so a held `I`/`J`/`K`/`L` gave one step, a pause for the system's key-repeat delay, then a burst. Camera keys are now tapped instead: 30 ms down and 30 ms up while movement is pending. Every new movement or reversal taps for at least 50 ms, so small nudges still register, and a press that has started always lasts its full 30 ms. Applies to both the Wayland worker and X11. The X11 version was measured against the real game window (17 taps per second of steady movement, 30 to 33 ms each).
- `wayland-worker.sh --reinstall` and `--uninstall` now refuse cleanly while the worker is running and change nothing. Before, `userdel` failed partway through the uninstall and left it half done. The service account is now removed first, so a failure leaves everything else in place.
- `--runner proton` (or `--runner wine`) now uses your saved build of that kind, such as your chosen Proton-GE, instead of the newest one detected.

### Added
- The worker now carries a version. If the installed worker doesn't match the companion, the companion says so and offers to run `--reinstall` (or prints the command when it can't ask).
- The shortcut launcher opens its terminal with `$TERMINAL` if you set one, then with `cosmic-term` on COSMIC, before trying the other terminals. `cosmic-term` was also added to the fallback list.

**Wayland users:** run `python3 refragmented-linux.py --reinstall-worker` once to get the tap fix (the companion offers this when it detects the old worker).

## [Patch 4] - merged release

This release merges the two development branches (Patch 3 with shortcuts, cleanup, and multi-runner discovery, and the scroll-zoom branch with the focus-locked Wayland worker), so every feature from both is available in one script, and fixes the safety issues found in review.

### Added

#### Camera scroll zoom
- Added `--scroll-zoom` / `--no-scroll-zoom`, `--scroll-step`, and the in-game **F9** toggle, which move the vertical camera keys (`I`/`K`) from vertical mouse movement to the mouse scroll wheel. Works on both X11 and Wayland.
- Scroll speed now follows mouse sensitivity. Each notch used to hold the camera key for only 0.05 s, half of what the mouse could, so scroll mode felt slow. Now a notch holds it for 0.1 s × sensitivity × scroll step, and notches add up to 0.5 s so steady scrolling keeps the key held. At the defaults, steady scrolling and steady mouse movement turn the camera at about the same speed (measured against the real game window under X11).
- Added **Shift+F9** / **Ctrl+F9** to make scrolling faster or slower in game (×1.25 per press, 0.1 to 10). The new value is saved to `config.json` right away on X11 and Wayland (the Wayland worker reports it to the companion). Wayland users need to reinstall the worker once (`--reinstall-worker`).

#### Game window detection and focus lock
- The game window is now found from `Re-Fragment.exe` through `WM_CLASS`, `_NET_WM_PID`, and matching the game process to the selected prefix in `/proc` (environment, working directory, or open files). `--title` is now optional and only adds a match; the launcher window is always excluded.
- X11: capture is released when the game window loses focus or the game process exits.
- Wayland: the companion checks game focus through XWayland and reports it to the worker (`FOCUS:1` / `FOCUS:0`); the worker only captures and sends keys while the game is running and focused, and releases everything otherwise.

#### Wayland worker
- `wayland-worker.sh` now contains the worker itself, so no separate `refragmented-input-worker.py` is needed. It supports `--install`, `--install-passwordless`, `--reinstall`, `--reinstall-passwordless`, `--uninstall`, and `--help`.
- Added an opt-in scoped passwordless rule (`/etc/sudoers.d/refragmented-worker`) that allows only the worker command as `refragmented-input`, shown with a security notice, confirmed interactively, and validated with `visudo -cf`. The companion detects it with `sudo -n -l` and then starts the worker with `sudo -n`.
- The companion offers to run `wayland-worker.sh` (normal or passwordless install) when the worker is missing on Wayland.
- Added `--reinstall-worker` to run `sudo sh wayland-worker.sh --reinstall` from the companion.

#### Runner and defaults options
- `--runner` now also accepts `wine` and `proton` (choose among runners of that kind; Proton lists the newest Proton-GE builds first) in addition to `auto`, runner names, and paths.
- Added `--proton-path` (a Proton build folder or its `proton` script) and `--steam-path` (Steam client folder for `STEAM_COMPAT_CLIENT_INSTALL_PATH`, runner discovery, and Steam shortcuts).
- Added `--save-defaults` (`--save-config` remains as an alias), `--show-defaults`, and `--clear-defaults`. Saved defaults now also include the Proton build, Steam path, backend, sensitivity, inversion, scroll settings, and title.
- Added `--no-invert-y` to override a saved `--invert-y`.
- Prefix discovery now also lists `~/.proton-refragmented` and this tool's default prefixes before the game is copied in, shows whether each prefix is Wine or Proton and has the game installed, and prefers a runner of the matching kind.
- With `--non-interactive`, the companion now says which option it picked when several were found.
- Added a test script (`tests/test_companion.py`).
- The Wine setup instructions printed by the companion, and the README, now include `winetricks -q dotnet48`, the confirmed fix for a launcher that won't open (the launcher is a .NET Framework 4.8 program).

### Changed
- `refragmented-linux.py` is restructured into functions with a `main()` entry point instead of running at import time, so it can be tested. User-facing errors are printed as `error: ...` with exit status 2.
- Proton launches now set `SteamAppId` / `SteamGameId` defaults and create `drive_c/windows/system32` and `syswow64` before Proton copies its runtime DLLs. Auto-exit uses Proton's own `wineserver` when the build ships one.
- `wayland-worker.sh` with no option now prints help instead of installing.
- `--title` no longer defaults to `re-fragment`; window detection no longer depends on the title.
- Saved config files are written with mode `0600` and include a `version` field. Configs from both earlier branches still load.

### Fixed
- The installation check no longer rejects symlinks above `drive_c`, which made it fail on every run where `/home` is a symlink (Fedora Atomic, Bazzite, Silverblue) or a Steam library is reached through a link. Links inside `drive_c` are still rejected.
- Prefix process matching compares whole paths, so `~/.wine` no longer matches `~/.wine-refragmented`, and a shell that only exports `WINEPREFIX` no longer keeps the helper waiting.
- A saved runner that has been uninstalled now gives a warning and falls back to detection instead of stopping every launch.
- A partial `--runner` name that matches several runners now asks (or reports the matches) instead of silently picking one.
- Unreadable runner or prefix folders no longer crash discovery.
- `--sensitivity` and `--scroll-step` reject `nan`, `inf`, zero, negative, and out-of-range values; invalid values in `config.json` are ignored instead of crashing.
- Fixed an invalid escape sequence warning in the generated launcher wrapper.
- `.desktop` `Exec=` quoting now follows the Desktop Entry spec for paths with spaces or special characters.

### Security
- `--cleanup` and `--reinstall-worker` only run `wayland-worker.sh` from the companion's own folder, never from the current directory, since it runs as root.
- Steam `shortcuts.vdf`: the shortcut is matched by its launch command (the wrapper path) instead of by name, so a user's own shortcut called "ReFragmented" is never overwritten or deleted. Updates keep Steam's appid, play time, and tags, and new shortcuts get the appid Steam itself would compute so artwork stays attached. Writes are atomic, the original file is kept once as `shortcuts.vdf.refragmented-orig.bak`, and a warning is shown if Steam is running.
- `config.json`, the `.desktop` files, and the launcher wrapper are written atomically.
- `wayland-worker.sh --reinstall` checks requirements before uninstalling, so a missing dependency can't leave the old worker removed with nothing installed. The legacy broad `/etc/sudoers.d/refragmented` rule is removed on every install, reinstall, and uninstall. The passwordless setup refuses user names with characters that aren't allowed in a sudoers rule.
- The launcher wrapper's password check now asks sudo about the exact worker command, so it is correct with the scoped passwordless rule.

## [Patch 3]

### Added

#### Desktop & Steam Shortcut Integration
- Added `--create-shortcuts` CLI option to generate both a Freedesktop application menu entry (`~/.local/share/applications/refragmented-linux.desktop`) and a Steam non-Steam game shortcut across detected Steam `userdata/*/config/shortcuts.vdf` profiles (creating a `.vdf.bak` backup before modifying).
- Added `--desktop-icon` CLI option to optionally copy the generated `.desktop` shortcut onto `~/Desktop` when running `--create-shortcuts`.
- Added `--remove-shortcuts` CLI option to remove the generated `.desktop` entries, launcher wrapper script, and Steam non-Steam game shortcut.
- Added a dynamic launcher wrapper (`~/.local/share/refragmented-linux/launch-refragmented.sh`) that forwards custom launch flags (`--sensitivity`, `--invert-y`, `--runner`, `--wine-prefix`, `--install-dir`, `--backend`, `--title`, `--no-auto-exit`) and automatically opens a terminal on first-time runs (whenever `~/.config/refragmented-linux/config.json` does not exist yet) or when `sudo` requires a password for the Wayland `evdev` worker, while launching silently without a terminal when `config.json` exists and no password is needed.

#### Full Toolkit Cleanup & Unified Wayland Worker Script
- Added `--cleanup` CLI option with an itemized warning and interactive `y/N` confirmation prompt that uninstalls the Wayland input worker (`sudo sh wayland-worker.sh --uninstall`), deletes `~/.config/refragmented-linux/config.json`, and removes all created `.desktop` entries, wrapper scripts, and Steam non-Steam game shortcuts while leaving Wine/Proton prefixes and game files intact.
- Consolidated `install-wayland.sh` and `uninstall-wayland.sh` into a unified `wayland-worker.sh` script supporting `--install` (default), `--uninstall`, `--reinstall`, and `--help`.

## [Multi-runner release]

### Added

#### Multi-Runner Support (System Wine, Valve Proton, Proton-GE, Lutris, Bottles, Heroic)
- Added automatic runner discovery across standard Linux paths, Steam libraries (`libraryfolders.vdf`), Lutris runners, Bottles runners, and Heroic Wine/Proton installations.
- Added `--runner` CLI option to select a runner by auto-detection, friendly name (e.g., `wine`, `Proton-GE`, `Proton Experimental`), or direct path to a `wine` binary or `proton` script.
- Added `--list-runners` CLI option to inspect all discovered Wine and Proton runners and exit.
- Added automatic Proton environment initialization (`STEAM_COMPAT_DATA_PATH`, `STEAM_COMPAT_CLIENT_INSTALL_PATH`, and `compatdata/pfx` prefix mapping).
- Added Proton lifecycle monitoring by polling running processes inside the target prefix when `wineserver -w` is unavailable or incompatible with the Proton build.

#### Automatic Prefix & Game Installation Discovery
- Added automatic scanning for existing prefixes containing `drive_c/Games/Re-Fragmented` across `~/.wine-refragmented`, `~/.wine`, Steam `compatdata`, Lutris prefixes, Bottles prefixes, and Heroic prefixes.
- Added interactive selection prompts when multiple runners or prefixes are detected on a TTY.

#### Automatic Save Prompt & Persistent Default Configuration
- Added persistent configuration storage at `~/.config/refragmented-linux/config.json` (`$XDG_CONFIG_HOME/refragmented-linux/config.json`).
- Added an automatic save prompt (`Save this configuration as your default for future launches? [Y/n]:`) that runs whenever `config.json` does not exist yet (even when only one runner and prefix are detected and no selection menu was shown), unless `--non-interactive` is passed.
- Added automatic loading of saved `runner`, `wine_prefix`, and `install_dir` defaults on subsequent launches without re-prompting.
- Added `--save-config` to explicitly save or overwrite default configuration values and `--non-interactive` to skip interactive selection and save prompts.

### Changed
- **Launcher Execution**: Replaced hardcoded `wine` invocation with unified runner execution supporting both standard `wine` binaries and Valve Proton / Proton-GE `proton run` workflows.
- **Prefix Path Resolution**: Normalized prefix paths so Proton `compatdata` directories automatically resolve their inner `pfx/` directory for `drive_c` validation and launcher startup.
- **Wine Availability Validation**: Updated `--check-only` and startup checks to validate the selected Wine or Proton runner rather than requiring `wine` on `PATH`.
- **Setup Guidance**: Updated `setup_help()` instructions to display runner-aware initialization and launch commands (`wineboot -u` / `wine` for Wine, or `STEAM_COMPAT_DATA_PATH` + `proton run` for Proton).
- **Documentation**: Updated `README.md` with Proton / Proton-GE setup guides, runner/prefix auto-discovery details, persistent configuration instructions, and new CLI options (`--runner`, `--list-runners`, `--save-config`, `--non-interactive`).
