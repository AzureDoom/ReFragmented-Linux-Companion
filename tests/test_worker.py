#!/usr/bin/env python3
"""Tests for the Wayland input worker embedded in wayland-worker.sh.

The worker program is taken out of wayland-worker.sh and run for real, but against fake
keyboard and mouse devices and a fake uinput device that records the keys it would send. It
checks the default and remapped bindings, that capture and the face buttons send the right
game keys, that --bind refuses reserved keys and unsafe codes, that controllers are never
opened, and --block-real-keys (keyboard grab only when no key is held, real I/J/K/L/X/Z/F/M
dropped, other keys passed on, held keys released afterwards).

Needs python3-evdev (only for its key code tables). Needs no root, no /dev/input or
/dev/uinput access, and never installs anything. Prints SKIP and exits 0 without evdev.
"""
import argparse, contextlib, importlib.util, os, re, sys, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                             epilog="Output: one PASS/FAIL line per check (worker status lines such as "
                                    "'Mouse look: True' are printed too), then the failure count. "
                                    "Exit status 0 when everything passes, 1 otherwise.\n\n"
                                    "example:\n  python3 tests/test_worker.py")
ap.add_argument("worker_script", nargs="?", default=str(HERE.parent / "wayland-worker.sh"),
                help="path to wayland-worker.sh (default: next to the tests folder)")
ap.add_argument("script", nargs="?", default=str(HERE.parent / "refragmented-linux.py"),
                help="path to refragmented-linux.py, used to build the worker's arguments (default: next to the tests folder)")
ARGS = ap.parse_args()

try:
    from evdev import ecodes as e
except ImportError:
    print("SKIP: python3-evdev is not installed"); sys.exit(0)

sh, companion = Path(ARGS.worker_script).resolve(), Path(ARGS.script).resolve()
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
    gone = False
    def read(s):
        os.read(s.fd, 100)
        if s.gone: raise OSError(19, "No such device")
        q, s.q = s.q, []; return q
    def unplug(s): s.gone = True; os.write(s.wfd, b"x"); time.sleep(0.1)
    def push(s, *evs): s.q += [Ev(e.EV_KEY, c, v) for c, v in evs]; os.write(s.wfd, b"x"); time.sleep(0.05)
    grabbed = False; held = ()
    def active_keys(s): return list(s.held)
    def grab(s): s.grabbed = True
    def ungrab(s): s.grabbed = False
    def close(s): pass

GAME_STATE = {}  # game_running(uid) in the runs below: the game runs unless a test says otherwise
GAME_STATE[os.getuid()] = True

def run(bindings, script, block="off", passed=None, camera="hold"):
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
    w.caller_uid = lambda: os.getuid(); w.game_running = GAME_STATE.get; w.GAME_CHECK_EVERY = 0.02
    w.signal.signal = lambda *a: None
    r, wr = os.pipe(); old_stdin = sys.stdin; sys.stdin = os.fdopen(r, "rb", 0)
    global send_focus, current_out, current_devs
    current_out = out; current_devs = devs
    focus = {"on": True, "beat": True, "stop": False}

    def send_focus(on):
        focus["on"] = on
        os.write(wr, b"FOCUS:1\n" if on else b"FOCUS:0\n")

    def heartbeat():  # the companion repeats the focus state every 50 ms; it doubles as the heartbeat
        while not focus["stop"]:
            if focus["beat"]:
                with contextlib.suppress(OSError):
                    os.write(wr, b"FOCUS:1\n" if focus["on"] else b"FOCUS:0\n")
            time.sleep(0.05)
    global pause_heartbeat
    pause_heartbeat = lambda paused: focus.__setitem__("beat", not paused)
    st = rf.Settings(install_dir=None, scroll_zoom=False, title=None, bindings=bindings, steam_path=None,
                     invert_y=False, scroll_step=1.0, backend="evdev", sensitivity=1.0, block_real_keys=block,
                     camera_keys=camera)
    sys.argv = ["worker"] + rf.worker_args(st)[4:]
    t = threading.Thread(target=w.main, daemon=True); t.start()
    os.write(wr, b"FOCUS:1\n"); time.sleep(0.05)
    beat = threading.Thread(target=heartbeat, daemon=True); beat.start()
    script(kbd, mouse) if script.__code__.co_argcount == 2 else script(kbd, mouse, w)
    focus["stop"] = True; beat.join(1)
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

custom = {**B, "capture": ("f7",), "triangle": ("r", "mouse_back"), "circle": ("mouse_forward",),
          "cross": ("mouse_left",), "square": ("mouse_middle", "mouse_right")}
