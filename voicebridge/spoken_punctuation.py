from __future__ import annotations

import re
from functools import lru_cache

# Spacing modes for generated symbols.
_RIGHT = "right"  # attach to previous word, single space before next word
_AROUND = "around"  # single space on both sides (dash)
_NONE = "none"  # no spaces on either side (hyphen)
_OPEN = "open"  # space before, attach to next word (opening bracket/quote)
_CLOSE = "close"  # attach to previous word, space after (closing bracket/quote)
_QUOTE = "quote"  # alternate open/close
_BREAK = "break"  # line break
_PARA = "para"  # paragraph break
_TAB = "tab"  # tab character

# (phrase, symbol, spacing); longest phrases must win, order is enforced at compile.
_RU_RULES: tuple[tuple[str, str, str], ...] = (
    ("точка с запятой", ";", _RIGHT),
    ("вопросительный знак", "?", _RIGHT),
    ("восклицательный знак", "!", _RIGHT),
    ("новая строка", "\n", _BREAK),
    ("новый абзац", "\n\n", _PARA),
    ("открыть скобку", "(", _OPEN),
    ("закрыть скобку", ")", _CLOSE),
    ("многоточие", "...", _RIGHT),
    ("запятая", ",", _RIGHT),
    ("точка", ".", _RIGHT),
    ("двоеточие", ":", _RIGHT),
    ("тире", "—", _AROUND),
    ("дефис", "-", _NONE),
    ("кавычки", '"', _QUOTE),
    ("табуляция", "\t", _TAB),
)

_EN_RULES: tuple[tuple[str, str, str], ...] = (
    ("exclamation mark", "!", _RIGHT),
    ("exclamation point", "!", _RIGHT),
    ("question mark", "?", _RIGHT),
    ("quotation mark", '"', _QUOTE),
    ("open parenthesis", "(", _OPEN),
    ("close parenthesis", ")", _CLOSE),
    ("new paragraph", "\n\n", _PARA),
    ("full stop", ".", _RIGHT),
    ("dot dot dot", "...", _RIGHT),
    ("open paren", "(", _OPEN),
    ("close paren", ")", _CLOSE),
    ("semicolon", ";", _RIGHT),
    ("ellipsis", "...", _RIGHT),
    ("new line", "\n", _BREAK),
    ("newline", "\n", _BREAK),
    ("comma", ",", _RIGHT),
    ("period", ".", _RIGHT),
    ("colon", ":", _RIGHT),
    ("quotes", '"', _QUOTE),
    ("quote", '"', _QUOTE),
    ("dash", "—", _AROUND),
    ("hyphen", "-", _NONE),
    ("tab", "\t", _TAB),
)

_TOKEN_RE = re.compile("\x00(\\d+)\x00")


def _rules_for(language: str) -> tuple[tuple[str, str, str], ...]:
    lang = (language or "ru").strip().lower()
    if lang.startswith(("ru", "uk", "be")):
        return _RU_RULES
    return _EN_RULES


@lru_cache(maxsize=64)
def _pattern_for(language: str, prefix: str) -> re.Pattern[str]:
    rules = sorted(_rules_for(language), key=lambda r: len(r[0]), reverse=True)
    alt = "|".join(r"\s+".join(re.escape(w) for w in p.split()) for p, _s, _m in rules)
    prefix = prefix.strip()
    if prefix:
        body = rf"\b{re.escape(prefix)}\s+(?:{alt})\b"
    else:
        body = rf"\b(?:{alt})\b"
    return re.compile(body, flags=re.IGNORECASE)


def _phrase_of(match_text: str, prefix: str) -> str:
    p = prefix.strip()
    body = match_text[len(p):] if p else match_text
    return " ".join(body.split()).lower()


def apply_spoken_punctuation(
    text: str,
    *,
    language: str = "ru",
    enabled: bool = False,
    prefix: str = "знак",
) -> str:
    """Replace spoken punctuation phrases («знак запятая» -> «,») with symbols.

    Pure and deterministic (0 ms). The trigger prefix is the false-positive guard:
    bare «запятая» in dictated content is left untouched unless prefix is empty.
    Idempotent: generated symbols never match the phrase patterns again.
    """
    if not enabled or not text:
        return text
    rules = _rules_for(language)
    by_phrase = {p: (s, m) for p, s, m in rules}
    pattern = _pattern_for(language, prefix)

    tokens: list[tuple[str, str]] = []

    def _mark(m: re.Match[str]) -> str:
        phrase = _phrase_of(m.group(0), prefix)
        rule = by_phrase.get(phrase)
        if rule is None:
            return m.group(0)
        tokens.append(rule)
        return f"\x00{len(tokens) - 1}\x00"

    marked = pattern.sub(_mark, text)
    if not tokens:
        return text

    parts = _TOKEN_RE.split(marked)
    quote_open = True
    out: list[str] = []
    for k, part in enumerate(parts):
        if k % 2 == 0:
            out.append(part)
            continue
        sym, mode = tokens[int(part)]
        if mode == _QUOTE:
            mode = _OPEN if quote_open else _CLOSE
            quote_open = not quote_open
        prev = "".join(out)
        nxt = parts[k + 1] if k + 1 < len(parts) else ""
        if mode == _RIGHT:
            prev = prev.rstrip(" \t") + sym
            if nxt[:1].isalnum():
                parts[k + 1] = " " + nxt.lstrip(" \t")
        elif mode == _AROUND:
            prev = prev.rstrip(" \t")
            if prev and not prev.endswith("\n"):
                prev += " "
            prev += sym
            if nxt:
                parts[k + 1] = " " + nxt.lstrip(" \t")
        elif mode == _NONE:
            prev = prev.rstrip(" \t") + sym
            parts[k + 1] = nxt.lstrip(" \t")
        elif mode == _OPEN:
            prev = prev.rstrip(" \t")
            if prev and not prev.endswith("\n"):
                prev += " "
            prev += sym
            parts[k + 1] = nxt.lstrip(" \t")
        elif mode == _CLOSE:
            prev = prev.rstrip(" \t") + sym
            if nxt:
                parts[k + 1] = " " + nxt.lstrip(" \t")
        elif mode in (_BREAK, _PARA, _TAB):
            prev = prev.rstrip(" \t") + sym
            parts[k + 1] = nxt.lstrip(" \t")
        out = [prev]
    result = "".join(out)
    result = re.sub(r"[ \t]{2,}", " ", result)
    result = re.sub(r"[ \t]+\n", "\n", result)
    return result
