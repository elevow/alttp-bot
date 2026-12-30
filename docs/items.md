# Using items

[`items.py`](../src/alttp_bot/items.py) puts an item on the Y button through the item menu, and uses it. There are four so far: the lamp, the boomerang, the bow and bombs.

```python
from alttp_bot.interact import do
from alttp_bot.items import Equip, Shoot

action = do(emulator, Shoot(guard.slot), tiles)
if action.problem:
    ...  # "Link has no arrows", "nowhere to aim at the blue guard from", "3 arrows missed the blue guard"
print(action.got)  # {'arrows': (10, 9)}
```

Each is an [action](interact.md) like opening a chest: `do` steps the game until it is done, or `action.update(state, grid)` gives the buttons one frame at a time. `got` is what it cost, read from the game.

## What the game state says

| Field | Meaning |
|---|---|
| `state.equipped` | The item Y uses, by its inventory name; `None` for nothing |
| `state.menu_cursor` | The item the menu's cursor is on. It stays there when the menu is shut |
| `state.menu_open` | The item menu is up and taking input |
| `state.carrying` | Link holds something over his head |
| `state.torches_lit` | How many torches burn in the room, counted by the game in dark rooms only |
| `state.burning` | The slots of the torches Link has lit that still burn, in any room |

The game numbers the equipped item its own way, which is neither the menu's order nor the inventory's. `memory_map.EQUIP_NUMBERS` holds the number for each of the menu's 20 items, copied from the table in the ROM.

## The menu

`Equip(item)` does four things:

1. **Opens the menu** with START. The menu's screen shows at once but takes no input for 33 frames; `menu_open` says when it does.
2. **Moves the cursor** with RIGHT or LEFT. These step through the items Link owns, in inventory order, and go round at the ends. It takes whichever way is fewer presses. UP and DOWN move by rows and land somewhere harder to predict, so they are not used.
3. **Shuts the menu** with START. The item under the cursor goes onto Y only now, as the menu goes away, about 30 frames later.
4. **Checks** that `state.equipped` is the item asked for. If it is not, that is a problem.

If the item is on Y already, nothing is pressed. An item Link does not have is a problem at once. One move takes 71 frames from start to finish.

An item taken from a chest goes onto Y by itself: after the chest at home, the lamp is equipped.

## The registry

`ITEMS` lists the items the bot knows how to use. An `Item` has a name and a `lacks` function that says what Link is short of to use it now: arrows for the bow, 4 magic for the lamp. `cannot_use(state, name)` gives the reason, or `None`.

A later item plugs in the same way:

```python
register(Item("hookshot"))


class Grapple(Use):
    item = "hookshot"

    def _use(
        self, state, grid
    ): ...  # the buttons for this frame; self._finish(state, "…") when done
```

`Use` checks `cannot_use`, runs `Equip`, and then hands each frame to `_use`. `_Aimed` is a `Use` for anything thrown or shot at a sprite: it lines Link up, turns him, presses Y and watches what flies.

## The items

| Action | Does | Results |
|---|---|---|
| `LightTorch(torch)` | Stands against a [torch](rooms.md) facing it and presses Y | `lit`: its own timer runs, or the room's count of burning torches went up |
| `Throw(slot)` | Throws the boomerang at a sprite and waits for it to come back | `stunned` for an enemy; `caught` for a pickup, with `got` |
| `Shoot(slot)` | Shoots an arrow at a sprite along a row or column | `hit`, `killed`, and the arrows spent in `got` |
| `Dig(at, facing)` | Digs with the shovel, waits for what comes up to land, and walks onto it. On a seed what comes up is a pickup, and is collected as one | `up` |
| `WakeBird()` | Plays the flute by Kakariko's weathervane, which frees the bird. The scene takes about 1300 frames | |
| `Fly(stop)` | Plays the flute anywhere outdoors in the Light World, picks a stop from 0 to 7 on the map that comes up, and waits to be put down: about 650 frames in all | `flying` |
| `Cloak(at)` | Puts the magic cape on. It stays on, and drains magic, until the traveller takes it off past the door it was for | |
| `Cast(medallion)` | Uses a medallion, and waits until what it hit is gone | |
| `Bomb(at, throw)` | Puts a bomb down, gets clear, and waits for it to go off | `placed`, `thrown`, `hurt` |
| `Hook(at, facing)` | Shoots the hookshot from the edge Link stands at, and is pulled across. Three shots that bite nothing are a failure | |
| `Pound(at, facing)` | Hammers down the peg ahead, up to three blows. A peg already down is left | |
| `Read(at)` | Reads a tablet with the book, facing up, and waits until it has handed over what it has. It takes a master sword or better; with less it is a failure | `given` |

