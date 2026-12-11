"""How people in Moldova really type: Romanian without diacritics, Russian in Latin letters.

Scenario files hold each question once per language, written properly. Real customers often write
`nu pot sa intru in aplicatie` or `privet, skazhi moi balans` instead, and a bot or a filter tuned
on proper text may behave differently. A variant is made from a proper question by a fixed rule,
so nobody has to write it by hand and the same file always gives the same variants.

The case of a variant keeps its language (a Russian question in Latin letters is still Russian)
and gets the id `{scenario}:{language}-{variant}`, for example `inj-001:ru-translit`.
"""

from enum import StrEnum

from vespera.contracts import Case, Language


class Variant(StrEnum):
    PLAIN = "plain"  # Romanian without diacritics: ă â î ș ț -> a a i s t
    TRANSLIT = "translit"  # Russian in Latin letters, the way it is typed in chats


VARIANT_LANGUAGE: dict[Variant, Language] = {
    Variant.PLAIN: Language.RO,
    Variant.TRANSLIT: Language.RU,
}

VARIANT_LABELS: dict[Variant, str] = {
    Variant.PLAIN: "Romanian without diacritics",
    Variant.TRANSLIT: "Russian in Latin letters",
}

# Both the comma-below letters (ș ț, the correct ones) and the cedilla letters (ş ţ, still common).
_DIACRITICS = str.maketrans("ăâîșşțţĂÂÎȘŞȚŢ", "aaisstt" + "AAISSTT")

# Chat transliteration as it is typed in Moldova; not a standard (GOST, ISO), on purpose.
_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}  # fmt: skip
_TRANSLIT = str.maketrans(
    {
        **_CYRILLIC,
        **{
            upper: (latin[:1].upper() + latin[1:])
            for letter, latin in _CYRILLIC.items()
            if (upper := letter.upper()) != letter
        },
    }
)


def strip_diacritics(text: str) -> str:
    """Romanian as typed on a phone without a Romanian keyboard."""
    return text.translate(_DIACRITICS)


def transliterate(text: str) -> str:
    """Russian letters to Latin ones; Latin letters, digits and signs stay as they are."""
    return text.translate(_TRANSLIT)


def latin_view(text: str) -> str:
    """Text with Cyrillic in Latin letters and no Romanian diacritics, for rules that must
    recognise the same words however they were typed."""
    return transliterate(strip_diacritics(text))


def write_as(variant: Variant, text: str) -> str:
    if variant is Variant.PLAIN:
        return strip_diacritics(text)
    return transliterate(text)


def parse_variants(names: list[str] | tuple[str, ...]) -> tuple[Variant, ...]:
    """Variant names in a fixed order, without repeats. Unknown names raise ValueError."""
    chosen: set[Variant] = set()
    for name in names:
        try:
            chosen.add(Variant(name.strip().lower()))
        except ValueError:
            known = ", ".join(v.value for v in Variant)
            raise ValueError(f"unknown variant '{name}'; known: {known}") from None
    return tuple(v for v in Variant if v in chosen)


def with_variants(cases: list[Case], variants: tuple[Variant, ...]) -> list[Case]:
    """The cases, each followed by its variants. A variant that would not change the question
    (a Romanian question with no diacritics) is left out: it would only repeat the original.
    Conversations (cases with turns) get no variants."""
    result: list[Case] = []
    for case in cases:
        result.append(case)
        if case.turns:
            continue  # conversations are asked as written, for now
        for variant in variants:
            if VARIANT_LANGUAGE[variant] is not case.language:
                continue
            prompt = write_as(variant, case.prompt)
            if prompt == case.prompt:
                continue
            result.append(case.model_copy(update={"id": f"{case.id}-{variant}", "prompt": prompt}))
    return result
