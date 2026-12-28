# Bridge protocol

The bridge is how the Python bot controls BizHawk. It has two halves:

- [`src/alttp_bot/lua/bridge.lua`](../src/alttp_bot/lua/bridge.lua) runs inside BizHawk.
- [`src/alttp_bot/bridge.py`](../src/alttp_bot/bridge.py) is the bot's side. Most code should use its `Bridge` class and never touch the wire format.

This is protocol version **3**. The version is sent in the greeting, and the bot refuses to talk to a bridge script with a different one.

## Connection

The bot listens on a local TCP port (`[bridge]` in `config.toml`) and BizHawk connects to it. BizHawk only supports being the connecting side, which is why it has to be started with `alttp-bot launch` so that it gets the address on its command line.

On connecting, the bridge sends a greeting:

```
hello alttp-bot-bridge 2<TAB>system=SNES<TAB>core=BSNESv115+<TAB>rom_name=...<TAB>rom_hash=...<TAB>bizhawk=2.11.1
```

After that the bot sends requests and the bridge answers each one, strictly in turn.

## Messages

Every message in either direction is framed the way BizHawk's socket API requires: the payload's length in bytes as decimal text, one space, then the payload (UTF-8).

```
4 ping
```

A message with length 0 (`0 `) carries nothing. The bridge sends these now and then while idle to find out whether the bot is still there; the bot ignores them. They do not put off its time limit for an answer, so an answer that is lost ends the run with an error rather than leaving both sides waiting. The bot must never send one.

The bot writes a zero in front of the length (`04 ping`). BizHawk waits for a message's first byte with a time limit, and it seems the byte can be lost when it comes just as a wait ends. Without the zero that was the length's first digit, so a request of 275 bytes was read as one of 75. It failed one test in each of two nightlies in December 2026.

## Requests and responses

A request is one or more commands separated by line feeds. Each command is a name followed by its arguments, separated by tabs. Arguments therefore cannot contain tabs or line breaks.

The response has one line per command that ran:

- `ok<TAB>result` on success (the result may be empty)
- `err<TAB>message` on failure

Commands run in order. The first failure stops the request: the response ends with that `err` line, the commands before it have taken effect, and the ones after it are not run.

Sending several commands in one request is how the bot does one round trip per frame:

```
advance<TAB>1<TAB>Right
read<TAB>WRAM<TAB>32<TAB>4
```
```
ok<TAB>5179
ok<TAB>5c219909
```

## Commands

Numbers are decimal. Memory contents are lowercase hex, two digits per byte.

| Command | Arguments | Result | Notes |
|---|---|---|---|
| `ping` | | | |
| `info` | | same fields as the greeting | |
| `framecount` | | emulator frame count | |
| `domains` | | `name=size` pairs | Memory domains of the core, e.g. `WRAM=131072` |
| `read` | domain, address, length | hex bytes | Fails if the range is outside the domain |
| `write` | domain, address, hex bytes | | Changes memory. For setting up test situations; the bot never writes while playing |
| `advance` | frames, buttons | frame count afterwards | Runs that many frames with the buttons held. Buttons are comma-separated, may be empty |
| `save_slot` | slot (1 to 10) | | BizHawk quick-save slot |
| `load_slot` | slot (1 to 10) | frame count | |
| `save_file` | path | | Absolute path of a savestate file |
| `load_file` | path | frame count | |
| `screenshot` | path, [`overlay`] | | Writes a PNG of the game picture (256 by 224). With `overlay` as the second argument, it is BizHawk's window picture instead, at window size, with the overlay drawings on it |
| `reset` | | frame count (0) | Power-cycles the console. Cartridge save data is kept |
| `open_rom` | path | the `info` fields for it | Loads another ROM in place of the one running, from power-on. The bridge script keeps running |
| `speed` | percent (1 to 6400) | | 100 is real time |
| `draw_clear` | | | Removes all overlay drawings |
| `draw_text` | x, y, colour, background, text | | |
| `draw_line` | x1, y1, x2, y2, colour | | |
| `draw_box` | x1, y1, x2, y2, line colour, fill colour | | |
| `bye` | | | The bot is leaving; see below |

Button names: `Up` `Down` `Left` `Right` `A` `B` `X` `Y` `L` `R` `Start` `Select`.

Colours are `AARRGGBB` hex, for example `FFFF0000` for opaque red. An empty colour means the default (white for lines and text, none for fills and backgrounds). Drawing coordinates are game-screen pixels (256 by 224), and drawings stay on screen until `draw_clear`. They appear with the next frame that is emulated. The script turns off BizHawk's own on-screen messages, which would otherwise cover the drawings and show up in overlay screenshots.

## Lockstep

The emulator runs a frame only inside an `advance` command. Between requests it does not move, however long the bot takes, so a run is fully determined by its starting state and the buttons sent. Loading a savestate and repeating the same requests gives byte-identical memory.

Input lasts only for the frames of its own `advance`; nothing is held across commands.

## When the bot goes quiet or goes away

- **Thinking.** If no request arrives for about half a second, the bridge pauses emulation and keeps BizHawk's window responsive. The next `advance` unpauses it. If you pause BizHawk yourself, the bridge leaves it paused, and `advance` waits until you unpause.
- **Leaving.** `Bridge.close()` sends `bye`. If the bot crashes or is killed instead, the bridge notices within about a second. Either way it pauses, prints a line in the Lua Console, and waits.
- **Coming back.** While a bot is listening it keeps a small marker file in the temp folder (`alttp-bot-<port>.listening`). The waiting bridge watches for it and reconnects within about a second, sending a fresh greeting. Emulator state is untouched, so a new bot process can carry on where the last one stopped.

The bot's socket is set to close with a reset, never a graceful shutdown. This matters: BizHawk 2.11.1's receive call spins forever when the other side shuts down gracefully, freezing the emulator, but returns cleanly on a reset.

## Changing the bridge script

BizHawk loads `bridge.lua` once at start. After editing it, restart BizHawk, or toggle the script off and on in the Lua Console. If you change what commands mean, bump `PROTOCOL_VERSION` in both `bridge.lua` and `bridge.py`.
