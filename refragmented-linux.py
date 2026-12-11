#!/usr/bin/env python3
"""X11 and Wayland (evdev) mouse-to-key camera helper for Re-Fragmented under Wine or Proton."""
from __future__ import annotations

import argparse
import binascii
import contextlib
import io
import dataclasses
import fcntl
import json
import math
import os
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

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
WORKER_VERSION = "4.15"  # must match WORKER_VERSION inside wayland-worker.sh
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
                "install_dir", "steam_path", "backend", "title"):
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
    speed = data.get("game_camera_speed")
    if isinstance(speed, (int, float)) and not isinstance(speed, bool) and \
            GAME_CAMERA_SPEED_RANGE[0] <= speed <= GAME_CAMERA_SPEED_RANGE[1]:
        clean["game_camera_speed"] = float(speed)
    for key in ("invert_y", "scroll_zoom", "logs"):
        if isinstance(data.get(key), bool):
            clean[key] = data[key]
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


def merge_settings(args: argparse.Namespace, saved: dict) -> Settings:
    def pick(name: str, default):
        value = getattr(args, name)
        return value if value is not None else saved.get(name, default)

    steam = args.steam_path or (Path(saved["steam_path"]) if "steam_path" in saved else None)
    install = args.install_dir or (Path(saved["install_dir"]) if "install_dir" in saved else None)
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
                      "camera_feel", "game_camera_speed", "logs", "title", "backend", "runner", "proton_path", "steam_path", "wine_prefix", "install_dir")
scroll_step_changed_in_game = False  # set when Shift/Ctrl+F9 saved a newer value during this run


def remembered_settings(args: argparse.Namespace, settings: Settings, runner: Runner | None,
                        prefix: Path) -> dict:
    """The config.json values for the options the user gave on the command line."""
    given = {name for name in REMEMBERED_OPTIONS if getattr(args, name, None) is not None}
    payload = config_payload(settings, runner, prefix)
    changes: dict = {}
    for name in ("sensitivity", "invert_y", "scroll_zoom", "scroll_step", "block_real_keys", "camera_keys",
                 "camera_feel", "game_camera_speed", "logs", "title", "backend", "steam_path", "install_dir", "wine_prefix"):
        if name in given:
            changes[name] = payload[name]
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
# keyboard key yourself and say what happened. "watch" mode: the probe taps one key at a time
# into the focused game window (X11/XWayland) while you watch. Results go to PROBE_PATH.

PROBE_PATH = CONFIG_DIR / "key-probe.json"
PROBE_MODES = ("ask", "watch", "results", "reset")
PROBE_BUTTONS = ("r1", "r2", "r3", "l1", "l2", "l3", "start", "select")
PROBE_EXTRA_KEYS = {  # probed only: never offered as bindings
    "escape": "Escape", "shift_l": "Shift_L", "shift_r": "Shift_R",
    "ctrl_l": "Control_L", "ctrl_r": "Control_R",
}
PROBE_LAUNCH_LOG = WRAPPER_DIR / "probe-launch.log"  # output of a game started by the probe
PROBE_SETTLE = 3.0  # seconds the game must have focus before watch mode sends its first key
PROBE_TAP = 0.15  # seconds a key is held in watch mode
PROBE_GAP = 4.0  # seconds between keys in watch mode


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
        print("  nothing recorded yet. Run --probe-keys ask (or watch).")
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


