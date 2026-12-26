#!/usr/bin/env python3
"""Tests for the game-settings part of refragmented-linux.py (--game-settings, --set-game-setting,
--game-status).

Covers reading and editing the game's settings.xml: every option's checks, combined choices such as
Window mode, nested groups such as notification_routing, keeping layout and line endings, the backup,
broken files, the file checker's report, the client version and server check (against a local
port), and the command line. Nothing here needs Wine, the network,
the game or root.

Everything runs inside a throwaway home folder, like the other test scripts.
"""
import argparse, hashlib, importlib.util, json, os, socket, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                             epilog="Output: one PASS/FAIL line per check, then the failure count. "
                                    "Exit status 0 when everything passes, 1 otherwise.\n\n"
                                    "example:\n  python3 tests/test_game_settings.py")
ap.add_argument("script", nargs="?", default=str(HERE.parent / "refragmented-linux.py"),
                help="path to refragmented-linux.py (default: the one next to the tests folder)")
ARGS = ap.parse_args()

if not str(Path.home()).startswith(tempfile.gettempdir()):
    env = dict(os.environ, HOME=tempfile.mkdtemp(prefix="rf-gs-test-home-"))
    env.pop("XDG_CONFIG_HOME", None)
    env.pop("XDG_DATA_HOME", None)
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


def raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False


def cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60)


# The game's own template (Windows line endings), and a file the game appended to on one line.
TEMPLATE = ('<?xml version="1.0" encoding="utf-8"?>\r\n<!-- Player preferences. Connection profiles are stored '
            'separately in connection.xml. -->\r\n<settings>\r\n  <resolution>960x720</resolution>\r\n'
            '  <fullscreen>false</fullscreen>\r\n  <fps_cap>60</fps_cap>\r\n  <hud_scale>0.50</hud_scale>\r\n'
            '  <aspect_mode>original</aspect_mode>\r\n  <backend>vulkan</backend>\r\n'
            '  <camera_rotation_sensitivity>1.0</camera_rotation_sensitivity>\r\n</settings>\r\n')
APPENDED = ('<?xml version="1.0" encoding="utf-8"?>\n<settings>\n  <resolution>3440x1440</resolution>\n'
            '  <fullscreen>true</fullscreen>\n<display_mode>borderless</display_mode><image_filter>fxaa</image_filter>'
            '<notification_routing><breakables>true</breakables><chests>false</chests></notification_routing>'
            '<chat_log_x>12.5</chat_log_x><brand_new_option>true</brand_new_option><mystery>abc</mystery></settings>')

# --- settings.xml: reading ---
v = rf.parse_game_settings(TEMPLATE)
check("xml: reads values", v["fps_cap"] == "60" and v["hud_scale"] == "0.50" and v["backend"] == "vulkan")
v2 = rf.parse_game_settings(APPENDED)
check("xml: nested groups as parent/child", v2["notification_routing/breakables"] == "true"
      and v2["notification_routing/chests"] == "false" and "notification_routing" not in v2)
for bad, why in (("<settings><a>1</settings>", "unclosed"), ("<other/>", "root"), ("", "empty"),
                 ('<!DOCTYPE x [<!ENTITY a "b">]><settings/>', "doctype"), ("x" * (1024 * 1024 + 1), "size")):
    check(f"xml: refuses {why}", raises(lambda: rf.parse_game_settings(bad)))
opts = rf.game_options_for(v2)
other = {o.key for o in opts if o.page == "Other"}
check("xml: unknown keys go to Other, the game's own keys never", other == {"brand_new_option", "mystery"}, other)
check("xml: unknown true/false is a toggle", next(o for o in opts if o.key == "brand_new_option").kind == "bool")
check("options: every key once", len({o.key for o in rf.GAME_OPTIONS}) == len(rf.GAME_OPTIONS))
check("options: every page known", {o.page for o in rf.GAME_OPTIONS} <= set(rf.GAME_SETTING_PAGES))
check("options: every default passes its own check", all(
    rf.normalize_game_value(o, o.default) == o.default for o in rf.GAME_OPTIONS), [
    o.key for o in rf.GAME_OPTIONS if rf.normalize_game_value(o, o.default) != o.default])
