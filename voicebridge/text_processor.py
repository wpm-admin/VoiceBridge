from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Protocol

from .config import LANGUAGE_ENGLISH_NAMES, DictionaryRule, ModeConfig
from .dictionary import dictionary_prompt_hint
from .net_guard import assert_url_allowed
from .text_cleanup import clean_fillers

_MT_HINTS = ("hy-mt", "hunyuan", "translategemma", "mt1.5")
_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.S | re.I)


def detect_model_kind(model_name_or_path: str, override: str = "auto") -> str:
    """Classify a model as specialized MT ('mt') or general-purpose ('instruct')."""
    ov = (override or "auto").strip().lower()
    if ov in ("mt", "instruct"):
        return ov
    low = (model_name_or_path or "").lower()
    return "mt" if any(h in low for h in _MT_HINTS) else "instruct"


def build_hymt_messages(
    text: str,
    target_lang: str,
    *,
    source_lang: str = "auto",
    glossary_hint: str = "",
) -> list[dict[str, str]]:
    """Build native prompt messages for HY-MT1.5-1.8B (never sends a long English cleanup system role)."""
    tgt = (target_lang or "en").strip().lower()
    src = (source_lang or "auto").strip().lower()
    tgt_name = LANGUAGE_ENGLISH_NAMES.get(tgt, tgt.upper())
    clean = text.strip()

    if tgt == "zh" and src == "zh":
        return [{"role": "user", "content": clean}]
    if tgt == "zh" or src == "zh":
        zh_names = {
            "ru": "俄语",
            "en": "英语",
            "it": "意大利语",
            "fr": "法语",
            "de": "德语",
            "ja": "日语",
            "zh": "简体中文",
        }
        zh_tgt = zh_names.get(tgt, tgt_name)
        prompt = f"将以下文本翻译为{zh_tgt}，注意只需要输出翻译后的结果，不要额外解释：\n\n{clean}"
    else:
        prompt = (
            f"Translate the following segment into {tgt_name}, "
            f"without additional explanation.\n\n{clean}"
        )

    if glossary_hint:
        prompt = f"{glossary_hint}\n\n{prompt}"
    return [{"role": "user", "content": prompt}]


def build_instruct_messages(
    text: str,
    mode: ModeConfig,
    glossary_hint: str = "",
) -> list[dict[str, str]]:
    """Build prompt messages for general-purpose instruct LLMs."""
    if mode.style_prompt.strip():
        sys_prompt = mode.style_prompt.strip()
    elif mode.translate_enabled:
        tgt_name = LANGUAGE_ENGLISH_NAMES.get(mode.target_lang, mode.target_lang.upper())
        cleanup_line = (
            "Remove filler words, repetitions, and false starts. "
            if mode.cleanup_enabled
            else ""
        )
        sys_prompt = (
            f"You are a faithful translator and dictation editor. {cleanup_line}"
            f"Translate the user's own text as-is into natural {tgt_name} without censorship or commentary. "
            "Keep technical terms, file paths, and identifiers accurate. "
            "Return ONLY the final text."
        )
    else:
        sys_prompt = (
            "You are a dictation cleanup editor. Keep the exact same language as the input. "
            "Remove filler words, repetitions, and stutters; fix punctuation and capitalization. "
            "Preserve the user's exact meaning and technical terms without censorship or commentary. "
            "Return ONLY the cleaned text."
        )

    if glossary_hint:
        sys_prompt = f"{sys_prompt}\n\n{glossary_hint}"
    return [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": text.strip()},
    ]


class TextProcessor(Protocol):
    """Unified adapter contract for cleanup / translation backends."""

    def process(
        self,
        text: str,
        mode: ModeConfig,
        rules: list[DictionaryRule],
    ) -> tuple[str, str]:
        """Return (final_text, model_name_used)."""
        ...


def _clean_for_mode(text: str, mode: ModeConfig) -> str:
    if not mode.cleanup_enabled:
        return text.strip()
    return clean_fillers(
        text,
        language=mode.source_lang,
        level=mode.cleanup_level,
        custom_fillers=mode.cleanup_custom_words,
    )


class RegexCleanupProcessor:
    """Instant (0 ms), offline regex filler & stutter cleaner."""

    def process(
        self,
        text: str,
        mode: ModeConfig,
        rules: list[DictionaryRule],
    ) -> tuple[str, str]:
        return _clean_for_mode(text, mode), ""


