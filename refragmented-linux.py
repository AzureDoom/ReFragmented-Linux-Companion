#!/usr/bin/env python3
"""X11 and Wayland (evdev) mouse-to-key camera helper for Re-Fragmented under Wine or Proton."""
from __future__ import annotations

import argparse
import binascii
import contextlib
import io
import dataclasses
import difflib
import fcntl
import hashlib
import html
import json
import math
import os
import re
import shlex
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.sax.saxutils
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, NoReturn

APP_NAME = "ReFragmented"
# The game renamed its files in client v0.1.753a (December 2026): the launcher updates itself in
# place, so one install can have either name. Newest name first; both are always accepted.
LAUNCHER_EXES = ("Epitaph Launcher.exe", "Re-Fragment Launcher.exe")
GAME_EXES = ("Epitaph.exe", "Re-Fragment.exe")
LAUNCHER_EXE = LAUNCHER_EXES[0]
GAME_EXE = GAME_EXES[0]
GAME_EXE_NAMES = frozenset(name.lower() for name in GAME_EXES)
GAME_SUBDIR = Path("drive_c/Games/Re-Fragmented")

WORKER_ACCOUNT = "refragmented-input"
WORKER_PYTHON = "/usr/bin/python3"
WORKER_DIR = Path("/usr/local/libexec/refragmented")
WORKER_PATH = WORKER_DIR / "input-worker.py"
WORKER_UDEV_RULE = Path("/etc/udev/rules.d/99-refragmented-worker-uinput.rules")
WORKER_MODULE_CONF = Path("/etc/modules-load.d/refragmented-uinput.conf")
WORKER_SCRIPT_NAME = "wayland-worker.sh"
VERSION = "4.24.0"
WORKER_VERSION = "4.23"  # must match WORKER_VERSION inside wayland-worker.sh
WORKER_SCROLL_STEP_PREFIX = "REFRAGMENTED_SCROLL_STEP="  # the worker reports Shift/Ctrl+F9 changes
WORKER_STARTED_LINE = "REFRAGMENTED_WORKER_STARTED"  # first line of worker 4.15+: sudo has let it start
WORKER_READY_LINE = "REFRAGMENTED_INPUT_READY"
# Worker startup is bounded so a worker that hangs can't hang the companion. The password prompt
# itself is never timed: the clock starts once the worker prints WORKER_STARTED_LINE, or at once
# with the passwordless rule (where sudo asks nothing).
WORKER_START_TIMEOUT = 20.0  # passwordless: until the worker has started
WORKER_INIT_TIMEOUT = 15.0   # from its start until it is ready
LEGACY_UNINSTALL_SCRIPT_NAME = "uninstall-wayland.sh"

DEFAULT_SENSITIVITY = 1.0
MAX_SENSITIVITY = 100.0
DEFAULT_SCROLL_STEP = 1.0  # scroll speed relative to mouse sensitivity (1.0 = matches the mouse)
MIN_SCROLL_STEP = 0.1  # lowest value the in-game Ctrl+F9 hotkey goes down to
MAX_SCROLL_STEP = 10.0
SCROLL_STEP_FACTOR = 1.25  # Shift+F9 multiplies scroll speed by this, Ctrl+F9 divides by it
# One scroll notch holds the zoom key (I/K) for this many seconds at sensitivity 1.0 and
# scroll step 1.0, about as long as a quick mouse flick at the same sensitivity. Holds from
# several notches add up to SCROLL_MAX_HOLD, so steady scrolling keeps the key held.
SCROLL_NOTCH_HOLD = 0.10
SCROLL_MAX_HOLD = 0.5
# The game turns the camera once per key-press message, like typing, so a held I/J/K/L gives one
# step, the system autorepeat delay, then a burst. Camera keys are therefore tapped instead of
# held: down for CAMERA_TAP_HALF seconds, up for as long, while movement is pending. Every
# movement taps for at least CAMERA_MIN_MOVE seconds, so a small nudge is never lost.
# Keep these in step with the worker in wayland-worker.sh.
CAMERA_TAP_HALF = 0.03
CAMERA_MIN_MOVE = 0.05
CAMERA_HOLD_GRACE = 0.04  # --camera-keys hold: release only after 40 ms without pending movement
CONFIG_VERSION = 2
# --block-real-keys: stop the physical game keys the helper presses itself (GAME_KEYS) from
# reaching the game, so only the helper's own presses count. Off by default.
BLOCK_MODES = ("off", "mouselook", "always")
# --camera-keys: how mouse and scroll movement reach the game's I/J/K/L camera keys.
# hold (default): the key is held for as long as movement is pending, like holding the key
# yourself, which the current game turns smoothly. tap: 30 ms taps (see CAMERA_TAP_HALF), for
# older game builds that turned the camera once per key press.
CAMERA_KEY_MODES = ("tap", "hold")
# --camera-feel stick (Steam Deck): the right trackpad works like an analog stick for left/right
# turning. "As Mouse" input sends nothing while the finger rests, so it can't hold a turn. Instead
# the helper reads where the finger is on the right trackpad straight from the Deck's controller
# (its hidraw node, readable by the signed-in user; plain reads, no ioctls, no root, and Steam keeps
# working). While the pad is touched and the finger is left or right of the centre by more than
# STICK_ENGAGE, J or L is held; it is released once the finger is back inside STICK_RELEASE or
# lifts. Report layout (from the kernel's hid-steam driver, checked on a Deck): 64-byte reports that
# start 01 00 09 40; byte 10 bit 4 = right pad touched; int16 LE at 20 = right pad X (+-32767).
CAMERA_FEELS = ("follow", "stick")
# --game-camera-speed: the game's own "Camera rotation sensitivity" (Controls menu), stored as
# camera_rotation_sensitivity in Settings/Public/settings.xml. It also scales how fast held camera
# keys turn, so it is how the helper's turning gets faster (confirmed on a Steam Deck).
GAME_CAMERA_SPEED_RANGE = (0.25, 3.0)
GAME_SETTINGS = Path("Settings/Public/settings.xml")
STICK_ENGAGE = 0.10
STICK_RELEASE = 0.06
DECK_HID_ID = "000028DE:00001205"  # Valve, Steam Deck controller
DECK_REPORT_HEADER = bytes((0x01, 0x00, 0x09, 0x40))
DECK_REPORT_SIZE = 64
DECK_RPAD_TOUCH = (10, 0x10)       # byte, bit mask
DECK_RPAD_X = 20                   # int16 little endian
HIDRAW_DIR = Path("/dev")
SYS_HIDRAW = Path("/sys/class/hidraw")
# Mouse look ends when the game window has been unfocused this long (brief focus flicker is ignored).
FOCUS_LOSS_GRACE = 0.3
GAME_KEYS = ("i", "j", "k", "l", "x", "z", "f", "m")
# The game's keys for the shoulder and stick-click buttons, found with --probe-keys on client
# v0.1.753a: L1 Q, R1 E, L2 1, R2 2, L3 C (centre camera), R3 V (map size). The helper presses them
# for the l1..r3 actions; unlike GAME_KEYS they are never blocked, so they keep working by hand.
# No keyboard key was found for Start or Select.
BUTTON_KEYS = ("q", "e", "1", "2", "c", "v")


def _xdg_dir(var: str, fallback: str) -> Path:
    value = os.environ.get(var)
    # The XDG spec says relative paths must be ignored.
    if value and os.path.isabs(value):
        return Path(value)
    return Path.home() / fallback


CONFIG_DIR = _xdg_dir("XDG_CONFIG_HOME", ".config") / "refragmented-linux"
CONFIG_PATH = CONFIG_DIR / "config.json"
DATA_HOME = _xdg_dir("XDG_DATA_HOME", ".local/share")
DESKTOP_DIR = DATA_HOME / "applications"
DESKTOP_FILE = DESKTOP_DIR / "refragmented-linux.desktop"
SETTINGS_DESKTOP_FILE = DESKTOP_DIR / "refragmented-linux-settings.desktop"  # the optional GUI
GUI_SCRIPT_NAME = "refragmented-gui.py"
WRAPPER_DIR = DATA_HOME / "refragmented-linux"
WRAPPER_SCRIPT = WRAPPER_DIR / "launch-refragmented.sh"
WRAPPER_LOG = WRAPPER_DIR / "last-run.log"  # output of launches without a terminal (Gaming Mode, menus)
GUI_LOG = WRAPPER_DIR / "gui-launch.log"  # written by the 4.12 settings window; removed by the cleanup
LOGS_KEPT = 3  # last-run.log, last-run.log.1, last-run.log.2
STARTUP_LOG = WRAPPER_DIR / "startup-errors.log"  # wrapper: output from before the run log starts
LOG_ONLY_ENV = "REFRAGMENTED_LOG_ONLY"  # set by the wrapper and the GUI: output only to the log
# python-xlib installed by --install-xlib for systems without a package manager (SteamOS).
USER_LIBS = WRAPPER_DIR / "python-libs"
OS_RELEASE = Path("/etc/os-release")

# Steam client locations relative to the home directory, most common first.
STEAM_ROOT_CANDIDATES = (
    ".local/share/Steam",
    ".steam/steam",
    ".steam/debian-installation",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",
)


class ToolError(Exception):
    """A user-facing error: printed without a traceback, exit status 2."""


def fail(message: str) -> NoReturn:
    raise ToolError(message)


def warn(message: str) -> None:
    print(f"Warning: {message}", file=sys.stderr, flush=True)


# --- Small filesystem helpers ---


def safe_listdir(path: Path) -> list[Path]:
    """Sorted directory entries, or an empty list if the directory is missing or unreadable."""
    try:
        return sorted(path.iterdir())
    except OSError:
        return []


def is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def is_symlink(path: Path) -> bool:
    try:
        return path.is_symlink()
    except OSError:
        return False


def atomic_write(path: Path, data: bytes, mode: int | None = None) -> None:
    """Write a file so that readers see either the old or the new content, never a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        try:
            mode = path.stat().st_mode & 0o7777
        except OSError:
            mode = 0o644
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_text(path: Path, text: str, mode: int | None = None) -> None:
    atomic_write(path, text.encode("utf-8"), mode)


def companion_path() -> Path:
    return Path(__file__).resolve()


def appimage_path() -> Path | None:
    """The .AppImage file this companion runs from, or None when it runs as a plain script.

    Only trusted when this file really is inside the AppImage's own mount (APPDIR), so a stray
    APPIMAGE variable from another program can't redirect shortcuts or updates.
    """
    image, appdir = os.environ.get("APPIMAGE", ""), os.environ.get("APPDIR", "")
    if not image or not appdir:
        return None
    try:
        companion_path().relative_to(Path(appdir).resolve())
    except (ValueError, OSError):
        return None
    path = Path(image)
    return path.resolve() if path.is_absolute() and is_file(path) else None


def self_argv(*args: str) -> tuple[str, ...]:
    """The command that runs this companion again: the AppImage itself, or python3 and this script."""
    image = appimage_path()
    # --cli: with no other options the AppImage would open the settings window instead of the companion.
    return (str(image), "--cli", *args) if image else (sys.executable, str(companion_path()), *args)


# --- Runners ---


@dataclass(frozen=True)
class Runner:
    name: str
    kind: str  # "wine" or "proton"
    executable: Path
    steam_root: Path | None = None


def parse_vdf_paths(vdf_path: Path) -> list[Path]:
    """Extract Steam library folder paths from libraryfolders.vdf."""
    try:
        text = vdf_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    paths: list[Path] = []
    for match in re.finditer(r'"path"\s+"([^"]+)"', text):
        raw = match.group(1).replace("\\\\", "\\")
        candidate = Path(raw).expanduser()
        if is_dir(candidate) and candidate not in paths:
            paths.append(candidate)
    return paths


def steam_client_dirs(extra: Path | None = None) -> list[Path]:
    """Existing Steam client directories (deduplicated by real path), an explicit one first."""
    bases = ([extra] if extra else []) + [Path.home() / rel for rel in STEAM_ROOT_CANDIDATES]
    result: list[Path] = []
    seen: set[Path] = set()
    for base in bases:
        if not is_dir(base):
            continue
        real = base.resolve()
        if real not in seen:
            seen.add(real)
            result.append(base)
    return result


def find_steam_roots(extra: Path | None = None) -> list[Path]:
    """Steam client directories plus every Steam library folder they list."""
    roots: list[Path] = []
    seen: set[Path] = set()
    for base in steam_client_dirs(extra):
        for candidate in (base, *parse_vdf_paths(base / "steamapps/libraryfolders.vdf")):
            real = candidate.resolve()
            if real not in seen:
                seen.add(real)
                roots.append(candidate)
    return roots


def discover_runners(steam_path: Path | None = None) -> list[Runner]:
    runners: list[Runner] = []
    seen_execs: set[Path] = set()

    def add_runner(name: str, kind: str, exe: Path, steam_root: Path | None = None) -> None:
        if not is_file(exe):
            return
        real = exe.resolve()
        if real in seen_execs:
            return
        seen_execs.add(real)
        runners.append(Runner(name=name, kind=kind, executable=exe, steam_root=steam_root))

    # 1. System Wine on PATH
    sys_wine = shutil.which("wine")
    if sys_wine:
        add_runner("System Wine", "wine", Path(sys_wine))

    # 2. Steam Proton & Proton-GE across Steam libraries and compatibilitytools.d
    clients = steam_client_dirs(steam_path)
    primary_steam = clients[0] if clients else None
    compat_dirs = [
        Path.home() / ".steam/root/compatibilitytools.d",
        *(client / "compatibilitytools.d" for client in clients),
        Path("/usr/share/steam/compatibilitytools.d"),
    ]
    for sroot in find_steam_roots(steam_path):
        for entry in reversed(safe_listdir(sroot / "steamapps/common")):
            add_runner(entry.name, "proton", entry / "proton", steam_root=primary_steam)
    for cdir in compat_dirs:
        for entry in reversed(safe_listdir(cdir)):
            add_runner(entry.name, "proton", entry / "proton", steam_root=primary_steam)

    # 3. Lutris and 4. Bottles Wine runners
    for label, rdir in (
        ("Lutris", Path.home() / ".local/share/lutris/runners/wine"),
        ("Bottles", Path.home() / ".local/share/bottles/runners"),
    ):
        for entry in reversed(safe_listdir(rdir)):
            add_runner(f"{label} ({entry.name})", "wine", entry / "bin/wine")

    # 5. Heroic Wine / Proton runners
    heroic_tools = Path.home() / ".config/heroic/tools"
    for sub, kind, rel in (("wine", "wine", "bin/wine"), ("proton", "proton", "proton")):
        for entry in reversed(safe_listdir(heroic_tools / sub)):
            add_runner(
                f"Heroic ({entry.name})",
                kind,
                entry / rel,
                steam_root=primary_steam if kind == "proton" else None,
            )

    return sorted(runners, key=runner_preference)  # stable: same rank keeps discovery order


_RUNNER_VERSION = re.compile(r"(\d+)(?:[.-](\d+))?")


def runner_preference(runner: Runner) -> tuple:
    """Sort key, best default first. System Wine stays first (it is only there when installed on
    purpose); then GE-Proton and stable Valve Proton, newest first (GE wins a tie); then Proton
    Experimental; then the rest (Hotfix, betas, tkg, ULWGL, Lutris, Heroic...), newest first."""
    name = runner.name.lower()
    match = _RUNNER_VERSION.search(name)
    version = (int(match.group(1)), int(match.group(2) or 0)) if match else (0, 0)
    if runner.name == "System Wine":
        tier = 0
    elif name.startswith("ge-proton") or re.fullmatch(r"proton \d+(\.\d+)?", name):
        tier = 1
    elif name == "proton - experimental":
        tier = 2
    else:
        tier = 3
    return (tier, -version[0], -version[1], not name.startswith("ge-proton"))


def runner_from_path(path: Path, steam_path: Path | None) -> Runner:
    path = path.expanduser()
    if is_dir(path):
        if is_file(path / "proton"):
            path = path / "proton"
        elif is_file(path / "bin/wine"):
            path = path / "bin/wine"
    if not is_file(path):
        fail(f"Runner not found: {path}")
    if not os.access(path, os.X_OK):
        fail(f"Runner is not executable: {path}")
    kind = "proton" if path.name == "proton" else "wine"
    clients = steam_client_dirs(steam_path)
    if kind == "proton":
        name = path.parent.name
    else:
        name = path.parent.parent.name if path.parent.name == "bin" else path.name
        sys_wine = shutil.which("wine")
        if sys_wine and Path(sys_wine).resolve() == path.resolve():
            name = "System Wine"  # e.g. a saved /usr/bin/wine-stable reached through alternatives
    return Runner(
        name=name or str(path),
        kind=kind,
        executable=path.resolve(),
        steam_root=(clients[0] if clients else None) if kind == "proton" else None,
    )


def prompt_choice(title: str, items: list[str]) -> int:
    print(f"\n{title}")
    for idx, label in enumerate(items, 1):
        print(f"  [{idx}] {label}")
    while True:
        try:
            raw = input(f"Select [1-{len(items)}] (default 1): ").strip()
        except EOFError:
            return 0
        if not raw:
            return 0
        if raw.isdigit() and 1 <= int(raw) <= len(items):
            return int(raw) - 1
        print("Invalid selection. Please enter a number from the list.")


def choose(title: str, labels: list[str], interactive: bool) -> int:
    """Index of the chosen item: a numbered prompt on a terminal, otherwise the first item."""
    if len(labels) <= 1:
        return 0
    if not interactive:
        print(f"{title} auto-selecting #1 ({labels[0]}).", flush=True)
        return 0
    return prompt_choice(title, labels)


def pick_runner(title: str, runners: list[Runner], interactive: bool) -> Runner:
    return runners[choose(title, [f"{r.name} ({r.executable})" for r in runners], interactive)]


def natural_key(runner: Runner) -> list:
    """Sort key so GE-Proton10-3 comes after GE-Proton9-27."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", runner.name.lower())]


def is_proton_ge(runner: Runner) -> bool:
    name = runner.name.lower()
    return "ge-proton" in name or "proton-ge" in name


def resolve_runner(
    spec: str | None,
    runners: list[Runner],
    interactive: bool,
    steam_path: Path | None = None,
) -> Runner | None:
    """Resolve a runner from auto, wine, proton, a name, or a path to wine/proton."""
    spec = (spec or "auto").strip()
    low = spec.lower()
    if low == "auto":
        return pick_runner("Multiple Wine/Proton runners detected:", runners, interactive) if runners else None
    if low in ("wine", "proton"):
        matching = [r for r in runners if r.kind == low]
        if low == "proton":
            # Proton-GE builds first (newest name first), then the rest in discovery order.
            ge = sorted((r for r in matching if is_proton_ge(r)), key=natural_key, reverse=True)
            matching = ge + [r for r in matching if not is_proton_ge(r)]
        if not matching:
            fail(f"No {low.capitalize()} runner detected. Run --list-runners or pass a path.")
        title = "Multiple Proton builds detected:" if low == "proton" else "Multiple Wine runners detected:"
        return pick_runner(title, matching, interactive)
    if "/" in spec or spec.startswith("~"):
        runner = runner_from_path(Path(spec), steam_path)
        # Keep the friendly name when the path is one of the detected runners.
        return next((r for r in runners if r.executable.resolve() == runner.executable), runner)
    exact = [r for r in runners if r.name.lower() == low]
    if exact:
        return exact[0]
    partial = [r for r in runners if low in r.name.lower()]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        if interactive:
            return pick_runner(f"Several runners match '{spec}':", partial, True)
        names = ", ".join(r.name for r in partial)
        fail(f"Runner name '{spec}' is ambiguous ({names}). Use the full name or a path.")
    fail(f"Requested runner not found: {spec}. Run --list-runners to see detected runners.")


# --- Prefixes ---


def normalize_prefix(raw_prefix: Path, runner: Runner | None) -> tuple[Path, Path]:
    """Return (wine prefix containing drive_c, Proton compat data dir)."""
    p = raw_prefix.expanduser().absolute()
    if p.name == "pfx":
        return p, p.parent
    if is_dir(p / "pfx/drive_c") and not is_dir(p / "drive_c"):
        return p / "pfx", p
    if runner and runner.kind == "proton" and not is_dir(p / "drive_c"):
        return p / "pfx", p
    return p, p


def prefix_kind(path: Path) -> str | None:
    """Guess whether a prefix belongs to Proton (compatdata layout) or plain Wine."""
    if path.name == "pfx" or is_dir(path / "pfx") or is_file(path / "config_info") or is_file(path / "version"):
        return "proton"
    if is_dir(path / "drive_c"):
        return "wine"
    return None


@dataclass(frozen=True)
class PrefixCandidate:
    path: Path
    kind: str | None
    has_game: bool

    def label(self) -> str:
        kind = (self.kind or "unknown").upper()
        return f"{self.path} [{kind}{' - game installed' if self.has_game else ''}]"


def discover_prefixes(steam_path: Path | None = None) -> list[PrefixCandidate]:
    """Find Wine/Proton prefixes containing Re-Fragmented, plus this tool's default prefixes."""
    candidates: list[PrefixCandidate] = []
    seen: set[Path] = set()
    named_defaults = (Path.home() / ".wine-refragmented", Path.home() / ".proton-refragmented")

    def check_dir(base: Path) -> None:
        if not is_dir(base):
            return
        real = base.resolve()
        if real in seen:
            return
        kind = prefix_kind(base)
        has_game = any(launcher_in(pf / GAME_SUBDIR) for pf in (base, base / "pfx"))
        if has_game or base in named_defaults:
            seen.add(real)
            candidates.append(PrefixCandidate(base, kind, has_game))

    for base in (*named_defaults, Path.home() / ".wine"):
        check_dir(base)
    for sroot in find_steam_roots(steam_path):
        for entry in safe_listdir(sroot / "steamapps/compatdata"):
            check_dir(entry)
    for extra_root in (
        Path.home() / "Games",
        Path.home() / ".local/share/bottles/bottles",
        Path.home() / "Games/Heroic/Prefixes/default",
    ):
        for entry in safe_listdir(extra_root):
            check_dir(entry)
    # Prefixes with the game installed first.
    candidates.sort(key=lambda c: not c.has_game)
    return candidates


# --- Saved defaults (config.json) ---


def load_saved_config(config_path: Path = CONFIG_PATH) -> dict:
    """Load config.json, keeping only keys with the expected types."""
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        warn(f"ignoring unreadable {config_path}: {exc}")
        return {}
    if not isinstance(data, dict):
        warn(f"ignoring {config_path}: not a JSON object")
        return {}
    clean: dict = {}
    for key in ("runner", "runner_name", "runner_kind", "proton_path", "wine_prefix",
                "install_dir", "steam_path", "backend", "title", "chaosgate_dir"):
        if isinstance(data.get(key), str) and data[key]:
            clean[key] = data[key]
    if isinstance(data.get("bindings"), dict):
        clean["bindings"] = data["bindings"]  # validated by load_bindings
    if clean.get("backend") not in (None, "auto", "x11", "evdev"):
        clean.pop("backend")
    if data.get("block_real_keys") in BLOCK_MODES:
        clean["block_real_keys"] = data["block_real_keys"]
    if data.get("camera_keys") in CAMERA_KEY_MODES:
        clean["camera_keys"] = data["camera_keys"]
    if data.get("gui_theme") in ("light", "dark"):
        clean["gui_theme"] = data["gui_theme"]  # the settings window's theme; the companion ignores it
    if data.get("camera_feel") in CAMERA_FEELS:
        clean["camera_feel"] = data["camera_feel"]
    if data.get("launch_with") in LAUNCH_WITH:
        clean["launch_with"] = data["launch_with"]
    speed = data.get("game_camera_speed")
    if isinstance(speed, (int, float)) and not isinstance(speed, bool) and \
            GAME_CAMERA_SPEED_RANGE[0] <= speed <= GAME_CAMERA_SPEED_RANGE[1]:
        clean["game_camera_speed"] = float(speed)
    for key in ("invert_y", "scroll_zoom", "logs", "x11_input", "wayland_input", "auto_update"):
        if isinstance(data.get(key), bool):
            clean[key] = data[key]
    if isinstance(data.get("update_repo"), str) and UPDATE_REPO_RE.fullmatch(data["update_repo"]):
        clean["update_repo"] = data["update_repo"]
    for key, upper in (("sensitivity", MAX_SENSITIVITY), ("scroll_step", MAX_SCROLL_STEP)):
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if math.isfinite(value) and 0 < value <= upper:
                clean[key] = float(value)
    return clean


_config_mutex = threading.RLock()
_config_lock_depth = 0


@contextlib.contextmanager
def config_lock(config_path: Path = CONFIG_PATH):
    """Hold this around every read-modify-write of config.json.

    Atomic replacement keeps readers from seeing half a file, but two writers that each read,
    change and write can still lose one of the updates (for example the Wayland worker reporting
    a scroll speed while the companion saves its settings at exit). A thread lock serializes the
    companion's own threads, and an flock on the config folder serializes it with other processes
    (the settings window, a second companion). Nested use only locks once.
    """
    global _config_lock_depth
    with _config_mutex:
        _config_lock_depth += 1
        fd = None
        try:
            if _config_lock_depth == 1:
                try:
                    config_path.parent.mkdir(parents=True, exist_ok=True)
                    fd = os.open(config_path.parent, os.O_RDONLY | os.O_DIRECTORY)
                    fcntl.flock(fd, fcntl.LOCK_EX)
                except OSError:
                    if fd is not None:
                        os.close(fd)
                    fd = None  # the write below reports the problem
            yield
        finally:
            if fd is not None:
                os.close(fd)  # releases the flock
            _config_lock_depth -= 1


def save_config(payload: dict, config_path: Path = CONFIG_PATH) -> None:
    body = {"version": CONFIG_VERSION, **{k: v for k, v in payload.items() if v is not None}}
    with config_lock(config_path):
        atomic_write_text(config_path, json.dumps(body, indent=2) + "\n", mode=0o600)


@dataclass
class Settings:
    """Effective settings after merging command-line flags over saved defaults."""

    sensitivity: float
    invert_y: bool
    scroll_zoom: bool
    scroll_step: float
    backend: str
    title: str | None
    steam_path: Path | None
    install_dir: Path | None
    block_real_keys: str = "off"
    camera_keys: str = "hold"
    camera_feel: str = "follow"
    game_camera_speed: float | None = None
    logs: bool = True
    bindings: dict = dataclasses.field(default_factory=lambda: dict(DEFAULT_BINDINGS))
    launch_with: str = "official"
    chaosgate_dir: Path | None = None
    x11_input: bool = True       # the helper's key and mouse bindings on X11 (off: the game starts alone)
    wayland_input: bool = True   # the same for the Wayland worker
    update_repo: str | None = None
    auto_update: bool = True


def merge_settings(args: argparse.Namespace, saved: dict) -> Settings:
    def pick(name: str, default):
        value = getattr(args, name)
        return value if value is not None else saved.get(name, default)

    steam = args.steam_path or (Path(saved["steam_path"]) if "steam_path" in saved else None)
    install = args.install_dir or (Path(saved["install_dir"]) if "install_dir" in saved else None)
    gate = getattr(args, "chaosgate_dir", None) or (Path(saved["chaosgate_dir"]) if "chaosgate_dir" in saved else None)
    return Settings(
        sensitivity=pick("sensitivity", DEFAULT_SENSITIVITY),
        invert_y=pick("invert_y", False),
        scroll_zoom=pick("scroll_zoom", False),
        scroll_step=pick("scroll_step", DEFAULT_SCROLL_STEP),
        backend=pick("backend", "auto"),
        title=pick("title", None),
        steam_path=steam.expanduser().absolute() if steam else None,
        install_dir=install.expanduser().absolute() if install else None,
        block_real_keys=pick("block_real_keys", "off"),
        camera_keys=pick("camera_keys", "hold"),
        camera_feel=pick("camera_feel", "follow"),
        game_camera_speed=pick("game_camera_speed", None) or None,  # off (0.0) means unset
        logs=pick("logs", True),
        bindings=load_bindings(saved.get("bindings")),
        launch_with=getattr(args, "launch_with", None) or saved.get("launch_with", "official"),
        chaosgate_dir=gate.expanduser().absolute() if gate else None,
        x11_input=pick("x11_input", True),
        wayland_input=pick("wayland_input", True),
        update_repo=pick("update_repo", None),
        auto_update=pick("auto_update", True),
    )


def config_payload(settings: Settings, runner: Runner | None, prefix: Path) -> dict:
    return {
        "runner": str(runner.executable) if runner else None,
        "runner_name": runner.name if runner else None,
        "runner_kind": runner.kind if runner else None,
        # Older releases read proton_path; keep writing it so configs stay compatible.
        "proton_path": str(runner.executable.parent) if runner and runner.kind == "proton" else None,
        "wine_prefix": str(prefix),
        "install_dir": str(settings.install_dir) if settings.install_dir else None,
        "steam_path": str(settings.steam_path) if settings.steam_path else None,
        "backend": settings.backend,
        "title": settings.title,
        "sensitivity": settings.sensitivity,
        "invert_y": settings.invert_y,
        "scroll_zoom": settings.scroll_zoom,
        "scroll_step": settings.scroll_step,
        "block_real_keys": settings.block_real_keys,
        "camera_keys": settings.camera_keys,
        "camera_feel": settings.camera_feel,
        "game_camera_speed": settings.game_camera_speed,
        "logs": None if settings.logs else False,  # only "off" is stored
        "bindings": changed_bindings(settings.bindings) or None,
        "launch_with": None if settings.launch_with == "official" else settings.launch_with,
        "chaosgate_dir": str(settings.chaosgate_dir) if settings.chaosgate_dir else None,
        # Only "off" is stored for these; on is the default.
        "x11_input": None if settings.x11_input else False,
        "wayland_input": None if settings.wayland_input else False,
        "update_repo": settings.update_repo or None,
        "auto_update": None if settings.auto_update else False,
    }


def update_saved_settings(changes: dict, config_path: Path = CONFIG_PATH) -> bool:
    """Write these values into config.json (creating it if needed), keeping every other key as it is.

    A value of None removes that key, so the built-in default applies again.
    """
    try:
        with config_lock(config_path):
            data = json.loads(config_path.read_text(encoding="utf-8")) if is_file(config_path) else {}
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
            data.setdefault("version", CONFIG_VERSION)
            for key, value in changes.items():
                if value is None:
                    data.pop(key, None)
                else:
                    data[key] = value
            atomic_write_text(config_path, json.dumps(data, indent=2) + "\n", mode=0o600)
    except (OSError, ValueError) as exc:
        warn(f"could not save {', '.join(changes)} to {config_path}: {exc}")
        return False
    return True


def update_saved_setting(key: str, value: object, config_path: Path = CONFIG_PATH) -> bool:
    return update_saved_settings({key: value}, config_path)


# Settings given on the command line are remembered when the helper exits (see
# remembered_settings). Launch-only options (--no-launch, --check-only, --no-auto-exit,
# --non-interactive) and the one-shot actions are never saved.
REMEMBERED_OPTIONS = ("sensitivity", "invert_y", "scroll_zoom", "scroll_step", "block_real_keys", "camera_keys",
                      "camera_feel", "game_camera_speed", "logs", "title", "backend", "runner", "proton_path", "steam_path",
                      "wine_prefix", "install_dir", "launch_with", "chaosgate_dir", "x11_input", "wayland_input",
                      "update_repo", "auto_update")
scroll_step_changed_in_game = False  # set when Shift/Ctrl+F9 saved a newer value during this run


def remembered_settings(args: argparse.Namespace, settings: Settings, runner: Runner | None,
                        prefix: Path) -> dict:
    """The config.json values for the options the user gave on the command line."""
    given = {name for name in REMEMBERED_OPTIONS if getattr(args, name, None) is not None}
    payload = config_payload(settings, runner, prefix)
    changes: dict = {}
    for name in ("sensitivity", "invert_y", "scroll_zoom", "scroll_step", "block_real_keys", "camera_keys",
                 "camera_feel", "game_camera_speed", "logs", "title", "backend", "steam_path", "install_dir", "wine_prefix",
                 "chaosgate_dir", "x11_input", "wayland_input", "update_repo", "auto_update"):
        if name in given:
            changes[name] = payload[name]
    if "launch_with" in given:
        changes["launch_with"] = settings.launch_with  # stored even when 'official', so it overrides
    if given & {"runner", "proton_path"} and runner is not None:
        for name in ("runner", "runner_name", "runner_kind", "proton_path"):
            changes[name] = payload[name]
    return changes


def remember_settings(changes: dict) -> None:
    """Save the command-line settings at exit; a scroll speed changed in game wins over --scroll-step."""
    if not changes:
        return
    with config_lock():  # a scroll speed saved from the worker's thread can't slip in between
        if scroll_step_changed_in_game:
            changes.pop("scroll_step", None)
        if changes and update_saved_settings(changes):
            print(f"Remembered for next time in {CONFIG_PATH}: {', '.join(sorted(changes))}.", flush=True)


def adjust_scroll_step(step: float, faster: bool) -> float:
    step = step * SCROLL_STEP_FACTOR if faster else step / SCROLL_STEP_FACTOR
    return round(min(MAX_SCROLL_STEP, max(MIN_SCROLL_STEP, step)), 2)


def save_scroll_step(step: float) -> None:
    """Remember a scroll speed changed with Shift+F9 / Ctrl+F9."""
    global scroll_step_changed_in_game
    with config_lock():
        saved = update_saved_setting("scroll_step", step)
        if saved:
            scroll_step_changed_in_game = True
    if saved:
        print(f"Scroll speed: {step:g} (saved)", flush=True)
    else:
        print(f"Scroll speed: {step:g} (not saved)", flush=True)


def scroll_notch_hold(settings_sensitivity: float, step: float) -> float:
    return SCROLL_NOTCH_HOLD * settings_sensitivity * step


def handle_show_defaults() -> None:
    if not is_file(CONFIG_PATH):
        print(f"No saved defaults ({CONFIG_PATH} does not exist).")
        return
    saved = load_saved_config()
    bindings = saved.pop("bindings", None)
    print(f"Saved defaults ({CONFIG_PATH}):")
    if not saved:
        print("  (none)")
    for key, value in saved.items():
        print(f"  {key}: {value}")
    if bindings:
        print("  key bindings: changed (see --show-bindings)")


def remove_config() -> bool:
    """Delete config.json (and its folder when empty). False if there was nothing to delete."""
    try:
        CONFIG_PATH.unlink()
    except FileNotFoundError:
        return False
    with contextlib.suppress(OSError):
        CONFIG_DIR.rmdir()
    return True


def handle_clear_defaults() -> None:
    """Forget the saved runner, prefix and control settings. Key bindings have --reset-bindings."""
    if not is_file(CONFIG_PATH):
        print(f"No saved defaults to clear ({CONFIG_PATH} does not exist).")
        return
    bindings = changed_bindings(load_bindings(load_saved_config().get("bindings")))
    if bindings:
        save_config({"bindings": bindings})
        print(f"Removed saved defaults from {CONFIG_PATH}; your key bindings were kept "
              "(--reset-bindings resets them).")
    elif remove_config():
        print(f"Removed saved defaults: {CONFIG_PATH}")


# --- Key bindings ---
#
# Each action sends one fixed key to the game (the game's own keymap) or toggles a helper mode.
# Only the inputs that trigger an action can be changed; the keys the game itself uses stay
# reserved so a binding can never fight the game's keymap.

@dataclass(frozen=True)
class Action:
    output: str | None  # game key the action sends, or None for a helper toggle
    default: tuple[str, ...]
    keyboard_only: bool  # helper toggles must be keys: mouse buttons are only read during capture
    description: str


ACTIONS: dict[str, Action] = {
    "capture": Action(None, ("f8",), True, "Toggle mouse look"),
    "scroll_mode": Action(None, ("f9",), True, "Toggle scroll zoom; with Shift / Ctrl: faster / slower scrolling"),
    "circle": Action("x", ("mouse_left",), False, "Circle / confirm (sends X)"),
    "cross": Action("z", ("mouse_right", "space"), False, "Cross / cancel (sends Z)"),
    "square": Action("f", ("mouse_middle",), False, "Square (sends F)"),
    "triangle": Action("m", ("tab",), False, "Triangle / menu (sends M)"),
    "l1": Action("q", (), False, "L1 (sends Q)"),
    "r1": Action("e", (), False, "R1 (sends E)"),
    "l2": Action("1", (), False, "L2 / shortcut set (sends 1)"),
    "r2": Action("2", (), False, "R2 / shortcut set (sends 2)"),
    "l3": Action("c", (), False, "L3 / centre camera (sends C)"),
    "r3": Action("v", (), False, "R3 / map size (sends V)"),
}
DEFAULT_BINDINGS: dict[str, tuple[str, ...]] = {name: a.default for name, a in ACTIONS.items()}

# Keys the game itself uses, which can never be bound: movement W/A/S/D and the arrow keys, camera
# I/J/K/L, the buttons X/Z/F/M and Q/E/1/2/C/V (BUTTON_KEYS), Backspace (cancel), Left Alt (moves
# the camera), and the client's own hotkeys (F1 developer console, F2 notifications, F12 hide HUD,
# Enter chat). Escape and Print Screen are never offered. Shift and Ctrl are not offered at all because they adjust scroll
# speed together with the scroll_mode key. Keep in step with RESERVED_CODES in wayland-worker.sh.
RESERVED_KEYS = frozenset([*"wasdijklxzfm", *BUTTON_KEYS, "up", "down", "left", "right", "backspace", "alt_l",
                           "f1", "f2", "f12", "enter"])
# The helper's own toggles (capture, scroll_mode) may only be keys nobody types text with. The Wayland
# worker reads every keyboard and reports when a toggle changes, so a toggle on a letter would show
# each press of that letter, in any program, to whatever started the worker. Keep in step with
# TOGGLE_CODES in wayland-worker.sh.
TOGGLE_KEYS = frozenset([f"f{n}" for n in range(3, 12)] + ["insert", "delete", "home", "end", "pageup", "pagedown"])
TOGGLE_KEYS_TEXT = "F3 to F11, Insert, Delete, Home, End, Page Up or Page Down"


def _input_table() -> dict[str, tuple[object, str]]:
    """Input name -> (X11 keysym name or ("button", number), evdev code name)."""
    table: dict[str, tuple[object, str]] = {}
    for c in "abcdefghijklmnopqrstuvwxyz":
        table[c] = (c, f"KEY_{c.upper()}")
    for d in "0123456789":
        table[d] = (d, f"KEY_{d}")
        table[f"kp{d}"] = (f"KP_{d}", f"KEY_KP{d}")
    for n in range(1, 13):
        table[f"f{n}"] = (f"F{n}", f"KEY_F{n}")
    for name, keysym, code in (
        ("tab", "Tab", "KEY_TAB"), ("space", "space", "KEY_SPACE"), ("enter", "Return", "KEY_ENTER"),
        ("backspace", "BackSpace", "KEY_BACKSPACE"), ("capslock", "Caps_Lock", "KEY_CAPSLOCK"),
        ("grave", "grave", "KEY_GRAVE"), ("minus", "minus", "KEY_MINUS"), ("equal", "equal", "KEY_EQUAL"),
        ("bracketleft", "bracketleft", "KEY_LEFTBRACE"), ("bracketright", "bracketright", "KEY_RIGHTBRACE"),
        ("backslash", "backslash", "KEY_BACKSLASH"), ("semicolon", "semicolon", "KEY_SEMICOLON"),
        ("apostrophe", "apostrophe", "KEY_APOSTROPHE"), ("comma", "comma", "KEY_COMMA"),
        ("period", "period", "KEY_DOT"), ("slash", "slash", "KEY_SLASH"),
        ("insert", "Insert", "KEY_INSERT"), ("delete", "Delete", "KEY_DELETE"), ("home", "Home", "KEY_HOME"),
        ("end", "End", "KEY_END"), ("pageup", "Prior", "KEY_PAGEUP"), ("pagedown", "Next", "KEY_PAGEDOWN"),
        ("up", "Up", "KEY_UP"), ("down", "Down", "KEY_DOWN"), ("left", "Left", "KEY_LEFT"),
        ("right", "Right", "KEY_RIGHT"), ("alt_l", "Alt_L", "KEY_LEFTALT"), ("alt_r", "Alt_R", "KEY_RIGHTALT"),
    ):
        table[name] = (keysym, code)
    for name, button, code in (
        ("mouse_left", 1, "BTN_LEFT"), ("mouse_middle", 2, "BTN_MIDDLE"), ("mouse_right", 3, "BTN_RIGHT"),
        ("mouse_back", 8, "BTN_SIDE"), ("mouse_forward", 9, "BTN_EXTRA"),
    ):
        table[name] = (("button", button), code)
    return table


INPUTS = _input_table()


def is_mouse_input(name: str) -> bool:
    return name.startswith("mouse_")


class BindingError(ValueError):
    pass


def parse_binding_inputs(action: str, text: str | list | tuple) -> tuple[str, ...]:
    """Validate the inputs for one action; 'none' unbinds an action that may be left unbound."""
    if action not in ACTIONS:
        raise BindingError(f"unknown action '{action}' (choose from {', '.join(ACTIONS)})")
    items = text.split(",") if isinstance(text, str) else list(text)
    names = [str(item).strip().lower() for item in items if str(item).strip()]
    if names == ["none"]:
        if ACTIONS[action].keyboard_only:
            raise BindingError(f"'{action}' needs at least one key")
        return ()
    if not names:
        raise BindingError(f"no inputs given for '{action}'")
    for name in names:
        if name in RESERVED_KEYS:
            raise BindingError(f"'{name}' is reserved by the game's keymap and can't be bound")
        if name not in INPUTS:
            raise BindingError(f"unknown input '{name}' (run --show-bindings for the list)")
        if ACTIONS[action].keyboard_only and is_mouse_input(name):
            raise BindingError(f"'{action}' must be a keyboard key, not a mouse button")
        if ACTIONS[action].keyboard_only and name not in TOGGLE_KEYS:
            raise BindingError(f"'{action}' must be one of {TOGGLE_KEYS_TEXT}, not a key used for typing")
    return tuple(dict.fromkeys(names))  # keep order, drop repeats


def check_binding_conflicts(bindings: dict[str, tuple[str, ...]]) -> None:
    owner: dict[str, str] = {}
    for action, names in bindings.items():
        for name in names:
            if name in owner:
                raise BindingError(f"'{name}' is bound to both '{owner[name]}' and '{action}'")
            owner[name] = action


def load_bindings(raw: object) -> dict[str, tuple[str, ...]]:
    """Defaults with valid saved overrides applied; invalid entries are ignored with a warning."""
    bindings = dict(DEFAULT_BINDINGS)
    if not isinstance(raw, dict):
        return bindings
    for action, value in raw.items():
        try:
            if not isinstance(value, list):
                raise BindingError("expected a list of inputs")
            # An empty list is a game button unbound with 'none'.
            bindings[action] = parse_binding_inputs(action, value or ["none"])
        except BindingError as exc:
            warn(f"ignoring saved binding for {action}: {exc}")
    try:
        check_binding_conflicts(bindings)
    except BindingError as exc:
        warn(f"saved key bindings conflict ({exc}); using the defaults.")
        return dict(DEFAULT_BINDINGS)
    return bindings


def changed_bindings(bindings: dict[str, tuple[str, ...]]) -> dict[str, list[str]]:
    return {a: list(v) for a, v in bindings.items() if v != DEFAULT_BINDINGS[a]}


def format_inputs(names: tuple[str, ...]) -> str:
    return ", ".join(names) if names else "(none)"


def handle_show_bindings() -> None:
    bindings = load_bindings(load_saved_config().get("bindings"))
    print("Key bindings (action: inputs):")
    for action, info in ACTIONS.items():
        mark = "" if bindings[action] == info.default else f"   [default: {format_inputs(info.default)}]"
        print(f"  {action:<12} {format_inputs(bindings[action]):<24} {info.description}{mark}")
    print(f"\nReserved by the game (can't be bound): {', '.join(n for n in INPUTS if n in RESERVED_KEYS)}, "
          "escape, print screen, shift, ctrl")
    print("Available inputs: " + ", ".join(n for n in INPUTS if n not in RESERVED_KEYS))
    print("\nChange with --bind ACTION=INPUT[,INPUT...] (use 'none' to unbind a game button); "
          "reset with --reset-bindings [ACTION ...].")


def save_bindings(bindings: dict[str, tuple[str, ...]]) -> None:
    """Store only the changed actions in config.json, creating it if needed."""
    with config_lock():
        _save_bindings(bindings)


def _save_bindings(bindings: dict[str, tuple[str, ...]]) -> None:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if is_file(CONFIG_PATH) else {}
    except (OSError, ValueError) as exc:
        fail(f"cannot update {CONFIG_PATH}: {exc}")
    if not isinstance(data, dict):
        fail(f"cannot update {CONFIG_PATH}: not a JSON object")
    data.setdefault("version", CONFIG_VERSION)
    changed = changed_bindings(bindings)
    if changed:
        data["bindings"] = changed
    else:
        data.pop("bindings", None)
    atomic_write_text(CONFIG_PATH, json.dumps(data, indent=2) + "\n", mode=0o600)


def block_message(mode: str) -> str:
    when = "while mouse look is on" if mode == "mouselook" else "while the game has focus"
    return f"Real {'/'.join(k.upper() for k in GAME_KEYS)} presses are blocked {when}; the helper's own presses still work."


def describe_bindings(bindings: dict[str, tuple[str, ...]]) -> str:
    labels = {"capture": "toggle mouse look", "scroll_mode": "toggle scroll zoom (Shift/Ctrl: faster/slower)",
              "circle": "Circle", "cross": "Cross", "square": "Square", "triangle": "Triangle",
              "l1": "L1", "r1": "R1", "l2": "L2", "r2": "R2", "l3": "L3", "r3": "R3"}
    return "; ".join(f"{format_inputs(bindings[a]).replace(', ', '/')}: {labels[a]}"
                     for a in ACTIONS if bindings[a])


def handle_bind(specs: list[str]) -> None:
    bindings = load_bindings(load_saved_config().get("bindings"))
    try:
        for spec in specs:
            action, sep, inputs = spec.partition("=")
            if not sep:
                raise BindingError(f"'{spec}' is not ACTION=INPUT[,INPUT...]")
            bindings[action.strip().lower()] = parse_binding_inputs(action.strip().lower(), inputs)
        check_binding_conflicts(bindings)
    except BindingError as exc:
        fail(f"{exc}. Nothing was changed.")
    save_bindings(bindings)
    print(f"Saved key bindings to {CONFIG_PATH}.")
    handle_show_bindings()


def handle_reset_bindings(actions: list[str]) -> None:
    bindings = load_bindings(load_saved_config().get("bindings"))
    unknown = [a for a in actions if a.lower() not in ACTIONS]
    if unknown:
        fail(f"unknown action(s): {', '.join(unknown)} (choose from {', '.join(ACTIONS)}). Nothing was changed.")
    for action in [a.lower() for a in actions] or list(ACTIONS):
        bindings[action] = DEFAULT_BINDINGS[action]
    try:
        check_binding_conflicts(bindings)
    except BindingError as exc:
        fail(f"resetting only those actions would conflict ({exc}); reset all with --reset-bindings. "
             "Nothing was changed.")
    save_bindings(bindings)
    print("Reset key bindings" + (f" for {', '.join(actions)}." if actions else " to the defaults."))
    handle_show_bindings()


# --- Key probe (--probe-keys) ---
#
# The game's keyboard keys for R1/R2/R3/L1/L2/L3/Start/Select are not stored in any file, so they
# are found by trying keys one at a time. "ask" mode: you press each controller button and each
# keyboard key yourself and say what happened. The probe never presses keys itself: everything
# that reaches the game is pressed by you (server rule: nothing plays for the player). Results go to
# PROBE_PATH.

PROBE_PATH = CONFIG_DIR / "key-probe.json"
PROBE_MODES = ("ask", "results", "reset")
PROBE_BUTTONS = ("r1", "r2", "r3", "l1", "l2", "l3", "start", "select")
PROBE_EXTRA_KEYS = {  # probed only: never offered as bindings
    "escape": "Escape", "shift_l": "Shift_L", "shift_r": "Shift_R",
    "ctrl_l": "Control_L", "ctrl_r": "Control_R",
}
PROBE_LAUNCH_LOG = WRAPPER_DIR / "probe-launch.log"  # output of a game started by the probe


def probe_candidates(bindings: dict[str, tuple[str, ...]]) -> tuple[list[str], list[str]]:
    """(keys to probe, keys skipped because the helper uses them), likeliest keys first."""
    bound = {name for names in bindings.values() for name in names}
    order = [*"qertyuopghcvbn", *"1234567890", "escape", "tab", "space", "backspace",
             "shift_l", "ctrl_l", "alt_l", "shift_r", "ctrl_r", "alt_r", "capslock",
             "up", "down", "left", "right", "pageup", "pagedown", "home", "end", "insert", "delete",
             "grave", "minus", "equal", "bracketleft", "bracketright", "backslash", "semicolon",
             "apostrophe", "comma", "period", "slash",
             *(f"f{n}" for n in range(1, 13)), *(f"kp{d}" for d in "0123456789")]
    keys, skipped = [], []
    for name in order:
        if name in RESERVED_KEYS:
            continue
        (skipped if name in bound else keys).append(name)
    return keys, skipped


def probe_keysym(name: str) -> str:
    return PROBE_EXTRA_KEYS.get(name) or str(INPUTS[name][0])


def load_probe(path: Path = PROBE_PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"controller": {}, "keys": {}}
    if not isinstance(data, dict):
        return {"controller": {}, "keys": {}}
    return {part: {str(k): str(v) for k, v in data.get(part, {}).items()}
            if isinstance(data.get(part), dict) else {} for part in ("controller", "keys")}


def save_probe(data: dict, path: Path = PROBE_PATH) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n", mode=0o600)


def _norm(text: str) -> str:
    return " ".join(text.lower().replace(".", " ").replace(",", " ").split())


def probe_matches(data: dict) -> dict[str, list[str]]:
    """Controller button -> keys whose noted effect is the same as the button's (case/spacing ignored)."""
    by_effect: dict[str, list[str]] = {}
    for key, effect in data["keys"].items():
        if effect:
            by_effect.setdefault(_norm(effect), []).append(key)
    return {button: by_effect.get(_norm(effect), []) for button, effect in data["controller"].items() if effect}


def print_probe_results(data: dict, path: Path = PROBE_PATH) -> None:
    print(f"Key probe results ({path}):")
    if not data["controller"] and not data["keys"]:
        print("  nothing recorded yet. Run --probe-keys ask.")
        return
    if data["controller"]:
        print("\nController buttons:")
        matches = probe_matches(data)
        for button in PROBE_BUTTONS:
            effect = data["controller"].get(button)
            if effect is None:
                continue
            found = matches.get(button)
            same = f"   same as key: {', '.join(found)}" if found else ""
            print(f"  {button.upper():<7} {effect or '(nothing)'}{same}")
    effects = {k: v for k, v in data["keys"].items() if v}
    print(f"\nKeyboard keys with an effect ({len(effects)} of {len(data['keys'])} tried):")
    for key, effect in effects.items():
        print(f"  {key:<12} {effect}")
    if not effects:
        print("  none yet")


def _ask(prompt: str) -> str | None:
    """One line of input; None when the user quits (q, EOF or Ctrl+C)."""
    try:
        answer = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return None if answer.lower() in ("q", "quit") else answer


def probe_ask(data: dict, keys: list[str], path: Path = PROBE_PATH) -> None:
    print("Ask mode: switch to the game for each step, then come back here and type what happened.\n"
          "Press Enter alone for 'nothing happened', type q to stop (answers are saved as you go; run "
          "--probe-keys ask again to carry on).\nTip: use the same words for the same effect, for "
          "example 'opens map', so the probe can match keys to buttons.\n")
    todo = [b for b in PROBE_BUTTONS if b not in data["controller"]]
    if todo:
        print("Step 1: controller buttons.")
    for button in todo:
        answer = _ask(f"  Press {button.upper()} on the controller in game. What happened? ")
        if answer is None:
            return
        data["controller"][button] = answer
        save_probe(data, path)
    todo = [k for k in keys if k not in data["keys"]]
    if todo:
        print(f"\nStep 2: keyboard keys ({len(todo)} left).")
    for n, key in enumerate(todo, 1):
        answer = _ask(f"  [{n}/{len(todo)}] Press {key.upper()} in game. What happened? ")
        if answer is None:
            return
        data["keys"][key] = answer
        save_probe(data, path)


def game_is_running() -> bool:
    """True while our game client or its launcher runs (any prefix)."""
    names = GAME_EXE_NAMES | {name.lower() for name in LAUNCHER_EXES}
    return any(any(_win_basename(arg) in names for arg in _proc_cmdline(entry)) for entry in _own_processes())


def probe_start_game() -> None:
    """Start the game with the saved settings in the background, as a normal launch would."""
    PROBE_LAUNCH_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(PROBE_LAUNCH_LOG, "wb") as log:
        subprocess.Popen(list(self_argv("--non-interactive")), stdin=subprocess.DEVNULL,
                         stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    print(f"Starting the game with your saved settings (its output goes to {PROBE_LAUNCH_LOG}).", flush=True)


def probe_wait_until_ready() -> bool:
    """Make sure the game runs, then wait until the user is past login. False: the user quit."""
    if not game_is_running():
        print("The game isn't running.")
        if ask_yes_no("Start it now with your saved settings? [Y/n]: ", default=True):
            probe_start_game()
        else:
            print("Start the game your usual way (menu, Steam or shortcut), then come back here.")
    print("\nLog in and get into the game (on a field or in town). Nothing is sent or asked until you're ready.")
    while True:
        answer = _ask("Press Enter here when you're in game (q to quit): ")
        if answer is None:
            return False
        if game_is_running():
            return True
        print("  The game isn't running yet (still loading?). Press Enter again once it is.")


def handle_probe_keys(args: argparse.Namespace) -> int:
    mode = args.probe_keys or "ask"
    if mode == "reset":
        try:
            PROBE_PATH.unlink()
            print(f"Removed {PROBE_PATH}.")
        except FileNotFoundError:
            print("No key probe results to remove.")
        return 0
    data = load_probe()
    if mode == "results":
        print_probe_results(data)
        return 0
    keys, skipped = probe_candidates(load_bindings(load_saved_config().get("bindings")))
    if skipped:
        print(f"Skipped because the helper uses them for its own bindings: {', '.join(skipped)} "
              "(probe them with the helper stopped, or after --reset-bindings).")
    if not sys.stdin.isatty():
        fail("--probe-keys ask needs a terminal to type answers in.")
    if not probe_wait_until_ready():
        return 0
    probe_ask(data, keys)
    print()
    print_probe_results(data)
    return 0


# --- Session and sudo helpers ---


def detect_session() -> str:
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session in ("x11", "wayland"):
        return session
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    try:
        return "wayland" if any(path.is_socket() for path in runtime.glob("wayland-*")) else "x11"
    except OSError:
        return "x11"


def os_release_id(path: Path | None = None) -> str:
    """The ID= field of /etc/os-release, lowercase ("steamos" on a Steam Deck), or "" if unknown."""
    try:
        path = path or OS_RELEASE
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("ID="):
                return line[3:].strip().strip('"').lower()
    except OSError:
        pass
    return ""


def is_steamos() -> bool:
    return os_release_id() == "steamos"


def gamescope_is_desktop() -> bool:
    """True when gamescope is the whole session (Steam Deck Gaming Mode), not a window on a desktop."""
    return "gamescope" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower()


def in_nested_gamescope() -> bool:
    """True when this runs inside a gamescope window on a normal desktop (gamescope -- ...).

    Its XWayland only knows what happens inside that window: whether the window itself is in front
    of the desktop can't be seen from here, so its focus proves nothing for system-wide input."""
    return bool(os.environ.get("GAMESCOPE_WAYLAND_DISPLAY")) and not gamescope_is_desktop()


def in_gamescope_session() -> bool:
    """True in Steam Deck Gaming Mode (or any gamescope session), where games run in XWayland."""
    return "gamescope" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower() or bool(
        os.environ.get("GAMESCOPE_WAYLAND_DISPLAY"))


# gamescope (Steam Deck Gaming Mode) passes XTEST input and pointer warps on through libei, and a
# Deck once froze at the helper's first virtual input there ("gamescope_ei: Unhandled libei
# event!"). Under gamescope the helper therefore waits briefly after the game window first has
# focus before its first virtual input, and warps the pointer back to the centre less often
# (motion is tracked between warps, so none is lost). This is a mitigation, not a known fix.
# When another client keeps the pointer grabbed (on a Steam Deck the game itself did: Wine turns
# the game's ClipCursor/SetCapture into an X pointer grab), mouse look starts without a grab
# after this long: the cursor is hidden and re-centred as usual, but mouse buttons and the wheel
# stay with the game.
GRAB_FALLBACK_AFTER = 0.5
GAMESCOPE_FIRST_INPUT_DELAY = 0.5  # seconds after the game window first has focus
GAMESCOPE_WARP_INTERVAL = 0.05     # at most 20 warps a second...
GAMESCOPE_WARP_MARGIN = 48         # ...unless the pointer is this far (px) from the centre


STEAM_DECK_TOGGLE_HINT = (
    "Steam Deck: the built-in controls have no F8/F9. In Gaming Mode open the game's controller "
    "settings (Edit Layout > Back Grips) and set L4 to Keyboard F8 and R4 to Keyboard F9, or bind other "
    "keys with --bind capture=KEY --bind scroll_mode=KEY. The right trackpad is the mouse. For scroll "
    "zoom, set the left trackpad to Scroll Wheel there too: the Deck has no wheel by default, and the "
    "wheel only works while mouse look is on. For stick-like turning with the right trackpad use "
    "--camera-feel stick; to turn faster, raise the game's camera speed with --game-camera-speed 1.5.")


def resolve_backend(requested: str) -> str:
    if requested != "auto":
        return requested
    # On SteamOS and under gamescope the game runs in XWayland, and the X11 backend there needs no
    # root, no installed worker and no extra packages besides python-xlib, so it is the default.
    if is_steamos() or in_gamescope_session():
        return "x11"
    return "evdev" if detect_session() == "wayland" else "x11"


def worker_args(settings: Settings | None = None) -> list[str]:
    """The worker command line. The passwordless sudoers rule allows exactly this prefix plus any arguments."""
    args = [WORKER_PYTHON, "-I", "-u", str(WORKER_PATH)]
    if settings is None:  # a representative command for permission checks
        return args + ["--sensitivity", "1.0"]
    args += ["--sensitivity", str(settings.sensitivity), "--scroll-step", str(settings.scroll_step)]
    if settings.invert_y:
        args.append("--invert-y")
    if settings.scroll_zoom:
        args.append("--scroll-zoom")
    if settings.block_real_keys != "off":
        args += ["--block-real-keys", settings.block_real_keys]
    if settings.camera_keys != "tap":
        args += ["--camera-keys", settings.camera_keys]
    for action, names in changed_bindings(settings.bindings).items():
        codes = ",".join(INPUTS[n][1] for n in names) or "none"
        args += ["--bind", f"{action}={codes}"]
    return args


def can_run_worker_passwordless(sudo: str | None = None) -> bool:
    """True if sudo allows the worker command without a password (wayland-worker.sh --install-passwordless)."""
    sudo = sudo or shutil.which("sudo")
    if not sudo:
        return False
    check = [sudo, "-n", "-l", "-u", WORKER_ACCOUNT, "--", *worker_args()]
    try:
        res = subprocess.run(check, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return res.returncode == 0


def sudo_password_required() -> bool:
    return not can_run_worker_passwordless()


# --- Launcher wrapper, .desktop entry and Steam shortcuts ---


def build_wrapper_script(companion: Path, extra_args: list[str], config_path: Path,
                         appimage: Path | None = None) -> str:
    """Create a launcher wrapper that opens a terminal on first run or when sudo needs a password."""
    q = shlex.quote
    companion_q = q(str(appimage or companion))
    extra_q = " ".join(q(arg) for arg in extra_args)
    check_q = " ".join(q(x) for x in worker_args())

    script = f"""#!/usr/bin/env bash
# Generated by refragmented-linux.py --create-shortcuts. Re-run that command to update it.
set -euo pipefail

COMPANION={companion_q}
CONFIG_FILE={q(str(config_path))}
EXTRA_ARGS=({extra_q})

detect_session() {{
    local s="${{XDG_SESSION_TYPE:-}}"
    s="${{s,,}}"
    if [[ "$s" == "x11" || "$s" == "wayland" ]]; then
        printf '%s' "$s"
        return
    fi
    if [[ -n "${{WAYLAND_DISPLAY:-}}" ]]; then
        printf 'wayland'
        return
    fi
    if [[ -n "${{DISPLAY:-}}" ]]; then
        printf 'x11'
        return
    fi
    local runtime="${{XDG_RUNTIME_DIR:-/run/user/$(id -u)}}"
    if compgen -G "$runtime/wayland-*" >/dev/null; then
        printf 'wayland'
    else
        printf 'x11'
    fi
}}

requested_backend() {{
    local prev=""
    for arg in "${{EXTRA_ARGS[@]}}"; do
        if [[ "$prev" == "--backend" ]]; then
            printf '%s' "$arg"
            return
        fi
        case "$arg" in
            --backend=*)
                printf '%s' "${{arg#--backend=}}"
                return
                ;;
        esac
        prev="$arg"
    done
    printf 'auto'
}}

in_gamescope() {{
    [[ "${{XDG_CURRENT_DESKTOP:-}}" == *[Gg]amescope* || -n "${{GAMESCOPE_WAYLAND_DISPLAY:-}}" ]]
}}

is_steamos() {{
    grep -qxE 'ID="?steamos"?' /etc/os-release 2>/dev/null
}}

needs_terminal() {{
    # Steam Deck Gaming Mode has no terminal to open: run without one (output goes to the log).
    if in_gamescope; then
        return 1
    fi
    # First-time run: no saved runner/prefix yet -> open a terminal for setup and the save prompt
    if [[ ! -f "$CONFIG_FILE" ]] || ! grep -q '"wine_prefix"' "$CONFIG_FILE"; then
        return 0
    fi

    local backend
    backend="$(requested_backend)"
    if [[ "$backend" == "auto" ]]; then
        if is_steamos; then
            backend="x11"
        elif [[ "$(detect_session)" == "wayland" ]]; then
            backend="evdev"
        else
            backend="x11"
        fi
    fi

    if [[ "$backend" == "evdev" ]]; then
        if ! command -v sudo >/dev/null 2>&1; then
            return 0
        fi
        if ! sudo -n -l -u {WORKER_ACCOUNT} -- {check_q} >/dev/null 2>&1; then
            return 0
        fi
    fi

    return 1
}}

run_in_terminal() {{
    local cmd_str
    printf -v cmd_str '%q ' python3 "$COMPANION" "${{EXTRA_ARGS[@]}}"
    cmd_str="${{cmd_str% }}"
    local wrapped="$cmd_str; status=\\$?; if [ \\$status -ne 0 ]; then echo; read -rp 'Exited with error (status '\\$status'). Press Enter to close...'; fi"

    # The user's own choice first, then the desktop's own terminal on COSMIC.
    if [[ -n "${{TERMINAL:-}}" ]] && command -v "${{TERMINAL%% *}}" >/dev/null 2>&1; then
        # shellcheck disable=SC2086
        exec ${{TERMINAL}} -e bash -lc "$wrapped"
    fi
    if [[ "${{XDG_CURRENT_DESKTOP:-}}" == *COSMIC* ]] && command -v cosmic-term >/dev/null 2>&1; then
        exec cosmic-term -e bash -lc "$wrapped"
    fi

    if command -v x-terminal-emulator >/dev/null 2>&1; then
        exec x-terminal-emulator -e bash -lc "$wrapped"
    elif command -v kitty >/dev/null 2>&1; then
        exec kitty bash -lc "$wrapped"
    elif command -v alacritty >/dev/null 2>&1; then
        exec alacritty -e bash -lc "$wrapped"
    elif command -v wezterm >/dev/null 2>&1; then
        exec wezterm start -- bash -lc "$wrapped"
    elif command -v konsole >/dev/null 2>&1; then
        exec konsole -e bash -lc "$wrapped"
    elif command -v gnome-terminal >/dev/null 2>&1; then
        exec gnome-terminal -- bash -lc "$wrapped"
    elif command -v xfce4-terminal >/dev/null 2>&1; then
        exec xfce4-terminal --command="bash -lc $(printf '%q' "$wrapped")"
    elif command -v mate-terminal >/dev/null 2>&1; then
        exec mate-terminal -- bash -lc "$wrapped"
    elif command -v lxterminal >/dev/null 2>&1; then
        exec lxterminal -e "bash -lc $(printf '%q' "$wrapped")"
    elif command -v cosmic-term >/dev/null 2>&1; then
        exec cosmic-term -e bash -lc "$wrapped"
    elif command -v xterm >/dev/null 2>&1; then
        exec xterm -e bash -lc "$wrapped"
    else
        exec python3 "$COMPANION" "${{EXTRA_ARGS[@]}}"
    fi
}}

if [ -t 0 ] && [ -t 1 ]; then
    exec python3 "$COMPANION" "${{EXTRA_ARGS[@]}}" "$@"
fi

if needs_terminal; then
    run_in_terminal
else
    # No terminal (Gaming Mode, or a saved setup started from a menu): the companion writes its own
    # log ({WRAPPER_LOG.name}, the last {LOGS_KEPT} kept) unless logs are off. Anything printed before
    # that starts, such as a Python error, goes to {STARTUP_LOG.name}, which is removed when empty.
    export {LOG_ONLY_ENV}=1
    status=0
    python3 "$COMPANION" "${{EXTRA_ARGS[@]}}" "$@" >{q(str(STARTUP_LOG))} 2>&1 || status=$?
    [[ -s {q(str(STARTUP_LOG))} ]] || rm -f {q(str(STARTUP_LOG))}
    exit "$status"
fi
"""
    if appimage is not None:  # the AppImage runs itself; python3 isn't needed
        # --cli: the AppImage opens the settings window when it gets no options.
        script = script.replace('python3 "$COMPANION"', '"$COMPANION" --cli')
    return script


APPIMAGE_ICON_COPY = Path.home() / ".local/share/icons/refragmented-companion.png"


def find_icon(companion: Path) -> str:
    base = companion.parent
    if appimage_path() is not None:
        # The AppImage's own folder disappears when it closes, so shortcuts use a copy of its icon.
        source = base / "refragmented.png"
        if is_file(source):
            try:
                if not is_file(APPIMAGE_ICON_COPY) or APPIMAGE_ICON_COPY.read_bytes() != source.read_bytes():
                    APPIMAGE_ICON_COPY.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write(APPIMAGE_ICON_COPY, source.read_bytes())
                return str(APPIMAGE_ICON_COPY)
            except OSError:
                pass
        return "input-gaming"
    for name in ("refragmented.png", "refragmented.svg", "icon.png", "icon.svg"):
        if is_file(base / name):
            return str(base / name)
    return "input-gaming"


def desktop_exec_quote(arg: str) -> str:
    """Quote one argument for a .desktop Exec= key (Desktop Entry spec, 'The Exec key')."""
    if not any(ch in arg for ch in ' \t\n"\\\'><~|&;$*?#()`'):
        return arg.replace("%", "%%")
    inner = (
        arg.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "\\$")
        .replace("`", "\\`")
        .replace("%", "%%")
    )
    # The whole value is also a desktop "string": backslashes are escaped once more.
    return '"' + inner.replace("\\", "\\\\") + '"'


def desktop_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t")


def create_desktop_entry(wrapper: Path, companion: Path, desktop_copy: bool = False) -> list[Path]:
    """--create-shortcuts: the game's menu entry (and desktop icon), plus the Settings entry if the GUI is here."""
    content = game_desktop_entry(wrapper, companion)
    atomic_write_text(DESKTOP_FILE, content, mode=0o755)
    created = [DESKTOP_FILE]
    if desktop_copy:
        user_desktop = Path.home() / "Desktop"
        if is_dir(user_desktop):
            dest = user_desktop / DESKTOP_FILE.name
            atomic_write_text(dest, content, mode=0o755)
            created.append(dest)
        else:
            warn(f"{user_desktop} does not exist; skipped the desktop icon.")
    gui = companion.parent / GUI_SCRIPT_NAME
    if is_file(gui):
        atomic_write_text(SETTINGS_DESKTOP_FILE, settings_desktop_entry(gui, companion, appimage_path()), mode=0o755)
        created.append(SETTINGS_DESKTOP_FILE)
    refresh_desktop_database()
    return created


def refresh_desktop_database() -> None:
    try:
        subprocess.run(
            ["update-desktop-database", str(DESKTOP_DIR)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        pass


class VDFParseError(Exception):
    pass


def _read_cstring(buf: bytes, pos: int) -> tuple[str, int]:
    end = buf.find(b"\x00", pos)
    if end == -1:
        raise VDFParseError("Unterminated string in shortcuts.vdf")
    return buf[pos:end].decode("utf-8", errors="surrogateescape"), end + 1


def _parse_vdf_map(buf: bytes, pos: int, depth: int = 0) -> tuple[dict, int]:
    if depth > 32:
        raise VDFParseError("shortcuts.vdf is nested too deeply")
    result: dict = {}
    while pos < len(buf):
        tag = buf[pos]
        pos += 1
        if tag == 0x08:
            return result, pos
        key, pos = _read_cstring(buf, pos)
        if tag == 0x00:
            result[key], pos = _parse_vdf_map(buf, pos, depth + 1)
        elif tag == 0x01:
            result[key], pos = _read_cstring(buf, pos)
        elif tag == 0x02:
            if pos + 4 > len(buf):
                raise VDFParseError("Truncated integer in shortcuts.vdf")
            result[key] = struct.unpack("<I", buf[pos : pos + 4])[0]
            pos += 4
        else:
            raise VDFParseError(f"Unknown VDF type tag 0x{tag:02x}")
    if depth > 0:
        raise VDFParseError("Truncated shortcuts.vdf")
    return result, pos


def load_shortcuts_vdf(path: Path) -> dict:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {"shortcuts": {}}
    if not raw:
        return {"shortcuts": {}}
    data, _ = _parse_vdf_map(raw, 0)
    if not isinstance(data.get("shortcuts"), dict):
        data["shortcuts"] = {}
    return data


def _encode_vdf_map(mapping: dict) -> bytes:
    out = bytearray()
    for key, val in mapping.items():
        key_bytes = str(key).encode("utf-8", errors="surrogateescape") + b"\x00"
        if isinstance(val, dict):
            out.append(0x00)
            out.extend(key_bytes)
            out.extend(_encode_vdf_map(val))
        elif isinstance(val, int):
            out.append(0x02)
            out.extend(key_bytes)
            out.extend(struct.pack("<I", val & 0xFFFFFFFF))
        else:
            out.append(0x01)
            out.extend(key_bytes)
            out.extend(str(val).encode("utf-8", errors="surrogateescape") + b"\x00")
    out.append(0x08)
    return bytes(out)


def save_shortcuts_vdf(path: Path, data: dict) -> None:
    """Back up and atomically rewrite shortcuts.vdf.

    shortcuts.vdf.refragmented-orig.bak keeps the file as it was before this tool first
    touched it and is never overwritten; shortcuts.vdf.bak holds the previous version.
    """
    if is_file(path):
        original = path.with_name(path.name + ".refragmented-orig.bak")
        if not original.exists():
            shutil.copy2(path, original)
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    atomic_write(path, _encode_vdf_map(data))


def find_steam_userdata_dirs(steam_path: Path | None = None) -> list[Path]:
    seen_real: set[Path] = set()
    user_dirs: list[Path] = []
    for client in steam_client_dirs(steam_path):
        for entry in safe_listdir(client / "userdata"):
            if is_dir(entry) and entry.name.isdigit() and entry.name != "0":
                real = entry.resolve()
                if real not in seen_real:
                    seen_real.add(real)
                    user_dirs.append(entry)
    return user_dirs


STEAM_ID64_BASE = 76561197960265728


def most_recent_steam_account(client: Path) -> str | None:
    """The userdata folder name (account id) of the latest Steam sign-in, from loginusers.vdf."""
    try:
        text = (client / "config/loginusers.vdf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    best: tuple[int, int, str] | None = None
    for steam_id, body in re.findall(r'"(\d{17})"\s*\{([^{}]*)\}', text):
        fields = {k.lower(): v for k, v in re.findall(r'"([^"]+)"\s+"([^"]*)"', body)}
        stamp = fields.get("timestamp", "0")
        rank = (int(fields.get("mostrecent") == "1"), int(stamp) if stamp.isdigit() else 0,
                str(int(steam_id) - STEAM_ID64_BASE))
        best = max(best, rank) if best else rank
    return best[2] if best else None


def shortcut_userdata_dirs(steam_path: Path | None = None) -> list[Path]:
    """Where to add the Steam shortcut: the last signed-in account if known, else every account."""
    dirs = find_steam_userdata_dirs(steam_path)
    recent = {acc for client in steam_client_dirs(steam_path) if (acc := most_recent_steam_account(client))}
    return [d for d in dirs if d.name in recent] or dirs


def steam_shortcut_appid(exe: str, name: str) -> int:
    """The id Steam derives for a non-Steam shortcut, so artwork and collections stay attached."""
    return (binascii.crc32((exe + name).encode("utf-8")) & 0xFFFFFFFF) | 0x80000000


def is_our_shortcut(item: object, wrapper: Path) -> bool:
    """Match only shortcuts that launch our wrapper, never a user's own entry with the same name."""
    if not isinstance(item, dict):
        return False
    return str(item.get("Exe", "")).strip().strip('"') == str(wrapper)


def is_steam_running() -> bool:
    for entry in safe_listdir(Path("/proc")):
        if not entry.name.isdigit():
            continue
        try:
            if (entry / "comm").read_text().strip() in ("steam", "steamwebhelper"):
                return True
        except OSError:
            continue
    return False


def upsert_steam_shortcut(userdata_dir: Path, wrapper: Path, companion: Path) -> Path:
    vdf_path = userdata_dir / "config" / "shortcuts.vdf"
    data = load_shortcuts_vdf(vdf_path)
    shortcuts: dict = data["shortcuts"]

    icon = find_icon(companion)
    exe = f'"{wrapper}"'
    owned = {
        "AppName": APP_NAME,
        "Exe": exe,
        "StartDir": f'"{companion.parent}"',
        "icon": icon if is_file(Path(icon)) else "",
    }
    existing_key = next((k for k, item in shortcuts.items() if is_our_shortcut(item, wrapper)), None)
    if existing_key is not None:
        # Keep Steam's own fields (appid, play time, tags, hidden state); refresh only ours.
        shortcuts[existing_key].update(owned)
    else:
        numeric_keys = [int(k) for k in shortcuts if str(k).isdigit()]
        shortcuts[str(max(numeric_keys) + 1 if numeric_keys else 0)] = {
            "appid": steam_shortcut_appid(exe, APP_NAME),
            **owned,
            "ShortcutPath": "",
            "LaunchOptions": "",
            "IsHidden": 0,
            "AllowDesktopConfig": 1,
            "AllowOverlay": 1,
            "OpenVR": 0,
            "Devkit": 0,
            "DevkitGameID": "",
            "DevkitOverrideAppID": 0,
            "LastPlayTime": 0,
            "FlatpakAppID": "",
            "tags": {"0": "ReFragmented"},
        }
    save_shortcuts_vdf(vdf_path, data)
    return vdf_path


def forward_shortcut_args(args: argparse.Namespace) -> list[str]:
    """Flags given alongside --create-shortcuts that the wrapper passes on every launch."""
    forwarded: list[str] = []
    if args.sensitivity is not None:
        forwarded += ["--sensitivity", str(args.sensitivity)]
    if args.invert_y is not None:
        forwarded.append("--invert-y" if args.invert_y else "--no-invert-y")
    if args.scroll_zoom is not None:
        forwarded.append("--scroll-zoom" if args.scroll_zoom else "--no-scroll-zoom")
    if args.scroll_step is not None:
        forwarded += ["--scroll-step", str(args.scroll_step)]
    if args.logs is not None:
        forwarded.append("--logs" if args.logs else "--no-logs")
    if args.title is not None:
        forwarded += ["--title", args.title]
    if args.block_real_keys is not None:
        forwarded += ["--block-real-keys", args.block_real_keys]
    if args.camera_keys is not None:
        forwarded += ["--camera-keys", args.camera_keys]
    if args.camera_feel is not None:
        forwarded += ["--camera-feel", args.camera_feel]
    if args.game_camera_speed is not None:
        forwarded += ["--game-camera-speed", f"{args.game_camera_speed:g}" if args.game_camera_speed else "off"]
    for flag, value in (
        ("--wine-prefix", args.wine_prefix),
        ("--install-dir", args.install_dir),
        ("--proton-path", args.proton_path),
        ("--steam-path", args.steam_path),
    ):
        if value is not None:
            forwarded += [flag, str(value.expanduser().absolute())]
    if args.runner is not None:
        runner = args.runner
        if "/" in runner or runner.startswith("~"):
            runner = str(Path(runner).expanduser().absolute())
        forwarded += ["--runner", runner]
    if args.backend is not None:
        forwarded += ["--backend", args.backend]
    if args.no_auto_exit:
        forwarded.append("--no-auto-exit")
    return forwarded


def handle_create_shortcuts(args: argparse.Namespace) -> None:
    companion = companion_path()
    atomic_write_text(
        WRAPPER_SCRIPT,
        build_wrapper_script(companion, forward_shortcut_args(args), CONFIG_PATH, appimage_path()),
        mode=0o755,
    )

    first_run = "wine_prefix" not in load_saved_config()
    resolved_backend = resolve_backend(args.backend or load_saved_config().get("backend", "auto"))
    pw_needed = sudo_password_required() if resolved_backend == "evdev" else False

    print(f"Installed launcher wrapper: {WRAPPER_SCRIPT}")
    print(f"  First-time run (config missing): {'Yes' if first_run else 'No'}")
    print(f"  Password required ({resolved_backend}):     {'Yes' if pw_needed else 'No'}")
    print(
        "  Launch mode right now:           "
        + ("With terminal" if first_run or pw_needed else "Without terminal (background)")
    )

    for path in create_desktop_entry(WRAPPER_SCRIPT, companion, desktop_copy=args.desktop_icon):
        print(f"Created .desktop shortcut:  {path}")

    userdata_dirs = shortcut_userdata_dirs(args.steam_path)
    if not userdata_dirs:
        print("Steam userdata directory not found; skipped Steam shortcut.")
        return
    if is_steam_running():
        warn("Steam is running and may overwrite shortcuts.vdf when it exits. "
             "Close Steam and re-run --create-shortcuts if the shortcut does not appear.")
    for udir in userdata_dirs:
        try:
            print(f"Updated Steam shortcuts:    {upsert_steam_shortcut(udir, WRAPPER_SCRIPT, companion)}")
        except (VDFParseError, OSError) as exc:
            warn(f"failed to update {udir}: {exc}")
    print("Note: Restart Steam if it is currently running so the shortcut appears in your Library.")


def remove_shortcuts_items(steam_path: Path | None = None) -> list[str]:
    removed: list[str] = []
    for path in (DESKTOP_FILE, SETTINGS_DESKTOP_FILE, Path.home() / "Desktop" / DESKTOP_FILE.name,
                 Path.home() / "Desktop" / SETTINGS_DESKTOP_FILE.name, WRAPPER_SCRIPT,
                 *run_log_paths(), STARTUP_LOG, GUI_LOG, PROBE_LAUNCH_LOG):
        if is_file(path):
            path.unlink()
            removed.append(str(path))
    try:
        WRAPPER_DIR.rmdir()
    except OSError:
        pass
    refresh_desktop_database()
    for udir in find_steam_userdata_dirs(steam_path):
        vdf = udir / "config" / "shortcuts.vdf"
        if not is_file(vdf):
            continue
        try:
            data = load_shortcuts_vdf(vdf)
            kept = [item for item in data["shortcuts"].values() if not is_our_shortcut(item, WRAPPER_SCRIPT)]
            if len(kept) != len(data["shortcuts"]):
                data["shortcuts"] = {str(i): item for i, item in enumerate(kept)}
                save_shortcuts_vdf(vdf, data)
                removed.append(f"Steam shortcut in {vdf}")
        except (VDFParseError, OSError) as exc:
            warn(f"could not update {vdf}: {exc}")
    return removed


# --- One shortcut at a time (--create-shortcut / --remove-shortcut, and the GUI) ---

# target: (what it opens, where it goes)
SHORTCUT_TARGETS: dict[str, tuple[str, str]] = {
    "game-menu": ("game", "Application menu"),
    "game-desktop": ("game", "Desktop icon"),
    "game-steam": ("game", "Steam library"),
    "settings-menu": ("settings", "Application menu"),
    "settings-desktop": ("settings", "Desktop icon"),
}
SHORTCUT_KINDS = {
    "game": "The game, through the companion (opens a terminal when it needs one)",
    "settings": "The settings window (GUI)",
}


def shortcut_file(target: str) -> Path | None:
    """The .desktop file of a target, or None for the Steam shortcut."""
    return {
        "game-menu": DESKTOP_FILE,
        "game-desktop": Path.home() / "Desktop" / DESKTOP_FILE.name,
        "settings-menu": SETTINGS_DESKTOP_FILE,
        "settings-desktop": Path.home() / "Desktop" / SETTINGS_DESKTOP_FILE.name,
    }.get(target)


def game_desktop_entry(wrapper: Path, companion: Path) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={APP_NAME}\n"
        "Comment=Launch .hack//Re-Fragment with mouse and keyboard controls\n"
        f"Exec={desktop_exec_quote(str(wrapper))}\n"
        f"Path={desktop_string(str((appimage_path() or companion).parent))}\n"
        f"Icon={desktop_string(find_icon(companion))}\n"
        "Terminal=false\n"
        "Categories=Game;\n"
        "StartupNotify=true\n"
    )


def settings_desktop_entry(gui: Path, companion: Path, appimage: Path | None = None) -> str:
    command = f"{desktop_exec_quote(str(appimage))} --gui" if appimage else f"python3 {desktop_exec_quote(str(gui))}"
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={APP_NAME} Settings\n"
        "Comment=Controls, key bindings, runner and file checks for the ReFragmented companion\n"
        f"Exec={command}\n"
        f"Path={desktop_string(str((appimage or companion).parent))}\n"
        f"Icon={desktop_string(find_icon(companion))}\n"
        "Terminal=false\n"
        "Categories=Game;Settings;\n"
    )


def steam_shortcut_files(steam_path: Path | None = None) -> list[Path]:
    """shortcuts.vdf files that hold our Steam shortcut."""
    found = []
    for udir in find_steam_userdata_dirs(steam_path):
        vdf = udir / "config" / "shortcuts.vdf"
        if not is_file(vdf):
            continue
        with contextlib.suppress(VDFParseError, OSError, KeyError, AttributeError):
            if any(is_our_shortcut(item, WRAPPER_SCRIPT) for item in load_shortcuts_vdf(vdf)["shortcuts"].values()):
                found.append(vdf)
    return found


def shortcut_exists(target: str, steam_path: Path | None = None) -> bool:
    if target == "game-steam":
        return bool(steam_shortcut_files(steam_path))
    path = shortcut_file(target)
    return path is not None and is_file(path)


def write_wrapper(args: argparse.Namespace) -> None:
    atomic_write_text(WRAPPER_SCRIPT, build_wrapper_script(companion_path(), forward_shortcut_args(args), CONFIG_PATH,
                                                           appimage_path()), mode=0o755)
    print(f"Launcher wrapper: {WRAPPER_SCRIPT}")


def create_shortcut(target: str, args: argparse.Namespace) -> None:
    """Create one shortcut. Game shortcuts (re)write the launcher wrapper with the options given."""
    kind, _where = SHORTCUT_TARGETS[target]
    companion = companion_path()
    if kind == "settings":
        gui = companion.parent / GUI_SCRIPT_NAME
        if not is_file(gui):
            fail(f"{GUI_SCRIPT_NAME} was not found next to {companion.name}; the settings shortcut needs it.")
        content = settings_desktop_entry(gui, companion, appimage_path())
    else:
        write_wrapper(args)
        content = game_desktop_entry(WRAPPER_SCRIPT, companion)
    if target == "game-steam":
        userdata_dirs = shortcut_userdata_dirs(args.steam_path)
        if not userdata_dirs:
            fail("Steam userdata folder not found, so the Steam shortcut can't be added (is Steam installed and "
                 "signed in once? --steam-path points at an unusual Steam folder).")
        if is_steam_running():
            warn("Steam is running and may overwrite shortcuts.vdf when it exits. "
                 "Close Steam and create the shortcut again if it does not appear.")
        for udir in userdata_dirs:
            try:
                print(f"Steam shortcut added to {upsert_steam_shortcut(udir, WRAPPER_SCRIPT, companion)}")
            except (VDFParseError, OSError) as exc:
                warn(f"failed to update {udir}: {exc}")
        print("Restart Steam if it is running so the shortcut appears in your Library.")
        return
    path = shortcut_file(target)
    assert path is not None
    if target.endswith("-desktop") and not is_dir(path.parent):
        fail(f"{path.parent} does not exist, so there is nowhere to put a desktop icon.")
    atomic_write_text(path, content, mode=0o755)
    if path.parent == DESKTOP_DIR:
        refresh_desktop_database()
    print(f"Created {SHORTCUT_TARGETS[target][1].lower()} shortcut: {path}")


def remove_shortcut(target: str, steam_path: Path | None = None) -> list[str]:
    removed: list[str] = []
    if target == "game-steam":
        for vdf in steam_shortcut_files(steam_path):
            try:
                data = load_shortcuts_vdf(vdf)
                kept = [item for item in data["shortcuts"].values() if not is_our_shortcut(item, WRAPPER_SCRIPT)]
                data["shortcuts"] = {str(i): item for i, item in enumerate(kept)}
                save_shortcuts_vdf(vdf, data)
                removed.append(f"Steam shortcut in {vdf}")
            except (VDFParseError, OSError) as exc:
                warn(f"could not update {vdf}: {exc}")
    else:
        path = shortcut_file(target)
        if path is not None and is_file(path):
            path.unlink()
            removed.append(str(path))
            if path.parent == DESKTOP_DIR:
                refresh_desktop_database()
    # The wrapper goes with the last game shortcut.
    if target.startswith("game-") and is_file(WRAPPER_SCRIPT) and not any(
            shortcut_exists(t, steam_path) for t in SHORTCUT_TARGETS if t.startswith("game-")):
        WRAPPER_SCRIPT.unlink()
        removed.append(str(WRAPPER_SCRIPT))
    return removed


def shortcut_menu_lines(steam_path: Path | None = None) -> list[str]:
    lines = []
    for kind, label in SHORTCUT_KINDS.items():
        lines.append(f"{label}:")
        for target, (k, where) in SHORTCUT_TARGETS.items():
            if k == kind:
                mark = "  [exists]" if shortcut_exists(target, steam_path) else ""
                lines.append(f"  {target:<17} {where}{mark}")
    return lines


def choose_shortcut_target(interactive: bool, steam_path: Path | None, verb: str) -> str:
    """Ask which shortcut to create or remove: first what it opens, then where it goes."""
    if not interactive:
        print("Available shortcuts:\n" + "\n".join(shortcut_menu_lines(steam_path)))
        fail(f"choose one, for example --{verb}-shortcut game-menu")
    kinds = list(SHORTCUT_KINDS)
    kind = kinds[prompt_choice("What should the shortcut open?", [SHORTCUT_KINDS[k] for k in kinds])]
    targets = [t for t, (k, _w) in SHORTCUT_TARGETS.items() if k == kind]
    labels = [SHORTCUT_TARGETS[t][1] + ("  [exists]" if shortcut_exists(t, steam_path) else "") for t in targets]
    return targets[prompt_choice("Where should it go?", labels)]


def handle_create_shortcut(args: argparse.Namespace, interactive: bool) -> None:
    target = args.create_shortcut or choose_shortcut_target(interactive, args.steam_path, "create")
    create_shortcut(target, args)


def handle_remove_shortcut(args: argparse.Namespace, interactive: bool) -> None:
    target = args.remove_shortcut or choose_shortcut_target(interactive, args.steam_path, "remove")
    removed = remove_shortcut(target, args.steam_path)
    print("Removed:\n" + "\n".join(f"  - {item}" for item in removed) if removed
          else f"No {target} shortcut found.")


def handle_list_shortcuts(steam_path: Path | None) -> None:
    print("Shortcuts (create one with --create-shortcut TARGET, remove with --remove-shortcut TARGET):")
    print("\n".join(shortcut_menu_lines(steam_path)))


def handle_remove_shortcuts(steam_path: Path | None) -> None:
    removed = remove_shortcuts_items(steam_path)
    if removed:
        print("Removed:")
        for item in removed:
            print(f"  - {item}")
    else:
        print("No shortcuts found to remove.")


# --- Wayland worker management ---


def find_wayland_worker_script() -> Path | None:
    """Locate the worker script next to this companion only.

    The current directory is deliberately not searched: these scripts run as root.
    """
    base = companion_path().parent
    for name in (WORKER_SCRIPT_NAME, LEGACY_UNINSTALL_SCRIPT_NAME):
        if is_file(base / name):
            return base / name
    return None


def is_wayland_worker_installed() -> bool:
    return any(is_file(p) for p in (WORKER_PATH, WORKER_UDEV_RULE, WORKER_MODULE_CONF))


def run_worker_script(script: Path, action: str | None) -> int:
    sudo = shutil.which("sudo")
    if not sudo:
        suffix = f" {action}" if action else ""
        warn(f"sudo not found; run 'sh {script}{suffix}' as root manually.")
        return 1
    work = None
    if appimage_path() is not None:
        # root can't read inside the AppImage's own (FUSE) mount, so sudo runs a private copy.
        work = Path(tempfile.mkdtemp(prefix="refragmented-worker-"))
        copy = work / WORKER_SCRIPT_NAME
        shutil.copyfile(script, copy)
        script = copy
    cmd = [sudo, "sh", str(script)] + ([action] if action else [])
    print(f"Running: {shlex.join(cmd)}", flush=True)
    try:
        return subprocess.run(cmd).returncode
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)


def handle_worker_script_action(option: str, action: str) -> None:
    """--reinstall-worker and --remove-passwordless: run wayland-worker.sh ACTION through sudo."""
    if os.geteuid() == 0:
        fail(f"Run {option} as your normal desktop user; it asks sudo for root itself.")
    script = companion_path().parent / WORKER_SCRIPT_NAME
    if not is_file(script):
        fail(f"{WORKER_SCRIPT_NAME} was not found next to {companion_path().name}.")
    status = run_worker_script(script, action)
    if status != 0:
        fail(f"{WORKER_SCRIPT_NAME} {action} exited with status {status}.")


def ask_yes_no(question: str, default: bool = False) -> bool:
    """Ask until the answer is yes or no; Enter picks the default, end of input picks no."""
    while True:
        try:
            answer = input(question).strip().lower()
        except EOFError:
            return False
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("Invalid response. Enter Y or N.", flush=True)


def handle_cleanup(non_interactive: bool, steam_path: Path | None, assume_yes: bool = False) -> None:
    worker_script = find_wayland_worker_script()
    worker_installed = is_wayland_worker_installed()
    worker_action = "--uninstall" if worker_script and worker_script.name == WORKER_SCRIPT_NAME else None

    print("WARNING: Complete toolkit cleanup requested.")
    print("This action will perform the following removals:")
    if not worker_installed:
        print("  1. Wayland input worker: not installed (nothing to uninstall)")
    elif worker_script:
        suffix = f" {worker_action}" if worker_action else ""
        print(f"  1. Uninstall the Wayland input worker via: sudo sh {worker_script}{suffix}")
    else:
        print(f"  1. Uninstall the Wayland input worker ({WORKER_SCRIPT_NAME} not found next to this script)")
    print(f"  2. Delete saved configuration file: {CONFIG_PATH}")
    print(f"  3. Remove created .desktop entries ({DESKTOP_FILE}, the Settings entry and ~/Desktop copy if present)")
    print(f"  4. Remove launcher wrapper script ({WRAPPER_SCRIPT})")
    print("  5. Remove ReFragmented non-Steam game shortcuts from Steam (shortcuts.vdf)")
    print(f"  6. Remove python-xlib installed with --install-xlib ({USER_LIBS}) if present")
    print(f"  7. Delete key probe results ({PROBE_PATH}) if present")
    print("  8. Delete the downloaded winetricks copy, the update-check and notice notes and the AppImage's icon copy "
          "if present")
    print("Note: Your Wine/Proton prefix and game files will NOT be deleted.\n")

    if assume_yes:
        print("Confirmed with --yes.")
    elif non_interactive:
        fail("--cleanup needs confirmation: run it in a terminal, or add --yes to confirm in advance.")
    elif not (sys.stdin.isatty() and sys.stdout.isatty()):
        fail("--cleanup must be run from an interactive terminal to confirm, or with --yes.")
    elif not ask_yes_no("Are you sure you want to proceed with cleanup? [y/N]: "):
        print("Cleanup cancelled.")
        return
    print()

    if worker_installed:
        if worker_script is None:
            warn(f"Wayland worker files appear installed, but {WORKER_SCRIPT_NAME} was not found "
                 "next to refragmented-linux.py.")
        else:
            status = run_worker_script(worker_script, worker_action)
            if status != 0:
                warn(f"Wayland worker uninstaller exited with status {status}.")

    if is_file(PROBE_PATH):
        PROBE_PATH.unlink()
        print(f"Removed key probe results: {PROBE_PATH}")
    for extra in (WINETRICKS_COPY, UPDATE_CHECK_FILE, NOTICES_FILE, APPIMAGE_ICON_COPY):
        if is_file(extra) and not is_symlink(extra):
            extra.unlink()
            print(f"Removed: {extra}")
    if remove_config():
        print(f"Removed configuration: {CONFIG_PATH}")
    else:
        print(f"Configuration not present: {CONFIG_PATH}")
    if is_dir(USER_LIBS) and not is_symlink(USER_LIBS):
        shutil.rmtree(USER_LIBS)
        print(f"Removed python-xlib installed for this toolkit: {USER_LIBS}")

    removed = remove_shortcuts_items(steam_path)
    for item in removed:
        print(f"Removed shortcut item: {item}")
    if not removed:
        print("No .desktop or Steam shortcuts found.")
    leftovers = cleanup_leftovers(steam_path)
    if leftovers:
        print("\nLeft behind (each with how to remove it):")
        for what, fix in leftovers:
            print(f"  - {what}\n    Fix: {fix}")
    else:
        print("\nNothing of the toolkit is left behind. Your Wine/Proton prefix and game files were kept.")
    print("\nCleanup complete.")


def cleanup_leftovers(steam_path: Path | None = None) -> list[tuple[str, str]]:
    """What --cleanup couldn't remove or doesn't touch, with how to remove each."""
    left: list[tuple[str, str]] = []
    for folder in (CONFIG_DIR, WRAPPER_DIR):
        if is_dir(folder):
            names = sorted(p.name for p in safe_listdir(folder))
            left.append((f"{folder} still holds: {', '.join(names) or 'nothing'}",
                         f"rm -r {shlex.quote(str(folder))} (only if you don't need those files)"))
    if is_dir(USER_LIBS):
        left.append((f"{USER_LIBS} (python-xlib)", f"rm -r {shlex.quote(str(USER_LIBS))}"))
    for path in (DESKTOP_FILE, SETTINGS_DESKTOP_FILE):
        if is_file(path):
            left.append((str(path), f"rm {shlex.quote(str(path))}"))
    for path in steam_shortcut_files(steam_path):
        left.append((f"Steam shortcut in {path}", "close Steam, then run --cleanup again "
                     f"(or {companion_command('--remove-shortcut', 'game-steam')})"))
    if is_wayland_worker_installed():
        script = find_wayland_worker_script()
        left.append(("the Wayland input worker", shlex.join(["sudo", "sh", str(script), "--uninstall"])
                     if script else f"sudo sh {WORKER_SCRIPT_NAME} --uninstall (from the release zip)"))
    if "input" in user_groups() and not is_steamos():
        left.append(("your user is in the 'input' group (older instructions)",
                     "if added only for this toolkit: sudo gpasswd -d \"$USER\" input"))
    if LEGACY_SUDOERS.exists():
        left.append((str(LEGACY_SUDOERS), f"sudo rm {LEGACY_SUDOERS}"))
    for rule in LEGACY_UDEV_RULES:
        if rule.exists():
            left.append((str(rule), f"if made only for this toolkit: sudo rm {rule} && sudo udevadm control --reload"))
    return left


# --- Run logs ---


def run_log_paths(path: Path = WRAPPER_LOG, keep: int = LOGS_KEPT) -> list[Path]:
    """The run logs, newest first."""
    return [path] + [path.with_name(f"{path.name}.{n}") for n in range(1, keep)]


def rotate_logs(path: Path = WRAPPER_LOG, keep: int = LOGS_KEPT) -> None:
    """Shift log -> log.1 -> log.2 ..., dropping the oldest, so `keep` logs remain with the new one."""
    for n in range(keep - 1, 0, -1):
        older = path.with_name(f"{path.name}.{n}")
        newer = path if n == 1 else path.with_name(f"{path.name}.{n - 1}")
        if is_file(newer) and not is_symlink(newer):
            with contextlib.suppress(OSError):
                os.replace(newer, older)
    with contextlib.suppress(OSError):
        if is_file(path):
            path.unlink()


class TeeStream(io.TextIOBase):
    """Writes to the terminal (unless output goes only to the log) and to the run log."""

    def __init__(self, original, log, to_original: bool):
        self.original, self.log, self.to_original = original, log, to_original

    def write(self, text: str) -> int:
        if self.to_original:
            with contextlib.suppress(OSError, ValueError):
                self.original.write(text)
        with contextlib.suppress(OSError, ValueError):
            self.log.write(text)
        return len(text)

    def flush(self) -> None:
        for stream in ((self.original,) if self.to_original else ()) + (self.log,):
            with contextlib.suppress(OSError, ValueError):
                stream.flush()

    def isatty(self) -> bool:
        return self.to_original and self.original.isatty()

    def fileno(self) -> int:
        return self.original.fileno()

    @property
    def encoding(self):
        return getattr(self.original, "encoding", "utf-8")


class RunLog:
    """The run log: this script's own output plus Wine's, Proton's and the worker's."""

    def __init__(self, path: Path):
        self.path = path
        self.log_only = os.environ.get(LOG_ONLY_ENV) == "1"
        WRAPPER_DIR.mkdir(parents=True, exist_ok=True)
        rotate_logs(path)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_TRUNC, 0o600)
        self.file = os.fdopen(fd, "w", encoding="utf-8", errors="replace", buffering=1)
        self.file.write(f"# {APP_NAME} companion run started {time.strftime('%Y-%m-%d %H:%M:%S')}: "
                        f"{shlex.join(sys.argv[1:]) or '(no options)'}\n")
        self.tee_procs: list[subprocess.Popen] = []
        sys.stdout = TeeStream(sys.__stdout__, self.file, not self.log_only)
        sys.stderr = TeeStream(sys.__stderr__, self.file, not self.log_only)

    def child_output(self):
        """What a child process should write to so that its output is logged too."""
        if self.log_only:
            return self.file  # nobody watches a terminal: write straight into the log
        tee = shutil.which("tee")
        if tee is None:
            return None  # the terminal only
        try:
            # tee is its own process so the game never loses its output pipe if this script stops first.
            proc = subprocess.Popen([tee, "-a", "-i", str(self.path)], stdin=subprocess.PIPE,
                                    stdout=sys.__stdout__, start_new_session=True)
        except OSError:
            return None
        self.tee_procs.append(proc)
        return proc.stdin

    def close(self) -> None:
        sys.stdout.flush()
        sys.stderr.flush()
        sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__
        for proc in self.tee_procs:
            with contextlib.suppress(OSError):
                proc.stdin.close()  # tee ends once every writer (the game too) has closed it
        with contextlib.suppress(OSError):
            self.file.close()


run_log: RunLog | None = None


def start_run_log(enabled: bool) -> None:
    global run_log
    if not enabled and os.environ.get(LOG_ONLY_ENV) == "1":
        # Started without a terminal and logs are off (--no-logs): keep nothing at all.
        sys.stdout.flush()
        sys.stderr.flush()
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
        os.close(devnull)
        return
    if not enabled or run_log is not None:
        return
    try:
        run_log = RunLog(WRAPPER_LOG)
    except OSError as exc:
        warn(f"could not create the log in {WRAPPER_LOG.parent}: {exc}")
        return
    print(f"Logging to {WRAPPER_LOG} (the last {LOGS_KEPT} runs are kept; --no-logs turns this off).", flush=True)


def child_output():
    """stdout/stderr for Wine, Proton and the worker: the run log when there is one, else inherited."""
    return run_log.child_output() if run_log is not None else None


# --- Process inspection ---


def _proc_environ(pid_dir: Path) -> set[bytes]:
    try:
        return set((pid_dir / "environ").read_bytes().split(b"\0"))
    except OSError:
        return set()


def _proc_cmdline(pid_dir: Path) -> list[str]:
    try:
        raw = (pid_dir / "cmdline").read_bytes()
    except OSError:
        return []
    return [part.decode(errors="replace") for part in raw.split(b"\0") if part]


def _win_basename(arg: str) -> str:
    return re.split(r"[\\/]", arg)[-1].lower()


def _looks_like_wine_process(cmdline: list[str]) -> bool:
    if not cmdline:
        return False
    first = _win_basename(cmdline[0])
    return (
        first.startswith("wine")
        or first in ("proton", "pressure-vessel-wrap")
        or any(arg.lower().endswith(".exe") for arg in cmdline)
    )


def _env_value(environ: set[bytes], name: str) -> str | None:
    prefix = name.encode() + b"="
    for item in environ:
        if item.startswith(prefix):
            return item[len(prefix):].decode(errors="replace")
    return None


def _resolved(path: str | Path) -> str:
    try:
        return str(Path(path).expanduser().resolve())
    except (OSError, RuntimeError):
        return str(path)


@dataclass(frozen=True)
class PrefixMatcher:
    """Decides whether a process belongs to the selected Wine prefix or Proton compatdata."""

    dirs: frozenset[str]  # resolved prefix and compatdata directories
    install: str

    @classmethod
    def for_prefix(cls, prefix: Path, compat_data_dir: Path, install: Path) -> "PrefixMatcher":
        return cls(frozenset({_resolved(prefix), _resolved(compat_data_dir)}), _resolved(install))

    def env_match(self, environ: set[bytes]) -> bool | None:
        """True/False when the process names a prefix in its environment; None when it names none.

        Values are compared as whole resolved paths, so ~/.wine never matches ~/.wine-refragmented.
        """
        for name in ("WINEPREFIX", "STEAM_COMPAT_DATA_PATH"):
            value = _env_value(environ, name)
            if value is not None:
                return _resolved(value) in self.dirs
        return None

    def matches(self, pid_dir: Path) -> bool:
        return bool(self.env_match(_proc_environ(pid_dir)))

    def _inside(self, target: str) -> bool:
        return target == self.install or any(target.startswith(d + os.sep) for d in self.dirs)

    def files_match(self, pid_dir: Path) -> bool:
        """Fallback for processes without prefix variables: working directory or open files."""
        try:
            if self._inside(os.readlink(pid_dir / "cwd")):
                return True
        except OSError:
            pass
        for fd in safe_listdir(pid_dir / "fd"):
            try:
                if self._inside(os.readlink(fd)):
                    return True
            except OSError:
                continue
        return False


def _own_processes():
    uid = os.getuid()
    me = os.getpid()
    for entry in safe_listdir(Path("/proc")):
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
        except OSError:
            continue
        yield entry


def prefix_has_running_processes(matcher: PrefixMatcher) -> bool:
    """True while any Wine/Proton process of ours is running in the prefix.

    Environment entries are compared exactly, so ~/.wine does not match ~/.wine-refragmented,
    and shells that merely export WINEPREFIX are ignored.
    """
    return any(
        matcher.matches(entry) and _looks_like_wine_process(_proc_cmdline(entry))
        for entry in _own_processes()
    )


def find_game_pids(matcher: PrefixMatcher) -> set[int]:
    """PIDs of our own game client processes (Epitaph.exe or Re-Fragment.exe) in the selected prefix."""
    pids: set[int] = set()
    for entry in _own_processes():
        if not any(_win_basename(arg) in GAME_EXE_NAMES for arg in _proc_cmdline(entry)):
            continue
        in_prefix = matcher.env_match(_proc_environ(entry))
        if in_prefix or (in_prefix is None and matcher.files_match(entry)):
            pids.add(int(entry.name))
    return pids


# --- Installation checks and setup help ---


def launcher_in(folder: Path) -> Path | None:
    """The game launcher in folder, under its current or its old name, or None."""
    return next((folder / name for name in LAUNCHER_EXES if is_file(folder / name)), None)


def launcher_name(folder: Path) -> str:
    found = launcher_in(folder)
    return found.name if found else LAUNCHER_EXE


def check_installation(prefix: Path, install: Path) -> list[str]:
    problems: list[str] = []
    drive_c = prefix / "drive_c"
    try:
        install.relative_to(drive_c)
        install.resolve().relative_to(drive_c.resolve())
    except ValueError:
        problems.append("Installation must be inside the selected prefix drive_c.")
    else:
        # Only links inside drive_c matter to the launcher. Links above it, such as /home on
        # Fedora Atomic or a Steam library reached through a symlink, are fine.
        path = install
        while True:
            if is_symlink(path):
                problems.append(f"Linked directory: {path}")
            if path == drive_c:
                break
            path = path.parent
    for folder, names in ((install, LAUNCHER_EXES), (install / "Data", GAME_EXES)):
        if not any(is_file(folder / name) for name in names):
            problems.append(f"Missing required file: {folder / names[0]} (or the older {names[1]})")
    if is_dir(install):
        for folder, dirs, files in os.walk(install, followlinks=False):
            for name in dirs + files:
                path = Path(folder) / name
                if is_symlink(path):
                    problems.append(f"Linked installation entry: {path}")
    return problems


# --- File checker (--check-files and the settings window's Checks tab) ---


@dataclass(frozen=True)
class FileCheck:
    """One line of --check-files and of the settings window's Checks tab.

    status: "ok", "warn", "error", "info" (optional, or nothing to do) or "missing" (needed only by
    the input backend this session doesn't use, so it isn't counted as a problem).
    fix: what to do about it, in words, with the exact command where there is one.
    run: a command that applies the fix without root, if there is one (the window's "Run fix").
    terminal: run needs a terminal (it asks for a password or confirmation).
    """
    status: str
    item: str
    detail: str
    group: str = "Settings"
    fix: str = ""
    run: tuple[str, ...] = ()
    terminal: bool = False


CHECK_GROUPS = ("Settings", "Game", "ChaosGate", "Shortcuts and logs", "X11 / XWayland", "Wayland worker")
PROBLEM_STATUSES = ("error", "warn")

# Package names by distribution family, for suggested install commands.
PACKAGE_MANAGERS = {
    "debian": ("sudo apt install", {"xlib": "python3-xlib", "evdev": "python3-evdev", "tk": "python3-tk",
                                    "wine": "wine", "winbind": "winbind", "tools": "passwd procps udev kmod sudo"}),
    "fedora": ("sudo dnf install", {"xlib": "python3-xlib", "evdev": "python3-evdev", "tk": "python3-tkinter",
                                    "wine": "wine", "winbind": "samba-winbind-clients",
                                    "tools": "shadow-utils procps-ng systemd-udev kmod sudo"}),
    "arch": ("sudo pacman -S", {"xlib": "python-xlib", "evdev": "python-evdev", "tk": "tk", "wine": "wine",
                                "winbind": "samba", "tools": "shadow procps-ng systemd kmod sudo"}),
    "suse": ("sudo zypper install", {"xlib": "python3-python-xlib", "evdev": "python3-evdev", "tk": "python3-tk",
                                     "wine": "wine", "winbind": "samba-winbind",
                                     "tools": "shadow procps udev kmod sudo"}),
}


def distro_family(path: Path | None = None) -> str | None:
    """debian, fedora, arch or suse from /etc/os-release (ID and ID_LIKE), or None."""
    try:
        text = (path or OS_RELEASE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    ids: list[str] = []
    for line in text.splitlines():
        if line.startswith(("ID=", "ID_LIKE=")):
            ids += line.split("=", 1)[1].strip().strip('"').lower().split()
    for family, names in (("debian", ("debian", "ubuntu", "linuxmint", "pop")),
                          ("fedora", ("fedora", "rhel", "centos", "nobara", "bazzite")),
                          ("arch", ("arch", "manjaro", "endeavouros", "cachyos")),
                          ("suse", ("suse", "opensuse", "opensuse-tumbleweed", "opensuse-leap"))):
        if any(i in names for i in ids):
            return family
    return None


def install_command(package: str) -> str:
    """The command that installs one of PACKAGE_MANAGERS' packages here, or a generic hint."""
    family = distro_family()
    if family is None:
        names = sorted({pkgs[package] for _cmd, pkgs in PACKAGE_MANAGERS.values()})
        return f"install it with your package manager (it is called {' or '.join(names)})"
    command, packages = PACKAGE_MANAGERS[family]
    return f"{command} {packages[package]}"


def companion_command(*args: str) -> str:
    """The exact command line that runs this companion with these options."""
    image = appimage_path()
    return shlex.join([str(image), "--cli", *args] if image else ["python3", str(companion_path()), *args])


def companion_argv(*args: str) -> tuple[str, ...]:
    return self_argv(*args)


def xlib_location() -> str | None:
    """Where python-xlib would be imported from, or None if it is not installed."""
    import importlib.util
    if appimage_path():  # the helper runs with the AppImage's own Python, which carries python-xlib
        bundled = sorted(Path(os.environ["APPDIR"]).glob("usr/python/lib/python3*/site-packages/Xlib"))
        if bundled:
            # The settings window may run on the system's Python: let it find the same pure-Python copy.
            if str(bundled[0].parent) not in sys.path:
                sys.path.append(str(bundled[0].parent))
            return str(bundled[0])
    if is_dir(USER_LIBS) and str(USER_LIBS) not in sys.path:
        sys.path.append(str(USER_LIBS))
    try:
        spec = importlib.util.find_spec("Xlib")
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    return str(Path(spec.origin).parent) if spec.origin else "installed"


def refresh_appimage_shortcuts() -> list[Path]:
    """Repair shortcuts an AppImage made before 4.23.1, when this AppImage runs.

    Those launcher wrappers started the AppImage with no options, which opens the settings window
    instead of the game. The wrapper (keeping its options) and the .desktop entries that exist are
    rewritten for this AppImage. A wrapper for the plain scripts, or for another current AppImage
    that still exists, is left alone. Returns the files rewritten.
    """
    image = appimage_path()
    if image is None or not is_file(WRAPPER_SCRIPT) or is_symlink(WRAPPER_SCRIPT):
        return []
    try:
        text = WRAPPER_SCRIPT.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    target = wrapper_companion()
    if target is None or not target.name.lower().endswith(".appimage"):
        return []
    current = '"$COMPANION" --cli' in text
    if current and (target == image or is_file(target)):
        return []
    match = re.search(r"^EXTRA_ARGS=\((.*)\)$", text, re.MULTILINE)
    try:
        extra = shlex.split(match.group(1)) if match else []
    except ValueError:
        extra = []
    companion = companion_path()
    written = [WRAPPER_SCRIPT]
    atomic_write_text(WRAPPER_SCRIPT, build_wrapper_script(companion, extra, CONFIG_PATH, image), mode=0o755)
    game = game_desktop_entry(WRAPPER_SCRIPT, companion)
    gui = companion.parent / GUI_SCRIPT_NAME
    for path, content in ((DESKTOP_FILE, game), (Path.home() / "Desktop" / DESKTOP_FILE.name, game),
                          (SETTINGS_DESKTOP_FILE, settings_desktop_entry(gui, companion, image)),
                          (Path.home() / "Desktop" / SETTINGS_DESKTOP_FILE.name,
                           settings_desktop_entry(gui, companion, image))):
        if is_file(path) and not is_symlink(path):
            atomic_write_text(path, content, mode=0o755)
            written.append(path)
    refresh_desktop_database()
    return written


def wrapper_companion(wrapper: Path = WRAPPER_SCRIPT) -> Path | None:
    """The companion script a launcher wrapper starts, from its COMPANION= line."""
    try:
        text = wrapper.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"^COMPANION=(.+)$", text, re.MULTILINE)
    if not match:
        return None
    try:
        parts = shlex.split(match.group(1))
    except ValueError:
        return None
    return Path(parts[0]) if parts else None


def saved_binding_problems(raw: object) -> list[tuple[str, str]]:
    """(action, reason) for each saved binding that is ignored, without printing anything."""
    if not isinstance(raw, dict):
        return []
    problems = []
    for action, value in raw.items():
        try:
            if not isinstance(value, list):
                raise BindingError("expected a list of inputs")
            parse_binding_inputs(action, value or ["none"])
        except BindingError as exc:
            problems.append((str(action), str(exc)))
    return problems


def last_run_problem(path: Path = WRAPPER_LOG) -> str | None:
    """The last error line of the newest run log (an 'error:' line or a Python traceback), if any."""
    try:
        with open(path, "rb") as handle:
            handle.seek(max(0, os.fstat(handle.fileno()).st_size - 65536))
            lines = handle.read().decode(errors="replace").splitlines()
    except OSError:
        return None
    found = None
    for index, line in enumerate(lines):
        if line.startswith("error: ") or line.startswith("  ERROR: "):
            found = line.strip()
        elif line.startswith("Traceback (most recent call last)"):
            found = next((n.strip() for n in reversed(lines[index:]) if n and not n.startswith(" ")), line)
    return found


def desktop_entry_target(path: Path) -> Path | None:
    """The script a .desktop entry starts (the first absolute path in its Exec line), if any."""
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("Exec="):
                for word in shlex.split(line[5:].replace("\\\\", "\\")):
                    if word.startswith("/") and word.endswith((".py", ".sh")):
                        return Path(word)
    except (OSError, ValueError):
        pass
    return None


def script_worker_version(script: Path) -> str | None:
    try:
        match = re.search(r"^WORKER_VERSION = '([^']+)'", script.read_text(encoding="utf-8", errors="replace"),
                          re.MULTILINE)
    except OSError:
        return None
    return match.group(1) if match else None


def free_space(path: Path) -> int | None:
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    return st.f_bavail * st.f_frsize


def file_report(prefix: Path, install: Path, runner: Runner | None,
                steam_path: Path | None = None, backend: str = "auto", launch_with: str = "official",
                chaosgate_dir: Path | None = None) -> list[FileCheck]:
    """Check every file the toolkit uses or creates, with a suggested fix for each problem.

    Reads only; changes nothing.
    """
    checks: list[FileCheck] = []

    def add(group: str, status: str, item: str, detail: str, fix: str = "", run: tuple[str, ...] = (),
            terminal: bool = False) -> None:
        checks.append(FileCheck(status, item, detail, group, fix, run, terminal))

    # --- Settings ---
    g = "Settings"
    data: dict = {}
    if not is_file(CONFIG_PATH):
        add(g, "info", "Saved settings", f"none yet ({CONFIG_PATH}); built-in defaults are used",
            f"optional: save your settings with {companion_command('--save-only', '--wine-prefix', str(prefix))} "
            "or the window's Save button")
    else:
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError) as exc:
            data = {}
            add(g, "error", "Saved settings", f"{CONFIG_PATH} can't be read ({exc}), so built-in defaults are used",
                f"start over with {companion_command('--clear-defaults')}", companion_argv("--clear-defaults"))
        else:
            # null values were written by earlier releases for "not set"; they are harmless.
            ignored = sorted(k for k in set(data) - set(load_saved_config()) - {"version", "bindings"}
                             if data[k] is not None)
            count = len(data) - ("version" in data)
            if ignored:
                add(g, "warn", "Saved settings", f"{CONFIG_PATH} ({count} values); invalid values are ignored: "
                    f"{', '.join(ignored)}", f"save them again with valid values, for example "
                    f"{companion_command('--save-only', '--' + ignored[0].replace('_', '-'), 'VALUE')}, or "
                    f"start over with {companion_command('--clear-defaults')}")
            else:
                add(g, "ok", "Saved settings", f"{CONFIG_PATH} ({count} values)")
            mode = CONFIG_PATH.stat().st_mode & 0o777
            if mode & 0o077:
                add(g, "warn", "Settings privacy", f"{CONFIG_PATH} can be read by other users (mode {mode:o})",
                    f"chmod 600 {shlex.quote(str(CONFIG_PATH))}", ("chmod", "600", str(CONFIG_PATH)))
    if is_dir(CONFIG_DIR) and not os.access(CONFIG_DIR, os.W_OK | os.X_OK):
        add(g, "error", "Settings folder", f"{CONFIG_DIR} isn't writable, so nothing can be saved",
            f"chmod u+rwx {shlex.quote(str(CONFIG_DIR))}", ("chmod", "u+rwx", str(CONFIG_DIR)))
    bad_bindings = saved_binding_problems(data.get("bindings"))
    for action, reason in bad_bindings:
        add(g, "warn", f"Binding: {action}", f"saved binding ignored ({reason}); its default is used",
            f"{companion_command('--reset-bindings', action)}, then bind another key with "
            f"{companion_command('--bind', action + '=KEY')}",
            companion_argv("--reset-bindings", action) if action in ACTIONS else ())
    if data.get("bindings") and not bad_bindings:
        add(g, "ok", "Key bindings", f"changed: {', '.join(sorted(data['bindings']))}")
    for key, which in (("x11_input", "X11"), ("wayland_input", "Wayland")):
        if data.get(key) is False:
            add(g, "info", f"{which} bindings", f"off: with the {which} backend the game starts without the input "
                "helper", f"turn them on with {companion_command('--save-only', '--' + key.replace('_', '-'))}",
                companion_argv("--save-only", "--" + key.replace("_", "-")))
    if data.get("logs") is False:
        add(g, "info", "Run logs", "off (--no-logs): problems can't be looked up later",
            f"turn them back on with {companion_command('--save-only', '--logs')}",
            companion_argv("--save-only", "--logs"))
    if is_file(PROBE_PATH):
        add(g, "info", "Key probe results", str(PROBE_PATH),
            f"show them with {companion_command('--probe-keys', 'results')}")

    # --- Game ---
    g = "Game"
    if runner is None or not is_file(runner.executable):
        add(g, "error", "Runner", "no Wine or Proton found",
            f"install Wine ({install_command('wine')}) or Proton (in Steam), then pick it with "
            f"{companion_command('--list-runners')} and --runner")
    else:
        add(g, "ok", "Runner", f"{runner.name} [{runner.kind}]: {runner.executable}")
        if runner.kind == "wine" and shutil.which("ntlm_auth") is None:
            add(g, "info", "ntlm_auth", "not installed: Wine prints 'ntlm_auth was not found' (harmless)",
                f"optional: {install_command('winbind')}")
    if is_dir(prefix / "drive_c"):
        try:
            owner = (prefix / "drive_c").stat().st_uid
        except OSError:
            owner = os.getuid()
        if owner != os.getuid():
            add(g, "error", "Wine prefix", f"{prefix} belongs to another user (uid {owner}); Wine refuses it",
                f"sudo chown -R \"$USER:\" {shlex.quote(str(prefix))}", terminal=True)
        elif not os.access(prefix / "drive_c", os.W_OK):
            add(g, "error", "Wine prefix", f"{prefix} isn't writable",
                f"chmod -R u+w {shlex.quote(str(prefix))}", ("chmod", "-R", "u+w", str(prefix)))
        else:
            add(g, "ok", "Wine prefix", str(prefix))
        space = free_space(prefix)
        if space is not None and space < 2 * 1024 ** 3:
            add(g, "warn", "Free disk space", f"{space / 1024 ** 3:.1f} GB free at {prefix}; game updates may fail",
                "free some space on that drive (2 GB or more)")
    else:
        add(g, "error", "Wine prefix", f"{prefix} has no drive_c (not set up yet, or the wrong folder)",
            f"{companion_command('--check-only')} prints the setup steps; pick another prefix with --wine-prefix",
            companion_argv("--check-only", "--non-interactive", "--wine-prefix", str(prefix)))
    launcher = launcher_in(install)
    add(g, "ok" if launcher else "error", "Game launcher",
        str(launcher) if launcher else f"not found in {install} ({' or '.join(LAUNCHER_EXES)})",
        "" if launcher else f"extract the launcher zip into {install}, or point --install-dir at the game folder")
    if is_dir(prefix / "drive_c"):
        release = dotnet48_release(prefix)
        if release is not None and release >= DOTNET48_RELEASE:
            add(g, "ok", ".NET Framework 4.8", f"installed (release {release})")
        else:
            add(g, "error" if launch_with == "official" else "warn", ".NET Framework 4.8",
                ("an older .NET Framework 4.x" if release else "not installed") + "; the official launcher needs it",
                companion_command("--install-dotnet48"), companion_argv("--install-dotnet48"), terminal=True)
    game = next((install / "Data" / n for n in GAME_EXES if is_file(install / "Data" / n)), None)
    add(g, "ok" if game else ("error" if launcher else "info"), "Game program",
        str(game) if game else f"not found in {install / 'Data'} ({' or '.join(GAME_EXES)})",
        "" if game else "start the launcher once and let it download the game")
    problems = [p for p in check_installation(prefix, install) if not p.startswith("Missing required file")]
    for problem in problems[:10]:
        add(g, "error", "Installation", problem, "move the game into the prefix as real folders (no links): "
            f"{companion_command('--check-only')} explains")
    if len(problems) > 10:
        add(g, "error", "Installation", f"... plus {len(problems) - 10} more problems")
    settings_xml = install / GAME_SETTINGS
    if is_file(settings_xml):
        speed = game_camera_speed(install)
        backup = settings_xml.with_name(settings_xml.name + ".refragmented-orig.bak")
        note = "; original backed up" if is_file(backup) else ""
        add(g, "ok", "Game settings", f"{settings_xml} (camera speed {'unknown' if speed is None else f'{speed:g}'}"
            f"{note})")
        renderer = game_renderer(install)
        if renderer == "dx12" or (renderer == "auto" and runner is not None and runner.kind == "proton"):
            add(g, "warn", "Renderer", f"'{renderer}': under Wine/Proton DirectX 12 can fail with 'Could not start "
                "the graphics device'", f"set Renderer to Vulkan in the game's settings, or change <backend> to "
                f"vulkan in {settings_xml}")
        elif renderer:
            add(g, "ok", "Renderer", renderer)
        current = read_game_settings(install)
        if current.text is None:
            add(g, "error", "Game settings", f"{settings_xml} {current.problem}",
                f"restore the backup ({settings_xml.name}.refragmented-orig.bak) or delete it; the game writes a new one")
        else:
            bad = []
            for option in GAME_OPTIONS:
                if option.key in current.values and "=" not in option.default:
                    try:
                        normalize_game_value(option, current.values[option.key])
                    except ValueError as exc:
                        bad.append((option.key, str(exc)))
            for key, why in bad[:5]:
                add(g, "error", "Game setting", f"{why} (the game refuses the whole file)",
                    companion_command("--set-game-setting", f"{key}=default"),
                    companion_argv("--set-game-setting", f"{key}=default"))
    else:
        add(g, "info", "Game settings", f"{settings_xml} not created yet (the game writes it on first start)")
    if game:
        info = client_info(install)
        if info.state == "current":
            add(g, "ok", "Game version", f"{info.version or 'unknown'}: {CLIENT_STATE_TEXT['current']}")
        elif info.state in ("changed", "update-pending"):
            add(g, "warn", "Game version", f"{info.version or 'unknown'}: {CLIENT_STATE_TEXT[info.state]}",
                "start the official launcher once and let it update")
        else:
            add(g, "info", "Game version", f"{info.version or 'unknown'}" + (f" ({info.problem})" if info.problem else ""))

    # --- ChaosGate ---
    g = "ChaosGate"
    for status, item, detail, fix in chaosgate_report(prefix, install, find_chaosgate(prefix, chaosgate_dir),
                                                      runner, launch_with):
        run, terminal = (), False
        if item == MOD_INPUT_WORKER_ITEM:
            run, terminal = companion_argv("--uninstall-worker"), True
        elif item == MOD_INPUT_ITEM and "--chaosgate-add-repo" in fix:
            run = companion_argv("--chaosgate-add-repo", MOD_INPUT_LIST)
        elif item == MOD_INPUT_ITEM and "--launch-with" in fix:
            run = companion_argv("--save-only", "--launch-with", "chaosgate")
        add(g, status, item, detail, fix, run, terminal)

    # --- Shortcuts and logs ---
    g = "Shortcuts and logs"
    made = [t for t in SHORTCUT_TARGETS if SHORTCUT_TARGETS[t][0] == "game" and shortcut_exists(t, steam_path)]
    redo = made[0] if made else "game-menu"
    if is_file(WRAPPER_SCRIPT):
        target = wrapper_companion()
        fix, run = companion_command("--create-shortcut", redo), companion_argv("--create-shortcut", redo)
        if not os.access(WRAPPER_SCRIPT, os.X_OK):
            add(g, "warn", "Launcher wrapper", f"{WRAPPER_SCRIPT} is not executable", fix, run)
        elif target is None or not is_file(target):
            add(g, "error", "Launcher wrapper", f"{WRAPPER_SCRIPT} starts {target or 'an unknown script'}, which "
                "no longer exists, so game shortcuts fail", fix, run)
        elif target.resolve() != (appimage_path() or companion_path()):
            add(g, "warn", "Launcher wrapper", f"{WRAPPER_SCRIPT} starts another copy ({target})",
                f"to use this copy: {fix}", run)
        else:
            add(g, "ok", "Launcher wrapper", str(WRAPPER_SCRIPT))
    elif made:
        add(g, "error", "Launcher wrapper", f"{WRAPPER_SCRIPT} is missing, so game shortcuts fail",
            companion_command("--create-shortcut", redo), companion_argv("--create-shortcut", redo))
    else:
        add(g, "info", "Launcher wrapper", "not created (made with any game shortcut)")
    for target, (kind, where) in SHORTCUT_TARGETS.items():
        label = f"{'Game' if kind == 'game' else 'Settings'} shortcut: {where.replace('Application ', 'app ').lower()}"
        create = companion_command("--create-shortcut", target), companion_argv("--create-shortcut", target)
        if target == "game-steam":
            files = steam_shortcut_files(steam_path)
            if files:
                add(g, "ok", label, ", ".join(map(str, files)))
            else:
                add(g, "info", label, "not created", f"optional: {create[0]} (with Steam closed)", create[1])
            continue
        path = shortcut_file(target)
        if path is None or not is_file(path):
            add(g, "info", label, "not created", f"optional: {create[0]}", create[1])
            continue
        starts = desktop_entry_target(path)
        if starts is not None and not is_file(starts):
            add(g, "error", label, f"{path} starts {starts}, which no longer exists", create[0], create[1])
        else:
            add(g, "ok", label, str(path))
    worker_script = companion_path().parent / WORKER_SCRIPT_NAME
    if not is_file(worker_script):
        add(g, "warn", "Worker script", f"{WORKER_SCRIPT_NAME} is missing next to this script (only the Wayland "
            "worker needs it)", "extract the whole release zip into one folder")
    elif script_worker_version(worker_script) != WORKER_VERSION:
        add(g, "warn", "Worker script", f"{worker_script} is version {script_worker_version(worker_script) or 'unknown'}"
            f", this companion expects {WORKER_VERSION} (files from different releases)",
            "extract the whole release zip into one folder")
    else:
        add(g, "ok", "Worker script", f"{worker_script} ({WORKER_VERSION})")
    gui = companion_path().parent / GUI_SCRIPT_NAME
    if not is_file(gui):
        add(g, "info", "Settings window", f"{GUI_SCRIPT_NAME} not found next to this script (optional)",
            "extract the whole release zip into one folder")
    else:
        try:
            tk_ok = subprocess.run([sys.executable, "-c", "import tkinter"], capture_output=True,
                                   timeout=15).returncode == 0
        except (OSError, subprocess.SubprocessError):
            tk_ok = False
        if tk_ok:
            add(g, "ok", "Settings window", f"{gui} (Tk available)")
        else:
            add(g, "warn", "Settings window", f"{gui} can't open: Python's Tk (tkinter) is missing",
                install_command("tk"))
    logs = [p for p in run_log_paths() if is_file(p)]
    if logs:
        problem = last_run_problem(logs[0])
        if problem:
            add(g, "warn", "Last run", f"ended with: {problem}", f"read the whole log: {logs[0]}")
        else:
            add(g, "ok", "Run logs", f"{len(logs)} kept in {WRAPPER_DIR}; the last run shows no error")
    if is_file(STARTUP_LOG):
        try:
            first = next((l for l in STARTUP_LOG.read_text(errors="replace").splitlines() if l.strip()), "")
        except OSError:
            first = ""
        add(g, "warn", "Startup errors", f"a shortcut launch failed before logging started: {first}",
            f"read {STARTUP_LOG}; the fix is usually in it")
    return checks + backend_checklist(backend, mod_input_state(prefix, launch_with, chaosgate_dir) == "on")


def find_tool(name: str) -> str | None:
    """A program on PATH, or in the sbin folders that a desktop user's PATH often leaves out."""
    return shutil.which(name) or shutil.which(name, path="/usr/sbin:/sbin:/usr/local/sbin")


def x11_server_features() -> dict[str, object] | str:
    """What the X server offers the helper, or why it can't be checked.

    Keys: XTEST, XFIXES, XInputExtension (2.1 or newer), EWMH (_NET_ACTIVE_WINDOW published), XRES and
    missing_keys (game keys the keyboard layout has no key for).
    """
    if not os.environ.get("DISPLAY"):
        return "DISPLAY is not set"
    try:
        _X, XK, display, _xtest = import_xlib()
    except ToolError:
        return "python-xlib is missing"
    try:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            disp = display.Display()
    except Exception as exc:  # Xlib raises several error types for a missing or refused display
        return f"can't connect to {os.environ.get('DISPLAY')}: {exc}"
    try:
        features: dict[str, object] = {"XTEST": disp.has_extension("XTEST"), "XFIXES": disp.has_extension("XFIXES"),
                                       "XInputExtension": False}
        info = disp.query_extension("XInputExtension")
        if info:
            try:
                from Xlib.ext import xinput
                version = xinput.XIQueryVersion(display=disp.display, opcode=info.major_opcode, major_version=2,
                                                minor_version=2)
                features["XInputExtension"] = (version.major_version, version.minor_version) >= (2, 1)
            except Exception:  # an older python-xlib
                features["XInputExtension"] = False
        try:
            published, _active = ewmh_active_window(disp)
        except Exception:
            published = False
        features["EWMH"] = published
        features["XRES"] = disp.has_extension("X-Resource")
        features["missing_keys"] = [k for k in GAME_KEYS + BUTTON_KEYS
                                    if not disp.keysym_to_keycode(XK.string_to_keysym(k))]
        return features
    finally:
        disp.close()


def user_groups() -> set[str]:
    try:
        import grp
        return {grp.getgrgid(g).gr_name for g in os.getgroups()}
    except (ImportError, KeyError, OSError):
        return set()


# Files that instructions before the isolated worker had people create; the installer removes the
# sudoers one, the rest are undone by hand (README: Migrating from older instructions).
LEGACY_SUDOERS = Path("/etc/sudoers.d/refragmented")
LEGACY_UDEV_RULES = (Path("/etc/udev/rules.d/99-refragmented-uinput.rules"), Path("/etc/udev/rules.d/99-uinput.rules"))


def backend_checklist(backend: str = "auto", by_mod: bool = False) -> list[FileCheck]:
    """What the X11 helper and the Wayland worker each need, with a fix for each missing part.

    Missing parts of the backend this session would use are problems; missing parts of the other one
    are only listed ("missing"), since they aren't needed here.
    """
    checks: list[FileCheck] = []
    # With Xero's Mouse Look & Buttons doing the input in game, neither backend is needed.
    active = "none" if by_mod else resolve_backend(backend)
    session = detect_session()

    def add(group: str, needed: bool, ok: bool, item: str, detail: str, fix: str = "", optional: bool = False,
            run: tuple[str, ...] = (), terminal: bool = False) -> None:
        if ok:
            status = "ok"
        elif not needed:
            status = "missing"
        else:
            status = "warn" if optional else "error"
        checks.append(FileCheck(status, item, detail, group, "" if ok else fix, () if ok else run, terminal))

    # X11 / XWayland
    g, need = "X11 / XWayland", active == "x11"
    where = "Steam Deck Gaming Mode (gamescope)" if in_gamescope_session() else f"{session} session"
    used = ("neither (Mouse Look & Buttons does the input inside the game)" if by_mod
            else f"the {'X11 helper' if need else 'Wayland worker'}")
    checks.append(FileCheck("info", "Backend", f"this session uses {used} "
                            f"({where}{', SteamOS' if is_steamos() else ''})", g,
                            "" if backend == "auto" else f"chosen with --backend {backend}; "
                            f"{companion_command('--save-only', '--backend', 'auto')} picks it automatically"))
    # Without DISPLAY (for example over SSH) the X server can't be judged from here: a warning only.
    add(g, need, bool(os.environ.get("DISPLAY")), "DISPLAY", os.environ.get("DISPLAY") or "not set",
        "run this from your desktop session (not over SSH) to check the X server", optional=True)
    xlib = xlib_location()
    add(g, need, bool(xlib), "python-xlib", xlib or "not installed",
        f"{companion_command('--install-xlib')} (no root), or {install_command('xlib')}",
        run=companion_argv("--install-xlib"))
    features = x11_server_features() if xlib and os.environ.get("DISPLAY") else None
    if isinstance(features, str):
        add(g, need, False, "X server", features, "start the companion from your graphical desktop session")
    elif isinstance(features, dict):
        add(g, need, True, "X server", f"connected to {os.environ.get('DISPLAY')}")
        add(g, need, bool(features["XTEST"]), "XTEST extension", "present" if features["XTEST"] else "missing",
            "your X server must offer XTEST for virtual key presses; on Wayland use --backend evdev")
        add(g, need, bool(features["XInputExtension"]), "XInput 2.1",
            "present" if features["XInputExtension"] else "missing",
            "clicks and the wheel aren't read while another program holds the mouse", optional=True)
        add(g, need, bool(features["XFIXES"]), "XFIXES extension", "present" if features["XFIXES"] else "missing",
            "the cursor can't be hidden during mouse look", optional=True)
        missing_keys = features["missing_keys"]
        add(g, need, not missing_keys, "Keyboard layout", "has every game key" if not missing_keys else
            f"no key for: {', '.join(k.upper() for k in missing_keys)}",
            "add a layout with Latin letters and digits (such as US) to your keyboard layouts")
        if session == "wayland" and not in_gamescope_session():
            if features["EWMH"]:
                checks.append(FileCheck("ok", "Active window",
                                        "published by your desktop: focus checks follow the window in front", g))
            else:
                checks.append(FileCheck(
                    "warn", "Active window",
                    "not published by your desktop, so the helper can't verify that the game is in front: mouse "
                    "look, key blocking and the helper's key presses stay off", g,
                    fix="play in an X11 session (or Gaming Mode), and please report your desktop"))
        add(g, need, bool(features.get("XRES")), "X-Resource extension",
            "present: the X server confirms which process owns the game window" if features.get("XRES")
            else "missing", "game windows are identified by their PID and window class alone", optional=True)
    pads = find_deck_pads()
    if pads or is_steamos():
        readable = [p for p in pads if os.access(p, os.R_OK)]
        add(g, False, bool(readable), "Deck trackpad (stick feel)",
            ", ".join(map(str, readable)) if readable else "no readable Steam Deck controller node",
            "--camera-feel stick falls back to following the mouse; restart Steam if the node just appeared")

    # Wayland worker
    g, need = "Wayland worker", active == "evdev"
    if is_steamos():
        checks.append(FileCheck("info", "Not used here", "SteamOS always uses the X11 helper (no root)", g))
        return checks
    script = companion_path().parent / WORKER_SCRIPT_NAME
    install = shlex.join(["sudo", "sh", str(script), "--install"])
    add(g, need, bool(os.environ.get("WAYLAND_DISPLAY")) or session == "wayland", "Wayland session",
        os.environ.get("WAYLAND_DISPLAY") or session, "only needed on a Wayland desktop; X11 sessions use the "
        "X11 helper (--backend auto)")
    try:
        evdev = subprocess.run([WORKER_PYTHON, "-I", "-c", "import evdev"], capture_output=True,
                               timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        evdev = False
    add(g, need, evdev, "python3-evdev", f"importable by {WORKER_PYTHON}" if evdev else f"not importable by "
        f"{WORKER_PYTHON}", f"{install_command('evdev')} (the system package; a pip copy isn't used)")
    add(g, need, Path("/dev/uinput").exists(), "/dev/uinput", "present" if Path("/dev/uinput").exists()
        else "missing", "sudo modprobe uinput (the worker installer makes it load at boot)")
    try:
        import grp
        grp.getgrnam("input")
        has_input = True
    except (ImportError, KeyError):
        has_input = False
    add(g, need, has_input, "input group", "present" if has_input else "missing",
        "your system has no 'input' group; please report your distribution")
    missing_tools = [t for t in ("sudo", "useradd", "runuser", "pgrep", "udevadm", "modprobe") if not find_tool(t)]
    add(g, need, not missing_tools, "Installer tools", "sudo, useradd, runuser, pgrep, udevadm, modprobe found"
        if not missing_tools else "missing: " + ", ".join(missing_tools), install_command("tools"))
    installed = installed_worker_version()
    if is_wayland_worker_installed():
        add(g, need, installed == WORKER_VERSION, "Worker installed",
            f"version {installed or 'unknown'}" + ("" if installed == WORKER_VERSION else
                                                     f", {WORKER_VERSION} expected"),
            companion_command("--reinstall-worker"), run=companion_argv("--reinstall-worker"), terminal=True)
    else:
        add(g, need, False, "Worker installed", "not installed", install,
            run=("sudo", "sh", str(script), "--install") if is_file(script) else (), terminal=True)
    try:
        import pwd
        pwd.getpwnam(WORKER_ACCOUNT)
        account = True
    except (ImportError, KeyError):
        account = False
    add(g, need, account, "Service account", WORKER_ACCOUNT + ("" if account else " missing (the installer "
        "creates it)"), install, run=("sudo", "sh", str(script), "--install") if is_file(script) else (), terminal=True)
    for path, label in ((WORKER_UDEV_RULE, "udev rule"), (WORKER_MODULE_CONF, "uinput at boot")):
        add(g, need, is_file(path), label, str(path) if is_file(path) else f"{path} missing (the installer "
            "creates it)", install, run=("sudo", "sh", str(script), "--install") if is_file(script) else (),
            terminal=True)
    if is_wayland_worker_installed():
        passwordless = can_run_worker_passwordless()
        checks.append(FileCheck("ok" if passwordless else "info", "Passwordless start",
                                "set up" if passwordless else "not set up: you type your password at launch", g,
                                "" if passwordless else
                                f"optional: {shlex.join(['sudo', 'sh', str(script), '--install-passwordless'])}",
                                () if passwordless else ("sudo", "sh", str(script), "--install-passwordless"),
                                True))
    # Leftovers from instructions before the isolated worker: more access than the worker needs.
    if "input" in user_groups():
        checks.append(FileCheck("warn", "Your input group", "your user is in the 'input' group, which lets every "
                                "program you run read all keyboards; the worker doesn't need it", g,
                                "if you added it only for this toolkit: sudo gpasswd -d \"$USER\" input "
                                "(then log out and back in)"))
    if LEGACY_SUDOERS.exists():
        checks.append(FileCheck("warn", "Old sudoers rule", f"{LEGACY_SUDOERS} from an older release allows "
                                "more than the worker needs", g, f"{install} removes it", (), True))
    for rule in LEGACY_UDEV_RULES:
        if rule.exists():
            checks.append(FileCheck("warn", "Old udev rule", f"{rule} from older instructions opens /dev/uinput "
                                    "more widely than needed", g, f"if made only for this toolkit: sudo rm "
                                    f"{shlex.quote(str(rule))} && sudo udevadm control --reload"))
    return checks


CHECK_MARKS = {"ok": "OK  ", "warn": "WARN", "error": "FAIL", "info": "--  ", "missing": "MISS"}


def suggested_fixes(checks: list[FileCheck]) -> list[str]:
    """The fixes for the problems found, in order, each once."""
    return list(dict.fromkeys(c.fix for c in checks if c.status in PROBLEM_STATUSES and c.fix))


def print_check_report(checks: list[FileCheck]) -> None:
    width = max(len(c.item) for c in checks)
    print("File and system check (read only; nothing is changed):")
    for group in CHECK_GROUPS:
        members = [c for c in checks if c.group == group]
        if not members:
            continue
        print(f"\n{group}:")
        for check in members:
            print(f"  [{CHECK_MARKS[check.status]}] {check.item:<{width}}  {check.detail}")
            if check.fix and (check.status in PROBLEM_STATUSES
                              or (check.status == "info" and not check.fix.startswith("optional"))):
                print(f"  {'':6} {'':<{width}}  {'Fix' if check.status in PROBLEM_STATUSES else 'Tip'}: {check.fix}")
    errors = sum(c.status == "error" for c in checks)
    warnings = sum(c.status == "warn" for c in checks)
    missing = sum(c.status == "missing" for c in checks)
    print(f"\n{errors} problem(s), {warnings} warning(s)."
          + (f" MISS: needed only by the other input backend ({missing}), not a problem here." if missing else ""))
    fixes = suggested_fixes(checks)
    if fixes:
        print("\nSuggested fixes, in order:")
        for n, fix in enumerate(fixes, 1):
            print(f"  {n}. {fix}")


def resolve_paths_quietly(args: argparse.Namespace) -> tuple[Settings, Runner | None, Path, Path]:
    """Settings, runner, prefix and install folder without asking anything (first match wins)."""
    saved = load_saved_config()
    settings = merge_settings(args, saved)
    raw_prefix, kind_hint = select_prefix(args, saved, settings, interactive=False)
    runner = with_steam_root(select_runner(args, saved, settings, kind_hint, interactive=False),
                             settings.steam_path)
    prefix, _compat = normalize_prefix(raw_prefix, runner)
    return settings, runner, prefix, settings.install_dir or (prefix / GAME_SUBDIR)


def handle_check_files(args: argparse.Namespace) -> int:
    settings, runner, prefix, install = resolve_paths_quietly(args)
    checks = file_report(prefix, install, runner, settings.steam_path, settings.backend, settings.launch_with,
                         settings.chaosgate_dir)
    print_check_report(checks)
    return 1 if any(c.status == "error" for c in checks) else 0


def setup_help(runner: Runner | None, prefix: Path, compat_data_dir: Path, install: Path) -> None:
    q = shlex.quote
    candidates = [
        Path.cwd(),
        companion_path().parent,
        Path.home() / "Downloads/Re-Fragmented",
        Path.home() / "Downloads/Client",
    ]
    source = next((x for x in candidates if x != install and launcher_in(x)), None)
    launcher = launcher_name(source or install)

    def copy_lines() -> None:
        print(f"mkdir -p {q(str(install))}")
        if source is not None:
            print(f"cp -rL {q(str(source) + '/.')} {q(str(install) + '/')}")
        else:
            print(f"# Change this path to the folder containing {' or '.join(LAUNCHER_EXES)}:")
            print('SOURCE="$HOME/Downloads/Re-Fragmented"')
            print(f'cp -rL "$SOURCE/." {q(str(install) + "/")}')

    print("\nSetup instructions (run in a terminal):")
    if runner and runner.kind == "proton":
        steam_root = runner.steam_root or (Path.home() / ".local/share/Steam")
        print(f"export STEAM_COMPAT_DATA_PATH={q(str(compat_data_dir))}")
        print(f"export STEAM_COMPAT_CLIENT_INSTALL_PATH={q(str(steam_root))}")
        print(f"mkdir -p {q(str(compat_data_dir))}")
        print(f"{q(str(runner.executable))} run cmd /c exit")
        copy_lines()
        print(f"cd {q(str(install))}")
        print(f'{q(str(runner.executable))} run "{launcher}"')
    else:
        print(f"export WINEPREFIX={q(str(prefix))}")
        copy_lines()
        print("# If this is a new Wine prefix, initialize it with wineboot -u.")
        print("# The launcher is a .NET Framework 4.8 program. If it does not open, install .NET 4.8:")
        print(f"{companion_command('--install-dotnet48')}   # or: WINEPREFIX={q(str(prefix))} winetricks -q dotnet48")
        print("# Retain your working launcher configuration when copying the game.")
        print(f"cd {q(str(install))}")
        print(f'{q(str(runner.executable)) if runner else "wine"} "{launcher}"')
    print("# Once the launcher works, close it and rerun this script.")
    print(
        "The copy command dereferences symlinks; it does not delete the original.\n"
        "If the destination is itself linked, choose a real directory inside drive_c first."
    )


# Package that provides ntlm_auth, which Wine uses for NTLM sign-in, by distribution family.
NTLM_AUTH_PACKAGES = (
    ("Debian, Ubuntu, Linux Mint, Pop!_OS", "sudo apt install winbind"),
    ("Fedora", "sudo dnf install samba-winbind-clients"),
    ("Arch, Manjaro, CachyOS", "sudo pacman -S samba"),
    ("openSUSE", "sudo zypper install samba-winbind"),
)


def game_renderer(install: Path) -> str | None:
    """The renderer in the game's settings.xml (auto, dx12, vulkan, opengl), or None if unknown."""
    try:
        text = (install / "Settings/Public/settings.xml").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"<backend>\s*([A-Za-z0-9]+)\s*</backend>", text)
    return match.group(1).lower() if match else None


_CAMERA_SPEED_TAG = re.compile(r"<camera_rotation_sensitivity>\s*([^<]*?)\s*</camera_rotation_sensitivity>")


def game_camera_speed(install: Path) -> float | None:
    """The game's Camera rotation sensitivity from its settings.xml, or None if unknown."""
    try:
        match = _CAMERA_SPEED_TAG.search((install / GAME_SETTINGS).read_text(encoding="utf-8", errors="replace"))
        return float(match.group(1)) if match else None
    except (OSError, ValueError):
        return None


def set_game_camera_speed(install: Path, speed: float) -> str:
    """Write the game's Camera rotation sensitivity; return what happened, for the terminal.

    The first change keeps the original file as settings.xml.refragmented-orig.bak. Only that one
    value is changed. Call it while the game is closed: the game writes its settings when it exits.
    """
    path = install / GAME_SETTINGS
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return f"Game camera speed not set: {path} not found yet (start the game once first)."
    current = game_camera_speed(install)
    if current is not None and abs(current - speed) < 1e-9:
        return f"Game camera speed: {speed:g} (already set)."
    value = f"<camera_rotation_sensitivity>{speed:g}</camera_rotation_sensitivity>"
    if _CAMERA_SPEED_TAG.search(text):
        new_text = _CAMERA_SPEED_TAG.sub(value, text, count=1)
    elif "</settings>" in text:
        newline = "\r\n" if "\r\n" in text else "\n"  # the game writes Windows line endings
        new_text = text.replace("</settings>", f"  {value}{newline}</settings>", 1)
    else:
        return f"Game camera speed not set: {path} doesn't look like the game's settings file."
    backup = path.with_name(path.name + ".refragmented-orig.bak")
    try:
        if not backup.exists():
            shutil.copy2(path, backup)
        atomic_write(path, new_text.encode("utf-8"))  # bytes: keeps the file's own line endings
    except OSError as exc:
        return f"Game camera speed not set: {exc}"
    return f"Game camera speed: {speed:g} (was {current:g} in {path})." if current is not None else \
        f"Game camera speed: {speed:g} (set in {path})."


def renderer_hints(install: Path, runner_kind: str = "proton") -> list[str]:
    """Warn about DirectX 12: it failed under Proton on a Steam Deck. 'auto' worked under Wine on
    desktops, so it is only flagged for Proton."""
    renderer = game_renderer(install)
    if renderer == "dx12" or (renderer == "auto" and runner_kind == "proton"):
        return [f"The game's renderer is '{renderer}'. Under Wine/Proton that can pick DirectX 12 and fail with "
                "'Could not start the graphics device ... Parent device is lost'. If it does, set Renderer to "
                f"Vulkan in the game's settings, or change <backend> to vulkan in "
                f"{install / 'Settings/Public/settings.xml'}."]
    return []


def runner_hints(runner: Runner, which=shutil.which) -> list[str]:
    """Fixes for known runner problems that can be spotted before launch."""
    hints = []
    if runner.kind == "wine" and which("ntlm_auth") is None:
        installs = "; ".join(f"{distro}: {cmd}" for distro, cmd in NTLM_AUTH_PACKAGES)
        hints.append("ntlm_auth (from Samba's winbind) is not installed, so Wine will print "
                     "'ntlm_auth was not found' and 'no NTLM support'. The game normally works without it, "
                     f"but installing it removes the error. {installs}.")
    return hints


# --- Game launch and lifetime ---


# --- The game's own settings (Settings/Public/settings.xml) ---
#
# Every option the game client reads from settings.xml, as its own Options menu shows them (labels,
# choices and limits come from the client: v0.1.704a's settings catalog and v0.1.825a's validation
# message). The client refuses a settings.xml with a value out of range ("Invalid settings.xml
# value"), so every value is checked before it is written. Keys the client keeps for itself
# (window position, the server address) are never shown or changed. Keys this list doesn't know
# are shown as they are under "Other" and can be edited as text.


@dataclass(frozen=True)
class GameOption:
    """One option in the game's settings.xml.

    key: the element name, or "parent/child" for the nested groups (notification_routing,
    shader_controls). kind: bool, choice, number, int, color (0xRRGGBB stored as a decimal number),
    resolution (WxH) or text. choices: (stored value, label) pairs. For a choice that sets several
    keys at once (window mode, CRT preset, chat window style) the value is a key=value list joined
    with ';' (see game_choice_patch).
    """
    key: str
    label: str
    page: str
    kind: str
    default: str
    choices: tuple[tuple[str, str], ...] = ()
    low: float | None = None
    high: float | None = None
    step: float = 0.05
    help: str = ""
    condition: tuple[str, str] | None = None


GAME_SETTING_PAGES = ("Display", "Graphics", "Interface", "Retro", "Game", "Controls", "Chat", "Sound", "Advanced",
                      "Other")
# Written by the client for itself; never shown or changed here.
GAME_SETTING_INTERNAL = frozenset({"chat_log_x", "chat_log_y", "shortcut_movement_warned", "server_address",
                                   "iso_directory", "ptr_unsafe_iso"})
GAME_SETTINGS_MAX_BYTES = 1024 * 1024


def _game_choices(*pairs: str) -> tuple[tuple[str, str], ...]:
    it = iter(pairs)
    return tuple(zip(it, it))


_DISTANCES = _game_choices("min", "Min", "low", "Low", "medium", "Medium", "high", "High", "max", "Max")
_HIDE_EFFECTS = _game_choices("off", "Off", "self", "Self", "everyone", "Everyone")
_RESOLUTIONS = tuple((r, r.replace("x", " x ")) for r in (
    "640x480", "800x600", "960x720", "1024x768", "1280x720", "1280x800", "1280x1024", "1366x768", "1600x900",
    "1920x1080", "1920x1200", "2560x1080", "2560x1440", "3440x1440", "3840x1600", "3840x2160", "5120x1440"))


def _g(key, label, page, kind, default, **kw) -> GameOption:
    return GameOption(key, label, page, kind, default, **kw)


GAME_OPTIONS: tuple[GameOption, ...] = (
    # Display
    _g("display_mode", "Window mode", "Display", "choice", "display_mode=windowed;fullscreen=false",
       choices=(("display_mode=windowed;fullscreen=false", "Windowed"),
                ("display_mode=borderless;fullscreen=true", "Borderless windowed")),
       help="Borderless fills the monitor. Gamescope and the Steam Deck work best with Borderless."),
    _g("resolution", "Resolution", "Display", "resolution", "960x720", choices=_RESOLUTIONS,
       help="Window size in Windowed mode (any WIDTHxHEIGHT; ultrawide sizes such as 3440x1440 work).",
       condition=("display_mode", "windowed")),
    _g("aspect_mode", "Aspect ratio", "Display", "choice", "original",
       choices=_game_choices("original", "Original (4:3 with bars)", "widescreen", "Widescreen (16:9)",
                             "stretch", "Stretched"),
       help="Widescreen shows more of the world. ChaosGate's ultrawide plugins need Widescreen."),
    _g("fps_cap", "Frame rate", "Display", "int", "60", low=0, high=1000, step=1,
       choices=tuple((str(v), f"{v} FPS") for v in (30, 60, 90, 120, 144, 165, 180, 240)),
       help="Frame rate limit; any value can be typed."),
    _g("vsync", "VSync", "Display", "bool", "true"),
    _g("fps_counter", "Show FPS", "Display", "bool", "false"),
    # Graphics
    _g("backend", "Renderer", "Graphics", "choice", "auto",
       choices=_game_choices("auto", "Automatic", "dx12", "DirectX 12", "vulkan", "Vulkan", "opengl", "OpenGL"),
       help="Vulkan is the safe choice under Wine and Proton; Automatic or DirectX 12 can fail to start there."),
    _g("graphics", "Graphics profile", "Graphics", "choice", "original",
       choices=_game_choices("original", "Original", "enhanced", "Enhanced")),
    _g("render_scale", "Graphics resolution", "Graphics", "int", "4", low=1, high=8, step=1,
       choices=tuple((str(n), f"{n}x - {512 * n} x {448 * n}") for n in range(1, 9))),
    _g("edge_aa", "Anti-aliasing", "Graphics", "bool", "false"),
    _g("image_filter", "FXAA", "Graphics", "choice", "off", choices=_game_choices("off", "Off", "fxaa", "On")),
    _g("brightness", "Brightness", "Graphics", "number", "1.0", low=0.5, high=1.5),
    _g("actor_draw_distance", "Player draw distance", "Graphics", "number", "24000.0", low=250, high=24000, step=250,
       choices=_game_choices("2000.0", "Min", "4000.0", "Low", "8000.0", "Medium", "12000.0", "High",
                             "24000.0", "Max")),
    _g("entity_distance", "Entity distance", "Graphics", "choice", "max", choices=_DISTANCES),
    _g("scenery_distance", "Scenery distance", "Graphics", "choice", "max", choices=_DISTANCES),
    _g("hide_buff_effects", "Hide buff effects", "Graphics", "choice", "off", choices=_HIDE_EFFECTS),
    _g("hide_debuff_effects", "Hide debuff effects", "Graphics", "choice", "off", choices=_HIDE_EFFECTS),
    _g("color_tonemap", "Filmic colors (SDR)", "Graphics", "bool", "false"),
    _g("bloom_strength", "Bloom intensity", "Graphics", "number", "0.0", low=0.0, high=1.0),
    _g("saturation", "Color saturation", "Graphics", "number", "1.0", low=0.0, high=2.0),
    _g("exposure", "Exposure", "Graphics", "number", "1.0", low=0.5, high=2.0),
    # Interface
    _g("hud_render_scale", "UI resolution", "Interface", "int", "4", low=1, high=8, step=1,
       choices=tuple((str(n), f"{n}x") for n in range(1, 9))),
    _g("hud_scale", "HUD scale", "Interface", "number", "0.5", low=0.5, high=1.0,
       help="The overall HUD size; the scales below default to it."),
    _g("player_status_scale", "Player status", "Interface", "number", "0.5", low=0.5, high=1.0),
    _g("enemy_status_scale", "Enemy status", "Interface", "number", "0.5", low=0.5, high=1.0),
    _g("minimap_scale", "Minimap", "Interface", "number", "0.5", low=0.5, high=1.0),
    _g("shortcut_scale", "Shortcut HUD", "Interface", "number", "0.5", low=0.5, high=1.0),
    _g("menu_scale", "Menus", "Interface", "number", "1.0", low=0.5, high=1.0),
    _g("large_announcements_scale", "Large announcements", "Interface", "number", "1.0", low=0.5, high=1.0),
    _g("interaction_labels_scale", "Interaction labels", "Interface", "number", "1.0", low=0.5, high=1.0),
    _g("buff_timers", "Buff timers", "Interface", "bool", "true"),
    _g("leader_indicator", "Leader indicator", "Interface", "bool", "true"),
    _g("exp_hud", "EXP HUD", "Interface", "bool", "true"),
    # Retro
    _g("crt", "CRT preset", "Retro", "choice", "crt=false;shader_preset=off",
       choices=(("crt=false;shader_preset=off", "Off"), ("crt=true;shader_preset=off", "Basic scanlines"),
                ("crt=false;shader_preset=crt-royale", "CRT Royale (High)"),
                ("crt=false;shader_preset=crt-lottes-fast", "CRT Lottes Fast")),
       help="The game's own CRT filters. ChaosGate's CRT plugin adds more (Mega Bezel, your own presets)."),
    _g("crt_thickness", "CRT thickness", "Retro", "number", "0.35", low=0.1, high=0.9, condition=("crt", "true")),
    # Game
    _g("new_keyword_markers", "New keywords marker", "Game", "bool", "false"),
    _g("grunty_food_english", "Grunty food SE", "Game", "choice", "false",
       choices=_game_choices("true", "English", "false", "Japanese")),
    _g("chat_log_enabled", "Enable chat", "Game", "bool", "true"),
    _g("shortcut_hud_enabled", "Enable shortcut HUD", "Game", "bool", "true"),
    _g("silent_chest_disarm", "Silent chest disarm", "Game", "bool", "false"),
    _g("hide_trap_messages", "Disable trap messages", "Game", "bool", "false"),
    _g("alternate_item_notifications", "Alternative item notifications", "Game", "bool", "false"),
    _g("notification_routing/chests", "Route: chests", "Game", "bool", "false",
       help="Alternative notification routing: sends these messages to the chat log instead."),
    _g("notification_routing/breakables", "Route: breakables", "Game", "bool", "false"),
    _g("notification_routing/key_items", "Route: key items", "Game", "bool", "false"),
    _g("notification_routing/gott_rewards", "Route: Gott rewards", "Game", "bool", "false"),
    _g("notification_routing/party", "Route: party notifications", "Game", "bool", "false"),
    _g("notification_routing/personal", "Route: personal notifications", "Game", "bool", "false"),
    _g("notification_routing/filter_system", "Route: filter from System tab", "Game", "bool", "false"),
    # Controls
    _g("button_glyphs", "Button glyphs", "Controls", "choice", "0",
       choices=_game_choices("0", "PS2", "1", "Xbox", "2", "Switch")),
    _g("swap_confirm_cancel", "Swap confirm/cancel", "Controls", "bool", "false"),
    _g("hold_to_attack", "Hold to attack", "Controls", "bool", "false"),
    _g("disable_autorun", "Disable autorun", "Controls", "bool", "false"),
    _g("disable_dpad_movement", "Disable D-pad movement", "Controls", "bool", "false"),
    _g("shortcut_toggle", "Double-tap toggle", "Controls", "bool", "false"),
    _g("ally_targeting_horizontal", "Ally targeting", "Controls", "choice", "false",
       choices=_game_choices("false", "Up/Down", "true", "Left/Right")),
    _g("camera_rotation_sensitivity", "Camera rotation sensitivity", "Controls", "number", "1.0", low=0.25, high=3.0,
       help="Also how fast the helper's held camera keys turn. If 'Game camera speed' is on in the Controls tab, "
            "that value is written at every launch instead."),
    _g("invert_camera_x", "First person: invert X", "Controls", "bool", "true"),
    _g("invert_camera_y", "First person: invert Y", "Controls", "bool", "true"),
    # Chat
    _g("chat_log_gradient_window", "Window style", "Chat", "choice",
       "chat_log_experimental_window=false;chat_log_gradient_window=false",
       choices=(("chat_log_experimental_window=false;chat_log_gradient_window=false", "Flat"),
                ("chat_log_experimental_window=false;chat_log_gradient_window=true", "Gradient"))),
    _g("chat_log_opacity", "Opacity", "Chat", "number", "0.55", low=0.0, high=1.0),
    _g("chat_log_visible_lines", "Displayed lines", "Chat", "int", "9", low=4, high=20, step=1),
    _g("chat_log_font", "Font", "Chat", "choice", "0", choices=_game_choices("0", "Type 1", "1", "Type 2", "2", "Type 3"),
       help="With ChaosGate on Vulkan under Proton, HD text can flicker in chat with Type 1; Type 2 or 3 avoids it."),
    _g("chat_log_font_size", "Font size", "Chat", "int", "11", low=4, high=14, step=1),
    _g("chat_log_scale", "Chat scale", "Chat", "number", "1.0", low=0.5, high=2.0),
    _g("chat_log_text_shadow", "Text shadow", "Chat", "bool", "true"),
    _g("chat_log_smooth_font", "Smooth font", "Chat", "bool", "false"),
    _g("chat_log_direct_input", "Direct input", "Chat", "bool", "false"),
    _g("chat_log_always_show_input", "Always show input", "Chat", "bool", "false",
       condition=("chat_log_direct_input", "true")),
    _g("chat_log_hide_in_menus", "Hide chat in menus", "Chat", "bool", "false"),
    _g("chat_log_auto_hide", "Auto-hide", "Chat", "bool", "false"),
    _g("chat_log_auto_hide_seconds", "Auto-hide timer (seconds)", "Chat", "int", "15", low=1, high=600, step=1,
       choices=tuple((str(s), f"{s} seconds") for s in (5, 10, 15, 30, 60, 120)),
       condition=("chat_log_auto_hide", "true")),
    _g("chat_log_show_say", "Channel: area", "Chat", "bool", "true"),
    _g("chat_log_show_party", "Channel: party", "Chat", "bool", "true"),
    _g("chat_log_show_world", "Channel: world", "Chat", "bool", "true"),
    _g("chat_log_show_tell", "Channel: tells", "Chat", "bool", "true"),
    _g("chat_log_system_tab", "System tab", "Chat", "bool", "false"),
    _g("chat_log_message_ping", "Message ping", "Chat", "bool", "false"),
    _g("chat_log_timestamps", "Timestamps", "Chat", "bool", "false"),
    _g("chat_log_separate_name_color", "Separated name color", "Chat", "bool", "false"),
    _g("chat_log_condense_names", "Condense names", "Chat", "bool", "false"),
    _g("chat_log_general_color", "Area color", "Chat", "color", str(0xFFFFFF)),
    _g("chat_log_party_color", "Party color", "Chat", "color", "7584255"),  # #73B9FF
    _g("chat_log_world_color", "World color", "Chat", "color", str(0xFF6E6E)),
    _g("chat_log_system_color", "System color", "Chat", "color", str(0xFFFFFF)),
    _g("chat_log_timestamp_color", "Timestamp color", "Chat", "color", str(0xFFFF00)),
    _g("chat_log_name_color", "Name color", "Chat", "color", str(0xFFFFFF),
       condition=("chat_log_separate_name_color", "true")),
    _g("chat_log_normal_color", "Normal color", "Chat", "color", str(0xFFFFFF)),
    _g("chat_log_width_columns", "Chat width (columns)", "Chat", "int", "0", low=0, high=400, step=1,
       help="0 lets the game choose."),
    # Sound
    _g("mute", "Mute", "Sound", "bool", "false"),
    _g("bgm_volume", "BGM", "Sound", "number", "1.0", low=0.0, high=1.0),
    _g("se_volume", "SE", "Sound", "number", "1.0", low=0.0, high=1.0),
    _g("interactions_se_volume", "Interactions SE", "Sound", "number", "1.0", low=0.0, high=1.0),
    _g("notifications_se_volume", "Notifications SE", "Sound", "number", "1.0", low=0.0, high=1.0),
    _g("footsteps_se_volume", "Footsteps SE", "Sound", "number", "1.0", low=0.0, high=1.0),
    _g("battle_se_volume", "Battle SE", "Sound", "number", "1.0", low=0.0, high=1.0),
    _g("voice_se_volume", "Voice SE", "Sound", "number", "1.0", low=0.0, high=1.0),
    # Advanced: settings the Options menu doesn't show, or shows elsewhere.
    _g("hdr_tonemap", "HDR-style tone mapping", "Advanced", "bool", "false",
       help="Not HDR monitor output; the 'Enhanced' profile's look."),
    _g("actor_shadow_distance", "Shadow distance", "Advanced", "number", "2000.0", low=0, high=24000, step=250),
    _g("distant_animation_lod", "Distant animation LOD", "Advanced", "bool", "true"),
    _g("shader_controls/crt_resolution", "CRT: resolution", "Advanced", "number", "0.0", low=0.0, high=8.0),
    _g("shader_controls/royale_scanline", "Royale: scanline", "Advanced", "number", "1.0", low=0.0, high=4.0),
    _g("shader_controls/royale_beam", "Royale: beam", "Advanced", "number", "0.3", low=0.0, high=4.0),
    _g("shader_controls/royale_glow", "Royale: glow", "Advanced", "number", "0.075", low=0.0, high=4.0, step=0.005),
    _g("shader_controls/royale_mask", "Royale: mask", "Advanced", "number", "3.0", low=0.0, high=4.0),
    _g("shader_controls/royale_bloom", "Royale: bloom", "Advanced", "number", "0.0", low=0.0, high=4.0),
    _g("shader_controls/royale_filter", "Royale: filter", "Advanced", "number", "0.0", low=0.0, high=4.0),
    _g("shader_controls/royale_border_width", "Royale: border width", "Advanced", "number", "1.5", low=0.0, high=8.0),
    _g("shader_controls/royale_border_darkness", "Royale: border darkness", "Advanced", "number", "2.0", low=0.0,
       high=8.0),
    _g("shader_controls/lottes_scanline", "Lottes: scanline", "Advanced", "number", "0.5", low=0.0, high=4.0),
    _g("shader_controls/lottes_mask", "Lottes: mask", "Advanced", "number", "0.5", low=0.0, high=4.0),
    _g("shader_controls/lottes_curve", "Lottes: curve", "Advanced", "number", "0.02", low=0.0, high=1.0, step=0.005),
    _g("shader_controls/lottes_sharpness", "Lottes: sharpness", "Advanced", "number", "2.5", low=0.0, high=8.0),
    _g("shader_controls/lottes_corners", "Lottes: corners", "Advanced", "number", "3.0", low=0.0, high=8.0),
    _g("shader_controls/rcas_strength", "RCAS sharpening", "Advanced", "number", "0.0", low=0.0, high=2.0),
)
GAME_OPTION_BY_KEY = {o.key: o for o in GAME_OPTIONS}
# Keys that a combined choice writes, so they aren't listed again under "Other".
GAME_OPTION_COVERED = frozenset(
    {o.key for o in GAME_OPTIONS}
    | {part.split("=", 1)[0] for o in GAME_OPTIONS for value, _ in o.choices if "=" in value
       for part in value.split(";")})


def game_choice_patch(option: GameOption, value: str) -> dict[str, str]:
    """The keys a choice writes: {"display_mode": "windowed", "fullscreen": "false"} or {key: value}."""
    if option.kind == "choice" and "=" in value:
        return dict(part.split("=", 1) for part in value.split(";"))
    return {option.key: value}


def _bool_text(value: str) -> str | None:
    v = value.strip().lower()
    if v in ("true", "1", "on", "yes"):
        return "true"
    if v in ("false", "0", "off", "no"):
        return "false"
    return None


def _number_text(value: float, whole_float: bool) -> str:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    if whole_float and "." not in text:
        text += ".0"  # the game writes floats as 1.0
    return text


def normalize_game_value(option: GameOption, value: str) -> str:
    """The value as it goes into settings.xml, or ValueError with a reason the user can act on."""
    raw = str(value).strip()
    if option.kind == "bool":
        text = _bool_text(raw)
        if text is None:
            raise ValueError(f"{option.key}: use true or false, not {raw!r}")
        return text
    if option.kind == "choice":
        for stored, label in option.choices:
            if raw == stored or raw.lower() == label.lower():
                return stored
        if "=" not in option.choices[0][0]:
            names = ", ".join(stored for stored, _ in option.choices)
            raise ValueError(f"{option.key}: use one of {names}, not {raw!r}")
        names = ", ".join(f"'{label}'" for _, label in option.choices)
        raise ValueError(f"{option.key}: use one of {names}, not {raw!r}")
    if option.kind == "resolution":
        match = re.fullmatch(r"(\d{3,5})\s*[xX×]\s*(\d{3,5})", raw)
        if not match or not (320 <= int(match.group(1)) <= 16384 and 200 <= int(match.group(2)) <= 16384):
            raise ValueError(f"{option.key}: use WIDTHxHEIGHT, such as 1920x1080, not {raw!r}")
        return f"{int(match.group(1))}x{int(match.group(2))}"
    if option.kind == "color":
        try:
            number = int(raw[1:], 16) if raw.startswith("#") else int(raw, 0)
        except ValueError:
            raise ValueError(f"{option.key}: use a colour such as #FFAA00, not {raw!r}") from None
        if not 0 <= number <= 0xFFFFFF:
            raise ValueError(f"{option.key}: colours go from #000000 to #FFFFFF")
        return str(number)
    if option.kind in ("int", "number"):
        try:
            number = float(raw)
        except ValueError:
            raise ValueError(f"{option.key}: {raw!r} is not a number") from None
        if not math.isfinite(number):
            raise ValueError(f"{option.key}: {raw!r} is not a number")
        if option.kind == "int":
            if number != int(number):
                raise ValueError(f"{option.key}: use a whole number, not {raw!r}")
        low, high = option.low, option.high
        if (low is not None and number < low - 1e-9) or (high is not None and number > high + 1e-9):
            raise ValueError(f"{option.key}: {raw} is outside {low:g} to {high:g}, which the game refuses")
        return str(int(number)) if option.kind == "int" else _number_text(number, True)
    # text: anything printable on one line
    if len(raw) > 200 or any(ord(ch) < 32 for ch in raw):
        raise ValueError(f"{option.key}: use one line of at most 200 characters")
    return raw


def guess_game_option(key: str, value: str) -> GameOption:
    """An option for a key this list doesn't know (a newer client's), typed from its current value."""
    label = key.replace("/", ": ").replace("_", " ")
    if value.strip().lower() in ("true", "false"):
        return GameOption(key, label, "Other", "bool", value.strip().lower(),
                          help="Not in this helper's list; check the game's Options menu for what it does.")
    return GameOption(key, label, "Other", "text", value,
                      help="Not in this helper's list; check the game's Options menu for what it does.")


# Tags, comments and the XML declaration, in order, for editing settings.xml in place.
_XML_TOKEN = re.compile(r"<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>|<!.*?>|<(/?)([A-Za-z_][\w.\-]*)([^>]*?)(/?)>",
                        re.S)


@dataclass
class _XmlNode:
    name: str
    path: str
    open_start: int
    open_end: int
    close_start: int = -1
    self_closing: bool = False
    children: int = 0


def _xml_nodes(text: str) -> list[_XmlNode]:
    """Elements of a small, simple XML document with their spans; ValueError if tags don't nest."""
    nodes: list[_XmlNode] = []
    stack: list[_XmlNode] = []
    for match in _XML_TOKEN.finditer(text):
        name = match.group(2)
        if name is None:
            continue
        if match.group(1):  # closing tag
            if not stack or stack[-1].name != name:
                raise ValueError(f"unexpected </{name}>")
            node = stack.pop()
            node.close_start = match.start()
            continue
        path = "/".join([n.name for n in stack[1:]] + [name])  # paths are relative to the root element
        node = _XmlNode(name, path if stack else "", match.start(), match.end())
        if stack:
            stack[-1].children += 1
        nodes.append(node)
        if match.group(4):
            node.self_closing = True
            node.close_start = match.end()
        else:
            stack.append(node)
    if stack:
        raise ValueError(f"<{stack[-1].name}> is never closed")
    if not nodes:
        raise ValueError("no XML elements")
    return nodes


def parse_game_settings(text: str) -> dict[str, str]:
    """Values in settings.xml by key ("fps_cap", "notification_routing/chests"); ValueError if it's broken.

    Only the first of duplicate keys counts, as in the editor below.
    """
    if len(text.encode("utf-8")) > GAME_SETTINGS_MAX_BYTES:
        raise ValueError("too large for a settings file")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("has a DOCTYPE, which the game's settings never have")
    nodes = _xml_nodes(text)
    if nodes[0].name != "settings":
        raise ValueError(f"the root element is <{nodes[0].name}>, not <settings>")
    values: dict[str, str] = {}
    for node in nodes[1:]:
        if node.children or node.path in values:
            continue
        inner = "" if node.self_closing else text[node.open_end:node.close_start]
        values[node.path] = html.unescape(inner).strip()
    return values


def edit_game_settings_text(text: str, changes: dict[str, str]) -> str:
    """settings.xml with changed values; everything else (comments, layout, line endings) stays.

    Missing keys are added at the end of their group, a missing group (notification_routing) is created.
    """
    nodes = _xml_nodes(text)
    root = nodes[0]
    newline = "\r\n" if "\r\n" in text else "\n"
    edits: list[tuple[int, int, str]] = []
    pending: dict[str, dict[str, str]] = {}
    for key, value in changes.items():
        escaped = xml.sax.saxutils.escape(value)
        node = next((n for n in nodes[1:] if n.path == key and not n.children), None)
        if node is not None:
            if node.self_closing:
                edits.append((node.open_start, node.open_end, f"<{node.name}>{escaped}</{node.name}>"))
            else:
                edits.append((node.open_end, node.close_start, escaped))
            continue
        parent_path, _, name = key.rpartition("/")
        pending.setdefault(parent_path, {})[name] = escaped
    for parent_path, items in pending.items():
        parent = root if not parent_path else next((n for n in nodes if n.path == parent_path), None)
        parts = [f"<{name}>{value}</{name}>" for name, value in items.items()]
        if parent is None:  # a missing group
            parent, parts = root, [f"<{parent_path}>{''.join(parts)}</{parent_path}>"]
        if parent.self_closing:
            edits.append((parent.open_start, parent.open_end, f"<{parent.name}>{''.join(parts)}</{parent.name}>"))
            continue
        # One per line in a file laid out that way (as the game's template is), else as the game appends them.
        if parent is root and text[:parent.close_start].endswith(newline):
            body = "".join(f"  {part}{newline}" for part in parts)
        else:
            body = "".join(parts)
        edits.append((parent.close_start, parent.close_start, body))
    for start, end, new in sorted(edits, key=lambda e: e[0], reverse=True):
        text = text[:start] + new + text[end:]
    return text


@dataclass
class GameSettingsFile:
    path: Path
    text: str | None          # None when missing or unreadable
    values: dict[str, str]
    problem: str = ""         # why it can't be read, if it can't


def read_game_settings(install: Path) -> GameSettingsFile:
    path = install / GAME_SETTINGS
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return GameSettingsFile(path, None, {}, "not created yet (the game writes it on first start)")
    except OSError as exc:
        return GameSettingsFile(path, None, {}, f"can't be read ({exc.strerror or exc})")
    try:
        text = raw.decode("utf-8-sig")
        return GameSettingsFile(path, text, parse_game_settings(text))
    except (UnicodeDecodeError, ValueError) as exc:
        return GameSettingsFile(path, None, {}, f"isn't a settings file the helper can read ({exc})")


def game_options_for(values: dict[str, str]) -> list[GameOption]:
    """Every known option, then the keys in the file this list doesn't know (under "Other")."""
    extra = [guess_game_option(k, v) for k, v in sorted(values.items())
             if k not in GAME_OPTION_COVERED and k not in GAME_SETTING_INTERNAL
             and k.split("/", 1)[0] not in GAME_SETTING_INTERNAL]
    return list(GAME_OPTIONS) + extra


def current_game_value(option: GameOption, values: dict[str, str]) -> str:
    """The option's value as the GUI and --game-settings show it (a combined choice's value string)."""
    if option.kind == "choice" and "=" in option.choices[0][0]:
        for stored, _ in option.choices:
            patch = game_choice_patch(option, stored)
            if all(values.get(k, game_default_of(k)).lower() == v.lower() for k, v in patch.items()):
                return stored
        return option.default
    if option.key in values:
        raw = values[option.key]
        try:
            return normalize_game_value(option, raw)
        except ValueError:
            return raw
    return option.default


def game_default_of(key: str) -> str:
    for option in GAME_OPTIONS:
        if option.key == key:
            return option.default if "=" not in option.default else game_choice_patch(option, option.default)[key]
        for part in (option.default.split(";") if "=" in option.default else ()):
            name, _, value = part.partition("=")
            if name == key:
                return value
    return ""


def game_value_label(option: GameOption, value: str) -> str:
    for stored, label in option.choices:
        if stored == value:
            return label
    if option.kind == "color":
        try:
            return f"#{int(value):06X}"
        except ValueError:
            return value
    return value


def game_setting_changes(values: dict[str, str], wanted: dict[str, str]) -> dict[str, str]:
    """settings.xml writes for wanted {option key: value}; ValueError on the first bad value.

    'default' as a value means the game's default. Values that are already set are left out.
    """
    options = {o.key: o for o in game_options_for(values)}
    writes: dict[str, str] = {}
    for key, value in wanted.items():
        option = options.get(key)
        if option is None:
            if key in GAME_SETTING_INTERNAL:
                raise ValueError(f"{key} belongs to the game and isn't changed here")
            close = difflib.get_close_matches(key, list(options), n=1)
            raise ValueError(f"unknown game setting {key!r}" + (f" (did you mean {close[0]}?)" if close else ""))
        target = option.default if str(value).strip().lower() == "default" else normalize_game_value(option, value)
        for name, text in game_choice_patch(option, target).items():
            if values.get(name) != text:
                writes[name] = text
    return writes


def write_game_settings(install: Path, wanted: dict[str, str]) -> tuple[int, str]:
    """Write wanted option values into settings.xml; return (number of values changed, message).

    The first change keeps the original as settings.xml.refragmented-orig.bak (the same backup
    --game-camera-speed makes). Raises ValueError for a bad value and OSError if it can't be written.
    Close the game first: it saves its settings when it exits.
    """
    current = read_game_settings(install)
    if current.text is None:
        raise ValueError(f"{current.path} {current.problem}")
    writes = game_setting_changes(current.values, wanted)
    if not writes:
        return 0, "Game settings: nothing to change."
    new_text = edit_game_settings_text(current.text, writes)
    parse_game_settings(new_text)  # never write a file the helper can't read back
    backup = current.path.with_name(current.path.name + ".refragmented-orig.bak")
    if not backup.exists():
        shutil.copy2(current.path, backup)
    atomic_write(current.path, new_text.encode("utf-8"))
    names = ", ".join(f"{k}={v}" for k, v in writes.items())
    return len(writes), f"Game settings: changed {names} in {current.path}."


def parse_game_setting_arg(text: str) -> tuple[str, str]:
    key, sep, value = text.partition("=")
    if not sep or not key.strip():
        raise argparse.ArgumentTypeError(f"use KEY=VALUE, such as aspect_mode=widescreen (got {text!r})")
    return key.strip(), value.strip()


def print_game_settings(install: Path) -> int:
    current = read_game_settings(install)
    print(f"Game settings: {current.path}")
    if current.text is None:
        print(f"  {current.problem}")
        return 1
    options = game_options_for(current.values)
    for page in GAME_SETTING_PAGES:
        rows = [o for o in options if o.page == page]
        if not rows:
            continue
        print(f"\n{page}:")
        for option in rows:
            value = current_game_value(option, current.values)
            shown = game_value_label(option, value)
            state = "" if value == option.default else f"   (default {game_value_label(option, option.default)})"
            missing = "" if any(k in current.values for k in game_choice_patch(option, value)) else "   [not in file]"
            print(f"  {option.key:<38} {shown}{state}{missing}")
    print("\nChange one with --set-game-setting KEY=VALUE (VALUE 'default' resets it), with the game closed.")
    return 0



# --- Game client version and server (Data/launcher.json) ---


@dataclass
class ClientInfo:
    client: Path | None
    recorded_version: str = ""      # what the official launcher installed (launcher.json public_version)
    recorded_sha256: str = ""
    file_version: str = ""          # what the client exe says about itself
    sha256: str = ""
    state: str = "unknown"          # current, changed, update-pending, missing, unknown
    endpoint: str = ""              # host:port of the public server; never printed
    problem: str = ""

    @property
    def version(self) -> str:
        return self.file_version or self.recorded_version


def _windows_relative(install: Path, value: str) -> Path | None:
    """A launcher.json path (Data\\Epitaph.exe) under install, or None if it would leave the folder."""
    parts = [p for p in re.split(r"[\\/]+", value.strip()) if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts) or re.match(r"^[A-Za-z]:$", parts[0]):
        return None
    return install.joinpath(*parts)


CLIENT_MAX_BYTES = 2 * 2 ** 30     # a client bigger than this isn't hashed
CLIENT_VERSION_TAIL = 16 * 2 ** 20  # the version resource sits in the last part of the program


def pe_file_version(data: bytes) -> str:
    """The FileVersion string of a Windows program's version resource, or ''."""
    key = "FileVersion".encode("utf-16-le") + b"\0\0"
    at = data.rfind(key)
    if at < 0:
        return ""
    at += len(key)
    while at + 1 < len(data) and data[at:at + 2] == b"\0\0":
        at += 2
    end = at
    while end + 1 < len(data) and data[end:end + 2] != b"\0\0" and end - at < 128:
        end += 2
    try:
        return data[at:end].decode("utf-16-le").strip()
    except UnicodeDecodeError:
        return ""


def client_info(install: Path, hash_client: bool = True) -> ClientInfo:
    """What the official launcher recorded about the game client, and whether the client on disk matches."""
    config = install / "Data" / "launcher.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except FileNotFoundError:
        game = next((install / "Data" / n for n in GAME_EXES if is_file(install / "Data" / n)), None)
        return ClientInfo(game, state="unknown" if game else "missing",
                          problem=f"{config} not found: run the official launcher once")
    except (OSError, ValueError) as exc:
        return ClientInfo(None, problem=f"{config} can't be read ({exc})")
    text = lambda k: data.get(k) if isinstance(data.get(k), str) else ""  # noqa: E731
    client = _windows_relative(install, text("public_client") or "Data/" + GAME_EXE)
    info = ClientInfo(client, text("public_version"), text("public_sha256").lower(), endpoint=text("public_endpoint"))
    if not info.endpoint:
        try:
            conn = (install / "Settings" / "connection.xml").read_text(encoding="utf-8", errors="replace")
            match = re.search(r"<server_address>\s*([^<\s]+)\s*</server_address>", conn)
            info.endpoint = match.group(1) if match else ""
        except OSError:
            pass
    if client is None:
        info.state, info.problem = "unknown", "launcher.json names a client outside the game folder"
        return info
    if not is_file(client):
        info.state, info.problem = "missing", f"{client} not found"
        return info
    if hash_client:
        try:
            if client.stat().st_size > CLIENT_MAX_BYTES:
                raise OSError(0, f"larger than {CLIENT_MAX_BYTES // 2 ** 20} MiB")
            digest, tail = hashlib.sha256(), b""
            with client.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
                    tail = (tail + chunk)[-CLIENT_VERSION_TAIL:]
        except OSError as exc:
            info.problem = f"{client} can't be read ({exc.strerror or exc})"
            return info
        info.sha256 = digest.hexdigest()
        info.file_version = pe_file_version(tail)
    if is_file(install / "Data" / ".grunty-public" / "transaction.json"):
        info.state = "update-pending"
    elif not hash_client or not info.recorded_sha256:
        info.state = "unknown"
    else:
        info.state = "current" if info.sha256 == info.recorded_sha256 else "changed"
    return info


CLIENT_STATE_TEXT = {
    "current": "matches what the official launcher installed",
    "changed": "differs from what the official launcher installed (start the official launcher to update or repair it)",
    "update-pending": "an update was interrupted; start the official launcher to finish it",
    "missing": "not found",
    "unknown": "can't be compared",
}


def split_endpoint(endpoint: str) -> tuple[str, int] | None:
    """host and port from 'host:port' or '[v6]:port', or None."""
    host, sep, port = endpoint.strip().rpartition(":")
    host = host.strip("[]")
    if not sep or not host or not port.isdigit() or not 1 <= int(port) <= 65535:
        return None
    return host, int(port)


def probe_server(endpoint: str, timeout: float = 3.0) -> bool | None:
    """True if the game server accepts a TCP connection, False if not, None if the address is unusable.

    A connection only shows the server is up: logins can still be closed (maintenance). The
    address itself is never printed.
    """
    parts = split_endpoint(endpoint)
    if parts is None:
        return None
    try:
        with socket.create_connection(parts, timeout=timeout):
            return True
    except OSError:
        return False


def print_game_status(install: Path, check_server: bool = True) -> int:
    info = client_info(install)
    print(f"Game folder: {install}")
    if info.client is None and info.state != "missing":
        print(f"Client: unknown ({info.problem})")
    else:
        detail = f" ({info.problem})" if info.problem else ""
        if info.state == "missing":
            print(f"Client: not installed{detail}")
        else:
            recorded = (f", launcher installed {info.recorded_version}"
                        if info.recorded_version and info.recorded_version != info.file_version else "")
            print(f"Client: {info.version or 'unknown version'}{recorded}: {CLIENT_STATE_TEXT[info.state]}{detail}")
    if not check_server:
        return 0
    if not info.endpoint:
        print("Server: unknown (no server in the game's launcher.json; run the official launcher once)")
        return 0
    up = probe_server(info.endpoint)
    if up is None:
        print("Server: unknown (the address in launcher.json isn't host:port)")
    elif up:
        print("Server: reachable (logins can still be closed, for example during maintenance)")
    else:
        print("Server: not answering (down, in maintenance, or your network blocks it)")
    return 0


# --- ChaosGate (optional): launcher, overlay and plugin host for the game ---
#
# ChaosGate (https://github.com/dotChaosGate/ChaosGate, MPL 2.0) is a Windows program that runs in the
# game's prefix. Its overlay brings the in-game plugin manager (Insert), HD texture packs (PNG, BC1
# and BC3 art), ultrawide, the CRT plugin and UI mods such as ItemIcons. The helper can't do any of
# that itself from Linux: it installs ChaosGate into the prefix, starts the game through it, and
# manages what ChaosGate keeps in files while the game is closed (its plugins, third-party plugin
# lists, local plugin and texture-pack zips, and overlay.ini). Everything else happens in game.

CHAOSGATE_EXES = ("ChaosGate.exe", "ChaosGate Launcher.exe")
CHAOSGATE_REPO = "dotChaosGate/ChaosGate"
CHAOSGATE_RELEASE_API = f"https://api.github.com/repos/{CHAOSGATE_REPO}/releases/latest"
CHAOSGATE_SUBDIR = Path("drive_c/ChaosGate")
LAUNCH_WITH = ("official", "chaosgate")
# Hosts a ChaosGate or .NET download may come from (redirects included), all over https.
DOWNLOAD_HOSTS = frozenset({"api.github.com", "github.com", "objects.githubusercontent.com", "raw.githubusercontent.com",
                            "release-assets.githubusercontent.com", "aka.ms", "builds.dotnet.microsoft.com",
                            "dotnetcli.blob.core.windows.net", "download.visualstudio.microsoft.com"})
DOTNET_RELEASES = "https://builds.dotnet.microsoft.com/dotnet/release-metadata/8.0/releases.json"
DOTNET_DESKTOP_FILE = "windowsdesktop-runtime-win-x64.exe"
# The same limits ChaosGate uses for plugin zips.
PLUGIN_ZIP_MAX = 32 * 1024 * 1024
PLUGIN_UNPACKED_MAX = 64 * 1024 * 1024
PLUGIN_FILES_MAX = 256
PLUGIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
THIRD_PARTY_REPOS_MAX = 10
# Official plugins the helper points out, with what they do.
KNOWN_PLUGINS = {
    "ItemIcons": "armour slot and weight (light, medium, heavy) on armour icons",
    "FragmentUltrawide": "ultrawide picture (Fragment Ultrawide by HaseoSora)",
    "Crt": "CRT filters: Basic scanlines, Lottes, Royale, Mega Bezel and your own presets",
}
OVERLAY_INI_OPTIONS = {
    # (section, key): (default, allowed values or None for a key code, help)
    ("overlay", "toggle_key"): ("0x2D", None, "Key that opens the plugin manager (a Windows key code; 0x2D is "
                                              "Insert). F7, F8 and F9 are kept for the helper."),
    ("texswap", "enabled"): ("1", ("0", "1"), "Texture swaps (HD texture packs, BC1/BC3 art) at game start."),
    ("texswap", "upload_memory"): ("auto", ("auto", "cached", "off"),
                                   "Where texture uploads are staged; 'auto' picks cached memory under Wine, "
                                   "where reading them was slow."),
    ("texswap", "log"): ("0", ("0", "1"), "Log texture keys (size and hash) for making texture packs."),
}


def chaosgate_exe(folder: Path) -> Path | None:
    return next((folder / n for n in CHAOSGATE_EXES if is_file(folder / n)), None)


def chaosgate_candidates(prefix: Path, saved: Path | None = None) -> list[Path]:
    places = [saved] if saved else []
    places += [prefix / CHAOSGATE_SUBDIR, prefix / "drive_c/Games/ChaosGate",
               prefix / "drive_c/Program Files/ChaosGate", Path.home() / "Games/ChaosGate"]
    return [p for p in places if p is not None]


def find_chaosgate(prefix: Path, saved: Path | None = None) -> Path | None:
    """The ChaosGate folder: the saved one, or one in the usual places, or None."""
    if saved is not None:
        return saved if chaosgate_exe(saved) else None
    return next((p for p in chaosgate_candidates(prefix) if chaosgate_exe(p)), None)


def chaosgate_home(folder: Path, prefix: Path | None = None) -> Path:
    """ChaosGate's data folder: <folder>/data when it exists or can be made, else AppData\\Local\\ChaosGate."""
    portable = folder / "data"
    if is_dir(portable) or os.access(folder, os.W_OK) or prefix is None:
        return portable
    for user in safe_listdir(prefix / "drive_c/users"):
        local = user / "AppData/Local/ChaosGate"
        if is_dir(local):
            return local
    return portable


def windows_path(prefix: Path, path: Path) -> str:
    """How a program inside the prefix sees path: C:\\... inside drive_c, Z:\\... for the rest of the disk."""
    try:
        relative = path.relative_to(prefix / "drive_c")
        return "C:\\" + "\\".join(relative.parts)
    except ValueError:
        return "Z:" + str(path).replace("/", "\\")


def dotnet_desktop_versions(prefix: Path) -> list[str]:
    """Installed .NET Desktop Runtime versions in the prefix (ChaosGate needs 8.x, 64-bit)."""
    shared = prefix / "drive_c/Program Files/dotnet/shared/Microsoft.WindowsDesktop.App"
    return sorted((p.name for p in safe_listdir(shared) if is_dir(p)), key=version_key)


def version_key(text: str) -> tuple:
    return tuple(int(n) if n.isdigit() else n for n in re.findall(r"\d+|[A-Za-z]+", text))


def has_dotnet8_desktop(prefix: Path) -> bool:
    return any(v.split(".")[0] == "8" for v in dotnet_desktop_versions(prefix))


def chaosgate_version(folder: Path) -> str:
    exe = chaosgate_exe(folder)
    if exe is None:
        return ""
    try:
        with open(exe, "rb") as handle:
            return pe_file_version(handle.read(64 * 1024 * 1024))
    except OSError:
        return ""


# ChaosGate's JSON files are read case-insensitively by .NET; keep whatever case a key already has.
def _ci_key(data: dict, name: str) -> str:
    return next((k for k in data if k.lower() == name.lower()), name)


def _ci_get(data: dict, name: str, default=None):
    return data.get(_ci_key(data, name), default)


def _read_json_object(path: Path) -> dict:
    """A JSON object file, {} when missing; ValueError when it exists but isn't one (never overwrite it then)."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError(f"{path} can't be read ({exc.strerror or exc})") from None
    # .NET writes these files and accepts comments and trailing commas; be as lenient on the usual ones.
    cleaned = re.sub(r",(\s*[}\]])", r"\1", re.sub(r"^\s*//.*$", "", text, flags=re.M))
    try:
        data = json.loads(cleaned)
    except ValueError as exc:
        raise ValueError(f"{path} isn't valid JSON ({exc})") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path} isn't a JSON object")
    return data


def _write_json_object(path: Path, data: dict) -> None:
    atomic_write_text(path, json.dumps(data, indent=2) + "\n")


def chaosgate_install_root(home: Path) -> str:
    try:
        value = _ci_get(_read_json_object(home / "launcher.json"), "InstallRoot", "")
    except ValueError:
        return ""
    return value if isinstance(value, str) else ""


def set_chaosgate_install_root(home: Path, install_win: str, force: bool = False) -> bool:
    """Point ChaosGate at the game folder (its Settings, Game folder) unless one is set; True if written."""
    path = home / "launcher.json"
    data = _read_json_object(path)
    key = _ci_key(data, "InstallRoot")
    current = data.get(key)
    if isinstance(current, str) and current.strip() and not force:
        return False
    if current == install_win:
        return False
    data[key] = install_win
    _write_json_object(path, data)
    return True


@dataclass
class ChaosPlugin:
    name: str                 # InternalName
    display: str
    version: str
    author: str
    description: str
    api_level: int
    clients: tuple[str, ...]
    folder: Path
    installed: bool           # in data/plugins (False: waiting in plugins-available)
    enabled: bool
    third_party: str = ""     # the list it came from, for plugins from a third-party list
    asks_ultrawide: bool = False
    asks_texture_swap: bool = False
    problem: str = ""
    listed: bool = False      # only in ChaosGate's official list: shown in game, not downloaded yet

    @property
    def source(self) -> str:
        if self.third_party:
            host = re.sub(r"^https://([^/]+).*$", r"\1", self.third_party)
            return f"third-party: {host}"
        if self.installed:
            return "installed"
        if self.listed:
            return "ChaosGate list (install in game)"
        return "local folder (unverified until installed in game)"


def read_plugin_manifest(folder: Path) -> dict:
    data = _read_json_object(folder / "plugin.json")
    if not data:
        raise ValueError(f"{folder / 'plugin.json'} is missing or empty")
    return data


def load_chaosgate_state(home: Path) -> dict:
    return _read_json_object(home / "plugins.json")


def _plugin_from(folder: Path, installed: bool, state: dict, origins: dict[str, str]) -> ChaosPlugin:
    try:
        m = read_plugin_manifest(folder)
    except ValueError as exc:
        return ChaosPlugin(folder.name, folder.name, "", "", "", 0, (), folder, installed, False, problem=str(exc))

    def text(name: str) -> str:
        value = _ci_get(m, name, "")
        return value.strip() if isinstance(value, str) else ""
    name = text("InternalName") or folder.name
    api = _ci_get(m, "ApiLevel", 0)
    clients = _ci_get(m, "Clients", []) or []
    lists = {k: {str(x).lower() for x in (_ci_get(state, k, []) or []) if isinstance(x, str)}
             for k in ("Enabled", "Ultrawide", "TextureSwap")}
    return ChaosPlugin(
        name=name, display=text("Name") or name, version=text("Version"), author=text("Author"),
        description=text("Description"), api_level=api if isinstance(api, int) else 0,
        clients=tuple(str(c) for c in clients if isinstance(c, str)) if isinstance(clients, list) else (),
        folder=folder, installed=installed, enabled=installed and name.lower() in lists["Enabled"],
        third_party=origins.get(name.lower(), ""), asks_ultrawide=name.lower() in lists["Ultrawide"],
        asks_texture_swap=name.lower() in lists["TextureSwap"])


def listed_chaosgate_plugins(home: Path, state: dict) -> list[ChaosPlugin]:
    """The official plugins ChaosGate's plugin manager offers, from the list it last downloaded (plugin-list.json,
    and plugin-list-testing.json for testing-only plugins when testing versions are on). Display only: ChaosGate
    checks the list's signature itself before it installs anything."""
    found: dict[str, ChaosPlugin] = {}
    testing = _ci_get(state, "Testing", False) is True
    for name in ("plugin-list.json",) + (("plugin-list-testing.json",) if testing else ()):
        try:
            entries = _ci_get(_read_json_object(home / name), "Plugins", []) or []
        except ValueError:
            continue
        if not isinstance(entries, list):
            continue
        for m in entries[:500]:
            if not isinstance(m, dict):
                continue

            def text(key: str, limit: int = 200) -> str:
                value = _ci_get(m, key, "")
                return value.strip()[:limit] if isinstance(value, str) else ""
            internal = text("InternalName", 64)
            if not PLUGIN_NAME.fullmatch(internal) or internal.lower() in found:
                continue
            api = _ci_get(m, "ApiLevel", 0)
            clients = _ci_get(m, "Clients", []) or []
            found[internal.lower()] = ChaosPlugin(
                name=internal, display=text("Name", 64) or internal, version=text("Version", 32),
                author=text("Author", 64), description=text("Description", 400),
                api_level=api if isinstance(api, int) else 0,
                clients=tuple(str(c) for c in clients if isinstance(c, str)) if isinstance(clients, list) else (),
                folder=home, installed=False, enabled=False, listed=True)
    return list(found.values())


def list_chaosgate_plugins(folder: Path, home: Path) -> list[ChaosPlugin]:
    """Installed plugins (data/plugins), then plugins waiting in plugins-available, then the rest of ChaosGate's
    official list, each only once."""
    try:
        state = load_chaosgate_state(home)
    except ValueError:
        state = {}
    origins: dict[str, str] = {}
    for path in safe_listdir(home / "plugin-origins-third-party"):
        try:
            data = _read_json_object(path) if path.suffix == ".json" else {}
        except ValueError:
            continue
        name, url = _ci_get(data, "InternalName", ""), _ci_get(data, "RepoUrl", "")
        if isinstance(name, str) and isinstance(url, str) and name:
            origins[name.lower()] = url
    plugins = [_plugin_from(p, True, state, origins) for p in safe_listdir(home / "plugins") if is_dir(p)]
    seen = {p.name.lower() for p in plugins}
    for p in safe_listdir(folder / "plugins-available"):
        if is_dir(p):
            plugin = _plugin_from(p, False, state, origins)
            if plugin.name.lower() not in seen:
                plugins.append(plugin)
                seen.add(plugin.name.lower())
    plugins += [p for p in listed_chaosgate_plugins(home, state) if p.name.lower() not in seen]
    return sorted(plugins, key=lambda p: (not p.installed, p.listed, p.display.lower()))


def set_chaosgate_plugin_enabled(home: Path, name: str, enabled: bool) -> bool:
    """Switch an installed plugin on or off for the next game start (plugins.json Enabled); True if changed."""
    installed = {p.name.lower(): p.name for p in safe_listdir(home / "plugins") if is_dir(p)}
    if name.lower() not in installed:
        raise ValueError(f"{name} isn't installed (install it in game from the plugin manager, Insert)")
    name = installed[name.lower()]
    state = load_chaosgate_state(home)
    key = _ci_key(state, "Enabled")
    current = [x for x in (state.get(key) or []) if isinstance(x, str)]
    has = any(x.lower() == name.lower() for x in current)
    if has == enabled:
        return False
    state[key] = current + [name] if enabled else [x for x in current if x.lower() != name.lower()]
    _write_json_object(home / "plugins.json", state)
    return True


def normalize_repo_url(url: str) -> str:
    """A third-party plugin list address as ChaosGate stores it; ValueError with ChaosGate's reason."""
    text = url.strip()
    if not text or len(text) > 400:
        raise ValueError("Not a valid address.")
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme.lower() != "https":
        raise ValueError("Only https:// addresses can be added.")
    host = (parsed.hostname or "").lower()
    if not host or parsed.port is not None or parsed.username or parsed.password or "@" in parsed.netloc:
        raise ValueError("Use an https:// address without a port or user name.")
    if host.endswith("."):
        raise ValueError("Remove the dot at the end of the host name.")
    first = next((part for part in parsed.path.split("/") if part), "")
    if host == "dotchaosgate.github.io" or (
            host in ("github.com", "www.github.com", "raw.githubusercontent.com")
            and ("%" in first or first.lower() == "dotchaosgate")):
        raise ValueError("This address belongs to ChaosGate.")
    return urllib.parse.urlunsplit(("https", host, parsed.path or "/", parsed.query, ""))


def chaosgate_repos(home: Path) -> list[str]:
    try:
        repos = _ci_get(load_chaosgate_state(home), "Repos", []) or []
    except ValueError:
        return []
    return [r for r in repos if isinstance(r, str)]


def add_chaosgate_repo(home: Path, url: str) -> str:
    address = normalize_repo_url(url)
    state = load_chaosgate_state(home)
    key = _ci_key(state, "Repos")
    repos = [r for r in (state.get(key) or []) if isinstance(r, str)]
    if address in repos:
        return address
    if len(repos) >= THIRD_PARTY_REPOS_MAX:
        raise ValueError(f"ChaosGate keeps at most {THIRD_PARTY_REPOS_MAX} third-party lists; remove one first.")
    state[key] = repos + [address]
    _write_json_object(home / "plugins.json", state)
    return address


def remove_chaosgate_repo(home: Path, url: str) -> bool:
    state = load_chaosgate_state(home)
    key = _ci_key(state, "Repos")
    repos = [r for r in (state.get(key) or []) if isinstance(r, str)]
    try:
        address = normalize_repo_url(url)
    except ValueError:
        address = url.strip()
    kept = [r for r in repos if r != address and r != url.strip()]
    if kept == repos:
        return False
    state[key] = kept
    _write_json_object(home / "plugins.json", state)
    return True


# overlay.ini is a Windows INI file (GetPrivateProfileString): sections and keys match case-insensitively.
_INI_SECTION = re.compile(r"^\s*\[([^\]]*)\]\s*$")


def ini_value(path: Path, section: str, key: str) -> str | None:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    current = None
    for line in lines:
        match = _INI_SECTION.match(line)
        if match:
            current = match.group(1).strip().lower()
        elif current == section.lower() and "=" in line and not line.lstrip().startswith((";", "#")):
            name, _, value = line.partition("=")
            if name.strip().lower() == key.lower():
                return value.strip()
    return None


def set_ini_value(path: Path, section: str, key: str, value: str | None) -> None:
    """Set (or with None remove) one key, keeping every other line as it is."""
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")  # bytes: keeps Windows line endings
    except FileNotFoundError:
        text = ""
    newline = "\r\n" if "\r\n" in text or not text else "\n"
    lines = text.splitlines()
    current, section_end, found = None, None, None
    for i, line in enumerate(lines):
        match = _INI_SECTION.match(line)
        if match:
            if current == section.lower():
                section_end = i
            current = match.group(1).strip().lower()
            continue
        if current == section.lower():
            section_end = i + 1
            if "=" in line and line.partition("=")[0].strip().lower() == key.lower() and found is None:
                found = i
    if found is not None:
        if value is None:
            del lines[found]
        else:
            lines[found] = f"{lines[found].partition('=')[0].rstrip()}={value}"
    elif value is not None:
        if section_end is None and current == section.lower():
            section_end = len(lines)
        if section_end is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines += [f"[{section}]", f"{key}={value}"]
        else:
            lines.insert(section_end, f"{key}={value}")
    atomic_write_text(path, newline.join(lines) + (newline if lines else ""))


def overlay_ini_settings(home: Path) -> dict[tuple[str, str], str]:
    path = home / "overlay.ini"
    return {k: (ini_value(path, *k) or default) for k, (default, _a, _h) in OVERLAY_INI_OPTIONS.items()}


def set_overlay_ini(home: Path, section: str, key: str, value: str) -> None:
    spec = OVERLAY_INI_OPTIONS.get((section, key))
    if spec is None:
        raise ValueError(f"[{section}] {key} isn't one of the overlay settings the helper changes")
    default, allowed, _help = spec
    value = value.strip()
    if allowed is None:
        value = f"0x{parse_overlay_key(value):02X}"
    elif allowed == ("0", "1") and value.lower() in ("on", "true", "yes", "off", "false", "no"):
        value = "1" if value.lower() in ("on", "true", "yes") else "0"
    if allowed is not None and value not in allowed:
        raise ValueError(f"{key}: use one of {', '.join(allowed)}")
    set_ini_value(home / "overlay.ini", section, key, None if value == default else value)


def chaosgate_ultrawide(home: Path) -> bool:
    """ChaosGate turns ultrawide on at the next start ([ultrawide] enabled=1, set while a plugin asks)."""
    return (ini_value(home / "overlay.ini", "ultrawide", "enabled") or "") == "1"


# ---- Xero's ChaosGate mods (UI Suite, HUD Layout Editor, Virtual Hitboxes, Smooth Fields) and the Core Pack ----------
# The mods are installed and updated in game (Insert) from XERO_MODS_REPO's lists; the helper links to their settings
# and readmes, backs their settings up, resets them, and opens their on-screen editors: it writes
# data/pluginConfigs/<Mod>/companion-command.json, which a running mod reads within a second and deletes (nothing is
# typed into the game). The Core Pack swaps two ChaosGate files the way the pack's own install-core.sh does: only over
# the exact files it was built for, with the originals kept in <ChaosGate>/data/core-pack/backup-<version>.
XERO_MODS_REPO = "XeroOmega/ChaosGateMods-repo"
XERO_MODS_RAW = f"https://raw.githubusercontent.com/{XERO_MODS_REPO}/main/"
XERO_MODS_LISTS = (XERO_MODS_RAW + "repo.json", XERO_MODS_RAW + "repo-core.json")
CORE_PACK_INDEX = XERO_MODS_RAW + "core/index.json"
CORE_PACK_ZIP_MAX = 32 * 1024 * 1024
CORE_PACK_FILES = ("overlay/chaosgate_overlay.dll", "framework/ChaosGate.Framework.dll")
COMPANION_COMMAND_FILE = "companion-command.json"
MOD_ACTIONS = ("settings", "docs", "backup", "reset", "editor", "editor-open", "editor-close")
MOD_COMMANDS = ("ToggleEditor", "OpenEditor", "CloseEditor", "ResetLayout")


@dataclass(frozen=True)
class XeroMod:
    name: str
    display: str
    # The on-screen editor's key, or "" when the mod has none.
    editor: str
    # The mod reads companion-command.json (open/close its editor, reset while the game runs).
    commands: bool
    needs_core: bool
    # Settings kept in overlay.ini instead of pluginConfigs: (section, keys).
    ini: tuple[str, tuple[str, ...]] | None = None
    # The plugin it runs inside now (merged into another mod), or "" for a plugin of its own. Its settings folder and
    # commands stay its own; installed and on follow that plugin.
    host: str = ""

    @property
    def docs(self) -> str:
        return f"https://github.com/{XERO_MODS_REPO}/blob/main/docs/{self.name}/README.md"


XERO_MODS = {m.name.lower(): m for m in (
    XeroMod("UiSuite", "UI Suite", "", False, False),
    XeroMod("HudEditor", "HUD Layout Editor", "Ctrl+F7", True, True),
    # Part of the HUD Layout Editor from 1.7.3 (the separate plugin is retired).
    XeroMod("VirtualHitboxes", "Virtual Hitboxes", "Ctrl+F6", True, True, host="HudEditor"),
    XeroMod("SmoothFields", "Smooth Fields", "", False, True, ("smoothfields", ("softness", "taps"))),
    XeroMod("MouseLook", "Mouse Look & Buttons", "", False, False),
)}


def xero_mod(name: str) -> XeroMod:
    mod = XERO_MODS.get(name.strip().lower())
    if mod is None:
        raise ValueError(f"{name}: not one of {', '.join(m.name for m in XERO_MODS.values())}")
    return mod


def mod_config_dir(home: Path, mod: XeroMod) -> Path:
    return home / "pluginConfigs" / mod.name


def chaosgate_running() -> bool:
    """True while ChaosGate (its launcher or the game through it) runs."""
    names = {n.lower() for n in CHAOSGATE_EXES}
    return any(any(_win_basename(arg) in names for arg in _proc_cmdline(entry)) for entry in _own_processes())


def send_mod_command(home: Path, mod: XeroMod, command: str) -> Path:
    """Leave a command for a running mod (it acts within a second and deletes the file, or ignores it after 30 s)."""
    if not mod.commands:
        raise ValueError(f"{mod.display} takes no commands from the helper")
    if command not in MOD_COMMANDS:
        raise ValueError(f"{command}: use one of {', '.join(MOD_COMMANDS)}")
    folder = mod_config_dir(home, mod)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / COMPANION_COMMAND_FILE
    atomic_write_text(path, json.dumps({"Command": command, "Issued": int(time.time() * 1000),
                                        "Nonce": binascii.hexlify(os.urandom(6)).decode()}) + "\n")
    return path


def backup_mod_settings(home: Path, mod: XeroMod) -> Path:
    """A zip of the mod's settings (and its overlay.ini keys) in data/companion-backups; returns its path."""
    folder = mod_config_dir(home, mod)
    files = [p for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()
             and p.name != COMPANION_COMMAND_FILE] if is_dir(folder) else []
    ini_lines = []
    if mod.ini:
        section, keys = mod.ini
        for key in keys:
            value = ini_value(home / "overlay.ini", section, key)
            if value is not None:
                ini_lines.append(f"{key}={value}")
    if not files and not ini_lines:
        raise ValueError(f"{mod.display} has no settings saved yet")
    out_dir = home / "companion-backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{mod.name}-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for p in files:
            archive.write(p, f"{mod.name}/{p.relative_to(folder).as_posix()}")
        if ini_lines:
            archive.writestr("overlay.ini.txt", f"[{mod.ini[0]}]\n" + "\n".join(ini_lines) + "\n")
    return out


def reset_mod_settings(home: Path, mod: XeroMod, running: bool) -> str:
    """Back the settings up, then put the mod back to its defaults. While the game runs only a mod that takes
    commands can be reset (it does it itself, after its own copy); otherwise the game must be closed, because a mod
    writes its settings again when the game exits."""
    if running:
        if not mod.commands:
            raise ValueError(f"close the game first: {mod.display} saves its settings again when the game exits")
        send_mod_command(home, mod, "ResetLayout")
        return f"{mod.display} resets its layout now (it keeps a copy of its settings beside them)."
    backup = backup_mod_settings(home, mod)
    folder = mod_config_dir(home, mod)
    removed = 0
    if is_dir(folder):
        for p in list(folder.iterdir()):
            if p.is_file() and not p.is_symlink() and p.suffix.lower() == ".json":
                p.unlink()
                removed += 1
    if mod.ini:
        section, keys = mod.ini
        for key in keys:
            set_ini_value(home / "overlay.ini", section, key, None)
    return f"{mod.display}: settings back to defaults ({removed} file(s)). Backup: {backup}"


@dataclass(frozen=True)
class ModState:
    mod: XeroMod
    installed: bool
    enabled: bool
    version: str
    config: Path


def xero_mod_states(folder: Path, home: Path) -> list[ModState]:
    plugins = {p.name.lower(): p for p in list_chaosgate_plugins(folder, home)}
    out = []
    for mod in XERO_MODS.values():
        p = plugins.get((mod.host or mod.name).lower())
        out.append(ModState(mod, bool(p and p.installed), bool(p and p.enabled), p.version if p else "",
                            mod_config_dir(home, mod)))
    return out


@dataclass(frozen=True)
class CorePack:
    version: str
    chaosgate: str
    path: str
    sha256: str
    # (path with /, vanilla sha256, patched sha256)
    files: tuple[tuple[str, str, str], ...]


def parse_core_index(data: dict) -> list[CorePack]:
    packs = []
    for entry in (data.get("Packs") or [])[:50]:
        if not isinstance(entry, dict):
            continue
        rows = []
        for f in entry.get("Files") or []:
            if isinstance(f, dict) and all(isinstance(f.get(k), str) for k in ("Path", "Vanilla", "Patched")):
                rows.append((f["Path"].replace("\\", "/"), f["Vanilla"].lower(), f["Patched"].lower()))
        path = entry.get("Path")
        if (rows and isinstance(path, str) and re.fullmatch(r"core/[0-9.]+/[A-Za-z0-9._-]+\.zip", path)
                and sorted(r[0] for r in rows) == sorted(CORE_PACK_FILES)):
            packs.append(CorePack(str(entry.get("CorePack", "")), str(entry.get("ChaosGateVersion", "")), path,
                                  str(entry.get("Sha256", "")).lower(), tuple(rows)))
    return packs


def core_pack_index(fetch=None) -> list[CorePack]:
    fetch = fetch or download
    try:
        data = json.loads(fetch(CORE_PACK_INDEX, 1024 * 1024))
    except ValueError:
        raise ToolError("the Core Pack list (core/index.json) isn't valid JSON") from None
    if not isinstance(data, dict):
        raise ToolError("the Core Pack list (core/index.json) isn't a JSON object")
    return parse_core_index(data)


def _sha_or_empty(path: Path) -> str:
    return file_digest(path, "sha256") if is_file(path) else ""


def core_pack_state(folder: Path, packs: list[CorePack]) -> tuple[str, CorePack | None]:
    """("installed", pack) when this pack's files are in, ("vanilla", pack) when the original files it is built for
    are in, ("unknown", None) otherwise (another ChaosGate version, or files changed by something else)."""
    now = {f: _sha_or_empty(folder / f) for f in CORE_PACK_FILES}
    for pack in packs:
        if all(now[p] == patched for p, _v, patched in pack.files):
            return "installed", pack
    for pack in packs:
        if all(now[p] == vanilla for p, vanilla, _p in pack.files):
            return "vanilla", pack
    return "unknown", None


def _read_pack_zip(zip_path: Path) -> tuple[zipfile.ZipFile, str, CorePack]:
    """The pack zip, its top folder and the pack described by its core-files.tsv."""
    try:
        archive = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ToolError(f"{zip_path} isn't a usable zip ({exc})") from None
    try:
        members = check_zip(archive, 200, 64 * 1024 * 1024)
    except ValueError as exc:
        archive.close()
        raise ToolError(f"refusing the Core Pack zip: {exc}") from None
    top = _common_top(members)
    try:
        tsv = archive.read(top + "core-files.tsv").decode("utf-8")
    except KeyError:
        archive.close()
        raise ToolError("the zip has no core-files.tsv; is it a ChaosGate Mods Core Pack?") from None
    fields = [line.split("\t") for line in tsv.splitlines() if line.strip()]
    info = {f[0]: f[1] for f in fields if len(f) == 2}
    rows = tuple((f[1], f[2].lower(), f[3].lower()) for f in fields if len(f) == 4 and f[0] == "file")
    if sorted(r[0] for r in rows) != sorted(CORE_PACK_FILES) or not info.get("chaosgate"):
        archive.close()
        raise ToolError("the zip's core-files.tsv is missing or damaged; download the pack again")
    return archive, top, CorePack(info.get("corepack", ""), info["chaosgate"], "", "", rows)


def _core_backup(folder: Path, pack: CorePack) -> Path:
    return folder / "data" / "core-pack" / f"backup-{pack.chaosgate}"


def install_core_pack(folder: Path, zip_path: Path | None = None, fetch=None) -> str:
    """Swap the Core Pack's two files in (and its plugins into plugins-available), as install-core.sh does.
    Without zip_path, the pack for the files installed now is downloaded from XERO_MODS_REPO and checked against the
    SHA-256 in its list."""
    fetch = fetch or download
    work = Path(tempfile.mkdtemp(prefix="corepack-"))
    try:
        if zip_path is None:
            state, pack = core_pack_state(folder, core_pack_index(fetch))
            if state == "installed":
                return f"Core Pack {pack.version} for ChaosGate {pack.chaosgate} is already installed."
            if pack is None:
                raise ToolError(f"there's no Core Pack for ChaosGate {chaosgate_version(folder) or 'of this version'} "
                                "(or its files were changed by something else). Nothing was changed.")
            if not re.fullmatch(r"[0-9a-f]{64}", pack.sha256):
                raise ToolError("the Core Pack list gives no SHA-256 for that pack; nothing was changed")
            zip_path = work / "core-pack.zip"
            print(f"Downloading Core Pack {pack.version} for ChaosGate {pack.chaosgate}...", flush=True)
            fetch(XERO_MODS_RAW + pack.path, CORE_PACK_ZIP_MAX, zip_path)
            if file_digest(zip_path, "sha256") != pack.sha256:
                raise ToolError("the downloaded Core Pack doesn't match its SHA-256; nothing was changed")
        archive, top, pack = _read_pack_zip(zip_path)
        with archive:
            now = {f: _sha_or_empty(folder / f) for f in CORE_PACK_FILES}
            if all(now[p] == patched for p, _v, patched in pack.files):
                return f"Core Pack {pack.version} is already installed."
            if not all(now[p] == vanilla for p, vanilla, _p in pack.files):
                raise ToolError(f"this pack is for ChaosGate {pack.chaosgate} and your core files don't match it. If "
                                "ChaosGate updated, get the Core Pack built for your version. Nothing was changed.")
            data = {}
            for p, _v, patched in pack.files:
                try:
                    blob = archive.read(f"{top}files/{p}")
                except KeyError:
                    raise ToolError(f"{p} is missing from the pack; download it again") from None
                if hashlib.sha256(blob).hexdigest() != patched:
                    raise ToolError(f"{p} in this pack is damaged; download it again. Nothing was changed.")
                data[p] = blob
            backup = _core_backup(folder, pack)
            for p, vanilla, _patched in pack.files:
                dest = backup / p
                if _sha_or_empty(dest) != vanilla:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(folder / p, dest)
                if _sha_or_empty(dest) != vanilla:
                    raise ToolError(f"the backup of {p} could not be written; nothing was changed")
            done = []
            for p, _vanilla, patched in pack.files:
                try:
                    atomic_write(folder / p, data[p])
                    ok = _sha_or_empty(folder / p) == patched
                except OSError:
                    ok = False
                if not ok:
                    for d in done + [p]:
                        with contextlib.suppress(OSError):
                            shutil.copyfile(backup / d, folder / d)
                    raise ToolError(f"{p} did not copy correctly; the original files were put back")
                done.append(p)
            shipped = []
            prefix = top + "plugins-available/"
            for member in archive.infolist():
                if member.is_dir() or not member.filename.startswith(prefix):
                    continue
                rel = member.filename[len(prefix):]
                parts = rel.split("/")
                if len(parts) != 2 or not PLUGIN_NAME.fullmatch(parts[0]) or not parts[1]:
                    continue  # only <Plugin>/<file>, as the pack ships them
                dest = folder / "plugins-available" / parts[0] / parts[1]
                dest.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(dest, archive.read(member))
                if parts[0] not in shipped:
                    shipped.append(parts[0])
        return (f"Core Pack {pack.version} for ChaosGate {pack.chaosgate} installed; the originals are in {backup}. "
                + (f"In game, press Insert, open All plugins and install {', '.join(shipped)} (or update them from "
                   "repo-core.json). " if shipped else "")
                + "Restart the game once so the HUD layout and Smooth Fields hooks go in.")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def uninstall_core_pack(folder: Path, packs: list[CorePack]) -> str:
    """Put the original files back from the backup, only over this pack's own files."""
    state, pack = core_pack_state(folder, packs)
    if state == "vanilla":
        return "The original ChaosGate files are already in place."
    if state != "installed" or pack is None:
        raise ToolError("the core files are not a Core Pack's, so they are left alone. Reinstalling ChaosGate also "
                        "restores them.")
    backup = _core_backup(folder, pack)
    for p, vanilla, _patched in pack.files:
        if _sha_or_empty(backup / p) != vanilla:
            raise ToolError(f"the backup in {backup} is missing or changed; reinstall the official ChaosGate "
                            f"{pack.chaosgate}. Nothing was changed.")
    for p, vanilla, _patched in pack.files:
        shutil.copyfile(backup / p, folder / p)
        if _sha_or_empty(folder / p) != vanilla:
            raise ToolError(f"restoring {p} failed; the backup is still in {backup}")
    return f"Done: the original ChaosGate {pack.chaosgate} files are back."


def xero_mods_report(folder: Path, home: Path, packs: list[CorePack] | None) -> list[str]:
    """Lines for --mods and the window: each mod, the Core Pack, and the overlay switches ChaosGate keeps."""
    lines = []
    for s in xero_mod_states(folder, home):
        state = ("on" if s.enabled else "off") if s.installed else "not installed"
        extra = [x for x, on in ((f"editor {s.mod.editor}", bool(s.mod.editor)),
                                 ("needs the Core Pack", s.mod.needs_core)) if on]
        lines.append(f"{s.mod.display} {s.version}".rstrip() + f": {state}" + (f" ({', '.join(extra)})" if extra else ""))
    if packs is None:
        lines.append("Core Pack: unknown (the list couldn't be fetched)")
    else:
        state, pack = core_pack_state(folder, packs)
        lines.append({"installed": f"Core Pack: {pack.version} for ChaosGate {pack.chaosgate} installed" if pack else "",
                      "vanilla": f"Core Pack: not installed ({pack.version} for this ChaosGate {pack.chaosgate} is "
                                 "available)" if pack else "",
                      "unknown": "Core Pack: none for this ChaosGate version (or its files were changed)"}[state])
    ini = home / "overlay.ini"
    for section, what in (("hudlayout", "HUD layout"), ("smoothfields", "Smooth Fields")):
        on = (ini_value(ini, section, "enabled") or "") == "1"
        lines.append(f"overlay.ini [{section}] enabled={1 if on else 0} ({what} {'on' if on else 'off'} at the next "
                     "game start; ChaosGate sets it while a plugin asks)")
    return lines


def _zip_member_problem(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", name) or "\\" in name:
        return f"{name}: absolute or Windows-style path"
    if any(part == ".." for part in name.split("/")):
        return f"{name}: leaves the folder"
    if stat.S_ISLNK(info.external_attr >> 16):
        return f"{name}: a link"
    return ""


def check_zip(archive: zipfile.ZipFile, max_files: int, max_unpacked: int) -> list[zipfile.ZipInfo]:
    """The zip's members once they pass the safety checks; ValueError otherwise."""
    members = archive.infolist()
    if len(members) > max_files:
        raise ValueError(f"has {len(members)} entries (at most {max_files})")
    if sum(m.file_size for m in members) > max_unpacked:
        raise ValueError(f"unpacks to more than {max_unpacked // (1024 * 1024)} MB")
    for member in members:
        problem = _zip_member_problem(member)
        if problem:
            raise ValueError(problem)
    return members


def extract_zip(archive: zipfile.ZipFile, members: list[zipfile.ZipInfo], target: Path, strip: str = "") -> None:
    """Extract checked members under target, dropping the leading folder strip ('Name/')."""
    root = target.resolve()
    for member in members:
        name = member.filename[len(strip):] if strip and member.filename.startswith(strip) else member.filename
        if not name or name.endswith("/"):
            if name:
                (target / name).mkdir(parents=True, exist_ok=True)
            continue
        dest = (target / name)
        if not dest.resolve().is_relative_to(root):
            raise ValueError(f"{member.filename}: leaves the folder")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)


def _common_top(members: list[zipfile.ZipInfo]) -> str:
    tops = {m.filename.split("/", 1)[0] for m in members}
    if len(tops) == 1 and all("/" in m.filename for m in members):
        return tops.pop() + "/"
    return ""


# Files of ChaosGate itself that some plugin packages ship patched copies of. The helper never
# replaces them: a ChaosGate update would undo it, and a wrong copy stops the overlay from loading.
CHAOSGATE_CORE_DIRS = ("overlay", "framework", "bridge", "dx12", "wine")


@dataclass
class PluginPackage:
    installed: list[tuple[str, Path]]
    core_files: list[str]      # ChaosGate core files in the package that were left out
    checked_sums: bool         # the package's SHA256SUMS matched


def _package_sums(archive: zipfile.ZipFile, names: dict[str, zipfile.ZipInfo], strip: str) -> dict[str, str]:
    """name -> sha256 from a SHA256SUMS(.txt) at the package's top, if it has one."""
    for candidate in ("SHA256SUMS.txt", "SHA256SUMS", "sha256sums.txt"):
        member = names.get(candidate)
        if member is None:
            continue
        sums: dict[str, str] = {}
        for line in archive.read(member).decode("utf-8-sig", errors="replace").splitlines():
            match = re.fullmatch(r"\s*([0-9a-fA-F]{64})\s+\*?(.+?)\s*", line)
            if match:
                sums[match.group(2).replace("\\", "/").removeprefix("./")] = match.group(1).lower()
        return sums
    return {}


def install_plugin_package(zip_path: Path, folder: Path, replace: bool = False) -> PluginPackage:
    """Unpack the plugins in a ChaosGate plugin or texture-pack zip into plugins-available.

    Accepted layouts: plugin.json at the top (or in one top folder), or a release package with
    plugins-available/<Name>/plugin.json (again optionally in one top folder), which may hold several
    plugins. Like ChaosGate, at most 32 MB, 256 files, 64 MB unpacked, and no links or paths leaving
    the folder. A SHA256SUMS file in the package is checked first, and nothing is unpacked if a file
    doesn't match. ChaosGate core files in a package (overlay/, framework/...) are never copied.
    ChaosGate then lists the plugins under All plugins, where they install with an UNVERIFIED badge.
    """
    if zip_path.stat().st_size > PLUGIN_ZIP_MAX:
        raise ValueError(f"{zip_path.name} is larger than {PLUGIN_ZIP_MAX // (1024 * 1024)} MB")
    try:
        archive = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile:
        raise ValueError(f"{zip_path.name} isn't a zip file") from None
    with archive:
        members = check_zip(archive, PLUGIN_FILES_MAX, PLUGIN_UNPACKED_MAX)
        strip = _common_top(members)
        files = {m.filename[len(strip):]: m for m in members if not m.filename.endswith("/")}
        # Where the plugins are: the top itself, or each plugins-available/<Name>/.
        roots = [""] if "plugin.json" in files else sorted(
            {n.rsplit("/", 1)[0] + "/" for n in files
             if re.fullmatch(r"plugins-available/[^/]+/plugin\.json", n, re.IGNORECASE)})
        if not roots:
            raise ValueError(f"{zip_path.name} has no plugin.json at the top or in plugins-available/<Name>/ "
                             "(a source-code package has to be built first)")
        sums = _package_sums(archive, files, strip)
        for name, expected in sums.items():
            member = files.get(name)
            if member is None:
                raise ValueError(f"its SHA256SUMS lists {name}, which isn't in the zip")
            digest = hashlib.sha256()
            with archive.open(member) as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError(f"{name} doesn't match the package's SHA256SUMS; nothing was unpacked")
        core = sorted(n for n in files if n.split("/", 1)[0].lower() in CHAOSGATE_CORE_DIRS)
        plans: list[tuple[str, str, list[zipfile.ZipInfo]]] = []
        for root in roots:
            try:
                manifest = json.loads(archive.read(files[root + "plugin.json"]).decode("utf-8-sig"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise ValueError(f"{root}plugin.json isn't valid JSON ({exc})") from None
            if not isinstance(manifest, dict):
                raise ValueError(f"{root}plugin.json isn't a JSON object")
            name = _ci_get(manifest, "InternalName", "")
            if not isinstance(name, str) or not PLUGIN_NAME.fullmatch(name):
                raise ValueError(f"{root}plugin.json has no usable InternalName (letters, digits, '.', '_' and '-')")
            assembly = _ci_get(manifest, "Assembly", "")
            if not isinstance(assembly, str) or not assembly or root + assembly not in files:
                raise ValueError(f"{root}plugin.json names the program {assembly!r}, which isn't in the zip")
            if root:
                chosen = [m for n, m in files.items() if n.startswith(root)]
            else:  # a plain plugin zip: everything except package notes and ChaosGate core files
                chosen = [m for n, m in files.items() if n not in core]
            if any(name.lower() == other.lower() for other, _r, _m in plans):
                raise ValueError(f"the zip has {name} twice")
            plans.append((name, strip + root, chosen))
        available = folder / "plugins-available"
        for name, _root, _chosen in plans:
            dest = available / name
            if dest.exists() and not replace:
                raise FileExistsError(f"{dest} already exists (replace it to update)")
        available.mkdir(parents=True, exist_ok=True)
        installed: list[tuple[str, Path]] = []
        for name, root, chosen in plans:
            dest = available / name
            staging = Path(tempfile.mkdtemp(prefix=f".{name}.", dir=available))
            try:
                extract_zip(archive, chosen, staging, root)
                if dest.exists():
                    shutil.rmtree(dest)
                os.replace(staging, dest)
            except BaseException:
                shutil.rmtree(staging, ignore_errors=True)
                raise
            installed.append((name, dest))
    return PluginPackage(installed, core, bool(sums))


def install_plugin_zip(zip_path: Path, folder: Path, replace: bool = False) -> tuple[str, Path]:
    """The first plugin of install_plugin_package, for callers that add one plugin."""
    return install_plugin_package(zip_path, folder, replace).installed[0]


# --- Downloads (ChaosGate and the .NET Desktop Runtime) ---


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_download_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or (parts.hostname or "").lower() not in DOWNLOAD_HOSTS or parts.port:
        raise ToolError(f"refusing to download from {parts.scheme}://{parts.hostname}: not one of the expected "
                        "https hosts")


def download(url: str, limit: int, dest: Path | None = None, accept: str = "*/*") -> bytes:
    """GET an https URL from the expected hosts, at most limit bytes; to dest when given (returns b'')."""
    check_download_url(url)
    opener = urllib.request.build_opener(_HttpsOnly)
    request = urllib.request.Request(url, headers={"User-Agent": f"refragmented-linux/{VERSION}",
                                                   "Accept": accept})
    try:
        with opener.open(request, timeout=60) as response:
            out = open(dest, "wb") if dest else io.BytesIO()
            with out:
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > limit:
                        raise ToolError(f"{url} is larger than expected ({limit // (1024 * 1024)} MB)")
                    out.write(chunk)
                return b"" if dest else out.getvalue()
    except urllib.error.HTTPError as exc:
        raise ToolError(f"download failed: {url} answered {exc.code} {exc.reason}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise ToolError(f"download failed: {url}: {getattr(exc, 'reason', exc)}") from None


def file_digest(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def latest_chaosgate_release(fetch=download) -> tuple[str, str, int, str]:
    """(version, zip URL, size, sha256) of ChaosGate's latest release on GitHub."""
    data = json.loads(fetch(CHAOSGATE_RELEASE_API, 2 * 1024 * 1024, accept="application/vnd.github+json"))
    tag = str(data.get("tag_name", "")).lstrip("v")
    for asset in data.get("assets") or []:
        name = str(asset.get("name", ""))
        if re.fullmatch(r"ChaosGate-[0-9][0-9.]*\.zip", name):
            digest = str(asset.get("digest") or "")
            sha = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
            return tag or name[10:-4], str(asset.get("browser_download_url", "")), int(asset.get("size") or 0), sha
    raise ToolError(f"the latest ChaosGate release ({tag or 'unknown'}) has no ChaosGate-<version>.zip")


def is_chaosgate_install(folder: Path) -> bool:
    """A folder positively identified as ChaosGate: ChaosGate.exe (or its launcher) there is a Windows program."""
    exe = chaosgate_exe(folder)
    if exe is None or exe.is_symlink():
        return False
    try:
        with open(exe, "rb") as handle:
            return handle.read(2) == b"MZ"
    except OSError:
        return False


def chaosgate_target_problem(target: Path, install: Path, staging: Path | None = None) -> str:
    """Why ChaosGate can't be installed or updated in target ('' when it can).

    Only a new folder, an empty one, or a folder that already holds ChaosGate qualify, and never the game's
    folder, a folder inside it, or a folder the game's folder is in. staging: the companion's own folder in
    target, not counted.
    """
    target = target.expanduser().absolute()
    real, game = target.resolve(), install.expanduser().absolute().resolve()
    if real == game or real.is_relative_to(game):
        return f"ChaosGate can't run from the game's folder; pick a folder outside {install}"
    if game.is_relative_to(real):
        return f"{target} holds the game's folder ({install}); pick a folder of its own for ChaosGate"
    if target.is_symlink() and not target.exists():
        return f"{target} is a link to nothing"
    if not target.exists():
        return ""
    if not target.is_dir():
        return f"{target} isn't a folder"
    if is_chaosgate_install(target):
        return ""
    try:
        empty = not any(p != staging for p in target.iterdir())
    except OSError as exc:
        return f"{target} can't be read ({exc})"
    if empty:
        return ""
    return (f"{target} isn't empty and isn't a ChaosGate folder (no ChaosGate.exe there); pick a new or empty folder, "
            "or the folder ChaosGate is already in")


# Folders of the user's in a ChaosGate folder: files a release ships there are added, never replaced.
CHAOSGATE_USER_DIRS = ("data", "plugins-available")


class _StagedUpdate:
    """Files moved into a folder one by one, the ones they replace kept aside, so it can all be undone."""

    def __init__(self, target: Path):
        self.target = target
        self.backup = Path(tempfile.mkdtemp(prefix=".chaosgate-previous-", dir=target))
        self.replaced: list[tuple[Path, Path]] = []   # (where, its old copy)
        self.added: list[Path] = []
        self.dirs: list[Path] = []

    def _mkdirs(self, folder: Path) -> None:
        missing = []
        while not folder.exists() and not folder.is_symlink() and folder != self.target:
            missing.append(folder)
            folder = folder.parent
        for item in reversed(missing):
            item.mkdir()
            self.dirs.append(item)

    def put(self, source: Path, relative: Path, keep_existing: bool) -> None:
        dest = self.target / relative
        self._mkdirs(dest.parent)
        if dest.exists() or dest.is_symlink():
            if keep_existing:
                return
            old = self.backup / relative
            old.parent.mkdir(parents=True, exist_ok=True)
            os.replace(dest, old)
            self.replaced.append((dest, old))
        else:
            self.added.append(dest)
        os.replace(source, dest)

    def rollback(self) -> None:
        for dest in reversed(self.added):
            with contextlib.suppress(OSError):
                dest.unlink()
        for dest, old in reversed(self.replaced):
            with contextlib.suppress(OSError):
                if dest.exists() or dest.is_symlink():
                    dest.unlink()
                os.replace(old, dest)
        for folder in reversed(self.dirs):
            with contextlib.suppress(OSError):
                folder.rmdir()
        if not any(p.is_file() or p.is_symlink() for p in self.backup.rglob("*")):
            shutil.rmtree(self.backup, ignore_errors=True)

    def commit(self) -> None:
        shutil.rmtree(self.backup, ignore_errors=True)


def _plan_chaosgate_update(unpacked: Path, target: Path) -> list[tuple[Path, Path, bool]]:
    """(file in the release, where it goes relative to target, keep an existing copy) for each file; ToolError
    before anything changes if one can't go in place (a folder in its way, or a path that leads out of target)."""
    root = target.resolve()
    plan = []
    for item in sorted(unpacked.rglob("*")):
        if item.is_dir() and not item.is_symlink():
            continue
        relative = item.relative_to(unpacked)
        user = relative.parts[0].lower() in CHAOSGATE_USER_DIRS
        dest = target / relative
        if not user:
            # Every folder on the way must be a real folder inside target (no link leading elsewhere).
            parent = dest.parent
            while parent != target:
                if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
                    raise ToolError(f"{parent} is in the way of ChaosGate's {relative} (a link or a file); "
                                    "nothing was changed")
                parent = parent.parent
            if not dest.parent.resolve().is_relative_to(root) and dest.parent.exists():
                raise ToolError(f"{dest.parent} leads out of {target}; nothing was changed")
        if dest.is_dir() and not dest.is_symlink():
            if user:
                continue
            raise ToolError(f"{dest} is a folder where ChaosGate has a file; nothing was changed")
        plan.append((item, relative, user))
    return plan


def install_chaosgate(target: Path, install: Path, fetch=download, zip_file: Path | None = None) -> str:
    """Download (or take zip_file) and unpack ChaosGate into target; keeps its data and plugin folders.

    The download is checked against the SHA-256 GitHub publishes for the release file. target must be new, empty,
    or already hold ChaosGate, and can't be the game's folder, inside it, or hold it. An update replaces only the
    files the release has, one by one, keeping the ones they replace until all are in (undone on any error); other
    files in the folder stay, and in data/ and plugins-available/ only missing files are added.
    """
    target = target.expanduser().absolute()
    problem = chaosgate_target_problem(target, install)
    if problem:
        raise ToolError(problem)
    work = Path(tempfile.mkdtemp(prefix="chaosgate-"))
    unpacked: Path | None = None
    try:
        if zip_file is None:
            version, url, size, sha = latest_chaosgate_release(fetch)
            if not sha:
                raise ToolError(f"GitHub gives no SHA-256 for ChaosGate {version}, so it can't be checked. "
                                f"Download it from https://github.com/{CHAOSGATE_REPO}/releases and pass it with "
                                "--chaosgate-zip FILE")
            print(f"Downloading ChaosGate {version} ({size / 1024 ** 2:.1f} MB)...", flush=True)
            zip_file = work / "chaosgate.zip"
            fetch(url, max(size, 1) + 1024 * 1024, zip_file)
            if file_digest(zip_file, "sha256") != sha:
                raise ToolError("the downloaded ChaosGate zip doesn't match GitHub's SHA-256; nothing was installed")
        try:
            archive = zipfile.ZipFile(zip_file)
        except (zipfile.BadZipFile, OSError) as exc:
            raise ToolError(f"{zip_file} isn't a usable zip ({exc})") from None
        with archive:
            try:
                members = check_zip(archive, 20000, 2 * 1024 ** 3)
            except ValueError as exc:
                raise ToolError(f"refusing the ChaosGate zip: {exc}") from None
            strip = _common_top(members)
            if not any(m.filename[len(strip):] in CHAOSGATE_EXES for m in members):
                raise ToolError("the zip has no ChaosGate.exe at its top; is it a ChaosGate release?")
            # Unpacked on target's own disk (beside a new folder, inside an existing one), so every file then
            # moves into place with a rename.
            fresh = not target.exists()
            if fresh:
                target.parent.mkdir(parents=True, exist_ok=True)
            unpacked = Path(tempfile.mkdtemp(prefix=f".{target.name}.new-" if fresh else ".chaosgate-new-",
                                             dir=target.parent if fresh else target))
            extract_zip(archive, members, unpacked, strip)
        # Checked again just before writing: nothing may have changed the folder meanwhile.
        problem = chaosgate_target_problem(target, install, unpacked)
        if problem:
            raise ToolError(problem)
        if fresh:
            if target.exists() or target.is_symlink():
                raise ToolError(f"{target} appeared while ChaosGate was being unpacked; nothing was changed")
            os.replace(unpacked, target)
            unpacked = None
        else:
            plan = _plan_chaosgate_update(unpacked, target)
            update = _StagedUpdate(target)
            try:
                for source, relative, keep in plan:
                    update.put(source, relative, keep)
            except BaseException as exc:
                update.rollback()
                if isinstance(exc, OSError):
                    raise ToolError(f"updating ChaosGate failed ({exc}); the folder was put back as it was") from None
                raise
            update.commit()
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if unpacked is not None:
            shutil.rmtree(unpacked, ignore_errors=True)  # the companion's own staging folder
    exe = chaosgate_exe(target)
    return f"ChaosGate {chaosgate_version(target) or ''} installed in {target} ({exe.name if exe else 'no exe?'})."


def dotnet_desktop_download(fetch=download) -> tuple[str, str, str]:
    """(version, URL, sha512) of the newest .NET 8 Desktop Runtime for 64-bit Windows, from Microsoft's list."""
    data = json.loads(fetch(DOTNET_RELEASES, 16 * 1024 * 1024))
    for release in data.get("releases") or []:
        desktop = release.get("windowsdesktop") or {}
        for item in desktop.get("files") or []:
            if item.get("name") == DOTNET_DESKTOP_FILE and item.get("url") and item.get("hash"):
                return str(desktop.get("version", "")), str(item["url"]), str(item["hash"]).lower()
    raise ToolError("Microsoft's .NET 8 release list has no Windows Desktop Runtime download")


def wine_run_command(runner: Runner, prefix: Path, compat_data_dir: Path, win_exe: str,
                     args: list[str] = ()) -> tuple[list[str], dict[str, str]]:
    """The command and environment that run a Windows program in the prefix with this runner."""
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    # Also set for Proton so its wineserver -w (used for auto-exit) targets the right prefix.
    env["WINEPREFIX"] = str(prefix)
    if runner.kind == "proton":
        compat_data_dir.mkdir(parents=True, exist_ok=True)
        # Make sure Windows system directories exist before Proton copies its runtime DLLs.
        for sub in ("system32", "syswow64"):
            (prefix / "drive_c/windows" / sub).mkdir(parents=True, exist_ok=True)
        env["STEAM_COMPAT_DATA_PATH"] = str(compat_data_dir)
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = str(runner.steam_root or (Path.home() / ".local/share/Steam"))
        env.setdefault("SteamAppId", "0")
        env.setdefault("SteamGameId", "refragmented")
        return [str(runner.executable), "run", win_exe, *args], env
    return [str(runner.executable), win_exe, *args], env


def install_dotnet_desktop(runner: Runner, prefix: Path, compat_data_dir: Path, fetch=download, run=subprocess.run
                           ) -> str:
    if has_dotnet8_desktop(prefix):
        return f".NET 8 Desktop Runtime is already in {prefix} ({', '.join(dotnet_desktop_versions(prefix))})."
    version, url, sha512 = dotnet_desktop_download(fetch)
    work = Path(tempfile.mkdtemp(prefix="dotnet-"))
    try:
        exe = work / DOTNET_DESKTOP_FILE
        print(f"Downloading the .NET {version} Desktop Runtime from Microsoft...", flush=True)
        fetch(url, 200 * 1024 * 1024, exe)
        if file_digest(exe, "sha512") != sha512:
            raise ToolError("the .NET installer doesn't match the SHA-512 Microsoft publishes; nothing was run")
        print("Installing it into the prefix (this takes a minute)...", flush=True)
        cmd, env = wine_run_command(runner, prefix, compat_data_dir, windows_path(prefix, exe),
                                    ["/install", "/quiet", "/norestart"])
        result = run(cmd, env=env, cwd=work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not has_dotnet8_desktop(prefix):
        raise ToolError(f"the .NET installer finished (status {getattr(result, 'returncode', '?')}) but the "
                        f"runtime isn't in {prefix}; run it again, or install it by hand in this prefix")
    return f".NET {version} Desktop Runtime installed in {prefix}."


# --- .NET Framework 4.8 (the official launcher) ---

DOTNET48_RELEASE = 528040  # the Release value .NET Framework 4.8 writes (4.8.1 is higher)
_NDP_FULL_KEY = "[software\\\\microsoft\\\\net framework setup\\\\ndp\\\\v4\\\\full]"
# winetricks, pinned: used only when neither a system winetricks nor the Protontricks Flatpak exists.
WINETRICKS_URL = "https://raw.githubusercontent.com/Winetricks/winetricks/20250102/src/winetricks"
WINETRICKS_SHA256 = "53194dead910f8a5eb1deacaa4773d4e48f5873633d18ab1ecd6fdb0cb92243b"
WINETRICKS_COPY = CONFIG_DIR / "winetricks-20250102"
PROTONTRICKS_FLATPAK = "com.github.Matoking.protontricks"


def dotnet48_release(prefix: Path) -> int | None:
    """The .NET Framework 4.x Release number in the prefix's registry (system.reg), or None."""
    try:
        text = (prefix / "system.reg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    inside = False
    for line in text.splitlines():
        if line.startswith("["):
            inside = line.split("]", 1)[0].lower() + "]" == _NDP_FULL_KEY
            continue
        if inside and line.lower().startswith('"release"=dword:'):
            try:
                return int(line.split(":", 1)[1].strip(), 16)
            except ValueError:
                return None
    return None


def has_dotnet48(prefix: Path) -> bool:
    return (dotnet48_release(prefix) or 0) >= DOTNET48_RELEASE


def runner_wine_tools(runner: Runner) -> tuple[Path, Path | None, dict[str, str]]:
    """(wine, wineserver, extra environment) for running Wine tools such as winetricks with this runner."""
    if runner.kind != "proton":
        server = runner.executable.parent / "wineserver"
        return runner.executable, server if is_file(server) else None, {}
    for sub in ("files", "dist"):
        base = runner.executable.parent / sub
        if is_file(base / "bin/wine"):
            libs = [str(base / "lib64"), str(base / "lib")]
            env = {"WINEDLLPATH": f"{base / 'lib64/wine'}:{base / 'lib/wine'}",
                   "LD_LIBRARY_PATH": ":".join(libs + ([os.environ["LD_LIBRARY_PATH"]]
                                                      if os.environ.get("LD_LIBRARY_PATH") else [])),
                   "WINELOADER": str(base / "bin/wine")}
            return base / "bin/wine", base / "bin/wineserver", env
    raise ToolError(f"{runner.name} has no files/bin/wine, so winetricks can't use it")


def find_winetricks() -> tuple[str, list[str]] | None:
    """('system'|'flatpak'|'copy', command prefix) for a winetricks that can run here, or None."""
    system = shutil.which("winetricks")
    if system:
        return "system", [system]
    flatpak = shutil.which("flatpak")
    if flatpak and subprocess.run([flatpak, "info", PROTONTRICKS_FLATPAK], capture_output=True).returncode == 0:
        return "flatpak", [flatpak, "run"]
    if is_file(WINETRICKS_COPY) and file_digest(WINETRICKS_COPY, "sha256") == WINETRICKS_SHA256:
        return "copy", ["bash", str(WINETRICKS_COPY)]
    return None


def fetch_winetricks(fetch=download) -> None:
    """Download the pinned winetricks into the settings folder, checked against its SHA-256."""
    data = fetch(WINETRICKS_URL, 4 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != WINETRICKS_SHA256:
        raise ToolError("the downloaded winetricks doesn't match its pinned SHA-256; nothing was run")
    atomic_write(WINETRICKS_COPY, data, mode=0o700)


def init_prefix(runner: Runner, prefix: Path, compat_data_dir: Path, run=subprocess.run) -> None:
    """Create the Wine or Proton prefix if it has no drive_c yet."""
    if is_dir(prefix / "drive_c") and is_file(prefix / "system.reg"):
        return
    print(f"Creating the prefix {prefix} (a minute)...", flush=True)
    if runner.kind != "proton":
        prefix.mkdir(parents=True, exist_ok=True)
    cmd, env = wine_run_command(runner, prefix, compat_data_dir, "cmd", ["/c", "exit"])
    run(cmd, env=env)
    if not is_dir(prefix / "drive_c"):
        raise ToolError(f"{runner.name} didn't create {prefix}; check that it starts at all")


def dotnet48_command(runner: Runner, prefix: Path, tool: tuple[str, list[str]]) -> tuple[list[str], dict[str, str]]:
    """The winetricks command (and environment) that installs .NET Framework 4.8 into the prefix."""
    wine, server, extra = runner_wine_tools(runner)
    env = os.environ.copy()
    env.update(extra)
    env.update({"WINEPREFIX": str(prefix), "WINE": str(wine), "WINEARCH": "win64"})
    if server:
        env["WINESERVER"] = str(server)
    kind, base = tool
    if kind != "flatpak":
        return [*base, "-q", "dotnet48"], env
    runner_dir = runner.executable.parent if runner.kind == "proton" else wine.parent
    args = [*base, f"--filesystem={runner_dir}:ro", f"--filesystem={prefix.parent if prefix.name == 'pfx' else prefix}",
            f"--env=WINEPREFIX={prefix}", f"--env=WINE={wine}", "--env=WINEARCH=win64"]
    if server:
        args.append(f"--env=WINESERVER={server}")
    args += [f"--env={k}={v}" for k, v in extra.items() if k != "LD_LIBRARY_PATH"]
    return args + ["--command=winetricks", PROTONTRICKS_FLATPAK, "-q", "dotnet48"], env


def install_dotnet48(runner: Runner, prefix: Path, compat_data_dir: Path, fetch=download, run=subprocess.run) -> str:
    """Install .NET Framework 4.8 (what the official launcher needs) into the prefix with winetricks."""
    if has_dotnet48(prefix):
        return f".NET Framework 4.8 is already in {prefix}."
    init_prefix(runner, prefix, compat_data_dir, run)
    tool = find_winetricks()
    if tool is None:
        print("No winetricks found (system or the Protontricks Flatpak); downloading winetricks 20250102 "
              "from GitHub, checked against its pinned SHA-256...", flush=True)
        fetch_winetricks(fetch)
        tool = find_winetricks()
        if tool is None:
            raise ToolError("winetricks couldn't be prepared")
    if tool[0] != "flatpak":
        missing = [t for t in ("cabextract", "unzip") if not shutil.which(t)]
        if missing:
            raise ToolError(f"winetricks needs {' and '.join(missing)}; install them with your package manager first")
    cmd, env = dotnet48_command(runner, prefix, tool)
    print(f"Installing .NET Framework 4.8 into {prefix} with {tool[0]} winetricks. It downloads from Microsoft "
          "and takes 10 to 20 minutes; installer windows may open.", flush=True)
    result = run(cmd, env=env)
    if not has_dotnet48(prefix):
        raise ToolError(f"winetricks finished (status {getattr(result, 'returncode', '?')}) but .NET Framework 4.8 "
                        f"isn't in {prefix}; see winetricks' messages above")
    return f".NET Framework 4.8 installed in {prefix}."


# --- ChaosGate overlay key (overlay.toggle_key) ---

# Windows virtual-key codes the plugin manager can open on. F7, F8 and F9 are left out: F8 and F9 are
# the helper's mouse look and scroll zoom keys, and F7 is kept free with them.
OVERLAY_KEYS_BLOCKED = {0x76: "F7", 0x77: "F8", 0x78: "F9"}


def _overlay_key_table() -> dict[str, int]:
    keys: dict[str, int] = {"Insert": 0x2D, "Delete": 0x2E, "Home": 0x24, "End": 0x23, "Page Up": 0x21,
                            "Page Down": 0x22, "Pause": 0x13, "Scroll Lock": 0x91}
    keys.update({f"F{n}": 0x6F + n for n in range(1, 13)})
    keys.update({c: ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"})
    keys.update({f"Numpad {n}": 0x60 + n for n in range(10)})
    keys.update({"Numpad *": 0x6A, "Numpad +": 0x6B, "Numpad -": 0x6D, "Numpad .": 0x6E, "Numpad /": 0x6F,
                 "` (backtick)": 0xC0, "- (minus)": 0xBD, "= (equals)": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC,
                 "; (semicolon)": 0xBA, "' (quote)": 0xDE, ", (comma)": 0xBC, ". (period)": 0xBE, "/ (slash)": 0xBF,
                 "Tab": 0x09, "Caps Lock": 0x14, "Left arrow": 0x25, "Up arrow": 0x26, "Right arrow": 0x27,
                 "Down arrow": 0x28, "Mouse back": 0x05, "Mouse forward": 0x06})
    return {name: code for name, code in keys.items() if code not in OVERLAY_KEYS_BLOCKED}


OVERLAY_KEYS = _overlay_key_table()
OVERLAY_KEY_NAMES = {code: name for name, code in OVERLAY_KEYS.items()}


def overlay_key_name(code_text: str) -> str:
    try:
        code = int(code_text, 0)
    except ValueError:
        return "unknown"
    return OVERLAY_KEY_NAMES.get(code) or OVERLAY_KEYS_BLOCKED.get(code) or f"key 0x{code:02X}"


def parse_overlay_key(value: str) -> int:
    """A Windows key code from '0x2D', '45' or a key name such as 'Insert' or 'F10'; ValueError otherwise."""
    text = value.strip()
    try:
        code = int(text, 0)
    except ValueError:
        code = next((c for n, c in OVERLAY_KEYS.items() if n.lower() == text.lower()
                     or n.split(" (")[0].lower() == text.lower()), None)
        if code is None:
            blocked = next((c for c, n in OVERLAY_KEYS_BLOCKED.items() if n.lower() == text.lower()), None)
            if blocked is None:
                raise ValueError(f"toggle_key: unknown key {text!r}; use a key name such as Insert or F10, or a "
                                 "Windows key code such as 0x2D (--chaosgate-keys lists them)") from None
            code = blocked
    if not 0 < code < 256:
        raise ValueError("toggle_key: key codes go from 0x01 to 0xFF")
    if code in OVERLAY_KEYS_BLOCKED:
        raise ValueError(f"toggle_key: {OVERLAY_KEYS_BLOCKED[code]} can't open the plugin manager: F7, F8 and F9 "
                         "are kept for the helper (F8 mouse look, F9 scroll zoom)")
    if code in (0x01, 0x02):
        raise ValueError("toggle_key: the left and right mouse buttons can't open the plugin manager")
    return code


def print_overlay_keys() -> int:
    print("Keys that can open ChaosGate's plugin manager (overlay.toggle_key), with their Windows key codes.")
    print("F7, F8 and F9 are kept for the helper. Example: --chaosgate-ini overlay.toggle_key=F10")
    for name, code in OVERLAY_KEYS.items():
        print(f"  0x{code:02X}  {name}")
    return 0


# --- Updates of the AppImage from GitHub releases ---

DEFAULT_UPDATE_REPO = "AzureDoom/ReFragmented-Linux-Companion"
UPDATE_REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
UPDATE_ASSET_RE = re.compile(r"[A-Za-z0-9._+-]*x86_64\.AppImage", re.IGNORECASE)
UPDATE_CHECK_FILE = CONFIG_DIR / "update-check.json"
# Notices the settings window shows once (kept apart from config.json, which saves rewrite).
NOTICES_FILE = CONFIG_DIR / "notices.json"


def notice_seen(name: str, path: Path | None = None) -> bool:
    try:
        data = json.loads((path or NOTICES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get(name) is True


def mark_notice_seen(name: str, path: Path | None = None) -> None:
    path = path or NOTICES_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if is_file(path) else {}
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data[name] = True
    with contextlib.suppress(OSError):
        atomic_write_text(path, json.dumps(data, indent=2) + "\n", mode=0o600)
UPDATE_CHECK_EVERY = 24 * 3600
UPDATE_MAX = 512 * 1024 * 1024


@dataclass
class UpdateInfo:
    version: str
    url: str
    size: int
    sha256: str
    name: str


def update_repo_of(settings: Settings | None) -> str:
    repo = (settings.update_repo if settings else None) or DEFAULT_UPDATE_REPO
    if not UPDATE_REPO_RE.fullmatch(repo) or ".." in repo:
        raise ToolError(f"{repo!r} isn't a GitHub repository name (OWNER/NAME)")
    return repo


def latest_update(repo: str, fetch=download) -> UpdateInfo | None:
    """The newest AppImage in the repository's latest release, or None if it has none."""
    data = json.loads(fetch(f"https://api.github.com/repos/{repo}/releases/latest", 2 * 1024 * 1024,
                            accept="application/vnd.github+json"))
    if not isinstance(data, dict):
        raise ToolError("GitHub answered with something unexpected")
    tag = str(data.get("tag_name", "")).strip().lstrip("vV")
    if not re.fullmatch(r"[0-9][0-9A-Za-z.+-]{0,40}", tag):
        return None
    for asset in data.get("assets") or []:
        name = str(asset.get("name", ""))
        if not UPDATE_ASSET_RE.fullmatch(name):
            continue
        digest = str(asset.get("digest") or "")
        sha = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
        url = str(asset.get("browser_download_url", ""))
        if not url.lower().startswith(f"https://github.com/{repo}/releases/download/".lower()):
            continue  # only the repository's own release files
        return UpdateInfo(tag, url, int(asset.get("size") or 0), sha, name)
    return None


def is_newer(candidate: str, current: str = VERSION) -> bool:
    def key(text: str) -> tuple:
        return tuple((0, int(part)) if part.isdigit() else (-1, part) for part in re.findall(r"\d+|[A-Za-z]+", text))
    return key(candidate) > key(current)


def apply_update(info: UpdateInfo, image: Path, fetch=download) -> str:
    """Replace the AppImage with the release's, checked against the SHA-256 GitHub publishes."""
    if not info.sha256:
        raise ToolError(f"GitHub publishes no SHA-256 for {info.name}, so it wasn't installed")
    if info.size and info.size > UPDATE_MAX:
        raise ToolError(f"{info.name} is larger than expected")
    if not os.access(image.parent, os.W_OK):
        raise ToolError(f"{image.parent} isn't writable, so the AppImage can't update itself; download "
                        f"{info.name} by hand")
    tmp = image.with_name(f".{image.name}.update")
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()  # never write through a leftover file or link
    try:
        fetch(info.url, UPDATE_MAX, tmp)
        if file_digest(tmp, "sha256") != info.sha256:
            raise ToolError(f"{info.name} doesn't match the SHA-256 GitHub publishes; nothing was changed")
        with open(tmp, "rb") as handle:
            if handle.read(4) != b"\x7fELF":
                raise ToolError(f"{info.name} isn't an AppImage; nothing was changed")
        os.chmod(tmp, 0o755)
        os.replace(tmp, image)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()
    return f"Updated to {info.version}. It is used from the next start."


def check_update(settings: Settings | None, install: bool, fetch=download, quiet: bool = False, say=print) -> int:
    """--check-update / --update: report (and with install, apply) a newer AppImage release; its lines to say."""
    repo = update_repo_of(settings)
    info = latest_update(repo, fetch)
    with contextlib.suppress(OSError):
        atomic_write_text(UPDATE_CHECK_FILE, json.dumps({"checked": int(time.time()),
                                                         "latest": info.version if info else None}) + "\n")
    if info is None or not is_newer(info.version):
        if not quiet:
            say(f"Up to date ({VERSION}; newest AppImage on {repo}: {info.version if info else 'none'}).")
        return 0
    say(f"Version {info.version} is available ({info.name} on github.com/{repo}; this is {VERSION}).")
    image = appimage_path()
    if not install:
        say(f"Install it with {companion_command('--update')}" if image else
              "This copy isn't an AppImage; download the new release from GitHub.")
        return 0
    if image is None:
        raise ToolError("only the AppImage updates itself; download the new release from GitHub")
    say(apply_update(info, image, fetch))
    return 0


def update_check_due(now: float | None = None) -> bool:
    try:
        last = json.loads(UPDATE_CHECK_FILE.read_text(encoding="utf-8")).get("checked", 0)
    except (OSError, ValueError, AttributeError):
        return True
    return not isinstance(last, (int, float)) or (now or time.time()) - last >= UPDATE_CHECK_EVERY


def auto_update(settings: Settings, background: bool = True, report=None) -> threading.Thread | None:
    """Once a day, when running as the AppImage with automatic updates on, install a newer release for the
    next start. It runs beside the launch (or the settings window), so a slow or missing network never delays
    anything. report(line, is_error): where its lines go (the settings window); else printed, errors as warnings."""
    if appimage_path() is None or not settings.auto_update or not update_check_due():
        return None
    # Claimed first, so a game started from the settings window at the same time doesn't check (and update) too.
    with contextlib.suppress(OSError):
        atomic_write_text(UPDATE_CHECK_FILE, json.dumps({"checked": int(time.time()), "latest": None}) + "\n")

    def work() -> None:
        try:
            check_update(settings, install=True, quiet=True,
                         say=(lambda line: report(line, False)) if report else lambda line: print(line, flush=True))
        except (ToolError, OSError, ValueError) as exc:
            with contextlib.suppress(OSError):  # try again tomorrow, not at every launch
                atomic_write_text(UPDATE_CHECK_FILE, json.dumps({"checked": int(time.time()), "latest": None}) + "\n")
            if report:
                report(f"update check: {exc}", True)
            else:
                warn(f"update check: {exc}")

    if not background:
        work()
        return None
    thread = threading.Thread(target=work, name="auto-update", daemon=True)
    thread.start()
    return thread


# --- Runs without the input helper ---

def input_enabled(settings: Settings, backend: str) -> bool:
    return settings.wayland_input if backend == "evdev" else settings.x11_input


# Xero's Mouse Look & Buttons plugin does the helper's job inside the game (on Windows too): with it installed and on
# in ChaosGate, the helper isn't started, so no input is pressed twice and Wayland needs no worker.
MOD_INPUT_PLUGIN = "MouseLook"


# The plugin list Mouse Look & Buttons is in, which the checks recommend adding to ChaosGate.
MOD_INPUT_LIST = XERO_MODS_RAW + "repo.json"


def mod_input_state(prefix: Path, launch_with: str, chaosgate_dir: Path | None) -> str:
    """Mouse Look & Buttons: "on" (installed, enabled, and the game starts through ChaosGate, so it runs), "official"
    (on in ChaosGate, but the game starts with the official launcher), "off" (installed, switched off), "missing"
    (not installed) or "no-chaosgate"."""
    folder = find_chaosgate(prefix, chaosgate_dir)
    if folder is None:
        return "no-chaosgate"
    home = chaosgate_home(folder, prefix)
    if not any(p.name.lower() == MOD_INPUT_PLUGIN.lower() for p in safe_listdir(home / "plugins") if is_dir(p)):
        return "missing"
    try:
        state = load_chaosgate_state(home)
    except ValueError:
        return "off"
    enabled = _ci_get(state, "Enabled", []) or []
    if not (isinstance(enabled, list) and any(isinstance(x, str) and x.lower() == MOD_INPUT_PLUGIN.lower() for x in enabled)):
        return "off"
    return "on" if launch_with == "chaosgate" else "official"


def mod_input_on(settings: Settings, prefix: Path) -> bool:
    """The game starts through ChaosGate with Mouse Look & Buttons installed and enabled: it does the keys and mouse
    in game, so the companion's own input control (the X11 helper, the Wayland worker) is off."""
    return mod_input_state(prefix, settings.launch_with, settings.chaosgate_dir) == "on"


def mod_input_refuses(args: argparse.Namespace, option: str) -> bool:
    """For the input setup commands: True (after saying why) while Mouse Look & Buttons does the input, unless
    --helper-input asks for the companion's input anyway."""
    if getattr(args, "helper_input", False):
        return False
    try:
        settings, _runner, prefix, _install = resolve_paths_quietly(args)
    except ToolError:
        return False
    if not mod_input_on(settings, prefix):
        return False
    print(f"{option}: not needed. Mouse Look & Buttons is on in ChaosGate and does mouse look, scroll zoom and your "
          "bindings inside the game, so the companion's input control outside the game (the X11 helper, the "
          "Wayland worker) is off. Add --helper-input to do it anyway.", flush=True)
    return True


def run_game_only(ctx: GameContext, backend: str, by_mod: bool = False, once: bool = False) -> None:
    """Start the game with the helper's key and mouse bindings off, and wait until it closes."""
    which = "Wayland" if backend == "evdev" else "X11"
    if once:
        print(f"Starting without the {which} input control this time (--no-input-once); your saved setting is "
              "unchanged. Ctrl+C here exits.", flush=True)
    elif by_mod:
        print("Mouse Look & Buttons is on in ChaosGate: it does the keys and mouse inside the game (F8 mouse look, "
              "F9 scroll zoom, your bindings), so the input helper isn't started"
              + (" and the Wayland worker isn't needed" if backend == "evdev" else "")
              + ". --helper-input starts the helper anyway. Ctrl+C here exits.", flush=True)
        if is_wayland_worker_installed():
            print(f"The Wayland input worker is still installed and isn't needed: "
                  f"{companion_command('--uninstall-worker')} removes it.", flush=True)
    else:
        print(f"{which} key and mouse bindings are off (--no-{'wayland' if backend == 'evdev' else 'x11'}-input), so "
              "the game starts without the input helper. Ctrl+C here exits.", flush=True)
    launcher = start_launcher(ctx)
    if launcher is None:
        print("Nothing to do: the bindings are off and --no-launch was given.", flush=True)
        return
    try:
        if ctx.auto_exit:
            ctx.exited.wait()
        else:
            launcher.wait()
    except KeyboardInterrupt:
        print("Stopped waiting; the game keeps running.", flush=True)


# --- First run: setting up, on a new computer, or again ---

def first_run_steps(settings: Settings, runner: Runner | None, prefix: Path, install: Path) -> list[tuple[str, str, bool, tuple[str, ...]]]:
    """(key, what, done, command) for each setup step, in order. command runs the step (empty: nothing to run)."""
    steps: list[tuple[str, str, bool, tuple[str, ...]]] = []
    steps.append(("runner", f"A Wine or Proton runner ({runner.name if runner else 'none found'})",
                  runner is not None and is_file(runner.executable), ()))
    steps.append(("prefix", f"The prefix {prefix}", is_dir(prefix / "drive_c"),
                  companion_argv("--init-prefix")))
    steps.append(("game", f"The game in {install}", launcher_in(install) is not None, ()))
    steps.append(("dotnet48", ".NET Framework 4.8 for the official launcher", has_dotnet48(prefix),
                  companion_argv("--install-dotnet48")))
    backend = resolve_backend(settings.backend)
    if mod_input_on(settings, prefix):
        pass  # Mouse Look & Buttons does the input in game: neither python-xlib nor the worker is needed
    elif backend == "x11":
        steps.append(("xlib", "python-xlib for the X11 helper", xlib_location() is not None,
                      companion_argv("--install-xlib")))
    elif settings.wayland_input:
        steps.append(("worker", "The Wayland input worker (needs your password)", is_wayland_worker_installed(),
                      companion_argv("--reinstall-worker")))
    if settings.launch_with == "chaosgate":
        steps.append(("chaosgate", "ChaosGate", find_chaosgate(prefix, settings.chaosgate_dir) is not None,
                      companion_argv("--install-chaosgate")))
        steps.append(("dotnet8", ".NET 8 Desktop Runtime for ChaosGate", has_dotnet8_desktop(prefix),
                      companion_argv("--install-dotnet")))
    steps.append(("shortcuts", "Game shortcuts (menu, launcher wrapper, Steam)", is_file(WRAPPER_SCRIPT),
                  companion_argv("--create-shortcuts")))
    steps.append(("saved", f"Your settings saved in {CONFIG_PATH}", is_file(CONFIG_PATH),
                  companion_argv("--save-defaults", "--check-only")))
    return steps


def handle_first_run(args: argparse.Namespace) -> int:
    """--first-run: walk through each setup step, doing the missing ones (asking first in a terminal)."""
    settings, runner, prefix, install = resolve_paths_quietly(args)
    interactive = sys.stdin.isatty() and sys.stdout.isatty() and not args.non_interactive
    print("First-run setup. Each step is also its own option; nothing is redone that is already done.\n")
    failed = 0
    for key, what, done, command in first_run_steps(settings, runner, prefix, install):
        if done:
            print(f"  ✔ {what}")
            continue
        if not command:
            hint = {"runner": "install Wine or Proton (for example GE-Proton), then run this again",
                    "game": f"put the game's launcher zip contents into {install}, or pass --install-dir"}.get(key, "")
            print(f"  ✖ {what}: {hint}")
            failed += 1
            if key == "runner":
                break
            continue
        if interactive and not ask_yes_no(f"  ▲ {what}: not done. Do it now? [Y/n]: ", default=True):
            print(f"    Skipped; later: {shlex.join(command)}")
            continue
        if not interactive and key in ("worker",):
            print(f"  ▲ {what}: needs a terminal for the password: {shlex.join(command)}")
            continue
        print(f"  … {what}", flush=True)
        status = subprocess.run(list(command) + [a for a in forwarded_path_args(args)]).returncode
        if status != 0:
            failed += 1
            print(f"  ✖ {what} failed (status {status}).")
    print("\nDone." if not failed else f"\n{failed} step(s) still need attention; --check-files explains them.")
    return 1 if failed else 0


def forwarded_path_args(args: argparse.Namespace) -> list[str]:
    """The runner and folder options given on the command line, to pass on to each first-run step."""
    out: list[str] = []
    for name in ("runner", "proton_path", "wine_prefix", "install_dir", "steam_path"):
        value = getattr(args, name, None)
        if value is not None:
            out += ["--" + name.replace("_", "-"), str(value)]
    return out


def chaosgate_report(prefix: Path, install: Path, folder: Path | None, runner: Runner | None = None,
                     launch_with: str = "official") -> list[tuple[str, str, str, str]]:
    """(status, item, detail, fix) rows for the ChaosGate group of the checks and --chaosgate-status."""
    rows: list[tuple[str, str, str, str]] = []
    if folder is None:
        status = "error" if launch_with == "chaosgate" else "info"
        rows.append((status, "ChaosGate", "not installed (optional: in-game plugin manager, HD texture packs, "
                     "ultrawide, ItemIcons and other UI mods)", f"{companion_command('--install-chaosgate')}"))
        return rows
    home = chaosgate_home(folder, prefix)
    version = chaosgate_version(folder)
    rows.append(("ok", "ChaosGate", f"{folder} ({version or 'version unknown'}); data in {home}", ""))
    try:
        folder.resolve().relative_to(install.resolve())
        rows.append(("error", "ChaosGate folder", "inside the game folder, where ChaosGate refuses to run",
                     f"move it out, for example to {prefix / CHAOSGATE_SUBDIR}"))
    except ValueError:
        pass
    if not str(windows_path(prefix, folder)).startswith("C:"):
        rows.append(("info", "ChaosGate folder", f"outside the prefix; Wine reaches it as {windows_path(prefix, folder)}",
                     ""))
    versions = dotnet_desktop_versions(prefix)
    if has_dotnet8_desktop(prefix):
        rows.append(("ok", ".NET Desktop Runtime", ", ".join(versions), ""))
    else:
        rows.append(("error", ".NET Desktop Runtime", "8.x not installed in the prefix; ChaosGate won't start",
                     companion_command("--install-dotnet")))
    root = chaosgate_install_root(home)
    wanted = windows_path(prefix, install)
    if not root:
        rows.append(("warn", "ChaosGate game folder", "not set; ChaosGate will ask for it",
                     companion_command("--chaosgate-set-game-folder")))
    elif root.rstrip("\\").lower() != wanted.rstrip("\\").lower():
        rows.append(("warn", "ChaosGate game folder", f"{root}, not this game ({wanted})",
                     companion_command("--chaosgate-set-game-folder")))
    else:
        rows.append(("ok", "ChaosGate game folder", root, ""))
    renderer = game_renderer(install)
    if renderer == "opengl":
        rows.append(("error", "Renderer for the overlay", "OpenGL: ChaosGate's overlay needs Vulkan or DirectX 12",
                     companion_command("--set-game-setting", "backend=vulkan")))
    plugins = list_chaosgate_plugins(folder, home)
    on = [p for p in plugins if p.enabled]
    installed = [p for p in plugins if p.installed]
    waiting = [p for p in plugins if not p.installed and not p.listed]
    listed = [p for p in plugins if p.listed]
    rows.append(("ok" if installed else "info", "Plugins",
                 f"{len(on)} on, {len(installed)} installed"
                 + (f", {len(waiting)} waiting in plugins-available" if waiting else "")
                 + (f", {len(listed)} more offered in game" if listed else ""),
                 "" if installed else "press Insert in game for the plugin manager and install them there"))
    by_name = {p.name.lower(): p for p in plugins}
    for name, what in KNOWN_PLUGINS.items():
        p = by_name.get(name.lower())
        rows.append(("ok" if p and p.enabled else "info", name,
                     f"{'on' if p and p.enabled else 'off' if p and p.installed else 'not installed'}: {what}",
                     "" if p and p.enabled else "install or switch it on in game: Insert, All plugins"))
    rows.extend(mod_input_rows(prefix, home, launch_with, by_name.get(MOD_INPUT_PLUGIN.lower())))
    if chaosgate_ultrawide(home):
        aspect = read_game_settings(install).values.get("aspect_mode", "original")
        if aspect != "widescreen":
            rows.append(("warn", "Ultrawide", f"on at the next start, but Aspect ratio is '{aspect}'; it needs "
                         "Widescreen (16:9)", companion_command("--set-game-setting", "aspect_mode=widescreen")))
        else:
            rows.append(("ok", "Ultrawide", "on at the next start (a plugin asks for it)", ""))
    ini = overlay_ini_settings(home)
    rows.append(("ok" if ini[("texswap", "enabled")] == "1" else "warn", "Texture swaps",
                 "on (HD texture packs and BC1/BC3 art can load)" if ini[("texswap", "enabled")] == "1"
                 else "off in overlay.ini: texture packs won't load",
                 "" if ini[("texswap", "enabled")] == "1" else companion_command("--chaosgate-ini", "texswap.enabled=1")))
    repos = chaosgate_repos(home)
    if repos:
        rows.append(("info", "Third-party lists", ", ".join(repos), ""))
    return rows


MOD_INPUT_ITEM = "Mouse Look & Buttons"
MOD_INPUT_WORKER_ITEM = "Wayland worker (not needed)"


def mod_input_rows(prefix: Path, home: Path, launch_with: str, plugin) -> list[tuple[str, str, str, str]]:
    """The checks' rows for Xero's Mouse Look & Buttons: whether it does the input in game, and how to get it."""
    item = MOD_INPUT_ITEM
    if plugin is not None and plugin.enabled:
        if launch_with != "chaosgate":
            return [("warn", item, "on in ChaosGate, but Launch game uses the official launcher, so it doesn't load "
                     "and the companion's input helper is used instead",
                     companion_command("--save-only", "--launch-with", "chaosgate"))]
        rows = [("ok", item, f"on{(' (' + plugin.version + ')') if plugin.version else ''}: mouse look (F8), scroll "
                 "zoom (F9) and your bindings inside the game; the companion's input control outside the game (the "
                 "X11 helper, the Wayland worker) is off", "")]
        if is_wayland_worker_installed():
            rows.append(("warn", MOD_INPUT_WORKER_ITEM, "the Wayland input worker is still installed; Mouse Look & "
                         "Buttons does its job", f"{companion_command('--uninstall-worker')} (asks for your password)"))
        return rows
    if plugin is not None and plugin.installed:
        return [("info", item, "installed but off (recommended: it does mouse look, scroll zoom and your bindings "
                 "inside the game, on X11 and Wayland, with no helper or worker)",
                 "switch it on in game: Insert, Installed, Mouse Look & Buttons")]
    listed = any(normalize_repo_url(MOD_INPUT_LIST) == r for r in chaosgate_repos(home))
    detail = ("not installed (recommended: mouse look, scroll zoom and your key and mouse bindings inside the game, on "
              "X11 and Wayland, with no input helper, no worker and no password)")
    if listed or (plugin is not None and plugin.listed):
        return [("info", item, detail, "install it in game: Insert, All plugins, Mouse Look & Buttons")]
    return [("info", item, detail, f"add Xero's plugin list ({MOD_INPUT_LIST}) with "
             f"{companion_command('--chaosgate-add-repo', MOD_INPUT_LIST)}, then install it in game: Insert, All "
             "plugins, Mouse Look & Buttons")]


@dataclass
class GameContext:
    runner: Runner | None
    prefix: Path
    compat_data_dir: Path
    install: Path
    launch: bool
    auto_exit: bool
    matcher: PrefixMatcher
    exited: threading.Event = dataclasses.field(default_factory=threading.Event)
    launch_exe: Path | None = None  # ChaosGate, when the game starts through it


def find_wineserver(runner: Runner | None) -> str | None:
    """The wineserver that belongs to the runner, so 'wineserver -w' waits on the right server."""
    if runner is None:
        return shutil.which("wineserver")
    if runner.kind == "proton":
        for rel in ("files/bin/wineserver", "dist/bin/wineserver"):
            if is_file(runner.executable.parent / rel):
                return str(runner.executable.parent / rel)
        return None  # a system wineserver would not match Proton's build; poll instead
    sibling = runner.executable.parent / "wineserver"
    return str(sibling) if is_file(sibling) else shutil.which("wineserver")


def watch_wine(ctx: GameContext, wine_env: dict[str, str], launcher: subprocess.Popen) -> None:
    try:
        launcher.wait()
        wineserver = find_wineserver(ctx.runner)
        if wineserver:
            if subprocess.run([wineserver, "-w"], env=wine_env).returncode == 0:
                ctx.exited.set()
                return
        # Fallback / Proton lifecycle monitoring via prefix process polling
        time.sleep(2.0)
        while prefix_has_running_processes(ctx.matcher):
            time.sleep(1.0)
        ctx.exited.set()
    except OSError as exc:
        warn(f"unable to wait for prefix exit: {exc}; automatic exit disabled.")


def start_launcher(ctx: GameContext) -> subprocess.Popen | None:
    if not ctx.launch:
        return None
    runner = ctx.runner
    assert runner is not None
    if ctx.launch_exe is not None:
        win_exe, cwd = windows_path(ctx.prefix, ctx.launch_exe), ctx.launch_exe.parent
    else:
        relative = ctx.install.relative_to(ctx.prefix / "drive_c")
        win_exe, cwd = "C:\\" + "\\".join((*relative.parts, launcher_name(ctx.install))), ctx.install
    cmd, env = wine_run_command(runner, ctx.prefix, ctx.compat_data_dir, win_exe)
    try:
        out = child_output()
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, start_new_session=True, stdout=out,
                                stderr=subprocess.STDOUT if out is not None else None)
    except OSError as exc:
        fail(f"Unable to start {runner.name}: {exc}")
    what = "ChaosGate" if ctx.launch_exe is not None else "Launcher"
    print(f"{what} started via {runner.name} (PID {proc.pid}).", flush=True)
    if runner.kind == "proton":
        print("Note: Proton may print 'Error while copying ... amdxcffx64.dll' (an optional AMD FSR 4 "
              "file it couldn't find) and 'ntsync: up and running'. Both are harmless for this game.",
              flush=True)
    if ctx.auto_exit:
        threading.Thread(target=watch_wine, args=(ctx, env, proc), daemon=True).start()
    return proc


# --- Game window detection (X11 and XWayland) ---


def get_window_title(disp, win) -> str:
    try:
        name = win.get_wm_name()
        if name:
            return name.decode(errors="replace") if isinstance(name, bytes) else str(name)
    except Exception:  # Xlib raises many error types for vanished windows
        pass
    try:
        prop = win.get_full_property(disp.intern_atom("_NET_WM_NAME"), disp.intern_atom("UTF8_STRING"))
        if prop and prop.value:
            value = prop.value
            return value.decode(errors="replace") if isinstance(value, bytes) else str(value)
    except Exception:
        pass
    return ""


def window_pid(disp, win) -> int | None:
    try:
        prop = win.get_full_property(disp.intern_atom("_NET_WM_PID"), 0)
        if prop and len(prop.value):
            return int(prop.value[0])
    except Exception:  # Xlib raises many error types for vanished windows
        pass
    return None


def xres_client_pid(disp, win) -> int | None:
    """The host PID of the X client that created win, from the X server itself (X-Resource 1.2).

    Unlike _NET_WM_PID, which the program writes itself, the server reads this from the client's
    socket, so it is always a PID in the server's namespace. None when the server can't tell (no
    X-Resource extension, an older python-xlib, a remote client, or a window that is gone).
    """
    try:
        if not disp.has_extension("X-Resource"):
            return None
        from Xlib.ext import res
        reply = disp.res_query_client_ids([{"client": win.id, "mask": res.LocalClientPIDMask}])
        for item in reply.ids:
            if item.spec.mask == res.LocalClientPIDMask and len(item.value):
                pid = int(item.value[0])
                return pid if pid > 0 else None
    except Exception:  # Xlib raises many error types; no answer means no verification
        pass
    return None


_xres_namespace_cache: dict[int, bool] = {}


def xres_shares_pid_namespace(disp) -> bool:
    """True when the X server's client PIDs are PIDs in this process's own PID namespace.

    X-Resource reports PIDs as the server sees them. When the helper runs in another PID namespace
    than the X server (a Flatpak, a container, a sandboxed Steam), the same numbers name other
    processes here, so they prove nothing. The server is asked about this very connection: its
    answer must be our own PID. Cached per connection.
    """
    key = id(disp)
    if key not in _xres_namespace_cache:
        same = False
        try:
            if disp.has_extension("X-Resource"):
                from Xlib.ext import res
                base = disp.display.info.resource_id_base
                reply = disp.res_query_client_ids([{"client": base, "mask": res.LocalClientPIDMask}])
                same = any(item.spec.mask == res.LocalClientPIDMask and len(item.value)
                           and int(item.value[0]) == os.getpid() for item in reply.ids)
        except Exception:  # no answer means no proof
            same = False
        _xres_namespace_cache[key] = same
    return _xres_namespace_cache[key]


def _innermost_pid(pid: int) -> int | None:
    """The process's PID inside its own PID namespace (NSpid's last entry), when that differs."""
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("NSpid:"):
                ids = line.split()[1:]
                return int(ids[-1]) if len(ids) > 1 else None
    except (OSError, ValueError):
        pass
    return None


class GamePids(NamedTuple):
    """The PIDs a game window may name, kept apart: host PIDs and PIDs inside a container."""
    host: frozenset[int]
    inner: dict[int, frozenset[int]]  # PID inside its namespace -> the host PIDs it stands for


_window_pid_cache: tuple[frozenset[int], GamePids] = (frozenset(), GamePids(frozenset(), {}))


def game_window_pids(game_pids: set[int]) -> GamePids:
    """The game processes' own PIDs, and separately their PIDs inside a container's PID namespace
    (Wine there writes those into _NET_WM_PID). The two are never mixed: a namespace-local PID is
    only a number, which any other container or host process may also have."""
    global _window_pid_cache
    key = frozenset(game_pids)
    if _window_pid_cache[0] != key:
        inner: dict[int, set[int]] = {}
        for host_pid in key:
            local = _innermost_pid(host_pid)
            if local is not None:
                inner.setdefault(local, set()).add(host_pid)
        _window_pid_cache = (key, GamePids(key, {k: frozenset(v) for k, v in inner.items()}))
    return _window_pid_cache[1]


def window_wm_class(win) -> tuple[str, ...]:
    try:
        return tuple(str(part).lower() for part in (win.get_wm_class() or ()))
    except Exception:  # the window may be gone
        return ()


_PROTON_WM_CLASS = re.compile(r"steam_app_[a-z0-9_-]+")


def wm_class_is_game(wm_class: tuple[str, ...]) -> bool:
    """WM_CLASS names the game client: Wine sets it to the .exe name, Proton to steam_app_<id>.

    The caller has already checked that the window names a game process's PID; the class only
    rules out a different program that happens to have the same PID number in another namespace."""
    return any(part in GAME_EXE_NAMES or _PROTON_WM_CLASS.fullmatch(part) for part in wm_class)


def wm_class_contradicts_game(wm_class: tuple[str, ...]) -> bool:
    """WM_CLASS names a different Windows program (another .exe) than the game client."""
    return bool(wm_class) and wm_class[0].endswith(".exe") and wm_class[0] not in GAME_EXE_NAMES


def is_game_window(disp, win, game_pids: set[int], title: str | None) -> bool:
    """True only for a window of our game client in the selected prefix (fails closed).

    Nothing counts while no game process of the selected prefix runs. Where the X server reports
    which process created the window (X-Resource) and shares this process's PID namespace, that
    process must be one of game_pids. Otherwise a window naming a PID (_NET_WM_PID) must name one
    of game_pids AND have a WM_CLASS that is exactly the game client's: the PID is only a number
    the program wrote itself, and a program in another PID namespace (a Flatpak app, a container)
    can have the same number as a game process here. A PID that is both a host PID and a
    container PID of the game is ambiguous and needs the same. --title alone is never enough for
    a window with a PID. Only a window without a PID is matched by WM_CLASS or --title.
    """
    if not game_pids:
        return False
    window_title = get_window_title(disp, win).lower()
    if "launcher" in window_title:
        return False
    pids = game_window_pids(game_pids)
    wm_class = window_wm_class(win)
    pid = window_pid(disp, win)
    owner = xres_client_pid(disp, win) if xres_shares_pid_namespace(disp) else None
    if owner is not None and Path(f"/proc/{owner}").exists():
        # The server's answer is authoritative; _NET_WM_PID, if any, must agree with it.
        if owner not in pids.host or wm_class_contradicts_game(wm_class):
            return False
        return pid is None or pid == owner or owner in pids.inner.get(pid, ())
    if pid is not None:
        if pid in pids.host or pid in pids.inner:
            return wm_class_is_game(wm_class)
        return False  # another program on this system, or an unknown PID from another namespace
    if title and title.lower() in window_title:
        return True
    return any(exe in part for part in wm_class for exe in GAME_EXE_NAMES)


def focused_game_window(disp, game_pids: set[int], title: str | None):
    """The game window holding the X input focus (walking up from the focus to the root), or None."""
    try:
        root = disp.screen().root
        win = disp.get_input_focus().focus
        while hasattr(win, "id") and win.id != root.id:
            if is_game_window(disp, win, game_pids, title):
                return win
            win = win.query_tree().parent
    except Exception:
        pass
    return None


def ewmh_active_window(disp):
    """(published, window): whether the root has _NET_ACTIVE_WINDOW, and the window it names (or None)."""
    try:
        prop = disp.screen().root.get_full_property(disp.intern_atom("_NET_ACTIVE_WINDOW"), 0)
    except Exception:
        return False, None
    if prop is None:
        return False, None
    if len(prop.value) and prop.value[0]:
        return True, disp.create_resource_object("window", int(prop.value[0]))
    return True, None


UNVERIFIED_FOCUS_WARNING = (
    "Warning: this desktop doesn't tell X programs which window is in front (_NET_ACTIVE_WINDOW), so "
    "the helper can't verify that the game has focus. Mouse look, key blocking and the helper's key "
    "presses stay off here, rather than trusting XWayland's keyboard focus, which can stay on the game "
    "while another program is in front. They work in an X11 session or in gamescope (Gaming Mode).")


NESTED_GAMESCOPE_WARNING = (
    "Warning: the helper runs inside a gamescope window on your desktop, so it can't see whether that "
    "window is in front. The Wayland worker's mouse look and key blocking reach every program, so they "
    "stay off here. Start the game without gamescope, or use Gaming Mode.")


class FocusCheck(NamedTuple):
    window: object  # the focused game window, or None
    verifiable: bool  # False: strict checking found no _NET_ACTIVE_WINDOW to verify focus with


def check_game_focus(disp, game_pids: set[int], title: str | None, trust_input_focus: bool = False,
                     strict: bool = False) -> FocusCheck:
    """Which game window has focus, if any, and whether focus could be verified.

    trust_input_focus (an X11 session, or gamescope, which shows one program at a time): the X
    input focus decides. Otherwise the window manager's _NET_ACTIVE_WINDOW decides: under
    XWayland the X input focus can stay on the game while a native Wayland program is in front
    (the active window is then None or another window), so a game window holding only the input
    focus doesn't count. Without _NET_ACTIVE_WINDOW, strict checking (used on a Wayland desktop,
    where the helper grabs the keyboard or mouse) gives None; otherwise the X input focus is used.
    """
    focus_win = focused_game_window(disp, game_pids, title)
    if trust_input_focus:
        return FocusCheck(focus_win, True)
    published, active = ewmh_active_window(disp)
    if not published:
        return FocusCheck(None if strict else focus_win, not strict)
    if active is None or not is_game_window(disp, active, game_pids, title):
        return FocusCheck(None, True)
    return FocusCheck(focus_win or active, True)


# --- X11 backend ---


class EdgeToggle:
    """Fires once per key press, re-arming only after the key has been released for a moment."""

    def __init__(self, rearm_delay: float = 0.25) -> None:
        self.armed = True
        self.released_at: float | None = None
        self.rearm_delay = rearm_delay

    def update(self, is_down: bool, now: float) -> bool:
        if is_down:
            self.released_at = None
            fired = self.armed
            self.armed = False
            return fired
        if self.released_at is None:
            self.released_at = now
        if now - self.released_at >= self.rearm_delay:
            self.armed = True
        return False


def clamp(value: float, limit: float = 0.12) -> float:
    return max(-limit, min(limit, value))


def import_xlib():
    if is_dir(USER_LIBS) and str(USER_LIBS) not in sys.path:
        sys.path.append(str(USER_LIBS))  # installed by --install-xlib; system packages win
    try:
        from Xlib import X, XK, display
        from Xlib.ext import xtest
    except ImportError:
        if is_steamos():
            fail("Python Xlib is missing. SteamOS has no package manager for it, so install it for your user "
                 "(no root needed): python3 refragmented-linux.py --install-xlib")
        fail("Python Xlib is missing. On Ubuntu/Debian/Mint/Pop!_OS: sudo apt install python3-xlib; "
             "Fedora: sudo dnf install python3-xlib; Arch: sudo pacman -S python-xlib. "
             "Without root: python3 refragmented-linux.py --install-xlib")
    return X, XK, display, xtest


XLIB_PINS = (
    ("python-xlib==0.33", "c3534038d42e0df2f1392a1b30a15a4ff5fdc2b86cfa94f072bf11b10a164398"),
    ("six==1.17.0", "4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274"),
)


def handle_install_xlib() -> None:
    """Install python-xlib for this user only, into USER_LIBS (no root, works on SteamOS)."""
    with tempfile.TemporaryDirectory(prefix="refragmented-venv-") as venv:
        # Exact versions with their PyPI hashes, wheels only: nothing new or altered on PyPI is
        # installed, and no setup code runs.
        requirements = Path(venv) / "requirements.txt"
        requirements.write_text("".join(f"{pin} --hash=sha256:{digest}\n" for pin, digest in XLIB_PINS))
        print(f"Installing python-xlib into {USER_LIBS} (downloads it from PyPI)...", flush=True)
        steps = (
            [sys.executable, "-m", "venv", venv],
            [str(Path(venv) / "bin/python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
             "--upgrade", "--only-binary", ":all:", "--require-hashes", "--target", str(USER_LIBS),
             "-r", str(requirements)],
        )
        for cmd in steps:
            try:
                status = subprocess.run(cmd).returncode
            except OSError as exc:
                fail(f"could not run {cmd[0]}: {exc}")
            if status != 0:
                fail(f"'{shlex.join(cmd[:4])} ...' failed with status {status}. Check your internet connection; "
                     "if Python's venv module is missing, install python-xlib with your package manager instead.")
    print(f"Installed. The companion finds it in {USER_LIBS} automatically; --cleanup removes it.")


XAUTH_NOISE = "Xlib.xauth: warning, no xauthority details available"


def open_display(display_module):
    """Connect to X11, hiding python-xlib's harmless 'no xauthority details' notice.

    XWayland and many X servers accept local connections without an Xauthority cookie, and
    python-xlib prints that notice even when the connection then works. If authorization is
    really needed, the connection fails with its own error, which is not hidden.
    """
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            return display_module.Display()
    finally:
        for line in captured.getvalue().splitlines():
            if line.strip() and line.strip() != XAUTH_NOISE:
                print(line, flush=True)


class CameraTapper:
    """Turns one camera axis's pending movement into key taps (see CAMERA_TAP_HALF)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.active: str | None = None
        self.down = False
        self.next_toggle = 0.0

    def step(self, pending: float, neg: str, pos: str, now: float,
             hold: bool = False) -> tuple[float, str | None, bool]:
        """Return (pending, key to tap or None, whether that key is down now).

        With hold, the key stays down for as long as movement is pending instead of tapping."""
        if pending > 0.001 and self.active != pos:
            pending = max(pending, CAMERA_MIN_MOVE)
        elif pending < -0.001 and self.active != neg:
            pending = min(pending, -CAMERA_MIN_MOVE)
        wanted = pos if pending > 0.001 else neg if pending < -0.001 else None
        if hold:
            # Keep the key down through short gaps between mouse events (CAMERA_HOLD_GRACE), so
            # steady movement is one continuous hold instead of a string of long taps.
            if wanted is not None:
                self.active, self.down, self.next_toggle = wanted, True, now + CAMERA_HOLD_GRACE
            elif self.down and now >= self.next_toggle:
                self.active, self.down = None, False
            return pending, self.active, self.down
        if self.down and now < self.next_toggle:
            # Let a press that has started last its full CAMERA_TAP_HALF before stopping or
            # reversing, so the game never sees a cut-short tap.
            return pending, self.active, True
        if wanted != self.active:  # started, stopped or reversed: start the taps over
            self.active, self.down, self.next_toggle = wanted, False, 0.0
        if wanted is not None and now >= self.next_toggle:
            self.down = not self.down
            self.next_toggle = now + CAMERA_TAP_HALF
        return pending, wanted, self.down and wanted is not None


def find_deck_pads(sys_hidraw: Path = SYS_HIDRAW, dev_dir: Path = HIDRAW_DIR) -> list[Path]:
    """hidraw nodes of the Steam Deck's built-in controller (several interfaces; one sends pad reports)."""
    found = []
    for entry in sorted(sys_hidraw.glob("hidraw*")):
        try:
            uevent = (entry / "device/uevent").read_text()
        except OSError:
            continue
        if DECK_HID_ID in uevent.upper():
            found.append(dev_dir / entry.name)
    return found


class StickReader:
    """--camera-feel stick: the Deck's right trackpad position as a held left/right turn."""

    def __init__(self, sys_hidraw: Path = SYS_HIDRAW, dev_dir: Path = HIDRAW_DIR) -> None:
        self.sys_hidraw, self.dev_dir = sys_hidraw, dev_dir
        self.fds: dict[Path, int] = {}
        self.active: Path | None = None  # the node that sent pad reports
        self.unreadable: list[Path] = []
        self.value = 0.0  # -1 (left edge) .. 1 (right edge); 0 when not touched
        self.direction = 0
        self.next_scan = 0.0

    def scan(self, now: float) -> None:
        if now < self.next_scan:
            return
        self.next_scan = now + 2.0
        self.unreadable = []
        for path in find_deck_pads(self.sys_hidraw, self.dev_dir):
            if path in self.fds:
                continue
            try:
                self.fds[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                self.unreadable.append(path)

    def close(self) -> None:
        for fd in self.fds.values():
            with contextlib.suppress(OSError):
                os.close(fd)
        self.fds.clear()

    def feed(self, report: bytes) -> None:
        if len(report) < DECK_REPORT_SIZE or report[:4] != DECK_REPORT_HEADER:
            return
        byte, mask = DECK_RPAD_TOUCH
        if report[byte] & mask:
            x = int.from_bytes(report[DECK_RPAD_X:DECK_RPAD_X + 2], "little", signed=True)
            self.value = max(-1.0, min(1.0, x / 32767))
        else:
            self.value = 0.0

    def step(self, now: float) -> int:
        """Read pending reports; return -1 or 1 while a turn key should be held, else 0."""
        self.scan(now)
        for path, fd in list(self.fds.items()):
            for _ in range(64):  # hidraw returns one report per read
                try:
                    report = os.read(fd, DECK_REPORT_SIZE)
                except BlockingIOError:
                    break
                except OSError:  # the controller went away: rescan soon
                    with contextlib.suppress(OSError):
                        os.close(fd)
                    del self.fds[path]
                    self.next_scan = 0.0
                    break
                if not report:
                    break
                if report[:4] == DECK_REPORT_HEADER:
                    self.active = path
                self.feed(report)
        magnitude = abs(self.value)
        if magnitude <= (STICK_RELEASE if self.direction else STICK_ENGAGE):
            self.direction = 0
        else:
            self.direction = 1 if self.value > 0 else -1
        return self.direction


GENERIC_EVENT = 35  # X11 GenericEvent, which carries XInput2 events
RAW_BUTTON_EVENTS = (15, 16)  # XI_RawButtonPress, XI_RawButtonRelease


def watch_raw_buttons(d) -> bool:
    """Ask for XInput2 raw button events (mouse buttons and the wheel) on the root window.

    Raw events arrive even while another client holds the pointer grab, which is how mouse look
    without a grab still reads clicks and the wheel. Needs XInput 2.1 or newer; returns False when
    it isn't available, and nothing else changes then.
    """
    try:
        from Xlib.ext import xinput
        from Xlib.protocol import rq
        info = d.query_extension("XInputExtension")
        if not info:
            return False
        version = xinput.XIQueryVersion(display=d.display, opcode=info.major_opcode, major_version=2, minor_version=2)
        if (version.major_version, version.minor_version) < (2, 1):
            return False
        raw_data = rq.Struct(xinput.DEVICEID("deviceid"), rq.Card32("time"), rq.Card32("detail"),
                             xinput.DEVICEID("sourceid"), rq.Card16("valuators_len"), rq.Card32("flags"), rq.Pad(4))
        for evtype in RAW_BUTTON_EVENTS:
            d.ge_add_event_data(info.major_opcode, evtype, raw_data)
        d.screen().root.xinput_select_events(
            [(xinput.AllMasterDevices, xinput.RawButtonPressMask | xinput.RawButtonReleaseMask)])
        d.sync()
        return True
    except Exception:  # an older python-xlib or X server: keep working without it
        return False


def run_x11(ctx: GameContext, settings: Settings, session_type: str) -> None:
    X, XK, display, xtest = import_xlib()
    from Xlib import error as xerror
    try:
        d = open_display(display)
    except Exception as exc:  # Xlib raises several unrelated exception types here
        fail(
            f"Cannot connect to X11: {exc}. Run from your graphical desktop "
            "(X11 recommended; try --backend evdev if running on Wayland)."
        )
    if not d.has_extension("XTEST"):
        d.close()
        fail("The X11 server does not support XTEST.")
    if session_type == "wayland" and not (is_steamos() or in_gamescope_session()):
        print(
            "Warning: Wayland detected with X11 backend. Mouse capture may require --backend evdev or an X11 session.",
            flush=True,
        )
    # Game keys the helper sends (fixed: they are the game's own keymap).
    keys = {k: d.keysym_to_keycode(XK.string_to_keysym(k)) for k in GAME_KEYS + BUTTON_KEYS}
    missing = [k for k in GAME_KEYS if not keys[k]]
    if missing:
        d.close()
        fail(f"The keyboard layout has no keycode for: {', '.join(missing)}")
    for k in BUTTON_KEYS:
        if not keys[k]:
            warn(f"the keyboard layout has no key for '{k}'; the {k.upper()} button actions can't send it.")
            del keys[k]
    blocked_codes = [keys[k] for k in GAME_KEYS]  # --block-real-keys never touches BUTTON_KEYS
    # Inputs from the key bindings: keyboard keycodes and mouse button numbers per action.
    input_codes: dict[str, list[int]] = {}
    input_buttons: dict[str, set[int]] = {}
    for action, names in settings.bindings.items():
        input_codes[action], input_buttons[action] = [], set()
        for name in names:
            source = INPUTS[name][0]
            if isinstance(source, tuple):
                input_buttons[action].add(source[1])
                continue
            code = d.keysym_to_keycode(XK.string_to_keysym(source))
            if code:
                input_codes[action].append(code)
            else:
                warn(f"the keyboard layout has no key for '{name}'; it won't trigger {action}.")
    if not input_codes["capture"]:
        d.close()
        fail("None of the keys bound to 'capture' exist on this keyboard layout. "
             "Run --reset-bindings capture or bind another key.")
    modifier_codes = {
        name: [c for c in (d.keysym_to_keycode(XK.string_to_keysym(f"{name}_L")),
                           d.keysym_to_keycode(XK.string_to_keysym(f"{name}_R"))) if c]
        for name in ("Shift", "Control")
    }

    y_sign = -1 if settings.invert_y else 1
    held: set[str] = set()
    enabled = False
    mouse_down: set[int] = set()  # mouse buttons held during capture
    wheel_seen = False  # logged once, so last-run.log shows whether scroll input arrives at all
    rem = [0.0, 0.0]
    taps = [CameraTapper(), CameraTapper()]
    stick = StickReader() if settings.camera_feel == "stick" else None
    stick_logged: set[int] = set()
    if stick is not None:
        stick.scan(time.monotonic())
        if stick.fds:
            print("Turning left/right with the right trackpad like a stick (--camera-feel stick): touch left or "
                  "right of its centre to turn, lift or return to the centre to stop.", flush=True)
        else:
            where = (f"{', '.join(map(str, stick.unreadable))} can't be read by your user"
                     if stick.unreadable else "no Steam Deck controller was found")
            print(f"Note: --camera-feel stick: {where}. It reads the Steam Deck's right trackpad; until it "
                  "is found the mouse turns the camera left and right.", flush=True)
    focus_lost_at = 0.0  # when the game window lost focus during mouse look (FOCUS_LOSS_GRACE)
    hold_camera = settings.camera_keys == "hold"
    last_tick = time.monotonic()
    retry_until = 0.0
    next_retry = 0.0
    cx = cy = 0
    px = py = 0  # last pointer position seen (or warped to) during capture
    pointer_grabbed = False  # False while mouse look runs without a grab (see GRAB_FALLBACK_AFTER)
    capture_started = 0.0
    no_grab_explained = edge_reported = False
    gw = gh = 0
    gamescope = in_gamescope_session()
    # In an X11 session (or gamescope) the X input focus is authoritative; under XWayland on a
    # Wayland desktop the window manager's active window must agree (see check_game_focus).
    trust_input_focus = gamescope or session_type != "wayland"
    # On a Wayland desktop focus is checked strictly (no fallback to the X input focus), and the
    # pointer grab ends the moment the game loses focus (see suspend_capture).
    strict_focus = not trust_input_focus
    unverified_warned = False
    capture_suspended = False  # mouse look is on, but its grab is lifted while the game lacks focus
    last_warp = 0.0
    first_input_at = 0.0  # gamescope: virtual input waits until this time
    first_input_logged = False
    f8 = EdgeToggle()
    f9 = EdgeToggle()
    scroll_zoom = settings.scroll_zoom
    scroll_step = settings.scroll_step
    game_pids: set[int] = set()
    game_seen = False
    next_pid_scan = 0.0

    block_win = None  # the game window whose real game-key presses are blocked (--block-real-keys)

    def ignore_error(*_args) -> None:  # the window may vanish between checks
        return None

    unblocked: set[str] = set()  # game keys whose grab another program holds: blocking is partial

    def grab_key(win, k: str) -> bool:
        """Grab one game key on the game window; False when another program already holds it."""
        catcher = xerror.CatchError()
        win.grab_key(keys[k], X.AnyModifier, False, X.GrabModeAsync, X.GrabModeAsync, onerror=catcher)
        d.sync()
        return not isinstance(catcher.get_error(), xerror.BadAccess)

    def report_unblocked(failed: set[str]) -> None:
        nonlocal unblocked
        if failed == unblocked:
            return
        if failed:
            print(f"Warning: blocking is partial: real {', '.join(k.upper() for k in sorted(failed))} presses still "
                  "reach the game, because another program has already grabbed those keys.", flush=True)
        elif unblocked:
            print("Blocking real game keys: all keys blocked again.", flush=True)
        unblocked = failed

    def grab_game_keys(win, grab: bool) -> None:
        if not grab:
            for code in blocked_codes:
                win.ungrab_key(code, X.AnyModifier, onerror=ignore_error)
            d.sync()
            return
        report_unblocked({k for k in GAME_KEYS if not grab_key(win, k)})

    def set_block(win) -> None:
        """Block real game-key presses on this window (None: block nothing).

        A passive key grab on the game window sends real presses of those keys to the helper
        instead of the game, and only while the game window has focus.
        """
        nonlocal block_win
        if (block_win.id if block_win else None) == (win.id if win else None):
            return
        if block_win is not None:
            grab_game_keys(block_win, False)
        if win is not None:
            grab_game_keys(win, True)
        block_win = win

    def key(k: str, on: bool) -> None:
        nonlocal first_input_logged
        if on == (k in held) or k not in keys:
            return
        if on and gamescope and time.monotonic() < first_input_at:
            return  # retried on the next tick
        if on and not first_input_logged:
            first_input_logged = True
            print(f"Sending the first virtual key press ({k}).", flush=True)
        grabbed = block_win is not None and k in GAME_KEYS and k not in unblocked
        if block_win is not None:
            # A real blocked key held right now has turned its passive grab into an active
            # keyboard grab, which would send the helper's own press to the helper instead of
            # the game: end it first (a no-op when there is none).
            d.ungrab_keyboard(X.CurrentTime)
        if grabbed:
            # Lift the grab for this one key so the helper's own press reaches the game. For
            # these few milliseconds a real press of the same key can reach the game too; see
            # "Blocking real game keys" in the README.
            block_win.ungrab_key(keys[k], X.AnyModifier, onerror=ignore_error)
            d.sync()
        xtest.fake_input(d, X.KeyPress if on else X.KeyRelease, keys[k])
        d.sync()
        if grabbed and not grab_key(block_win, k):
            report_unblocked(unblocked | {k})
        if on:
            held.add(k)
        else:
            held.discard(k)

    def release() -> None:
        for k in list(held):
            key(k, False)
        for tapper in taps:
            tapper.reset()

    def code_down(n: int, bitmap) -> bool:
        return bool(bitmap[n // 8] & (1 << (n % 8)))

    def action_key_down(action: str, bitmap) -> bool:
        return any(code_down(n, bitmap) for n in input_codes[action])

    def modifier_down(name: str, bitmap) -> bool:
        return any(code_down(n, bitmap) for n in modifier_codes[name])

    # XWayland ignores pointer warps unless it can lock the Wayland pointer, which it does only
    # while the cursor is hidden (XFixes) and the pointer is confined to the window by the grab.
    # Without this the pointer drifts to the screen edge in Steam Deck Desktop and Gaming Mode.
    # XFixes hiding is per client, so the cursor comes back by itself if the helper dies.
    can_hide_cursor = d.has_extension("XFIXES")
    if can_hide_cursor:
        d.xfixes_query_version()
    hidden_cursor_window = None
    raw_buttons = watch_raw_buttons(d)  # mouse buttons and the wheel while another client holds the grab

    def set_cursor_hidden(win) -> None:
        """Hide the cursor over win while mouse look is on; None shows it again."""
        nonlocal hidden_cursor_window
        if hidden_cursor_window is not None:
            try:
                hidden_cursor_window.xfixes_show_cursor()
            except Exception:  # the window may already be gone
                pass
            hidden_cursor_window = None
        if win is not None and can_hide_cursor:
            try:
                win.xfixes_hide_cursor()
                hidden_cursor_window = win
            except Exception:
                pass

    def grab_pointer(win) -> int:
        return win.grab_pointer(
            False,
            X.PointerMotionMask | X.ButtonPressMask | X.ButtonReleaseMask,
            X.GrabModeAsync,
            X.GrabModeAsync,
            win,
            X.NONE,
            X.CurrentTime,
        )

    def suspend_capture() -> None:
        """Focus lost: hand the mouse back at once, keeping mouse look on for FOCUS_LOSS_GRACE."""
        nonlocal capture_suspended
        if not enabled or capture_suspended:
            return
        capture_suspended = True
        set_cursor_hidden(None)
        if pointer_grabbed:
            d.ungrab_pointer(X.CurrentTime)
        d.sync()

    def resume_capture(win) -> bool:
        """Focus back within FOCUS_LOSS_GRACE: grab and centre the pointer again (False: failed)."""
        nonlocal capture_suspended, gw, gh, cx, cy, px, py, last_warp
        capture_suspended = False
        if pointer_grabbed and grab_pointer(win) != X.GrabSuccess:
            return False
        g = win.get_geometry()
        gw, gh = g.width, g.height
        cx, cy = gw // 2, gh // 2
        set_cursor_hidden(win)
        win.warp_pointer(cx, cy)
        d.sync()
        px, py, last_warp = cx, cy, time.monotonic()
        return True

    def stop_capture() -> None:
        nonlocal enabled, retry_until, capture_suspended
        retry_until = 0.0
        release()
        mouse_down.clear()
        if enabled:
            enabled = False
            set_cursor_hidden(None)
            if pointer_grabbed and not capture_suspended:
                d.ungrab_pointer(X.CurrentTime)
            capture_suspended = False
            d.sync()
            # Drop button events still queued from the grab, so they can't count at the next capture.
            while d.pending_events():
                d.next_event()

    launcher = start_launcher(ctx)
    print(f"X11 backend active. Focus the game and use {describe_bindings(settings.bindings)}. "
          "Ctrl+C here exits.", flush=True)
    if settings.block_real_keys != "off":
        print(block_message(settings.block_real_keys), flush=True)
    if is_steamos():
        print(STEAM_DECK_TOGGLE_HINT, flush=True)
    if not hold_camera:
        print("Camera keys are tapped (--camera-keys tap); --camera-keys hold is smoother in the current game.",
              flush=True)
    # Ctrl+C sets a flag instead of interrupting an X request halfway, which would leave the
    # connection unusable for the cleanup below (releasing keys, grabs and the pointer).
    stop_requested = threading.Event()
    stop_signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)  # Ctrl+C, kill, closing the terminal
    previous_handlers = {sig: signal.signal(sig, lambda *_: stop_requested.set()) for sig in stop_signals}
    try:
        while not stop_requested.is_set():
            if ctx.exited.is_set():
                print("Wine/Proton prefix closed. Exiting helper.", flush=True)
                break
            if launcher is not None:
                launcher.poll()
            now = time.monotonic()
            if now >= next_pid_scan:
                next_pid_scan = now + 1.0
                game_pids = find_game_pids(ctx.matcher)
                if game_pids:
                    game_seen = True
                elif game_seen:
                    game_seen = False
                    if enabled or retry_until:
                        stop_capture()
                        print("Game exited. Mouse look: False", flush=True)
            check = check_game_focus(d, game_pids, settings.title, trust_input_focus, strict_focus)
            w = check.window
            if game_pids and not check.verifiable and not unverified_warned:
                unverified_warned = True
                print(UNVERIFIED_FOCUS_WARNING, flush=True)
            if w and gamescope and not first_input_at:
                first_input_at = now + GAMESCOPE_FIRST_INPUT_DELAY  # the game window is ready first
            bitmap = d.query_keymap()
            f8_down = action_key_down("capture", bitmap)
            f8_pressed = f8.update(f8_down, now)
            f9_pressed = f9.update(action_key_down("scroll_mode", bitmap), now)
            if w and f9_pressed:
                if modifier_down("Shift", bitmap) or modifier_down("Control", bitmap):
                    scroll_step = adjust_scroll_step(scroll_step, faster=modifier_down("Shift", bitmap))
                    save_scroll_step(scroll_step)
                else:
                    scroll_zoom = not scroll_zoom
                    rem[1] = 0.0
                    key("i", False)
                    key("k", False)
                    print(f"Scroll zoom (I/K on wheel): {scroll_zoom}", flush=True)
                    if scroll_zoom and not enabled:
                        print("Note: the scroll wheel is only read while mouse look is on; "
                              "turn mouse look on too.", flush=True)
            if not w and (f8_pressed or f9_pressed):
                # Diagnostic for last-run.log: the key arrived, but no game window had focus.
                action = "capture" if f8_pressed else "scroll_mode"
                what = "mouse look" if f8_pressed else "scroll zoom"
                state = (f"game running (PIDs: {sorted(game_pids)}) but its window doesn't have focus"
                         if game_pids else "the game isn't running yet")
                print(f"Ignored {'/'.join(settings.bindings.get(action, [])) or action} ({what}): {state}.",
                      flush=True)
            if not w:
                if enabled and not focus_lost_at:
                    focus_lost_at = now
                    release()  # no keys stay down while another window may have focus
                    if strict_focus:
                        suspend_capture()
                if not enabled or now - focus_lost_at >= FOCUS_LOSS_GRACE:
                    if enabled:
                        print("Mouse look: False (game window lost focus)", flush=True)
                    stop_capture()
                    focus_lost_at = 0.0
            elif f8_pressed:
                if enabled or retry_until:
                    stop_capture()
                    print("Mouse look: False", flush=True)
                else:
                    retry_until = now + 3.0
                    next_retry = capture_started = now
            if w:
                focus_lost_at = 0.0
                if capture_suspended and not resume_capture(w):
                    stop_capture()
                    print("Mouse look: False (the pointer grab couldn't be taken back after a focus change)",
                          flush=True)
            if w and retry_until and now >= next_retry and f8.armed and not f8_down:
                result = grab_pointer(w)
                no_grab = result == X.AlreadyGrabbed and now - capture_started >= GRAB_FALLBACK_AFTER
                if result == X.GrabSuccess or no_grab:
                    retry_until = 0.0
                    enabled = True
                    pointer_grabbed = result == X.GrabSuccess
                    edge_reported = False
                    g = w.get_geometry()
                    gw, gh = g.width, g.height
                    cx = g.width // 2
                    cy = g.height // 2
                    set_cursor_hidden(w)
                    w.warp_pointer(cx, cy)
                    d.sync()
                    px, py, last_warp = cx, cy, now
                    rem = [0.0, 0.0]
                    if pointer_grabbed:
                        print("Mouse look: True", flush=True)
                    else:
                        print("Mouse look: True (without a pointer grab: the mouse is held by another program, "
                              "most likely the game)", flush=True)
                        if not no_grab_explained:
                            no_grab_explained = True
                            if raw_buttons:
                                print("Note: the camera follows the mouse, and mouse buttons and the wheel are read "
                                      "through XInput2, but the game also receives them itself in this mode.",
                                      flush=True)
                            else:
                                print("Note: the camera still follows the mouse, but the mouse buttons and the wheel "
                                      "go straight to the game in this mode (XInput2 2.1 is not available), so "
                                      "mouse-button bindings and wheel scroll zoom don't work. Keyboard bindings "
                                      "still do.", flush=True)
                elif result in (X.AlreadyGrabbed, X.GrabFrozen) and now < retry_until:
                    next_retry = now + 0.1
                else:
                    retry_until = 0.0
                    print("Pointer grab failed:", result, flush=True)
                    print("Mouse look: False", flush=True)
                    print("Hint: another program may be holding the mouse (the game itself, a screenshot tool, "
                          "an open menu, or a drag). Close it and press the capture key again.", flush=True)
            if retry_until and now >= retry_until:
                retry_until = 0.0
                print("Mouse look: False (capture timed out)", flush=True)

            mode = settings.block_real_keys
            if mode != "off":
                set_block(w if w and (mode == "always" or (mode == "mouselook" and enabled)) else None)
            while d.pending_events():
                event = d.next_event()
                if event.type == X.KeyPress:
                    # A blocked real key press: end the grab it started at once, so the helper's
                    # own key presses keep reaching the game while the real key is held.
                    d.ungrab_keyboard(X.CurrentTime)
                    continue
                if raw_buttons and event.type == GENERIC_EVENT and getattr(event, "evtype", None) in RAW_BUTTON_EVENTS:
                    if pointer_grabbed:
                        continue  # the grab delivers the same clicks as core events
                    pressed, button = event.evtype == RAW_BUTTON_EVENTS[0], event.data.detail
                elif event.type in (X.ButtonPress, X.ButtonRelease):
                    pressed, button = event.type == X.ButtonPress, event.detail
                else:
                    continue
                if not (enabled and w):
                    continue
                if button in (4, 5):  # scroll wheel up/down
                    if not wheel_seen:
                        wheel_seen = True
                        print("Scroll wheel input received.", flush=True)
                    if scroll_zoom and pressed:
                        direction = -1 if (button == 4) ^ settings.invert_y else 1
                        hold = scroll_notch_hold(settings.sensitivity, scroll_step)
                        rem[1] = clamp(rem[1] + direction * hold, SCROLL_MAX_HOLD)
                    continue
                if pressed:
                    mouse_down.add(button)
                else:
                    mouse_down.discard(button)
            if enabled and w:
                pointer = w.query_pointer()
                if not edge_reported and not (0 < pointer.win_x < gw - 1 and 0 < pointer.win_y < gh - 1):
                    edge_reported = True  # diagnostic for last-run.log: re-centring didn't keep up
                    print(f"Note: the pointer reached the game window's edge ({pointer.win_x}, {pointer.win_y}); "
                          "re-centring it may not be working here.", flush=True)
                dx = pointer.win_x - px
                dy = pointer.win_y - py
                px, py = pointer.win_x, pointer.win_y
                off_x, off_y = px - cx, py - cy
                if (off_x or off_y) and (not gamescope or now - last_warp >= GAMESCOPE_WARP_INTERVAL
                                         or max(abs(off_x), abs(off_y)) > GAMESCOPE_WARP_MARGIN):
                    w.warp_pointer(cx, cy)
                    d.sync()
                    px, py, last_warp = cx, cy, now
                rem[0] = clamp(rem[0] + dx * settings.sensitivity * 0.003)
                if not scroll_zoom:
                    rem[1] = clamp(rem[1] + dy * settings.sensitivity * 0.003 * y_sign)
                now = time.monotonic()
                elapsed = min(0.1, now - last_tick)
                last_tick = now
                turn = stick.step(now) if stick is not None else 0
                stick_turn = stick is not None and stick.active is not None
                if turn and turn not in stick_logged:
                    stick_logged.add(turn)  # once per direction, so last-run.log shows the mapping
                    print(f"Stick: {'right' if turn > 0 else 'left'} (trackpad x = {stick.value:+.2f}, "
                          f"holding {'L' if turn > 0 else 'J'}).", flush=True)
                if stick_turn:
                    key("j", turn < 0)
                    key("l", turn > 0)
                    rem[0] = 0.0
                for index, neg, pos in [(0, "j", "l"), (1, "i", "k")]:
                    if index == 0 and stick_turn:
                        continue
                    rem[index], active, tap_down = taps[index].step(rem[index], neg, pos, now, hold_camera)
                    key(neg, active == neg and tap_down)
                    key(pos, active == pos and tap_down)
                    v = rem[index]
                    rem[index] = max(0, v - elapsed) if v > 0 else min(0, v + elapsed)
            if w:
                # Face buttons: bound keys work whenever the game has focus (as Tab and Space
                # always did); bound mouse buttons only during capture.
                for action, info in ACTIONS.items():
                    if info.output is not None:
                        key(info.output, action_key_down(action, bitmap)
                            or (enabled and bool(mouse_down & input_buttons[action])))
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    finally:
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
        release()
        set_block(None)
        set_cursor_hidden(None)
        d.ungrab_pointer(X.CurrentTime)
        d.sync()
        d.close()
        if stick is not None:
            stick.close()
        if stop_requested.is_set():
            print("Stop requested (Ctrl+C, or Steam's Exit game). Keys and pointer released.", flush=True)


# --- Wayland (evdev worker) backend ---

# Worker messages that get a one-time hint, with what usually fixes them.
WORKER_HINTS = (
    ("(missing keyboard or mouse)",
     "the worker found no separate keyboard or relative mouse. Check that both are plugged in; a device "
     "that reports keyboard and mouse on one node isn't used as the keyboard."),
    ("(mouse grab failed)",
     "another program has exclusive use of the mouse (for example a remapper such as input-remapper "
     "or a running game streaming tool). Close it and press the capture key again."),
    ("(game window not focused)",
     "click the game window first; the launcher window doesn't count."),
)


def ensure_wayland_worker_installed(interactive: bool) -> None:
    """Offer to run the installer next to this script when the worker is missing."""
    if is_file(WORKER_PATH):
        return
    helper = companion_path().parent / WORKER_SCRIPT_NAME
    if not is_file(helper):
        fail(f"Wayland input worker not installed and {WORKER_SCRIPT_NAME} was not found next to "
             f"{companion_path().name}. Run: sudo sh {WORKER_SCRIPT_NAME} --install")
    if not interactive:
        fail(f"Wayland input worker not installed. Run: sudo sh {shlex.quote(str(helper))} --install")

    print(f"\nWayland input worker is not installed ({WORKER_PATH}).", flush=True)
    print(f"Found installer: {helper}", flush=True)
    options = [
        "Install Wayland worker now (password required at each launch)",
        "Install Wayland worker with scoped passwordless sudoers rule (asks you to confirm)",
        "Cancel and exit",
    ]
    choice = prompt_choice("Choose an option:", options)
    if choice == 2:
        fail("Wayland worker installation cancelled.")
    status = run_worker_script(helper, "--install" if choice == 0 else "--install-passwordless")
    if status != 0 or not is_file(WORKER_PATH):
        fail(f"Wayland worker installation failed (exit code {status}).")


def wayland_worker_missing(settings: Settings, prefix: Path, interactive: bool) -> str:
    """At launch on Wayland with the worker not installed: what to do instead of stopping.

    "install" (installed now; the worker starts), "mod" (Mouse Look & Buttons switched back on in ChaosGate, which does
    the input in game), "once" (this start without the Wayland input control) or "off" (the same, and the setting is
    saved off for future starts; the GUI's Controls tab has it as "Wayland key and mouse bindings")."""
    mod_off = (settings.launch_with == "chaosgate"
               and mod_input_state(prefix, settings.launch_with, settings.chaosgate_dir) == "off")
    helper = companion_path().parent / WORKER_SCRIPT_NAME
    if not interactive:
        if mod_off:
            fail("Wayland input worker not installed, and Mouse Look & Buttons is installed but switched off in "
                 f"ChaosGate. Switch it on in game (Insert), install the worker (sudo sh {shlex.quote(str(helper))} "
                 "--install), or start without Wayland input: --no-input-once (this time) or --no-wayland-input "
                 "(saved).")
        fail(f"Wayland input worker not installed. Install it (sudo sh {shlex.quote(str(helper))} --install), or "
             "start without Wayland input: --no-input-once (this time) or --no-wayland-input (saved).")

    print(f"\nThe Wayland input worker is not installed ({WORKER_PATH}).", flush=True)
    if mod_off:
        print("Mouse Look & Buttons is installed in ChaosGate but switched off, so the companion would do the keys "
              "and mouse itself, which on Wayland needs the worker.", flush=True)
    options: list[tuple[str, str]] = []
    if mod_off:
        options.append(("mod", "Switch Mouse Look & Buttons back on and start (no worker needed)"))
    if is_file(helper):
        options.append(("install", "Install the Wayland worker now (password required at each launch)"))
        options.append(("install-pw", "Install the Wayland worker with a scoped passwordless sudoers rule "
                                      "(asks you to confirm)"))
    options.append(("once", "Start without Wayland input handling, this time only"))
    options.append(("off", "Start without Wayland input handling, and keep it off for future starts "
                           "(Controls tab: Wayland key and mouse bindings, or --wayland-input, turns it back on)"))
    options.append(("cancel", "Cancel and exit"))
    key = options[prompt_choice("Choose an option:", [label for _k, label in options])][0]
    if key == "cancel":
        fail("Cancelled: the Wayland worker isn't installed.")
    if key == "mod":
        folder = find_chaosgate(prefix, settings.chaosgate_dir)
        try:
            if folder is None:
                raise ValueError("ChaosGate wasn't found")
            set_chaosgate_plugin_enabled(chaosgate_home(folder, prefix), MOD_INPUT_PLUGIN, True)
        except (OSError, ValueError) as exc:
            fail(f"Could not switch Mouse Look & Buttons on: {exc}")
        print("Mouse Look & Buttons is switched on in ChaosGate.", flush=True)
        return "mod"
    if key == "off":
        if update_saved_setting("wayland_input", False):
            print(f"Saved: Wayland key and mouse bindings off ({CONFIG_PATH}). Turn them on again in the companion's "
                  "Controls tab or with --wayland-input.", flush=True)
        return "off"
    if key == "once":
        return "once"
    status = run_worker_script(helper, "--install" if key == "install" else "--install-passwordless")
    if status != 0 or not is_file(WORKER_PATH):
        fail(f"Wayland worker installation failed (exit code {status}).")
    return "install"


def installed_worker_version() -> str | None:
    try:
        text = WORKER_PATH.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"^WORKER_VERSION = '([^']+)'", text, re.MULTILINE)
    return match.group(1) if match else None


def check_worker_version(interactive: bool) -> bool:
    """Offer a reinstall when the installed worker is older or newer than this companion expects.

    Returns True when the installed worker matches this companion.
    """
    installed = installed_worker_version()
    if installed == WORKER_VERSION:
        return True
    found = f"version {installed}" if installed else "an older version"
    print(f"The installed Wayland worker is {found}; this companion expects version {WORKER_VERSION}. "
          "Camera taps, scroll speed keys and key bindings need the matching worker.", flush=True)
    script = companion_path().parent / WORKER_SCRIPT_NAME
    if not interactive or not is_file(script):
        print("Run: python3 refragmented-linux.py --reinstall-worker", flush=True)
        return False
    if ask_yes_no(f"Reinstall the worker now with sudo sh {script} --reinstall? [Y/n]: ", default=True):
        status = run_worker_script(script, "--reinstall")
        if status != 0:
            warn(f"{WORKER_SCRIPT_NAME} --reinstall exited with status {status}; continuing with the installed worker.")
            return False
        return installed_worker_version() == WORKER_VERSION
    return False


class WorkerOutput:
    """Reads the worker's output on a thread: the startup lines first, then its messages."""

    def __init__(self, worker: subprocess.Popen, on_line) -> None:
        self.worker = worker
        self.on_line = on_line
        self.started = threading.Event()
        self.ready = threading.Event()
        self.closed = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="worker-output")

    def start(self) -> None:
        self.thread.start()

    def join(self, timeout: float) -> None:
        if self.thread.is_alive():
            self.thread.join(timeout)

    def _run(self) -> None:
        try:
            for raw in iter(self.worker.stdout.readline, b""):
                text = raw.decode(errors="replace").rstrip("\r\n")
                if not self.ready.is_set():
                    if text == WORKER_STARTED_LINE:
                        self.started.set()
                    elif text == WORKER_READY_LINE:
                        self.ready.set()
                    else:
                        print(text, flush=True)
                    continue
                self.on_line(text)
        except (OSError, ValueError):
            pass
        finally:
            self.closed.set()


def wait_for_worker(worker: subprocess.Popen, output: WorkerOutput, passwordless: bool,
                    start_timeout: float = WORKER_START_TIMEOUT, init_timeout: float = WORKER_INIT_TIMEOUT) -> str | None:
    """Wait until the worker is ready; None then, otherwise what went wrong."""
    begun = time.monotonic()
    init_deadline = None
    while not output.ready.is_set():
        if output.closed.is_set() or worker.poll() is not None:
            if output.ready.wait(0.3):  # READY may still be on its way through the pipe
                break
            return "exited during startup"
        now = time.monotonic()
        if output.started.is_set():
            if init_deadline is None:
                init_deadline = now + init_timeout
            if now >= init_deadline:
                return f"did not finish starting within {init_timeout:g} s"
        elif passwordless and now - begun >= start_timeout:
            return f"was not started by sudo within {start_timeout:g} s"
        output.ready.wait(0.1)
    return None


def stop_worker(worker: subprocess.Popen, grace: float = 2.0) -> None:
    """Stop the worker for good: close its input (it exits and releases everything), then signal it."""
    with contextlib.suppress(OSError, ValueError):
        worker.stdin.close()
    for step in (worker.terminate, worker.kill):
        if worker.poll() is not None:
            return
        with contextlib.suppress(OSError):
            step()
        try:
            worker.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue
    warn("the Wayland input worker did not exit; it releases all input by itself once its heartbeat stops.")


def run_evdev(ctx: GameContext, settings: Settings, interactive: bool) -> None:
    if os.geteuid() == 0:
        fail("Run the companion as your normal desktop user, not root.")
    if is_steamos():
        fail("The Wayland input worker is not supported on SteamOS (its system files are read-only and get "
             "replaced by updates). Use --backend x11 (or auto): games run in XWayland on the Steam Deck.")
    if settings.camera_feel != "follow":
        print("Note: --camera-feel stick works with the X11 backend only; the Wayland worker uses follow.",
              flush=True)
    sudo = shutil.which("sudo")
    if not sudo:
        fail("sudo is required to authorize and install the Wayland input worker.")
    ensure_wayland_worker_installed(interactive)
    worker_current = check_worker_version(interactive)
    if not worker_current and changed_bindings(settings.bindings):
        warn("the installed worker is too old for custom key bindings; using the default bindings until it is reinstalled.")
        settings = dataclasses.replace(settings, bindings=dict(DEFAULT_BINDINGS))
    if not worker_current and settings.block_real_keys != "off":
        warn("the installed worker is too old for --block-real-keys; real key presses are not blocked "
             "until it is reinstalled.")
        settings = dataclasses.replace(settings, block_real_keys="off")
    if not worker_current and settings.camera_keys != "tap":
        warn("the installed worker is too old for --camera-keys hold; camera keys are tapped until it is "
             "reinstalled (python3 refragmented-linux.py --reinstall-worker).")
        settings = dataclasses.replace(settings, camera_keys="tap")

    # The game runs under XWayland, so focus is checked through the X11 protocol.
    x11_disp = None
    if os.environ.get("DISPLAY"):
        _, _, display, _ = import_xlib()
        try:
            x11_disp = open_display(display)
        except Exception:
            x11_disp = None
    if x11_disp is None:
        fail("Cannot verify game window focus on Wayland: no XWayland display. "
             "Install python3-xlib and run from your desktop session.")

    args = worker_args(settings)
    passwordless = can_run_worker_passwordless(sudo)
    command = [sudo, "-n" if passwordless else "-k", "-u", WORKER_ACCOUNT, "-H", "--", *args]
    if passwordless:
        print("Starting the isolated Wayland input worker via scoped passwordless rule. "
              "Wine/Proton will run as your normal user.", flush=True)
    else:
        print("Authorizing the isolated Wayland input worker (password required). "
              "Wine/Proton will run as your normal user.", flush=True)
    try:
        worker = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=child_output())
    except OSError as exc:
        x11_disp.close()
        fail(f"Unable to start the Wayland input worker: {exc}")

    assert worker.stdin is not None and worker.stdout is not None

    hinted: set[str] = set()

    def worker_line(text: str) -> None:
        if text.startswith(WORKER_SCROLL_STEP_PREFIX):
            try:
                step = float(text[len(WORKER_SCROLL_STEP_PREFIX):])
            except ValueError:
                return
            if math.isfinite(step) and MIN_SCROLL_STEP <= step <= MAX_SCROLL_STEP:
                save_scroll_step(step)
            return
        print(text, flush=True)
        for pattern, hint in WORKER_HINTS:
            if pattern in text and pattern not in hinted:
                hinted.add(pattern)
                print(f"Hint: {hint}", flush=True)

    output = WorkerOutput(worker, worker_line)
    output.start()

    def send(message: bytes) -> bool:
        try:
            os.write(worker.stdin.fileno(), message)
            return True
        except (OSError, ValueError):
            return False

    try:
        problem = wait_for_worker(worker, output, passwordless)
        if problem:
            stop_worker(worker)
            fail(f"Wayland input worker {problem}. Check the messages above: 'a password is "
                 "required' or 'not allowed' means sudo refused (run --reinstall-worker), and "
                 "'No module named evdev' means python3-evdev is missing.")
        os.set_blocking(worker.stdin.fileno(), False)
        if not send(b"FOCUS:0\n"):
            fail("Wayland input worker exited during startup.")
        launcher = start_launcher(ctx)
        print(f"Wayland backend active. Focus the game and use {describe_bindings(settings.bindings)}.",
              flush=True)
        if settings.block_real_keys != "off":
            print(block_message(settings.block_real_keys), flush=True)
        next_pid_scan = 0.0
        game_pids: set[int] = set()
        last_state: tuple[bool, frozenset[int]] | None = None
        # The worker grabs the keyboard and mouse and types through uinput, which reaches whatever
        # window is really in front, so focus is checked strictly: the desktop's active window must
        # be the game. Only gamescope, which shows one program at a time, trusts the X input focus.
        trust_input_focus = gamescope_is_desktop()
        nested = in_nested_gamescope()
        if nested:
            print(NESTED_GAMESCOPE_WARNING, flush=True)
        unverified_warned = False
        while True:
            if ctx.exited.is_set():
                print("Wine/Proton prefix closed. Exiting helper.", flush=True)
                break
            if worker.poll() is not None:
                fail("Wayland input worker stopped. The game has not been terminated.")
            if launcher is not None:
                launcher.poll()
            now = time.monotonic()
            if now >= next_pid_scan:
                next_pid_scan = now + 1.0
                game_pids = find_game_pids(ctx.matcher)
            focused = False
            if game_pids and not nested:
                check = check_game_focus(x11_disp, game_pids, settings.title, trust_input_focus, strict=True)
                focused = check.window is not None
                if not check.verifiable and not unverified_warned:
                    unverified_warned = True
                    print(UNVERIFIED_FOCUS_WARNING, flush=True)
            state = (focused, frozenset(game_pids))
            if state != last_state:
                if game_pids:
                    print(f"Game window focused: {focused} (PIDs: {sorted(game_pids)})", flush=True)
                else:
                    print(f"Waiting for the game ({' or '.join(GAME_EXES)}) to start; mouse look is available once "
                          "its window has focus.", flush=True)
                last_state = state
            # Doubles as the heartbeat: the worker releases everything after 10 s of silence.
            if not send(b"FOCUS:1\n" if focused else b"FOCUS:0\n"):
                fail("Lost connection to the Wayland input worker.")
            ctx.exited.wait(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            x11_disp.close()
        except Exception:
            pass
        send(b"FOCUS:0\n")
        try:
            worker.stdin.close()
        except OSError:
            pass
        try:
            if not output.ready.is_set():
                raise subprocess.TimeoutExpired(command, 0)  # stopped during startup: don't wait
            worker.wait(timeout=12)
        except subprocess.TimeoutExpired:
            stop_worker(worker)
        # Its last messages (such as a scroll speed changed just before exiting) are saved before
        # main() remembers the command-line settings.
        output.join(3.0)
        with contextlib.suppress(OSError):
            worker.stdout.close()


# --- Command line ---


def positive_float(upper: float):
    def parse(text: str) -> float:
        try:
            value = float(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
        if not math.isfinite(value) or value <= 0 or value > upper:
            raise argparse.ArgumentTypeError(f"must be greater than 0 and at most {upper:g}")
        return value

    return parse


GAME_SPEED_OFF = 0.0  # --game-camera-speed off: stop changing the game's setting


def game_speed_value(text: str) -> float:
    if text.strip().lower() == "off":
        return GAME_SPEED_OFF
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    low, high = GAME_CAMERA_SPEED_RANGE
    if not math.isfinite(value) or not low <= value <= high:
        raise argparse.ArgumentTypeError(f"must be between {low:g} and {high:g}")
    return value


HELP_DESCRIPTION = """\
Companion for .hack//Re-Fragment on Linux: sets up and starts the game under Wine,
Proton or Proton-GE, and adds mouse look and mouse buttons. Uses X11 directly, or
an installed input worker on Wayland (wayland-worker.sh). On a Steam Deck
(SteamOS, Desktop or Gaming Mode) it always uses X11 through XWayland: no root.

With no options it finds your runner and prefix (asking if there are several),
checks the installation, offers to save what it found, starts the launcher, and
runs the input helper until the game's prefix closes.

Settings are remembered: the controls, runner and prefix options you give
(--sensitivity, --block-real-keys, --wine-prefix, ...) are saved to config.json
when the helper exits, and used on later runs until you give a new value. Launch
options (--no-launch, --check-only, --no-auto-exit, --non-interactive) are never
saved. --clear-defaults forgets the saved settings; --cleanup removes everything.

In game (defaults; see --show-bindings and --bind to change them):
  F8                  mouse look on/off (left/right turns the camera with J/L, up/down zooms with I/K)
  F9                  scroll zoom on/off (zoom moves to the scroll wheel; the mouse only turns)
  Shift+F9 / Ctrl+F9  scroll faster / slower (saved)
  left / right / middle mouse button   Circle (X) / Cross (Z) / Square (F)
  Tab / Space         Triangle (M) / Cross (Z)
  L1-R3 are the game's own Q/E (L1/R1), 1/2 (L2/R2) and C/V (L3/R3); bind them with --bind l1=...
"""

HELP_EPILOG = """\
examples:
  %(prog)s                                        first run: detect, check, offer to save, launch
  %(prog)s --runner proton --save-defaults        use (and remember) a Proton build
  %(prog)s --wine-prefix ~/.proton-refragmented --check-only
  %(prog)s --sensitivity 1.5 --scroll-zoom --scroll-step 1.25
  %(prog)s --block-real-keys mouselook            remembered for the next runs too
  %(prog)s --bind triangle=r,mouse_back           Triangle on R and the back side button
  %(prog)s --reset-bindings                       all controls back to the defaults
  %(prog)s --create-shortcut                      choose a shortcut (game or settings window) and where
  %(prog)s --create-shortcut game-steam           just the Steam library shortcut
  %(prog)s --no-launch --backend x11              helper only, game started some other way
  %(prog)s --install-xlib                         Steam Deck / no root: python-xlib for your user
  %(prog)s --save-only --camera-feel stick        remember settings without launching
  %(prog)s --check-files                          files, plus X11 and Wayland checklists

optional settings window (same config.json): python3 refragmented-gui.py

files:
  ~/.config/refragmented-linux/config.json        saved defaults and key bindings
  ~/.local/share/refragmented-linux/              launcher wrapper used by shortcuts,
                                                  last-run.log (.1, .2: the newest three runs;
                                                  --no-logs turns logging off) and python-libs
                                                  (--install-xlib)

exit status: 0 on success, 1 if the installation check fails, 2 on errors,
130 when cancelled with Ctrl+C. The README's Troubleshooting section explains
the messages you may see from the helper, Wine, and Proton.
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=HELP_DESCRIPTION, epilog=HELP_EPILOG,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    controls = p.add_argument_group(
        "controls", "How the mouse and keys behave in game. Each one is remembered for later runs.")
    controls.add_argument("--sensitivity", type=positive_float(MAX_SENSITIVITY), default=None, metavar="FLOAT",
                          help=f"Mouse-look sensitivity, above 0 and at most {MAX_SENSITIVITY:g} "
                               f"(default {DEFAULT_SENSITIVITY:g})")
    controls.add_argument("--invert-y", action=argparse.BooleanOptionalAction, default=None,
                          help="Invert the zoom direction (I/K) for both mouse up/down and the scroll wheel")
    controls.add_argument("--scroll-zoom", action=argparse.BooleanOptionalAction, default=None,
                          help="Start with zoom (I/K) on the scroll wheel instead of mouse up/down, so the mouse only turns the camera "
                               "(F9 switches in game)")
    controls.add_argument("--scroll-step", type=positive_float(MAX_SCROLL_STEP), default=None, metavar="FLOAT",
                          help="Scroll speed relative to the mouse: 1.0 matches it, 2.0 is twice as fast, "
                               f"at most {MAX_SCROLL_STEP:g} (default {DEFAULT_SCROLL_STEP:g}). "
                               "Shift+F9 / Ctrl+F9 change it in game")
    controls.add_argument("--camera-keys", choices=CAMERA_KEY_MODES, default=None,
                          help="How camera movement reaches the game's I/J/K/L keys: hold keeps the key down "
                               "while movement is pending, like holding it yourself (smooth, default); tap sends "
                               "30 ms taps, for older game builds that turn once per key press")
    controls.add_argument("--camera-feel", choices=CAMERA_FEELS, default=None,
                          help="What turns the camera left/right during mouse look (X11 backend): follow: the "
                               "mouse (default); stick (Steam Deck): the right trackpad works like an analog "
                               "stick, where touching left or right of its centre holds the turn until you lift "
                               "or return to the centre")
    controls.add_argument("--game-camera-speed", type=game_speed_value, default=None, metavar="FLOAT",
                          help="Set the game's own Camera rotation sensitivity (its Controls menu; "
                               f"{GAME_CAMERA_SPEED_RANGE[0]:g} to {GAME_CAMERA_SPEED_RANGE[1]:g}, game default 1.0) "
                               "before launch. Higher turns the camera faster, also with the helper's keys. "
                               "The game's settings.xml is backed up the first time. 'off' stops changing it")
    controls.add_argument("--block-real-keys", choices=BLOCK_MODES, default=None,
                          help="Stop your real I/J/K/L/X/Z/F/M presses from reaching the game; the helper's "
                               "own presses still work. mouselook: only while mouse look is on (chat still "
                               "works with it off); always: whenever the game has focus (default off)")
    controls.add_argument("--logs", action=argparse.BooleanOptionalAction, default=None,
                          help=f"Keep a log of each run in {WRAPPER_LOG.parent}/ (the newest {LOGS_KEPT}: "
                               f"{WRAPPER_LOG.name}, .1 and .2), also when started from a terminal (default on)")
    controls.add_argument("--title", default=None, metavar="TEXT",
                          help=f"Also treat windows whose title contains TEXT as the game, while the game runs "
                               f"(never a window of another program). Normally not needed: the window is found "
                               f"from {' or '.join(GAME_EXES)}")
    controls.add_argument("--x11-input", action=argparse.BooleanOptionalAction, default=None,
                          help="The helper's key and mouse bindings with the X11 backend (default on). Off: the "
                               "game starts without the input helper on X11")
    controls.add_argument("--wayland-input", action=argparse.BooleanOptionalAction, default=None,
                          help="The same for the Wayland worker (default on). Off: no worker and no password "
                               "prompt; the game starts without the input helper on Wayland")
    controls.add_argument("--helper-input", action="store_true",
                          help="Start the input helper even when Xero's Mouse Look & Buttons plugin is on in "
                               "ChaosGate (it normally does the keys and mouse in game, so the helper stays off). "
                               "Not remembered")
    controls.add_argument("--no-input-once", action="store_true",
                          help="Start the game without the companion's input control this time only (no X11 helper, "
                               "no Wayland worker), keeping your saved setting. Not remembered")
    controls.add_argument("--backend", choices=("auto", "x11", "evdev"), default=None,
                          help="Input backend: auto follows your session (default), x11 uses X11/XTEST, "
                               "evdev uses the Wayland input worker. auto is x11 on SteamOS and in gamescope")

    game = p.add_argument_group(
        "runner and prefix",
        "Which Wine or Proton build runs the game, and where it is installed. Each one is remembered for later runs.")
    game.add_argument("--runner", default=None, metavar="SPEC",
                      help="auto, wine, proton, a name from --list-runners (e.g. GE-Proton9-27), or a path "
                           "to a wine binary, proton script or runner folder. wine/proton prefer your saved "
                           "build of that kind")
    game.add_argument("--proton-path", type=Path, default=None, metavar="PATH",
                      help="A Proton or Proton-GE build folder or its proton script (not with --runner)")
    game.add_argument("--steam-path", type=Path, default=None, metavar="PATH",
                      help="Steam client folder, if Steam isn't in a standard location")
    game.add_argument("--wine-prefix", type=Path, default=None, metavar="PATH",
                      help="Wine prefix, or Proton compatdata folder (or its pfx folder)")
    game.add_argument("--install-dir", type=Path, default=None, metavar="PATH",
                      help="Game folder inside the prefix's drive_c (default drive_c/Games/Re-Fragmented)")
    game.add_argument("--list-runners", action="store_true",
                      help="List every detected Wine, Proton, Lutris, Bottles and Heroic runner, then exit")

    defaults = p.add_argument_group(
        "saved defaults", f"Stored in {CONFIG_PATH}.")
    defaults.add_argument("--save-defaults", "--save-config", dest="save_defaults", action="store_true",
                          help="Save everything now, including detected values you didn't type "
                               "(runner, prefix, backend, controls), once the installation check passes; "
                               "ignored with --check-only")
    defaults.add_argument("--show-defaults", action="store_true", help="Print the saved defaults and exit")
    defaults.add_argument("--save-only", action="store_true",
                          help="Remember the controls, runner and prefix options given with it, then exit "
                               "without checking or launching (what the GUI's Save button does)")
    defaults.add_argument("--clear-defaults", action="store_true",
                          help="Forget the saved defaults (key bindings are kept) and exit")

    updates = p.add_argument_group(
        "updates", "The AppImage keeps itself up to date from the GitHub releases of the repository below. "
                   "--update-repo and --auto-update are remembered.")
    updates.add_argument("--update-repo", default=None, metavar="OWNER/NAME",
                         help=f"GitHub repository whose releases carry the AppImage (default {DEFAULT_UPDATE_REPO})")
    updates.add_argument("--auto-update", action=argparse.BooleanOptionalAction, default=None,
                         help="Check once a day at start and update the AppImage when a newer release exists "
                              "(default on; only the AppImage updates itself)")
    updates.add_argument("--check-update", action="store_true", help="Say whether a newer release exists, then exit")
    updates.add_argument("--update", action="store_true",
                         help="Download the newest AppImage (checked against the SHA-256 GitHub publishes) and "
                              "replace this one, then exit")

    keys_group = p.add_argument_group(
        "key bindings",
        "Move the helper's controls to other keys or mouse buttons. Actions: capture (mouse look), "
        f"{', '.join(a for a in ACTIONS if a != 'capture')}. Keys the game uses can't be bound.")
    keys_group.add_argument("--bind", action="append", metavar="ACTION=INPUT[,INPUT...]",
                            help="Set the inputs for one action, save, and exit. Repeatable; 'none' unbinds "
                                 "a game button. Example: --bind triangle=r,mouse_back")
    keys_group.add_argument("--reset-bindings", nargs="*", metavar="ACTION", default=None,
                            help="Put the named actions, or all of them, back to the defaults, then exit")
    keys_group.add_argument("--show-bindings", action="store_true",
                            help="Show the bindings, blocked keys and every available input, then exit")

    run = p.add_argument_group("launch", "What happens on this run only; these are never saved.")
    run.add_argument("--non-interactive", action="store_true",
                     help="Never prompt: pick the first detected runner/prefix and skip the save prompt")
    run.add_argument("--no-launch", action="store_true",
                     help="Don't start the launcher; only run the input helper (skips the installation check)")
    run.add_argument("--check-only", action="store_true",
                     help="Check the installation and runner, print setup commands if needed, then exit; "
                          "never changes config.json")
    run.add_argument("--no-auto-exit", action="store_true",
                     help="Keep the helper running after the game's Wine/Proton prefix closes")

    tools = p.add_argument_group("shortcuts and maintenance", "Each of these does its job and exits.")
    tools.add_argument("--create-shortcut", nargs="?", const="", default=None, metavar="TARGET",
                       choices=["", *SHORTCUT_TARGETS],
                       help="Create one shortcut: " + ", ".join(SHORTCUT_TARGETS) + ". Without TARGET, lists them "
                            "and asks (in a terminal). Launch options given with a game shortcut are built into it")
    tools.add_argument("--remove-shortcut", nargs="?", const="", default=None, metavar="TARGET",
                       choices=["", *SHORTCUT_TARGETS], help="Remove one shortcut (same targets)")
    tools.add_argument("--list-shortcuts", action="store_true",
                       help="List the shortcuts you can create, and which exist")
    tools.add_argument("--create-shortcuts", action="store_true",
                       help="Create the usual set at once: the game's menu entry, launcher wrapper and Steam "
                            "shortcut, plus the Settings menu entry when the GUI is present. Launch options given "
                            "with it are built into the wrapper")
    tools.add_argument("--desktop-icon", action="store_true",
                       help="With --create-shortcuts, also put an icon in ~/Desktop")
    tools.add_argument("--remove-shortcuts", action="store_true",
                       help="Remove the menu entries, launcher wrapper and Steam shortcut")
    tools.add_argument("--reinstall-worker", action="store_true",
                       help=f"Reinstall the Wayland input worker (runs 'sudo sh {WORKER_SCRIPT_NAME} --reinstall')")
    tools.add_argument("--uninstall-worker", action="store_true",
                       help=f"Uninstall the Wayland input worker (runs 'sudo sh {WORKER_SCRIPT_NAME} --uninstall'); "
                            "not needed while Xero's Mouse Look & Buttons plugin does the input in game")
    tools.add_argument("--remove-passwordless", action="store_true",
                       help=f"Remove the optional passwordless sudo rule for the Wayland worker (runs 'sudo sh "
                            f"{WORKER_SCRIPT_NAME} --remove-passwordless'); the worker then asks for your password "
                            "at each launch")
    tools.add_argument("--install-xlib", action="store_true",
                       help="Install python-xlib for your user only, without root (for SteamOS or systems "
                            "without the package); downloads it from PyPI")
    tools.add_argument("--cleanup", action="store_true",
                       help="After confirmation, uninstall the worker and remove config.json, logs, key probe results "
                            "and all shortcuts, then list anything left behind. Your prefix and game files are kept")
    tools.add_argument("--yes", action="store_true",
                       help="With --cleanup, confirm in advance instead of asking (for scripts and the GUI)")
    tools.add_argument("--probe-keys", nargs="?", const="ask", choices=PROBE_MODES, default=None,
                       help="Find the game's keyboard keys for controller buttons (R1-R3, L1-L3, Start, "
                            "Select) one key at a time: ask (you press each key, default), results, reset")
    tools.add_argument("--first-run", action="store_true",
                       help="Set everything up, step by step: runner, prefix, game files, .NET Framework 4.8, "
                            "python-xlib or the Wayland worker, ChaosGate when chosen, shortcuts and saved "
                            "settings. Done steps are skipped; in a terminal each step is asked first. For a first "
                            "start, a new computer, or setting up again")
    tools.add_argument("--init-prefix", action="store_true",
                       help="Create the Wine or Proton prefix if it doesn't exist yet")
    tools.add_argument("--install-dotnet48", action="store_true",
                       help="Install .NET Framework 4.8, which the official launcher needs, into the prefix with "
                            "winetricks (the system's, the Protontricks Flatpak's, or a pinned download). Works "
                            "with Wine and Proton; takes 10 to 20 minutes")
    tools.add_argument("--check-files", action="store_true",
                       help="Check every file the toolkit uses or creates (settings, game, shortcuts, worker, "
                            "python-xlib, logs, X11 and Wayland needs) and suggest a fix for each problem; changes "
                            "nothing. Exit status 1 if something is wrong")
    gate = p.add_argument_group(
        "game settings, client and ChaosGate",
        "The game's own settings.xml, its version and server, and ChaosGate (an optional launcher with an "
        "in-game plugin manager, HD texture packs, ultrawide and UI mods). Each does its job and exits, "
        "except --launch-with and --chaosgate-dir, which are remembered.")
    gate.add_argument("--game-settings", action="store_true",
                      help="Print every setting in the game's settings.xml with its default")
    gate.add_argument("--set-game-setting", action="append", type=parse_game_setting_arg, metavar="KEY=VALUE",
                      help="Change one of the game's settings (repeatable), for example aspect_mode=widescreen or "
                           "notification_routing/chests=true; VALUE 'default' resets it. Close the game first; the "
                           "first change backs up settings.xml")
    gate.add_argument("--game-status", action="store_true",
                      help="Show the game client's version, whether it matches what the official launcher "
                           "installed, and whether the game server answers (its address is never shown)")
    gate.add_argument("--launch-with", choices=LAUNCH_WITH, default=None,
                      help="What starts the game: the official launcher (default) or ChaosGate")
    gate.add_argument("--chaosgate-dir", type=Path, default=None, metavar="PATH",
                      help=f"ChaosGate's folder (default: found in <prefix>/{CHAOSGATE_SUBDIR} and similar places)")
    gate.add_argument("--chaosgate-status", action="store_true", help="Check ChaosGate, its runtime and plugins")
    gate.add_argument("--install-chaosgate", nargs="?", const="", default=None, metavar="DIR",
                      help=f"Download ChaosGate's latest release from GitHub (checked against its SHA-256) and "
                           f"unpack it into DIR (default <prefix>/{CHAOSGATE_SUBDIR}). Updates keep its data")
    gate.add_argument("--chaosgate-zip", type=Path, default=None, metavar="FILE",
                      help="With --install-chaosgate, unpack this downloaded ChaosGate zip instead")
    gate.add_argument("--install-dotnet", action="store_true",
                      help="Install the .NET 8 Desktop Runtime that ChaosGate needs into the prefix (downloaded from "
                           "Microsoft and checked against its published SHA-512)")
    gate.add_argument("--chaosgate-set-game-folder", action="store_true",
                      help="Point ChaosGate at this game folder")
    gate.add_argument("--chaosgate-plugins", action="store_true", help="List ChaosGate's plugins")
    gate.add_argument("--chaosgate-enable", metavar="NAME", default=None,
                      help="Switch an installed plugin on for the next game start")
    gate.add_argument("--chaosgate-disable", metavar="NAME", default=None,
                      help="Switch an installed plugin off for the next game start")
    gate.add_argument("--chaosgate-install-plugin", type=Path, metavar="ZIP", default=None,
                      help="Put a plugin or texture-pack zip into ChaosGate's local plugin folder; install it in "
                           "game from All plugins (it shows UNVERIFIED). --replace updates one already there")
    gate.add_argument("--replace", action="store_true", help="With --chaosgate-install-plugin, replace that plugin")
    gate.add_argument("--chaosgate-add-repo", metavar="URL", default=None,
                      help="Add a third-party plugin list (https address of its repo.json)")
    gate.add_argument("--chaosgate-remove-repo", metavar="URL", default=None, help="Remove a third-party plugin list")
    gate.add_argument("--chaosgate-ini", metavar="SECTION.KEY=VALUE", action="append", default=None,
                      help="Change overlay.ini: overlay.toggle_key=KEY (a name such as F10, or a code such as "
                           "0x2D; not F7-F9), texswap.enabled=on|off, texswap.upload_memory=auto|cached|off, "
                           "texswap.log=on|off")
    gate.add_argument("--chaosgate-keys", action="store_true",
                      help="List the keys that can open the plugin manager, with their Windows key codes")
    mods = p.add_argument_group("Xero's ChaosGate mods (UI Suite, HUD Layout Editor, Virtual Hitboxes, Smooth Fields)")
    mods.add_argument("--mods", action="store_true",
                      help="Show the mods, the Core Pack and ChaosGate's HUD layout / Smooth Fields switches")
    mods.add_argument("--mod", metavar="NAME", default=None,
                      help="The mod for --mod-action: " + ", ".join(m.name for m in XERO_MODS.values()))
    mods.add_argument("--mod-action", choices=MOD_ACTIONS, default=None,
                      help="settings: open its settings folder; docs: open its readme; backup: zip its settings; "
                           "reset: back up, then defaults (while the game runs only the editors' layouts); "
                           "editor / editor-open / editor-close: its on-screen editor while the game runs "
                           "(HudEditor, VirtualHitboxes)")
    mods.add_argument("--add-mod-lists", action="store_true",
                      help=f"Add {XERO_MODS_REPO}'s two plugin lists (repo.json, repo-core.json) to ChaosGate")
    mods.add_argument("--core-pack-status", action="store_true", help="Say which Core Pack, if any, is installed")
    mods.add_argument("--core-pack-install", nargs="?", const="", default=None, metavar="ZIP",
                      help="Install the Core Pack for the ChaosGate installed now (downloaded from "
                           f"{XERO_MODS_REPO} and checked against its SHA-256), or from ZIP. Close the game first")
    mods.add_argument("--core-pack-uninstall", action="store_true",
                      help="Put ChaosGate's original two files back from the Core Pack's backup")
    return p


def select_prefix(
    args: argparse.Namespace, saved: dict, settings: Settings, interactive: bool
) -> tuple[Path, str | None]:
    """The prefix to use and its guessed kind (wine, proton, or None)."""
    if args.wine_prefix is not None:
        path = args.wine_prefix.expanduser().absolute()
        return path, prefix_kind(path)
    if saved.get("wine_prefix"):
        path = Path(saved["wine_prefix"])
        return path, prefix_kind(path)
    found = discover_prefixes(settings.steam_path)
    wanted = "proton" if args.proton_path is not None else (args.runner or "").lower()
    if wanted in ("wine", "proton"):
        found = [c for c in found if c.kind in (wanted, None)]
    if found:
        chosen = found[choose("Multiple game prefixes detected:", [c.label() for c in found], interactive)]
        return chosen.path, chosen.kind
    default = ".proton-refragmented" if wanted == "proton" else ".wine-refragmented"
    return Path.home() / default, None


def detected_paths(steam_path: Path | None = None, prefix: Path | None = None) -> dict[str, str]:
    """What automatic detection picks for each folder setting (for showing it greyed in the window)."""
    out: dict[str, str] = {}
    roots = find_steam_roots(steam_path)
    if roots:
        out["steam_path"] = str(roots[0])
    if prefix is None:
        found = discover_prefixes(steam_path)
        prefix = found[0].path if found else Path.home() / ".wine-refragmented"
    out["wine_prefix"] = str(prefix)
    real = prefix / "pfx" if is_dir(prefix / "pfx/drive_c") else prefix
    out["install_dir"] = str(real / GAME_SUBDIR)
    gate = find_chaosgate(real)
    if gate is not None:
        out["chaosgate_dir"] = str(gate)
    return out


def saved_runner_of_kind(saved: dict, kind: str) -> Path | None:
    """The saved runner executable or Proton build if it is of this kind and still exists."""
    candidates: list[Path] = []
    runner = saved.get("runner")
    if runner and runner.lower() not in ("auto", "wine", "proton"):
        candidates.append(Path(runner))
    if kind == "proton" and saved.get("proton_path"):
        candidates.append(Path(saved["proton_path"]))
    for path in candidates:
        resolved = path / "proton" if is_dir(path) else path
        if is_file(resolved) and ("proton" if resolved.name == "proton" else "wine") == kind:
            return resolved
    return None


def select_runner(
    args: argparse.Namespace,
    saved: dict,
    settings: Settings,
    prefix_kind_hint: str | None,
    interactive: bool,
) -> Runner | None:
    def from_proton_path(path: Path) -> Runner:
        runner = runner_from_path(path, settings.steam_path)
        if runner.kind != "proton":
            fail(f"--proton-path must point at a Proton build or its proton script: {path}")
        return runner

    if args.proton_path is not None:
        return from_proton_path(args.proton_path)
    discovered = discover_runners(settings.steam_path)
    if args.runner is not None:
        kind = args.runner.strip().lower()
        if kind in ("wine", "proton"):
            # Prefer the saved build of that kind (for example your chosen Proton-GE) over a menu.
            saved_build = saved_runner_of_kind(saved, kind)
            if saved_build is not None:
                return runner_from_path(saved_build, settings.steam_path)
        return resolve_runner(args.runner, discovered, interactive, settings.steam_path)

    saved_runner = saved.get("runner")
    if saved_runner and saved_runner.lower() in ("auto", "wine", "proton"):
        # Saved by the earlier scroll-zoom release: a runner kind plus an optional proton_path.
        if saved_runner.lower() == "proton" and saved.get("proton_path"):
            if is_dir(Path(saved["proton_path"])) or is_file(Path(saved["proton_path"])):
                return from_proton_path(Path(saved["proton_path"]))
            warn(f"saved Proton build {saved['proton_path']} no longer exists; detecting runners again.")
        return resolve_runner(saved_runner, discovered, interactive, settings.steam_path)
    if saved_runner:
        if is_file(Path(saved_runner)):
            return resolve_runner(saved_runner, discovered, interactive, settings.steam_path)
        warn(f"saved runner {saved.get('runner_name', saved_runner)} ({saved_runner}) no longer exists; "
             "detecting runners again. Use --save-defaults to update your defaults.")

    if prefix_kind_hint and any(r.kind == prefix_kind_hint for r in discovered):
        return resolve_runner(prefix_kind_hint, discovered, interactive, settings.steam_path)
    return resolve_runner("auto", discovered, interactive, settings.steam_path)


def handle_gate_actions(args: argparse.Namespace) -> int | None:
    """--game-settings, --set-game-setting, --game-status and the ChaosGate options; None if none was given."""
    if not any(getattr(args, name) not in (None, False) for name in (
            "game_settings", "set_game_setting", "game_status", "chaosgate_status", "install_chaosgate",
            "install_dotnet", "chaosgate_set_game_folder", "chaosgate_plugins", "chaosgate_enable",
            "chaosgate_disable", "chaosgate_install_plugin", "chaosgate_add_repo", "chaosgate_remove_repo",
            "chaosgate_ini", "mods", "mod_action", "add_mod_lists", "core_pack_status", "core_pack_install",
            "core_pack_uninstall")):
        return None
    settings, runner, prefix, install = resolve_paths_quietly(args)
    if args.game_settings:
        return print_game_settings(install)
    if args.set_game_setting:
        if game_is_running():
            fail("the game is running; close it first (it saves its own settings when it exits)")
        try:
            _count, message = write_game_settings(install, dict(args.set_game_setting))
        except (ValueError, OSError) as exc:
            fail(str(exc))
        print(message)
        return 0
    if args.game_status:
        return print_game_status(install)
    if args.install_chaosgate is not None:
        target = Path(args.install_chaosgate).expanduser() if args.install_chaosgate else \
            (settings.chaosgate_dir or find_chaosgate(prefix) or prefix / CHAOSGATE_SUBDIR)
        if game_is_running():
            fail("close the game and ChaosGate first")
        print(install_chaosgate(target, install, zip_file=args.chaosgate_zip))
        home = chaosgate_home(target, prefix)
        if set_chaosgate_install_root(home, windows_path(prefix, install)):
            print(f"ChaosGate's game folder set to {windows_path(prefix, install)}.")
        if Path(target).absolute() != (settings.chaosgate_dir or find_chaosgate(prefix)):
            update_saved_settings({"chaosgate_dir": str(Path(target).absolute())})
        if not has_dotnet8_desktop(prefix):
            print(f"ChaosGate needs the .NET 8 Desktop Runtime in the prefix: {companion_command('--install-dotnet')}")
        print(f"To start the game through it: {companion_command('--launch-with', 'chaosgate', '--save-only')}")
        return 0
    if args.install_dotnet:
        if runner is None or not is_file(runner.executable):
            fail("No Wine or Proton runner found. Install Wine or Proton, or pass --runner.")
        _prefix, compat = normalize_prefix(prefix, runner)
        print(install_dotnet_desktop(runner, prefix, compat))
        return 0
    folder = find_chaosgate(prefix, settings.chaosgate_dir)
    if args.chaosgate_status:
        rows = chaosgate_report(prefix, install, folder, runner, settings.launch_with)
        print_check_report([FileCheck(st, item, detail, "ChaosGate", fix) for st, item, detail, fix in rows])
        return 1 if any(r[0] == "error" for r in rows) else 0
    if folder is None:
        fail(f"ChaosGate isn't installed (looked in {', '.join(map(str, chaosgate_candidates(prefix, settings.chaosgate_dir)))}). "
             f"Install it with {companion_command('--install-chaosgate')}, or pass --chaosgate-dir")
    home = chaosgate_home(folder, prefix)
    try:
        if args.chaosgate_set_game_folder:
            win = windows_path(prefix, install)
            changed = set_chaosgate_install_root(home, win, force=True)
            print(f"ChaosGate's game folder: {win}" + ("" if changed else " (already set)"))
        elif args.chaosgate_plugins:
            plugins = list_chaosgate_plugins(folder, home)
            if not any(p.installed for p in plugins):
                print("No plugins installed yet. Start the game through ChaosGate, press Insert for the plugin manager "
                      "and install them there.")
            for p in plugins:
                flags = [f for f, on in (("on", p.enabled), ("ultrawide", p.asks_ultrawide),
                                         ("texture swaps", p.asks_texture_swap)) if on]
                print(f"  {p.display} {p.version}  [{p.name}; {p.source}]" + (f"  ({', '.join(flags)})" if flags else "")
                      + (f"\n      problem: {p.problem}" if p.problem else ""))
            repos = chaosgate_repos(home)
            print("Third-party lists: " + (", ".join(repos) if repos else "none"))
        elif args.chaosgate_enable or args.chaosgate_disable:
            if game_is_running():
                fail("the game is running; switch plugins in game with the plugin manager (Insert), or close it first")
            name = args.chaosgate_enable or args.chaosgate_disable
            changed = set_chaosgate_plugin_enabled(home, name, bool(args.chaosgate_enable))
            state = "on" if args.chaosgate_enable else "off"
            print(f"{name}: {state} from the next game start" + ("" if changed else " (already)"))
        elif args.chaosgate_install_plugin is not None:
            package = install_plugin_package(args.chaosgate_install_plugin.expanduser(), folder, args.replace)
            if package.checked_sums:
                print("The package's SHA256SUMS matched.")
            for name, dest in package.installed:
                print(f"{name} is in {dest}.")
            print("In game, press Insert, open All plugins and install it there (it shows UNVERIFIED: ChaosGate "
                  "doesn't check plugins from the local folder).")
            if package.core_files:
                warn("the package also has its own copies of ChaosGate's files (" + ", ".join(package.core_files[:4])
                     + (", ..." if len(package.core_files) > 4 else "") + "). They were left out: a ChaosGate update "
                     "would undo them, and a wrong copy stops the overlay. If the plugin needs them, follow the "
                     "package's README, and expect to redo it after each ChaosGate update.")
        elif args.chaosgate_add_repo:
            print(f"Added third-party plugin list {add_chaosgate_repo(home, args.chaosgate_add_repo)}. "
                  "ChaosGate doesn't check those plugins; their authors are responsible for them.")
        elif args.chaosgate_remove_repo:
            removed = remove_chaosgate_repo(home, args.chaosgate_remove_repo)
            print("Removed. Plugins installed from it stay, without updates." if removed else "That list isn't added.")
        elif args.mods or args.mod_action or args.add_mod_lists or args.core_pack_status \
                or args.core_pack_install is not None or args.core_pack_uninstall:
            return handle_mod_actions(args, folder, home)
        elif args.chaosgate_ini:
            for item in args.chaosgate_ini:
                name, sep, value = item.partition("=")
                section, dot, key = name.strip().partition(".")
                if not sep or not dot:
                    fail(f"use SECTION.KEY=VALUE, such as texswap.enabled=1 (got {item!r})")
                set_overlay_ini(home, section.strip().lower(), key.strip().lower(), value)
                print(f"overlay.ini [{section}] {key}={value.strip()} (from the next game start)")
    except (ValueError, OSError) as exc:
        fail(str(exc))
    return 0


def open_on_desktop(target: str) -> bool:
    """Open a folder, file or https address with the desktop's opener (xdg-open); False when there is none."""
    opener = shutil.which("xdg-open")
    if opener is None:
        return False
    subprocess.Popen([opener, target], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


def handle_mod_actions(args: argparse.Namespace, folder: Path, home: Path) -> int:
    """--mods, --mod/--mod-action, --add-mod-lists and the Core Pack options (ValueError/ToolError to the caller)."""
    running = game_is_running() or chaosgate_running()
    if args.mods or args.core_pack_status:
        try:
            packs = core_pack_index()
        except ToolError as exc:
            warn(str(exc))
            packs = None
        lines = xero_mods_report(folder, home, packs)
        for line in (lines if args.mods else [l for l in lines if l.startswith(("Core Pack", "overlay.ini"))]):
            print("  " + line)
        if args.mods:
            missing = [u for u in XERO_MODS_LISTS if u not in chaosgate_repos(home)]
            if missing:
                print(f"To get them in game: {companion_command('--add-mod-lists')}, then Insert, All plugins.")
        return 0
    if args.add_mod_lists:
        for url in XERO_MODS_LISTS:
            print(f"Added {add_chaosgate_repo(home, url)}.")
        print("ChaosGate doesn't check third-party plugins; their author is responsible for them. repo-core.json's "
              "mods need the Core Pack (--core-pack-install).")
        return 0
    if args.core_pack_install is not None or args.core_pack_uninstall:
        if running:
            fail("close the game and ChaosGate first")
        if args.core_pack_uninstall:
            print(uninstall_core_pack(folder, core_pack_index()))
        else:
            zip_path = Path(args.core_pack_install).expanduser() if args.core_pack_install else None
            print(install_core_pack(folder, zip_path))
        return 0
    mod = xero_mod(args.mod)
    action = args.mod_action
    if action == "settings":
        target = home / "overlay.ini" if mod.ini else mod_config_dir(home, mod)
        if not mod.ini:
            target.mkdir(parents=True, exist_ok=True)
        print(f"{mod.display} settings: {target}")
        open_on_desktop(str(target))
    elif action == "docs":
        print(f"{mod.display} readme: {mod.docs}")
        open_on_desktop(mod.docs)
    elif action == "backup":
        print(f"Backed up to {backup_mod_settings(home, mod)}")
    elif action == "reset":
        print(reset_mod_settings(home, mod, running))
    else:
        if not mod.editor:
            raise ValueError(f"{mod.display} has no on-screen editor")
        command = {"editor": "ToggleEditor", "editor-open": "OpenEditor", "editor-close": "CloseEditor"}[action]
        send_mod_command(home, mod, command)
        print(f"Sent to {mod.display}: {command}." + ("" if running else " The game isn't running: it is ignored "
                                                                         "unless the game starts within 30 seconds."))
    return 0


def prepare_chaosgate_launch(settings: Settings, prefix: Path, install: Path) -> Path:
    """ChaosGate's program, checked and pointed at this game, for --launch-with chaosgate."""
    folder = find_chaosgate(prefix, settings.chaosgate_dir)
    if folder is None:
        fail(f"--launch-with chaosgate, but ChaosGate isn't installed. Install it with "
             f"{companion_command('--install-chaosgate')}, or start the official launcher with "
             f"{companion_command('--launch-with', 'official', '--save-only')}")
    if not has_dotnet8_desktop(prefix):
        fail(f"ChaosGate needs the .NET 8 Desktop Runtime in {prefix}: {companion_command('--install-dotnet')}")
    home = chaosgate_home(folder, prefix)
    try:
        if set_chaosgate_install_root(home, windows_path(prefix, install)):
            print(f"ChaosGate's game folder set to {windows_path(prefix, install)}.", flush=True)
    except (ValueError, OSError) as exc:
        warn(f"couldn't set ChaosGate's game folder: {exc}")
    if game_renderer(install) == "opengl":
        warn("the game's renderer is OpenGL; ChaosGate's overlay needs Vulkan or DirectX 12")
    if chaosgate_ultrawide(home) and read_game_settings(install).values.get("aspect_mode") != "widescreen":
        warn("ChaosGate's ultrawide is on, but the game's Aspect ratio isn't Widescreen (16:9): "
             + companion_command("--set-game-setting", "aspect_mode=widescreen"))
    exe = chaosgate_exe(folder)
    assert exe is not None
    print(f"Starting the game through ChaosGate ({folder}); press Play there. In game, Insert opens the plugin "
          "manager.", flush=True)
    return exe


def handle_save_only(args: argparse.Namespace) -> int:
    settings, runner, prefix, _install = resolve_paths_quietly(args)
    changes = remembered_settings(args, settings, runner, prefix)
    if args.game_camera_speed == GAME_SPEED_OFF:
        changes["game_camera_speed"] = None  # 'off' forgets the saved value
    if not changes:
        print("Nothing to save: give the options to remember, for example --save-only --sensitivity 1.5.")
        return 0
    if not update_saved_settings(changes):
        return 2
    print(f"Saved to {CONFIG_PATH}: {', '.join(sorted(changes))}.")
    return 0


def with_steam_root(runner: Runner | None, steam_path: Path | None) -> Runner | None:
    if runner and runner.kind == "proton" and steam_path:
        return dataclasses.replace(runner, steam_root=steam_path)
    return runner


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    with contextlib.suppress(OSError, ToolError):
        for path in refresh_appimage_shortcuts():
            print(f"Updated for this AppImage: {path}", flush=True)
    exclusive = [f for f in ("cleanup", "remove_shortcuts", "create_shortcuts", "reinstall_worker", "uninstall_worker", "remove_passwordless",
                             "create_shortcut", "remove_shortcut", "list_shortcuts",
                             "show_defaults", "clear_defaults", "list_runners", "bind", "install_xlib",
                             "reset_bindings", "show_bindings", "check_files", "save_only", "probe_keys",
                             "game_settings", "set_game_setting", "game_status", "chaosgate_status",
                             "install_chaosgate", "install_dotnet", "chaosgate_set_game_folder", "chaosgate_plugins",
                             "chaosgate_enable", "chaosgate_disable", "chaosgate_install_plugin",
                             "chaosgate_add_repo", "chaosgate_remove_repo", "chaosgate_ini", "chaosgate_keys",
                             "mods", "mod_action", "add_mod_lists", "core_pack_status", "core_pack_install",
                             "core_pack_uninstall", "first_run", "init_prefix", "install_dotnet48", "check_update", "update")
                 if getattr(args, f) not in (None, False)]
    if len(exclusive) > 1:
        parser.error("choose only one of: " + ", ".join("--" + f.replace("_", "-") for f in exclusive))
    if args.runner is not None and args.proton_path is not None:
        parser.error("--runner and --proton-path cannot be combined")
    if args.yes and not args.cleanup:
        parser.error("--yes only goes with --cleanup")
    if args.replace and args.chaosgate_install_plugin is None:
        parser.error("--replace only goes with --chaosgate-install-plugin")
    if (args.mod is None) != (args.mod_action is None):
        parser.error("--mod and --mod-action go together, as in --mod HudEditor --mod-action editor")
    if args.mod is not None and args.mod.strip().lower() not in XERO_MODS:
        parser.error(f"--mod: one of {', '.join(m.name for m in XERO_MODS.values())}")
    if args.chaosgate_zip is not None and args.install_chaosgate is None:
        parser.error("--chaosgate-zip only goes with --install-chaosgate")
    if args.update_repo is not None and not UPDATE_REPO_RE.fullmatch(args.update_repo):
        parser.error("--update-repo: use OWNER/NAME, as in github.com/OWNER/NAME")
    if args.chaosgate_keys:
        return print_overlay_keys()
    if args.check_update or args.update:
        return check_update(merge_settings(args, load_saved_config()), install=args.update)
    if args.first_run:
        return handle_first_run(args)
    if args.init_prefix or args.install_dotnet48:
        _settings, runner, prefix, _install = resolve_paths_quietly(args)
        if runner is None or not is_file(runner.executable):
            fail("No Wine or Proton runner found. Install Wine or Proton, or pass --runner.")
        _prefix, compat = normalize_prefix(prefix, runner)
        if args.init_prefix:
            init_prefix(runner, prefix, compat)
            print(f"The prefix {prefix} is ready.")
        else:
            print(install_dotnet48(runner, prefix, compat))
        return 0
    gate_action = handle_gate_actions(args)
    if gate_action is not None:
        return gate_action

    if args.cleanup:
        handle_cleanup(args.non_interactive, args.steam_path, assume_yes=args.yes)
        return 0
    if args.check_files:
        return handle_check_files(args)
    if args.probe_keys is not None:
        return handle_probe_keys(args)
    if args.save_only:
        return handle_save_only(args)
    if args.remove_shortcuts:
        handle_remove_shortcuts(args.steam_path)
        return 0
    if args.create_shortcuts:
        handle_create_shortcuts(args)
        return 0
    if args.create_shortcut is not None:
        handle_create_shortcut(args, sys.stdin.isatty() and sys.stdout.isatty() and not args.non_interactive)
        return 0
    if args.remove_shortcut is not None:
        handle_remove_shortcut(args, sys.stdin.isatty() and sys.stdout.isatty() and not args.non_interactive)
        return 0
    if args.list_shortcuts:
        handle_list_shortcuts(args.steam_path)
        return 0
    if args.reinstall_worker:
        if not mod_input_refuses(args, "--reinstall-worker"):
            handle_worker_script_action("--reinstall-worker", "--reinstall")
        return 0
    if args.uninstall_worker:
        if not is_wayland_worker_installed():
            print("The Wayland input worker is not installed; nothing to do.")
            return 0
        handle_worker_script_action("--uninstall-worker", "--uninstall")
        print("The Wayland input worker is uninstalled.")
        return 0
    if args.remove_passwordless:
        handle_worker_script_action("--remove-passwordless", "--remove-passwordless")
        return 0
    if args.install_xlib:
        if not mod_input_refuses(args, "--install-xlib"):
            handle_install_xlib()
        return 0
    if args.show_defaults:
        handle_show_defaults()
        return 0
    if args.bind:
        handle_bind(args.bind)
        return 0
    if args.reset_bindings is not None:
        handle_reset_bindings(args.reset_bindings)
        return 0
    if args.show_bindings:
        handle_show_bindings()
        return 0
    if args.clear_defaults:
        handle_clear_defaults()
        return 0

    saved = load_saved_config()
    # Saved key bindings alone don't count: the first-run save prompt is about runner and prefix.
    config_existed = "wine_prefix" in saved
    settings = merge_settings(args, saved)
    if not args.list_runners:
        start_run_log(settings.logs)
        if not args.check_only:
            auto_update(settings)

    if args.list_runners:
        runners = discover_runners(settings.steam_path)
        if not runners:
            print("No Wine or Proton runners detected.")
        else:
            print("Detected runners:")
            for r in runners:
                print(f"  - {r.name} [{r.kind}]: {r.executable}")
        return 0

    interactive = sys.stdin.isatty() and sys.stdout.isatty() and not args.non_interactive
    if config_existed and not args.save_defaults:
        print(f"Using saved configuration from {CONFIG_PATH} (pass --clear-defaults to reset).", flush=True)
    raw_prefix, kind_hint = select_prefix(args, saved, settings, interactive)
    runner = with_steam_root(select_runner(args, saved, settings, kind_hint, interactive), settings.steam_path)
    prefix, compat_data_dir = normalize_prefix(raw_prefix, runner)
    install = settings.install_dir or (prefix / GAME_SUBDIR)

    if args.check_only and args.save_defaults:
        print("Note: --check-only never changes your configuration, so --save-defaults is ignored.", flush=True)

    if not args.no_launch or args.check_only:
        print(f"Checking installation: {install}", flush=True)
        problems = check_installation(prefix, install)
        if problems:
            for problem in problems[:15]:
                print(f"  ERROR: {problem}", file=sys.stderr)
            if len(problems) > 15:
                print(f"  ... plus {len(problems) - 15} more.", file=sys.stderr)
            setup_help(runner, prefix, compat_data_dir, install)
            return 1
        print("Installation check passed.", flush=True)
        if runner is None or not is_file(runner.executable):
            fail("No Wine or Proton runner found. Install Wine or Proton, or pass --runner.")
        print(f"Using runner: {runner.name} ({runner.executable})", flush=True)
        for hint in runner_hints(runner) + renderer_hints(install, runner.kind):
            print(f"Hint: {hint}", flush=True)
        current_speed = game_camera_speed(install)
        if current_speed is not None:
            print(f"Game camera speed (Camera rotation sensitivity): {current_speed:g}", flush=True)
        if settings.launch_with == "official" and not has_dotnet48(prefix):
            print(f"Note: .NET Framework 4.8 isn't in {prefix}; the official launcher needs it. "
                  f"Install it with {companion_command('--install-dotnet48')}", flush=True)
            if interactive and not args.check_only and ask_yes_no(
                    "Install .NET Framework 4.8 now (10 to 20 minutes)? [Y/n]: ", default=True):
                print(install_dotnet48(runner, prefix, compat_data_dir), flush=True)
        if args.check_only:
            return 0

    # Saved only now, once the installation and runner checks have passed (they are skipped
    # with --no-launch, where nothing is started from these paths).
    if args.save_defaults:
        save_config(config_payload(settings, runner, prefix))
        print(f"Saved default configuration to {CONFIG_PATH}", flush=True)
    elif not config_existed and interactive:
        print("\nResolved configuration:", flush=True)
        print(f"  Runner: {runner.name if runner else 'None'} ({runner.executable if runner else 'N/A'})")
        print(f"  Prefix: {prefix}")
        print(f"  Backend: {settings.backend}, sensitivity {settings.sensitivity:g}, "
              f"scroll zoom {'on' if settings.scroll_zoom else 'off'}")
        if ask_yes_no("Save this configuration as your default for future launches? [Y/n]: ", default=True):
            save_config(config_payload(settings, runner, prefix))
            print(f"Saved default configuration to {CONFIG_PATH}", flush=True)

    ctx = GameContext(
        runner=runner,
        prefix=prefix,
        compat_data_dir=compat_data_dir,
        install=install,
        launch=not args.no_launch,
        auto_exit=not args.no_auto_exit,
        matcher=PrefixMatcher.for_prefix(prefix, compat_data_dir, install),
        launch_exe=prepare_chaosgate_launch(settings, prefix, install)
        if settings.launch_with == "chaosgate" and not args.no_launch else None,
    )
    session_type = detect_session()
    remembered = remembered_settings(args, settings, runner, prefix)
    if settings.game_camera_speed is not None:
        if prefix_has_running_processes(ctx.matcher):
            print("Note: the game is running, so its camera speed wasn't changed (it saves its own settings "
                  "when it exits). Close it and start again to apply --game-camera-speed.", flush=True)
        else:
            print(set_game_camera_speed(install, settings.game_camera_speed), flush=True)

    def stop_like_ctrl_c(*_args) -> None:
        raise KeyboardInterrupt

    # Closing the terminal or 'kill' stops the helper like Ctrl+C: input is released and the
    # settings are remembered.
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop_like_ctrl_c)
    try:
        backend = resolve_backend(settings.backend)
        by_mod = not args.helper_input and input_enabled(settings, backend) and mod_input_on(settings, prefix)
        once = getattr(args, "no_input_once", False)
        if by_mod or not input_enabled(settings, backend) or once:
            run_game_only(ctx, backend, by_mod, once=once and not by_mod)
        elif backend == "evdev" and not is_file(WORKER_PATH):
            choice = wayland_worker_missing(settings, prefix, interactive)
            if choice == "off":
                remembered.pop("wayland_input", None)   # saved off now; a --wayland-input given doesn't undo it at exit
            if choice in ("mod", "once", "off"):
                run_game_only(ctx, backend, by_mod=choice == "mod", once=choice == "once")
            else:
                run_evdev(ctx, settings, interactive)
        elif backend == "evdev":
            run_evdev(ctx, settings, interactive)
        else:
            run_x11(ctx, settings, session_type)
    except ToolError:
        if remembered:
            print("Command-line settings were not remembered because of the error below.", file=sys.stderr)
        raise
    remember_settings(remembered)
    return 0


if __name__ == "__main__":
    try:
        status = main()
    except ToolError as exc:
        print(f"error: {exc}", file=sys.stderr, flush=True)
        status = 2
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr, flush=True)
        status = 130
    if run_log is not None:
        run_log.close()
    sys.exit(status)
