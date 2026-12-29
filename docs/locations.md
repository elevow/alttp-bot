# Item locations

Every place an item can be in the game, as data: [`graph/locations.toml`](../src/alttp_bot/graph/locations.toml), read by [`locations.py`](../src/alttp_bot/locations.py). The places are the item randomizer's locations, by the names its spoiler logs use, so what the bot finds can be set beside a seed's log.

## What is in the table

There are 216 places: 153 chests and 11 big chests, 19 items standing on the ground, 14 people, 10 bosses' heart containers, 3 places Link runs into with the boots, 2 places to dig, 2 tablets, the master sword's pedestal, and the chest game. The dungeons' prizes (pendants and crystals) are not item locations and are left out, as are the shops.

Each place has:

| field | what it is |
| --- | --- |
| `name` | the randomizer's name, as in a spoiler log |
| `area` | the heading it is under in the log: Light World, Hyrule Castle, Eastern Palace, ... |
| `kind` | how it is had: `chest`, `big_chest`, `npc`, `standing`, `boss`, `dash`, `dig`, `tablet`, `pedestal`, `game` |
| `region` | the [world graph](world.md) region it is in, where the graph has one: so far the eleven between Link's house and the sanctuary, the sewer's secret room among them, the bonk rocks' cave west of the sanctuary, the cave under the lumberjacks' tree, the mushroom's patch and the top of the thieves' hideout in the Lost Woods, and the tavern's back room, the well, Blind's hideout, the chicken house and the bottle merchant in Kakariko, and south of it the library and the race game's finish |
| `room` | the dungeon or house room it is in |
| `chest` | for a chest, its slot in the room |
| `screen` | the overworld screen it is on |
| `person` | for someone to talk to where others are about, their sprite's kind: the bottle merchant (`0x75`) among Kakariko's townsfolk |
| `faces` | for someone who answers from one side only, the way Link faces to talk to them: `up`, `down`, `left` or `right`. The man in the cave on the lake's south shore answers only from below |
| `stands` | where that person stands, as the ROM's list of the area's people has it. Out of doors, people are put in the game only once the screen comes near them, so Link walks toward it until they are in sight (`goals.Meet`). For a standing item, where it lies (`goals.Spot`) |
| `price` | the rupees it costs: the collect loop opens it only when Link holds that many |
| `flag` | what in the save data marks it as had |
| `address` | where a seed's ROM holds the id of its item |

**The flag.** Once a place is had, the game marks it in the save data, which it keeps in memory from `$7EF000`. `Location.collected(emulator)` reads it. There are four kinds:

- `["room", room, mask]`: a bit of the room's word at `$7EF000 + 2 × room` (`ROOM_FLAGS`). A chest's bit is its slot's: bit 4 for chest 0, up to bit 9 for chest 5. A key or heart piece is `0x400`, a boss's heart `0x800`.
- `["overworld", screen]`: bit `0x40` of the screen's byte at `$7EF280 + screen` (`OVERWORLD_FLAGS`).
- `["npc", mask]`: a bit of the word at `$7EF410` (`NPC_FLAGS`), for the people and tablets that hand over one thing.
- `["save", address, mask]`: a bit of one byte of the save data, for the four that have one of their own. The uncle's is bit 0 of `$7EF3C6`.

**The chest slot.** The game numbers a room's chests in the order its chest table lists them: the table at `$01E96C` in the ROM has three bytes for each of 168 chests, the room (with the top bit set for a big chest) and the item. Opening a room's third chest gives the item of the third entry for that room. So a chest's slot is its place among its room's entries, and its flag is that slot's bit. The two agree for all 164 chests.

**The address.** For a chest it is the item byte of its entry in the chest table. For the rest it is wherever the randomizer writes the item: in the code that hands it over, or in a table of its own. The bot never reads it in play: what a place holds is found out by having it. `item_in_rom` reads it, for checking the table against spoiler logs.

## How each kind is had

`HOW` in `locations.py` maps each kind to the bot's primitives, and `Location.check()` gives the [check](opening.md) for a place the bot can have already:

| kind | how | the bot can |
| --- | --- | --- |
| `chest`, `big_chest` | open it, a big one with the dungeon's big key: `Check(region, chest=slot)`, with `open_chest` | yes |
| `npc` | talk to whoever is there: `Check(region)`, with `talk_to`; or to one `person`, walked toward where they `stand`; or `escort` them home to another region, with `escort`, as the old man of Death Mountain | yes |
| `boss` | beat the boss and pick up the heart it leaves | the Armos Knights, Moldorm and the Lanmolas ([bosses](bosses.md)) |
| `standing` | walk onto it: `Check(region, pick=True)`, with `pick_up` | yes |
| `dash` | run into it with the boots, standing at `stands` and facing `faces`: `Check(region, dash=True)`, with `knock_down` | the Desert Palace's; the Library's is not in yet |
| `dig` | dig with the shovel, standing at `stands` and facing `faces` | yes |
| `tablet` | read it with the book and a raised sword, standing at `stands` and facing `faces`: `Check(region, read=True)`, with `read_tablet` | Ether Tablet; Bombos Tablet has no region yet |
| `pedestal` | pull the sword with the three pendants | not yet |
| `game` | play the chest game and win | not yet |