def remapped(k, m):
    k.push((e.KEY_F8, 1)); m.push((e.BTN_LEFT, 1)); m.push((e.BTN_LEFT, 0))   # old capture key: nothing
    k.push((e.KEY_F7, 1))
    k.push((e.KEY_R, 1)); m.push((e.BTN_SIDE, 1)); k.push((e.KEY_R, 0)); m.push((e.BTN_SIDE, 0))
    m.push((e.BTN_LEFT, 1)); m.push((e.BTN_LEFT, 0)); m.push((e.BTN_RIGHT, 1)); m.push((e.BTN_RIGHT, 0))
    k.push((e.KEY_TAB, 1)); k.push((e.KEY_TAB, 0))                         # old triangle key: nothing
    m.push((e.BTN_EXTRA, 1)); k.push((e.KEY_F7, 1))                        # capture off releases X
out = run(custom, remapped)
check("worker: remapped bindings", out == [("KEY_M", 1), ("KEY_M", 0), ("KEY_Z", 1), ("KEY_Z", 0),
      ("KEY_F", 1), ("KEY_F", 0), ("KEY_X", 1), ("KEY_X", 0)], out)

shoulders = {**B, "l1": ("mouse_back",), "r1": ("mouse_forward",), "l2": ("g",), "r2": ("h",),
             "l3": ("t",), "r3": ("y",)}
def shoulder_presses(k, m):
    k.push((e.KEY_F8, 1))
    for code in (e.BTN_SIDE, e.BTN_EXTRA):
        m.push((code, 1)); m.push((code, 0))
    for code in (e.KEY_G, e.KEY_H, e.KEY_T, e.KEY_Y):
        k.push((code, 1)); k.push((code, 0))
out = run(shoulders, shoulder_presses)
check("worker: L1/R1/L2/R2/L3/R3 send Q/E/1/2/C/V", out == [(c, v) for c in ("KEY_Q", "KEY_E", "KEY_1", "KEY_2", "KEY_C", "KEY_V")
      for v in (1, 0)], out)


# --camera-keys: steady mouse movement, a small step every 20 ms
def steady(k, m):
    k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))
    for _ in range(40):
        m.q.append(Ev(e.EV_REL, e.REL_X, 6)); os.write(m.wfd, b"x"); time.sleep(0.02)
    time.sleep(0.2)
    k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))
tap_out = run(B, steady, camera="tap")
hold_out = run(B, steady, camera="hold")
tap_presses = tap_out.count(("KEY_L", 1)); hold_presses = hold_out.count(("KEY_L", 1))
check("worker camera tap: steady movement is many taps", tap_presses >= 8, tap_out)
check("worker camera hold: steady movement is one held press, released after", hold_presses == 1
      and hold_out.count(("KEY_L", 0)) == 1 and hold_out.index(("KEY_L", 1)) < hold_out.index(("KEY_L", 0)), hold_out)
check("worker camera keys: flag passed for hold (the default), not for tap", "--camera-keys" not in rf.worker_args(rf.Settings(
      install_dir=None, scroll_zoom=False, title=None, steam_path=None, invert_y=False, scroll_step=1.0, backend="evdev",
      sensitivity=1.0, camera_keys="tap")) and rf.worker_args(rf.Settings(install_dir=None, scroll_zoom=False, title=None, steam_path=None,
      invert_y=False, scroll_step=1.0, backend="evdev", sensitivity=1.0, camera_keys="hold"))[-2:] == ["--camera-keys", "hold"])

# Focus flicker: a short loss releases keys but keeps mouse look; a longer one ends it.
def flicker(k, m):
    k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))
    send_focus(False); time.sleep(0.1); send_focus(True); time.sleep(0.1)
    m.q.append(Ev(e.EV_REL, e.REL_X, 30)); os.write(m.wfd, b"x"); time.sleep(0.15)
    flicker.after_short = list(current_out)
    send_focus(False); time.sleep(0.5); send_focus(True); time.sleep(0.1)
    m.q.append(Ev(e.EV_REL, e.REL_X, 30)); os.write(m.wfd, b"x"); time.sleep(0.15)
flick_out = run(B, flicker)
check("worker focus: a 0.1 s flicker keeps mouse look (movement still turns)", ("KEY_L", 1) in flicker.after_short, flicker.after_short)
check("worker focus: a 0.5 s loss ends mouse look (later movement ignored)",
      flick_out.count(("KEY_L", 1)) == flicker.after_short.count(("KEY_L", 1)), flick_out)