check("options: the client's validated keys are covered", {
    "resolution", "graphics", "aspect_mode", "backend", "render_scale", "hud_render_scale", "hud_scale",
    "chat_log_opacity", "chat_log_visible_lines", "chat_log_scale", "chat_log_font_size", "bgm_volume", "se_volume",
    "camera_rotation_sensitivity", "fps_cap", "actor_draw_distance", "actor_shadow_distance"}
      <= set(rf.GAME_OPTION_BY_KEY))

# --- settings.xml: checking values ---
O = rf.GAME_OPTION_BY_KEY
check("value: bool words", rf.normalize_game_value(O["vsync"], "On") == "true"
      and rf.normalize_game_value(O["vsync"], "0") == "false")
check("value: bool refuses junk", raises(lambda: rf.normalize_game_value(O["vsync"], "maybe")))
check("value: choice by value or label", rf.normalize_game_value(O["aspect_mode"], "widescreen") == "widescreen"
      and rf.normalize_game_value(O["aspect_mode"], "Stretched") == "stretch")
check("value: choice refuses others", raises(lambda: rf.normalize_game_value(O["backend"], "metal")))
check("value: resolution", rf.normalize_game_value(O["resolution"], " 3440 x 1440 ") == "3440x1440")
check("value: resolution refuses junk", all(raises(lambda b=b: rf.normalize_game_value(O["resolution"], b))
                                            for b in ("big", "10x10", "99999x1080", "1920x")))
check("value: colour from #hex or a number", rf.normalize_game_value(O["chat_log_party_color"], "#73B9FF") == "7584255"
      and rf.normalize_game_value(O["chat_log_party_color"], "255") == "255")
check("value: colour range", raises(lambda: rf.normalize_game_value(O["chat_log_party_color"], "#1000000")))
check("value: int range (the game's 1-8)", raises(lambda: rf.normalize_game_value(O["render_scale"], "9"))
      and rf.normalize_game_value(O["render_scale"], "8") == "8")
check("value: int refuses fractions", raises(lambda: rf.normalize_game_value(O["fps_cap"], "60.5")))
check("value: number range (camera 0.25-3.0)", raises(lambda: rf.normalize_game_value(
    O["camera_rotation_sensitivity"], "3.5")) and rf.normalize_game_value(O["camera_rotation_sensitivity"], "1.5") == "1.5")
check("value: whole floats keep .0", rf.normalize_game_value(O["bgm_volume"], "1") == "1.0"
      and rf.normalize_game_value(O["hud_scale"], "0.50") == "0.5")
check("value: nan and inf refused", all(raises(lambda b=b: rf.normalize_game_value(O["se_volume"], b))
                                        for b in ("nan", "inf", "-inf")))

# --- settings.xml: changes ---
ch = rf.game_setting_changes(v, {"display_mode": "Borderless windowed", "aspect_mode": "widescreen", "fps_cap": "60"})
check("changes: Window mode writes display_mode and fullscreen, unchanged values left out",
      ch == {"display_mode": "borderless", "fullscreen": "true", "aspect_mode": "widescreen"}, ch)
check("changes: 'default' resets", rf.game_setting_changes(v, {"backend": "default"}) == {"backend": "auto"})
check("changes: CRT preset", rf.game_setting_changes({}, {"crt": "CRT Royale (High)"})
      == {"crt": "false", "shader_preset": "crt-royale"})
try:
    rf.game_setting_changes(v, {"aspect_mod": "x"})
    msg = ""
except ValueError as exc:
    msg = str(exc)
check("changes: unknown key refused with a suggestion", "did you mean aspect_mode" in msg, msg)
check("changes: the game's own keys refused", raises(lambda: rf.game_setting_changes(v2, {"chat_log_x": "1"})))
check("current: combined choice read back", rf.current_game_value(O["display_mode"], v2)
      == "display_mode=borderless;fullscreen=true" and rf.current_game_value(O["display_mode"], {})
      == O["display_mode"].default)
check("current: FXAA as stored", rf.current_game_value(O["image_filter"], v2) == "fxaa")

# --- settings.xml: editing in place ---
new = rf.edit_game_settings_text(TEMPLATE, {"fps_cap": "144", "notification_routing/chests": "true",
                                            "aspect_mode": "a<b"})
check("edit: line endings and comment kept", "\r\n" in new and "\n" not in new.replace("\r\n", "")
      and "<!-- Player preferences" in new)
