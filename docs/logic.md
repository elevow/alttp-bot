# Item logic

What can be had with what Link has. For any inventory, [`itemlogic.py`](../src/alttp_bot/itemlogic.py) answers which of the game's places can be reached, by the item randomizer's own rules. Those rules are kept as data in [`graph/logic.toml`](../src/alttp_bot/graph/logic.toml), written in a small language that [`requirements.py`](../src/alttp_bot/requirements.py) reads. On five seeds, playing their placement out a round at a time gives every place in the spoiler log's playthrough in the same round as the log.

```python
from alttp_bot.itemlogic import Inventory, load_logic

logic = load_logic()
have = Inventory(["UncleSword", "KeyH2", "RescueZelda", "Lamp"])
logic.can_have("Eastern Palace - Big Key Chest", have)  # True
logic.reachable(have)  # every place that can be had
```

## The language

A requirement is a line of text:

| written | holds when |
| --- | --- |
| `Lamp` | Link has the item: a name with a capital, as the randomizer names items ([`itemids.py`](../src/alttp_bot/itemids.py)) |
| `KeyD1*3` | Link has three of it |
| `can_lift_rocks`, `has_sword(2)` | a helper holds, with a number where it takes one (here, a sword of level 2 or better) |
| `region('Mire')` | the region can be entered |
| `location('Sanctuary')` | the place can be had |
| `complete('Eastern Palace')` | the region's end can be reached: for a dungeon, its boss |
| `beat('Armos Knights')` | the boss can be beaten |
| `holds('Misery Mire Medallion', 'Ether')` | the place holds that item |
| `placed('BigKeyD7', 'Turtle Rock - Compass Chest', ...)` | the item is in one of those places |
| `count(7, 'Crystal1', ..., 'Crystal7')` | Link has at least seven of these |
| `true`, `false`, `not`, `and`, `or`, `( )` | as usual; `and` binds tighter than `or` |

The randomizer also adds events, items that exist only in its logic: `RescueZelda` from Zelda, `DefeatAgahnim` and `DefeatAgahnim2` from Agahnim, and `Triforce` from Ganon. The logic file's `[events]` names where each is.

The helpers are methods of `Inventory`, ported from the randomizer's `ItemCollection`. For example, `can_lift_dark_rocks` is the Titan's Mitt or two progressive gloves. `can_extend_magic(2)` is enough magic, counting bottles of potion, for two full bars. `has_health(12)` counts heart containers, with each piece of heart as a quarter. The logic file is checked as it is read: a rule that names a helper, region, place or boss that is not there is refused (`LogicError`).

## The logic file

The world is in 26 regions: 11 of the light world and the dark world, 12 dungeons with Agahnim's tower among them, the escape, and 2 that hold only the medallions and the two fountains' bottles. Each region has:

- `enter`: what it takes to get in;
- `complete`: for a dungeon, what it takes to reach its boss, which is when its prize is had;
- `boss`: which boss is at the end, whose rule is under `[bosses]`;
- `[regions.locations]`: for each place, what it takes beyond getting in.

There are 232 places. They are the 216 of the [location table](locations.md), plus the 10 dungeon prizes, the 2 fountain bottles, Zelda, both Agahnim fights and Ganon.

**Where things are.** A few rules ask where things are, not what Link has. Misery Mire and Turtle Rock open with whichever medallion the seed chose. Some dungeon rules need one key fewer if a particular chest holds the big key. So the answer also takes a `placement`: what is known to be where. In play, that is only what has been found. A rule that asks about a place not yet known is answered no. That is the careful answer, since those rules only ask so as to need less.

**The settings.** The randomizer's rules depend on the seed's settings. The file holds the rules for the settings of the seeds the bot plays, which are listed under `[settings]`:

- No Glitches logic, Standard mode;
- assured weapons: Link starts with a sword;
- a Ganon goal with 7 crystals for the tower and 7 for Ganon;
- basic item placement.

These settings set some numbers in the rules: how many enemies count as most of them, the 12 hearts the late dungeons ask for, and no rupee bow. They also set some choices, such as whether a dungeon's boss can be revived. Seeds with other settings need the file made again.

## Where it comes from

The rules are the randomizer's own, from [sporchia/alttp_vt_randomizer](https://github.com/sporchia/alttp_vt_randomizer): its `app/Region/Standard` regions, `app/Boss.php`, `app/Support/ItemCollection.php` and `app/World.php`. The randomizer is under the MIT licence, which allows this with its notice kept, and the notice is at the head of the logic file.

The file was made by a one-off script, not kept in this repository. The script read the randomizer's PHP into a syntax tree, folded in the settings above, and wrote each closure out in the language above. That covered local closures shared by several places, Ganon's Tower's top, middle and bottom, sums of items, and `if ... return` turned into `or`. Three things were done by hand:

- Ganon's rule, which the randomizer builds in code;
- the Pyramid Fairy's sword and bow upgrades, which are left out: they are not item locations, and no spoiler log lists them;
- each prize, set to the region's `complete`.

## How it was checked

A spoiler log's playthrough lists the places a seed is won through, in spheres. Sphere 1 is everything that can be had at the start. Sphere 2 is everything that can be had with what sphere 1 gave, and so on. `spheres(logic, placement, start, places)` plays a placement out the same way, and `read_seed` reads what it needs from a spoiler log:

- the placement;
- what Link starts with: the sword listed under the playthrough's sphere 0, and the three heart containers the playthrough leaves out;
- the playthrough's spheres.

The randomizer's playthrough also picks up small keys and Zelda as it goes, but does not list them. A round that found only those does not move its numbering on. `spheres` does the same (`unlisted`).

`tests/test_itemlogic.py` sets the result beside the playthrough for each seed in the seeds folder that has its log beside it, as a `.json` from alttpr.com or a `.txt` holding the log alone. On five seeds, all 284 listed places are had in the sphere the log gives. Without seeds the test is skipped.

Getting there showed two things about how the randomizer counts:

- Within a round, a place whose rule asks for another place (`location(...)`, `complete(...)`) counts that place as reachable in the same round. So Zelda is had in the same round as the sanctuary, not the round after.
- A round of only keys and Zelda shares its number with the round after it. Before `unlisted`, one seed matched only up to sphere 6, and another matched none at all past its first sphere.

## What falls short

- **Only these settings.** Open mode, inverted, other goals, other crystal counts, keysanity and glitched logic all have rules of their own. The script that made the file is not kept, so other settings need it written again.
- **Regions, not rooms.** The logic says what can be had, not how to get there. Getting there is the [world graph](world.md)'s job, and the graph still covers only the castle and the way to the sanctuary. Extending it across the light world, the dark world and the dungeons is not done here.
- **Small keys are counted, not placed.** A rule like `KeyD7*3` counts keys Link has. In the game, a key is spent on a door, and which door it opens matters.
- **The fountains.** The two fountain bottles count as reachable from the start, as the randomizer has them. The bot has nothing to do with them yet.
- **Nothing reads the game yet.** An `Inventory` is made from item names. Nothing yet builds one from the bot's finds or from the save data.
