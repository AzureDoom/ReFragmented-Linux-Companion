# ReFragmented Linux Toolkit

An unofficial Linux companion for [.hack//Re-Fragment](https://discord.gg/nSXtMQHRjs). It helps you set the game up under Wine, Proton, or Proton-GE, starts the launcher, creates desktop and Steam shortcuts, and adds mouse and keyboard controls: a single-script X11 backend, and an optional installed input worker for Wayland.

It never modifies the game's files, and it does not distribute the game or its assets.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [AppImage: one file, kept up to date](#appimage-one-file-kept-up-to-date)
- [First run, a new computer, or setting up again](#first-run-a-new-computer-or-setting-up-again)
- [Settings window (optional)](#settings-window-optional)
- [The game's own settings](#the-games-own-settings)
- [ChaosGate: plugins, HD texture packs, ultrawide](#chaosgate-plugins-hd-texture-packs-ultrawide)
- [Controls](#controls)
- [Saved defaults](#saved-defaults)
- [Desktop and Steam shortcuts](#desktop-and-steam-shortcuts)
- [Steam Deck](#steam-deck)
- [First-time runner setup](#first-time-runner-setup)
- [Wayland input worker](#wayland-input-worker)
- [Command-line options](#command-line-options)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing) and [tests](tests/README.md)

## Features

- **Mouse look:** mouse movement turns the camera left and right (`J`/`L`) and zooms it in and out (`I`/`K`) through the game's own camera keys, with adjustable sensitivity and optional inversion of the zoom direction.
  **Playing through ChaosGate? Try Mouse Look & Buttons**, Xero's ChaosGate plugin, instead: it does this mouse look,
  scroll zoom and the button bindings inside the game itself, so there is no helper to run, no Wayland worker or
  password, and it works on Windows too. It reads your `config.json` by itself. Add Xero's plugin list
  (`--add-mod-lists`, or **Run fix** in the checks) and install it in game (Insert, **All plugins**); see
  [Xero's mods and the Core Pack](#xeros-mods-and-the-core-pack).
- **Scroll zoom:** optionally moves zoom (`I`/`K`) from vertical mouse movement to the scroll wheel, so the mouse only turns the camera. Toggled in game with F9, with speed keys.
- **Mouse buttons and extra keys** for the Circle, Cross, Square, and Triangle buttons, and for L1, R1, L2, R2, L3, and R3.
- **Key probe** (`--probe-keys`): finds which keyboard key does what in the game, one key at a time.
- **Remappable controls:** move any of the helper's controls to other keys or mouse buttons, including the side buttons. Keys the game uses are blocked, and controllers are never touched.
- **Optional real-key blocking:** stop your physical `I J K L X Z F M` presses from reaching the game while the helper's own presses still work.
- **Locked to the game:** the game window is found from the game client, `Epitaph.exe` or the older `Re-Fragment.exe`, by process ID and your Wine/Proton prefix (window class only for windows without a process ID), so title changes between patches don't matter and other programs' windows never count. The mouse is released automatically when the game loses focus or exits.
- **Steam Deck support** in Desktop Mode and Gaming Mode, with no root, no system changes, and a one-command user-only install of python-xlib.
- **Wayland support** through a separately authorized, focus-locked evdev/uinput worker, with an optional scoped passwordless launch.
- **Runner and prefix discovery:** System Wine, Valve Proton, Proton-GE, Lutris, Bottles, and Heroic runners (newest Proton-GE first), and any prefix that contains the game. When several are found, you pick from a numbered list.
- **Remembers your settings** in `~/.config/refragmented-linux/config.json`: options you type are kept for the next run, and the first run offers to save everything it detected.
- **Shortcuts**, one at a time: the game or the settings window, in the application menu, on the desktop, or (for the game) in Steam as a non-Steam game, with a launcher wrapper that opens a terminal only when it needs one.
- **Installation checks** with setup commands tailored to your runner, automatic exit when the game's prefix closes, and a full `--cleanup` that lists anything left behind.
- **File and system checker** (`--check-files`): one report on every file the toolkit uses or creates, plus checklists of what the X11 helper and the Wayland worker need on this computer, with a suggested fix for every problem (the exact command), and a numbered list of fixes at the end.
- **Every game setting** (`--game-settings`, `--set-game-setting`, the Game settings tab): all of the game's `settings.xml`, page by page as its Options menu shows them, plus the ones the menu hides (shader controls, HDR-style tone mapping, shadow distance, chat colours). Each value is checked against the limits the game enforces, so the game never refuses the file, and only the values you change are touched.
- **ChaosGate support** (optional): installs [ChaosGate](https://github.com/dotChaosGate/ChaosGate) into the prefix and starts the game through it, for its in-game plugin manager, HD texture packs (including BC1 and BC3 art), ultrawide, the CRT plugin and UI mods such as ItemIcons. Manages its plugins, third-party plugin lists, local plugin and texture-pack zips, and overlay settings while the game is closed.
- **One-file AppImage** with its own Python, Tk and python-xlib, which can keep itself up to date from GitHub releases (checked against the SHA-256 GitHub publishes).
- **First run setup**, from the command line (`--first-run`) or the window's **First run** tab: the prefix, .NET Framework 4.8 for the official launcher (Wine or Proton, in the prefix you set), the input helper, ChaosGate when you use it, shortcuts and saved settings, skipping what is already done.
- **Run logs**: every run is logged, also from a terminal, and the newest three are kept (`--no-logs` turns this off).
- **Optional settings window** (`refragmented-gui.py`): toggles, sliders, key remapping, runner and folders, the checks, shortcuts, and every tool, in a separate program with light and dark looks that follow your desktop. Everything in it also works from the command line.

## Requirements

- Linux with an X11 or Wayland desktop session, or a Steam Deck (SteamOS); see [Steam Deck](#steam-deck).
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

No root access, or a distribution without the package? `python3 refragmented-linux.py --install-xlib` installs python-xlib for your user only (a fixed, hash-checked version from PyPI).

Using the AppImage? It carries its own Python 3.12, Tk and python-xlib, so you only need the Wayland packages above (the worker always uses the system's Python and python3-evdev) and, for .NET 4.8, `cabextract` and `unzip`. See [AppImage](#appimage-one-file-kept-up-to-date).

The official launcher needs **.NET Framework 4.8** in the prefix. `--install-dotnet48` (or the First run tab) installs it with winetricks, using your Wine or Proton build; it needs `cabextract` and `unzip`. When winetricks isn't installed, a fixed, hash-checked copy is downloaded into `~/.config/refragmented-linux`.

The optional settings window also needs Tk for Python: `sudo apt install python3-tk` (Fedora `python3-tkinter`, Arch `tk`, openSUSE `python3-tk`). SteamOS and many desktops already have it.

The X11 backend needs the XTEST extension but no special permissions. For the Wayland worker, install the distribution's `python3-evdev` package, not a user-local copy. The worker's installer also needs udev, an `input` group, and the `sudo`, `useradd`, `runuser`, `pgrep`, `udevadm`, and `modprobe` tools.

## Quick start

Put `refragmented-linux.py` in a folder, plus `wayland-worker.sh` in the same folder if you use Wayland, and `refragmented-gui.py` if you want the settings window. Then run:

```bash
python3 refragmented-linux.py
```

The companion finds your prefixes and runners, offers to save what it found as your defaults, checks your installation, and starts the launcher. On Wayland it first offers to install the worker if it is missing.

When the game is running, focus its window and press **F8** to turn on mouse look; press F8 again to release the mouse. In this game `I`/`K` zoom the camera rather than tilt it, so moving the mouse up and down zooms. Many players prefer pressing **F9** to put zoom on the scroll wheel, so the mouse only turns left and right (`--scroll-zoom` starts that way and is remembered).

If the installation check fails, the companion prints setup commands for your runner and prefix; see [First-time runner setup](#first-time-runner-setup).

## AppImage: one file, kept up to date

`ReFragmented-Companion-<version>-x86_64.AppImage` holds the companion, the settings window, the Wayland worker's installer, and its own Python 3.12 with Tk and python-xlib. Make it executable and run it:

```bash
chmod +x ReFragmented-Companion-4.23.2-x86_64.AppImage
./ReFragmented-Companion-4.23.2-x86_64.AppImage                 # the settings window
./ReFragmented-Companion-4.23.2-x86_64.AppImage --help          # any other option: the companion's command line
./ReFragmented-Companion-4.23.2-x86_64.AppImage --first-run     # set everything up
```

- With no options (or `--gui`) it opens the settings window; any other options go to the companion, exactly like `python3 refragmented-linux.py`. `--cli` always means the companion: `./ReFragmented-Companion-…AppImage --cli` on its own starts the game. Shortcuts, the launcher wrapper and the Steam shortcut start the AppImage itself, so keep it in a fixed place (for example `~/Applications`) and create the shortcuts again if you move it.
- The window uses your system's Python and Tk when they are there (3.10 or newer with tkinter), so it draws with your desktop's fonts; otherwise the AppImage's own Tk, which uses plain X fonts and shows simple text in place of symbols.
- The Wayland worker is installed from the AppImage the same way (`--reinstall-worker`). It is copied out first, because root can't read inside the AppImage, and it still runs with the system's `/usr/bin/python3` and python3-evdev.
- Needs FUSE 2 (`libfuse2`) on most distributions. Without it, run `./ReFragmented-Companion-…AppImage --appimage-extract-and-run`, or set `APPIMAGE_EXTRACT_AND_RUN=1`.

**Updates.** Once a day, when the game starts or the settings window opens, the AppImage looks at the latest GitHub release of its repository for a file named `*x86_64.AppImage`. A newer one is downloaded next to the current one, checked against the SHA-256 GitHub publishes for it (nothing is installed without one), and swapped in for the next start. Only files from that repository's own releases are accepted.

```bash
./ReFragmented-Companion-…AppImage --check-update            # is there a newer release?
./ReFragmented-Companion-…AppImage --update                  # install it now
./ReFragmented-Companion-…AppImage --save-only --no-auto-update
./ReFragmented-Companion-…AppImage --save-only --update-repo OWNER/NAME   # follow another repository's releases
```

The default repository is `AzureDoom/ReFragmented-Linux-Companion`. The **Tools** tab has the same switch, the repository, **Check for updates** and **Update now**. The plain scripts never update themselves.

To build the AppImage yourself: `tools/build-appimage.sh [output-folder]` (needs `curl`, `tar`, `sha256sum` and `desktop-file-validate`; every download it uses is checked against a pinned SHA-256).

## First run, a new computer, or setting up again

```bash
python3 refragmented-linux.py --first-run
```

goes through every step in order and skips the ones already done: a Wine or Proton runner, the prefix (`--init-prefix` creates it), the game's files, .NET Framework 4.8 (`--install-dotnet48`), python-xlib or the Wayland worker, ChaosGate and its .NET 8 runtime when you start the game with ChaosGate, the shortcuts, and saving your settings. Give it the same options as a normal run (`--proton`, `--prefix`, `--install-dir`...) to set up a particular runner or prefix.

The settings window's **First run** tab shows the same steps with a **Do it** button each and **Do all missing steps**; it opens by itself when there is no `config.json` yet. Pick what you are doing:

- **First time:** create or pick a prefix, unzip the game's launcher into it, then the steps.
- **New computer:** copy `~/.config/refragmented-linux/config.json` and your prefix (or just the game folder) over first; the window then picks up your settings, and the steps install what this computer is missing (the worker, .NET 4.8, shortcuts).
- **Setting up again:** the same steps; **Forget saved settings** and **Full cleanup** (Tools tab) start completely fresh first.

Steps that need your password (the worker) or take a while (.NET 4.8, the prefix) open in a terminal.

## Settings window (optional)

```bash
python3 refragmented-gui.py
```

A separate window for everything you would otherwise type. It reads and writes the same `config.json` with the companion's own code, so the window and the command line always agree, and you never need it to play: close it any time. To open it from your application menu or desktop, create a settings shortcut (Tools tab, or `--create-shortcut settings-menu`).

It follows your desktop's light or dark setting (through the desktop portal, or the desktop's own setting on COSMIC, KDE Plasma, GNOME and other GTK desktops, and Xfce). The **☀ Light / ☾ Dark** button in the header switches between the two at once and remembers it; **Game & runner > This window** also has **Follow desktop**, and `--theme light` or `--theme dark` picks one when starting it.

Hover over any option for what it does and its command-line equivalent. Every dialog, the colour picker and the key picker follow the window's light or dark look.

- **First run:** see [First run](#first-run-a-new-computer-or-setting-up-again).
- **Home:** a large **Launch game** button, the game client's version (green when it matches what the official launcher installed, amber when it differs or an update was interrupted), and whether the game server answers, with a green, red or grey dot here and in the window's header. The server is checked once when the window opens and again every 10 minutes; its address is never shown. When the Wayland input worker is outdated, or missing where Wayland needs it, a warning with a **Reinstall worker** (or **Install worker**) button appears here. Below is what Launch game uses: runner, prefix, game folder and input.
- **Controls:** sliders with their minimum and maximum shown, plus a box to type an exact value (sensitivity can be typed up to 100), on/off switches for invert, scroll zoom at start, and setting the game's camera speed, and buttons for camera feel, camera keys, and real-key blocking. Each choice explains itself. The tab also shows the command that saves the same settings.
- **Keys:** **X11 key and mouse bindings** and **Wayland key and mouse bindings** switches (both on by default; `--no-x11-input`, `--no-wayland-input`). With one off, the game still starts but the helper doesn't capture the mouse or send keys on that kind of session. Each action shows its keys and buttons. Press **+ Add** and then the key, or click the mouse button, or pick from a list (handy on a Steam Deck without a keyboard). Keys the game uses are refused with the reason, an input used by another action can be moved after asking, and each action resets on its own or all at once.
- **Game settings:** every setting in the game's `settings.xml`, in the pages of its Options menu (Display, Graphics, Interface, Retro, Game, Controls, Chat, Sound), plus **Advanced** for the ones the menu hides and **Other** for settings a newer game adds that this helper doesn't know yet. Toggles, sliders for every number with the range the game accepts shown at each end (plus a box for an exact value), lists with the game's own choices, colour pickers, and **Match my monitor** for the resolution (ultrawide sizes work). A value the game would refuse shows in red and keeps **Apply to game** off. A **↺** next to a setting shows that it differs from the game's default; click it to put that one back. **Page to defaults** resets the page; **Reload from game** drops your edits. See [The game's own settings](#the-games-own-settings).
- **Game & runner:** the runner (automatic, best Wine, best Proton, any detected build, or a file you choose, with what automatic picks shown), the prefix (with **Find prefixes**), the game, Steam and ChaosGate folders, whether .NET Framework 4.8 is in the prefix (with **Install .NET 4.8**), the input backend, the window title, the **Keep logs** switch, and the window's theme. A folder you haven't set shows what was found automatically, greyed; one you set is shown normally. **Clear** goes back to automatic.
- **ChaosGate:** whether the game starts with the official launcher or ChaosGate, ChaosGate's folder, buttons to install or update it, install the .NET runtime it needs and point it at the game, its status, its plugins (switch them on or off, add a plugin or texture-pack zip), third-party plugin lists, and overlay settings: the plugin manager key is picked in a window (press the key, or choose it from a list with its Windows key code; F7, F8 and F9 stay with the helper), and texture swaps and their log are switches. See [ChaosGate](#chaosgate-plugins-hd-texture-packs-ultrawide).
- **Checks:** the file checker and the X11 and Wayland checklists as one list in six groups (Settings, Game, ChaosGate, Shortcuts and logs, X11 / XWayland, Wayland worker). Select a row to read all of it and its fix; double-click copies the row. **Copy fix** copies the fix command, and **Run fix** runs it when no root is needed (fixes that need root, such as installing the worker, open in a terminal, where sudo asks for your password). The list is checked again afterwards. Parts that only the other input backend needs are marked **Miss** rather than failed.
- **Tools:** every shortcut you can create, grouped by what it opens (the game, or the settings window) and where it goes, each with its state and a Create (or Update) and Remove button; buttons for checking the installation, python-xlib, the Wayland worker, logs, forgetting saved settings, and the full cleanup; **Updates** (AppImage only: automatic updates, the repository, Check for updates, Update now); and **Passwordless worker start**, which shows whether the optional sudo rule is set up and removes it with **Remove passwordless rule** (`--remove-passwordless`).

Every button runs the matching command-line option. Its output appears in the **Output** pane, which opens by itself at the bottom of the window and can be resized by dragging its edge, or opened and closed with the Output button.

**Save** (or Ctrl+S) writes `config.json`; **Revert** goes back to what is saved. The header shows unsaved changes and any value out of range, and Save stays off until everything is valid. **Launch game** (Home tab) offers to save first, then starts the companion in a terminal window if one is installed (so prompts and the sudo password work), otherwise in the background, following its log in the Output pane (with logs off, the output isn't shown).

Command-line equivalents:

| In the window | Command line |
| --- | --- |
| Save settings | `--save-only` with the options, for example `--save-only --sensitivity 1.5 --camera-feel stick` |
| Game camera speed switch off | `--save-only --game-camera-speed off` |
| Keys | `--bind ACTION=INPUT[,INPUT...]`, `--reset-bindings` |
| Checks | `--check-files` |
| Keep logs switch off | `--save-only --no-logs` |
| Shortcuts | `--create-shortcut TARGET`, `--remove-shortcut TARGET`, `--list-shortcuts` |
| Check installation | `--check-only` |
| Full cleanup | `--cleanup` (asks in the terminal), or `--cleanup --yes` |
| Remove passwordless rule | `--remove-passwordless` |
| Remove worker (Home, with Mouse Look & Buttons) | `--uninstall-worker` |
| Game settings, Apply to game | `--set-game-setting KEY=VALUE` (repeatable); `--game-settings` lists them |
| Home: client and server | `--game-status` |
| First run tab | `--first-run`; single steps `--init-prefix`, `--install-dotnet48`, `--install-xlib`, `--reinstall-worker`, `--create-shortcuts`, `--save-defaults --check-only` |
| Key and mouse bindings switches | `--x11-input`/`--no-x11-input`, `--wayland-input`/`--no-wayland-input` |
| Start the helper even with Mouse Look & Buttons on | `--helper-input` (not remembered) |
| Start without the input helper / Wayland worker this time only | `--no-input-once` (not remembered; `--no-wayland-input` saves it off) |
| Updates (Tools) | `--auto-update`/`--no-auto-update`, `--update-repo OWNER/NAME`, `--check-update`, `--update` |
| Plugin manager key | `--chaosgate-keys` lists the keys; `--chaosgate-ini overlay.toggle_key=F10` |
| ChaosGate tab | `--launch-with`, `--chaosgate-dir`, `--install-chaosgate`, `--install-dotnet`, `--chaosgate-status`, `--chaosgate-plugins`, `--chaosgate-enable`/`--chaosgate-disable NAME`, `--chaosgate-install-plugin ZIP`, `--chaosgate-add-repo`/`--chaosgate-remove-repo URL`, `--chaosgate-ini`; Xero's mods: `--mods`, `--mod NAME --mod-action ...`, `--add-mod-lists`, `--core-pack-*` |

On a Steam Deck, use the window in Desktop Mode. Tk isn't scaled for touch in Gaming Mode.

## The game's own settings

The game keeps its options in `Settings/Public/settings.xml` in the game folder. The helper reads and changes them for you, with every option the client knows (taken from the client itself: its settings catalog and the limits it checks):

```bash
python3 refragmented-linux.py --game-settings                       # every setting, its value and default
python3 refragmented-linux.py --set-game-setting aspect_mode=widescreen \
    --set-game-setting resolution=3440x1440 --set-game-setting notification_routing/chests=true
python3 refragmented-linux.py --set-game-setting fps_cap=default    # back to the game's default
python3 refragmented-linux.py --game-status                         # client version, server reachable?
```

- Values can be given as stored or by their label in the game's menu (`backend=Vulkan`, `display_mode="Borderless windowed"`, `crt="CRT Lottes Fast"`), colours as `#RRGGBB`. Settings that the menu changes together are changed together: Window mode also sets `fullscreen`, the CRT preset sets `crt` and `shader_preset`, the chat Window style sets both chat window keys.
- Every value is checked against the range the game accepts (for example `render_scale` 1 to 8, `hud_scale` 0.5 to 1.0, `camera_rotation_sensitivity` 0.25 to 3.0, `fps_cap` 0 to 1000), because the game refuses the whole file when one value is out of range. `--check-files` reports such values with the command that resets them.
- Only the values you change are written; comments, layout and Windows line endings stay. The first change keeps the original as `settings.xml.refragmented-orig.bak` (the same backup `--game-camera-speed` makes).
- Close the game first. It writes its settings when it exits, which would undo the change, so the helper refuses while it runs.
- Keys the game keeps for itself (the chat window's position, the server address, the ISO folder) are never shown or changed. Settings a newer game adds appear under **Other** and can be edited as text.
- `--game-status` shows the client's version, whether it matches what the official launcher installed (from `Data/launcher.json`), and whether the game server accepts a connection. The server's address is never printed. A server that answers can still have logins closed, for example during maintenance. `--check-files` also warns when the client differs from what the launcher installed.
- `--game-camera-speed` still works and wins at each launch while it is on; the same value is **Camera rotation sensitivity** under Controls here.


## ChaosGate: plugins, HD texture packs, ultrawide

[ChaosGate](https://github.com/dotChaosGate/ChaosGate) is a separate, unofficial launcher and plugin host for this game (MPL 2.0, not made by us). Its overlay runs inside the game and brings:

- the **plugin manager in game** (Insert): official plugins from a signed list, testing versions, updates;
- **HD texture packs**, including BC1 and BC3 art, swapped live without a restart;
- **ultrawide** (the Fragment Ultrawide plugin), **UI mods** such as **ItemIcons** (armour slot and weight, light, medium or heavy, on armour icons), and the **CRT plugin** (Mega Bezel, CRT Royale and your own RetroArch presets);
- **third-party plugins** from lists you add.

These all run inside the game through ChaosGate's Windows overlay, so the helper can't do them itself. It sets ChaosGate up in the game's prefix and works alongside it:

```bash
python3 refragmented-linux.py --install-chaosgate        # latest release from GitHub, checked against its SHA-256
python3 refragmented-linux.py --install-dotnet           # the .NET 8 Desktop Runtime it needs, checked against Microsoft's SHA-512
python3 refragmented-linux.py --save-only --launch-with chaosgate
python3 refragmented-linux.py                            # ChaosGate opens: press Play; Insert in game opens the plugin manager
```

- `--install-chaosgate [DIR]` unpacks into `<prefix>/drive_c/ChaosGate` unless you name a folder. The folder must be new, empty, or already hold ChaosGate (its `ChaosGate.exe`); it is never the game folder, a folder inside it (where ChaosGate refuses to run), or a folder the game folder is in. Running it again updates ChaosGate: only the files the release has are replaced, one at a time, with the old ones kept aside until every file is in, and put back if anything fails. Other files in the folder are left alone, and in its `data` folder (settings, login, plugins) and `plugins-available` only missing files are added. Without network access, download the zip yourself and pass `--chaosgate-zip FILE`. ChaosGate also updates itself.
- With `--launch-with chaosgate`, the helper starts ChaosGate instead of the official launcher, after pointing it at your game folder and checking for the .NET runtime. The input helper works the same. `--launch-with official` goes back.
- The game's renderer must be **Vulkan** or **DirectX 12** for the overlay (`--set-game-setting backend=vulkan`). ChaosGate registers its Vulkan layer in the prefix; `"ChaosGate.exe" --wine-undo` in the same prefix removes that.
- `--chaosgate-status` (and the **ChaosGate** group of `--check-files`) shows ChaosGate's version, the .NET runtime, its game folder, its plugins, whether ItemIcons, Fragment Ultrawide and the CRT plugin are on, ultrawide, and texture swaps, with a fix for each problem. Ultrawide needs **Aspect ratio** on **Widescreen (16:9)**; the check says so when it isn't.
- `--chaosgate-plugins` lists the plugins (installed ones, the local folder, and the rest of ChaosGate's official list marked "install in game"), `--chaosgate-enable NAME` and `--chaosgate-disable NAME` switch one for the next game start (with the game closed; in game use the plugin manager).
- `--chaosgate-install-plugin ZIP` puts a plugin or texture-pack zip into ChaosGate's local plugin folder; install it in game from **All plugins**, where it shows **UNVERIFIED**. Both layouts work: `plugin.json` at the top, or a release package with `plugins-available/<Name>/plugin.json` (several plugins in one zip, optionally in one top folder). A `SHA256SUMS` file in the package is checked first and nothing is unpacked if a file doesn't match; ChaosGate's own files in a package (`overlay/`, `framework/`...) are left out. The zip is checked the way ChaosGate checks downloads (at most 32 MB, 256 files, 64 MB unpacked, no links or paths leaving its folder). Only add plugins you trust: they run inside the game.
- `--chaosgate-add-repo URL` and `--chaosgate-remove-repo URL` manage third-party plugin lists (an `https://` address of a `repo.json`, with the same rules as ChaosGate). Their plugins show a THIRD-PARTY badge.
- `--chaosgate-ini SECTION.KEY=VALUE` changes `overlay.ini`: `overlay.toggle_key` (the plugin manager's key, default `0x2D`, Insert; a name such as `F10` or a Windows key code; `--chaosgate-keys` lists them, and F7, F8 and F9 are refused because the helper uses them), `texswap.enabled` (texture packs, `on`/`off` or `1`/`0`), `texswap.upload_memory` (`auto`, `cached`, `off`) and `texswap.log` (log texture keys for making packs, `on`/`off`).

### Xero's mods and the Core Pack

UI Suite, HUD Layout Editor, Virtual Hitboxes, Smooth Fields and Mouse Look & Buttons ([XeroOmega/ChaosGateMods-repo](https://github.com/XeroOmega/ChaosGateMods-repo)) get their own buttons on the **ChaosGate** tab (**Xero's mods**) and options:

```bash
python3 refragmented-linux.py --add-mod-lists                         # their repo.json and repo-core.json, for Insert, All plugins
python3 refragmented-linux.py --mods                                  # each mod, the Core Pack, and ChaosGate's [hudlayout] / [smoothfields] switches
python3 refragmented-linux.py --core-pack-install                     # the Core Pack for the ChaosGate installed now (game closed)
python3 refragmented-linux.py --mod HudEditor --mod-action editor     # open or close its on-screen editor (game running)
python3 refragmented-linux.py --mod UiSuite --mod-action backup       # zip its settings into data/companion-backups
```

- **Mouse Look & Buttons** does this helper's mouse look, scroll zoom and bindings inside the game (Windows too). It
  imports your `config.json` by itself. While the game starts through ChaosGate with it installed and on, the
  companion doesn't start the X11 helper or the Wayland worker (so nothing is pressed twice, and Wayland needs no
  worker or password); `--helper-input` starts the helper anyway.
  - The settings window tells you once, on the Home tab, that you no longer need input control outside the game, and
    removes an installed Wayland worker (`--uninstall-worker`, which asks for your password in a terminal; later the
    Home tab offers **Remove worker** while it is still there).
  - While the mod is in use, the companion's own input control is off. The **Controls** and **Keys** tabs are put away:
    **Tools**, **Companion input controls**, **Open input controls…** opens them in a window of their own (with a
    note that they apply only without the mod). Tools' python-xlib and worker installs are greyed out, and
    `--reinstall-worker` and `--install-xlib` say they aren't needed (`--helper-input` does them anyway). Switch the
    mod off or remove it and the tabs come back in their place by themselves (an open window closes). Your saved
    input settings are kept throughout.
  - `--check-files` and the **Checks** tab list it in the **ChaosGate** group: on, on but not loaded (the game starts
    with the official launcher), installed but off, or not installed. Not installed, they recommend it from Xero's
    plugin list, `https://raw.githubusercontent.com/XeroOmega/ChaosGateMods-repo/main/repo.json` (**Run fix** adds the
    list to ChaosGate; then install it in game: Insert, All plugins). The X11 and Wayland groups need nothing then.
- `--mod NAME --mod-action ACTION`, NAME one of `UiSuite`, `HudEditor`, `VirtualHitboxes`, `SmoothFields`, `MouseLook`:
  `settings` opens its settings folder (Smooth Fields: `overlay.ini`), `docs` its readme, `backup` zips its settings,
  `reset` backs up and then puts it back to defaults (with the game closed; while it runs, HUD Layout Editor and
  Virtual Hitboxes reset their layouts themselves, after their own copy), `editor`, `editor-open` and `editor-close` its
  on-screen editor (HUD Layout Editor, Ctrl+F7 in game; Virtual Hitboxes, Ctrl+F6).
- The editor and reset commands are a small file, `data/pluginConfigs/<Mod>/companion-command.json`, that the running
  mod reads within a second and deletes; one older than 30 seconds is ignored. Nothing is typed into the game.
- `--core-pack-install [ZIP]` downloads the Core Pack built for your ChaosGate files from the repository's
  `core/index.json` and checks it against the SHA-256 there (or takes a downloaded ZIP), then does what the pack's own
  `install-core.sh` does: it swaps only over the exact original files the pack was built for, keeps them in
  `<ChaosGate>/data/core-pack/backup-<version>`, and copies the pack's plugins into `plugins-available`. Nothing from the
  zip is run. `--core-pack-uninstall` puts the originals back, only over the pack's own files; `--core-pack-status`
  says which pack is in. After installing, restart the game once so the HUD layout and Smooth Fields hooks go in.

Not possible from the helper: drawing anything in game, installing official plugins outside the game (ChaosGate checks their signatures itself; use Insert), and converting texture packs to BC1/BC3 (ChaosGate's `tools/texpack-bc` does that on Windows). Keep Insert (or your `toggle_key`) out of the helper's key bindings so it reaches the plugin manager. Under Proton with Vulkan, ChaosGate's HD text can flicker in chat; DirectX 12, or chat font Type 2 or 3, avoids it.

## Controls

> **Tip: Mouse Look & Buttons**, available at [XeroOmega/ChaosGateMods-repo](https://github.com/XeroOmega/ChaosGateMods-repo).
> If you start the game through ChaosGate, Xero's **Mouse Look & Buttons** plugin gives
> you the mouse look, scroll zoom and bindings below inside the game, with nothing running outside it (no X11 helper,
> no Wayland worker or password; Windows too), and takes over your saved settings from `config.json`. Add Xero's
> plugin list with `--add-mod-lists` (or **Run fix** in the checks), then install it in game from Insert, **All
> plugins**. While it is installed and on, the companion leaves the input to it; see
> [Xero's mods and the Core Pack](#xeros-mods-and-the-core-pack).

| Input | Action |
| --- | --- |
| W / A / S / D | Movement (the game's own keys) |
| Mouse movement | Left/right turns the camera (`J` / `L`); up/down zooms (`I` / `K`) unless scroll zoom is on |
| Mouse scroll wheel | Zoom (`I` / `K`) while scroll zoom is on |
| Left mouse button | Circle / confirm (sends `X`) |
| Right mouse button, Space | Cross / cancel (sends `Z`) |
| Middle mouse button | Square (sends `F`) |
| Tab | Triangle / menu (sends `M`) |
| Q / E (game keys) | L1 / R1 |
| 1 / 2 (game keys) | L2 / R2 (shortcut sets: hold, then a face button) |
| C / V (game keys) | L3 centre camera / R3 map size |
| Arrow keys, Backspace / Escape (game keys) | Move and move in menus; cancel or close a dialog |
| F8 | Toggle mouse look |
| F9 | Toggle scroll zoom |
| Shift+F9 / Ctrl+F9 | Scroll faster / slower (×1.25 per press, from 0.1 to 10) |

Everything from the left mouse button down to F9 can be remapped, and L1, R1, L2, R2, L3 and R3 can be put on a mouse button or another key; see [Remapping controls](#remapping-controls). These game keys were found with `--probe-keys` on client v0.1.753a; no keyboard key was found for Start or Select.

When each input works:

- Mouse buttons and the scroll wheel work only while mouse look is on.
- On X11, the keyboard inputs (Tab and Space by default) work whenever the game window has focus. On Wayland, they work only while mouse look is on.
- Switching away from the game, or the game exiting, turns mouse look off and releases every key. Your normal keyboard and any controller keep working the whole time.

**Camera keys are held, like on a keyboard.** While mouse or scroll movement is pending, the helper holds `I`/`J`/`K`/`L` down, and keeps holding through the short gaps between mouse events, so steady movement turns the camera smoothly. Even a tiny movement presses the key for at least 50 ms. The helper turns mouse motion into key presses; it is not native analog aiming. On Wayland this needs worker 4.11: run `python3 refragmented-linux.py --reinstall-worker` once after updating (the companion offers it).

**Turning speed** comes from the game: the helper holds the turn keys, and the game turns at its own rate. To turn faster, raise the game's **Camera rotation sensitivity** (in its Controls menu, 0.25 to 3.0, default 1.0), or let the helper set it before launch with `--game-camera-speed 1.5` (remembered; the game's `settings.xml` is backed up the first time, and nothing is changed while the game is running). It also applies on the Steam Deck.

**Steam Deck: right trackpad as a stick.** With `--camera-feel stick` (X11 backend, remembered), the Deck's right trackpad turns the camera like an analog stick instead of like a mouse: touch left or right of its centre and the turn key is held, the way the game expects, for as long as your finger stays there; lift it or slide back to the centre and it stops at once. The helper reads the finger position straight from the Deck's controller (no root, no Steam Input change, Steam keeps working), so the trackpad can stay set to Mouse; its up/down movement still zooms unless scroll zoom (F9) is on, so use F9 with the left trackpad for zoom. It works while mouse look (F8) is on. On a PC without a Deck controller the mouse keeps turning the camera. `--camera-feel follow` goes back to the default.

**Tapping instead:** older game builds turned the camera once per key press, and a held key paused for your system's key-repeat delay. For those, `--camera-keys tap` presses the camera keys in 30 ms taps instead (remembered like the other controls); `--camera-keys hold` goes back to the default.

**Scroll speed** follows your mouse sensitivity: at the defaults, spinning the wheel steadily turns the camera about as fast as moving the mouse steadily, and one notch is a short nudge. `--scroll-step` (or Shift+F9 / Ctrl+F9 in game) scales scrolling on top of that: `1.0` matches the mouse, `2.0` is twice as fast, and `0.5` is half. Changing `--sensitivity` changes both. In-game changes are saved to `config.json` right away if you have saved defaults; otherwise the terminal shows the command to keep the value. A `--scroll-step` on the command line, or built into a shortcut, still wins for that launch.

**Stopping:** press Ctrl+C in the helper's terminal to stop it and release all input. This deliberately leaves the game running. Normally the helper exits by itself once the launcher and every Wine program in the selected prefix have closed. `--no-auto-exit` keeps it running, and with `--no-launch` it doesn't watch the prefix at all.

### What works where

| Feature | X11 desktop | Wayland desktop (worker) | Steam Deck (X11 through XWayland) |
| --- | --- | --- | --- |
| Mouse look, scroll zoom, face buttons, `--bind` | Yes | Yes | Yes |
| L1, R1, L2, R2, L3, R3 actions | Yes | Yes (worker 4.14) | Yes |
| Several keyboards and mice, unplugging while a key is held | Yes | Yes (worker 4.15) | Yes |
| Held camera keys (`--camera-keys hold`, default) | Yes | Yes (worker 4.11) | Yes |
| `--block-real-keys` | Yes | Yes | Yes |
| `--game-camera-speed` | Yes | Yes | Yes |
| Brief focus flicker ignored | Yes | Yes (worker 4.11) | Yes |
| Mouse handed back the moment the game loses focus | After 0.3 s | Yes (worker 4.18) | After 0.3 s |
| Needs the desktop to report its active window (`_NET_ACTIVE_WINDOW`) | No | Yes | No |
| Mouse look when the game holds the pointer, with clicks and wheel | Yes | Not needed (the worker reads devices directly) | Yes |
| `--camera-feel stick` (right trackpad as a stick) | Only with a Steam Deck controller | No (the worker uses follow) | Yes |

### Blocking real game keys

The helper drives the game through `I`/`J`/`K`/`L` for the camera, `X`/`Z`/`F`/`M` for the face buttons, and, when you bind them, `Q`/`E`/`1`/`2`/`C`/`V` for L1 to R3. With `--block-real-keys`, your own presses of the eight camera and face-button keys on the keyboard stop reaching the game, while the helper's presses still do. Every other key, and any controller, works as normal.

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
  - **Limits on X11:** blocking uses X key grabs, so it can't be complete. For the few milliseconds the helper presses a key itself, a real press of that same key can still reach the game. While you hold a blocked key, X briefly routes the keyboard to the helper; the helper hands it back at once and before each of its own presses, so its keys still reach the game. If another program has already grabbed one of the eight keys, that key can't be blocked: the helper prints `blocking is partial` and names the keys that still reach the game.
- **Wayland:** while blocking is active, the worker takes over your keyboard and passes every other key on through a virtual keyboard. It waits until no key is held before it starts, so no key gets stuck, and releases the keyboard again when the game loses focus, mouse look turns off (in `mouselook` mode), or the helper stops. This needs worker version 4.4.

### Remapping controls

Bindings are saved in `config.json` (only the actions you change) and work on both X11 and Wayland.

```bash
python3 refragmented-linux.py --show-bindings                    # current bindings, defaults, and every input you can use
python3 refragmented-linux.py --bind triangle=r,mouse_back       # Triangle on R and the back side button
python3 refragmented-linux.py --bind capture=f7 --bind circle=mouse_forward
python3 refragmented-linux.py --bind square=none                 # unbind a game button
python3 refragmented-linux.py --reset-bindings triangle          # one action back to its default
python3 refragmented-linux.py --reset-bindings                   # everything back to the defaults
```

The two toggles, `capture` and `scroll_mode`, can only be F3 to F11, Insert, Delete, Home, End, Page Up or Page Down. On Wayland the input worker reads every keyboard and reports when a toggle changes, so a toggle on a letter would show each press of that letter, in any program. A saved toggle on another key is ignored with a warning, and its default is used.

| Action | Does | Default inputs |
| --- | --- | --- |
| `capture` | Toggles mouse look | `f8` |
| `scroll_mode` | Toggles scroll zoom; with Shift / Ctrl, faster / slower | `f9` |
| `circle` | Sends `X` | `mouse_left` |
| `cross` | Sends `Z` | `mouse_right`, `space` |
| `square` | Sends `F` | `mouse_middle` |
| `triangle` | Sends `M` | `tab` |
| `l1` / `r1` | Send `Q` / `E` (L1 / R1) | none |
| `l2` / `r2` | Send `1` / `2` (L2 / R2, shortcut sets) | none |
| `l3` / `r3` | Send `C` / `V` (L3 centre camera / R3 map size) | none |

The shoulder and stick buttons start unbound because the game's own keys already work; bind them to put a button somewhere handier, for example `--bind l1=mouse_back --bind r1=mouse_forward`. They are never blocked by `--block-real-keys`.

- **Blocked automatically:** every keyboard key the game uses. That is `w a s d` and the arrow keys (movement), `i j k l` (camera), `x z f m` (face buttons), `q e 1 2 c v` (L1, R1, L2, R2, L3, R3), `backspace` (cancel), `alt_l` (moves the camera), and the game's hotkeys `f1` (developer console), `f2` (notifications), `f12` (hide HUD), `enter` (chat), Escape, and Print Screen. Shift and Ctrl are not offered either, because they change scroll speed together with the `scroll_mode` key. `--bind` refuses blocked keys, and a saved binding that uses one is dropped with a warning.
- **Controllers are left alone.** Only keyboard keys and mouse buttons can be bound, and the Wayland worker never opens a gamepad, so you can play with a controller and the helper at the same time.
- **Available inputs:** the letters that aren't blocked, `0`–`9`, keypad `kp0`–`kp9`, `f3`–`f11`, `tab`, `space`, `capslock`, the punctuation keys (`grave`, `minus`, `equal`, `bracketleft`, `bracketright`, `backslash`, `semicolon`, `apostrophe`, `comma`, `period`, `slash`), `insert`, `delete`, `home`, `end`, `pageup`, `pagedown`, `alt_r`, and the mouse buttons `mouse_left`, `mouse_middle`, `mouse_right`, `mouse_back`, `mouse_forward`.
- Each input can belong to only one action. To move an input to another action, change both actions in one command (for example `--bind circle=mouse_right --bind cross=mouse_left,space`). A refused change leaves your bindings as they were.
- `capture` and `scroll_mode` must be keyboard keys and can't be unbound, because mouse buttons are only read while mouse look is on.
- A bound key also still reaches the game. If you find another key the game reacts to, pick a different one; the free function keys, `r`, `g`, `h`, and the keypad are good choices. `--probe-keys` (below) shows which keys did nothing in your game.

### Finding the game's keys (`--probe-keys`)

The game keeps its keyboard keys in its code, not in a settings file, so the toolkit finds them by trying one key at a time:

```bash
python3 refragmented-linux.py --probe-keys ask      # you press each key; works on X11 and Wayland
python3 refragmented-linux.py --probe-keys results  # show what was recorded, matched to controller buttons
python3 refragmented-linux.py --probe-keys reset    # start over
```

If the game isn't running, the probe offers to start it, then waits until you press Enter, so you can log in first. `ask` mode has you press each controller button (R1-R3, L1-L3, Start, Select) and type what it did, then names one keyboard key at a time; press it in game and type what happened (Enter alone: nothing). Answers are saved as you go in `~/.config/refragmented-linux/key-probe.json`, and running it again carries on. The probe never presses keys itself: you press every key, so nothing reaches the game that you didn't press (the server's rule against automation). The `watch` mode of earlier versions, which tapped keys into the game for you, was removed in 4.23.2. Keys the game is known to use, and keys your bindings use, are skipped.
- An invalid saved binding is ignored with a warning, and saved bindings that conflict fall back to the defaults.

## Saved defaults

The first time you run the companion interactively, it shows the runner, prefix, and control settings it picked and asks **`Save this configuration as your default for future launches? [Y/n]:`**. Press Enter or `Y` to save. The question comes only after the installation and runner checks have passed, so a setup that doesn't work is never saved, and `--check-only` never asks it.

Later runs use the saved runner, prefix, Proton build, Steam path, backend, sensitivity, inversion, scroll, and key-blocking settings without asking.

**Options you type are remembered.** When the helper exits (the game closes, or you press Ctrl+C), every control, runner, and prefix option you gave on the command line is written to `config.json`, replacing the old value, and the terminal lists what it saved. For example, after `python3 refragmented-linux.py --sensitivity 1.5 --block-real-keys mouselook`, plain `python3 refragmented-linux.py` uses both next time, until you run it with a different value. Details:

- Only options you actually typed are saved; detected values and built-in defaults are not.
- Launch options are never saved: `--no-launch`, `--check-only`, `--no-auto-exit`, and `--non-interactive`.
- If the run stops with an error, nothing is saved, so a setting that didn't work isn't kept. `--save-defaults` also saves only once the checks have passed.
- `--check-only` never changes `config.json`, not even with `--save-defaults`.
- Every change to `config.json` is made under a lock, so the companion, a scroll speed reported by the Wayland worker, and the settings window never overwrite each other's changes.
- A scroll speed you change in game with Shift/Ctrl+F9 is saved right away and wins over a `--scroll-step` you typed for that run.
- Options built into a game shortcut when you create it are passed on every launch, so they always apply when you start the game from that shortcut.

To save everything at once, including what was detected (runner, prefix, backend), add `--save-defaults` (or `--save-config`):

```bash
# Save Wine as your default runner and launch
python3 refragmented-linux.py --runner wine --save-defaults

# Save a specific Proton-GE build, prefix, and scroll zoom without launching
python3 refragmented-linux.py \
    --proton-path "$HOME/.local/share/Steam/compatibilitytools.d/GE-Proton9-27" \
    --wine-prefix "$HOME/.proton-refragmented" \
    --scroll-zoom --save-only
```

To save settings without launching or checking anything, use `--save-only` with the options (this is what the settings window's Save button does): `python3 refragmented-linux.py --save-only --sensitivity 1.5 --scroll-zoom`.

`--show-defaults` prints what is saved. `--clear-defaults` forgets it, so the save prompt returns on the next run; your key bindings are kept (use `--reset-bindings` for those). `--cleanup` removes `config.json` completely, along with everything else the toolkit created. If a saved runner was uninstalled, the companion warns you and detects runners again. Config files from earlier releases still load.

## Desktop and Steam shortcuts

Create shortcuts one at a time. Each one opens either **the game** (through the companion, in a terminal when it needs one) or **the settings window**, and goes in one place:

| Target | Opens | Where |
| --- | --- | --- |
| `game-menu` | The game | Application menu |
| `game-desktop` | The game | Desktop icon (`~/Desktop`) |
| `game-steam` | The game | Steam library, as a non-Steam game (also Steam Deck Gaming Mode) |
| `settings-menu` | The settings window | Application menu |
| `settings-desktop` | The settings window | Desktop icon |

```bash
python3 refragmented-linux.py --create-shortcut                  # lists them and asks: what it opens, then where
python3 refragmented-linux.py --create-shortcut game-steam       # or name one
python3 refragmented-linux.py --list-shortcuts                   # which exist
python3 refragmented-linux.py --remove-shortcut game-steam       # remove one
```

The settings window's **Tools** tab does the same with buttons. `--create-shortcuts` (plural) still makes the usual set in one go (game menu entry, Steam shortcut, and the settings menu entry; add `--desktop-icon` for the game's desktop icon), and `--remove-shortcuts` removes them all.

Every game shortcut starts the launcher wrapper at `~/.local/share/refragmented-linux/launch-refragmented.sh`. Launch flags given when creating a game shortcut (for example `--sensitivity 1.5`, `--runner`, `--wine-prefix`, or `--backend evdev`) are built into the wrapper; everything else comes from your saved defaults at launch time. The wrapper is removed with the last game shortcut.

The wrapper opens a terminal only when it needs one:

- **First run** (no saved runner and prefix yet), so you can choose them and answer the save prompt.
- **Password needed** (Wayland without the passwordless rule), so you can type your sudo password.

Otherwise it starts without a terminal, and the run is in its log (see [Logs](#logs)). In Steam Deck Gaming Mode it never opens a terminal; see [Steam Deck](#steam-deck). When it does open one, it uses `$TERMINAL` if you set one, then `cosmic-term` on COSMIC, then the first installed of `x-terminal-emulator`, kitty, alacritty, wezterm, konsole, gnome-terminal, xfce4-terminal, mate-terminal, lxterminal, cosmic-term, and xterm. Create a game shortcut again (Update in the window) after updating the toolkit so the wrapper stays current.

### Logs

Every run of the companion is logged in `~/.local/share/refragmented-linux/last-run.log`, whether it starts from a shortcut, the settings window, or a terminal (where the output also appears as usual). It holds the companion's own messages and Wine's or Proton's output. The newest three runs are kept: before each run, `last-run.log` becomes `last-run.log.1`, that one becomes `last-run.log.2`, and the oldest is deleted. One-shot commands such as `--check-files` or `--bind` don't start a new log.

`--no-logs` turns logging off and is remembered (`--logs` turns it back on); the settings window's **Keep logs** switch does the same. When a shortcut starts the game without a terminal and logs are off, nothing is kept. Anything printed before the log starts, such as a Python error, goes to `startup-errors.log` in the same folder, which is removed when it would be empty.

The Steam shortcut is identified by the wrapper path it launches, so your own shortcuts are never changed, even one with the same name. Updating keeps Steam's data for it, such as artwork, play time, and collections. Before the first change, your original `shortcuts.vdf` is kept as `shortcuts.vdf.refragmented-orig.bak`, and `shortcuts.vdf.bak` holds the version before the latest change. Close Steam first, because it can overwrite `shortcuts.vdf` when it exits, and start it again afterwards to see the shortcut.

## Steam Deck

> **Tested on a Steam Deck (SteamOS, December 2026)** with GE-Proton9-5: `--install-xlib`, `--check-only`, a Desktop Mode launch with F8/F9 mouse look and scroll zoom, `--create-shortcuts`, and Gaming Mode with mouse look, the L4/R4 toggles, scroll zoom, and Exit game. The Deck has no F-keys: map the back buttons to F8/F9 as described in [Playing in Gaming Mode](#playing-in-gaming-mode), or use a keyboard.

On SteamOS the toolkit uses the **X11 backend** automatically, in both modes. The game runs in XWayland there (Gaming Mode's gamescope always uses it), so the helper needs no root, no worker, and no changes to the read-only system. The Wayland input worker is not supported on SteamOS: it would need a sudo password and files in the system folders, which SteamOS updates replace.

### One-time setup (Desktop Mode)

1. Switch to Desktop Mode (Steam button > Power > Switch to Desktop) and open **Konsole**.
2. Put `refragmented-linux.py` in a folder, for example `~/ReFragmented`, and install python-xlib for your user. It downloads from PyPI, needs no password, and survives SteamOS updates:

   ```bash
   cd ~/ReFragmented
   python3 refragmented-linux.py --install-xlib
   ```

3. Set up the game in a Proton prefix as described in [Proton or Proton-GE](#proton-or-proton-ge), then run the companion once from Konsole so it finds your runner and prefix and saves them:

   ```bash
   python3 refragmented-linux.py --runner proton
   ```

   Check that the launcher opens and that mouse look works with the trackpad (F8), then close the game. The Deck has no F8 key: use a USB or Bluetooth keyboard, the on-screen keyboard (Steam + X), or bind other keys with `--bind`.
4. Quit Steam (Steam menu > Exit; closing the window is not enough), then create the shortcuts:

   ```bash
   python3 refragmented-linux.py --create-shortcut game-steam
   ```

5. Return to Gaming Mode with the **Return to Gaming Mode** icon. **ReFragmented** is in your Library under Non-Steam.
6. Set up its controller layout as in the table under [Playing in Gaming Mode](#playing-in-gaming-mode): on the game's page, select the controller icon, then **Edit Layout**. The back buttons are under **Back Grips**, the trackpads under **Trackpads**.

Do not set a compatibility tool (Proton) on the **ReFragmented** shortcut in Steam: it starts a Linux script, and the companion starts Proton itself. Also turn off **Enable Steam Overlay** in the shortcut's Properties > General: with the overlay on, a Deck froze while the game was starting.

### Playing in Gaming Mode

Start **ReFragmented** from your Library. The wrapper runs without a terminal in Gaming Mode, so there are no prompts: everything comes from your saved defaults. The helper's output goes to `~/.local/share/refragmented-linux/last-run.log`, and the two runs before that are kept as `last-run.log.1` and `last-run.log.2`. Read it in Desktop Mode if something doesn't work.

The game supports the Deck's controls as a controller, and the helper never touches controllers, so you can use both. For mouse look and the helper's keys, set up the shortcut's controller layout (controller icon on the game's page > Edit Layout) with these Steam Input bindings, confirmed on a Deck:

| Deck control | Steam Input binding | What it does |
| --- | --- | --- |
| Right trackpad | *Mouse* (already set by the gamepad-with-mouse-trackpad template) | Moves the camera while mouse look is on |
| Right trackpad click | Left Mouse Click | Circle while mouse look is on |
| Left trackpad | *Scroll Wheel*, with Clockwise = Mouse Scroll Down and Counter-clockwise = Mouse Scroll Up | Scroll zoom (the Deck sends no wheel input otherwise) |
| L4 | Keyboard F8 | Mouse look on/off |
| R4 | Keyboard F9 | Scroll zoom on/off |

For the smoothest setup, press R4 (F9) once so the trackpad only turns the camera and the left trackpad zooms, or start with `--scroll-zoom` so it's always that way.

**Stick feel:** if trackpad turning feels go-and-stop, start once with `--camera-feel stick` (remembered): touching left or right of the right trackpad's centre then holds the turn until you lift or return to the centre, like a stick. Use it with R4 (F9) so the left trackpad zooms. Keep the right trackpad on Mouse; setting it to Joystick instead would also move the game's own camera.

**Recommended Deck setup** (confirmed on a Deck): in Desktop Mode run once

```bash
python3 refragmented-linux.py --camera-feel stick --scroll-zoom --game-camera-speed 1.5
```

All three are remembered. You can also set them in the settings window (`python3 refragmented-gui.py` in Desktop Mode, or **ReFragmented Settings** in the application menu after `--create-shortcut settings-menu`). In game, L4 (F8) turns on mouse look, the right trackpad turns like a stick, and the left trackpad zooms. Raise or lower `--game-camera-speed` (0.25 to 3.0) to taste, or change Camera rotation sensitivity in the game's Controls menu.

**Alternative: the game's own analog camera.** If trackpad mouse look feels go-and-stop, set the **right trackpad** to **Joystick** (acting as the right stick) instead of Mouse. The game then turns and zooms the camera itself, as with a controller, and you don't need mouse look (F8) for the camera at all. Clicks and the helper's keys still work as above.

Optionally, set **L5/R5** to Mouse back/forward and bind them to Triangle and Square with `--bind` in Desktop Mode (see [Remapping controls](#remapping-controls)). A trigger set to Right Mouse Click gives Cross.

While mouse look is on, the mouse buttons act as Circle and Cross and the wheel only works then too, so turn mouse look on (L4) before scroll zoom (R4). **Turn mouse look off (L4) before using menus or quitting**, because clicks go to the game as Circle/Cross instead of selecting things. If a key seems to do nothing, check `last-run.log`: a line starting with `Ignored` means the key arrived while the game window didn't have focus.

If the Deck freezes, hold the power button for about 10 seconds to restart it. Before launching the game again, look at `~/.local/share/refragmented-linux/last-run.log` (or `last-run.log.1` or `.2` if you already relaunched): its last line shows how far the helper got.

- **Freeze while the game is starting**, with the log ending before `Mouse look: True`: the helper hasn't sent any input yet. This happened about a minute after launch while the game client was loading with the Steam overlay attached, and didn't happen again with the overlay off, so the overlay is the likely trigger (not fully confirmed). **Turn off the Steam Overlay for the ReFragmented shortcut first**: on the game's page, the gear icon > **Properties** > **General** > **Enable Steam Overlay** off. If it still freezes, try:
  - Use another Proton build, such as Proton Experimental. In Desktop Mode run `python3 refragmented-linux.py --list-runners` to see the names, then launch once with `--runner "Proton - Experimental"` (it is remembered). The prefix must still contain the game and .NET.
  - Make sure the game's renderer is Vulkan (see [Could not start the graphics device](#could-not-start-the-graphics-device-parent-device-is-lost)).
- **Freeze when mouse look starts**, with `Sending the first virtual key press` as the last line: this happened once in gamescope's input handling. The helper now waits briefly before its first input in Gaming Mode to avoid it.

### Removing it

`python3 refragmented-linux.py --cleanup` in Konsole (or **Full cleanup** in the settings window) removes the shortcuts, saved settings, the logs, and the python-xlib copy from `--install-xlib`. Quit Steam first, as for creating shortcuts.

## First-time runner setup

If the installation check fails, the companion prints these steps with your own runner and paths filled in.

Use a real folder inside the prefix's `drive_c` for the game: the launcher rejects installations that are linked into place. Links above `drive_c` are fine, such as a symlinked `/home` on Fedora Atomic, Bazzite, or Silverblue, or a Steam library reached through a link. The `cp -rL` commands below copy through links and leave the original untouched. Copying into an existing folder can overwrite files, so back up an existing installation first. The toolkit never downloads or copies the game, Wine, Proton, or .NET for you.

### Wine

The default prefix is `~/.wine-refragmented`, with the game here (the tree shows only the two files the companion checks):

```text
~/.wine-refragmented/drive_c/Games/Re-Fragmented/
├── Epitaph Launcher.exe
└── Data/
    └── Epitaph.exe
```

The game renamed these files in client v0.1.753a (December 2026); older copies use `Re-Fragment Launcher.exe` and `Data/Re-Fragment.exe`, and the companion accepts both. The launcher renames them itself when it updates.

With your extracted game in `~/Downloads/Re-Fragmented`:

```bash
export WINEPREFIX="$HOME/.wine-refragmented"
wineboot -u
winetricks -q dotnet48          # the launcher is a .NET Framework 4.8 program; Wine Mono isn't enough
mkdir -p "$WINEPREFIX/drive_c/Games/Re-Fragmented"
cp -rL "$HOME/Downloads/Re-Fragmented/." "$WINEPREFIX/drive_c/Games/Re-Fragmented/"
```

Then run `python3 refragmented-linux.py`. The game client itself (`Data/Epitaph.exe`) doesn't need .NET.

### Proton or Proton-GE

Proton keeps its Wine prefix in a `pfx/` subfolder of the compatdata folder:

```text
~/.proton-refragmented/
└── pfx/drive_c/Games/Re-Fragmented/
    ├── Epitaph Launcher.exe
    └── Data/
        └── Epitaph.exe
```

The game renamed these files in client v0.1.753a (December 2026); older copies use `Re-Fragment Launcher.exe` and `Data/Re-Fragment.exe`, and the companion accepts both. The launcher renames them itself when it updates.

1. **Install Proton.** Valve Proton installs through Steam. For Proton-GE, extract a release (by hand or with ProtonUp-Qt) into `~/.local/share/Steam/compatibilitytools.d/`. `python3 refragmented-linux.py --list-runners` shows everything that was found.
2. **Copy the game into the prefix:**

   ```bash
   mkdir -p "$HOME/.proton-refragmented/pfx/drive_c/Games/Re-Fragmented"
   cp -rL "$HOME/Downloads/Re-Fragmented/." "$HOME/.proton-refragmented/pfx/drive_c/Games/Re-Fragmented/"
   ```

3. **Install .NET Framework 4.8** (the launcher needs it). Create the prefix first, then use winetricks with the Proton build's own Wine. Without a system winetricks, as on a Steam Deck, the Protontricks Flatpak includes one:

   ```bash
   PROTON="$HOME/.steam/root/compatibilitytools.d/GE-Proton9-5"   # your Proton build
   export STEAM_COMPAT_DATA_PATH="$HOME/.proton-refragmented" STEAM_COMPAT_CLIENT_INSTALL_PATH="$HOME/.local/share/Steam"
   "$PROTON/proton" run cmd /c exit                                # creates the prefix
   flatpak run --filesystem="$PROTON":ro --filesystem="$STEAM_COMPAT_DATA_PATH" \
     --env=WINEPREFIX="$STEAM_COMPAT_DATA_PATH/pfx" --env=WINE="$PROTON/files/bin/wine" \
     --env=WINESERVER="$PROTON/files/bin/wineserver" \
     --command=winetricks com.github.Matoking.protontricks -q dotnet48
   ```

   With winetricks installed on the system, the last command is `WINEPREFIX="$STEAM_COMPAT_DATA_PATH/pfx" WINE="$PROTON/files/bin/wine" winetricks -q dotnet48`. It takes 10 to 20 minutes.
4. **Launch.** The companion sets `STEAM_COMPAT_DATA_PATH` and `STEAM_COMPAT_CLIENT_INSTALL_PATH` and creates the folders Proton needs; Proton sets up the prefix on the first launch.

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

Since 4.23 the worker itself also checks who started it and when. It works only for the user who installed it (recorded in `/usr/local/libexec/refragmented/allowed-uid`) **and** only while that user's game (`Epitaph.exe`, the launcher, or ChaosGate) is running: until the game starts it opens no keyboard or mouse at all, it gives up after 10 minutes if the game never starts, and it closes its devices and exits 20 seconds after the game closes. So another user can't use it at all, and a program running as you can't use it to read your keyboard while you aren't playing, unless it fakes the game's process name: this narrows misuse, it can't rule it out (the rule's notice says the same). Reinstall the worker after updating (`--reinstall-worker`) to get this.

The companion asks `sudo -n -l` whether the rule is in place and uses `sudo -n` if it is; otherwise it uses `sudo -k -u refragmented-input`, which asks for your password.

### Updating

When the companion finds a worker that doesn't match its version, it says so and offers to reinstall it. You can also reinstall at any time:

```bash
python3 refragmented-linux.py --reinstall-worker     # or: sudo sh wayland-worker.sh --reinstall
```

Quit the companion first: `--reinstall` and `--uninstall` refuse to run while the worker is running. `--reinstall` checks the requirements, removes the old installation, and installs again, offering the passwordless rule again if you had it.

### Security and limits

The worker fails closed and is locked to the game. Several times a second, the companion checks that the game client (`Epitaph.exe`, formerly `Re-Fragment.exe`) is running in your prefix and that its window has focus, and tells the worker. The worker only captures the mouse and sends keys while that is true, can only send the eight game keys (`I J K L X Z F M`), and releases everything when the game loses focus or exits. The one exception is the optional `--block-real-keys`: while it is active, the worker also passes your other keyboard keys on, still only while the game has focus. If the companion goes silent for ten seconds, the worker closes its devices and exits. Wine and Proton run as your normal user and never inherit the worker's access.

While it runs, the worker can read raw input, so only install trusted releases. Other group memberships, ACLs, and sudo rules on your system can still grant input access on their own. Never run the companion, Wine, or Proton as root.

The worker needs a separate keyboard device and a relative mouse; a device that reports both keyboard and mouse events on one node isn't used as the keyboard. Controllers are never opened.

### Uninstalling and full cleanup

```bash
sudo sh wayland-worker.sh --uninstall         # just the worker
python3 refragmented-linux.py --cleanup       # the worker, config.json, key probe results, logs, and all shortcuts
```

`--uninstall` removes the service account, the worker, the sudoers rule, and the project's udev and module-load files, without touching unrelated input permissions. Reboot if device permissions don't update. `--cleanup` lists everything it will remove and asks before changing anything; your prefix and game files are never deleted. At the end it lists anything still left behind (a folder that still holds your own files, a Steam shortcut while Steam was running, the worker if its uninstall failed, changes from older instructions) with the command that removes each.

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

Options in the first sixteen rows (`--sensitivity` to `--install-dir`) are remembered when the helper exits; see [Saved defaults](#saved-defaults).

| Option | Description | Default |
| --- | --- | --- |
| `--sensitivity FLOAT` | Mouse sensitivity, greater than 0 and at most 100 | Saved, or `1.0` |
| `--invert-y` / `--no-invert-y` | Reverse the zoom direction (mouse up/down and the scroll wheel) | Saved, or off |
| `--scroll-zoom` / `--no-scroll-zoom` | Start with `I`/`K` on the scroll wheel (F9 toggles in game) | Saved, or off |
| `--scroll-step FLOAT` | Scroll speed relative to the mouse (`1.0` matches it), greater than 0 and at most 10 | Saved, or `1.0` |
| `--title TEXT` | Also match windows whose title contains this text | Saved, or none |
| `--block-real-keys {off,mouselook,always}` | Stop your real `I J K L X Z F M` presses from reaching the game; see [Blocking real game keys](#blocking-real-game-keys) | Saved, or `off` |
| `--camera-feel {follow,stick}` | Left/right turning: follow the mouse, or (Steam Deck) use the right trackpad like an analog stick | Saved, or `follow` |
| `--game-camera-speed FLOAT` | Set the game's own Camera rotation sensitivity (0.25 to 3.0) before launch; `off` stops changing it. The game's `settings.xml` is backed up the first time | Saved, or not changed |
| `--logs` / `--no-logs` | Keep a log of each run, the newest three (see [Logs](#logs)) | Saved, or on |
| `--camera-keys {tap,hold}` | Hold the camera keys while movement is pending (smooth), or tap them in 30 ms presses for older game builds; hold on Wayland needs worker 4.11 | Saved, or `hold` |
| `--backend {auto,x11,evdev}` | Input backend; `auto` follows your session, and is always `x11` on SteamOS | Saved, or `auto` |
| `--runner SPEC` | `auto`, `wine`, `proton`, a name from `--list-runners`, or a path to a `wine` binary, `proton` script, or runner folder | Saved, or detected |
| `--proton-path PATH` | A Proton build folder or its `proton` script; can't be combined with `--runner` | Saved, or detected |
| `--steam-path PATH` | Steam client folder | Saved, or detected |
| `--wine-prefix PATH` | Wine prefix or Proton compatdata folder | Saved, detected, or `~/.wine-refragmented` |
| `--install-dir PATH` | Game folder inside the prefix's `drive_c` | Saved, or `drive_c/Games/Re-Fragmented` |
| `--list-runners` | List detected runners and exit | |
| `--save-defaults` | Save everything now, including detected values (alias `--save-config`) | |
| `--save-only` | Remember the control, runner, and prefix options given with it, then exit without checking or launching | |
| `--show-defaults` | Print the saved defaults and exit | |
| `--clear-defaults` | Forget the saved defaults (key bindings are kept) and exit | |
| `--bind ACTION=INPUT[,INPUT...]` | Change an action's inputs and save; repeatable | |
| `--show-bindings` | Show bindings, blocked keys, and available inputs, then exit | |
| `--reset-bindings [ACTION ...]` | Reset some or all bindings to the defaults, then exit | |
| `--non-interactive` | Never prompt: use the first runner and prefix found, skip the save prompt | |
| `--no-launch` | Run only the input helper (skips the installation check unless `--check-only` is also given) | |
| `--check-only` | Check the installation and runner, then exit; never changes `config.json` | |
| `--no-auto-exit` | Keep running after the prefix exits | |
| `--create-shortcut [TARGET]` | Create one shortcut: `game-menu`, `game-desktop`, `game-steam`, `settings-menu`, or `settings-desktop`; without a target, list them and ask. See [Desktop and Steam shortcuts](#desktop-and-steam-shortcuts) | |
| `--remove-shortcut [TARGET]` | Remove one shortcut (same targets) | |
| `--list-shortcuts` | List the shortcuts you can create, and which exist | |
| `--create-shortcuts` | Create the usual set at once: the game's menu entry, wrapper, and Steam shortcut, plus the settings menu entry | |
| `--desktop-icon` | With `--create-shortcuts`, also put the game's icon in `~/Desktop` | |
| `--remove-shortcuts` | Remove every shortcut and the wrapper, then exit | |
| `--reinstall-worker` | Run `sudo sh wayland-worker.sh --reinstall`, then exit | |
| `--remove-passwordless` | Remove the optional passwordless sudo rule for the Wayland worker (`sudo sh wayland-worker.sh --remove-passwordless`); the worker stays installed and asks for your password at each launch | |
| `--install-xlib` | Install python-xlib for your user only (no root; for SteamOS or when your distribution has no package), then exit | |
| `--first-run` | Go through every setup step (runner, prefix, game files, .NET 4.8, python-xlib or the worker, ChaosGate when used, shortcuts, saved settings), skipping what is done; takes the usual runner and folder options | |
| `--init-prefix` | Create the Wine or Proton prefix if it has none yet, then exit | |
| `--install-dotnet48` | Install .NET Framework 4.8 (the official launcher needs it) into the prefix with winetricks, using your Wine or Proton build, then exit | |
| `--x11-input` / `--no-x11-input` | X11 key and mouse bindings; off starts the game without the X11 helper (remembered) | Saved, or on |
| `--wayland-input` / `--no-wayland-input` | Wayland key and mouse bindings; off starts the game without the worker (remembered) | Saved, or on |
| `--auto-update` / `--no-auto-update` | AppImage only: check GitHub once a day at launch and install a newer AppImage for the next start (remembered) | Saved, or on |
| `--update-repo OWNER/NAME` | AppImage only: the GitHub repository whose releases are followed (remembered) | `AzureDoom/ReFragmented-Linux-Companion` |
| `--check-update` / `--update` | AppImage only: show whether a newer release exists / install it now, then exit | |
| `--cleanup` | After confirmation, uninstall the worker and remove `config.json`, all shortcuts, the launch logs, and python-xlib from `--install-xlib` | |
| `--yes` | With `--cleanup`, confirm in advance instead of asking (for scripts and the settings window) | |
| `--probe-keys [MODE]` | Find the game's keys one key at a time: `ask` (default), `results`, `reset`; see [Finding the game's keys](#finding-the-games-keys---probe-keys) | |
| `--check-files` | Report on every file the toolkit uses or creates and on what each input backend needs, with a fix for each problem; changes nothing; exit status 1 if something is wrong | |
| `--game-settings` | Print every setting in the game's `settings.xml`, with its default | |
| `--set-game-setting KEY=VALUE` | Change one of the game's settings (repeatable); `default` resets it; refused while the game runs. See [The game's own settings](#the-games-own-settings) | |
| `--game-status` | Show the game client's version, whether it matches what the official launcher installed, and whether the game server answers (its address is never shown) | |
| `--launch-with {official,chaosgate}` | What starts the game (remembered) | Saved, or `official` |
| `--chaosgate-dir PATH` | ChaosGate's folder (remembered) | Saved, or found |
| `--install-chaosgate [DIR]` / `--chaosgate-zip FILE` | Install or update ChaosGate from GitHub, or from a downloaded zip | |
| `--install-dotnet` | Install the .NET 8 Desktop Runtime into the prefix | |
| `--chaosgate-status` | Check ChaosGate, its runtime, game folder and plugins | |
| `--chaosgate-set-game-folder` | Point ChaosGate at this game folder | |
| `--chaosgate-plugins`, `--chaosgate-enable NAME`, `--chaosgate-disable NAME` | List plugins, switch one on or off for the next start | |
| `--chaosgate-install-plugin ZIP` (`--replace`) | Add a plugin or texture-pack zip to ChaosGate's local plugin folder | |
| `--chaosgate-add-repo URL`, `--chaosgate-remove-repo URL` | Manage third-party plugin lists | |
| `--chaosgate-ini SECTION.KEY=VALUE` | Change `overlay.ini` (repeatable); `on`/`off` work for the 0/1 settings | |
| `--chaosgate-keys` | List the keys the plugin manager can use, with their Windows key codes (F7, F8 and F9 are kept for the helper) | |
| `--mods` | Xero's mods, the Core Pack, and ChaosGate's HUD layout / Smooth Fields switches | |
| `--mod NAME --mod-action settings\|docs\|backup\|reset\|editor\|editor-open\|editor-close` | Links, backup, reset and on-screen editors of UI Suite, HUD Layout Editor, Virtual Hitboxes, Smooth Fields | |
| `--add-mod-lists` | Add XeroOmega/ChaosGateMods-repo's `repo.json` and `repo-core.json` | |
| `--core-pack-status`, `--core-pack-install [ZIP]`, `--core-pack-uninstall` | The Core Pack for HUD Layout Editor and Smooth Fields | |

Only one of the options that "exit" can be used at a time (`--bind` itself can be repeated). `python3 refragmented-linux.py --help` shows every option by group, the in-game keys, examples, and the exit codes.

### `refragmented-gui.py`

| Option | Description |
| --- | --- |
| `--theme {system,light,dark}` | Light or dark look; `system` (the default, or what you chose in the window) follows your desktop |
| `--companion PATH` | Use this `refragmented-linux.py` instead of the one next to the window's script |
| `--version` | Print the version and exit |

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

Start with `python3 refragmented-linux.py --check-files` (or the settings window's **Checks** tab). It changes nothing and reports in six groups:

- **Settings:** `config.json` (readable, valid values, private), the settings folder, saved key bindings that are no longer allowed, logs turned off, key probe results.
- **Game:** the runner (and `ntlm_auth` for Wine), the prefix (exists, belongs to you, writable, free disk space), the launcher and game program, links inside the install, the game's settings and its renderer.
- **ChaosGate:** whether it's installed, its version, the .NET 8 Desktop Runtime, the game folder it points at, its plugins, and whether it is what starts the game.
- **Shortcuts and logs:** the launcher wrapper and what it starts, each shortcut and whether the script it starts still exists, the worker script's version, the settings window and Python's Tk, and the last run's log and startup errors.
- **X11 / XWayland:** DISPLAY, python-xlib, the X server and its XTEST, XInput 2.1 and XFIXES extensions, whether your keyboard layout has every game key, whether your desktop publishes the active window, and the Deck trackpad.
- **Wayland worker:** the session, python3-evdev, `/dev/uinput`, the `input` group, installer tools, the installed worker and its version, service account, udev rule, uinput at boot, passwordless start, and leftovers from older instructions (your user in the `input` group, an old sudoers or udev rule).

Each line is `OK`, `WARN`, `FAIL`, `MISS` (needed only by the input backend this session doesn't use) or `--` (information). Every problem has a `Fix:` line with the exact command, using your distribution's package names, and the report ends with the fixes in order. Then look at the newest [log](#logs).

### Messages you may see

Wine and Proton print a lot to the terminal, and most of it is harmless. These are the messages people ask about most often:

| Message | Meaning | What to do |
| --- | --- | --- |
| `Xlib.xauth: warning, no xauthority details available` | Python Xlib found no X authorization cookie. XWayland and most local X servers accept the connection anyway. | Nothing. The companion now hides it; if the connection really needs a cookie, you get a clear "Cannot connect" error instead. |
| `Proton: Error while copying to ".../system32/amdxcffx64.dll": No such file or directory` | Newer Proton versions try to copy an optional AMD FSR 4 upgrade file that isn't on your system. The game doesn't use FSR 4. | Nothing. The companion prints a note about it when it starts Proton. |
| `ntsync: up and running.` | Proton is using the kernel's fast Windows-style synchronization. | Nothing; it's good news. |
| `Waiting for the game (Epitaph.exe or Re-Fragment.exe) to start` | Shown on Wayland while only the launcher is open. | Click Play in the launcher. Mouse look works once the game window has focus. |
| `Game window focused: False` | The game is running but another window has focus. | Click the game window. |
| `fixme:...` or `err:...` lines from Wine | Wine noting things it doesn't fully implement. | Usually nothing. Look only if the launcher or game actually fails. |
| `err:winediag:ntlm_check_version ntlm_auth was not found` and `no NTLM support` | Wine can't find `ntlm_auth`, Samba's helper for Windows sign-in. The game normally works without it. The companion prints this hint before launch when you use Wine. | To remove the error, install it: `sudo apt install winbind` (Debian, Ubuntu, Linux Mint, Pop!_OS), `sudo dnf install samba-winbind-clients` (Fedora), `sudo pacman -S samba` (Arch), or `sudo zypper install samba-winbind` (openSUSE). |
| `CoGetContextToken apartment not initialised` | A .NET message about Windows COM threading that the launcher prints under Wine. Harmless when the launcher works. | Nothing, unless the launcher fails; then check its own dialog and the rest of the output. |
| `AsyncCausalityTracer` or `RoGetActivationFactory` lines | .NET looking for an optional Windows debugging component that Wine doesn't provide. | Nothing; it's harmless. |
| `mscoree.dll not found`, or the launcher closes at once | .NET Framework is missing from the prefix. | Install .NET 4.8; see [The launcher doesn't open](#the-launcher-doesnt-open-under-wine-net-or-wine-mono-errors). |
| `Cannot check the patcher update service` | The launcher can't reach the update server. | Check your internet connection, then click Play again. |
| `The installed Wayland worker is version ...` | You updated the companion but not the worker. | Accept the offered reinstall, or run `python3 refragmented-linux.py --reinstall-worker`. |
| `Wayland input worker did not initialize` | sudo refused the worker, or it couldn't start. | `a password is required` or `not allowed`: run `--reinstall-worker`. `No module named evdev`: install `python3-evdev`. |
| `Mouse look: False (missing keyboard or mouse)` | The worker found no separate keyboard or relative mouse. | Check both are plugged in. A device that is keyboard and mouse in one isn't used as the keyboard. |
| `Mouse look: False (mouse grab failed)` or `Pointer grab failed` | Another program has the mouse, such as a screenshot tool, an open menu, or an input remapper. | Close it and press the capture key again. |
| `Mouse look: False (game window lost focus)` | You switched windows, so the helper released the mouse. | Click the game and turn mouse look on again. |
| `Mouse look: False (capture timed out)` (X11) | Another program held the pointer for three seconds. | Close it and try again. |
| `the keyboard layout has no key for '...'` | A bound key doesn't exist in your keyboard layout. | Bind another key with `--bind`, or `--reset-bindings`. |
| `Steam is running and may overwrite shortcuts.vdf` | Steam rewrites its shortcut file when it exits. | Close Steam and create the Steam shortcut again (`--create-shortcut game-steam`). |
| `Linked directory: ...` / `Missing required file: ...` | The installation check failed. | Follow the setup commands it prints, and see [First-time runner setup](#first-time-runner-setup). |

The companion adds a `Hint:` line under its own messages when there's a likely fix.

### `No module named 'Xlib'`

Install `python3-xlib` for the Python you run the companion with. The Wayland backend needs it too. On a Steam Deck, or without root, run `python3 refragmented-linux.py --install-xlib` instead: it installs python-xlib into `~/.local/share/refragmented-linux/python-libs`, where the companion finds it automatically. If it fails with a `venv` or `pip` error, your Python lacks its `venv` module; install your distribution's python-xlib package instead.

### The settings window doesn't open

`The settings window needs Tk for Python (tkinter)` means Tk isn't installed: `sudo apt install python3-tk` (Debian, Ubuntu, Linux Mint, Pop!_OS), `sudo dnf install python3-tkinter` (Fedora), `sudo pacman -S tk` (Arch), or `sudo zypper install python3-tk` (openSUSE). `could not open a window` means it was started outside your desktop session, for example over SSH; run it from a terminal or the menu on the desktop. Everything in the window also works from the command line.

### Runner not found or ambiguous

Run `python3 refragmented-linux.py --list-runners`. A partial name must match exactly one runner; otherwise use the full name, `--runner wine` / `--runner proton`, `--proton-path`, or a full path.

### "Linked installation paths are unsupported"

Copy the game into a real folder inside the prefix's `drive_c`; see [First-time runner setup](#first-time-runner-setup).

### The launcher doesn't open under Wine (.NET or Wine Mono errors)

The launcher needs .NET Framework 4.8. Install it into the same prefix, then run the companion again:

```bash
python3 refragmented-linux.py --install-dotnet48     # or the First run tab, or Game & runner > Install .NET 4.8
```

It uses the runner and prefix you set: with Proton, Proton's own Wine (from its `files` folder) and the `pfx` prefix. It finds winetricks on your system, Flatpak protontricks, or downloads a fixed, hash-checked copy, and needs `cabextract` and `unzip`. `--check-files` shows whether 4.8 is in the prefix. By hand, for System Wine: `WINEPREFIX="$HOME/.wine-refragmented" winetricks -q dotnet48`.

### "Could not start the graphics device" (Parent device is lost)

The game client's renderer is set to DirectX 12, or to Automatic, which can pick DirectX 12, and that fails under Proton (and can under Wine). Its log in `Logs/Public/client-*.log` ends with this message. Set **Renderer** to **Vulkan** in the game's settings, or change `<backend>auto</backend>` to `<backend>vulkan</backend>` in `Settings/Public/settings.xml` in the game folder. `--check-only` prints a hint when the renderer is DirectX 12, or Automatic with Proton (Automatic worked under Wine on desktops).

### Mouse look doesn't turn on

- Make sure the game window has focus, not the launcher, then press and release F8 (or the key you bound to `capture`; `--show-bindings` shows it).
- The helper only counts a window as the game while the game client of your selected prefix runs, and fails closed: a window that belongs to another program, or to a second copy of the game in another prefix, never counts, whatever its title. Where the X server reports which process created a window (X-Resource, which Xorg and XWayland support) and runs in the same PID namespace as the helper, that process must be the game. Otherwise a window that names a PID must name a game process and also have the game's exact window class (`epitaph.exe` or `re-fragment.exe`): a PID is only a number, and a program in another PID namespace (a Flatpak app, a container, a game running in one) can have the same number.
- On a Wayland desktop the window your desktop reports as active (`_NET_ACTIVE_WINDOW`) must be the game; when a native Wayland program is in front, the game doesn't count as focused even if X still sends it the keyboard. If your desktop doesn't report an active window at all, the helper says so once and leaves mouse look, key blocking and its key presses off, rather than guess. The same happens when the game runs inside a gamescope window on a desktop (`gamescope -- ...`), where the helper can't see whether that window is in front. The Wayland worker also lets go of the keyboard and mouse by itself when the helper hasn't confirmed the game's focus for a second (for example if the helper hangs), instead of waiting for the 10 s heartbeat. In an X11 session and in Gaming Mode the X keyboard focus decides.
- On a Wayland desktop, when the game loses focus the helper hands the mouse back at once; if the game is back within 0.3 s, mouse look carries on. In an X11 session and in Gaming Mode, mouse look ends after 0.3 s without focus.
- If the game was started some other way (for example with `--no-launch`) and isn't recognized, pass `--title` with part of its window title. `--title` only helps for a window that doesn't name its process; it can't make another program's window count, or a window from a container.
- On X11, if another program holds the pointer, the helper retries briefly. If it is still held after half a second while the game has focus (usually by the game itself: Wine turns the game's own mouse capture into an X pointer grab, as seen on a Steam Deck), mouse look starts anyway without a grab and prints `Mouse look: True (without a pointer grab ...)`. The camera still follows the mouse, and the helper reads the mouse buttons and wheel through XInput2, so the bindings and scroll zoom keep working; the game also receives those clicks itself in this mode. So a click can count twice (the game's own response to the click plus the helper's Circle or Cross). If that gets in the way, bind Circle and Cross to keys or back buttons instead of mouse buttons with `--bind`.
- `Note: the pointer reached the game window's edge` in the log means the pointer isn't being re-centred, so the camera stops turning at the edge. Please report it with your setup.
- On Wayland, the terminal prints `Game window focused: True/False` as focus changes. Unplugging a keyboard or mouse releases every key and button it was holding (worker 4.15 and later); mouse look turns off only when the last keyboard or the mouse in use is gone. Plug it back in and press F8 again.
- `Wayland input worker did not finish starting within 15 s` (or `was not started by sudo within 20 s` with the passwordless rule): the worker hung during startup, so the companion stopped it rather than wait forever. The password prompt itself is never timed. Check the messages above it, and run `--check-files` and `--reinstall-worker`.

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
