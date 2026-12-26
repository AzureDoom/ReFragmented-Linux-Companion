#!/usr/bin/env python3
"""Tests for the game-settings, client/server and ChaosGate parts of refragmented-linux.py.

Covers reading and editing the game's settings.xml (every option's checks, combined choices such as
Window mode, nested groups such as notification_routing, keeping layout and line endings, the backup),
the client version check (launcher.json, the exe's version resource, SHA-256), the server probe (a
local socket stands in for the server), and ChaosGate: finding it, its data folder, its game folder,
plugins and plugins.json, third-party lists, overlay.ini, plugin and texture-pack zips (with hostile
zips), installing ChaosGate from a zip and from a fake GitHub answer, the .NET runtime installer with
a fake download, the checks, and launching through ChaosGate. Nothing here needs Wine, the network,
the game or root.

Everything runs inside a throwaway home folder, like the other test scripts.
"""
import argparse, hashlib, importlib.util, json, os, shutil, socket, stat, subprocess, sys, tempfile, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                             epilog="Output: one PASS/FAIL line per check, then the failure count. "
                                    "Exit status 0 when everything passes, 1 otherwise.\n\n"
                                    "example:\n  python3 tests/test_chaosgate.py")
ap.add_argument("script", nargs="?", default=str(HERE.parent / "refragmented-linux.py"),
                help="path to refragmented-linux.py (default: the one next to the tests folder)")
ARGS = ap.parse_args()

if not str(Path.home()).startswith(tempfile.gettempdir()):
    env = dict(os.environ, HOME=tempfile.mkdtemp(prefix="rf-gate-test-home-"))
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

# --- ChaosGate: finding it ---
prefix = HOME / "pfx"
gate = prefix / "drive_c/ChaosGate"
check("gate: none yet", rf.find_chaosgate(prefix) is None)
gate.mkdir(parents=True)
(gate / "ChaosGate.exe").write_bytes(version_blob("0.8.36"))
check("gate: found in the prefix", rf.find_chaosgate(prefix) == gate and rf.chaosgate_version(gate) == "0.8.36")
check("gate: a saved folder without it is None", rf.find_chaosgate(prefix, HOME / "elsewhere") is None)
home = rf.chaosgate_home(gate, prefix)
check("gate: portable data folder", home == gate / "data")
check("gate: windows paths", rf.windows_path(prefix, install) == "C:\\Games\\Re-Fragmented"
      and rf.windows_path(prefix, HOME / "x y") == "Z:" + str(HOME / "x y").replace("/", "\\"))
home.mkdir()
(home / "launcher.json").write_text(json.dumps({"OverlayEnabled": True, "installRoot": ""}))
check("gate: game folder set when empty, keeping other keys and the key's case",
      rf.set_chaosgate_install_root(home, "C:\\Games\\Re-Fragmented")
      and json.loads((home / "launcher.json").read_text()) == {"OverlayEnabled": True,
                                                               "installRoot": "C:\\Games\\Re-Fragmented"})
check("gate: a set game folder isn't replaced without force", not rf.set_chaosgate_install_root(home, "D:\\x"))
check("gate: force replaces it", rf.set_chaosgate_install_root(home, "D:\\x", force=True)
      and rf.chaosgate_install_root(home) == "D:\\x")
rf.set_chaosgate_install_root(home, "C:\\Games\\Re-Fragmented", force=True)
(home / "bad.json").write_text("{nope")
check("gate: unreadable JSON is never overwritten", raises(lambda: rf._read_json_object(home / "bad.json")))
(home / "lenient.json").write_text('{\n  // comment\n  "A": [1, 2,],\n}')
check("gate: comments and trailing commas read like .NET does", rf._read_json_object(home / "lenient.json") == {"A": [1, 2]})

# --- ChaosGate: plugins ---
def plugin_dir(root: Path, name: str, **extra) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "plugin.json").write_text(json.dumps({"InternalName": name, "Name": name + " plugin", "Version": "1.0.0",
                                               "Assembly": name + ".dll", "ApiLevel": 20, **extra}))
    (d / (name + ".dll")).write_bytes(b"MZ")
    return d


plugin_dir(home / "plugins", "ItemIcons", Clients=["v0.1.825a"])
plugin_dir(home / "plugins", "ThirdOne")
plugin_dir(gate / "plugins-available", "LocalPack")
plugin_dir(gate / "plugins-available", "ItemIcons")  # also installed: listed once
(home / "plugin-origins-third-party").mkdir()
(home / "plugin-origins-third-party/ThirdOne.json").write_text(json.dumps(
    {"InternalName": "ThirdOne", "RepoUrl": "https://example.org/repo.json"}))
(home / "plugins.json").write_text(json.dumps({"enabled": ["itemicons"], "ultrawide": [], "HotReload": False}))
plugins = {p.name: p for p in rf.list_chaosgate_plugins(gate, home)}
check("plugins: installed and waiting ones, each once", sorted(plugins) == ["ItemIcons", "LocalPack", "ThirdOne"])
check("plugins: enabled read case-insensitively", plugins["ItemIcons"].enabled and not plugins["ThirdOne"].enabled)
check("plugins: third-party source", plugins["ThirdOne"].source == "third-party: example.org")
check("plugins: local folder is unverified", not plugins["LocalPack"].installed and "unverified" in plugins["LocalPack"].source)
check("plugins: clients read", plugins["ItemIcons"].clients == ("v0.1.825a",))
check("plugins: switch on", rf.set_chaosgate_plugin_enabled(home, "ThirdOne", True)
      and json.loads((home / "plugins.json").read_text())["enabled"] == ["itemicons", "ThirdOne"])
