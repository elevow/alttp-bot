# Savestates, scenarios and replays

Behaviours are developed and tested against savestates, so trying a change takes seconds and not a playthrough. Three pieces make that work:

- **The savestate library** holds named starting points, such as `links_house`.
- **A scenario** runs one behaviour from one savestate and decides whether it succeeded.
- **A replay** stores a run as its starting savestate plus the buttons held on every frame, which is enough to reproduce it exactly.

## The savestate library

Savestates live in the `states` folder, with a `manifest.json` that describes each one: its file, a description, the frame it was taken on, and a hash of the file. The folder is git-ignored because savestates contain game data. Set a different location with `[data] states` in `config.toml`.

```sh
uv run alttp-bot state list
uv run alttp-bot state new-game                       # play from power-on, in a new file; saves links_house
uv run alttp-bot state save castle_entrance --description "Outside the castle, in the rain"
uv run alttp-bot state load castle_entrance
```

`state save` saves whatever BizHawk is showing right now. To add a state, play to the spot by hand in the BizHawk window, then run `state save`. The bridge pauses the game whenever no bot is connected, so unpause it in BizHawk first. Names use lower-case letters, digits and underscores. Saving under an existing name replaces that state, and replays made from the old one will then refuse to play.

`alttp-bot state build` makes the [castle fixtures](sprites.md#the-castle-fixtures) by replaying a recorded route from `links_house`, so they need no playing by hand.

In code, [`StateLibrary`](../src/alttp_bot/states.py) does the same: `library.save(emulator, name, description)` and `library.load(emulator, name)`.

## Scenarios

A [`Scenario`](../src/alttp_bot/harness.py) has a name, a starting savestate, a behaviour, a success test, and a frame budget. Scenarios are registered in [`scenarios.py`](../src/alttp_bot/scenarios.py):

```python
register(
    Scenario(
        name="leave_house",
        description="Walk out of Link's house onto the overworld",
        state="links_house",
        behaviour=_leave_house,
        success=_on_overworld,
        frame_budget=600,
    )
)
```

- **`behaviour`** is called once per attempt and returns a controller. The controller is called once per frame with the emulator and returns the buttons to hold for the next frame. Making a new controller per attempt means a behaviour can keep state without it leaking between attempts. It is given a `Trace`, which it uses to [report its goals and decisions](debugging.md#reporting-from-a-behaviour).
- **`success`** is checked before every frame. The attempt ends as soon as it is true.
- **`frame_budget`** is how many frames the behaviour gets. Running out is a failure. So is an exception raised by the behaviour; an emulator or bridge error stops the whole run instead.

The first two scenarios, `leave_house` and `open_house_chest`, play a fixed list of inputs and cannot react to anything. They exist to prove the harness on the real game. `walk_house` and `walk_to_house_chest` are the first that read the game as they go: they [walk Link](movement.md) through waypoints. `find_house_chest`, `cross_castle_west` and `climb_to_hall_landing` go further and [find their own way](pathfinding.md) to something in the room. `tour` and `tour_castle` string [exits](transitions.md) together, a dozen in a row. `travel_to_castle` plans its own route across the [world graph](world.md) and follows it, [getting unstuck](recovery.md) as it goes. The four `fight_…` scenarios [kill the guards](combat.md#scenarios) in a room with the sword. `sneak_through_hall`, `careful_through_west`, `recover_on_the_way` and `continue_after_death` are about [staying alive](survival.md#scenarios). Eleven more each do one [thing to something in a room](interact.md#scenarios): a chest, pots, bushes, a sign, a heart, a guard's key, a locked door, the uncle. Seven use an [item](items.md#scenarios); five of those start from test kits with items written into memory. Nineteen deal with one kind of [enemy](tactics.md#scenarios) each, by the tactics table; sixteen of those start from test kits with the enemy written into an emptied room. Two carry out a [goal](goals.md#scenarios) of three steps, one of them with a failure put in the middle, two [free Zelda](castle.md) from the moment Link has his sword, and one takes her [out to the sanctuary](castle.md#out-to-the-sanctuary). Later issues add one scenario per real behaviour.

### Running one

```sh
uv run alttp-bot scenario list
uv run alttp-bot scenario run leave_house --repeat 20
```

```
    1  ok       250 frames
    2  ok       251 frames
  ...
leave_house: 20/20 succeeded (100%); frames to succeed: min 250, max 251
```

A replay of every failed attempt is saved to a new folder under `runs`, named for the scenario and the time, with a log of the attempt beside it. Add `--save-all` to keep the successful attempts too. [Seeing what the bot is doing](debugging.md) covers reading the log, jumping to a moment in a replay, the on-screen overlay, and GIFs.

### How repeats differ

The emulator is deterministic, so the same savestate and the same inputs always play out identically. To make repeats into different attempts, each one idles before the behaviour starts: attempt 1 for no frames, attempt 2 for 7, attempt 3 for 14, and so on. The game's random numbers depend on its frame counter, so enemies and timing play out differently each time. The idle frames are part of the replay but do not count against the frame budget.

This means a success rate is repeatable: running the same command twice gives the same result, attempt by attempt. A change in the rate comes from a change in the code.

## Replays

A replay is a small JSON file: the scenario and savestate names, a hash of the savestate file, the inputs as runs of `[buttons, frames]`, whether the attempt succeeded, and a hash of work RAM at the end.

```sh
uv run alttp-bot replay runs/leave_house-20261207-073429/leave_house-003-fail.replay.json
```

This loads the savestate, plays the inputs, and checks that work RAM ends up exactly as it did in the original run. BizHawk is left at the end of the run so you can look at what went wrong. A replay refuses to play if its savestate has been replaced since, because it would not reproduce.

To record your own runs in code, wrap the emulator in [`InputRecorder`](../src/alttp_bot/replay.py). It behaves as the emulator and remembers the buttons of every frame.

### Memory dumps for the fake emulator

Add `--dump` to a replay to also record all of work RAM on each frame, as a [recording](emulator.md#recordings-and-the-fake-emulator) that `FakeEmulator` can play without BizHawk:

```sh
uv run alttp-bot replay <replay file> --dump recordings/leave_house.rec --dump-frames 300
```

`--dump-frames` limits how many frames are recorded, from the start of the run; the default is 600. Each recorded frame takes about 30 ms and 128 KB of memory while recording, so keep dumps to the stretch a test needs.

## In tests

Tests that need the real game are marked `needs_emulator` and run only with `pytest --emulator`. Among them, those that check a fixed fact read from the game, or the plumbing to it, are also marked `reference` and run only with `--reference` (or `--reliability`): what a savestate's sprites, tiles and rooms read as, Link's walking speeds, the bridge and the harness. They can change only when the code that reads them changes, so they are run when it does, not for every piece of new work. Two fixtures load savestates:

```python
pytestmark = pytest.mark.needs_emulator


def test_from_the_house(emulator: BizHawkEmulator) -> None: ...  # the game at links_house


def test_from_anywhere(emulator_at: Callable[[str], BizHawkEmulator]) -> None:
    emulator = emulator_at("castle_entrance")
```

`emulator_at` skips the test if the library has no state of that name, since savestates are not in git and each machine has its own. `links_house` is the exception: it is made automatically by playing a new game. The `fixtures` fixture gives the library with the castle savestates built as well.

To test the harness itself without BizHawk, the tests use a small made-up game, [`ToyEmulator`](../tests/toy.py).