def probe_watch(data: dict, keys: list[str], args: argparse.Namespace, path: Path = PROBE_PATH) -> None:
    X, XK, display, xtest = import_xlib()
    try:
        d = open_display(display)
    except Exception as exc:
        fail(f"Cannot connect to X11: {exc}. Watch mode needs X11 or XWayland; use --probe-keys ask instead.")
    if not d.has_extension("XTEST"):
        fail("The X11 server does not support XTEST; use --probe-keys ask instead.")
    todo = [k for k in keys if k not in data["keys"]]
    trust_focus = in_gamescope_session() or detect_session() != "wayland"
    print(f"Watch mode: {len(todo)} keys, one tap every {PROBE_GAP:g} s while the game window has focus.\n"
          "Put this terminal beside the game window and click the game to start (the first key comes "
          f"{PROBE_SETTLE:g} s later). Click anywhere else to pause. Ctrl+C stops; after it you can note what any key did.\n")
    sent: list[str] = []
    paused_note = False
    focused_since = 0.0  # when the game window last gained focus
    try:
        for n, key in enumerate(todo, 1):
            code = d.keysym_to_keycode(XK.string_to_keysym(probe_keysym(key)))
            if not code:
                print(f"  [{n}/{len(todo)}] {key.upper()}: not on this keyboard layout, skipped", flush=True)
                continue
            while True:
                pids = {int(e.name) for e in _own_processes()
                        if any(_win_basename(a) in GAME_EXE_NAMES for a in _proc_cmdline(e))}
                if active_game_window(d, pids, args.title, trust_focus):
                    if not focused_since:
                        focused_since = time.monotonic()
                        if not sent:
                            print(f"  game focused: first key in {PROBE_SETTLE:g} s", flush=True)
                    if sent or time.monotonic() - focused_since >= PROBE_SETTLE:
                        break
                    time.sleep(0.1)
                    continue
                focused_since = 0.0
                if not paused_note:
                    print("  (paused: the game window does not have focus)", flush=True)
                    paused_note = True
                time.sleep(0.5)
            paused_note = False
            print(f"  [{n}/{len(todo)}] sending {key.upper()} now", flush=True)
            xtest.fake_input(d, X.KeyPress, code)
            d.sync()
            time.sleep(PROBE_TAP)
            xtest.fake_input(d, X.KeyRelease, code)
            d.sync()
            sent.append(key)
            time.sleep(PROBE_GAP)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        d.close()
    if not sent or not sys.stdin.isatty():
        return
    print("\nWhich keys did something? Type KEY=what happened (for example q=opens map), one per line; "
          "an empty line finishes. Keys you don't name are saved as 'nothing'.")
    for key in sent:
        data["keys"].setdefault(key, "")
    while True:
        line = _ask("  > ")
        if not line:
            break
        key, sep, effect = line.partition("=")
        key = key.strip().lower()
        if not sep or key not in sent:
            print(f"    use KEY=effect with one of the keys sent: {', '.join(sent)}")
            continue
        data["keys"][key] = effect.strip()
    save_probe(data, path)


def game_is_running() -> bool:
    """True while our game client or its launcher runs (any prefix)."""
    names = GAME_EXE_NAMES | {name.lower() for name in LAUNCHER_EXES}
    return any(any(_win_basename(arg) in names for arg in _proc_cmdline(entry)) for entry in _own_processes())


