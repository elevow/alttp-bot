# The collect loop

The top level for randomizer seeds: keep making the checks that can be had until the game can be won. It is in [`collect.py`](../src/alttp_bot/collect.py).

Each time round, with what Link has now:

1. the [item logic](logic.md) says which places can be had;
2. the [world graph](world.md) says which of them the bot can walk to, and how far each is;
3. the next one is chosen by what it is worth against the walk to it;
4. the bot goes there, makes the check, and reads from the game what it gave;
5. that is written down, and the logic is asked again.

It stops when nothing is left that can be had and walked to. Every choice is made afresh after every check, so an item found changes the very next choice.

```sh
uv run alttp-bot --rom <seed.sfc> collect          # play the seed; run again to go on after a crash
uv run alttp-bot --rom <seed.sfc> collect --fresh  # forget what was kept, and start in a new file
uv run alttp-bot --rom <seed.sfc> run collect      # the same loop as a measured run, save data put back after
```

## Targets

A target is something the loop can do: a `Check` (open a chest, talk, fight, or just arrive) in a region of the graph.

- Every place in the [location table](locations.md) that has a graph region is a target, gated by the logic: it is open only when the logic says the place can be had.
- The escape adds targets that are not places an item can be (`ESCAPE_TARGETS`): the guards and rats who carry keys, talking to Zelda, and taking her to the sanctuary. The last is the logic's `Zelda` event, and it needs `zelda_following`. Each is dropped once Zelda is rescued (`unless`). The sanctuary's chest waits for the rescue (`WAIT`), and the item sunk by the dam waits for its floodgate to be opened. That is a target of its own (`SWITCHES`, issue 45): pulling the lever in the dam's room of levers, dropped once the game has the floodgate open, which it keeps (the bit `0x20` of area 3B's overworld flag, read as the `floodgate_open` event, `world.CHANGES`). Playing the flute to Kakariko's weathervane is another, once Link has it: the bird in it takes him to eight places from then on (issue 72). The sewers' secret room is not given up at the rescue (issue 88). The sanctuary's way back to the lever room stays shut, but the mantle behind the throne stays moved once Zelda is rescued, and the sewers' locked doors stay open once the escape has opened them. So a secret room passed by in the escape, without bombs or the boots, is walked to later from the castle's front door. Before, it was given up at the rescue, and it stayed behind even when bombs turned up. The unrandomized game keeps no flag for the mushroom's place, which only a seed sets, so on that game (a kit made with `vanilla`) the place counts as had once Link holds the mushroom (`UNFLAGGED`).
- Some items can be seen long before they can be had (`SIGHTS`, issue 49). The lumberjacks' tree opens only once Agahnim is beaten, but the door north of their house is open from the start and leads to the foot of the cave below it, where the tree's item is in sight on its ledge, at the top edge of the picture. The target goes there and only looks (`Check(see=True)`, the `Seeing` task). The randomizer keeps the item a standing sprite is drawn as beside the sprite (`sprite_shows` in the [memory map](memory-map.md)), set once it has been on screen, and that is what is read: what a player sees there, never the seed's own table. What it is goes into the progress as a place seen, so the logic knows it, and the target is done. It is worth 2, so that it is taken on the way past, before the Lost Woods next door. It is dropped once Agahnim is beaten, and on the unrandomized game, which keeps nothing beside the sprite.
- Two more are south of Kakariko (issue 59). The library's item is on top of a shelf and is had with a run into it with the boots, but it is in sight from the door: seeing it says whether the boots are needed for something there. The race game's prize is at its course's finish, in sight from the field below once Link walks out to the region's anchor (outdoors a sprite is put in the game only when the screen comes near). Besides the heart sprites, `Seeing` reads the sprite a run knocks down (`DASH_ITEM`, `0x3B`), which is what the library's item is. On the gate seed the library showed the hookshot and the race the boots, as the spoiler log says.
- The race game's prize is had only once it has been seen to be an item that is not `MINOR` (`ONLY_UNIQUE`): the way in takes a bomb through the quarreling brothers' wall and bushes cut into the course ([the world graph](world.md)), which a heart piece or rupees are not worth. `MINOR` is the items a seed has many of and none needed to win: rupees, arrows, bombs, their upgrades, hearts and their pieces and containers, magic and clocks. On the unrandomized game it is never had, since nothing is seen there. At the finish the race game's man speaks as Link goes by, and stands beside the prize: the pick-up presses past what he says and stands where Link's feet are clear of him.

