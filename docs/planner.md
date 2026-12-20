# The planner: where to go next across a whole seed

Issue 60 settles how the [collect loop](collect.md) chooses what to do once the game opens up past Kakariko. It does this before the dungeon and item work of #36 plugs in. Every choice here was tried without the game, on many seeds, with three new modules:

- [`seeds.py`](../src/alttp_bot/seeds.py) makes placements the randomizer's way, since only a few spoiler logs are on disk;
- [`strategy.py`](../src/alttp_bot/strategy.py) plays the loop on a placement by a given rule and times it with rough walks on the world map;
- [`skills.py`](../src/alttp_bot/skills.py) plays it with only the skills built so far, issue by issue, to find which to build next.

`scripts/planner_report.py` runs all three and prints the tables below:

```sh
.venv/Scripts/python scripts/planner_report.py 50 0   # 50 placements from seed 0
```

## The report

50 placements made from seed 0, and the 5 real seeds with spoiler logs. It took 90 seconds.

### Made seeds against real ones

| seeds | rounds of the playthrough | places had at go-mode, choosing each place |
| --- | --- | --- |
| made | median 18, 13 to 25 | median 199.5 |
| real | median 21, 16 to 24 | median 199 |

The loop reaches go-mode at the same point on both. The made seeds are a little shallower: their playthroughs take about three rounds fewer, so the items that open the world turn up a little sooner.

### Ways of choosing

The times are minutes of play at 60 frames a second, by the rough walks of `strategy` (see what falls short).

| rule | won | go-mode, median minutes | worst | places at go-mode | end, median |
| --- | --- | --- | --- | --- | --- |
| each place (the loop now) | 50/50 | 83.6 | 88.7 | 199.5 | 96.5 |
| dungeons | 50/50 | 83.0 | 91.6 | 197.5 | 95.4 |
| **dungeons, prize 3** | 50/50 | **82.4** | 92.2 | **194.5** | 95.4 |
| dungeons, prize 10 | 50/50 | 82.6 | 94.9 | 194.5 | 95.4 |
| dungeons, prize 3, ahead | 50/50 | 83.2 | 92.4 | 198.0 | 96.2 |
| each place, ahead | 50/50 | 85.3 | 91.3 | 200.0 | 99.1 |

### Which skill next

The bot can make a check at 38 of the logic's 232 places now (the escape, Kakariko and the south). Each step adds the issue that opens the most places a seed for each issue built, with any issue it needs:

| step | issues built | places a seed, mean | seeds won |
| --- | --- | --- | --- |
| 0 | now | 36.2 | 0/50 |
| 1 | #65 light world checks, north and east | 43.4 | 0/50 |
| 2 | #29 Eastern Palace and Armos Knights (#29 to #31) | 48.6 | 0/50 |
| 3 | #64 boots, gloves, flippers | 51.9 | 0/50 |
| 4 | #72 dark world travel, #74 dark world overworld checks | 57.4 | 0/50 |
| 5 | #73 room items | 65.1 | 0/50 |
| 6 | #66 Death Mountain | 78.8 | 0/50 |
| 7 | #70 Agahnim's Tower | 87.6 | 0/50 |
| 8 | #75 Palace of Darkness | 99.9 | 0/50 |
| 9 | #68 Tower of Hera | 110.9 | 0/50 |
| 10 | #78 Thieves' Town | 122.8 | 0/50 |
| 11 | #76 Swamp Palace | 133.9 | 0/50 |
| 12 | #67 Desert Palace | 145.8 | 0/50 |
| 13 | #77 Skull Woods | 157.2 | 0/50 |
| 14 | #81 Turtle Rock | 167.8 | 0/50 |
| 15 | #79 Ice Palace | 178.6 | 0/50 |
| 16 | #80 Misery Mire | 189.6 | 0/50 |
| 17 | #82 Ganon's Tower | 212.8 | 0/50 |
| 18 | #69 pedestal and tablets | 231.0 | 0/50 |
| 19 | #83 Ganon | 232.0 | 50/50 |

No seed is won before the last step: winning takes every crystal, so nearly every skill. How many seeds cannot be won without each one, every other skill being built:

| issue | seeds that cannot be won without it |
| --- | --- |
| #29 Eastern Palace and Armos Knights (#29 to #31) | 50/50 |
| #64 boots, gloves, flippers | 50/50 |
| #65 light world checks, north and east | 50/50 |
| #66 Death Mountain | 40/50 |
| #67 Desert Palace | 38/50 |
| #68 Tower of Hera | 42/50 |
| #69 pedestal and tablets | 12/50 |
| #70 Agahnim's Tower | 14/50 |
| #72 dark world travel | 50/50 |
| #73 room items | 50/50 |
| #74 dark world overworld checks | 49/50 |
| #75 Palace of Darkness | 36/50 |
| #76 Swamp Palace | 41/50 |
| #77 Skull Woods | 36/50 |
| #78 Thieves' Town | 39/50 |
| #79 Ice Palace | 41/50 |
| #80 Misery Mire | 40/50 |
| #81 Turtle Rock | 36/50 |
| #82 Ganon's Tower | 50/50 |
| #83 Ganon | 50/50 |

