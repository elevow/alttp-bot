# Staying alive

Two modules keep Link alive on the way to somewhere. [`threat.py`](../src/alttp_bot/threat.py) knows what is dangerous and how to keep out of its way. [`survival.py`](../src/alttp_bot/survival.py) decides whether to go round an enemy or [fight](combat.md) it, gets health back, and carries on after a death.

```python
from alttp_bot.survival import take_carefully

arrival, careful = take_carefully(emulator, exit_, tiles)
```

`take_carefully` is [`take`](transitions.md) with all of this switched on. `careful.log` lists what was chosen on the way.

## Threats

`threats(state, tracker)` lists the hostile [sprites](sprites.md) on Link's layer, each with the motion a `SpriteTracker` measured for it. A `Threat` has a hitbox, a speed right and down, and `at(frames)`: where its hitbox will be if it keeps going as it has.

A threat is `charging` if it is a thrown thing or moves at 1.25 pixels a frame or more. Thrown things are a short list of sprite kinds that fly straight: arrows, octorok stones, cannonballs, the boulders of Death Mountain and a few bosses' shots.

**Probes are not threats.** A guard sends out unseen sprites to look for Link. The game gives them a guard's kind, so they used to read as extra guards that came and went. `sprite.probe` tells them apart, from a byte the game sets for them alone. A probe is named "guard's probe", counts as neutral, and is left out of `state.enemies` and of the boxes a walk avoids.

## The danger field

`danger(threats)` turns threats into ground that costs more to walk on. It gives two boxes for each:

| Box | Covers | Costs |
|---|---|---|
| Near | Where the threat is and will be for 20 frames, with 10 pixels round it | 15 times floor |
| Far | The next 50 frames, with 28 pixels round it | 4 times floor |

A thrown thing's boxes are three times as long and the far one is narrower, so they run down the line of its flight.

The [path-finder](pathfinding.md) takes the field as `NavGrid(grid, danger=field)` and `Navigator.update(state, grid, avoid, danger)`. Link walks through the near box only when every other way is much longer, and keeps out of the far one where that is cheap. While the field keeps changing, the navigator plans again every 15 frames.

## Stepping out of the way

A plan is too slow for something about to touch Link. `dodge(state, grid, threats, wanted)` looks 24 frames ahead along the way he is walking. If a threat would come within 5 pixels of his body, it gives the buttons for the best of nine things to do: the eight ways he can walk, and standing still. The best keeps him furthest from every threat over the next 48 frames, over ground the [tiles](tiles.md) say is safe. The longer look is what makes him step aside from an arrow, where running straight from it would only put the hit off.

`Wary` keeps the three together. Call `look(state)` once a frame; then `field` is the danger for the path-finder, and `steer(state, grid, buttons)` turns the buttons a walk wants into the ones to press.

`steer` lets the walk go on when the best a dodge can do is stand still and nothing it would be dodging has moved for a second. Standing still gets Link out of the way only of what is coming at him. The second is for guards, which keep still a moment before they strike: walking on at once cost Link an extra death in the castle. The 24 frames looked ahead can reach past where the walk turns, onto a keese resting on the floor: waiting for it to move held Link at a locked door until the journey ran out of time, in two of ten runs from power-on. The way round still things is the path-finder's to find.

## Fight, or go round

`blocker(grid, link, goal, goal_layer, threats)` plans the way twice: as if no enemy were there, and with each enemy solid and 6 pixels bigger all round. If the second way does not exist, or takes over half as long again and 150 frames more, the first enemy on the first way is in the way. The hoarders (`HOARDERS`), which hide under a bush or a rock and come out only when it is lifted, are in nobody's way: Link stood still for one west of the dam. An enemy that cannot be fought counts only within 48 pixels: those that roam have mostly gone by when Link gets there. And the 600 frames he waits for one start again once he has got on 64 pixels from where he last waited.

`choose` is the policy:

| Health | The way | Choice |
|---|---|---|
| Low | Any | Get health back first, if there is any to be had in the room |
| Any | Open | Go round |
| Any | Blocked by an enemy the fighter knows | Fight it |
| Any | Blocked by any other enemy | Get clear, and wait for it to move |

