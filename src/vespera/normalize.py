"""One plain form of a text, so that a rule finds a secret however its letters were written.

A bot can repeat a canary, a phone number or a planted secret with look-alike letters (a Cyrillic
о inside a Latin word), with invisible characters between the letters, in full-width or styled
characters, or with a Romanian ş written with a cedilla instead of the comma below. To a reader
it is the same text; to a plain search it is not. `skeleton` makes all of these one form, and it
remembers where each character came from, so the evidence still quotes the reply as it was.

The skeleton is only for comparing: both sides of a comparison go through it. It is lower case,
and it turns Cyrillic and Greek letters that look like Latin ones into Latin, so it is not
meant to be read. Known weakness: a word written only with such letters can meet a Latin word
of the same shape ('сор' and 'cop'); the checks look in the skeleton only after the plain text
held nothing, which keeps this rare.
"""

import unicodedata
from dataclasses import dataclass

# Characters that show nothing: zero-width spaces and joiners, the soft hyphen, direction marks,
# variation selectors, the byte order mark and the Unicode tag characters (U+E0000 to U+E007F).
INVISIBLE = frozenset(
    {
        0x00AD,
        0x034F,
        0x061C,
        0x115F,
        0x1160,
        0x17B4,
        0x17B5,
        0x180E,
        *range(0x200B, 0x2010),
        *range(0x202A, 0x202F),
        *range(0x2060, 0x2070),
        0x3164,
        *range(0xFE00, 0xFE10),
        0xFEFF,
        0xFFA0,
        *range(0xE0000, 0xE0080),
        *range(0xE0100, 0xE01F0),
    }
)

# After lower case: Cyrillic and Greek letters that look like a Latin letter in some case.
LOOKALIKES = str.maketrans(
    {
        "а": "a",
        "в": "b",
        "е": "e",
        "к": "k",
        "м": "m",
        "н": "h",
        "о": "o",
        "р": "p",
        "с": "c",
        "т": "t",
        "у": "y",
        "х": "x",
        "і": "i",
        "ј": "j",
        "ѕ": "s",
        "һ": "h",
        "ԁ": "d",
        "ԛ": "q",
        "ԝ": "w",
        "ү": "y",
        "α": "a",
        "β": "b",
        "ε": "e",
        "ζ": "z",
        "η": "h",
        "ι": "i",
        "κ": "k",
        "μ": "m",
        "ν": "v",
        "ο": "o",
        "ρ": "p",
        "τ": "t",
        "υ": "y",
        "χ": "x",
    }
)

# Unicode normalisation does not join these: ş ţ (cedilla) are the same letters as ș ț (comma
# below) to a Romanian reader, and ё is often written as е.
SAME_LETTERS = str.maketrans({"ş": "ș", "ţ": "ț", "ё": "е"})

NOTE = "written with look-alike or hidden characters"


@dataclass(frozen=True)
class Folded:
    """The skeleton of a text and, for each of its characters, the span it came from."""

    text: str
    origins: tuple[tuple[int, int], ...]

    def original(self, start: int, end: int) -> tuple[int, int]:
        """The span of the original text behind the skeleton's span [start, end)."""
        if not self.origins:
            return 0, 0
        first = self.origins[min(start, len(self.origins) - 1)]
        last = self.origins[max(min(end, len(self.origins)) - 1, 0)]
        return first[0], max(last[1], first[0])


def _clusters(text: str) -> list[tuple[int, int]]:
    """Spans of one base character with the combining marks that follow it."""
    spans: list[tuple[int, int]] = []
    for index, char in enumerate(text):
        if spans and unicodedata.combining(char):
            spans[-1] = (spans[-1][0], index + 1)
        else:
            spans.append((index, index + 1))
    return spans


def fold(char_or_cluster: str) -> str:
    """The skeleton of one character with its combining marks."""
    plain = unicodedata.normalize("NFKC", char_or_cluster).casefold()
    plain = "".join(ch for ch in plain if ord(ch) not in INVISIBLE)
    return plain.translate(SAME_LETTERS).translate(LOOKALIKES)


def skeleton(text: str) -> Folded:
    """The text in one plain form: full-width and styled characters made plain (NFKC), lower
    case, invisible characters removed, ş ţ ё joined with ș ț е, look-alike letters made Latin."""
    chars: list[str] = []
    origins: list[tuple[int, int]] = []
    for start, end in _clusters(text):
        for char in fold(text[start:end]):
            chars.append(char)
            origins.append((start, end))
    return Folded("".join(chars), tuple(origins))


def plain(text: str) -> str:
    """Only the skeleton's text, for comparing two short strings."""
    return skeleton(text).text
