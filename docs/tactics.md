# Enemy tactics

[`tactics.py`](../src/alttp_bot/tactics.py) says how to deal with each kind of enemy between Link's house and the end of the Eastern Palace: which weapon, from which side, or not at all. `Battle` fights a room by it, and `Pass` walks through a room past what it says to leave alone.

```python
from alttp_bot.interact import do
from alttp_bot.tactics import Battle

battle = do(emulator, Battle(), tiles)
if battle.problem:
    ...  # "Link died", "could not kill the blue archer"
print(battle.report)  # {'swings': 3, 'arrows': 0, 'lost': 0, 'used': ['sword'], 'left': []}
```

## The table

| Enemy | Weapon | Come at it | Avoid only | Notes |
|---|---|---|---|---|
| green soldier | sword | any side | no | Two hits with the first sword. A swing that meets the green guard's sword before its body does no harm, and throws them both back. The knife guard has no such sword. |
| blue soldier | sword | any side | no | Three hits. Its sword turns a swing aside as the green guard's does. |
| charging blue soldier | sword | any side | no | Three hits. It runs at Link, as the pair before the chest of Agahnim's tower do. Killing both took 290 to 490 frames and up to a heart and a half; in one try of five they were not dead in 900. |
| archer | sword | head on, behind the shield | no | Its arrows stop on the shield if Link faces it with his sword away. It shoots every 72 frames; he strikes in between. |
| ball-and-chain trooper | sword | any side | no | Eight hits. Link strikes while it walks or makes ready, and stands 64 pixels off while it spins and throws the ball. |
| rat | sword | any side | no | One hit. |
| bat | sword | any side | no | One hit, when it comes down to him. |
| snake | sword | any side | no | Two hits. |
| stalfos | sword | any side | no | It jumps back from a swing. Two hits. |
| blob | sword | any side | no | What Quake makes of an enemy. One hit. |
| popo | sword | any side | no | One hit. |
| anti-fairy | none | keep away | yes | Eight swings of the sword did nothing to it. |
| green eyegore | bow, then sword | in line along a row or column, from a distance | no | Two arrows. The sword works only while its eye is open, and takes about 25 swings. |
| red eyegore | bow | in line along a row or column, from a distance | no | Three arrows. Seventeen swings of the sword did nothing. |
| deadrock | sword | any side | no | It cannot be killed. One hit turns it to stone for some 500 frames: it stands still, and its touch, which costs a heart, does no harm. |
| rolling cannonball | none | keep away | yes | It cannot be hurt. Keep out of its lane. |
| octorok | sword | any side | no | One hit. |
| crab | sword | any side | no | One hit, but a touch costs up to two hearts. Those on the shore by the ice rod's cave killed Link in 3 walks of 14 past them, and in none once he fought. |
| mini moldorm | sword | any side | no | One hit each, but a touch costs a heart. In the cave on the lake's south shore, fight from the middle strip, then the left, then the right. |
| hardhat beetle | sword | any side | no | Three hits with the first sword, and each throws Link back as far as it does the beetle. |
| armos statue | sword | any side | no | Four hits with the first sword, each knocking it back. The statues on the path to the Eastern Palace stand where Link has to pass. |
| leever | sword | any side | no | Two hits. Left alone, those round the Desert Palace's map chest cost four hearts on the way to it, and fought, one. |
| raven | sword | any side | no | It sits until Link is near and flies at him. In the Dark World it costs two hearts through the blue mail, and three without a mail. |
| moblin | sword | any side | no | It throws spears. Walked past, those by the big rock on the way to the witch's hut of the Dark World killed him run after run. |
| stal | sword | any side | no | A skull that lies still until Link is near, and hops after him from then on. |
| snap dragon | sword | any side | no | It hops about. A touch costs three hearts without a mail. |
| ropa | sword | any side | no | It hops slowly. A touch costs two hearts. |
| buzzblob | bow | in line along a row or column, from a distance | no | One arrow. A sword hit shocks Link and does it no harm: never the sword. |

- **Weapon** is what to fight it with, best first. `weapon(state, kind)` gives the first one Link can use now: the sword if he has one, the bow if he has it and an arrow. If he has none of them, it gives `None`, and the enemy is kept away from.
- **Come at it** is the side to attack from with the first weapon.
- **Avoid only** enemies have no weapon at all. `tactic(kind)` gives the row for a sprite's number. A kind the table does not have gets `None`, which also means keep away.

## What the game showed

Each of these was watched in the real game before the table said it.

**The archer.** It aims for 60 frames, draws for 24 and looses the arrow half way through the draw, the way it faces. An arrow that reaches Link while he swings, or from the side or behind, takes half a heart. One that reaches him as he stands facing it with his sword away stops on his shield: 19 arrows of 19 did.

