"""Window detection and X11 backend smoke test under Xvfb."""
import importlib.util, os, signal, subprocess, sys, time
from pathlib import Path
SCRIPT = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location("rf", SCRIPT); rf = importlib.util.module_from_spec(spec)
sys.modules["rf"] = rf; spec.loader.exec_module(rf)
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
g = make("Something", ("re-fragment.exe", "re-fragment.exe"))
check("WM_CLASS match", rf.focused_game_window(d, set(), None) is not None)
l = make("Re-Fragment Launcher", ("re-fragment launcher.exe", "re-fragment launcher.exe"))
check("launcher excluded", rf.focused_game_window(d, set(), "re-fragment") is None)
p = make("untitled", ("x", "y"), pid=4242)
check("PID match", rf.focused_game_window(d, {4242}, None) is not None)
check("PID mismatch", rf.focused_game_window(d, {1}, None) is None)
t = make("My Re-Fragment window", ("x", "y"))
check("title override", rf.focused_game_window(d, set(), "re-fragment") is not None)
check("no title -> no match", rf.focused_game_window(d, set(), None) is None)
check("active window helper", rf.active_game_window(d, set(), "re-fragment"))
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
import threading
from Xlib import XK
from Xlib.ext import xtest
rec = display.Display(); rscr = rec.screen()
rwin = rscr.root.create_window(0, 0, 400, 400, 0, rscr.root_depth, event_mask=X.KeyPressMask)
rwin.set_wm_name("blocktest window"); rwin.map(); rec.sync(); time.sleep(0.2)
rwin.set_input_focus(X.RevertToParent, X.CurrentTime); rec.sync()
got = []
def pump():
    while True:
        ev = rec.next_event()
        if ev.type == X.KeyPress:
            got.append(XK.keysym_to_string(rec.keycode_to_keysym(ev.detail, 0)))
threading.Thread(target=pump, daemon=True).start()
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
check("block always: helper's own L presses still reach the window", helper_keys.count("l") >= 3)
got.clear(); press("i")
check("block lifted when the helper exits", got == ["i"])

proc = run_helper("mouselook"); time.sleep(2.0)
got.clear(); press("i"); before = list(got)
press("F8"); time.sleep(0.5); got.clear(); press("i"); during = list(got)
press("F8"); time.sleep(0.3); got.clear(); press("i"); after = list(got)
out = stop(proc)
check("block mouselook: real I passes before, blocked during, passes after mouse look",
      before == ["i"] and during == [] and after == ["i"])
if fails: print(out, blocked, helper_keys, before, during, after)
sys.exit(1 if fails else 0)
