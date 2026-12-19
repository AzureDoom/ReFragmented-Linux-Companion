#!/usr/bin/env python3
"""X11 tests for refragmented-linux.py, run against a real X server (Xvfb is ideal).

Checks game window detection (by WM_CLASS, by _NET_WM_PID, by --title, the launcher window
being ignored, the EWMH active window), that the X11 backend starts and exits cleanly on
Ctrl+C, and --block-real-keys: with a test window that records the keys it receives, real
I/L presses are blocked while Q gets through, the helper's own camera presses still arrive,
'mouselook' mode blocks only while mouse look is on, and everything is back to normal after
the helper exits.

Needs python3-xlib and an X server with XTEST in $DISPLAY. It creates its own windows and
sends fake key and mouse events there, so use a separate server, for example:
    Xvfb :1 -screen 0 1280x800x24 &
    DISPLAY=:1 python3 tests/test_x11.py
Like test_companion.py, it restarts itself in a throwaway home folder if needed.
"""
import argparse, importlib.util, os, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                             epilog="Output: one PASS/FAIL line per check. Exit status 0 when everything "
                                    "passes, 1 otherwise.")
ap.add_argument("script", nargs="?", default=str(HERE.parent / "refragmented-linux.py"),
                help="path to refragmented-linux.py (default: next to the tests folder)")
ARGS = ap.parse_args()
if not os.environ.get("DISPLAY"):
    sys.exit("DISPLAY is not set: start an X server such as 'Xvfb :1 &' and run with DISPLAY=:1")
# python-xlib installed by --install-xlib lives under the real home, which the restart below hides.
USER_XLIB = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "refragmented-linux/python-libs"
if not str(Path.home()).startswith(tempfile.gettempdir()):
    env = dict(os.environ, HOME=tempfile.mkdtemp(prefix="rf-test-home-"))
    if USER_XLIB.is_dir():
        env["RF_TEST_XLIB_DIR"] = str(USER_XLIB)
    os.execve(sys.executable, [sys.executable, "-I", str(Path(__file__).resolve()), ARGS.script], env)
SCRIPT = Path(ARGS.script).resolve()
spec = importlib.util.spec_from_file_location("rf", SCRIPT); rf = importlib.util.module_from_spec(spec)
sys.modules["rf"] = rf; spec.loader.exec_module(rf)
if os.environ.get("RF_TEST_XLIB_DIR"):
    sys.path.append(os.environ["RF_TEST_XLIB_DIR"])  # after system packages, like the companion
from Xlib import X, display, Xatom
d = display.Display()
root = d.screen().root
fails = 0
def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name); fails += 0 if cond else 1
def make(name, wm_class, pid=None):
    w = root.create_window(0, 0, 200, 200, 0, d.screen().root_depth)
    w.set_wm_name(name); w.set_wm_class(*wm_class)
    if pid is not None:
        w.change_property(d.intern_atom("_NET_WM_PID"), Xatom.CARDINAL, 32, [pid])
    w.map(); d.sync(); time.sleep(0.1)
    w.set_input_focus(X.RevertToParent, X.CurrentTime); d.sync(); time.sleep(0.1)
    return w
# A stand-in game client of the selected prefix (/tmp/none): a process named Epitaph.exe with that
# WINEPREFIX, so find_game_pids finds it like the real one. Windows are only ever the game's while
# such a process runs.
fake_game = subprocess.Popen(["Epitaph.exe", "600"], executable="/bin/sleep", env=dict(os.environ, WINEPREFIX="/tmp/none"))
other_game = subprocess.Popen(["Epitaph.exe", "600"], executable="/bin/sleep", env=dict(os.environ, WINEPREFIX="/tmp/other"))
time.sleep(0.2)
matcher = rf.PrefixMatcher.for_prefix(Path("/tmp/none"), Path("/tmp/none"), Path("/tmp/none/drive_c/Games/Re-Fragmented"))
GP = rf.find_game_pids(matcher)
check("fake game found in the selected prefix only", GP == {fake_game.pid})
free_pid = next(n for n in range(4000000, 4100000) if not Path(f"/proc/{n}").exists())  # a PID from another namespace
# Every window below is created by this test process, so the X server's own answer (X-Resource)
# would name it, not the game: these checks run as on a server without X-Resource. XRes itself is
# tested further down with a window that a stand-in game process creates.
real_xres = rf.xres_client_pid
rf.xres_client_pid = lambda disp, win: None

