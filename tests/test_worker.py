#!/usr/bin/env python3
"""Run the embedded Wayland worker against fake input devices (needs python3-evdev, no real devices or root).

Usage: python3 -I tests/test_worker.py wayland-worker.sh refragmented-linux.py
"""
import importlib.util, os, re, sys, tempfile, threading, time
from pathlib import Path

try:
    from evdev import ecodes as e
except ImportError:
    print("SKIP: python3-evdev is not installed"); sys.exit(0)

sh, companion = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
src = re.search(r"cat <<'EOF' > \"\$worker_file(?:\.tmp)?\"\n(.*?)\nEOF\n", sh.read_text(), re.S).group(1)
tmp = Path(tempfile.mkdtemp()) / "worker.py"; tmp.write_text(src)

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod; spec.loader.exec_module(mod); return mod

rf = load("rf", companion)
failures = 0
def check(name, cond, detail=""):
    global failures
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    failures += not cond

class Ev:
    def __init__(s, t, c, v): s.type, s.code, s.value = t, c, v
class Dev:
    def __init__(s, name, caps):
        s.name, s.caps = name, caps; s.fd, s.wfd = os.pipe(); s.q = []
    def capabilities(s): return s.caps
    def read(s): os.read(s.fd, 100); q, s.q = s.q, []; return q
    def push(s, *evs): s.q += [Ev(e.EV_KEY, c, v) for c, v in evs]; os.write(s.wfd, b"x"); time.sleep(0.05)
    grabbed = False; held = ()
    def active_keys(s): return list(s.held)
    def grab(s): s.grabbed = True
    def ungrab(s): s.grabbed = False
    def close(s): pass

def run(bindings, script, block="off", passed=None):
    """Start a fresh worker with the companion's arguments for these bindings, play the script, return game keys
    sent (keys passed through for --block-real-keys go to the passed list)."""
    w = load(f"worker{time.monotonic_ns()}", tmp)
    out = []
    kbd = Dev("kbd", {e.EV_KEY: [e.KEY_A, e.KEY_SPACE]}); mouse = Dev("mouse", {e.EV_REL: [e.REL_X, e.REL_Y], e.EV_KEY: [e.BTN_LEFT]})
    devs = {"/k": kbd, "/m": mouse}
    class UI:
        def __init__(s, *a, name="", **k): s.target = passed if "passthrough" in name else out
        def write(s, t, code, v):
            n = e.KEY[code]; s.target.append((n[0] if isinstance(n, list) else n, v))
        def syn(s): pass
        def close(s): pass
    w.UInput = UI; w.InputDevice = devs.__getitem__; w.evdev.list_devices = lambda: list(devs)
    w.signal.signal = lambda *a: None
    r, wr = os.pipe(); old_stdin = sys.stdin; sys.stdin = os.fdopen(r, "rb", 0)
    st = rf.Settings(install_dir=None, scroll_zoom=False, title=None, bindings=bindings, steam_path=None,
                     invert_y=False, scroll_step=1.0, backend="evdev", sensitivity=1.0, block_real_keys=block)
    sys.argv = ["worker"] + rf.worker_args(st)[4:]
    t = threading.Thread(target=w.main, daemon=True); t.start()
    os.write(wr, b"FOCUS:1\n"); time.sleep(0.05)
    script(kbd, mouse) if script.__code__.co_argcount == 2 else script(kbd, mouse, w)
    os.write(wr, b"FOCUS:0\n"); time.sleep(0.05); os.close(wr); t.join(2)
    sys.stdin = old_stdin
    return out

B = dict(rf.DEFAULT_BINDINGS)
def defaults(k, m):
    k.push((e.KEY_F8, 1)); k.push((e.KEY_TAB, 1)); k.push((e.KEY_TAB, 0))
    k.push((e.KEY_SPACE, 1)); m.push((e.BTN_RIGHT, 1)); k.push((e.KEY_SPACE, 0)); m.push((e.BTN_RIGHT, 0))
    m.push((e.BTN_LEFT, 1)); m.push((e.BTN_LEFT, 0)); m.push((e.BTN_MIDDLE, 1)); m.push((e.BTN_MIDDLE, 0))
out = run(B, defaults)
check("worker: default bindings unchanged", out == [("KEY_M", 1), ("KEY_M", 0), ("KEY_Z", 1), ("KEY_Z", 0),
      ("KEY_X", 1), ("KEY_X", 0), ("KEY_F", 1), ("KEY_F", 0)], out)

custom = {**B, "capture": ("f7",), "triangle": ("q", "mouse_back"), "circle": ("mouse_forward",),
          "cross": ("mouse_left",), "square": ("mouse_middle", "mouse_right")}
