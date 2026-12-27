# Doing things to what is in a room

[`interact.py`](../src/alttp_bot/interact.py) is a set of single actions: open a chest, lift a pot, push a block, unlock a door, pull a lever, stand on a switch, pick something up, talk to someone. Each one walks Link to the right spot, does the thing, waits until the game has finished, and says whether it worked.

```python
from alttp_bot.interact import OpenChest, do

action = do(emulator, OpenChest(chest), tiles)
if action.problem:
    ...  # "no way to the chest", "the chest is already open", "the chest did not open"
print(action.got)  # {'lamp': (0, 1)}
```

`do` steps the game until the action is done. Code that steps the game itself calls `action.update(state, grid)` once a frame for the buttons to hold, as with a [`Navigator`](pathfinding.md), until `action.done`. When `action.reread` is set the [tiles](tiles.md) should be read afresh, because the room has changed.

## Nothing is assumed about what is found

A randomizer puts any item in any chest, under any pot and in any guard's pocket. So no action is told what it will get, and none guesses.

- **`action.got`** is what Link gained or lost, worked out by `changes(before, after)` from his inventory, rupees, keys, the big key of the dungeon he is in, arrows, magic and health. Each entry is the value before and after.
- **`lift.under`** is what was under something lifted: the names of the pickups that appeared, and what the ground there is now.

## The actions

| Action | Give it | What it does | Extra results |
|---|---|---|---|
| `OpenChest` | A [chest](rooms.md) | Stands below it facing up, presses A, presses past the text, waits for the game to let go. With an `Approach`, first walks its points in turn and stands `shift` pixels off the middle, without keeping off people | `opened` |
| `Lift` | The top left corner of a pot, bush, rock or sign | Stands against it, walks into it for 6 frames, lifts it with A and throws it with A | `lifted`, `under` |
| `Lift(cut=True)` | The same, for a bush | Cuts it with the sword | `under` |
| `Push` | A block's corner and a direction | Goes to the far side and walks into it until he has followed it 8 pixels | `pushed` |
| `Shift` | Where to stand, a direction, how far, and whether to pull | Stands there and walks that way, or holds A and pulls that way, until Link has moved that far; then waits a moment for what moved to come to rest. For the throne room's shelf, the sewer's block and the lever behind the sanctuary | |
| `Unlock` | A small-key or big-key [door](rooms.md) | Walks into it and stops when it has opened. He does not go through | `opened` |
| `Gate` | The top left of a big-key lock that is not a door, such as Zelda's cell's | Walks into it until its tiles, which are a chest's, are gone | `opened` |
| `Pull` | A lever's sprite slot | Stands below it, holds up and A until Link has hold of it, and walks backwards. Holding up keeps him against it if he stopped a pixel short, as at the dam's floodgate lever | `pulled` |
| `Buy` | Where Link stands below something on a shop's counter, its price, and the item slot it fills | Stands there facing up and presses A. The shop takes the price at once and gives the item a little a frame, with no question asked; it is done once no more has come for 8 frames. With fewer rupees than the price it does not press. If the shopkeeper says Link is short ("I'm not running a charity here") it presses past and fails. Read in Kakariko's shop (issue 62) | `bought` |
| `StepOn` | A floor switch, or a tile | Walks onto it and stands there | |
| `Collect` | A pickup's sprite slot | Waits for it to land if it is falling, walks onto it, and presses past a text box that comes with it, as a heart piece's does. It stands where Link's feet are clear of anyone standing by, and its walk keeps off them: the race game's man stands beside its prize | `taken` |
| `Drops` | Nothing | Picks up everything lying on Link's layer, nearest first, and presses past a text box whenever one shows: one that comes with a pickup, as the big key's does, or one someone says as Link goes by, as the race game's man does at the finish. With `strict` it fails if anything is left, and with `some` if there was nothing; kinds in `ignore` are let be | `taken`, `left` |
| `Talk` | A person's sprite slot | Stands beside them, presses A, and presses past the text to the end. A scene with no words after A counts as an answer: on a randomizer seed the uncle hands his item over that way. An item held up over Link counts with no A at all: on a seed King Zora sells as Link walks up. With `facing`, stands only on the side that faces them that way, for someone who answers from one side only. With `near`, a spot to talk from if there is nowhere to stand beside them, as before King Zora in his pool | `spoke`, `times` |

`liftables(grid)` lists the bushes, rocks and signs in a grid; `signs=True` gives the signs only. Pots indoors come from the room's list. `pickups(state)` lists what is lying on Link's layer, nearest first. `Collect` stands where Link touches a pickup, his head included, as it is for the game: a key that fell against a wall is taken from below it.

Every action ends with a `problem` if there is no way to the spot, if Link dies, or if it has not finished in 900 frames.

## What was learnt from the game

**A sign comes up only when Link touches it.** One pixel away, A does nothing. A walk ends within a pixel of where it was sent, so `Lift` walks into the thing for 6 frames before it presses A. Bushes and pots are less strict, and the lean does them no harm.

**A big rock is slow.** Link strains at it for a while before it is over his head, and A pressed before then does not throw it, so `Lift` waits, and presses A until it is gone.

**From below, A reads a sign.** `Lift` never picks that side for a sign. If it is told to use it, the text is pressed past and the action ends with "did not come up".

**What is under a pot can be gone before it is looked for.** Link stands against the pot, so a heart that appears goes straight to him. `Lift` notes the pickups on every frame from the lift on, and not only at the end.

