"""The requirement language: what it takes to reach a place, written as text.

    Lamp and (Hookshot or Flippers)
    KeyD1*6                         six of an item
    can_lift_rocks                  a helper, as `itemlogic.Inventory` has them
    has_sword(2)                    a helper with a number: a sword of level 2 or more
    region('Misery Mire')           the region can be entered
    location('Sanctuary')           the place can be had
    complete('Eastern Palace')      the region's end can be reached (a dungeon's boss)
    beat('Armos Knights')           the boss can be beaten
    holds('Misery Mire Medallion', 'Ether')   the place holds that item
    placed('BigKeyD7', 'Turtle Rock - Compass Chest', ...)   the item is in one of them
    count(7, 'Crystal1', ..., 'Crystal7')     at least 7 of these
    true, false, not, and, or, ( )

An item is a name that starts with a capital: the item randomizer's names
(`itemids`), and the events it adds (RescueZelda, DefeatAgahnim, ...). A helper
starts with a small letter. `and` binds tighter than `or`.

`parse` turns the text into a `Requirement`, which a `Context` answers: the
context knows what Link has and where things are. This module knows nothing of
either.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol


class RequirementError(ValueError):
    """The text is not a requirement."""


class Context(Protocol):
    """What a requirement is answered against."""

    def has(self, item: str, count: int) -> bool: ...
    def helper(self, name: str, number: float | None) -> bool: ...
    def region(self, name: str) -> bool: ...
    def location(self, name: str) -> bool: ...
    def complete(self, name: str) -> bool: ...
    def beat(self, boss: str) -> bool: ...
    def holds(self, place: str, item: str) -> bool: ...
    def placed(self, item: str, places: tuple[str, ...]) -> bool: ...


class Requirement:
    def holds_for(self, context: Context) -> bool:
        raise NotImplementedError

    def parts(self) -> Iterator[Requirement]:
        """It and everything in it."""
        yield self


@dataclass(frozen=True)
class Always(Requirement):
    value: bool

    def holds_for(self, context: Context) -> bool:
        return self.value

    def __str__(self) -> str:
        return "true" if self.value else "false"


@dataclass(frozen=True)
class Has(Requirement):
    item: str
    count: int = 1

    def holds_for(self, context: Context) -> bool:
        return context.has(self.item, self.count)

    def __str__(self) -> str:
        return self.item if self.count == 1 else f"{self.item}*{self.count}"


@dataclass(frozen=True)
class Helper(Requirement):
    name: str
    number: float | None = None

    def holds_for(self, context: Context) -> bool:
        return context.helper(self.name, self.number)

    def __str__(self) -> str:
        if self.number is None:
            return self.name
        return f"{self.name}({self.number:g})"


CALLS = ("region", "location", "complete", "beat", "holds", "placed", "count")


@dataclass(frozen=True)
class Call(Requirement):
    """One of `CALLS`, with its names. For `count`, `number` is how many."""

    kind: str
    names: tuple[str, ...]
    number: int = 0

    def holds_for(self, context: Context) -> bool:
        kind, names = self.kind, self.names
        if kind == "region":
            return context.region(names[0])
        if kind == "location":
            return context.location(names[0])
        if kind == "complete":
            return context.complete(names[0])
        if kind == "beat":
            return context.beat(names[0])
        if kind == "holds":
            return context.holds(names[0], names[1])
        if kind == "placed":
            return context.placed(names[0], names[1:])
        return sum(context.has(name, 1) for name in names) >= self.number

    def __str__(self) -> str:
        quoted = ", ".join("'" + name.replace("'", "\\'") + "'" for name in self.names)
        if self.kind == "count":
            return f"count({self.number}, {quoted})"
        return f"{self.kind}({quoted})"


@dataclass(frozen=True)
class Not(Requirement):
    part: Requirement

    def holds_for(self, context: Context) -> bool:
        return not self.part.holds_for(context)

    def parts(self) -> Iterator[Requirement]:
        yield self
        yield from self.part.parts()

    def __str__(self) -> str:
        return f"not {_wrapped(self.part)}"


@dataclass(frozen=True)
class All(Requirement):
    each: tuple[Requirement, ...]

    def holds_for(self, context: Context) -> bool:
        return all(part.holds_for(context) for part in self.each)

    def parts(self) -> Iterator[Requirement]:
        yield self
        for part in self.each:
            yield from part.parts()

    def __str__(self) -> str:
        return " and ".join(_wrapped(part) for part in self.each)


@dataclass(frozen=True)
class AnyOf(Requirement):
    each: tuple[Requirement, ...]

    def holds_for(self, context: Context) -> bool:
        return any(part.holds_for(context) for part in self.each)

    def parts(self) -> Iterator[Requirement]:
        yield self
        for part in self.each:
            yield from part.parts()

    def __str__(self) -> str:
        return " or ".join(_wrapped(part) for part in self.each)


def _wrapped(part: Requirement) -> str:
    return f"({part})" if isinstance(part, (All, AnyOf)) else str(part)


_TOKEN = re.compile(
    r"\s*(?:(?P<str>'(?:[^'\\]|\\.)*')|(?P<num>\d+(?:\.\d+)?)|(?P<word>[A-Za-z_]\w*)|(?P<op>[()*,]))"
)


def _tokens(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    at = 0
    while text[at:].strip():
        match = _TOKEN.match(text, at)
        if match is None:
            raise RequirementError(f"cannot read {text[at : at + 20]!r} in {text!r}")
        at = match.end()
        kind = match.lastgroup or ""
        value = match.group(kind)
        if kind == "str":
            value = re.sub(r"\\(.)", r"\1", value[1:-1])
        found.append((kind, value))
    return found


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _tokens(text)
        self.at = 0

    def peek(self) -> tuple[str, str]:
        return self.tokens[self.at] if self.at < len(self.tokens) else ("end", "")

    def take(self, value: str | None = None) -> tuple[str, str]:
        token = self.peek()
        if token[0] == "end" or (value is not None and token[1] != value):
            wanted = repr(value) if value else "more"
            raise RequirementError(f"wanted {wanted} in {self.text!r}")
        self.at += 1
        return token

    def whole(self) -> Requirement:
        found = self.any_of()
        if self.peek()[0] != "end":
            raise RequirementError(f"{self.peek()[1]!r} is left over in {self.text!r}")
        return found

    def any_of(self) -> Requirement:
        parts = [self.all_of()]
        while self.peek() == ("word", "or"):
            self.take()
            parts.append(self.all_of())
        return parts[0] if len(parts) == 1 else AnyOf(tuple(parts))

    def all_of(self) -> Requirement:
        parts = [self.negated()]
        while self.peek() == ("word", "and"):
            self.take()
            parts.append(self.negated())
        return parts[0] if len(parts) == 1 else All(tuple(parts))

    def negated(self) -> Requirement:
        if self.peek() == ("word", "not"):
            self.take()
            return Not(self.negated())
        return self.atom()

    def atom(self) -> Requirement:
        kind, value = self.take()
        if value == "(":
            inner = self.any_of()
            self.take(")")
            return inner
        if kind != "word":
            raise RequirementError(f"{value!r} cannot start a requirement in {self.text!r}")
        if value in ("true", "false"):
            return Always(value == "true")
        if value in CALLS:
            return self.call(value)
        if value[0].isupper():
            count = 1
            if self.peek() == ("op", "*"):
                self.take()
                count = int(self.number(whole=True))
            return Has(value, count)
        if self.peek() == ("op", "("):
            self.take()
            number = float(self.number())
            self.take(")")
            return Helper(value, number)
        return Helper(value)

    def call(self, kind: str) -> Requirement:
        self.take("(")
        number = 0
        if kind == "count":
            number = int(self.number(whole=True))
            self.take(",")
        names = [self.name()]
        while self.peek() == ("op", ","):
            self.take()
            names.append(self.name())
        self.take(")")
        wanted = {"holds": 2, "region": 1, "location": 1, "complete": 1, "beat": 1}
        if kind in wanted and len(names) != wanted[kind]:
            raise RequirementError(f"{kind} takes {wanted[kind]} name(s) in {self.text!r}")
        return Call(kind, tuple(names), number)

    def number(self, whole: bool = False) -> str:
        kind, value = self.take()
        if kind != "num" or (whole and not value.isdigit()):
            wanted = "a whole number" if whole else "a number"
            raise RequirementError(f"wanted {wanted}, not {value!r}, in {self.text!r}")
        return value

    def name(self) -> str:
        kind, value = self.take()
        if kind != "str":
            raise RequirementError(f"wanted a quoted name, not {value!r}, in {self.text!r}")
        return value


def parse(text: str) -> Requirement:
    """Read a requirement. See the module's docstring for the language."""
    return _Parser(text).whole()