state = json.loads((home / "plugins.json").read_text())
check("plugins: other keys kept, no second Enabled key", state["HotReload"] is False and "Enabled" not in state)
check("plugins: switch off (any case)", rf.set_chaosgate_plugin_enabled(home, "itemICONS", False)
      and json.loads((home / "plugins.json").read_text())["enabled"] == ["ThirdOne"])
check("plugins: nothing to do", not rf.set_chaosgate_plugin_enabled(home, "ThirdOne", True))
check("plugins: only installed ones", raises(lambda: rf.set_chaosgate_plugin_enabled(home, "LocalPack", True)))
(home / "plugins/Broken").mkdir()
check("plugins: a folder without plugin.json shows its problem",
      "missing" in {p.name: p for p in rf.list_chaosgate_plugins(gate, home)}["Broken"].problem)

# Mouse Look & Buttons does the input in game: the helper stays off only while it is installed and on, via ChaosGate.
from types import SimpleNamespace
via_gate = SimpleNamespace(launch_with="chaosgate", chaosgate_dir=gate)
check("mod input: not installed", not rf.mod_input_on(via_gate, prefix))
plugin_dir(home / "plugins", "MouseLook")
check("mod input: installed but off", not rf.mod_input_on(via_gate, prefix))
rf.set_chaosgate_plugin_enabled(home, "MouseLook", True)
check("mod input: installed and on", rf.mod_input_on(via_gate, prefix))
check("mod input: not when the game starts without ChaosGate",
      not rf.mod_input_on(SimpleNamespace(launch_with="official", chaosgate_dir=gate), prefix))
check("mod input: listed with Xero's mods", rf.xero_mod("mouselook").display == "Mouse Look & Buttons")
check("mod input: states", rf.mod_input_state(prefix, "chaosgate", gate) == "on"
      and rf.mod_input_state(prefix, "official", gate) == "official"
      and rf.mod_input_state(prefix / "nowhere", "chaosgate", prefix / "nowhere") == "no-chaosgate")
mouse = lambda: {p.name.lower(): p for p in rf.list_chaosgate_plugins(gate, home)}.get("mouselook")
real_worker = rf.is_wayland_worker_installed
rf.is_wayland_worker_installed = lambda: False
rows = rf.mod_input_rows(prefix, home, "chaosgate", mouse())
check("mod input check: on, the companion's input off", [r[0] for r in rows] == ["ok"] and "input control" in rows[0][2])
rf.is_wayland_worker_installed = lambda: True
rows = rf.mod_input_rows(prefix, home, "chaosgate", mouse())
check("mod input check: an installed worker is offered for removal",
      rows[-1][:2] == ("warn", rf.MOD_INPUT_WORKER_ITEM) and "--uninstall-worker" in rows[-1][3])
rf.is_wayland_worker_installed = lambda: False
rows = rf.mod_input_rows(prefix, home, "official", mouse())
check("mod input check: on but not loaded with the official launcher", rows[0][0] == "warn" and "--launch-with" in rows[0][3])
check("mod input: the X11 and Wayland checks need nothing with it",
      all(c.status != "error" for c in rf.backend_checklist("evdev", by_mod=True))
      and any("neither" in c.detail for c in rf.backend_checklist("evdev", by_mod=True)))
# The input setup commands say why they aren't needed, unless --helper-input.
real_resolve = rf.resolve_paths_quietly
rf.resolve_paths_quietly = lambda _a: (via_gate, None, prefix, prefix)
check("mod input: --reinstall-worker refused while it does the input",
      rf.mod_input_refuses(SimpleNamespace(helper_input=False), "--reinstall-worker"))
check("mod input: ...but not with --helper-input", not rf.mod_input_refuses(SimpleNamespace(helper_input=True), "--x"))
rf.resolve_paths_quietly = real_resolve
rf.set_chaosgate_plugin_enabled(home, "MouseLook", False)
rows = rf.mod_input_rows(prefix, home, "chaosgate", mouse())
check("mod input check: installed but off is recommended", rows[0][0] == "info" and "Insert, Installed" in rows[0][3])
shutil.rmtree(home / "plugins/MouseLook")
rows = rf.mod_input_rows(prefix, home, "chaosgate", mouse())
check("mod input check: not installed recommends Xero's repo.json",
      "recommended" in rows[0][2] and rf.MOD_INPUT_LIST in rows[0][3] and "--chaosgate-add-repo" in rows[0][3]
      and rf.MOD_INPUT_LIST == "https://raw.githubusercontent.com/XeroOmega/ChaosGateMods-repo/main/repo.json")
rf.add_chaosgate_repo(home, rf.MOD_INPUT_LIST)
rows = rf.mod_input_rows(prefix, home, "chaosgate", mouse())
check("mod input check: with the list added, install it in game", "All plugins" in rows[0][3]
      and "--chaosgate-add-repo" not in rows[0][3])
rf.remove_chaosgate_repo(home, rf.MOD_INPUT_LIST)
rf.is_wayland_worker_installed = real_worker
notes = home / "notices-test.json"
check("notices: unseen at first", not rf.notice_seen("mod-input", notes))
rf.mark_notice_seen("mod-input", notes)
check("notices: seen once marked, others not", rf.notice_seen("mod-input", notes) and not rf.notice_seen("x", notes))