So `behind_shield(state, enemy)` gives the way to face when Link is in an archer's line and it is drawing, or will be before a swing begun now could finish. It does the same for any arrow or stone already flying at him. The [fighter](combat.md#what-the-fighter-does-each-frame) then turns, stands and keeps the sword away until it has passed, and strikes in the 160 frames the archer rests for after a shot. With no shield it gives nothing, and he goes straight for the archer: on seed mykaDkx8MQ, where Link had none, he stood still for every arrow by the river until he died. He also goes in from the front and no other side, so that he is already facing it.

Coming at the archer from the side was tried first and did not help: it turns to face him.

**The ball-and-chain trooper.** It walks at Link until he is near, stands for 24 frames, spins its ball for 48 frames or more, and throws it at him over 31. Fought with plain swings it hit him 11 times in 20 fights, each for a whole heart. Eight of those were the thrown ball, 35 to 45 pixels in front of it. One of those fights killed him.

So `stand_off(enemy)` gives 64 pixels while it spins or throws, and the fighter backs off that far and waits. He goes in while it walks and while it stands to make ready.

**The buzzblob.** Fought with the sword, Link died in six fights of six: each swing that lands shocks him. One arrow kills it. The table gives it the bow and nothing else, so without the bow it is left alone.

**The eyegores.** The red one takes three arrows and the green one two. The sword does kill the green one, but only lands while its eye is open: about 26 swings and 14 seconds, against 3 seconds with the bow. So the bow comes first and the sword is what is left without it.

**The soldiers.** On the road from the sanctuary to Kakariko, Link swung at one green guard a dozen times and it never took a hit. Each swing met its sword: the guard was thrown back with no damage, and so was Link, while two more guards came at him from behind. He lost 16 health on that road, and died on the road home from Kakariko.

The game's code decides it each frame of a swing (`Guard_ParrySwordAttacks` in zelda3). A blue, green or red guard has a 3 by 3 point at the corner of its sword's tile. If Link's swing touches that point, the swing is turned aside; only if it misses the point and touches the body does it do harm. A spin attack skips the point. The green knife guard has no such check: any swing that reaches it lands.

Where the point sits depends on which of its 14 drawings the guard shows, its pose ([`sprite_pose`](memory-map.md)). `sword_point(enemy)` looks that up in the game's own offsets for the sword's tile, and adds a pixel all round for a pose that changes mid-swing. Facing down, the point is just below the guard and to the screen's left; facing up, above it and to the right; facing left or right, well out in front.

So the [fighter](combat.md#what-the-fighter-does-each-frame) does not begin a swing that would touch the point before the body, nor walk to a place to swing from where it would. He may come at a guard from any side, head on too: the point sits off to one side of a guard facing him, and a swing from straight in front can pass beside it.

A first try fitted the point by its facing alone, from seven swings, and kept Link off a guard's front entirely. The offsets were several pixels out, and in a narrow passage where the only way in was head on, Link stepped back and forth while the guard hit him. Reading the game's table put that right.

**The deadrocks.** They roam Death Mountain and cannot be killed, and a touch costs a heart. A hit turns one to stone for some 500 frames, and until it wakes the game marks its touch as harmless ([`sprite_harmless`](memory-map.md)); it then counts as no enemy (`Sprite.stone`), only as something in the way. Kept away from, they cost Link 3 to 5 hearts between the cave's mouth and Spectacle Rock; hit first, 0 to 2.

**The hardhat beetles.** They take many hits, and every hit throws Link and the beetle apart, into a pit if one is near. The fighter counts that throw when it chooses where to stand (`_THROWS`).

**Flying floor tiles.** `Swat(stands)` meets them where he is told. For the nearest one in the air it works out, for each way he can face and each frame to come, whether a swing would break it before it is on him. It turns that way and swings then. If no swing would, he steps off the line it flies along, the way that stays clear longest. In the Tower of Hera's basement he lost two or three hearts a visit by swinging alone, and none in four tries with the step.

**The rest.** Rats, bats, snakes, stalfos, popos and octoroks all fell to the plain sword without touching Link, in 20 fights of 20 each. Nothing special is done for them.

## Fighting a room

`Battle()` sorts the enemies in the room by `weapon`:

1. **For the sword:** a `swordsman` fights them. That is a [`Fighter`](combat.md) given `behind_shield`, `stand_off`, `sword_point` and the table's angles. They are fought first if any of them is within 64 pixels, or if there is nothing for the bow.
2. **For the bow:** the nearest is [shot](items.md) one arrow at a time until it is dead. An enemy three shots running could not be aimed at is given up.
3. **For neither:** left alone, and named in `left`.

`problem` is `None` when nothing that could have been fought is still alive. Enemies in `left` are not a problem: a room with an anti-fairy in it is done when the rest are dead. Arrows and stones in the air are never targets.

`Battle(wanted)` fights only the enemies `wanted` accepts.

### Fighting from one place, then another

`Battle(areas=[box, ...])` keeps Link's body inside the first box (the fighter's grid has the rest of the room as obstacles, `combat.outside`). When nothing left can be reached from there, he walks to the middle of the next box and fights from that, and the battle gives up only once the last box has failed too. `Battle(timeout=frames)` ends the battle with a problem after that long.

