# The castle: down to Zelda's cell, and out to the sanctuary

[`castle.py`](../src/alttp_bot/castle.py) takes Link from the moment his uncle gives him the sword, through the castle and down its dungeon, to Zelda's cell, and talks to her. That is `free_zelda`, done when the game says she follows him. Then `escape` takes the two of them back up to the throne room, behind the shelf there, through the sewers and into the sanctuary. It is done when the game says she is rescued.

```sh
uv run alttp-bot scenario run free_zelda --repeat 10
uv run alttp-bot scenario run free_zelda_every_chest --repeat 10
uv run alttp-bot scenario run escape --repeat 10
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
| `castle_cells_2_corner` | 0082 | Above the room of pits, a corner of its upper level, reached only from the corridor west |
| `castle_cells_1_corner` | 0072 | North of that, a corner of the first floor down above its lower floor, with a ledge on its north side |

**The way back up with Zelda** (issue 46) is not the way down. Once she is freed the blue guards come back in the room of pits and on the first floor down's lower floor, and the way down goes through both. A walkthrough says to take the stairs up to the upper level instead. In the corridor west (`castle_cells_3`), stairs in the middle of the north wall go up to a strip that runs east, above the room of pits, into its top-left corner. From there a passage goes north into a corner of the first floor down. That corner's north side is a ledge, and Link hops off it onto the lower floor, on the room's other layer, beside the stairs up to the walkway. The room of pits is passed by, and so is the long walk across the lower floor. The pathfinding takes an indoor ledge for a hop only downwards onto the other layer or towards a wall, so the graph says this one with `first = [{ hop = [1120, 4016], to = "up" }]`: Link stands there and walks north until he has been in the air and has come down (`Hop`). It goes one way only: the corners have no way up to them from below. On the game as it was sold, Link and Zelda went from her cell to the upper floor this way in 3,055 frames, and the old way took about 3,340. The old way's two edges had said 350 and 250 frames, about half what they take, and now say 550 and 650.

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

## Out to the sanctuary

The escape starts from a new checkpoint, `zelda_rescued`: Link in the cell block, Zelda following, the moment after she was spoken to. It is made the way the others are, by replaying a recorded route, [`routes/zelda.json`](../src/alttp_bot/routes/zelda.json). The route is the bot's own rescue from `castle_uncle`, recorded. It opened no chest, so Link has no lamp.

The way out was walked in the game a room at a time.

| Region | Room | What is there |
|---|---|---|
| `throne_room` | 0051 | Two blue guards, and a shelf in front of the door north |
| `sewer_entry` | 0041 | Dark. Rats, and stairs down |
| `sewer_dark` | 0042 | Dark. Six snakes, and two staircases |
| `sewer_key` | 0032 | Snakes and keese, a chest, a locked door north |
| `sewer_water_1` | 0022 | Dark, with water. A door west |
| `sewer_water_2` | 0021 | Rats and keese, one of the rats carrying a key, and a locked door north |
| `sewer_levers` | 0011 | Rats. The middle of three blocks below the stairs north slides up. Behind two cracked walls, three chests |
| `sanctuary_back` | 0002 | Two levers on the wall and a shutter south. The right lever opens it |
| `sanctuary` | 0012 | The priest, a scene with Zelda, and a chest |

What it took:

- **Pushing and pulling on the way.** An edge can say `first = [{ push = [x, y], to = "right", far = 44 }]`: Link stands at that point and walks that way until he has gone `far` pixels, because what he pushes moves with him. `{ pull = [x, y], to = "down" }` does the same holding A, for a lever. [`Shift`](interact.md#the-actions) does it, and waits a moment after for what moved to come to rest. The shelf, the block and the lever are all done this way. The distances were found in the game: the shelf slides 34 pixels and stops, and Link walks 15 before he touches it.
- **The shelf wants the lamp.** The game's own code moves the shelf only when Zelda is following, Link owns the lamp and is not dashing, and he walks into it from the left. So the edge needs `zelda_following` and `lamp`. Without the lamp the shelf does not move, which is what the checkpoint found. The item randomizer takes the lamp check out of that code, which the bot reads from the ROM: on a seed the edge needs only Zelda. See [randomizer seeds](randomizer.md).
- **Shutters that open when Link comes near.** Coming back up through the north-west room, its two shutters were shut with no guard left in it. They open once Link is in that part of the room. The traveller now walks up to a shut shutter and waits there for it before it gives the edge up. See [the journey](world.md#following-a-route).
- **The room's doors, read again.** The word the game keeps the room's door count in is used for other things once Link has stood in a doorway or read a text box: it reads 0. The doors are then read from the list itself, which is still whole. Before that, a door Link had just unlocked was nowhere, and so was the lever room's shutter.
- **A key against a wall.** The rat's key can fall where its middle is in the wall. The game counts Link's head when he walks onto a pickup, so [`over`](interact.md#the-actions) now does too, and he takes it standing below.
- **A lever that is already down.** Link moves only a few pixels when he pulls the lever, and sometimes fewer than the step waits for. The shutter opened all the same, but the step said it had failed, and every try after it pulled at a lever that was already down. A push or pull that seems to move nothing is now let pass when the edge's exit can be reached afterwards.
- **Text boxes between tasks.** Zelda speaks in the lever room, and once as a fight ended. The executor waits for Link to be free before it starts the next task, and nothing pressed A. It now presses past a text box while it waits.
- **Zelda rescued as something Link has.** `having(state)` gives `zelda_rescued` once the game's story value is 2 or more.

The dark rooms needed nothing. The bot reads the map from memory, and the dark does not hide that, so the edge into them needs nothing either.

### Checks on the way out

`escape(graph)` is a `find` for `zelda_rescued`, then the sanctuary's chest. Its checks are:

- fight what is in the flooded sewer, west, and pick up what it leaves;
- go into the sanctuary (a new kind of check, `Check(region, go=True)`: arriving is what makes it, since the scene plays on the way in);
- the chest in Zelda's cell;
- the chest in the sewer's key room;
- the three chests of the sewer's secret room, behind a cracked wall that a bomb or a run with the boots opens (see below).

From the checkpoint nothing but a chest can be reached: the shelf needs the lamp. So the chest in Zelda's cell is opened first, and it gives the lamp. The key room's door is then the next thing in the way, so its chest is opened, and gives a key. That reaches the rats, whose key reaches the sanctuary. As in the castle, nothing here says what any check gives: it is all read from the game as it happens. After the checks on the way, the escape tries the castle's chests passed on the way down: on the unrandomized game they hold nothing it needs, but on a seed a key may be in one. With `every_chest`, as in a whole run, the escape's checks are made in the order they are listed, so they are listed in the order Link passes them: the key room's chest before the rats below it, since the graph's way through the sewers goes one way only, and arriving at the sanctuary last, since it ends the escape. Before, the rats came first, and a run that already had a key went down past the chest and could not come back for it. Set beside a seed's spoiler log ([item locations](locations.md)), that chest was missing.

**The secret room.** In the sewer room with the block (room 0011), door 1 is a cracked wall on the left at (800,904). Behind it is a side room of the same room, with three chests at (576,792), (608,792) and (640,792), which are its chests 0, 1 and 2. The graph has it as the region `sewer_secret`, behind an edge with `first = [{ blast = 1 }]` and `needs = [["bombs", "boots"]]`. `BreakWall` ([items](items.md#walls-that-give-way)) opens it: with the boots Link runs into it, and otherwise he bombs it. Once open, the wall stays open in the save data (bit `0x4000` of the room's flags), so a replan walks straight in. On the unrandomized game Link has neither by then and the escape passes the room by, as before. A whole run comes back for it once it has either: after the rescue the mantle behind the throne stays moved and the sewers' locked doors stay open, so the way in is from the castle's front door (issue 88). The sanctuary's way back to the lever room stays shut. On a seed he may have either, and with `every_chest`, as in a whole run, the three chests are opened after the rats and before the sanctuary. They are tried whatever Link's health. For a while they were held back below two hearts: on the `kveDjmPeMm` seed, which has bombs in the Boomerang chest, Link went in with one and a quarter hearts, opened all three chests and died to a rat on the way out, his sixth death of the run, which ended it. On the `6vBNKwVNvP` seed that gate passed the room by with bombs in hand, and taking the chests was judged worth the risk (issue 48). From `zelda_rescued`, with bombs written into memory, and again with the boots, the escape opened the wall and all three chests and reached the sanctuary (`tests/test_castle_live.py`).

The sanctuary's chest is reached by a set way (`APPROACHES` in `goals.py`). The priest stands just below and right of it, at (1258,615), and does not move. The quickest way from where the scene leaves Link, (1272,568), cut in diagonally beside him to (1264,592) and was stopped there until the chest was given up. Link now goes straight down to (1272,640), past the priest, left to (1242,640), and up to (1242,600), which is 6 pixels left of the chest's middle, clear of the priest, and still opens it. The way is walked without keeping off people: the bot's boxes for them are larger than what stops Link, and they would have it go round further. From the scene's end it takes about 230 frames. The chest is still tried twice and then gone on without, and Zelda is rescued either way.

### How the escape was checked

Every run starts from `zelda_rescued`, the checkpoint in the cell block with Zelda freed and following, with the bot playing everything from there to the end of the priest's talk:

| | reached the sanctuary | frames | deaths | replans |
| --- | --- | --- | --- | --- |
| `escape` | 10 of 10 | 16,979 to 25,913 | 3 | 3 |

Three runs each lost Link once on the way, and each went on from where the game put him back and reached the sanctuary. The slowest run, 25,913 frames, was one of them. Every run ended in the sanctuary with the game's progress at 2 and Zelda no longer following.

The live tests in `tests/test_castle_live.py` check the issue's bar (at least 9 of 10 from the checkpoint). They also check that the lamp and the keys on the way out are read from what was done, not assumed.

The first ten runs reached the sanctuary 6 times. Four failed at the lever, which led to the fix for a lever that is already down, above.

## What falls short

- **The checks are listed by hand.** As in the opening, `CASTLE_CHECKS` is written in the code. They belong in the world graph's data.
- **Keys are a flag.** The planner knows whether Link holds a small key, not how many, so a route through two locked doors with one key looks open. Here every key is used before the next is found, so it never mattered.
- **The trooper is fought with the sword.** The walkthrough suggests stunning it with the boomerang or throwing the cell block's pots at it. The sword with the [stand-off](tactics.md) won every time, but it is the fight most likely to cost health. Pots are left for later.
- **The validator cannot walk the dungeon.** Its edges need keys that only fights give, and the validator does not fight. The edges are marked `checked` because the rescue walked them, end to end, every run.
- **The sanctuary's chest is not opened.** See above. In the game Link can stand 4 pixels left of its middle and open it, coming up its left side.
- **Dying on the way out is not tried on purpose.** Link died in three of the ten runs and the bot went on each time, but no test kills him in the sewers on purpose, as one does in the room of pits.
- **The rats' room is slow.** The fight in the flooded sewer has run out its 3,600 frames once before the next try finished it: some of the rats and keese are hard to reach.
- **Where to push and pull is written in the graph.** The shelf, the block and the lever are found by where Link must stand, not by reading them from the room. The lever room's sprites say which lever is right; the graph says it by place.