# ChaosGate's official list: what the in-game plugin manager offers before anything is installed.
listed = lambda name, **extra: {"InternalName": name, "Name": name + " (list)", "Version": "2.0.0", "ApiLevel": 21,
                                "Author": "ChaosGate", "Description": "from the list", **extra}
(home / "plugin-list.json").write_text(json.dumps({"Format": 1, "List": {"Serial": 1}, "Plugins": [
    listed("ItemIcons"), listed("AreaMap"), listed("LocalPack"), listed("../evil"), "junk", listed("AreaMap")]}))
(home / "plugin-list-testing.json").write_text(json.dumps({"Format": 1, "Plugins": [listed("TestOnly")]}))
plugins = {p.name: p for p in rf.list_chaosgate_plugins(gate, home)}
check("list: official plugins shown once, installed and local copies win",
      "AreaMap" in plugins and plugins["AreaMap"].listed and not plugins["AreaMap"].installed
      and plugins["ItemIcons"].installed and not plugins["ItemIcons"].listed
      and not plugins["LocalPack"].listed and "../evil" not in plugins)
check("list: offered in game, not installed", plugins["AreaMap"].source == "ChaosGate list (install in game)"
      and not plugins["AreaMap"].enabled and plugins["AreaMap"].version == "2.0.0")
check("list: testing list only with testing versions on", "TestOnly" not in plugins)
state = json.loads((home / "plugins.json").read_text())
(home / "plugins.json").write_text(json.dumps({**state, "Testing": True}))
check("list: testing list read when on", "TestOnly" in {p.name for p in rf.list_chaosgate_plugins(gate, home)})
(home / "plugins.json").write_text(json.dumps(state))
order = [p.name for p in rf.list_chaosgate_plugins(gate, home)]
check("list: installed first, list-only last", order.index("ItemIcons") < order.index("LocalPack") < order.index("AreaMap"))
check("list: can't be switched on before it's installed",
      raises(lambda: rf.set_chaosgate_plugin_enabled(home, "AreaMap", True)))
(home / "plugin-list.json").write_text("{broken")
check("list: unreadable list is skipped", "AreaMap" not in {p.name for p in rf.list_chaosgate_plugins(gate, home)})
(home / "plugin-list.json").unlink()
(home / "plugin-list-testing.json").unlink()

# --- ChaosGate: third-party lists ---
good = "https://raw.githubusercontent.com/someone/plugins/main/repo.json"
check("repos: https list accepted", rf.normalize_repo_url(good) == good)
for bad, why in (("http://example.org/r.json", "https"), ("https://example.org:8443/r.json", "port"),
                 ("https://user@example.org/r.json", "user"), ("https://example.org./r.json", "dot"),
                 ("https://github.com/dotChaosGate/plugins", "ChaosGate"),
                 ("https://raw.githubusercontent.com/DOTCHAOSGATE/x/main/r.json", "ChaosGate"),
                 ("https://dotchaosgate.github.io/x.json", "ChaosGate"), ("", "Not a valid"),
                 ("https://raw.githubusercontent.com/%64otChaosGate/x", "ChaosGate")):
    try:
        rf.normalize_repo_url(bad)
        reason = ""
    except ValueError as exc:
        reason = str(exc)
    check(f"repos: refuses {bad or 'empty'}", why.lower() in reason.lower(), reason)
check("repos: add", rf.add_chaosgate_repo(home, good) == good and rf.chaosgate_repos(home) == [good])
check("repos: add twice keeps one", rf.add_chaosgate_repo(home, good) and rf.chaosgate_repos(home) == [good])
for n in range(9):
    rf.add_chaosgate_repo(home, f"https://example.org/{n}.json")
check("repos: at most 10", raises(lambda: rf.add_chaosgate_repo(home, "https://example.org/x.json")))
check("repos: remove", rf.remove_chaosgate_repo(home, good) and good not in rf.chaosgate_repos(home))
check("repos: remove unknown", not rf.remove_chaosgate_repo(home, good))

# --- ChaosGate: overlay.ini ---
ini = home / "overlay.ini"
ini.write_text("[overlay]\r\nToggle_Key=0x2D\r\nmulti_viewport=1\r\n\r\n[ultrawide]\r\nenabled=1\r\n")
check("ini: read case-insensitively", rf.ini_value(ini, "OVERLAY", "toggle_key") == "0x2D")
rf.set_overlay_ini(home, "overlay", "toggle_key", "0x24")
rf.set_overlay_ini(home, "texswap", "upload_memory", "cached")
text = ini.read_bytes().decode()
check("ini: changed in place, new section added, CRLF and other keys kept", "Toggle_Key=0x24\r\n" in text
      and "multi_viewport=1" in text and "[texswap]\r\nupload_memory=cached\r\n" in text and "enabled=1" in text, text)
rf.set_overlay_ini(home, "texswap", "upload_memory", "auto")
check("ini: the default removes the key", "upload_memory" not in ini.read_text())
check("ini: values checked", raises(lambda: rf.set_overlay_ini(home, "texswap", "enabled", "2"))
      and raises(lambda: rf.set_overlay_ini(home, "overlay", "toggle_key", "0x100"))
      and raises(lambda: rf.set_overlay_ini(home, "ultrawide", "enabled", "1")))
check("ini: settings with defaults", rf.overlay_ini_settings(home)[("texswap", "enabled")] == "1")
check("ini: ultrawide read", rf.chaosgate_ultrawide(home))

# --- ChaosGate: plugin and texture-pack zips ---
def make_zip(path: Path, files: dict, links=()) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
        for name in links:
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/etc/passwd")
    return path


