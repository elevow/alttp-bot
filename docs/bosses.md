# Bosses

[`bosses.py`](../src/alttp_bot/bosses.py) beats bosses. There are three so far: the Armos Knights, at the end of the Eastern Palace (issue 30), Moldorm, at the top of the Tower of Hera (issue 68), and the Lanmolas, at the back of the Desert Palace (issue 67). `boss_for(room)` gives the fight for a boss room, and the goal `beat_boss` (`goals.py`) plays it, takes what falls and the prize, and is done when Link is outside again.

```python
from alttp_bot.bosses import ArmosKnights
from alttp_bot.interact import do

fight = do(emulator, ArmosKnights(), tiles)
print(fight.report)  # {'arrows': 22, 'hits': 18, 'lost': 0, ...}
```

## The Armos Knights

How they behave is the game's own code, read in the zelda3 reimplementation (`Sprite_53_ArmosKnight`, `Sprite_ArmosCrusher`, `Overlord19_ArmosCoordinator_bounce`), and then watched in the game.

| What | Measured |
|---|---|
| A knight's health | 48 |
| An arrow | 16 damage, so 3 to a knight |
| A sword hit | 4 damage, so 12 to a knight |
| A knight's box | 24 by 24, at (x−4, y−4−height); arrows hit the drawn box |
| Its hop | about 20 pixels high (`HOP_FRAMES` is 32; 26 was tried and fought worse) |
| Waking | frame 254 after Link comes in, whatever he does |
| The ring | radius 64 round about (4472, 6528), drawn in to 32 |
| The back wall | a row at y 6448, x 4401 to 4539; it stands about 120 frames, then marches down a pixel a frame to y 6591 |
| A whole cycle | about 930 frames |
| The floor | x 4392 to 4576, y 6456 to 6616; Link comes in at (4472, 6592) |
| An arrow | 3 pixels a frame; it leaves 16 frames after Y, from (x+4, y+4) up or (x+4, y+11) down |

- **The bow is the weapon.** Arrows go along a column, up or down. A knight hops, and an arrow along a row passes under it half the time; one along a column meets it at any height. A shot leads a moving knight, allows for its hop when the arrow arrives, and is not taken if the wall would stop it. When no shot is lined up, Link walks to the place that costs least: the walk, plus 48 frames for each arrow the knights there still need.
- **Keeping clear.** Wherever he goes, Link keeps out of where the knights will be in the next 20 frames, or 160 when the row marches down, since a row coming down the room is a wall.
- **The last knight** turns red, has its health filled again, and jumps at where Link stood when it took off, landing within 16 pixels of it. It hurts only on the ground. While it is in the air Link goes to a place none of its landings can reach, in the same column if he can; on the ground he shoots it from that column, or walks to a post 16 to 56 pixels above or below it.
- **Without arrows** the sword is used, with the sword's own `Fighter`.
- **Arrows are never bought.** Those in the quiver, from pots and enemies, are all there is.
- **After the fight** the heart container falls. It is an item of the seed, and on seed 6v1abk3dv7 it was the Quake medallion. Link takes what falls, then the pendant (ancilla 0x29). A long scene follows, and he is left outside on screen 0x1E at (3920, 1579). The boss's flag (room 0xC8, bit 0x800) is set then.

## Moldorm

Only its tail can be hurt, by the sword. Its body does nothing. Its head hurts Link and throws him about 60 pixels, off the floor if he is near its edge or the hole in the middle, and a swing that meets the head throws him too. Its code (`Sprite_09_Giant_Moldorm` in zelda3) was read, and then watched in the game.

- **Where the tail will be is known.** The tail goes where the head went 48 steps before. Link keeps the head's path as he sees it.
- **Where the head may go is worked out** 48 frames ahead, for each way it may turn. It goes straight, turns a sixteenth every four frames, and every third time turns at Link and lunges. It turns back at the floor's edges.
- **Link tries every walk** one way and then another against those, and takes the one that keeps clear of the head in all of them and brings him soonest to where his blade meets the tail.
- **On its last hits** it goes half as fast again, and its tail follows two steps a frame.
- **Coming in,** Link waits in the passage below until the head is not about to be at the top of it.
- **Thrown off,** he lands on the fourth floor. The check fails, and the collect loop takes the way back up. Moldorm has its health again by then. A boss is tried six times before it is given up.
- **After the fight** he takes what stands there, then the crystal or pendant. If he falls before he has the prize, `Beat` fails with `PRIZE_LEFT`, and the loop goes back for it though the boss's item is had.

## The Lanmolas

Three worms. Each waits under the sand, shows a mound for about two seconds where it will come out, leaps out throwing four shards of ground off at the corners, sways across the room in the air, and dives back in. Only the head hurts, and only the head can be hurt, eight hits each with the first sword.

- **Where a head will be is worked out** 40 frames ahead from its speed and the step of its routine: how fast it goes up is not in the memory the bot reads, so it is counted from the frame the worm came out.
- **The shards** fly straight at 1.75 pixels a frame, so the ones from a mound about to break are kept clear of before they are there.
- **Link tries every walk** as with Moldorm, and takes the one that is clear of every head and shard and brings his blade soonest to a head, in the air or about to come out.
- **After the fight** the prize puts Link out at the palace's back door, shut in by four rocks. He lifts one.

## How it was tested

`tests/armosgame.py` is a made-up fight with the measured numbers, and `tests/test_bosses.py` plays it: with the bow, with 6 arrows and then the sword, and with the sword against two knights.

`tests/test_armos_live.py` plays the real fight from the `eastern_boss` state of seed 6v1abk3dv7, with 23 arrows and full health. At the reliability tier it won 10 of 10, took no damage, and each time ended outside with the pendant, without buying an arrow.

`tests/test_hera_live.py` plays Moldorm from the passage below its floor on seed Rv2lBbp2Gl, with the first sword and seven hearts, after a real escape and climb. At the reliability tier it won 10 of 10, never fell off, and each time ended outside with the crystal.

From the door of the Lanmolas' room, the fight was won 12 times of 12, with the first sword and four to eight hearts, for half a heart at most and in about 2700 frames. `tests/test_desert_live.py` plays it on seed 6v1abk3dv7 after a real escape. At the reliability tier it won 10 of 10, each time ending outside with full health.

## What falls short

- **The runs are all the same.** The knights wake at the same frame whatever happens, so ten runs from the same state are close to one run played ten times.
- **Arrows are tight.** About 4 in 22 miss: knights high in a hop, one at the back wall, and shots down at the last knight. With 23 arrows there was one left over.
- **The sword alone against all six** loses in the made-up fight, and has not been played in the game. With few arrows it is better to come back with more.
