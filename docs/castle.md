# The castle: down to Zelda's cell

[`castle.py`](../src/alttp_bot/castle.py) takes Link from the moment his uncle gives him the sword, through the castle and down its dungeon, to Zelda's cell, and talks to her. It is done when the game says she follows him.

```sh
uv run alttp-bot scenario run free_zelda --repeat 10
uv run alttp-bot scenario run free_zelda_every_chest --repeat 10
```

## The way down

The dungeon was walked in the game a room at a time, with a walkthrough the user pasted for the order of the rooms. The [world graph](world.md) had guessed it from the grid of rooms. Walking it changed most of the guesses.

| Region | Room | What is there |
|---|---|---|
| `castle_cells_1` | 0072 | The foot of the stairs from the upper floor. A blue guard, a chest, and a locked door in the floor below |
| `castle_cells_1_lower` | 0072 | Through that door, a ledge. Stairs on its left go down to a lower floor with another blue guard. Walking straight off the ledge drops Link into a pit |
| `castle_cells_2` | 0082 | A passage with no door runs on from the lower floor into a room of pits with three blue guards, crossed by a bridge |
| `castle_cells_3` | 0081 | Another passage with no door, west along the bottom, into a corridor with two green guards |
| `castle_cells_4` | 0071 | Up through a door. A green guard; when it dies a shutter opens on a blue guard, and a chest. A locked door in the north wall leads to stairs |
| `castle_cells_5` | 0070 | A small room with two staircases, one back up and one down |
| `castle_cells_6` | 0080 | The cell block: a green guard, the ball-and-chain trooper, three pots |
| `zelda_cell` | 0080 | Behind the cell's gate, which is a big-key lock drawn with a chest's tiles. Zelda, and a chest |

Three things had to be added for that.

- **Passages off the edge of a room.** Indoors, an `EDGE` exit is now where Link can walk off the room's edge with no door there. See [transitions](transitions.md#the-ways-out).
- **Locked doors on the way.** An edge can say `first = [{ unlock = 0 }]`, a door of the room, or `first = [{ gate = [x, y] }]`, a lock that is not a door. The traveller opens it before going, with the key Link holds. Once it is open, the edge needs no key: the key was spent on it. See [what Link has](world.md#what-link-has).
- **The big key and Zelda as things Link has.** `having(state)` gives `big_key` for the big key of the dungeon he is in, and `zelda_following` once she follows him. Picking up the big key brings a text box, which [`Drops`](interact.md#the-actions) now presses past.

## Checks, not items

The castle is done the way [the opening](opening.md#looking-for-a-sword) is: as `Check`s, places where something may be had, which never say what. Its checks are, from the top down:

- fight what is in the first cell room, and pick up what it leaves;
- the chest there;
- fight what is in the north-west room;
- the chest there;
- fight what is in the cell block;
- the chest in Zelda's cell;
- talk to whoever is there.

`free_zelda(graph)` is `find(graph, "zelda_following", CASTLE_CHECKS, ...)`. At each turn it takes the first check that is not yet made and can be reached with what Link has. Fights and talks come before chests, so a chest is opened only when nothing else can be reached, unless `every_chest=True`. That is the flag the issue asked for, for the chests on the way. The chest in Zelda's cell is listed before the talk because talking to her is what ends the search: with the flag, it is opened first.

In the game as it was sold, that comes to this. The first fight leaves a small key, which opens the door to the ledge. The north-west room's fight leaves another, which opens the door to the stairs. The cell block's fight leaves the big key. With it the gate opens, and talking to Zelda is the last check. No chest is opened. In a randomized game the keys may be in the chests instead. Then the fights are made, the door is still shut, nothing else can be reached, and the chests are opened until one gives a key. No code here knows which.

Getting there from the uncle is a `go_to` like any other. The guards on the way are fought by the executor's [fight interrupt](goals.md#interrupts) when they come close or stand in the only way, and the [mend interrupt](goals.md#interrupts) lifts pots when health is low.

## How it was checked

Every run starts from `castle_uncle`, the checkpoint just after the uncle gives Link the sword, with the bot playing everything from there. Ten runs each way:

| | freed | frames | deaths | replans |
| --- | --- | --- | --- | --- |
| `free_zelda` | 10 of 10 | 10,390 to 12,241 | 0 | 0 |
| `free_zelda_every_chest` | 10 of 10 | 10,331 to 16,324 | 1 | 1 |

The one death was in the run that took 16,324 frames. The game put Link back in the castle hall, and the bot went on down to Zelda from there. A separate test kills Link on purpose in the room of pits, and he goes on to free her.

The live tests in `tests/test_castle_live.py` check the issue's bar (at least 9 of 10 from the checkpoint, both ways). They also check that, by default, the keys come from the fights and no chest is opened, and that with `every_chest` all three chests on the way are opened.

One fix came out of these runs. When getting clear of an enemy, Link would sometimes pick a spot on the very edge of the room he had just entered. Walking there took him back over the edge into the room before, and the journey failed and had to be planned again. [Getting clear](survival.md) now keeps 24 pixels off a room's edges.

## What falls short

- **The checks are listed by hand.** As in the opening, `CASTLE_CHECKS` is written in the code. They belong in the world graph's data.
- **Keys are a flag.** The planner knows whether Link holds a small key, not how many, so a route through two locked doors with one key looks open. Here every key is used before the next is found, so it never mattered.
- **The trooper is fought with the sword.** The walkthrough suggests stunning it with the boomerang or throwing the cell block's pots at it. The sword with the [stand-off](tactics.md) won every time, but it is the fight most likely to cost health. Pots are left for later.
- **The validator cannot walk the dungeon.** Its edges need keys that only fights give, and the validator does not fight. The edges are marked `checked` because the rescue walked them, end to end, every run.
- **The escort is only started.** Zelda follows Link at the end. Taking her out is the next issue.
