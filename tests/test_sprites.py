"""Sprites and ancillae, on memory built from values the real game held."""

from pathlib import Path

import pytest

from alttp_bot import catalogue
from alttp_bot import memory_map as mm
from alttp_bot.catalogue import Category
from alttp_bot.emulator import Button
from alttp_bot.fixtures import (
    CASTLE,
    CELLS,
    LAMP,
    ROUTES,
    THRONE,
    FixtureError,
    build_fixtures,
    load_route,
    missing_fixtures,
)
from alttp_bot.gamestate import GameState, Plane, Position
from alttp_bot.overlay import GREEN, RED, WHITE, Overlay, draw_world
from alttp_bot.states import StateLibrary
from alttp_bot.tracking import STILL, SpriteTracker
from alttp_bot.watch import events_between
from dumps import (
    GUARD_VALUES,
    HEART,
    HOUSE,
    KNIFE_GUARD,
    OUTSIDE_VALUES,
    ancilla,
    memory,
    sprite,
    state,
)
from toy import ToyEmulator


def game(*changes: dict[mm.Entry, int]) -> GameState:
    """The guard dump with some sprite or ancilla slots changed."""
    values = dict(GUARD_VALUES)
    for change in changes:
        values.update(change)
    return GameState.parse(memory(values))


GUARDS = game()


def test_sprites_are_read_from_their_slots() -> None:
    assert [s.slot for s in GUARDS.sprites] == [0, 1, 2]
    uncle, far_guard, guard = GUARDS.sprites
    assert (guard.kind, guard.name, guard.category) == (0x4B, "green knife guard", Category.HOSTILE)
    assert guard.position == Position(Plane.UNDERWORLD, 2898, 2892)
    assert (guard.health, guard.state, guard.layer, guard.height) == (2, mm.SPRITE_ACTIVE, 0, 0)
    assert guard.hostile and guard.alive and not guard.dying and not guard.pickup
    assert far_guard.speed == (0.75, 0.0)
    assert (uncle.name, uncle.category) == ("uncle or priest or mantle", Category.NEUTRAL)
    assert GUARDS.sprite(2) is guard
    assert GUARDS.sprite(7) is None
    assert HOUSE.sprites == ()


def test_speeds_are_signed() -> None:
    walking = game(sprite(1, KNIFE_GUARD, 2970, 2975, speed=(-12, 4))).sprite(1)
    assert walking is not None and walking.speed == (-0.75, 0.25)


def test_hitboxes_use_the_shape_the_sprite_names() -> None:
    guard = GUARDS.sprite(2)
    assert guard is not None
    assert guard.shape == 0x12
    assert guard.box == (2900, 2889, 12, 17)
    assert guard.centre == Position(Plane.UNDERWORLD, 2906, 2897)
    # A sprite off the ground is touched higher up the picture.
    jumping = game(sprite(2, KNIFE_GUARD, 2898, 2892, shape=0x12, z=10)).sprite(2)
    assert jumping is not None and jumping.box == (2900, 2879, 12, 17)
    heart = game(sprite(2, HEART, 2898, 2895, shape=0x04)).sprite(2)
    assert heart is not None and heart.box == (2892, 2887, 20, 24)
    # Only the low five bits pick the shape; the rest are other settings.
    assert game(sprite(2, HEART, 0, 0, shape=0x44)).sprites[2].shape == 0x04
    assert len(catalogue.HITBOXES) == 32


def test_what_is_in_the_picture() -> None:
    assert [s.slot for s in GUARDS.visible_sprites] == [2]
    assert [s.slot for s in GUARDS.enemies] == [1, 2]
    assert GUARDS.pickups == ()
    with_heart = game(sprite(2, HEART, 2898, 2895, shape=0x04))
    assert [s.name for s in with_heart.pickups] == ["heart"]
    assert [s.slot for s in with_heart.enemies] == [1]
    # A sprite half out of the picture still shows.
    edge = game(sprite(5, HEART, GUARDS.camera[0] - 10, GUARDS.camera[1] + 40, shape=0x04))
    assert edge.shows(edge.sprites[-1])
    # The mirror portal the game keeps in the last slot outdoors is never on screen.
    outside = state(OUTSIDE_VALUES)
    portal = GameState.parse(memory({**OUTSIDE_VALUES, **sprite(15, 0x6C, 0, 8)})).sprites[0]
    assert portal.name == "mirror portal" and not outside.shows(portal)


def test_states_of_a_slot() -> None:
    dying = game(sprite(2, KNIFE_GUARD, 2898, 2892, state=mm.SPRITE_DYING)).sprite(2)
    assert dying is not None and dying.dying and not dying.alive
    assert game(sprite(2, KNIFE_GUARD, 0, 0, state=mm.SPRITE_DYING)).enemies == (GUARDS.sprites[1],)
    carried = game(sprite(3, 0xEC, 2434, 1709, state=mm.SPRITE_CARRIED)).sprite(3)
    assert carried is not None and carried.alive and carried.category is Category.INTERACTIVE
    spawning = game(sprite(3, KNIFE_GUARD, 0, 0, state=mm.SPRITE_SPAWNING)).sprite(3)
    assert spawning is not None and not spawning.alive and not spawning.dying
    assert game(sprite(2, KNIFE_GUARD, 0, 0, state=mm.SPRITE_EMPTY)).sprite(2) is None


