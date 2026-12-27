# Level Down Launcher 3.0.0

One-file Windows launcher for the FFXI Level Down private server.
Rebuilt Dec 26, 2026 from Daniel's Level-Down-Launcher-2.0 (v2.1.5).

## Install / use
1. Put `LevelDownLauncher.exe` anywhere and double-click it. No Python needed.
2. Windows SmartScreen may warn because the EXE is not code-signed:
   "More info" -> "Run anyway". (Signing is a future step.)
3. First run: splash screen checks for a newer launcher version (failure is
   ignored), then the main window opens.
4. Settings tab: pick your Ashita.exe, Windower.exe, and FFXI folder.
   Settings are saved to `%APPDATA%\LevelDownLauncher\settings.json`
   (log: same folder, `launcher.log`). A legacy `settings.json` next to the
   EXE is migrated automatically on first run.
5. Sidebar buttons launch Ashita / Windower or open the Level Down wiki.
6. XI Updater tab: checks your FFXI files against the Level-Down-updates
   manifest and downloads only changed files, verifying SHA256 after download.
7. Dashboard shows server updates, refreshed every minute.

## Updates
If a newer launcher version is published, the launcher tells you at startup
and offers a button to the GitHub releases page. It does not replace itself.
Download the new EXE and swap the file; your settings stay in AppData.

## Verify your download
- Size: 49,334,383 bytes (~47 MiB)
- SHA256: `1943a4371cf41b7231dda92720483ee43c3f9cd6b6df7c19e509f8e604fe8b67`
- `LevelDownLauncher.exe --selftest` exits 0 if assets/settings load correctly.
