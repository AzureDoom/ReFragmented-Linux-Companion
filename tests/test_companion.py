#!/usr/bin/env python3
"""Unit and command-line tests for refragmented-linux.py.

Covers argument parsing, saved defaults (config.json), scroll speed, camera key taps, runner
and prefix discovery, worker version checks, installation checks, process matching, the
Steam shortcuts.vdf reader/writer, the launcher wrapper and .desktop entry, key bindings,
--block-real-keys settings, and end-to-end runs of the CLI (create/remove shortcuts,
--bind, --clear-defaults, ...). Nothing here needs a display, Wine, Steam or root.

Everything runs inside a throwaway home folder: if HOME is not already a temporary folder,
the script makes one and restarts itself there, so your real configuration, shortcuts and
Steam files are never touched. Fake Steam, Proton and Wine folders are created inside it.
"""
import argparse, dataclasses, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                             epilog="Output: one PASS/FAIL line per check, then the failure count. "
                                    "Exit status 0 when everything passes, 1 otherwise.\n\n"
                                    "example:\n  python3 tests/test_companion.py")
ap.add_argument("script", nargs="?", default=str(HERE.parent / "refragmented-linux.py"),
                help="path to refragmented-linux.py (default: the one next to the tests folder)")
ARGS = ap.parse_args()

# Never touch the real user's files: everything lives under a throwaway HOME.
if not str(Path.home()).startswith(tempfile.gettempdir()):
    env = dict(os.environ, HOME=tempfile.mkdtemp(prefix="rf-test-home-"))
    os.execve(sys.executable, [sys.executable, "-I", str(Path(__file__).resolve()), ARGS.script], env)
os.environ["XDG_CONFIG_HOME"] = str(Path.home() / ".config")
os.environ["XDG_DATA_HOME"] = str(Path.home() / ".local/share")

SCRIPT = Path(ARGS.script).resolve()
spec = importlib.util.spec_from_file_location("rf", SCRIPT)
rf = importlib.util.module_from_spec(spec)
sys.modules["rf"] = rf
spec.loader.exec_module(rf)
HOME = Path.home()
failures = 0

def check(name, cond, detail=""):
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures += 1

def raises(fn, exc=rf.ToolError):
    try:
        fn()
    except exc:
        return True
    except SystemExit:
        return exc is SystemExit
    return False

P = rf.build_parser()
# --- argument parsing ---
a = P.parse_args(["--sensitivity", "1.5", "--no-invert-y", "--scroll-zoom", "--scroll-step", "2", "--save-config"])
check("args: save-config alias", a.save_defaults and a.sensitivity == 1.5 and a.invert_y is False and a.scroll_zoom)
for bad in (["--sensitivity", "nan"], ["--sensitivity", "inf"], ["--sensitivity", "0"], ["--scroll-step", "-1"], ["--scroll-step", "11"]):
    check(f"args: rejects {bad}", raises(lambda: P.parse_args(bad), SystemExit))
check("args: runner+proton-path conflict", raises(lambda: rf.main(["--runner", "wine", "--proton-path", "/x"]), SystemExit))
check("args: exclusive actions", raises(lambda: rf.main(["--show-defaults", "--clear-defaults"]), SystemExit))

# --- config ---
cfgp = HOME / "cfg.json"
cfgp.write_text(json.dumps({"runner": "/x/wine", "sensitivity": "fast", "scroll_step": 99, "invert_y": 1, "backend": "evil", "wine_prefix": "/p"}))
c = rf.load_saved_config(cfgp)
check("config: drops bad types", c == {"runner": "/x/wine", "wine_prefix": "/p"}, c)
cfgp.write_text("{not json")
check("config: invalid json -> {}", rf.load_saved_config(cfgp) == {})
s = rf.merge_settings(P.parse_args([]), {"sensitivity": 2.0, "scroll_zoom": True, "backend": "x11"})
check("config: saved values used", s.sensitivity == 2.0 and s.scroll_zoom and s.backend == "x11" and s.scroll_step == 1.0)
s = rf.merge_settings(P.parse_args(["--no-scroll-zoom", "--sensitivity", "3"]), {"sensitivity": 2.0, "scroll_zoom": True})
check("config: flags override saved", s.sensitivity == 3 and not s.scroll_zoom)
rf.save_config({"a": 1, "b": None}, cfgp)
check("config: saved 0600, None dropped", oct(cfgp.stat().st_mode & 0o777) == "0o600" and json.loads(cfgp.read_text()) == {"version": 2, "a": 1})

# --- scroll speed ---
check("scroll: faster/slower steps", rf.adjust_scroll_step(1.0, True) == 1.25 and rf.adjust_scroll_step(1.0, False) == 0.8)
check("scroll: clamped", rf.adjust_scroll_step(9.5, True) == 10.0 and rf.adjust_scroll_step(0.11, False) == 0.1)
check("scroll: notch matches a quick mouse flick at default settings", abs(rf.scroll_notch_hold(1.0, 1.0) - 0.10) < 1e-9)
check("scroll: scales with sensitivity", rf.scroll_notch_hold(2.0, 1.5) == rf.scroll_notch_hold(1.0, 1.0) * 3)
cfgp.write_text(json.dumps({"wine_prefix": "/p", "custom_key": 7, "scroll_step": 1.0}))
check("scroll: saved into existing config", rf.update_saved_setting("scroll_step", 1.25, cfgp)
      and json.loads(cfgp.read_text()) == {"wine_prefix": "/p", "custom_key": 7, "scroll_step": 1.25, "version": 2})
newcfg = HOME / "new" / "config.json"
check("scroll: creates config when missing", rf.update_saved_setting("scroll_step", 2.0, newcfg)
      and json.loads(newcfg.read_text()) == {"version": 2, "scroll_step": 2.0}
      and oct(newcfg.stat().st_mode & 0o777) == "0o600")

# --- camera taps ---
t = rf.CameraTapper(); now = 0.0; trace = []
pending = 0.001 + 1e-6  # a tiny nudge right
for _ in range(20):
    pending, key_, down_ = t.step(pending, "j", "l", now)
    trace.append((round(now, 3), key_, down_)); pending = max(0.0, pending - 0.01); now += 0.01
downs = [x for x in trace if x[2]]
check("taps: tiny nudge still taps", downs and downs[0][1] == "l", trace)
# each down phase lasts the full CAMERA_TAP_HALF, even when movement stops mid-press
t = rf.CameraTapper(); _, k1, d1 = t.step(0.06, "j", "l", 0.0)
_, k2, d2 = t.step(0.0, "j", "l", 0.01)
_, k3, d3 = t.step(0.0, "j", "l", 0.031)
check("taps: press finishes before stopping", (k1, d1, k2, d2) == ("l", True, "l", True) and not d3)
t = rf.CameraTapper(); t.step(0.06, "j", "l", 0.0)
_, k4, d4 = t.step(-0.06, "j", "l", 0.01)
_, k5, d5 = t.step(-0.06, "j", "l", 0.031)
check("taps: reversal waits for the press, then switches", (k4, d4) == ("l", True) and (k5, d5) == ("j", True), [(k4,d4),(k5,d5)])
t = rf.CameraTapper(); pattern = []
p_ = 1.0
for i in range(12):
    p_, k_, d_ = t.step(p_, "j", "l", i * 0.01); pattern.append(d_)
check("taps: steady movement alternates 30 ms down / 30 ms up", pattern[:9] == [True]*3 + [False]*3 + [True]*3, pattern)

# --- --camera-feel stick: the Steam Deck's right trackpad read from its hidraw node ---
fake_sys = HOME / "sys-hidraw"; fake_dev = HOME / "dev-hidraw"
for n, hid in ((0, "0003:000028DE:00001205"), (1, "0003:0000046D:0000C52B")):
    (fake_sys / f"hidraw{n}/device").mkdir(parents=True, exist_ok=True)
    (fake_sys / f"hidraw{n}/device/uevent").write_text(f"DRIVER=hid-steam\nHID_ID={hid}\n")
fake_dev.mkdir(exist_ok=True)
for n in (0, 1):
    if not (fake_dev / f"hidraw{n}").exists():
        os.mkfifo(fake_dev / f"hidraw{n}")
check("stick: finds only the Deck controller", rf.find_deck_pads(fake_sys, fake_dev) == [fake_dev / "hidraw0"])
def deck_report(touched, x, header=rf.DECK_REPORT_HEADER):
    r = bytearray(64); r[:4] = header
    if touched:
        r[10] |= 0x10
    r[20:22] = int(x * 32767).to_bytes(2, "little", signed=True)
    return bytes(r)
reader = rf.StickReader(fake_sys, fake_dev); reader.scan(0.0)
writer = os.open(fake_dev / "hidraw0", os.O_WRONLY | os.O_NONBLOCK)
def stick_after(*reports):
    for r in reports:
        os.write(writer, r)
    return reader.step(1.0)
check("stick: untouched pad -> no turn", stick_after(deck_report(False, 0.8)) == 0 and reader.active == fake_dev / "hidraw0")
check("stick: touched right of centre holds L", stick_after(deck_report(True, 0.5)) == 1)
check("stick: still held while the finger rests there", stick_after() == 1 and stick_after(deck_report(True, 0.5)) == 1)
check("stick: back near the centre releases (inside the release zone)", stick_after(deck_report(True, 0.04)) == 0)
check("stick: small offset stays in the deadzone", stick_after(deck_report(True, 0.08)) == 0)
check("stick: left of centre holds J", stick_after(deck_report(True, -0.6)) == -1)
check("stick: lifting the finger releases at once", stick_after(deck_report(False, -0.6)) == 0)
check("stick: reports from other report types ignored", stick_after(deck_report(True, 0.9, bytes((1, 0, 2, 64)))) == 0)
check("stick: only the newest report counts", stick_after(deck_report(True, 0.9), deck_report(True, -0.9)) == -1)
os.close(writer); reader.close()
check("stick: CLI, saved value, default follow", rf.merge_settings(P.parse_args(["--camera-feel", "stick"]), {}).camera_feel == "stick"
      and rf.merge_settings(P.parse_args([]), {"camera_feel": "stick"}).camera_feel == "stick"
      and rf.merge_settings(P.parse_args([]), {}).camera_feel == "follow")
camcfg2 = HOME / "feel.json"; camcfg2.write_text(json.dumps({"camera_feel": "joystick"}))
check("stick: bad saved value dropped", "camera_feel" not in rf.load_saved_config(camcfg2))

# --- --game-camera-speed ---
gi = HOME / "speed-install"; (gi / "Settings/Public").mkdir(parents=True, exist_ok=True)
gsx = gi / "Settings/Public/settings.xml"
original_xml = ('<?xml version="1.0" encoding="utf-8"?>\n<settings>\n  <backend>vulkan</backend>\n'
                '  <camera_rotation_sensitivity>1.0</camera_rotation_sensitivity>\n  <buff_timers>true</buff_timers>\n</settings>\n')
gsx.write_text(original_xml)
check("game speed: read from settings.xml", rf.game_camera_speed(gi) == 1.0)
msg = rf.set_game_camera_speed(gi, 1.75)
new_xml = gsx.read_text()
check("game speed: only that value changes", new_xml == original_xml.replace(">1.0<", ">1.75<") and "was 1" in msg, msg + new_xml)
backup = gi / "Settings/Public/settings.xml.refragmented-orig.bak"
check("game speed: original kept as a backup", backup.read_text() == original_xml)
rf.set_game_camera_speed(gi, 2.0)
check("game speed: backup keeps the first original", backup.read_text() == original_xml and rf.game_camera_speed(gi) == 2.0)
check("game speed: unchanged value is left alone", "already set" in rf.set_game_camera_speed(gi, 2.0))
gsx.write_text("<settings>\n  <vsync>true</vsync>\n</settings>\n"); backup.unlink()
rf.set_game_camera_speed(gi, 1.5)
check("game speed: added when the file lacks it", rf.game_camera_speed(gi) == 1.5 and "<vsync>true</vsync>" in gsx.read_text())
crlf_xml = original_xml.replace("\n", "\r\n").encode()
gsx.write_bytes(crlf_xml); backup = gi / "Settings/Public/settings.xml.refragmented-orig.bak"; backup.unlink(missing_ok=True)
rf.set_game_camera_speed(gi, 2.5)
check("game speed: Windows line endings kept, only the value changes",
      gsx.read_bytes() == crlf_xml.replace(b">1.0<", b">2.5<") and backup.read_bytes() == crlf_xml)
check("game speed: missing file reported, nothing created", "not found" in rf.set_game_camera_speed(HOME / "no-install", 1.5)
      and not (HOME / "no-install").exists())
for bad in (["--game-camera-speed", "0.1"], ["--game-camera-speed", "3.5"], ["--game-camera-speed", "fast"]):
    check(f"game speed: CLI rejects {bad[1]}", raises(lambda: P.parse_args(bad), SystemExit))
