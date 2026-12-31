from __future__ import annotations

import re
from typing import Iterable

CLEANUP_LEVELS: tuple[str, ...] = ("soft", "standard", "aggressive")

# Language-scoped vocal hesitation tokens.
# NOTE: Intentional short responses ("ага", "мда") and bare single-letter "э" are NOT
# stripped so real short utterances and phrases like "вариант Э" stay intact.
_RU_HESITATIONS = (
    r"ээ+",
    r"эм+",
    r"ээм+",
    r"бэ+",
    r"бээ+",
    r"мэ+",
    r"мээ+",
    r"хм+",
    r"гм+",
)

_EN_HESITATIONS = (
    r"u+m+",
    r"u+h+",
    r"e+r+m+",
    r"er",
    r"h+m+",
    r"m+m+",
)

_IT_HESITATIONS = (
    r"e+h+m+",
    r"e+h+",
    r"a+h+m+",
    r"m+h+",
)

# Extra discourse fillers used ONLY in "aggressive" mode.
_AGGRESSIVE_RU_PHRASES: tuple[str, ...] = (
    "в общем",
    "так сказать",
    "как бы",
    "ну типа",
    "короче говоря",
    "короче",
    "типа",
    "собственно",
    "соответственно",
)

_AGGRESSIVE_EN_PHRASES: tuple[str, ...] = (
    "you know",
    "i mean",
    "sort of",
    "kind of",
)

# Legitimate repeated words that must never be collapsed as stutters.
_LEGITIMATE_REPEATS: frozenset[str] = frozenset(
    {
        "that",
        "had",
        "is",
        "can",
        "will",
        "do",
        "very",
        "чуть",
        "едва",
        "очень",
        "вот",
        "так",
        "да",
        "нет",
        "точь",
        "еле",
        "ну",
        "ай",
        "ой",
        "ха",
        "хи",
    }
)

# Lowercase CLI / technical prefixes that must keep their lowercase spelling.
_LOWERCASE_CLI_WORDS: frozenset[str] = frozenset(
    {
        "git",
        "npm",
        "npx",
        "pip",
        "uv",
        "docker",
        "python",
        "python3",
        "pytest",
        "ruff",
        "pyright",
        "curl",
        "ssh",
        "scp",
        "cd",
        "ls",
        "rg",
        "grep",
        "sudo",
        "kubectl",
        "ffmpeg",
        "mpv",
        "env",
    }
)

# Common abbreviations whose trailing dot must not force capitalization of the next word.
_ABBREV_BEFORE_DOT_RE = re.compile(
    r"(?:^|[\s(])(?:"
    r"т\.е|т\.д|т\.п|т\.к|т\.о|др|пр|см|стр|рис|гл|п|г|ул|кв|"
    r"e\.g|i\.e|etc|vs|dr|mr|mrs|ms|prof|fig|no|vol"
    r")\.$",
    flags=re.IGNORECASE,
)

# Units / symbols that look like fillers when preceded by a number (e.g. "10 mm", "5 Ah", "100 um").
_UNIT_LIKE_TOKENS: frozenset[str] = frozenset({"mm", "um", "ah", "hm", "mh", "er", "eh"})

_SOFT_RU_START_RE = re.compile(
    r"^\s*ну\s*,?\s+(?=[A-Za-zА-Яа-яЁё])",
    flags=re.IGNORECASE,
)

# Immediate duplicated word stutter, including ASR comma/ellipsis pause ("Организовать, организовать работу")
_STUTTER_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё0-9_\\/:])"
    r"([A-Za-zА-Яа-яЁё]{2,})"
    r"(?:(?:\s+|,\s*|…\s*|\.\.\.\s*)\1)+"
    r"(?![A-Za-zА-Яа-яЁё0-9_\\/:])"
    r"(?!\.[A-Za-zА-Яа-яЁё0-9])",
    flags=re.IGNORECASE,
)

_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,.;:!?])")
_MULTI_COMMA_RE = re.compile(r"(?:,\s*){2,}")
_MULTI_DASH_RE = re.compile(r"(?:[—–-]\s*){2,}")
_LEADING_PUNCT_RE = re.compile(r"^[\s,;:…]+")
# Do not capitalize after an ellipsis ("..." / ".."): it marks a trailing pause,
# not a new sentence. The lookbehind skips a dot that follows another dot.
_SENTENCE_CAP_RE = re.compile(r"(^|(?<!\.)[.!?]\s+)([a-zа-яё])")
_COMMA_BEFORE_END_PUNCT_RE = re.compile(r",\s*([.!?])")


