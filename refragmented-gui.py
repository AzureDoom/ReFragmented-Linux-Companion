#!/usr/bin/env python3
"""Optional settings window for refragmented-linux.py (the ReFragmented companion).

Everything here is also available from the command line: this window reads and writes the same
config.json through the companion's own code, and runs the companion's command-line actions for
everything else. Close it any time; the game and the helper never need it.

Needs Tk (tkinter), which SteamOS and most desktops already have. Run it with:
    python3 refragmented-gui.py
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import os
import math
import queue
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

GUI_VERSION = "4.24.0"
COMPANION_NAME = "refragmented-linux.py"

TK_MISSING_HELP = (
    "The settings window needs Tk for Python (tkinter), which is not installed.\n"
    "  Debian, Ubuntu, Mint, Pop!_OS: sudo apt install python3-tk\n"
    "  Fedora: sudo dnf install python3-tkinter\n"
    "  Arch, Manjaro, CachyOS: sudo pacman -S tk\n"
    "  openSUSE: sudo zypper install python3-tk\n"
    "SteamOS already includes it. Everything in the window also works from the command line:\n"
    "  python3 refragmented-linux.py --help"
)


# The command-line option behind each setting, shown in its hover help.
OPTION_CLI = {
    "sensitivity": "--sensitivity FLOAT", "invert_y": "--invert-y / --no-invert-y",
    "camera_feel": "--camera-feel follow|stick", "camera_keys": "--camera-keys hold|tap",
    "scroll_zoom": "--scroll-zoom / --no-scroll-zoom", "scroll_step": "--scroll-step FLOAT",
    "game_speed_enabled": "--game-camera-speed FLOAT (off: --game-camera-speed off)",
    "game_camera_speed": "--game-camera-speed FLOAT", "block_real_keys": "--block-real-keys off|mouselook|always",
    "wine_prefix": "--wine-prefix PATH (empty: detected)", "install_dir": "--install-dir PATH (empty: detected)",
    "steam_path": "--steam-path PATH (empty: detected)", "backend": "--backend auto|x11|evdev",
    "title": "--title TEXT", "logs": "--logs / --no-logs", "launch_with": "--launch-with official|chaosgate",
    "chaosgate_dir": "--chaosgate-dir PATH (empty: detected)", "x11_input": "--x11-input / --no-x11-input",
    "wayland_input": "--wayland-input / --no-wayland-input", "update_repo": "--update-repo OWNER/NAME",
    "auto_update": "--auto-update / --no-auto-update", "runner": "--runner auto|wine|proton|NAME|PATH",
}


def load_companion(path: Path | None = None):
    """Import refragmented-linux.py (next to this file unless a path is given) as a module."""
    path = (path or Path(__file__).resolve().parent / COMPANION_NAME).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"{COMPANION_NAME} was not found at {path}")
    spec = importlib.util.spec_from_file_location("refragmented_companion", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while the file runs
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return module


# --- Settings model (no Tk here, so it can be tested without a display) ---

SLIDER_LABELS = {"sensitivity": "Mouse sensitivity", "scroll_step": "Scroll speed",
                 "game_camera_speed": "Game camera speed"}


def slider_ranges(rf) -> dict[str, tuple[float, float, float, float, float, float]]:
    """key -> (slider min, slider max, typed min, typed max, step, default), from the companion's limits."""
    low, high = rf.GAME_CAMERA_SPEED_RANGE
    return {
        # Typed values may go past the slider, up to the command line's own limit.
        "sensitivity": (0.1, 10.0, 0.01, rf.MAX_SENSITIVITY, 0.05, rf.DEFAULT_SENSITIVITY),
        "scroll_step": (rf.MIN_SCROLL_STEP, rf.MAX_SCROLL_STEP, 0.01, rf.MAX_SCROLL_STEP, 0.05,
                        rf.DEFAULT_SCROLL_STEP),
        "game_camera_speed": (low, high, low, high, 0.05, 1.0),
    }


def values_from_config(rf, saved: dict) -> dict:
    """The window's values for a loaded config.json (load_saved_config output)."""
    runner = saved.get("runner")
    if not runner or runner.lower() == "auto":
        runner_choice = "auto"
    elif runner.lower() in ("wine", "proton"):
        runner_choice = runner.lower()
    else:
        runner_choice = runner
    if runner and runner.lower() == "proton" and saved.get("proton_path"):
        runner_choice = saved["proton_path"]  # the earlier format: kind plus a Proton build folder
    speed = saved.get("game_camera_speed")
    return {
        "sensitivity": saved.get("sensitivity", rf.DEFAULT_SENSITIVITY),
        "scroll_step": saved.get("scroll_step", rf.DEFAULT_SCROLL_STEP),
        "invert_y": saved.get("invert_y", False),
        "scroll_zoom": saved.get("scroll_zoom", False),
        "camera_keys": saved.get("camera_keys", "hold"),
        "camera_feel": saved.get("camera_feel", "follow"),
        "block_real_keys": saved.get("block_real_keys", "off"),
        "backend": saved.get("backend", "auto"),
        "title": saved.get("title", ""),
        "game_speed_enabled": speed is not None,
        "game_camera_speed": speed if speed is not None else 1.0,
        "runner": runner_choice,
        "wine_prefix": saved.get("wine_prefix", ""),
        "install_dir": saved.get("install_dir", ""),
        "steam_path": saved.get("steam_path", ""),
        "bindings": rf.load_bindings(saved.get("bindings")),
        "logs": saved.get("logs", True),
        "launch_with": saved.get("launch_with", "official"),
        "chaosgate_dir": saved.get("chaosgate_dir", ""),
        "x11_input": saved.get("x11_input", True),
        "wayland_input": saved.get("wayland_input", True),
        "update_repo": saved.get("update_repo", ""),
        "auto_update": saved.get("auto_update", True),
    }


class ValidationError(ValueError):
    pass


def check_number(rf, key: str, value) -> float:
    _smin, _smax, low, high, _step, _default = slider_ranges(rf)[key]
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{SLIDER_LABELS[key]}: '{value}' is not a number") from None
    if not (low <= number <= high):
        raise ValidationError(f"{SLIDER_LABELS[key]} must be between {low:g} and {high:g}")
    return round(number, 2)


def config_changes(rf, values: dict) -> dict:
    """The config.json keys for these values (None removes a key). Raises ValidationError."""
    changes: dict = {
        "sensitivity": check_number(rf, "sensitivity", values["sensitivity"]),
        "scroll_step": check_number(rf, "scroll_step", values["scroll_step"]),
        "invert_y": bool(values["invert_y"]),
        "scroll_zoom": bool(values["scroll_zoom"]),
        "game_camera_speed": (check_number(rf, "game_camera_speed", values["game_camera_speed"])
                              if values["game_speed_enabled"] else None),
    }
    for key, allowed in (("camera_keys", rf.CAMERA_KEY_MODES), ("camera_feel", rf.CAMERA_FEELS),
                         ("block_real_keys", rf.BLOCK_MODES), ("backend", ("auto", "x11", "evdev"))):
        if values[key] not in allowed:
            raise ValidationError(f"{key}: choose one of {', '.join(allowed)}")
        changes[key] = values[key]
    changes["title"] = values["title"].strip() or None
    changes["logs"] = None if values.get("logs", True) else False  # only "off" is stored
    for key in ("wine_prefix", "install_dir", "steam_path", "chaosgate_dir"):
        text = str(values.get(key, "")).strip()
        changes[key] = str(Path(text).expanduser().absolute()) if text else None
    launch_with = values.get("launch_with", "official")
    if launch_with not in rf.LAUNCH_WITH:
        raise ValidationError(f"launch_with: choose one of {', '.join(rf.LAUNCH_WITH)}")
    changes["launch_with"] = None if launch_with == "official" else launch_with
    for key in ("x11_input", "wayland_input", "auto_update"):
        changes[key] = None if values.get(key, True) else False  # only "off" is stored
    repo = str(values.get("update_repo", "")).strip()
    if repo and not rf.UPDATE_REPO_RE.fullmatch(repo):
        raise ValidationError("Update repository: use OWNER/NAME, as in github.com/OWNER/NAME")
    changes["update_repo"] = repo or None

    runner = str(values["runner"]).strip()
    for key in ("runner", "runner_name", "runner_kind", "proton_path"):
        changes[key] = None
    if runner in ("wine", "proton"):
        changes["runner"] = runner
    elif runner and runner != "auto":
        steam = Path(changes["steam_path"]) if changes["steam_path"] else None
        try:
            found = rf.runner_from_path(Path(runner), steam)
        except rf.ToolError as exc:
            raise ValidationError(f"Runner: {exc}") from None
        changes["runner"] = str(found.executable)
        changes["runner_name"] = found.name
        changes["runner_kind"] = found.kind
        changes["proton_path"] = str(found.executable.parent) if found.kind == "proton" else None
    try:
        rf.check_binding_conflicts(values["bindings"])
        for action, names in values["bindings"].items():
            rf.parse_binding_inputs(action, list(names) or ["none"])
    except rf.BindingError as exc:
        raise ValidationError(f"Key bindings: {exc}") from None
    return changes


def save_values(rf, values: dict) -> dict:
    """Write the values to config.json with the companion's own functions. Returns the changes."""
    changes = config_changes(rf, values)
    if not rf.update_saved_settings(changes):
        raise ValidationError(f"could not write {rf.CONFIG_PATH} (see the terminal for the reason)")
    rf.save_bindings(values["bindings"])
    return changes


def cli_args_for(values: dict, include_paths: bool = True) -> list[str]:
    """Command-line options with the same effect as these values (for --save-only, --check-only, ...)."""
    args = ["--sensitivity", f"{float(values['sensitivity']):g}",
            "--scroll-step", f"{float(values['scroll_step']):g}",
            "--invert-y" if values["invert_y"] else "--no-invert-y",
            "--scroll-zoom" if values["scroll_zoom"] else "--no-scroll-zoom",
            "--camera-keys", values["camera_keys"], "--camera-feel", values["camera_feel"],
            "--block-real-keys", values["block_real_keys"], "--backend", values["backend"],
            "--game-camera-speed",
            f"{float(values['game_camera_speed']):g}" if values["game_speed_enabled"] else "off"]
    args.append("--logs" if values.get("logs", True) else "--no-logs")
    args += ["--launch-with", values.get("launch_with", "official")]
    for key in ("x11_input", "wayland_input", "auto_update"):
        flag = key.replace("_", "-")
        args.append(f"--{flag}" if values.get(key, True) else f"--no-{flag}")
    if str(values.get("update_repo", "")).strip():
        args += ["--update-repo", str(values["update_repo"]).strip()]
    if values["title"].strip():
        args += ["--title", values["title"].strip()]
    if include_paths:
        for key in ("wine_prefix", "install_dir", "steam_path", "chaosgate_dir"):
            if str(values.get(key, "")).strip():
                args += ["--" + key.replace("_", "-"), str(values[key]).strip()]
        if values["runner"] not in ("", "auto"):
            args += ["--runner", str(values["runner"])]
    return args


def bind_args_for(rf, bindings: dict) -> list[str]:
    """--bind options for the changed actions, or --reset-bindings when nothing differs."""
    changed = [a for a in rf.ACTIONS if tuple(bindings[a]) != rf.DEFAULT_BINDINGS[a]]
    if not changed:
        return ["--reset-bindings"]
    out: list[str] = []
    for action in changed:
        out += ["--bind", f"{action}={','.join(bindings[action]) or 'none'}"]
    return out


def equivalent_commands(rf, values: dict) -> list[str]:
    base = f"python3 {COMPANION_NAME}"
    return [f"{base} --save-only {shlex.join(cli_args_for(values))}",
            f"{base} {shlex.join(bind_args_for(rf, values['bindings']))}"]


def comparable(values: dict) -> dict:
    out = dict(values)
    out["bindings"] = {k: tuple(v) for k, v in values["bindings"].items()}
    for key in ("sensitivity", "scroll_step", "game_camera_speed"):
        try:
            out[key] = round(float(values[key]), 2)
        except (TypeError, ValueError):
            pass
    return out


# Tk key names (X11 keysyms) and mouse buttons -> the companion's input names.
def tk_input_names(rf) -> tuple[dict[str, str], dict[int, str]]:
    keys: dict[str, str] = {}
    buttons: dict[int, str] = {}
    for name, (x11, _code) in rf.INPUTS.items():
        if isinstance(x11, tuple):
            buttons[x11[1]] = name
        else:
            keys[x11] = name
    return keys, buttons


def input_for_key(rf, keysym: str) -> tuple[str | None, str]:
    """(input name or None, message) for a key pressed in the key capture window."""
    keys, _buttons = tk_input_names(rf)
    if keysym in ("Shift_L", "Shift_R", "Control_L", "Control_R"):
        return None, "Shift and Ctrl change the scroll speed together with F9, so they can't be bound."
    if keysym in ("Escape", "Print"):
        return None, f"{keysym} is never bound."
    name = keys.get(keysym) or (keys.get(keysym.lower()) if len(keysym) == 1 else None)
    if name is None:
        if keysym.startswith("KP_"):
            return None, f"'{keysym}' isn't available; turn Num Lock on for the keypad digits."
        return None, f"'{keysym}' isn't one of the keys the helper can read. Pick from the list instead."
    if name in rf.RESERVED_KEYS:
        return None, f"'{name.upper() if len(name) == 1 else name}' is used by the game itself and can't be bound."
    return name, ""


def find_terminal() -> list[str] | None:
    """A terminal emulator command prefix that runs the arguments after it, or None."""
    for prefix in (["konsole", "-e"], ["gnome-terminal", "--"], ["kgx", "--"], ["xfce4-terminal", "-x"],
                   ["mate-terminal", "-x"], ["kitty"], ["alacritty", "-e"], ["foot"],
                   ["wezterm", "start", "--"], ["xterm", "-e"], ["x-terminal-emulator", "-e"]):
        if shutil.which(prefix[0]):
            return prefix
    return None


def in_terminal(terminal: list[str], command: list[str]) -> list[str]:
    """The command in a terminal window that closes by itself when it succeeds (after a moment, to see it finish) and
    stays open on an error until Enter, so the error can be read."""
    script = (f"{shlex.join(command)}; status=$?; echo; "
              "if [ $status -eq 0 ]; then echo \"Finished. This window closes by itself.\"; sleep 2; "
              "else echo \"Failed (exit status $status). Press Enter to close this window.\"; read -r _; fi; "
              "exit $status")
    return terminal + ["bash", "-c", script]


# --- The window ---

DARK = {
    "bg": "#12141c", "panel": "#191c27", "card_solid": "#202432", "line": "#2c3142",
    "text": "#e7e9f0", "muted": "#9aa1b6", "accent": "#4fd1c5", "accent_dark": "#2a8f87", "accent_hover": "#6fe0d6",
    "accent_fg": "#0b1416", "accent2": "#8b7cf6", "ok": "#5fd38d", "warn": "#f2b84b", "error": "#f0616d",
    "info": "#7f88a3", "field": "#151822", "chip": "#2b3145", "chip_hover": "#363d56", "knob": "#ffffff",
    "danger_bg": "#4a2530", "danger_fg": "#ffd7dc", "danger_hover": "#5e2b37", "danger_press": "#7a2a38",
    "select_fg": "#ffffff",
}
LIGHT = {
    "bg": "#f3f4f8", "panel": "#e6e9f0", "card_solid": "#ffffff", "line": "#d3d8e2",
    "text": "#1b1f2c", "muted": "#596075", "accent": "#0f8f86", "accent_dark": "#0b6f68", "accent_hover": "#12a59b",
    "accent_fg": "#ffffff", "accent2": "#6a5ae0", "ok": "#1d8a4b", "warn": "#a8660f", "error": "#c9303e",
    "info": "#737a90", "field": "#eef0f5", "chip": "#e2e6ee", "chip_hover": "#d3d8e3", "knob": "#ffffff",
    "danger_bg": "#fbe3e6", "danger_fg": "#9b1c2b", "danger_hover": "#f6cdd3", "danger_press": "#efb3bc",
    "select_fg": "#ffffff",
}
COLORS = dict(DARK)
THEMES = ("system", "light", "dark")


def _run_quiet(cmd: list[str], timeout: float = 3) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def portal_color_scheme(run=_run_quiet) -> int | None:
    """The desktop's colour preference through the XDG desktop portal (GNOME, KDE Plasma, COSMIC and
    others): 1 dark, 2 light, 0 no preference, None if the portal can't be asked."""
    args = ("org.freedesktop.appearance", "color-scheme")
    out = ""
    if shutil.which("gdbus"):
        out = run(["gdbus", "call", "--session", "--timeout", "2", "--dest", "org.freedesktop.portal.Desktop",
                   "--object-path", "/org/freedesktop/portal/desktop",
                   "--method", "org.freedesktop.portal.Settings.Read", *args])
    elif shutil.which("dbus-send"):
        out = run(["dbus-send", "--session", "--print-reply=literal", "--reply-timeout=2000",
                   "--dest=org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                   "org.freedesktop.portal.Settings.Read", f"string:{args[0]}", f"string:{args[1]}"])
    match = re.search(r"uint32\s+(\d+)", out)
    return int(match.group(1)) if match else None


def kde_is_dark(home: Path) -> bool | None:
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "kdeglobals"
    try:
        text = config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    section = ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line
        elif section == "[Colors:Window]" and line.startswith("BackgroundNormal="):
            try:
                r, g, b = (int(x) for x in line.split("=", 1)[1].split(",")[:3])
            except ValueError:
                break
            return (0.299 * r + 0.587 * g + 0.114 * b) < 128
    match = next((ln for ln in text.splitlines() if ln.startswith("ColorScheme=")), "")
    return ("dark" in match.lower()) if match else None


def detect_dark_mode(env=None, home: Path | None = None, run=_run_quiet) -> bool:
    """True when the desktop prefers a dark look. Asks the desktop portal first, then reads the
    desktop's own setting (COSMIC, KDE Plasma, GNOME and GTK desktops, Xfce). Light when unknown."""
    env = os.environ if env is None else env
    home = home or Path.home()
    scheme = portal_color_scheme(run)
    if scheme in (1, 2):
        return scheme == 1
    desktop = env.get("XDG_CURRENT_DESKTOP", "").lower()
    config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    if "cosmic" in desktop or (config / "cosmic/com.system76.CosmicTheme.Mode/v1/is_dark").is_file():
        try:
            return (config / "cosmic/com.system76.CosmicTheme.Mode/v1/is_dark").read_text().strip() == "true"
        except OSError:
            pass
    if "kde" in desktop or "plasma" in desktop:
        dark = kde_is_dark(home)
        if dark is not None:
            return dark
    gtk_theme = env.get("GTK_THEME", "").lower()
    if gtk_theme:
        return "dark" in gtk_theme
    if shutil.which("gsettings"):
        scheme_text = run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]).lower()
        if "prefer-dark" in scheme_text:
            return True
        if "prefer-light" in scheme_text:
            return False
        theme = run(["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"]).lower()
        if theme.strip():
            return "dark" in theme
    if "xfce" in desktop and shutil.which("xfconf-query"):
        return "dark" in run(["xfconf-query", "-c", "xsettings", "-p", "/Net/ThemeName"]).lower()
    dark = kde_is_dark(home)  # Plasma's file can be the only hint under some sessions
    return bool(dark)


def palette_for(theme: str) -> dict:
    if theme == "dark":
        return dict(DARK)
    if theme == "light":
        return dict(LIGHT)
    return dict(DARK if detect_dark_mode() else LIGHT)


# --- The game's settings.xml and ChaosGate (model, no Tk) ---


def game_widget_text(rf, option, stored: str) -> str:
    """What a game-setting widget shows for a stored value: a choice's label, a colour as #RRGGBB, ..."""
    if option.kind == "color":
        try:
            return f"#{int(stored):06X}"
        except ValueError:
            return stored
    for value, label in option.choices:
        if value == stored:
            return label
    if option.kind == "bool":
        return "true" if str(stored).lower() == "true" else "false"
    return stored


def game_widget_value(rf, option, text: str) -> str:
    """The value to write for what a widget holds: a choice label back to its value; typed numbers as they are."""
    text = str(text).strip()
    for value, label in option.choices:
        if text == label:
            return value
    return text


def game_settings_wanted(rf, options, initial: dict, texts: dict) -> dict:
    """{key: value} for the widgets that differ from what was loaded (initial and texts are widget texts)."""
    return {o.key: game_widget_value(rf, o, texts[o.key]) for o in options
            if o.key in texts and str(texts[o.key]).strip() != str(initial.get(o.key, "")).strip()}


def screen_size(run=_run_quiet) -> str | None:
    """The primary monitor's size as WxH from xrandr, or None."""
    out = run(["xrandr", "--current"])
    match = re.search(r" connected primary (\d+)x(\d+)", out) or re.search(r" connected (\d+)x(\d+)", out)
    return f"{match.group(1)}x{match.group(2)}" if match else None


CONTROLS_TAB, KEYS_TAB = "  Controls  ", "  Keys  "
MOD_INPUT_NOTICE = "mod-input"  # the one-time note that Mouse Look & Buttons makes the companion's input unneeded
SERVER_REFRESH_MS = 600_000  # the Home tab checks the game server again this often (and once at start)
WORKER_REFRESH_MS = 60_000   # ...and whether the worker still needs a reinstall


def worker_notice(rf, backend: str, by_mod: bool = False, wayland_input: bool = True) -> tuple[str, str]:
    """(warning, button text) for the Home tab when the Wayland worker needs (re)installing, else ("", "").
    While Xero's Mouse Look & Buttons does the input in game (by_mod) the worker isn't needed: then only an
    installed worker is mentioned, with a button to remove it. With the Wayland bindings off (wayland_input) a
    missing worker isn't mentioned either."""
    if by_mod:
        if rf.is_wayland_worker_installed():
            return ("Mouse Look & Buttons does the keys and mouse inside the game, so the Wayland input worker is no "
                    "longer needed. Removing it asks for your password in a terminal.", "Remove worker")
        return "", ""
    installed = rf.installed_worker_version()
    if installed is not None and installed != rf.WORKER_VERSION:
        return (f"The Wayland input worker is version {installed}, and this companion needs {rf.WORKER_VERSION}. "
                "Reinstall it once; it asks for your password in a terminal.", "Reinstall worker")
    if installed is None and rf.resolve_backend(backend) == "evdev" and wayland_input:
        return ("On Wayland, mouse look and the helper's keys need the input worker, which isn't installed. "
                "Installing asks for your password in a terminal. Or start without Wayland input handling: "
                "Turn off saves that for future starts (Controls tab: Wayland key and mouse bindings).",
                "Install worker")
    return "", ""