manifest = json.dumps({"InternalName": "HdPack", "Name": "HD Pack", "Version": "1.0.0", "Assembly": "HdPack.dll"})
z = make_zip(HOME / "pack.zip", {"plugin.json": manifest, "HdPack.dll": b"MZ", "art/a.bc1": b"\0" * 8})
name, dest = rf.install_plugin_zip(z, gate)
check("zip: installed into plugins-available", name == "HdPack" and (dest / "art/a.bc1").is_file()
      and dest == gate / "plugins-available/HdPack")
check("zip: not replaced without asking", raises(lambda: rf.install_plugin_zip(z, gate), FileExistsError))
z2 = make_zip(HOME / "pack2.zip", {"HdPack/plugin.json": manifest, "HdPack/HdPack.dll": b"MZ2"})
rf.install_plugin_zip(z2, gate, replace=True)
check("zip: one top folder is fine; replace updates", (dest / "HdPack.dll").read_bytes() == b"MZ2"
      and not (dest / "art").exists())
check("zip: no staging folders left", [p.name for p in (gate / "plugins-available").iterdir() if p.name.startswith(".")] == [])
for label, files, links in (
        ("path leaving the folder", {"plugin.json": manifest, "HdPack.dll": b"", "../../evil": b"x"}, ()),
        ("absolute path", {"plugin.json": manifest, "HdPack.dll": b"", "/tmp/evil": b"x"}, ()),
        ("link", {"plugin.json": manifest, "HdPack.dll": b""}, ("art/link",)),
        ("no plugin.json", {"HdPack.dll": b""}, ()),
        ("bad name", {"plugin.json": json.dumps({"InternalName": "../x", "Assembly": "a.dll"}), "a.dll": b""}, ()),
        ("missing program", {"plugin.json": manifest}, ()),
        ("too many files", {"plugin.json": manifest, "HdPack.dll": b"", **{f"f{i}": b"" for i in range(300)}}, ())):
    bad = make_zip(HOME / "bad.zip", files, links)
    check(f"zip: refuses {label}", raises(lambda b=bad: rf.install_plugin_zip(b, gate, replace=True)))
(HOME / "notzip.zip").write_text("hello")
check("zip: refuses a non-zip", raises(lambda: rf.install_plugin_zip(HOME / "notzip.zip", gate)))
check("zip: nothing escaped", not (HOME / "evil").exists() and not Path("/tmp/evil").exists())

# --- ChaosGate: installing ---
release = make_zip(HOME / "ChaosGate-0.8.37.zip", {"ChaosGate.exe": version_blob("0.8.37"), "overlay/x.dll": b"1",
                                                   "data/default.json": b"{}", "data/plugins.json": b"{}"})
(gate / "overlay").mkdir()
(gate / "overlay/old.dll").write_bytes(b"old")
(gate / "notes.txt").write_text("mine")
print(rf.install_chaosgate(gate, install, zip_file=release))
check("install: program files replaced", rf.chaosgate_version(gate) == "0.8.37" and (gate / "overlay/x.dll").exists())
check("install: files the release doesn't have are kept", (gate / "overlay/old.dll").read_bytes() == b"old"
      and (gate / "notes.txt").read_text() == "mine")
check("install: no staging or backup folders left", [p.name for p in gate.iterdir() if p.name.startswith(".")] == []
      and [p.name for p in gate.parent.iterdir() if p.name.startswith(".ChaosGate")] == [])
check("install: data kept", json.loads((home / "plugins.json").read_text()) != {} and (home / "launcher.json").exists()
      and (home / "default.json").exists() and (gate / "plugins-available/HdPack").exists())
check("install: never into the game folder", raises(lambda: rf.install_chaosgate(install / "ChaosGate", install,
                                                                                   zip_file=release), rf.ToolError))
check("install: never the game folder itself", raises(lambda: rf.install_chaosgate(install, install, zip_file=release),
                                                       rf.ToolError))
check("install: never a folder the game folder is in", raises(lambda: rf.install_chaosgate(
    install.parent, install, zip_file=release), rf.ToolError) and rf.chaosgate_target_problem(
    install.parent.parent, install) != "" and not (install.parent / "ChaosGate.exe").exists())
other = HOME / "Documents"
(other / "sub").mkdir(parents=True)
(other / "letter.txt").write_text("keep")
(other / "sub/overlay").mkdir()
check("install: refuses a folder with other things in it", raises(lambda: rf.install_chaosgate(
    other, install, zip_file=release), rf.ToolError) and sorted(p.name for p in other.iterdir()) == ["letter.txt", "sub"])
check("install: refuses a folder inside one with other things", raises(lambda: rf.install_chaosgate(
    other / "sub", install, zip_file=release), rf.ToolError) and not (other / "sub/ChaosGate.exe").exists())
(HOME / "fake").mkdir()
(HOME / "fake/ChaosGate.exe").write_text("not a program")
(HOME / "fake/a.txt").write_text("x")
check("install: a ChaosGate.exe that isn't a program doesn't count", rf.chaosgate_target_problem(HOME / "fake", install) != "")
(HOME / "empty").mkdir()
rf.install_chaosgate(HOME / "empty", install, zip_file=release)
check("install: into an empty folder", rf.chaosgate_version(HOME / "empty") == "0.8.37"
      and [p.name for p in (HOME / "empty").iterdir() if p.name.startswith(".")] == [])
