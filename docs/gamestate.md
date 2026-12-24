# The game state

[`GameState`](../src/alttp_bot/gamestate.py) is one picture of the game on one frame. Decision code reads it and nothing else: it never reads memory itself. A state is immutable, so it can be kept, compared with the next one, or passed around without anything changing under it.

```python
from alttp_bot.gamestate import GameState

game = GameState.read(emulator)

if game.can_act and game.is_indoors and not game.has("lamp"):
    ...
game.link.position  # Position(plane=Plane.UNDERWORLD, x=2431, y=8540)
game.link.facing  # Facing.RIGHT
game.hearts  # 3.0
game.location.name  # "room 0104"
```

To see what the bot reads from the real game, now or in a named [savestate](scenarios.md):

```sh
uv run alttp-bot state show links_house
```

```
mode     07/00  play  (can act)
place    room 0104  (underworld)
Link     (2431,8540) facing right, layer 0, action 00
health   3 of 3 hearts
items    nothing
counts   rupees 0, keys -, arrows 0, magic 0
progress 0, pendants 00, crystals 00
```

## What is in it

| Field | Holds |
|---|---|
| `mode`, `submode` | The game's main mode and the step within it, as the game stores them |
| `cutscene` | True while a cutscene holds Link still |
| `link` | Position, height off the ground, facing, layer, health, and what Link is doing |
| `location` | Indoors or not, the room or overworld screen, the dungeon and floor, and the plane |
| `inventory` | Every item slot, bottles, rupees, keys, arrows, magic, pendants, crystals and heart pieces |
| `room` | What has been taken and which doors are open in the room Link is in |
| `sprites`, `ancillae` | Enemies, people, pickups and thrown things in the room. See [sprites](sprites.md) |
| `camera` | World position of the top left of the picture |
| `equipped`, `menu_cursor`, `menu_open` | The [item](items.md) on Y, where the item menu's cursor is, and whether the menu is taking input |
| `carrying`, `torches_lit` | Whether Link holds something over his head, and how many torches burn in the room |
| `frame_counter`, `progress` | The game's own frame count, and how far the story has got |

Helpers on the state itself:

| Helper | Meaning |
|---|---|
| `screen` | What kind of screen this is: play, dialog, item menu, transition, dying and so on. See [screens](screens.md) |
| `can_act` | The game would act on a button press this frame, as Link |
| `in_play` | Link is in a room or on the overworld with nothing else on screen |
| `is_indoors` | In a house, cave or dungeon |
| `hearts` | Health in hearts, so 2.5 for two and a half |
| `has(item)` | Whether an item is owned, by its name in the [memory map](memory-map.md) |
| `on_screen(position)` | Whether a position is inside the picture |

`inventory.level(item)` gives the number the game stores for an item, such as 2 for the master sword or the bomb count. `inventory.owned` lists everything held. An unknown item name raises an error that lists the valid names.

`can_act` is true only on the play screen, and false there too while Link is thrown back, reeling from a hit, hopping off a ledge, or at a pit's edge. The game can leave Link in its pit handler with no pit near, its pit counter at 0; he walks as ever then, so that counts as acting. [Screens, waiting, and events](screens.md) covers this, along with waiting for the game and the events worked out from one state to the next.

Most of the state rests on memory map entries that are verified against the game. A few fields rest on entries that are not yet verified, because no savestate reaches a moment where they change: `link.layer`, the two timers, `bunny`, `dashing`, `falling`, `cloaked`, whether an enemy is `guarded`, the three that set his [walking speed](movement.md#how-link-moves) (`speed_mode`, `wading`, `stair_drag`), `room.doors_opened`, and the inventory counts other than health and keys. The [memory map](memory-map.md) lists which entries are verified.

## Positions

The game keeps every position as pixels from the top left of a large map, and `Position` keeps it the same way. Indoor rooms sit side by side on one grid of 512-pixel squares, 16 to a row, and overworld screens on another, 8 to a row. So a position stays comparable when Link walks from one room or screen into the next: the room on the right simply starts 512 pixels further along.

The breaks are between maps. There are three, called planes: the Light World, the Dark World, and the underworld, which is every indoor room. A `Position` carries its plane, and asking for the distance between positions on different planes is an error.

```python
here = game.link.position
here.cell  # (4, 16): column and row of its 512-pixel square
here.local  # (383, 348): measured from that square's top left
here.room  # 0x104, for a position in the underworld
here.distance_to(here.moved(3, 4))  # 5.0
```

A large overworld area covers four squares and the game names it by its top left one, so `position.screen` can differ from `location.screen` there.

## Reading it cheaply

A state is built from one batched read of about 500 bytes in 16 small blocks, listed in `STATE_RANGES`. Code that steps the emulator itself should step and read in the same round trip:

```python
from alttp_bot.gamestate import STATE_RANGES, GameState

game = GameState.from_blocks(emulator.step_and_read(buttons, STATE_RANGES))
```

The [scenario runner](scenarios.md) does this on every frame, and the [run log](debugging.md) is written from the same states.

## Testing code that reads the state

No game data is stored in the repository, so tests build memory by hand from values the real game held. [`tests/dumps.py`](../tests/dumps.py) has three such moments and a helper to vary them:

```python
from dumps import HOUSE, OUTSIDE_VALUES, state

state(health=16, lamp=1)  # the house, with two hearts and the lamp
state(OUTSIDE_VALUES, rupees=50)  # outside the front door, with 50 rupees
```

The names are memory map entry names. Under `pytest --emulator --reference`, a test checks that the house dump still equals what the real game gives, that every savestate in the library reads sensibly, and that states read from a [recording](emulator.md) played by the fake emulator equal the ones read from the real game.
