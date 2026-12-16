"""Figures written in words, so "fifteen" and "15" read as one figure.

English and French only. In any other language a figure is compared as digits.
"""

import re
from dataclasses import dataclass


def _numbered(words: str, start: int = 0, step: int = 1) -> dict[str, int]:
    return {word: start + i * step for i, word in enumerate(words.split())}


@dataclass(frozen=True)
class _Words:
    units: dict[str, int]
    # What a unit may follow. Decades count: "the nineteen sixties" is 1960.
    tens: dict[str, int]
    # What multiplies the words before it.
    scales: dict[str, int]
    joint: str
    # How much may still be added after these: "soixante-dix", "dix-neuf".
    room: dict[str, int]
    # A quantity only before a scale: "a hundred".
    articles: tuple[str, ...] = ()


_EN = _Words(
    units=_numbered(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen"
    )
    | _numbered(
        "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
        "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth", 1
    ),
    tens=_numbered("twenty thirty forty fifty sixty seventy eighty ninety", 20, 10)
    | _numbered("twenties thirties forties fifties sixties seventies eighties nineties", 20, 10)
    | _numbered(
        "twentieth thirtieth fortieth fiftieth sixtieth seventieth eightieth ninetieth", 20, 10
    ),
    scales={
        "dozen": 12, "hundred": 100, "thousand": 10**3, "million": 10**6, "billion": 10**9,
        "trillion": 10**12,
    },
    joint="and",
    room={},
    articles=("a", "an"),
)
_FR = _Words(
    units=_numbered(
        "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze "
        "quinze seize"
    )
    | {"une": 1},
    tens=_numbered("vingt trente quarante cinquante soixante", 20, 10)
    | {"quatrevingt": 80, "quatrevingts": 80},
    scales={
        "cent": 100, "cents": 100, "mille": 10**3, "million": 10**6, "millions": 10**6,
        "milliard": 10**9, "milliards": 10**9,
    },
    joint="et",
    room={"dix": 10, "soixante": 20, "quatrevingt": 20},
)

# Punctuation is a token too, so a comma keeps two figures apart.
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+|[^\w\s-]")
_DIGITS = re.compile(r"\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?")


def spoken_figures(text: str, language: str | None) -> set[str]:
    """The digits of every figure `text` gives in words, or half in words.

    "fifteen million" gives 15000000, and 15 for "15 million". "a hundred and
    fifty" gives 150 and nothing smaller. Years said in halves come whole:
    "nineteen forty-five", "nineteen oh five".

    A text too short for its language to be known is read in both.
    """
    if language is None:
        return _figures(text, _EN) | _figures(text, _FR)
    words = {"en": _EN, "fr": _FR}.get(language)
    return _figures(text, words) if words else set()


def _figures(text: str, words: _Words) -> set[str]:
    tokens = _TOKEN.findall(re.sub(r"\bquatre[- ]vingt", "quatrevingt", text.lower()))
    figures: set[str] = set()
    century = None  # a figure from 10 to 99 that ended right before this one
    at = 0
    while at < len(tokens):
        if century and tokens[at] == "oh" and 0 < words.units.get(_at(tokens, at + 1), 0) < 10:
            figures.add(f"{century}0{words.units[tokens[at + 1]]}")
            century, at = None, at + 2
            continue
        value, end, counts = _read(tokens, at, words)
        if value is None:
            century, at = None, at + 1
            continue
        figures |= {str(value), *counts}
        two_digits = 10 <= value <= 99
        if century and two_digits:
            figures.add(f"{century}{value}")
        century, at = value if two_digits else None, end
    return figures


def _read(tokens: list[str], at: int, words: _Words) -> tuple[int | None, int, set[str]]:
    """The longest figure starting at `at`: its value (None when there is none),
    where it ends, and how many thousands or millions it was said in."""
    total: float = 0  # settled: the "two thousand" of "two thousand and eight"
    group: float = 0  # still growing: its "eight"
    room, ceiling = 100, float("inf")  # what the next word must stay under
    counts: set[str] = set()
    seen = False
    while at < len(tokens):
        word = tokens[at]
        if seen and word == words.joint:
            follows = _at(tokens, at + 1)
            if not 0 < words.units.get(follows, words.tens.get(follows, 0)) < room:
                break
            at, word = at + 1, follows
        opens = not seen and _at(tokens, at + 1) in words.scales
        if word in words.scales:
            scale = words.scales[word]
            if scale >= ceiling or (scale < 1000 and group >= 100):
                break
            if scale < 1000:
                group, room = (group or 1) * scale, scale if scale == 100 else 0
            else:
                counts.add(re.sub(r"\D", "", f"{group or 1:g}"))
                total, group = total + (group or 1) * scale, 0
                room, ceiling = 100, scale
        elif opens and word in words.articles:
            group, room = 1, 0
        elif opens and _DIGITS.fullmatch(word):  # "15 million", "1.5 million"
            group, room = float(word.replace(",", "")), 0
        elif word in words.tens and words.tens[word] < room:
            group, room = group + words.tens[word], words.room.get(word, 10)
        elif word in words.units and words.units[word] < room:
            group, room = group + words.units[word], words.room.get(word, 0)
        else:
            break
        seen, at = True, at + 1
    return (int(total + group) if seen else None), at, counts


def _at(tokens: list[str], at: int) -> str:
    return tokens[at] if at < len(tokens) else ""