Eastern Palace is needed on every seed because its issue (#30) is where the bow is first used. A dungeon is needed only when it holds a crystal, or an item no other way gives, so each is needed on 36 to 42 seeds of 50. Agahnim's tower is needed on only 14, since the dark world can be reached with the hammer, the gloves and the moon pearl instead.

## Made seeds

`make_placement` does what the randomizer does for the seeds the logic is for (No Glitches, Standard, dungeon items in their dungeons, the Beginner pool):

1. the ten prizes go to the ten dungeons at random, and Misery Mire and Turtle Rock each get a medallion;
2. each dungeon's keys and big key go into it by an *assumed fill*: one at a time, into an empty place in the dungeon that can be had with every item not yet placed;
3. maps and compasses go anywhere in their dungeon;
4. the items some rule asks for go in by an assumed fill over the whole world;
5. the rest go anywhere left.

The hearts are assumed in hand during both fills, as if already placed. Some dungeons ask for 7 or 12 hearts to enter, and without them nothing could be put there. A placement where any place can never be had is thrown away, as the randomizer's "locations" accessibility asks. None was thrown away in 50.

The pool (`POOL`) is the same in every Beginner spoiler log on disk, except for what the four bottles hold. A test checks that every made placement holds exactly that pool, keeps each dungeon's own items in it, and can be played to the end. This is not the randomizer's own code, so its seeds are like real ones rather than identical. The first table compares them with the real ones.

## Decisions

### 1. A dungeon is one target

The loop picks a dungeon as one target. The dungeon solver (#29) plays it from inside and hands back when it has taken everything it can:
- every open chest, and the boss if it can be beaten;
- or less, if the rest needs an item Link does not have, or Link is low with nothing to heal with.

The target opens again when the logic opens more of the dungeon. Its worth is its open places, plus the prize (see 2).

In the simulator (`Rule.dungeons`), a dungeon target takes every place in it that is open, then what the items found there open (its keys and big key), before it leaves. Each chest inside costs `ROOM` frames of walking, besides the check.

**Why:** the times hardly differ from choosing one place at a time (the table). Keys, the big key and the boss only make sense inside one dungeon, though, and the solver is built that way (#29). A single target keeps the walk in and out to one trip a visit, where one place at a time can leave and come back.

### 2. What a target is worth

A dungeon's prize, when it can be had, is worth 3 places more (`Rule.prize`). It is the best rule in the table: go-mode 1.2 minutes sooner and 5 checks fewer than now. A worth of 10 does no better. The loop takes it up with dungeon targets (#61): there are no dungeon targets to weigh yet. Prizes are always progress: pendants toward the pedestal, crystals toward Ganon's tower and Ganon. An item that has been seen counts by what it is, as the race game's prize does now (`ONLY_UNIQUE`). Every other place is worth 1.

The look one step ahead (`Rule.ahead`) is not kept. It costs a loop over every pair of targets at each choice, and it did not reach go-mode sooner.

**What the comparison shows:** the rules are within about 2% of each other. The bot reaches go-mode after about 85% of the places, whatever it chooses. Where the needed items are is not known until they are found, so nearly everything gets looked at. The time goes into the checks and the walks between them, not into the order. Speed will come from the skills themselves (quicker walks, fewer failed tries), not from a cleverer choice.

### 3. Supplies are targets (#62)

A target can need a supply as well as items. For now that is bombs for Kakariko's cracked walls: when the open checks there are behind more walls still shut than Link has bombs, the loop adds Kakariko's shop as a target, with its `price`, worth what those checks are worth ([the collect loop](collect.md#bombs)). There is no farming: rupees come from what Link picks up on the way and from chests. Arrows come from pots and enemies, not shops, and belong with the bow (#30). Fairies refill health, not supplies.

### 4. Getting back on track (#63)

There is one list of places Link can start again from, which grows as he reaches them:
- Link's house;
- the sanctuary;
- the mountain cave;
- the pyramid, once Agahnim is beaten.

The loop saves and quits when walking from one of them to the next target is cheaper than walking from where Link is. After a death, the game puts Link at one of them and the loop simply chooses again. Inside a dungeon, leaving is the solver's choice. This replaces the special cases of #44 and #51.

### 5. The order of work

The skills table orders #36's issues by how many places each opens a seed, for each issue built, with what it needs. In that order:
1. the light world's checks (#65);
2. Eastern Palace (#29 to #31);
3. the boots, gloves and flippers (#64);
4. dark world travel and its overworld checks (#72, #74);
5. the room items (#73);
6. Death Mountain (#66);
7. then Agahnim's tower and the dungeons, Palace of Darkness first.

Dark world travel comes before Death Mountain, and Desert Palace comes late, because each of them opens fewer places than the issues ahead of it. The table counts places, not how hard an issue is, so it is a guide to the order, not a rule.

## Go-mode

The simulator found a seed where go-mode sent Link to the finish too early. `go_mode` counted the finishing dungeons' keys as had, since they are in those dungeons. On that seed, though, a key of Ganon's tower was at Bob's Torch, which takes the boots, and Link had not found them. He went to the tower and was stuck there. Now go-mode also asks that every place in the finishing dungeons can be had with what Link holds, given their keys. A test in `tests/test_collect.py` keeps it.

## What falls short

- **The walks are rough.** Each of the logic's regions is one spot on the map (`SPOTS`). Changing worlds or going up the mountain costs a flat `CROSSING`, and places in one region but not one building are `NEARBY`. The graph has real walks only for the part of the world it knows. The times compare rules with each other; they do not predict a real run's length.
- **Everything can be walked to.** As in `collect.simulate`, nothing in the simulator is stranded, no key is spent on the wrong door, and no check fails.
- **Made seeds are not real seeds.** They follow the randomizer's steps, but not its code. Their playthroughs are about three rounds shorter than the five real ones'. More real spoiler logs would say whether that matters.
- **The skills are by issue, not by room.** A skill adds all of a dungeon or part of the world at once. An issue done in part (some of the light world's checks) counts as not done.
- **Supplies and restarts are not in the simulator.** It has no shops, no deaths and no saving and quitting. Decisions 3 and 4 are argued from play, and #62 and #63 build them.