rf.install_chaosgate(HOME / "new/ChaosGate", install, zip_file=release)
check("install: into a new folder", rf.chaosgate_version(HOME / "new/ChaosGate") == "0.8.37"
      and [p.name for p in (HOME / "new").iterdir()] == ["ChaosGate"])
# An update that fails halfway is undone.
upd = HOME / "upd"
rf.install_chaosgate(upd, install, zip_file=release)
(upd / "overlay/x.dll").write_bytes(b"before")
newer = make_zip(HOME / "ChaosGate-0.8.38.zip", {"ChaosGate.exe": version_blob("0.8.38"), "overlay/x.dll": b"2",
                                                 "overlay/y.dll": b"new", "zz/last.dll": b"z"})
real_put, calls = rf._StagedUpdate.put, []


def failing_put(self, source, relative, keep):
    calls.append(relative)
    if len(calls) == 3:
        raise OSError(28, "No space left on device")
    real_put(self, source, relative, keep)


rf._StagedUpdate.put = failing_put
check("update: a failure halfway is reported", raises(lambda: rf.install_chaosgate(upd, install, zip_file=newer),
                                                      rf.ToolError))
rf._StagedUpdate.put = real_put
check("update: a failure halfway puts everything back", rf.chaosgate_version(upd) == "0.8.37"
      and (upd / "overlay/x.dll").read_bytes() == b"before" and not (upd / "overlay/y.dll").exists()
      and not (upd / "zz").exists() and [p.name for p in upd.iterdir() if p.name.startswith(".")] == [])
(upd / "zz").mkdir()
(upd / "zz/last.dll").mkdir()
check("update: a folder in a file's place stops it before any change", raises(
    lambda: rf.install_chaosgate(upd, install, zip_file=newer), rf.ToolError) and rf.chaosgate_version(upd) == "0.8.37"
      and (upd / "zz/last.dll").is_dir())
(upd / "zz/last.dll").rmdir()
(upd / "zz").rmdir()
outside = HOME / "outside"
outside.mkdir()
shutil.move(str(upd / "overlay"), str(HOME / "overlay-was"))
(upd / "overlay").symlink_to(outside)
check("update: never writes through a link out of the folder", raises(
    lambda: rf.install_chaosgate(upd, install, zip_file=newer), rf.ToolError) and list(outside.iterdir()) == [])
(upd / "overlay").unlink()
shutil.move(str(HOME / "overlay-was"), str(upd / "overlay"))
rf.install_chaosgate(upd, install, zip_file=newer)
check("update: then goes through", rf.chaosgate_version(upd) == "0.8.38" and (upd / "overlay/y.dll").exists()
      and (upd / "data/default.json").exists())
check("install: a zip without ChaosGate.exe is refused", raises(lambda: rf.install_chaosgate(
    HOME / "g2", install, zip_file=make_zip(HOME / "x.zip", {"readme.txt": b""})), rf.ToolError))
data = release.read_bytes()
api = {"tag_name": "v0.8.37", "assets": [{"name": "chaosgate-release.json", "size": 10},
                                         {"name": "ChaosGate-0.8.37.zip", "size": len(data),
                                          "browser_download_url": "https://github.com/x/ChaosGate-0.8.37.zip",
                                          "digest": "sha256:" + hashlib.sha256(data).hexdigest()}]}
fetched = []


def fake_fetch(url, limit, dest=None, accept="*/*"):
    fetched.append(url)
    if url == rf.CHAOSGATE_RELEASE_API:
        return json.dumps(api).encode()
    if dest is not None:
        dest.write_bytes(data)
        return b""
    return data


check("release: picks the zip and its digest", rf.latest_chaosgate_release(fake_fetch)[0] == "0.8.37"
      and rf.latest_chaosgate_release(fake_fetch)[3] == hashlib.sha256(data).hexdigest())
gate2 = HOME / "gate2"
rf.install_chaosgate(gate2, install, fetch=fake_fetch)
check("release: downloaded, checked and unpacked", rf.chaosgate_version(gate2) == "0.8.37")
api["assets"][1]["digest"] = "sha256:" + "0" * 64
check("release: a wrong digest installs nothing", raises(lambda: rf.install_chaosgate(HOME / "gate3", install,
                                                                                       fetch=fake_fetch), rf.ToolError)
      and not (HOME / "gate3").exists())
api["assets"][1].pop("digest")
check("release: no digest, no install", raises(lambda: rf.install_chaosgate(HOME / "gate4", install, fetch=fake_fetch),
                                               rf.ToolError))
for url in ("http://github.com/x", "https://evil.example/x", "https://github.com:444/x", "file:///etc/passwd"):
    check(f"download: refuses {url}", raises(lambda u=url: rf.check_download_url(u), rf.ToolError))
check("download: GitHub and Microsoft allowed", rf.check_download_url("https://api.github.com/x") is None
      and rf.check_download_url("https://builds.dotnet.microsoft.com/x") is None)

# --- .NET Desktop Runtime ---
installer = b"fake dotnet installer"
releases = {"releases": [{"windowsdesktop": {"version": "8.0.99", "files": [
    {"name": "windowsdesktop-runtime-win-x86.exe", "url": "https://builds.dotnet.microsoft.com/x86.exe", "hash": "00"},
    {"name": rf.DOTNET_DESKTOP_FILE, "url": "https://builds.dotnet.microsoft.com/x64.exe",
     "hash": hashlib.sha512(installer).hexdigest()}]}}]}


def dotnet_fetch(url, limit, dest=None, accept="*/*"):
    if url == rf.DOTNET_RELEASES:
        return json.dumps(releases).encode()
    dest.write_bytes(installer)
    return b""