g = make("Something", ("re-fragment.exe", "re-fragment.exe"))
check("WM_CLASS match while the game runs", rf.focused_game_window(d, GP, None) is not None)
check("nothing matches while no game process runs", rf.focused_game_window(d, set(), None) is None)
l = make("Re-Fragment Launcher", ("re-fragment launcher.exe", "re-fragment launcher.exe"))
check("launcher excluded", rf.focused_game_window(d, GP, "re-fragment") is None)
p = make("untitled", ("x", "y"), pid=fake_game.pid)
check("fail closed: the game's PID number alone, without the game's WM_CLASS (a program in another PID "
      "namespace can have the same number) (4.19)", rf.focused_game_window(d, GP, None) is None)
p = make("untitled", ("epitaph.exe", "Wine"), pid=fake_game.pid)
check("PID match with the game's WM_CLASS", rf.focused_game_window(d, GP, None) is not None)
check("PID mismatch", rf.focused_game_window(d, {1}, None) is None)
t = make("My Re-Fragment window", ("x", "y"))
check("title override", rf.focused_game_window(d, GP, "re-fragment") is not None)
check("no title -> no match", rf.focused_game_window(d, GP, None) is None)
u = make("Epitaph", ("epitaph.exe", "Epitaph.exe"), pid=os.getpid())
check("fail closed: an unrelated program's window with the game's title and WM_CLASS", rf.focused_game_window(d, GP, "epitaph") is None)
o = make("Epitaph", ("epitaph.exe", "Epitaph.exe"), pid=other_game.pid)
check("fail closed: a second game instance in another prefix", rf.focused_game_window(d, GP, "epitaph") is None)
ns = make("Epitaph", ("epitaph.exe", "Epitaph.exe"), pid=free_pid)
check("fail closed: a PID that is neither a game process nor one's PID in a container (4.18)",
      rf.focused_game_window(d, GP, "epitaph") is None)
make("untitled", ("notepad.exe", "Wine"), pid=fake_game.pid)
check("fail closed: the game's PID with another program's WM_CLASS (4.18)", rf.focused_game_window(d, GP, None) is None)
make("untitled", ("x", "y"), pid=fake_game.pid)
real_inner = rf._innermost_pid
rf._innermost_pid = lambda pid: pid  # the game's PID inside its container equals its host PID
rf._window_pid_cache = (frozenset(), rf.GamePids(frozenset(), {}))
check("ambiguous: a PID that is both a host and a container PID needs the game's WM_CLASS (4.18)",
      rf.focused_game_window(d, GP, None) is None)
make("untitled", ("epitaph.exe", "Wine"), pid=fake_game.pid)
check("...and counts with it", rf.focused_game_window(d, GP, None) is not None)
rf._innermost_pid = real_inner
rf._window_pid_cache = (frozenset(), rf.GamePids(frozenset(), {}))