def test_ancillae() -> None:
    (blanket,) = HOUSE.ancillae
    assert (blanket.slot, blanket.kind, blanket.name) == (0, 0x20, "blanket")
    assert blanket.position == Position(Plane.UNDERWORLD, 2360, 8546)
    assert GUARDS.ancillae[0].name == "blanket"  # the dump is built on the house
    arrow = game(ancilla(0, 0, 0, 0), ancilla(3, 0x09, 2900, 2890)).ancillae
    assert [(a.slot, a.name) for a in arrow] == [(3, "arrow")]


def test_catalogue() -> None:
    assert len(catalogue.SPRITE_NAMES) == 0xF3
    assert catalogue.sprite_name(0x41) == "blue guard"
    assert catalogue.sprite_name(0xF8) == "sprite F8"
    assert catalogue.sprite_category(0xF8) is Category.UNKNOWN
    assert catalogue.ancilla_name(0x07) == "bomb"
    assert catalogue.ancilla_name(0xEE) == "ancilla EE"
    for kind, category in (
        (0x3F, Category.NEUTRAL),  # the guard at the castle gate, who only talks
        (0x4B, Category.HOSTILE),
        (0x6D, Category.HOSTILE),  # rat
        (0x83, Category.HOSTILE),  # green eyegore
        (0x53, Category.HOSTILE),  # armos knight
        (0x76, Category.NEUTRAL),  # Zelda
        (0xD8, Category.PICKUP),
        (0xE4, Category.PICKUP),  # small key
        (0xEA, Category.PICKUP),  # heart container
        (0xEC, Category.INTERACTIVE),  # a pot or bush being carried
        (0x1E, Category.INTERACTIVE),  # crystal switch
    ):
        assert catalogue.sprite_category(kind) is category, f"{kind:02X}"
    # Every kind has exactly one category.
    for kind in range(0xF3):
        assert catalogue.sprite_category(kind) is not Category.UNKNOWN


def test_describe_lists_sprites_and_ancillae() -> None:
    lines = GUARDS.describe().splitlines()
    assert "sprite   0: uncle or priest or mantle (73) at (2784,2688)  neutral, off screen" in lines
    assert (
        "sprite   1: green knife guard (4B) at (2970,2975)  hostile, health 4, off screen" in lines
    )
    assert "sprite   2: green knife guard (4B) at (2898,2892)  hostile, health 2" in lines
    assert HOUSE.describe().splitlines()[-1] == "ancilla  0: blanket (20) at (2360,8546)"


def test_enemy_killed_and_drop_events() -> None:
    dying = game(sprite(2, KNIFE_GUARD, 2898, 2892, state=mm.SPRITE_DYING, shape=0x12))
    heart = game(sprite(2, HEART, 2898, 2895, shape=0x04))
    assert events_between(GUARDS, GUARDS) == []
    assert events_between(GUARDS, dying) == [
        {"kind": "enemy_killed", "sprite": "green knife guard", "slot": 2}
    ]
    assert events_between(dying, dying) == []  # reported once, not on every dying frame
    assert events_between(dying, heart) == [
        {"kind": "drop", "sprite": "heart", "slot": 2, "x": 2898, "y": 2895}
    ]
    assert events_between(heart, heart) == []
    # Taking the heart, or a guard leaving its slot, is not a kill.
    assert events_between(heart, game(sprite(2, HEART, 0, 0, state=mm.SPRITE_EMPTY))) == []
    # A room's sprites arriving with the room are not drops or kills.
    arrived = [e["kind"] for e in events_between(HOUSE, heart)]
    assert "drop" not in arrived and "enemy_killed" not in arrived


def test_tracker_measures_how_sprites_move() -> None:
    tracker = SpriteTracker(window=4)
    assert tracker.motion(GUARDS.sprites[1]) == STILL
    for frame in range(6):
        now = game(sprite(1, KNIFE_GUARD, 2970 - 3 * frame, 2975 + frame, health=4))
        tracker.update(now)
    walker, still = now.sprite(1), now.sprite(2)
    assert walker is not None and still is not None
    motion = tracker.motion(walker)
    assert (motion.dx, motion.dy, motion.frames, motion.moving) == (-3.0, 1.0, 4, True)
    assert tracker.predict(walker, 10) == walker.position.moved(-30, 10)
    assert not tracker.motion(still).moving and tracker.motion(still).frames == 4
    assert tracker.predict(still, 10) == still.position

    # States taken several frames apart still give pixels per frame.
    tracker.update(game(sprite(1, KNIFE_GUARD, 2955 - 12, 2980, health=4)), frames=4)
    assert tracker.motion(walker).dx == -3.0


