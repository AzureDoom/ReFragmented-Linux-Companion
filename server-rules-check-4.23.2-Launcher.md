# ReFragmented Linux Companion 4.23.2: Re-Epitaph server rules check

Rechecked 2026-12-20 after removing `--probe-keys watch` (4.23.2), against the modding rules (no automation; no hidden game information; nothing that replaces a game mechanic or earned/bought item; never read, store or send the player's login or the server address; don't change game files).

**What was checked:** `ReFragmented-Linux-Companion-Xero-Omega-patch-4.23.2.zip` and `ReFragmented-Companion-4.23.2-x86_64.AppImage` (SHA-256 `c7aa84c7…78a3`), built from that zip, so every finding applies to both. The only change from 4.23.1 is that watch mode is gone (diff: `watch-removal-4.23.1-to-4.23.2.diff`).

## 1. No automation

**Fine:** mouse look, button remapping, scroll zoom and the Steam Deck stick feel. Each one turns the player's own movement or press into the game's own keys (I J K L, X Z F M, Q E 1 2 C V). One input sends one key. Nothing presses keys unless the player is moving or pressing something, and everything stops when the game window loses focus. There are no macros, no sequences, no auto-repeat or turbo, and no timers that act for the player. The game's own options (autorun, hold to attack, double-tap toggle) are only shown as settings.

**Fixed in 4.23.2: `--probe-keys watch` is removed.** It used to type one key into the logged-in game every 4 seconds with nobody pressing anything. Now `--probe-keys` only has `ask` (you press every key yourself), `results` and `reset`, and `--probe-keys watch` is refused. The only code left that sends keys to the game is mouse look and button remapping, and it only sends keys in response to your own movement or presses (checked in both the X11 path and the Wayland worker).

## 2. No hidden game information

**Fine:** the companion doesn't read game memory, network traffic or game data files. It reads only the game's `settings.xml`, `launcher.json` (version and checksum of the client), and hashes the client exe to say whether it matches what the official launcher installed. It shows nothing about RNG, drops, enemies or anything else in play.

**Small cleanup:** the Game settings tab shows keys it doesn't recognise under **Other** and lets you edit them as text. If a future client adds a hidden or developer-only setting, it would appear there even though the game's Options menu doesn't show it. **Fix:** show only the options the in-game Options menu has, and leave unknown keys alone.

## 3. Nothing replaces a mechanic or item

**Fine.** Camera control uses the game's own camera keys, and game settings stay within the limits the game's own Options menu allows. Nothing reveals maps or stands in for anything earned or bought.

## 4. Never read, store or send the login or the server address

**Breaks the rule: server status check.** `client_info()` reads the server address (`public_endpoint` from `Data/launcher.json`, or `server_address` from `Settings/connection.xml`), and `probe_server()` opens a connection to it. The settings window does this on start and every 10 minutes (Home tab "Game server" card and header), and so does `--game-status`. The address is never printed or saved, but it is read and connected to, which is exactly what the rule rules out. **Fix:** remove the server check entirely (Home tab card, header line, `--game-status` server line). Keep the client version line, which needs no address.

**Smaller points:**

- **The game settings editor reads `server_address` from `settings.xml`.** It is hidden and never changed, but `parse_game_settings()` still loads it with everything else. **Fix:** skip the client's internal keys (`server_address` and the others in `GAME_SETTING_INTERNAL`) while parsing.
- **`settings.xml.refragmented-orig.bak`.** The first settings change copies the whole `settings.xml`, so if the file holds `server_address`, the backup stores a second copy, and it is a new file in the game folder (see rule 5). **Fix:** drop the backup, or keep it outside the game folder with the internal keys removed.
- **Run logs (`last-run.log`).** The companion saves everything the launcher and game print to the terminal. If either prints the server address or the account name, it ends up in that log. Not confirmed either way (it needs a real launch to check). **Fix:** filter lines that contain the address or the login out of the log, or turn **Keep logs** off by default.
- **Wayland worker with `--block-real-keys always`.** While the game has focus, the worker passes every keyboard key through itself, which would include a password typed on the game's login screen. It keeps nothing and it is off by default, but the keys are read. **Fix:** don't pass keys through until the player turns mouse look on (F8), or say so clearly in the option's help.
- **Low risk, for completeness:** the companion reads the command lines of your own processes, but only to recognise the game by its exe name. If the launcher ever passed a login token there, it would be seen and thrown away. It also reads Steam's `loginusers.vdf` to find which Steam account gets the shortcut. That is the Steam account number, not the game login.

**Fine:** self-update and downloads only talk to GitHub, the ChaosGate releases, Microsoft's .NET builds and the pinned winetricks copy. They send nothing about the player.

## 5. Don't change game files

- **Grey area: game settings.** The Game settings tab, `--set-game-setting` and `--game-camera-speed` write `Settings/Public/settings.xml` in the game folder (with the game closed, values within the game's own limits, comments and layout kept). That is the same file the in-game Options menu writes, but it is in the game folder, and the first change also adds a `.bak` file there. Worth asking Ojiisan whether editing the player's own settings file counts. If it doesn't count, removing the `.bak` is still worth doing. If it does, make this opt-in or remove it.
- **Fine:** ChaosGate must be installed outside the game folder (enforced). Plugins and texture packs go into ChaosGate's own folders. Nothing in the game's `Data` folder is changed.
- **Note:** the ChaosGate tab can add third-party plugin lists and plugin zips. Those plugins aren't checked against the rules by anyone. **Fix:** show a short notice with the server rules when a third-party list or zip is added.