check("game speed: CLI and saved value", rf.merge_settings(P.parse_args(["--game-camera-speed", "2"]), {}).game_camera_speed == 2.0
      and rf.merge_settings(P.parse_args([]), {"game_camera_speed": 1.5}).game_camera_speed == 1.5)
gcfg = HOME / "gspeed.json"; gcfg.write_text(json.dumps({"game_camera_speed": 9}))
check("game speed: out-of-range saved value dropped", "game_camera_speed" not in rf.load_saved_config(gcfg))
gcfg.write_text(json.dumps({"game_camera_speed": 1.5}))
check("game speed: saved value loaded", rf.load_saved_config(gcfg).get("game_camera_speed") == 1.5)

# --- --camera-keys hold ---
ht = rf.CameraTapper(); seq = []; pend = 0.12; tt = 0.0
while tt < 0.3:
    pend, act, dn = ht.step(pend, "j", "l", tt, hold=True)
    seq.append(act == "l" and dn)
    pend = max(0.0, pend - 0.01); tt += 0.01
down_ticks = sum(seq)
check("camera hold: key stays down for the pending time plus the grace, then releases",
      14 <= sum(seq) <= 17 and seq == [True] * sum(seq) + [False] * (len(seq) - sum(seq)), seq)
gt = rf.CameraTapper(); flips = 0; last = None
for n in range(60):  # a small movement every 30 ms: pending runs out between events
    p_, a_, d_ = gt.step(0.02 if n % 3 == 0 else 0.0, "j", "l", n * 0.01, hold=True)
    flips += (d_ != last) if last is not None else 0; last = d_
check("camera hold: steady slow movement is one continuous hold", flips == 0 and last, flips)
_, act0, dn0 = rf.CameraTapper().step(0.002, "j", "l", 0.0, hold=True)
check("camera hold: tiny nudge still pressed (minimum move)", act0 == "l" and dn0)
camcfg = HOME / "cam.json"; camcfg.write_text(json.dumps({"camera_keys": "hold"}))
check("camera hold: saved value loaded", rf.load_saved_config(camcfg).get("camera_keys") == "hold")
camcfg.write_text(json.dumps({"camera_keys": "smooth"}))
check("camera hold: bad saved value dropped", "camera_keys" not in rf.load_saved_config(camcfg))
check("camera keys: default is hold, CLI tap wins over saved hold", rf.merge_settings(P.parse_args([]), {}).camera_keys == "hold"
      and rf.merge_settings(P.parse_args(["--camera-keys", "tap"]), {"camera_keys": "hold"}).camera_keys == "tap")

# --- runners ---
def mkexe(path, body="#!/bin/sh\nexit 0\n"):
    path.parent.mkdir(parents=True, exist_ok=True); path.write_text(body); path.chmod(0o755); return path
steam = HOME / ".local/share/Steam"
mkexe(steam / "steamapps/common/Proton 9.0/proton")
mkexe(steam / "compatibilitytools.d/GE-Proton9-27/proton")
mkexe(steam / "compatibilitytools.d/GE-Proton10-3/proton")
mkexe(HOME / ".local/share/lutris/runners/wine/wine-ge-8/bin/wine")
mkexe(HOME / ".local/share/bottles/runners/soda-7/bin/wine")
(HOME / ".local/share/lutris/runners/wine/unreadable").mkdir()
runners = rf.discover_runners()
names = [r.name for r in runners]
check("runners: discovered all", {"Proton 9.0", "GE-Proton9-27", "GE-Proton10-3", "Lutris (wine-ge-8)", "Bottles (soda-7)"} <= set(names), names)
r = rf.resolve_runner("proton", runners, interactive=False)
check("runners: proton picks newest GE first", r.name == "GE-Proton10-3", r.name)
check("runners: exact name", rf.resolve_runner("Proton 9.0", runners, False).name == "Proton 9.0")
check("runners: ambiguous partial errors", raises(lambda: rf.resolve_runner("ge-proton", runners, False)))
check("runners: unique partial ok", rf.resolve_runner("soda", runners, False).name == "Bottles (soda-7)")
check("saved proton preferred for --runner proton",
      rf.saved_runner_of_kind({"runner": "proton", "proton_path": str(steam / "compatibilitytools.d/GE-Proton9-27")}, "proton")
      == steam / "compatibilitytools.d/GE-Proton9-27/proton")
check("saved wine not used for --runner proton", rf.saved_runner_of_kind({"runner": str(steam / "compatibilitytools.d/GE-Proton9-27/proton")}, "wine") is None)
wv = HOME / "worker.py"; wv.write_text((SCRIPT.parent / "wayland-worker.sh").read_text())
orig_wp = rf.WORKER_PATH; rf.WORKER_PATH = wv
check("worker version matches wayland-worker.sh", rf.installed_worker_version() == rf.WORKER_VERSION, rf.installed_worker_version())
wv.write_text("no version here\n"); check("old worker has no version", rf.installed_worker_version() is None)
rf.WORKER_PATH = orig_wp
r = rf.resolve_runner(str(steam / "compatibilitytools.d/GE-Proton9-27"), runners, False)
check("runners: folder path -> proton", r.kind == "proton" and r.executable.name == "proton")
sysbin = HOME / "sysbin"; sysbin.mkdir(exist_ok=True)
real_wine = mkexe(sysbin / "wine-stable"); (sysbin / "wine").unlink(missing_ok=True); (sysbin / "wine").symlink_to(real_wine)
saved_path = os.environ["PATH"]; os.environ["PATH"] = f"{sysbin}:{saved_path}"
check("runners: saved system wine path keeps its name", rf.runner_from_path(real_wine, None).name == "System Wine",
      rf.runner_from_path(real_wine, None).name)
os.environ["PATH"] = saved_path
check("runners: missing path errors", raises(lambda: rf.resolve_runner("/nope/wine", runners, False)))

# --- prefixes ---
game_files = lambda pf: [mkexe(pf / "drive_c/Games/Re-Fragmented" / rf.LAUNCHER_EXE), mkexe(pf / "drive_c/Games/Re-Fragmented/Data" / rf.GAME_EXE)]
wpf = HOME / ".wine-refragmented"; game_files(wpf)
ppf = steam / "steamapps/compatdata/12345"; game_files(ppf / "pfx"); (ppf / "version").write_text("x")
found = rf.discover_prefixes()
kinds = {c.path.name: (c.kind, c.has_game) for c in found}
check("prefixes: wine + proton found with kinds", kinds.get(".wine-refragmented") == ("wine", True) and kinds.get("12345") == ("proton", True), kinds)
check("prefixes: normalize compatdata", rf.normalize_prefix(ppf, None) == (ppf / "pfx", ppf))
check("prefixes: normalize pfx", rf.normalize_prefix(ppf / "pfx", None) == (ppf / "pfx", ppf))

# --- install check with a symlink above drive_c (Fedora Atomic style /home link) ---
link_home = Path(tempfile.mkdtemp()) / "linkhome"
link_home.symlink_to(HOME)
lpf = link_home / ".wine-refragmented"
probs = rf.check_installation(lpf, lpf / rf.GAME_SUBDIR)
check("install: symlink above drive_c accepted", probs == [], probs)
(wpf / "drive_c/Games/linked").symlink_to(wpf / "drive_c/Games/Re-Fragmented")
probs = rf.check_installation(wpf, wpf / "drive_c/Games/linked")
check("install: symlink inside drive_c rejected", any("Linked directory" in p for p in probs), probs)
probs = rf.check_installation(wpf, HOME / "elsewhere")
check("install: outside drive_c rejected", any("inside the selected prefix" in p for p in probs), probs)

# --- process matching ---
def spawn(env_extra):
    env = {k: v for k, v in os.environ.items() if k not in ("WINEPREFIX", "STEAM_COMPAT_DATA_PATH")}
    env.update(env_extra)
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "C:\\Games\\Re-Fragmented\\Data\\Re-Fragment.exe"], env=env, cwd="/")
m = rf.PrefixMatcher.for_prefix(wpf, wpf, wpf / rf.GAME_SUBDIR)
wrong = spawn({"WINEPREFIX": str(HOME / ".wine")})
(HOME / ".wine").mkdir(exist_ok=True)
time.sleep(0.3)
check("proc: ~/.wine does not match ~/.wine-refragmented", rf.find_game_pids(m) == set() and not rf.prefix_has_running_processes(m))
right = spawn({"WINEPREFIX": str(wpf)})
time.sleep(0.3)
check("proc: game pid found in prefix", rf.find_game_pids(m) == {right.pid}, rf.find_game_pids(m))
check("proc: prefix busy", rf.prefix_has_running_processes(m))
mp = rf.PrefixMatcher.for_prefix(ppf / "pfx", ppf, ppf / "pfx" / rf.GAME_SUBDIR)
proton_proc = spawn({"STEAM_COMPAT_DATA_PATH": str(ppf)})
time.sleep(0.3)
check("proc: proton compatdata match", rf.find_game_pids(mp) == {proton_proc.pid})
for pr in (wrong, right, proton_proc):
    pr.kill(); pr.wait()
check("proc: prefix idle after exit", not rf.prefix_has_running_processes(m))

# --- Steam shortcuts ---
ud = steam / "userdata/111/config"; ud.mkdir(parents=True)
user_entry = {"appid": 123, "AppName": "ReFragmented", "Exe": '"/usr/bin/my-own-script"', "StartDir": '"/"', "tags": {}}
other = {"appid": 77, "AppName": "Other", "Exe": '"/bin/other"', "LastPlayTime": 5}
(ud / "shortcuts.vdf").write_bytes(rf._encode_vdf_map({"shortcuts": {"0": user_entry, "1": other}}))
orig_bytes = (ud / "shortcuts.vdf").read_bytes()
companion = SCRIPT
rf.upsert_steam_shortcut(ud.parent, rf.WRAPPER_SCRIPT, companion)
d1 = rf.load_shortcuts_vdf(ud / "shortcuts.vdf")["shortcuts"]
check("vdf: user's same-name shortcut untouched", d1["0"] == user_entry and len(d1) == 3, d1)
ours = d1["2"]
check("vdf: new appid computed", ours["appid"] == rf.steam_shortcut_appid(f'"{rf.WRAPPER_SCRIPT}"', "ReFragmented") and ours["appid"] & 0x80000000)
ours_mod = dict(ours); ours_mod["LastPlayTime"] = 999; d1["2"] = ours_mod
rf.save_shortcuts_vdf(ud / "shortcuts.vdf", {"shortcuts": d1})
rf.upsert_steam_shortcut(ud.parent, rf.WRAPPER_SCRIPT, companion)
d2 = rf.load_shortcuts_vdf(ud / "shortcuts.vdf")["shortcuts"]
check("vdf: update keeps appid and play time", len(d2) == 3 and d2["2"]["LastPlayTime"] == 999 and d2["2"]["appid"] == ours["appid"])
check("vdf: original backup preserved", (ud / "shortcuts.vdf.refragmented-orig.bak").read_bytes() == orig_bytes)
rf.remove_shortcuts_items()
d3 = rf.load_shortcuts_vdf(ud / "shortcuts.vdf")["shortcuts"]
check("vdf: remove only ours", list(d3.values()) == [user_entry, other], d3)
check("vdf: truncated file raises", raises(lambda: rf._parse_vdf_map(b"\x00shortcuts\x00\x01a\x00b", 0), rf.VDFParseError))

# --- wrapper + desktop entry ---
ns = P.parse_args(["--sensitivity", "1.5", "--scroll-zoom", "--runner", "GE-Proton9-27", "--title", "it's $HOME", "--backend", "evdev"])
fwd = rf.forward_shortcut_args(ns)
wrapper_text = rf.build_wrapper_script(Path("/opt/my dir/refragmented-linux.py"), fwd, rf.CONFIG_PATH)
wp = HOME / "wrapper.sh"; wp.write_text(wrapper_text)
check("wrapper: bash -n", subprocess.run(["bash", "-n", str(wp)]).returncode == 0)
if shutil.which("shellcheck"):
    sc = subprocess.run(["shellcheck", "-s", "bash", "-S", "warning", str(wp)], capture_output=True, text=True)
    check("wrapper: shellcheck clean", sc.returncode == 0, sc.stdout[:500])
else:
    print("SKIP wrapper: shellcheck not installed")
out = subprocess.run(["bash", "-c", f'source <(sed -n "/^EXTRA_ARGS=/p" {wp}); printf "%s\\n" "${{EXTRA_ARGS[@]}}"'], capture_output=True, text=True).stdout.splitlines()
check("wrapper: args survive quoting", out == fwd, out)
check("desktop: exec quoting", rf.desktop_exec_quote("/a b/c$d") == '"/a b/c\\\\$d"', rf.desktop_exec_quote("/a b/c$d"))