def test_tracker_forgets_a_reused_slot_and_a_left_room() -> None:
    tracker = SpriteTracker()
    for frame in range(4):
        tracker.update(game(sprite(2, KNIFE_GUARD, 2898 + frame, 2892)))
    heart = game(sprite(2, HEART, 2898, 2895))
    tracker.update(heart)
    assert tracker.motion(heart.sprites[2]) == STILL  # a new thing in the old slot

    for frame in range(4):
        tracker.update(game(sprite(1, KNIFE_GUARD, 2970 + frame, 2975)))
    assert tracker.motion(GUARDS.sprites[1]).moving
    next_room = game({mm.ROOM: 0x0065}, sprite(1, KNIFE_GUARD, 3100, 3200))
    tracker.update(next_room)
    assert tracker.motion(next_room.sprites[1]) == STILL


class Recorder:
    def __init__(self) -> None:
        self.requests: list[list[tuple[object, ...]]] = []

    def request(self, commands: object, timeout: float | None = None) -> list[str]:
        self.requests.append([tuple(command) for command in commands])  # type: ignore[attr-defined]
        return []


def test_overlay_draws_sprite_boxes_and_names() -> None:
    drawer = Recorder()
    overlay = Overlay(drawer)
    with_heart = game(sprite(1, HEART, 2760, 2900, shape=0x04))
    draw_world(overlay, with_heart)
    overlay.flush()
    drawn = drawer.requests[0][1:]
    cx, cy = with_heart.camera
    boxes = [command for command in drawn if command[0] == "draw_box"]
    texts = [command for command in drawn if command[0] == "draw_text"]
    # Link in white, the guard in red, the heart in green; the uncle is out of the picture.
    assert [command[5] for command in boxes[:3]] == [f"{c:08X}" for c in (WHITE, GREEN, RED)]
    assert boxes[2][1:5] == (2900 - cx, 2889 - cy, 2900 - cx + 11, 2889 - cy + 16)
    assert [command[5] for command in texts] == ["heart", "green knife guard"]
    assert texts[1][1:3] == (2900 - cx, 2889 - cy + 18)
    assert len(boxes) == 3  # the dump's one ancilla is far outside the picture

    quiet = Overlay(drawer, layers=["goals"])
    draw_world(quiet, with_heart)
    quiet.flush()
    assert len(drawer.requests) == 1


def test_route_file() -> None:
    route = load_route(CASTLE)
    assert route.start == "links_house"
    names = [point.name for point in route.checkpoints]
    assert names == [
        "house_door",
        "castle_gate",
        "secret_bush",
        "secret_passage",
        "castle_uncle",
        "castle_guard",
        "castle_heart",
        "castle_courtyard",
        "castle_door",
        "castle_hall",
        "castle_west",
        "castle_rampart",
    ]
    frames = [point.frame for point in route.checkpoints]
    assert frames == sorted(frames) and frames[-1] == route.frames
    assert route.end == ("overworld 1B", 1832, 1579)
    assert len(route.between("castle_guard", "castle_heart")) == 4932 - 4796

    # A route can start from a savestate that an earlier route makes.
    throne = load_route(THRONE)
    assert throne.start == "castle_hall" and ROUTES.index(THRONE) > ROUTES.index(CASTLE)
    assert [point.name for point in throne.checkpoints] == ["castle_throne"]
    assert throne.checkpoints[0].frame == throne.frames and throne.end[0] == "room 0051"
    cells = load_route(CELLS)
    assert cells.start == "castle_hall" and ROUTES.index(CELLS) > ROUTES.index(CASTLE)
    assert [point.name for point in cells.checkpoints] == ["castle_cells", "castle_cells_key"]
    assert cells.checkpoints[-1].frame == cells.frames and cells.end[0] == "room 0072"
    lamp = load_route(LAMP)
    assert lamp.start == "links_house" and ROUTES.index(LAMP) > ROUTES.index(CASTLE)
    assert [point.name for point in lamp.checkpoints] == ["passage_lamp"]
    assert lamp.checkpoints[0].frame == lamp.frames and lamp.end[0] == "room 0055"
    assert route.between("castle_gate", "castle_gate") == []
    assert all(isinstance(buttons, Button) for buttons, _ in route.inputs)
    with pytest.raises(FixtureError, match="no checkpoint called 'moon'"):
        route.checkpoint("moon")


def test_fixtures_are_not_kept_when_the_route_goes_wrong(tmp_path: Path) -> None:
    # The toy is not the game, so the castle route cannot end where it should.
    toy = ToyEmulator()
    library = StateLibrary(tmp_path)
    library.save(toy, "links_house")
    assert len(missing_fixtures(library, load_route(CASTLE))) == 12
    with pytest.raises(FixtureError, match="the castle route should end at overworld 1B"):
        build_fixtures(toy, library)
    assert [entry.name for entry in library.entries()] == ["links_house"]
    assert not (tmp_path / ".building").exists()