ran = []


def fake_run(cmd, env=None, cwd=None):
    ran.append((cmd, env))
    (prefix / "drive_c/Program Files/dotnet/shared/Microsoft.WindowsDesktop.App/8.0.99").mkdir(parents=True)
    return subprocess.CompletedProcess(cmd, 0)


check("dotnet: picks the 64-bit desktop runtime", rf.dotnet_desktop_download(dotnet_fetch)[1].endswith("x64.exe"))
wine_runner = rf.runner_from_path(fake_wine, None)
check("dotnet: not installed yet", not rf.has_dotnet8_desktop(prefix))
print(rf.install_dotnet_desktop(wine_runner, prefix, prefix, fetch=dotnet_fetch, run=fake_run))
check("dotnet: runs the checked installer quietly in the prefix", ran and ran[0][0][0] == str(fake_wine)
      and ran[0][0][-3:] == ["/install", "/quiet", "/norestart"] and ran[0][1]["WINEPREFIX"] == str(prefix)
      and rf.has_dotnet8_desktop(prefix))
releases["releases"][0]["windowsdesktop"]["files"][1]["hash"] = "0" * 128
other_prefix = HOME / "pfx2"
(other_prefix / "drive_c").mkdir(parents=True)
ran.clear()
check("dotnet: a wrong hash runs nothing", raises(lambda: rf.install_dotnet_desktop(
    wine_runner, other_prefix, other_prefix, fetch=dotnet_fetch, run=fake_run), rf.ToolError) and not ran)

# --- checks, command line and launching through ChaosGate ---
rows = {item: (st, detail, fix) for st, item, detail, fix in rf.chaosgate_report(prefix, install, gate)}
check("report: ChaosGate, runtime and game folder good", rows["ChaosGate"][0] == "ok"
      and rows[".NET Desktop Runtime"][0] == "ok" and rows["ChaosGate game folder"][0] == "ok", rows)
check("report: ultrawide on with Widescreen", rows["Ultrawide"][0] == "ok", rows.get("Ultrawide"))
rf.write_game_settings(install, {"aspect_mode": "original"})
rows = {item: (st, detail, fix) for st, item, detail, fix in rf.chaosgate_report(prefix, install, gate)}
check("report: ultrawide needs Widescreen, with the fix", rows["Ultrawide"][0] == "warn"
      and "aspect_mode=widescreen" in rows["Ultrawide"][2])
check("report: ItemIcons state", rows["ItemIcons"][0] == "info" and "off" in rows["ItemIcons"][1])
check("report: not installed is only a tip", rf.chaosgate_report(prefix, install, None)[0][0] == "info"
      and rf.chaosgate_report(prefix, install, None, launch_with="chaosgate")[0][0] == "error")
checks = rf.file_report(prefix, install, wine_runner)
check("checks: a ChaosGate group", any(c.group == "ChaosGate" and c.item == "ChaosGate" for c in checks))
check("checks: the game version", any(c.item == "Game version" for c in checks))
out = cli("--chaosgate-plugins", *pre)
check("cli: --chaosgate-plugins", out.returncode == 0 and "HdPack" in out.stdout and "third-party: example.org" in out.stdout,
      out.stdout + out.stderr)
out = cli("--chaosgate-enable", "ItemIcons", *pre)
check("cli: --chaosgate-enable", out.returncode == 0 and any(p.name == "ItemIcons" and p.enabled
                                                             for p in rf.list_chaosgate_plugins(gate, home)), out.stderr)
out = cli("--chaosgate-add-repo", "http://bad.example/x", *pre)
check("cli: a bad list address is an error", out.returncode == 2 and "https" in out.stderr)
out = cli("--chaosgate-ini", "texswap.log=1", *pre)
check("cli: --chaosgate-ini", out.returncode == 0 and rf.ini_value(home / "overlay.ini", "texswap", "log") == "1",
      out.stderr)
check("cli: --chaosgate-ini needs SECTION.KEY=VALUE", cli("--chaosgate-ini", "log=1", *pre).returncode == 2)
out = cli("--chaosgate-status", *pre)
check("cli: --chaosgate-status", "ChaosGate:" in out.stdout and "ItemIcons" in out.stdout, out.stdout + out.stderr)
check("cli: --replace only with --chaosgate-install-plugin", cli("--replace", *pre).returncode == 2)
check("cli: one action at a time", cli("--game-settings", "--chaosgate-plugins", *pre).returncode == 2)
out = cli("--save-only", "--launch-with", "chaosgate", "--chaosgate-dir", str(gate), *pre)
saved = rf.load_saved_config()
check("config: --launch-with and --chaosgate-dir remembered", saved.get("launch_with") == "chaosgate"
      and saved.get("chaosgate_dir") == str(gate), out.stdout + out.stderr)
s = rf.merge_settings(rf.build_parser().parse_args([]), saved)
check("config: read back", s.launch_with == "chaosgate" and s.chaosgate_dir == gate)
odd = HOME / "odd.json"
odd.write_text('{"launch_with": "steam", "chaosgate_dir": 5}')
check("config: unknown launch_with and a bad folder dropped", rf.load_saved_config(odd) == {})
exe_path = rf.prepare_chaosgate_launch(s, prefix, install)
check("launch: ChaosGate's program", exe_path == gate / "ChaosGate.exe")
cmd, env = rf.wine_run_command(wine_runner, prefix, prefix, rf.windows_path(prefix, exe_path))
check("launch: wine runs C:\\ChaosGate\\ChaosGate.exe", cmd == [str(fake_wine), "C:\\ChaosGate\\ChaosGate.exe"]
      and env["WINEPREFIX"] == str(prefix))
