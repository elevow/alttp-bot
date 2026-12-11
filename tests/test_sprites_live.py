"""Sprites against the real game, in the castle fixtures. Run with `pytest --emulator`."""

import itertools

import pytest

from alttp_bot import memory_map as mm
from alttp_bot.catalogue import Category
from alttp_bot.control import step, wait_until
from alttp_bot.emulator import BizHawkEmulator, Button
from alttp_bot.fixtures import CASTLE, load_route
from alttp_bot.gamestate import GameState, Position, Screen, Sprite
from alttp_bot.states import StateLibrary
from alttp_bot.tracking import SpriteTracker
from alttp_bot.watch import events_in
from dumps import GUARD_VALUES, state

pytestmark = [pytest.mark.needs_emulator, pytest.mark.reference]


def at(emulator: BizHawkEmulator, fixtures: StateLibrary, name: str) -> GameState:
    fixtures.load(emulator, name)
    return GameState.read(emulator)


def listing(sprites: tuple[Sprite, ...]) -> list[tuple[str, tuple[int, int]]]:
    return [(sprite.name, sprite.position.xy) for sprite in sprites]


def play(emulator: BizHawkEmulator, inputs: list[Button]) -> list[GameState]:
    return [GameState.read(emulator)] + [step(emulator, buttons) for buttons in inputs]


def test_every_fixture_lists_its_sprites(emulator: BizHawkEmulator, fixtures: StateLibrary) -> None:
    # Each was checked by eye against a picture of the game when the route was made.
    gate = at(emulator, fixtures, "castle_gate")
    assert listing(gate.visible_sprites) == [("tutorial guard", (2048, 2192))]
    assert gate.enemies == () and gate.pickups == ()

    landed = at(emulator, fixtures, "secret_passage")
    assert landed.location.room == 0x0055
    assert landed.visible_sprites == ()
    assert listing(landed.sprites) == [
        ("uncle or priest or mantle", (2784, 2688)),
        ("green knife guard", (2880, 2896)),
        ("green knife guard", (2768, 2912)),
    ]

    uncle = at(emulator, fixtures, "castle_uncle")
    assert listing(uncle.visible_sprites) == [("uncle or priest or mantle", (2784, 2688))]
    assert uncle.has("sword") and uncle.has("shield")

    fight = at(emulator, fixtures, "castle_guard")
    assert listing(fight.visible_sprites) == [("green knife guard", (2898, 2892))]
    assert [(enemy.slot, enemy.health) for enemy in fight.enemies] == [(1, 4), (2, 2)]

    heart = at(emulator, fixtures, "castle_heart")
    assert listing(heart.visible_sprites) == [
        ("green knife guard", (2932, 2975)),
        ("heart", (2898, 2895)),
    ]
    assert listing(heart.pickups) == [("heart", (2898, 2895))]
    assert [sprite.category for sprite in heart.sprites] == [
        Category.NEUTRAL,
        Category.HOSTILE,
        Category.PICKUP,
    ]


def test_the_guard_dump_matches_the_real_game(
    emulator: BizHawkEmulator, fixtures: StateLibrary
) -> None:
    real = at(emulator, fixtures, "castle_guard")
    built = state(GUARD_VALUES)
    assert listing(real.sprites) == listing(built.sprites)
    assert [(s.kind, s.health, s.shape, s.state) for s in real.sprites] == [
        (s.kind, s.health, s.shape, s.state) for s in built.sprites
    ]
    assert (real.link.position, real.camera) == (built.link.position, built.camera)
    assert real.location == built.location
    assert real.inventory == built.inventory


def test_sprites_are_in_the_same_coordinates_as_link(
    emulator: BizHawkEmulator, fixtures: StateLibrary
) -> None:
    for name in ("castle_gate", "castle_uncle", "castle_guard", "castle_heart"):
        game = at(emulator, fixtures, name)
        for sprite in game.visible_sprites:
            assert sprite.position.plane is game.link.position.plane
            assert sprite.position.distance_to(game.link.position) < 200, (name, sprite.name)
            assert game.shows(sprite)
        if game.is_indoors:
            assert all(sprite.position.room == game.location.room for sprite in game.sprites)


