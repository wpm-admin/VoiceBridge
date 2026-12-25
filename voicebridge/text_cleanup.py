from __future__ import annotations

import re

# Standalone vocal hesitations / filler sounds across RU, EN, IT.
# Carefully bounded with lookarounds so real words (экономика, белый, меню,
# метафора, umbrella, immer, italiano) and code paths/identifiers stay intact.
_FILLER_TOKENS = (
    # Russian
    r"э+",
    r"ээ+",
    r"эм+",
    r"ээм+",
    r"бе",
    r"бээ+",
    r"ме",
    r"мээ+",
    r"хм+",
    r"гм+",
    r"мда+",
    r"ага+",
    # English
    r"u+m+",
    r"u+h+",
    r"e+r+m+",
    r"er",
    r"a+h+",
    r"h+m+",
    r"m+m+",
    # Italian
    r"e+h+m+",
    r"e+h+",
    r"a+h+m+",
    r"m+h+",
)

_FILLER_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё0-9_\\/:])"
    r"(?:" + "|".join(_FILLER_TOKENS) + r")"
    r"(?![A-Za-zА-Яа-яЁё0-9_\\/:])"
    r"(?!\.[A-Za-zА-Яа-яЁё0-9])"
    r"[,;…]*",
    flags=re.IGNORECASE,
)

# Light discourse filler "ну" / "allora" only when isolated at the start or between commas/spaces
# before another word — keeps ordinary sentences natural.
_SOFT_RU_START_RE = re.compile(
    r"^\s*ну\s*,?\s+(?=[A-Za-zА-Яа-яЁё])",
    flags=re.IGNORECASE,
)
_SOFT_COMMA_NU_RE = re.compile(
    r"(?:,\s*)ну(?:\s*,|\s+)(?=[A-Za-zА-Яа-яЁё])",
    flags=re.IGNORECASE,
)

# Immediate duplicated word stutter (e.g. "это это", "we we") without touching numbers or acronyms.
_STUTTER_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё0-9_\\/:])"
    r"([A-Za-zА-Яа-яЁё]{2,})"
    r"(?:\s+\1)+"
    r"(?![A-Za-zА-Яа-яЁё0-9_\\/:])"
    r"(?!\.[A-Za-zА-Яа-яЁё0-9])",
    flags=re.IGNORECASE,
)

_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,.;:!?])")
_MULTI_COMMA_RE = re.compile(r"(?:,\s*){2,}")
_LEADING_PUNCT_RE = re.compile(r"^[\s,;:…]+")
_SENTENCE_CAP_RE = re.compile(r"(^|[.!?]\s+)([a-zа-яё])")


def clean_fillers(text: str, *, collapse_stutters: bool = True) -> str:
    """Fast (0 ms) regex cleanup for RU / EN / IT filler sounds and simple stutters.

    Preserves code identifiers, file paths, and real words.
    """
    src = (text or "").strip()
    if not src:
        return ""

    out = _FILLER_RE.sub(" ", src)
    out = _MULTI_COMMA_RE.sub(", ", out)
    out = _LEADING_PUNCT_RE.sub("", out)
    out = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", out)
    out = _MULTI_SPACE_RE.sub(" ", out).strip()

    # Remove dangling soft "ну" left right after a stripped leading filler ("Ээ, ну привет" -> "Привет")
    had_leading_strip = out.lower() != src.lower() and (
        src.lower().startswith(("э", "у", "u", "e", "х", "г", "h", "m", "б"))
    )
    if had_leading_strip:
        out = _SOFT_RU_START_RE.sub("", out)
    out = _SOFT_COMMA_NU_RE.sub(", ", out)

    if collapse_stutters:
        out = _STUTTER_RE.sub(r"\1", out)

    out = _MULTI_COMMA_RE.sub(", ", out)
    out = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", out)
    out = _LEADING_PUNCT_RE.sub("", out)
    out = _MULTI_SPACE_RE.sub(" ", out).strip()

    # Fix comma immediately followed by sentence punctuation (",." -> ".")
    out = re.sub(r",\s*([.!?])", r"\1", out)

    # Restore capitalization at sentence starts (never touch words starting with digits/paths)
    def _cap(match: re.Match[str]) -> str:
        return match.group(1) + match.group(2).upper()

    if out and out[0].islower():
        # Preserve lowercase code identifiers like `user_id` or `checkout` only if underscore/dot
        first_token = out.split(maxsplit=1)[0]
        if "_" not in first_token and "\\" not in first_token and "/" not in first_token:
            out = _SENTENCE_CAP_RE.sub(_cap, out)
    else:
        out = _SENTENCE_CAP_RE.sub(_cap, out)

    return out