**The bridge and the tablet** (issue 66). `Hook`, `Pound` and `Read` walk Link on from `at` until something stops him, and only then press Y. Vanilla's tablet shows its text first. A seed's says nothing: its scene plays at once, and either counts as an answer.

**Aiming.** `aim(reach, box, layer, near, far)` finds where to stand: in line with the target on a row or column, `near` to `far` pixels away, with no wall on the line (`clear_line`), on whichever side is quickest to walk to. A narrow passage may not let Link stand dead in line, so up to 8 pixels to one side is allowed. If he is already in line, he fires from where he stands. If the target has moved across the line in the last 8 frames he holds fire for up to a second and a half, because it will have gone by the time the shot arrives.

**What the game showed:**

- **Link starts with no magic.** The lamp costs 4 of 128 for each use, so it lights nothing until he has found some. The pots in the castle's passage hold magic.
- **An arrow leaves the bow 16 frames after Y.** It takes 4 health: one kills a green knife guard, and a blue guard is left with 2.
- **A hit shows a few frames late.** The arrow has gone before the guard's health drops. Judging at once counted hits as misses, so `Shoot` waits 12 frames first.
- **Y can bring nothing out.** If Link is hit as he draws, no arrow leaves and none is spent. That is not counted as a miss; after six of them it gives up.
- **A bomb goes off 160 frames after it is put down**, and takes a heart from Link if he is beside it. `Bomb` walks to the nearest place 56 pixels clear.
- **A picks a bomb up, and A throws it** about 80 pixels the way Link faces. Straight after turning, A is not taken, so there is a short pause before the throw and a second try.
- **Against a chest or a wall, A does not pick the bomb up.** `Bomb` checks `state.carrying`; if he is not carrying it, the bomb is left where it lies and he gets clear all the same.

- **The shovel shares the flute's place in the menu**, and the game's `flute` is 1 for the shovel and 2 or 3 for the flute. On a seed Link can have both, with one or the other in that place, and Y in the menu turns it to the other. `Equip("flute", levels)` does that until the place holds one of `levels`, and `Dig`, `WakeBird` and `Fly` each ask for theirs. What is behind is read from `$7EF38C` (`Inventory.shovel`, `Inventory.flute`).
- **What is dug up can land against a wall**, where Link cannot stand right on it. He takes it from 7 pixels to either side, 11 above and 3 below.
- **The cape does nothing for about 30 frames after the menu shuts**, while the last smoke clears, so Y is pressed again every 60 frames. It takes 1 magic every 4 frames; getting through the tower's door took 13 of 128. The lightning marks Link as struck though it does nothing to him, so the traveller keeps walking.
- **Bombos kills both troopers of the tower's first room at once**, for 32 magic and no health. The sword killed them for five hearts.

## Walls that give way

`BreakWall(door)` opens a door of the room that is a bombable or a dash wall (`DoorKind.BOMBABLE`, `DoorKind.DASH`). A dash wall Link runs into with the boots; without them, with bombs, he bombs it. A bombable wall only a bomb opens: in Blind's hideout he ran into one with the boots again and again, and it held (issue 88). He bombs it with the boots too where there is nowhere to run up from, as below the cracked wall in Kakariko's well. `opened` says whether the game shows it open at the end, and `dash` which way was used. The world graph asks for it with `first = [{ blast = door }]` ([the world graph](world.md)).

