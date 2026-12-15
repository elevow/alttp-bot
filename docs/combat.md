# Fighting with the sword

[`combat.py`](../src/alttp_bot/combat.py) kills enemies with the sword. It holds a model of where the sword reaches, and a `Fighter` that is asked for buttons once a frame.

```python
from alttp_bot.combat import fight

fighter = fight(emulator, tiles)
if fighter.problem:
    ...  # "Link died", "1 out of reach" or "still fighting after 3600 frames"
```

`fight` steps the game until no enemy is left. `fighter.swings`, `fighter.spins` and `fighter.lost` say what it cost; `lost` is health in eighths of a heart.

## Where the sword reaches

The game works the sword's hitbox out afresh on every frame of a swing. A tap of B is a swing of 13 frames. Link stands still through it and can do nothing else. The sword can hit on frames 3 to 9, and it is right out on frames 5 to 8.

`SWING` holds the box for every frame and each way Link can face, as measured in the game. Each is x, y, width and height from Link's position. His body is `(0, 8, 16, 16)`.

| Facing | Frame 3 | Frame 4 | Frames 5 to 8 | Frame 9 |
|---|---|---|---|---|
| Up | (6, -5, 8, 12) | (3, -7, 8, 8) | (1, -11, 12, 12) | (-5, -2, 8, 8) |
| Down | (3, 21, 8, 12) | (5, 24, 8, 12) | (4, 23, 12, 12) | (8, 25, 11, 4) |
| Left | (-11, 6, 10, 8) | (-14, 9, 14, 8) | (-16, 8, 15, 12) | (-11, 17, 4, 4) |
| Right | (17, 6, 10, 8) | (20, 9, 14, 8) | (18, 8, 15, 12) | (23, 17, 4, 4) |

Right out, the blade goes 11 to 19 pixels past his body, and it is 12 pixels across. It is not centred on him: facing up or down it sits to one side.

`SwordTables` works the same box out live, from the ROM's own table and where the game has drawn the blade. A test swings each way in the game and compares the two on every frame, which is what keeps `SWING` honest. These are the boxes of the first sword. A longer sword will need its own measurements.

**The spin attack.** Holding B after a swing keeps the sword out, and a count goes up. After 60 frames from the press it is ready, and letting go spins. The spin lasts about 33 frames, during which Link cannot be moved. Its hitbox is one box all round him the whole time: `(-14, -10, 44, 45)`. With the sword held out he can still walk, without turning.

**After a hit.** The enemy is thrown back for a few frames, and for about 15 to 20 frames more a second hit does nothing. The fighter does not swing at an enemy in either state. The first sword takes 2 health. A green guard has 4 and a blue guard 6. A spin attack killed a green guard in one hit.

## Where to stand

`stance(facing, enemy_box)` is where Link should stand, facing that way, so that the blade right out goes 7 pixels into the near side of the enemy and is centred on it. That leaves 4 to 12 pixels between his body and the enemy.

`stances` gives that place first, then others a few pixels to either side, nearer or further. A wall is often where the best place would be. From every one of them the sword reaches and his body does not.

## Choosing whom to fight

`choose_target(state, enemies, path)` gives the first enemy that stands on `path`, the way Link means to walk. With no path, or nothing on it, it gives the nearest. The fighter keeps the enemy it is fighting unless another is 16 pixels nearer.

`Fighter(wanted)` fights only the enemies `wanted` accepts. Left out, that is every hostile [sprite](sprites.md) that is alive and on Link's layer.

## What the fighter does each frame

It takes the first of these that applies:

1. **Swing**, if a swing begun now would reach an enemy the way Link faces. Each frame of the swing is tried against where the enemy will be by then, from how it has been [moving](sprites.md).
2. **Turn**, if a swing would reach one facing another way. A turn is one step.
3. **Step back** from an enemy that will touch him within 6 frames, over ground the [tiles](tiles.md) say is safe.
4. **Charge a spin attack**, if there are two enemies or more, none is within 72 pixels, and one is coming. He lets go when an enemy is inside the spin's box. If none comes within 90 frames he carries it to his target. If one gets too near before it is ready, he gives the charge up. The game draws the sword only on a fresh press of B, and on the frame a spin ends it can miss one. Then B is held with the sword away, which charges nothing. If the sword is not out 4 frames after B went down, he lets go so that the next press is a fresh one. In the flooded sewer he once stood holding B until the fight ran out of time.
5. **Go to a stance.** Of the four ways to face the target, he picks the stance that is quickest to [walk to](pathfinding.md). He gets into line across the swing first and takes the last steps along it, so that he arrives facing the enemy. With a wall between, a navigator takes him round.