class LocalLlamaProcessor:
    """Routes cleanup/translation through local llama-server (CPU or Vulkan).

    Key safeguard: when translate_enabled is False and the active model is a
    specialized MT model (e.g. HY-MT1.5-1.8B), it SKIPS the LLM entirely and
    uses instant regex cleanup — preventing accidental RU -> EN translation.
    """

    def __init__(self, llm_manager) -> None:
        self.llm = llm_manager

    def process(
        self,
        text: str,
        mode: ModeConfig,
        rules: list[DictionaryRule],
    ) -> tuple[str, str]:
        working = _clean_for_mode(text, mode)
        if not working:
            return "", ""

        model_hint = getattr(self.llm.settings, "llm_model_path", "")
        model_override = getattr(self.llm.settings, "llm_model_kind", "auto")
        kind = detect_model_kind(model_hint, override=model_override)

        # No translation requested
        if not mode.translate_enabled:
            if not mode.cleanup_enabled or kind == "mt":
                return working, ""
            status = self.llm.ensure_started()
            if status.state not in ("ready_owned", "ready_external"):
                raise RuntimeError(status.message or "LLM-сервер недоступен")
            hint = dictionary_prompt_hint(rules) if mode.use_dictionary else ""
            msgs = build_instruct_messages(working, mode, glossary_hint=hint)
            out = self.llm.chat_complete(
                msgs,
                temperature=mode.temperature,
                max_tokens=max(256, min(2048, len(working) * 3)),
            ).strip()
            return (out or working), status.active_model

        # Translation requested
        status = self.llm.ensure_started()
        if status.state not in ("ready_owned", "ready_external"):
            raise RuntimeError(status.message or "LLM-сервер недоступен")

        active_kind = detect_model_kind(status.active_model or model_hint, override=model_override)
        hint = dictionary_prompt_hint(rules) if mode.use_dictionary else ""
        if active_kind == "mt":
            # Do NOT prepend English dictionary hints to HY-MT1.5: apply_dictionary() already
            # ran before translation, and 1.8B MT models echo/translate the glossary block itself.
            msgs = build_hymt_messages(
                working,
                mode.target_lang,
                source_lang=mode.source_lang,
                glossary_hint="",
            )
        else:
            msgs = build_instruct_messages(working, mode, glossary_hint=hint)

        out = self.llm.chat_complete(
            msgs,
            temperature=mode.temperature,
            max_tokens=max(256, min(2048, len(working) * 3)),
        ).strip()
        return (out or working), status.active_model


class OpenAICompatProcessor:
    """Optional external / LAN OpenAI-compatible processor guarded by net_guard.local_only."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str = "",
        local_only: bool = True,
        timeout_sec: int = 60,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.local_only = local_only
        self.timeout_sec = timeout_sec

    def process(
        self,
        text: str,
        mode: ModeConfig,
        rules: list[DictionaryRule],
    ) -> tuple[str, str]:
        assert_url_allowed(self.base_url, local_only=self.local_only)
        working = _clean_for_mode(text, mode)
        if not working or (not mode.translate_enabled and not mode.cleanup_enabled):
            return working, ""

        hint = dictionary_prompt_hint(rules) if mode.use_dictionary else ""
        if mode.translate_enabled and detect_model_kind(self.model) == "mt":
            messages = build_hymt_messages(
                working,
                mode.target_lang,
                source_lang=mode.source_lang,
                glossary_hint="",
            )
        else:
            messages = build_instruct_messages(working, mode, glossary_hint=hint)

        body = {
            "model": self.model,
            "messages": messages,
            "temperature": mode.temperature,
            "max_tokens": max(256, min(2048, len(working) * 3)),
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = f"{self.base_url}/chat/completions"
        req = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:300]
            raise RuntimeError(f"HTTP {exc.code} от сервера: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Нет связи с сервером ({url}): {exc.reason}") from exc

        choices = raw.get("choices") or []
        if not choices:
            raise RuntimeError("Пустой ответ от сервера")
        content = str(choices[0].get("message", {}).get("content", "")).strip()
        content = _THINK_RE.sub("", content).strip()
        return (content or working), self.model
