# Walking: putting Link on a pixel

[`movement.py`](../src/alttp_bot/movement.py) turns "be at (x, y)" into button presses. It walks straight at a point, or through a list of points, and it turns Link on the spot. It does not find a way round anything. That is [path-finding](pathfinding.md), which hands this module its waypoints.

```python
from alttp_bot.movement import face, follow, move_to

result = move_to(emulator, 2496, 8632)  # within 1 pixel on both axes
result = move_to(emulator, 2496, 8632, 0)  # on the exact pixel
result = follow(emulator, [(2431, 8636), (2496, 8636), (2496, 8632)])
if result.arrived:
    face(emulator, Facing.UP)
```

Points are Link's position, `link.x` and `link.y`, in the same [world coordinates](gamestate.md#positions) as everything else. His [body](tiles.md) is the 16 by 16 pixels from `(x, y + 8)`.

## How Link moves

These were measured in the game, and match the speed table in the game's own walking code.

| Walking | Pixels a frame, straight | On each axis, diagonally |
|---|---|---|
| Plain | 1.5 | 1 |
| Carrying something, or holding the sword out | 1.25 | 0.81 |
| In shallow water or tall grass | 1.25 | 0.81 |
| Both of those | 1 | 0.5 |
| On stairs inside a room | 0.69 | |
| Dashing | 4 | 2.6 |
| Swimming, once at speed | 1 | 0.69 |

`pace(link)` and `pace(link, diagonal=True)` give the number for Link as he is now. Three fields of `game.link` feed it: `speed_mode`, `wading` and `stair_drag`.

- On land Link has no speeding up or slowing down. He stops on the frame the buttons are let go.
- In deep water he has both (`link.swimming`). From rest he does not move for about 6 frames, has gone about 9 pixels in 24, and then goes about 1 a frame. Let go, he drifts 30 pixels or more, and one frame's tap carries him about 6. Turning back takes about 20 frames. So he is not asked to stop on a pixel there: an exit in deep water is taken from within 6 pixels of its spot. He cannot use the sword while he swims.
- A speed of 1.5 is whole pixels in turn: 1, 2, 1, 2 going right or down, and 2, 1, 2, 1 going left or up.
- The turn starts again after any frame with no direction held. So one frame of pressing, after a frame of nothing, moves Link exactly 1 pixel right or down, or exactly 2 pixels left or up.
- A diagonal frame moves exactly 1 pixel on each axis.
- For about 15 frames after leaving stairs inside a room, Link is slower still.
- Walking into the corner of something, the game slides Link round it by itself, up to a few pixels.

## Walking to a point

`move_to(emulator, x, y, tolerance=1)` walks there and gives a `MoveResult`. It never raises for a walk that fails: look at the result.

| Field | Meaning |
|---|---|
| `outcome` | `ARRIVED`, `BLOCKED`, `TIMED_OUT` or `INTERRUPTED` |
| `arrived` | The outcome is `ARRIVED` |
| `state` | The game after the last frame |
| `target` | The point Link was walking to when it ended |
| `offset` | How far he is from it, as (x, y) |
| `frames` | How long it took |

| Outcome | When |
|---|---|
| `ARRIVED` | Link is within `tolerance` pixels of the point on both axes |
| `BLOCKED` | He got no nearer for 60 frames. Something is in the way |
| `TIMED_OUT` | The frame limit ran out. By default it is twice what the distance needs, and 240 frames more |
| `INTERRUPTED` | A text box opened, or Link left the room or area he started in |

While Link is out of the player's hands for a moment (thrown back by a hit, hopping off a ledge, the screen scrolling) the walk holds nothing and waits, then carries on.

**The line.** Link has eight directions, so he follows a line of any other slope by mixing straight frames with diagonal ones. On each frame the walk takes whichever of the two leaves him closer to the line from where he started to the target. He stays within 2 pixels of it.

**The last pixels.** A straight step has room as long as 2 pixels remain, and a diagonal step covers exactly 1, so the walk cannot overshoot until a single pixel is left on one axis. With the default tolerance of 1 that already counts as arrived. With a tolerance of 0 the walk finishes with single presses: 1 pixel right or down directly, and for 1 pixel left or up, 2 that way and 1 back.

**Walls and corners.** The walk leans on what it meets and lets the game move Link. When a wall stops one axis, or the game slides him round a corner, it draws its line again from where he now is, so it does not fight to get back to the old one. If Link does not move at all for 4 frames it leaves that axis alone for 20 and tries the other. This gets him along a wall and into a gap he was a few pixels off. It does not get him round a table.