def parse_custom_fillers(raw: str | Iterable[str] | None) -> tuple[str, ...]:
    """Parse user-defined comma/newline separated filler words or short phrases."""
    if not raw:
        return ()
    if isinstance(raw, str):
        parts = re.split(r"[,;\n]+", raw)
    else:
        parts = list(raw)
    cleaned: list[str] = []
    seen: set[str] = set()
    for p in parts:
        tok = " ".join(str(p).strip().split())
        low = tok.lower()
        if len(low) >= 2 and low not in seen:
            seen.add(low)
            cleaned.append(tok)
    return tuple(cleaned)


def _normalize_level(level: str | None) -> str:
    val = (level or "standard").strip().lower()
    return val if val in CLEANUP_LEVELS else "standard"


def _tokens_for_language(language: str) -> tuple[str, ...]:
    lang = (language or "auto").strip().lower()
    if lang in ("ru", "uk", "be"):
        return _RU_HESITATIONS + (r"u+m+", r"u+h+", r"m+m+")
    if lang == "en":
        return _EN_HESITATIONS
    if lang == "it":
        return _IT_HESITATIONS + (r"u+m+", r"u+h+", r"m+m+")
    if lang in ("de", "fr", "es", "ja", "zh"):
        # Never include "er" for German ("er" = "he") or unrelated European/CJK languages
        return (r"u+m+", r"u+h+", r"e+r+m+", r"h+m+", r"m+m+", r"e+h+m+")
    # "auto": RU + EN + IT hesitations (excluding bare "er" when uppercase/unit)
    return _RU_HESITATIONS + _EN_HESITATIONS + _IT_HESITATIONS


