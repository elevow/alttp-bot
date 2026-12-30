# The memory map

The bot plays by reading the game's memory. [`memory_map.py`](../src/alttp_bot/memory_map.py) is the one place that says where things are: every address the bot reads has a named entry there, and no other module may hold an address. A test enforces that.

## Using an entry

```python
from alttp_bot import memory_map as mm

health = mm.HEALTH.read(emulator)  # one value
x, y = mm.read_values(emulator, mm.LINK_X, mm.LINK_Y)  # several, in one round trip

flags = mm.ROOM_FLAGS.at(0x104).read(emulator)  # one value of a table
opened = flags & mm.chest_bit(0) != 0

ranges = [mm.MODE.range, mm.ROOM.range]  # for step_and_read
mode = mm.MODE.decode(data[0])
```

Most code should not read entries one by one. It should take a [`GameState`](gamestate.md), which reads everything it needs in one batch. For other batches, `plan_ranges(entries)` joins nearby entries into a few blocks and a `MemoryView` looks entries up in what was read.

An entry has a name, an address, a size in bytes, a meaning, and the name the disassembly gives it. Values are plain numbers, read little-endian as the console stores them. A table, such as the inventory or the per-room flags, is one entry with a `count`; `at(index)` gives one of its values and `read_all` gives them all.

The module also names the values that code compares against, such as `MODE_OVERWORLD`, `FACING_DOWN` and `NO_DUNGEON`, and the bits inside flag words, through `chest_bit`, `dungeon_bit` and the `ROOM_FLAG_` and `PENDANT_` constants.

## Where the entries come from

