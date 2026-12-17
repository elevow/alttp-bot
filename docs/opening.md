# The opening: from power-on to the first sword

[`opening.py`](../src/alttp_bot/opening.py) plays the start of the game: the title screen, making a file, the opening scene, the chest in Link's house, the walk through the rain to the castle, the hole under the bush, and Link's uncle in the passage below. It is the first errand that begins where a player does, with the console switched on and nothing else.

```sh
uv run alttp-bot opening              # as fast as the emulator goes
uv run alttp-bot opening --speed 100  # at the game's own speed, to watch
```

It is one [goal](goals.md) with five parts:

| Goal | Done when |
|---|---|
| leave the title screen | the game is past the title screen |
| make a new file and name it | the file select screen shows the file as holding a game |
| start the new file | the game has left the file select screen for the game itself |
| sit through the opening and get up | Link can be moved |
| find a sword | Link has a sword |

## The screens before the game

The first four are `Step`s, in [`screens.py`](../src/alttp_bot/screens.py): things done on screens where there is no Link to move. A step is given the emulator and the [state](gamestate.md) once a frame and gives back the buttons to hold. It decides from the [screen](screens.md) the game says is up, and never from a count of frames, so it does not matter how long the game takes over anything.

- `LeaveTitle` presses Start until the file select screen is up.
- `CreateFile` reads which of the three files hold a game, moves the cursor to the first that is empty, and presses A. On the name entry screen it enters one letter and presses Start. It is done when the game is back on the file select screen and shows that file as in use.
- `StartFile` moves the cursor to the file just made and presses A. A file past Zelda's rescue asks where to start; it answers with `Boot.start`, the sanctuary unless told otherwise.
- `GetUp` presses past the opening's text. Link then lies in bed until a button is pressed, so it presses A until he can be moved.

Two things the game was seen to do shaped them. The game marks a file just named as in use a few frames after the cursor can be moved again, so the file select screen is given ten frames before what it says of the files is believed. Without that the bot pressed A on the new file a second time before knowing it was made. And once his uncle has gone Link is still asleep, in what the screen reading calls a cutscene, until A is pressed.

### Files are never erased

A reset keeps the cartridge's save data, so a file made on an earlier run is still there. The bot makes its file in the first empty one and leaves the others alone. With all three in use `CreateFile` fails, saying so, and no button has been pressed on any of them. Erase one on the file select screen to make room.

`newgame.start_new_game`, which makes the `links_house` savestate, is these four steps one after another.

### Saving and quitting

Two more steps go back the other way, out of the game and into it again.