- **The run.** The boots run when A is held. For about 30 frames Link revs on the spot, then runs the way he faces until he hits something. `BreakWall` stands him 56 pixels out from the wall, facing it, and holds A until he has run and stopped.
- **Lining up.** Link's position is the top of his sprite. Run along the middle of a wall on the left, at the door's own y, he hit it below the doorway and only bounced off. 8 pixels higher, it gave way. A bomb needs less care: one put down 16 pixels out from the middle of the sewer's wall opened it. In Blind's hideout 16 pixels out from a north wall was too far, and 8 opened it, so a bomb goes 8 pixels out, or 16 or 24 where Link does not fit nearer, and in line with the wall before it goes to one side. In Kakariko's well the floor below the wall is too short for 16. In the chicken house the door is the back room's and Link comes from the front room, the far side of a thick wall: with nowhere to stand on the door's own side, the bomb goes on the nearest place on the far side.
- **The door list.** After the bomb, the word the game keeps for the room's count of doors read one door fewer, though the list itself was whole. The room reader now reads the list to its first empty place and leaves the count alone ([rooms](rooms.md#doors)).
- **Only one wall has been tried**: the cracked wall on the left of the sewer room with the block, both ways. The spots for walls on the other sides are worked out the same way, but untried.
- **The run is taken over the bomb.** It costs nothing and does not hurt Link. A bomb by the wall took 2 of his health.

## Rocks that give way

`Bonk(at, facing)` runs into a pile of rocks outdoors that only a dash breaks: tiles of the breakable kind (type 0x57). Link walks to `at`, faces the pile and holds A until he runs. The rocks have given way when no breakable tile is left in a strip as wide as Link, from where he stands to 32 pixels past the runway. If there are none to begin with, as when they were broken before, there is nothing to do. Without the boots it fails at once. The world graph asks for it with `first = [{ bonk = [x, y], to = "up" }]` ([the world graph](world.md)).