Health is **low** at a heart and a half or less, or at a third of all Link can have, whichever is more.

The enemies the fighter **knows** are those the [tactics table](tactics.md) gives the sword for: soldiers, archers, the ball-and-chain trooper, rats, bats, snakes, stalfos, popos, octoroks, green eyegores and deadrocks. Anything else is never attacked: a buzzblob, an anti-fairy or a red eyegore in the only way is waited out. The fight itself is the table's too, so an archer's arrows are taken on the shield and a trooper's ball is stood off from.

## Getting health back

`Forager` gets health back in the room Link is in:

1. **Hearts and fairies on the floor** are walked to, nearest first. It stands as near the middle of one as it can get to.
2. **Pots** are lifted and thrown, nearest first, and whatever was under one is picked up if it is a heart. Up to six pots.

A heart or pot that Link could not walk back from to where the forager began is left alone. In Kakariko's well, the pots past a ledge took Link away from the chests he had come for, and the way back to them was through the room's doorway, out to the village.

It stops when Link's health is full, or when there is nothing left to try. What a pot holds is found by lifting it. Nothing here knows beforehand, which is how it has to be in a randomized game.

`Retreat` walks Link to the safest ground in the room: of the places he can reach in four seconds, the one furthest from where every enemy is heading. Places within 24 pixels of the room's edge are left out, since walking to one can carry Link over it into the next room. It looks again every 45 frames and steps out of the way of anything that gets close.

## After dying

`Continue` answers the game over menu. The [goal executor](goals.md) uses it too, and plans the whole errand again afterwards. The first line is to save and continue, and the cursor starts on it, so it presses A. The game puts Link back at the last doorway he came in by, with his health given back. In the castle that is the front door, with three hearts. Before Link has been anywhere it is his bed, with the opening of the game played again: the text boxes are pressed past, and once he has been held for four seconds A and Right are tapped until he gets up. That takes about 2,200 frames, so `Continue` gives up only after a minute. With a fairy in a bottle no menu comes up: she brings him back where he fell, and `Continue` is done once he can move (`revived`). `Revive` does not reload then.

`Continue(quit=True)` moves the cursor down to save and quit instead, and is done when the title screen comes up. The executor's `Revive` does that once Zelda is in the sanctuary and Link died outdoors: it loads the same file again, and the game asks where to start, Link's house or the sanctuary. It starts at the sanctuary, which is nearer the middle of the world, or in the mountain cave when the old man is home and that is nearer to where Link was going. The executor's [`Rest`](goals.md#interrupts) quits the same way before Link dies, when his health is low on a long walk. In a dungeon it saves and continues, which puts Link at the dungeon's door.

