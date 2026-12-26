#!/usr/bin/env python3
"""Tests for refragmented-gui.py, the optional settings window.

The first part checks the settings logic without a window: loading config.json, validation and
the slider limits, what Save writes, the matching command-line options, and how pressed keys map
to input names. The second part opens the real window (it needs tkinter and an X server, such as
Xvfb) and drives it: changing sliders, toggles and choices, remapping keys by pressing them and by
picking them from the list, moving an input between actions, saving, reverting, the file checker,
running command-line actions, and the confirmed cleanup. Without tkinter or a display the second
part is skipped and says so.

Everything runs inside a throwaway home folder, like the other test scripts.
"""
import argparse, contextlib, importlib.util, json, os, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                             epilog="Output: one PASS/FAIL line per check, then the failure count. "
                                    "Exit status 0 when everything passes, 1 otherwise.\n\n"
                                    "example:\n  Xvfb :1 -screen 0 1280x800x24 &\n"
                                    "  DISPLAY=:1 python3 tests/test_gui.py")
ap.add_argument("gui", nargs="?", default=str(HERE.parent / "refragmented-gui.py"),
                help="path to refragmented-gui.py (default: the one next to the tests folder)")
ARGS = ap.parse_args()

if not str(Path.home()).startswith(tempfile.gettempdir()):
    env = dict(os.environ, HOME=tempfile.mkdtemp(prefix="rf-gui-test-home-"))
    env.pop("XDG_CONFIG_HOME", None)
    env.pop("XDG_DATA_HOME", None)
    os.execve(sys.executable, [sys.executable, "-I", str(Path(__file__).resolve()), ARGS.gui], env)

GUI = Path(ARGS.gui).resolve()
spec = importlib.util.spec_from_file_location("rfgui", GUI)
g = importlib.util.module_from_spec(spec)
sys.modules["rfgui"] = g
spec.loader.exec_module(g)
rf = g.load_companion()
HOME = Path.home()
failures = 0


def check(name, cond, detail=""):
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures += 1


def raises(fn, exc=g.ValidationError):
    try:
        fn()
    except exc:
        return True
    return False


def saved():
    return json.loads(rf.CONFIG_PATH.read_text()) if rf.CONFIG_PATH.exists() else {}


# --- settings logic (no window) ---
check("companion loaded from next to the GUI", Path(rf.__file__).resolve() == GUI.parent / "refragmented-linux.py")
v = g.values_from_config(rf, {})
check("defaults: built-in values", v["sensitivity"] == rf.DEFAULT_SENSITIVITY and v["camera_keys"] == "hold"
      and v["camera_feel"] == "follow" and not v["game_speed_enabled"] and v["runner"] == "auto"
      and v["bindings"] == rf.DEFAULT_BINDINGS)
r = g.slider_ranges(rf)
check("sliders: limits come from the companion", r["game_camera_speed"][:2] == rf.GAME_CAMERA_SPEED_RANGE
      and r["scroll_step"][1] == rf.MAX_SCROLL_STEP and r["sensitivity"][3] == rf.MAX_SENSITIVITY)
check("validate: number in range", g.check_number(rf, "sensitivity", "2.345") == 2.35)
for key, bad in (("sensitivity", "abc"), ("sensitivity", "0"), ("sensitivity", "101"), ("scroll_step", "11"),
                 ("game_camera_speed", "0.1"), ("game_camera_speed", "3.5")):
    check(f"validate: {key}={bad} refused", raises(lambda: g.check_number(rf, key, bad)))

v.update(sensitivity="1.75", invert_y=True, camera_keys="tap", game_speed_enabled=True, game_camera_speed="1.5",
         title="  Re-Fragment ", wine_prefix="~/pfx")
ch = g.config_changes(rf, v)
check("save: values converted", ch["sensitivity"] == 1.75 and ch["invert_y"] is True and ch["camera_keys"] == "tap"
      and ch["game_camera_speed"] == 1.5 and ch["title"] == "Re-Fragment" and ch["wine_prefix"] == str(HOME / "pfx"))
check("save: empty paths and automatic runner remove keys", ch["install_dir"] is None and ch["runner"] is None
      and ch["proton_path"] is None)
v2 = dict(v, game_speed_enabled=False)
check("save: game speed off removes it", g.config_changes(rf, v2)["game_camera_speed"] is None)
check("save: bad choice refused", raises(lambda: g.config_changes(rf, dict(v, camera_feel="wobbly"))))
check("save: conflicting bindings refused", raises(lambda: g.config_changes(
    rf, dict(v, bindings=dict(rf.DEFAULT_BINDINGS, triangle=("space",))))))
check("save: reserved key refused", raises(lambda: g.config_changes(
    rf, dict(v, bindings=dict(rf.DEFAULT_BINDINGS, triangle=("w",))))))
check("save: runner kind kept", g.config_changes(rf, dict(v, runner="proton"))["runner"] == "proton")
wine = HOME / "bin/wine"; wine.parent.mkdir(parents=True, exist_ok=True)
wine.write_text("#!/bin/sh\nexit 0\n"); wine.chmod(0o755)
ch = g.config_changes(rf, dict(v, runner=str(wine)))
check("save: runner path stored like the command line", ch["runner"] == str(wine) and ch["runner_kind"] == "wine"
      and ch["runner_name"])

args = g.cli_args_for(v)
parsed = rf.build_parser().parse_args(["--save-only"] + args)
check("command line: same values", parsed.sensitivity == 1.75 and parsed.invert_y is True
      and parsed.camera_keys == "tap" and parsed.game_camera_speed == 1.5 and parsed.title == "Re-Fragment")
parsed = rf.build_parser().parse_args(["--save-only"] + g.cli_args_for(v2))
check("command line: game speed off", parsed.game_camera_speed == rf.GAME_SPEED_OFF)
bind = g.bind_args_for(rf, dict(rf.DEFAULT_BINDINGS, triangle=("r", "mouse_back"), square=()))
check("command line: bindings", bind == ["--bind", "square=none", "--bind", "triangle=r,mouse_back"], bind)
check("command line: default bindings reset", g.bind_args_for(rf, rf.DEFAULT_BINDINGS) == ["--reset-bindings"])

# Save through the GUI's code, then read it back with the command line.
g.save_values(rf, dict(v, bindings=dict(rf.DEFAULT_BINDINGS, triangle=("r",))))
out = subprocess.run([sys.executable, rf.__file__, "--show-defaults"], capture_output=True, text=True).stdout
check("round trip: the command line sees GUI settings", "sensitivity: 1.75" in out and "camera_keys: tap" in out
      and "key bindings: changed" in out, out)