check("launch: refused without ChaosGate", raises(lambda: rf.prepare_chaosgate_launch(
    rf.merge_settings(rf.build_parser().parse_args(["--chaosgate-dir", str(HOME / "none")]), {}), prefix, install),
    rf.ToolError))
os.environ["PATH"] = f"{HOME / 'bin'}:{os.environ['PATH']}"
calls = HOME / "wine-calls"
fake_wine.write_text(f"#!/bin/sh\necho \"$@\" >> {calls}\nexit 0\n")
ctx = rf.GameContext(runner=wine_runner, prefix=prefix, compat_data_dir=prefix, install=install, launch=True,
                     auto_exit=False, matcher=rf.PrefixMatcher.for_prefix(prefix, prefix, install), launch_exe=exe_path)
proc = rf.start_launcher(ctx)
proc.wait(timeout=10)
check("launch: start_launcher starts ChaosGate instead of the official launcher",
      calls.read_text().strip() == "C:\\ChaosGate\\ChaosGate.exe", calls.read_text() if calls.exists() else "")

# --- Xero's mods: links, commands, backup, reset ---
mgate = HOME / "mods-gate"
(mgate / "data/pluginConfigs/HudEditor").mkdir(parents=True)
(mgate / "ChaosGate.exe").write_bytes(version_blob("0.8.37.1"))
mhome = mgate / "data"
plugin_dir(mhome / "plugins", "HudEditor")
(mhome / "plugins.json").write_text(json.dumps({"Enabled": ["HudEditor"]}))
(mhome / "pluginConfigs/HudEditor/config.json").write_text('{"Version": 3}')
(mhome / "overlay.ini").write_text("[smoothfields]\r\nenabled=1\r\nsoftness=2.00\r\n")
check("mods: names case-insensitive", rf.xero_mod("hudeditor").name == "HudEditor"
      and raises(lambda: rf.xero_mod("Nope")))
states = {s.mod.name: s for s in rf.xero_mod_states(mgate, mhome)}
check("mods: installed and enabled read", states["HudEditor"].installed and states["HudEditor"].enabled
      and not states["UiSuite"].installed)
check("mods: Virtual Hitboxes (merged) follows the HUD Layout Editor, commands to its own folder",
      states["VirtualHitboxes"].installed and states["VirtualHitboxes"].enabled
      and states["VirtualHitboxes"].config == mhome / "pluginConfigs/VirtualHitboxes")
cmd_path = rf.send_mod_command(mhome, rf.xero_mod("HudEditor"), "ToggleEditor")
sent = json.loads(cmd_path.read_text())
check("mods: command file", cmd_path == mhome / "pluginConfigs/HudEditor/companion-command.json"
      and sent["Command"] == "ToggleEditor" and abs(sent["Issued"] / 1000 - __import__("time").time()) < 5
      and len(sent["Nonce"]) == 12)
check("mods: only known commands, only mods that read them",
      raises(lambda: rf.send_mod_command(mhome, rf.xero_mod("HudEditor"), "Explode"))
      and raises(lambda: rf.send_mod_command(mhome, rf.xero_mod("UiSuite"), "ToggleEditor")))
cmd_path.unlink()
bk = rf.backup_mod_settings(mhome, rf.xero_mod("HudEditor"))
check("mods: backup zip has the settings", zipfile.ZipFile(bk).namelist() == ["HudEditor/config.json"])
check("mods: nothing to back up is an error", raises(lambda: rf.backup_mod_settings(mhome, rf.xero_mod("UiSuite"))))
sbk = rf.backup_mod_settings(mhome, rf.xero_mod("SmoothFields"))
check("mods: Smooth Fields backup keeps its overlay.ini keys",
      zipfile.ZipFile(sbk).read("overlay.ini.txt").decode() == "[smoothfields]\nsoftness=2.00\n")
check("mods: reset while running needs a mod that takes commands",
      raises(lambda: rf.reset_mod_settings(mhome, rf.xero_mod("SmoothFields"), running=True)))
msg = rf.reset_mod_settings(mhome, rf.xero_mod("HudEditor"), running=True)
check("mods: reset while running is a command", json.loads(
    (mhome / "pluginConfigs/HudEditor/companion-command.json").read_text())["Command"] == "ResetLayout")
(mhome / "pluginConfigs/HudEditor/companion-command.json").unlink()
msg = rf.reset_mod_settings(mhome, rf.xero_mod("HudEditor"), running=False)
check("mods: reset offline backs up, then removes the settings",
      not (mhome / "pluginConfigs/HudEditor/config.json").exists() and "Backup:" in msg)
rf.reset_mod_settings(mhome, rf.xero_mod("SmoothFields"), running=False)
check("mods: Smooth Fields reset keeps enabled (ChaosGate's) and drops its own keys",
      rf.ini_value(mhome / "overlay.ini", "smoothfields", "enabled") == "1"
      and rf.ini_value(mhome / "overlay.ini", "smoothfields", "softness") is None)
report = rf.xero_mods_report(mgate, mhome, None)
check("mods: report lines", any(l.startswith("HUD Layout Editor 1.0.0: on") for l in report)
      and any("[smoothfields] enabled=1" in l for l in report) and any("Core Pack: unknown" in l for l in report))