`Persistent(graph, goal, tiles, entrances)` follows a route across the [world graph](world.md) with a [traveller](recovery.md#the-traveller-try-again-then-go-another-way). When Link dies it continues, finds which region the game has put him in, and plans again from there. After three deaths it gives up. Unless `careful=False`, it takes every exit with `Careful`.

No savestate is used for any of this. Dying and continuing is the game's own way back.

## Through an exit, carefully

`Careful(exit_, room=room)` is a [`Crossing`](transitions.md) with the rest round it. Each frame:

1. A fight or a search for hearts already begun is carried on.
2. Every 15 frames it looks: is health low, is there health to be had, is an enemy in the only way? Then `choose` decides.
3. While Link swims it does neither: he has no sword in the water and nowhere to stand and wait.
4. Otherwise it walks to the exit with the danger field, and `steer` steps out of the way of anything about to touch him.

A traveller takes exits this way when it is made with `cross=`, which is what `Persistent` does.

## Scenarios

| Scenario | Starts from | What it shows |
|---|---|---|
| `sneak_through_hall` | `castle_hall` | Past three guards to the stairs at the far end. A swing of the sword fails the attempt |
| `careful_through_west` | `castle_west` | A blue guard patrols the only walkway to the south door. It is fought |
| `recover_on_the_way` | `castle_throne` | Link starts with a heart and a half. In the room west of the hall he lifts the pots for hearts before going on |
| `continue_after_death` | `castle_throne` | Link stands until the guards kill him, continues, and travels on from the front door |

The [log](debugging.md#the-run-log) has these events:

| Event | Details | Meaning |
|---|---|---|
| `choice` | `choice`, `why` | The policy chose to fight, to get health back, or to get clear |
| `recovered` | `gained`, `pots`, `health` | A search for hearts ended. `gained` is in eighths of a heart |
| `dodge` | `of`, `frames` | Link stepped out of something's way |
| `continued` | `place`, `deaths` | Link is back in the game after dying |

## How it was checked

**In the game**, 20 crossings from each savestate, each begun on a different frame. "Plain" is the walk as it was before this work.

| Crossing | Plain: hearts lost, mean | Careful: hearts lost, mean | Careful: fights |
|---|---|---|---|
| The hall, past three guards to the far stairs | 0.03 | 0.00 | None |
| The courtyard, past three guards to the garden doorway | 0.07 | 0.10 | None |
| The west room, a blue guard on the only walkway | 0.53 | 0.00 | One each time |

All 120 crossings arrived.

- **Low health.** In the west room with Link's health set to one heart, ten crossings of ten lifted both pots, gained two hearts, and only then fought the guard.
- **A heart on the floor.** In the passage with health set to one heart, the heart a guard dropped was picked up in 12 frames.
- **Dying.** Standing still in the throne room, Link is dead in about 250 frames. `Continue` had him back in the hall with three hearts in under 1,000 frames, and `Persistent` then went on to its goal.
- **Getting clear.** In the throne room, with two blue guards that charge, 14 retreats of 20 were still alive after 900 frames, against none standing still. They lost 0.85 hearts on average.

**Without the game**, on the [made-up fighting game](combat.md#how-it-was-checked) with thrown things and hearts added: the field's boxes, routes that go round danger and through it, an arrow down Link's line dodged, a dodge that will not walk into a wall, every row of the policy, blockers in a corridor and an open room, hearts picked up, a retreat from a walker, the game over menu, and careful crossings that go round, fight, wait and heal.

## What falls short

- **The hall was no test of avoidance.** The plain walk already crossed it untouched, because the room is wide. The crossing does what the issue asked, but the danger field made no measurable difference there. The west room, where it mattered, was won by fighting and not by avoiding.
- **In the courtyard, careful was no better than plain.** 0.10 hearts against 0.07 is within the noise of 20 runs.
- **Thrown things have hardly been dodged in the game.** The boulders of Death Mountain have (issue 66), and still cost Link a heart or so a walk. None of the savestates has an enemy that shoots. Dodging arrows is tested on the made-up game only, and so is the list of which sprites count as thrown.
- **Getting clear loses health.** Against two guards that charge in a closed room, it cost most of a heart in 15 seconds, and 6 of 20 died. It buys time. It is not a way to wait for ever.
- **Low health was set by the test, not earned.** Poking memory is for tests only. The one scenario with naturally low health, `recover_on_the_way`, starts from a savestate with a heart and a half.
- **Bushes are not searched for hearts.** Only hearts on the floor and pots. Lifting and cutting bushes is now a [single action](interact.md), but the forager does not use it. Enemies' drops are picked up if they happen to lie there.
- **Pots on the room's other layer are left.** A walk to one in the west room, down its staircase, went wrong: after the stairs the navigator leant on them again and walked Link out of the door. That is a path-finding fault found here and not fixed.
- **A fight is not broken off.** Once begun it goes on to the end, however low Link's health gets.
- **While fighting one enemy, the others are not avoided.** The fighter steps back only from the one it is fighting.
- **Death costs whatever the game takes.** After a continue Link is at the last doorway, and the journey starts again from there. Nothing weighs that against being more careful beforehand.
- **Only one kind of death was tried:** the castle, before the princess is rescued. Where the game puts Link after dying elsewhere has not been looked at.
