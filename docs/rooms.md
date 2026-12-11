# Room objects and what has been done

The [tile grid](tiles.md) says what the ground is. [`rooms.py`](../src/alttp_bot/rooms.py) says what is in an indoor room that Link can do something with, and what he has already done: its doors, chests, pots, push blocks, torches and switches, and the room's saved flags.

```python
from alttp_bot.rooms import read_room

room = read_room(emulator, game, grid)  # grid is the room's tile grid
for chest in room.unopened_chests:
    ...
for door in room.closed_doors:
    if door.kind is DoorKind.SMALL_KEY and game.inventory.keys:
        ...
```

`alttp-bot state show castle_heart --room` prints it:

```
room     0055, flags 000F
door   0: open (02) in the north wall at (2688,2888), layer 0, open
door   1: open (00) in the south wall at (2688,3040), layer 0, open
chest  0: chest at (2944,2912), closed
thing  0: pot at (2968,2952)
thing  1: pot at (2968,2968)
torch  0: at (2880,2944), unlit
```

Positions are in the same [world coordinates](gamestate.md#positions) as everything else. There are no room objects outdoors.

## Doors

The doors are read from the list the game makes when the room loads, up to its first empty place. The word beside it that says how many there are is used for other things later. It reads 0 once Link has stood in a doorway or read a text box, and one door fewer after a bomb has gone off. So it is not used. In every savestate where that word is still whole, the list ends at the count it gives. Past the empty place are leftovers from the rooms before.

| Field | Meaning |
|---|---|
| `slot` | The door's number in the room |
| `type`, `kind` | The game's door type, and what it takes to get through |
| `side` | The wall it is in: `NORTH`, `SOUTH`, `WEST` or `EAST` |
| `layer` | The [layer](tiles.md#rooms-with-two-layers) its doorway is on |
| `position` | The middle of the door |
| `open` | Whether Link can walk through now |
| `passable` | Open, and a real door |

| `DoorKind` | What it is |
|---|---|
| `OPEN` | A plain doorway |
| `EXIT` | A doorway that leads outdoors |
| `SMALL_KEY` | Opens with a small key. Includes locked staircases |
| `BIG_KEY` | Opens with the dungeon's big key |
| `SHUTTER` | Opens and shuts with what happens in the room |
| `TRAP` | A shutter that opens from one side only |
| `BOMBABLE`, `DASH`, `EXPLODING` | A wall to bomb, dash into, or blow up |
| `CURTAIN`, `EYE` | Doors from later dungeons |
| `MARKER` | Not a door. It tells the game what the next doorway does |
| `OTHER` | A type the game has but does not use |

A door in the north wall leads to the room above on the [16-wide grid of rooms](gamestate.md#positions), and so on for the other sides.

**Open or closed.** Plain doorways and exits are always open. For every other kind the game keeps a word with one bit for each door that is open now, and `open` is that bit. A door that is not open is made of solid tiles on the grid, which is what stops Link.

Staircases between rooms are not doors. They are `STAIRS` tiles on the grid.

## Chests

Each chest has a `slot`, a `position` (its top left corner), a `layer`, `big` for a big chest, and `opened`. `chest.box` is the space it takes up.

`opened` comes from the room's saved flags, so it is right on first entering a room and it stays right for good. What was in the chest is not read from here. The bot learns that from the [`item` event](screens.md#events) when the chest is opened, which is the only reading that is true in a randomized game.

## Pots, blocks and other things

`room.objects` lists the things the room put down that can be lifted, pushed or broken. Each has a `slot`, a `kind`, a `position`, a `layer` and `present`.

| `ObjectKind` | |
|---|---|
| `POT` | Lifted with bare hands |
| `HEAVY_POT` | Needs the power glove |
| `BLOCK` | A push block |
| `ROCK`, `PEG`, `BOMBABLE_FLOOR` | A big rock, a hammer peg, floor to bomb |

`present` turns false when a pot is lifted or a block is pushed off the spot where the room put it. `room.pots` gives the pots still standing and `room.blocks` every block.

This answers the question the tile grid could not: on the grid a pot and a push block are the same kind of tile.

## Torches and switches

`room.torches` gives each torch's `position` and whether it is `lit`. A torch is lit if the room starts it lit, or if Link lit it and it has not burned down yet.

`room.switches` lists the switch tiles on the grid, one entry for each 8-pixel tile: floor switches, the switches hidden under pots, and star tiles. Levers and crystal switches are [sprites](sprites.md), so they are in `game.sprites`.

## Saved flags

`room.flags` is the room's word of saved flags. It is what the game remembers about the room after Link leaves, and after saving.

| | |
|---|---|
| `visited`, `quadrants` | Which quarters of the room Link has been in |
| `chest_opened(n)`, `chests_opened` | Chests 0 to 5 |
| `key_taken` | The room's key, heart piece or other one-off pickup is gone |
| `boss_dead` | The boss is dead, or its heart container was taken |
| `door_opened(n)`, `doors_opened` | Doors 0 to 3 unlocked or bombed open for good |

`mm.ROOM_FLAGS.at(room)` reads the same word for any room, not just the one Link is in.

## Dungeon items

`read_dungeon_items(emulator, dungeon)` gives the small keys, big key, map and compass Link holds for a dungeon. While he is inside that dungeon the key count is the live one, which the game keeps apart from the saved count until he leaves.

## Events

`room_events(before, after)` compares two readings of the same room:

| Kind | Details |
|---|---|
| `chest_opened` | `chest`, `big` |
| `door_opened`, `door_closed` | `door`, `type` |
| `object_gone` | `object`, `type`. A pot was lifted or a block pushed |
| `torch_lit` | `torch` |
| `room_key_taken`, `boss_dead` | |

These are not in the [run log](debugging.md) yet. The runner reads the room only when it is drawing it.

## Seeing it

The `hitboxes` layer of the [overlay](debugging.md#the-overlay) now also marks the room's objects. Things still to deal with are yellow: a closed door, an unopened chest, a pot, a lit torch. Open doors are cyan, opened chests and unlit torches white.

## How it was checked

Under `pytest --emulator --reference`, in the eight indoor [savestates](tiles.md#how-it-was-checked), which are five rooms:

- **Against the tiles.** The middle of every door is doorway on the grid. Every chest, pot and torch sits on tiles of its own kind, and no such tile is left over that is not listed.
- **Against pictures.** The lists for each room are held in the tests, and were compared with pictures of the game with the objects marked on them.
- **Opening the chest in Link's house.** The chest reads closed, Link walks to it and presses A, and it reads opened. One `chest_opened` event is reported, the saved flag is set, and the item that came out is read from the inventory.
- **Lifting a pot in Link's house.** The pot reads present, Link lifts it, and it reads gone. One `object_gone` event is reported, and the place where it stood is floor.
- **Going through a door.** Link walks through the west door of the castle's hall. He arrives in the room one to the west, beside a door in its east wall, on the same layer.

## What has not been checked

This is the issue's "done when", and it is not met: **there is no Eastern Palace savestate**, so nothing here has been run in that dungeon.

- **A closed door of any kind.** Every door in the five rooms is a plain doorway. How `open` is worked out follows the game's own code for building a room, and so does the list of kinds, but no shutter has been read. A dash wall has since, and been watched opening to a bomb and to a run with the boots ([items](items.md#walls-that-give-way)). One locked door has since: the small-key door of the castle's first cell room reads shut, and reads open after it is [unlocked](interact.md). The room's list has that door from one side of its wall only.
- **Big chests, push blocks, switches, heavy pots, lit torches.** None is in these rooms. They are covered only by tests on memory built by hand.
- **The big key, the map and the compass.** Link holds none in any savestate. He holds a small key in `castle_cells_key`.
- **`key_taken` and `boss_dead`.**
- **Whether a pushed block reads as gone from its old place and nothing more.** The reader does not say where it went.
- **Rooms that are caves or houses other than Link's.**

Reaching these needs Link deeper in the castle and in the palace, which is the work of the navigation and castle issues. A savestate made by hand at any locked door would let the door reading be checked now.