## Following waypoints

`follow(emulator, waypoints, tolerance=1)` walks through the points in order. Link does not stop at the ones before the last: each counts as passed when he is within 3 pixels of it, or has gone past the end of the line that leads to it, and on that same frame he is already heading for the next. He stops only on the last one, to the tolerance.

`on_frame=` is called before every frame with the state and the buttons chosen.

## One frame at a time

`move_to` and `follow` step the game themselves. Code that steps it, such as a [scenario's](scenarios.md) controller, uses the object underneath:

```python
mover = Mover(waypoints, tolerance=1)
...
buttons = mover.update(game)  # once a frame
if mover.done:
    mover.outcome, mover.reason
```

`mover.reason` says in words what the last frame did, for the [run log](debugging.md). `Turner(facing)` is the same thing for turning. In `scenarios.py`, `in_turn(trace, [Mover(...), Turner(...), Press(Button.A, 2, "open it")])` makes a controller that does each in order.

## Turning on the spot

`face(emulator, facing)` turns Link and gives the state after. It raises `FacingFailed` if he ends up facing another way.

Link only turns by walking, so a turn costs a step.

- **Against something solid**, which is where chests and pots are, the step goes nowhere and Link just turns.
- **In the open**, he takes two frames back and two forward. That is 3 pixels each way, so he ends on the pixel he started on. It takes 5 frames.
- **With a wall close behind him and open floor ahead**, the step back is cut short and he ends 1 or 2 pixels forward.
- `exact=False` skips the step back: 2 frames, and 1 or 2 pixels forward.

Walking the last leg of a path in the direction wanted leaves Link facing that way with no turn needed.

## A clear straight line

`clear_line(grid, start, end, layer)` says whether Link's body stays on [safe ground](tiles.md#terrain) along a straight line, with a pixel to spare each side. It knows nothing about sprites. The tests use it to pick points Link ought to be able to reach.

## Scenarios

| Scenario | What it does |
|---|---|
| `walk_house` | A lap of Link's house through seven waypoints, ending within 2 pixels of the last |
| `walk_to_house_chest` | Walks to the chest, faces it and opens it |

```sh
uv run alttp-bot scenario run walk_house --repeat 100 --overlay
```

## How it was checked

Under `pytest --emulator`:

- **Random points.** In four places (Link's house, the flooded passage, a walkway in the castle, the top of the castle wall) Link walks to 25 random points one after another, each in a clear straight line from the one before: 100 walks, all ending within 1 pixel. Ten more in each place with a tolerance of 0 all end on the exact pixel.
- **Waypoints.** The house lap is walked without one idle frame before the last few pixels, passing within 3 pixels of every waypoint, in no more than a fifth over the time full speed would take.
- **Speeds** (with `--reference`). Plain walking, diagonal walking, wading, carrying a pot and climbing stairs are each timed and compared with `pace`.
- **Turning.** All four directions in the open leave Link on his pixel (with `--reference`). Against the chest he turns without moving, and the chest then opens.
- **Being stopped.** Walking at the house's north wall ends as `BLOCKED`. A gap exactly as wide as Link, 4 pixels off his line, is reached by letting the game slide him in (with `--reference`).
- **The two scenarios**, five attempts each from different starting frames. Run by hand, each passed 100 times out of 100.

Without the game, the same code runs against a small made-up game that moves Link as measured above.

## What has not been checked

- **Rooms with enemies.** Every walk above is in a place where nothing hits Link. A hit throws him back and the walk waits and carries on, but that is tested only on the made-up game.
- **Tall grass.** The game's code slows Link in grass as in water. Only water was timed.
- **Staircases between rooms, dashing, ice, conveyors, and carrying something through water.** Their speeds are from the game's table, and for the first two `pace` is all that exists: nothing here dashes or climbs between floors. Ice and conveyors move Link by themselves, which this module does not allow for.
- **Whether the three new memory entries are right everywhere.** `link_speed`, `stair_drag` and `wading` were seen to change as expected in these tests, but they are not in the [memory map's](memory-map.md) own check, so the map lists them as unverified.
- **A turn in the open with something close behind.** The pixel or two of drift is handled only on the made-up game.
- **The Eastern Palace and the Dark World.** No savestate reaches them yet.
