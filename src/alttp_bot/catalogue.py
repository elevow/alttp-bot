"""What each kind of sprite and ancilla is: its name, and what it means to Link.

Sprites are the things in a room that move or can be touched: enemies, people,
pickups, switches. Ancillae are short-lived effects and thrown or fired things:
arrows, bombs, sparkles.

The names are the ones the disassembly gives each kind's routine. The category of
each sprite is this project's own tagging; docs/sprites.md says which kinds have
been seen on the real game. The hitbox shapes are the game's own table, at
`SetupSpriteHitbox` in the disassembly's bank_06.asm.
"""

import enum


class Category(enum.Enum):
    HOSTILE = "hostile"  # hurts Link, or is part of something that does
    NEUTRAL = "neutral"  # people and scenery that do no harm
    PICKUP = "pickup"  # taken by walking into it
    INTERACTIVE = "interactive"  # pushed, pulled, lifted, struck or stood on
    UNKNOWN = "unknown"  # a number the game has no sprite for


SPRITE_NAMES: tuple[str, ...] = (
    "raven",  # 00
    "vulture",  # 01
    "stalfos head",  # 02
    "null",  # 03
    "correct pull switch",  # 04
    "unused correct pull switch",  # 05
    "wrong pull switch",  # 06
    "unused wrong pull switch",  # 07
    "octorok",  # 08
    "moldorm",  # 09
    "octorok 4way",  # 0A
    "cucco",  # 0B
    "octorok stone",  # 0C
    "buzzblob",  # 0D
    "snapdragon",  # 0E
    "octoballoon",  # 0F
    "octoballoon baby",  # 10
    "hinox",  # 11
    "moblin",  # 12
    "mini helmasaur",  # 13
    "thieves town grate",  # 14
    "antifairy",  # 15
    "sahasrahla or aginah",  # 16
    "bush hoarder",  # 17
    "mini moldorm",  # 18
    "poe",  # 19
    "smithy",  # 1A
    "arrow",  # 1B
    "statue",  # 1C
    "flute quest",  # 1D
    "crystal switch",  # 1E
    "sick kid",  # 1F
    "sluggula",  # 20
    "water switch",  # 21
    "ropa",  # 22
    "red bari",  # 23
    "blue bari",  # 24
    "talking tree",  # 25
    "hardhat beetle",  # 26
    "deadrock",  # 27
    "storyteller",  # 28
    "adult",  # 29
    "sweeping lady",  # 2A
    "hobo",  # 2B
    "lumberjacks",  # 2C
    "neckless man",  # 2D
    "flute kid",  # 2E
    "race game lady",  # 2F
    "race game guy",  # 30
    "fortune teller",  # 31
    "arguing brothers",  # 32
    "rupee pull",  # 33
    "young snitch",  # 34
    "innkeeper",  # 35
    "witch",  # 36
    "waterfall",  # 37
    "eye statue",  # 38
    "locksmith",  # 39
    "magic bat",  # 3A
    "bonk item",  # 3B
    "kid in kak",  # 3C
    "old snitch",  # 3D
    "rock hoarder",  # 3E
    "tutorial guard",  # 3F
    "lightning gate",  # 40
    "blue guard",  # 41
    "green guard",  # 42
    "red spear guard",  # 43
    "bluesain bolt",  # 44
    "usain bolt",  # 45
    "blue archer",  # 46
    "green bush guard",  # 47
    "red javelin guard",  # 48
    "red bush guard",  # 49
    "bomb guard",  # 4A
    "green knife guard",  # 4B
    "geldman",  # 4C
    "toppo",  # 4D
    "popo",  # 4E
    "popo",  # 4F
    "cannonball",  # 50
    "armos statue",  # 51
    "king zora",  # 52
    "armos knight",  # 53
    "lanmolas",  # 54
    "zora or fireball",  # 55
    "walking zora",  # 56
    "desert statue",  # 57
    "crab",  # 58
    "lost woods bird",  # 59
    "lost woods squirrel",  # 5A
    "spark clockwise",  # 5B
    "spark counterclockwise",  # 5C
    "roller vertical down first",  # 5D
    "roller vertical up first",  # 5E
    "roller horizontal right first",  # 5F
    "roller horizontal left first",  # 60
    "beamos",  # 61
    "mastersword",  # 62
    "debirando pit",  # 63
    "debirando",  # 64
    "archery guy",  # 65
    "wall cannon vertical left",  # 66
    "wall cannon vertical right",  # 67
    "wall cannon horizontal top",  # 68
    "wall cannon horizontal bottom",  # 69
    "ball n chain",  # 6A
    "cannonball or cannon trooper",  # 6B
    "mirror portal",  # 6C
    "rat or cricket",  # 6D
    "rope",  # 6E
    "keese",  # 6F
    "helmasaur king fireball",  # 70
    "leever",  # 71
    "fairy pond trigger",  # 72
    "uncle or priest or mantle",  # 73
    "running man",  # 74
    "bottle merchant",  # 75
    "zelda",  # 76
    "antifairy",  # 77
    "sahasrahlas wife",  # 78
    "bee",  # 79
    "agahnim",  # 7A
    "agahnims balls",  # 7B
    "green stalfos",  # 7C
    "big spike",  # 7D
    "firebar clockwise",  # 7E
    "firebar counterclockwise",  # 7F
    "firesnake",  # 80
    "hover",  # 81
    "antifairy circle",  # 82
    "green eyegore or green mimic",  # 83
    "red eyegore or red mimic",  # 84
    "yellow stalfos",  # 85
    "kodongo",  # 86
    "kodongo fire",  # 87
    "mothula",  # 88
    "mothula beam",  # 89
    "spike block",  # 8A
    "gibdo",  # 8B
    "arrghus",  # 8C
    "arrghi",  # 8D
    "terrorpin",  # 8E
    "blob",  # 8F
    "wallmaster",  # 90
    "stalfos knight",  # 91
    "helmasaur king",  # 92
    "bumper",  # 93
    "pirogusu",  # 94
    "laser eye left",  # 95
    "laser eye right",  # 96
    "laser eye top",  # 97
    "laser eye bottom",  # 98
    "pengator",  # 99
    "kyameron",  # 9A
    "wizzrobe",  # 9B
    "zoro",  # 9C
    "babasu",  # 9D
    "haunted grove ostrich",  # 9E
    "haunted grove rabbit",  # 9F
    "haunted grove bird",  # A0
    "freezor",  # A1
    "kholdstare",  # A2
    "kholdstare shell",  # A3
    "falling ice",  # A4
    "blue zazak",  # A5
    "red zazak",  # A6
    "stalfos",  # A7
    "green zirro",  # A8
    "blue zirro",  # A9
    "pikit",  # AA
    "crystal maiden",  # AB
    "apple",  # AC
    "old man",  # AD
    "pipe down",  # AE
    "pipe up",  # AF
    "pipe right",  # B0
    "pipe left",  # B1
    "good bee",  # B2
    "pedestal plaque",  # B3
    "purple chest",  # B4
    "bomb shop guy",  # B5
    "kiki",  # B6
    "blind maiden",  # B7
    "dialogue tester",  # B8
    "bully or pink ball",  # B9
    "whirlpool",  # BA
    "shopkeeper or chest game guy",  # BB
    "drunkard",  # BC
    "vitreous",  # BD
    "vitreous small eye",  # BE
    "lightning",  # BF
    "catfish",  # C0
    "cutscene agahnim",  # C1
    "boulder",  # C2
    "gibo",  # C3
    "thief",  # C4
    "medusa",  # C5
    "yomo medusa",  # C6
    "pokey",  # C7
    "big fairy",  # C8
    "tektite or firebat",  # C9
    "chain chomp",  # CA
    "trinexx rock head",  # CB
    "trinexx fire head",  # CC
    "trinexx ice head",  # CD
    "blind",  # CE
    "swamola",  # CF
    "lynel",  # D0
    "bunnybeam or smoke",  # D1
    "flopping fish",  # D2
    "stal",  # D3
    "landmine",  # D4
    "digging game guy",  # D5
    "ganon",  # D6
    "ganon",  # D7
    "heart",  # D8
    "green rupee",  # D9
    "blue rupee",  # DA
    "red rupee",  # DB
    "bomb refill 1",  # DC
    "bomb refill 4",  # DD
    "bomb refill 8",  # DE
    "small magic decanter",  # DF
    "large magic decanter",  # E0
    "arrow refill 5",  # E1
    "arrow refill 10",  # E2
    "fairy",  # E3
    "small key",  # E4
    "big key",  # E5
    "stolen shield",  # E6
    "mushroom",  # E7
    "fake master sword",  # E8
    "magic shop assistant",  # E9
    "heart container",  # EA
    "heart piece",  # EB
    "thrown item",  # EC
    "somaria platform",  # ED
    "castle mantle",  # EE
    "unused somaria platform",  # EF
    "unused somaria platform",  # F0
    "unused somaria platform",  # F1
    "medallion tablet",  # F2
)

