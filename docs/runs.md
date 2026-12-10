# Whole runs from power-on

A run is the bot playing on its own from a reset console, with no savestate and no help, the way a person would: make a file, get the sword, and go on from there. It is how a milestone is proved. `src/alttp_bot/fullrun.py` holds the runs; `alttp-bot run` plays them.

```sh
uv run alttp-bot run escape                         # one run
uv run alttp-bot run escape --repeat 10             # ten in a row, with a summary
uv run alttp-bot run escape --repeat 10 --save-all  # and keep a replay of every one, not just failures
```

## The runs

| run | from | to |
| --- | --- | --- |
| `escape` | power-on | Zelda taken to the sanctuary, and the priest's talk over |

The escape is the [opening](opening.md), then [freeing Zelda](castle.md), then taking her out through the sewers, as one goal. The three share what has been found, so the lamp from the cell chest is known to the escape. It is done when the game says Zelda is rescued.

## What a run does

1. It reads the cartridge's save data, then resets the console.
2. It plays the run's goal to its end, with no budget but the goal's own. Link may die five times; the game itself has no limit, so this is only there to stop a run that has gone wrong.
3. Every frame's buttons are recorded, with a log of what the bot saw, wanted and pressed.
4. It measures the run, as below, and saves a replay and a log for each failure, or for every run with `--save-all`.

Runs differ by how long the bot waits on the file select screen before choosing a file: 37 frames more for each run. That changes the game's random numbers, and so where enemies go and what they drop.

A run makes its file in the first empty one and never erases one, so it needs one empty. Before each run the save data is put back as it was found, and after the last it is left as it was found: the files the runs made are not kept.

## What is measured

- **Success:** the game says the run's end has been reached.
- **Time:** frames from the reset, at 60.1 a second, the rate of an NTSC console. The game keeps no clock of its own; the randomizer adds one, and this will be checked against it then.
- **Deaths:** times the game over screen came up.
- **Harm:** health lost, added up frame by frame once a file is started, in hearts. Health that comes back, from hearts, a fairy or the game putting Link back after a death, is not taken off.
- **Replans**, for a failure the goal that gave up, and the goals in hand when it did.

The summary gives the number that reached the end, and for those the range and middle of the times, the deaths and the harm. It is printed and written to `summary.txt` in the run's folder under `runs/`.

## Replays from power-on

A run's replay starts from power-on, not from a savestate, so it carries the save data the run started with. Playing it back puts that save data in, resets the console and presses the same buttons. The emulator is deterministic, so it ends exactly where the run did, which `alttp-bot replay` checks:

```sh
uv run alttp-bot replay runs/<folder>/escape-000-ok.replay.json
uv run alttp-bot replay runs/<folder>/escape-000-ok.replay.json --gif runs/escape.gif --gif-every 8
```

The game writes its file as it plays, so after a replay from power-on the save data is put back as it was found.

## How the escape was checked

Ten runs in a row from power-on, `alttp-bot run escape --repeat 10`, with nothing between them but the save data put back:

| run | reached the sanctuary | time | frames | deaths | hearts lost | replans |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | yes | 9:44 | 35,074 | 0 | 3.25 | 0 |
| 2 | yes | 9:35 | 34,558 | 0 | 4.75 | 0 |
| 3 | yes | 10:26 | 37,611 | 0 | 5.25 | 0 |
| 4 | yes | 13:04 | 47,119 | 2 | 13.00 | 2 |
| 5 | yes | 8:44 | 31,480 | 0 | 2.75 | 0 |
| 6 | yes | 10:03 | 36,257 | 0 | 5.50 | 0 |
| 7 | yes | 11:13 | 40,421 | 1 | 9.00 | 1 |
| 8 | yes | 12:08 | 43,749 | 1 | 8.00 | 1 |
| 9 | yes | 8:52 | 31,971 | 0 | 2.25 | 0 |
| 10 | yes | 11:46 | 42,408 | 2 | 12.50 | 2 |

10 of 10 reached the sanctuary, in 8:44 to 13:04, 10:26 in the middle. Link died six times in all, in four of the runs, and each time went on from where the game put him. He lost 2.25 to 13 hearts a run, 6.6 on average. The fastest was played back from its replay and turned into a GIF with `alttp-bot replay --gif`, and it ended exactly where the run did. The GIF is kept out of the repository with the rest of `runs/`, since it is the game's pictures.

`tests/test_fullrun_live.py` plays one run and checks its replay. The ten are left to the command: they take over an hour.

Two fixes came out of the batches before this one, which reached the sanctuary 8, 9 and 10 times in 10:

- **A resting keese held Link still.** After a death the flooded sewer's rats and keese were back. A [dodge](survival.md) looked ahead past where the walk turned, onto a keese resting on the floor, and its best answer was to stand still, which it did until the journey ran out of time. Twice in ten. Now, after a second of standing still for things that keep still, he walks on.
- **Left in the pit handler with no pit.** Once, going through a doorway with Zelda behind him, Link was left in the game's pit handler with its pit counter at 0. He could walk, but the bot read him as not able to act and waited for the rest of the run. [Acting](screens.md) now counts that.

The emulator is deterministic, so a run that nothing changed plays the same frame for frame. The batch before this one had the dodge let Link walk on at once, and the full test suite showed that cost him an extra death against a guard in the castle; waiting a second first put that right, and changed some of the fights here.

## What falls short

- **One kind of run.** The Eastern Palace will be the next.
- **Time is counted in frames.** The vanilla game has no clock. Every frame from the reset counts, lag frames and the file select screen with them: it is the time on a clock beside the console, not a speedrunner's timing.
- **Harm misses what is healed at once.** A heart picked up on the frame Link is hit would hide the hit.
- **The save data must have room.** With all three files in use a run stops at once, and says to erase one: the bot does not erase files.
