# Going from one room or area to the next

[Path-finding](pathfinding.md) works inside one room or one overworld area. [`transitions.py`](../src/alttp_bot/transitions.py) leaves it: it lists the ways out that Link can reach, takes one, waits while the game brings the next place in, and says where he came out.

```python
from alttp_bot.transitions import Entrances, ExitKind, survey, take

entrances = Entrances.load(config.rom_path)
tiles = TileReader(OverworldTables.load(config.rom_path))

state = GameState.read(emulator)
exits = survey(emulator, state, tiles.update(emulator, state), entrances)
stairs = next(exit_ for exit_ in exits if exit_.kind is ExitKind.STAIRS)

arrival = take(emulator, stairs, tiles)
if arrival.arrived:
    arrival.place  # "room 0051"
```

## The ways out

`survey` reads what it needs and gives every exit Link can walk to from where he stands, quickest to reach first. `find_exits(reach, state, room, entrances)` is the same from parts already read.

| Kind | What it is | How it is found |
|---|---|---|
| `DOOR` | A door in a room's wall | The [room's](rooms.md) open doors that are within 128 pixels of the room's edge. A door further in joins two parts of the same room and is not an exit |
| `STAIRS` | A staircase to another room | The staircase [tiles](tiles.md), with somewhere to stand at one end |
| `HOLE` | A pit, indoors or out | Pit tiles with somewhere to stand beside them, or outdoors a ledge above them to jump off into them, as at Kakariko's well |
| `EDGE` | The edge of an overworld area, or of a room where a passage runs on into the next with no door | Each unbroken stretch of an area's edge that Link can walk to. Rock or water that splits an edge makes two exits. Indoors only the outermost line counts, and not where a doorway's tiles are, since the room's doors cover those |
| `ENTRANCE` | A doorway outdoors, into a building or cave | A table in the ROM. See [below](#doorways-outdoors) |
| `PASSAGE` | A place inside an area that leads out of it, as the water under the bridge by Link's house does | Nothing in the tiles shows it, so it is not found: the [world graph](world.md) says where it is and which way Link goes |
| `MIRROR` | The magic mirror, used in the Dark World | As for a passage: the world graph says where Link stands. He presses Y there, with the mirror on it, and again a second later if a hit lost the press |
| `PORTAL` | The portal the mirror leaves in the Light World, back to where it was used | Not found: the world graph has one for each edge by the mirror. Link is put down on it, and it takes him only once he has been off it, so `Crossing` steps off and on again if waiting does nothing |
| `WHIRLPOOL` | A whirlpool, which lets Link out of its partner on another screen | Not found either: the [world graph](world.md) says where it is. It draws him in only from about 12 pixels square, and swimming carries him past, so `Crossing` steers for its middle, allowing for his drift, until it has him. Any other whirlpool is [steered round](pathfinding.md) |

An `Exit` has:

| Field | Meaning |
|---|---|
| `kind` | One of the seven |
| `spot`, `layer` | Where Link stands to use it |
| `button` | The direction to walk from the spot to go through |
| `frames` | About how long the walk to the spot takes |
| `at` | Where the exit itself is: the middle of a door, the corner of a tile or block, the middle of an edge |
| `slot` | A door's number in its room |
| `leads_to` | The name of the place beyond, when it can be guessed. See [the next section](#where-an-exit-leads) |

## Where an exit leads

For most exits `leads_to` is `None`. Where a staircase, a hole, an edge or a doorway comes out is not worked out beforehand. It is found by going through. That is on purpose: in a randomized game a doorway can lead anywhere, and the bot should learn it, not assume it.

A plain door between two rooms is the exception. The game lays its rooms out on a grid 16 wide, and a door in a room's west wall usually leads to the room one to the west. So `leads_to` is that room. It is a guess. One door in the castle, in the west wall of room 0052, leads to room 0001 and not to 0051.

A door whose floor is the tile the game uses for a way outdoors gets no guess.

An `Arrival` therefore says two things apart: `arrived` (Link is somewhere new and in control) and `as_expected` (it is where the guess said, or there was no guess).

## Doorways outdoors

A doorway on the overworld is not a kind of tile. The game keeps a list of them: 129 entries, each an overworld area and a position in it. `Entrances.load(rom_path)` reads that list from your copy of the ROM, and `entrances.doors_in(area, grid)` gives the doorways of one area in world pixels.

Only the position is read. The list also says where each doorway leads, and that part is left alone.

Link walks up into a doorway, so its spot is the nearest place below it that he fits, and its button is up. Where there is nowhere below, the doorway is at the foot of an alley from the north, like the tavern's back door in Kakariko: its spot is the nearest place above it, and its button is down.

**Holes are not read from the ROM.** The game has a like list of holes, but the positions decoded from it did not match the game: the one for the hole into the castle's secret passage came out 128 pixels north of the real pit. So that list is not used. A hole that is open shows in the tiles as a pit and is found that way. A hole under a bush is not known until the bush is lifted.

## Going through

`take(emulator, exit, tiles)` steps the game until it is over and gives an `Arrival`. `Crossing` is the same thing one frame at a time, for a controller that has its own loop:

```python
crossing = Crossing(exit_)
...
buttons = crossing.update(game, grid, sprite_boxes(game))  # grid may be None
if crossing.done:
    arrival = crossing.arrival(game)
```

It does three things in turn.

1. **Walks to the spot**, with the path-finding [navigator](pathfinding.md#going-there).
2. **Pushes on** in the exit's direction until the place Link is in changes. It keeps the button held even when the game has taken hold of him. A pit only draws Link in while he keeps walking into it.
3. **Waits.** The game scrolls, or fades out and in, or drops Link from the ceiling. The wait ends when Link has been in control for three frames running and the new place's tiles can be read.

Two things can come up on the way and are dealt with:

- **A text box.** It is pressed past, on the way to the exit and on the far side. Pass `talk=False` to stop instead.
- **A place that changes twice.** Coming out of the secret passage the game reports one area for a few frames and then another. Only the place Link ends in counts.

It never raises. A crossing that fails says why in `arrival.problem`:

| Problem | When |
|---|---|
| `could not get to it: ...` | The walk to the spot failed, with the navigator's reason |
| `pushed at it for 300 frames and nothing happened` | Link is at the spot and the game will not take him |
| `a text box kept coming back: someone will not let Link by` | Ten seconds of text boxes without leaving |
| `Link died` | |
| `... was not ready after 900 frames` | The place changed and Link never got control |

The tile reader passed in notices the new place itself, so the same reader carries on. Link's position needs nothing done to it: the game's coordinates are world coordinates, indoors and out, and the [tile grid](tiles.md) of the new place is in the same ones.

`way_back(arrival, exits)` picks, from the exits of the new place, the one that leads back: the nearest that faces the other way. There is none after a hole.

## The tours

Two scenarios string exits together. Each leg names a kind of exit, and for a door its number; the exit itself is found from what the room or area holds when Link gets there. Arriving anywhere but where the leg says fails the attempt.

```sh
uv run alttp-bot scenario run tour --overlay --speed 100
```

**`tour`** starts in Link's house at the start of the game and makes twelve crossings through eight places:

| | From | By | To |
|---|---|---|---|
| 1 | Link's house | door | overworld 2C |
| 2 | overworld 2C | west edge | overworld 2B |
| 3 | overworld 2B | east edge | overworld 2C |
| 4 | overworld 2C | doorway | Link's house |
| 5 | Link's house | door | overworld 2C |
| 6 | overworld 2C | north edge | overworld 1B, a large area |
| 7 | overworld 1B | hole | room 0055, the secret passage |
| 8 | room 0055 | door | overworld 1B, the castle garden |
| 9 | overworld 1B | doorway | room 0061, the castle hall |
| 10 | room 0061 | staircase | room 0051, the throne room |
| 11 | room 0051 | staircase | room 0061 |
| 12 | room 0061 | door | room 0060 |

Between legs 6 and 7 it lifts the bush over the hole, and between 8 and 9 it cuts a bush in the garden hedge. Where those two bushes are is written into the scenario. On the way through the passage Link walks into his uncle, the text boxes are pressed past, and he comes away with the sword that cuts the second bush.

**`tour_castle`** starts at the castle's front door with two hearts and makes eleven crossings round the castle's ground floor, the throne room and the outer wall. Its rooms have guards in them.

## How it was checked

Under `pytest --emulator`:

- **Sixteen crossings from savestates**, one of each sort the first hours of the game have: doors between rooms, doors that lead outdoors, a door reached up a staircase and one on a room's other layer, a doorway that changes Link's layer, staircases up and down, edges of a small area and of a large one, and doorways into three buildings. Each arrives where expected, with Link in control and the new place's tiles read.
- **Out and back.** Out of Link's house and back in by `way_back`.
- **A guarded edge** (with `--reference`). East of Link's house in the rain a guard stops Link every time. The crossing ends with the text box problem.
- **A hole.** No hole is listed while the bush is on it. With the bush lifted the hole is listed, and Link drops through into the secret passage.
- **The `tour` scenario**, once.

Without the game, exits are found on rooms and areas drawn by hand, and a crossing is run on the small made-up game that the walking tests use.

Run by hand, 20 attempts each from varied start frames:

| Scenario | Result |
|---|---|
| `tour` | 20 out of 20, in 5,726 to 5,821 frames, about a minute and a half of play |
| `tour_castle` | 5 of the first 12, and then it was stopped. All seven failures were `Link died`, in guarded rooms. No crossing failed for any other reason |

## What has not been checked, and what is missing

- **Ten different rooms.** The issue's "done when" asks for a tour through 10 connected rooms. `tour` makes twelve crossings, but through eight different places. More rooms are in reach only through guarded ones.
- **Guards.** Nothing here fights or dodges. A crossing through a guarded room can end with `Link died`, and in `tour_castle` it often does.
- **Where a door leads** is a guess from the grid of rooms, and one castle door is known to break it. Nothing yet remembers what was learned on arrival. The [world graph](world.md) is a map of which exit leads where, but it is written by hand and checked against the game, not learned.
- **Doors that are not open.** Locked, shuttered and bombable doors are not exits until they open. Opening them is later work.
- **Holes indoors.** Pits inside a room are listed as exits, but none has been dropped through. The first hours of the game have none.
- **Holes under bushes** are not known beforehand, since the ROM's list of holes could not be decoded reliably.
- **Edges of a large area.** An edge is one exit per unbroken stretch. A large area's edge can lead to two different areas along one stretch, and that is not told apart.
- **Spiral staircases** are listed as staircases and have not been tried. The castle has none on this route.
- **Warp tiles, the mirror and its portal** are not found by `find_exits`: only the [world graph](world.md) knows of them. The flute is an [action](items.md), and a way from anywhere in the graph.
- **The Dark World and the Eastern Palace.** No savestate reaches them yet.
- **Savestates.** The tours start from a savestate, which is a [testing convenience](scenarios.md). Nothing in a crossing loads one.
