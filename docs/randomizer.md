# Randomizer seeds

The bot's end goal is the item randomizer, where what is in each chest and what each person gives is shuffled. This page is about running the bot on a randomized ROM: which seeds are supported, how to give one to the bot, and what a seed changes that the bot has to know.

## The supported settings

The first supported settings are alttpr.com's **Beginner** preset. Its file names say what it is: `alttpr - NoGlitches-standard-ganon_<hash>.sfc`, which is no glitches needed, standard mode (the game starts with the rescue of Zelda, as the unrandomized game does), and defeating Ganon as the goal. On these seeds Link starts with a sword, so his uncle gives something else.

A seed is made on alttpr.com from the Japanese v1.0 ROM, the one the bot already needs. The site patches it in the browser. Seeds are game data like the ROM, so they are never committed: the `rom/` folder is git-ignored.

## The seeds it was checked on

| hash | settings |
| --- | --- |
| `DvW0e82Ayd` | Beginner |
| `dMEp8a7xG1` | Beginner |
| `kveDjmPeMm` | Beginner |

The hash is the seed's name on alttpr.com, and the end of its file name. Each seed's spoiler log is kept beside it, as `<the seed's name>.json`, from `https://alttpr.com/hash/<hash>`, or as `<the seed's name>.txt` holding the log alone: with it, what the bot finds at each place is set beside what the log says is there (see [item locations](locations.md)), and the [item logic](logic.md) is checked against its playthrough. Put the files in the seeds folder, `rom/` unless `config.toml` says otherwise under `[rom] seeds`, and `tests/test_randomizer_live.py` plays the escape on each with `pytest --emulator --journeys`. With no seeds there, the test is skipped.

## Playing a seed

Every command takes `--rom`, which plays that ROM in place of the one in the config file:

```sh
uv run alttp-bot --rom "rom/alttpr - NoGlitches-standard-ganon_DvW0e82Ayd.sfc" verify-rom
uv run alttp-bot --rom "rom/alttpr - NoGlitches-standard-ganon_DvW0e82Ayd.sfc" run escape
uv run alttp-bot --rom "rom/alttpr - NoGlitches-standard-ganon_DvW0e82Ayd.sfc" memory verify
```

- **The ROM is checked.** `verify-rom` accepts a seed as well as the unrandomized game: a seed is twice the size and its internal title is `VT` and its hash.
- **BizHawk is given the right ROM.** A BizHawk left waiting may have another ROM loaded. On connecting, the bot compares the hash BizHawk reports with the ROM asked for, and if they differ has BizHawk load it, through the bridge's `open_rom` command. The bridge script keeps running across it.
- **Tables are read from the ROM played.** The tile tables, entrances and sword hitboxes are read from the ROM in use. On the seeds checked, six bytes of the overworld block table differ, for tiles the randomizer adds.
- **Savestates belong to a ROM.** A savestate made on one ROM is no good on another, so a seed keeps its own under `states/seeds/<first 12 of its SHA-1>/`.
- **A replay knows its ROM.** A replay from power-on records the ROM it was made on, and playing it back on another stops with a message naming the right one.

## What a seed changes that the bot has to know

**Rules, read from the ROM.** The randomizer changes a few of the game's own checks so that every seed can be finished whatever is found where. `romrules.py` reads them from the ROM's code rather than assuming them for one kind of ROM or another, and the world graph is loaded under them: `load_graph(rules=...)` drops any need a rule meets. So far there is one:

| rule | the game | a seed |
| --- | --- | --- |
| `mantle_moves_without_lamp` | the shelf behind the throne moves only if Link has the lamp: `LDA.l $7EF34A : BEQ` at $1AFC55 | six NOPs in its place |

Code at that place that is neither is refused, not guessed at.

**What a check gives is read, never assumed.** The opening, the castle and the escape already read from the game what each chest and person gave. Three changes came from the seeds:

- **No check is passed by.** The opening used to stop as soon as Link had a sword. On a seed he starts with one, and the chest past his uncle was never opened. Now, once what is looked for is found, the checks left that can be reached are made too, so the house chest, the uncle and the chest past him are all made on every ROM.
- **Every chest on the way is opened.** In the unrandomized game the castle's chests hold nothing the escape needs, so they waited. On seed `DvW0e82Ayd` the key to the sewers' first locked door was in the chest on the castle's first floor down, and once Link was down in the sewers the bot had no way back to it. A whole run now opens every chest on the way down and out, and the escape also tries the castle chests passed on the way.
- **A person may answer without a word.** On a seed the uncle hands his item over in a short scene with no text box. Talking counted only text as an answer, so the bot said he had nothing to say and went on without what he gave. A scene after A now counts as an answer.

**One file.** A seed's file select screen shows one file at a time, with what it holds and the seed's code, and the cursor goes only between that file and "delete file". So a seed has room for one new game. If its file is in use, the bot stops at once and says so, rather than erasing it: delete it on the file select screen to make room. The live test empties the seed's save data before playing and puts it back afterwards. (An early version of the test put back the unrandomized ROM's save data instead, which left a file in each seed and made the next run stop at the file select screen.)

**Dark rooms need nothing.** The bot crosses dark rooms by the map in memory, which the dark does not hide. The edges through the sewers no longer ask for the lamp, which the unrandomized game never needed there either. On a seed the lamp may be anywhere.

## The memory map on a seed

`alttp-bot --rom <seed> memory verify` plays a new game on the seed for its own `links_house` savestate and runs the checks from Link's house: 72 of 72 passed on each seed, covering 40 map entries, against 136 of 136 and 68 entries on the unrandomized game. Left out on a seed:

- **What the unrandomized game holds:** an empty inventory at the start (a Beginner seed starts with a sword), and the lamp in the house chest with its text box and the item menu after.
- **The checks from checkpoints.** Those start from savestates that the recorded routes make, and the routes are button presses recorded on the unrandomized game. On a seed, whose text runs faster, they go astray.

No map address read differently on a seed.

## How it was checked

From power-on, `alttp-bot --rom <seed> run escape`, one run on each seed:

| seed | reached the sanctuary | time | deaths | hearts lost |
| --- | --- | --- | --- | --- |
| `DvW0e82Ayd` | yes | 8:51 | 1 | 6.50 |
| `dMEp8a7xG1` | yes | 7:30 | 0 | 1.00 |
| `kveDjmPeMm` | yes | 16:19 | 5 | 19.25 |

`pytest --emulator --journeys tests/test_randomizer_live.py` passed on all three as well (14 minutes), and each seed's save data was the same after as before. The run on `kveDjmPeMm` was a hard one: five deaths, the most a run allows, against two in an earlier run on the same seed. The fights are the unrandomized game's, so this is the escape's luck with the castle's soldiers rather than anything of the seed's.

## What falls short

- **One preset.** Only Beginner has been tried. Other presets change more: an uncle who gives no weapon, keys anywhere in the world, open mode with no rescue at the start.
- **The opening looks for a sword.** On these seeds Link starts with one. A seed where the sword is somewhere else would need the search to look for any weapon.
- **One run a seed.** The escape's bar on the unrandomized game is 8 of 10. On the seeds it is one run each so far.
- **Quality-of-life changes are taken as they come.** Faster text and the like have not got in the bot's way so far, since it reads the screen it is on rather than counting frames. The item menu on a seed has not been tried.
- **The sewers' secret room is passed by.** In the sewer room with the rats and keese (room 0011, below the stairs to the sanctuary), a wall can be bombed, or run through with the boots, into a side room with three chests. The bot can put a bomb down, but the world graph has no way to say "bomb this wall first", and it cannot dash with the boots yet. On a seed Link may have bombs or boots by then, so those three checks are missed. Issue #39 is for them.
- **Replays from before** this change carry no ROM, and are taken to be from the configured one.