# A game in a container's PID namespace (as Proton can run): Wine writes its PID inside the namespace
# (here 1, which on the host is init) into _NET_WM_PID. It still counts, through NSpid.
ns_game = None
if shutil.which("unshare") and os.geteuid() == 0:
    ns_game = subprocess.Popen(["unshare", "-p", "-f", "--", "bash", "-c", "exec -a Epitaph.exe sleep 600"],
                               env=dict(os.environ, WINEPREFIX="/tmp/none"))
    time.sleep(0.5)
    GPN = rf.find_game_pids(matcher)
    inner = make("Epitaph", ("epitaph.exe", "Epitaph.exe"), pid=1)
    check("a game in a PID namespace: its window (PID 1 inside) counts", len(GPN) == 2 and rf.focused_game_window(d, GPN, None) is not None)
    check("...but the same window doesn't count without that game process", rf.focused_game_window(d, GP, None) is None)
    make("Epitaph", ("x", "y"), pid=1)
    check("a container PID with a non-game WM_CLASS doesn't count, even with a matching --title (4.18)",
          rf.focused_game_window(d, GPN, "epitaph") is None)
    make("Epitaph", ("epitaph", "Epitaph"), pid=1)
    check("a container PID needs the exact game WM_CLASS, not a near match (4.18)",
          rf.focused_game_window(d, GPN, "epitaph") is None)
    make("Epitaph", ("epitaph.exe", "Epitaph.exe"), pid=2)
    check("another PID inside the container doesn't count (4.18)", rf.focused_game_window(d, GPN, None) is None)
    for pid in GPN - GP:  # the namespace's own process outlives unshare when that is killed
        os.kill(pid, signal.SIGKILL)
    ns_game.kill(); ns_game.wait()
else:
    print("SKIP PID namespace test (needs root and unshare)")

# _NET_ACTIVE_WINDOW decides where the window manager publishes it (XWayland on a Wayland desktop).
NAW = d.intern_atom("_NET_ACTIVE_WINDOW")
def set_active(win_id):
    root.change_property(NAW, Xatom.WINDOW, 32, [win_id]); d.sync(); time.sleep(0.05)
game_win = make("Epitaph", ("epitaph.exe", "Epitaph.exe"), pid=fake_game.pid)
check("no _NET_ACTIVE_WINDOW: X input focus decides", rf.check_game_focus(d, GP, None).window is not None)
check("no _NET_ACTIVE_WINDOW, strict (Wayland capture, 4.18): not focused, and unverifiable",
      rf.check_game_focus(d, GP, None, strict=True) == (None, False))
check("no _NET_ACTIVE_WINDOW, strict but trusted (X11 session, gamescope): X focus decides",
      rf.check_game_focus(d, GP, None, trust_input_focus=True, strict=True).window is not None)
set_active(game_win.id)
check("active window is the game: focused", rf.check_game_focus(d, GP, None).window is not None)
set_active(0)
check("native Wayland program in front (active window none), X focus still on the game: not focused",
      rf.check_game_focus(d, GP, None).window is None)
set_active(u.id)
check("another X program active while X focus stays on the game: not focused", rf.check_game_focus(d, GP, None).window is None)
check("...strict too", rf.check_game_focus(d, GP, None, strict=True) == (None, True))
check("trust_input_focus (X11 session, gamescope) uses the X focus", rf.check_game_focus(d, GP, None, trust_input_focus=True).window is not None)
set_active(game_win.id)
u.set_input_focus(X.RevertToParent, X.CurrentTime); d.sync(); time.sleep(0.05)
check("active window is the game while X focus is elsewhere: focused (the active window decides)",
      rf.check_game_focus(d, GP, None).window is not None)
root.delete_property(NAW); d.sync()

