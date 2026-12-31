from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import Path

from .config import DictionaryRule, _parse_dictionary_payload

# Unicode word boundary check that works properly for Cyrillic + Latin + digits.
_WORD_CHAR = r"[\w]"


def apply_dictionary(text: str, rules: list[DictionaryRule]) -> tuple[str, int]:
    """Apply enabled dictionary replacements to text. Returns (new_text, count)."""
    if not text or not rules:
        return text, 0

    pairs: list[tuple[str, str, bool]] = []
    for rule in rules:
        if not rule.enabled or not rule.replace_with:
            continue
        for phrase in rule.heard:
            p = phrase.strip()
            if p:
                pairs.append((p, rule.replace_with, rule.case_sensitive))

    # Replace longer phrases first to avoid partial overlaps.
    pairs.sort(key=lambda item: len(item[0]), reverse=True)

    result = text
    total_hits = 0
    for phrase, replacement, case_sensitive in pairs:
        escaped = re.escape(phrase)
        pattern = re.compile(
            rf"(?<!{_WORD_CHAR}){escaped}(?!{_WORD_CHAR})",
            flags=0 if case_sensitive else re.IGNORECASE | re.UNICODE,
        )
        result, hits = pattern.subn(lambda _m, rep=replacement: rep, result)
        total_hits += hits

    return result, total_hits


def dictionary_prompt_hint(rules: list[DictionaryRule], max_items: int = 40) -> str:
    """Short glossary hint for the LLM so misheard terms survive translation."""
    enabled = [r for r in rules if r.enabled and r.replace_with and r.heard][:max_items]
    if not enabled:
        return ""
    lines = [f"- {', '.join(r.heard)} -> {r.replace_with}" for r in enabled]
    return "Preferred terms/dictionary (apply if relevant):\n" + "\n".join(lines)


def hotwords_from_rules(rules: list[DictionaryRule], max_terms: int = 256) -> str:
    """Build a sherpa-onnx hotwords string from dictionary target terms.

    Boosts the canonical `replace_with` spellings so ASR recognizes them better.
    Multi-word terms use '/' between words (sherpa phrase convention); terms are
    space-separated, deduplicated case-insensitively and capped.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for rule in rules:
        if not rule.enabled:
            continue
        term = rule.replace_with.strip()
        if not term or term.lower() in seen:
            continue
        seen.add(term.lower())
        terms.append("/".join(term.split()))
        if len(terms) >= max_terms:
            break
    return " ".join(terms)


def export_dictionary_json(rules: list[DictionaryRule], path: Path) -> None:
    path.write_text(
        json.dumps([asdict(r) for r in rules], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def import_dictionary_json(path: Path) -> list[DictionaryRule]:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    return _parse_dictionary_payload(raw)
