# The emulator interface

Everything above the bridge talks to the game through one small interface, `Emulator`, defined in [`src/alttp_bot/emulator.py`](../src/alttp_bot/emulator.py). There are two implementations:

- **`BizHawkEmulator`** runs the real game in BizHawk over the [bridge](bridge-protocol.md).
- **`FakeEmulator`** replays memory recorded from the real game, so tests can run without an emulator.

Write bot code against `Emulator`, never against one of the implementations, and it can be tested with either.

## Using it

```python
from alttp_bot.config import load_config
from alttp_bot.emulator import BizHawkEmulator, Button

with BizHawkEmulator.open(load_config()) as emulator:  # starts BizHawk if needed
    emulator.step(Button.RIGHT | Button.B, frames=30)
    x = int.from_bytes(emulator.read(0x7E0022, 2), "little")
```

| Member | What it does |
|---|---|
| `frame` | Frames emulated since power-on |
| `step(buttons, frames=1)` | Run frames with those buttons held |
| `read(address, length)` | Read work RAM |
| `read_many(ranges)` | Read several `(address, length)` ranges from the same frame |
| `step_and_read(buttons, ranges, frames=1)` | Step, then read, in one round trip. Use this in per-frame loops |
| `save_state(path)` / `load_state(path)` | Save or restore the complete emulator state |
| `screenshot()` | The game picture as PNG bytes |
| `reset()` | Power-cycle the console |

`BizHawkEmulator` also has `poke(address, data)`, which changes the game's memory. It exists to set up situations for tests, such as a hit that Link's house has nothing to deliver. It is deliberately not part of the `Emulator` interface, so playing code written against that interface cannot cheat, and a test fails if anything under `src` calls it.

`BizHawkEmulator` also has `set_speed(percent)`: 100 is real time and 6400 is the maximum. Its `screenshot(overlay=True)` returns BizHawk's window picture with the [debug overlay](debugging.md#the-overlay) drawn on it.

**Buttons** are a flag enum: `Button.A`, `B`, `X`, `Y`, `L`, `R`, `START`, `SELECT`, `UP`, `DOWN`, `LEFT`, `RIGHT`, combined with `|`. `Button.NONE` presses nothing. Buttons are held only for the frames of their own `step`.

**Addresses** are SNES bus addresses in work RAM, `$7E0000` to `$7FFFFF`, because that is how community memory maps for the game are written. Link's X coordinate at `$7E0022` is read as `emulator.read(0x7E0022, 2)`. Anything outside work RAM raises `ValueError`.

**The emulator never runs on its own.** It advances only inside `step` and `step_and_read`, so the same starting state and the same inputs always give the same result.

## Recordings and the fake emulator

A `Recording` is all of work RAM on a run of consecutive frames, with the input that led to each frame.

```python
from alttp_bot.emulator import FakeEmulator, Recording

recording = Recording.capture(emulator, inputs=[Button.RIGHT] * 60)  # from the real game
recording.save(path)

fake = FakeEmulator(Recording.load(path))  # later, with no emulator
fake.step(Button.RIGHT)
fake.read(0x7E0022, 2)
```

The fake emulator only replays. Stepping moves to the next recorded frame whatever buttons are passed, and stepping past the end is an error. It keeps the buttons it was given in `inputs_seen`, so a test can check what the code under test tried to press. It has no picture, so `screenshot()` raises `EmulatorError`.

That makes it right for testing code that *reads* the game (parsing memory into game state, detecting transitions) and wrong for testing code whose inputs change what happens next. Test that against the real emulator, with `pytest --emulator`.

Recordings store each frame as its difference from the previous one and compress well: a few kilobytes per frame of gameplay. Capturing costs about 30 ms per frame, because reading all 128 KB of work RAM is slow.

Recordings and savestates contain game data, so do not commit them.

## Speed

`alttp-bot benchmark` measures how fast the emulator can be stepped, then puts it back as it found it. On the development machine, with BizHawk 2.11.1 and the BSNES core:

| | Bytes read per frame | Frames per second | Times real time |
|---|---|---|---|
| Many frames per request | 0 | 280 | 4.6 |
| One frame per request | 0 | 260 | 4.4 |
| One frame + typical read | 5,376 | 190 | 3.2 |
| One frame + heavy read | 13,568 | 135 | 2.3 |

The "typical read" is the first 4 KB of work RAM (Link, sprites, and other live state) plus the save data block. The "heavy read" adds both layers of a dungeon room's collision map.

What these numbers say:

- **The emulator core sets the ceiling**, at a little under five times real time. Turning off sound or skipping drawn frames made no measurable difference. Turning off rewind was worth several percent, so the launcher does that.
- **The bridge itself is cheap.** Going from 600 frames in one request to one request per frame costs under 10%.
- **Addresses come from one place.** Code reads named entries of the [memory map](memory-map.md), never an address of its own.
- **Reading memory is the cost to watch**: about 0.25 ms per kilobyte, spent inside BizHawk fetching the bytes from the core. Read what changes every frame on every frame, and read large, slow-changing tables such as collision maps only when the room changes.
