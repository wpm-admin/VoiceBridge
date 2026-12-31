from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_path(var_name: str, default: Path) -> Path:
    raw = os.environ.get(var_name, "").strip()
    return Path(raw) if raw else default


DATA_DIR = _env_path("VOICEBRIDGE_DATA_DIR", PROJECT_ROOT / "data")
MODELS_DIR = _env_path("VOICEBRIDGE_MODELS_DIR", PROJECT_ROOT / "models")
TMP_DIR = _env_path("VOICEBRIDGE_TMP_DIR", DATA_DIR / "tmp")

SETTINGS_FILE = DATA_DIR / "settings.json"
PRESETS_FILE = DATA_DIR / "presets.json"
DICTIONARY_FILE = DATA_DIR / "dictionary.json"
HISTORY_DB = DATA_DIR / "history.db"

SUPPORTED_LANGUAGES: dict[str, str] = {
    "auto": "Auto",
    "ru": "Russian (RU)",
    "en": "English (EN)",
    "uk": "Ukrainian (UK)",
    "be": "Belarusian (BE)",
    "it": "Italian (IT)",
    "fr": "French (FR)",
    "de": "German (DE)",
    "ja": "Japanese (JA)",
    "zh": "Chinese (ZH)",
}

LANGUAGE_ENGLISH_NAMES: dict[str, str] = {
    "ru": "Russian",
    "en": "English",
    "uk": "Ukrainian",
    "be": "Belarusian",
    "it": "Italian",
    "fr": "French",
    "de": "German",
    "ja": "Japanese",
    "zh": "Simplified Chinese",
}


@dataclass
class ModeConfig:
    """Primary dictation controls: Speech language + Translate toggle + Target + Cleanup."""

    source_lang: str = "auto"  # "auto" | "ru" | "en" | "it" | "fr" | "de" | "ja" | "zh"
    translate_enabled: bool = False
    target_lang: str = "en"  # used only when translate_enabled is True
    cleanup_enabled: bool = True
    cleanup_level: str = "standard"  # "soft" | "standard" | "aggressive"
    cleanup_custom_words: str = ""
    spoken_punctuation_enabled: bool = False
    spoken_punctuation_prefix: str = "знак"
    text_style: str = "formal"  # "formal" | "casual" | "very_casual"
    style_prompt: str = ""
    temperature: float = 0.15
    use_dictionary: bool = True

    @property
    def effective_target_lang(self) -> str:
        if not self.translate_enabled:
            return "same"
        return self.target_lang or "en"

    def hud_label(self) -> str:
        src = "Auto" if self.source_lang == "auto" else self.source_lang.upper()
        if self.translate_enabled:
            tgt = (self.target_lang or "en").upper()
            return f"{src} → {tgt}"
        if self.cleanup_enabled:
            return f"{src} · чист."
        return src

    def display_name(self) -> str:
        if self.translate_enabled:
            return self.hud_label()
        if self.cleanup_enabled:
            return f"{self.hud_label().replace(' · чист.', '')} (очистка)"
        return f"{self.hud_label()} (как есть)"

    def to_preset(self) -> "Preset":
        return Preset(
            id=f"mode_{self.source_lang}_{self.effective_target_lang}_{int(self.cleanup_enabled)}",
            name=self.display_name(),
            short_label=self.hud_label(),
            source_lang=self.source_lang,
            target_lang=self.effective_target_lang,
            system_prompt=self.style_prompt,
            temperature=self.temperature,
            use_dictionary=self.use_dictionary,
            use_llm=self.translate_enabled or self.cleanup_enabled,
        )


@dataclass
class Preset:
    id: str
    name: str
    short_label: str
    source_lang: str  # "auto" | "ru" | "en" | ...
    target_lang: str  # "same" | "ru" | "en" | ...
    system_prompt: str
    temperature: float = 0.15
    use_dictionary: bool = True
    use_llm: bool = True
    is_subtitle_preset: bool = False