_HOSTILE: frozenset[int] = frozenset(
    {
        0x00,  # raven
        0x01,  # vulture
        0x02,  # stalfos head
        0x08,  # octorok
        0x09,  # moldorm
        0x0A,  # octorok 4way
        0x0C,  # octorok stone
        0x0D,  # buzzblob
        0x0E,  # snapdragon
        0x0F,  # octoballoon
        0x10,  # octoballoon baby
        0x11,  # hinox
        0x12,  # moblin
        0x13,  # mini helmasaur
        0x15,  # antifairy
        0x17,  # bush hoarder
        0x18,  # mini moldorm
        0x19,  # poe
        0x1B,  # arrow
        0x20,  # sluggula
        0x22,  # ropa
        0x23,  # red bari
        0x24,  # blue bari
        0x26,  # hardhat beetle
        0x27,  # deadrock
        0x3E,  # rock hoarder
        0x41,  # blue guard
        0x42,  # green guard
        0x43,  # red spear guard
        0x44,  # bluesain bolt
        0x45,  # usain bolt
        0x46,  # blue archer
        0x47,  # green bush guard
        0x48,  # red javelin guard
        0x49,  # red bush guard
        0x4A,  # bomb guard
        0x4B,  # green knife guard
        0x4C,  # geldman
        0x4D,  # toppo
        0x4E,  # popo
        0x4F,  # popo
        0x50,  # cannonball
        0x51,  # armos statue
        0x53,  # armos knight
        0x54,  # lanmolas
        0x55,  # zora or fireball
        0x56,  # walking zora
        0x58,  # crab
        0x5B,  # spark clockwise
        0x5C,  # spark counterclockwise
        0x5D,  # roller vertical down first
        0x5E,  # roller vertical up first
        0x5F,  # roller horizontal right first
        0x60,  # roller horizontal left first
        0x61,  # beamos
        0x63,  # debirando pit
        0x64,  # debirando
        0x66,  # wall cannon vertical left
        0x67,  # wall cannon vertical right
        0x68,  # wall cannon horizontal top
        0x69,  # wall cannon horizontal bottom
        0x6A,  # ball n chain
        0x6B,  # cannonball or cannon trooper
        0x6D,  # rat or cricket
        0x6E,  # rope
        0x6F,  # keese
        0x70,  # helmasaur king fireball
        0x71,  # leever
        0x77,  # antifairy
        0x79,  # bee
        0x7A,  # agahnim
        0x7B,  # agahnims balls
        0x7C,  # green stalfos
        0x7D,  # big spike
        0x7E,  # firebar clockwise
        0x7F,  # firebar counterclockwise
        0x80,  # firesnake
        0x81,  # hover
        0x82,  # antifairy circle
        0x83,  # green eyegore or green mimic
        0x84,  # red eyegore or red mimic
        0x85,  # yellow stalfos
        0x86,  # kodongo
        0x87,  # kodongo fire
        0x88,  # mothula
        0x89,  # mothula beam
        0x8A,  # spike block
        0x8B,  # gibdo
        0x8C,  # arrghus
        0x8D,  # arrghi
        0x8E,  # terrorpin
        0x8F,  # blob
        0x90,  # wallmaster
        0x91,  # stalfos knight
        0x92,  # helmasaur king
        0x94,  # pirogusu
        0x95,  # laser eye left
        0x96,  # laser eye right
        0x97,  # laser eye top
        0x98,  # laser eye bottom
        0x99,  # pengator
        0x9A,  # kyameron
        0x9B,  # wizzrobe
        0x9C,  # zoro
        0x9D,  # babasu
        0xA1,  # freezor
        0xA2,  # kholdstare
        0xA3,  # kholdstare shell
        0xA4,  # falling ice
        0xA5,  # blue zazak
        0xA6,  # red zazak
        0xA7,  # stalfos
        0xA8,  # green zirro
        0xA9,  # blue zirro
        0xAA,  # pikit
        0xBD,  # vitreous
        0xBE,  # vitreous small eye
        0xBF,  # lightning
        0xC2,  # boulder
        0xC3,  # gibo
        0xC4,  # thief
        0xC5,  # medusa
        0xC6,  # yomo medusa
        0xC7,  # pokey
        0xC9,  # tektite or firebat
        0xCA,  # chain chomp
        0xCB,  # trinexx rock head
        0xCC,  # trinexx fire head
        0xCD,  # trinexx ice head
        0xCE,  # blind
        0xCF,  # swamola
        0xD0,  # lynel
        0xD1,  # bunnybeam or smoke
        0xD3,  # stal
        0xD4,  # landmine
        0xD6,  # ganon
        0xD7,  # ganon
    }
)
_PICKUP: frozenset[int] = frozenset(
    {
        0xAC,  # apple
        0xB2,  # good bee
        0xD8,  # heart
        0xD9,  # green rupee
        0xDA,  # blue rupee
        0xDB,  # red rupee
        0xDC,  # bomb refill 1
        0xDD,  # bomb refill 4
        0xDE,  # bomb refill 8
        0xDF,  # small magic decanter
        0xE0,  # large magic decanter
        0xE1,  # arrow refill 5
        0xE2,  # arrow refill 10
        0xE3,  # fairy
        0xE4,  # small key
        0xE5,  # big key
        0xE6,  # stolen shield
        0xE7,  # mushroom
        0xEA,  # heart container
        0xEB,  # heart piece
    }
)
_INTERACTIVE: frozenset[int] = frozenset(
    {
        0x04,  # correct pull switch
        0x05,  # unused correct pull switch
        0x06,  # wrong pull switch
        0x07,  # unused wrong pull switch
        0x14,  # thieves town grate
        0x1C,  # statue
        0x1E,  # crystal switch
        0x21,  # water switch
        0x2D,  # neckless man
        0x33,  # rupee pull
        0x37,  # waterfall
        0x38,  # eye statue
        0x3B,  # bonk item
        0x40,  # lightning gate
        0x57,  # desert statue
        0x62,  # mastersword
        0x6C,  # mirror portal
        0x72,  # fairy pond trigger
        0x93,  # bumper
        0xAE,  # pipe down
        0xAF,  # pipe up
        0xB0,  # pipe right
        0xB1,  # pipe left
        0xB3,  # pedestal plaque
        0xB4,  # purple chest
        0xBA,  # whirlpool
        0xC8,  # big fairy
        0xE8,  # fake master sword
        0xEC,  # thrown item
        0xED,  # somaria platform
        0xEE,  # castle mantle
        0xEF,  # unused somaria platform
        0xF0,  # unused somaria platform
        0xF1,  # unused somaria platform
        0xF2,  # medallion tablet
    }
)