While Link is thrown back or spinning, nothing is pressed.

Three things can be handed to a `Fighter` to change this for one kind of enemy, and the [tactics table](tactics.md) does so:

- **`shield(state, enemy)`** gives the way Link must face to take a shot on his shield. While it gives one, he turns that way, stands, and does not swing. This comes before everything in the list.
- **`stand_off(enemy)`** gives how many pixels to keep from an enemy for now. While it gives any, he backs off to that distance and waits. This comes next.
- **`angles(enemy)`** gives the ways he may face when he goes to a stance. If none of those can be reached, any will do.
- **`sword_point(enemy)`** gives a box that turns a swing aside if the swing touches it before the enemy's body: a [soldier's sword](tactics.md#what-the-game-showed). He does not begin such a swing, and does not go to a stance from which he would have to.

`Fighter(one_hit=True)` ends the fight, with no problem, as soon as a wanted enemy takes a hit. The [`Fight` interrupt](goals.md#interrupts) fights this way outdoors, so that Link can go on.

## How a fight ends

| `problem` | Meaning |
|---|---|
| `None` | No wanted enemy has been in the room for 20 frames, or with `one_hit` one has just been hit |
| `Link died` | His health ran out |
| `N out of reach` | For 60 frames there was no way to any stance for an enemy, or for 120 frames Link went towards one without moving 4 pixels, so it was left alone, and nothing else is left to fight |
| `still fighting after N frames` | The `timeout` ran out. It is 3,600 frames unless set |

## Scenarios

```sh
uv run alttp-bot scenario run fight_passage_guards --repeat 20
```

| Scenario | Starts from | Enemies |
|---|---|---|
| `fight_passage_guards` | `castle_uncle` | Two green knife guards. Link has three hearts |
| `fight_hall_guards` | `castle_hall` | A green guard and two green knife guards. Two hearts |
| `fight_courtyard_guards` | `castle_door` | Three green guards, outdoors. Two hearts |
| `fight_throne_guards` | `castle_throne` | Two blue guards. One and a half hearts |

The log has a `swing`, `spin` or `hurt` event each time one happens, with the total so far.

## How it was checked

**In the game**, 20 fights from each savestate, each begun on a different frame:

| Savestate | Won | Hearts lost, mean | Most in one fight |
|---|---|---|---|
| `castle_uncle`, the two green soldiers | 20 of 20 | 0.00 | 0 |
| `castle_hall` | 20 of 20 | 0.10 | 1 |
| `castle_door` | 20 of 20 | 0.30 | 1 |
| `castle_throne` | 19 of 20 | 0.68 | 1.5, the one death |

The tests under `pytest --emulator` run the first row again and need 19 wins and no more than a heart lost on average. They run six fights in each of the other rooms, and need five wins, or four in the throne room. With `pytest --emulator --reference` they also swing each way and compare `SWING` with the game's own hitbox on every frame, and charge and let go a spin attack.

**Without the game**, on a made-up game with a sword that works as measured and enemies that walk straight at Link: one enemy from six sides, two from two sides, an enemy round a wall, an enemy walled off, a spin attack through two, a fight for one enemy of two, and what stands on the path fought first.

## What falls short

- **The throne room is lost about one time in twenty.** Link starts there with a heart and a half, and blue guards charge. Two touches kill him. Nothing here looks for hearts or runs away; that is later work.
- **A bare `Fighter` knows only how to swing.** It will walk up to anything hostile and swing, a buzzblob included. What to fight, with what and how is in the [tactics table](tactics.md); `tactics.swordsman` and `tactics.Battle` are the ways to fight by it.
- **Nothing dodges what is thrown or shot.** The fighter looks at sprites' bodies only.
- **The spin attack is rare, and little tested in the game.** It was used in 2 of 20 fights in the hall and in the throne room, and never in the other two. One spin killed a green guard. One was let go at a guard's [probe](survival.md#threats), which read as a guard at the time and no longer does. Whether charging is worth its two seconds has not been measured.
- **Only the first sword is modelled.** `SWING` and the damage are its own.
- **An enemy is not led out of a corner.** If no stance can be reached the fighter waits a second and then leaves the enemy. It does not draw it to open ground.
- **The made-up enemies are simple.** They walk at Link and do nothing else, so the tests without the game say little about real enemies.
- **Pits and other dangers are not weighed in a fight.** Stepping back checks the tiles for safe ground. Walking to a stance goes by the path-finder's rules, but a swing's recoil or being thrown back can put Link anywhere.
