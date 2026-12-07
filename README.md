# alttp-bot

A bot that plays *The Legend of Zelda: A Link to the Past* on its own.

It runs in Python, controls the [BizHawk](https://tasvideos.org/BizHawk) emulator through a small Lua bridge, reads the game's state directly from memory, and decides what to do with pathfinding and a goal-driven planner.

- **First target:** from a cold boot, escape Hyrule Castle and clear Eastern Palace with no human input.
- **End goal:** play item-randomizer seeds, where chest contents are shuffled.

Status: early scaffolding. See the [roadmap](https://github.com/elevow/alttp-bot/issues/37) for the plan and progress.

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
uv run ruff check         # lint
uv run ruff format        # format
uv run mypy               # type check
```

The bot talks to BizHawk through a small Lua script; the [bridge protocol](docs/bridge-protocol.md) describes the commands.

## ROM

No ROM is included, and none may be committed: ROM files, savestates, and local config are git-ignored. You need your own legally dumped copy of the game. The project targets the Japanese v1.0 revision, which is the base the item randomizer builds on; `alttp-bot verify-rom` checks that you have the right one.