check("round trip: config stays private", (rf.CONFIG_PATH.stat().st_mode & 0o777) == 0o600)
back = g.values_from_config(rf, rf.load_saved_config())
check("round trip: loads what it saved", g.comparable(back) == g.comparable(
    dict(v, sensitivity=1.75, game_camera_speed=1.5, title="Re-Fragment", wine_prefix=str(HOME / "pfx"),
         bindings=dict(rf.DEFAULT_BINDINGS, triangle=("r",)))), (g.comparable(back)))
subprocess.run([sys.executable, rf.__file__, "--save-only", "--game-camera-speed", "off", "--camera-keys", "hold"],
               capture_output=True)
back = g.values_from_config(rf, rf.load_saved_config())
check("round trip: GUI sees command-line changes", not back["game_speed_enabled"] and back["camera_keys"] == "hold")
legacy = g.values_from_config(rf, {"runner": "proton", "proton_path": "/x/GE-Proton9-27"})
check("older config: Proton build folder shown", legacy["runner"] == "/x/GE-Proton9-27")

for keysym, want in (("r", "r"), ("R", "r"), ("F5", "f5"), ("Prior", "pageup"), ("KP_7", "kp7"), ("space", "space"),
                     ("bracketleft", "bracketleft"), ("Alt_R", "alt_r")):
    check(f"keys: {keysym} -> {want}", g.input_for_key(rf, keysym)[0] == want, g.input_for_key(rf, keysym))
for keysym, why in (("w", "used by the game"), ("Return", "used by the game"), ("Shift_L", "Shift and Ctrl"),
                    ("Escape", "never"), ("KP_Home", "Num Lock"), ("Menu", "isn't one")):
    name, msg = g.input_for_key(rf, keysym)
    check(f"keys: {keysym} refused", name is None and why in msg, msg)
_keys, buttons = g.tk_input_names(rf)
check("keys: mouse buttons", buttons == {1: "mouse_left", 2: "mouse_middle", 3: "mouse_right", 8: "mouse_back",
                                          9: "mouse_forward"})
term = g.in_terminal(["xterm", "-e"], ["python3", "/a b/c.py", "--x"])
check("terminal: command quoted and kept open", term[:3] == ["xterm", "-e", "bash"] and "'/a b/c.py'" in term[-1]
      and "read -r" in term[-1])
# The window closes by itself on success and waits for Enter on an error: run the script without a terminal.
import subprocess as _sp
for cmd, code, waits in ((["true"], 0, False), (["false"], 1, True)):
    script = g.in_terminal([], cmd)[-1].replace("sleep 2", "sleep 0")
    r = _sp.run(["bash", "-c", script], input="\n", capture_output=True, text=True, timeout=10)
    check(f"terminal: {cmd[0]} closes {'after Enter' if waits else 'by itself'}",
          r.returncode == code and ("Press Enter" in r.stdout) == waits, r.stdout)

# Light/dark detection, with fake desktop answers.
def fake_run(answers):
    return lambda cmd, timeout=3: next((out for key, out in answers.items() if key in " ".join(cmd)), "")
g.shutil.which = (lambda real: (lambda name, path=None: "/usr/bin/" + name if name in ("gdbus", "gsettings")
                                else real(name, path=path)))(g.shutil.which)
check("theme: portal dark", g.detect_dark_mode({}, HOME, fake_run({"portal": "(<<uint32 1>>,)"})) is True)
check("theme: portal light", g.detect_dark_mode({}, HOME, fake_run({"portal": "(<<uint32 2>>,)"})) is False)
check("theme: portal no preference falls back to GNOME setting",
      g.detect_dark_mode({"XDG_CURRENT_DESKTOP": "GNOME"}, HOME,
                         fake_run({"portal": "(<<uint32 0>>,)", "color-scheme": "'prefer-dark'"})) is True)
cos = HOME / "cosmic-home/.config/cosmic/com.system76.CosmicTheme.Mode/v1"
cos.mkdir(parents=True)
(cos / "is_dark").write_text("true")
check("theme: COSMIC setting", g.detect_dark_mode({"XDG_CURRENT_DESKTOP": "COSMIC"}, HOME / "cosmic-home",
                                                  fake_run({})) is True)
kde = HOME / "kde-home/.config"
kde.mkdir(parents=True)
(kde / "kdeglobals").write_text("[General]\nColorScheme=Vapor\n\n[Colors:Window]\nBackgroundNormal=35,38,41\n")
check("theme: KDE colours (dark window background)",
      g.detect_dark_mode({"XDG_CURRENT_DESKTOP": "KDE"}, HOME / "kde-home", fake_run({})) is True)
(kde / "kdeglobals").write_text("[Colors:Window]\nBackgroundNormal=239,240,241\n")
check("theme: KDE colours (light)", g.detect_dark_mode({"XDG_CURRENT_DESKTOP": "KDE"}, HOME / "kde-home",
                                                       fake_run({})) is False)
check("theme: GTK_THEME", g.detect_dark_mode({"GTK_THEME": "Adwaita:dark"}, HOME, fake_run({})) is True)
check("theme: light when nothing is known", g.detect_dark_mode({}, HOME / "nowhere", fake_run({})) is False)
check("theme: forced choices", g.palette_for("dark") == g.DARK and g.palette_for("light") == g.LIGHT)
g.shutil.which = __import__("shutil").which

# Game settings (model)
O = rf.GAME_OPTION_BY_KEY
CI = rf.ClientInfo
check("home: current client in green", g.home_status_texts(rf, CI(None, file_version="v0.1.825a", state="current",
      endpoint="h:1"), True) == (("v0.1.825a", "Ok.TLabel", "Matches what the official launcher installed."),
      ("Online", "Ok.TLabel", "The server answers. Logins can still be closed during maintenance.")))
check("home: changed client warns, server down", [x[1] for x in g.home_status_texts(rf, CI(None, state="changed",
      endpoint="h:1"), False)] == ["Warn.TLabel", "Bad.TLabel"])
check("home: missing client, no server recorded", g.home_status_texts(rf, CI(None, state="missing"), None)[0][0]
      == "Not installed" and g.home_status_texts(rf, CI(None, state="missing"), None)[1][0] == "Unknown")
real_installed, real_backend = rf.installed_worker_version, rf.resolve_backend
rf.installed_worker_version, rf.resolve_backend = (lambda: "4.18"), (lambda b: "evdev")
check("home: server checked every 10 minutes, worker every minute", g.SERVER_REFRESH_MS == 600_000
      and g.WORKER_REFRESH_MS == 60_000)