check("edit: values replaced, text escaped", "<fps_cap>144</fps_cap>" in new and "<aspect_mode>a&lt;b</aspect_mode>" in new)
check("edit: missing group created at the end, one per line",
      new.endswith("  <notification_routing><chests>true</chests></notification_routing>\r\n</settings>\r\n"), new[-120:])
check("edit: reads back", rf.parse_game_settings(new)["aspect_mode"] == "a<b"
      and rf.parse_game_settings(new)["notification_routing/chests"] == "true")
new2 = rf.edit_game_settings_text(APPENDED, {"notification_routing/chests": "true", "notification_routing/party": "true",
                                             "vsync": "false"})
check("edit: nested value changed in place, added inside its group",
      "<chests>true</chests><party>true</party></notification_routing>" in new2 and "<vsync>false</vsync></settings>" in new2,
      new2)
check("edit: self-closing elements", rf.parse_game_settings(rf.edit_game_settings_text(
    "<settings><vsync/></settings>", {"vsync": "true"}))["vsync"] == "true")
check("edit: untouched parts identical", rf.edit_game_settings_text(TEMPLATE, {}) == TEMPLATE)

# --- settings.xml: writing the file ---
install = HOME / "pfx/drive_c/Games/Re-Fragmented"
sx = install / "Settings/Public/settings.xml"
sx.parent.mkdir(parents=True)
sx.write_bytes(TEMPLATE.encode())
count, message = rf.write_game_settings(install, {"aspect_mode": "widescreen", "invert_camera_x": "false"})
backup = sx.with_name("settings.xml.refragmented-orig.bak")
check("write: changed and backed up", count == 2 and backup.read_bytes() == TEMPLATE.encode()
      and rf.read_game_settings(install).values["aspect_mode"] == "widescreen", message)
rf.write_game_settings(install, {"fps_cap": "90"})
check("write: the backup keeps the original", backup.read_bytes() == TEMPLATE.encode())
check("write: nothing to change", rf.write_game_settings(install, {"fps_cap": "90"})[0] == 0)
check("write: bad value changes nothing", raises(lambda: rf.write_game_settings(install, {"fps_cap": "5000"}))
      and rf.read_game_settings(install).values["fps_cap"] == "90")
broken = HOME / "broken/Settings/Public/settings.xml"
broken.parent.mkdir(parents=True)
broken.write_text("<settings><fps_cap>60</settings>")
check("write: a broken file is never rewritten", raises(lambda: rf.write_game_settings(HOME / "broken", {"fps_cap": "30"}))
      and broken.read_text() == "<settings><fps_cap>60</settings>")
check("read: missing file says so", "not created yet" in rf.read_game_settings(HOME / "nowhere").problem)

# --- command line: game settings ---
pre = ["--wine-prefix", str(HOME / "pfx"), "--runner", "wine"]
(HOME / "bin").mkdir(exist_ok=True)
fake_wine = HOME / "bin/wine"
fake_wine.write_text("#!/bin/sh\nexit 0\n")
fake_wine.chmod(0o755)
pre = ["--wine-prefix", str(HOME / "pfx"), "--runner", str(fake_wine)]
out = cli("--game-settings", *pre)
check("cli: --game-settings lists every page in use", out.returncode == 0 and all(
    f"\n{p}:" in out.stdout for p in ("Display", "Graphics", "Chat", "Sound", "Advanced")), out.stdout + out.stderr)
check("cli: --game-settings shows changed values with their defaults",
      "Widescreen (16:9)   (default Original (4:3 with bars))" in out.stdout, out.stdout)
out = cli("--set-game-setting", "hud_scale=0.75", "--set-game-setting", "notification_routing/party=true", *pre)
vals = rf.read_game_settings(install).values
check("cli: --set-game-setting (repeatable)", out.returncode == 0 and vals["hud_scale"] == "0.75"
      and vals["notification_routing/party"] == "true", out.stdout + out.stderr)
out = cli("--set-game-setting", "hud_scale=3", *pre)
check("cli: a bad value is an error", out.returncode == 2 and "refuses" in out.stderr, out.stderr)
check("cli: KEY=VALUE required", cli("--set-game-setting", "hud_scale", *pre).returncode == 2)
check("cli: --set-game-setting saves nothing to config.json", not rf.CONFIG_PATH.exists() or
      "hud_scale" not in rf.CONFIG_PATH.read_text())

