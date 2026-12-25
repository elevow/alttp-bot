# Finding the way across a room

[Walking](movement.md) goes straight at a point. [`pathfinding.py`](../src/alttp_bot/pathfinding.py) works out which points: a route round the walls, over the stairs and off the ledges of one room or one overworld area, as waypoints for the walker. It also answers what can be reached at all.

```python
from alttp_bot.pathfinding import NavGrid, go_to

result = go_to(emulator, 2496, 8632, tiles)  # tiles is a TileReader
if result.outcome is Outcome.UNREACHABLE:
    ...

nav = NavGrid(grid)
reach = nav.reach((link.x, link.y, link.layer))
for chest, spot in reach.things(room).chests:
    go_to(emulator, *spot.point, tiles, spot.layer)
    face(emulator, spot.facing)
```

It works inside one room or area. Going from one to the next is [transitions](transitions.md), which is built on this.

## Where Link fits

The search runs over the [tile grid](tiles.md). A place Link can stand is his 16 by 16 body on two by two tiles that can all be walked on. Using the body's own size is the same as growing every wall by Link's size, and it is exact, because the game's tiles and Link's body share the 8-pixel grid. A gap one tile wide is closed; a gap two tiles wide is open, and the game does let him through those.

From each such place Link can step to the eight around it. A diagonal step needs both of the places beside it free too, so he never cuts a corner.

## What it costs

Costs are frames of walking, so the cheapest route is the quickest, and `route.frames` is an estimate of the time. In the rooms tested it is within about a tenth of the real time when nothing gets in the way.

