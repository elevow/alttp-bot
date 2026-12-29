# The world graph and routes across it

[Transitions](transitions.md) take Link through one exit. [`world.py`](../src/alttp_bot/world.py) knows which exits to take: it holds the world as a graph, and plans a route across many rooms and areas. [`journey.py`](../src/alttp_bot/journey.py) follows such a route in the game, and checks the graph against the game.

```python
from alttp_bot.world import having, load_graph
from alttp_bot.journey import travel

graph = load_graph()
here = graph.locate(state, grid)  # the region Link is in
plan = graph.route(here.key, "throne_room", having(state))
if isinstance(plan, Blocked):
    print(plan)  # "no route ... without: sword"
else:
    result = travel(emulator, graph, plan, tiles, entrances)
```

```sh
uv run alttp-bot graph list
uv run alttp-bot graph route links_house palace_boss_door --vanilla
uv run alttp-bot graph validate
```

## Regions and edges

A **region** is somewhere Link can walk about freely: a room, a part of a room, or a part of an overworld area. The castle's large area is four regions, because its walls and hedges cut it up: the ground outside the walls, the walled garden, the courtyard at the front door, and the top of the west wall.

An **edge** is one way from a region to another. It is either an exit to go through, or a walk within one place that something has to be cleared for. Edges go one way. The way back is another edge, and often there is none: Link can jump down off the castle wall and cannot climb back.

## The file

The graph is data: [`graph/hyrule.toml`](../src/alttp_bot/graph/hyrule.toml). Nothing about any room is in the code.

```toml
[regions.castle_garden]
name = "the castle's walled garden"
place = "overworld 1B"
anchor = [2248, 1768]
states = ["castle_courtyard"]

[[edges]]
from = "castle_garden"
to = "castle_steps"
by = "walk"
first = [{ cut = [2256, 1808] }]
needs = ["sword"]
frames = 400
checked = true
```

A region has:

| Field | Meaning |
|---|---|
| `name` | What to call it in a plan |
| `place` | The room or overworld area it is in, as the [game state](gamestate.md) names it |
| `anchor`, `layer` | A position in it that Link can stand on. Needed when a place has more than one region |
| `states` | Savestates that start in it, for the validator |
| `sets` | Events that being here makes true from then on, such as `zelda_rescued` |
| `vanilla` | What Link is given here in the unrandomized game. See [what Link has](#what-link-has) |
| `water` | True for a region of deep water, where Link cannot play the flute |
| `dungeon` | The game's number for the dungeon the region is in, if any (4, the Eastern Palace). A route to it from outside every dungeon counts that dungeon's saved keys |

An edge has:

| Field | Meaning |
|---|---|
| `from`, `to` | The two regions |
| `by` | `door`, `stairs`, `hole`, `edge` or `entrance`, which are the [kinds of exit](transitions.md#the-ways-out), or `walk` |
| `slot` | For a door, its number in the room |
| `side` | `up`, `down`, `left` or `right`: the way Link walks to go through, when that picks the exit out |
| `at` | Where the exit is, when a place has several of a kind |
| `first` | What to do before going: clear a bush, or a pot indoors, with `{ lift = [x, y] }` or a bush with `{ cut = [x, y] }`, unlock a door of the room with `{ unlock = number }`, open a big-key gate that is not a door with `{ gate = [x, y] }`, open a wall that gives way to a bomb or a run with the boots with `{ blast = number }` (see [items](items.md#walls-that-give-way)), run into rocks or the lumberjacks' treetop outdoors with `{ bonk = [x, y], to = "up" }`, standing at that point and running that way (see [items](items.md#rocks-that-give-way)), or push or pull something with `{ push = [x, y], to = "right" }` or `{ pull = [x, y], to = "down" }`: Link stands at that point and walks that way, holding A for a pull, until he has gone `far` pixels (8 if not given), or hop off a ledge the pathfinding does not take for one with `{ hop = [x, y], to = "up" }`: Link stands at that point and walks that way until he has been in the air and has come down (see [the castle](castle.md#the-way-down)), bomb a cracked wall outdoors with `{ bomb = [x, y] }`, putting the bomb down standing at that point, or picking it up and throwing it with `throw = "up"`, for a crystal switch out of reach; the game keeps the wall open after, so it is not bombed again (the bit `0x02` of the area's overworld flag), put the magic cape on at a point with `{ cape = [x, y] }`, to take the edge in it (it comes off once Link is through), shoot the hookshot across a gap with `{ hook = [x, y], to = "right" }`, hammer down a peg with `{ pound = [x, y], to = "left" }`, use a medallion with `{ cast = ["bombos", "quake"] }`, the first of them he can use, passed over if Link has not got it or the magic for it, or fight what is in the room with `{ fight = [[x, y, width, height], ...] }`, from each box in turn, Link's body kept inside it (see [tactics](tactics.md#fighting-from-one-place-then-another)); with no boxes, from anywhere; with `every = false`, one still alive after 1200 frames is left. In the Tower of Hera (issue 68): have the pegs of one colour up with `{ strike = [x, y], up = "blue" }` (or `"orange"`), by the crystal switch at that place, struck only if they are not up already; and break the floor tiles that fly at Link with `{ swat = [x, y] }`, standing there. In the Desert Palace (issue 67): pray with the book where Link stands with `{ pray = [x, y], to = "up" }`, and step on a floor switch, which walking keeps off, with `{ tread = [x, y] }`. Torches are lit on a way too, with `light`. For a check only, `{ light = [0, 1, 3, 2] }` lights torches by their numbers. A walk whose way is open already skips all of these but `{ pass = [] }`, which says how to walk it |
| `needs` | What Link must have. See below |
| `frames` | About how long it takes, for choosing between routes. 300 if left out |
| `checked` | Whether the validator has walked it |
| `note` | Anything worth saying to whoever reads the file |

With none of `slot`, `side` and `at`, an edge means the nearest exit of its kind.

### Restarts

A restart is a way from anywhere (issue 44): save and quit from the save menu, load the same file again, and start at Link's house or the sanctuary. The file lists them apart from the edges:

```toml
[[restarts]]
to = "links_house"
start = 0
needs = ["zelda_rescued", "no_follower"]
frames = 500
```

| Field | Meaning |
|---|---|
| `to` | The region Link starts in |
| `start` | The line to choose when the game asks where to start: 0 is Link's house, 1 the sanctuary, 2 the mountain cave, which is the old man's home and is offered once he has been brought there (`old_man_rescued`) |
| `needs`, `frames`, `checked`, `note` | As for an edge |

`route` can take one from any region but the one it goes to, as an edge `by = "quit"` with its `start` as the slot. The game asks where to start only once Zelda is in the sanctuary. Before that it starts Link in his uncle's passage, or with Zelda following, where he was, so both restarts need `zelda_rescued`. Someone following Link would be lost or moved, so they need `no_follower` too. On the real game it took about 500 frames from Select to Link back in control, with his health made up to three hearts: less than the walk home from anywhere but the yard. A restart Link cannot take is never given as what shuts a way in a `Blocked`.

From the Dark World it is the same until Agahnim is beaten: Link starts in the Light World. After that the game asks nothing, and a file saved in the Dark World starts on the pyramid. So there is a fourth restart, with `dark = true`, which `route` takes only from the Dark World once `agahnim_defeated` is had, and then it takes none of the others from there. Both were seen in the game, with the story's value written into memory (issue 72).

### Flights

A flight is a way from anywhere outdoors in the Light World (issue 72): play the flute, and the bird takes Link to one of its eight stops.

```toml
[[flights]]
to = "desert_warp"
stop = 5
needs = ["flute_bird", "no_follower"]
frames = 800
```

`stop` is the stop's place on the flute's map, from 0. `route` takes a flight as an edge `by = "flute"`, and like a restart it is never what shuts a way in a `Blocked`. The flute calls the bird only once it has been played to Kakariko's weathervane, which the [collect loop](collect.md) does by itself as soon as Link has it.

### The mirror and its portal

An edge `by = "mirror"` says where Link stands in the Dark World to use the mirror. The mirror leaves a portal at that spot in the Light World, which takes him back until he saves and quits, or uses the mirror again. So for each such edge the graph has the way back by itself, `by = "portal"`, which needs the portal to be there: the need is named for its spot (`portal_name`), and `having(state)` reads the spot from the game (`GameState.portal`). Link does not stand on the very pixel, so a spot is known by its 16-pixel block, and the `at` of an edge by the mirror is the middle of one.

## What an edge needs

`needs` is a list of names. Every one must be had. A list inside the list means any one of those will do.

```toml
needs = ["small_key", ["lamp", "fire_rod"]]   # a small key, and a lamp or the fire rod
```

A need can also be met by the ROM: the item randomizer changes a few of the game's own rules, which `romrules.py` reads from the ROM's code, and `load_graph(rules=...)` drops the needs they meet. The shelf behind the throne needs `["lamp", "mantle_moves_without_lamp"]`: the lamp on the unrandomized game, nothing on a seed. See [randomizer seeds](randomizer.md).

The names are not known to the code. `sword`, `lamp` and the rest are the [inventory's](gamestate.md) names so that `having(state)` can supply them, and `zelda_rescued` is just a word that a region's `sets` supplies. This is what the issue asked for: item logic for the randomizer can read the same file and decide for itself what the names mean.

## What Link has

`route(start, goal, have)` uses only edges whose needs `have` meets. `having(state)` reads `have` from the game: every item held, `small_key` if Link holds a key of the dungeon he is in, `big_key` if he holds its big key, `zelda_following` if Zelda follows him, `no_follower` if nobody does (early in the game an unseen follower carries Zelda's messages), `zelda_rescued` once the game's story has passed her rescue, `agahnim_defeated` once it has passed Agahnim's defeat (story value 3), and `cape_magic` if he has the 24 magic it takes to go through the lightning at Agahnim's tower in the cape. `mitts` is had with the Titan's Mitts, which lift the dark rocks. The flute gives `flute_asleep` until the bird is woken, and `flute_bird` after. On a seed Link can hold the shovel and the flute at once, one behind the other in the menu, and both are seen.

An edge that unlocks a door needs its key only until the door is open. The traveller notes the event `opened: <edge>` when it opens the door, or finds it open, and with that the edge's `small_key` or `big_key` need is met. The key was spent on the door, so the bot could not get through again without it otherwise.

The game keeps the door open too, in the room's word of the save data (doors 0 to 3 in the top four bits), and a file played again after a death or a reset brings it back with its key spent (issue 55). So what a route counts on (`Look.held` in the [goals](goals.md)) has `opened: <edge>` for every edge whose doors the game says are open: `doors_opened(emulator, state, rooms)` reads the rooms' words, and the flags of the room Link is in, whose word is saved only as he leaves it; `graph.opened(doors)` names the edges. Only a door of a room counts this way: the game keeps no flag for a gate that is not a door, so a gate's edge is noted open only by the traveller. A cracked wall broken with a bomb or the boots (`{ blast = number }`) counts the same way (issue 62): the game sets its door's bit the moment it is broken, and once its edge is `opened`, the edge's need of bombs or the boots is met. So the check behind a wall broken on an earlier visit can be walked to with no bombs left. Read in the game for Blind's hideout, the well and the chicken house.

A small key opens one door and is gone (issue 56). `route(..., keys=n)` counts them: Link holds `n`, each locked door still shut on the way uses one up and is open after, and `small_key` is had only while one is left. A door already open (`opened: <edge>`) takes none, and a region whose `vanilla` gives a key adds one, once. The plan says how many are left (`Plan.keys`). Without `keys` a small key is had or not, and one opens every door, as before; everything that plans while playing passes the keys Link holds, as the game counts them for the dungeon he is in (none outside one). Outside every dungeon, a route to a region with a `dungeon` counts that dungeon's keys and big key from the save data instead (`Look.toward`, issue 88): out of the Eastern Palace's north room by save and quit, Link still held the key taken there, and without it the walk back to the dark room's pots, through a locked door, was given up at his house. On seed 5yoA64E4Mm Link stood in the sewers' key room holding one key, and the way to the secret room, through two locked doors, was planned with it: he spent it on the first, found no way at the second, and gave the target up. Counted, the one key reaches the rats, and their key the second door.

Two things add to it along a route.

- A region's **`sets`** always count once Link has been there. They are events, and they happen in any game.
- A region's **`vanilla`** counts only with `route(..., vanilla=True)`. It is what the unrandomized game hands Link there: the sword from his uncle, the lamp from a chest. In a randomized game those places hold something else, so a route does not count on them unless told to.

So the same graph answers two questions. With `vanilla=True`: what is the way through the unrandomized game? Without: where can Link get to with what he has now?

The second is how a real run would use it, and it is safe to. The traveller checks each edge's needs against the game when it gets there, not against the plan. A plan that counted on a sword Link was never given stops at the hedge and says so.

## Routes

`route` gives a `Plan`, or a `Blocked` when there is no way.

| `Plan` | |
|---|---|
| `edges` | The edges in order |
| `regions` | The regions it passes through |
| `frames` | The edges' estimates added up |
| `have` | What Link is expected to have at the end |
| `vanilla` | Whether it was planned with `vanilla=True`. A new route planned on the way is planned the same |
| `unchecked` | The edges on it the validator has not walked |
| `describe(graph)` | The plan as numbered steps |

A `Blocked` says which regions can be reached and what the edges leading out of them lack: `no route from links_house to palace_boss_door without: sword, zelda_rescued`.

The search is over pairs of a region and what Link has, so a route can go somewhere for the sake of what is there and come back.

## Which region Link is in

`graph.locate(state, grid)` gives the region. A place with one region needs no more than the place's name. With several, Link is in the one whose anchor he can [walk to](pathfinding.md#what-can-be-reached) and that can walk to him. Both ways matter: from the top of the castle wall Link can get down to the courtyard, so the courtyard's anchor can be reached from the wall, but the wall cannot be reached from the courtyard.

A region can be deep water, with its anchor there. While Link swims, or when he has the flippers and can walk to none of the anchors, he is in the region he is the shortest swim from.

When cutting a hedge has joined two regions, both fit, and the nearer anchor wins.

## Following a route

`travel(emulator, graph, plan, tiles, entrances)` steps the game to the end of the plan and gives a `Travelled`: how many edges were `taken`, the `frames`, the final `state`, and a `problem` if it stopped short. `Traveller` is the same one frame at a time.

For each edge it:

1. checks the edge's needs against what the game says Link has, and stops if they are not met;
2. does each thing in `first`: clears a bush from its nearest side, leaning into it for a moment first since a walk can end a pixel short, unlocks a door, or pushes or pulls from where it says. A walk whose way is already open skips this. A push or pull that moves nothing is not a failure if the exit can be reached afterwards: a lever stays pulled, so a second try at the edge finds it down;
3. takes the exit with a [crossing](transitions.md#going-through), or for a `walk` goes to the next region's anchor, or for a restart saves and quits and loads the file again with `SaveAndQuit` (see [the opening](opening.md#the-screens-before-the-game)). If the exit is a shutter that is shut, it walks up to it and waits a second for it to open, twice, before it gives the edge up: some shutters open only once Link is in their part of the room;
4. finds the region Link is now in, and stops if it is not the one the edge named.

Text boxes on the way are pressed past.

**Swimming.** An edge that needs the flippers is planned [across deep water](pathfinding.md). So is any edge that Link starts while swimming, or with water between him and its region, since a hit can leave him in it. All of this only with the flippers: without them no route touches deep water, and with them the routes on land stay as they were.

An edge that fails is tried once more, and then given up: the traveller asks the graph for another route to the plan's goal from wherever Link is, without that edge. Each edge also has a budget of frames. [Getting unstuck](recovery.md#the-traveller-try-again-then-go-another-way) has the rules. `Travelled.recoveries` lists what was done on the way.

## Checking the graph against the game

```sh
uv run alttp-bot graph validate
```

For each edge the validator picks the savestate with the shortest route to the edge's start, loads it, follows the route and takes the edge.

| Verdict | Meaning |
|---|---|
| `ok` | Link ended in the region the edge names |
| `BROKEN` | He did not, three times running from different start frames. One try can be spoiled by a guard |
| `not tried` | No savestate has a route to it, or Link got there without what it needs, or he did not get there |

An edge that fails is not used in routes to later edges. The command also says which edges passed and are not yet marked `checked` in the file, and exits with an error if any is broken.

It loads savestates, so it is a [testing tool](scenarios.md) and no part of play.

## What is in the graph

The file has 172 regions in 104 rooms and areas, and 342 edges. It is in two parts.

**Walked: 31 regions and 55 edges.** Link's house and the fields by it, the four regions round the castle, the secret passage, the castle's ground floor, its upper floor, the throne room, the castle dungeon down to Zelda's cell, and the sewers out to the sanctuary. The validator passes the first 33. The dungeon's 14 were walked by the [rescue](castle.md), and the sewers' 8 by the [escape](castle.md#out-to-the-sanctuary), one room at a time and then end to end; they are marked `checked` from that.

**Not walked: 54 regions and 104 edges.** The castle dungeon's way back up with Zelda, past the room of pits (issue 46), is among them, with its two corners and three edges: the escape's tests walk it, from Zelda's cell. Outside the sanctuary, the way east and the Eastern Palace to the room before its boss. The way east goes round the castle: its grounds have no way east on foot, since the moat runs down their east side and the one gap, east of the courtyard, is shut by a big rock. So from the graveyard Link goes down the river's east bank (overworld 1D) into 25 and on to 2D, east of his house, which joins his yard to the west and the road to the Eastern Palace to the east, through 2E and up its grounds to the palace's door. Before issue 52 the graph joined the castle's grounds straight to 1D, across the moat, both ways. `tests/test_east_live.py` walks from the sanctuary to the yard of Link's house by the river, into the palace's entrance and back to the yard, through each area in order. The sewer's secret room and the two edges to and from it are among them: the validator has not walked them, but the escape's tests have, with bombs and with the boots. So are the bonk rocks west of the sanctuary, their cave and the area with the pond that leads to them, and their six edges: `tests/test_bonk_live.py` walks there from the sanctuary with the boots written in, opens the cave's chest and walks back, but no savestate is near enough for the validator. So are the lumberjacks' clearing, the cave under their tree, the area below the mountain that leads there, and their six edges: `tests/test_lumberjack_live.py` walks there from the sanctuary with Agahnim's defeat and the boots written in, runs into the tree, drops into the cave, takes what stands there and walks back. The door north of their house leads to the cave's foot, below the ledge where the tree's item stands, with two edges: it is open from the start, and the collect journeys on the seeds walk in by it to see the item (issue 49). So are the Lost Woods, west of the lumberjacks, and their eight edges: the woods, the mushroom's patch, shut in by two bushes, and the thieves' hideout in two regions, its top reached down a hole under a bush and its foot by the door in a stump. `tests/test_lost_woods_live.py` walks there from the sanctuary with nothing written in, takes the mushroom and what stands at the hideout's top, hops down off the top and walks back. So is Kakariko, south of the woods, with 11 regions and 22 edges: the path between, the village, the tavern's back room, the well and its top, Blind's hideout in four regions and the chicken house in two. The tavern's back door is walked down into, the well is dropped into off the ledge above it, Blind's chests are reached after seven pushes of the blocks round them, found by a search over the room, and three cracked walls need a bomb, with pots lifted past two of them. `tests/test_kakariko_live.py` walks there from the sanctuary with nothing written in, takes all twelve places, with the bombs from the well's bottom chest, and walks back. So is the road from Link's house to Kakariko, with 4 regions and 10 edges. The field west of the house is walled to the west, and so is the haunted grove to the east, so the road goes round the south: down a strip at the field's foot, west below the grove, up through a gap at its south-west corner, and west and up into the village. Before it was there, the only way from the house to Kakariko went through the castle and the sewers. `tests/test_road_live.py` walks it from Kakariko to the yard of the house and back, through each area in order. So is the ground south of Kakariko, with 6 regions and 12 edges (issue 59): the library, up the steps north of the road, and west of the road the race game. Its course is above the field below it, behind ledges that only drop down, and the way in is through the quarreling brothers' house: in at the east room's door (room 00F5), through the cracked wall between the rooms with a bomb (its door 0, which the room data calls a dash wall), and out of the west room's door (room 00F4) beside the race game's woman. From there a column of bushes is cut through into the course, and the finish, where its prize stands, is above the field. The two ways between the road and the field, which are one tile high along the brothers' roof and its foot, are no way through: Link is stopped at both. `test_the_library_and_the_race_prize_are_seen_and_a_prize_worth_it_is_had` in `tests/test_randomizer_live.py` walks all of it on a seed.

**Seven more places of the Light World**, each mapped as a part of its own area, with 18 regions and 36 edges, none walked by the validator:

- *On the way to the Eastern Palace:* Sahasrahla's hut, whose back room is behind a cracked wall that takes the boots or a bomb.
- *On the way to the desert:* the ground west of the dam, the desert's edge and Aginah's cave, whose back room is behind a cracked wall too.
- *On the road to Kakariko:* the haunted grove from its north side, through three bushes, to the spot where the flute is dug up.
- *Up the river past the witch's hut:* the river's banks, the ledge behind the hut, up past a big rock, the waterfall and Zora's Domain. Its deep water is walked round, since these are reached without the flippers.
- *From the castle's outer wall:* the first room of Agahnim's tower, in three regions. Lightning bars the door, and lets the cape by. The Master Sword would break it, but the bot cannot have that yet, so the edge asks for the cape. The shutters to the two ball-and-chain troopers and past them read shut until Link walks up to them, which carries him through.

**Across deep water, with the flippers** (issue 91), 9 regions and 17 edges, none walked by the validator:

- *Zora's Ledge,* swum to from Zora's Domain, and back.
- *Behind the waterfall:* from the ground by it, up over a ledge and across to the shallows at its foot, then into the cave with the two chests.
- *The hobo:* from the ground east of Link's house down to the lake's north shore on foot. From there Link swims to the river's mouth and up it, west into the water round the bridge, and left under the bridge. That last is a [passage](transitions.md#the-ways-out): nothing in the tiles shows it. The camp is a part of overworld 80, which it shares with the Master Sword's grove, so only [the part in view](tiles.md) is read. He swims out to the right, and back the same way: down the river, round to the north shore and up on foot.

`tests/test_light_world_live.py` makes the checks, but for the waterfall's, whose chests are only on a seed: `test_with_the_flippers_the_four_places_across_deep_water_are_collected` in `tests/test_randomizer_live.py` has the collect loop make all four.

**Death Mountain, west of the broken bridge** (issue 66), 11 regions and 20 edges, none walked by the validator:

- *The way up:* a big rock, lifted with the glove, stands before a cave west of the sanctuary. The cave is two dark rooms, which want the lamp, and comes out on the mountain. The old man is lost in the first room.
- *The mountain:* everything below the Tower of Hera is one region. Its ladders and ledges are walked. From it lead the old man's home and the cave in Spectacle Rock, whose top room is up a staircase.
- *Spectacle Rock and the Tower of Hera:* a warp tile below the rock leads to the Dark World, where Link, with no moon pearl, is a rabbit but can walk and use the mirror. An edge `by = "mirror"` says where he stands to use it, and Link puts the mirror on Y by himself. That brings him out on top of Spectacle Rock, from where he walks to the ground before the tower and into its first room, which is as far as the graph goes.

On seed Rv2lBbp2Gl, with the glove, the lamp, the mirror and five hearts written into memory, the collect loop had all three checks there in 10 runs of 10, each what the spoiler log says. Link died once in three of them, to boulders and deadrocks, and went on from where the game put him. The boulders cost him most on the ladders, where he cannot step aside.

**Death Mountain, east of the broken bridge** (issue 66), 15 regions and 32 edges, none walked by the validator:

- *The two bridges:* the hookshot pulls Link east over the broken bridge. It does not bring him back, as nothing on the west side can be bitten from the east. The upper bridge, by the Tower of Hera, has a peg in the way, which the hammer puts down, and is walked both ways. With the hookshot alone Link leaves the east by a restart.
- *Spiral Cave:* in by the upper door, down a hole to the ledge with the chest, and out by the lower door.
- *Paradox Cave:* in at the foot of the mountain. Its two upper chests are behind a wall that takes a bomb. Its five lower ones are past blue blocks, and the crystal switch for them is reached only by a bomb thrown up. A block pushed down lets Link out by the shop's door.
- *The Ether Tablet* stands before the Tower of Hera, and is read with the book and the master sword.

On seed Rv2lBbp2Gl, started at the old man's home with the glove, the lamp, the mirror, the hookshot, the book, the master sword, ten bombs and five hearts written into memory, the collect loop had all nine checks there in 10 runs of 10, five of them without the hammer. Each held what the spoiler log says. Link died once in five of them and went on.

**Played from power-on.** On the same seed `run collect` finds the glove, the lamp, the mirror and the hookshot by itself, and nothing is written into memory. All 11 checks open to it on the mountain (the old man, Spectacle Rock and its cave, Spiral Cave and the seven of Paradox Cave) were made in all 14 finished runs, each what the spoiler log says. The Ether Tablet was not tried, as it needs the master sword. Four of the runs were before [`Rest`](goals.md#interrupts) and ten with it:

| | Runs | Deaths in all | Runs with a death on the mountain |
|---|---|---|---|
| Before `Rest` | 4 | 11 | 2 |
| With `Rest` | 10 | 18 | 3 |

An eleventh, with `Rest`, froze on a lost answer from BizHawk and is not counted. The runs are too few to say how much `Rest` helps. The deaths left on the mountain are of two kinds. Two came while the old man followed Link past the deadrocks, where `Rest` holds off: a death there puts him back in the old man's cave, still followed and with his health back, just as quitting would. The other three were to mini moldorms in Spiral and Paradox Cave, two of them in one run.

Not mapped: Mimic Cave, whose ledge is reached only with the mirror from Turtle Rock's ledge in the Dark World (issue 81), and Floating Island, which takes the Titan's Mitt and the east of the Dark World (issue 74).

The flute's first stop is on the mountain, so with it Link needs neither the glove nor the lamp to get there.

**The Tower of Hera** (issue 68), 19 regions and 36 edges, none walked by the validator:

- *Pegs:* crystal switches put the blue pegs up and the orange ones down, or the other way round, in every room at once (`$7EC172`), and Link comes in with the blue ones up. An edge between pegs says which colour it wants up and by which switch. A region is a piece of floor with all pegs up, so where some are down, two regions are one floor and Link counts as in the nearest.
- *The basement:* the west part's floor tiles fly at Link, 22 of them, one every 96 frames, and the shutter to the east opens once the last has flown. Its pots, thrown, turn the switch by themselves. In the room of torches the big key's chest shows once four burn at once.
- *The second floor:* a shutter opens once three hardhat beetles are dead. They hurt little and throw Link far, and all round are pits down to the lobby, from where he climbs again.
- *The big chest* is on an island on the third floor. On the fourth, a star tile opens a hole; Link drops through it from above, since from below he lands on a star tile that shuts him off from the chest. The star tiles are back as they were each time a room is come into.
- *The fourth floor and the way up* are walked past the beetles, a bumper and a fire bar, with `{ pass = [] }`: fighting there killed Link in three tries of six, and passing in none of fifteen. A beetle can knock him into the hole there, down to a walled room on the third floor, whose way out is under a pot.

From the tower's door the collect loop cleared the tower in 10 runs of 10 (21,000 to 29,000 frames), with one or two deaths in each: all six places, Moldorm and the crystal. The runs start from one savestate a few frames apart, with seven hearts and what the seed gives by then written into memory.

The bot leaves the basement's east side, once it has the big key, by saving and quitting, which costs about 4000 frames. The mirror would be quicker, and is not used inside dungeons yet.

**The Desert Palace** (issue 67), 25 regions and their edges, none walked by the validator:

- *The front door* is behind a statue that walks aside when Link prays with the book, and is back each time the area is loaded. The door in the west, onto the ledge above, needs nothing, so Link leaves by it and by saving and quitting.
- *The back door* is on that ledge, shut in by four rocks that take the glove. The prize puts Link there too.
- *The sand traps* (debirandos) in the corridor lie across the only way. A pit is shut for some 150 frames in 400, and he goes over it then (`Sprite.sunk`).
- *The map chest* shows once Link stands on the switch under the pot behind it.
- *The item on the pillar* is knocked down with the boots: `knock_down`, and `Check(region, dash=True)`.
- *Keys:* the back's three locked doors each take the key from a pot in the room before (`POT_KEYS`). The one from the big chest or wherever it is opens the east.
- *The rooms of flying tiles* are not fought: Link takes the key from its pot and goes on.
- *What costs health:* the beamos lasers and flying tiles of the back rooms, then the leevers. Link does not hunt for hearts under either (`Mend.under_fire`). From before the door, with six hearts, the collect loop cleared the palace in 9 runs of 10 with all seed 6v1abk3dv7 gives by then (28,000 to 37,000 frames, with one death in eight of the nine, most of them undone by the fairy in the bottle). `tests/test_desert_live.py` at the reliability tier cleared 9 of 10 too. Without the second mail, second sword and fairy it cleared 6 of 10; in the other four Link died a fourth time, which ends a run.
- *The wall before the Lanmolas* moves once its four torches burn, lit with the lamp or the fire rod.

**Whirlpools, with the flippers,** 6 regions and 22 edges, none walked by the validator. Each lets Link out of its partner, and works both ways. The pairs are from a table in the ROM (`$16A5C` and `$1685B`), and were swum in the game:

- the lake, south of the island where the Ice Palace stands in the Dark World, and the water below the waterfall, near Zora's Domain;
- the river below the witch's hut, and the pond north-west of the dam, which is a short walk from Link's house;
- the pond west of the sanctuary, and the water south-east of the lake.

The fourth pair is in the Dark World and is not in the graph. `test_link_goes_by_each_whirlpool_both_ways` in `tests/test_light_world_live.py` takes all three both ways.

**The Dark World outdoors** (issue 72), 58 regions, and 11 more in the Light World that lead there or that the flute lands on. The pieces of ground, the ways between them and the spots for the mirror were worked out from the maps in the ROM, and the maps were set beside the game's in three areas, with no tile different. None is walked by the validator, but nearly every piece was walked to in the game.

- *Hammer and glove:* three warp tiles, each under a rock behind pegs: above Kakariko, south of the Eastern Palace and north of the dam.
- *Titan's Mitts:* three more, each under a dark rock: on the desert's south-west ledge, where only the bird goes, on the island in the lake, and in the east of Death Mountain. The desert's leads to the Swamp of Evil, and the lake's to the ground before the Ice Palace. The dark rock above Kakariko opens a way to the first of the hammer's.
- *Standing on it:* a warp tile takes Link only if he stops on it. At a walk he is soon over it, so [the crossing](transitions.md) lets go of the pad there.
- *The Moon Pearl:* without it Link is a bunny in the Dark World. He can walk, and use the mirror, and lift, cut and pound nothing, so every edge there that starts with one of those needs `moon_pearl`. The portals do not, and Link was taken through one, out by the mirror and in again as a bunny.
- *Bushes, rocks and pegs* are back each time an area is loaded.

Not mapped: the top of the Dark World's Death Mountain and Turtle Rock's portal, and anything indoors.

`tests/test_dark_world_live.py` asks the collect loop for one place after another, drawn at random from all the ground outdoors that is open in both worlds, on two seeds that open the Dark World, with what each gives by then written into memory.

## What has not been checked, and what is missing

- **The route to the Eastern Palace is not validated.** The issue's "done when" asks for a valid plan from Link's bed to the palace's boss door, and for the validator to pass every edge. `route` returns that plan, and 2 of its 24 edges are walked.
- **The unwalked part may be wrong.** Its staircases are from the game's room headers and should hold. Its doors are guessed from the grid of rooms, and what each needs is from memory. Several rooms there will turn out to be more than one region. The dungeon was like that: walking it found a room in two parts, two passages with no door where doors had been guessed, and a gate that is not a door.
- **Keys are a flag, not a count.** `small_key` means Link holds at least one. A route through three locked doors does not know it takes three keys, or that a key from one dungeon is no use in another.
- **Most events cannot be read from the game.** `zelda_following`, `zelda_rescued` and `agahnim_defeated` are read now, from who follows Link and how far the story has gone. Others are set by passing through a region in a plan, and have to be passed in at the start of a run.
- **The validator cannot walk the dungeon.** Its edges need keys that only fights give, and the validator does not fight. The rescue walked them instead.
- **`vanilla` is not item logic.** It is a list per region, enough to plan the unrandomized game. Chests, drops and what a randomizer does with them belong to the item logic milestone.
- **Open randomizer logic was not used.** The two best known, the entrance randomizer and the VT randomizer, are both under the MIT licence, so they could be. But their graphs are of logical regions with rules written as code. They have no rooms, doors or positions, which is most of what this graph is. They are a good check on `needs` later, not a seed.
- **Guards.** The traveller does not fight. The validator's long routes through the castle arrive with half a heart left.
- **Bushes are the only thing cleared.** Pots, rocks, blocks and switches that open a way are not handled.
- **Costs are rough.** `frames` was typed in from a few runs. It is good enough to prefer a short way to a long one.