# --- Core Pack: install, status, uninstall (a pack built like make_core_pack.py makes them) ---
van = {"overlay/chaosgate_overlay.dll": b"vanilla overlay", "framework/ChaosGate.Framework.dll": b"vanilla framework"}
pat = {"overlay/chaosgate_overlay.dll": b"patched overlay", "framework/ChaosGate.Framework.dll": b"patched framework"}
for rel, blob in van.items():
    (mgate / rel).parent.mkdir(parents=True, exist_ok=True)
    (mgate / rel).write_bytes(blob)
H = lambda b: hashlib.sha256(b).hexdigest()
top = "ChaosGate-CorePack-1.4.0-for-0.8.37.1/"
pack_zip = HOME / "corepack.zip"
with zipfile.ZipFile(pack_zip, "w") as z:
    z.writestr(top + "core-files.tsv", "corepack\t1.4.0\nchaosgate\t0.8.37.1\n" + "".join(
        f"file\t{p}\t{H(van[p])}\t{H(pat[p])}\n" for p in van))
    for p, blob in pat.items():
        z.writestr(top + "files/" + p, blob)
    z.writestr(top + "plugins-available/HudEditor/plugin.json", "{}")
    z.writestr(top + "plugins-available/HudEditor/HudEditor.dll", b"MZ")
    z.writestr(top + "plugins-available/plugin.json", "{}")  # not <Plugin>/<file>: left out
index = {"Format": 1, "Packs": [{"ChaosGateVersion": "0.8.37.1", "CorePack": "1.4.0",
                                 "Path": "core/0.8.37.1/ChaosGate-CorePack-1.4.0-for-0.8.37.1.zip",
                                 "Sha256": H(pack_zip.read_bytes()),
                                 "Files": [{"Path": p.replace("/", "\\"), "Vanilla": H(van[p]), "Patched": H(pat[p])}
                                           for p in van]}]}
pfetched = []


def pack_fetch(url, limit, dest=None, accept="*/*"):
    pfetched.append(url)
    if url == rf.CORE_PACK_INDEX:
        return json.dumps(index).encode()
    if dest is not None:
        dest.write_bytes(pack_zip.read_bytes())
        return b""
    raise AssertionError(url)


packs = rf.core_pack_index(pack_fetch)
check("core: index read", len(packs) == 1 and packs[0].files[0][0] == "overlay/chaosgate_overlay.dll")
check("core: odd index entries dropped", rf.parse_core_index({"Packs": [{"Path": "../x.zip", "Files": []}, 5]}) == [])
check("core: vanilla files seen", rf.core_pack_state(mgate, packs)[0] == "vanilla")
out = rf.install_core_pack(mgate, fetch=pack_fetch)
check("core: downloaded from the repo and installed", pfetched[-1] == rf.XERO_MODS_RAW + index["Packs"][0]["Path"]
      and all((mgate / p).read_bytes() == pat[p] for p in pat) and "1.4.0" in out)
check("core: originals backed up", all((mgate / "data/core-pack/backup-0.8.37.1" / p).read_bytes() == van[p] for p in van))
check("core: plugins copied, stray top-level files not",
      (mgate / "plugins-available/HudEditor/HudEditor.dll").read_bytes() == b"MZ"
      and not (mgate / "plugins-available/plugin.json").exists())
check("core: status installed", rf.core_pack_state(mgate, packs)[0] == "installed")
check("core: install again is a no-op", "already" in rf.install_core_pack(mgate, pack_zip))
print(rf.uninstall_core_pack(mgate, packs))
check("core: uninstall puts the originals back", all((mgate / p).read_bytes() == van[p] for p in van))
check("core: from a zip too", "installed" in rf.install_core_pack(mgate, pack_zip)
      and rf.core_pack_state(mgate, packs)[0] == "installed")
rf.uninstall_core_pack(mgate, packs)
(mgate / "overlay/chaosgate_overlay.dll").write_bytes(b"something else")
check("core: refuses over files it doesn't know", raises(lambda: rf.install_core_pack(mgate, pack_zip), rf.ToolError)
      and (mgate / "overlay/chaosgate_overlay.dll").read_bytes() == b"something else")
check("core: uninstall leaves unknown files alone", raises(lambda: rf.uninstall_core_pack(mgate, packs), rf.ToolError))
(mgate / "overlay/chaosgate_overlay.dll").write_bytes(van["overlay/chaosgate_overlay.dll"])
bad_index = json.loads(json.dumps(index))
bad_index["Packs"][0]["Sha256"] = "0" * 64
check("core: a download that doesn't match its SHA-256 changes nothing", raises(lambda: rf.install_core_pack(
    mgate, fetch=lambda u, l, dest=None, accept="*/*": json.dumps(bad_index).encode() if u == rf.CORE_PACK_INDEX
    else (dest.write_bytes(pack_zip.read_bytes()) and b"")), rf.ToolError)
      and rf.core_pack_state(mgate, packs)[0] == "vanilla")
damaged = HOME / "damaged.zip"
with zipfile.ZipFile(pack_zip) as src, zipfile.ZipFile(damaged, "w") as z:
    for item in src.infolist():
        z.writestr(item, b"broken" if item.filename.endswith("Framework.dll") else src.read(item))
check("core: a damaged pack file changes nothing", raises(lambda: rf.install_core_pack(mgate, damaged), rf.ToolError)
      and rf.core_pack_state(mgate, packs)[0] == "vanilla")
check("cli: --mod needs --mod-action", cli("--mod", "HudEditor").returncode == 2)
check("cli: --mod checks the name", cli("--mod", "Nope", "--mod-action", "docs").returncode == 2)

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