def remapped(k, m):
    k.push((e.KEY_F8, 1)); m.push((e.BTN_LEFT, 1)); m.push((e.BTN_LEFT, 0))   # old capture key: nothing
    k.push((e.KEY_F7, 1))
    k.push((e.KEY_Q, 1)); m.push((e.BTN_SIDE, 1)); k.push((e.KEY_Q, 0)); m.push((e.BTN_SIDE, 0))
    m.push((e.BTN_LEFT, 1)); m.push((e.BTN_LEFT, 0)); m.push((e.BTN_RIGHT, 1)); m.push((e.BTN_RIGHT, 0))
    k.push((e.KEY_TAB, 1)); k.push((e.KEY_TAB, 0))                         # old triangle key: nothing
    m.push((e.BTN_EXTRA, 1)); k.push((e.KEY_F7, 1))                        # capture off releases X
out = run(custom, remapped)
check("worker: remapped bindings", out == [("KEY_M", 1), ("KEY_M", 0), ("KEY_Z", 1), ("KEY_Z", 0),
      ("KEY_F", 1), ("KEY_F", 0), ("KEY_X", 1), ("KEY_X", 0)], out)


# --block-real-keys
def blocking(k, m):
    k.push((e.KEY_Q, 1)); k.push((e.KEY_Q, 0))            # not blocked yet (mouselook mode, capture off)
    k.held = (e.KEY_W,); k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))   # W held: grab waits
    grabbed_while_held = k.grabbed
    k.held = (); k.push((e.KEY_W, 0)); time.sleep(0.05)
    grabbed_after = k.grabbed
    k.push((e.KEY_I, 1)); k.push((e.KEY_I, 0))            # real I: dropped
    k.push((e.KEY_Q, 1)); k.push((e.KEY_Q, 0))            # Q: passed through
    k.push((e.KEY_TAB, 1)); k.push((e.KEY_TAB, 0))        # Tab: passed through and Triangle (M)
    k.push((e.KEY_E, 1))                                  # still held when mouse look turns off
    k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))
    blocking.state = (grabbed_while_held, grabbed_after, k.grabbed)
passed = []
out = run(B, blocking, "mouselook", passed)
check("worker block: keyboard grabbed only once no key is held, released after mouse look",
      blocking.state == (False, True, False), blocking.state)
check("worker block: real I dropped, other keys passed on, held keys released on ungrab",
      passed == [("KEY_Q", 1), ("KEY_Q", 0), ("KEY_TAB", 1), ("KEY_TAB", 0), ("KEY_E", 1),
                 ("KEY_F8", 1), ("KEY_E", 0), ("KEY_F8", 0)], passed)
check("worker block: helper's own M still sent", out == [("KEY_M", 1), ("KEY_M", 0)], out)
passed = []
run(B, lambda k, m: (k.push((e.KEY_I, 1)), k.push((e.KEY_I, 0))), "always", passed)
check("worker block always: active without mouse look", passed == [], passed)
passed = []
out = run(B, lambda k, m: (k.push((e.KEY_I, 1)), k.push((e.KEY_Q, 1))), "off", passed)
check("worker block off: nothing grabbed or passed", passed == [], passed)
w = load("wparse", tmp)
for spec in ["circle=KEY_X", "capture=BTN_LEFT", "triangle=KEY_F9", "triangle=KEY_LEFTCTRL", "triangle=../x",
             "triangle=BTN_TOUCH", "triangle=KEY_NOPE", "capture=none", "nope=KEY_Q"]:
    try:
        w.parse_bindings([spec]); ok = False
    except ValueError:
        ok = True
    check(f"worker: rejects --bind {spec}", ok)
names = {c for _, c in rf.INPUTS.values()}
check("worker: reserves every key the companion reserves",
      {rf.INPUTS[n][1] for n in rf.RESERVED_KEYS} <= set(w.RESERVED_CODES), sorted({rf.INPUTS[n][1] for n in rf.RESERVED_KEYS} - set(w.RESERVED_CODES)))
class Caps:
    def __init__(s, caps): s.caps = caps
    def capabilities(s): return s.caps
pad = Caps({e.EV_KEY: [e.BTN_SOUTH, e.BTN_EAST, e.BTN_START, e.KEY_A, e.KEY_SPACE], e.EV_ABS: [e.ABS_X, e.ABS_Y]})
padmouse = Caps({e.EV_KEY: [e.BTN_LEFT, e.BTN_SOUTH], e.EV_REL: [e.REL_X, e.REL_Y]})
check("worker: never opens a controller as keyboard or mouse",
      not w.is_keyboard(pad) and not w.is_mouse(pad) and not w.is_mouse(padmouse))
check("worker: still finds a normal keyboard and mouse",
      w.is_keyboard(Caps({e.EV_KEY: [e.KEY_A, e.KEY_SPACE, e.KEY_F8]})) and
      w.is_mouse(Caps({e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT], e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL]})))
check("worker: knows every companion input", all(isinstance(getattr(e, c, None), int) for c in names))

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
