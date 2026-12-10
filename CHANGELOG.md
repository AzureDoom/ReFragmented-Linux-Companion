# Changelog

All notable changes to the **ReFragmented Linux Toolkit** are documented in this file.

## [Unreleased] - 2026-12-10

### Added
- **Valve Proton & Proton-GE (`GE-Proton`) Support:**
  - Added `--runner {auto,wine,proton}`, `--proton-path`, and `--steam-path` CLI options to `refragmented-linux.py`.
  - Automatically discovers Valve Proton and Proton-GE builds across standard and Flatpak Steam `compatibilitytools.d` and `steamapps/common` directories (sorted newest/Proton-GE first).
  - Handles Proton `pfx/drive_c` prefix structures, initializes `system32`/`syswow64` directories, configures `STEAM_COMPAT_DATA_PATH` and `STEAM_COMPAT_CLIENT_INSTALL_PATH`, and uses Proton's bundled `wineserver` for automatic exit monitoring.
  - Updated `/proc` game process matching (`get_game_pids`) to detect `STEAM_COMPAT_DATA_PATH=` alongside `WINEPREFIX=`.
- **Interactive Selection Menus & Unattended Mode:**
  - Added numbered `1, 2, 3...` interactive selection menus when multiple game prefixes, compatibility runners, or Proton/Proton-GE builds are detected.
  - Added `--non-interactive` to automatically pick option `#1` without prompting.
- **Automatic Save Prompt & Persistent Default Configuration:**
  - Added an interactive `Save this configuration as your default for future launches? [Y/n]:` prompt that runs whenever `~/.config/refragmented-linux/config.json` does not exist yet, saving the resolved runner, prefix, Proton build, backend, and input settings for unattended future launches.
  - Added `--save-defaults`, `--show-defaults`, and `--clear-defaults` to explicitly save, inspect, or reset `~/.config/refragmented-linux/config.json`.
  - Added `--no-invert-y` and `--no-scroll-zoom` flags to override saved boolean defaults per launch.
- **Wayland Worker Auto-Install & Clean Reinstall:**
  - Added automatic Wayland worker installation prompting (`ensure_wayland_worker_installed`) when `wayland-worker.sh` is found alongside `refragmented-linux.py` and the worker is not yet installed.
  - Added `--reinstall` and `--reinstall-passwordless` flags (`do_reinstall`) to `wayland-worker.sh`, cleanly removing existing worker components and reinstalling while preserving passwordless `sudoers` configuration if already enabled.
  - Added `--reinstall-worker` to `refragmented-linux.py` to invoke `wayland-worker.sh --reinstall` directly.

### Changed
- Updated `README.md` with full setup guides for Valve Proton and Proton-GE, automatic save prompt behavior when no config exists, persistent configuration examples, interactive Wayland worker installation, and `--reinstall` / `--reinstall-worker` instructions.

### Fixed
- Added strict positive value validation for `--sensitivity` and `--scroll-step` inside the installed `/usr/local/libexec/refragmented/input-worker.py` script.
- Wrapped `ui.close()` in an `OSError` handler during Wayland worker shutdown cleanup to prevent unhandled exceptions on exit.