# --- end-to-end CLI (subprocess, non-interactive) ---
def cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--non-interactive"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
fake_wine = mkexe(HOME / "bin/wine")
r1 = cli("--runner", str(fake_wine), "--wine-prefix", str(wpf), "--check-only", "--save-defaults", "--scroll-zoom")
check("cli: check-only passes and never saves, even with --save-defaults", r1.returncode == 0
      and "Installation check passed" in r1.stdout and "is ignored" in r1.stdout and not rf.CONFIG_PATH.exists(), r1.stdout + r1.stderr)
r1f = cli("--runner", str(fake_wine), "--wine-prefix", str(HOME / "empty"), "--save-defaults")
check("cli: --save-defaults saves nothing when the installation check fails", r1f.returncode == 1
      and not rf.CONFIG_PATH.exists(), r1f.stdout + r1f.stderr)
# The first-run question is not asked for --check-only (with a terminal it used to save).
real_in, real_out = sys.stdin, sys.stdout
class TTYIn(io.StringIO):
    def isatty(self): return True
sys.stdin, sys.stdout = TTYIn("y\n"), TTYIn()
try:
    first_run_status = rf.main(["--runner", str(fake_wine), "--wine-prefix", str(wpf), "--check-only", "--no-logs"])
finally:
    first_run_out, sys.stdin, sys.stdout = sys.stdout.getvalue(), real_in, real_out
check("cli: --check-only with a terminal neither asks to save nor saves", first_run_status == 0
      and "Save this configuration" not in first_run_out and not rf.CONFIG_PATH.exists(), first_run_out)
sys.stdin, sys.stdout = TTYIn("y\n"), TTYIn()
try:
    first_fail_status = rf.main(["--runner", str(fake_wine), "--wine-prefix", str(HOME / "empty"), "--no-logs"])
finally:
    first_fail_out, sys.stdin, sys.stdout = sys.stdout.getvalue(), real_in, real_out
check("cli: the first-run question waits until the checks pass (failed check: no question, nothing saved)",
      first_fail_status == 1 and "Save this configuration" not in first_fail_out and not rf.CONFIG_PATH.exists(), first_fail_out)
rs = cli("--runner", str(fake_wine), "--wine-prefix", str(wpf), "--scroll-zoom", "--save-only")
check("cli: --save-only still saves without checks", rs.returncode == 0 and rf.CONFIG_PATH.exists(), rs.stdout + rs.stderr)
r2 = cli("--show-defaults")
check("cli: show-defaults", "scroll_zoom: True" in r2.stdout and str(wpf) in r2.stdout, r2.stdout)
fake_wine.unlink()
r3 = cli("--check-only")
check("cli: missing saved runner falls back with warning", "no longer exists" in r3.stderr, r3.stderr)
r4 = cli("--clear-defaults")
check("cli: clear-defaults", "Removed saved defaults" in r4.stdout and not rf.CONFIG_PATH.exists(), r4.stdout)
legacy = {"runner": "proton", "proton_path": str(steam / "compatibilitytools.d/GE-Proton9-27"), "wine_prefix": str(ppf), "scroll_step": 1.0}
rf.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True); rf.CONFIG_PATH.write_text(json.dumps(legacy))
r5 = cli("--check-only")
check("cli: earlier-release config works", r5.returncode == 0 and "GE-Proton9-27" in r5.stdout, r5.stdout + r5.stderr)
r5b = cli("--runner", "proton", "--check-only")
check("cli: --runner proton keeps the saved build", "GE-Proton9-27" in r5b.stdout and "GE-Proton10-3" not in r5b.stdout, r5b.stdout + r5b.stderr)
rf.CONFIG_PATH.unlink()
r6 = cli("--list-runners")
check("cli: list-runners", "GE-Proton10-3 [proton]" in r6.stdout, r6.stdout)
r7 = cli("--cleanup")
check("cli: cleanup refuses non-interactive", r7.returncode == 2 and "needs confirmation" in r7.stderr, r7.stderr)
r8 = cli("--runner", "proton", "--wine-prefix", str(HOME / "empty"), "--check-only")
check("cli: failed check prints proton setup help", r8.returncode == 1 and "STEAM_COMPAT_DATA_PATH" in r8.stdout, r8.stdout + r8.stderr)

r9 = cli("--create-shortcuts", "--sensitivity", "2")
desktop = HOME / ".local/share/applications/refragmented-linux.desktop"
d4 = rf.load_shortcuts_vdf(ud / "shortcuts.vdf")["shortcuts"]
check("cli: create-shortcuts", r9.returncode == 0 and desktop.is_file() and rf.WRAPPER_SCRIPT.is_file()
      and len(d4) == 3 and "--sensitivity 2.0" in rf.WRAPPER_SCRIPT.read_text().replace("'", ""), r9.stdout + r9.stderr)
r10 = cli("--remove-shortcuts")
d5 = rf.load_shortcuts_vdf(ud / "shortcuts.vdf")["shortcuts"]
check("cli: remove-shortcuts", r10.returncode == 0 and not desktop.exists() and not rf.WRAPPER_SCRIPT.exists() and len(d5) == 2, r10.stdout + r10.stderr)

# --- key bindings ---
B = rf.DEFAULT_BINDINGS
check("bindings: defaults unchanged", B == {"capture": ("f8",), "scroll_mode": ("f9",), "circle": ("mouse_left",),
      "cross": ("mouse_right", "space"), "square": ("mouse_middle",), "triangle": ("tab",),
      **{b: () for b in ("l1", "r1", "l2", "r2", "l3", "r3")}}, B)
for act, out in (("l1", "q"), ("r1", "e"), ("l2", "1"), ("r2", "2"), ("l3", "c"), ("r3", "v")):
    check(f"bindings: {act} sends {out} (found with --probe-keys)", rf.ACTIONS[act].output == out)
check("bindings: shoulder/stick buttons can be bound to mouse and keys", rf.parse_binding_inputs("l1", "mouse_back,r") == ("mouse_back", "r"))
for txt in ("q", "e", "1", "2", "c", "v", "up", "backspace", "alt_l", "f1"):
    check(f"bindings: game key {txt} is reserved", raises(lambda: rf.parse_binding_inputs("r1", txt), rf.BindingError))
check("bindings: new buttons are never blocked", not set(rf.BUTTON_KEYS) & set(rf.GAME_KEYS))
check("bindings: parse list", rf.parse_binding_inputs("triangle", "R, mouse_back") == ("r", "mouse_back"))
for act, txt in [("triangle", "m"), ("triangle", "f2"), ("circle", "f12"), ("cross", "enter"), ("circle", "w"), ("cross", "shift"), ("capture", "mouse_back"), ("capture", "none"),
                 ("bogus", "r"), ("square", "nosuchkey"), ("square", "")]:
    check(f"bindings: rejects {act}={txt}", raises(lambda: rf.parse_binding_inputs(act, txt), rf.BindingError))
check("bindings: none unbinds a face button", rf.parse_binding_inputs("square", "none") == ())
check("bindings: reserved keys not offered", not (rf.RESERVED_KEYS & {n for n in rf.INPUTS if n not in rf.RESERVED_KEYS}))
check("bindings: duplicate across actions", raises(lambda: rf.check_binding_conflicts({**B, "triangle": ("space",)}), rf.BindingError))
check("bindings: bad saved entry ignored", rf.load_bindings({"triangle": ["m"], "square": ["r"]}) == {**B, "square": ("r",)})
check("bindings: conflicting saved -> defaults", rf.load_bindings({"triangle": ["f8"]}) == B)
st = rf.Settings(install_dir=None, scroll_zoom=False, title=None, bindings={**B, "triangle": ("r", "mouse_back"), "square": ()},
                 steam_path=None, invert_y=False, scroll_step=1.0, backend="evdev", sensitivity=1.0)
wa = rf.worker_args(st)
check("bindings: worker args carry only changed actions",
      wa[wa.index("--bind"):] == ["--bind", "square=none", "--bind", "triangle=KEY_R,BTN_SIDE"], wa)
check("bindings: default worker args have no --bind", "--bind" not in rf.worker_args(dataclasses.replace(st, bindings=dict(B))))
check("bindings: every input has an X11 and evdev name", all(isinstance(x, (str, tuple)) and c.startswith(("KEY_", "BTN_"))
      for x, c in rf.INPUTS.values()))

# --- settings given on the command line are remembered at exit ---
ra = P.parse_args(["--sensitivity", "2.5", "--block-real-keys", "mouselook", "--no-invert-y", "--no-launch", "--check-only"])
rs = rf.merge_settings(ra, {})
rem = rf.remembered_settings(ra, rs, None, HOME / ".wine-refragmented")
check("remember: only options given on the command line", rem == {"sensitivity": 2.5, "block_real_keys": "mouselook", "invert_y": False}, rem)
rf.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
rf.CONFIG_PATH.write_text(json.dumps({"version": 2, "wine_prefix": "/p", "sensitivity": 1.0, "bindings": {"triangle": ["r"]}}))
rf.remember_settings(dict(rem))
after = json.loads(rf.CONFIG_PATH.read_text())
check("remember: overwrites changed values, keeps the rest", after == {"version": 2, "wine_prefix": "/p", "sensitivity": 2.5,
      "bindings": {"triangle": ["r"]}, "block_real_keys": "mouselook", "invert_y": False}, after)
rf.scroll_step_changed_in_game = True
rf.remember_settings({"scroll_step": 3.0})
check("remember: in-game scroll speed wins over --scroll-step", "scroll_step" not in json.loads(rf.CONFIG_PATH.read_text()))
rf.scroll_step_changed_in_game = False
rr = P.parse_args(["--runner", "proton"])
runner = rf.Runner("GE-Proton10-3", "proton", steam / "compatibilitytools.d/GE-Proton10-3/proton")
remr = rf.remembered_settings(rr, rf.merge_settings(rr, {}), runner, HOME / "pp")
check("remember: runner saved as the resolved build", remr.get("runner_name") == "GE-Proton10-3" and "wine_prefix" not in remr, remr)
check("remember: nothing given, nothing saved", rf.remembered_settings(P.parse_args([]), rs, None, HOME) == {})
rf.CONFIG_PATH.unlink()

# --- runner hints ---
wr = rf.Runner("System Wine", "wine", Path("/usr/bin/wine"))
h = rf.runner_hints(wr, which=lambda name: None)
check("hint: missing ntlm_auth suggests winbind", len(h) == 1 and "sudo apt install winbind" in h[0], h)
check("hint: none when ntlm_auth is installed", rf.runner_hints(wr, which=lambda name: "/usr/bin/" + name) == [])
check("hint: not shown for Proton", rf.runner_hints(rf.Runner("Proton", "proton", Path("/x/proton")), which=lambda n: None) == [])

# --- block real keys ---
bc = HOME / "block.json"
bc.write_text(json.dumps({"block_real_keys": "mouselook"})); check("block: saved mode loads", rf.load_saved_config(bc).get("block_real_keys") == "mouselook")
bc.write_text(json.dumps({"block_real_keys": "sometimes"})); check("block: invalid mode dropped", "block_real_keys" not in rf.load_saved_config(bc))
check("block: default off, no worker flag", st.block_real_keys == "off" and "--block-real-keys" not in rf.worker_args(st))
wa2 = rf.worker_args(dataclasses.replace(st, block_real_keys="always"))
check("block: worker flag passed", wa2[wa2.index("--block-real-keys") + 1] == "always", wa2)
check("block: kept in shortcuts", rf.forward_shortcut_args(P.parse_args(["--block-real-keys", "always"]))[-2:] == ["--block-real-keys", "always"])
check("block: CLI rejects bad mode", raises(lambda: P.parse_args(["--block-real-keys", "maybe"]), SystemExit))
check("block: CLI overrides saved", rf.merge_settings(P.parse_args(["--block-real-keys", "off"]), {"block_real_keys": "always"}).block_real_keys == "off")

rb1 = cli("--bind", "triangle=r,mouse_back", "--bind", "square=none")
saved_b = json.loads(rf.CONFIG_PATH.read_text()).get("bindings") if rf.CONFIG_PATH.exists() else None
check("cli: --bind saves only changes", rb1.returncode == 0 and saved_b == {"triangle": ["r", "mouse_back"], "square": []}, rb1.stdout + rb1.stderr)
check("cli: bindings-only config still counts as first run", "wine_prefix" not in rf.load_saved_config())
rb2 = cli("--bind", "circle=j")
check("cli: --bind reserved refused, nothing changed", rb2.returncode == 2 and "reserved" in rb2.stderr
      and json.loads(rf.CONFIG_PATH.read_text())["bindings"] == saved_b, rb2.stderr)
rb3 = cli("--bind", "circle=r")
check("cli: --bind duplicate refused", rb3.returncode == 2 and "bound to both" in rb3.stderr, rb3.stderr)
rb4 = cli("--show-bindings")
check("cli: --show-bindings marks changes", "[default: tab]" in rb4.stdout and "Reserved" in rb4.stdout, rb4.stdout)
rb5 = cli("--reset-bindings", "square")
check("cli: reset one action", json.loads(rf.CONFIG_PATH.read_text())["bindings"] == {"triangle": ["r", "mouse_back"]}, rb5.stdout + rb5.stderr)
rf.CONFIG_PATH.write_text(json.dumps({"version": 2, "wine_prefix": "/p", "sensitivity": 2.0,
                                      "bindings": {"triangle": ["r"]}}))