Each entry cites the [public disassembly](https://github.com/spannerisms/jpdasm) of the Japan 1.0 ROM, which is the revision this project targets. Its files `symbols_wram.asm` and `symbols_sram.asm` name and describe work RAM and the save data. The "Disassembly name" column below is the name to search for in those files.

The module also names three blocks of memory that are read whole, for the [tile grid](tiles.md): `UPPER_TILES` and `LOWER_TILES`, the two layers of an indoor room, and `OVERWORLD_MAP`, the overworld area Link is in. It names four tables in the ROM file as well, which are read from your own copy of the ROM and are the only things the bot reads from it: `ROM_BLOCK_TILES` and `ROM_TILE_TYPES` for the overworld's tiles, and `ROM_ENTRANCE_AREAS` and `ROM_ENTRANCE_BLOCKS` for [where its doorways are](transitions.md#doorways-outdoors). `ROOM_TORCHES` is the game's list of every room's torches, read whole for the [room objects](rooms.md).

A citation is not proof, so each entry is also marked verified or not. Verified means the check described next saw the entry hold the documented value on the real game. Unverified entries are transcribed from the disassembly and have not been confirmed here yet, mostly because no savestate reaches a moment where they change. Treat them with suspicion, and add a check when a savestate that exercises one exists.

## Checking the map against the game

```sh
uv run alttp-bot memory verify
```

This loads the `links_house` [savestate](scenarios.md) and plays a few known inputs, checking entries as it goes:

- **At the start:** game mode, room number, three hearts of health, an empty inventory, and Link's position lying inside the room his room number names.
- **Walking each way:** the facing value, the controller bits, and that the right coordinate moves in the right direction while the other stays put.
- **Opening the chest:** the room's chest bit, the same bit in the saved room flags, the lamp arriving in the inventory, and the text box mode.
- **Walking out of the door:** overworld mode, the screen number, and Link's position lying inside that screen.

It prints every check and exits with an error if any fails. The same checks run in the test suite under `pytest --emulator --reference`, which also fails if an entry is marked verified without a check, or checked without being marked.

`alttp-bot memory list` prints the map. With `--markdown` it prints the table below; a test fails if this page falls out of step with the code.

## The entries

| Name | Address | Bytes | Meaning | Disassembly name | Verified |
|---|---|---|---|---|---|
| `mode` | `$7E0010` | 1 | Main game mode. See the MODE_ values | `MODE` | yes |
| `submode` | `$7E0011` | 1 | Step within the main mode; 0 is normal play | `SUBMODE` | yes |
| `frame_counter` | `$7E001A` | 1 | Goes up by one every frame the game does not lag | `FRAME` | yes |
| `indoors` | `$7E001B` | 1 | 1 indoors, 0 on the overworld | `INDOORS` | yes |
| `link_y` | `$7E0020` | 2 | Link's Y in the world, in pixels | `POSY` | yes |
| `link_x` | `$7E0022` | 2 | Link's X in the world, in pixels | `POSX` | yes |
| `link_z` | `$7E0024` | 2 | Link's height off the ground; FFFF when on it | `POSZ` | yes |
| `facing` | `$7E002F` | 1 | The way Link faces. See the FACING_ values | `LDIR` | yes |
| `sword_step` | `$7E003C` | 1 | 0 no swing; 1 to 8 the steps of a swing; 9 sword held out; 90 during a spin attack | `BFLAG` | yes |
| `sword_offset_y` | `$7E0044` | 1 | Where the sword is, down from Link; 80 for none | `OAMOFFAY` | yes |
| `sword_offset_x` | `$7E0045` | 1 | Where the sword is, right of Link; 80 for none | `OAMOFFAX` | yes |
| `hurt_timer` | `$7E0046` | 1 | Counts down while Link reels from damage | `INPAIN` | no |
| `recoil` | `$7E004D` | 1 | 0 none; 1 knocked back, hurt, or entering or leaving water; 2 hopping a ledge | `JUMPING` | yes |
| `cloaked` | `$7E0055` | 1 | Not 0 while Link wears the magic cape | `CAPEFLAG` | no |
| `stair_drag` | `$7E0057` | 1 | Not 0 while stairs inside a room slow Link down | `STAIRDRAG` | no |
| `pit_fall` | `$7E005B` | 1 | 0 none; 1 at the edge of a pit; 2 or 3 falling into it | `SLIP` | no |
| `link_state` | `$7E005D` | 1 | Which of Link's state handlers is running; 0 is standing or walking. See LINK_ values | `LINKDO` | yes |
| `link_speed` | `$7E005E` | 1 | Which of the game's walking speeds Link has. See the SPEED_ values | `SPEED` | no |
| `spin_charge` | `$7E0079` | 1 | Counts up while the sword is held out; a spin attack is ready at 30 hex | `SPINTIME` | yes |
| `overworld_screen` | `$7E008A` | 2 | Overworld screen number. Bit 6 means Dark World. Only current while outdoors | `OWSCR` | yes |
| `room` | `$7E00A0` | 2 | Indoor room number. Only current while indoors | `ROOM` | yes |
| `previous_room` | `$7E00A2` | 2 | The room Link was in before | `PREVROOM` | no |
| `floor` | `$7E00A4` | 1 | Dungeon floor: 0 is the first floor, negative is a basement | `FLOOR` | yes |
| `game_over_cursor` | `$7E00B0` | 1 | On the game over menu: the line the cursor is on. 0 is save and continue, 1 is save and quit, which goes back to the title screen | `SUBSUB` | no |
| `files_in_use` | `$7E00BF` | 3 x 2 | On the file select screen: not zero for each of the three files that holds a game | `TMPTRAL` | no |
| `file_cursor` | `$7E00C8` | 1 | On the file select screen: the line the cursor is on. 0 to 2 are the files, 3 is copy and 4 is erase | `TMPTRDL` | no |
| `camera_x` | `$7E00E2` | 2 | World X of the left edge of the picture | `BG2H` | yes |
| `camera_y` | `$7E00E8` | 2 | World Y of the top edge of the picture | `BG2V` | yes |
| `link_layer` | `$7E00EE` | 1 | The layer Link is on: 0 upper, 1 lower, 2 jumping, 3 lower spiral stairs | `LAYER` | no |
| `joypad_held` | `$7E00F0` | 1 | Buttons held: B 80, Y 40, Select 20, Start 10, Up 08, Down 04, Left 02, Right 01 | `JOY1AALL` | yes |
| `joypad_held_2` | `$7E00F2` | 1 | Buttons held: A 80, X 40, L 20, R 10 | `JOY1BALL` | yes |
| `menu_step` | `$7E0200` | 1 | How far a menu has got; 4 while the item menu is open and takes input | `INTSUB` | yes |
| `menu_cursor` | `$7E0202` | 1 | The item the menu's cursor is on: 1 to 20 in inventory order, 0 for none | `YSEL` | yes |
| `sprite_shows` | `$7E0230` | 16 x 1 | On a randomizer seed only: the item each sprite that stands for one (a heart piece's, mostly) is drawn as, by its item id (itemids.py). The randomizer's own SpriteID table, set the first time the sprite is on screen. Seen on the real game to hold what the seed placed there | `-` | no |
| `received_item` | `$7E02D8` | 1 | The item Link was last handed, from a chest, a person or the ground, by its item id (itemids.py). Set as it is handed over and left there after | `-` | no |
| `bunny` | `$7E02E0` | 1 | 1 while Link is a bunny | `BUNNY` | no |
| `cutscene` | `$7E02E4` | 1 | Not 0 while a cutscene holds Link still | `CUTSCENE` | yes |
| `equipped` | `$7E0303` | 1 | The item Y uses, by the game's own number | `CURY` | yes |
| `a_action` | `$7E0308` | 1 | What A has Link doing; bit 80 while he carries something | `ACTA` | no |
| `invincible_timer` | `$7E031F` | 1 | Counts down while Link blinks and cannot be hurt | `IFRAMES` | no |
| `wading` | `$7E0351` | 1 | Not 0 while Link's feet are in water or grass | `FEETS` | no |
| `dashing` | `$7E0372` | 1 | Not 0 while Link is dashing | `DASHING` | no |
| `damage_queued` | `$7E0373` | 1 | Damage the game will take from Link on its next frame | `HURTME` | no |
| `room_doors_opened` | `$7E0401` | 1 | Doors opened in this room, door 0 in bit 7 | `UNLOCKED` | no |
| `room_items_taken` | `$7E0403` | 1 | Things taken in this room: chests 0 to 4 in bits 0 to 4, keys and boss in bits 5 to 7 | `TAKEN` | yes |
| `dungeon` | `$7E040C` | 1 | Dungeon number, always even, or FF when not in a dungeon. See the DUNGEON_ values | `DUNGEON` | yes |
| `object_count` | `$7E042C` | 2 | Twice the number of pots, blocks and torches in this room | `MANIPINDEX` | yes |
| `torches_lit` | `$7E045A` | 1 | How many torches are lit in the room | `LIGHT` | no |
| `door_count` | `$7E0460` | 2 | Twice the number of doors in this room, as the room is loaded. Used for other things after | `DOORX` | yes |
| `chest_count` | `$7E0496` | 2 | Twice the number of chests in this room | `CHESTX` | yes |
| `torch_timers` | `$7E04F0` | 16 x 1 | Not 0 while a torch Link lit is burning | `TORCHTM0` | no |
| `object_values` | `$7E0500` | 16 x 2 | What each pot or block is: 1111 a pot, 0 to 5 a push block and what it is doing | `MANIPTYPE` | yes |
| `object_tilemaps` | `$7E0540` | 16 x 2 | Where each pot, block or torch is, as for doors | `MANIPTMAPX` | yes |
| `doors_open` | `$7E068C` | 2 | Doors that are open now, door 0 in the top bit. Plain doorways need no bit here | `OPENED` | no |
| `chest_tilemaps` | `$7E06E0` | 6 x 2 | Where each chest is, as for doors; the top bit marks a big chest | `CHAT0` | yes |
| `area_top` | `$7E0708` | 2 | World Y of the top of the overworld area Link is in | `OWBGSY` | yes |
| `area_y_mask` | `$7E070A` | 2 | Mask for a Y within the area: 1F0 for a 512-pixel area, 3F0 for a 1024-pixel one | `OWBGSYO` | yes |
| `area_left` | `$7E070C` | 2 | World X of the left of the area, in 8-pixel tiles | `OWBGSX` | yes |
| `area_x_mask` | `$7E070E` | 2 | Mask for an X within the area, in tiles: 3E for a 512-pixel area, 7E for a 1024-pixel one | `OWBGSXO` | yes |
| `ancilla_y_low` | `$7E0BFA` | 10 x 1 | Low byte of each ancilla's Y | `ANC0YL` | yes |
| `ancilla_x_low` | `$7E0C04` | 10 x 1 | Low byte of each ancilla's X | `ANC0XL` | yes |
| `ancilla_y_high` | `$7E0C0E` | 10 x 1 | High byte of each ancilla's Y | `ANC0YH` | yes |
| `ancilla_x_high` | `$7E0C18` | 10 x 1 | High byte of each ancilla's X | `ANC0XH` | yes |
| `ancilla_kind` | `$7E0C4A` | 10 x 1 | What each ancilla is; 0 for an empty slot | `ANC0ID` | yes |
| `sprite_y_low` | `$7E0D00` | 16 x 1 | Low byte of each sprite's Y | `SPR0YL` | yes |
| `sprite_x_low` | `$7E0D10` | 16 x 1 | Low byte of each sprite's X | `SPR0XL` | yes |
| `sprite_y_high` | `$7E0D20` | 16 x 1 | High byte of each sprite's Y | `SPR0YH` | yes |
| `sprite_x_high` | `$7E0D30` | 16 x 1 | High byte of each sprite's X | `SPR0XH` | yes |
| `sprite_speed_y` | `$7E0D40` | 16 x 1 | Each sprite's speed down, signed, in 16ths of a pixel | `SPR0VY` | yes |
| `sprite_speed_x` | `$7E0D50` | 16 x 1 | Each sprite's speed right, signed, in 16ths of a pixel | `SPR0VX` | yes |
| `sprite_step` | `$7E0D80` | 16 x 1 | Which step of its own routine each sprite is on; what a number means differs by kind | `SPR0AI` | yes |
| `sprite_angle_low` | `$7E0D90` | 16 x 1 | For a fire bar, the low byte of how far round it is | `SPR0MISCA` | no |
| `sprite_angle_high` | `$7E0DA0` | 16 x 1 | For a fire bar, the high bit of how far round it is: 512 to a turn, 256 straight up | `SPR0MISCB` | no |
| `sprite_probe` | `$7E0DB0` | 16 x 1 | For a guard's sprite, not 0 if it is a probe the guard sent out to look for Link | `SPR0MISCC` | yes |
| `sprite_pose` | `$7E0DC0` | 16 x 1 | Which of its drawings each sprite shows; for a guard, 0 to 3 face down, 4 to 6 left, 7 to 10 up and 11 to 13 right | `SPR0ANIM` | yes |
| `sprite_state` | `$7E0DD0` | 16 x 1 | What each slot is doing. See the SPRITE_ values | `SPR0STATE` | yes |
| `sprite_facing` | `$7E0DE0` | 16 x 1 | For a guard, an archer or a trooper, the way it faces: 0 right, 1 left, 2 down, 3 up | `SPR0MISCD` | yes |
| `sprite_timer` | `$7E0DF0` | 16 x 1 | Counts down to the end of the step each sprite is on | `SPR0TIMERA` | yes |
| `sprite_kind` | `$7E0E20` | 16 x 1 | What each sprite is | `SPR0ID` | yes |
| `sprite_harmless` | `$7E0E40` | 16 x 1 | Properties of each sprite; while the 0x80 bit is set its touch does no harm, as a deadrock's that a hit has turned to stone | `-` | no |
| `sprite_health` | `$7E0E50` | 16 x 1 | Each sprite's health | `SPR0HP` | yes |
| `sprite_guard` | `$7E0E60` | 16 x 1 | Properties of each sprite; while the 0x40 bit is set nothing hurts it, as a shut-eyed eyegore | `SPR0PROPA` | no |
| `sprite_recoil` | `$7E0EA0` | 16 x 1 | Counts down while each sprite is knocked back | `SPR0KNBTM` | yes |
| `sprite_damage_timer` | `$7E0EF0` | 16 x 1 | Counts down after each sprite is hit | `SPR0DMGTM` | yes |
| `sprite_layer` | `$7E0F20` | 16 x 1 | The layer each sprite is on | `SPR0LAYER` | no |
| `sprite_collision` | `$7E0F60` | 16 x 1 | Collision settings; the low five bits pick the sprite's hitbox shape | `SPR0COLPROP` | yes |
| `sprite_z` | `$7E0F70` | 16 x 1 | Each sprite's height off the ground; 80 or more is out of reach | `SPR0Z` | no |
| `world` | `$7E0FFF` | 1 | 0 in the Light World, 1 in the Dark World | `WORLDFLAG` | no |
| `door_types` | `$7E1980` | 16 x 2 | Each door's type in the low byte. See DOORTYPE in the disassembly's values.asm | `DOOR0ATYPE` | yes |
| `door_tilemaps` | `$7E19A0` | 16 x 2 | Where each door is: twice its tile number in the room, plus 2000 on the lower layer | `DOOR0ATMAPL` | yes |
| `door_sides` | `$7E19C0` | 16 x 2 | The wall each door is in: north 0, south 1, west 2, east 3 | `DOOR0ADIR` | yes |
| `mirror_portal_x_low` | `$7E1ABF` | 1 | Where Link last used the mirror in the Dark World | `-` | no |
| `mirror_portal_x_high` | `$7E1ACF` | 1 | High byte of the above | `-` | no |
| `mirror_portal_y_low` | `$7E1ADF` | 1 | And its Y. The portal back is there till he quits | `-` | no |
| `mirror_portal_y_high` | `$7E1AEF` | 1 | High byte of the above | `-` | no |
| `flute_stop` | `$7E1AF0` | 1 | The stop the flute's map has picked, 0 to 7, in the order of their numbers there | `-` | no |
| `message_choice` | `$7E1CE8` | 1 | In a text box with choices, such as where to start a file loaded after Zelda is in the sanctuary: the choice the cursor is on, from 0. There, 0 is Link's house and 1 the sanctuary | `MSGCHOICE` | no |
| `pegs` | `$7EC172` | 1 | Which crystal pegs are up, in every room: 0 the blue, 1 the orange | `-` | no |
| `room_flags` | `$7EF000` | 296 x 2 | One word per room, indexed by room number. See the ROOM_FLAG_ values | `RMFLG000 to RMFLG127` | yes |
| `overworld_flags` | `$7EF280` | 128 x 1 | One byte per overworld screen. Bits: item taken 40, overlay 20, bomb wall 02 | `OWFLG00 to OWFLG7F` | no |
| `inventory` | `$7EF340` | 28 x 1 | Every inventory slot in memory order. See ITEMS for each one | `BOW to ARMOR` | yes |
| `bow` | `$7EF340` | 1 | 0 for none, 1 bow, 2 with arrows, 3 silver, 4 silver with arrows | `BOW` | no |
| `boomerang` | `$7EF341` | 1 | 0 for none, 1 blue, 2 red | `BOOMER` | no |
| `hookshot` | `$7EF342` | 1 | 0 for none, 1 owned | `HOOKSHOT` | no |
| `bombs` | `$7EF343` | 1 | Number of bombs | `BOMBS` | no |
| `powder` | `$7EF344` | 1 | 0 for none, 1 mushroom, 2 magic powder | `SHROOM` | no |
| `fire_rod` | `$7EF345` | 1 | 0 for none, 1 owned | `FIREROD` | no |
| `ice_rod` | `$7EF346` | 1 | 0 for none, 1 owned | `ICEROD` | no |
| `bombos` | `$7EF347` | 1 | 0 for none, 1 owned | `BOMBOS` | no |
| `ether` | `$7EF348` | 1 | 0 for none, 1 owned | `ETHER` | no |
| `quake` | `$7EF349` | 1 | 0 for none, 1 owned | `QUAKE` | no |
| `lamp` | `$7EF34A` | 1 | 0 for none, 1 owned | `LAMP` | yes |
| `hammer` | `$7EF34B` | 1 | 0 for none, 1 owned | `HAMMER` | no |
| `flute` | `$7EF34C` | 1 | 0 for none, 1 shovel, 2 flute, 3 flute with the bird freed | `FLUTE` | no |
| `net` | `$7EF34D` | 1 | 0 for none, 1 owned | `BUGNET` | no |
| `book` | `$7EF34E` | 1 | 0 for none, 1 owned | `BOOK` | no |
| `bottles` | `$7EF34F` | 1 | 0 for none, otherwise which bottle is selected | `BOTSEL` | no |
| `somaria` | `$7EF350` | 1 | 0 for none, 1 owned | `SOMARIA` | no |
| `byrna` | `$7EF351` | 1 | 0 for none, 1 owned | `BYRNA` | no |
| `cape` | `$7EF352` | 1 | 0 for none, 1 owned | `CAPE` | no |
| `mirror` | `$7EF353` | 1 | 0 for none, 1 letter, 2 mirror | `MIRROR` | no |
| `gloves` | `$7EF354` | 1 | 0 for none, 1 power glove, 2 titan's mitt | `GLOVES` | no |
| `boots` | `$7EF355` | 1 | 0 for none, 1 owned; dashing also needs bit 2 of abilities | `BOOTS` | no |
| `flippers` | `$7EF356` | 1 | 0 for none, 1 owned | `FLIPPERS` | no |
| `moon_pearl` | `$7EF357` | 1 | 0 for none, 1 owned | `PEARL` | no |
| `unused` | `$7EF358` | 1 | Not used by the game | `UNUSED_7EF358` | no |
| `sword` | `$7EF359` | 1 | 0 for none, 1 fighter, 2 master, 3 tempered, 4 golden; FF while at the smithy | `SWORD` | no |
| `shield` | `$7EF35A` | 1 | 0 for none, 1 fighter, 2 fire, 3 mirror | `SHIELD` | no |
| `armor` | `$7EF35B` | 1 | 0 green, 1 blue, 2 red | `ARMOR` | no |
| `bottle_contents` | `$7EF35C` | 4 x 1 | Each bottle: 0 none, 2 empty, 3 red potion, 4 green, 5 blue, 6 fairy, 7 bee, 8 good bee | `BOTTLE1 to BOTTLE4` | no |
| `rupees` | `$7EF360` | 2 | Rupees owned | `RUPEES` | no |
| `rupees_shown` | `$7EF362` | 2 | Rupees on screen, counting toward the real number | `RUPEEDISP` | no |
| `compasses` | `$7EF364` | 2 | Compass owned, one bit per dungeon. See dungeon_bit | `COMPASS1` | no |
| `big_keys` | `$7EF366` | 2 | Big key owned, one bit per dungeon. See dungeon_bit | `BIGKEY1` | no |
| `dungeon_maps` | `$7EF368` | 2 | Map owned, one bit per dungeon. See dungeon_bit | `DNGMAP1` | no |
| `heart_pieces` | `$7EF36B` | 1 | Heart pieces toward the next heart | `HEARTPC` | no |
| `max_health` | `$7EF36C` | 1 | Health capacity; one heart is 8 | `MAXHP` | yes |
| `health` | `$7EF36D` | 1 | Health now; one heart is 8 | `CURHP` | yes |
| `magic` | `$7EF36E` | 1 | Magic power, up to 128 | `MAGPOW` | no |
| `keys` | `$7EF36F` | 1 | Small keys for the dungeon Link is in; FF when not in one | `KEYS` | yes |
| `bomb_upgrades` | `$7EF370` | 1 | Bombs Link can carry beyond 10 | `BOMBUP` | no |
| `arrow_upgrades` | `$7EF371` | 1 | Arrows Link can carry beyond 30 | `ARROWUP` | no |
| `health_refill` | `$7EF372` | 1 | Health still being added | `HEALME` | no |
| `magic_refill` | `$7EF373` | 1 | Magic still being added | `ZAPME` | no |
| `pendants` | `$7EF374` | 1 | Bits: green 04, blue 02, red 01 | `PENDANTS` | no |
| `arrows` | `$7EF377` | 1 | Number of arrows | `ARROWS` | no |
| `abilities` | `$7EF379` | 1 | Bits: lift 80, read 40, talk 20, pull 08, run 04, swim 02 | `ABILITY` | no |
| `crystals` | `$7EF37A` | 1 | One bit per crystal owned | `CRYSTALS` | no |
| `magic_cost` | `$7EF37B` | 1 | 0 normal, 1 half magic, 2 quarter magic | `MAGCON` | no |
| `dungeon_keys` | `$7EF37C` | 14 x 1 | Small keys held per dungeon, indexed by half the dungeon number | `KEYSSEWER to KEYSGANON` | no |
| `swaps` | `$7EF38C` | 1 | On a randomizer seed, which of two items that share a place in the menu Link has: 4 the shovel, 2 the flute, 1 the flute with the bird freed | `-` | no |
| `progress` | `$7EF3C5` | 1 | 0 at the very start, 1 uncle reached, 2 Zelda rescued, 3 Agahnim defeated | `GAMESTATE` | no |
| `progress_flags` | `$7EF3C6` | 1 | Bits: uncle met in the passage 01, Zelda in the sanctuary 04, uncle left the house 10 | `PROGLITE` | yes |
| `spawn_point` | `$7EF3C8` | 1 | Where a loaded game starts: 0 house, 1 sanctuary | `SPAWNPT` | no |
| `saved_world` | `$7EF3CA` | 1 | 40 in the Dark World, else 0 | `SAVEWORLD` | no |
| `follower` | `$7EF3CC` | 1 | Who follows Link; 0 for nobody | `FOLLOWER` | no |
| `npc_flags` | `$7EF410` | 2 | The people and places that have handed their item over, a bit each. See locations.toml | `-` | no |