def sprite_name(kind: int) -> str:
    return SPRITE_NAMES[kind] if kind < len(SPRITE_NAMES) else f"sprite {kind:02X}"


def sprite_category(kind: int) -> Category:
    if kind >= len(SPRITE_NAMES):
        return Category.UNKNOWN
    if kind in _HOSTILE:
        return Category.HOSTILE
    if kind in _PICKUP:
        return Category.PICKUP
    if kind in _INTERACTIVE:
        return Category.INTERACTIVE
    return Category.NEUTRAL


ANCILLA_NAMES: dict[int, str] = {
    0x01: "somaria bullet",
    0x02: "fire rod shot",
    0x04: "beam hit",
    0x05: "boomerang",
    0x06: "wall hit",
    0x07: "bomb",
    0x08: "door debris",
    0x09: "arrow",
    0x0A: "lodged arrow",
    0x0B: "ice rod shot",
    0x0C: "sword beam",
    0x0D: "spin attack full charge spark",
    0x11: "ice rod wall hit",
    0x13: "ice rod sparkle",
    0x15: "jump splash",
    0x16: "hit stars",
    0x17: "shovel dirt",
    0x18: "ether spell",
    0x19: "bombos spell",
    0x1A: "powder dust",
    0x1B: "sword wall hit",
    0x1C: "quake spell",
    0x1D: "screen shake",
    0x1E: "dash dust",
    0x1F: "hookshot",
    0x20: "blanket",
    0x21: "snore",
    0x22: "item receipt",
    0x23: "link poof",
    0x24: "gravestone",
    0x26: "sword swing sparkle",
    0x27: "duck",
    0x28: "wish pond item",
    0x29: "milestone item receipt",
    0x2A: "spin attack sparkle a",
    0x2B: "spin attack sparkle b",
    0x2C: "somaria block",
    0x2D: "somaria block fizz",
    0x2E: "somaria block fission",
    0x2F: "lamp flame",
    0x30: "byrna windup spark",
    0x31: "byrna spark",
    0x32: "blast wall fireball",
    0x33: "blast wall explosion",
    0x34: "skull woods fire",
    0x35: "master sword cutscene",
    0x36: "flute",
    0x37: "weathervane explosion",
    0x38: "cutscene duck",
    0x39: "somaria platform poof",
    0x3A: "big bomb explosion",
    0x3B: "sword up sparkle",
    0x3C: "spin attack charge sparkle",
    0x3D: "item splash",
    0x3E: "rising crystal",
    0x3F: "bush poof",
    0x40: "dwarf poof",
    0x41: "waterfall splash",
    0x42: "happiness pond rupees",
    0x43: "ganons tower cutscene",
}


