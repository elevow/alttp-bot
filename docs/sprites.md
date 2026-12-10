# Sprites and ancillae

The [game state](gamestate.md) lists what else is in the room with Link.

- **Sprites** are the things that move or can be touched: enemies, people, pickups, switches. The game has 16 slots for them.
- **Ancillae** are short-lived effects and thrown or fired things: arrows, bombs, sparkles. There are 10 slots.

```python
for enemy in game.enemies:
    if game.shows(enemy) and enemy.position.distance_to(game.link.position) < 40:
        ...
for heart in game.pickups:
    ...
```

`alttp-bot state show castle_heart` prints them:

```
sprite   0: uncle or priest or mantle (73) at (2784,2688)  neutral, off screen
sprite   1: green knife guard (4B) at (2932,2975)  hostile, health 4
sprite   2: heart (D8) at (2898,2895)  pickup
```

## What a sprite holds

| Field | Meaning |
|---|---|
| `slot` | Which of the 16 slots it is in. The game reuses slots: a dead guard's slot becomes the heart it drops |
| `kind`, `name`, `category` | The game's number for what it is, and its entry in the catalogue |
| `state` | What the slot is doing, as a `memory_map.SPRITE_` value: active, dying, carried and so on |
| `position` | Where it is, in the same [world coordinates](gamestate.md#positions) as Link |
| `height` | Pixels off the ground |
| `health`, `layer` | As the game stores them |
| `speed` | The speed the game is moving it at, in pixels a frame, right and down |
| `facing` | The way it faces, for a guard, an archer or a ball-and-chain trooper. `None` for anything else |
| `step`, `timer` | Which step of its own routine it is on, and the frames left of that step. What a step's number means differs by kind: see the [tactics](tactics.md) |
| `box`, `centre` | The part that touches things: x, y, width and height in world pixels |

Helpers: `hostile`, `pickup`, `alive` (in the room and able to matter), `dying`, and `probe`: an unseen sprite a guard sends out to look for Link. A probe has a guard's kind in memory, but it is named "guard's probe", counts as neutral and is not in `state.enemies`.

On the state itself:

| Helper | Gives |
|---|---|
| `game.sprites` | Every slot in use, on screen or not |
| `game.visible_sprites` | Those with any of their hitbox in the picture |
| `game.enemies` | Hostile and alive, on screen or not |
| `game.pickups` | Pickups lying in the room |
| `game.sprite(slot)` | The sprite in a slot, or `None` |
| `game.shows(sprite)` | Whether it is in the picture |
| `game.ancillae` | Every ancilla slot in use, each with `slot`, `kind`, `name` and `position` |

Outdoors the game keeps a `mirror portal` sprite in the last slot, parked off the map at (0,8). It is listed like any other and is never on screen.

## The catalogue

[`catalogue.py`](../src/alttp_bot/catalogue.py) gives every kind of sprite a name and a category.

| Category | Meaning |
|---|---|
| `HOSTILE` | Hurts Link, or is part of something that does |
| `NEUTRAL` | People and scenery that do no harm |
| `PICKUP` | Taken by walking into it |
| `INTERACTIVE` | Pushed, pulled, lifted, struck or stood on |

The names are the ones the [disassembly](memory-map.md) gives each kind, for all 243 kinds in the game and all 60 ancillae. The categories are this project's own tagging, done from knowledge of the game and not yet checked kind by kind. These have been seen on the real game, and behave as tagged:

| Kind | Name | Category | Hitbox |
|---|---|---|---|
| `3F` | tutorial guard | neutral | 12 by 14 |
| `4B` | green knife guard | hostile | 12 by 17 |
| `73` | uncle or priest or mantle | neutral | 32 by 40 |
| `D8` | heart | pickup | 20 by 24 |
| `EC` | thrown item (a bush or pot being carried) | interactive | 12 by 14 |
| `6C` | mirror portal | interactive | 12 by 14 |

Of the ancillae, only the blanket on Link's bed (`20`) has been seen.

### Hitboxes

The game has 32 hitbox shapes, and each sprite says which one it has. `sprite.box` applies that shape to the sprite's position, lifted by its height, the same way the game does. So a hitbox is right for any sprite, including kinds nobody has tagged. A pickup's box is larger than its picture, which is why Link collects a heart before he seems to touch it.

## How sprites are moving

The game stores a speed for each sprite, but that is what its code intends, not what happens: a guard walking into a wall keeps its speed and goes nowhere. For predicting where something will be, measure it:

```python
from alttp_bot.tracking import SpriteTracker

tracker = SpriteTracker()
...
tracker.update(game)  # once per frame
motion = tracker.motion(enemy)  # Motion(dx=-0.75, dy=0.0, frames=8)
soon = tracker.predict(enemy, 16)  # where it will be in 16 frames at this rate
```

A motion is averaged over the last 8 frames. A slot's history is dropped when the game reuses the slot or Link changes room.

## Events

Two [events](screens.md#events) come from sprites:

| Kind | Details | Meaning |
|---|---|---|
| `enemy_killed` | `sprite`, `slot` | A hostile sprite began to die. Reported once |
| `drop` | `sprite`, `slot`, `x`, `y` | A pickup appeared in the room |

A room's sprites arriving with the room are not reported as drops.

## Seeing them

The `hitboxes` layer of the [overlay](debugging.md#the-overlay) draws every sprite's hitbox with its name under it: hostile in red, pickups in green, interactive in yellow, neutral in cyan, and Link in white.

```sh
uv run alttp-bot scenario run leave_house --overlay hitboxes
```

## The castle fixtures

Sprites need somewhere with sprites in it, and Link's house has none. So there is now a recorded route: the button presses, frame by frame, that take Link from the `links_house` savestate to the castle gate, down the hidden hole on the castle's east side, to his uncle, into a fight with a knife guard, and on into the castle. Playing it back and saving at named moments makes these savestates:

| Savestate | Where |
|---|---|
| `house_door` | Outside Link's house |
| `castle_gate` | Outside the castle's front gate, beside the guard who turns Link away |
| `secret_bush` | East of the castle, a few steps from the bush that hides the secret passage |
| `secret_passage` | Just fallen into the passage, before meeting the uncle |
| `castle_uncle` | Beside the uncle, holding his sword and shield |
| `castle_guard` | Facing a knife guard, after hitting it once |
| `castle_heart` | That guard is dead and has dropped a heart; a second guard is on screen |
| `castle_courtyard` | Out of the passage, in the walled garden beside the castle door |
| `castle_door` | At the foot of the castle's front steps, with guards close by |
| `castle_hall` | Just inside the castle's front door |
| `castle_west` | The room west of the hall |
| `castle_rampart` | On top of the castle wall, out of that room's south door |
| `castle_throne` | Up the hall's north stairs, in the throne room, between two guards |
| `castle_cells` | Down in the first cell room: a chest, a guard that carries a key, a locked door |
| `castle_cells_key` | The same room with the guard dead and its key in hand |
| `passage_lamp` | In the secret passage with the lamp from the chest at home, the sword, and both guards dead |

```sh
uv run alttp-bot state build          # make whichever are missing
uv run alttp-bot state build --force  # make them all again
```

`pytest --emulator` builds them the first time they are needed. The route is [`routes/castle.json`](../src/alttp_bot/routes/castle.json). A second, short one, [`routes/throne.json`](../src/alttp_bot/routes/throne.json), starts from `castle_hall` and makes `castle_throne`. A third, [`routes/cells.json`](../src/alttp_bot/routes/cells.json), is the bot's own journey from `castle_hall` down to the cells, recorded, and makes those two. A fourth, [`routes/lamp.json`](../src/alttp_bot/routes/lamp.json), starts from `links_house`, opens the chest there and goes to the passage, and makes `passage_lamp`. A fifth, [`routes/zelda.json`](../src/alttp_bot/routes/zelda.json), is the bot's own rescue from `castle_uncle`, recorded, and makes `zelda_rescued`. They hold button presses only, so they can live in the repository; the savestates they make cannot.

The routes were recorded from one particular `links_house` savestate. Each says where it should leave Link, to the pixel. If yours plays out differently, the build says so and saves nothing.

Link did not open the chest in his house on this route, so he has no lamp. Guards hit him on the way into the castle, so the savestates from `castle_door` on start with two hearts or fewer. The later ones were made for checking the [tiles](tiles.md).

## What has not been checked

- **The Eastern Palace.** There is no savestate there yet. Getting one needs Zelda rescued and a long walk, which is work for the navigation and combat milestones. Its enemies are named and tagged in the catalogue from the disassembly alone.
- **Most of the catalogue's categories**, as above.
- **`layer` and `height`** have only been seen holding 0.
- **Ancillae other than the blanket.** Nothing has fired an arrow or thrown a bomb yet.
