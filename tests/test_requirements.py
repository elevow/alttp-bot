"""The requirement language: parsing it, and answering it against a context."""

from dataclasses import dataclass, field

import pytest

from alttp_bot.requirements import (
    AnyOf,
    Call,
    Has,
    Helper,
    RequirementError,
    parse,
)


@dataclass
class Ctx:
    """A context that answers from plain sets."""

    items: dict[str, int] = field(default_factory=dict)
    helpers: dict[str, float] = field(default_factory=dict)
    """A helper's name to the highest number it holds for."""
    regions: set[str] = field(default_factory=set)
    places: dict[str, str] = field(default_factory=dict)

    def has(self, item: str, count: int) -> bool:
        return self.items.get(item, 0) >= count

    def helper(self, name: str, number: float | None) -> bool:
        return name in self.helpers and (number or 1) <= self.helpers[name]

    def region(self, name: str) -> bool:
        return name in self.regions

    def location(self, name: str) -> bool:
        return name == "Sanctuary"

    def complete(self, name: str) -> bool:
        return name == "Eastern Palace"

    def beat(self, boss: str) -> bool:
        return boss == "Armos Knights"

    def holds(self, place: str, item: str) -> bool:
        return self.places.get(place) == item

    def placed(self, item: str, places: tuple[str, ...]) -> bool:
        return any(self.places.get(place) == item for place in places)


def holds(text: str, ctx: Ctx) -> bool:
    return parse(text).holds_for(ctx)


def test_items_and_counts() -> None:
    ctx = Ctx(items={"Lamp": 1, "KeyD1": 3})
    assert holds("Lamp", ctx)
    assert not holds("Hookshot", ctx)
    assert holds("KeyD1*3", ctx)
    assert not holds("KeyD1*4", ctx)
    assert parse("KeyD1*3") == Has("KeyD1", 3)


def test_and_binds_tighter_than_or() -> None:
    ctx = Ctx(items={"Lamp": 1})
    assert holds("Lamp or Hookshot and Flippers", ctx)
    assert not holds("(Lamp or Hookshot) and Flippers", ctx)
    assert isinstance(parse("Lamp or Hookshot and Flippers"), AnyOf)


def test_not_true_and_false() -> None:
    ctx = Ctx()
    assert holds("true", ctx)
    assert not holds("false", ctx)
    assert holds("not Lamp", ctx)
    assert not holds("not true", ctx)


def test_helpers_with_and_without_a_number() -> None:
    ctx = Ctx(helpers={"has_sword": 2, "can_lift_rocks": 1})
    assert holds("can_lift_rocks", ctx)
    assert holds("has_sword(2)", ctx)
    assert not holds("has_sword(3)", ctx)
    assert parse("has_sword(2)") == Helper("has_sword", 2)


def test_calls() -> None:
    ctx = Ctx(
        items={"Crystal1": 1, "Crystal3": 1},
        regions={"Mire"},
        places={"Misery Mire Medallion": "Ether", "Turtle Rock - Compass Chest": "BigKeyD7"},
    )
    assert holds("region('Mire')", ctx)
    assert not holds("region('Palace of Darkness')", ctx)
    assert holds("location('Sanctuary') and complete('Eastern Palace')", ctx)
    assert holds("beat('Armos Knights')", ctx)
    assert holds("holds('Misery Mire Medallion', 'Ether')", ctx)
    assert not holds("holds('Misery Mire Medallion', 'Bombos')", ctx)
    assert holds(
        "placed('BigKeyD7', 'Turtle Rock - Chain Chomps', 'Turtle Rock - Compass Chest')", ctx
    )
    assert holds("count(2, 'Crystal1', 'Crystal2', 'Crystal3')", ctx)
    assert not holds("count(3, 'Crystal1', 'Crystal2', 'Crystal3')", ctx)


def test_names_with_quotes_inside() -> None:
    ctx = Ctx(regions={"Thieves' Town"})
    assert holds(r"region('Thieves\' Town')", ctx)
    assert str(parse(r"region('Thieves\' Town')")) == r"region('Thieves\' Town')"


def test_written_back_out_it_reads_the_same() -> None:
    text = "Lamp and (Hookshot or has_sword(2)) or not holds('X', 'Y') and KeyD1*3"
    once = parse(text)
    assert parse(str(once)) == once


def test_parts_walks_everything() -> None:
    parts = list(parse("Lamp and (region('Mire') or not can_fly)").parts())
    assert Has("Lamp", 1) in parts
    assert Helper("can_fly", None) in parts
    assert any(isinstance(part, Call) and part.kind == "region" for part in parts)


@pytest.mark.parametrize(
    "text",
    ["", "Lamp and", "(Lamp", "Lamp Hookshot", "region(Mire)", "nosuch('X')", "Lamp*", "@"],
)
def test_what_is_not_a_requirement_is_refused(text: str) -> None:
    with pytest.raises(RequirementError):
        parse(text)
