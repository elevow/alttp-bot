# Setup

This guide takes a Windows machine from nothing to BizHawk running the game with the bot's bridge script attached.

## 1. Install the tools

- **Python 3.12 or newer** and **[uv](https://docs.astral.sh/uv/getting-started/installation/)**.
- **BizHawk 2.11.1**, the pinned emulator version. Download `BizHawk-2.11.1-win-x64.zip` from the [BizHawk releases page](https://github.com/TASEmulators/BizHawk/releases/tag/2.11.1) and unzip it into a `BizHawk` folder in the repo root, so that `BizHawk/EmuHawk.exe` exists. That folder is git-ignored. Any other location works too; you set the path in step 3.

If `EmuHawk.exe` refuses to start, run the [BizHawk prerequisites installer](https://github.com/TASEmulators/BizHawk-Prereqs/releases) once and try again.

Then install the project:

```sh
uv sync
```

## 2. Get the ROM

No ROM is distributed with this project. You need your own legally dumped copy of:

> **Zelda no Densetsu: Kamigami no Triforce (Japan, v1.0)**

This is the Japanese v1.0 release of *A Link to the Past*. The bot targets it, and not the US release, because the item randomizer is built on this exact ROM, so everything learned about memory layout carries over.

| | |
|---|---|
| Size | 1,048,576 bytes |
| MD5 | `03a63945398191337e896e5771f77173` |
| SHA-256 | `794e040b02c7591b59ad8843b51e7c619b88f87cddc6083a8e7a4027b96a2271` |

A file that is 512 bytes larger has a copier header in front of the game data. That is fine: the bot and BizHawk both skip it.

Put the file anywhere. ROM files (`*.sfc`, `*.smc`) in the repo folder are git-ignored and must never be committed.

## 3. Create your config

```sh
cp config.example.toml config.toml
```

Edit `config.toml` so the paths point at your `EmuHawk.exe` and your ROM. Relative paths are relative to the config file. `config.toml` is git-ignored.

| Setting | Meaning |
|---|---|
| `[bizhawk] path` | Path to `EmuHawk.exe` |
| `[rom] path` | Path to the ROM file |
| `[bridge] host`, `port` | Where the bot listens for BizHawk to connect. Defaults to `127.0.0.1:43884` |
| `[data] states`, `runs` | Folders for the [savestate library and scenario output](scenarios.md). Default to `states` and `runs` beside the config file |

## 4. Check the ROM

```sh
uv run alttp-bot verify-rom
```

This checks the ROM named in your config. You can also pass a path: `uv run alttp-bot verify-rom path/to/rom.sfc`. If the file is the wrong game or revision, the message says what it found.

## 5. Launch

```sh
uv run alttp-bot launch
```

This verifies the ROM, starts BizHawk with the game loaded and the Lua bridge script running, and waits for the bridge to connect back. On success it prints what BizHawk reported:

```
BizHawk is running and the bridge connected on 127.0.0.1:43884.
  system: SNES
  core: BSNESv115+
  rom_name: Zelda no Densetsu - Kamigami no Triforce (Japan)
  ...
```

BizHawk stays open afterwards, paused, waiting for a bot to connect. Running `launch` again while it is open just reconnects to it and reports the same details.

## 6. Run the emulator tests

```sh
uv run pytest --emulator --reference
```

This drives the real game: it walks Link around his house, and checks savestates, screenshots, resets, and scenario runs. BizHawk is started if needed and left open. The first run plays a new game from power-on to make the `links_house` savestate, and later runs reuse it.

## How the bot configures BizHawk

- **Rewind.** The same file turns off BizHawk's rewind feature, which the bot never uses and which slows emulation.
- **SNES core.** The bot uses the **BSNESv115+** core for its accuracy. BizHawk's own default for SNES is Snes9x, so the launcher starts BizHawk with a separate config file, `alttp-bot.ini`, next to `EmuHawk.exe`, and sets the core there. Your normal BizHawk settings in `config.ini` are never touched. Settings you change in a bot-launched BizHawk (controls, window size, sound) are saved to `alttp-bot.ini`.
- **Bridge script.** `src/alttp_bot/lua/bridge.lua` is loaded through BizHawk's `--lua` option and talks to the bot over a local TCP socket. The bot is the server; BizHawk connects to it at startup, which is why BizHawk has to be started by `alttp-bot launch`, not by hand. The details are in [bridge-protocol.md](bridge-protocol.md).

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `Config file not found` | Step 3 was skipped, or you are not running from the repo root. Use `--config PATH` to point at it. |
| `Could not listen on 127.0.0.1:43884` | Another bot process is still running, or something else has the port. Stop it or change `[bridge] port`. |
| `the bridge did not connect` | Look for a dialog box in BizHawk, or a script error in its Lua Console window. |
| `speaks protocol N` | BizHawk is running an old copy of the bridge script. Close BizHawk and launch again. |
| Launch warns about the SNES core | `alttp-bot.ini` was edited by hand. Delete it and launch again. |