rc1 = cli("--clear-defaults")
kept = json.loads(rf.CONFIG_PATH.read_text())
check("cli: clear-defaults keeps key bindings", rc1.returncode == 0 and "wine_prefix" not in kept
      and kept.get("bindings") == {"triangle": ["r"]}, rc1.stdout + rc1.stderr + str(kept))
rc2 = cli("--show-defaults")
check("cli: show-defaults points to --show-bindings", "see --show-bindings" in rc2.stdout, rc2.stdout)
rb6 = cli("--reset-bindings")
check("cli: reset all removes bindings", rb6.returncode == 0 and "bindings" not in json.loads(rf.CONFIG_PATH.read_text()), rb6.stdout + rb6.stderr)
rf.CONFIG_PATH.unlink()

# --- Steam Deck / SteamOS ---
osr = HOME / "os-release"
osr.write_text('NAME="SteamOS"\nID=steamos\nID_LIKE=arch\n')
check("steamos: os-release ID read", rf.os_release_id(osr) == "steamos")
check("steamos: missing os-release -> ''", rf.os_release_id(HOME / "nope") == "")
saved_osr, saved_env = rf.OS_RELEASE, {k: os.environ.pop(k, None) for k in ("XDG_CURRENT_DESKTOP", "GAMESCOPE_WAYLAND_DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE")}
rf.OS_RELEASE = osr
check("steamos: detected", rf.is_steamos())
os.environ["XDG_SESSION_TYPE"] = "wayland"; os.environ["WAYLAND_DISPLAY"] = "wayland-0"
check("steamos: auto backend is x11 even on Wayland (Desktop Mode)", rf.resolve_backend("auto") == "x11")
check("steamos: explicit backend kept", rf.resolve_backend("evdev") == "evdev")
real_geteuid = rf.os.geteuid
rf.os.geteuid = lambda: 1000  # as the normal Deck user, so the root check can't answer first
try:
    check("steamos: evdev worker refused with a hint, before reading any settings",
          raises(lambda: rf.run_evdev(None, None, False)))
finally:
    rf.os.geteuid = real_geteuid
osr.write_text("ID=ubuntu\n")
check("steamos: other distro not SteamOS", not rf.is_steamos())
check("steamos: plain Wayland still picks evdev", rf.resolve_backend("auto") == "evdev")
os.environ["XDG_CURRENT_DESKTOP"] = "gamescope"
check("gamescope: detected from XDG_CURRENT_DESKTOP", rf.in_gamescope_session())
check("gamescope: auto backend is x11", rf.resolve_backend("auto") == "x11")
del os.environ["XDG_CURRENT_DESKTOP"]; os.environ["GAMESCOPE_WAYLAND_DISPLAY"] = "gamescope-0"
check("gamescope: detected from GAMESCOPE_WAYLAND_DISPLAY", rf.in_gamescope_session())
rf.OS_RELEASE = saved_osr
for k, v in saved_env.items():
    os.environ.pop(k, None)
    if v is not None:
        os.environ[k] = v
check("gamescope: not detected on a normal desktop", not rf.in_gamescope_session())

# The wrapper runs without a terminal in Gaming Mode and logs its output.
rws = cli("--create-shortcuts")
rf.CONFIG_PATH.unlink(missing_ok=True)  # behave like a first run
wtxt = rf.WRAPPER_SCRIPT.read_text() if rf.WRAPPER_SCRIPT.exists() else ""
check("wrapper: gamescope check, log-only mode and startup log", rws.returncode == 0 and "in_gamescope" in wtxt
      and rf.LOG_ONLY_ENV in wtxt and str(rf.STARTUP_LOG) in wtxt, wtxt[-400:])