This is how the cave on the lake's south shore is fought (issue 45). Its four mini moldorms are on three strips of floor between two pits, and a hit throws Link further than any strip is wide. A player hits the middle one from the middle strip, goes to the left strip for the two there, then to the right strip for the last, and the graph's edge gives the three boxes in that order. On the game, with the spin attack, the room was cleared in 1196 frames with no health lost; without it, in 1020 frames for half a heart.

## Walking past

`Pass(spot)` walks to a spot and never swings. It uses the [danger field](survival.md#the-danger-field) to plan a way that keeps clear, and [steps aside](survival.md#stepping-out-of-the-way) when something is about to touch Link. `lost` is the health it cost.

## Where it is used

- [`Careful`](survival.md#fight-or-go-round), which takes Link through exits on a journey, now fights any enemy the table gives the sword for when one stands in the only way, and does it with a `swordsman`. Before, it knew three kinds of guard.
- **Some are walked past.** A leever (`PASSED_BY`) that is only near is not fought while Link walks somewhere: over a round trip through the Desert Palace's sand he lost at most a heart and a half walking on and four to seven hearts fighting. Where he stands and does something, as at a chest, it is fought. A green eyegore (`LONG_FIGHTS`) is never fought for being near. Either is fought in the only way.
- The bow is not used on a journey yet. A buzzblob or a red eyegore in the only way is waited out, as before.

## Scenarios

```sh
uv run alttp-bot scenario run tactic_archer --repeat 20
```

| Scenario | Starts from | What it does | 20 runs | Health lost in all |
|---|---|---|---|---|
| `tactic_green_soldiers` | `castle_hall` | Kill the green soldier and the two with knives in the castle's hall | 20, in 368 to 1191 frames | 2 hearts |
| `tactic_blue_soldiers` | `castle_throne` | Kill the two blue soldiers in the throne room | 20, in 242 to 665 frames | 10 hearts |
| `tactic_outdoor_soldiers` | `castle_door` | Kill the three green soldiers on the ground before the castle's door | 20, in 311 to 483 frames | 6 hearts |
| `tactic_archer` | `foe_archer` | Kill an archer, taking its arrows on the shield | 20, in 183 to 451 frames | none |
| `tactic_trooper` | `foe_trooper` | Kill a ball-and-chain trooper, standing off while it swings | 20, in 556 to 1048 frames | 4 hearts |
| `tactic_rat` | `foe_rat` | Kill a rat | 20, in 52 to 151 frames | none |
| `tactic_bat` | `foe_bat` | Kill a bat | 20, in 83 to 84 frames | none |
| `tactic_snake` | `foe_snake` | Kill a snake | 20, in 124 to 157 frames | none |
| `tactic_stalfos` | `foe_stalfos` | Kill a stalfos | 20, in 149 to 490 frames | 0.5 hearts |
| `tactic_popo` | `foe_popo` | Kill a popo | 20, in 74 to 98 frames | none |
| `tactic_octorok` | `foe_octorok` | Kill an octorok | 20, in 80 to 128 frames | none |
| `tactic_green_eyegore` | `foe_green_eyegore_bow` | Shoot a green eyegore dead | 20, in 200 frames | none |
| `tactic_green_eyegore_sword` | `foe_green_eyegore` | Kill a green eyegore with the sword, having no bow | 20, in 837 to 874 frames | none |
| `tactic_red_eyegore` | `foe_red_eyegore_bow` | Shoot a red eyegore dead | 20, in 246 to 247 frames | none |
| `tactic_buzzblob` | `foe_buzzblob_bow` | Shoot a buzzblob dead, and never swing at it | 20, in 142 to 249 frames | none |
| `avoid_antifairy` | `past_antifairy` | Walk the top of the hall past an anti-fairy | 20, in 107 to 133 frames | none |
| `avoid_cannonball` | `past_cannonball` | Walk the top of the hall with a cannonball rolling down it | 20, in 223 to 239 frames | none |
| `avoid_red_eyegore` | `past_red_eyegore` | Walk past a red eyegore, having no bow to fight it with | 20, in 201 to 280 frames | none |
| `avoid_buzzblob` | `past_buzzblob` | Cross the ground before the castle's door past a buzzblob, having no bow | 20, in 154 to 179 frames | none |

**Three of these are real.** The soldiers in the hall, in the throne room and before the castle's door are where the game put them, in savestates the bot played its own way to.

**The other sixteen are not.** No savestate reaches an archer, the cells' trooper, the sewers or the Eastern Palace. So [`tests/foes.py`](../tests/foes.py) makes a test kit for each: the castle's hall or the ground before its door, emptied of soldiers, with Link's hearts filled and one enemy written into an empty sprite slot. The game then sets that enemy up with its own routine, which gives it its real health and hitbox, and runs it as it would anywhere. `pytest --emulator` makes the kits; a scenario that starts from one says the savestate is missing until that has been run once. Writing to memory is for tests only, and nothing in the bot does it.

## How it was checked

**In the game**, `pytest --emulator` runs each scenario 20 times and needs 18 successes, the 90% the issue asks for. For each success it checks the log: nothing left alive in a fight, the right weapon and only that one, no health lost on a walk past. It also checks that the archer and the trooper cost no more than two hearts over ten fights each, that each kit holds the one enemy it names, and that `Battle` leaves a red eyegore, a buzzblob and an anti-fairy alone when Link has no bow, without a button pressed.

Three new [memory entries](memory-map.md) are behind this: the way a sprite faces, the step of its routine, and that step's timer. All three are checked on real guards: each one's facing matches the way it walks, and the timer falls by one a frame.

**Without the game**, on a [made-up game](../tests/tacticgame.py) with an archer, a trooper, a buzzblob, a red eyegore and an anti-fairy: 32 tests of the table, of what `weapon` gives for what Link holds, of the shield, the stand-off and the angle, and of `Battle` and `Pass` working and failing. Two of them fight the archer and the trooper with a plain `Fighter` and check that Link is hurt, so the tests would notice if the tactics stopped mattering.

## What falls short

- **Sixteen of the nineteen scenarios are staged.** Only the soldiers were met where the game puts them. Every other enemy was written into an emptied castle room. The enemy itself is the game's own, but nothing else about the meeting is: not the room's shape, not the pits and spikes of the Eastern Palace, not the dark of the sewers, and not the company. A rat was fought alone on open floor, and in the sewers they come several at a time in a narrow passage.
- **One enemy at a time.** No kit has two enemies in it, so an archer with a soldier beside it, or two anti-fairies, has never been tried. The offline tests mix kinds, but on made-up enemies.
- **The trooper still costs health.** Four hits in 20 fights, a heart each, against eleven without the stand-off. A measurement run before it showed none in 20, so it varies. The 64 pixels and the two steps it applies to were set from where the ball was seen to hit, not from the ball's real reach, which was never measured. The real trooper also stands in a small room beside Zelda's cell, where there may not be 64 pixels to back into.
- **The guard's sword point comes from the game's code, read in the zelda3 decompilation.** The offsets are the game's, but Link's swing boxes beside them were measured, not read, and a pose can change mid-swing. A guard that has just been hit or has turned aside a swing may also be drawn in a pose its pose byte does not show, for a moment; that case is not handled.
- **The red spear guard is not in the table.** It parries like the others, and `sword_point` knows it, but no fight with one has been seen.
- **The cannonball's speed is a guess.** It was set rolling at a pixel and a half a frame. How fast the Eastern Palace's roll, and how often they come, has not been seen. One ball was dodged; a stream of them was not tried. Two of the four walks past play out nearly the same every run.
- **The anti-fairy never came near.** In all 20 walks Link did not have to step aside for it once, so those say only that the way round was clear.
- **The green eyegore's eye is not read.** With the sword Link swings at it whether its eye is open or shut. That works, slowly. With the bow, both arrows landed every time, but whether an arrow can be wasted on a shut eye was not looked into.
- **Red eyegores and buzzblobs without the bow are only walked past.** If one stands in the only way, a journey waits for it to move and gives up if it does not.
- **A journey never uses the bow.** `Careful` fights with the sword alone. `Battle` uses both, but only scenarios call it.
- **The boomerang is not in the table.** Stunning an enemy first might make some fights cheaper. Not tried.
- **The pictures are wrong in the kits.** The rooms have not loaded the enemies' drawings, so a recording of these scenarios shows scrambled sprites. The bot reads memory and is not affected.
- **The three step numbers for the archer and the trooper were read off enemies in kits.** The memory entries behind them are checked on real guards, but what 4 and 5 mean for an archer, and 2 and 3 for a trooper, comes from watching the kits and from the game's code.
- **Only sprite 46 is treated as an archer.** The green archers that hide in bushes are another kind, are not in the table, and so are kept away from.