def home_status_texts(rf, info, up) -> tuple[tuple[str, str, str], tuple[str, str, str]]:
    """The Home tab's client and server lines: (headline, label style, note) for each."""
    version = info.version or "Unknown version"
    style = {"current": "Ok.TLabel", "changed": "Warn.TLabel", "update-pending": "Warn.TLabel",
             "missing": "Bad.TLabel"}.get(info.state, "Big.TLabel")
    note = rf.CLIENT_STATE_TEXT[info.state].capitalize() + "."
    if info.recorded_version and info.file_version and info.recorded_version != info.file_version:
        note += f" The official launcher installed {info.recorded_version}."
    if info.state == "missing":
        version = "Not installed"
        note = "The game's client isn't in the game folder. Run the official launcher once to install it."
    elif info.problem:
        note += f" ({info.problem})"
    if not info.endpoint:
        server = ("Unknown", "Big.TLabel", "No server is recorded yet: run the official launcher once.")
    elif up is None:
        server = ("Unknown", "Big.TLabel", "The address in launcher.json isn't usable.")
    elif up:
        server = ("Online", "Ok.TLabel", "The server answers. Logins can still be closed during maintenance.")
    else:
        server = ("Not answering", "Bad.TLabel", "Down, in maintenance, or your network blocks it.")
    return (version, style, note), server


TK_TO_VK_NAMES = {"Prior": "Page Up", "Next": "Page Down", "Scroll_Lock": "Scroll Lock", "Caps_Lock": "Caps Lock",
                  "grave": "` (backtick)", "minus": "- (minus)", "equal": "= (equals)", "bracketleft": "[",
                  "bracketright": "]", "backslash": "\\", "semicolon": "; (semicolon)", "apostrophe": "' (quote)",
                  "comma": ", (comma)", "period": ". (period)", "slash": "/ (slash)", "Left": "Left arrow",
                  "Up": "Up arrow", "Right": "Right arrow", "Down": "Down arrow", "KP_Multiply": "Numpad *",
                  "KP_Add": "Numpad +", "KP_Subtract": "Numpad -", "KP_Decimal": "Numpad .", "KP_Divide": "Numpad /"}
_VK_FROM_TK: dict[str, int] = {}


def tk_key_to_vk(keysym: str, rf=None) -> int | None:
    """The Windows virtual-key code for a Tk key name (X11 keysym), or None if it has none."""
    from_rf = rf or _RF.get("rf")
    if from_rf is None:
        return None
    names = {**from_rf.OVERLAY_KEYS, **{n: k for k, n in from_rf.OVERLAY_KEYS_BLOCKED.items()}}
    if len(keysym) == 1 and keysym.isalnum():
        return names.get(keysym.upper())
    if keysym.startswith("KP_") and keysym[3:].isdigit():
        return names.get(f"Numpad {keysym[3:]}")
    return names.get(TK_TO_VK_NAMES.get(keysym, keysym))


_RF: dict = {}


# Symbols the window uses, and plain stand-ins for a Tk built without Xft (core X fonts have
# none of these, and Tk would draw them as "\u2713").
PLAIN_GLYPHS = str.maketrans({
    "\u2714": "OK", "\u2713": "OK", "\u2716": "x", "\u26a0": "!", "\u25cf": "*", "\u25cb": "o",
    "\u21ba": "<-", "\u25b2": "^", "\u25b4": "^", "\u25be": "v", "\u25b6": ">", "\u2139": "i",
    "\u2022": "-", "\u2026": "...", "\u2014": "-", "\u2600": "", "\u263e": "", "\u2328": "",
    "\u2699": "", "\U0001f5b1": "", "\U0001f3ae": "",
})


def plain_glyphs_if_needed(tk, root) -> bool:
    """Swap symbols for plain text when this Tk draws with core X fonts (no Xft)."""
    try:
        if root.tk.call("tk", "windowingsystem") != "x11":
            return False
        try:
            if str(root.tk.call("::tk::pkgconfig", "get", "fontsystem")) == "xft":
                return False
        except tk.TclError:
            pass  # Tk builds without ::tk::pkgconfig are core-font builds
    except tk.TclError:
        return False

    def plain(value):
        if not isinstance(value, str):
            return value
        swapped = value.translate(PLAIN_GLYPHS)
        return swapped.strip() if swapped != value else value

    options = tk.Misc._options

    def plain_options(self, cnf, kw=None):
        out = options(self, cnf, kw)
        return tuple(plain(v) for v in out)

    variable_set = tk.Variable.set
    tk.Misc._options = plain_options
    tk.Variable.set = lambda self, value: variable_set(self, plain(value))
    return True