def _build_filler_regex(tokens: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(
        r"(?<![A-Za-zА-Яа-яЁё0-9_\\/:])"
        r"(" + "|".join(tokens) + r")"
        r"(?![A-Za-zА-Яа-яЁё0-9_\\/:])"
        r"(?!\.[A-Za-zА-Яа-яЁё0-9])"
        r"([,;…]*)",
        flags=re.IGNORECASE,
    )


def _strip_phrases(text: str, phrases: Iterable[str]) -> str:
    items = sorted({p.strip() for p in phrases if p and p.strip()}, key=len, reverse=True)
    if not items:
        return text
    escaped = "|".join(re.escape(p) for p in items)
    pattern = re.compile(
        r"(?<![A-Za-zА-Яа-яЁё0-9_\\/:])"
        r"(?:" + escaped + r")"
        r"(?![A-Za-zА-Яа-яЁё0-9_\\/:])"
        r"[,;…]*",
        flags=re.IGNORECASE,
    )
    return pattern.sub(" ", text)


def _is_code_or_cli_token(token: str) -> bool:
    clean = token.strip(".,;:!?\"'()[]{}")
    if not clean:
        return False
    if "_" in clean or "\\" in clean or "/" in clean or "." in clean:
        return True
    if clean.lower() in _LOWERCASE_CLI_WORDS and clean == clean.lower():
        return True
    # camelCase identifier (e.g. myVar, useState)
    if clean[0].islower() and any(ch.isupper() for ch in clean[1:]):
        return True
    return False


def clean_fillers(
    text: str,
    *,
    language: str = "auto",
    level: str = "standard",
    custom_fillers: str | Iterable[str] | None = None,
    collapse_stutters: bool | None = None,
) -> str:
    """Fast (0 ms), language-aware regex cleanup for speech hesitations and stutters.

    Levels:
      - "soft": pure vocal hesitations only (ээ, эм, uh, um, erm) + whitespace/punctuation tidy.
      - "standard" (default): soft + pause/comma stutters + dangling leading "ну" after a stripped filler.
      - "aggressive": standard + common discourse fillers + user custom filler list.

    Safeguards:
      - Never empties a non-empty utterance (falls back to original if everything was stripped).
      - Preserves measurements (10 mm, 5 Ah, 100 um), German "er", uppercase acronyms (ER),
        legitimate repeats (that that, чуть чуть), abbreviations (т.е., e.g.), code & CLI tokens.
    """
    src = (text or "").strip()
    if not src:
        return ""

    eff_level = _normalize_level(level)
    lang = (language or "auto").strip().lower()
    do_stutters = (eff_level != "soft") if collapse_stutters is None else bool(collapse_stutters)

    filler_re = _build_filler_regex(_tokens_for_language(lang))

    def _replace_filler(match: re.Match[str]) -> str:
        word = match.group(1)
        low = word.lower()
        start = match.start()
        prefix = src[:start]

        # Preserve uppercase acronyms like "ER" (Entity-Relationship / emergency room)
        if low == "er" and word.isupper():
            return match.group(0)

        # Preserve units right after digits ("10 mm", "5 Ah", "100 um")
        if low in _UNIT_LIKE_TOKENS and re.search(r"\d\s+$", prefix):
            return match.group(0)

        return " "

    out = filler_re.sub(_replace_filler, src)

    # Extra discourse fillers in aggressive mode, plus any explicitly configured custom words
    custom_tuple = parse_custom_fillers(custom_fillers)
    extra_phrases: list[str] = list(custom_tuple)
    if eff_level == "aggressive":
        if lang in ("ru", "uk", "be", "auto"):
            extra_phrases.extend(_AGGRESSIVE_RU_PHRASES)
        if lang in ("en", "auto"):
            extra_phrases.extend(_AGGRESSIVE_EN_PHRASES)
    if extra_phrases:
        out = _strip_phrases(out, extra_phrases)

    out = _MULTI_COMMA_RE.sub(", ", out)
    out = _MULTI_DASH_RE.sub("— ", out)
    out = _LEADING_PUNCT_RE.sub("", out)
    out = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", out)
    out = _MULTI_SPACE_RE.sub(" ", out).strip()

    # Remove dangling soft "ну" ONLY right after a stripped leading filler ("Ээ, ну привет" -> "Привет")
    if eff_level != "soft":
        had_leading_strip = out.lower() != src.lower() and (
            src.lower().startswith(("э", "у", "u", "e", "х", "г", "h", "m", "б"))
        )
        if had_leading_strip:
            out = _SOFT_RU_START_RE.sub("", out)

    if do_stutters:
        def _replace_stutter(match: re.Match[str]) -> str:
            first = match.group(1)
            if first.lower() in _LEGITIMATE_REPEATS:
                return match.group(0)
            return first

        out = _STUTTER_RE.sub(_replace_stutter, out)

    out = _MULTI_COMMA_RE.sub(", ", out)
    out = _MULTI_DASH_RE.sub("— ", out)
    out = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", out)
    out = _LEADING_PUNCT_RE.sub("", out)
    out = _MULTI_SPACE_RE.sub(" ", out).strip()
    out = _COMMA_BEFORE_END_PUNCT_RE.sub(r"\1", out)

    if not out:
        return src

    # Restore sentence-start capitalization safely without mangling abbreviations or CLI/code tokens
    def _cap(match: re.Match[str]) -> str:
        prefix_sep = match.group(1)
        ch = match.group(2)
        pos = match.start(2)
        if prefix_sep:
            before_sep = out[: match.start(1) + len(prefix_sep.rstrip())]
            if _ABBREV_BEFORE_DOT_RE.search(before_sep):
                return match.group(0)
        rest = out[pos:].split(maxsplit=1)[0]
        if _is_code_or_cli_token(rest):
            return match.group(0)
        return prefix_sep + ch.upper()

    out = _SENTENCE_CAP_RE.sub(_cap, out)
    return out


TEXT_STYLES: tuple[str, ...] = ("formal", "casual", "very_casual")

_CASE_SENSITIVE_UNITS = {"B", "KB", "MB", "GB", "TB", "KiB", "MiB", "GiB", "TiB"}
_PROSE_PUNCT = ",.;:!?"
_INTERNAL_DOT_RE = re.compile(r"\w\.\w")


def apply_text_style(text: str, style: str = "formal") -> str:
    """Chat-oriented output styles, deterministic (0 ms).

    formal: unchanged. casual: drop the single final period (ellipsis kept).
    very_casual: lowercase and drop prose punctuation, preserving URLs, addresses,
    decimals, intra-word dots (abbreviations, filenames) and case-sensitive units.
    """
    if not text or style == "formal":
        return text
    if style == "casual":
        stripped = text.rstrip()
        if stripped.endswith(".") and not stripped.endswith("..."):
            stripped = stripped[:-1].rstrip()
        return stripped
    if style != "very_casual":
        return text
    out: list[str] = []
    for tok in text.split():
        if "://" in tok or "@" in tok or tok.startswith(("www.", "/")):
            out.append(tok)
            continue
        core = tok.strip(_PROSE_PUNCT + "…")
        if core in _CASE_SENSITIVE_UNITS:
            out.append(core)
            continue
        low = tok.lower()
        if _INTERNAL_DOT_RE.search(low):
            out.append(low.strip(",!?;:…"))
            continue
        bare = low.strip(_PROSE_PUNCT + "…")
        if bare:
            out.append(bare)
    return " ".join(out)
