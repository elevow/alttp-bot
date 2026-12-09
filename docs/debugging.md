# Seeing what the bot is doing

Three tools show what the bot thought and did, live and afterwards:

- **The run log** records, for every attempt, what the bot saw, what it wanted and what it pressed.
- **The overlay** draws the same things on the game picture while it plays.
- **Replays** take any log line back to that exact moment in the game. GIFs share a run with people who do not have the project.

A failed [scenario](scenarios.md) attempt is saved as a replay with its log beside it, so it can be diagnosed without running it again.

## Diagnosing a failed run

Failed attempts are saved automatically. The example below uses a successful attempt, kept with `--save-all`, because neither of the current scenarios ever fails; the steps are the same.

```sh
uv run alttp-bot scenario run open_house_chest --save-all
```

```
    1  ok       141 frames
open_house_chest: 1/1 succeeded (100%); frames to succeed: min 141, max 141
Saved 1 replay(s), each with its log, to runs\open_house_chest-20261207-083436
Read a log with: alttp-bot log runs\open_house_chest-20261207-083436\open_house_chest-000-ok.replay.json
```

**1. Read the log.** `alttp-bot log` takes the replay file or the log file and prints a timeline: one row each time the plan changed or something happened.

```
    1  i=0      room 0104      (2431,8540) hp 24  -
    2  i=1      room 0104      (2431,8541) hp 24  Down        check every location in Link's house > open the chest | walk down, left of the table
    5  i=71     room 0104      (2428,8640) hp 24  Right       check every location in Link's house > open the chest | walk right to below the chest
    8  i=121    room 0104      (2502,8638) hp 24  Up          check every location in Link's house > open the chest | walk up to the chest
    9  i=141    room 0104      (2502,8632) hp 24  A           check every location in Link's house > open the chest | open it  ** item(item=lamp, from=0, to=1), result(success=True)
```

The columns are the log line, the position in the replay (`i`), where Link is, his coordinates, his health in eighths of a heart, the buttons held, the goal stack and decision, and then any events after `**`. Add `--all` to see every line.

**2. Go to the moment.** Pick a row and replay up to it:

```sh
uv run alttp-bot replay <replay file> --to-line 8 --overlay
```

BizHawk is left paused on that frame, with the goals and decision of that moment drawn on the picture. From there you can look at the screen, step frames by hand in BizHawk, or save the spot with `alttp-bot state save` to turn it into a new test. `--to-frame I` does the same for a replay position instead of a log line.

**3. Watch it happen.** Leave off `--to-line` to play the whole run, and slow it to real time with `--speed 100`.

## The run log

A log is a JSON-lines file named like its replay: `leave_house-003-fail.replay.json` has `leave_house-003-fail.log.jsonl`. Each line is one moment:

```json
{"i": 141, "frame": 2341, "buttons": "A", "goals": ["check every location in Link's house", "open the chest"], "decision": "open it", "state": {"mode": "07/00", "place": "room 0104", "x": 2502, "y": 8632, "health": 24}, "events": [{"kind": "item", "item": "lamp", "from": 0, "to": 1}, {"kind": "result", "success": true}]}
```

| Field | Meaning |
|---|---|
| `i` | Frames into the replay. Playing the first `i` frames of the replay reaches this moment |
| `frame` | The emulator's frame counter at this moment |
| `buttons` | What was held on the frame that led here |
| `goals` | The bot's goal stack, outermost first |
| `decision` | Why it pressed what it pressed |
| `state` | Game mode and submode, the room or overworld screen, Link's position and health, from the [game state](gamestate.md) |
| `events` | What happened on this frame, if anything |

A line is written whenever the buttons, goals or decision change, whenever there is an event, and every 30 frames otherwise. Nothing is lost by the gaps: the replay holds every frame.

Events the runner detects from memory:

| Kind | Fields | When |
|---|---|---|
| `screen` | `from`, `to` | The kind of [screen](screens.md) changed, for example play to dialog |
| `place` | `from`, `to` | Link arrived in another room or overworld screen |
| `damage`, `heal` | `amount` | Health went down or up, in eighths of a heart |
| `died` | | Health ran out |
| `item` | `item`, `from`, `to` | An inventory slot changed. The value is what the game stores: 0 for none, higher for the item or its level |
| `found` | `check`, `got` | What a [check](opening.md#looking-for-a-sword) gave, read from the game |
| `goal`, `goal_done`, `goal_failed`, `interrupt`, `resume`, `replan`, `checkpoint` | `goal`, `how`, `problem`, `handling`, `why` | What the [goal executor](goals.md#seeing-it) did: a goal started, done or failed, something taking over and handing back, planning again |
| `stuck`, `retry`, `reroute`, `watchdog` | | What the bot did about [being stuck](recovery.md#in-the-log). These come from the behaviour, not from memory |
| `swing`, `spin`, `hurt` | `total` | A [fight](combat.md) swung the sword, let go a spin attack, or cost Link health. `total` is the count so far, and for `hurt` the health lost in eighths of a heart |
| `choice`, `recovered`, `dodge`, `continued` | | What was done to [stay alive](survival.md#scenarios): the policy's choice, health got back, a step out of an enemy's way, and being back after a death |
| `did` | `what`, `got`, `frames`, `under` | A [single action](interact.md#scenarios) was carried out. `got` is what Link gained or lost by it, each as before and after; `under` is what was beneath something lifted. A [fight by the table](tactics.md) adds `swings`, `arrows`, `lost`, `used` and `left`, and a walk past adds `lost` and `dodges` |
| `key`, `key_used` | `keys` | A small key was picked up or spent; `keys` is how many are held now |
| `enemy_killed` | `sprite`, `slot` | A hostile [sprite](sprites.md) began to die |
| `drop` | `sprite`, `slot`, `x`, `y` | A pickup appeared in the room |
| `result` | `success`, `note` | Always the last event of an attempt |

Item events report what was actually received, read from the inventory. They do not assume what a chest holds, which matters for the randomizer.

### Reporting from a behaviour

A scenario's `behaviour` function is given a [`Trace`](../src/alttp_bot/runlog.py). The controller uses it to say what it is doing, and the runner puts that in the log and on the overlay:

```python
def _open_house_chest(trace: Trace) -> Controller:
    trace.set_goals("check every location in Link's house", "open the chest")

    def controller(emulator: Emulator) -> Button:
        trace.decide("walk right to below the chest")
        trace.overlay.target(2502, 8640)  # draws only if the overlay is on
        trace.event("stuck", tries=3)  # anything worth finding later
        return Button.RIGHT

    return controller
```

## The overlay

```sh
uv run alttp-bot scenario run leave_house --overlay --speed 100
uv run alttp-bot scenario run leave_house --overlay goals,hitboxes
```

`--overlay` alone turns every layer on. With a comma-separated list it turns on just those:

| Layer | Shows | Drawn by |
|---|---|---|
| `goals` | The goal stack, the decision and the buttons, top left | The runner |
| `hitboxes` | A box on the part of Link that touches things, on every [sprite](sprites.md) with its name, and on the room's [doors, chests and pots](rooms.md) | The runner, and behaviours with `overlay.box` |
| `path` | The planned route | Behaviours, with `overlay.path(points)` |
| `target` | A cross on the point being headed for | Behaviours, with `overlay.target(x, y)` |
| `collision` | Shading over the [tiles](tiles.md) by what they are: walls, water, ledges, doors | The runner, and behaviours with `overlay.shade` |

The [path-finding scenarios](pathfinding.md#scenarios) draw on `path` and `target`. Positions passed to the overlay are the game's own coordinates, the same ones Link's position uses; the overlay subtracts the camera position to place them on screen.

The overlay costs one extra round trip to BizHawk per frame, so leave it off when measuring success rates over many repeats. Drawing calls made while it is off do nothing and cost nothing.

When replaying, the overlay shows the goals, decision and buttons from the log, and Link's box. Shapes a behaviour drew itself are not in the log, so they are not redrawn.

## GIFs

```sh
uv run alttp-bot replay <replay file> --gif runs/chest.gif
uv run alttp-bot replay <replay file> --gif runs/chest.gif --overlay
```

The GIF plays at the game's real speed. By default it has one picture for every 4 frames (15 per second); change that with `--gif-every`. Without `--overlay` the pictures are the plain game screen at 256 by 224. With it they are BizHawk's window picture, drawings included, at whatever size the window is.

GIFs contain game pictures, so think before committing one. `*.gif` is not git-ignored; the `runs` folder is.