# 4.19: fail closed when the helper stops confirming focus (stalled or stopped): the keyboard
# grab for --block-real-keys and mouse look are released after FOCUS_STALE, not after the 10 s heartbeat.
def stale(k, m):
    time.sleep(0.2); stale.states = [k.grabbed]
    pause_heartbeat(True); time.sleep(1.6); stale.states.append(k.grabbed)
    pause_heartbeat(False); time.sleep(0.3); stale.states.append(k.grabbed)
run(B, stale, block="always", passed=[])
check("worker focus: block always grabs the keyboard while focus is confirmed", stale.states[0] is True, stale.states)
check("worker focus: no confirmation for over a second releases the keyboard (fail closed, 4.19)",
      stale.states[1] is False, stale.states)
check("worker focus: confirmations again grab it again", stale.states[2] is True, stale.states)

# 4.18: losing focus hands the mouse back at once; a quick return grabs it again.
def grab_on_focus(k, m):
    k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))
    grab_on_focus.states = [m.grabbed]
    send_focus(False); time.sleep(0.05); grab_on_focus.states.append(m.grabbed)
    send_focus(True); time.sleep(0.05); grab_on_focus.states.append(m.grabbed)
    send_focus(False); time.sleep(0.5); send_focus(True); time.sleep(0.05); grab_on_focus.states.append(m.grabbed)
run(B, grab_on_focus)
check("worker focus: the mouse grab ends the moment focus is lost, returns after a flicker, not after mouse look ended",
      grab_on_focus.states == [True, False, True, False], grab_on_focus.states)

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

# Several keyboards and mice: inputs are tracked per device, and unplugging one releases only what it held.
def kbd2():
    k2 = Dev("kbd2", {e.EV_KEY: [e.KEY_A, e.KEY_SPACE]}); current_devs["/k2"] = k2; time.sleep(1.7)  # next device scan
    return k2
def two_keyboards(k, m):
    k2 = kbd2()
    k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))
    k.push((e.KEY_TAB, 1)); k2.push((e.KEY_TAB, 1)); k.push((e.KEY_TAB, 0))
    two_keyboards.after_one_release = list(current_out)
    k2.push((e.KEY_TAB, 0))
out = run(B, two_keyboards)
check("worker devices: releasing a key on one keyboard keeps it held while another still holds it",
      two_keyboards.after_one_release == [("KEY_M", 1)] and out == [("KEY_M", 1), ("KEY_M", 0)], (two_keyboards.after_one_release, out))
def unplug_holding(k, m):
    k2 = kbd2()
    k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))
    k2.push((e.KEY_TAB, 1)); k2.unplug()
    unplug_holding.after = list(current_out)
    m.q.append(Ev(e.EV_REL, e.REL_X, 30)); os.write(m.wfd, b"x"); time.sleep(0.15)   # mouse look still on
out = run(B, unplug_holding)
check("worker devices: unplugging a keyboard while it holds a key releases that key",
      unplug_holding.after == [("KEY_M", 1), ("KEY_M", 0)], unplug_holding.after)
check("worker devices: mouse look stays on while another keyboard remains", ("KEY_L", 1) in out, out)
def unplug_mouse(k, m):
    k.push((e.KEY_F8, 1)); k.push((e.KEY_F8, 0))
    m.push((e.BTN_LEFT, 1)); unplug_mouse.held = list(current_out)
    del current_devs["/m"]; time.sleep(1.7)   # gone from the device list, no read error
out = run(B, unplug_mouse)
check("worker devices: a mouse that disappears while holding a button releases it",
      unplug_mouse.held == [("KEY_X", 1)] and out == [("KEY_X", 1), ("KEY_X", 0)], (unplug_mouse.held, out))
def passthrough_two(k, m):
    k2 = kbd2(); time.sleep(0.1)
    k.push((e.KEY_Q, 1)); k2.push((e.KEY_Q, 1)); k.push((e.KEY_Q, 0))
    passthrough_two.after_one = list(passed)
    k2.unplug()
passed = []
run(B, passthrough_two, "always", passed)
check("worker devices: passthrough keeps a key down while any grabbed keyboard holds it, and unplugging releases it",
      passthrough_two.after_one == [("KEY_Q", 1)] and passed == [("KEY_Q", 1), ("KEY_Q", 0)], (passthrough_two.after_one, passed))