- Kakariko's shop sells ten bombs for 50 rupees (`BOMBS`, issue 62). It is a target only while bombs are wanted: see [bombs](#bombs).
- The places in a dungeon (`DUNGEONS`), and the keys under its pots or carried by its enemies (`POT_KEYS`), are its targets, and are chosen only through the dungeon: see [dungeons](#dungeons).

A target is open when:
- it is not done;
- its logic place, if it has one, can be had;
- Link has what it `needs`;
- Link holds its `price` in rupees, for something bought. The bottle merchant's item costs 100. Talking to him answers his question with the first choice, which buys.
- for a place in `ONLY_UNIQUE`, it has been seen to hold an item not `MINOR`.
- for the race game's prize, Link is near it (`RACE_AREA`: the village and the road south of it), or nothing else can be done and what it holds opens places the logic does not open without it. Otherwise it is kept in the progress as seen, and left for later.

Within a region, a fight still open holds back the other targets there (`fights_first`). A guard can stand in the way of a chest and hurt Link while he tries to reach it.

## Bombs

Three of Kakariko's checks are behind cracked walls, in Blind's hideout, the well and the chicken house, and each wall takes a bomb. On every choice, `shortage` looks at the open checks in the village (`KAKARIKO`) that can be walked to only with bombs, and counts the walls still shut on the ways to them. A wall broken before is open for good, as the game keeps it ([what Link has](world.md#what-link-has)), and wants none. If Link holds fewer bombs than those walls, and at least the 50 rupees, the shop is a target, worth what those checks are worth together; otherwise it is not one.

At the shop Link stands below the bombs on the counter and presses A (`Buy` in [single actions](interact.md)). The game takes the 50 rupees at once and gives ten bombs, one a frame, with no question asked. It takes the rupees even when Link's bombs are full and gives him none, which buying only when short of bombs keeps clear of. With too few rupees the shopkeeper says so and sells nothing.

The race game's prize, south of the village, behind the quarreling brothers' wall, is not one of these checks: it is never a reason on its own to buy bombs. Once it has been seen to be an item not `MINOR`, Link goes for it when he is near and can get through the wall (he has a bomb, or broke it before), or when nothing else can be done and it opens more of the game. In that second case the shop is a target for it as well.

## Dungeons

A dungeon is one target (issue 61, [the planner](planner.md#1-a-dungeon-is-one-target)). Each place in it is still a target of its own, marked with the dungeon (`Target.dungeon`, the place's area in `DUNGEONS`), and so are the keys under its pots or carried by its enemies. The loop never chooses one of them on its own, from outside:

- The dungeon is open when the logic opens any place in it, and one of its targets can be walked to. Keys alone are no reason to go in.
- It is worth its open places, and `PRIZE_WORTH` (3) more once its boss is one of them: the prize comes with the boss.
- Its walk is the walk to the target inside that would be chosen first, and that is what is made first (`Collecting.dungeons`).
- While anything outside can still be done, only a dungeon that can be finished in one visit is gone into (`Collecting.finishable`, issue 88): the logic must open its boss, with the dungeon's own keys counted as had, since on these settings they are in it. Going in sooner means going in twice. The Eastern Palace waits for the bow and the lamp. Agahnim's tower is finished with Agahnim himself (`LAST_FIGHT`), and waits for the lamp. When nothing else is left, a dungeon is gone into all the same, for what it has open.

Once Link is inside (the game's dungeon number, `memory_map.DUNGEON`, is the dungeon's), the dungeon's own targets come first, one at a time, chosen as any targets are, by their worth and the walk, whatever is worth more outside. That is the solver: its keys, then what they open. It hands back to the loop:

- when none of its targets is left that can be walked to: everything open is had, or the rest needs an item Link does not have (the logic shuts the place) or the walk does (the dark room needs the lamp);
- when Link is low (`survival.low`) and has nothing to heal him: no fairy in a bottle (`spent`). Then the loop keeps out of dungeons while there is anything else to do.

Then the choice is made among everything again, and the next target outside takes Link out, by the way back or by saving and quitting. A dungeon cleared in part is open again as soon as the logic, or the walk, opens more of it, since its openness is worked out afresh at every choice.

What was done inside is the game's to keep: chests by their flags, doors by the rooms' words ([what Link has](world.md#what-link-has)), the keys Link holds by the dungeon's count, and the big key by its bit. A key under a pot or carried by an enemy marks its room's word too (`ROOM_FLAG_KEY`): each such target has that flag (`Target.taken`) and is done once it is set, so a run resumed in a file saved after the key was taken does not go back for it. Before, it was known only to the run that took it.

On seed 6v1abk3dv7 the cannonball chest holds a glove. From the sanctuary after the escape, with no lamp, the loop makes the dam's chest first, since the palace cannot be finished yet. Then, with nothing else left, it chooses the palace, worth its compass, cannonball and map chests, takes all three, and hands back, since the big key's chest needs the lamp. (Before issue 88 it went into the palace first and the dam's chest came after.) The cannonball chest is up the hall the balls roll down, so the way to it goes from nook to nook as the hall's way north does (a `shelter` step before the check). `tests/test_eastern_live.py` plays it ten times with `--reliability`: on the first try 9 of 10 runs went as above. All ten took the glove. In the tenth the loop went to the dam straight after the glove and came back for the other two chests.

## Choosing

For each open target, `options` asks the graph for the walk from where Link is, and how many of the other open targets could no longer be walked to from there. That count is how many it *strands*: the sewers go one way, and a choice that goes down them first leaves the chests above behind. `choose` takes one that strands nothing if there is one, and of those, the one with the most worth for the time. The time is the walk plus `CHECK_FRAMES` for the check itself. Each option is worth everything open in its region, not itself alone (`together`, issue 88): the walk into a region is paid once for all of it. Weighed one at a time, each of the four chests below Blind's blocks carried all seven pushes, and Link left the room for the bottle merchant and came back for them later. The walks count the small keys Link holds, one to each locked door still shut ([what Link has](world.md#what-link-has)): a target behind two doors is no option with one key, and a walk that spends the last key strands what lies behind another door.

**On the way.** Every check belongs to an area, and is made when Link is there for something else, not on a trip of its own. Once the best target is chosen, `on_the_way` looks at the other open checks outside the dungeons, and one whose stop adds no more than `ON_THE_WAY` frames (2500, about 40 seconds) to the walk, and leaves Link nearer to the target than he is, is made first; of several, the one that adds the least. During the escape the rule is off: each key there opens one door, and the order matters. Sahasrahla's hut adds 1300 frames to the walk from Link's house to the Eastern Palace, and Aginah's cave 2450 to the walk to the desert, so each is made on that walk. King Zora adds 4000 to the walk past the witch's hut, and is chosen for himself. The second condition keeps Link in a room he has just got into: the bottle merchant is a short walk out of Blind's hideout, but the wrong way.

A target marked `last` is chosen only when nothing else can be. Taking Zelda to the sanctuary is one: it ends the escape. The graph thinks the castle can be walked back into from the sanctuary, but only with keys that will have been spent by then. Before this rule, three seeds out of five took Zelda there with the Dark Cross chest still unopened, and then could not get back to it.

A place an item can be is worth 1, and freeing Zelda is worth 2. A fight is worth 0.5, since it gives only keys, which the logic does not count. Where things are is not known until it is found, so all places are worth the same, and the walk decides.

## Go-mode

`go_mode` is true when Link has everything needed to win, except what is in the dungeons on the way to the end: Agahnim's tower and Ganon's tower (`FINISH`). On these settings each dungeon's keys are in it. So their keys are counted as had, and the events (Zelda, Agahnim, Agahnim 2, Ganon) are played out in turn. If Ganon is reached, the game can be won. Their keys can be anywhere in them, so every place in those two dungeons must also be one Link could have with the keys: on a seed made by `seeds`, a key of Ganon's tower was at Bob's Torch, which takes the boots, and a go-mode that did not ask went there without them ([the planner](planner.md#go-mode)). From then on the loop keeps to the regions of the events not yet had, which is the finishing route, and makes no other checks.

## Keeping progress

`Progress` keeps three things, written to `runs/progress/<the ROM's sha1, first 12>.json` after every check:

- which file of the game the run plays in;
- what each place a check was made at held, and what each place seen but not had holds;
- the targets given up on.

The file is written whole and then moved into place, so a crash mid-write leaves the old one.

What Link *has* is not kept there. It is read from the game's save data, by the flags of the [location table](locations.md). The game saves only when Link dies and continues, or when the player saves and quits. A crash loses what was had since then, but what was *seen* is kept. So after a crash, the next `collect` powers on and goes on in the same file. The checks the game lost are made again, while the logic already knows what they hold.

The doors Link unlocked are in the save data too, with their keys spent. A file saved by a death in the castle after its first locked door was opened has no key for that door, and its guard's key is not dropped again. The way on is planned through the open door with no key, as the game shows it ([what Link has](world.md#what-link-has)); before issue 55 the loop found no way to Zelda and stopped. A live test in `tests/test_randomizer_live.py` plays to just past that door, has the game take all of Link's health (a test-only poke), and plays the saved file again: it goes through the door and takes Zelda to the sanctuary. With the doors not read it stops at story value 1, as before.

A target that fails twice, or a boss six times, is given up, whether the check failed or the way to it: the way there and the check are one goal. One whose place the game itself marks as had is not: it is left as had (`had all the same` in the log). It is tried again once a new place has been seen, since what was in the way or missing may not be any more.

## Without the game

`simulate` plays the loop on a seed's whole placement with the logic alone, as if every place could be walked to. The walk between two of the logic's regions is taken as 3000 frames, and nothing within one. On all five seeds it wins:

| seed | places had | go-mode after |
| --- | --- | --- |
| dMEp8a7xG1 | 230 | 199 |
| DvW0e82Ayd | 213 | 184 |
| kveDjmPeMm | 218 | 189 |
| 6v1abk3dv7 | 228 | 199 |
| Rv2lBbp2Gl | 212 | 181 |

After go-mode it makes only checks in Agahnim's tower and Ganon's tower, then the two Agahnims and Ganon. Every place the spoiler log's spheres 1 and 2 list is had before go-mode. `tests/test_collect.py` checks all of this, and the choosing, go-mode and progress on their own.

## In the game

`alttp-bot run collect` plays from power-on. The opening is played as before, up to the sword and the checks near it. Then the loop takes over, and it plays the whole escape: which guard to fight, which chest to open, when to free Zelda and when to take her to the sanctuary. `tests/test_randomizer_live.py` plays it on all five seeds, and on each, Zelda reached the sanctuary. Every check it made gave what the spoiler log says, and so does what the progress file kept. A second test resets the console after a run, with nothing saved by hand, as a crash would. The next run went on in the same file, made no new one, and finished. The six took 27 minutes.

## What falls short

- **The bar of issue 35 is not met yet.** On a seed, spheres 1 and 2 are about 50 to 90 places across the light world, Death Mountain and the first dungeons. The graph can walk to 29 of them, and to the library to look at a 30th: the castle, the sewers and the sanctuary, the bonk rocks' cave west of it, which waits for the boots, the cave under the lumberjacks' tree, which waits for the boots and Agahnim's defeat, the mushroom and the thieves' hideout in the Lost Woods, which need nothing, Kakariko's twelve and the sick kid north of the tavern, who gives what he has to Link holding a bottle (issue 88): the tavern, the well, Blind's hideout and the chicken house, three of them behind walls that wait for bombs, the bottle merchant, Death Mountain's three west of the broken bridge, which wait for the glove, the lamp and, for one, the mirror (issue 66), the nine east of it and before the Tower of Hera, which wait for the hookshot or the hammer and, for some, bombs or the book, and south of the village the race game's prize, had only if it is worth it. The loop reads that defeat from the game's story value, as it does Zelda's rescue. Everything else waits on overworld travel (#28), the dungeon solver (#29) and the world content (#36). The loop takes new places as soon as the location table gives them a region.
- **Three dungeons.** The Eastern Palace, the Tower of Hera (issue 68) and the Desert Palace (issue 67) have regions in the graph. Its boss, the Armos Knights, has a region (`palace_boss`, issue 30, [bosses](bosses.md)), so its prize is worth `PRIZE_WORTH` once the logic opens it.
- **The palace's graph goes one way from its north room.** From the central room Link walks back down the cannonball hall to the entrance, and from the compass room back through the room of bones (issue 88). From the north room Link walks back through the big key door and down the stairs to the sunken floor; before hops over a pit were ruled out, he hopped off their side into one. With the lamp, the way on through the dark room reaches its pots, but from there to the main floor is the big key room's locked door; and the passage from the room of bones back east is open only while Link has not left that room since coming in by it. So the way out of the palace from there is still to save and quit. A walk is chosen by its frames, so this only makes the loop leave by the menu.
- **Small keys.** The logic counts the keys found at places. The keys guards drop are not in the logic, and the graph counts only the keys held now. A key spent on one door can leave a route the graph planned without its key, as when the bot reached a sewer door after spending the rats' key elsewhere. The loop gets past it by choosing again.
- **Worth is flat.** Places are not weighed by what they are likely to hold, apart from a dungeon's prize ([dungeons](#dungeons)).
- **Go-mode trusts the finishing dungeons.** It counts their keys as had, which is right on these settings but not with keysanity.
- **Strands are judged with keys that may be spent.** The graph plans each route with the keys Link holds now, so a way back that needs a key he will have used looks open. `last` and `WAIT` cover the escape; the full world will need keys counted as spent. A door opened for good counts as open (`Edge.unlocked`), which is how the secret room is reached after the rescue.
- **The progress file only remembers.** It does not save the game. A crash before the game's own save loses the items, though not what is known of where they are.
