# Goals

[`goals.py`](../src/alttp_bot/goals.py) is the layer that turns an errand into the things that press buttons, and recovers when one of them fails. Everything below it does one thing: [travel](world.md) to a region, [open a chest](interact.md), [fight](tactics.md) a room. This layer puts them in order, checks that each did what it was for, and decides what to do when it did not.

```python
from alttp_bot.goals import Executor, Kit, fetch, pursue

goal = fetch(graph, "links_house", "house_yard")
executor = pursue(emulator, Executor(goal, Kit(tiles, graph, entrances)))
print(executor.problem or "done", executor.log)
```

## A task network, and not a behaviour tree

Goals are a small **hierarchical task network**: a goal is reached by one task, or by parts that are goals in turn, worked out a level at a time. The other choice was a behaviour tree. These are the reasons for this one.

- **The things underneath keep their own state.** A `Traveller`, an `OpenChest` and a `Fighter` are each made once and then given a frame at a time until they say they are done. A behaviour tree is ticked from the root every frame and asks each node afresh whether it is running. Fitting the two together means wrapping every one of them in a node that remembers it. A stack of goals, with the task in hand at the bottom, is what they already are.
- **Plans come from data.** A route is worked out by the [world graph](world.md) from where Link is and what he has. In a randomized game the order of the whole run will be worked out the same way, from which locations can be reached. A task network takes parts that are computed when a goal's turn comes. A behaviour tree is a fixed shape, written by hand.
- **Recovery is planning again.** After a death or a wrong room the question is "what is left to do from here?", and the answer is to work the parts out again and pass over those that are already so. That is what a task network does anyway. A behaviour tree would get there by ticking fallback nodes in the right order, which has to be designed into every tree.
- **The stack is the explanation.** What the bot is doing and why is the list of goals from the outermost down. That is what the overlay and the log show.

What a behaviour tree does better is reacting on every frame, since it looks at everything from the root each time. Here that is the job of **interrupts**, which are checked every frame before the goal in hand is given its turn.

## A goal