check("worker notice: outdated worker", g.worker_notice(rf, "auto")[1] == "Reinstall worker")
rf.installed_worker_version = lambda: None
check("worker notice: missing where Wayland needs it", g.worker_notice(rf, "auto")[1] == "Install worker")
check("worker notice: missing, it mentions starting without Wayland input",
      "Turn off" in g.worker_notice(rf, "auto")[0])
check("worker notice: nothing missing-wise with the Wayland bindings off",
      g.worker_notice(rf, "auto", False, False) == ("", ""))
real_worker_installed = rf.is_wayland_worker_installed
rf.is_wayland_worker_installed = lambda: False
check("worker notice: nothing while Mouse Look & Buttons does the input", g.worker_notice(rf, "auto", True) == ("", ""))
rf.is_wayland_worker_installed = lambda: True
check("worker notice: with Mouse Look & Buttons, an installed worker is offered for removal",
      g.worker_notice(rf, "auto", True)[1] == "Remove worker")
rf.is_wayland_worker_installed = real_worker_installed
rf.resolve_backend = lambda b: "x11"
check("worker notice: nothing when X11 doesn't need it", g.worker_notice(rf, "auto") == ("", ""))
rf.installed_worker_version = lambda: rf.WORKER_VERSION
check("worker notice: nothing when current", g.worker_notice(rf, "auto") == ("", ""))
rf.installed_worker_version, rf.resolve_backend = real_installed, real_backend
v3 = dict(v, launch_with="chaosgate", chaosgate_dir="~/cg")
ch3 = g.config_changes(rf, v3)
check("chaosgate: saved like the command line", ch3["launch_with"] == "chaosgate" and ch3["chaosgate_dir"] == str(HOME / "cg")
      and g.config_changes(rf, v)["launch_with"] is None)
parsed = rf.build_parser().parse_args(["--save-only"] + g.cli_args_for(v3))
check("chaosgate: command-line options", parsed.launch_with == "chaosgate" and parsed.chaosgate_dir == Path("~/cg"))
check("chaosgate: bad choice refused", raises(lambda: g.config_changes(rf, dict(v, launch_with="steam"))))
check("game settings: widget texts", g.game_widget_text(rf, O["aspect_mode"], "stretch") == "Stretched"
      and g.game_widget_text(rf, O["chat_log_party_color"], "7584255") == "#73B9FF"
      and g.game_widget_text(rf, O["vsync"], "TRUE") == "true" and g.game_widget_text(rf, O["fps_cap"], "75") == "75")
check("game settings: widget values", g.game_widget_value(rf, O["fps_cap"], "144 FPS") == "144"
      and g.game_widget_value(rf, O["fps_cap"], " 75 ") == "75"
      and g.game_widget_value(rf, O["display_mode"], "Borderless windowed") == "display_mode=borderless;fullscreen=true")
check("game settings: only changed widgets", g.game_settings_wanted(
    rf, [O["fps_cap"], O["vsync"]], {"fps_cap": "60 FPS", "vsync": "true"}, {"fps_cap": "120 FPS", "vsync": "true"})
      == {"fps_cap": "120"})
check("game settings: monitor size from xrandr", g.screen_size(
    lambda cmd: "HDMI-1 connected primary 3440x1440+0+0 (normal)\nDP-1 connected 1920x1080+3440+0") == "3440x1440"
      and g.screen_size(lambda cmd: "") is None)

# --- the window ---
tk_ok = importlib.util.find_spec("tkinter") is not None
if not tk_ok or not os.environ.get("DISPLAY"):
    print("SKIP window tests: " + ("tkinter is not installed" if not tk_ok else "no DISPLAY (run under Xvfb)"))