def test_killing_a_guard_and_its_drop(emulator: BizHawkEmulator, fixtures: StateLibrary) -> None:
    fixtures.load(emulator, "castle_guard")
    fight = play(emulator, load_route(CASTLE).between("castle_guard", "castle_heart"))
    events = [e for e in events_in(fight) if e["kind"] in ("enemy_killed", "drop", "damage")]
    killed, dropped = events
    assert killed == {"kind": "enemy_killed", "sprite": "green knife guard", "slot": 2}
    assert (dropped["kind"], dropped["sprite"], dropped["slot"]) == ("drop", "heart", 2)
    # The heart appears where the guard died, a step from where it comes to rest.
    assert abs(dropped["x"] - 2898) < 12 and abs(dropped["y"] - 2895) < 12
    states = [game.sprite(2) for game in fight]
    dying = [sprite is not None and sprite.dying for sprite in states]
    assert 20 < sum(dying) < 80  # the death animation lasts a moment, then the slot is reused
    assert [len(game.enemies) for game in fight][:: len(fight) - 1] == [2, 1]
    assert fight[-1] == at(emulator, fixtures, "castle_heart")

    # Walking into the heart takes it: the slot empties and nothing was killed.
    took = [step(emulator, Button.RIGHT) for _ in range(40)]
    assert took[-1].pickups == ()
    assert [e["kind"] for e in events_in(took) if e["kind"] in ("enemy_killed", "drop")] == []


def test_measured_motion_matches_the_game(
    emulator: BizHawkEmulator, fixtures: StateLibrary
) -> None:
    fixtures.load(emulator, "castle_heart")
    tracker = SpriteTracker()
    seen: list[Sprite] = []
    guesses: dict[int, Position] = {}
    for frame in range(110):
        game = step(emulator)
        tracker.update(game)
        guard = game.sprite(1)
        assert guard is not None and guard.name == "green knife guard"
        seen.append(guard)
        motion = tracker.motion(guard)
        # Once the guard has walked steadily for a whole window, measuring agrees with the game.
        if motion.frames == 8 and guard.speed == (-0.75, 0.0) and abs(motion.dx + 0.75) < 0.01:
            guesses[frame] = tracker.predict(guard, 16)
    assert len(guesses) > 30
    # Where it was guessed to be 16 frames on is where it was, while it kept walking.
    first = min(guesses)
    assert seen[first + 16].speed == (-0.75, 0.0)
    assert abs(seen[first + 16].position.x - guesses[first].x) <= 1
    assert seen[first + 16].position.y == guesses[first].y
    # The heart lies still.
    heart = game.sprite(2)
    assert heart is not None and not tracker.motion(heart).moving


def test_a_guard_knocks_link_back(emulator: BizHawkEmulator, fixtures: StateLibrary) -> None:
    fixtures.load(emulator, "castle_guard")
    stand = play(emulator, [Button.NONE] * 150)
    assert [e for e in events_in(stand) if e["kind"] == "damage"] == [
        {"kind": "damage", "amount": 4}
    ]
    hit = next(i for i, game in enumerate(stand) if game.link.health == 20)
    thrown = stand[hit]
    assert thrown.screen is Screen.PLAY and not thrown.can_act
    assert thrown.link.recoil != 0 or thrown.link.action == mm.LINK_RECOIL
    assert thrown.link.position != stand[hit + 10].link.position  # moved with nothing pressed
    recovered = wait_until(emulator, lambda game: game.can_act, 120)
    assert recovered.link.invincible_timer >= 0 and recovered.link.health == 20


def test_falling_into_the_secret_passage(emulator: BizHawkEmulator, fixtures: StateLibrary) -> None:
    fixtures.load(emulator, "secret_bush")
    fall = play(emulator, load_route(CASTLE).between("secret_bush", "secret_passage"))
    seen = [screen for screen, _ in itertools.groupby(game.screen for game in fall)]
    assert seen == [Screen.PLAY, Screen.FALLING, Screen.PLAY]
    falling = [game for game in fall if game.screen is Screen.FALLING]
    assert not any(game.can_act for game in falling)
    assert {game.mode for game in falling} >= {mm.MODE_OVERWORLD, mm.MODE_FALL_IN}
    places = [e for e in events_in(fall) if e["kind"] == "place"]
    assert places == [{"kind": "place", "from": "overworld 1B", "to": "room 0055"}]
    # The bush Link lifted to find the hole was a sprite he carried.
    carried = [s for game in fall for s in game.sprites if s.state == mm.SPRITE_CARRIED]
    assert carried and {s.name for s in carried} == {"thrown item"}