def probe_start_game() -> None:
    """Start the game with the saved settings in the background, as a normal launch would."""
    PROBE_LAUNCH_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(PROBE_LAUNCH_LOG, "wb") as log:
        subprocess.Popen([sys.executable, str(companion_path()), "--non-interactive"], stdin=subprocess.DEVNULL,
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
    if mode == "ask" and not sys.stdin.isatty():
        fail("--probe-keys ask needs a terminal to type answers in.")
    if sys.stdin.isatty() and not probe_wait_until_ready():
        return 0
    if mode == "ask":
        probe_ask(data, keys)
    else:
        probe_watch(data, keys, args)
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


def build_wrapper_script(companion: Path, extra_args: list[str], config_path: Path) -> str:
    """Create a launcher wrapper that opens a terminal on first run or when sudo needs a password."""
    q = shlex.quote
    companion_q = q(str(companion))
    extra_q = " ".join(q(arg) for arg in extra_args)
    check_q = " ".join(q(x) for x in worker_args())

    return f"""#!/usr/bin/env bash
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


def find_icon(companion: Path) -> str:
    base = companion.parent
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
        atomic_write_text(SETTINGS_DESKTOP_FILE, settings_desktop_entry(gui, companion), mode=0o755)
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
        build_wrapper_script(companion, forward_shortcut_args(args), CONFIG_PATH),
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
        f"Path={desktop_string(str(companion.parent))}\n"
        f"Icon={desktop_string(find_icon(companion))}\n"
        "Terminal=false\n"
        "Categories=Game;\n"
        "StartupNotify=true\n"
    )


def settings_desktop_entry(gui: Path, companion: Path) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={APP_NAME} Settings\n"
        "Comment=Controls, key bindings, runner and file checks for the ReFragmented companion\n"
        f"Exec=python3 {desktop_exec_quote(str(gui))}\n"
        f"Path={desktop_string(str(companion.parent))}\n"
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
    atomic_write_text(WRAPPER_SCRIPT, build_wrapper_script(companion_path(), forward_shortcut_args(args), CONFIG_PATH),
                      mode=0o755)
    print(f"Launcher wrapper: {WRAPPER_SCRIPT}")


def create_shortcut(target: str, args: argparse.Namespace) -> None:
    """Create one shortcut. Game shortcuts (re)write the launcher wrapper with the options given."""
    kind, _where = SHORTCUT_TARGETS[target]
    companion = companion_path()
    if kind == "settings":
        gui = companion.parent / GUI_SCRIPT_NAME
        if not is_file(gui):
            fail(f"{GUI_SCRIPT_NAME} was not found next to {companion.name}; the settings shortcut needs it.")
        content = settings_desktop_entry(gui, companion)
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
    cmd = [sudo, "sh", str(script)] + ([action] if action else [])
    print(f"Running: {shlex.join(cmd)}", flush=True)
    return subprocess.run(cmd).returncode


def handle_reinstall_worker() -> None:
    if os.geteuid() == 0:
        fail("Run --reinstall-worker as your normal desktop user; it asks sudo for root itself.")
    script = companion_path().parent / WORKER_SCRIPT_NAME
    if not is_file(script):
        fail(f"{WORKER_SCRIPT_NAME} was not found next to {companion_path().name}.")
    status = run_worker_script(script, "--reinstall")
    if status != 0:
        fail(f"{WORKER_SCRIPT_NAME} --reinstall exited with status {status}.")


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


CHECK_GROUPS = ("Settings", "Game", "Shortcuts and logs", "X11 / XWayland", "Wayland worker")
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
    return shlex.join(["python3", str(companion_path()), *args])


def companion_argv(*args: str) -> tuple[str, ...]:
    return (sys.executable, str(companion_path()), *args)


def xlib_location() -> str | None:
    """Where python-xlib would be imported from, or None if it is not installed."""
    import importlib.util
    if is_dir(USER_LIBS) and str(USER_LIBS) not in sys.path:
        sys.path.append(str(USER_LIBS))
    try:
        spec = importlib.util.find_spec("Xlib")
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    return str(Path(spec.origin).parent) if spec.origin else "installed"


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
                steam_path: Path | None = None, backend: str = "auto") -> list[FileCheck]:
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
    else:
        add(g, "info", "Game settings", f"{settings_xml} not created yet (the game writes it on first start)")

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
        elif target.resolve() != companion_path():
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
    return checks + backend_checklist(backend)


def find_tool(name: str) -> str | None:
    """A program on PATH, or in the sbin folders that a desktop user's PATH often leaves out."""
    return shutil.which(name) or shutil.which(name, path="/usr/sbin:/sbin:/usr/local/sbin")


def x11_server_features() -> dict[str, object] | str:
    """What the X server offers the helper, or why it can't be checked.

    Keys: XTEST, XFIXES, XInputExtension (2.1 or newer), EWMH (_NET_ACTIVE_WINDOW published) and
    missing_keys (game keys the keyboard layout has no key for).
    """
    if not os.environ.get("DISPLAY"):
        return "DISPLAY is not set"
    try:
        X, XK, display, _xtest = import_xlib()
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


def backend_checklist(backend: str = "auto") -> list[FileCheck]:
    """What the X11 helper and the Wayland worker each need, with a fix for each missing part.

    Missing parts of the backend this session would use are problems; missing parts of the other one
    are only listed ("missing"), since they aren't needed here.
    """
    checks: list[FileCheck] = []
    active = resolve_backend(backend)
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
    checks.append(FileCheck("info", "Backend", f"this session uses the {'X11 helper' if need else 'Wayland worker'} "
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
            checks.append(FileCheck("ok" if features["EWMH"] else "info", "Active window",
                                    "published by your desktop: focus checks follow the window in front"
                                    if features["EWMH"] else "not published: focus follows the X keyboard focus",
                                    g))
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
    checks = file_report(prefix, install, runner, settings.steam_path, settings.backend)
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
        print(f"WINEPREFIX={q(str(prefix))} winetricks -q dotnet48")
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
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    # Also set for Proton so its wineserver -w (used for auto-exit) targets the right prefix.
    env["WINEPREFIX"] = str(ctx.prefix)
    relative = ctx.install.relative_to(ctx.prefix / "drive_c")
    win_exe = "C:\\" + "\\".join((*relative.parts, launcher_name(ctx.install)))
    if runner.kind == "proton":
        ctx.compat_data_dir.mkdir(parents=True, exist_ok=True)
        # Make sure Windows system directories exist before Proton copies its runtime DLLs.
        for sub in ("system32", "syswow64"):
            (ctx.prefix / "drive_c/windows" / sub).mkdir(parents=True, exist_ok=True)
        env["STEAM_COMPAT_DATA_PATH"] = str(ctx.compat_data_dir)
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = str(
            runner.steam_root or (Path.home() / ".local/share/Steam")
        )
        env.setdefault("SteamAppId", "0")
        env.setdefault("SteamGameId", "refragmented")
        cmd = [str(runner.executable), "run", win_exe]
    else:
        cmd = [str(runner.executable), win_exe]
    try:
        out = child_output()
        proc = subprocess.Popen(cmd, cwd=ctx.install, env=env, start_new_session=True, stdout=out,
                                stderr=subprocess.STDOUT if out is not None else None)
    except OSError as exc:
        fail(f"Unable to start {runner.name}: {exc}")
    print(f"Launcher started via {runner.name} (PID {proc.pid}).", flush=True)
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


_window_pid_cache: tuple[frozenset[int], frozenset[int]] = (frozenset(), frozenset())


def game_window_pids(game_pids: set[int]) -> frozenset[int]:
    """The PIDs a game window may name: the game processes' own PIDs, plus their PIDs inside a
    container's PID namespace (Wine there writes those into _NET_WM_PID)."""
    global _window_pid_cache
    key = frozenset(game_pids)
    if _window_pid_cache[0] != key:
        inner = {p for p in map(_innermost_pid, key) if p is not None}
        _window_pid_cache = (key, key | inner)
    return _window_pid_cache[1]


def is_game_window(disp, win, game_pids: set[int], title: str | None) -> bool:
    """True only for a window of our game client in the selected prefix (fails closed).

    Nothing counts while no game process of the selected prefix runs. A window that names its
    process (_NET_WM_PID) must name one of game_pids: a window of any other process that exists
    here, such as an unrelated program or a second game instance in another prefix, never
    counts, whatever its title or WM_CLASS. Only a window without a PID, or with a PID from
    another PID namespace (a container), is judged by WM_CLASS or the --title substring.
    """
    if not game_pids:
        return False
    window_title = get_window_title(disp, win).lower()
    if "launcher" in window_title:
        return False
    pid = window_pid(disp, win)
    if pid is not None:
        if pid in game_window_pids(game_pids):
            return True
        if Path(f"/proc/{pid}").exists():
            return False
    if title and title.lower() in window_title:
        return True
    try:
        wm_class = win.get_wm_class() or ()
        if any(exe in str(part).lower() for part in wm_class for exe in GAME_EXE_NAMES):
            return True
    except Exception:
        pass
    return False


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


def game_window_with_focus(disp, game_pids: set[int], title: str | None, trust_input_focus: bool = False):
    """The focused game window, or None.

    Where the window manager publishes _NET_ACTIVE_WINDOW, that window decides: under XWayland
    the X input focus can stay on the game while a native Wayland program is in front (the
    active window is then None or another window), so a game window holding only the input
    focus doesn't count. The X input focus alone is used only without _NET_ACTIVE_WINDOW, or
    with trust_input_focus (an X11 session, or gamescope, which shows one program at a time).
    """
    focus_win = focused_game_window(disp, game_pids, title)
    if trust_input_focus:
        return focus_win
    published, active = ewmh_active_window(disp)
    if not published:
        return focus_win
    if active is None or not is_game_window(disp, active, game_pids, title):
        return None
    return focus_win or active


def active_game_window(disp, game_pids: set[int], title: str | None, trust_input_focus: bool = False) -> bool:
    """True while the game window has focus (see game_window_with_focus)."""
    return game_window_with_focus(disp, game_pids, title, trust_input_focus) is not None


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


def handle_install_xlib() -> None:
    """Install python-xlib for this user only, into USER_LIBS (no root, works on SteamOS)."""
    with tempfile.TemporaryDirectory(prefix="refragmented-venv-") as venv:
        print(f"Installing python-xlib into {USER_LIBS} (downloads it from PyPI)...", flush=True)
        steps = (
            [sys.executable, "-m", "venv", venv],
            [str(Path(venv) / "bin/python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
             "--upgrade", "--target", str(USER_LIBS), "python-xlib"],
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
    # Wayland desktop the window manager's active window must agree (see game_window_with_focus).
    trust_input_focus = gamescope or session_type != "wayland"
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

    def stop_capture() -> None:
        nonlocal enabled, retry_until
        retry_until = 0.0
        release()
        mouse_down.clear()
        if enabled:
            enabled = False
            set_cursor_hidden(None)
            if pointer_grabbed:
                d.ungrab_pointer(X.CurrentTime)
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
            w = game_window_with_focus(d, game_pids, settings.title, trust_input_focus)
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
            if w and retry_until and now >= next_retry and f8.armed and not f8_down:
                result = w.grab_pointer(
                    False,
                    X.PointerMotionMask | X.ButtonPressMask | X.ButtonReleaseMask,
                    X.GrabModeAsync,
                    X.GrabModeAsync,
                    w,
                    X.NONE,
                    X.CurrentTime,
                )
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
            focused = bool(game_pids) and active_game_window(x11_disp, game_pids, settings.title)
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
                            "Select) one key at a time: ask (you press, default), watch (taps keys into "
                            "the focused game window, X11/XWayland), results, reset")
    tools.add_argument("--check-files", action="store_true",
                       help="Check every file the toolkit uses or creates (settings, game, shortcuts, worker, "
                            "python-xlib, logs, X11 and Wayland needs) and suggest a fix for each problem; changes "
                            "nothing. Exit status 1 if something is wrong")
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
    exclusive = [f for f in ("cleanup", "remove_shortcuts", "create_shortcuts", "reinstall_worker",
                             "create_shortcut", "remove_shortcut", "list_shortcuts",
                             "show_defaults", "clear_defaults", "list_runners", "bind", "install_xlib",
                             "reset_bindings", "show_bindings", "check_files", "save_only", "probe_keys")
                 if getattr(args, f) not in (None, False)]
    if len(exclusive) > 1:
        parser.error("choose only one of: " + ", ".join("--" + f.replace("_", "-") for f in exclusive))
    if args.runner is not None and args.proton_path is not None:
        parser.error("--runner and --proton-path cannot be combined")
    if args.yes and not args.cleanup:
        parser.error("--yes only goes with --cleanup")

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
        handle_reinstall_worker()
        return 0
    if args.install_xlib:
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
        if resolve_backend(settings.backend) == "evdev":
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