else:
    tkinter = importlib.import_module("tkinter")
    from tkinter import messagebox
    os.environ["REFRAGMENTED_GUI_TEST"] = "1"
    answers = []
    messagebox.askyesno = lambda *a, **k: answers.append(a) or True
    messagebox.showerror = lambda *a, **k: answers.append(("error",) + a)
    messagebox.showinfo = lambda *a, **k: answers.append(("info",) + a)
    messagebox.askyesnocancel = lambda *a, **k: True
    rf.CONFIG_PATH.unlink()
    import tkinter.ttk  # noqa: F401  (for isinstance checks below)
    app = g.run_gui(rf, Path(rf.__file__))
    root = app.root
    # The window's own dialogs (themed popups): answer them like the person would, and record them.
    dialogs = []

    def fake_message(title, text, kind="info", buttons=(("OK", True),), default=True):
        dialogs.append((kind, title, text))
        answers.append((kind, title, text))
        return default
    app.message = fake_message

    def settle(seconds=0.2):
        end = time.time() + seconds
        while time.time() < end:
            root.update()
            time.sleep(0.02)

    def wait_cli(timeout=30):
        end = time.time() + timeout
        while time.time() < end and (app.proc is None or app.proc.poll() is None or not app.output.empty()):
            settle(0.1)
        settle(0.3)

    # The AppImage opens this window by default: its daily update check runs from here too, not only from a launch.
    real_image, real_check = rf.appimage_path, rf.check_update
    updates = []

    def fake_check(settings, install, fetch=None, quiet=False, say=print):
        updates.append(install)
        say("Version 9.9.9 is available (test).")
        say("Updated to 9.9.9. It is used from the next start.")
        return 0
    rf.appimage_path, rf.check_update = (lambda: Path("/tmp/fake.AppImage")), fake_check
    with contextlib.suppress(FileNotFoundError):
        rf.UPDATE_CHECK_FILE.unlink()
    app.start_auto_update()
    end = time.time() + 5
    while time.time() < end and "Updated to 9.9.9" not in app.console.get("1.0", "end"):
        settle(0.1)
    check("update: the settings window runs the daily check and shows what it did", updates == [True]
          and "Updated to 9.9.9" in app.console.get("1.0", "end"))
    app.start_auto_update()
    check("update: once a day (the window claims the check, so a launch from it doesn't check again)",
          updates == [True] and not rf.update_check_due())
    rf.UPDATE_CHECK_FILE.unlink()
    saved_auto = rf.load_saved_config()
    rf.update_saved_settings({"auto_update": False})
    app.start_auto_update()
    settle(0.6)
    check("update: off with Update automatically off", updates == [True])
    rf.appimage_path, rf.check_update = real_image, real_check
    with contextlib.suppress(FileNotFoundError):
        rf.CONFIG_PATH.unlink()
    if saved_auto:
        rf.atomic_write_text(rf.CONFIG_PATH, json.dumps(saved_auto))

    settle()
    check("window: opens with defaults, nothing to save", not app.dirty and "Saved" in app.status.cget("text")
          and app.save_button.instate(["disabled"]))
    check("window: nine tabs, Home then First run, ChaosGate after Game & runner",
          [app.notebook.tab(t, "text").strip() for t in app.notebook.tabs()]
          == ["Home", "First run", "Controls", "Keys", "Game settings", "Game & runner", "ChaosGate", "Checks", "Tools"])
    check("first run: shown first when nothing is saved yet", app.notebook.select() == str(app.first_tab))
    app.refresh_first_run()
    settle()
    step_texts = [w.cget("text") for row in app.first_steps.winfo_children() for w in row.winfo_children()
                  if isinstance(w, tkinter.ttk.Label)]
    check("first run: lists the setup steps with .NET 4.8", any(".NET Framework 4.8" in t for t in step_texts),
          step_texts)
    app.first_mode.set("again")
    app.refresh_first_run()
    settle()
    check("first run: setting up again shows the extra tools", app.first_extra.winfo_manager() == "pack")
    app.first_mode.set("first")
    app.refresh_first_run()
    home_tab = app.notebook.nametowidget(app.notebook.tabs()[0])
    check("home: Launch game is on the Home tab", str(app.launch_button).startswith(str(home_tab)))
    check("home: setup shows the runner", "[wine]" in app.home_setup["runner"].cget("text")
          or "none found" in app.home_setup["runner"].cget("text"), app.home_setup["runner"].cget("text"))
    # Mouse Look & Buttons doing the input: the Controls and Keys tabs are put away on Tools, which opens them in a
    # window of their own, and everything is back without the mod.
    names = lambda: [app.notebook.tab(t, "text").strip() for t in app.notebook.tabs()
                     if app.notebook.tab(t, "state") != "hidden"]
    app.notebook.select(app.controls_tab)
    app.input_by_mod = True
    app.apply_input_lock()
    settle()
    check("mod input: Controls and Keys hidden", "Controls" not in names() and "Keys" not in names()
          and app.notebook.select() == str(app.tools_tab), names())
    check("mod input: Tools offers them, and its input installs are off",
          app.input_card.winfo_manager() == "grid" and all(w.instate(["disabled"]) for w in app.input_areas)
          and len(app.input_areas) == 2)
    app.open_input_window()
    settle()
    check("mod input: the window holds both pages, editable", app.input_window_open
          and app.input_holder.winfo_ismapped() and len(app.input_tabs.tabs()) == 2
          and "Controls" not in names() and all(b.winfo_manager() for b in app.input_banners))
    was = app.vars["sensitivity"].get()
    app.vars["sensitivity"].set("3.1")
    settle()
    check("mod input: a change in the window counts as unsaved", app.dirty)
    app.vars["sensitivity"].set(was)
    settle()
    app.close_input_window()
    settle()
    check("mod input: closing the window keeps them on Tools", not app.input_window_open
          and "Controls" not in names() and not app.input_holder.winfo_ismapped())
    app.open_input_window()
    settle()
    app.input_by_mod = False
    app.apply_input_lock()
    settle()
    check("mod input: without the mod the window closes and the tabs come back in place",
          not app.input_window_open and names()[:4] == ["Home", "First run", "Controls", "Keys"]
          and app.input_card.winfo_manager() == "" and all(w.instate(["!disabled"]) for w in app.input_areas)
          and not any(b.winfo_manager() for b in app.input_banners), names())
    # The one-time notice, which removes an installed worker.
    removed = []
    real_uninstall, app.uninstall_worker = app.uninstall_worker, lambda: removed.append(1)
    rf.is_wayland_worker_installed = lambda: True
    app.input_by_mod = True
    shown = len(dialogs)
    app.mod_input_notice()
    check("mod input notice: shown once, and the worker removed", len(dialogs) == shown + 1 and removed == [1]
          and "no longer need input control outside the game" in dialogs[-1][2] and rf.notice_seen(g.MOD_INPUT_NOTICE))
    app.mod_input_notice()
    check("mod input notice: not again", len(dialogs) == shown + 1 and removed == [1])
    app.input_by_mod = False
    app.apply_input_lock()
    app.uninstall_worker = real_uninstall
    rf.is_wayland_worker_installed = real_worker_installed
    sf = app.notebook.nametowidget(app.notebook.tabs()[2])
    app.notebook.select(sf)  # sized by the notebook again (it was in the input window above)
    settle()
    sf.canvas.yview_moveto(1.0)
    settle()
    check("window: controls tab scrolls on small screens", sf.canvas.yview()[0] > 0, sf.canvas.yview())
    for key in ("sensitivity", "scroll_step"):
        scale = app.sliders[key].controls[1]
        scale.set(float(scale.cget("to")) * 0.7)
        settle()
        check(f"sliders: moving the {key} slider enables Save (4.22)", app.dirty and app.save_button.instate(["!disabled"])
              and "Unsaved" in app.status.cget("text"), app.status.cget("text"))
        app.revert()
        settle()
    app.vars["sensitivity"].set("2.50")
    settle()
    check("slider: follows the typed value", abs(app.sliders["sensitivity"].controls[1].get() - 2.5) < 0.01 and app.dirty
          and "Unsaved" in app.status.cget("text"))
    app.vars["sensitivity"].set("abc")
    settle()
    check("validation: bad value blocks saving", app.save_button.instate(["disabled"])
          and "not a number" in app.status.cget("text"))
    app.vars["sensitivity"].set("50")
    settle()
    check("validation: typed value past the slider allowed", app.save_button.instate(["!disabled"]))
    app.vars["sensitivity"].set("2.5")
    check("game speed: slider off until enabled", app.game_speed_row.controls[1].instate(["disabled"]))
    app.vars["game_speed_enabled"].set(True)
    settle()
    check("game speed: enabling turns the slider on", app.game_speed_row.controls[1].instate(["!disabled"]))
    app.game_speed_row.controls[1].set(2.0)
    settle()
    check("slider: moving it updates the value", app.vars["game_camera_speed"].get() == "2.00",
          app.vars["game_camera_speed"].get())
    app.vars["invert_y"].set(True)
    app.vars["camera_feel"].set("stick")
    app.vars["block_real_keys"].set("mouselook")
    settle()
    check("command line shown for the same settings", "--save-only" in app.cli_label.cget("text")
          and "--camera-feel stick" in app.cli_label.cget("text"))

    # Key remapping: press a key in the capture window.
    app.capture_input("triangle")
    settle()
    app.capture_window.event_generate("<KeyPress>", keysym="w")
    settle()
    check("remap: reserved key refused", app.capture_window.winfo_exists() and app.bindings["triangle"] == ("tab",))
    app.capture_window.event_generate("<KeyPress>", keysym="g")
    settle()
    check("remap: pressed key added", app.bindings["triangle"] == ("tab", "g"), app.bindings["triangle"])
    app.capture_input("square")
    settle()
    pad = app.capture_window.pad
    pad.event_generate("<ButtonPress-3>", x=5, y=5)
    settle()
    check("remap: clicked mouse button moved from cross after asking", app.bindings["square"] == ("mouse_middle", "mouse_right")
          and app.bindings["cross"] == ("space",) and any("Move it" in str(a) for a in answers), app.bindings)
    app.capture_input("capture")
    settle()
    combo = app.capture_window.pick_box
    check("remap: list for keys only offers keys", not any("mouse" in x for x in combo.cget("values")))
    combo.current(list(combo.cget("values")).index("F7  (f7)"))
    combo.event_generate("<<ComboboxSelected>>")
    app.capture_window.pick_add.invoke()
    settle()
    check("remap: picked from the list", app.bindings["capture"] == ("f8", "f7"), app.bindings["capture"])
    app.remove_input("capture", "f8")
    app.remove_input("capture", "f7")
    check("remap: last key of a toggle can't be removed", app.bindings["capture"] == ("f7",)
          and any("needs at least one key" in str(a) for a in answers))
    app.remove_input("square", "mouse_middle")
    app.remove_input("square", "mouse_right")
    check("remap: a face button can be unbound", app.bindings["square"] == ())
    check("save: Ctrl+S / Save writes config.json", app.save())
    data = saved()
    check("save: everything written", data.get("sensitivity") == 2.5 and data.get("invert_y") is True
          and data.get("camera_feel") == "stick" and data.get("block_real_keys") == "mouselook"
          and data.get("game_camera_speed") == 2.0
          and data.get("bindings") == {"capture": ["f7"], "cross": ["space"], "square": [], "triangle": ["tab", "g"]},
          data)
    check("save: window clean afterwards", not app.dirty and app.save_button.instate(["disabled"]))
    out = subprocess.run([sys.executable, rf.__file__, "--show-bindings"], capture_output=True, text=True).stdout
    check("save: command line sees the bindings", "triangle     tab, g" in out and "square       (none)" in out, out)

    app.vars["scroll_step"].set("3.00")
    app.revert()
    settle()
    check("revert: back to saved", app.vars["scroll_step"].get() == "1.00" and not app.dirty)

    # Runner and paths
    labels = list(app.runner_values)
    check("runner: choices include automatic and kinds", labels[:3] == ["Automatic (best match)", "Wine (best found)",
                                                                        "Proton (best found)"])
    app.vars["runner_label"].set("Wine (best found)")
    app.vars["wine_prefix"].set(str(HOME / "my-prefix"))
    app.save()
    check("runner: saved", saved().get("runner") == "wine" and saved().get("wine_prefix") == str(HOME / "my-prefix"))

    # File checker
    app.check_files()
    settle()
    groups = [app.tree.item(i, "text") for i in app.tree.get_children()]
    check("checks: grouped into files, X11 and Wayland", groups == list(rf.CHECK_GROUPS), groups)
    rows = {app.tree.item(i, "text"): app.tree.item(i, "values") for grp in app.tree.get_children()
            for i in app.tree.get_children(grp)}
    check("checks: table filled", "Saved settings" in rows and "Game launcher" in rows and "python-xlib" in rows
          and "python3-evdev" in rows, sorted(rows))
    check("checks: the unused backend is marked, not failed", "Miss" in rows.get("/dev/uinput", ("",))[0]
          or "OK" in rows.get("/dev/uinput", ("",))[0], rows.get("/dev/uinput"))
    check("files: first problem selected and shown", app.tree.selection() and ":" in app.detail.cget("text"))
    check("files: summary", "problem(s)" in app.summary.cget("text"))
    # Fixes: a selected problem shows its fix; Copy fix copies it; Run fix runs a runnable one and checks again.
    os.chmod(rf.CONFIG_PATH, 0o644)
    app.check_files(); settle()
    privacy = next(iid for iid, ch in app.check_rows.items() if ch.item == "Settings privacy")
    app.tree.selection_set(privacy); app.show_tree_row(); settle()
    check("fixes: the fix is shown with the row", app.fix_label.cget("text").startswith("Fix: chmod 600"), app.fix_label.cget("text"))
    check("fixes: Run fix and Copy fix enabled for a runnable fix", not app.run_fix_button.instate(["disabled"])
          and not app.copy_fix_button.instate(["disabled"]))
    app.copy_fix(); settle()
    check("fixes: Copy fix copies the command", app.root.clipboard_get().startswith("chmod 600"))
    app.run_fix(); wait_cli(); settle()
    check("fixes: Run fix applied it", (rf.CONFIG_PATH.stat().st_mode & 0o077) == 0)
    check("fixes: checks run again afterwards", not any(ch.item == "Settings privacy" for ch in app.check_rows.values()))
    ok_row = next(iid for iid, ch in app.check_rows.items() if ch.status == "ok")
    app.tree.selection_set(ok_row); app.show_tree_row(); settle()
    check("fixes: nothing to run for a row without a fix", app.run_fix_button.instate(["disabled"]) and app.fix_label.cget("text") == "")

    # Command-line actions run as the command line, output in the pane.
    app.run_cli(["--show-defaults"])
    wait_cli()
    text = app.console.get("1.0", "end")
    check("tools: command output shown", "$ python3 refragmented-linux.py --show-defaults" in text
          and "camera_feel: stick" in text and "exit status 0" in text, text[-600:])
    app.vars["sensitivity"].set("4.00")
    settle()
    app.run_cli(["--save-only", "--scroll-step", "2"])
    wait_cli()
    check("tools: unsaved edits kept after a command", app.vars["sensitivity"].get() == "4.00")
    app.revert()
    settle()
    check("tools: command-line change picked up", app.vars["scroll_step"].get() == "2.00")
    app.vars["game_speed_enabled"].set(False)
    app.save()
    check("save: game speed off removes it from config.json", "game_camera_speed" not in saved())

    # Launch: in a terminal app when there is one, otherwise detached, following its new log here.
    rf.WRAPPER_LOG.parent.mkdir(parents=True, exist_ok=True)
    rf.WRAPPER_LOG.write_text("previous run, not shown\n")
    stub = HOME / "stub.py"
    stub.write_text("import os, sys\nfrom pathlib import Path\nlog = Path(sys.argv[1]); tmp = log.with_suffix('.tmp')\n"
                    "tmp.write_text('helper started ' + str(sys.argv[2:]) + ' ' + os.environ.get('REFRAGMENTED_LOG_ONLY', '')"
                    " + '\\n')\nos.replace(tmp, log)\n")
    app.companion_cmd = lambda args: [sys.executable, str(stub), str(rf.WRAPPER_LOG)] + args
    g.find_terminal = lambda: None
    real_gate = app.worker_gate
    app.worker_gate = lambda: []   # no Wayland worker question here (checked below)
    app.launch()
    end = time.time() + 10
    while time.time() < end and "helper started" not in app.console.get("1.0", "end"):
        settle(0.1)
    text = app.console.get("1.0", "end")
    check("launch: without a terminal app, its new log is followed", "helper started ['--non-interactive'] 1" in text
          and "previous run" not in text, text[-300:])
    # The worker missing on Wayland: the question's answer reaches the companion.
    real_msg, real_res, real_inst, real_wi = app.message, rf.resolve_backend, rf.is_wayland_worker_installed, \
        app.saved_values.get("wayland_input", True)
    rf.resolve_backend, rf.is_wayland_worker_installed = (lambda b: "evdev"), (lambda: False)
    app.saved_values["wayland_input"] = True
    asked = {}
    app.message = lambda title, text, kind="info", buttons=(), default=None: (asked.setdefault("b", buttons), "once")[1]
    check("launch: worker missing, 'once' starts without Wayland input this time", real_gate() == ["--no-input-once"]
          and any(v == "off" for _l, v in asked["b"]))
    app.message = lambda *a, **k: "cancel"
    check("launch: worker missing, Cancel doesn't launch", real_gate() is None)
    rf.resolve_backend = lambda b: "x11"
    check("launch: no question when Wayland isn't used", real_gate() == [])
    app.message, rf.resolve_backend, rf.is_wayland_worker_installed = real_msg, real_res, real_inst
    app.saved_values["wayland_input"] = real_wi
    app.worker_gate = real_gate
    app.tail = None
    record = HOME / "term-args"
    fake_term = HOME / "bin/fake-term"
    fake_term.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {record}\n"); fake_term.chmod(0o755)
    g.find_terminal = lambda: [str(fake_term), "-e"]
    app.launch()
    end = time.time() + 10
    while time.time() < end and not record.exists():
        settle(0.1)
    settle(0.3)
    got = record.read_text() if record.exists() else ""
    check("launch: opens the helper in a terminal app", "bash" in got and "stub.py" in got and "read -r" in got, got)

    del app.companion_cmd  # back to the real companion

    # Logs switch
    app.vars["logs"].set(False)
    app.save()
    check("logs: off saved as --no-logs does", saved().get("logs") is False)
    check("logs: command line shown", "--no-logs" in app.cli_label.cget("text"))
    app.vars["logs"].set(True)
    app.save()
    check("logs: on removes the key", "logs" not in saved())

    # Shortcuts, one at a time
    # Game settings tab: a game folder with the game's own settings file.
    gpfx = HOME / "gs-prefix"
    ginst = gpfx / rf.GAME_SUBDIR
    (ginst / "Settings/Public").mkdir(parents=True)
    (gpfx / "drive_c/windows").mkdir(parents=True)
    gxml = ginst / "Settings/Public/settings.xml"
    gxml.write_bytes(b'<?xml version="1.0" encoding="utf-8"?>\r\n<settings>\r\n  <fps_cap>60</fps_cap>\r\n'
                     b'  <vsync>true</vsync>\r\n  <aspect_mode>original</aspect_mode>\r\n'
                     b'  <odd_new_key>abc</odd_new_key>\r\n</settings>\r\n')
    app.vars["wine_prefix"].set(str(gpfx))
    check("game tab: not filled until first shown (faster start, 4.21)", not app.gs_loaded and not app.gs_vars)
    app.notebook.select(app.gs_tab)
    settle()
    graphics = next(o.key for o in rf.GAME_OPTIONS if o.page == "Graphics")
    check("game tab: filled when shown, only its first page built", app.gs_loaded and "fps_cap" in app.gs_vars
          and graphics not in app.gs_vars and "Graphics" in app.gs_pending, sorted(app.gs_pending))
    app.gs_book.select(app.gs_pages["Graphics"])
    settle()
    check("game tab: a page is built when shown", graphics in app.gs_vars and "Graphics" not in app.gs_pending)
    app.ensure_all_game_pages()
    settle()
    pages = [app.gs_book.tab(t, "text").strip() for t in app.gs_book.tabs()]
    check("game tab: every page, unknown keys under Other", pages == list(rf.GAME_SETTING_PAGES), pages)
    check("game tab: values from the file", app.gs_vars["fps_cap"].get() == "60 FPS"
          and app.gs_vars["aspect_mode"].get() == "Original (4:3 with bars)" and app.gs_vars["odd_new_key"].get() == "abc")
    check("game tab: nothing to apply yet", app.gs_apply_button.instate(["disabled"]) and "As in the game"
          in app.gs_status.cget("text"), app.gs_status.cget("text"))
    app.gs_vars["aspect_mode"].set("Widescreen (16:9)")
    app.gs_rows["vsync"].toggle_var.set(False)
    settle()
    check("game tab: toggles and choices count as changes", "2 change(s)" in app.gs_status.cget("text")
          and app.gs_apply_button.instate(["!disabled"]), app.gs_status.cget("text"))
    app.gs_vars["fps_cap"].set("5000")
    settle()
    check("game tab: a value the game refuses blocks Apply", app.gs_apply_button.instate(["disabled"])
          and "refuse" in app.gs_status.cget("text") and app.gs_rows["fps_cap"].error.winfo_ismapped())
    app.gs_vars["fps_cap"].set("75")
    settle()
    check("game tab: applied", app.apply_game_settings())
    vals = rf.read_game_settings(ginst).values
    check("game tab: written, line endings kept, backup made", vals["fps_cap"] == "75" and vals["vsync"] == "false"
          and vals["aspect_mode"] == "widescreen" and b"\r\n" in gxml.read_bytes()
          and gxml.with_name("settings.xml.refragmented-orig.bak").exists())
    check("game tab: reloaded after applying", "As in the game" in app.gs_status.cget("text"))
    app.gs_book.select(app.gs_pages["Display"])
    app.game_page_defaults()
    settle()
    check("game tab: page to defaults", app.gs_vars["fps_cap"].get() == "60 FPS"
          and app.gs_vars["aspect_mode"].get() == "Original (4:3 with bars)")
    app.load_game_settings()
    app.ensure_all_game_pages()
    settle()
    bright = app.gs_vars["brightness"]
    reset_label = [w for w in app.gs_rows["brightness"].winfo_children()[0].winfo_children()
                   if isinstance(w, tkinter.Label)][0]
    bright.set("1.0")
    settle()
    check("game tab: no reset arrow at the default", reset_label.cget("text").strip() == "")
    bright.set("1.3")
    settle()
    scales = [w for w in app.gs_rows["brightness"].winfo_children()[0].winfo_children()
              if isinstance(w, tkinter.ttk.Scale)]
    check("game tab: scales are sliders with the game's min and max", scales and float(scales[0].cget("from")) == 0.5
          and float(scales[0].cget("to")) == 1.5 and abs(float(scales[0].get()) - 1.3) < 0.01)
    check("game tab: reset arrow when off the default", reset_label.cget("text") == "↺")
    reset_label.event_generate("<Button-1>")
    settle()
    check("game tab: the arrow goes back to the default", bright.get() == "1.0" and reset_label.cget("text").strip() == "",
          bright.get())
    scales[0].set(0.75)
    settle()
    check("game tab: moving the slider sets the value", bright.get() == "0.75", bright.get())
    app.load_game_settings()

    # ChaosGate tab: a ChaosGate folder with plugins and a third-party list.
    cg = gpfx / "drive_c/ChaosGate"
    (cg / "data/plugins/ItemIcons").mkdir(parents=True)
    (cg / "ChaosGate.exe").write_bytes(b"MZ")
    (cg / "data/plugins/ItemIcons/plugin.json").write_text(json.dumps(
        {"InternalName": "ItemIcons", "Name": "Item Icons", "Version": "1.2.0", "Assembly": "ItemIcons.dll"}))
    (cg / "data/plugins.json").write_text(json.dumps({"Enabled": [], "Repos": ["https://example.org/repo.json"]}))
    app.refresh_chaosgate()
    settle()
    rows = [app.plugin_tree.item(i, "text") for i in app.plugin_tree.get_children()]
    check("chaosgate tab: plugins and lists shown", rows == ["Item Icons"] and app.repo_list.get(0, "end")
          == ("https://example.org/repo.json",) and "ChaosGate:" in app.gate_summary.cget("text"), rows)
    app.plugin_tree.selection_set(app.plugin_tree.get_children()[0])
    app.switch_plugin(True)
    wait_cli()
    check("chaosgate tab: turn a plugin on", json.loads((cg / "data/plugins.json").read_text())["Enabled"] == ["ItemIcons"]
          and "on" in app.plugin_tree.item(app.plugin_tree.get_children()[0], "values")[1])
    # The official list ChaosGate downloaded: offered in game, shown here even before anything is installed.
    (cg / "data/plugin-list.json").write_text(json.dumps({"Format": 1, "Plugins": [
        {"InternalName": "AreaMap", "Name": "Area Map", "Version": "0.17.4"}]}))
    app.notebook.select(app.home_tab if hasattr(app, "home_tab") else 0)
    settle()
    app.notebook.select(app.gate_tab)
    settle()
    rows = {app.plugin_tree.item(i, "text"): app.plugin_tree.item(i, "values") for i in app.plugin_tree.get_children()}
    check("chaosgate tab: re-read when opened, list plugins shown to install in game",
          "Area Map" in rows and rows["Area Map"][1] == "install in game" and "on" in rows["Item Icons"][1], rows)
    (cg / "data/plugin-list.json").unlink()
    app.refresh_chaosgate()
    settle()
    app.ini_vars[("texswap", "upload_memory")].set("cached")
    app.apply_overlay_ini()
    wait_cli()
    check("chaosgate tab: overlay settings applied", "upload_memory=cached" in (cg / "data/overlay.ini").read_text())
    app.vars["launch_with"].set("chaosgate")
    app.save()
    settle()
    check("home: setup says the game starts through ChaosGate", "ChaosGate" in app.home_setup["launcher"].cget("text"))
    # Overlay card: the key is shown by name, texture swaps are switches that still write 1 / 0.
    key_var = app.ini_vars[("overlay", "toggle_key")]
    key_var.set("0x79")
    settle()
    labels = []
    def texts(w):
        for ch in w.winfo_children():
            with contextlib.suppress(tkinter.TclError):
                labels.append(str(ch.cget("text")))
            texts(ch)
    texts(app.gate_tab.inner)
    check("overlay: the key is shown by name and code", "F10 (0x79)" in labels, [t for t in labels if "0x" in t])
    check("key picker: tk keys map to Windows codes", g.tk_key_to_vk("F10") == 0x79 and g.tk_key_to_vk("Insert") == 0x2D
          and g.tk_key_to_vk("a") == 0x41 and g.tk_key_to_vk("Prior") == 0x21 and g.tk_key_to_vk("F8") == 0x77
          and g.tk_key_to_vk("KP_5") == 0x65)
    ini_enabled = app.ini_vars[("texswap", "enabled")]
    ini_enabled.set("0")
    settle()
    check("overlay: texture swap is an on/off switch writing 0 or 1", ini_enabled.get() == "0")
    ini_enabled.set("1")
    # Key and mouse bindings can be turned off per backend; they are saved as off only.
    app.vars["wayland_input"].set(False)
    app.save()
    settle()
    check("bindings: Wayland bindings off saved", rf.load_saved_config().get("wayland_input") is False
          and "--no-wayland-input" in g.cli_args_for(app.collect()))
    app.vars["wayland_input"].set(True)
    app.save()
    settle()
    check("bindings: back on removes the key", "wayland_input" not in rf.load_saved_config())
    # Updates: a bad repository name is refused, a good one saved.
    app.vars["update_repo"].set("not a repo")
    settle()
    check("updates: bad repository name blocks saving", app.values_or_none() is None)
    app.vars["update_repo"].set("someone/ReFragmented-Linux-Companion")
    app.save()
    settle()
    check("updates: repository saved", rf.load_saved_config().get("update_repo") == "someone/ReFragmented-Linux-Companion")
    app.vars["update_repo"].set("")
    app.save()
    settle()
    # Folders: empty fields show the detected folder greyed; your own in the normal colour.
    app.vars["install_dir"].set("")
    app.refresh_detected()
    settle()
    entries = []
    def walk(w):
        for ch in w.winfo_children():
            if isinstance(ch, tkinter.ttk.Entry):
                entries.append(ch)
            walk(ch)
    walk(app.game_tab.inner)
    greyed = [e for e in entries if str(e.cget("style")) == "Auto.TEntry"]
    check("folders: detected folders shown greyed", greyed and any("Re-Fragmented" in e.get() for e in greyed),
          [(e.get(), str(e.cget("style"))) for e in entries])
    app.vars["install_dir"].set("/tmp/my-game")
    settle()
    mine = [e for e in entries if e.get() == "/tmp/my-game"]
    check("folders: your own folder in the normal colour", mine and str(mine[0].cget("style")) == "TEntry")
    app.vars["install_dir"].set("")
    settle()
    check("folders: Clear goes back to the detected folder", not any(e.get() == "/tmp/my-game" for e in entries))
    app.revert()
    settle()
    app.vars["launch_with"].set("official")
    app.save()
    settle()

    # Home tab: client and server
    gsrv = __import__("socket").socket()
    gsrv.bind(("127.0.0.1", 0))
    gsrv.listen(1)
    (ginst / "Data").mkdir()
    (ginst / "Data/Epitaph.exe").write_bytes(b"MZ")
    (ginst / "Data/launcher.json").write_text(json.dumps({"public_endpoint": f"127.0.0.1:{gsrv.getsockname()[1]}",
                                                          "public_version": "v0.1.825a"}))
    app.check_game_status()
    end = time.time() + 5
    while app.home_checking and time.time() < end:
        settle(0.1)
    shown = " ".join(w.cget("text") for w in (app.home_client, app.home_client_note, app.home_server,
                                               app.home_server_note))
    check("home: client version and server shown, never the address", "v0.1.825a" in shown and "Online" in shown
          and "127.0.0.1" not in shown and str(gsrv.getsockname()[1]) not in shown, shown)
    check("home: no Check again button", not hasattr(app, "home_check_button"))
    check("home: green indicator, in the card and the header (4.21)", app.home_dot.itemcget("dot", "fill") == g.COLORS["ok"]
          and app.header_server.cget("text") == "● Server online" and "Checked at" in app.home_server_note.cget("text"))
    gsrv.close()
    app.check_server()
    end = time.time() + 5
    while app.home_checking and time.time() < end:
        settle(0.1)
    check("home: the server check alone turns it red when the server stops answering",
          app.home_dot.itemcget("dot", "fill") == g.COLORS["error"] and "not answering" in app.header_server.cget("text")
          and "v0.1.825a" in app.home_client.cget("text"), app.header_server.cget("text"))
    real_installed = rf.installed_worker_version
    rf.installed_worker_version = lambda: "4.18"
    app.refresh_worker_state()
    settle()
    check("home: an outdated worker shows a warning with a reinstall button (4.21)", app.home_worker.winfo_ismapped()
          and "4.18" in app.home_worker_text.cget("text") and app.home_worker_button.cget("text") == "Reinstall worker")
    rf.installed_worker_version = lambda: rf.WORKER_VERSION
    app.refresh_worker_state()
    settle()
    check("home: no warning when the worker is current", not app.home_worker.winfo_ismapped())
    rf.installed_worker_version = real_installed
    app.passwordless = True
    app.show_passwordless()
    check("tools: passwordless rule shown as on, with a remove button (4.23 wording)", app.pw_button.instate(["!disabled"])
          and "for you only" in app.pw_text.cget("text") and "only while" in app.pw_text.cget("text"))
    app.passwordless = False
    app.show_passwordless()
    check("tools: off, nothing to remove", app.pw_button.instate(["disabled"]))

    app.vars["wine_prefix"].set(str(HOME / "my-prefix"))
    app.revert()

    # The header's light/dark button
    before = g.COLORS["bg"]
    app.toggle_theme()
    settle()
    check("theme button: switches look and is saved", g.COLORS["bg"] != before
          and rf.load_saved_config().get("gui_theme") in ("light", "dark"))
    app.toggle_theme()
    settle()
    check("theme button: and back", g.COLORS["bg"] == before)
    check("theme button: Home status kept", "Not answering" in app.home_server.cget("text")
          and "not answering" in app.header_server.cget("text"))
    check("theme button: Home setup filled again (4.20)", app.home_setup["install"].cget("text") != ""
          or "not found" in app.home_setup["prefix"].cget("text"))

    (HOME / "Desktop").mkdir(exist_ok=True)
    state, create, remove = app.shortcut_rows["settings-desktop"]
    check("shortcuts: listed, none created", set(app.shortcut_rows) == set(rf.SHORTCUT_TARGETS)
          and "not created" in state.cget("text") and remove.instate(["disabled"]))
    app.create_shortcut("settings-desktop")
    wait_cli()
    check("shortcuts: one created", (HOME / "Desktop/refragmented-linux-settings.desktop").is_file()
          and "created" in state.cget("text") and remove.instate(["!disabled"])
          and not rf.DESKTOP_FILE.exists(), state.cget("text"))
    remove.invoke()
    wait_cli()
    check("shortcuts: removed again", not (HOME / "Desktop/refragmented-linux-settings.desktop").exists()
          and "not created" in state.cget("text"))

    # Theme: switching restyles the window and keeps unsaved edits.
    app.vars["sensitivity"].set("3.25")
    settle()
    app.theme.set("light")
    app.apply_theme()
    settle()
    check("theme: light palette applied", g.COLORS["bg"] == g.LIGHT["bg"] and app.root.cget("bg") == g.LIGHT["bg"])
    check("theme: unsaved edits kept", app.vars["sensitivity"].get() == "3.25" and app.dirty)
    check("theme: choice saved for next time", saved().get("gui_theme") == "light"
          and rf.load_saved_config().get("gui_theme") == "light")
    app.theme.set("dark")
    app.apply_theme()
    settle()
    check("theme: dark palette applied", g.COLORS["bg"] == g.DARK["bg"])
    app.revert()
    answers.clear()
    app.cleanup()
    wait_cli()
    text = app.console.get("1.0", "end")
    check("cleanup: asks first, then runs --cleanup --yes", any("Full cleanup" in str(a) for a in answers)
          and "--cleanup --yes" in text and "Cleanup complete" in text and not rf.CONFIG_PATH.exists(), text[-800:])
    check("cleanup: window shows defaults again", app.vars["sensitivity"].get() == "1.00" and not app.dirty)
    root.destroy()

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