@dataclass
class DictionaryRule:
    heard: list[str]
    replace_with: str
    case_sensitive: bool = False
    enabled: bool = True


@dataclass
class AppSettings:
    # LLM server (portable llama.cpp: CPU 0 VRAM or Vulkan GPU)
    llama_server_exe: str = str(PROJECT_ROOT / "bin" / "llama-cpu" / "llama-server.exe")
    llama_vulkan_exe: str = str(PROJECT_ROOT / "bin" / "llama-vulkan" / "llama-server.exe")
    llm_model_path: str = str(MODELS_DIR / "HY-MT1.5-1.8B-Q8_0.gguf")
    llm_backend: str = "cpu"  # "cpu" | "vulkan"
    llm_model_kind: str = "auto"  # "auto" | "mt" | "instruct"
    llm_host: str = "127.0.0.1"
    llm_port: int = 18080
    llm_threads: int = max(4, min(14, (os.cpu_count() or 8) - 2))
    llm_context: int = 4096
    llm_auto_start: bool = True
    llm_startup_timeout_sec: int = 90
    llm_request_timeout_sec: int = 120
    local_only: bool = True

    # ASR ("auto" routes between GigaAM v4 RU+EN, Parakeet v3 EU/UK, and Whisper BE/JA/ZH)
    asr_provider: str = "auto"  # "auto" | "gigaam" | "sherpa_onnx" | "whisper_cpp" | "parakeet"
    asr_auto_default: str = "parakeet"  # "parakeet" | "gigaam" (preferred engine when source_lang == "auto")
    asr_device: str = "cpu"  # "cpu" | "cuda" | "vulkan"
    gigaam_model_dir: str = str(MODELS_DIR / "gigaam-v4-e2e-rnnt")
    gigaam_model_name: str = "gigaam-v4-e2e-rnnt"
    gigaam_quantization: str = "int8"
    parakeet_model_path: str = ""
    parakeet_cpu_dir: str = ""
    parakeet_cuda_dir: str = ""
    sherpa_parakeet_dir: str = str(MODELS_DIR / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8")
    sherpa_whisper_dir: str = str(MODELS_DIR / "sherpa-onnx-whisper-turbo")
    asr_threads: int = 0  # 0 = auto from system CPU count (recommended: 4+ logical threads)
    asr_hotwords_enabled: bool = False  # boost dictionary terms in Parakeet (beam search, opt-in)
    whisper_cli_exe: str = str(PROJECT_ROOT / "bin" / "whisper-cpp" / "whisper-cli.exe")
    whisper_model_path: str = str(MODELS_DIR / "ggml-large-v3-turbo-q5_0.bin")
    mpv_path: str = ""

    # Primary dictation mode UX
    source_lang: str = "auto"
    translate_enabled: bool = False
    target_lang: str = "en"
    cleanup_enabled: bool = True
    cleanup_level: str = "standard"  # "soft" | "standard" | "aggressive"
    cleanup_custom_words: str = ""
    spoken_punctuation_enabled: bool = False
    spoken_punctuation_prefix: str = "знак"
    text_style: str = "formal"  # "formal" | "casual" | "very_casual"

    # Dictation UX
    theme: str = "dark"  # "dark" | "light"
    color_scheme: str = "orange"  # "orange" | "aurora" | "nordic"
    nav_layout: str = "auto"  # "auto" | "top" | "left" | "right"
    sound_feedback: bool = True
    live_preview: bool = True
    hotkey: str = "<alt>+<win>"
    active_preset_id: str = "ru_to_en_llm"
    auto_paste: bool = True
    paste_delay_ms: int = 120
    show_overlay: bool = True
    start_minimized: bool = False
    mic_device: int | None = None
    mic_device_name: str = ""

    # Local Bridge API (loopback-only, opt-in)
    local_api_enabled: bool = False
    local_api_port: int = 18090

    @property
    def llm_base_url(self) -> str:
        return f"http://{self.llm_host}:{self.llm_port}/v1"

    def current_mode(self) -> ModeConfig:
        return ModeConfig(
            source_lang=self.source_lang or "auto",
            translate_enabled=bool(self.translate_enabled),
            target_lang=self.target_lang or "en",
            cleanup_enabled=bool(self.cleanup_enabled),
            cleanup_level=(self.cleanup_level or "standard"),
            cleanup_custom_words=(self.cleanup_custom_words or ""),
            spoken_punctuation_enabled=bool(self.spoken_punctuation_enabled),
            spoken_punctuation_prefix=(self.spoken_punctuation_prefix or "знак"),
            text_style=(self.text_style or "formal"),
        )

    def extra_known_models(self) -> list[str]:
        candidates = [
            str(MODELS_DIR / "HY-MT1.5-1.8B-Q8_0.gguf"),
        ]
        found: list[str] = []
        if MODELS_DIR.exists():
            for p in sorted(MODELS_DIR.glob("*.gguf")):
                s = str(p)
                if s not in found:
                    found.append(s)
        for c in candidates:
            if c not in found and Path(c).exists():
                found.append(c)
        return found


def default_presets() -> list[Preset]:
    return [
        Preset(
            id="raw_asr",
            name="Как есть (без LLM)",
            short_label="Raw",
            source_lang="auto",
            target_lang="same",
            system_prompt="",
            temperature=0.0,
            use_dictionary=True,
            use_llm=False,
        ),
        Preset(
            id="clean_ru",
            name="Очистка RU",
            short_label="Clean RU",
            source_lang="ru",
            target_lang="same",
            system_prompt=(
                "You are a speech dictation cleanup editor. "
                "Clean the Russian transcript: remove filler sounds/words (ээ, бе, ме, хм, ну, типа, как бы), "
                "fix obvious repetitions, stutters, punctuation, and capitalization. "
                "Preserve the exact meaning and technical terms. "
                "Return ONLY the cleaned Russian text, no explanations or quotes."
            ),
            temperature=0.1,
        ),
        Preset(
            id="ru_to_en",
            name="RU → EN (обычный)",
            short_label="RU → EN",
            source_lang="ru",
            target_lang="en",
            system_prompt=(
                "You are a professional Russian-to-English translator and speech editor. "
                "Clean filler words/hesitations (ээ, бе, ме, хм, ну, типа, короче) and translate the meaning "
                "into natural, clear English. Keep technical terms, code identifiers, and product names accurate. "
                "Return ONLY the final English text, with no notes, labels, or quotes."
            ),
            temperature=0.15,
        ),
        Preset(
            id="ru_to_en_llm",
            name="RU → EN (чёткий для LLM)",
            short_label="RU → EN*",
            source_lang="ru",
            target_lang="en",
            system_prompt=(
                "You are a speech-to-prompt editor converting spoken Russian into concise, clear, "
                "unambiguous English instructions suitable for an LLM. "
                "Remove filler words (ээ, бе, ме, хм, ну, типа, как бы, короче), false starts, and repetitions. "
                "Keep technical terms, file paths, code names, and requirements exact. "
                "Do not answer the prompt and do not add extra commentary. "
                "Return ONLY the final polished English text."
            ),
            temperature=0.1,
        ),
        Preset(
            id="en_to_ru",
            name="EN → RU (перевод)",
            short_label="EN → RU",
            source_lang="en",
            target_lang="ru",
            system_prompt=(
                "You are a professional English-to-Russian translator and speech editor. "
                "Remove filler words (uh, um, erm, like, you know) and translate into natural, clear Russian. "
                "Keep technical terms, code identifiers, and proper names accurate. "
                "Return ONLY the final Russian text, with no notes, labels, or quotes."
            ),
            temperature=0.15,
        ),
        Preset(
            id="ru_to_it",
            name="RU → IT (перевод)",
            short_label="RU → IT",
            source_lang="ru",
            target_lang="it",
            system_prompt=(
                "Translate the following segment into Italian, without additional explanation."
            ),
            temperature=0.15,
        ),
        Preset(
            id="en_to_ru_subtitles",
            name="EN → RU (субтитры)",
            short_label="Subs RU",
            source_lang="en",
            target_lang="ru",
            system_prompt=(
                "You are a professional technical subtitle translator from English to natural Russian. "
                "Keep each subtitle cue concise and readable (1-2 short lines), preserve continuity across cues, "
                "and fix obvious ASR slips from context. "
                "You receive JSON {\"cues\": {\"1\": \"...\", ...}} and optional \"prev_context\" (do not translate prev_context). "
                "Return ONLY a valid JSON object with the exact same string keys and Russian translations."
            ),
            temperature=0.15,
            is_subtitle_preset=True,
        ),
    ]


def default_dictionary() -> list[DictionaryRule]:
    return [
        DictionaryRule(heard=["чикауке", "чекаут", "чикаут"], replace_with="checkout"),
        DictionaryRule(heard=["фетка"], replace_with="ветка"),
        DictionaryRule(heard=["prot"], replace_with="prod"),
        DictionaryRule(heard=["гитхаб", "get hub"], replace_with="GitHub"),
        DictionaryRule(heard=["клауд код", "clawed code", "clod code"], replace_with="Claude Code"),
    ]


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def ensure_data_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)