**Pots in a row come free one at a time.** The three in Link's house stand against a wall, and only the bottom one can be reached. "No way to the pot" is the right answer for the other two until it has gone.

**A guard's key comes late.** The guard goes on dying for about 30 frames after the fight is over, and only then is there a key, which falls for a second more. `Drops` waits while anything in the room is dying, and 20 frames longer, before it says there is nothing. `Collect` waits for the key to land.

**A locked door has two faces.** The door between the two halves of the first cell room is in the room's list once, from the far half's side. From Link's side there is another run of shut-door tiles in the same wall. `Unlock` looks for every run of shut-door tiles in line with the door and goes to the nearest face it can reach.

**The uncle speaks when touched.** A does nothing beside him. So `Talk` presses A first, and from the second try on walks into the person as well.

**Cutting needs the sword.** `Lift(cut=True)` checks Link has one and ends with a problem at once if not.

## Scenarios

```sh
uv run alttp-bot scenario run cell_room --repeat 20
```

Each is an [`Errand`](../src/alttp_bot/scenarios.py): a list of steps done in turn, each of which looks at the room when its turn comes and picks an action. An action that ends with a problem fails the attempt. Each action done is in the [log](debugging.md#the-run-log) as a `did` event with `what`, `got`, `frames`, and `under` for a lift.

| Scenario | Starts from | What it does | 20 runs |
|---|---|---|---|
| `chest_in_house` | `links_house` | Opens the chest | 20, in 225 frames |
| `chest_in_cells` | `castle_cells_key` | Opens the chest in the first cell room | 20, in 180 |
| `lift_house_pots` | `links_house` | Lifts the three pots in a row, as each comes free | 20, in 418 |
| `lift_bushes` | `house_door` | Lifts the four bushes nearest the door | 20, in 529 |
| `cut_bushes` | `castle_courtyard` | Cuts the two nearest bushes | 20, in 181 |
| `lift_sign` | `castle_gate` | Walks to the sign south of the gate and lifts it | 20, in 340 |
| `collect_heart` | `castle_heart` | Picks up the heart a guard dropped | 20, in 24 to 44 |
| `key_from_guard` | `castle_cells` | Kills the guard and picks up the key it leaves | 20, in 230 to 392 |
| `unlock_cells_door` | `castle_cells_key` | Opens the locked door with the key | 20, in 64 |
| `talk_to_uncle` | `secret_passage` | Talks to the uncle to the end | 20, in 559 |
| `cell_room` | `castle_cells` | Kills the guard, takes the key, opens the chest, unlocks the door | 20, in 429 to 610 |

Two new savestates come from a third recorded route, [`routes/cells.json`](../src/alttp_bot/routes/cells.json), which starts from `castle_hall`. `castle_cells` is Link's arrival in the first cell room, and `castle_cells_key` is the same room with the guard dead and its key in hand. The route is the bot's own journey there, recorded.

## How it was checked

**In the game**, `pytest --emulator` runs every scenario above 20 times and needs 19 successes. It also checks, for each attempt, that the log shows what was gained. Other tests there:

- The house chest's `got` is exactly what Link's inventory gained, and a second try says the chest is already open.
- The top pot of the row is "no way" until the two below it have gone.
- The sign read from below does not come up; from the side it does.
- Cutting without a sword is refused and Link does not move.
- The locked door without a key is refused in one frame; with the key it opens and the key is spent.
- What the uncle gave is read from the inventory.

**Without the game**, on a [made-up game](../tests/thinggame.py) with a chest, a big chest, pots, bushes, signs, blocks, locked doors, a lever, a floor switch, pickups and people: 34 tests of every action working and of each way it can fail.

## What falls short

- **Four things were never done in the real game.** Pushing a block, opening a big-key door or a big chest, pulling a lever and standing on a floor switch are tested on the made-up game only. No savestate reaches any of them: the nearest lever is in the sewers and the rest are in the Eastern Palace. The made-up versions are guesses at how the game behaves, so these four may well need changing when they first meet the real thing.
- **Eight of the eleven scenarios play out the same way every time.** The 20 runs start on different frames, but where nothing in the room moves at random, that changes nothing: every run took the same number of frames. For those, 20 of 20 says the action works there. It does not say it works 95% of the time against variation. Only `collect_heart`, `key_from_guard` and `cell_room` vary, because guards are about.
- **Each action was tried in one place, or two.** One sign, one locked door, one person, two chests. Other chests are approached the same way, but other people may not answer the same way.
- **`Talk` cannot answer a question.** It presses A at every text box, which takes the first choice wherever the game offers one.
- **`Collect` cannot tell taken from vanished.** If a pickup times out and disappears as Link gets there, it counts as picked up. `got` will be empty, but so it is for a heart at full health.
- **`Unlock` does not know about the big key.** The caller says whether Link holds it. Reading that is later work.
- **A chest's map or compass does not show in `got`.** `changes` covers the inventory and the big key, not the other dungeon items. The chest in the cell room opened, and `got` was empty.
- **Nothing here looks out for enemies.** An action walks to its spot and does its work whatever is near. The cell room scenarios fight first for that reason.
- **Thrown things are not aimed.** `Lift` throws the way Link faces, at nothing. [Items](items.md) are aimed; pots are not.
- **Heavy pots and rocks that need the glove are not told apart** from those that do not. One would end with "did not come up"; none has been tried.
- **The [forager](survival.md#getting-health-back) still lifts pots its own way.** It was written before these actions and has not been moved onto them.