def ancilla_name(kind: int) -> str:
    return ANCILLA_NAMES.get(kind, f"ancilla {kind:02X}")


# The game's 32 hitbox shapes: where the box starts from the sprite's position, and
# its size. A sprite says which shape it has in the low five bits of `sprite_collision`.
HITBOXES: tuple[tuple[int, int, int, int], ...] = (
    (2, 0, 12, 14),  # 00
    (3, 3, 1, 1),  # 01
    (0, 4, 16, 16),  # 02
    (-3, -4, 20, 21),  # 03
    (-6, -8, 20, 24),  # 04
    (0, 2, 8, 4),  # 05
    (2, 0, 4, 8),  # 06
    (-8, -16, 32, 40),  # 07
    (0, 12, 48, 20),  # 08
    (-4, -4, 24, 24),  # 09
    (-8, -8, 32, 40),  # 0A
    (0, 0, 32, 29),  # 0B
    (-8, -10, 32, 36),  # 0C
    (-16, -16, 48, 48),  # 0D
    (2, 2, 12, 60),  # 0E
    (2, 2, 12, 124),  # 0F
    (2, 2, 60, 12),  # 10
    (2, 2, 124, 12),  # 11
    (2, -3, 12, 17),  # 12
    (-8, -12, 32, 28),  # 13
    (2, 2, 4, 4),  # 14
    (2, 10, 12, 2),  # 15
    (-16, 0, 48, 28),  # 16
    (-8, -12, 32, 20),  # 17
    (-12, 16, 40, 10),  # 18
    (4, 4, 8, 4),  # 19
    (-4, -4, 24, 24),  # 1A
    (-12, -12, 24, 16),  # 1B
    (5, 3, 5, 5),  # 1C
    (-32, -16, 80, 48),  # 1D
    (-2, -8, 4, 8),  # 1E
    (4, 10, 8, 12),  # 1F
)

# People who stand in the way over more ground than their hitbox: where, from the
# sprite's position, is ground Link's body (x, y + 8, 16, 16) cannot go into, and
# its size. Measured by walking Link into them from each side.
BARRIERS: dict[int, tuple[int, int, int, int]] = {
    # The two men at either end of their saw. Their hitbox is the 32 pixels round
    # the tree between them; Link is stopped 34 pixels to its left and 49 to its right.
    0x2C: (-34, 6, 83, 22),
    # A whirlpool. He can swim over it, but it draws him in, from 8 pixels to the left
    # of its position to 4 right and from 20 above to 8 above. This keeps him 10 off
    # that, since he drifts.
    0xBA: (-2, -6, 16, 16),
}