| Field | What it is |
|---|---|
| `name` | What shows in the goal stack |
| `task` | Makes the task that brings the goal about, from the game as it is when its turn comes |
| `parts` | Or: the goals that bring it about, in order. A list, or something that works one out |
| `met` | The test of success, read from the game |
| `needs` | The precondition. It gives what stops the goal being started, or nothing |
| `budget` | Frames one try may take, its parts included. Default 3600 |
| `tries` | Times it may be tried in all. Default 2 |
| `on_fail` | The failure handler |
| `lasting` | Whether having done it once is enough for the rest of the run |
| `anywhere` | Whether it can be started and tested while Link cannot be moved, as on the [title screen](opening.md#anywhere) |

A goal has a task or parts, never both.

When a goal's turn comes, nothing is decided until the place can be read and Link can be moved. Then:

1. If `met` is already true, the goal is passed over.
2. If `needs` gives a reason, the goal fails with "cannot be started".
3. Its task is made, or its parts are worked out.
4. When the task or the parts have finished, `met` is tested. If it is still false the goal has failed: it was carried out, but is not so.

Without `met`, finishing is all that is asked.

### Failure

A goal fails when its task ends with a problem, when a part of it is given up, when `met` is false at the end, when `needs` is not met, or when its budget runs out. The handler is then asked what to do, with the problem and how many times the goal has now failed. It answers with one of four things.

| Answer | What happens |
|---|---|
| `RETRY` | The goal is started afresh. Parts are worked out again from where Link is |
| `REPLAN` | Planning starts again from the outermost goal |
| `SKIP` | The run goes on without it |
| `FAIL` | The goal is given up, and the goal it is a part of fails with the same problem |

Without a handler the answer is `RETRY`. A goal that has used all its `tries` is given up whatever the handler says. When the outermost goal is given up the run ends, and `problem` is the chain of names down to what went wrong.

### What lasts

Some goals stay done: an opened chest stays opened. Others are only true for a while: Link is in a room until he leaves it. `lasting` marks the first kind. The executor keeps their names in `achieved` and never does one twice.

A goal that does not last is taken to be there to set up the lasting goals after it. When parts are worked out again, the ones before the last lasting goal already done are passed over. After dying on the way home from a chest, Link does not go back to the chest.

## Tasks

A `Task` is given a frame at a time and gives buttons back. These wrap what the layers below already have.

| Task | What it does |
|---|---|
| `Act(action)` | A [single action](interact.md), an [item](items.md), a fight or a [battle](tactics.md) |
| `Go(region)` | Plans a route across the world graph from where Link is, and follows it with a `Traveller` |
| `Forage` | Gets health back from the room's hearts and pots |
| `Revive` | Answers the game over menu and waits to be back in the game. Outdoors after Zelda's rescue it saves, quits and starts the file again at the start nearest where Link was going (the sanctuary, or the mountain cave once the old man is home), with the [screens'](opening.md#saving-and-quitting) `Reload`. A fairy in a bottle brings him back with no menu, and that ends it too |
| `Restart(start)` | Saves, quits and starts the file again at one of the game's starts, for the health the game gives with it |
| `Fault(task, after)` | Another task, made to fail after so many frames. It is there to test recovery |
| `Escort(person, follower, region)` | Talks to someone so that they follow Link, and walks toward a region with them until they hand over what they have. If a hit parts them, Link talks to them again |
| `Chain(*tasks)` | Several tasks, one after another. It fails with the first that fails |

Eight ready-made goals use them. `go_to(graph, region)` is met when Link is in the region. `open_chest(graph, region, slot)` needs Link to be in the region's room, is met when the room's chest flag is set, and lasts. A pot standing where Link opens the chest from, as in the tavern's back room in Kakariko, is lifted first: the task is a `Then`, tasks done one after another. `talk_to(graph, region)` talks to whoever is in the region's room, and lasts. `clear_room(graph, region)` fights what is in the region's room by the [tactics table](tactics.md) and picks up what it leaves, and lasts. `escort(graph, region, person, follower, home)` brings someone home, and lasts: the old man gives what he has on the mountain, a little before his door. `pick_up(graph, region)` picks up what lies in the region's room, an item standing there, leaving fairies be; it fails if anything else cannot be walked to or if nothing lies there, and lasts. With `stands`, Link first walks toward that spot until the item is in sight (`Spot`): out of doors an item is put in the game only once the picture comes near it. `read_tablet(graph, region, stands, faces)` reads a tablet with the book, needs the master sword, and lasts. `fetch(graph, region, back)` is three in a row: go there, open the chest, come back. None of them says what the chest holds. That is read from the game by the [action](interact.md).

## Interrupts

An interrupt takes over from the task in hand and hands control back. Each frame that Link can be moved, every interrupt is asked whether it wants to. The first that does is given the controller until its own task is done.

| Interrupt | Takes over when | Does |
|---|---|---|
| `Mend` | Health is low and the room has a heart lying in it or a pot to lift | Gets health back, once for each visit to a place |
| `Fight` | An enemy the [tactics table](tactics.md) gives the sword for is within 28 pixels, or stands in the only way to where the task is heading. It looks every 4 frames | Outdoors, fights that one enemy until a swing lands, then lets the task go on. Indoors, fights it until it is dead, but one fought for being close is let go once it is more than 72 pixels from where Link stood when the fight began: he does not chase it round the room when the way on is clear (issue 88). One he has hit is never let go, since his own blow is what knocked it away, and one in the only way is fought to the end |
| `Rest` | Health is low on a journey (`Go`) outside the dungeons, and `Mend` has had its chance. Not with a fairy in a bottle, with someone following, with 600 frames or fewer to go, or when the way from the nearest start is more than 3,000 frames longer | Saves, quits and starts the file again at the start nearest where Link is going, with the health the game gives back (`Restart`) |

While an interrupt runs, the goal stack ends in `interrupt: …` and no goal's budget is counted down. Afterwards the task in hand is thrown away and made afresh from where Link now stands, because it was planned from where he stood before. A new task waits until Link can be moved; if a text box or a map is what holds him, the executor presses past it while it waits. Nothing takes over once the flute has been played for the bird: its map comes up a moment later and stays until a stop is picked, and a fight begun in between left Link standing before it for good (issue 72). The same interrupt then waits 60 frames before it may take over again, or 300 if it ended with a problem. `Fight` does not wait after a fight that worked: the enemy it hit is still alive, and may come back. `Rest` waits 3,000 frames, or 600 after a problem.

**Why quit.** Played from power-on on seed Rv2lBbp2Gl, Link set off on walks of thousands of frames with under two hearts, and died on them, on Death Mountain and on the way to Zora's Domain. A death puts him at a start with some health back; quitting does the same without the death. It is the game's own menu, and no savestate is used.

**Why one hit.** A soldier hit by the sword is thrown back some 50 pixels, which is room enough to walk on. Staying to kill it is what cost health on the roads outside: on the way from the sanctuary to Kakariko, Link stood fighting one green guard while two more came at him from behind, and lost half his hearts. Fought for one hit, with the [soldiers' sword point](tactics.md#what-the-game-showed) kept clear of, the same road cost nothing. An enemy that follows is fought again when it comes close. Indoors it is fought to the end, as before: in a castle room a guard thrown back has nowhere to go but straight back at Link, and each new fight costs health. Played from power-on, the first seed's collect run lost 58 health and died once in the castle's dungeon fighting for one hit there, against 34 and no death fighting each guard to the end.

A task can refuse interrupts. A fight does, so a fight is never interrupted by another.

`Go` takes every exit with [`Careful`](survival.md) set to keep clear of enemies but neither fight nor forage. Both of those are left to the interrupts, so that they are decided in one place for every kind of task.

## Dying, and being somewhere else

**Death** is the one interrupt that is built in. The game over menu is answered, and when Link is back in the game, at the sanctuary or the start nearest where he was going if he died outdoors once Zelda was rescued, the executor plans again from the outermost goal: he may be anywhere. After `lives` deaths, three unless said otherwise, the run is given up.

**A wrong room.** A task says whether it `roams`. One that does not, such as opening a chest, is taken to stay where it started. If Link is then found in another place, something has gone wrong, and the executor plans again.

Planning again is limited to six times in a run.

## Seeing it

The goal stack is given to the run's `Trace` every frame, outermost first, with what the task in hand is doing as the decision. So it is the yellow lines at the top of the [overlay](debugging.md), and the `goals` of every log entry. These events are logged as well:

| Event | When |
|---|---|
| `goal` | A goal is started. Again for each new try |
| `goal_done` | With `how`: `done`, `so already`, `done before`, `no longer needed` or `skipped` |
| `goal_failed` | With the `problem` and the `handling` chosen |
| `interrupt`, `resume` | An interrupt took over, and handed control back |
| `replan` | Planning started again from the outermost goal, with `why` |
| `checkpoint` | A savestate was saved after a top-level goal |

`executor.log` holds the same, with the frame.

## Checkpoints

`Checkpoints(library, prefix)` saves a savestate each time a top-level goal is done, named `<prefix>_1`, `<prefix>_2` and so on. Each one's description lists the lasting goals done by then. To carry on from one, load it and make the executor with `achieved=checkpoints.achieved(name)`: what was done is passed over.

Checkpoints are for trying the later part of an errand without playing the first part every time. A real run has none. It recovers through the game itself.

## Scenarios

Two [scenarios](scenarios.md) carry out a goal of three steps in the real game. Both start from `house_door`, with Link standing outside his house: go in, open the chest, come back out.

| Scenario | What is different | 20 runs |
|---|---|---|
| `fetch_house_chest` | Nothing | 20, in 569 frames |
| `fetch_house_chest_fault` | The first try at the chest is made to fail 25 frames in, half way across the room | 20, in 570 frames |

In the second the chest goal fails, its handler says to try again, and the second try opens it. The log of one run shows the stack and the failure:

```text
i=1    overworld 2C  open the chest in Link's house and come back … > go to Link's house    ** goal, goal
i=139  room 0104     … > open chest 0 in Link's house                                       ** goal_done, goal
i=165  room 0104     … > open chest 0 in Link's house   ** goal_failed(problem=a failure put in on purpose, handling=try it again), goal
i=336  room 0104     … > go to the yard of Link's house                                     ** goal_done, goal
i=570  overworld 2C  done                                                                   ** goal_done, goal_done
```

Every run takes the same number of frames. Nothing in the house or its yard depends on the game's random numbers.

## How it was checked

**Without the game**, on the [made-up game with things in it](interact.md), with rooms and a death added: 36 tests. Parts in order and the stack at each step. Parts worked out late. A goal already so. A precondition not met. A try again, tries running out, and the failure going up to the goal above. A task that finishes without the goal being so. Budgets, an inner one and an outer one. Each of the four answers a handler can give. Goals that go round in a circle. The three steps, plain and with a failure put in the middle. An interrupt taking over and handing back, its frames not counted, and a task that refuses it. An enemy that comes close and one far off in the only way, both fought, and one that is neither, left alone. Hearts picked up with health low. A death before the chest and a death after it. A wrong room. What lasts, and what is passed over because of it. Checkpoints.

**Against the game**, ten tests:

- Both scenarios, ten runs each, all ten. Each run's log is checked for the goals started, the one failure, and the stack.
- What the chest gave is found by comparing Link's inventory before and after, and nothing in the test names it.
- **A death on the way back.** The test takes Link's health and starts the game's dying as he heads for the door. The executor answers the menu, finds him in his bed, plans again, passes over the chest and the walk to it, and goes out. One death, one replan.
- **A death before the chest.** The same on the way to the chest. Afterwards he goes for the chest again and opens it.
- **A wrong room.** The chest goal's first task is swapped for one that walks out of the house. The executor finds Link in the yard when he was meant to be in the house, plans again, goes back in and opens the chest.
- **Combat.** From the room west of the castle's hall to the door out onto the wall, five starts. On the starts where the blue guard stands in the only way it is fought, and the journey goes on from where the fight ended.
- **Health.** From the throne room with a heart and a half, out by the room west of the hall. Nothing can be had in the throne room or the hall. In the west room the journey stops for the pots, and then goes on.
- With no interrupts, nothing takes over.
- **Checkpoints.** Three are saved in a run. Loading the second and carrying on with what it says was done runs only the walk back, in under half the frames.

The two deaths found something no earlier test had: early in the game, the game puts Link back in his bed and plays its opening again. [`Continue`](survival.md) now presses past that text and gets him up.

## What falls short

- **The errand is small.** One room, one chest, a door between them, and no enemy. It shows the executor works. It does not show it holding a long errand together. The castle escape is the next issue's.
- **The failure in the scenario is a made one.** It stops a task that was going well. A real failure, where the task itself cannot go on, was only met in the tests with a death and a wrong room.
- **The death is started by the test.** The game's own dying follows, but nothing in the house can kill Link, so the cause is written into memory. A death by an enemy, with the executor running, was not tried.
- **`Fight` picks its enemy by distance.** An enemy within 28 pixels is fought even when the errand could have walked on. That number is a guess, and in the castle's hall no guard ever came that close in five runs.
- **Interrupts use the sword only.** The [tactics table](tactics.md) gives the bow for some enemies. `Fight` leaves those alone, and a journey still waits them out.
- **`Mend` has one go at each place.** If the pots it could reach were empty and others are on the room's other floor, it does not try again until Link has left and come back.
- **A wrong room is noticed only for tasks that stay put.** A journey that comes out somewhere unexpected is left to the `Traveller`, which goes another way by itself.
- **Planning again goes back to the very top.** For a long errand that is more than is needed: one goal below the top could often be planned again alone.
- **Lasting goals are known by name.** Two with the same name would be taken for one.
- **Nothing is carried over between runs but checkpoints.** A real run that is stopped and started again begins with nothing known to be done, and finds out from each goal's own test.
- **The overlay was not looked at.** The stack reaches it the way every scenario's goals do, and the log shows it. The picture itself was not checked, and the outermost goal's name, at 72 letters, may be too long for it.
