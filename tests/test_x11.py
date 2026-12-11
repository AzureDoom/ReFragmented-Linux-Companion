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
sys.exit(1 if fails else 0)