def modifier_unplug(k, m, w):
    k2 = kbd2()
    k2.push((e.KEY_LEFTSHIFT, 1)); k2.unplug()
    k.push((e.KEY_F9, 1)); k.push((e.KEY_F9, 0))
import io
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    run(B, modifier_unplug)
check("worker devices: Shift held on an unplugged keyboard no longer counts", "Scroll zoom (I/K on wheel): True" in buf.getvalue()
      and "REFRAGMENTED_SCROLL_STEP" not in buf.getvalue(), buf.getvalue())
w = load("wparse", tmp)
for spec in ["circle=KEY_X", "capture=BTN_LEFT", "triangle=KEY_F9", "triangle=KEY_LEFTCTRL", "triangle=../x",
             "triangle=BTN_TOUCH", "triangle=KEY_NOPE", "capture=none", "nope=KEY_Q",
             "capture=KEY_G", "scroll_mode=KEY_SPACE", "capture=KEY_F10,KEY_P"]:
    try:
        w.parse_bindings([spec]); ok = False
    except ValueError:
        ok = True
    check(f"worker: rejects --bind {spec}", ok)
check("worker: toggles accept function and navigation keys (4.20)",
      w.parse_bindings(["capture=KEY_F10,KEY_HOME", "scroll_mode=KEY_PAGEDOWN"])["capture"][0][0] == e.KEY_F10)
check("worker: allows every toggle key the companion allows",
      {rf.INPUTS[n][1] for n in rf.TOGGLE_KEYS} <= set(w.TOGGLE_CODES))
first = w.single_instance()
import subprocess as _sp
second = _sp.run([sys.executable, "-c", "import socket,sys\ns=socket.socket(socket.AF_UNIX)\n"
                  "try:\n s.bind('\\0refragmented-input-worker')\nexcept OSError:\n sys.exit(3)"], timeout=10)
check("worker: only one worker can run at a time (4.20)", second.returncode == 3, second.returncode)
first.close()
check("worker: the lock goes with the worker", _sp.run([sys.executable, "-c", "import socket\ns=socket.socket(socket.AF_UNIX)\n"
      "s.bind('\\0refragmented-input-worker')"], timeout=10).returncode == 0)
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


# --- Only the registered user, and only while the game runs ---
def no_game(k, m):
    GAME_STATE[os.getuid()] = False; time.sleep(0.1)
    k.push((e.KEY_F8, 1)); k.push((e.KEY_TAB, 1)); k.push((e.KEY_TAB, 0))
    m.push((e.BTN_LEFT, 1)); m.push((e.BTN_LEFT, 0))
GAME_STATE[os.getuid()] = False
out = run(B, no_game)
check("worker: no game running, nothing is read or sent", out == [], out)
GAME_STATE[os.getuid()] = True

def game_closes(k, m):
    k.push((e.KEY_F8, 1)); k.push((e.KEY_TAB, 1))
    GAME_STATE[os.getuid()] = False; time.sleep(0.15)
    k.push((e.KEY_TAB, 0)); k.push((e.KEY_SPACE, 1)); k.push((e.KEY_SPACE, 0))
out = run(B, game_closes)
GAME_STATE[os.getuid()] = True
check("worker: game closing releases held keys and stops input", out == [("KEY_M", 1), ("KEY_M", 0)], out)

w = load(f"worker_uid{time.monotonic_ns()}", tmp)
allowed = Path(tempfile.mkdtemp()) / "allowed-uid"
w.ALLOWED_UID_FILE = str(allowed)
def exits(fn):
    try:
        fn()
    except SystemExit:
        return True
    return False
old = os.environ.pop("SUDO_UID", None)
check("worker: refuses to start without sudo", exits(w.caller_uid))
os.environ["SUDO_UID"] = "1234"
check("worker: older install (no registered user) accepts the sudo user", not exits(w.caller_uid))
allowed.write_text("1000\n")
check("worker: refuses a user it isn't registered for", exits(w.caller_uid))
allowed.write_text("1234\n")
check("worker: the registered user is accepted", w.caller_uid() == 1234)
if old is None:
    os.environ.pop("SUDO_UID", None)
else:
    os.environ["SUDO_UID"] = old
import subprocess
proc = subprocess.Popen(["bash", "-c", 'exec -a "C:\\Games\\Re-Fragmented\\Data\\Epitaph.exe" sleep 30'])
time.sleep(0.3)
check("worker: finds the game run under Wine by its Windows path", w.game_running(os.getuid()))
check("worker: another user's game doesn't count", not w.game_running(os.getuid() + 4242))
proc.kill(); proc.wait()

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
