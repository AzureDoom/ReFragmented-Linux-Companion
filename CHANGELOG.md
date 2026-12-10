# Changelog

All notable changes to the **ReFragmented Linux Toolkit** since the Wine-only release are documented in this file.

## [Unreleased]

### Added

#### Multi-Runner Support (System Wine, Valve Proton, Proton-GE, Lutris, Bottles, Heroic)
- Added automatic runner discovery across standard Linux paths, Steam libraries (`libraryfolders.vdf`), Lutris runners, Bottles runners, and Heroic Wine/Proton installations.
- Added `--runner` CLI option to select a runner by auto-detection, friendly name (e.g., `wine`, `Proton-GE`, `Proton Experimental`), or direct path to a `wine` binary or `proton` script.
- Added `--list-runners` CLI option to inspect all discovered Wine and Proton runners and exit.
- Added automatic Proton environment initialization (`STEAM_COMPAT_DATA_PATH`, `STEAM_COMPAT_CLIENT_INSTALL_PATH`, and `compatdata/pfx` prefix mapping).
- Added Proton lifecycle monitoring by polling running processes inside the target prefix when `wineserver -w` is unavailable or incompatible with the Proton build.

#### Automatic Prefix & Game Installation Discovery
- Added automatic scanning for existing prefixes containing `drive_c/Games/Re-Fragmented` across `~/.wine-refragmented`, `~/.wine`, Steam `compatdata`, Lutris prefixes, Bottles prefixes, and Heroic prefixes.
- Added interactive selection prompts when multiple runners or prefixes are detected on a TTY.

#### Automatic Save Prompt & Persistent Default Configuration
- Added persistent configuration storage at `~/.config/refragmented-linux/config.json` (`$XDG_CONFIG_HOME/refragmented-linux/config.json`).
- Added an automatic save prompt (`Save this configuration as your default for future launches? [Y/n]:`) that runs whenever `config.json` does not exist yet (even when only one runner and prefix are detected and no selection menu was shown), unless `--non-interactive` is passed.
- Added automatic loading of saved `runner`, `wine_prefix`, and `install_dir` defaults on subsequent launches without re-prompting.
- Added `--save-config` to explicitly save or overwrite default configuration values and `--non-interactive` to skip interactive selection and save prompts.

### Changed
- **Launcher Execution**: Replaced hardcoded `wine` invocation with unified runner execution supporting both standard `wine` binaries and Valve Proton / Proton-GE `proton run` workflows.
- **Prefix Path Resolution**: Normalized prefix paths so Proton `compatdata` directories automatically resolve their inner `pfx/` directory for `drive_c` validation and launcher startup.
- **Wine Availability Validation**: Updated `--check-only` and startup checks to validate the selected Wine or Proton runner rather than requiring `wine` on `PATH`.
- **Setup Guidance**: Updated `setup_help()` instructions to display runner-aware initialization and launch commands (`wineboot -u` / `wine` for Wine, or `STEAM_COMPAT_DATA_PATH` + `proton run` for Proton).
- **Documentation**: Updated `README.md` with Proton / Proton-GE setup guides, runner/prefix auto-discovery details, persistent configuration instructions, and new CLI options (`--runner`, `--list-runners`, `--save-config`, `--non-interactive`).
