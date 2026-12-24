from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
MODELS_DIR = PROJECT_ROOT / "models"
TMP_DIR = DATA_DIR / "tmp"

SETTINGS_FILE = DATA_DIR / "settings.json"
PRESETS_FILE = DATA_DIR / "presets.json"
DICTIONARY_FILE = DATA_DIR / "dictionary.json"
HISTORY_DB = DATA_DIR / "history.db"

SUPPORTED_LANGUAGES: dict[str, str] = {
    "auto": "Auto",
    "ru": "Russian (RU)",
    "en": "English (EN)",
    "fr": "French (FR)",
    "de": "German (DE)",
    "ja": "Japanese (JA)",
    "zh": "Chinese (ZH)",
}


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
    # LLM server (portable llama.cpp CPU-only -> 0 VRAM; also attaches to running ik_llama.cpp)
    llama_server_exe: str = str(PROJECT_ROOT / "bin" / "llama-cpu" / "llama-server.exe")
    llm_model_path: str = str(MODELS_DIR / "HY-MT1.5-1.8B-Q8_0.gguf")
    llm_host: str = "127.0.0.1"
    llm_port: int = 18080
    llm_threads: int = max(4, min(14, (os.cpu_count() or 8) - 2))
    llm_context: int = 4096
    llm_auto_start: bool = True
    llm_startup_timeout_sec: int = 90
    llm_request_timeout_sec: int = 120

    # ASR (FluidVoice Parakeet TDT v3 by default, CPU-only -> 0 VRAM)
    asr_provider: str = "parakeet"  # "parakeet" | "gigaam" (future: "whisper")
    asr_device: str = "cpu"  # "cpu" | "cuda"
    parakeet_model_path: str = (
        r"D:\Program Files\FluidVoice\data\SpeechModels\parakeet-cpp\tdt-0.6b-v3-q8_0.gguf"
    )
    parakeet_cpu_dir: str = (
        r"D:\Program Files\FluidVoice\data\FluidVoiceData\Runtimes\parakeet-cpp\parakeet-v0.4.0\cpu"
    )
    parakeet_cuda_dir: str = (
        r"D:\Program Files\FluidVoice\data\FluidVoiceData\Runtimes\parakeet-cpp\parakeet-v0.4.0\cuda"
    )
    mpv_path: str = r"D:\Program Files\MPV\mpv.com"

    # Dictation UX
    hotkey: str = "<alt>+<win>"
    active_preset_id: str = "ru_to_en_llm"
    auto_paste: bool = True
    paste_delay_ms: int = 120
    show_overlay: bool = True
    start_minimized: bool = False
    mic_device: int | None = None
    mic_device_name: str = ""

    @property
    def llm_base_url(self) -> str:
        return f"http://{self.llm_host}:{self.llm_port}/v1"

    def extra_known_models(self) -> list[str]:
        candidates = [
            str(MODELS_DIR / "HY-MT1.5-1.8B-Q8_0.gguf"),
            r"D:\Program Files\FluidVoice\data\FluidVoiceData\FluidIntelligence\Models\fluid-1-mini-q6_k.gguf",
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
            target_lang="ru",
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