# X-Resource: the X server names the process that really created a window. A stand-in game process
# (this recorder, with Epitaph.exe on its command line and the selected prefix) creates the windows
# the helper must accept; windows this test creates itself claim the game's PID but aren't its.
REC = r'''
import json, os, sys, threading
if os.environ.get("RF_TEST_XLIB_DIR"): sys.path.append(os.environ["RF_TEST_XLIB_DIR"])
from Xlib import X, XK, Xatom, display
d = display.Display(); scr = d.screen()
def reader():
    for line in sys.stdin:
        req = json.loads(line)
        w = scr.root.create_window(0, 0, req["size"], req["size"], 0, scr.root_depth, event_mask=X.KeyPressMask)
        w.set_wm_name(req["name"])
        if req.get("wm_class"): w.set_wm_class(*req["wm_class"])
        if req.get("pid"): w.change_property(d.intern_atom("_NET_WM_PID"), Xatom.CARDINAL, 32, [req["pid"]])
        w.map(); d.sync()
        print(json.dumps({"win": w.id}), flush=True)
threading.Thread(target=reader, daemon=True).start()
while True:
    ev = d.next_event()
    if ev.type == X.KeyPress:
        print(json.dumps({"key": XK.keysym_to_string(d.keycode_to_keysym(ev.detail, 0))}), flush=True)
'''
import json, queue
recorder = subprocess.Popen([sys.executable, "-I", "-c", REC, "Epitaph.exe"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, env=dict(os.environ, WINEPREFIX="/tmp/none"))
got = []
made = queue.Queue()
def pump():
    for line in recorder.stdout:
        msg = json.loads(line)
        if "win" in msg: made.put(msg["win"])
        else: got.append(msg["key"])
import threading
threading.Thread(target=pump, daemon=True).start()
def rec_window(name, wm_class=None, pid=None, size=400):
    recorder.stdin.write(json.dumps({"name": name, "wm_class": wm_class, "pid": pid, "size": size}) + "\n")
    recorder.stdin.flush()
    w = d.create_resource_object("window", made.get(timeout=10)); time.sleep(0.2)
    w.set_input_focus(X.RevertToParent, X.CurrentTime); d.sync(); time.sleep(0.1)
    return w
rf.xres_client_pid = real_xres
time.sleep(0.3)
GPR = rf.find_game_pids(matcher)
if d.has_extension("X-Resource") and real_xres(d, root.create_window(0, 0, 1, 1, 0, d.screen().root_depth)) == os.getpid():
    xw = rec_window("Epitaph", ("epitaph.exe", "Wine"), pid=recorder.pid, size=50)
    check("XRes: the server names the process that created a window", real_xres(d, xw) == recorder.pid)
    check("XRes: a window created by the game process counts", rf.focused_game_window(d, GPR, None) is not None)
    rec_window("Epitaph", ("epitaph.exe", "Wine"), pid=1, size=50)
    check("XRes: ...but not when its _NET_WM_PID disagrees with the server", rf.focused_game_window(d, GPR, None) is None)
    make("Epitaph", ("epitaph.exe", "Wine"), pid=recorder.pid)
    check("XRes: a window claiming the game's PID and WM_CLASS, created by another program, doesn't count",
          rf.focused_game_window(d, GPR, "epitaph") is None)
    make("Epitaph window", ("x", "y"))
    check("XRes: --title doesn't make another program's window count", rf.focused_game_window(d, GPR, "epitaph") is None)
    check("XRes: the server shares this PID namespace (it names this connection's own PID)",
          rf.xres_shares_pid_namespace(d))
    rec_window("untitled", ("x", "y"), pid=recorder.pid, size=50)
    check("XRes: a game-created window counts on the server's word", rf.focused_game_window(d, GPR, None) is not None)
    real_getpid = rf.os.getpid
    rf.os.getpid = lambda: real_getpid() + 100000  # as if the helper ran in another PID namespace
    rf._xres_namespace_cache.clear()
    check("XRes from another PID namespace is not trusted (4.19)", not rf.xres_shares_pid_namespace(d))
    check("...so the same window then needs the game's WM_CLASS too", rf.focused_game_window(d, GPR, None) is None)
    rf.os.getpid = real_getpid
    rf._xres_namespace_cache.clear()
else:
    print("SKIP X-Resource tests (the X server doesn't report client PIDs)")
# Backend smoke test: start with --no-launch, let it loop, then Ctrl+C.
env = dict(os.environ, XDG_SESSION_TYPE="x11")
proc = subprocess.Popen([sys.executable, str(SCRIPT), "--no-launch", "--backend", "x11", "--non-interactive", "--wine-prefix", "/tmp/none"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
time.sleep(2.5)
proc.send_signal(signal.SIGINT)
out, _ = proc.communicate(timeout=10)
check("x11 loop runs and exits cleanly on Ctrl+C", "X11 backend active" in out and proc.returncode == 0)
if proc.returncode != 0: print(out)

# --block-real-keys: real game-key presses are blocked, the helper's own presses still arrive.
from Xlib import XK
from Xlib.ext import xtest
rwin = rec_window("blocktest window")  # no _NET_WM_PID: found by --title, verified by XRes
src = display.Display()
def press(name, hold=0.12):
    code = src.keysym_to_keycode(XK.string_to_keysym(name))
    xtest.fake_input(src, X.KeyPress, code); src.sync(); time.sleep(hold)
    xtest.fake_input(src, X.KeyRelease, code); src.sync(); time.sleep(0.4)
def run_helper(mode):
    return subprocess.Popen([sys.executable, str(SCRIPT), "--no-launch", "--backend", "x11", "--non-interactive",
                             "--wine-prefix", "/tmp/none", "--title", "blocktest", "--block-real-keys", mode],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
def stop(proc):
    proc.send_signal(signal.SIGINT); return proc.communicate(timeout=10)[0]

proc = run_helper("always"); time.sleep(2.0)
got.clear(); press("i"); press("l"); press("q")
blocked = list(got)
press("F8"); time.sleep(0.5)
got.clear()
for _ in range(10):
    xtest.fake_input(src, X.MotionNotify, True, x=20, y=0); src.sync(); time.sleep(0.05)
time.sleep(0.4); helper_keys = list(got)
press("F8"); out = stop(proc)
check("block always: real I and L blocked, Q passes", blocked == ["q"])
check("block always: helper's own L press (held, the default) still reaches the window", helper_keys.count("l") >= 1)
got.clear(); press("i")
check("block lifted when the helper exits", got == ["i"])

# Real and helper presses at the same time: a real I is held (its passive grab turns into an active
# keyboard grab) while mouse movement makes the helper press L. L must still reach the game window.
proc = run_helper("always"); time.sleep(2.0)
press("F8"); time.sleep(0.5); got.clear()
code_i = src.keysym_to_keycode(XK.string_to_keysym("i"))
xtest.fake_input(src, X.KeyPress, code_i); src.sync(); time.sleep(0.2)
for _ in range(10):
    xtest.fake_input(src, X.MotionNotify, True, x=20, y=0); src.sync(); time.sleep(0.05)
time.sleep(0.3)
xtest.fake_input(src, X.KeyRelease, code_i); src.sync(); time.sleep(0.3)
together = list(got)
press("F8"); stop(proc)
check("block always: helper's L reaches the game while a real blocked I is held, and the real I doesn't",
      "l" in together and "i" not in together)
if "l" not in together or "i" in together: print(together)

# A key another program has already grabbed can't be blocked: the helper says blocking is partial.
grabber = display.Display()
gwin = grabber.create_resource_object("window", rwin.id)
code_x = grabber.keysym_to_keycode(XK.string_to_keysym("x"))
gwin.grab_key(code_x, X.AnyModifier, False, X.GrabModeAsync, X.GrabModeAsync); grabber.sync()
proc = run_helper("always"); time.sleep(2.0)
partial_out = stop(proc)
grabber.close()
check("block: a key grabbed by another program is reported (blocking is partial: X)",
      "blocking is partial: real X presses" in partial_out)
if "blocking is partial" not in partial_out: print(partial_out)

cfg_file = Path.home() / ".config/refragmented-linux/config.json"
saved = json.loads(cfg_file.read_text()) if cfg_file.exists() else {}
check("settings given on the command line are remembered at exit",
      saved.get("block_real_keys") == "always" and saved.get("title") == "blocktest" and "sensitivity" not in saved)
proc = run_helper("mouselook"); time.sleep(2.0)
got.clear(); press("i"); before = list(got)
press("F8"); time.sleep(0.5); got.clear(); press("i"); during = list(got)
press("F8"); time.sleep(0.3); got.clear(); press("i"); after = list(got)
out = stop(proc)
check("block mouselook: real I passes before, blocked during, passes after mouse look",
      before == ["i"] and during == [] and after == ["i"])
check("a rerun overwrites the remembered value",
      json.loads(cfg_file.read_text()).get("block_real_keys") == "mouselook")
# Another client holds the pointer grab (as Wine did for the game on a Steam Deck): mouse look
# starts without a grab, and mouse movement still turns the camera.
holder = display.Display()
held = holder.screen().root.grab_pointer(False, X.PointerMotionMask, X.GrabModeAsync, X.GrabModeAsync,
                                         X.NONE, X.NONE, X.CurrentTime)
holder.sync()
proc = subprocess.Popen([sys.executable, str(SCRIPT), "--no-launch", "--backend", "x11", "--non-interactive",
                         "--wine-prefix", "/tmp/none", "--title", "blocktest", "--block-real-keys", "off", "--scroll-zoom"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
time.sleep(2.0)
press("F8"); time.sleep(1.0)
def click(button, hold=0.15):
    xtest.fake_input(src, X.ButtonPress, button); src.sync(); time.sleep(hold)
    xtest.fake_input(src, X.ButtonRelease, button); src.sync(); time.sleep(0.4)
got.clear(); click(1); nograb_click = list(got)
got.clear()
for _ in range(3):
    click(5, 0.02)
nograb_wheel = list(got)
got.clear()
for _ in range(10):
    xtest.fake_input(src, X.MotionNotify, True, x=20, y=0); src.sync(); time.sleep(0.05)
time.sleep(0.4); nograb_keys = list(got)
press("F8"); nograb_out = stop(proc)
holder.ungrab_pointer(X.CurrentTime); holder.sync()
check("pointer held by another client: mouse look starts without a grab", held == X.GrabSuccess
      and "Mouse look: True (without a pointer grab" in nograb_out and "Pointer grab failed" not in nograb_out)
check("pointer held by another client: movement still turns the camera", "l" in nograb_keys)
check("pointer held by another client: left click still reaches the helper (Circle = X)", "x" in nograb_click)
check("pointer held by another client: wheel still drives scroll zoom (K)", "k" in nograb_wheel)
check("pointer held by another client: mouse look turns off cleanly", nograb_out.count("Mouse look: False") >= 1)
# With the normal grab, a click arrives both as a core event and as an XInput2 raw event; it must
# count once.
proc = subprocess.Popen([sys.executable, str(SCRIPT), "--no-launch", "--backend", "x11", "--non-interactive",
                         "--wine-prefix", "/tmp/none", "--title", "blocktest", "--block-real-keys", "off"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
time.sleep(2.0); press("F8"); time.sleep(0.5)
got.clear(); click(1, 0.3); grab_click = list(got)
press("F8"); grab_out = stop(proc)
check("with the grab, one click is one Circle press", grab_click.count("x") == 1
      and "without a pointer grab" not in grab_out)
if fails: print(nograb_out, nograb_keys, nograb_click, nograb_wheel, grab_click)
if fails: print(out, blocked, helper_keys, before, during, after)
# L1..R3: a key bound to l1 makes the helper press Q (the game's L1), and R3 sends V.
subprocess.run([sys.executable, str(SCRIPT), "--bind", "l1=g", "--bind", "r3=mouse_forward"], capture_output=True, env=env)
proc = run_helper("always"); time.sleep(2.0)
rwin.set_input_focus(X.RevertToParent, X.CurrentTime); d.sync(); time.sleep(0.2)
got.clear(); press("g", hold=0.3); time.sleep(0.3)
shoulder_keys = list(got)
stop(proc)
subprocess.run([sys.executable, str(SCRIPT), "--reset-bindings"], capture_output=True, env=env)
check("l1 bound to G: the helper presses Q, even with --block-real-keys always", shoulder_keys == ["g", "q"])
if shoulder_keys != ["g", "q"]: print(shoulder_keys)

# 4.18 strict focus on a Wayland desktop (X11 backend, not gamescope): without _NET_ACTIVE_WINDOW the
# helper warns once and stays off; with it, losing focus hands the pointer back at once, and a quick
# return takes it again with mouse look still on.
wl_env = dict(env, XDG_SESSION_TYPE="wayland")
def run_wayland_x11():
    return subprocess.Popen([sys.executable, str(SCRIPT), "--no-launch", "--backend", "x11", "--non-interactive",
                             "--wine-prefix", "/tmp/none", "--title", "blocktest", "--block-real-keys", "off"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=wl_env)
rwin.set_input_focus(X.RevertToParent, X.CurrentTime); d.sync(); time.sleep(0.1)
proc = run_wayland_x11(); time.sleep(2.0)
got.clear(); press("F8"); time.sleep(0.5); press("F8")
unverified_out = stop(proc)
check("strict focus: no _NET_ACTIVE_WINDOW on Wayland: warned once, mouse look stays off",
      unverified_out.count("_NET_ACTIVE_WINDOW") == 1 and "Mouse look: True" not in unverified_out)
if "Mouse look: True" in unverified_out: print(unverified_out)
set_active(rwin.id)
proc = run_wayland_x11(); time.sleep(2.0)
press("F8"); time.sleep(0.5)
set_active(u.id); time.sleep(0.1)  # another program in front, the X focus still on the game
grabber = display.Display()
free_while_away = grabber.screen().root.grab_pointer(False, X.PointerMotionMask, X.GrabModeAsync, X.GrabModeAsync,
                                                     X.NONE, X.NONE, X.CurrentTime) == X.GrabSuccess
grabber.ungrab_pointer(X.CurrentTime); grabber.sync()
set_active(rwin.id); time.sleep(0.3)
got.clear()
for _ in range(10):
    xtest.fake_input(src, X.MotionNotify, True, x=20, y=0); src.sync(); time.sleep(0.05)
time.sleep(0.4); back_keys = list(got)
press("F8"); strict_out = stop(proc)
grabber.close()
root.delete_property(NAW); d.sync()
check("strict focus: the pointer grab ends as soon as another window is active", free_while_away)
check("strict focus: a quick return keeps mouse look on, with the grab back",
      "l" in back_keys and "lost focus" not in strict_out and "_NET_ACTIVE_WINDOW" not in strict_out)
if not free_while_away or "l" not in back_keys: print(strict_out, back_keys)

# --probe-keys watch: taps each key into the focused game window only, and waits while it is not focused.
import io, contextlib
pwin = rec_window("Epitaph", ("epitaph.exe", "Epitaph.exe"), size=300)
other = make("not the game", ("x", "y"))
got.clear()
rf.PROBE_GAP = 0.2
pdata = {"controller": {}, "keys": {}}
probe_out = io.StringIO()
def focus_game_later():
    time.sleep(1.2)
    pwin.set_input_focus(X.RevertToParent, X.CurrentTime); d.sync()
threading.Thread(target=focus_game_later, daemon=True).start()
started = time.monotonic()
old_stdin = sys.stdin; sys.stdin = open(os.devnull)
try:
    with contextlib.redirect_stdout(probe_out):
        rf.probe_watch(pdata, ["q", "escape", "shift_l"], argparse.Namespace(title=None), Path(tempfile.gettempdir()) / "rf-probe-test.json")
finally:
    sys.stdin = old_stdin
time.sleep(0.4)
check("probe watch: waits until the game window has focus", time.monotonic() - started >= 1.2 and "paused" in probe_out.getvalue())
want = ["q", "\x1b", None]  # keysym_to_string: Escape is its character, Shift has none
check("probe watch: sends each key once to the game window", got == want)
if got != want: print(got, probe_out.getvalue())

fake_game.kill(); other_game.kill(); recorder.kill()
print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