# --- the file checker ---
sx.write_bytes(TEMPLATE.replace("<fps_cap>60</fps_cap>", "<fps_cap>9999</fps_cap>").encode())
rows = {c.item: c for c in rf.file_report(HOME / "pfx", install, None) if c.group == "Game"}
check("checks: a value the game refuses is an error with its fix", rows["Game setting"].status == "error"
      and "fps_cap=default" in rows["Game setting"].fix, rows.get("Game setting"))
sx.write_bytes(b"<settings><fps_cap>60</settings>")
rows = {c.item: c for c in rf.file_report(HOME / "pfx", install, None) if c.group == "Game"}
check("checks: an unreadable settings file is an error", rows["Game settings"].status == "error")

# --- client version and server ---
def version_blob(version: str) -> bytes:
    key = "FileVersion".encode("utf-16-le") + b"\0\0"
    return b"MZ" + b"\0" * 100 + key + b"\0\0" + version.encode("utf-16-le") + b"\0\0" + b"rest"


check("pe: FileVersion read", rf.pe_file_version(version_blob("v0.1.825a")) == "v0.1.825a")
check("pe: none", rf.pe_file_version(b"MZ nothing here") == "")
exe = install / "Data/Epitaph.exe"
exe.parent.mkdir(parents=True, exist_ok=True)
blob = version_blob("v0.1.825a")
exe.write_bytes(blob)
server = socket.socket()
server.bind(("127.0.0.1", 0))
server.listen(5)
port = server.getsockname()[1]
lj = install / "Data/launcher.json"
lj.write_text(json.dumps({"public_client": "Data\\Epitaph.exe", "public_version": "v0.1.825a",
                          "public_sha256": hashlib.sha256(blob).hexdigest(), "public_endpoint": f"127.0.0.1:{port}"}))
info = rf.client_info(install)
check("client: current", info.state == "current" and info.version == "v0.1.825a" and info.client == exe, info)
exe.write_bytes(version_blob("v0.1.830a"))
check("client: changed", rf.client_info(install).state == "changed")
(install / "Data/.grunty-public").mkdir()
(install / "Data/.grunty-public/transaction.json").write_text("{}")
check("client: update pending", rf.client_info(install).state == "update-pending")
(install / "Data/.grunty-public/transaction.json").unlink()
lj.write_text(json.dumps({"public_client": "..\\..\\evil.exe"}))
check("client: a path leaving the game folder isn't followed", rf.client_info(install).state == "unknown")
lj.write_text(json.dumps({"public_client": "Data/Epitaph.exe"}))
(install / "Settings/connection.xml").write_text(f"<connection><public><server_address>127.0.0.1:{port}"
                                                 "</server_address></public></connection>")
check("client: server from connection.xml when launcher.json has none",
      rf.client_info(install).endpoint == f"127.0.0.1:{port}")
real_max = rf.CLIENT_MAX_BYTES
rf.CLIENT_MAX_BYTES = 10
check("client: an oversized client isn't read whole (4.20)", "larger than" in rf.client_info(install).problem)
rf.CLIENT_MAX_BYTES = real_max
check("server: reachable", rf.probe_server(f"127.0.0.1:{port}") is True)
check("server: ipv6 form parsed", rf.split_endpoint(f"[::1]:{port}") == ("::1", port))
closed = socket.socket()
closed.bind(("127.0.0.1", 0))
closed_port = closed.getsockname()[1]
closed.close()
check("server: closed port", rf.probe_server(f"127.0.0.1:{closed_port}", timeout=1) is False)
check("server: unusable addresses", all(rf.probe_server(e) is None for e in ("", "host", "host:0", "host:99999", ":80")))
out = cli("--game-status", *pre)
check("cli: --game-status", out.returncode == 0 and "v0.1.830a" in out.stdout and "Server: reachable" in out.stdout,
      out.stdout + out.stderr)
check("cli: --game-status never prints the server address", str(port) not in out.stdout and "127.0.0.1" not in out.stdout)
server.close()
lj.write_text(json.dumps({"public_client": "Data/Epitaph.exe", "public_version": "v0.1.825a",
                          "public_sha256": hashlib.sha256(blob).hexdigest()}))
rows = {c.item: c for c in rf.file_report(HOME / "pfx", install, None) if c.group == "Game"}
check("checks: a changed client is a warning", rows["Game version"].status == "warn", rows.get("Game version"))

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