| Ground | How it counts |
|---|---|
| Floor and other [safe ground](tiles.md#terrain) | 1.5 pixels a frame; diagonally 1 on each axis |
| Shallow water, tall grass | Slower, as [measured](movement.md#how-link-moves) |
| Stairs Link walks over himself | Slower still |
| A doorway | Twice floor. Link can walk out of one, but it is no short cut |
| Walls, pits, warps, anything solid | Never |
| Deep water | Never, unless `Costs(deep_water=...)` gives it a cost, as `SWIMMING` does |
| Spikes | Never, unless `Costs(spikes=...)` gives them a cost |
| Ice | Twice floor |
| Floor switches and star tiles | Four times floor, since stepping on one does something |
| A conveyor | Cheap the way it carries, four times floor against it |

`Costs` holds these choices and is passed to `NavGrid`.

**Swimming.** `SWIMMING` is the costs for a route that may cross deep water, at one and a half times floor. The plain costs never do, whatever Link holds, so a walk on land does not take to the water because it is a little shorter: only a [route that needs the flippers](world.md#following-a-route) is planned with it. With it a ledge may also be hopped off into water.

Link can stand where no route may pass, as thrown back over the edge of deep water. The step from there to ground he may walk on costs 8 frames a pixel, so he takes the shortest way off it. At the cost of floor he took whichever way was shorter in all, and fell into the river about 40 times on the way to King Zora.

## Stairs, layers and ledges

Three things join places that are not side by side. Each becomes its own leg of a route.

**Stairs the game walks Link over.** Some carry him to the room's [other layer](tiles.md#rooms-with-two-layers), and some leave him on the same one. The game takes him as soon as he is a pixel onto them and lets go one tile clear of the far end. So a route stops one tile short, the stairs leg holds the direction until the game takes over, and the next leg starts from wherever he comes out. A stair is used only if there is somewhere to stand at both ends, on the right layers.

**Ledges outdoors.** A ledge is a one-way step from the place above it to the first place Link fits below it. He has to lean on a ledge for about 20 frames before he jumps. A ledge with deep water below it before any such place is not a way down: Link would come down in the water, and without the flippers the game puts him back where he jumped from. Above the river east of the castle the first place he fits is across the river, 120 pixels on, and before this the plan hopped there.

Across the ledge, Link starts a hop from the exact pixel planned, not from within one as other legs end. Once he has walked to the ledge, a step lines him up if he is a pixel off. Along the hop the ledge itself stops him a pixel short, which does not matter. Where the game puts him down depends on what is under his whole body as he falls. Off the cliff in the woods north of Kakariko, one pixel to the right of the plan put him over a bush. The game carried him on past the landing, and he came down wedged against the corner of a house's roof, where he could not move. There two guards killed him. Along that cliff, depending on where he jumped, the game set him down on the first place he fits, 8 pixels below it, or 65 pixels below it, past the bushes.

**Stairs Link walks himself** are just slow floor.

A place is a position and a layer. `plan(start, goal, goal_layer)` takes the layer the goal is on; left out, the goal is that position on whichever layer it can be stood on.

## A route

`nav.plan((x, y, layer), (goal_x, goal_y))` gives a `Route`, or `None` if there is no way.

| Field | Meaning |
|---|---|
| `legs` | The legs in order |
| `waypoints` | Every leg's points in one list |
| `frames` | About how long it takes |
| `layer` | The layer Link ends on |

Each `Leg` has a `kind` (`WALK`, `STAIRS` or `HOP`), its `points`, the `layer` Link is on when it ends, and for stairs and hops the `button` to hold.

**Few waypoints.** The search finds a chain of places 8 pixels apart. Before it is handed back, every place Link can walk straight past is dropped. A straight line is taken only if his body clears it with 2 pixels to spare, because he wobbles a pixel or two about a line. Along one of his eight directions he does not wobble, so there the line only has to fit. A walk across the castle's hall and up to its landing comes out as ten waypoints.

The start and the goal can be any pixel, not just places on the 8-pixel grid.

## What can be reached

`nav.reach((x, y, layer))` floods out from a position and gives a `Reach`.

| Call | Gives |
|---|---|
| `reach.can_reach(x, y, layer)` | Whether Link can get to a position |
| `reach.frames_to(x, y, layer)` | About how long it takes, or `None` |
| `reach.points(layer)` | Every reachable position on the 8-pixel grid |
| `reach.things(room)` | The [room's](rooms.md) doors, chests, and standing pots and blocks that can be reached |

`things` pairs each object with a `Spot`: the `point` to stand on, its `layer`, the way to `facing`, and the `frames` to get there.

- **A door:** the first place inside the room in front of it, facing out through it. Doors that are not open are left out.
- **A chest:** below it, facing up, which is the only side a chest opens from.
- **A pot or block:** whichever of its four sides is quickest to get to.

## Sprites and other things in the way

`NavGrid(grid, costs, obstacles, avoid)` takes two lists of boxes in world pixels.

- **`obstacles`** are solid. Link's body never overlaps one.
- **`avoid`** are walked round when there is another way that is not much longer, and walked through when there is not. Each tile under one counts as fifteen of floor.

Sprites go in `avoid`, not `obstacles`. Most of them can be walked past or will move, and treating them as walls made half the castle read as unreachable: Link's uncle sits in a passage one body wide. `sprite_boxes(state)` gives the boxes of every living sprite but pickups and guards' probes, each grown by 2 pixels.

Some people stop Link over more ground than their hitbox. The lumberjacks' hitbox is the 32 pixels round the tree they saw, but the two men at the saw's ends stop Link's body from 34 pixels left of the sprite to 49 right of it. A walk planned round the hitbox alone ran straight into them. `catalogue.BARRIERS` holds that ground for each such kind, measured by walking Link into it from each side; `Sprite.barrier` places it, and `sprite_boxes` gives it as well as the hitbox.

A third list, **`danger`**, is boxes each with its own cost, for ground that is worse the nearer it is to an enemy. [Staying alive](survival.md#the-danger-field) makes it, and `Navigator.update` takes it after the boxes to avoid.

## Going there

`go_to(emulator, x, y, tiles, layer=None, tolerance=1)` plans and walks, stepping the game, and gives the same [`MoveResult`](movement.md#walking-to-a-point) as `move_to`. `Navigator` is the same thing one frame at a time:

```python
navigator = Navigator((x, y), layer)
...
buttons = navigator.update(game, grid, sprite_boxes(game))  # grid may be None
if navigator.done:
    navigator.outcome, navigator.reason
```

It plans again:

- **when the tiles change.** A new grid with the same tiles in it does not count.
- **when a box to avoid moves onto the way ahead**, at once. If the way already had to go through one, it looks again every 15 frames in case a better way has opened.
- **after stairs, a hop, or a hit**, from wherever the game leaves Link. Some stairs the tiles say the game carries Link over, he walks himself, as in Kakariko's well. Then the game never takes him, and once he is at or past the far end the stairs leg stops and the navigator plans again from there. Leaning on, he walked out of the room's doorway.
- **when a walk is blocked.** Any box to avoid that Link is up against at that moment counts as solid for the next 3 seconds or until it moves, so the next plan goes round it.

A walk blocked again in the same place is dealt with step by step: back off, read the tiles again, take the place for a wall, and at last give up. [Getting unstuck](recovery.md) has the whole of it.

| Outcome | When |
|---|---|
| `ARRIVED` | Link is at the goal, on the goal's layer |
| `UNREACHABLE` | There is no way |
| `BLOCKED` | There should be a way, but Link was stopped four times in one place or 9 times in all, or something stood in the only way for 300 frames |
| `TIMED_OUT` | Three times the route's estimate, and 600 frames more |
| `INTERRUPTED` | A text box opened, or Link left the room or area |

Building the search for a room takes about 3 milliseconds and for a large overworld area about 20. A plan takes from under 1 millisecond to about 6. So planning again is cheap enough to do whenever something changes, and no cleverer kind of replanning is used.

## Scenarios

None of these has a waypoint written into it. Each finds its goal from the room's own object list.

| Scenario | What it does |
|---|---|
| `find_house_chest` | Finds the chest in Link's house, walks to it and opens it |
| `cross_castle_west` | From the east door of the room west of the castle's hall to its north door, which is down a staircase on the other layer |
| `climb_to_hall_landing` | From the castle's front door, up a staircase, to the west door on the landing |

```sh
uv run alttp-bot scenario run cross_castle_west --overlay --speed 100
```

With the [overlay](debugging.md#the-overlay) on, the `path` layer draws the waypoints still ahead and `target` marks the goal.

## How it was checked

Under `pytest --emulator`, in the six indoor [savestates](tiles.md#how-it-was-checked), which are five rooms, and four outdoor ones:

- **Doors.** In each room the doors found reachable are the ones listed in the test, 14 in all, and a route is planned from every one of them to every other. Link is then walked from where he stands to each of the 14. He arrives within a pixel at 13.
- **The fourteenth door** is the throne room's, which has the mantle standing in front of it. The tiles know nothing of the mantle, so a way is planned, Link walks into it, it is taken as solid, Link waits for it to move, and the walk is reported blocked.
- **Stairs.** In the room west of the hall Link goes down to the other layer and back. The game lets go of him within 3 pixels of where the plan said.
- **A ledge.** Link hops off the ledge below his house and lands on the exact pixel planned. From below, no route uses the ledge to get back up.
- **Unreachable.** From inside the castle's walled garden, the castle's front steps are reported unreachable without a frame being walked.
- **Tiles changing.** The spot under a pot in Link's house is unreachable. Link lifts the pot and throws it, and then walks onto the spot.
- **A chest.** The chest in the castle's first room is found, walked to and opened.
- **Across the overworld.** From the castle wall, Link walks to the farthest place within 400 frames and arrives in no more than a fifth over the estimate.
- **Speed.** In all ten savestates, building the search, flooding it and planning the longest way takes under a quarter of a second together.
- **The three scenarios**, three attempts each. Run by hand, each passed 20 times out of 20.

Without the game, the same code runs on rooms drawn by hand, and the navigator on the small made-up game that the walking tests use.

## What has not been checked, and what is missing

The issue's "done when" asks for every room fixture of the castle and palace milestones. Those do not exist yet. What exists is five rooms of the castle and Link's house.

- **Holes.** A pit is never walked on, and a route never drops through one to the floor below. Only the top of Link's body may be over one, at its edge, and only in the rooms whose only ways across run that way (`PIT_EDGE_ROOMS`, at `Costs.pit_edge`, 4 times the ground's cost; `None` allows none). Allowed everywhere, it changed Link's way through a room of the castle's dungeon into one where its guards killed him, every time: the game draws him in when his feet are over a pit, and drops him when all of him is. In the cave on the lake's south shore he walks along below its pits and never above them (issue 45). If the game starts drawing him in while he walks on past an edge, the `Navigator` keeps pressing the way he was going. [Transitions](transitions.md) can take a pit as an exit when asked to.
- **Indoor ledges.** Indoors the tile says only whether the edge runs across or along, not which side is the high one. A ledge is hopped only where a wall lies just past it, which is how a drop into a pool looks from above, as in the cave under the lumberjacks' tree, where Link jumps east off a walkway into the second pool. Where the layer shows nothing past it going south, the floor there is the other layer's, and the hop lands on that layer: off the top of the thieves' hideout in the Lost Woods Link jumps south from the lower layer onto a raised walkway. Going any other way, nothing past a ledge is a raised floor seen from below, like the walkway over the stairs in the room west of the castle's hall, and it is not hopped. Where floor lies past it, it is not crossed either way. The castle's hall has balconies Link could jump down from, and the search does not know it.
- **Where the game lands Link off a ledge.** The plan takes the first place he fits below it. The game decides from what is under his whole body as he falls, and can carry him further, past bushes. Walking to the exact pixel keeps him where the plan expects along the cliff north of Kakariko. Nothing yet models the game's own rule.
- **Ledges that face left, right or diagonally.** Down and up were hopped in the game. Left and right use the same code and were not. Diagonal ledges are treated as walls.
- **Conveyors, ice, spikes, switches.** The first hours of the game have none. Their costs are tested only on rooms drawn by hand, and the walker does not allow for a conveyor or ice moving Link.
- **Doorways that change Link's layer.** The castle's hall has some under its balconies. They are walked through as plain doorways and the layer change is not modelled.
- **Stairs that leave the room.** These are not joined to anything here, which is right. [Transitions](transitions.md) takes them.
- **Guards.** A route keeps away from guards when it can, and nothing more. In the room west of the hall Link is hit once or twice on the way to the stairs. He arrives, but fighting or dodging is later work.
- **Slopes.** A diagonal wall is treated as a solid tile, so a little walkable ground beside each one is lost.
- **The Eastern Palace and the Dark World.** No savestate reaches them yet.