def load_settings() -> AppSettings:
    ensure_data_dirs()
    defaults = AppSettings()
    if not SETTINGS_FILE.exists():
        save_settings(defaults)
        return defaults
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        valid = {f.name for f in defaults.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in valid}
        return AppSettings(**filtered)
    except Exception:
        return defaults


def save_settings(settings: AppSettings) -> None:
    _atomic_write_json(SETTINGS_FILE, asdict(settings))


def load_presets() -> list[Preset]:
    ensure_data_dirs()
    if not PRESETS_FILE.exists():
        items = default_presets()
        save_presets(items)
        return items
    try:
        raw = json.loads(PRESETS_FILE.read_text(encoding="utf-8"))
        valid = {f.name for f in Preset.__dataclass_fields__.values()}
        presets = [Preset(**{k: v for k, v in row.items() if k in valid}) for row in raw]
        return presets or default_presets()
    except Exception:
        return default_presets()


def save_presets(presets: list[Preset]) -> None:
    _atomic_write_json(PRESETS_FILE, [asdict(p) for p in presets])


def load_dictionary() -> list[DictionaryRule]:
    ensure_data_dirs()
    if not DICTIONARY_FILE.exists():
        rules = default_dictionary()
        save_dictionary(rules)
        return rules
    try:
        raw = json.loads(DICTIONARY_FILE.read_text(encoding="utf-8"))
        return _parse_dictionary_payload(raw)
    except Exception:
        return default_dictionary()


def save_dictionary(rules: list[DictionaryRule]) -> None:
    _atomic_write_json(DICTIONARY_FILE, [asdict(r) for r in rules])


def _parse_dictionary_payload(raw: Any) -> list[DictionaryRule]:
    rules: list[DictionaryRule] = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            heard = [x.strip() for x in str(k).split(",") if x.strip()]
            if heard and str(v).strip():
                rules.append(DictionaryRule(heard=heard, replace_with=str(v).strip()))
        return rules
    if isinstance(raw, list):
        for row in raw:
            if not isinstance(row, dict):
                continue
            heard_raw = row.get("heard", [])
            if isinstance(heard_raw, str):
                heard = [x.strip() for x in heard_raw.split(",") if x.strip()]
            else:
                heard = [str(x).strip() for x in heard_raw if str(x).strip()]
            rep = str(row.get("replace_with", "")).strip()
            if heard and rep:
                rules.append(
                    DictionaryRule(
                        heard=heard,
                        replace_with=rep,
                        case_sensitive=bool(row.get("case_sensitive", False)),
                        enabled=bool(row.get("enabled", True)),
                    )
                )
    return rules