`at(locations, check)` goes the other way, from a check to its place. The checks the opening and the castle make are the randomizer's Link's House, Link's Uncle, Secret Passage, Hyrule Castle's Map Chest, Boomerang Chest and Zelda's Cell, Sewers - Dark Cross, and the Sanctuary. The castle's fights, the talk with Zelda and the sanctuary's scene are checks with no item location: on these settings no key that a guard drops is shuffled.

## Which item was received

What Link has after a check, against what he had before ([`changes`](interact.md)), says what kind of thing a check gave, but not always which: five rupees can come in as one rupee and then four, a small key just adds a key, and a progressive glove looks like any glove. The game says exactly. As Link is handed an item, `$7E02D8` is set to its id and the item is held up over his head by an ancilla of its own (`0x22`). `Noting` reads the id as the item goes up, once for each item held up, into `Find.items`. A heart piece on the unrandomized game is not held up, only told of in a text box, so when nothing was held up and the count of heart pieces changed, the find is named a piece of heart (id 0x17). Both are kept: the difference is what the bot plans with, the id is what it compares.

The ids are the game's own, with the names the randomizer gives them, in [`itemids.py`](../src/alttp_bot/itemids.py): 164 of them. A progressive item is handed over as the next of its kind: the ROM and the log say `ProgressiveGlove`, and the game hands over `PowerGlove`. `ids_of` gives every id a log's item may come in as.

## Checked against spoiler logs

A seed's spoiler log is had from alttpr.com: `https://alttpr.com/hash/<hash>` gives the seed's details as JSON, with the log under `spoiler`, for a seed made with spoilers on. Keep it beside the seed, with the same name and `.json` in place of `.sfc`; a log saved alone, as the randomizer's page downloads it, goes beside it as `.txt`. Like the seeds, it is never committed. `read_spoiler` reads it.

**The table, against the ROMs.** [`tests/test_locations.py`](../tests/test_locations.py) checks, for each seed in the seeds folder with its log beside it, that the seed's ROM holds what the log says at each of the 216 places, and that the log has no place the table has not. All 216 agree on each of the three seeds. It also checks each chest's room and slot against the seed's chest table. Without seeds those tests are skipped: the rest check the table's shape, that its regions are in the world graph, that the bot's checks are the places they should be, and the flags.

**The bot, against the logs.** After each run on a seed with its log beside it, `alttp-bot --rom <seed> run escape` sets each place the bot checked beside the log, and [`tests/test_randomizer_live.py`](../tests/test_randomizer_live.py) requires every one to agree. A boss gives two things in one check, what it leaves and the dungeon's prize, and the log has them as two places, so each is set beside its own. The game hands over every crystal as the same `Crystal`, so which of the seven it was is not checked:

| seed | places checked | the same as the log |
| --- | --- | --- |
| `DvW0e82Ayd` | 7 | 7 |
| `dMEp8a7xG1` | 7 | 7 |
| `kveDjmPeMm` | 7 | 7 |

The seven are Link's House, Link's Uncle, Secret Passage, the castle's Map Chest, Boomerang Chest and Zelda's Cell, and Sewers - Dark Cross: every place an escape passes but the sanctuary's chest. They had potions, rupees, gloves, a mirror, a moon pearl, a shovel, bombs, arrows, a piece of heart, keys, and on one seed the Master Sword, from a progressive sword in the house. The live test passed on all three, and requires at least seven places, every one the same as the log.

Two things came from setting the bot beside the logs. A progressive item is handed over as the tier Link gets, so `ProgressiveGlove` in the log came in as `PowerGlove`: `ids_of` takes both. And on two seeds the Dark Cross chest was passed by. The escape went down to fight the rats before it, and the graph's way through the sewers goes one way only, so it could not come back: the escape's checks are now listed in the order Link passes them (see [the castle](castle.md)).

## How the table was made

It was put together from three sources, and is kept as data rather than made again each time:

- the randomizer's own list of locations, which gives each name, kind and address (`app/Region/Standard` of [sporchia/alttp_vt_randomizer](https://github.com/sporchia/alttp_vt_randomizer), MIT), and its list of items for the ids (`app/Item.php`);
- the chest table of a seed's ROM, for each chest's room and slot. It is the unrandomized game's, but for four chests the randomizer moves into the two fairy caves;
- the flags an [Archipelago](https://github.com/ArchipelagoMW/Archipelago) client reads to see what has been collected (`worlds/alttp/Client.py`), for every flag. Archipelago names a few places differently: Zelda's Cell is "Zelda's Chest", Ganon's Tower is "Ganons Tower", the Hammer Pegs are "Peg Cave", and so on.

## What falls short

- **Coordinates.** A chest is found by its slot: the bot reads where the room's chests are when it is in the room. The rest have a room or a screen but no position yet. Those will be needed when the bot learns to have them.
- **Most kinds cannot be had yet.** Only chests, people, items standing on the ground, what is dug up, the Ether Tablet and one boss. And only the 68 places the world graph reaches have a region. The library's is one, but it is had with a run into the shelf, so it is only looked at (`SIGHTS` in [the collect loop](collect.md)).
- **A room's word is saved as Link leaves.** For an item standing in a room, the bit is set only then. So `collected` also reads what has been taken in the room Link is in (`$7E0403`, which is the same bits shifted down by four), or was last in.
- **The prizes.** The dungeons' pendants and crystals are in the logs but not in the table: they are what beating a dungeon gives, and the randomizer keeps them elsewhere.
- **One preset.** The table is the Beginner preset's: standard mode, dungeon items in their dungeons, no key drops or pots shuffled. Other settings add places.
