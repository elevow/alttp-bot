# The ground: tiles and what can be walked on

The [game state](gamestate.md) says where Link and the [sprites](sprites.md) are. [`tiles.py`](../src/alttp_bot/tiles.py) says what the ground around them is made of: floor, wall, water, ledge, door and so on. It reads this from the game's own data, so it is what the game itself checks when Link walks.

```python
from alttp_bot.tiles import OverworldTables, TileReader

tables = OverworldTables.load(config.rom_path)  # once
reader = TileReader(tables)
...
grid = reader.update(emulator, game)  # once a frame
if grid and grid.box_is_safe(game.link.body):
    ...
```

`alttp-bot state show castle_west --tiles` prints the part of the grid that is on screen:

```
#####...##    ####    ##...#####
#####.pp#L            L#pp.#####
#####...#L            L#...#####
#####...##LLLLLLLLLLLL##...#####
#####...################...DDDDD
#####......................DDDDD
```

## The grid

A `TileGrid` covers one indoor room, or one overworld area. Its tiles are 8 pixels square. It is asked about points in the same [world coordinates](gamestate.md#positions) as every position, so no conversion is needed.

| Call | Gives |
|---|---|
| `grid.type_at(x, y, layer)` | The game's own number for the tile at a point |
| `grid.terrain_at(x, y, layer)` | That number as a `Terrain` |
| `grid.solid_at(x, y, layer)` | Whether Link cannot walk into it |
| `grid.safe_at(x, y, layer)` | Whether Link can stand there with nothing happening to him |
| `grid.box_is_safe(box, layer)` | The same for every tile under a box, such as `game.link.body` |
| `grid.covers(x, y)` | Whether the point is on the grid at all. Anything off it counts as wall |
| `grid.tiles(layer, box)` | Every tile as (x, y, type), in a box if one is given |
| `grid.runs(wanted, layer, box)` | Rectangles covering the tiles a test picks out, for drawing |
| `grid.count(terrain, layer)` | How many tiles of one terrain there are |
| `grid.render(layer, box)` | The text picture above |

An overworld area is 512 or 1024 pixels square and has one layer. A room is 512 pixels square and has two, described [below](#rooms-with-two-layers).

## Terrain

The game has about 150 tile types. `terrain(type)` sorts them into these:

| `Terrain` | In the text picture | Solid | Safe | Notes |
|---|---|---|---|---|
| `FLOOR` | `.` | | yes | |
| `WALL` | `#` | yes | | Also fences, statues, tree trunks and anything else that just blocks |
| `SLOPE` | `/` | yes | | A wall cut diagonally across the tile. Link can overlap the open half |
| `DEEP_WATER` | `~` | | | Needs the flippers |
| `SHALLOW_WATER` | `,` | | yes | |
| `PIT` | `O` | | | |
| `SPIKES` | `^` | | | |
| `ICE` | `i` | | | |
| `LEDGE` | `L` | | | Link jumps off it. See `direction` |
| `STAIRS` | `=` | | | Stairs of every kind, between layers or between rooms |
| `DOOR` | `D` | | | A doorway. Walking in leaves the room |
| `CLOSED_DOOR` | `X` | yes | | A door that is locked, shut, or not yet bombed open. See [room objects](rooms.md) |
| `GRASS` | `"` | | yes | Tall grass |
| `DIGGABLE` | `:` | | yes | Ground the shovel works on. Most open ground outdoors |
| `LIFTABLE` | `b` | yes | | Bushes, rocks and signs |
| `MOVABLE` | `p` | yes | | A pot, a hammer peg or a push block. The type does not say which |
| `BREAKABLE` | `k` | yes | | Rocks to dash into |
| `CHEST` | `C` | yes | | |
| `CONVEYOR` | `c` | | | See `direction` |
| `SWITCH` | `s` | | | Floor switches and star tiles |
| `WARP` | `w` | | | |
| `PEG_DOWN`, `PEG_UP` | `_`, `I` | up only | down only | The pegs a crystal switch raises and lowers |
| `TORCH` | `t` | yes | | |
| `CRACKED_FLOOR` | `x` | | yes | Floor a bomb opens |
| `RUPEES` | `$` | | yes | |
| `OVERLAY` | space | | | Nothing on this layer here. See below |
| `WATER_LADDER`, `RAIL`, `OTHER` | `H`, `r`, `?` | | rail only | Things the first dungeon does not have |

"Solid" and "safe" are two separate questions. A wall is solid. A pit is neither: Link can walk into it, and should not. Path-finding wants safe tiles; knowing why Link has stopped wants solid ones.

`direction(type)` gives the way a ledge is jumped off, or a conveyor carries, as steps right and down: `(0, 1)` is south. Outdoors the game has a type for each of the eight ways. Indoors it uses only two of them, one for an edge that runs east to west and one for an edge that runs north to south, so indoors the direction does not say which side is the high one.

The issue for this work also asked for "moving floor". The game has no tile type for that, so it is not here.

## Rooms with two layers

A room keeps two grids, `UPPER` and `LOWER`. Link is on one of them at a time, given by `game.link.layer`, and only that one's tiles affect him. Stairs and ledges move him between them.

Where a layer has nothing of its own, it holds `OVERLAY`. In the room west of the castle's hall, a walkway runs around a sunken floor: the upper layer has the walkway, with `OVERLAY` over the sunken part, and the lower layer has the sunken floor. A room with one layer, such as Link's house, has a lower layer that is all `OVERLAY`. In a few rooms the lower layer is plain floor outside its real part, so do not take the lower layer as a map of where Link can go unless he is on it.

## Where the data comes from

Indoors, the game keeps one byte for each tile of each layer, and that byte is the type. The grid is those two blocks of memory as they are.

Outdoors there is no such table. The game keeps the picture of the area as 16-pixel blocks, and when it needs a tile's type it looks the block up in one table in the ROM to get four tiles, and the tile up in a second table to get its type. `OverworldTables` holds those two tables and does the same lookup for the whole area. It reads them from your own ROM file, the one named in `config.toml`; nothing from the ROM is in this repository.

Screen 80 is one map with several places on it that have no way between, such as the Master Sword's grove and the hobo's camp under the bridge. There the grid is cut down to the part the picture scrolls over (`VIEW_LIMITS`), which is the place Link is in.

The addresses are in the [memory map](memory-map.md), with the area's edges that the game keeps beside its map.

## Keeping it current

The tiles change as the game is played. Lifting a bush leaves behind whatever was under it, which for one bush by the castle is a hole. So `TileReader.update` reads the grid again when Link arrives somewhere and every 30 frames after that; `reader.invalidate()` makes the next update read at once. A read is 8 KB, which is why it is not done on every frame. While the game is loading a place, or showing a menu or text, `update` gives `None`.

## Seeing it

The `collision` layer of the [overlay](debugging.md#the-overlay) shades the tiles on screen: walls red, pits and deep water and spikes blue, ledges yellow, things to lift or push or open green, doors and stairs cyan. Floor is left clear. Indoors it shows the layer Link is on.

```sh
uv run alttp-bot scenario run leave_house --overlay collision,hitboxes
```

## How it was checked

There are now 14 savestates, in seven different places. Twelve come from a longer [castle route](sprites.md#the-castle-fixtures) and one from a short second route that starts where the first one passes through the castle's hall.

| Savestate | Place | What it has |
|---|---|---|
| `links_house` | room 0104 | Walls, pots, a chest, a door; one layer |
| `house_door` | overworld 2C | A 512-pixel area: ledges facing every way, slopes, bushes |
| `castle_gate` | overworld 1B | A 1024-pixel area: the moat, a bridge, a ledge, fences |
| `secret_bush` | overworld 1B | Bushes, slopes down to the water, tall grass |
| `secret_passage` | room 0055 | Shallow water |
| `castle_uncle` | room 0055 | A corridor; a room with a lower layer Link does not use |
| `castle_guard`, `castle_heart` | room 0055 | A chest on a platform, stairs, pots, a torch |
| `castle_courtyard` | overworld 1B | A walled garden: trees, bushes, tall grass |
| `castle_door` | overworld 1B | The castle's front steps |
| `castle_hall` | room 0061 | Two layers: balconies over the hall |
| `castle_west` | room 0060 | Two layers: a walkway around a sunken floor |
| `castle_rampart` | overworld 1B | The top of the castle wall |
| `castle_throne` | room 0051 | Two layers, with Link on the lower one |

Three kinds of check were made.

**By eye.** For 13 of the 14 (all but `castle_guard`, which is the same room as `castle_heart` a moment earlier), a picture of the game was taken with the grid shaded over it and compared with what the picture shows. They all matched: every wall, pot, chest, bush, ledge, stair and door was shaded, and nothing else was. The pictures hold the game's graphics, so they are not kept in the repository; `--overlay collision` makes them again.

**By walking.** Under `pytest --emulator --reference`, Link is walked up, down, left and right from each savestate, about 4,000 frames in all. On every frame his body must not be inside a tile the grid calls a wall, bush, pot, chest or torch. Whenever he stops with the button still held, a tile just ahead of him must be something other than safe ground. This is the check that the grid is in the right place to the pixel, and that Link's body really is the 16 by 16 box the bot takes it to be.

**By counting.** The tests hold the number of tiles of each kind that are on screen in several savestates, as seen in the pictures: 12 pot tiles and 4 chest tiles in the house, 51 tiles of moat at the gate, and so on. They also lift the bush over the secret passage and check that its four tiles turn into the hole.

## What has not been checked

- **Most terrain.** The first hours of the game have no conveyors, spike floors, ice, pegs, switches, warps or cracked floors. Those rows of the table come from the [disassembly's](memory-map.md) list of tile types and have not been seen.
- **Whether `safe` is right for every terrain.** It is this project's judgement, checked only for the terrain in the savestates above. Deep water is not safe ground even with the flippers: a route says when it is swum.
- **Ledge directions.** Outdoors, the south-facing ledge below Link's house is the only one Link has jumped off. The diagonal ones are untested.
- **Closed doors.** The game's code makes a door that is not open out of its own tile types, which the grid calls `CLOSED_DOOR`. No savestate has a closed door yet, so this has not been seen.
- **Pots, pegs and blocks** share their types on the grid. The [room's object list](rooms.md) tells them apart.
- **Sprites that block.** A guard standing in a gateway is not in the grid. [Path-finding](pathfinding.md#sprites-and-other-things-in-the-way) adds sprites itself.
- **The Dark World and the Eastern Palace.** No savestate reaches them yet.
- **Sixteen tiles in the castle's hall have the type for a pit.** They are sealed inside four pedestals, where Link cannot reach, so it makes no difference, but it is not known why they are there.
- **Health in the later savestates.** Guards hit Link on the way into the castle, so `castle_door` onwards start with two hearts or fewer.
