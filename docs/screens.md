# Screens, waiting, and events

Three things sit on top of the [game state](gamestate.md): knowing what kind of screen the game is showing, waiting for the game to get somewhere, and knowing what just happened.

## What screen is this?

`game.screen` says what a button press would do right now. It is worked out from the game's mode, its submode, and what Link is doing.

| `Screen` | When | Checked on the real game |
|---|---|---|
| `TITLE` | The title screen and the story that plays if it is left alone | yes |
| `FILE_SELECT` | Choosing, copying or erasing a file, and choosing where to start | choosing a file only |
| `NAME_ENTRY` | Naming a new file | yes |
| `LOADING` | A saved game is being loaded | yes |
| `PLAY` | Link is in a room or outside and the game is running him | yes |
| `DIALOG` | A text box is up | yes |
| `ITEM_MENU` | The item menu | yes |
| `MAP` | The dungeon map, the overworld map, or the flute's map | no |
| `SAVE_MENU` | The save-and-quit menu, or the game saving and quitting | yes |
| `TRANSITION` | The game is busy changing the room or the screen | through an outside door only |
| `FALLING` | Link is falling into a pit, or landing from one | into a hole outside only |
| `DYING` | Health ran out and the death animation is playing | yes |
| `GAME_OVER` | The menu after dying | yes |
| `CUTSCENE` | The game is moving Link or showing something, such as an item held up | yes |
| `UNKNOWN` | A mode the game does not use, or memory not set up yet just after power-on | after power-on |

The rows marked "no" follow the game's own mode tables in the [disassembly](memory-map.md) and have not been seen on the real game yet, because no savestate so far reaches them. Pressing Select in the house at the start of the game does not open the save menu; later, wherever Link can act, it does (issue 44).

`game.can_act` is the question most code wants answered: would the game act on a button press this frame, as Link? It is true only on the `PLAY` screen, and false there too while Link is out of the player's hands: thrown back, reeling from a hit, in the air hopping off a ledge, or at a pit's edge. The game can leave Link in its pit handler with no pit near, after a doorway in Hyrule Castle; with its pit counter at 0 he walks as ever, and that counts as acting. In one run from power-on the bot waited there, with Zelda behind him, for the rest of the run: some 18 minutes of game time. Blinking after a hit does not stop him acting.

```python
if game.can_act:
    ...  # choose buttons
elif game.screen is Screen.DIALOG:
    ...  # get past the text
```

## Waiting

[`control.py`](../src/alttp_bot/control.py) steps the game until something is true. Every wait has a limit in frames, so code that is wrong about the game fails with a message and does not hang.

```python
from alttp_bot.control import advance_dialog, wait_for_control, wait_until

outside = wait_until(emulator, lambda game: not game.is_indoors, buttons=Button.DOWN)
after_text = advance_dialog(emulator)
ready = wait_for_control(emulator)
```

| Function | What it does |
|---|---|
| `step(emulator, buttons, frames=1)` | Run frames and return the state after them |
| `wait_until(emulator, test, timeout=600, buttons=NONE, what="")` | Hold `buttons` until `test(game)` is true. Runs no frame if it is true already |
| `tap_until(emulator, button, test, timeout=600, what="")` | The same, pressing the button again and again: 2 frames down, 6 up |
| `advance_dialog(emulator, timeout=3600)` | Press A until the text box is gone |
| `wait_for_control(emulator, timeout=3600)` | Wait until Link can act, getting past any text that comes up on the way |

Each returns the `GameState` it stopped on. When the limit runs out they raise `WaitTimeout`, which says what was waited for and where the game was instead, and carries that state as `.state`:

```
waited 30 frames for a text box; the game is on the play screen, mode 07/00, at room 0104
```

### Text boxes

`advance_dialog` does not read the text. It presses A until the box closes and stops pressing on that frame, so the press never reaches Link and makes him talk to someone again. Where the text asks a question, this takes the answer the game offers first. That is right for the game-over menu, whose first answer is to save and continue, and will be wrong somewhere; code that meets a real choice has to handle it itself.

A text box stays up for as long as nothing is pressed, so a bot that ignores one waits for ever.

## Events

A `Watcher` is given each state in turn and says what happened since the one before:

```python
from alttp_bot.watch import Watcher

watcher = Watcher(game)
...
for event in watcher.update(next_game):
    if event["kind"] == "damage":
        ...
```

| Kind | Details | Meaning |
|---|---|---|
| `screen` | `from`, `to` | The kind of screen changed, such as play to dialog |
| `place` | `from`, `to` | Link arrived in a different room or overworld screen |
| `damage` | `amount` | Health went down, in eighths of a heart |
| `heal` | `amount` | Health went up |
| `died` | | Health ran out. Reported once, on the first frame of dying |
| `item` | `item`, `from`, `to` | An inventory slot changed. This is what was actually received |
| `key` | `keys` | A small key was picked up; `keys` is how many are held now |
| `key_used` | `keys` | A small key was spent |

`events_in(states)` gives every event in a list of states, and `events_between(before, after)` compares just two. The [run log](debugging.md) records the same events.

A change of place is reported when Link arrives, not on the way. While the game loads the next area it briefly names a screen he never stands on, so the watcher remembers the last place he really stood and compares against that.

Two more events, `enemy_killed` and `drop`, come from the [sprites](sprites.md#events) in the room.

## How these were checked

Under `pytest --emulator --reference` the real game is walked out of the front door, to the chest and through its text, off the ledge below the house, through the item menu, and to its death and the game-over menu. Each walk is classified on every frame. Three of them are also kept as [hand-built memory](gamestate.md#testing-code-that-reads-the-state), frame for frame, so the classification is tested without the emulator too.

Nothing in Link's house can hurt him, so the death is set up by asking the game to take a heart three times, through the memory address an enemy's touch writes to. From there on it is the game's own damage, death and game-over code that runs. Link is not thrown back by that, as he would be by a real enemy. Being knocked back is checked separately, by standing next to a knife guard in the [castle fixtures](sprites.md#the-castle-fixtures) until it strikes, and so is falling down the hole into the secret passage.