- `Reload` starts on the title screen: it leaves it, chooses the file the cursor is on (the game leaves it on the file just saved), or else the first in use, and answers where to start if the game asks. It is done once Link has been in control for three frames. The executor's `Revive` uses it after saving and quitting from the game over menu.
- `SaveAndQuit(start)` presses Select, which puts the save menu up wherever Link can act, moves the cursor down to save and quit, presses A, waits out the saving, and then is a `Reload`. It is how a [restart](world.md#restarts) is taken (issue 44).

What the real game was seen to do (from the castle and the sewers before the rescue, and on a seed after it): the save menu takes no notice of Down for nearly a second after Select, so Down and A are tapped every quarter second until they take. Saving takes about 140 frames before the title screen, and the whole of it about 500 to Link back in control. The game makes his health up to three hearts. Before Zelda is in the sanctuary the game does not ask where to start: from the castle it starts Link in his uncle's passage, and with Zelda following, where he was. At the very start of the game, in the house, Select does nothing; `SaveAndQuit` gives up after ten seconds without the game quitting.

### `anywhere`

A goal normally waits until Link can be moved before it is started or tested: nothing can be decided about a room until then. On the title screen that never comes. A goal made with `anywhere=True` is started and tested whatever is on screen. The four goals above have it, and so does the whole errand, which has to work its parts out on the title screen.

## Looking for a sword

The rest is played without knowing what is where. In the game as it was sold the chest holds the lamp and the uncle gives the sword and shield. A randomizer puts something else in both. So neither is written down anywhere in the bot as a thing to collect.

A `Check` is a place where something may be had, and what has to be done there: a region of the [world graph](world.md), and a chest to open, a room to fight through and pick up after (`fight=True`), a place to go into where arriving is what counts (`go=True`, as at the sanctuary), or someone to talk to. It says where and how, and never what.

```python
OPENING_CHECKS = (
    Check("links_house", chest=0),
    Check("secret_passage"),
    Check("secret_passage", chest=0),  # past the uncle, in his room
)
```

`find(graph, "sword", checks, finds)` is a goal that is met when Link has a sword, read from his inventory. Its parts are worked out when its turn comes, from what he has by then:

1. take the first check not yet made that the graph says can be reached with what Link has. Chests come last, opened only when no fight or talk is left that can be reached, unless `every_chest=True`. The opening sets it, so the house chest is always opened;
2. go to its region, with `go_to`;
3. make it, with `open_chest` or `talk_to`;
4. look again: a goal like this one, for the checks that are left.

Each check is made inside a `Noting` task, which reads what Link has before and after with [`changes`](interact.md) and writes the difference into `Finds`. That is the bot's record of what each place gave. It also notes the id of each item the game holds up over Link's head as it hands it over (`GameState.received`, from `$7E02D8`), which says exactly which item it was where the difference cannot: one rupee or five, a key, a progressive glove. The ids and their names are in [`itemids.py`](../src/alttp_bot/itemids.py), and the [location table](locations.md) uses them to set what the bot got beside a seed's spoiler log. After step 3 the test is only whether Link has a sword now. If no check gave one, the goal fails with "no check is left that can be reached, and Link has no sword".

Once the sword is had, `sweep` makes the checks left that can be reached, in order, so that none is passed by: with the randomizer any of them may hold what is needed later. A check that fails twice is given up on and the rest are made. It came from the [randomizer seeds](randomizer.md): Link starts those with a sword, so the search was met at once and the house chest, the uncle and the chest past him were all left. It also opens the chest past the uncle on the unrandomized game, which the bot used to walk by.

`talk_to(graph, region)` is new in [`goals.py`](../src/alttp_bot/goals.py): it talks to whoever is in the region's room, to the end of what they say, and lasts.

## How it was checked

Offline, [`tests/test_opening.py`](../tests/test_opening.py) runs the steps on a made-up console ([`tests/bootgame.py`](../tests/bootgame.py)) that has the title screen, the file select screen with its late marking of files, name entry, the bed and the save menu, deaf for its first frames: a file is made, named and started; the first empty one is chosen; a file in use is never started; with all three in use nothing is pressed. It also tests what `find` chooses to do next, and that a check's finding is read from the game.

Against the real game, [`tests/test_opening_live.py`](../tests/test_opening_live.py) empties the cartridge's save data, resets the console and plays, 20 times. Each run waits a different number of frames on the file select screen, which changes the game's random numbers from then on. Every run has to end in the passage with a sword, with file 1 made, and with the bot's own record saying the chest gave a lamp and the uncle a sword and a shield. The save data is put back afterwards. Emptying it is the test's doing: the bot itself only reads.

All 20 runs passed, with no deaths and nothing planned again. An earlier set of 20, which waited on the title screen instead, also passed and took between 4,433 and 4,834 frames each: about 400 to reach the file select screen, 200 to make and start the file, 1,600 for the opening, 240 for the chest, 1,800 to the passage and 560 with the uncle. Two more tests against the real game make three files one after another and then find no room for a fourth, and kill Link on the way to the castle: he wakes in his bed, leaves the opened chest alone, and gets the sword.

## What falls short

- **The name is one letter.** Nothing asks for more, and the name entry cursor is not read, so the bot could not spell a name it was given.
- **Only the first three checks are listed.** `OPENING_CHECKS` is written by hand. The checks belong in the world graph's data, one for every chest and person in the game, and that is still to do.
- **A check that can be reached is assumed to be worth making.** With two of them that is right. Later there will be many, and choosing between them is the randomizer's logic, which is not built.
- **Dying on the way was not seen.** The executor's [recovery after a death](goals.md#dying-and-being-somewhere-else) is tested on its own, and nothing killed Link in these runs, so the two were not seen together from a cold boot.
- **No scenario.** The [scenario harness](scenarios.md) starts every run from a savestate, and this starts from a reset. It is a test and a command and does not appear in `scenario list`.
