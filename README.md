# alttp-bot

A bot that plays *The Legend of Zelda: A Link to the Past* on its own.

It runs in Python, controls the [BizHawk](https://tasvideos.org/BizHawk) emulator through a small Lua bridge, reads the game's state directly from memory, and decides what to do with pathfinding and a goal-driven planner.

- **First target:** from a cold boot, escape Hyrule Castle and clear Eastern Palace with no human input.
- **End goal:** play item-randomizer seeds, where chest contents are shuffled.

Status: the bot escapes Hyrule Castle from a cold boot. See the [roadmap](https://github.com/elevow/alttp-bot/issues/37) for the plan and progress.

## Results

From power-on to the sanctuary with Zelda, with no savestate and no human input: `alttp-bot run escape --repeat 10`, ten runs in a row, each with different random numbers.

| milestone | succeeded | in-game time | deaths | hearts lost |
| --- | --- | --- | --- | --- |
| Escape Hyrule Castle | 10 of 10 | 8:44 to 13:04, 10:26 in the middle | 6 in all, in 4 runs | 2.25 to 13 a run, 6.6 on average |

Time is counted in frames from the reset at 60.1 a second, since the game keeps no clock. [Whole runs](docs/runs.md) has each run, how they are measured and replayed, and what falls short.

## Architecture

```
BizHawk + Lua bridge  <--socket-->  Emulator client
                                        |
                                    Perception   memory -> game state, sprites, collision, room objects
                                        |
                                    Planner      goals, dungeon solver, item logic
                                        |
                                    Skills       navigate, fight, interact, use item
                                        |
                                    Controller   button presses per frame
```

## Quick start

Requires Windows, Python 3.12+, [uv](https://docs.astral.sh/uv/), BizHawk 2.11.1, and your own copy of the ROM. The [setup guide](docs/setup.md) walks through all of it.

```sh
uv sync
cp config.example.toml config.toml   # then edit the paths
uv run alttp-bot verify-rom          # check the ROM is the right revision
uv run alttp-bot launch              # start BizHawk with the game and the bridge
```

## Development

```sh
uv run pytest             # tests that do not need an emulator
uv run pytest --emulator  # also run tests that drive a live BizHawk (starts it if needed)
uv run pytest --emulator --journeys -m "not journey or gate"  # the gate before each commit
uv run pytest --emulator --journeys     # and the long end-to-end journeys
uv run pytest --emulator --reference    # and the fixed facts read from the game
uv run pytest --emulator --reliability  # and every scenario as often as its issue's bar asks
uv run ruff check         # lint
uv run ruff format        # format
uv run mypy               # type check
```

The live tests come in tiers. `--emulator` runs each repeated scenario three times, two to succeed (or all three where the issue asks for every run), and leaves out the long journeys and the reference tests: it is the everyday check of what the bot does, and took 54 minutes. `--reference` adds the 92 tests of fixed facts read from the game (what each savestate's sprites, tiles and rooms read as, Link's speeds, the sword's hitbox, the bridge and the harness), about 8 minutes on their own; they change only when the code that reads them does, so run them when it does. `--journeys` adds the tests that play long stretches of the game, from the cold-boot opening and power-on to the sanctuary, on every randomizer seed: about an hour and a half more.

The gate before each commit is the everyday tier and one journey marked `gate`: the collect loop on seed 6v1abk3dv7, about an hour in all, with any journey the change touches run by name as well. The rest run every night: `scripts/nightly.py` runs `--emulator --journeys --reference`, keeps each seed's save data first and puts back any a test left changed, and stops after three new failures: tests listed in `tests/known_failures.txt` still run and are reported, but do not count. A night is stopped after ten hours, which may not be enough for every test, so each starts at the test the last one did not reach, goes on to the end, and then goes back to the beginning for the rest; `runs/nightly/left.txt` lists the tests still to run, and deleting it starts from the first again. Each failure's reason goes in `runs/nightly/<date>/failures.txt` as it happens, and at the end it writes `runs/nightly/<date>/report.txt` (passed or failed, the commit and any uncommitted changes, the failures and the 40 slowest tests), with `runs/nightly/latest.txt` naming the newest. A Windows scheduled task, "alttp-bot nightly tests", starts it at 2am while you are logged on, or as soon after as the PC is on. Read the report before starting the day's work. `--reliability` runs everything, the reference tests included, with each scenario repeated as often as its issue's bar asks and the power-on run's replay checked; it takes about three and a half hours, and is for closing an issue or a milestone.

Bot code talks to the game through the [`Emulator` interface](docs/emulator.md), which has a real implementation and a replay-based fake for tests. Underneath, a small Lua script inside BizHawk speaks the [bridge protocol](docs/bridge-protocol.md).

Everything the bot knows about where the game keeps its state is in the [memory map](docs/memory-map.md), which is checked against the real game. Decision code reads one immutable [game state](docs/gamestate.md) per frame, built from that map. The state says what [kind of screen](docs/screens.md) the game is on and whether Link can act, and the same page covers waiting for the game and the events worked out from it. It also lists the [sprites](docs/sprites.md) in the room: enemies, people and pickups, each with a name, a category and a hitbox. The ground they stand on is a [grid of tiles](docs/tiles.md) read from the game's own data: walls, water, ledges, doors and the rest, for rooms and for the overworld. Indoors it also lists the room's [doors, chests, pots and torches](docs/rooms.md), and which of them have been opened or taken.

On top of that reading sits the first thing that acts: [walking](docs/movement.md) Link to a pixel, or through a list of waypoints, and turning him on the spot. [Path-finding](docs/pathfinding.md) gives it the waypoints: a route across a room or an overworld area, round walls and sprites, over stairs and off ledges, and the answer to what can be reached at all. [Transitions](docs/transitions.md) go from one room or area to the next: through doors, up staircases, down holes, off the edge of an overworld area and in at a doorway, each time confirming where Link came out. The [world graph](docs/world.md) joins those into routes across many rooms: regions and the edges between them, kept as data with what each edge needs, a planner, and a validator that walks every edge in the game. When any of this gets stuck, [recovery](docs/recovery.md) notices and tries the next thing: plan again, back off, read the tiles again, go another way, and in the end stop with a reason and never hang. And [combat](docs/combat.md) kills what is in the way with the sword: a model of where the blade reaches on each frame of a swing, where to stand, when to swing, and when to step back. [Staying alive](docs/survival.md) decides between the two: a danger field keeps a walk clear of enemies, one standing in the only way is fought, low health sends Link to hearts and pots first, and after a death the game over menu is answered and the journey planned again. The things in a room are worked by [single actions](docs/interact.md): open a chest, lift or cut what hides something, push a block, unlock a door, pick up what a guard dropped, talk to someone. Each reads from the game what it got and assumes nothing about it. [Items](docs/items.md) work the same way: one is put on Y through the item menu and checked, and then the lamp lights a torch, the boomerang stuns or fetches, the bow shoots along a line, and a bomb is put down or thrown while Link gets clear. Which of these to turn on an enemy is in the [tactics table](docs/tactics.md): a weapon and a way in for each kind, or a note to keep away, with a scenario for every enemy between Link's house and the end of the Eastern Palace. Over all of it sit [goals](docs/goals.md): an errand is a stack of them, each with a test of success, a precondition, a budget and a failure handler, and an executor that lets a fight or low health take over, and plans again after a death or a wrong turn. The first whole errand is [the opening](docs/opening.md): from power-on it makes a file, gets Link out of bed, and checks the chest in his house and the man under the castle until it has a sword, reading from the game what each gave. Then [the castle](docs/castle.md): down through its dungeon to free Zelda, fighting the guards for their keys and the ball-and-chain trooper for the big key, and out with her behind the throne room's shelf and through the dark sewers to the sanctuary. A [whole run](docs/runs.md) plays them one after another from power-on, measures it, and keeps a replay of it from power-on. The same run plays on [randomizer seeds](docs/randomizer.md), with `--rom`: the ROM's changes to the game's rules are read from its code, and what each chest and person gave is read from the game. Every place an item can be is in the [location table](docs/locations.md): where it is, how it is had, and what in the save data marks it as had, checked against the seeds' ROMs and spoiler logs. The [item logic](docs/logic.md) says which of those places can be had with what Link has, by the randomizer's own rules, and plays each seed out sphere by sphere just as its spoiler log does. Over it, the [collect loop](docs/collect.md) chooses the next check by the logic, the walk and what it is worth, asks again after every check, knows when the game can be won, and keeps what it has learned so a run goes on after a crash.

Behaviours are developed against savestates, not playthroughs: a [scenario](docs/scenarios.md) starts from a named savestate, runs a behaviour many times with varied timing, and reports how often it succeeded.

```sh
uv run alttp-bot benchmark                          # how fast the emulator can be stepped on this machine
uv run alttp-bot scenario run leave_house --repeat 20   # success rate; failures are saved as replays
uv run alttp-bot run escape --repeat 10             # from power-on to the sanctuary, ten times
uv run alttp-bot --rom <seed.sfc> collect           # play a seed with the collect loop; again to go on
uv run alttp-bot replay runs/<folder>/<file>        # play one back exactly
uv run alttp-bot log runs/<folder>/<file>           # what the bot saw, wanted and pressed
```

Every attempt is logged, and `--overlay` draws the bot's goals and decisions on the game picture. [Seeing what the bot is doing](docs/debugging.md) covers the log, the overlay, jumping from a log line to that moment in the game, and GIF capture.

## ROM

No ROM is included, and none may be committed: ROM files, savestates, and local config are git-ignored. You need your own legally dumped copy of the game. The project targets the Japanese v1.0 revision, which is the base the item randomizer builds on; `alttp-bot verify-rom` checks that you have the right one.