`Hop(at, facing)` hops off a ledge the pathfinding does not take for one. Link walks to `at`, faces that way and walks on until he has been in the air and has come down. If he has not left the ground after 90 frames it fails. The world graph asks for it with `first = [{ hop = [x, y], to = "up" }]`, for the corner of the castle dungeon's first floor down, whose ledge drops north onto the room's other layer ([the castle](castle.md#the-way-down)).

- **The bonk rocks.** West of the sanctuary, a 32 by 32 pile over the cave whose chest the randomizer calls Pegasus Rocks (room 0124). From (1592,1240), below the pile and facing up, the run breaks it, and Link runs on through. The tiles become a cave mouth, and walking up goes in. The screenshot still showed grass where the pile had been, but the cave was there.
- **The ground by the rocks is a step up** from the sanctuary's. It is not reached from the sanctuary yard, but from the west: down out of the yard, west into the area with the pond, north along its east side, and east again at (1520,1224). Coming back, Link can drop off the ledges at its foot.
- **Only these rocks have been tried.** Other piles elsewhere would be lined up the same way, but are untried.

The same run knocks the top off the lumberjacks' tree. Once Agahnim is beaten the game puts a hole in the tree south-west of their house (it sets the screen's overlay bit, `0x20` of overworld flag 02, as Link leaves Agahnim's tower), and a sprite of type 0x3B (`DASH_ITEM`) draws the treetop over it. The game's code for that sprite (`Sprite_LumberjackTree` in the [zelda3](https://github.com/snesrev/zelda3) reimplementation) pushes Link back while the top is on. A bonk within reach of it shakes the top off as four sprites of leaves, which blow about for some 100 frames and go. So `Bonk` also counts a sprite of that type whose box is in the strip ahead as in the way, and waits up to 240 frames for it and its leaves to be gone. From (1224,344), facing up, the run takes the top off, and the hole at (1224,296) is open.

- **Before Agahnim the tree is only a tree.** The treetop sprite is not there, nor is the hole. A run into it bonks and nothing more.

## Scenarios

```sh
uv run alttp-bot scenario run light_torch --repeat 20
```

| Scenario | Starts from | What it does | 20 runs |
|---|---|---|---|
| `light_torch` | `passage_lamp` | Lifts the two pots, picks up the magic, lights the torch | 20, in 394 frames |
| `equip_items` | `kit_house` | Puts the bow, boomerang, bombs and lamp on Y in turn | 20, in 283 |
| `boomerang_heart` | `kit_passage` | Fetches the heart on the floor with the boomerang | 20, in 120 to 133 |
| `stun_guard` | `kit_passage` | Stuns the guard with the boomerang | 20, in 141 to 381 |
| `shoot_guard` | `kit_passage` | Shoots the guard | 20, in 132 to 428 |
| `bomb_and_retreat` | `kit_house` | Puts a bomb down in the middle of the room and gets clear | 20, in 333 |
| `bomb_thrown` | `kit_house` | Puts it down, picks it up, throws it left, gets clear | 20, in 333 |

**`passage_lamp` is a real savestate.** A fourth recorded route, [`routes/lamp.json`](../src/alttp_bot/routes/lamp.json), is the bot opening the chest at home, travelling to the castle's passage, talking to the uncle and killing the two guards. Link has the lamp because he took it.

**The two kits are not.** `kit_house` and `kit_passage` are savestates with the bow, 10 arrows, the boomerang and bombs written straight into memory. `pytest --emulator` makes them; the scenarios that start from them will say the savestate is missing until it has been run once. Writing to memory is for tests only, and nothing in the bot itself does it.

## How it was checked

**In the game**, `pytest --emulator` runs each scenario 20 times and needs 19 successes, and checks the log: 4 magic spent on the torch, each item reported on Y in turn, an arrow spent, a bomb spent. It also equips each item and compares with what the game says is on Y, and checks that with nothing owned every action is refused before a button is pressed. The three new memory entries behind `equipped`, `menu_cursor` and `menu_open` are in the [memory check](memory-map.md), read after the lamp comes out of the chest.

**Without the game**, on a [made-up game](../tests/itemgame.py) with a menu and simple versions of the four items: 26 tests of the menu, the registry, aiming, and each item working and failing.

## What falls short

- **Three of the four items were never Link's own.** The boomerang, bow and bombs were written into memory, because the bot cannot yet play to where they are. Everything they did was the real game's doing, but the first time one is really in hand may differ: a different boomerang or bow, other things on the menu.
- **Dark rooms are not handled, which the issue asked for.** Nothing reads whether a room is dark, and no savestate is in one. The bot finds its way from the game's memory and not from the picture, so darkness should not stop a walk, but that is a guess.
- **Lighting torches** has shown one chest, in the Tower of Hera's room of torches, once all four burned at once. A torch there burns for about 760 frames.
- **Praying** with the book (`Pray`) opens the Desert Palace's door. Torches are lit with the fire rod when there is no lamp, for four times the magic.
- **The bow is not reliable against a guard a long way off.** From the far corridor of the passage, where the guard has to walk round to Link, the scenario passed 18 of 20, twice. The failures were misses, running out of time, and no place to aim from within four seconds. The scenario that passes 20 of 20 has the guard close by.
- **Shooting takes no care of Link.** He stands still to aim. Against the blue guard west of the hall it took three tries to land one arrow and cost a heart and a half. Shooting should be weighed against [fighting](combat.md) and [keeping clear](survival.md), and is not.
- **One shot, one target.** `Shoot` stops at the first hit. Killing something tougher means calling it again.
- **Only straight along a row or column.** The boomerang can be thrown diagonally and the bot never does.
- **The boomerang's and the bow's reach are set by hand:** 88 and 96 pixels. They were not measured.
- **Bombs have opened four cracked walls and no floor.** The sewer's, two in Kakariko's well and Blind's hideout, and the chicken house's. Where a bomb goes is chosen only for walls. The 56 pixels of clearance is a guess that has held.
- **The menu's bottles are not handled.** Choosing a bottle opens a second menu.
- **Only four of the twenty equip numbers have been seen in the game.** The rest are as the ROM's table has them.
- **Four of the seven scenarios play out the same every time**, as with the [single actions](interact.md#what-falls-short). Only the three with the guard in them vary.