def run_gui(rf, companion: Path, theme: str | None = None) -> int:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import filedialog, ttk

    c = COLORS
    ranges = slider_ranges(rf)
    _RF["rf"] = rf

    class ToggleSwitch(tk.Canvas):
        """A pill-shaped on/off switch bound to a BooleanVar."""

        def __init__(self, parent, variable: tk.BooleanVar, command=None):
            super().__init__(parent, width=48, height=26, highlightthickness=0, bd=0, bg=c["card_solid"],
                             cursor="hand2", takefocus=1)
            self.variable, self.command = variable, command
            self.bind("<Button-1>", self.toggle)
            self.bind("<space>", self.toggle)
            self.bind("<Return>", self.toggle)
            self.bind("<FocusIn>", lambda _e: self.draw())
            self.bind("<FocusOut>", lambda _e: self.draw())
            variable.trace_add("write", lambda *_: self.draw())
            self.draw()

        def toggle(self, _event=None):
            if str(self.cget("state")) == "disabled":
                return
            self.variable.set(not self.variable.get())
            if self.command:
                self.command()

        def draw(self):
            self.delete("all")
            on = bool(self.variable.get())
            track = c["accent"] if on else c["line"]
            if self.focus_get() is self:
                self.create_oval(0, 0, 26, 26, fill=c["accent2"], outline="")
                self.create_oval(22, 0, 48, 26, fill=c["accent2"], outline="")
                self.create_rectangle(13, 0, 35, 26, fill=c["accent2"], outline="")
            self.create_oval(2, 2, 24, 24, fill=track, outline="")
            self.create_oval(24, 2, 46, 24, fill=track, outline="")
            self.create_rectangle(13, 2, 35, 24, fill=track, outline="")
            x = 26 if on else 4
            self.create_oval(x, 4, x + 18, 22, fill=c["knob"] if on else c["muted"], outline="")

    class ScrollFrame(ttk.Frame):
        """A vertically scrolling area (for small screens such as the Steam Deck's 1280x800)."""

        def __init__(self, parent):
            super().__init__(parent, style="Bg.TFrame")
            self.canvas = tk.Canvas(self, bg=c["bg"], highlightthickness=0, bd=0)
            bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
            self.inner = ttk.Frame(self.canvas, style="Bg.TFrame", padding=(18, 14, 18, 18))
            self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
            self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
            self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.window, width=e.width), add="+")
            self.canvas.configure(yscrollcommand=bar.set)
            self.canvas.pack(side="left", fill="both", expand=True)
            bar.pack(side="right", fill="y")
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.bind_all(seq, self._wheel, add="+")

        def _wheel(self, event):
            try:
                if not self.winfo_exists() or not self.winfo_viewable():
                    return
            except tk.TclError:
                return
            widget = event.widget
            while widget is not None:
                if widget is self:
                    break
                widget = getattr(widget, "master", None)
            else:
                return
            if self.canvas.yview() == (0.0, 1.0):
                return
            step = -1 if getattr(event, "num", 0) == 4 or getattr(event, "delta", 0) > 0 else 1
            self.canvas.yview_scroll(step * 2, "units")

    class Tooltip:
        """Help that pops up when the mouse rests on a widget (or any widget inside it)."""

        def __init__(self, widget, text):
            self.widget, self.text, self.tip, self.job = widget, text, None, None
            self.attach(widget)

        def attach(self, widget):
            widget.bind("<Enter>", self.schedule, add="+")
            widget.bind("<Leave>", self.leave, add="+")
            widget.bind("<ButtonPress>", self.hide, add="+")
            for child in widget.winfo_children():
                if not isinstance(child, tk.Toplevel):
                    self.attach(child)

        def schedule(self, _event=None):
            if self.job is None and self.tip is None:
                self.job = self.widget.after(550, self.show)

        def leave(self, _event=None):
            try:
                x, y = self.widget.winfo_pointerxy()
                inside = self.widget.winfo_containing(x, y)
            except (tk.TclError, KeyError):
                inside = None
            while inside is not None and inside is not self.widget:
                inside = getattr(inside, "master", None)
            if inside is None:
                self.hide()

        def show(self):
            self.job = None
            text = self.text() if callable(self.text) else self.text
            if not text:
                return
            try:
                x = self.widget.winfo_pointerx() + 16
                y = self.widget.winfo_pointery() + 18
            except tk.TclError:
                return
            self.tip = tk.Toplevel(self.widget, bg=c["line"], padx=1, pady=1)
            self.tip.wm_overrideredirect(True)
            tk.Label(self.tip, text=text, bg=c["panel"], fg=c["text"], justify="left", wraplength=440,
                     padx=10, pady=7, font=("TkDefaultFont", 10)).pack()
            self.tip.update_idletasks()
            screen_w = self.widget.winfo_screenwidth()
            x = min(x, screen_w - self.tip.winfo_reqwidth() - 8)
            self.tip.wm_geometry(f"+{max(0, x)}+{y}")

        def hide(self, _event=None):
            if self.job is not None:
                with contextlib.suppress(tk.TclError):
                    self.widget.after_cancel(self.job)
                self.job = None
            if self.tip is not None:
                with contextlib.suppress(tk.TclError):
                    self.tip.destroy()
                self.tip = None

    class App:
        def __init__(self, root: tk.Tk):
            self.root = root
            self.proc: subprocess.Popen | None = None
            self.output: queue.Queue = queue.Queue()
            self.tail: tuple[Path, int] | None = None
            self.runners = []
            self.loading = False
            saved_theme = rf.load_saved_config().get("gui_theme", "system")
            self.theme = tk.StringVar(value=theme or saved_theme)
            c.clear()
            c.update(palette_for(self.theme.get()))
            self.setup_style()
            root.title("ReFragmented Companion Settings")
            self.home_result = None  # (ClientInfo, server reachable) from the last check, kept across themes
            self.home_checking = False
            self.home_checked_at = ""  # local time of the last server check
            self.passwordless = None   # whether sudo starts the worker without a password (None: not known yet)
            self.resolved: dict = {}   # resolve_paths_quietly answers for this run, by arguments (see resolve)
            self.gs_loaded = False     # the Game settings tab is filled when first shown
            root.configure(bg=c["bg"])
            width = min(1240, max(900, root.winfo_screenwidth() - 40))
            height = min(860, max(600, root.winfo_screenheight() - 70))
            root.geometry(f"{width}x{height}")
            root.minsize(860, 560)
            self.vars: dict[str, tk.Variable] = {}
            self.sliders: dict[str, ttk.Frame] = {}
            self.detected: dict[str, str] = {}       # folders found automatically, shown greyed in empty fields
            self.path_refreshers: dict[str, object] = {}
            self.bindings: dict[str, tuple[str, ...]] = {}
            self.build()
            self.reload(initial=True)
            root.protocol("WM_DELETE_WINDOW", self.close)
            root.after(80, self.pump_output)

        # Look and feel
        def setup_style(self):
            families = set(tkfont.families())
            family = next((f for f in ("Noto Sans", "Cantarell", "Inter", "Ubuntu", "DejaVu Sans") if f in families),
                          None)
            for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
                font = tkfont.nametofont(name)
                font.configure(size=11, **({"family": family} if family else {}))
            base = tkfont.nametofont("TkDefaultFont").actual()
            self.f_title = tkfont.Font(family=base["family"], size=14, weight="bold")
            self.f_head = tkfont.Font(family=base["family"], size=13, weight="bold")
            self.f_bold = tkfont.Font(family=base["family"], size=11, weight="bold")
            self.f_small = tkfont.Font(family=base["family"], size=10)
            self.f_value = tkfont.Font(family=base["family"], size=12, weight="bold")
            mono = "DejaVu Sans Mono" if "DejaVu Sans Mono" in families else "TkFixedFont"
            self.f_mono = tkfont.Font(family=mono, size=10) if mono != "TkFixedFont" else tkfont.nametofont(mono)

            s = ttk.Style(self.root)
            s.theme_use("clam")
            s.configure(".", background=c["bg"], foreground=c["text"], fieldbackground=c["field"],
                        bordercolor=c["line"], lightcolor=c["line"], darkcolor=c["line"], troughcolor=c["field"],
                        focuscolor=c["accent2"], selectbackground=c["accent_dark"], selectforeground=c["select_fg"],
                        insertcolor=c["text"], arrowcolor=c["text"])
            s.configure("Bg.TFrame", background=c["bg"])
            s.configure("Header.TFrame", background=c["panel"])
            s.configure("Card.TFrame", background=c["card_solid"], relief="flat")
            s.configure("TLabel", background=c["bg"], foreground=c["text"])
            s.configure("Header.TLabel", background=c["panel"], foreground=c["text"], font=self.f_title)
            s.configure("Sub.TLabel", background=c["panel"], foreground=c["muted"])
            s.configure("Card.TLabel", background=c["card_solid"], foreground=c["text"])
            s.configure("CardHead.TLabel", background=c["card_solid"], foreground=c["accent"], font=self.f_head)
            s.configure("CardBold.TLabel", background=c["card_solid"], foreground=c["text"], font=self.f_bold)
            s.configure("Muted.TLabel", background=c["card_solid"], foreground=c["muted"], font=self.f_small)
            s.configure("BgMuted.TLabel", background=c["bg"], foreground=c["muted"], font=self.f_small)
            s.configure("BgBold.TLabel", background=c["bg"], foreground=c["text"], font=self.f_bold)
            s.configure("Value.TLabel", background=c["card_solid"], foreground=c["accent"], font=self.f_value)
            s.configure("Error.TLabel", background=c["card_solid"], foreground=c["error"])
            s.configure("Status.TLabel", background=c["panel"], foreground=c["muted"])
            s.configure("Dirty.TLabel", background=c["panel"], foreground=c["warn"], font=self.f_bold)
            s.configure("Saved.TLabel", background=c["panel"], foreground=c["ok"], font=self.f_bold)
            s.configure("TNotebook", background=c["panel"], borderwidth=0, tabmargins=(14, 6, 14, 0))
            s.configure("TNotebook.Tab", background=c["panel"], foreground=c["muted"], padding=(14, 8),
                        borderwidth=0, font=self.f_bold, bordercolor=c["panel"], lightcolor=c["panel"],
                        darkcolor=c["panel"])
            s.map("TNotebook.Tab", background=[("selected", c["bg"]), ("active", c["card_solid"])],
                  bordercolor=[("selected", c["bg"]), ("!selected", c["panel"])],
                  lightcolor=[("selected", c["bg"]), ("!selected", c["panel"])],
                  darkcolor=[("selected", c["bg"]), ("!selected", c["panel"])],
                  foreground=[("selected", c["accent"]), ("active", c["text"])])
            s.configure("TButton", background=c["chip"], foreground=c["text"], padding=(14, 7), borderwidth=0,
                        focusthickness=1)
            s.map("TButton", background=[("disabled", c["card_solid"]), ("pressed", c["accent_dark"]),
                                         ("active", c["chip_hover"])],
                  foreground=[("disabled", c["info"])])
            s.configure("Accent.TButton", background=c["accent"], foreground=c["accent_fg"], font=self.f_bold)
            s.map("Accent.TButton", background=[("disabled", c["line"]), ("pressed", c["accent_dark"]),
                                                ("active", c["accent_hover"])])
            s.configure("Danger.TButton", background=c["danger_bg"], foreground=c["danger_fg"], padding=(14, 7))
            s.map("Danger.TButton", background=[("pressed", c["danger_press"]), ("active", c["danger_hover"])])
            s.configure("Chip.TButton", background=c["chip"], foreground=c["text"], padding=(10, 4))
            s.map("Chip.TButton", background=[("active", c["danger_hover"])])
            s.configure("Small.TButton", padding=(10, 4), font=self.f_small)
            s.configure("Launch.TButton", background=c["accent"], foreground=c["accent_fg"], font=self.f_head,
                        padding=(34, 14))
            s.map("Launch.TButton", background=[("disabled", c["line"]), ("pressed", c["accent_dark"]),
                                                ("active", c["accent_hover"])])
            s.configure("Big.TLabel", background=c["card_solid"], foreground=c["text"], font=self.f_head)
            s.configure("Ok.TLabel", background=c["card_solid"], foreground=c["ok"], font=self.f_head)
            s.configure("Warn.TLabel", background=c["card_solid"], foreground=c["warn"], font=self.f_head)
            s.configure("Bad.TLabel", background=c["card_solid"], foreground=c["error"], font=self.f_head)
            s.configure("Seg.TRadiobutton", background=c["field"], foreground=c["muted"], padding=(14, 6),
                        indicatorsize=0, borderwidth=0, font=self.f_bold)
            s.layout("Seg.TRadiobutton", [("Radiobutton.padding", {"sticky": "nswe", "children": [
                ("Radiobutton.label", {"sticky": "nswe"})]})])
            s.map("Seg.TRadiobutton", background=[("selected", c["accent"]), ("active", c["chip"])],
                  foreground=[("selected", c["accent_fg"]), ("active", c["text"])])
            s.configure("Card.TCheckbutton", background=c["card_solid"], foreground=c["text"],
                        indicatorbackground=c["field"], indicatorforeground=c["accent_fg"], upperbordercolor=c["line"],
                        lowerbordercolor=c["line"])
            s.map("Card.TCheckbutton", background=[("active", c["card_solid"])],
                  indicatorbackground=[("selected", c["accent"]), ("!selected", c["field"])])
            s.configure("Horizontal.TScale", background=c["accent"], troughcolor=c["field"], sliderthickness=20,
                        borderwidth=0, gripcount=0)
            s.map("Horizontal.TScale", background=[("active", c["accent_hover"]), ("disabled", c["line"])])
            s.configure("TEntry", fieldbackground=c["field"], foreground=c["text"], padding=6)
            s.configure("Auto.TEntry", fieldbackground=c["field"], foreground=c["info"], padding=6)
            for pattern, value in (("*Toplevel.background", c["card_solid"]), ("*Canvas.background", c["field"]),
                                   ("*Listbox.background", c["field"]), ("*Listbox.foreground", c["text"]),
                                   ("*Menu.background", c["panel"]), ("*Menu.foreground", c["text"]),
                                   ("*Menu.activeBackground", c["chip"]), ("*Text.background", c["field"]),
                                   ("*Text.foreground", c["text"])):
                self.root.option_add(pattern, value)
            s.configure("TSpinbox", fieldbackground=c["field"], foreground=c["text"], padding=4, arrowsize=14)
            s.configure("TCombobox", fieldbackground=c["field"], foreground=c["text"], padding=5,
                        background=c["chip"])
            s.map("TCombobox", fieldbackground=[("readonly", c["field"])], foreground=[("readonly", c["text"])],
                  selectbackground=[("readonly", c["field"])])
            self.root.option_add("*TCombobox*Listbox.background", c["field"])
            self.root.option_add("*TCombobox*Listbox.foreground", c["text"])
            self.root.option_add("*TCombobox*Listbox.selectBackground", c["accent_dark"])
            self.root.option_add("*TCombobox*Listbox.font", tkfont.nametofont("TkDefaultFont"))
            s.configure("Treeview", background=c["card_solid"], fieldbackground=c["card_solid"],
                        foreground=c["text"], rowheight=28, borderwidth=0)
            s.configure("Treeview.Heading", background=c["panel"], foreground=c["muted"], font=self.f_bold,
                        borderwidth=0, padding=6)
            s.map("Treeview", background=[("selected", c["chip"])])
            s.configure("Vertical.TScrollbar", background=c["chip"], troughcolor=c["bg"], borderwidth=0,
                        arrowcolor=c["muted"], bordercolor=c["bg"], lightcolor=c["chip"], darkcolor=c["chip"],
                        gripcount=0, arrowsize=14)
            s.map("Vertical.TScrollbar", background=[("active", c["chip_hover"])])

        # Hover help and themed popups
        def tip(self, widget, text):
            """Hover help for widget; text may be a function, read each time it shows."""
            Tooltip(widget, text)
            return widget

        def option_tip(self, key: str, title: str, help_text: str) -> str:
            cli = OPTION_CLI.get(key)
            return f"{title}\n\n{help_text}" + (f"\n\nCommand line: {cli}" if cli else "")

        def popup(self, title: str) -> tuple[tk.Toplevel, ttk.Frame]:
            """A dialog window in the window's own colours, in front of it."""
            win = tk.Toplevel(self.root, bg=c["card_solid"])
            win.title(title)
            win.transient(self.root)
            win.resizable(False, False)
            body = ttk.Frame(win, style="Card.TFrame", padding=(22, 18, 22, 16))
            body.pack(fill="both", expand=True)
            return win, body

        def show_popup(self, win: tk.Toplevel):
            win.update_idletasks()
            x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - win.winfo_reqwidth()) // 2)
            y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - win.winfo_reqheight()) // 3)
            win.geometry(f"+{x}+{y}")
            with contextlib.suppress(tk.TclError):
                win.grab_set()
            win.focus_set()
            self.root.wait_window(win)

        def message(self, title: str, text: str, kind: str = "info", buttons=(("OK", True),), default=True):
            win, body = self.popup(title)
            answer = {"value": None}
            icon = {"info": ("ℹ", c["accent"]), "error": ("✖", c["error"]), "ask": ("?", c["accent"]),
                    "warn": ("▲", c["warn"])}[kind]
            top = ttk.Frame(body, style="Card.TFrame")
            top.pack(fill="x")
            tk.Label(top, text=icon[0], bg=c["card_solid"], fg=icon[1], font=self.f_title).pack(side="left",
                                                                                              anchor="n")
            msg = ttk.Label(top, text=text, style="Card.TLabel", wraplength=460, justify="left")
            msg.pack(side="left", padx=(12, 0))
            line = ttk.Frame(body, style="Card.TFrame")
            line.pack(fill="x", pady=(16, 0))

            def close(value):
                answer["value"] = value
                win.destroy()
            for i, (label, value) in enumerate(reversed(buttons)):
                b = ttk.Button(line, text=label, command=lambda v=value: close(v),
                               style="Accent.TButton" if value == default else "TButton")
                b.pack(side="right", padx=(8, 0))
                if value == default:
                    win.bind("<Return>", lambda _e, v=value: close(v))
            win.bind("<Escape>", lambda _e: close(buttons[-1][1] if len(buttons) > 1 else buttons[0][1]))
            win.protocol("WM_DELETE_WINDOW", lambda: close(buttons[-1][1] if len(buttons) > 1 else buttons[0][1]))
            self.show_popup(win)
            return answer["value"]

        def info(self, title: str, text: str, **_kw):
            self.message(title, text, "info")

        def error(self, title: str, text: str, **_kw):
            self.message(title, text, "error")

        def ask_save(self, title: str, text: str, **_kw):
            """True: save, False: don't save, None: cancel."""
            return self.message(title, text, "ask", (("Save", True), ("Don't save", False), ("Cancel", None)),
                                default=True)

        def ask(self, title: str, text: str, **_kw) -> bool:
            return bool(self.message(title, text, "ask", (("Yes", True), ("No", False)), default=True))

        def pick_color(self, initial: str, title: str) -> str | None:
            """A colour chooser in the window's colours: sliders, a hex field and preset swatches."""
            win, body = self.popup(title)
            start = initial if re.fullmatch(r"#[0-9a-fA-F]{6}", initial or "") else "#FFFFFF"
            rgb = [tk.IntVar(value=int(start[i:i + 2], 16)) for i in (1, 3, 5)]
            hex_var = tk.StringVar(value=start.upper())
            result = {"value": None}
            preview = tk.Label(body, width=28, height=3, bg=start, relief="flat")
            preview.pack(fill="x")
            guard = {"busy": False}

            def from_sliders(*_):
                if guard["busy"]:
                    return
                guard["busy"] = True
                value = "#" + "".join(f"{max(0, min(255, int(v.get()))):02X}" for v in rgb)
                hex_var.set(value)
                preview.configure(bg=value)
                guard["busy"] = False

            def from_hex(*_):
                if guard["busy"]:
                    return
                text = hex_var.get().strip()
                if re.fullmatch(r"#?[0-9a-fA-F]{6}", text):
                    text = "#" + text.lstrip("#")
                    guard["busy"] = True
                    for i, v in enumerate(rgb):
                        v.set(int(text[1 + 2 * i:3 + 2 * i], 16))
                    preview.configure(bg=text)
                    guard["busy"] = False
            for label, var in zip(("Red", "Green", "Blue"), rgb):
                row = ttk.Frame(body, style="Card.TFrame")
                row.pack(fill="x", pady=(8, 0))
                ttk.Label(row, text=label, style="CardBold.TLabel", width=6).pack(side="left")
                ttk.Scale(row, from_=0, to=255, variable=var, orient="horizontal",
                          command=lambda _v, x=var: x.set(int(float(_v)))).pack(side="left", fill="x", expand=True,
                                                                                padx=8)
                ttk.Label(row, textvariable=var, style="Card.TLabel", width=4, anchor="e").pack(side="left")
                var.trace_add("write", from_sliders)
            row = ttk.Frame(body, style="Card.TFrame")
            row.pack(fill="x", pady=(10, 0))
            ttk.Label(row, text="Hex", style="CardBold.TLabel", width=6).pack(side="left")
            ttk.Entry(row, textvariable=hex_var, width=10).pack(side="left", padx=8)
            hex_var.trace_add("write", from_hex)
            swatches = ttk.Frame(body, style="Card.TFrame")
            swatches.pack(fill="x", pady=(12, 0))
            presets = ("#FFFFFF", "#C0C0C0", "#808080", "#000000", "#FF4040", "#FF9900", "#FFD700", "#80FF80",
                       "#00C853", "#40E0D0", "#00BFFF", "#4169E1", "#8A2BE2", "#FF69B4", "#A0522D", "#FFE4B5")
            for i, color in enumerate(presets):
                sw = tk.Label(swatches, bg=color, width=3, height=1, cursor="hand2", relief="flat",
                              highlightthickness=1, highlightbackground=c["line"])
                sw.grid(row=i // 8, column=i % 8, padx=2, pady=2)
                sw.bind("<Button-1>", lambda _e, col=color: hex_var.set(col))
            line = ttk.Frame(body, style="Card.TFrame")
            line.pack(fill="x", pady=(16, 0))

            def ok():
                if re.fullmatch(r"#[0-9a-fA-F]{6}", hex_var.get().strip()):
                    result["value"] = hex_var.get().strip().upper()
                win.destroy()
            ttk.Button(line, text="Cancel", command=win.destroy).pack(side="right", padx=(8, 0))
            ttk.Button(line, text="Use colour", style="Accent.TButton", command=ok).pack(side="right")
            win.bind("<Return>", lambda _e: ok())
            win.bind("<Escape>", lambda _e: win.destroy())
            self.show_popup(win)
            return result["value"]

        def pick_overlay_key(self, current: str) -> int | None:
            """Choose ChaosGate's plugin manager key: press it, or pick it from the list of Windows key codes."""
            win, body = self.popup("Plugin manager key")
            result = {"value": None}
            ttk.Label(body, text="Press the key that should open ChaosGate's plugin manager, or pick it below. "
                                 "F7, F8 and F9 are kept for the helper (mouse look and scroll zoom).",
                      style="Card.TLabel", wraplength=460, justify="left").pack(anchor="w")
            chosen = tk.StringVar(value=f"Now: {rf.overlay_key_name(current)} ({current})")
            ttk.Label(body, textvariable=chosen, style="Value.TLabel").pack(anchor="w", pady=(10, 6))
            columns = ("code", "decimal")
            tree = ttk.Treeview(body, columns=columns, show="tree headings", height=12, selectmode="browse")
            tree.heading("#0", text="Key", anchor="w")
            tree.column("#0", width=200, anchor="w")
            tree.heading("code", text="Windows key code", anchor="w")
            tree.column("code", width=170, anchor="w")
            tree.heading("decimal", text="Decimal", anchor="w")
            tree.column("decimal", width=80, anchor="w")
            tree.tag_configure("blocked", foreground=c["info"])
            rows: dict[str, int] = {}
            entries = sorted([(n, k) for n, k in rf.OVERLAY_KEYS.items()] +
                             [(n + " (kept for the helper)", k) for k, n in rf.OVERLAY_KEYS_BLOCKED.items()],
                             key=lambda item: item[1])
            for name, code in entries:
                blocked = code in rf.OVERLAY_KEYS_BLOCKED
                iid = tree.insert("", "end", text=name, values=(f"0x{code:02X}", str(code)),
                                  tags=("blocked",) if blocked else ())
                if not blocked:
                    rows[iid] = code
            tree.pack(fill="both", expand=True)

            def select(code: int):
                for iid, value in rows.items():
                    if value == code:
                        tree.selection_set(iid)
                        tree.see(iid)
                        return

            def on_select(_e=None):
                sel = tree.selection()
                if sel and sel[0] in rows:
                    code = rows[sel[0]]
                    result["value"] = code
                    chosen.set(f"Chosen: {rf.OVERLAY_KEY_NAMES[code]} (0x{code:02X})")
                elif sel:
                    tree.selection_remove(sel[0])
                    chosen.set("F7, F8 and F9 are kept for the helper")

            def on_key(event):
                code = tk_key_to_vk(event.keysym)
                if code is None:
                    return None
                if code in rf.OVERLAY_KEYS_BLOCKED:
                    chosen.set(f"{rf.OVERLAY_KEYS_BLOCKED[code]} is kept for the helper; pick another key")
                    return "break"
                select(code)
                return "break"
            tree.bind("<<TreeviewSelect>>", on_select)
            win.bind("<KeyPress>", on_key)
            with contextlib.suppress(ValueError):
                select(int(current, 0))
            line = ttk.Frame(body, style="Card.TFrame")
            line.pack(fill="x", pady=(14, 0))
            done = {"ok": False}

            def ok():
                done["ok"] = True
                win.destroy()
            ttk.Button(line, text="Cancel", command=win.destroy).pack(side="right", padx=(8, 0))
            ttk.Button(line, text="Use this key", style="Accent.TButton", command=ok).pack(side="right")
            win.protocol("WM_DELETE_WINDOW", win.destroy)
            self.show_popup(win)
            return result["value"] if done["ok"] else None

        # Layout helpers
        def card(self, parent, title: str, subtitle: str = "") -> ttk.Frame:
            outer = ttk.Frame(parent, style="Card.TFrame", padding=(18, 14, 18, 16))
            ttk.Label(outer, text=title, style="CardHead.TLabel").pack(anchor="w")
            if subtitle:
                ttk.Label(outer, text=subtitle, style="Muted.TLabel", wraplength=480,
                          justify="left").pack(anchor="w", pady=(2, 8))
            body = ttk.Frame(outer, style="Card.TFrame")
            body.pack(fill="both", expand=True)
            outer.body = body
            return outer

        def setting_text(self, parent, title: str, help_text: str):
            box = ttk.Frame(parent, style="Card.TFrame")
            ttk.Label(box, text=title, style="CardBold.TLabel").pack(anchor="w")
            label = ttk.Label(box, text=help_text, style="Muted.TLabel", wraplength=360, justify="left")
            label.pack(anchor="w")
            box.bind("<Configure>", lambda e: label.configure(wraplength=max(200, e.width - 4)), add="+")
            return box

        def toggle_row(self, parent, key: str, title: str, help_text: str):
            row = ttk.Frame(parent, style="Card.TFrame")
            row.pack(fill="x", pady=7)
            var = self.vars.setdefault(key, tk.BooleanVar())
            ToggleSwitch(row, var).pack(side="right", padx=(12, 0))
            self.setting_text(row, title, help_text).pack(side="left", fill="x", expand=True)
            var.trace_add("write", lambda *_: self.changed())
            self.tip(row, self.option_tip(key, title, help_text))
            return row

        def segment_row(self, parent, key: str, title: str, options: list[tuple[str, str, str]]):
            """options: (value, label, explanation shown when chosen)."""
            row = ttk.Frame(parent, style="Card.TFrame")
            row.pack(fill="x", pady=7)
            var = self.vars.setdefault(key, tk.StringVar())
            top = ttk.Frame(row, style="Card.TFrame")
            top.pack(fill="x")
            ttk.Label(top, text=title, style="CardBold.TLabel").pack(side="left")
            seg = tk.Frame(top, bg=c["line"], padx=1, pady=1)
            seg.pack(side="right")
            for value, label, _help in options:
                ttk.Radiobutton(seg, text=label, value=value, variable=var, style="Seg.TRadiobutton",
                                takefocus=1).pack(side="left", padx=(0, 1))
            explain = ttk.Label(row, style="Muted.TLabel", wraplength=480, justify="left")
            explain.pack(anchor="w", pady=(4, 0))
            row.bind("<Configure>", lambda e: explain.configure(wraplength=max(200, e.width - 4)), add="+")
            helps = {value: help_text for value, _label, help_text in options}

            def update(*_):
                explain.configure(text=helps.get(var.get(), ""))
                self.changed()
            var.trace_add("write", update)
            self.tip(row, self.option_tip(key, title, "\n".join(f"{label}: {h}" for _v, label, h in options)))
            return row

        def slider_row(self, parent, key: str, title: str, help_text: str, fmt: str = "{:.2f}"):
            smin, smax, low, high, step, default = ranges[key]
            row = ttk.Frame(parent, style="Card.TFrame")
            row.pack(fill="x", pady=7)
            var = self.vars.setdefault(key, tk.StringVar())
            top = ttk.Frame(row, style="Card.TFrame")
            top.pack(fill="x")
            ttk.Label(top, text=title, style="CardBold.TLabel").pack(side="left")
            spin = ttk.Spinbox(top, from_=low, to=high, increment=step, textvariable=var, width=7,
                               justify="right", format="%.2f")
            spin.pack(side="right")
            ttk.Label(top, text=f"default {default:g}", style="Muted.TLabel").pack(side="right", padx=10)
            scale_var = tk.DoubleVar()
            line = ttk.Frame(row, style="Card.TFrame")
            line.pack(fill="x", pady=(6, 0))
            ttk.Label(line, text=f"{smin:g}", style="Muted.TLabel", width=4).pack(side="left")
            scale = ttk.Scale(line, from_=smin, to=smax, variable=scale_var, orient="horizontal")
            scale.pack(side="left", fill="x", expand=True, padx=6)
            ttk.Label(line, text=f"{smax:g}", style="Muted.TLabel", width=4, anchor="e").pack(side="left")
            note = (f"Slider {smin:g} to {smax:g}" + (f"; type up to {high:g}" if high > smax else "")
                    + (f" (lowest {low:g})" if low < smin else ""))
            ttk.Label(row, text=f"{help_text}  {note}.", style="Muted.TLabel", wraplength=480,
                      justify="left").pack(anchor="w", pady=(4, 0))
            error = ttk.Label(row, text="", style="Error.TLabel")
            guard = {"busy": False}

            def from_scale(*_):
                if guard["busy"]:
                    return
                guard["busy"] = True
                snapped = round(round(scale_var.get() / step) * step, 2)
                var.set(fmt.format(snapped))
                guard["busy"] = False
                self.changed()  # from_text, which usually does this, skipped the write above

            def from_text(*_):
                if guard["busy"]:
                    return
                guard["busy"] = True
                try:
                    value = check_number(rf, key, var.get())
                    scale_var.set(min(smax, max(smin, value)))
                    error.pack_forget()
                except ValidationError as exc:
                    error.configure(text=str(exc))
                    error.pack(anchor="w")
                guard["busy"] = False
                self.changed()
            scale_var.trace_add("write", from_scale)
            var.trace_add("write", from_text)
            row.controls = (spin, scale)
            self.sliders[key] = row
            self.tip(row, self.option_tip(key, title, f"{help_text}  {note}. Default {default:g}."))
            return row

        def path_row(self, parent, key: str, title: str, help_text: str, placeholder: str = ""):
            """A folder field. Empty means detected automatically: the detected folder is shown greyed until you
            type your own (shown in the normal colour). Clear goes back to the detected one."""
            row = ttk.Frame(parent, style="Card.TFrame")
            row.pack(fill="x", pady=7)
            var = self.vars.setdefault(key, tk.StringVar())
            ttk.Label(row, text=title, style="CardBold.TLabel").pack(anchor="w")
            line = ttk.Frame(row, style="Card.TFrame")
            line.pack(fill="x", pady=(3, 0))
            shown = tk.StringVar()
            entry = ttk.Entry(line, textvariable=shown)
            entry.pack(side="left", fill="x", expand=True)
            state = {"auto": False, "busy": False}
            source = ttk.Label(row, text="", style="Muted.TLabel")

            def put(text: str, auto: bool):
                state["busy"] = True
                shown.set(text)
                state["busy"] = False
                state["auto"] = auto
                entry.configure(style="Auto.TEntry" if auto else "TEntry")

            def refresh(*_):
                own = var.get().strip()
                if own:
                    if shown.get() != var.get() or state["auto"]:
                        put(var.get(), False)
                    source.configure(text="Set by you. Clear goes back to the detected folder.")
                    return
                detected = self.detected.get(key, "")
                if self.root.focus_get() is entry:
                    if state["auto"]:
                        put("", False)
                else:
                    put(detected, True)
                source.configure(text=("Detected automatically." if detected else
                                       f"Not found yet; {placeholder or 'detected when the game starts'}."))

            def typed(*_):
                if not state["busy"] and not state["auto"]:
                    var.set(shown.get())

            def focus_in(_e):
                if state["auto"]:
                    put("", False)

            def focus_out(_e):
                if not shown.get().strip():
                    var.set("")
                    refresh()
            shown.trace_add("write", typed)
            var.trace_add("write", refresh)
            entry.bind("<FocusIn>", focus_in, add="+")
            entry.bind("<FocusOut>", focus_out, add="+")

            def browse():
                start_dir = Path(var.get().strip() or self.detected.get(key, "") or Path.home()).expanduser()
                chosen = filedialog.askdirectory(parent=self.root, title=title,
                                                 initialdir=str(start_dir if start_dir.is_dir() else Path.home()))
                if chosen:
                    var.set(chosen)
            ttk.Button(line, text="Browse…", command=browse, style="Small.TButton").pack(side="left", padx=(8, 0))
            ttk.Button(line, text="Clear", command=lambda: var.set(""), style="Small.TButton").pack(side="left",
                                                                                                    padx=(6, 0))
            source.pack(anchor="w", pady=(2, 0))
            ttk.Label(row, text=help_text + (f"  Empty: {placeholder}." if placeholder else ""),
                      style="Muted.TLabel", wraplength=900, justify="left").pack(anchor="w", pady=(1, 0))
            var.trace_add("write", lambda *_: self.changed())
            self.path_refreshers[key] = refresh
            self.tip(row, self.option_tip(key, title, help_text + " Greyed: detected automatically; in the normal "
                                          "colour: your own choice. Clear goes back to automatic."))
            refresh()
            return row

        # Window
        def build(self):
            header = ttk.Frame(self.root, style="Header.TFrame", padding=(16, 7, 16, 7))
            header.pack(fill="x")
            ttk.Label(header, text="ReFragmented Companion", style="Header.TLabel").pack(side="left")
            ttk.Label(header, text=f"  {GUI_VERSION}", style="Sub.TLabel").pack(side="left", pady=(4, 0))
            self.header_server = tk.Label(header, text="", bg=c["panel"], fg=c["muted"], font=self.f_small, bd=0)
            self.header_server.pack(side="left", padx=(18, 0), pady=(4, 0))
            dark_now = c["bg"] == DARK["bg"]
            self.theme_button = ttk.Button(header, text="☀ Light" if dark_now else "☾ Dark", style="Small.TButton",
                                           command=self.toggle_theme)
            self.theme_button.pack(side="right", padx=(12, 0))
            self.save_button = ttk.Button(header, text="Save", style="Accent.TButton", command=self.save)
            self.save_button.pack(side="right", padx=(4, 0))
            ttk.Button(header, text="Revert", command=self.revert).pack(side="right", padx=4)
            self.status = ttk.Label(header, text="", style="Status.TLabel")
            self.status.pack(side="right", padx=(0, 12))
            self.root.bind_all("<Control-s>", lambda _e: self.save())

            # Output: a bar at the bottom that opens a resizable pane, shown by itself when a command runs.
            bar = ttk.Frame(self.root, style="Header.TFrame", padding=(16, 3))
            bar.pack(side="bottom", fill="x")
            self.output_toggle = ttk.Button(bar, text="▴ Output", style="Small.TButton", command=self.toggle_output)
            self.output_toggle.pack(side="left")
            self.output_hint = ttk.Label(bar, text=f"Settings file: {rf.CONFIG_PATH}", style="Status.TLabel",
                                         font=self.f_small)
            self.output_hint.pack(side="left", padx=10)
            self.stop_button = ttk.Button(bar, text="Stop", style="Small.TButton", command=self.stop,
                                          state="disabled")
            self.stop_button.pack(side="right")
            ttk.Button(bar, text="Clear", style="Small.TButton",
                       command=lambda: self.console.delete("1.0", "end")).pack(side="right", padx=6)

            self.paned = ttk.Panedwindow(self.root, orient="vertical")
            self.paned.pack(fill="both", expand=True)
            self.notebook = ttk.Notebook(self.paned)
            self.paned.add(self.notebook, weight=1)
            self.output_box = ttk.Frame(self.paned, style="Card.TFrame")
            self.console = tk.Text(self.output_box, bg=c["field"], fg=c["text"], insertbackground=c["text"],
                                   font=self.f_mono, relief="flat", height=10, wrap="word", padx=10, pady=8,
                                   selectbackground=c["accent_dark"], highlightthickness=0)
            self.console.tag_configure("cmd", foreground=c["accent"])
            self.console.tag_configure("err", foreground=c["error"])
            self.console.tag_configure("note", foreground=c["muted"])
            cbar = ttk.Scrollbar(self.output_box, orient="vertical", command=self.console.yview)
            self.console.configure(yscrollcommand=cbar.set)
            self.console.pack(side="left", fill="both", expand=True)
            cbar.pack(side="right", fill="y")
            self.output_shown = False
            self.input_areas: list = []    # the Tools installs, greyed out while Mouse Look & Buttons does the input
            self.input_banners: list = []
            # The window Tools opens with the Controls and Keys pages: a frame of the notebook (so the pages can move
            # into it) that Tk shows as a window of its own (wm manage).
            self.input_holder = tk.Frame(self.notebook, bg=c["bg"])
            self.input_tabs = ttk.Notebook(self.input_holder)
            self.input_tabs.pack(fill="both", expand=True)
            self.input_window_open = False
            self.input_locked = None  # a rebuilt window (theme change) shows the mod's state again
            self.build_home()
            self.build_first_run()
            self.build_controls()
            self.build_keys()
            self.build_game_settings()
            self.build_game()
            self.build_chaosgate()
            self.build_checks()
            self.build_tools()
            self.notebook.bind("<<NotebookTabChanged>>", self.tab_changed, add="+")

        def toggle_output(self, show: bool | None = None):
            show = (not self.output_shown) if show is None else show
            if show == self.output_shown:
                return
            if show:
                self.paned.add(self.output_box, weight=1)
                self.root.update_idletasks()
                total = self.paned.winfo_height()
                with contextlib.suppress(tk.TclError):
                    self.paned.sashpos(0, max(200, int(total * 0.62)))
            else:
                self.paned.forget(self.output_box)
            self.output_shown = show
            self.output_toggle.configure(text="▾ Output" if show else "▴ Output")

        def build_controls(self):
            tab = ScrollFrame(self.notebook)
            self.notebook.add(tab, text=CONTROLS_TAB)
            self.controls_tab = tab
            grid = tab.inner
            grid.columnconfigure(0, weight=1, uniform="col")
            grid.columnconfigure(1, weight=1, uniform="col")

            banner = self.mod_input_banner(grid)
            banner.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, 18))
            banner._grid = True
            banner.grid_remove()
            look = self.card(grid, "Mouse look", "F8 in game turns mouse look on and off.")
            look.grid(row=1, column=0, sticky="nsew", padx=(0, 9), pady=(0, 18))
            self.slider_row(look.body, "sensitivity", "Mouse sensitivity",
                            "How far the camera turns for a mouse movement.")
            self.toggle_row(look.body, "invert_y", "Invert up/down",
                            "Swap the zoom direction of up and down mouse movement.")
            self.segment_row(look.body, "camera_feel", "Camera feel", [
                ("follow", "Follow", "The camera turns while the mouse or trackpad moves, and stops when it stops."),
                ("stick", "Stick", "Steam Deck: the right trackpad works like a stick. Touch left or right of "
                                   "its centre to keep turning until you lift or return to the centre. "
                                   "X11 only; elsewhere it works like Follow."),
            ])
            self.segment_row(look.body, "camera_keys", "Camera keys", [
                ("hold", "Hold", "Hold the camera keys while you keep moving, like holding them on a keyboard. "
                                 "Smoothest, and the default."),
                ("tap", "Tap", "Short taps for each movement (the behaviour before 4.11)."),
            ])

            right = ttk.Frame(grid, style="Bg.TFrame")
            right.grid(row=1, column=1, rowspan=2, sticky="nsew", padx=(9, 0))
            scroll = self.card(right, "Scroll wheel", "F9 in game moves zoom to the scroll wheel; "
                                                      "Shift+F9 / Ctrl+F9 scroll faster / slower.")
            scroll.pack(fill="x", pady=(0, 18))
            self.toggle_row(scroll.body, "scroll_zoom", "Scroll zoom at start",
                            "Start with zoom on the scroll wheel, so the mouse only turns left and right.")
            self.slider_row(scroll.body, "scroll_step", "Scroll speed",
                            "How much each wheel notch zooms, relative to mouse sensitivity.")

            game = self.card(right, "Game camera speed",
                             "The game's own Camera rotation sensitivity, written to its settings.xml "
                             "before launch (backed up the first time). Higher turns faster.")
            game.pack(fill="x", pady=(0, 18))
            row = self.toggle_row(game.body, "game_speed_enabled", "Set the game's camera speed",
                                  "Off: the game's own value is left as it is.")
            self.game_speed_row = self.slider_row(game.body, "game_camera_speed", "Camera rotation sensitivity",
                                                  "Game default 1.0.")
            self.vars["game_speed_enabled"].trace_add("write", lambda *_: self.update_enabled())
            del row

            keys = self.card(grid, "Keyboard", "Your own presses of the game's keys (I/J/K/L/X/Z/F/M).")
            keys.grid(row=2, column=0, sticky="nsew", padx=(0, 9), pady=(0, 18))
            self.segment_row(keys.body, "block_real_keys", "Block real game keys", [
                ("off", "Off", "Your real key presses reach the game as usual."),
                ("mouselook", "In mouse look", "Blocked only while mouse look is on, so chat still works "
                                               "with it off."),
                ("always", "Always", "Blocked whenever the game has focus. The helper's own presses still work."),
            ])
            self.cli_label = ttk.Label(grid, text="", style="BgMuted.TLabel", wraplength=1000, justify="left")
            self.cli_label.grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 6))
            grid.bind("<Configure>", lambda e: self.cli_label.configure(wraplength=max(400, e.width - 10)), add="+")

        def mod_input_banner(self, parent):
            """The note over the input settings while Mouse Look & Buttons does the input in game."""
            box = ttk.Frame(parent, style="Card.TFrame", padding=(18, 12, 18, 12))
            ttk.Label(box, text="🖱", style="CardBold.TLabel").pack(side="left", padx=(0, 12))
            text = ttk.Label(box, text="Mouse Look & Buttons is on in ChaosGate: it does mouse look, scroll zoom and "
                                       "your bindings inside the game, so the companion's own input control is off and "
                                       "these settings aren't used now. They apply again if you switch the mod off in "
                                       "game or start the game with the official launcher.", style="Card.TLabel",
                             wraplength=900, justify="left")
            text.pack(side="left", fill="x", expand=True)
            box.bind("<Configure>", lambda e: text.configure(wraplength=max(300, e.width - 80)), add="+")
            self.input_banners.append(box)
            return box

        def build_keys(self):
            tab = ScrollFrame(self.notebook)
            self.notebook.add(tab, text=KEYS_TAB)
            self.keys_tab = tab
            inner = tab.inner
            top = ttk.Frame(inner, style="Bg.TFrame")
            top.pack(fill="x", pady=(0, 10))
            banner = self.mod_input_banner(inner)
            banner._before = top
            ttk.Label(top, text="Choose which keys and mouse buttons trigger each action. "
                                "Click + to add one (press it, or pick it from a list), × to remove one.",
                      style="BgMuted.TLabel").pack(side="left")
            ttk.Button(top, text="Reset all to defaults", command=self.reset_all_bindings).pack(side="right")
            use = self.card(inner, "Key and mouse bindings", "On by default. Off: with that backend the game starts "
                            "without the input helper (no mouse look, no button keys, and on Wayland no worker "
                            "and no password prompt). Save to keep the choice.")
            use.pack(fill="x", pady=(0, 10))
            self.toggle_row(use.body, "x11_input", "X11 key and mouse bindings",
                            "The X11 helper (X11 sessions, XWayland, the Steam Deck).")
            self.toggle_row(use.body, "wayland_input", "Wayland key and mouse bindings",
                            "The Wayland input worker (desktop Wayland sessions).")
            self.binding_rows: dict[str, ttk.Frame] = {}
            for action, info in rf.ACTIONS.items():
                if action == "l1":
                    ttk.Label(inner, text="Shoulder and stick buttons", style="BgBold.TLabel").pack(
                        anchor="w", pady=(14, 0))
                    ttk.Label(inner, text="Unbound until you add something; the game's own Q, E, 1, 2, C and V "
                                          "keys always work. No keyboard key was found for Start or Select.",
                              style="BgMuted.TLabel", wraplength=1000, justify="left").pack(anchor="w", pady=(0, 4))
                card = ttk.Frame(inner, style="Card.TFrame", padding=(18, 12))
                card.pack(fill="x", pady=5)
                card.columnconfigure(0, minsize=340)
                card.columnconfigure(1, weight=1)
                label_box = ttk.Frame(card, style="Card.TFrame")
                label_box.grid(row=0, column=0, sticky="nw")
                pretty = {"capture": "Mouse look", "scroll_mode": "Scroll zoom"}.get(action, action.title())
                ttk.Label(label_box, text=pretty, style="CardBold.TLabel").pack(anchor="w")
                extra = " · keys only" if info.keyboard_only else (f" · game key {info.output.upper()}"
                                                                    if info.output else "")
                ttk.Label(label_box, text=info.description + extra, style="Muted.TLabel", wraplength=320,
                          justify="left").pack(anchor="w")
                chips = ttk.Frame(card, style="Card.TFrame")
                chips.grid(row=0, column=1, sticky="w", padx=(12, 0))
                ttk.Button(card, text="Reset", style="Small.TButton",
                           command=lambda a=action: self.reset_binding(a)).grid(row=0, column=2, padx=(8, 0))
                self.binding_rows[action] = chips
            reserved = ", ".join(self.pretty_input(n) for n in rf.INPUTS if n in rf.RESERVED_KEYS)
            ttk.Label(inner, text=f"Used by the game, so never available: {reserved}, Escape, Print Screen, "
                                  "Shift and Ctrl. Mouse buttons are read only while mouse look is on, so the "
                                  "two toggles need keyboard keys.", style="BgMuted.TLabel", wraplength=1000,
                      justify="left").pack(anchor="w", pady=(12, 0))

        def build_game(self):
            tab = ScrollFrame(self.notebook)
            self.notebook.add(tab, text="  Game & runner  ")
            self.game_tab = tab
            inner = tab.inner
            run = self.card(inner, "Runner", "Wine or Proton build that starts the game.")
            run.pack(fill="x", pady=(0, 18))
            line = ttk.Frame(run.body, style="Card.TFrame")
            line.pack(fill="x")
            self.vars["runner_label"] = tk.StringVar()
            self.runner_box = ttk.Combobox(line, textvariable=self.vars["runner_label"], state="readonly")
            self.runner_box.pack(side="left", fill="x", expand=True)
            self.runner_box.bind("<<ComboboxSelected>>", lambda _e: self.changed())
            ttk.Button(line, text="Detect again", style="Small.TButton",
                       command=self.detect_runners).pack(side="left", padx=(8, 0))
            ttk.Button(line, text="Choose file…", style="Small.TButton",
                       command=self.choose_runner_file).pack(side="left", padx=(6, 0))
            ttk.Label(run.body, text="Automatic picks the best match for the prefix (Proton-GE first). "
                                     "Same as --runner on the command line.", style="Muted.TLabel").pack(
                anchor="w", pady=(4, 0))
            self.runner_auto = ttk.Label(run.body, text="", style="Muted.TLabel")
            self.runner_auto.pack(anchor="w")
            self.tip(line, self.option_tip("runner", "Runner", "The Wine or Proton build that starts the game. "
                                           "Automatic follows the prefix: Proton for a Proton prefix, Wine otherwise."))
            net = ttk.Frame(run.body, style="Card.TFrame")
            net.pack(fill="x", pady=(10, 0))
            self.dotnet48_label = ttk.Label(net, text="", style="Muted.TLabel")
            self.dotnet48_label.pack(side="left")
            b = ttk.Button(net, text="Install .NET Framework 4.8", style="Small.TButton",
                           command=lambda: self.run_in_terminal(["--install-dotnet48"], "Installing .NET Framework 4.8"))
            b.pack(side="right")
            self.tip(b, "The official launcher is a .NET Framework 4.8 program; Wine Mono isn't enough. This installs "
                        "it into the prefix with winetricks (the system's, the Protontricks Flatpak's, or a pinned "
                        "download), with your runner's own Wine, for Wine and Proton prefixes alike. It takes 10 to 20 "
                        "minutes in a terminal.\n\nCommand line: --install-dotnet48")

            where = self.card(inner, "Game folders")
            where.pack(fill="x", pady=(0, 18))
            prefix_row = self.path_row(where.body, "wine_prefix", "Wine or Proton prefix",
                                       "The prefix the game is installed in.", "detected automatically")
            ttk.Button(prefix_row, text="Find prefixes", style="Small.TButton",
                       command=self.detect_prefixes).pack(anchor="w", pady=(4, 0))
            self.path_row(where.body, "install_dir", "Game folder",
                          f"The folder with {rf.LAUNCHER_EXE}.", f"<prefix>/{rf.GAME_SUBDIR}")
            self.path_row(where.body, "steam_path", "Steam folder",
                          "Only needed when Steam is somewhere unusual.", "detected automatically")

            misc = self.card(inner, "Helper")
            misc.pack(fill="x", pady=(0, 18))
            self.segment_row(misc.body, "backend", "Input backend", [
                ("auto", "Automatic", "X11 on X11 sessions and the Steam Deck; the Wayland worker on desktop "
                                      "Wayland sessions when it is installed."),
                ("x11", "X11", "XTEST through X11 or XWayland. No root needed."),
                ("evdev", "Wayland worker", "The installed input worker (desktop Wayland; needs "
                                            "wayland-worker.sh installed with sudo)."),
            ])
            row = ttk.Frame(misc.body, style="Card.TFrame")
            row.pack(fill="x", pady=7)
            self.vars.setdefault("title", tk.StringVar())
            ttk.Label(row, text="Game window title", style="CardBold.TLabel").pack(anchor="w")
            ttk.Entry(row, textvariable=self.vars["title"]).pack(fill="x", pady=(3, 0))
            ttk.Label(row, text="Only if the helper can't find the game window. Empty: detected automatically.",
                      style="Muted.TLabel").pack(anchor="w", pady=(3, 0))
            self.vars["title"].trace_add("write", lambda *_: self.changed())
            self.toggle_row(misc.body, "logs", "Keep logs",
                            f"Save each run's output in {rf.WRAPPER_LOG.parent}, also when started from a terminal. "
                            f"The newest {rf.LOGS_KEPT} are kept ({rf.WRAPPER_LOG.name}, .1, .2). Off: --no-logs.")

            look = self.card(inner, "This window")
            look.pack(fill="x", pady=(0, 18))
            row = ttk.Frame(look.body, style="Card.TFrame")
            row.pack(fill="x", pady=7)
            top = ttk.Frame(row, style="Card.TFrame")
            top.pack(fill="x")
            ttk.Label(top, text="Theme", style="CardBold.TLabel").pack(side="left")
            seg = tk.Frame(top, bg=c["line"], padx=1, pady=1)
            seg.pack(side="right")
            for value, label in (("system", "Follow desktop"), ("light", "Light"), ("dark", "Dark")):
                ttk.Radiobutton(seg, text=label, value=value, variable=self.theme, style="Seg.TRadiobutton",
                                command=self.apply_theme).pack(side="left", padx=(0, 1))
            ttk.Label(row, text="Follow desktop uses your desktop's light or dark setting (GNOME, KDE Plasma, "
                                "COSMIC, Xfce and others). Saved right away; also --theme when starting the window.",
                      style="Muted.TLabel", wraplength=900, justify="left").pack(anchor="w", pady=(4, 0))

        def build_checks(self):
            tab = ttk.Frame(self.notebook, style="Bg.TFrame", padding=(16, 12, 16, 10))
            self.notebook.add(tab, text="  Checks  ")
            tab.columnconfigure(0, weight=1)
            tab.rowconfigure(1, weight=1)
            head = ttk.Frame(tab, style="Bg.TFrame")
            head.grid(row=0, column=0, sticky="ew")
            ttk.Label(head, text="Files and system", font=self.f_head, foreground=c["accent"]).pack(side="left")
            ttk.Label(head, text="  what the game, shortcuts, the X11 helper and the Wayland worker need",
                      style="BgMuted.TLabel").pack(side="left")
            ttk.Button(head, text="Check now", style="Accent.TButton", command=self.check_files).pack(side="right")
            self.summary = ttk.Label(head, text="", style="BgMuted.TLabel")
            self.summary.pack(side="right", padx=12)
            tree_box = ttk.Frame(tab, style="Card.TFrame")
            tree_box.grid(row=1, column=0, sticky="nsew", pady=(8, 6))
            self.tree = ttk.Treeview(tree_box, columns=("status", "detail"), show="tree headings",
                                     selectmode="browse")
            self.tree.heading("#0", text="Item", anchor="w")
            self.tree.column("#0", width=290, stretch=False, anchor="w")
            for col, text, width, stretch in (("status", "", 80, False), ("detail", "Details", 600, True)):
                self.tree.heading(col, text=text, anchor="w")
                self.tree.column(col, width=width, stretch=stretch, anchor="w")
            for status, color in (("ok", c["ok"]), ("warn", c["warn"]), ("error", c["error"]),
                                  ("info", c["muted"]), ("missing", c["info"]), ("group", c["accent"])):
                self.tree.tag_configure(status, foreground=color)
            self.tree.tag_configure("group", font=self.f_bold)
            bar = ttk.Scrollbar(tree_box, orient="vertical", command=self.tree.yview)
            self.tree.configure(yscrollcommand=bar.set)
            self.tree.pack(side="left", fill="both", expand=True)
            bar.pack(side="right", fill="y")
            self.tree.bind("<Double-1>", self.copy_tree_row)
            self.tree.bind("<<TreeviewSelect>>", self.show_tree_row)
            foot = ttk.Frame(tab, style="Bg.TFrame")
            foot.grid(row=2, column=0, sticky="ew")
            foot.columnconfigure(0, weight=1)
            self.detail = ttk.Label(foot, text="Select a row to read all of it and see how to fix it; double-click "
                                               "copies it. MISS: needed only by the input backend this session "
                                               "doesn't use.", style="BgMuted.TLabel", wraplength=800,
                                    justify="left")
            self.detail.grid(row=0, column=0, sticky="ew")
            self.fix_label = ttk.Label(foot, text="", style="TLabel", wraplength=800, justify="left")
            self.fix_label.grid(row=1, column=0, sticky="ew", pady=(4, 0))
            buttons = ttk.Frame(foot, style="Bg.TFrame")
            buttons.grid(row=0, column=1, rowspan=2, sticky="e", padx=(10, 0))
            self.run_fix_button = ttk.Button(buttons, text="Run fix", style="Accent.TButton", command=self.run_fix)
            self.run_fix_button.pack(side="left")
            self.copy_fix_button = ttk.Button(buttons, text="Copy fix", command=self.copy_fix)
            self.copy_fix_button.pack(side="left", padx=(8, 0))
            for button in (self.run_fix_button, self.copy_fix_button):
                button.state(["disabled"])
            self.check_rows: dict[str, object] = {}
            foot.bind("<Configure>", lambda e: [w.configure(wraplength=max(300, e.width - 300))
                                                 for w in (self.detail, self.fix_label)], add="+")

        def build_tools(self):
            tab = ScrollFrame(self.notebook)
            self.notebook.add(tab, text="  Tools  ")
            self.tools_tab = tab
            inner = tab.inner
            inner.columnconfigure(0, weight=3, uniform="t")
            inner.columnconfigure(1, weight=2, uniform="t")
            self.tool_buttons: list[ttk.Button] = []

            short = self.card(inner, "Shortcuts", "Pick what a shortcut opens and where it goes; one at a time. "
                                                  "Same as --create-shortcut / --remove-shortcut.")
            short.grid(row=0, column=0, sticky="nsew", padx=(0, 9))
            self.shortcut_rows: dict[str, tuple[ttk.Label, ttk.Button, ttk.Button]] = {}
            for kind, label in rf.SHORTCUT_KINDS.items():
                ttk.Label(short.body, text=("🎮  " if kind == "game" else "⚙  ") + label,
                          style="CardBold.TLabel").pack(anchor="w", pady=(8, 2))
                for target, (k, where) in rf.SHORTCUT_TARGETS.items():
                    if k != kind:
                        continue
                    row = ttk.Frame(short.body, style="Card.TFrame")
                    row.pack(fill="x", pady=2, padx=(18, 0))
                    state = ttk.Label(row, text="", style="Muted.TLabel", width=12)
                    state.pack(side="left")
                    ttk.Label(row, text=where, style="Card.TLabel").pack(side="left")
                    remove = ttk.Button(row, text="Remove", style="Small.TButton",
                                        command=lambda t=target: self.run_cli(["--remove-shortcut", t],
                                                                              on_done=lambda _s: self.refresh_shortcuts()))
                    remove.pack(side="right", padx=(6, 0))
                    create = ttk.Button(row, text="Create", style="Small.TButton",
                                        command=lambda t=target: self.create_shortcut(t))
                    create.pack(side="right")
                    self.shortcut_rows[target] = (state, create, remove)
            ttk.Label(short.body, text="Game shortcuts start the companion with your saved settings. The Steam "
                                       "shortcut is a non-Steam game, which also works in Steam Deck Gaming Mode; "
                                       "close Steam before adding or removing it.", style="Muted.TLabel",
                      wraplength=520, justify="left").pack(anchor="w", pady=(10, 0))

            tools = self.card(inner, "Tools", "Each runs its command-line option; see Output.")
            tools.grid(row=0, column=1, sticky="nsew", padx=(9, 0))
            grid = tools.body
            grid.columnconfigure(0, weight=1, uniform="tools")
            items = [
                ("Check installation", self.check_installation, "TButton"),
                ("Show saved settings", lambda: self.run_cli(["--show-defaults"]), "TButton"),
                ("Install python-xlib (no root)", lambda: self.run_cli(["--install-xlib"]), "TButton"),
                ("Reinstall Wayland worker", self.reinstall_worker, "TButton"),
                ("Open last log", self.open_log, "TButton"),
                ("Open settings folder", lambda: self.open_path(rf.CONFIG_DIR), "TButton"),
                ("Forget saved settings", self.clear_defaults, "Danger.TButton"),
                ("Full cleanup…", self.cleanup, "Danger.TButton"),
            ]
            for row, (text, command, style) in enumerate(items):
                button = ttk.Button(grid, text=text, command=command, style=style)
                button.grid(row=row, column=0, sticky="ew", pady=3)
                self.tool_buttons.append(button)
                if text in ("Install python-xlib (no root)", "Reinstall Wayland worker"):
                    self.input_areas.append(button)

            self.input_card = self.card(inner, "Companion input controls", "Mouse Look & Buttons does the input inside "
                                        "the game, so the Controls and Keys pages are kept here.")
            self.input_card.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(18, 0))
            ttk.Label(self.input_card.body, text="The companion's own mouse look, scroll zoom and key bindings, used "
                                                 "only without the mod (or with the official launcher, or "
                                                 "--helper-input). The pages go back to their tabs by themselves when "
                                                 "the mod is switched off or removed.", style="Muted.TLabel",
                      wraplength=900, justify="left").pack(anchor="w")
            ttk.Button(self.input_card.body, text="Open input controls…", style="Accent.TButton",
                       command=self.open_input_window).pack(anchor="w", pady=(10, 0))
            self.input_card.grid_remove()
            pw = self.card(inner, "Passwordless worker start", "The optional sudo rule from --install-passwordless.")
            pw.grid(row=1, column=0, sticky="nsew", padx=(0, 9), pady=(18, 0))
            self.pw_text = ttk.Label(pw.body, text="", style="Muted.TLabel", wraplength=380, justify="left")
            self.pw_text.pack(anchor="w")
            self.pw_button = ttk.Button(pw.body, text="Remove passwordless rule", style="Danger.TButton",
                                        command=self.remove_passwordless)
            self.pw_button.pack(anchor="w", pady=(10, 0))
            pw.body.bind("<Configure>", lambda e: self.pw_text.configure(wraplength=max(200, e.width - 4)), add="+")
            self.show_passwordless()

            up = self.card(inner, "Updates", "The AppImage keeps itself up to date from GitHub releases. Save "
                           "to keep these settings.")
            up.grid(row=1, column=1, sticky="nsew", padx=(9, 0), pady=(18, 0))
            self.toggle_row(up.body, "auto_update", "Update automatically",
                            "Once a day at start, the AppImage downloads a newer release (checked against the "
                            "SHA-256 GitHub publishes) and uses it from the next start.")
            row = ttk.Frame(up.body, style="Card.TFrame")
            row.pack(fill="x", pady=7)
            ttk.Label(row, text="Release repository", style="CardBold.TLabel").pack(anchor="w")
            self.vars.setdefault("update_repo", tk.StringVar())
            ttk.Entry(row, textvariable=self.vars["update_repo"]).pack(fill="x", pady=(3, 0))
            ttk.Label(row, text=f"OWNER/NAME on GitHub. Empty: {rf.DEFAULT_UPDATE_REPO}.", style="Muted.TLabel",
                      wraplength=360, justify="left").pack(anchor="w", pady=(3, 0))
            self.vars["update_repo"].trace_add("write", lambda *_: self.changed())
            self.tip(row, self.option_tip("update_repo", "Release repository", "Where updates come from. Only "
                                          "releases with an x86_64 .AppImage and a published SHA-256 are used."))
            line = ttk.Frame(up.body, style="Card.TFrame")
            line.pack(fill="x", pady=(4, 0))
            b = ttk.Button(line, text="Check for updates", style="Small.TButton",
                           command=lambda: self.run_cli(["--check-update"] + self.update_args()))
            b.pack(side="left")
            self.tip(b, "Asks GitHub for the newest release.\n\nCommand line: --check-update")
            self.update_button = ttk.Button(line, text="Update now", style="Small.TButton",
                                            command=lambda: self.run_cli(["--update"] + self.update_args()))
            self.update_button.pack(side="left", padx=(8, 0))
            self.tip(self.update_button, "Downloads the newest AppImage and replaces this one (only when running "
                                         "as the AppImage).\n\nCommand line: --update")
            if rf.appimage_path() is None:
                self.update_button.state(["disabled"])
            self.refresh_shortcuts()

        def update_args(self) -> list[str]:
            repo = self.vars["update_repo"].get().strip()
            return ["--update-repo", repo] if repo and rf.UPDATE_REPO_RE.fullmatch(repo) else []

        def refresh_detected(self):
            """Find what automatic detection picks, and show it greyed in the empty folder fields."""
            steam = self.vars["steam_path"].get().strip() if "steam_path" in self.vars else ""
            prefix = self.vars["wine_prefix"].get().strip() if "wine_prefix" in self.vars else ""
            with self.capture_messages():
                try:
                    self.detected = rf.detected_paths(Path(steam).expanduser() if steam else None,
                                                      Path(prefix).expanduser() if prefix else None)
                except (OSError, rf.ToolError):
                    self.detected = {}
            for refresh in self.path_refreshers.values():
                refresh()
            values = self.values_or_none() or self.saved_values
            text, net = "", ""
            try:
                _settings, runner, real_prefix, _install = self.resolve(values)
                if values.get("runner", "auto") in ("auto", "wine", "proton"):
                    text = f"Automatic picks: {runner.name} [{runner.kind}]" if runner else "Automatic finds no runner"
                release = rf.dotnet48_release(real_prefix)
                net = (f".NET Framework 4.8: installed in {real_prefix}" if release and release >= rf.DOTNET48_RELEASE
                       else f".NET Framework 4.8: not installed in {real_prefix} (the official launcher needs it)")
            except rf.ToolError:
                pass
            if hasattr(self, "runner_auto"):
                self.runner_auto.configure(text=text)
                self.dotnet48_label.configure(text=net)

        def schedule_detect(self, *_):
            if getattr(self, "detect_job", None):
                with contextlib.suppress(tk.TclError):
                    self.root.after_cancel(self.detect_job)
            self.detect_job = self.root.after(500, self.refresh_detected)

        def refresh_shortcuts(self):
            steam = self.vars["steam_path"].get().strip() if "steam_path" in self.vars else ""
            with self.capture_messages():
                for target, (state, create, remove) in self.shortcut_rows.items():
                    exists = rf.shortcut_exists(target, Path(steam).expanduser() if steam else None)
                    state.configure(text="✔ created" if exists else "not created",
                                    foreground=c["ok"] if exists else c["muted"])
                    create.configure(text="Update" if exists else "Create")
                    remove.state(["!disabled"] if exists else ["disabled"])

        def create_shortcut(self, target: str):
            if target.startswith("game-") and self.dirty:
                answer = self.ask_save("Shortcut", "Save your changes first, so the shortcut uses "
                                                   "them?", parent=self.root)
                if answer is None or (answer and not self.save()):
                    return
            self.run_cli(["--create-shortcut", target], on_done=lambda _s: self.refresh_shortcuts())

        def toggle_theme(self):
            """The header's light/dark button: switch to the other look (saved, like the Theme setting)."""
            self.theme.set("light" if c["bg"] == DARK["bg"] else "dark")
            self.apply_theme()

        def apply_theme(self):
            """Restyle the whole window for the chosen theme, keeping unsaved edits."""
            rf.update_saved_settings({"gui_theme": None if self.theme.get() == "system" else self.theme.get()})
            values, output = self.collect(), self.output_shown
            tab = self.notebook.tab(self.notebook.select(), "text")  # by its title: the rebuilt tabs are new widgets
            log_text = self.console.get("1.0", "end-1c")
            game_texts = self.game_settings_texts()
            c.clear()
            c.update(palette_for(self.theme.get()))
            for child in self.root.winfo_children():
                child.destroy()
            self.vars, self.sliders = {}, {}
            self.root.configure(bg=c["bg"])
            self.setup_style()
            self.build()
            self.apply(values)
            self.changed()
            self.gs_loaded = False
            if game_texts:  # it was open: fill it again and keep its edits
                self.load_game_settings()
                for key, text in game_texts.items():
                    self.ensure_game_row(key)
                    if key in self.gs_vars:
                        self.gs_vars[key].set(text)
            self.refresh_home_setup()
            self.show_home_status()
            self.show_passwordless()
            self.refresh_chaosgate()
            for t in self.notebook.tabs():
                if self.notebook.tab(t, "text") == tab and self.notebook.tab(t, "state") != "hidden":
                    self.notebook.select(t)
            self.console.insert("end", log_text + ("\n" if log_text else ""))
            if output:
                self.toggle_output(True)

        # Values
        def collect(self) -> dict:
            v = self.vars
            label = v["runner_label"].get()
            return {
                "sensitivity": v["sensitivity"].get(), "scroll_step": v["scroll_step"].get(),
                "invert_y": v["invert_y"].get(), "scroll_zoom": v["scroll_zoom"].get(),
                "camera_keys": v["camera_keys"].get(), "camera_feel": v["camera_feel"].get(),
                "block_real_keys": v["block_real_keys"].get(), "backend": v["backend"].get(),
                "title": v["title"].get(), "game_speed_enabled": v["game_speed_enabled"].get(),
                "game_camera_speed": v["game_camera_speed"].get(),
                "runner": self.runner_values.get(label, "auto"),
                "wine_prefix": v["wine_prefix"].get(), "install_dir": v["install_dir"].get(),
                "steam_path": v["steam_path"].get(), "bindings": dict(self.bindings),
                "logs": v["logs"].get(),
                "launch_with": v["launch_with"].get(), "chaosgate_dir": v["chaosgate_dir"].get(),
                "x11_input": v["x11_input"].get(), "wayland_input": v["wayland_input"].get(),
                "update_repo": v["update_repo"].get(), "auto_update": v["auto_update"].get(),
            }

        def values_or_none(self) -> dict | None:
            values = self.collect()
            try:
                config_changes(rf, values)
            except ValidationError:
                return None
            return values

        def apply(self, values: dict):
            self.loading = True
            for key in ("sensitivity", "scroll_step", "game_camera_speed"):
                self.vars[key].set(f"{float(values[key]):.2f}")
            for key in ("invert_y", "scroll_zoom", "game_speed_enabled", "logs", "camera_keys", "camera_feel",
                        "block_real_keys", "backend", "title", "wine_prefix", "install_dir", "steam_path",
                        "launch_with", "chaosgate_dir", "x11_input", "wayland_input", "update_repo",
                        "auto_update"):
                self.vars[key].set(values[key])
            self.bindings = {k: tuple(v) for k, v in values["bindings"].items()}
            self.fill_runners(values["runner"])
            self.loading = False
            self.draw_bindings()
            self.update_enabled()

        def reload(self, initial: bool = False):
            with self.capture_messages():
                self.saved_values = values_from_config(rf, rf.load_saved_config())
                if initial or not self.runners:
                    steam = self.saved_values["steam_path"] or None
                    self.runners = rf.discover_runners(Path(steam) if steam else None)
            self.apply(self.saved_values)
            self.changed()
            self.resolved.clear()
            self.refresh_home_setup()
            self.refresh_detected()
            if initial:
                for key in ("wine_prefix", "steam_path"):
                    self.vars[key].trace_add("write", self.schedule_detect)
                if not rf.is_file(rf.CONFIG_PATH):
                    self.notebook.select(self.first_tab)  # nothing saved yet: start with the setup steps
                self.refresh_chaosgate()
                self.check_game_status()
                self.check_passwordless()
                self.root.after(SERVER_REFRESH_MS, self.auto_refresh)
                self.root.after(WORKER_REFRESH_MS, self.auto_refresh_worker)

        def fill_runners(self, current: str):
            self.runner_values = {"Automatic (best match)": "auto", "Wine (best found)": "wine",
                                  "Proton (best found)": "proton"}
            for r in self.runners:
                self.runner_values[f"{r.name}  [{r.kind}]  {r.executable}"] = str(r.executable)
            labels = {value: label for label, value in self.runner_values.items()}
            match = labels.get(current)
            if match is None:
                for r in self.runners:
                    if current in (str(r.executable), str(r.executable.parent)):
                        match = labels[str(r.executable)]
            if match is None:
                match = f"Saved: {current}" + ("" if Path(current).exists() else "  (missing)")
                self.runner_values[match] = current
            self.runner_box.configure(values=list(self.runner_values))
            self.vars["runner_label"].set(match)

        def update_enabled(self):
            on = bool(self.vars["game_speed_enabled"].get())
            for widget in self.game_speed_row.controls:
                widget.state(["!disabled"] if on else ["disabled"])

        def changed(self):
            if self.loading or not hasattr(self, "saved_values"):
                return
            values = self.collect()
            dirty = comparable(values) != comparable(self.saved_values)
            try:
                config_changes(rf, values)
                problem = ""
            except ValidationError as exc:
                problem = str(exc)
            if problem:
                self.status.configure(text="⚠ " + problem, style="Dirty.TLabel")
            elif dirty:
                self.status.configure(text="● Unsaved changes", style="Dirty.TLabel")
            else:
                self.status.configure(text="✓ Saved", style="Saved.TLabel")
            self.save_button.state(["!disabled"] if dirty and not problem else ["disabled"])
            if not problem:
                cmds = equivalent_commands(rf, values)
                self.cli_label.configure(text="Same from the command line:\n  " + "\n  ".join(cmds))

        @property
        def dirty(self) -> bool:
            return comparable(self.collect()) != comparable(self.saved_values)

        def save(self) -> bool:
            try:
                with self.capture_messages():
                    changes = save_values(rf, self.collect())
            except ValidationError as exc:
                self.error("Can't save", str(exc), parent=self.root)
                return False
            self.log(f"Saved {len(changes)} settings and the key bindings to {rf.CONFIG_PATH}.", "note")
            self.reload()
            return True

        def revert(self):
            self.reload()
            self.log("Reverted to the saved settings.", "note")

        # Key bindings
        def draw_bindings(self):
            for action, frame in self.binding_rows.items():
                for child in frame.winfo_children():
                    child.destroy()
                names = self.bindings[action]
                for name in names:
                    chip = tk.Frame(frame, bg=c["chip"], padx=2, pady=2)
                    chip.pack(side="left", padx=(0, 6), pady=2)
                    tk.Label(chip, text=self.pretty_input(name), bg=c["chip"], fg=c["text"], font=self.f_bold,
                             padx=8, pady=3).pack(side="left")
                    remove = tk.Label(chip, text="×", bg=c["chip"], fg=c["muted"], font=self.f_head, padx=6,
                                      cursor="hand2")
                    remove.pack(side="left")
                    remove.bind("<Button-1>", lambda _e, a=action, n=name: self.remove_input(a, n))
                    remove.bind("<Enter>", lambda _e, w=remove: w.configure(fg=c["error"]))
                    remove.bind("<Leave>", lambda _e, w=remove: w.configure(fg=c["muted"]))
                if not names:
                    ttk.Label(frame, text="not bound", style="Muted.TLabel").pack(side="left", padx=(0, 8))
                ttk.Button(frame, text="+ Add", style="Small.TButton",
                           command=lambda a=action: self.capture_input(a)).pack(side="left")
                if tuple(names) != rf.DEFAULT_BINDINGS[action]:
                    ttk.Label(frame, text=f"default: {rf.format_inputs(rf.DEFAULT_BINDINGS[action])}",
                              style="Muted.TLabel").pack(side="left", padx=10)

        @staticmethod
        def pretty_input(name: str) -> str:
            special = {"mouse_left": "🖱 Left", "mouse_right": "🖱 Right", "mouse_middle": "🖱 Middle",
                       "mouse_back": "🖱 Back", "mouse_forward": "🖱 Forward", "pageup": "Page Up",
                       "pagedown": "Page Down", "alt_l": "Left Alt", "alt_r": "Right Alt", "capslock": "Caps Lock", "up": "Up"}
            if name in special:
                return special[name]
            if name.startswith("kp") and name[2:].isdigit():
                return f"Keypad {name[2:]}"
            return name.upper() if len(name) <= 3 else name.title()

        def set_binding(self, action: str, names: tuple[str, ...]) -> bool:
            trial = dict(self.bindings)
            try:
                trial[action] = rf.parse_binding_inputs(action, list(names) or ["none"])
                rf.check_binding_conflicts(trial)
            except rf.BindingError as exc:
                self.error("Key bindings", str(exc)[0].upper() + str(exc)[1:] + ".", parent=self.root)
                return False
            self.bindings = trial
            self.draw_bindings()
            self.changed()
            return True

        def remove_input(self, action: str, name: str):
            self.set_binding(action, tuple(n for n in self.bindings[action] if n != name))

        def add_input(self, action: str, name: str) -> bool:
            if name in self.bindings[action]:
                return True
            owner = next((a for a, names in self.bindings.items() if name in names), None)
            if owner is not None:
                if not self.ask("Key bindings", f"{self.pretty_input(name)} is used by {owner}. "
                                           f"Move it to {action}?", parent=self.root):
                    return False
                remaining = tuple(n for n in self.bindings[owner] if n != name)
                if not remaining and rf.ACTIONS[owner].keyboard_only:
                    self.error("Key bindings", f"{owner} needs at least one key; give it another "
                                         "key first.", parent=self.root)
                    return False
                trial = dict(self.bindings)
                trial[owner] = remaining
                trial[action] = trial[action] + (name,)
                try:
                    rf.parse_binding_inputs(action, list(trial[action]))
                    rf.check_binding_conflicts(trial)
                except rf.BindingError as exc:
                    self.error("Key bindings", str(exc), parent=self.root)
                    return False
                self.bindings = trial
                self.draw_bindings()
                self.changed()
                return True
            return self.set_binding(action, self.bindings[action] + (name,))

        def capture_input(self, action: str):
            info = rf.ACTIONS[action]
            win = tk.Toplevel(self.root, bg=c["card_solid"], padx=22, pady=18)
            win.title(f"Add an input for {action}")
            win.transient(self.root)
            win.resizable(False, False)
            ttk.Label(win, text=f"Add an input for {action}", style="CardHead.TLabel").pack(anchor="w")
            what = "Press a key" if info.keyboard_only else "Press a key, or click a mouse button in the box"
            ttk.Label(win, text=what + ". Escape cancels.", style="Muted.TLabel").pack(anchor="w", pady=(2, 10))
            pad = tk.Label(win, text="⌨  waiting for a key…" if info.keyboard_only else
                           "⌨ 🖱  press a key or click here", bg=c["field"], fg=c["accent"], font=self.f_head,
                           width=34, height=4, relief="flat", cursor="crosshair")
            pad.pack(fill="x")
            message = ttk.Label(win, text="", style="Error.TLabel", wraplength=420)
            message.pack(anchor="w", pady=(8, 4))
            ttk.Label(win, text="Or pick one (for a Steam Deck without a keyboard):", style="Muted.TLabel").pack(
                anchor="w", pady=(6, 2))
            choices = [n for n in rf.INPUTS if n not in rf.RESERVED_KEYS
                       and (n in rf.TOGGLE_KEYS if info.keyboard_only else True)]
            pick = tk.StringVar()
            line = ttk.Frame(win, style="Card.TFrame")
            line.pack(fill="x")
            box = ttk.Combobox(line, values=[f"{self.pretty_input(n)}  ({n})" for n in choices],
                               textvariable=pick, state="readonly", height=14)
            box.pack(side="left", fill="x", expand=True)
            _keys, buttons = tk_input_names(rf)

            def done(name: str):
                if self.add_input(action, name):
                    win.destroy()

            def on_key(event):
                if event.keysym == "Escape":
                    win.destroy()
                    return "break"
                if event.widget is box:
                    return None
                name, why = input_for_key(rf, event.keysym)
                if name is None:
                    message.configure(text=why)
                else:
                    done(name)
                return "break"

            def on_click(event):
                name = buttons.get(event.num)
                if name is None:
                    message.configure(text="That button isn't one the helper can read.")
                elif info.keyboard_only:
                    message.configure(text=f"{action} must be a keyboard key: mouse buttons are only read "
                                           "while mouse look is on.")
                else:
                    done(name)

            def on_pick():
                if pick.get():
                    done(choices[box.current()])
            add_button = ttk.Button(line, text="Add", style="Accent.TButton", command=on_pick)
            add_button.pack(side="left", padx=(8, 0))
            win.pick_box, win.pick_add, win.pad = box, add_button, pad
            ttk.Button(win, text="Cancel", command=win.destroy).pack(anchor="e", pady=(14, 0))
            win.bind("<KeyPress>", on_key)
            for seq in ("<ButtonPress-1>", "<ButtonPress-2>", "<ButtonPress-3>", "<ButtonPress-8>",
                        "<ButtonPress-9>"):
                with contextlib.suppress(tk.TclError):
                    pad.bind(seq, on_click)
            win.update_idletasks()
            x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
            win.geometry(f"+{max(0, x)}+{max(0, y)}")
            win.focus_force()
            with contextlib.suppress(tk.TclError):
                win.grab_set()
            self.capture_window = win

        def reset_binding(self, action: str):
            if not self.set_binding(action, rf.DEFAULT_BINDINGS[action]):
                self.info("Key bindings", "Reset all to defaults instead, or move the conflicting "
                                    "input first.", parent=self.root)

        def reset_all_bindings(self):
            self.bindings = dict(rf.DEFAULT_BINDINGS)
            self.draw_bindings()
            self.changed()

        # Runner and prefix detection
        def detect_runners(self):
            current = self.runner_values.get(self.vars["runner_label"].get(), "auto")
            steam = self.vars["steam_path"].get().strip()
            with self.capture_messages():
                self.runners = rf.discover_runners(Path(steam).expanduser() if steam else None)
            self.fill_runners(current)
            self.log(f"Found {len(self.runners)} runner(s) (same as --list-runners).", "note")
            for r in self.runners:
                self.log(f"  {r.name} [{r.kind}]: {r.executable}")

        def choose_runner_file(self):
            chosen = filedialog.askopenfilename(parent=self.root, title="Choose wine or a Proton 'proton' script",
                                                initialdir=str(Path.home()))
            if not chosen:
                return
            try:
                runner = rf.runner_from_path(Path(chosen), None)
            except rf.ToolError as exc:
                self.error("Runner", str(exc), parent=self.root)
                return
            if not any(r.executable == runner.executable for r in self.runners):
                self.runners.append(runner)
            self.fill_runners(str(runner.executable))
            self.changed()

        def detect_prefixes(self):
            steam = self.vars["steam_path"].get().strip()
            with self.capture_messages():
                found = rf.discover_prefixes(Path(steam).expanduser() if steam else None)
            if not found:
                self.info("Prefixes", "No Wine or Proton prefixes were found. Choose one with "
                                    "Browse, or run the launcher once.", parent=self.root)
                return
            win = tk.Toplevel(self.root, bg=c["card_solid"], padx=20, pady=16)
            win.title("Choose a prefix")
            win.transient(self.root)
            ttk.Label(win, text="Prefixes found (game installed first)", style="CardHead.TLabel").pack(anchor="w")
            lb = tk.Listbox(win, bg=c["field"], fg=c["text"], selectbackground=c["accent_dark"], width=80,
                            height=min(10, len(found)), relief="flat", highlightthickness=0,
                            font=tkfont.nametofont("TkDefaultFont"))
            for cand in found:
                lb.insert("end", cand.label())
            lb.pack(fill="both", expand=True, pady=10)
            lb.selection_set(0)

            def use():
                if lb.curselection():
                    self.vars["wine_prefix"].set(str(found[lb.curselection()[0]].path))
                win.destroy()
            lb.bind("<Double-1>", lambda _e: use())
            ttk.Button(win, text="Use this prefix", style="Accent.TButton", command=use).pack(side="right")
            ttk.Button(win, text="Cancel", command=win.destroy).pack(side="right", padx=8)

        # The game's own settings (settings.xml)
        # Home tab: play, client and server, and what the game starts with
        def build_first_run(self):
            tab = ScrollFrame(self.notebook)
            self.notebook.add(tab, text="  First run  ")
            self.first_tab = tab
            inner = tab.inner
            intro = self.card(inner, "Set up", "Everything the game and the helper need, step by step. Each step is "
                              "also a command-line option (hover over it), and done steps are never redone.")
            intro.pack(fill="x", pady=(0, 18))
            self.first_mode = tk.StringVar(value="first")
            top = ttk.Frame(intro.body, style="Card.TFrame")
            top.pack(fill="x")
            ttk.Label(top, text="What are you doing?", style="CardBold.TLabel").pack(side="left")
            seg = tk.Frame(top, bg=c["line"], padx=1, pady=1)
            seg.pack(side="right")
            modes = (("first", "First time"), ("new", "New computer"), ("again", "Setting up again"))
            for value, label in modes:
                ttk.Radiobutton(seg, text=label, value=value, variable=self.first_mode, style="Seg.TRadiobutton",
                                command=self.refresh_first_run).pack(side="left", padx=(0, 1))
            self.first_explain = ttk.Label(intro.body, text="", style="Muted.TLabel", wraplength=900,
                                           justify="left")
            self.first_explain.pack(anchor="w", pady=(6, 0))
            intro.body.bind("<Configure>", lambda e: self.first_explain.configure(wraplength=max(300, e.width - 4)),
                            add="+")
            steps = self.card(inner, "Steps")
            steps.pack(fill="x", pady=(0, 18))
            self.first_steps = ttk.Frame(steps.body, style="Card.TFrame")
            self.first_steps.pack(fill="x")
            line = ttk.Frame(steps.body, style="Card.TFrame")
            line.pack(fill="x", pady=(12, 0))
            b = ttk.Button(line, text="Do all missing steps", style="Accent.TButton",
                           command=lambda: self.run_in_terminal(["--first-run"], "First-run setup"))
            b.pack(side="left")
            self.tip(b, "Runs every step that isn't done yet, in a terminal (some need your password or take "
                        "minutes), asking before each.\n\nCommand line: --first-run")
            ttk.Button(line, text="Check again", style="Small.TButton",
                       command=self.refresh_first_run).pack(side="left", padx=(8, 0))
            self.first_extra = self.card(inner, "Setting up again")
            self.first_extra_buttons = ttk.Frame(self.first_extra.body, style="Card.TFrame")
            self.first_extra_buttons.pack(fill="x")
            for text, args, terminal, tip in (
                    ("Find prefixes", None, False, "Lists the Wine and Proton prefixes that hold the game."),
                    ("Detect runners", ["--list-runners"], False, "Lists every Wine and Proton build found."),
                    ("Recreate shortcuts", ["--create-shortcuts"], False, "Writes the menu entries, launcher wrapper "
                     "and Steam shortcut again with this computer's paths."),
                    ("Reinstall Wayland worker", ["--reinstall-worker"], True, "Installs the worker again (needs "
                     "your password), registered for you."),
                    ("Check everything", ["--check-files"], False, "The full file and system check.")):
                if args is None:
                    command = self.detect_prefixes
                elif terminal:
                    command = lambda a=args, t=text: self.run_in_terminal(a, t)
                else:
                    command = lambda a=args: self.run_cli(a)
                button = ttk.Button(self.first_extra_buttons, text=text, style="Small.TButton", command=command)
                button.pack(side="left", padx=(0, 8), pady=2)
                self.tip(button, tip + (f"\n\nCommand line: {' '.join(args)}" if args else ""))

        def refresh_first_run(self):
            if not hasattr(self, "first_steps"):
                return
            mode = self.first_mode.get()
            self.first_explain.configure(text={
                "first": "Starting out: pick or create the prefix, put the game's launcher files in it, then do the "
                         "steps below. The window remembers everything when you press Save.",
                "new": "On a new computer: copy your settings folder (" + str(rf.CONFIG_DIR) + ") and your prefix "
                       "over if you like, then check the folders on the Game & runner tab (Clear goes back to the "
                       "detected ones) and do the steps below. Recreate the shortcuts, since paths differ.",
                "again": "Setting up again on this computer: the steps below show what is still in place. Recreate "
                         "the shortcuts or reinstall the worker if they look wrong; Tools has the full cleanup.",
            }[mode])
            if mode == "first":
                self.first_extra.pack_forget()
            else:
                self.first_extra.pack(fill="x", pady=(0, 18))
            for child in self.first_steps.winfo_children():
                child.destroy()
            values = self.values_or_none() or self.saved_values
            try:
                settings, runner, prefix, install = self.resolve(values)
                with self.capture_messages():
                    steps = rf.first_run_steps(settings, runner, prefix, install)
            except rf.ToolError as exc:
                ttk.Label(self.first_steps, text=f"Can't check yet: {exc}", style="Error.TLabel").pack(anchor="w")
                return
            terminal_steps = {"dotnet48", "worker", "dotnet8", "prefix"}
            paths = [a for a in cli_args_for(values) if a]
            for key, what, done, command in steps:
                row = ttk.Frame(self.first_steps, style="Card.TFrame")
                row.pack(fill="x", pady=3)
                tk.Label(row, text="✔" if done else "○", bg=c["card_solid"], fg=c["ok"] if done else c["warn"],
                         font=self.f_bold, width=2).pack(side="left")
                ttk.Label(row, text=what, style="Card.TLabel").pack(side="left", padx=(6, 0))
                if command and not done:
                    args = list(command[len(rf.companion_argv()):]) if tuple(command[:len(rf.companion_argv())]) \
                        == rf.companion_argv() else None
                    if args is not None:
                        if key in terminal_steps:
                            action = lambda a=args + paths, w=what: self.run_in_terminal(a, w)
                        else:
                            action = lambda a=args + paths: self.run_cli(a, on_done=lambda _s: self.refresh_first_run())
                        b = ttk.Button(row, text="Do it", style="Small.TButton", command=action)
                        b.pack(side="right")
                        self.tip(b, f"Command line: {' '.join(args)}")
                elif not done:
                    ttk.Label(row, text={"runner": "Install Wine or Proton (GE-Proton works well)",
                                         "game": "Unzip the game's launcher here"}.get(key, ""),
                              style="Muted.TLabel").pack(side="right")

        def build_home(self):
            tab = ScrollFrame(self.notebook)
            self.notebook.add(tab, text="  Home  ")
            grid = tab.inner
            grid.columnconfigure(0, weight=1, uniform="col")
            grid.columnconfigure(1, weight=1, uniform="col")

            play = self.card(grid, "Play")
            play.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, 18))
            line = ttk.Frame(play.body, style="Card.TFrame")
            line.pack(fill="x", pady=(6, 0))
            self.launch_button = ttk.Button(line, text="▶  Launch game", style="Launch.TButton", command=self.launch)
            self.launch_button.pack(side="left")
            text = ttk.Frame(line, style="Card.TFrame")
            text.pack(side="left", fill="x", expand=True, padx=(20, 0))
            self.home_runs = ttk.Label(text, text="", style="CardBold.TLabel")
            self.home_runs.pack(anchor="w")
            ttk.Label(text, text="Starts the game with the helper and your saved settings. Unsaved changes are "
                                 "offered for saving first.", style="Muted.TLabel", wraplength=640,
                      justify="left").pack(anchor="w", pady=(2, 0))

            # Shown only when the Wayland worker needs installing or reinstalling.
            self.home_worker = ttk.Frame(grid, style="Card.TFrame", padding=(18, 12, 18, 12))
            self.home_worker.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(0, 18))
            ttk.Label(self.home_worker, text="⚠", style="Warn.TLabel").pack(side="left", padx=(0, 12))
            self.home_worker_button = ttk.Button(self.home_worker, text="Reinstall worker", style="Accent.TButton",
                                                 command=self.worker_button)
            self.home_worker_button.pack(side="right", padx=(12, 0))
            # With the worker missing: start without Wayland input handling from now on (saved).
            self.home_worker_off = ttk.Button(self.home_worker, text="Turn off Wayland input",
                                              command=self.wayland_input_off)
            self.home_worker_text = ttk.Label(self.home_worker, text="", style="Card.TLabel", wraplength=760,
                                              justify="left")
            self.home_worker_text.pack(side="left", fill="x", expand=True)
            self.home_worker.grid_remove()

            client = self.card(grid, "Game client", "Its version, and whether it matches what the official "
                                                    "launcher installed.")
            client.grid(row=2, column=0, sticky="nsew", padx=(0, 9), pady=(0, 18))
            self.home_client = ttk.Label(client.body, text="Not checked yet", style="Big.TLabel")
            self.home_client.pack(anchor="w", pady=(4, 2))
            self.home_client_note = ttk.Label(client.body, text="", style="Muted.TLabel", wraplength=480,
                                              justify="left")
            self.home_client_note.pack(anchor="w")

            server = self.card(grid, "Game server", "Whether the game's server answers. Its address is never "
                                                    "shown.")
            server.grid(row=2, column=1, sticky="nsew", padx=(9, 0), pady=(0, 18))
            line = ttk.Frame(server.body, style="Card.TFrame")
            line.pack(anchor="w", pady=(4, 2))
            self.home_dot = tk.Canvas(line, width=16, height=16, bg=c["card_solid"], highlightthickness=0, bd=0)
            self.home_dot.create_oval(2, 2, 14, 14, fill=c["info"], outline="", tags="dot")
            self.home_dot.pack(side="left", padx=(0, 8))
            self.home_server = ttk.Label(line, text="Not checked yet", style="Big.TLabel")
            self.home_server.pack(side="left")
            self.home_server_note = ttk.Label(server.body, text="", style="Muted.TLabel", wraplength=480,
                                              justify="left")
            self.home_server_note.pack(anchor="w")
            for box in (self.home_client_note, self.home_server_note):
                box.master.bind("<Configure>", lambda e, b=box: b.configure(wraplength=max(200, e.width - 4)),
                                add="+")

            setup = self.card(grid, "Setup", "What Launch game uses. Change it in Game & runner.")
            setup.grid(row=3, column=0, columnspan=2, sticky="nsew")
            table = ttk.Frame(setup.body, style="Card.TFrame")
            table.pack(fill="x", pady=(4, 0))
            table.columnconfigure(1, weight=1)
            self.home_setup = {}
            for row, (key, title) in enumerate((("launcher", "Starts with"), ("runner", "Runner"), ("prefix", "Prefix"),
                                                ("install", "Game folder"), ("backend", "Input"))):
                ttk.Label(table, text=title, style="Muted.TLabel").grid(row=row, column=0, sticky="w",
                                                                         padx=(0, 18), pady=3)
                self.home_setup[key] = ttk.Label(table, text="", style="Card.TLabel")
                self.home_setup[key].grid(row=row, column=1, sticky="w", pady=3)
            ttk.Button(setup.body, text="Open Game & runner", style="Small.TButton",
                       command=lambda: self.notebook.select(self.game_tab)).pack(anchor="e", pady=(8, 0))
            self.show_home_status()

        def refresh_home_setup(self):
            """Fill the Home tab's Setup table from the saved settings (what Launch game uses)."""
            values = self.saved_values
            runner = prefix = install = _settings = None
            try:
                _settings, runner, prefix, install = self.resolve(values)
            except rf.ToolError as exc:
                self.home_setup["prefix"].configure(text=f"not found ({exc})")
            if runner is not None:
                self.home_setup["runner"].configure(text=f"{runner.name}  [{runner.kind}]")
            elif prefix is not None:
                self.home_setup["runner"].configure(text="none found: choose one in Game & runner")
            if prefix is not None:
                self.home_setup["prefix"].configure(text=str(prefix))
            self.home_setup["install"].configure(text=str(install) if install else "")
            gate = values.get("launch_with", "official") == "chaosgate"
            self.home_setup["launcher"].configure(text="ChaosGate (plugins, HD textures, ultrawide)" if gate
                                                  else "The official launcher")
            backend = values.get("backend", "auto")
            self.input_by_mod = _settings is not None and prefix is not None and rf.mod_input_on(_settings, prefix)
            self.home_setup["backend"].configure(text="Mouse Look & Buttons, in game (no helper or worker needed)"
                                                 if self.input_by_mod else {"auto": "Automatic"}.get(backend, backend))
            self.home_runs.configure(text=("Ready: " + self.home_setup["runner"].cget("text"))
                                     if runner is not None else "No runner found yet")
            self.refresh_worker_state()
            self.apply_input_lock()
            if self.input_by_mod and not rf.notice_seen(MOD_INPUT_NOTICE):
                self.root.after(300, self.mod_input_notice)

        def mod_input_notice(self):
            """Once: with Mouse Look & Buttons, the companion's input control outside the game isn't needed."""
            if rf.notice_seen(MOD_INPUT_NOTICE) or not getattr(self, "input_by_mod", False):
                return
            rf.mark_notice_seen(MOD_INPUT_NOTICE)
            worker = rf.is_wayland_worker_installed()
            self.notebook.select(0)
            text = ("Mouse Look & Buttons is on in ChaosGate. It does mouse look (F8), scroll zoom (F9) and your key "
                    "and mouse bindings inside the game, on X11 and Wayland alike, so you no longer need input "
                    "control outside the game.\n\n"
                    "The companion's own input control is off while the mod is in use: the X11 helper and the Wayland "
                    "worker aren't started. The Controls and Keys pages are put away on the Tools tab (Open input "
                    "controls), and come back to their tabs by themselves if you switch the mod off or remove it. Your "
                    "settings are kept.")
            if worker:
                text += ("\n\nThe Wayland input worker is installed and isn't needed any more, so it is removed now. "
                         "That asks for your password in a terminal.")
            self.info("Input is now done in game", text, parent=self.root)
            if worker:
                self.uninstall_worker()

        def apply_input_lock(self):
            """While Mouse Look & Buttons does the input in game: the Controls and Keys tabs are hidden (Tools opens
            them in a window of their own), with a note on them, and the Tools tab's python-xlib and worker installs
            are greyed out. Without the mod everything is back where it was, the window closed."""
            locked = bool(getattr(self, "input_by_mod", False))
            if not locked and self.input_window_open:
                self.close_input_window()
            self.sync_input_tabs()
            if locked == getattr(self, "input_locked", None):
                return
            self.input_locked = locked
            for widget in self.input_areas:
                with contextlib.suppress(tk.TclError):
                    widget.state(["disabled"] if locked else ["!disabled"])
            if locked:
                self.input_card.grid()
            else:
                self.input_card.grid_remove()
            for banner in self.input_banners:
                gridded = getattr(banner, "_grid", False)
                if locked:
                    if gridded:
                        banner.grid()
                    else:
                        banner.pack(fill="x", pady=(0, 12), before=banner._before)
                elif gridded:
                    banner.grid_remove()
                else:
                    banner.pack_forget()

        def sync_input_tabs(self):
            """Hide the Controls and Keys tabs while the mod does the input (unless they're in their window)."""
            if self.input_window_open:
                return
            hide = bool(getattr(self, "input_by_mod", False))
            for tab in (self.controls_tab, self.keys_tab):
                state = self.notebook.tab(tab, "state")
                if hide and state != "hidden":
                    if self.notebook.select() == str(tab):
                        self.notebook.select(self.tools_tab)
                    self.notebook.hide(tab)
                elif not hide and state == "hidden":
                    self.notebook.add(tab)  # shown again, in its place

        def open_input_window(self):
            """The Controls and Keys pages in a window of their own (they leave the main window while it's open)."""
            holder = self.input_holder
            if self.input_window_open:
                self.root.tk.call("wm", "deiconify", holder)
                holder.tkraise()
                return
            for tab in (self.controls_tab, self.keys_tab):
                self.notebook.forget(tab)
            self.input_tabs.add(self.controls_tab, text=CONTROLS_TAB)
            self.input_tabs.add(self.keys_tab, text=KEYS_TAB)
            self.root.wm_manage(holder)
            wm = lambda *a: self.root.tk.call("wm", a[0], holder, *a[1:])
            wm("title", "Companion input controls")
            wm("geometry", f"{min(1200, self.root.winfo_width())}x{min(820, self.root.winfo_height())}")
            wm("protocol", "WM_DELETE_WINDOW", self.root.register(self.close_input_window))
            with contextlib.suppress(tk.TclError):
                wm("transient", self.root)
            self.input_window_open = True

        def close_input_window(self):
            """Put the pages back into their tabs (hidden again while the mod does the input)."""
            if not self.input_window_open:
                return
            for tab in (self.controls_tab, self.keys_tab):
                self.input_tabs.forget(tab)
            self.root.wm_forget(self.input_holder)
            at = self.notebook.index(self.first_tab) + 1
            self.notebook.insert(at, self.controls_tab, text=CONTROLS_TAB)
            self.notebook.insert(at + 1, self.keys_tab, text=KEYS_TAB)
            self.input_window_open = False
            self.sync_input_tabs()

        def refresh_worker_state(self):
            """Show the Home tab's worker warning when the Wayland worker needs installing or reinstalling."""
            text, button = worker_notice(rf, self.saved_values.get("backend", "auto"), getattr(self, "input_by_mod", False),
                                         bool(self.saved_values.get("wayland_input", True)))
            if text:
                self.home_worker_text.configure(text=text)
                self.home_worker_button.configure(text=button)
                if button == "Install worker":
                    self.home_worker_off.pack(side="right", padx=(12, 0), after=self.home_worker_button)
                else:
                    self.home_worker_off.pack_forget()
                self.home_worker.grid()
            else:
                self.home_worker.grid_remove()

        def resolve(self, values: dict):
            """resolve_paths_quietly for these values, asked once per run of the window (cleared on reload).

            It scans Steam libraries and prefixes; the Home tab, the Game settings tab and the client
            check all need the same answer at startup."""
            args = cli_args_for(values)
            try:
                stamp = rf.CONFIG_PATH.stat().st_mtime_ns
            except OSError:
                stamp = 0
            key = (tuple(args), stamp)
            if key not in self.resolved:
                with self.capture_messages():
                    try:
                        self.resolved[key] = rf.resolve_paths_quietly(rf.build_parser().parse_args(args))
                    except rf.ToolError as exc:
                        self.resolved[key] = exc
            answer = self.resolved[key]
            if isinstance(answer, Exception):
                raise answer
            return answer

        def check_game_status(self):
            if self.home_checking:
                return
            found = self.game_install(quiet=True)
            if found is None:
                self.home_client.configure(text="Unknown", style="Big.TLabel")
                self.home_client_note.configure(text="The game folder wasn't found; set it in Game & runner.")
                return
            install = found[2]
            self.home_checking = True
            for label in (self.home_client, self.home_server):
                label.configure(text="Checking…", style="Big.TLabel")
            result: dict = {}

            def work():
                try:
                    info = rf.client_info(install)
                    result["done"] = (info, rf.probe_server(info.endpoint) if info.endpoint else None)
                except Exception as exc:  # noqa: BLE001 - shown in the window, never fatal
                    result["done"] = (rf.ClientInfo(None, problem=str(exc)), None)

            def poll():
                if "done" not in result:
                    self.root.after(100, poll)
                    return
                self.home_checking = False
                self.home_result = result["done"]
                self.home_checked_at = time.strftime("%H:%M")
                with contextlib.suppress(tk.TclError):
                    self.show_home_status()
            threading.Thread(target=work, daemon=True).start()
            self.root.after(100, poll)

        def show_home_status(self):
            if self.home_result is None:
                return
            info, up = self.home_result
            texts = home_status_texts(rf, info, up)
            (client, client_style, client_note), (server, server_style, server_note) = texts
            self.home_client.configure(text=client, style=client_style)
            self.home_client_note.configure(text=client_note)
            self.home_server.configure(text=server, style=server_style)
            if self.home_checked_at:
                server_note += f"\nChecked at {self.home_checked_at}; checked again every 10 minutes."
            self.home_server_note.configure(text=server_note)
            colour = {"Ok.TLabel": c["ok"], "Bad.TLabel": c["error"]}.get(server_style, c["info"])
            self.home_dot.itemconfigure("dot", fill=colour)
            self.header_server.configure(text=f"● Server {server.lower()}", fg=colour)

        def auto_refresh_worker(self):
            """Every minute: whether the worker still needs a reinstall (cheap: one small file)."""
            try:
                self.refresh_worker_state()
            except tk.TclError:  # the window is closing
                return
            self.root.after(WORKER_REFRESH_MS, self.auto_refresh_worker)

        def auto_refresh(self):
            """Every 10 minutes: the server again (the client too only when it was never checked)."""
            try:
                if self.home_result is None:
                    self.check_game_status()
                elif not self.home_checking:
                    self.check_server()
            except tk.TclError:  # the window is closing
                return
            self.root.after(SERVER_REFRESH_MS, self.auto_refresh)

        def check_server(self):
            """Probe the server again in the background, keeping the client result."""
            info = self.home_result[0]
            if not info.endpoint:
                return
            self.home_checking = True
            result: dict = {}
            threading.Thread(target=lambda: result.setdefault("up", rf.probe_server(info.endpoint)),
                             daemon=True).start()

            def poll():
                if "up" not in result:
                    self.root.after(100, poll)
                    return
                self.home_checking = False
                self.home_result = (info, result["up"])
                self.home_checked_at = time.strftime("%H:%M")
                with contextlib.suppress(tk.TclError):
                    self.show_home_status()
            self.root.after(100, poll)

        # Passwordless worker start (Tools tab)
        def check_passwordless(self):
            """Ask sudo in the background whether the worker starts without a password."""
            result: dict = {}
            threading.Thread(target=lambda: result.setdefault("on", rf.is_wayland_worker_installed()
                                                              and rf.can_run_worker_passwordless()),
                             daemon=True).start()

            def poll():
                if "on" not in result:
                    self.root.after(100, poll)
                    return
                self.passwordless = result["on"]
                with contextlib.suppress(tk.TclError):
                    self.show_passwordless()
            self.root.after(100, poll)

        def show_passwordless(self):
            if self.passwordless is None:
                text = "Checking whether the worker starts without a password…"
            elif self.passwordless:
                text = ("On: the Wayland worker starts without a password, for you only. Another program running "
                        "as you could start it too, but the worker then still works only for you AND only while "
                        "your game (or its launcher, or ChaosGate) runs: before that it opens no keyboard or mouse, "
                        "and it stops once the game has closed. Removing the rule makes sudo ask for your password "
                        "at each launch.")
            else:
                text = "Off: sudo asks for your password each time the Wayland worker starts."
            self.pw_text.configure(text=text, foreground=c["warn"] if self.passwordless else c["muted"])
            self.pw_button.state(["!disabled"] if self.passwordless else ["disabled"])

        def remove_passwordless(self):
            if not self.ask("Remove passwordless rule", "Remove the sudo rule that lets the Wayland "
                                       "worker start without a password? sudo then asks for your password at each "
                                       "launch. This needs your password once, in a terminal.", parent=self.root):
                return
            if not self.run_in_terminal(["--remove-passwordless"], "Removing the passwordless rule"):
                self.info("Remove passwordless rule", "This needs sudo, so run it in a terminal:\n\n"
                                    f"python3 {companion} --remove-passwordless", parent=self.root)
                return
            self.passwordless = None
            self.show_passwordless()
            self.root.after(15000, self.check_passwordless)

        def tab_changed(self, _event=None):
            """Fill the Game settings tab when first shown; check the sudo rule again on the Tools tab; re-read
            ChaosGate's plugins on its tab."""
            try:
                current = self.notebook.select()
            except tk.TclError:
                return
            if current == str(self.gs_tab) and not self.gs_loaded:
                self.load_game_settings()
            elif current == str(self.tools_tab):
                self.check_passwordless()
            elif current == str(getattr(self, "first_tab", "")):
                self.refresh_first_run()
            elif current == str(getattr(self, "game_tab", "")):
                self.refresh_detected()
            elif current == str(getattr(self, "gate_tab", "")):
                self.refresh_chaosgate()  # plugins installed in game since the window opened

        def build_game_settings(self):
            tab = ttk.Frame(self.notebook, style="Bg.TFrame", padding=(16, 12, 16, 10))
            self.notebook.add(tab, text="  Game settings  ")
            self.gs_tab = tab
            head = ttk.Frame(tab, style="Bg.TFrame")
            head.pack(fill="x")
            ttk.Label(head, text="The game's own settings", font=self.f_head, foreground=c["accent"]).pack(side="left")
            self.gs_apply_button = ttk.Button(head, text="Apply to game", style="Accent.TButton",
                                              command=self.apply_game_settings)
            self.gs_apply_button.pack(side="right")
            ttk.Button(head, text="Reload from game", command=self.load_game_settings).pack(side="right", padx=8)
            ttk.Button(head, text="Page to defaults", command=self.game_page_defaults).pack(side="right")
            self.gs_status = ttk.Label(head, text="", style="BgMuted.TLabel")
            self.gs_status.pack(side="right", padx=12)
            self.gs_path = ttk.Label(tab, text="", style="BgMuted.TLabel", wraplength=1000, justify="left")
            self.gs_path.pack(fill="x", pady=(2, 8))
            self.gs_book = ttk.Notebook(tab)
            self.gs_book.pack(fill="both", expand=True)
            self.gs_book.bind("<<NotebookTabChanged>>", lambda _e: self.ensure_game_page(self.current_game_page()),
                              add="+")
            self.gs_pending: dict[str, tuple] = {}  # page -> (parent, options) not built yet
            self.gs_vars: dict[str, tk.StringVar] = {}
            self.gs_initial: dict[str, str] = {}
            self.gs_rows: dict[str, ttk.Frame] = {}
            self.gs_pages: dict[str, ScrollFrame] = {}
            self.gs_options: list = []
            self.gs_values: dict[str, str] = {}
            self.gs_install = None

        def game_install(self, quiet: bool = False) -> tuple[object, Path, Path] | None:
            """(settings, prefix, install) for the window's current values, or None after logging why
            (unless quiet: the Home tab's check at startup doesn't repeat what the Game settings tab says)."""
            values = self.values_or_none() or self.saved_values
            try:
                settings, _runner, prefix, install = self.resolve(values)
            except rf.ToolError as exc:
                if not quiet:
                    self.log(f"error: {exc}", "err")
                return None
            return settings, prefix, install

        def load_game_settings(self):
            found = self.game_install()
            install = found[2] if found else None
            current = rf.read_game_settings(install) if install else None
            for page in list(self.gs_pages.values()):
                page.destroy()
            self.gs_pages.clear()
            self.gs_rows.clear()
            self.gs_vars.clear()
            self.gs_pending.clear()
            self.gs_initial = {}
            self.gs_loaded = True
            self.gs_values = current.values if current else {}
            self.gs_options = rf.game_options_for(self.gs_values)
            self.gs_install = install
            if current is None or current.text is None:
                reason = current.problem if current else "no game folder"
                self.gs_path.configure(text=f"{current.path if current else ''} {reason}. Start the game once, "
                                            "or set the game folder in Game & runner.")
            else:
                self.gs_path.configure(text=f"{current.path}  ·  changes are written when you press Apply, with the "
                                            "game closed; the first change keeps the original as "
                                            "settings.xml.refragmented-orig.bak.")
            for page in rf.GAME_SETTING_PAGES:
                rows = [o for o in self.gs_options if o.page == page]
                if not rows:
                    continue
                frame = ScrollFrame(self.gs_book)
                self.gs_book.add(frame, text=f" {page} ")
                self.gs_pages[page] = frame
                card = self.card(frame.inner, page, "Values in this file the game would refuse are shown in red."
                                 if page != "Other" else "Settings this helper doesn't know yet, shown as they are.")
                card.pack(fill="x")
                self.gs_pending[page] = (card.body, rows)  # rows are built when the page is first shown
            self.ensure_game_page(self.current_game_page())
            self.game_settings_changed()

        def current_game_page(self) -> str | None:
            try:
                tab = self.gs_book.select()
            except tk.TclError:
                return None
            return next((p for p, f in self.gs_pages.items() if str(f) == str(tab)), None)

        def ensure_game_page(self, page: str | None):
            """Build a page's rows the first time it is needed (115 rows at once made the window slow)."""
            if page not in self.gs_pending:
                return
            parent, rows = self.gs_pending.pop(page)
            for option in rows:
                self.game_setting_row(parent, option)
                self.gs_initial[option.key] = self.gs_vars[option.key].get()
            self.game_settings_changed()

        def ensure_game_row(self, key: str):
            page = next((p for p, (_parent, rows) in self.gs_pending.items() if any(o.key == key for o in rows)), None)
            self.ensure_game_page(page)

        def ensure_all_game_pages(self):
            for page in list(self.gs_pending):
                self.ensure_game_page(page)

        def game_setting_row(self, parent, option):
            row = ttk.Frame(parent, style="Card.TFrame")
            row.pack(fill="x", pady=5)
            stored = rf.current_game_value(option, self.gs_values)
            var = tk.StringVar(value=game_widget_text(rf, option, stored))
            self.gs_vars[option.key] = var
            self.gs_rows[option.key] = row
            right = ttk.Frame(row, style="Card.TFrame")
            right.pack(side="right", padx=(12, 0))
            labels = [label for _v, label in option.choices]
            if option.kind == "bool":
                bvar = tk.BooleanVar(value=var.get() == "true")

                def to_text(*_args, b=bvar, v=var):
                    text = "true" if b.get() else "false"
                    if v.get() != text:
                        v.set(text)

                def to_bool(*_args, b=bvar, v=var):
                    if b.get() != (v.get() == "true"):
                        b.set(v.get() == "true")
                bvar.trace_add("write", to_text)
                var.trace_add("write", to_bool)
                ToggleSwitch(right, bvar).pack(side="right")
                row.toggle_var = bvar
            elif option.kind == "choice":
                values = labels if var.get() in labels else labels + [var.get()]
                ttk.Combobox(right, textvariable=var, values=values, state="readonly", width=24).pack(side="right")
            elif option.kind == "color":
                swatch = tk.Label(right, width=3, relief="flat", bg=var.get() if var.get().startswith("#") else "#000")
                swatch.pack(side="right", padx=(6, 0))

                def pick(v=var, s=swatch):
                    chosen = self.pick_color(v.get(), option.label)
                    if chosen:
                        v.set(chosen)
                ttk.Button(right, text="Pick…", style="Small.TButton", command=pick).pack(side="right", padx=(6, 0))
                ttk.Entry(right, textvariable=var, width=9).pack(side="right")

                def recolor(*_args, v=var, s=swatch):
                    with contextlib.suppress(tk.TclError):
                        s.configure(bg=v.get())
                var.trace_add("write", recolor)
            elif option.kind == "resolution":
                def match_monitor(v=var):
                    size = screen_size() or f"{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}"
                    v.set(size)
                ttk.Button(right, text="Match my monitor", style="Small.TButton",
                           command=match_monitor).pack(side="right", padx=(6, 0))
                ttk.Combobox(right, textvariable=var, values=[v for v, _l in option.choices], width=12).pack(side="right")
            elif option.kind in ("int", "number") and option.low is not None and option.high is not None:
                self.game_slider(right, option, var, labels)
            elif option.choices:  # numbers with the game's own presets; any value in range can be typed
                ttk.Combobox(right, textvariable=var, values=labels, width=18).pack(side="right")
            else:
                width = 10 if option.kind in ("int", "number") else 28
                ttk.Entry(right, textvariable=var, width=width).pack(side="right")
            limits = (f"  {option.low:g} to {option.high:g}." if option.kind in ("int", "number")
                      and option.low is not None and option.high is not None else "")
            when = ""
            if option.condition:
                cond = rf.GAME_OPTION_BY_KEY.get(option.condition[0])
                when = f"  Used when {cond.label if cond else option.condition[0]} is " \
                       f"{game_widget_text(rf, cond, option.condition[1]) if cond else option.condition[1]}."
            default = game_widget_text(rf, option, option.default)
            text = (option.help + "  " if option.help else "") + f"Default: {default}." + limits + when
            # Wrap by the row's width, which the page sets; wrapping by the text's own frame can oscillate.
            box = ttk.Frame(row, style="Card.TFrame")
            ttk.Label(box, text=option.label, style="CardBold.TLabel").pack(anchor="w")
            help_label = ttk.Label(box, text=text, style="Muted.TLabel", wraplength=420, justify="left")
            help_label.pack(anchor="w")
            box.pack(side="left", fill="x", expand=True)
            row.bind("<Configure>", lambda e, h=help_label, r=right: h.configure(
                wraplength=max(200, e.width - r.winfo_reqwidth() - 24)), add="+")
            row.error = ttk.Label(row, text="", style="Error.TLabel")
            # ↺ goes back to the game's default; shown only while the value differs from it.
            reset = tk.Label(right, text="↺", width=2, bg=c["card_solid"], fg=c["accent"], cursor="hand2",
                             font=self.f_value)
            reset.pack(side="right", padx=(0, 8))
            reset.bind("<Button-1>", lambda _e, o=option, v=var: self.game_default_off(o, v.get())
                       and v.set(game_widget_text(rf, o, o.default)))
            self.tip(reset, f"Back to the game's default ({default})")

            def show_reset(*_a, o=option, v=var, r=reset):
                off = self.game_default_off(o, v.get())
                r.configure(text="↺" if off else " ", cursor="hand2" if off else "")
            var.trace_add("write", show_reset)
            show_reset()
            self.tip(box, f"{option.label}\n\n{text}\n\nCommand line: --set-game-setting {option.key}=VALUE "
                          f"(VALUE 'default' resets it)")
            var.trace_add("write", lambda *_: self.game_settings_changed())

        def game_default_off(self, option, text: str) -> bool:
            """True when a game setting's widget holds something other than the game's default."""
            default_text = game_widget_text(rf, option, option.default)
            if str(text).strip() == default_text.strip():
                return False
            try:
                return rf.normalize_game_value(option, game_widget_value(rf, option, text)) != \
                    rf.normalize_game_value(option, option.default)
            except ValueError:
                return True

        def game_slider(self, parent, option, var: tk.StringVar, labels: list[str]):
            """A number as a slider between the game's minimum and maximum, with its value (and presets) beside."""
            low, high = float(option.low), float(option.high)
            whole = option.kind == "int"
            step = 1.0 if whole else float(option.step or 0.05)
            if not whole and (high - low) / step > 2000:  # huge ranges (draw distance): coarser slider steps
                step = (high - low) / 1000
            decimals = 0 if whole else max(0, -int(math.floor(math.log10(step))) if step < 1 else 0)
            dvar = tk.DoubleVar()
            guard = {"busy": False}

            def text_for(x: float) -> str:
                x = min(high, max(low, x))
                if whole:
                    raw = str(int(round(x)))
                else:
                    raw = f"{round(round((x - low) / step) * step + low, decimals + 1):.{max(decimals, 1)}f}"
                    raw = raw.rstrip("0").rstrip(".") if "." in raw else raw
                    raw = raw if "." in raw else raw + ".0"
                return game_widget_text(rf, option, raw)

            def from_scale(*_a):
                if guard["busy"]:
                    return
                guard["busy"] = True
                new = text_for(dvar.get())
                if var.get() != new:
                    var.set(new)
                guard["busy"] = False

            def from_text(*_a):
                if guard["busy"]:
                    return
                try:
                    number = float(game_widget_value(rf, option, var.get()))
                except ValueError:
                    return
                guard["busy"] = True
                dvar.set(min(high, max(low, number)))
                guard["busy"] = False
            if option.choices:
                ttk.Combobox(parent, textvariable=var, values=labels, width=14).pack(side="right", padx=(6, 0))
            else:
                ttk.Entry(parent, textvariable=var, width=8, justify="right").pack(side="right", padx=(6, 0))
            ttk.Label(parent, text=f"{high:g}", style="Muted.TLabel").pack(side="right")
            ttk.Scale(parent, from_=low, to=high, variable=dvar, orient="horizontal", length=220).pack(
                side="right", padx=4)
            ttk.Label(parent, text=f"{low:g}", style="Muted.TLabel").pack(side="right")
            dvar.trace_add("write", from_scale)
            var.trace_add("write", from_text)
            from_text()

        def game_settings_texts(self) -> dict:
            return {k: v.get() for k, v in self.gs_vars.items()}

        def game_settings_changed(self):
            wanted = game_settings_wanted(rf, self.gs_options, self.gs_initial, self.game_settings_texts())
            problems = 0
            options = {o.key: o for o in self.gs_options}
            for key, row in self.gs_rows.items():
                text = self.gs_vars[key].get()
                try:
                    rf.normalize_game_value(options[key], game_widget_value(rf, options[key], text))
                    row.error.pack_forget()
                except ValueError as exc:
                    problems += 1
                    row.error.configure(text=str(exc))
                    row.error.pack(side="bottom", anchor="w")
            if self.gs_install is None or not self.gs_values and not self.gs_options:
                self.gs_status.configure(text="")
            elif problems:
                self.gs_status.configure(text=f"⚠ {problems} value(s) the game would refuse")
            else:
                self.gs_status.configure(text=f"● {len(wanted)} change(s) to apply" if wanted else "✓ As in the game")
            self.gs_apply_button.state(["!disabled"] if wanted and not problems else ["disabled"])

        def game_page_defaults(self):
            page = self.current_game_page()
            for option in self.gs_options:
                if option.page == page and option.page != "Other":
                    self.gs_vars[option.key].set(game_widget_text(rf, option, option.default))

        def apply_game_settings(self) -> bool:
            if self.gs_install is None:
                return False
            if rf.game_is_running():
                self.info("Game settings", "Close the game first: it saves its own settings when it exits, "
                                    "which would undo these changes.", parent=self.root)
                return False
            wanted = game_settings_wanted(rf, self.gs_options, self.gs_initial, self.game_settings_texts())
            try:
                _count, message = rf.write_game_settings(self.gs_install, wanted)
            except (ValueError, OSError) as exc:
                self.error("Game settings", str(exc), parent=self.root)
                return False
            self.log(message, "note")
            self.load_game_settings()
            return True

        # ChaosGate
        def gate_cli(self, args: list[str], on_done=None):
            """Run a ChaosGate or game-settings option with the window's current paths (saved or not)."""
            values = self.values_or_none() or self.saved_values
            paths = [a for a in cli_args_for(values) if a]  # harmless here: these options never save anything
            self.run_cli(args + paths, on_done=on_done or (lambda _s: self.refresh_chaosgate()))

        def build_chaosgate(self):
            tab = ScrollFrame(self.notebook)
            self.notebook.add(tab, text="  ChaosGate  ")
            self.gate_tab = tab
            inner = tab.inner
            inner.columnconfigure(0, weight=1, uniform="g")
            inner.columnconfigure(1, weight=1, uniform="g")
            about = self.card(inner, "ChaosGate", "An optional launcher for this game with an in-game plugin manager "
                              "(Insert): HD texture packs with BC1/BC3 art, ultrawide, the CRT plugin and UI mods such "
                              "as ItemIcons, which shows armour slot and weight on armour icons. It runs in the game's "
                              "prefix; the helper installs it, starts the game through it and manages its files.")
            about.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, 18))
            self.segment_row(about.body, "launch_with", "Start the game with", [
                ("official", "Official launcher", "The game's own launcher, as before."),
                ("chaosgate", "ChaosGate", "ChaosGate's launcher opens; press Play there. Needs ChaosGate and the "
                                           ".NET 8 Desktop Runtime in the prefix (buttons below). Save settings "
                                           "to keep the choice."),
            ])
            self.path_row(about.body, "chaosgate_dir", "ChaosGate folder", "Where ChaosGate.exe is.",
                          f"found in <prefix>/{rf.CHAOSGATE_SUBDIR} and similar places")
            buttons = ttk.Frame(about.body, style="Card.TFrame")
            buttons.pack(fill="x", pady=(8, 0))
            for text, args, style in (("Install or update ChaosGate", ["--install-chaosgate"], "Accent.TButton"),
                                      ("Install .NET 8 runtime", ["--install-dotnet"], "TButton"),
                                      ("Point it at this game", ["--chaosgate-set-game-folder"], "TButton"),
                                      ("Check ChaosGate", ["--chaosgate-status"], "TButton")):
                ttk.Button(buttons, text=text, style=style,
                           command=lambda a=args: self.gate_cli(a)).pack(side="left", padx=(0, 8))
            self.gate_summary = ttk.Label(about.body, text="", style="Muted.TLabel", wraplength=900, justify="left")
            self.gate_summary.pack(anchor="w", pady=(8, 0))

            plugins = self.card(inner, "Plugins", "Switching a plugin here takes effect at the next game start; in "
                                "game use the plugin manager (Insert). Official plugins, ItemIcons included, install "
                                "from there, signed and checked by ChaosGate.")
            plugins.grid(row=1, column=0, sticky="nsew", padx=(0, 9), pady=(0, 18))
            self.plugin_tree = ttk.Treeview(plugins.body, columns=("version", "state", "source"), show="tree headings",
                                            height=9, selectmode="browse")
            self.plugin_tree.heading("#0", text="Plugin", anchor="w")
            self.plugin_tree.column("#0", width=200, anchor="w")
            for col, text, width in (("version", "Version", 70), ("state", "State", 120), ("source", "Source", 200)):
                self.plugin_tree.heading(col, text=text, anchor="w")
                self.plugin_tree.column(col, width=width, anchor="w")
            self.plugin_tree.pack(fill="both", expand=True)
            self.plugin_detail = ttk.Label(plugins.body, text="", style="Muted.TLabel", wraplength=500, justify="left")
            self.plugin_detail.pack(anchor="w", pady=(6, 0))
            self.plugin_tree.bind("<<TreeviewSelect>>", self.show_plugin)
            line = ttk.Frame(plugins.body, style="Card.TFrame")
            line.pack(fill="x", pady=(8, 0))
            ttk.Button(line, text="Turn on", style="Small.TButton",
                       command=lambda: self.switch_plugin(True)).pack(side="left")
            ttk.Button(line, text="Turn off", style="Small.TButton",
                       command=lambda: self.switch_plugin(False)).pack(side="left", padx=6)
            ttk.Button(line, text="Add plugin or texture pack zip…", style="Small.TButton",
                       command=self.add_plugin_zip).pack(side="left")
            ttk.Button(line, text="Refresh", style="Small.TButton",
                       command=self.refresh_chaosgate).pack(side="right")

            side = ttk.Frame(inner, style="Bg.TFrame")
            side.grid(row=1, column=1, sticky="nsew", padx=(9, 0), pady=(0, 18))
            repos = self.card(side, "Third-party plugin lists", "Plugins from these show a THIRD-PARTY badge and "
                              "update only from their own list. ChaosGate doesn't check them.")
            repos.pack(fill="x", pady=(0, 18))
            self.repo_list = tk.Listbox(repos.body, height=4, bg=c["field"], fg=c["text"], relief="flat",
                                        highlightthickness=0, selectbackground=c["accent_dark"])
            self.repo_list.pack(fill="x")
            self.repo_entry = tk.StringVar()
            line = ttk.Frame(repos.body, style="Card.TFrame")
            line.pack(fill="x", pady=(6, 0))
            ttk.Entry(line, textvariable=self.repo_entry).pack(side="left", fill="x", expand=True)
            ttk.Button(line, text="Add", style="Small.TButton", command=self.add_repo).pack(side="left", padx=(6, 0))
            ttk.Button(line, text="Remove", style="Small.TButton", command=self.remove_repo).pack(side="left",
                                                                                                padx=(6, 0))
            ttk.Label(repos.body, text="Address of the list's repo.json, for example "
                                       "https://raw.githubusercontent.com/name/plugins/main/repo.json",
                      style="Muted.TLabel", wraplength=420, justify="left").pack(anchor="w", pady=(4, 0))

            overlay = self.card(side, "Overlay", "overlay.ini; used from the next game start.")
            overlay.pack(fill="x")
            self.ini_vars: dict[tuple[str, str], tk.StringVar] = {}
            titles = {("overlay", "toggle_key"): "Plugin manager key", ("texswap", "enabled"): "Texture swaps",
                      ("texswap", "upload_memory"): "Texture upload memory", ("texswap", "log"): "Log texture keys"}
            for (section, key), (default, allowed, help_text) in rf.OVERLAY_INI_OPTIONS.items():
                row = ttk.Frame(overlay.body, style="Card.TFrame")
                row.pack(fill="x", pady=4)
                var = tk.StringVar(value=default)
                self.ini_vars[(section, key)] = var
                title = titles.get((section, key), f"{section}.{key}")
                if allowed is None:  # the plugin manager key: picked in its own window
                    shown = ttk.Label(row, text="", style="Value.TLabel")

                    def choose(v=var):
                        code = self.pick_overlay_key(v.get())
                        if code is not None:
                            v.set(f"0x{code:02X}")
                    ttk.Button(row, text="Choose key…", style="Small.TButton", command=choose).pack(side="right")
                    shown.pack(side="right", padx=(0, 10))
                    var.trace_add("write", lambda *_a, v=var, l=shown: l.configure(
                        text=f"{rf.overlay_key_name(v.get())} ({v.get()})"))
                    shown.configure(text=f"{rf.overlay_key_name(default)} ({default})")
                elif allowed == ("0", "1"):  # on/off switches, still written as 1 or 0
                    bvar = tk.BooleanVar(value=default == "1")
                    bvar.trace_add("write", lambda *_a, b=bvar, v=var: v.get() != ("1" if b.get() else "0")
                                   and v.set("1" if b.get() else "0"))
                    var.trace_add("write", lambda *_a, b=bvar, v=var: b.get() != (v.get() == "1")
                                  and b.set(v.get() == "1"))
                    ToggleSwitch(row, bvar).pack(side="right")
                else:
                    ttk.Combobox(row, textvariable=var, values=list(allowed), state="readonly",
                                 width=8).pack(side="right")
                self.setting_text(row, title, help_text).pack(side="left", fill="x", expand=True)
                cli = f"--chaosgate-ini {section}.{key}=" + ("KEY" if allowed is None else
                                                             "on|off" if allowed == ("0", "1") else "|".join(allowed))
                self.tip(row, f"{title} ({section}.{key} in overlay.ini)\n\n{help_text}\n\nCommand line: {cli}")
            ttk.Button(overlay.body, text="Apply overlay settings", style="Small.TButton",
                       command=self.apply_overlay_ini).pack(anchor="w", pady=(6, 0))
            self.build_mods(inner)

        def build_mods(self, inner):
            """Xero's mods: links to their settings and readmes, backup and reset, their editors, the Core Pack."""
            card = self.card(inner, "Xero's mods", "UI Suite, HUD Layout Editor, Virtual Hitboxes and Smooth Fields "
                             f"({rf.XERO_MODS_REPO}). Install and update them in game (Insert, All plugins) after "
                             "adding their lists. The editor buttons work while the game runs: the mod opens or "
                             "closes its editor within a second.")
            card.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(0, 18))
            line = ttk.Frame(card.body, style="Card.TFrame")
            line.pack(fill="x")
            self.mod_choice = tk.StringVar(value="UiSuite")
            names = [m.name for m in rf.XERO_MODS.values()]
            ttk.Combobox(line, textvariable=self.mod_choice, values=names, state="readonly",
                         width=18).pack(side="left")
            for text, action in (("Settings folder", "settings"), ("Readme", "docs"), ("Back up", "backup"),
                                 ("Reset…", "reset"), ("Open/close editor", "editor")):
                ttk.Button(line, text=text, style="Small.TButton",
                           command=lambda a=action: self.mod_action(a)).pack(side="left", padx=(6, 0))
            line = ttk.Frame(card.body, style="Card.TFrame")
            line.pack(fill="x", pady=(8, 0))
            ttk.Button(line, text="Add their plugin lists", style="Small.TButton",
                       command=lambda: self.gate_cli(["--add-mod-lists"])).pack(side="left")
            ttk.Button(line, text="Install Core Pack", style="Small.TButton",
                       command=self.core_pack_install).pack(side="left", padx=(6, 0))
            ttk.Button(line, text="Uninstall Core Pack", style="Small.TButton",
                       command=self.core_pack_uninstall).pack(side="left", padx=(6, 0))
            ttk.Button(line, text="Show status", style="Small.TButton",
                       command=lambda: self.gate_cli(["--mods"])).pack(side="left", padx=(6, 0))
            self.mods_summary = ttk.Label(card.body, text="", style="Muted.TLabel", wraplength=900, justify="left")
            self.mods_summary.pack(anchor="w", pady=(8, 0))

        def mod_action(self, action: str):
            mod = rf.xero_mod(self.mod_choice.get())
            if action == "editor" and not mod.editor:
                self.info("Editor", f"{mod.display} has no on-screen editor. HUD Layout Editor (Ctrl+F7) and Virtual "
                                    "Hitboxes (Ctrl+F6) do.", parent=self.root)
                return
            if action == "reset" and not self.ask(
                    "Reset", f"Put {mod.display} back to its defaults? Its settings are backed up first (in "
                    "data/companion-backups, or by the mod itself beside its settings while the game runs).",
                    icon="warning", parent=self.root):
                return
            self.gate_cli(["--mod", mod.name, "--mod-action", action])

        def core_pack_install(self):
            if not self.ask("Core Pack", "Install the Core Pack for the ChaosGate installed now? It swaps two "
                                         "ChaosGate files (the originals are kept and can be put back) so HUD Layout "
                                         "Editor and Smooth Fields work. Close the game and ChaosGate first.",
                            parent=self.root):
                return
            self.gate_cli(["--core-pack-install"])

        def core_pack_uninstall(self):
            if self.ask("Core Pack", "Put ChaosGate's original two files back? HUD Layout Editor and Smooth Fields "
                                     "then wait (your settings stay). Close the game and ChaosGate first.",
                        parent=self.root):
                self.gate_cli(["--core-pack-uninstall"])

        def chaosgate_paths(self):
            found = self.game_install(quiet=True)
            if found is None:
                return None
            settings, prefix, install = found
            folder = rf.find_chaosgate(prefix, settings.chaosgate_dir)
            return prefix, install, folder, (rf.chaosgate_home(folder, prefix) if folder else None)

        def refresh_chaosgate(self):
            if not hasattr(self, "plugin_tree"):
                return
            found = self.chaosgate_paths()
            self.plugin_tree.delete(*self.plugin_tree.get_children())
            self.repo_list.delete(0, "end")
            self.plugin_rows: dict[str, object] = {}
            if found is None or found[2] is None:
                self.gate_summary.configure(text="ChaosGate isn't installed. 'Install or update ChaosGate' downloads "
                                                 "its latest release from GitHub into the prefix.")
                return
            prefix, install, folder, home = found
            rows = rf.chaosgate_report(prefix, install, folder)
            self.gate_summary.configure(text="\n".join(f"{'✔' if st == 'ok' else '▲' if st == 'warn' else '✖' if st == 'error' else '•'} "
                                                       f"{item}: {detail}" for st, item, detail, _fix in rows))
            for p in rf.list_chaosgate_plugins(folder, home):
                state = ("on" if p.enabled else "off" if p.installed else "install in game" if p.listed
                         else "not installed")
                extra = [x for x, on in (("ultrawide", p.asks_ultrawide), ("textures", p.asks_texture_swap)) if on]
                iid = self.plugin_tree.insert("", "end", text=p.display, values=(
                    p.version, state + (f" ({', '.join(extra)})" if extra else ""), p.source))
                self.plugin_rows[iid] = p
            for repo in rf.chaosgate_repos(home):
                self.repo_list.insert("end", repo)
            ini = rf.overlay_ini_settings(home)
            for k, var in self.ini_vars.items():
                var.set(ini[k])
            if hasattr(self, "mods_summary"):
                # Offline here (the Core Pack list is fetched only by "Show status").
                lines = [l for l in rf.xero_mods_report(folder, home, None) if not l.startswith("Core Pack")]
                self.mods_summary.configure(text="\n".join(lines))

        def show_plugin(self, _event=None):
            sel = self.plugin_tree.selection()
            p = self.plugin_rows.get(sel[0]) if sel else None
            if p is None:
                return
            text = f"{p.display} by {p.author or 'unknown'}: {p.description or 'no description'}"
            if p.clients:
                text += f"  Made for game version {', '.join(p.clients)}."
            if p.problem:
                text += f"  Problem: {p.problem}"
            self.plugin_detail.configure(text=text)

        def switch_plugin(self, on: bool):
            sel = self.plugin_tree.selection()
            p = self.plugin_rows.get(sel[0]) if sel else None
            if p is None:
                return
            if not p.installed:
                where = ("is in ChaosGate's plugin list but isn't installed yet" if p.listed
                         else "waits in the local plugin folder")
                self.info("Plugins", f"{p.display} {where}. Install it in game: press Insert, open "
                                    "All plugins.", parent=self.root)
                return
            self.gate_cli(["--chaosgate-enable" if on else "--chaosgate-disable", p.name])

        def add_plugin_zip(self):
            chosen = filedialog.askopenfilename(parent=self.root, title="Plugin or texture pack zip",
                                                filetypes=[("Zip files", "*.zip"), ("All files", "*")])
            if chosen:
                if not self.ask("Add plugin", "Plugins run inside the game with your permissions, and "
                                           "ChaosGate doesn't check ones from the local folder. Add it only if you "
                                           "trust where it came from.\n\nAdd it?", parent=self.root):
                    return
                self.gate_cli(["--chaosgate-install-plugin", chosen, "--replace"])

        def add_repo(self):
            url = self.repo_entry.get().strip()
            if url:
                self.gate_cli(["--chaosgate-add-repo", url])
                self.repo_entry.set("")

        def remove_repo(self):
            sel = self.repo_list.curselection()
            if sel:
                self.gate_cli(["--chaosgate-remove-repo", self.repo_list.get(sel[0])])

        def apply_overlay_ini(self):
            items = [f"{s}.{k}={v.get().strip()}" for (s, k), v in self.ini_vars.items()]
            args: list[str] = []
            for item in items:
                args += ["--chaosgate-ini", item]
            self.gate_cli(args)

        # File checker
        def check_files(self):
            values = self.values_or_none()
            if values is None:
                self.error("Check files", "Fix the highlighted setting first.", parent=self.root)
                return
            args = rf.build_parser().parse_args(["--check-files"] + cli_args_for(values))
            with self.capture_messages():
                try:
                    _settings, runner, prefix, install = rf.resolve_paths_quietly(args)
                    checks = rf.file_report(prefix, install, runner, _settings.steam_path, _settings.backend,
                                            _settings.launch_with, _settings.chaosgate_dir)
                except rf.ToolError as exc:
                    self.log(f"error: {exc}", "err")
                    return
            self.tree.delete(*self.tree.get_children())
            self.check_rows = {}
            icons = {"ok": "✔ OK", "warn": "▲ Warn", "error": "✖ Fail", "info": "• —", "missing": "○ Miss"}
            first = None
            for group in rf.CHECK_GROUPS:
                members = [ch for ch in checks if ch.group == group]
                bad = sum(ch.status in ("error", "warn") for ch in members)
                missing = sum(ch.status == "missing" for ch in members)
                note = (f"{bad} to fix" if bad else "all good") + (f", {missing} not needed here" if missing else "")
                parent = self.tree.insert("", "end", text=group, values=("", note), open=True, tags=("group",))
                for check in members:
                    iid = self.tree.insert(parent, "end", text=check.item,
                                           values=(icons[check.status], check.detail), tags=(check.status,))
                    self.check_rows[iid] = check
                    if first is None and check.status in ("error", "warn"):
                        first = iid
            errors = sum(ch.status == "error" for ch in checks)
            warnings = sum(ch.status == "warn" for ch in checks)
            fixes = rf.suggested_fixes(checks)
            self.summary.configure(text=f"{errors} problem(s), {warnings} warning(s)" +
                                   (f"  ·  {len(fixes)} suggested fix(es)" if fixes else "") +
                                   ("  ·  unsaved settings included" if self.dirty else ""))
            self.log(f"$ python3 {COMPANION_NAME} --check-files  (checked {len(checks)} items)", "cmd")
            if first:
                self.tree.selection_set(first)
                self.tree.see(first)
            self.last_checks = checks

        def check_installation(self):
            values = self.values_or_none()
            extra = cli_args_for(values) if values else []
            self.run_cli(["--check-only", "--non-interactive"] + extra)

        def tree_row_text(self) -> str | None:
            selected = self.tree.selection()
            if not selected:
                return None
            item = self.tree.item(selected[0])
            return f"{item['text']}: {item['values'][1] if len(item['values']) > 1 else ''}"

        def selected_check(self):
            selected = self.tree.selection()
            return self.check_rows.get(selected[0]) if selected else None

        def show_tree_row(self, _event=None):
            text = self.tree_row_text()
            if text:
                self.detail.configure(text=text)
            check = self.selected_check()
            fix = check.fix if check is not None else ""
            word = "Fix" if check is not None and check.status in rf.PROBLEM_STATUSES else "Tip"
            self.fix_label.configure(text=f"{word}: {fix}" if fix else "")
            self.copy_fix_button.state(["!disabled"] if fix else ["disabled"])
            self.run_fix_button.state(["!disabled"] if check is not None and check.run else ["disabled"])
            self.run_fix_button.configure(text="Run fix in a terminal" if check is not None and check.terminal
                                          else "Run fix")

        def copy_fix(self):
            check = self.selected_check()
            if check is not None and check.fix:
                self.root.clipboard_clear()
                self.root.clipboard_append(check.fix)
                self.log(f"Copied: {check.fix}", "note")

        def run_fix(self):
            check = self.selected_check()
            if check is None or not check.run:
                return
            argv = list(check.run)
            if check.terminal:
                if not self.run_argv_in_terminal(argv, check.item):
                    self.info("Run fix", "No terminal app was found. Run this in a terminal:\n\n"
                                        + check.fix, parent=self.root)
                return
            self.run_argv(argv, on_done=lambda _status: self.check_files())

        def copy_tree_row(self, _event=None):
            text = self.tree_row_text()
            if text:
                self.root.clipboard_clear()
                self.root.clipboard_append(text)
                self.log("Copied to the clipboard.", "note")

        # Running the command line
        def start_auto_update(self):
            """The AppImage's daily update check (Update automatically, on the Tools tab), also when it opens only
            this window: in the background, its lines in the output pane once it is done."""
            lines: list[tuple[str, bool]] = []
            with contextlib.suppress(OSError, ValueError, rf.ToolError):
                settings = rf.merge_settings(rf.build_parser().parse_args([]), rf.load_saved_config())
                self.update_thread = rf.auto_update(settings, report=lambda line, err: lines.append((line, err)))
            if getattr(self, "update_thread", None) is None:
                return

            def poll():
                if self.update_thread.is_alive():
                    self.root.after(500, poll)
                    return
                for line, err in lines:
                    self.log(line, "err" if err else "note")
                if any(not err for _line, err in lines):  # news (an update), not an offline check
                    self.toggle_output(True)
            self.root.after(500, poll)

        def log(self, text: str, tag: str | None = None):
            self.console.insert("end", text + "\n", (tag,) if tag else ())
            self.console.see("end")

        @contextlib.contextmanager
        def capture_messages(self):
            """Show the companion's printed notes and warnings in the output pane."""
            buffer = io.StringIO()
            try:
                with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
                    yield
            finally:
                text = buffer.getvalue().strip()
                if text:
                    self.log(text, "note")

        def companion_cmd(self, args: list[str]) -> list[str]:
            # The AppImage itself when running from one, so commands get its bundled Python.
            if rf.appimage_path():
                return list(rf.self_argv()) + args
            return [sys.executable, str(companion)] + args

        def run_cli(self, args: list[str], on_done=None):
            image = rf.appimage_path()
            shown = f"{image.name} {shlex.join(args)}" if image else f"python3 {COMPANION_NAME} {shlex.join(args)}"
            self.run_argv(self.companion_cmd(args), on_done, shown)

        def run_argv(self, argv: list[str], on_done=None, shown: str | None = None):
            if self.proc is not None and self.proc.poll() is None:
                self.info("Busy", "Another command is still running. Wait for it or press Stop.",
                                    parent=self.root)
                return
            self.toggle_output(True)
            self.log(f"$ {shown or shlex.join(argv)}", "cmd")
            env = dict(os.environ, PYTHONUNBUFFERED="1")
            try:
                self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                             errors="replace", env=env, cwd=str(companion.parent))
            except OSError as exc:
                self.log(f"could not start: {exc}", "err")
                return
            self.stop_button.state(["!disabled"])
            proc = self.proc

            def reader():
                for line in proc.stdout:
                    self.output.put((line.rstrip("\n"), None))
                proc.wait()
                self.output.put((None, (proc.returncode, on_done)))
            threading.Thread(target=reader, daemon=True).start()

        def pump_output(self):
            try:
                while True:
                    line, done = self.output.get_nowait()
                    if line is not None:
                        self.log(line, "err" if line.startswith(("error:", "Warning:", "  ERROR")) else None)
                    else:
                        status, callback = done
                        self.log(f"(finished, exit status {status})", "note" if status == 0 else "err")
                        self.stop_button.state(["disabled"])
                        self.reload_quietly()
                        if callback:
                            callback(status)
            except queue.Empty:
                pass
            if self.tail is not None:
                path, pos, following, old = self.tail
                with contextlib.suppress(OSError):
                    with open(path, encoding="utf-8", errors="replace") as handle:
                        current = os.fstat(handle.fileno()).st_ino
                        if following is None and current == old:
                            raise OSError("still the previous run's log")
                        if current != following:  # a new log was started: follow that one
                            following, pos = current, 0
                        handle.seek(pos)
                        chunk = handle.read()
                        if chunk:
                            self.console.insert("end", chunk)
                            self.console.see("end")
                        self.tail = (path, handle.tell(), following, old)
            self.root.after(80, self.pump_output)

        def reload_quietly(self):
            """After a command, show what it changed in config.json, keeping unsaved edits."""
            if not self.dirty:
                self.reload()

        def stop(self):
            if self.proc is not None and self.proc.poll() is None:
                self.proc.terminate()
                self.log("Stopping…", "note")

        def run_in_terminal(self, args: list[str], title: str) -> bool:
            return self.run_argv_in_terminal(self.companion_cmd(args), title,
                                             f"python3 {COMPANION_NAME} {shlex.join(args)}")

        def run_argv_in_terminal(self, argv: list[str], title: str, shown: str | None = None) -> bool:
            terminal = find_terminal()
            if terminal is None:
                return False
            cmd = in_terminal(terminal, argv)
            self.log(f"$ {shown or shlex.join(argv)}   (in a terminal: {terminal[0]})", "cmd")
            try:
                subprocess.Popen(cmd, stdin=subprocess.DEVNULL, start_new_session=True, cwd=str(companion.parent))
            except OSError as exc:
                self.log(f"could not open {terminal[0]}: {exc}", "err")
                return False
            self.log(f"{title}: started in a terminal window.", "note")
            return True

        def launch(self):
            if self.dirty:
                answer = self.ask_save("Launch", "Save your changes before launching?",
                                                   parent=self.root)
                if answer is None or (answer and not self.save()):
                    return
            extra = self.worker_gate()
            if extra is None:
                return
            if self.run_in_terminal(extra, "The game and the helper"):
                return
            # No terminal app: start it detached, writing only its own log, and follow that log here
            # while this window is open. Closing the window doesn't stop the game.
            env = dict(os.environ, PYTHONUNBUFFERED="1", **{rf.LOG_ONLY_ENV: "1"})
            subprocess.Popen(self.companion_cmd(["--non-interactive", *extra]), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                             cwd=str(companion.parent), env=env)
            self.toggle_output(True)
            if self.vars["logs"].get():
                self.log(f"$ python3 {COMPANION_NAME} --non-interactive   (no terminal app found; following "
                         f"{rf.WRAPPER_LOG})", "cmd")
                try:
                    old = rf.WRAPPER_LOG.stat().st_ino  # the previous run's log: wait for the new one
                except OSError:
                    old = None
                self.tail = (rf.WRAPPER_LOG, 0, None, old)
            else:
                self.log(f"$ python3 {COMPANION_NAME} --non-interactive   (no terminal app found, and logs are "
                         "off, so its output isn't shown)", "cmd")

        def worker_button(self):
            if self.home_worker_button.cget("text") == "Remove worker":
                self.uninstall_worker()
            else:
                self.reinstall_worker()

        def wayland_input_off(self) -> bool:
            """Wayland key and mouse bindings off, saved for future starts (the Controls tab's switch turns them on)."""
            if not rf.update_saved_setting("wayland_input", False):
                self.error("Wayland input", f"Couldn't save the setting to {rf.CONFIG_PATH}.", parent=self.root)
                return False
            self.saved_values["wayland_input"] = False
            with contextlib.suppress(KeyError, tk.TclError):
                self.vars["wayland_input"].set(False)
            self.log("Wayland key and mouse bindings turned off for future starts (Controls tab turns them on).", "note")
            self.refresh_worker_state()
            return True

        def worker_gate(self) -> list[str] | None:
            """Before Launch game on Wayland with the worker missing: what to do instead. Returns extra companion
            arguments ([] for none) or None when the launch is cancelled."""
            values = self.saved_values
            if (not values.get("wayland_input", True) or rf.resolve_backend(values.get("backend", "auto")) != "evdev"
                    or getattr(self, "input_by_mod", False) or rf.is_wayland_worker_installed()):
                return []
            mod_off = False
            home = None
            try:
                settings, _runner, prefix, _install = self.resolve(values)
                if settings.launch_with == "chaosgate" and rf.mod_input_state(
                        prefix, settings.launch_with, settings.chaosgate_dir) == "off":
                    folder = rf.find_chaosgate(prefix, settings.chaosgate_dir)
                    home = rf.chaosgate_home(folder, prefix) if folder is not None else None
                    mod_off = home is not None
            except rf.ToolError:
                pass
            text = "The Wayland input worker isn't installed. On Wayland the companion needs it for mouse look and " \
                   "its keys."
            buttons: list[tuple[str, str]] = []
            if mod_off:
                text += ("\n\nMouse Look & Buttons is installed in ChaosGate but switched off. Switched on, it does "
                         "the keys and mouse inside the game and no worker is needed.")
                buttons.append(("Switch Mouse Look on", "mod"))
            text += ("\n\nOr install the worker (asks for your password in a terminal), or start without Wayland "
                     "input handling: this time only, or from now on (saved; the Controls tab's \"Wayland key and "
                     "mouse bindings\" turns it back on).")
            buttons += [("Install worker", "install"), ("Start without, once", "once"),
                        ("Start without, keep off", "off"), ("Cancel", "cancel")]
            choice = self.message("Wayland input worker", text, "warn", tuple(buttons), default=buttons[0][1])
            if choice == "mod":
                try:
                    rf.set_chaosgate_plugin_enabled(home, rf.MOD_INPUT_PLUGIN, True)
                except (OSError, ValueError) as exc:
                    self.error("Mouse Look & Buttons", f"Couldn't switch it on: {exc}", parent=self.root)
                    return None
                self.log("Mouse Look & Buttons switched on in ChaosGate.", "note")
                self.refresh_home_setup()
                return []
            if choice == "install":
                self.reinstall_worker()
                self.info("Wayland input worker", "The installer runs in a terminal. Press Launch game again once "
                                                  "it has finished.", parent=self.root)
                return None
            if choice == "once":
                return ["--no-input-once"]
            if choice == "off":
                return [] if self.wayland_input_off() else None
            return None

        def uninstall_worker(self):
            if not self.run_in_terminal(["--uninstall-worker"], "Removing the Wayland worker"):
                self.info("Remove worker", "This needs sudo, so run it in a terminal:\n\n"
                                           f"python3 {companion} --uninstall-worker", parent=self.root)

        def reinstall_worker(self):
            if not self.run_in_terminal(["--reinstall-worker"], "The worker installer"):
                self.info("Reinstall worker", "This needs sudo, so run it in a terminal:\n\n"
                                    f"python3 {companion} --reinstall-worker", parent=self.root)

        def clear_defaults(self):
            if self.ask("Forget saved settings", "Forget the saved runner, prefix and control "
                                   "settings? Key bindings are kept (same as --clear-defaults).",
                                   icon="warning", parent=self.root):
                self.run_cli(["--clear-defaults"], on_done=lambda _s: self.reload())

        def cleanup(self):
            worker = rf.is_wayland_worker_installed()
            text = ("Remove everything this toolkit created?\n\n"
                    "• saved settings and key bindings (config.json)\n"
                    "• menu entries, desktop icon, launcher wrapper and logs\n"
                    "• the Steam shortcut\n"
                    "• python-xlib installed with --install-xlib\n"
                    + ("• the Wayland input worker (asks for your sudo password in a terminal)\n" if worker else "")
                    + "\nYour Wine/Proton prefix and the game are not touched. Same as --cleanup.")
            if not self.ask("Full cleanup", text, icon="warning", parent=self.root):
                return
            if worker and self.run_in_terminal(["--cleanup", "--yes"], "Cleanup"):
                return
            self.run_cli(["--cleanup", "--yes"], on_done=lambda _s: self.reload())

        def open_path(self, path: Path):
            target = path if path.exists() else path.parent
            opener = shutil.which("xdg-open")
            if opener is None or not target.exists():
                self.info("Open", str(path), parent=self.root)
                return
            subprocess.Popen([opener, str(target)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)

        def open_log(self):
            logs = [p for p in (rf.WRAPPER_LOG, rf.GUI_LOG) if p.is_file()]
            if not logs:
                self.log("No log yet: logs are written when the game is started from a shortcut or from here "
                         "without a terminal.", "note")
                return
            newest = max(logs, key=lambda p: p.stat().st_mtime)
            self.toggle_output(True)
            self.log(f"--- {newest} ---", "cmd")
            text = newest.read_text(encoding="utf-8", errors="replace")
            self.log(text[-20000:].rstrip() or "(empty)")

        def close(self):
            if self.dirty and not hasattr(self, "_test_mode"):
                answer = self.ask_save("Quit", "Save your changes before closing?", parent=self.root)
                if answer is None or (answer and not self.save()):
                    return
            self.root.destroy()

    root = tk.Tk(className="refragmented-settings")
    plain_glyphs_if_needed(tk, root)
    with contextlib.suppress(tk.TclError, OSError):  # the window's icon, when the image is next to the companion
        icon_file = companion.parent / "refragmented.png"
        if icon_file.is_file():
            icon = tk.PhotoImage(file=str(icon_file))
            factor = max(1, icon.width() // 128)
            root.icon_image = icon.subsample(factor, factor) if factor > 1 else icon
            root.iconphoto(True, root.icon_image)
    app = App(root)
    with contextlib.suppress(OSError, rf.ToolError, AttributeError):
        repaired = rf.refresh_appimage_shortcuts()
        if repaired:
            app.log("Your game shortcuts started this AppImage's settings window instead of the game (made by "
                    "4.23). They now start the game; try the shortcut again. Updated: "
                    + ", ".join(str(p) for p in repaired), "note")
    run_gui.app = app  # for tests
    app.start_auto_update()
    if os.environ.get("REFRAGMENTED_GUI_TEST"):
        app._test_mode = True
        return app
    root.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Settings window for the ReFragmented companion (refragmented-linux.py). Everything in it "
                    "also works from the command line; see refragmented-linux.py --help.")
    parser.add_argument("--companion", type=Path, default=None, metavar="PATH",
                        help=f"Path to {COMPANION_NAME} (default: next to this file)")
    parser.add_argument("--theme", choices=THEMES, default=None,
                        help="Light or dark look; system (the default) follows your desktop's setting")
    parser.add_argument("--version", action="version", version=f"%(prog)s {GUI_VERSION}")
    args = parser.parse_args(argv)
    try:
        import tkinter  # noqa: F401
    except ImportError:
        print(TK_MISSING_HELP, file=sys.stderr)
        for tool in (["kdialog", "--error"], ["zenity", "--error", "--text"]):
            if shutil.which(tool[0]):
                subprocess.run(tool + [TK_MISSING_HELP], check=False)
                break
        return 2
    try:
        rf = load_companion(args.companion)
    except (OSError, SyntaxError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    companion = Path(rf.__file__).resolve()
    try:
        return run_gui(rf, companion, args.theme)
    except tkinter.TclError as exc:
        print(f"error: could not open a window ({exc}). Run it from your desktop session.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
