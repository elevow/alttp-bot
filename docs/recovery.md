# Getting unstuck

The bot must never sit pushing against a wall. [`recovery.py`](../src/alttp_bot/recovery.py) holds the pieces that notice it is stuck and decide what to try next. The [navigator](pathfinding.md#going-there) uses them for a walk across one room, and the [traveller](world.md#following-a-route) uses them for a route across many.

Every walk and every journey ends. It ends with Link where he was going, or with a reason that says what stopped him.

## The pieces

| Piece | What it notices or decides |
|---|---|
| `Stall(patience)` | A score has not got better for `patience` frames. The distance left to a waypoint is a score |
| `Oscillation(repeats, within)` | The same two states keep following each other: A, B, A, B, A, B |
| `Ladder()` | What to try after each failure in the same place |
| `Watchdog(goal, budget)` | A goal has used up its budget of frames |

None of them presses a button or reads the game. They are given numbers and states, and answer.

## No progress

[`Mover`](movement.md) walks to one waypoint at a time. A `Stall` watches the distance left. When Link has got no nearer for 60 frames, the walk ends as `BLOCKED`, and the navigator takes it from there.

## The ladder

Each time a walk is blocked, the navigator asks its `Ladder` what to do. A failure within 12 pixels of the last one climbs a rung. A failure anywhere else starts from the bottom, because the last thing tried got Link somewhere.

| Rung | What the navigator does |
|---|---|
| 1. Plan again | Plans from where Link is. A sprite he is up against counts as solid for 3 seconds, or until it moves |
| 2. Back off and try again | Walks 12 frames back the way he came, then plans again. He steps back only onto ground the tiles say is safe; with a pit or a ledge behind him he stands still instead |
| 3. Read the tiles again | Sets `navigator.reread` for one frame, and the owner of the [tile reader](tiles.md) reads the tiles afresh. If they come back different, they explain it. If they come back the same, the game is believed over the tiles: see below |
| 4. Give it up | The walk ends as `BLOCKED`, with where Link was stuck and why |

`go_to`, `take`, the traveller and the scenarios all answer `reread`. Code that drives a `Navigator` or a `Crossing` itself should do the same:

```python
buttons = navigator.update(state, grid, boxes)
if navigator.reread:
    tiles.invalidate()
```

`navigator.recoveries` lists what was done, in order, each with its frame, the place and the reason.

## Tiles that are wrong

On the third rung, if the tiles read as before, the place Link could not walk to is taken for a wall. What is known is narrow: his body did not fit one tile further on. Half a body to either side may be open. So only that one placement is shut, with anything less than a tile from it, and the lane beside it stays open to try.

Once one place has been taken for a wall, the tiles near it are doubted. A walk blocked within two tiles of it is taken for a wall at once, after 24 frames of getting no nearer and not 60. That is how Link feels his way along something the tiles know nothing of, one lane at a time, until he is round it.

There is a limit of 40 such places. Past it the walk ends as `BLOCKED`. If the walls cut the goal off, it ends as `UNREACHABLE`, with "past what stopped him" in the reason.

The walls belong to one navigator. The next walk starts with the tiles as they are read.

## Standing where the tiles say he cannot

A hop off a ledge can land Link a little further than the tiles say it should, at a place where they say his body does not fit. Off the ledge north of the fortune teller's house in Kakariko, he lands on the edge of its roof. The game lets him move only one way from there, and the search, which starts from the nearest place he fits, sends him another. So when a walk is blocked and Link has not moved since it was planned, from a place his body does not fit, the first step of the way is taken for a wall at once, without climbing the ladder. The next plan tries another way off, until one works or 40 places are walls.

## A way through bushes

Outdoors, when the traveller cannot get where an edge goes, it looks for a way that cuts through bushes before it gives the edge up. Bushes then cost four times open ground. The first bush on that way is cut from its nearest side, and the edge is tried again. That happens at most 8 times on one edge. In Kakariko, Link off the fortune teller's roof gets down beside the house, and a bush there is the only way on.

## Something standing in the way

A sprite that blocks Link counts as solid for 3 seconds. If that leaves no way to the goal, and there would be one without it, the navigator waits. It looks again every 15 frames and goes as soon as the sprite has moved off. After 300 frames of waiting in all, the walk ends as `BLOCKED`: "something is standing in the only way to (x,y) and has not moved".

A sprite in the way is never taken for a wall.

## Going back and forth

When something moves onto the way ahead, the navigator plans again. If it then moves onto the new way, and back, the plans can alternate for ever with Link turning round between them. An `Oscillation` watches where each plan heads first. Three round trips between the same two within 8 seconds, and the navigator keeps the plan it has for 2 seconds whatever moves. That is long enough to commit to one way and walk it.

## The traveller: try again, then go another way

A route across the [world graph](world.md) is a list of edges. When one fails, the traveller:

1. **tries it once more**, if Link is still in the region the edge starts from. The tiles are read afresh first.
2. **gives the edge up** on a second failure, and asks the graph for a new route to the plan's goal from wherever Link now is, without that edge. This is the planner's turn: the failure has gone as far up as there is to go.
3. **ends the journey** if there is no other route. The problem says both things: why the edge failed, and that there is no other way.

An edge the graph has wrong is handled the same way. If Link comes out somewhere other than the edge says, the new route starts from where he really is. An exit that does not exist is not tried twice.

Two things end a journey at once: Link dying, and an edge needing something he does not have.

## The watchdog

Each edge has a budget of frames: three times the edge's own estimate, and 1,200 more. When it runs out the edge is given up without a second try, and the traveller looks for another way as above.

Inside an edge, every stage has its own limit already. A walk ends after three times its route's estimate and 600 frames. Pushing at an exit ends after 300 frames. A text box that keeps coming back ends after 900. The watchdog is the limit over all of them.

The whole run has a budget too: a [scenario's](scenarios.md) `frame_budget`.

## In the log

The traveller and the scenarios write what was done to the [run log](debugging.md#the-run-log) as events:

| Event | Details | Meaning |
|---|---|---|
| `stuck` | `what`, `at`, `why` | The navigator did something from the ladder, took a place for a wall, or kept to one plan |
| `retry` | `edge`, `problem` | An edge failed and is being tried again |
| `reroute` | `edge`, `problem`, `start`, `edges` | An edge was given up and a new route planned from `start` |
| `watchdog` | `goal`, `budget` | An edge ran out of frames |

A failed scenario attempt is saved as a replay with its log beside it. `alttp-bot log` shows the events, and `alttp-bot replay --to-line` goes back to the frame of any of them.

```sh
uv run alttp-bot scenario run travel_to_castle
```

`travel_to_castle` plans a route across the graph from Link's bed into the castle's hall and follows it with all of the above switched on.

## How it was checked

Failures were put in on purpose, in two places.

**Without the game**, on the small made-up walking game:

- **A wrong collision tile.** A block the tiles know nothing of. Link climbs the ladder, takes three places for wall and walks round it.
- **Stale tiles.** The same, but reading afresh brings the block into the tiles. Nothing is guessed, and Link walks round.
- **A wrong tile with no way round.** The walk ends without Link getting through, in under 1,500 frames.
- **Landed off the tiles.** Link stands where his body does not fit and cannot step where the plan says. The first step is taken for a wall and he gets off the other way.
- **A way through bushes.** Bushes across the only way: the first one on it is named for cutting.
- **A body in the only way** that moves off after 200 frames: Link waits, and goes within 100 frames of it leaving. One that never moves: `BLOCKED` in under 900 frames.
- **Plans changing back and forth.** Something always stands in whichever of two gaps Link has just chosen. He keeps to one plan and arrives.
- **A door that will not open.** It is tried twice, then the stairs are taken and Link arrives. With no stairs, the journey ends with both reasons.
- **An edge that takes too long.** The watchdog stops it on the frame its budget runs out, and the log has the event.

**In the game**, under `pytest --emulator`:

- **A wrong collision tile.** The tile reader is made to say the table in Link's house is open floor. Link walks into it, climbs the ladder, feels his way round the north side and arrives on the far side.
- **A wrong tile with no way round.** The walled-off corner of the house is said to be open. The walk ends in under 1,500 frames with Link in control.
- **A door that is not there.** A made-up door in the north wall is pushed at for 300 frames and given up.
- **A blocked door.** The mantle stands in front of the throne room's door. A journey through that door tries twice and ends with "something is standing in the only way" and "there is no other way". Link has lost no health.
- **An edge that is not there.** A graph whose first choice out of Link's house is a staircase that does not exist. Link goes out by the door instead.
- **Overrunning.** The same blocked door with a budget of 150 frames, run as a scenario. It is stopped by the watchdog, the log has the event, the replay and log are saved, and running it again ends in exactly the same state.
- **`travel_to_castle`**, three attempts.
- **Off the fortune teller's roof**, on the user's seed, from a savestate taken where a real run was stuck for a minute. Link took two places for walls, got down beside the house, cut a bush and went on into the tavern's back room in 1,191 frames.

## What has not been checked, and what is missing

- **An enemy that moves into the way and off again was not tested in the game.** The mantle is the only body-block tested there, and it never moves. The moving case is tested on the made-up game only. No savestate has an enemy standing in a corridor.
- **Nothing here fights.** An enemy that stays in the only way ends the walk. Killing it is [combat's](combat.md) job. A [careful crossing](survival.md#through-an-exit-carefully) calls on it; a plain walk does not.
- **Wrong tiles cost time.** Each place taken for a wall costs about half a second, and the first costs about four. Round the table that came to about nine seconds.
- **Walls are forgotten between walks.** A second walk past the same wrong tile learns it again. Nothing reports wrong tiles so that the tile tables can be fixed.
- **Backing off is short and simple.** Twelve frames straight back. It does not look for a better place to stand.
- **Oscillation is only looked for in plans within one room.** A journey that goes back and forth between two rooms is stopped by the edges it gives up and by its budgets, not by a detector.
- **No real run exists yet to time out.** The budgets are per walk, per edge and per scenario. The executor that will own a whole game's goals is later work, and it will need its own.