fakebin = HOME / "fakebin"; fakebin.mkdir(exist_ok=True)
mkexe(fakebin / "python3", "#!/bin/sh\necho \"ran $* log-only=$REFRAGMENTED_LOG_ONLY\"\n[ -t 1 ] && echo tty || echo notty\n")
mkexe(fakebin / "x-terminal-emulator", "#!/bin/sh\necho TERMINAL-OPENED\n")
gw = subprocess.run(["bash", str(rf.WRAPPER_SCRIPT), "--sensitivity", "2"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                    env=dict(os.environ, PATH=f"{fakebin}:{os.environ['PATH']}", XDG_CURRENT_DESKTOP="gamescope"))
logtxt = rf.STARTUP_LOG.read_text() if rf.STARTUP_LOG.exists() else ""
check("wrapper: Gaming Mode first run skips the terminal, companion told to log only",
      gw.stdout == "" and "--sensitivity 2 log-only=1" in logtxt and "TERMINAL-OPENED" not in logtxt, gw.stdout + logtxt)
mkexe(fakebin / "python3", "#!/bin/sh\nexit 3\n")
gq = subprocess.run(["bash", str(rf.WRAPPER_SCRIPT)], stdin=subprocess.DEVNULL, capture_output=True,
                    env=dict(os.environ, PATH=f"{fakebin}:{os.environ['PATH']}", XDG_CURRENT_DESKTOP="gamescope"))
check("wrapper: empty startup log removed, exit status kept", gq.returncode == 3 and not rf.STARTUP_LOG.exists())
mkexe(fakebin / "python3", "#!/bin/sh\necho \"ran $*\"\n[ -t 1 ] && echo tty || echo notty\n")
gw2 = subprocess.run(["bash", str(rf.WRAPPER_SCRIPT)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                     env=dict(os.environ, PATH=f"{fakebin}:{os.environ['PATH']}", XDG_CURRENT_DESKTOP="KDE"))
check("wrapper: desktop first run still opens a terminal", "TERMINAL-OPENED" in gw2.stdout, gw2.stdout + gw2.stderr)

# python-xlib installed with --install-xlib is found and removed by --cleanup.
fake_xlib = rf.USER_LIBS / "Xlib"
(fake_xlib / "ext").mkdir(parents=True, exist_ok=True)
(fake_xlib / "__init__.py").write_text("X = XK = display = 'user-libs'\n")
(fake_xlib / "ext" / "__init__.py").write_text("xtest = 'user-libs'\n")
probe = subprocess.run([sys.executable, "-I", "-S", "-c",
                        "import importlib.util,sys; s=importlib.util.spec_from_file_location('rf', sys.argv[1]); m=importlib.util.module_from_spec(s); "
                        "sys.modules['rf']=m; s.loader.exec_module(m); print(m.import_xlib()[0])", str(SCRIPT)], capture_output=True, text=True)
check("install-xlib: import_xlib uses the user copy", probe.stdout.strip() == "user-libs", probe.stdout + probe.stderr)
check("install-xlib: listed in --help", "--install-xlib" in cli("--help").stdout)
class FakeTTY(io.StringIO):
    def isatty(self):
        return True
real_in, real_out = sys.stdin, sys.stdout
sys.stdin, sys.stdout = FakeTTY("y\n"), FakeTTY()
try:
    rf.handle_cleanup(False, HOME / "no-steam")
finally:
    out_cl, sys.stdin, sys.stdout = sys.stdout.getvalue(), real_in, real_out
check("cleanup: removes the user python-xlib and both logs", not rf.USER_LIBS.exists() and not rf.WRAPPER_LOG.exists()
      and not rf.WRAPPER_LOG.with_name("last-run.log.1").exists()
      and not rf.WRAPPER_SCRIPT.exists(), out_cl)

# --- Patch 4.9: renamed game files, runner order, Steam account, renderer hint ---
def runner_named(n):
    return rf.Runner(**{**{f: None for f in rf.Runner.__dataclass_fields__}, "name": n, "kind": "proton", "executable": HOME / "x"})
order = [r.name for r in sorted(map(runner_named, ["Proton Hotfix", "Proton - Experimental", "Proton 9.0", "GE-Proton9-27",
                                                  "Proton 10.0", "GE-Proton10-3", "System Wine", "GE-Proton10-25"]), key=rf.runner_preference)]
check("runners: ranked System Wine, GE/stable newest, Experimental, then Hotfix", order == [
      "System Wine", "GE-Proton10-25", "GE-Proton10-3", "Proton 10.0", "GE-Proton9-27", "Proton 9.0", "Proton - Experimental", "Proton Hotfix"], order)
sc = HOME / "steam-client"; (sc / "config").mkdir(parents=True, exist_ok=True)
(sc / "config/loginusers.vdf").write_text('"users"\n{\n "76561197960265729"\n {\n  "MostRecent" "0"\n  "Timestamp" "200"\n }\n'
                                         ' "76561197960265730"\n {\n  "MostRecent" "1"\n  "Timestamp" "100"\n }\n}\n')
check("steam: most recent sign-in wins over a later timestamp", rf.most_recent_steam_account(sc) == "2")
(sc / "config/loginusers.vdf").write_text('"users"\n{\n}\n')
check("steam: no sign-ins -> None", rf.most_recent_steam_account(sc) is None)
check("steam: missing loginusers.vdf -> None", rf.most_recent_steam_account(HOME / "nope") is None)
newi = HOME / "new-install"; (newi / "Data").mkdir(parents=True, exist_ok=True)
check("install: new names missing reported with both names", any("Epitaph Launcher.exe (or the older Re-Fragment Launcher.exe)" in p
      for p in rf.check_installation(HOME / "no-prefix", newi)))
(newi / "Epitaph Launcher.exe").write_text(""); (newi / "Data/Epitaph.exe").write_text("")
check("install: renamed launcher found", rf.launcher_name(newi) == "Epitaph Launcher.exe")
check("install: renamed files accepted", not any("Missing required file" in p for p in rf.check_installation(HOME / "no-prefix", newi)))
oldi = HOME / "old-install"; oldi.mkdir(exist_ok=True); (oldi / "Re-Fragment Launcher.exe").write_text("")
check("install: old launcher name still found", rf.launcher_name(oldi) == "Re-Fragment Launcher.exe")
check("install: default launcher name is the new one", rf.launcher_name(HOME / "empty") == "Epitaph Launcher.exe")
(newi / "Settings/Public").mkdir(parents=True, exist_ok=True)
for backend, hinted in (("DX12", True), ("auto", True), ("vulkan", False)):
    (newi / "Settings/Public/settings.xml").write_text(f"<settings><backend> {backend} </backend></settings>")
    check(f"renderer: {backend} {'hinted' if hinted else 'quiet'}", bool(rf.renderer_hints(newi)) == hinted)
check("renderer: no settings file -> quiet", rf.renderer_hints(oldi) == [])
(newi / "Settings/Public/settings.xml").write_text("<settings><backend>auto</backend></settings>")
check("renderer: auto quiet for Wine", rf.renderer_hints(newi, "wine") == [])
(newi / "Settings/Public/settings.xml").write_text("<settings><backend>dx12</backend></settings>")
check("renderer: dx12 hinted for Wine too", bool(rf.renderer_hints(newi, "wine")))
osr2 = HOME / "os-release-quoted"; osr2.write_text('NAME="SteamOS"\nID="steamos"\n')
wt = rf.build_wrapper_script(HOME / "c.py", [], rf.CONFIG_PATH)
fn = wt[wt.index("is_steamos() {"):]; fn = fn[:fn.index("\n}") + 2].replace("/etc/os-release", str(osr2))
check("wrapper: SteamOS check accepts quoted ID", subprocess.run(["bash", "-c", fn + "\nis_steamos"]).returncode == 0, fn)
osr2.write_text("ID=steamos-like\n")
check("wrapper: SteamOS check rejects other IDs", subprocess.run(["bash", "-c", fn + "\nis_steamos"]).returncode == 1)
osr2.write_text('ID="steamos"\n')
saved_osr = rf.OS_RELEASE; rf.OS_RELEASE = osr2
check("steamos: quoted ID detected in Python too", rf.is_steamos())
rf.OS_RELEASE = saved_osr

ub = cli("--bind", "square=none")
check("bind: 'none' survives saving and loading", "Warning" not in ub.stderr
      and rf.load_bindings(json.loads(rf.CONFIG_PATH.read_text())["bindings"])["square"] == (), ub.stdout + ub.stderr)
check("bind: empty list for a toggle still refused", rf.load_bindings({"capture": []})["capture"] == ("f8",))
cli("--reset-bindings")

# --- 4.13: run logs ---
logdir = rf.WRAPPER_LOG.parent
for f in logdir.glob("last-run.log*"):
    f.unlink()
for n in range(1, 5):
    rr = cli("--check-only", "--title", f"run{n}")
check("logs: written from a terminal run too, newest 3 kept", sorted(p.name for p in logdir.glob("last-run.log*"))
      == ["last-run.log", "last-run.log.1", "last-run.log.2"] and "run4" in rf.WRAPPER_LOG.read_text()
      and "run3" in (logdir / "last-run.log.1").read_text() and "run2" in (logdir / "last-run.log.2").read_text(),
      sorted(p.name for p in logdir.glob("last-run.log*")))
check("logs: output still shown in the terminal", "Logging to" in rr.stdout and "Checking installation" in rr.stdout)
check("logs: log holds the output", "Checking installation" in rf.WRAPPER_LOG.read_text())
check("logs: private file", (rf.WRAPPER_LOG.stat().st_mode & 0o777) == 0o600)
rq = subprocess.run([sys.executable, str(SCRIPT), "--check-only", "--non-interactive", "--title", "run5"],
                    capture_output=True, text=True, env=dict(os.environ, **{rf.LOG_ONLY_ENV: "1"}))
check("logs: log-only mode (wrapper, GUI) prints nothing", rq.stdout == "" and rq.stderr == ""
      and "run5" in rf.WRAPPER_LOG.read_text(), rq.stdout + rq.stderr)
rn = cli("--check-only", "--no-logs", "--title", "run6")
check("logs: --no-logs writes no log", "run6" not in rf.WRAPPER_LOG.read_text() and "Logging to" not in rn.stdout)
rq2 = subprocess.run([sys.executable, str(SCRIPT), "--check-only", "--non-interactive", "--no-logs"],
                     capture_output=True, text=True, env=dict(os.environ, **{rf.LOG_ONLY_ENV: "1"}))
check("logs: --no-logs without a terminal keeps nothing at all", rq2.stdout == "" and rq2.stderr == "")
check("logs: one-shot actions don't rotate logs", "run5" in rf.WRAPPER_LOG.read_text()
      and cli("--show-defaults").returncode == 0 and "run5" in rf.WRAPPER_LOG.read_text())
check("logs: --no-logs remembered and forwarded", P.parse_args(["--no-logs"]).logs is False
      and "--no-logs" in rf.forward_shortcut_args(P.parse_args(["--no-logs"])))
child = subprocess.run([sys.executable, "-c", "import importlib.util,subprocess,sys; s=importlib.util.spec_from_file_location('rf',"
                        " sys.argv[1]); m=importlib.util.module_from_spec(s); sys.modules['rf']=m; s.loader.exec_module(m);"
                        " m.start_run_log(True); out=m.child_output(); subprocess.run(['echo','child line'], stdout=out,"
                        " stderr=subprocess.STDOUT); out.close(); [p.wait() for p in m.run_log.tee_procs]; m.run_log.close()",
                        str(SCRIPT)], capture_output=True, text=True)
check("logs: Wine's output goes to the terminal and the log", "child line" in child.stdout
      and "child line" in rf.WRAPPER_LOG.read_text(), child.stdout + child.stderr)
rot = HOME / "rot.log"
for name in ("rot.log", "rot.log.1", "rot.log.2"):
    (HOME / name).write_text(name)
rf.rotate_logs(rot, 3)
check("logs: rotation drops the oldest", not rot.exists() and (HOME / "rot.log.1").read_text() == "rot.log"
      and (HOME / "rot.log.2").read_text() == "rot.log.1" and not (HOME / "rot.log.3").exists())

# --- 4.13: one shortcut at a time ---
for t in rf.SHORTCUT_TARGETS:
    rf.remove_shortcut(t, HOME / "no-steam")
ls = cli("--list-shortcuts")
check("shortcuts: listed with what they open", ls.returncode == 0 and all(t in ls.stdout for t in rf.SHORTCUT_TARGETS)
      and "settings window" in ls.stdout, ls.stdout)
nc = cli("--create-shortcut")
check("shortcuts: no target without a terminal lists the choices", nc.returncode == 2 and "game-menu" in nc.stdout
      and "choose one" in nc.stderr, nc.stdout + nc.stderr)
(HOME / "Desktop").mkdir(exist_ok=True)
gd = cli("--create-shortcut", "game-desktop", "--sensitivity", "1.7")
desk = HOME / "Desktop" / rf.DESKTOP_FILE.name
check("shortcuts: one game shortcut only", gd.returncode == 0 and desk.is_file() and not rf.DESKTOP_FILE.exists()
      and rf.WRAPPER_SCRIPT.is_file() and "1.7" in rf.WRAPPER_SCRIPT.read_text(), gd.stdout + gd.stderr)
check("shortcuts: exists shown", "game-desktop      Desktop icon  [exists]" in cli("--list-shortcuts").stdout)
gs = subprocess.run([sys.executable, str(SCRIPT),
                     "--create-shortcut", "settings-menu", "--non-interactive"], capture_output=True, text=True)
check("shortcuts: settings needs the GUI next to the companion", (gs.returncode == 0) == (SCRIPT.parent / "refragmented-gui.py").is_file(),
      gs.stdout + gs.stderr)
st = cli("--create-shortcut", "game-steam")
check("shortcuts: steam shortcut alone", st.returncode == 0 and rf.shortcut_exists("game-steam"), st.stdout + st.stderr)
rm1 = cli("--remove-shortcut", "game-desktop")
check("shortcuts: removing one keeps the wrapper while another game shortcut needs it",
      rm1.returncode == 0 and not desk.exists() and rf.WRAPPER_SCRIPT.is_file(), rm1.stdout)
rm2 = cli("--remove-shortcut", "game-steam")
check("shortcuts: the last game shortcut takes the wrapper with it", rm2.returncode == 0 and not rf.WRAPPER_SCRIPT.exists()
      and not rf.shortcut_exists("game-steam"), rm2.stdout + rm2.stderr)
check("shortcuts: unknown target refused", cli("--create-shortcut", "fridge").returncode == 2)
check("shortcuts: desktop entries", "Exec=python3 " in rf.settings_desktop_entry(HOME / "g.py", SCRIPT)
      and "Terminal=false" in rf.game_desktop_entry(rf.WRAPPER_SCRIPT, SCRIPT))

# --- 4.13: X11 and Wayland checklists ---
saved_env = {k: os.environ.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE")}
os.environ.pop("DISPLAY", None); os.environ.pop("WAYLAND_DISPLAY", None); os.environ["XDG_SESSION_TYPE"] = "x11"
bl = rf.backend_checklist("x11")
groups = {c.group for c in bl}
check("checklist: X11 and Wayland groups", groups == {"X11 / XWayland", "Wayland worker"} or
      (rf.is_steamos() and "X11 / XWayland" in groups), groups)
xl = {c.item: c for c in bl if c.group == "X11 / XWayland"}
check("checklist: no DISPLAY is a warning, not a failure", xl["DISPLAY"].status == "warn")
wl = {c.item: c for c in bl if c.group == "Wayland worker"}
check("checklist: Wayland parts only listed when X11 is in use", all(c.status in ("ok", "missing", "info") for c in wl.values()),
      {k: c.status for k, c in wl.items()})
bl2 = rf.backend_checklist("evdev")
wl2 = {c.item: c for c in bl2 if c.group == "Wayland worker"}
check("checklist: missing worker is a problem when it is the backend",
      rf.is_steamos() or wl2["Worker installed"].status in ("error", "ok"), wl2.get("Worker installed"))
check("checklist: --check-files prints the groups", all(g + ":" in cli("--check-files").stdout for g in rf.CHECK_GROUPS))
for k, v in saved_env.items():
    os.environ.pop(k, None)
    if v is not None:
        os.environ[k] = v

# --- 4.12: --check-files, --save-only, --cleanup --yes, --game-camera-speed off (used by the GUI) ---
if rf.CONFIG_PATH.exists():
    rf.CONFIG_PATH.unlink()
fake_wine = mkexe(HOME / "bin/wine")
(wpf / "system.reg").write_text('WINE REGISTRY Version 2\n\n[Software\\\\Microsoft\\\\NET Framework Setup\\\\NDP\\\\v4\\\\Full] 1700000000\n"Release"=dword:00081008\n')
check(".NET 4.8: read from the prefix's registry", rf.has_dotnet48(wpf) and rf.dotnet48_release(wpf) == 0x81008)
cf = cli("--check-files", "--runner", str(fake_wine), "--wine-prefix", str(wpf))
check("check-files: good install passes", cf.returncode == 0 and "[OK  ] Game launcher" in cf.stdout
      and "[OK  ] Wine prefix" in cf.stdout and "0 problem(s)" in cf.stdout, cf.stdout + cf.stderr)
check("check-files: changes nothing", not rf.CONFIG_PATH.exists())
cf2 = cli("--check-files", "--runner", str(fake_wine), "--wine-prefix", str(HOME / "empty"))
check("check-files: missing game fails with status 1", cf2.returncode == 1 and "[FAIL] Game launcher" in cf2.stdout
      and "[FAIL] Wine prefix" in cf2.stdout, cf2.stdout + cf2.stderr)
checks = {c.item: c for c in rf.file_report(wpf, wpf / rf.GAME_SUBDIR, rf.runner_from_path(fake_wine, None))}
check("check-files: reports every area", {"Saved settings", "Runner", "Wine prefix", "Game launcher", "Game program",
      "Launcher wrapper", "Game shortcut: app menu", "Game shortcut: steam library", "Settings shortcut: desktop icon",
      "python-xlib", "Worker script", "Worker installed", "python3-evdev", "/dev/uinput", "Service account"}
      <= set(checks), sorted(checks))
rf.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
rf.CONFIG_PATH.write_text('{"version": 2, "sensitivity": "fast", "scroll_step": 2.0}')
os.chmod(rf.CONFIG_PATH, 0o600)
checks = {c.item: c for c in rf.file_report(wpf, wpf / rf.GAME_SUBDIR, None)}
check("check-files: invalid saved values are warned", checks["Saved settings"].status == "warn"
      and "sensitivity" in checks["Saved settings"].detail, checks["Saved settings"])
check("check-files: missing runner is an error", checks["Runner"].status == "error")
rf.CONFIG_PATH.write_text("{broken")
check("check-files: unreadable config is an error",
      {c.item: c for c in rf.file_report(wpf, wpf / rf.GAME_SUBDIR, None)}["Saved settings"].status == "error")
rf.CONFIG_PATH.unlink()
stale = HOME / "stale-wrapper.sh"; stale.write_text("COMPANION=/nowhere/refragmented-linux.py\n"); stale.chmod(0o755)
check("check-files: wrapper target read", rf.wrapper_companion(stale) == Path("/nowhere/refragmented-linux.py"))
saved_wrapper = rf.WRAPPER_SCRIPT; rf.WRAPPER_SCRIPT = stale
check("check-files: stale wrapper reported", {c.item: c for c in rf.file_report(wpf, wpf / rf.GAME_SUBDIR, None)}
      ["Launcher wrapper"].status == "error")
rf.WRAPPER_SCRIPT = saved_wrapper

# --- 4.17: every problem comes with a fix ---
osr = HOME / "os-release"
for text, want in (('ID=ubuntu\nID_LIKE=debian\n', "debian"), ('ID="fedora"\n', "fedora"), ("ID=cachyos\nID_LIKE=arch\n", "arch"),
                   ('ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n', "suse"), ("ID=gentoo\n", None)):
    osr.write_text(text)
    check(f"fixes: distribution family {want}", rf.distro_family(osr) == want, rf.distro_family(osr))
real_family = rf.distro_family
rf.distro_family = lambda path=None: "fedora"
check("fixes: install command for the family", rf.install_command("tk") == "sudo dnf install python3-tkinter")
rf.distro_family = lambda path=None: None
check("fixes: unknown family names every package", "python3-evdev" in rf.install_command("evdev")
      and "python-evdev" in rf.install_command("evdev"))
rf.distro_family = real_family
check("fixes: exact companion command", rf.companion_command("--reinstall-worker") == f"python3 {rf.shlex.quote(str(SCRIPT))} --reinstall-worker")
check("fixes: saved binding problems found without printing", rf.saved_binding_problems({"triangle": ["q"], "square": ["r"], "nope": ["r"]})
      == [("triangle", "'q' is reserved by the game's keymap and can't be bound"), ("nope", "unknown action 'nope' (choose from "
          + ", ".join(rf.ACTIONS) + ")")], rf.saved_binding_problems({"triangle": ["q"], "square": ["r"], "nope": ["r"]}))
logf = HOME / "fake-run.log"
logf.write_text("Logging...\nX11 backend active.\nerror: Cannot connect to X11: refused\n")
check("fixes: last run error found", rf.last_run_problem(logf) == "error: Cannot connect to X11: refused")
logf.write_text("Traceback (most recent call last):\n  File \"x\", line 1\nValueError: boom\n")
check("fixes: last run traceback found", rf.last_run_problem(logf) == "ValueError: boom", rf.last_run_problem(logf))
logf.write_text("all fine\n")
check("fixes: clean log has no problem", rf.last_run_problem(logf) is None)
de = HOME / "x.desktop"; de.write_text('[Desktop Entry]\nExec="/no where/wrapper.sh" --x\n')
check("fixes: desktop entry target read", rf.desktop_entry_target(de) == Path("/no where/wrapper.sh"), rf.desktop_entry_target(de))
oldw = HOME / "old-worker.sh"; oldw.write_text("WORKER_VERSION = '4.11'\n")
check("fixes: worker script version read", rf.script_worker_version(oldw) == "4.11")

# file_report: problems carry a fix, and a runnable one where no root is needed
rf.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
rf.CONFIG_PATH.write_text(json.dumps({"version": 2, "bindings": {"triangle": ["q"]}, "logs": False}))
os.chmod(rf.CONFIG_PATH, 0o644)
rf.WRAPPER_LOG.parent.mkdir(parents=True, exist_ok=True)
rf.WRAPPER_LOG.write_text("error: something broke\n")
rf.STARTUP_LOG.write_text("python3: can't open file\n")
menu = rf.shortcut_file("game-menu"); menu.parent.mkdir(parents=True, exist_ok=True)
menu.write_text(f'[Desktop Entry]\nExec="{HOME}/gone/wrapper.sh"\n')
had_wrapper = rf.WRAPPER_SCRIPT.exists()
if had_wrapper:
    rf.WRAPPER_SCRIPT.rename(HOME / "wrapper.keep")
rep = rf.file_report(wpf, wpf / rf.GAME_SUBDIR, rf.runner_from_path(fake_wine, None))
by = {c.item: c for c in rep}
check("fixes: config readable by others -> chmod 600 (runnable)", by["Settings privacy"].status == "warn"
      and by["Settings privacy"].run == ("chmod", "600", str(rf.CONFIG_PATH)), by.get("Settings privacy"))
check("fixes: reserved saved binding -> --reset-bindings ACTION (runnable)", by["Binding: triangle"].status == "warn"
      and by["Binding: triangle"].run[-2:] == ("--reset-bindings", "triangle"), by.get("Binding: triangle"))
check("fixes: logs off -> tip to turn them on", by["Run logs"].status == "info" and "--logs" in by["Run logs"].fix)
check("fixes: last run error reported with the log", by["Last run"].status == "warn" and "something broke" in by["Last run"].detail
      and str(rf.WRAPPER_LOG) in by["Last run"].fix, by.get("Last run"))
check("fixes: startup errors reported", by["Startup errors"].status == "warn" and "can't open" in by["Startup errors"].detail)
check("fixes: game shortcut without its wrapper is an error with a runnable fix", by["Launcher wrapper"].status == "error"
      and by["Launcher wrapper"].run[-2:] == ("--create-shortcut", "game-menu"), by.get("Launcher wrapper"))
check("fixes: shortcut pointing at a missing script is an error", by["Game shortcut: app menu"].status == "error"
      and "--create-shortcut game-menu" in by["Game shortcut: app menu"].fix, by.get("Game shortcut: app menu"))
check("fixes: every problem has a fix", all(c.fix for c in rep if c.status in rf.PROBLEM_STATUSES),
      [c for c in rep if c.status in rf.PROBLEM_STATUSES and not c.fix])
check("fixes: root-only fixes are never run without a terminal",
      all(c.terminal for c in rep if c.run and c.run[0] == "sudo"))
fixes = rf.suggested_fixes(rep)
check("fixes: suggested fixes are unique and in order", len(fixes) == len(set(fixes)) and fixes and fixes[0] == by["Settings privacy"].fix, fixes)
buf = io.StringIO(); real_out = sys.stdout; sys.stdout = buf
try:
    rf.print_check_report(rep)
finally:
    sys.stdout = real_out
check("fixes: report prints Fix lines and the numbered list", "Fix: chmod 600" in buf.getvalue()
      and "Suggested fixes, in order:" in buf.getvalue() and "  1. chmod 600" in buf.getvalue(), buf.getvalue()[-600:])
menu.unlink(); rf.STARTUP_LOG.unlink(); rf.WRAPPER_LOG.unlink(); rf.CONFIG_PATH.unlink()
if had_wrapper:
    (HOME / "wrapper.keep").rename(rf.WRAPPER_SCRIPT)
lst = rf.backend_checklist("evdev")
check("fixes: worker parts point at the installer once", len({c.fix for c in lst if c.item in ("Service account", "udev rule",
      "uinput at boot") and c.status == "error"}) <= 1)

so = cli("--save-only", "--sensitivity", "2.5", "--camera-feel", "stick", "--game-camera-speed", "1.4",
         "--wine-prefix", str(wpf))
saved = json.loads(rf.CONFIG_PATH.read_text()) if rf.CONFIG_PATH.exists() else {}
check("save-only: saves the given options and exits", so.returncode == 0 and saved.get("sensitivity") == 2.5
      and saved.get("camera_feel") == "stick" and saved.get("game_camera_speed") == 1.4
      and saved.get("wine_prefix") == str(wpf) and "scroll_step" not in saved and "Checking" not in so.stdout,
      so.stdout + so.stderr + str(saved))
check("save-only: config is private", (rf.CONFIG_PATH.stat().st_mode & 0o777) == 0o600)
so2 = cli("--save-only", "--game-camera-speed", "off")
saved = json.loads(rf.CONFIG_PATH.read_text())
check("save-only: game camera speed off removes it", so2.returncode == 0 and "game_camera_speed" not in saved
      and saved.get("sensitivity") == 2.5, so2.stdout + so2.stderr + str(saved))
check("game speed: off parses", P.parse_args(["--game-camera-speed", "OFF"]).game_camera_speed == rf.GAME_SPEED_OFF)
check("game speed: off means unset in settings",
      rf.merge_settings(P.parse_args(["--game-camera-speed", "off"]), {"game_camera_speed": 2.0}).game_camera_speed is None)
check("game speed: off forwarded to shortcuts", "off" in rf.forward_shortcut_args(P.parse_args(["--game-camera-speed", "off"])))
so3 = cli("--save-only")
check("save-only: nothing given says so", so3.returncode == 0 and "Nothing to save" in so3.stdout, so3.stdout)
check("save-only: exclusive with other actions", cli("--save-only", "--check-files").returncode == 2)
check("update_saved_settings: None removes a key", rf.update_saved_settings({"sensitivity": None})
      and "sensitivity" not in json.loads(rf.CONFIG_PATH.read_text()))
check("yes: only with --cleanup", cli("--yes").returncode == 2)

(HOME / "Desktop").mkdir(exist_ok=True)
gui_copy = HOME / "gui-copy"; gui_copy.mkdir(exist_ok=True)
shutil.copy(SCRIPT, gui_copy / "refragmented-linux.py")
shutil.copy(SCRIPT.parent / "wayland-worker.sh", gui_copy / "wayland-worker.sh")
(gui_copy / "refragmented-gui.py").write_text("# stand-in\n")
sc = subprocess.run([sys.executable, str(gui_copy / "refragmented-linux.py"), "--create-shortcuts", "--non-interactive"],
                    capture_output=True, text=True, stdin=subprocess.DEVNULL)
sd = rf.SETTINGS_DESKTOP_FILE
check("shortcuts: settings menu entry made when the GUI is present", sc.returncode == 0 and sd.is_file()
      and "refragmented-gui.py" in sd.read_text() and "Exec=python3 " in sd.read_text(), sc.stdout + sc.stderr)
rf.save_probe({"controller": {}, "keys": {"r": ""}})
rf.PROBE_LAUNCH_LOG.parent.mkdir(parents=True, exist_ok=True); rf.PROBE_LAUNCH_LOG.write_text("x\n")
cy = cli("--cleanup", "--yes")
check("cleanup: reports that nothing is left behind", "Nothing of the toolkit is left behind" in cy.stdout, cy.stdout[-800:])
check("cleanup --yes: removes key probe results and the probe's launch log, and the config folder",
      not rf.PROBE_PATH.exists() and not rf.PROBE_LAUNCH_LOG.exists() and not rf.CONFIG_DIR.exists(), cy.stdout)
check("cleanup --yes: runs without a terminal", cy.returncode == 0 and "Cleanup complete" in cy.stdout
      and not rf.CONFIG_PATH.exists() and not sd.exists() and not rf.WRAPPER_SCRIPT.exists(), cy.stdout + cy.stderr)

# --- key probe (--probe-keys) ---
pk, ps = rf.probe_candidates(rf.DEFAULT_BINDINGS)
check("probe: known game keys are never probed", not set(pk) & rf.RESERVED_KEYS and "w" not in pk and "x" not in pk)
check("probe: helper bindings are skipped", {"tab", "space", "f8", "f9"} <= set(ps) and not set(ps) & set(pk))
check("probe: likely keys first, escape and shift included", pk[0] == "r" and "escape" in pk and "shift_l" in pk)
check("probe: every key has a keysym", all(rf.probe_keysym(k) for k in pk))
pd = {"controller": {"r1": "Opens map.", "start": "menu", "select": ""}, "keys": {"e": "opens  map", "g": "", "t": "Menu"}}
check("probe: matching ignores case, spacing and dots", rf.probe_matches(pd) == {"r1": ["e"], "start": ["t"]},
      str(rf.probe_matches(pd)))
ppath = HOME / "probe.json"
rf.save_probe(pd, ppath)
check("probe: results saved privately and reloaded", rf.load_probe(ppath) == pd and (ppath.stat().st_mode & 0o777) == 0o600)
ppath.write_text("[1, 2]")
check("probe: a damaged file starts over", rf.load_probe(ppath) == {"controller": {}, "keys": {}})
pr = cli("--probe-keys", "results")
check("probe: results with nothing recorded", pr.returncode == 0 and "nothing recorded" in pr.stdout, pr.stdout + pr.stderr)
pa = cli("--probe-keys")
check("probe: ask mode needs a terminal", pa.returncode == 2 and "terminal" in pa.stderr, pa.stdout + pa.stderr)
check("probe: exclusive with other actions", cli("--probe-keys", "--check-files").returncode == 2)
fake_in = io.StringIO("opens map\n" + "\n" * 7 + "\nopens map\nq\n")
old_in, old_out = sys.stdin, sys.stdout
sys.stdin, sys.stdout = fake_in, io.StringIO()
try:
    pdata = {"controller": {}, "keys": {}}
    rf.probe_ask(pdata, ["q", "e", "r"], ppath)
    rf.print_probe_results(pdata, ppath)
    asked = sys.stdout.getvalue()
finally:
    sys.stdin, sys.stdout = old_in, old_out
check("probe: ask records buttons and keys, q stops and saves", rf.load_probe(ppath) == {
    "controller": {"r1": "opens map", **{b: "" for b in rf.PROBE_BUTTONS[1:]}}, "keys": {"q": "", "e": "opens map"}}
    and "same as key: e" in asked, asked + str(rf.load_probe(ppath)))
rf.save_probe(pdata)
check("probe: reset removes the results", cli("--probe-keys", "reset").returncode == 0 and not rf.PROBE_PATH.exists())

# Probe start gate: offers to start the game, then waits for Enter once the game runs.
started_games = []
real_running, real_start = rf.game_is_running, rf.probe_start_game
running = iter([False, False, True])
rf.game_is_running = lambda: next(running)
rf.probe_start_game = lambda: started_games.append(1)
old_in, old_out = sys.stdin, sys.stdout
sys.stdin, sys.stdout = io.StringIO("y\n\n\n"), io.StringIO()
try:
    ready = rf.probe_wait_until_ready()
    gate_out = sys.stdout.getvalue()
    sys.stdin = io.StringIO("q\n")
    rf.game_is_running = lambda: True
    quit_gate = rf.probe_wait_until_ready()
finally:
    sys.stdin, sys.stdout = old_in, old_out
    rf.game_is_running, rf.probe_start_game = real_running, real_start
check("probe: offers to start the game and waits until it runs", ready and started_games == [1]
      and "isn't running yet" in gate_out, gate_out)
check("probe: q at the start gate quits", quit_gate is False)

# --- Wayland worker startup timeout and shutdown (stand-in workers: small Python programs) ---
def fake_worker(body):
    return subprocess.Popen([sys.executable, "-c", "import sys, time\n" + body], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
def start_output(proc, lines=None):
    out = rf.WorkerOutput(proc, (lines.append if lines is not None else (lambda _t: None)))
    out.start()
    return out
wk = fake_worker("print('REFRAGMENTED_WORKER_STARTED', flush=True); print('REFRAGMENTED_INPUT_READY', flush=True); time.sleep(30)")
wo = start_output(wk)
check("worker startup: ready worker passes", rf.wait_for_worker(wk, wo, True, 5, 5) is None)
rf.stop_worker(wk, grace=1)
check("worker startup: stop_worker ends it", wk.poll() is not None)
wk = fake_worker("print('REFRAGMENTED_WORKER_STARTED', flush=True); time.sleep(60)")
wo = start_output(wk); t0 = time.monotonic()
hung = rf.wait_for_worker(wk, wo, False, 5, 0.8)
check("worker startup: a worker that starts but never gets ready times out (also after a password)",
      hung and "within 0.8 s" in hung and time.monotonic() - t0 < 3, hung)
rf.stop_worker(wk, grace=1); check("worker startup: the hung worker is cleaned up", wk.poll() is not None)
wk = fake_worker("time.sleep(60)")
wo = start_output(wk); t0 = time.monotonic()
silent = rf.wait_for_worker(wk, wo, True, 0.8, 5)
check("worker startup: passwordless sudo that never starts the worker times out", silent and "sudo" in silent
      and time.monotonic() - t0 < 3, silent)
rf.stop_worker(wk, grace=1)
wk = fake_worker("import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('REFRAGMENTED_WORKER_STARTED', flush=True); time.sleep(60)")
wo = start_output(wk); wo.started.wait(3)
rf.stop_worker(wk, grace=0.5)
check("worker startup: a worker ignoring SIGTERM is killed", wk.poll() is not None)
wk = fake_worker("print('No module named evdev', flush=True); sys.exit(1)")
wo = start_output(wk)
check("worker startup: an exiting worker is reported at once", rf.wait_for_worker(wk, wo, False, 5, 5) == "exited during startup")
wk = fake_worker("time.sleep(0.5); print('REFRAGMENTED_INPUT_READY', flush=True); time.sleep(30)")
wo = start_output(wk)
check("worker startup: an older worker without the start line still works (password mode is not timed)",
      rf.wait_for_worker(wk, wo, False, 0.1, 0.1) is None)
rf.stop_worker(wk, grace=1)

# Scroll speed changed in game right before exiting: the output thread is joined, and the in-game
# value wins over --scroll-step under the config lock.
rf.CONFIG_PATH.unlink(missing_ok=True)
rf.scroll_step_changed_in_game = False
lines = []
wk = fake_worker("print('REFRAGMENTED_WORKER_STARTED'); print('REFRAGMENTED_INPUT_READY'); print('REFRAGMENTED_SCROLL_STEP=2.5', flush=True)")
def scroll_line(text):
    time.sleep(0.3)  # a slow disk: the save is still running when the worker has exited
    if text.startswith(rf.WORKER_SCROLL_STEP_PREFIX):
        rf.save_scroll_step(float(text[len(rf.WORKER_SCROLL_STEP_PREFIX):]))
wo = rf.WorkerOutput(wk, scroll_line); wo.start()
wk.wait(5)
wo.join(3)
rf.remember_settings({"scroll_step": 1.0, "sensitivity": 2.0})
saved_now = json.loads(rf.CONFIG_PATH.read_text())
check("shutdown: a scroll speed reported just before exit is kept, with the remembered settings",
      saved_now.get("scroll_step") == 2.5 and saved_now.get("sensitivity") == 2.0, saved_now)
rf.scroll_step_changed_in_game = False
# Many writers at once (threads and another process): no update is lost.
rf.CONFIG_PATH.unlink(missing_ok=True)
def writer(n):
    for i in range(15):
        rf.update_saved_settings({"title": f"t{n}-{i}", f"k{n}_{i}": i})
others = subprocess.Popen([sys.executable, "-I", "-c",
    "import importlib.util,sys; s=importlib.util.spec_from_file_location('rf2', sys.argv[1]); m=importlib.util.module_from_spec(s); "
    "sys.modules['rf2']=m; s.loader.exec_module(m)\nfor i in range(15): m.update_saved_settings({f'p_{i}': i})", str(SCRIPT)],
    env=dict(os.environ))
threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
[t.start() for t in threads]; [t.join() for t in threads]; others.wait(30)
final = json.loads(rf.CONFIG_PATH.read_text())
check("config lock: concurrent updates from threads and another process are all kept",
      all(f"k{n}_{i}" in final for n in range(4) for i in range(15)) and all(f"p_{i}" in final for i in range(15)),
      sorted(final)[:10])
rf.CONFIG_PATH.unlink(missing_ok=True)

# 4.15 review follow-ups
rf.CONFIG_PATH.unlink(missing_ok=True)
with __import__("contextlib").suppress(OSError):
    rf.CONFIG_DIR.rmdir()
rf.remember_settings({})
check("remember: nothing to remember creates no config folder", not rf.CONFIG_DIR.exists())
real_inner = rf._innermost_pid
rf._innermost_pid = lambda pid: {111: 7}.get(pid)
wp = rf.game_window_pids({111, 222})
check("window PIDs: host PIDs and PIDs inside a namespace are kept apart (4.18)",
      wp.host == {111, 222} and wp.inner == {7: {111}}, wp)
rf._innermost_pid = lambda pid: 7
rf._window_pid_cache = (frozenset(), rf.GamePids(frozenset(), {}))
wp = rf.game_window_pids({111, 222})
check("window PIDs: one local PID can stand for several host PIDs", wp.inner == {7: {111, 222}}, wp)
rf._innermost_pid = real_inner
wp = rf.game_window_pids({os.getpid()})
check("window PIDs: own PID namespace adds nothing", wp.host == {os.getpid()} and not wp.inner, wp)
check("WM_CLASS: an exact game client name is the game; a substring isn't",
      rf.wm_class_is_game(("epitaph.exe", "wine")) and not rf.wm_class_is_game(("not-epitaph.exe.bak", "wine"))
      and not rf.wm_class_is_game(()))
check("WM_CLASS: Proton's steam_app_<id> counts too (4.20); other classes don't",
      rf.wm_class_is_game(("steam_app_0", "steam_app_0")) and rf.wm_class_is_game(("steam_app_refragmented",))
      and not rf.wm_class_is_game(("steam_app_",)) and not rf.wm_class_is_game(("firefox", "Firefox"))
      and not rf.wm_class_is_game(("xsteam_app_1",)))
for bad in ("g", "space", "kp5", "capslock", "alt_r", "1"):
    try:
        rf.parse_binding_inputs("capture", bad); refused = False
    except rf.BindingError as exc:
        refused = "typing" in str(exc) or "reserved" in str(exc) or "unknown" in str(exc)
    check(f"toggles: capture can't be the typing key '{bad}' (4.20)", refused)
check("toggles: F3-F11 and navigation keys are fine", rf.parse_binding_inputs("capture", "f10,home")
      == ("f10", "home") and rf.parse_binding_inputs("scroll_mode", "pagedown") == ("pagedown",))
check("toggles: every allowed key exists and none is reserved",
      rf.TOGGLE_KEYS <= set(rf.INPUTS) and not rf.TOGGLE_KEYS & rf.RESERVED_KEYS)
helptext = subprocess.run(["sh", str(SCRIPT.parent / "wayland-worker.sh"), "--help"], capture_output=True, text=True).stdout
check("remove-passwordless: the worker script and the companion offer it (4.21)",
      "--remove-passwordless" in helptext and rf.build_parser().parse_args(["--remove-passwordless"]).remove_passwordless
      and "do_remove_passwordless" in (SCRIPT.parent / "wayland-worker.sh").read_text())
check("install-xlib: exact versions with hashes, wheels only",
      [p for p, _ in rf.XLIB_PINS] == ["python-xlib==0.33", "six==1.17.0"]
      and all(len(h) == 64 for _, h in rf.XLIB_PINS) and "--require-hashes" in SCRIPT.read_text()
      and '"--only-binary", ":all:"' in SCRIPT.read_text())
check("WM_CLASS: another .exe contradicts the game, a plain or empty class doesn't",
      rf.wm_class_contradicts_game(("notepad.exe", "wine")) and not rf.wm_class_contradicts_game(("epitaph.exe", "wine"))
      and not rf.wm_class_contradicts_game(("x", "y")) and not rf.wm_class_contradicts_game(()))

# 4.19: gamescope's X input focus is trusted only when gamescope is the whole session (Gaming Mode).
# Inside a gamescope window on a desktop it can't show whether that window is in front.
saved_env = {k: os.environ.get(k) for k in ("XDG_CURRENT_DESKTOP", "GAMESCOPE_WAYLAND_DISPLAY")}
os.environ["GAMESCOPE_WAYLAND_DISPLAY"] = "gamescope-0"
os.environ["XDG_CURRENT_DESKTOP"] = "gamescope"
check("gamescope: Gaming Mode is a trusted session, not nested", rf.gamescope_is_desktop() and not rf.in_nested_gamescope())
os.environ["XDG_CURRENT_DESKTOP"] = "KDE"
check("gamescope: a gamescope window on a desktop is nested and not trusted (fail closed)",
      rf.in_nested_gamescope() and not rf.gamescope_is_desktop())
del os.environ["GAMESCOPE_WAYLAND_DISPLAY"]
check("gamescope: a plain desktop is neither", not rf.in_nested_gamescope() and not rf.gamescope_is_desktop())
for k, v in saved_env.items():
    if v is None:
        os.environ.pop(k, None)
    else:
        os.environ[k] = v
check("Wayland backend: focus is never checked inside a nested gamescope", "if game_pids and not nested:" in
      SCRIPT.read_text() and "trust_input_focus = gamescope_is_desktop()" in SCRIPT.read_text())

# 4.18 strict focus, with a stand-in display: no _NET_ACTIVE_WINDOW means no verified focus.
class FakeRoot:
    def __init__(s, prop): s.prop = prop
    def get_full_property(s, atom, kind): return s.prop
class FakeDisp:
    def __init__(s, prop): s.root = FakeRoot(prop)
    def screen(s): return type("S", (), {"root": s.root})()
    def intern_atom(s, name): return 1
real_focused, real_is_game = rf.focused_game_window, rf.is_game_window
rf.focused_game_window = lambda disp, pids, title: "game-window"
no_ewmh = FakeDisp(None)
check("strict focus: without _NET_ACTIVE_WINDOW nothing is focused, and it says why",
      rf.check_game_focus(no_ewmh, {1}, None, strict=True) == (None, False))
check("loose focus: without _NET_ACTIVE_WINDOW the X input focus is used",
      rf.check_game_focus(no_ewmh, {1}, None) == ("game-window", True))
check("strict focus: X11 sessions and gamescope still trust the X input focus",
      rf.check_game_focus(no_ewmh, {1}, None, trust_input_focus=True, strict=True) == ("game-window", True))
active_none = FakeDisp(type("P", (), {"value": [0]})())
check("strict focus: no active window means not focused (verifiable)",
      rf.check_game_focus(active_none, {1}, None, strict=True) == (None, True))
active_game = FakeDisp(type("P", (), {"value": [42]})())
active_game.create_resource_object = lambda kind, wid: ("win", wid)
rf.is_game_window = lambda disp, win, pids, title: win == ("win", 42)
check("strict focus: the active window verified as the game is focused",
      rf.check_game_focus(active_game, {1}, None, strict=True) == ("game-window", True))
rf.is_game_window = lambda disp, win, pids, title: False
check("strict focus: an active window that can't be verified as the game is not focused",
      rf.check_game_focus(active_game, {1}, None, strict=True) == (None, True))
rf.focused_game_window, rf.is_game_window = real_focused, real_is_game
check("strict focus: the warning explains why exclusive capture is off", "_NET_ACTIVE_WINDOW" in rf.UNVERIFIED_FOCUS_WARNING
      and "Mouse look" in rf.UNVERIFIED_FOCUS_WARNING)


# --- 4.23: overlay key, texswap switches, plugin packages, updates, .NET 4.8, first run, bindings off ---
import hashlib as _hl, zipfile as _zf
check("overlay key: names and codes", rf.parse_overlay_key("F10") == 0x79 and rf.parse_overlay_key("0x2D") == 0x2D
      and rf.parse_overlay_key("45") == 45 and rf.parse_overlay_key("insert") == 0x2D)
for bad in ("F7", "F8", "F9", "0x76", "0x77", "0x78", "118", "0x01", "0x02", "0", "0x100", "Nope"):
    check(f"overlay key: refuses {bad}", raises(lambda: rf.parse_overlay_key(bad), ValueError))
check("overlay key: --chaosgate-keys lists no F7-F9", all(c not in rf.OVERLAY_KEYS_BLOCKED for c in rf.OVERLAY_KEYS.values()))
cg_home = HOME / "cg423"; cg_home.mkdir()
rf.set_overlay_ini(cg_home, "overlay", "toggle_key", "F10")
ini = (cg_home / "overlay.ini").read_text()
check("overlay ini: toggle_key stored as a code", "0x79" in ini, ini)
for word, want in (("on", "1"), ("off", "0"), ("true", "1"), ("no", "0")):
    rf.set_overlay_ini(cg_home, "texswap", "log", word)
    txt = (cg_home / "overlay.ini").read_text()
    default = rf.OVERLAY_INI_OPTIONS[("texswap", "log")][0]
    check(f"overlay ini: texswap.log {word} -> {want}", (f"log={want}" in txt.replace(" ", "")) or want == default, txt)
check("overlay ini: texswap.log refuses 2", raises(lambda: rf.set_overlay_ini(cg_home, "texswap", "log", "2"), ValueError))

def mkzip(path, files):
    with _zf.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path
pj = lambda pid: json.dumps({"InternalName": pid, "Name": pid, "Version": "1.0.0", "Assembly": f"{pid}.dll", "ApiLevel": 18})
avail = HOME / "cg-avail"; avail.mkdir()
top = mkzip(HOME / "top.zip", {"plugin.json": pj("TopOne"), "TopOne.dll": b"x"})
r = rf.install_plugin_package(top, avail)
check("plugin package: plugin.json at the top", [n for n, _ in r.installed] and not r.core_files, r)
dll = b"MZ fake"
sums = f"{_hl.sha256(dll).hexdigest()}  plugins-available/A/A.dll\n{_hl.sha256(dll).hexdigest()}  plugins-available/B/B.dll\n"
multi = mkzip(HOME / "multi.zip", {"Rel/SHA256SUMS.txt": sums, "Rel/plugins-available/A/plugin.json": pj("A"),
                                   "Rel/plugins-available/A/A.dll": dll, "Rel/plugins-available/B/plugin.json": pj("B"), "Rel/plugins-available/B/B.dll": dll,
                                   "Rel/overlay/ChaosGate.Overlay.dll": b"core"})
r = rf.install_plugin_package(multi, avail)
check("plugin package: release layout installs every plugin", len(r.installed) == 2, r)
check("plugin package: SHA256SUMS checked", r.checked_sums)
check("plugin package: ChaosGate core files skipped", r.core_files and not any("overlay" in str(p) for _, p in r.installed), r)
bad = mkzip(HOME / "bad.zip", {"SHA256SUMS": "0" * 64 + "  plugins-available/C/C.dll\n",
                               "plugins-available/C/plugin.json": pj("C"), "plugins-available/C/C.dll": b"evil"})
check("plugin package: wrong SHA256SUMS installs nothing", raises(lambda: rf.install_plugin_package(bad, avail), (ValueError, rf.ToolError))
      and not (avail / "C").exists())
slip = mkzip(HOME / "slip.zip", {"plugin.json": pj("S"), "S.dll": b"x", "../escape.dll": b"x"})
check("plugin package: paths leaving the folder refused", raises(lambda: rf.install_plugin_package(slip, avail), (ValueError, rf.ToolError))
      and not (HOME / "escape.dll").exists())
none = mkzip(HOME / "none.zip", {"src/Main.cs": "class X {}"})
check("plugin package: a source zip is refused", raises(lambda: rf.install_plugin_package(none, avail), (ValueError, rf.ToolError)))

check("update: version compare", rf.is_newer("4.24", "4.23") and rf.is_newer("4.23.1", "4.23") and not rf.is_newer("4.23", "4.23")
      and not rf.is_newer("4.22-chaosgate.1", "4.23") and rf.is_newer("4.23-xero.1", "4.23"))
repo = "AzureDoom/ReFragmented-Linux-Companion"
good_url = f"https://github.com/{repo}/releases/download/v4.24/ReFragmented-Companion-4.24-x86_64.AppImage"
def api(assets, tag="v4.24"):
    return lambda url, limit, dest=None, accept="*/*": json.dumps({"tag_name": tag, "assets": assets}).encode()
asset = {"name": "ReFragmented-Companion-4.24-x86_64.AppImage", "browser_download_url": good_url, "size": 10,
         "digest": "sha256:" + "ab" * 32}
info = rf.latest_update(repo, api([asset]))
check("update: finds the AppImage and its digest", info and info.version == "4.24" and info.sha256 == "ab" * 32, info)
check("update: ignores files from elsewhere", rf.latest_update(repo, api([dict(asset, browser_download_url=
      "https://github.com/someone/else/releases/download/v4.24/x-x86_64.AppImage")])) is None)
check("update: ignores odd tags", rf.latest_update(repo, api([asset], tag="v4.24; rm -rf /")) is None)
image = HOME / "Companion.AppImage"; image.write_bytes(b"\x7fELF old")
payload = b"\x7fELF new build"
def serve(data):
    def fetch(url, limit, dest=None, accept="*/*"):
        Path(dest).write_bytes(data); return b""
    return fetch
wrong = rf.UpdateInfo("4.24", good_url, 0, "00" * 32, asset["name"])
check("update: digest mismatch changes nothing", raises(lambda: rf.apply_update(wrong, image, serve(payload)))
      and image.read_bytes() == b"\x7fELF old" and not list(HOME.glob(".Companion.AppImage.update")))
check("update: no digest, no install", raises(lambda: rf.apply_update(rf.UpdateInfo("4.24", good_url, 0, "", "x"), image, serve(payload))))
notelf = b"#!/bin/sh\necho hi\n"
check("update: refuses a file that isn't an AppImage", raises(lambda: rf.apply_update(
      rf.UpdateInfo("4.24", good_url, 0, _hl.sha256(notelf).hexdigest(), "x"), image, serve(notelf))) and image.read_bytes() == b"\x7fELF old")
ok = rf.UpdateInfo("4.24", good_url, 0, _hl.sha256(payload).hexdigest(), asset["name"])
rf.apply_update(ok, image, serve(payload))
check("update: good file replaces the AppImage, executable", image.read_bytes() == payload and os.access(image, os.X_OK))
check("update: repo names validated", raises(lambda: rf.update_repo_of(dataclasses.replace(rf.merge_settings(P.parse_args([]), {}), update_repo="../x"))))
check("update: not an AppImage, no automatic update", rf.appimage_path() is None)

pfx = HOME / "dn-pfx"; pfx.mkdir()
(pfx / "system.reg").write_text('[Software\\\\Microsoft\\\\NET Framework Setup\\\\NDP\\\\v4\\\\Full] 1\n"Release"=dword:00070000\n')
check(".NET 4.8: an older 4.x isn't enough", not rf.has_dotnet48(pfx), rf.dotnet48_release(pfx))
(pfx / "system.reg").write_text('[Software\\\\Microsoft\\\\NET Framework Setup\\\\NDP\\\\v4\\\\Full] 1\n"Release"=dword:00081008\n')
check(".NET 4.8: 528392 found", rf.has_dotnet48(pfx), rf.dotnet48_release(pfx))
prot_dir = HOME / "Proton-X"; (prot_dir / "files/bin").mkdir(parents=True)
mkexe(prot_dir / "proton"); mkexe(prot_dir / "files/bin/wine"); mkexe(prot_dir / "files/bin/wineserver")
pr = rf.Runner("Proton-X", "proton", prot_dir / "proton", None)
cmd, env = rf.dotnet48_command(pr, pfx, ("system", ["/usr/bin/winetricks"]))
check(".NET 4.8: Proton uses its own wine and wineserver", cmd[-2:] == ["-q", "dotnet48"] and env["WINE"].endswith("files/bin/wine")
      and env.get("WINESERVER", "").endswith("files/bin/wineserver") and env["WINEPREFIX"] == str(pfx), (cmd, env.get("WINE")))
fcmd, _ = rf.dotnet48_command(pr, pfx, ("flatpak", ["flatpak", "run"]))
check(".NET 4.8: Flatpak protontricks gets only the runner (read-only) and the prefix",
      any(a.endswith(":ro") and "Proton-X" in a for a in fcmd) and fcmd[-2:] == ["-q", "dotnet48"]
      and not any("LD_LIBRARY_PATH" in a for a in fcmd), fcmd)
wcmd, wenv = rf.dotnet48_command(rf.Runner("System Wine", "wine", Path("/usr/bin/wine")), pfx, ("system", ["winetricks"]))
check(".NET 4.8: system Wine", wenv["WINE"] == "/usr/bin/wine" and wcmd[0] == "winetricks")

steps = rf.first_run_steps(rf.merge_settings(P.parse_args([]), {}), pr, pfx, pfx / "drive_c/Games/Re-Fragmented")
keys = [k for k, *_ in steps]
check("first run: steps in order", keys[:4] == ["runner", "prefix", "game", "dotnet48"] and keys[-1] == "saved", keys)
check("first run: done steps marked", dict((k, d) for k, _w, d, _a in steps)["dotnet48"] is True)
check("first run: every open step can run or says what to do", all(d or a or k in ("runner", "game") for k, _w, d, a in steps))
s_off = dataclasses.replace(rf.merge_settings(P.parse_args([]), {}), x11_input=False)
check("bindings: X11 off, Wayland on", not rf.input_enabled(s_off, "x11") and rf.input_enabled(s_off, "evdev"))
a = P.parse_args(["--no-wayland-input", "--no-x11-input"])
check("bindings: CLI flags", a.wayland_input is False and a.x11_input is False)

# AppImage: commands and the launcher wrapper pass --cli, or the AppImage would open the settings window.
_img = HOME / "RF.AppImage"; _img.write_bytes(b"\x7fELF")
_wr = rf.build_wrapper_script(rf.companion_path(), [], rf.CONFIG_PATH, _img)
check("appimage: the wrapper starts the companion (--cli), never the settings window",
      '"$COMPANION" --cli' in _wr and 'python3 "$COMPANION"' not in _wr)
_real_ai = rf.appimage_path
rf.appimage_path = lambda: _img
check("appimage: commands the window runs pass --cli", rf.self_argv("--check-only") == (str(_img), "--cli", "--check-only")
      and rf.self_argv() == (str(_img), "--cli") and "--cli" in rf.companion_command("--install-dotnet48"))
# Old (4.23) wrappers that start an AppImage with no options are repaired when an AppImage runs.
rf.WRAPPER_SCRIPT.parent.mkdir(parents=True, exist_ok=True)
_old = rf.build_wrapper_script(rf.companion_path(), ["--sensitivity", "2"], rf.CONFIG_PATH, HOME / "Old-4.23.AppImage")
_old = _old.replace('"$COMPANION" --cli', '"$COMPANION"')
rf.WRAPPER_SCRIPT.write_text(_old)
_fixed = rf.refresh_appimage_shortcuts()
_new = rf.WRAPPER_SCRIPT.read_text()
check("appimage: an old wrapper is repaired for this AppImage, keeping its options",
      rf.WRAPPER_SCRIPT in _fixed and '"$COMPANION" --cli' in _new and f"COMPANION={_img}" in _new
      and "--sensitivity 2" in _new, _new[:300])
check("appimage: a current wrapper is left alone", rf.refresh_appimage_shortcuts() == [])
rf.WRAPPER_SCRIPT.write_text(rf.build_wrapper_script(rf.companion_path(), [], rf.CONFIG_PATH))
check("appimage: a wrapper for the plain scripts is left alone", rf.refresh_appimage_shortcuts() == [])
rf.WRAPPER_SCRIPT.unlink()
rf.appimage_path = _real_ai
check("appimage: nothing to repair outside an AppImage", rf.refresh_appimage_shortcuts() == [])

# Cleanup leftovers: whatever stays is listed with how to remove it.
(rf.CONFIG_DIR).mkdir(parents=True, exist_ok=True); (rf.CONFIG_DIR / "notes.txt").write_text("mine")
left = rf.cleanup_leftovers(HOME / "no-steam")
check("cleanup: a folder that still holds files is listed with a fix", any("notes.txt" in what and fix.startswith("rm -r")
      for what, fix in left), left)
(rf.CONFIG_DIR / "notes.txt").unlink(); rf.CONFIG_DIR.rmdir()

# The worker missing at launch on Wayland: switch Mouse Look on, install, start without once, or keep it off.
_ws = rf.merge_settings(P.parse_args([]), {})
_real = (rf.prompt_choice, rf.mod_input_state, rf.run_worker_script, rf.is_file)
_labels = {}
def _pick(word):
    def choose(_title, items):
        _labels["items"] = items
        return next(i for i, t in enumerate(items) if word in t)
    return choose
rf.mod_input_state = lambda *_a: "missing"
rf.prompt_choice = _pick("this time only")
check("worker missing: start without it once", rf.wayland_worker_missing(_ws, HOME, True) == "once"
      and not any("Mouse Look" in t for t in _labels["items"]))
rf.prompt_choice = _pick("keep it off")
check("worker missing: keep it off saves wayland_input off", rf.wayland_worker_missing(_ws, HOME, True) == "off"
      and rf.load_saved_config().get("wayland_input") is False)
rf.update_saved_setting("wayland_input", None)
check("worker missing: --no-input-once is accepted and not remembered", P.parse_args(["--no-input-once"]).no_input_once
      and "no_input_once" not in rf.REMEMBERED_OPTIONS)
check("worker missing: without a terminal it says how to start without it",
      raises(lambda: rf.wayland_worker_missing(_ws, HOME, False)))
rf.mod_input_state = lambda *_a: "off"
_wsc = dataclasses.replace(_ws, launch_with="chaosgate")
rf.prompt_choice = _pick("Cancel")
check("worker missing: Mouse Look switched off is offered first",
      raises(lambda: rf.wayland_worker_missing(_wsc, HOME, True)) and "Mouse Look" in _labels["items"][0])
rf.prompt_choice, rf.mod_input_state, rf.run_worker_script, rf.is_file = _real
print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
