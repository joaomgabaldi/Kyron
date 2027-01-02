<div align="center">
  <img src="data/icons/hicolor/scalable/apps/io.github.joaomgabaldi.Cartridges.svg" width="128" height="128" alt="Kyron icon">

  # Kyron

  All the games on your PC in one place.

  **English** | [Português](README.pt-BR.md)

  [**Download for Windows**](https://github.com/joaomgabaldi/Kyron/releases/latest)
</div>

Kyron brings together the games on your PC, wherever they come from (Steam, Epic, Ubisoft Connect, EA app, Xbox and
Game Pass, or any executable), in a single library with covers, metadata, playtime, achievements and
save backups. The interface is available in English and Brazilian Portuguese.

![Game library](data/screenshots/en/biblioteca.jpg)

## Features

### Library

- Imports a folder of shortcuts (`.lnk`, `.url` and Microsoft Store and Game Pass apps), when the application
  opens or when you drag shortcuts onto the window. Uninstalled games can be removed from the library automatically.
- **Removed Games**: whatever leaves the library is kept with its playtime, rating, cover and history. Reinstalling
  the game brings everything back; you can also restore or delete it in Preferences.
- A game remains recognized when its shortcut changes (update, moved folder, replaced executable), without
  losing playtime, cover or history.
- Search, sorting (title, date added, recently played, most played, release date, rating and size on disk)
  and filters by genre, year, status and platform.
- Games from your PlayStation account (PS4 and PS5) appear in the same library, with playtime and
  trophies. They are organized here, but only start on the console.
- Animated covers on hover or all the time.
- **Big Picture**: a full-screen library for playing from the couch, with complete navigation by Xbox controller.

![Big Picture](data/screenshots/en/big-picture.jpg)

### Game page

- Cover, logo, blurred background, Steam metadata (developer, release date, genre, description,
  reviews and Metacritic) and the times from [HowLongToBeat](https://howlongtobeat.com).
- Covers, animated covers and logos from [SteamGridDB](https://www.steamgriddb.com), or from a file on your
  computer. A video becomes an animated cover.
- Status ("Want to play", "Playing", "Completed" or "Dropped"), a rating of one to five stars and a free-form
  "Where I left off" note.

![Game page](data/screenshots/en/detalhes.jpg)

### Achievements

- Tracks achievements from Steam, Epic Games, Ubisoft Connect, Xbox (including Game Pass) and the EA app
  while you play.
- When the store does not show its own notification, Kyron shows one in the corner of the screen, with sound.
- The achievements window shows progress, the date of each unlock and the percentage of players who
  also have it.

<p align="center"><img src="data/screenshots/en/conquistas.png" width="420" alt="Achievements of a game"></p>

### Playtime

- Playtime is counted automatically by watching the game process, including games with a separate launcher.
- Each session is recorded, with a chart of hours per day and the total for the last 7 and 30 days.
- A PC that is suspended with the game open does not count as playtime.

![Session history](data/screenshots/en/historico.png)

- The **Playtime** screen adds up the time of all your games, on PC and PlayStation, by week, month, year or all time. See it
  by game, platform, genre, status, release year or developer, along with your playing habits.

![Playtime screen](data/screenshots/en/tempo-de-jogo.jpg)

### Completed Games

Completed games remain in the application after being uninstalled, with cover, rating and session history.
When the game is reinstalled, its information and history are merged again.

![Completed Games](data/screenshots/en/zerados.jpg)

### During the session

- **Other monitors**: when a game starts, the Kyron window can be moved to another monitor, showing the game logo, the
  session time and achievements.
- **Wallpaper**: the other monitors can display the game artwork, fetched from
  [wallhaven](https://wallhaven.cc), and return to the previous wallpaper at the end of the session.
- **Smart lighting**: Tuya LED strips and bulbs take on the game's color during the session, or
  follow the screen color. A wizard calibrates the colors of each device.

<p align="center"><img src="data/screenshots/en/iluminacao.png" width="560" alt="Smart lighting preferences"></p>

### Backup and updates

- At the end of each session, Kyron backs up the game's saves, keeping the 5 most recent versions, in a folder
  that can live on OneDrive.
- A `.zip` backup carries the entire library, the settings and the saves.
- Before an import that changes the library, Kyron keeps a copy of it, which you can restore in Preferences.
- The application updates itself, with your confirmation, and shows what changed in each version.

## Installation

Download `Kyron.Windows.exe` from the [latest release](https://github.com/joaomgabaldi/Kyron/releases/latest)
and run it. The installer asks for administrator permission and installs for all users. When uninstalling, it
asks whether to also remove the library and the settings.

Requires Windows 10 (version 1809 or later) or Windows 11, 64-bit.

## Building

The application is written in Python 3.15 with PySide6 6.12.1 (Qt Quick). The frameless window uses
[QWindowKit](https://github.com/stdware/qwindowkit), built into a small DLL
(`kyron/janela/qwk_ponte.dll`) that the repository does not store. The commands below run in
PowerShell, from the project root.

### Running from source

1. Install the Python version given in the `.python-version` file and create the environment with the pinned
   dependencies (`requirements.txt`, plus `pytest` from `requirements-dev.txt`, both with hashes):

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\ambiente_qt.ps1
   ```

2. Build `qwk_ponte.dll`. You need Git, Visual Studio 2022 (or just the Build Tools) with the MSVC toolset
   used by Qt (the toolset of the SDK, recorded in `_deps\qt\.vcvars_ver`), CMake and Ninja (in the
   Build Tools, the "C++ CMake tools for Windows" component). The first command downloads the Qt SDK for the
   PySide6 version and QWindowKit into `build-aux\windows\qwk\_deps`; the second builds the DLL:

   ```powershell
   .venv\Scripts\python tools\baixar_qt_sdk.py
   build-aux\windows\qwk\compilar.bat
   ```

3. Open the application:

   ```powershell
   .venv\Scripts\python -m kyron
   ```

When run from source, the application uses the development channel: its data lives in
`%LOCALAPPDATA%\io.github.joaomgabaldi.Cartridges-dev` and in the `Cartridges-dev` preferences of the
registry, never in those of the installed version (the internal names are still those of
Cartridges, from which Kyron originated). To start with a copy of your library, run
`.venv\Scripts\python tools\copiar_dados_dev.py`.

`ffmpeg` converts the video chosen as an animated cover and Ludusavi backs up the saves; the
installer ships both. When run from source, the application looks for `ffmpeg` on the
`PATH`, but looks for Ludusavi only next to Python (`.venv\Scripts\ludusavi.exe`); without it, save
backup is unavailable. To use it, copy into that folder the `ludusavi.exe` that the installer ships
(downloaded to `_dist\cache-qt\ludusavi` the first time the installer is assembled).

### Installer

The official installer is produced by the **Gerar instalador (beta)** GitHub Actions workflow
(`.github/workflows/instalador.yml`), triggered manually. It downloads the embedded Python, `ffmpeg` and
Ludusavi (verified by SHA-256), first updates all dependencies to the newest compatible versions
(`build-aux/windows/atualizar_versoes.py`; versions published less than 7 days ago wait, unless the
workflow's `urgente` field is set; `sem_atualizar` skips the step), builds `qwk_ponte.dll`, assembles the application folder with
`build-aux/windows/montar_app_qt.py`, packages it with [Inno Setup 7](https://jrsoftware.org/isinfo.php)
(version 6 will not work) and publishes a pre-release. Once tested, the pre-release is promoted to a final release.

To produce a local test installer, run `build-installer.bat` and choose option 2. It
assembles the application folder on the final channel, packages it with Inno Setup and writes the installer to
`_dist\instalador`. Before assembling, it updates the versions, rebuilds the bridge if Qt changed and runs the entire suite;
the changes are left uncommitted, so you can review them. It needs the `qwk_ponte.dll` from the previous step, Inno Setup 7 and internet access
(to update the versions and download the embedded Python, `ffmpeg` and Ludusavi). Options 1 and 3 trigger the
workflow on GitHub: do not use them for a local test. Options 3 and 4 are the same as 1 and 2, but accept versions published
less than 7 days ago.

### Tests

```powershell
.venv\Scripts\python -m pytest
```

The tests use temporary folders and registry keys; none of them touches the application's data.

## Release history

The changes in each version appear in the application, under *About Kyron → What's New*, and are in
[`data/io.github.joaomgabaldi.Cartridges.metainfo.xml.in`](data/io.github.joaomgabaldi.Cartridges.metainfo.xml.in).

## Credits and license

Kyron began as a fork of [Cartridges](https://codeberg.org/kramo/cartridges), created by kramo and
the contributors of the original project. It is maintained by joaomgabaldi and distributed under the
[GPL-3.0-or-later](LICENSE) license.
