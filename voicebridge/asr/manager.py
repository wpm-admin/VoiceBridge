from __future__ import annotations

import threading
import uuid
import wave
from pathlib import Path
from typing import cast

from ..config import TMP_DIR, AppSettings
from .base import ASRProvider, ASRResult
from .gigaam import GigaAMProvider, has_gigaam_model_files
from .parakeet import ParakeetProvider
from .sherpa import SherpaOnnxProvider
from .whisper_cpp import WhisperCppProvider

_GIGAAM_LANGS = ("ru", "en")
_PARAKEET_EXPLICIT_LANGS = ("uk", "it", "fr", "de", "es", "pt", "nl", "pl")


def asr_model_statuses(s: AppSettings) -> dict[str, bool]:
    """Check which local ASR model directories/binaries currently exist on disk."""
    return {
        "gigaam": has_gigaam_model_files(Path(s.gigaam_model_dir) if s.gigaam_model_dir else None),
        "sherpa_parakeet": bool(s.sherpa_parakeet_dir) and Path(s.sherpa_parakeet_dir).exists(),
        "sherpa_whisper": bool(s.sherpa_whisper_dir) and Path(s.sherpa_whisper_dir).exists(),
        "whisper_cpp": bool(s.whisper_cli_exe and s.whisper_model_path)
        and Path(s.whisper_cli_exe).exists()
        and Path(s.whisper_model_path).exists(),
        "parakeet_legacy": bool(s.parakeet_model_path) and Path(s.parakeet_model_path).exists(),
    }


class ASRManager:
    """Registry, lazy loader, and smart router for ASR providers.

    In `asr_provider='auto'` mode:
    - `ru` / `en`: prefers local GigaAM v4 E2E (`onnx-asr`, bilingual RU+EN) if installed,
      falling back to `sherpa_onnx` Parakeet v3.
    - `uk` / EU (`it`, `fr`, `de`, ...): prefers fast `sherpa_onnx` Parakeet v3 ONNX.
    - `be` / `ja` / `zh`: routes to forced-language Whisper (`whisper_cpp` or `sherpa_onnx` Whisper).
    - `auto`: respects `asr_auto_default` (`'parakeet'` by default for 25 EU langs, or `'gigaam'`
      for RU+EN-first setups) with graceful fallback.
    """

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._providers: dict[str, ASRProvider] = {}
        self._keys: dict[str, tuple] = {}
        self._hotwords: str = ""

    def update_settings(self, settings: AppSettings) -> None:
        with self._lock:
            self.settings = settings

    def set_hotwords(self, hotwords: str) -> None:
        """Boost dictionary terms in Parakeet; forwarded to the sherpa provider (empty disables)."""
        with self._lock:
            self._hotwords = (hotwords or "").strip()
            for prov in self._providers.values():
                if isinstance(prov, SherpaOnnxProvider):
                    prov.set_hotwords(self._hotwords)

    def _has_gigaam(self, s: AppSettings) -> bool:
        return has_gigaam_model_files(Path(s.gigaam_model_dir) if s.gigaam_model_dir else None)

    def _has_whisper_cpp(self, s: AppSettings) -> bool:
        return (
            bool(s.whisper_cli_exe and s.whisper_model_path)
            and Path(s.whisper_cli_exe).exists()
            and Path(s.whisper_model_path).exists()
        )

    def _has_sherpa_parakeet(self, s: AppSettings) -> bool:
        return bool(s.sherpa_parakeet_dir) and Path(s.sherpa_parakeet_dir).exists()

    def _has_sherpa_whisper(self, s: AppSettings) -> bool:
        return bool(s.sherpa_whisper_dir) and Path(s.sherpa_whisper_dir).exists()

    def resolve_provider_id(self, language: str = "auto") -> str:
        """Determine which ASR provider ID should handle the requested language."""
        s = self.settings
        configured = (s.asr_provider or "auto").strip().lower()
        if configured != "auto":
            return configured

        lang = (language or "auto").strip().lower()
        if lang == "auto":
            pref = (s.asr_auto_default or "parakeet").strip().lower()
            if pref == "gigaam" and self._has_gigaam(s):
                return "gigaam"
            if self._has_sherpa_parakeet(s):
                return "sherpa_onnx"
            if self._has_gigaam(s):
                return "gigaam"
            return "parakeet"

        if lang in _GIGAAM_LANGS:
            if self._has_gigaam(s):
                return "gigaam"
            if self._has_sherpa_parakeet(s):
                return "sherpa_onnx"
            if self._has_whisper_cpp(s):
                return "whisper_cpp"
            if self._has_sherpa_whisper(s):
                return "sherpa_onnx"
            return "parakeet"

        if lang in _PARAKEET_EXPLICIT_LANGS:
            if self._has_sherpa_parakeet(s):
                return "sherpa_onnx"
            if self._has_whisper_cpp(s):
                return "whisper_cpp"
            if self._has_sherpa_whisper(s):
                return "sherpa_onnx"
            return "parakeet"

        # Languages not covered by Parakeet/GigaAM (e.g. be, ja, zh) -> Whisper
        if self._has_whisper_cpp(s):
            return "whisper_cpp"
        if self._has_sherpa_whisper(s):
            return "sherpa_onnx"
        if self._has_sherpa_parakeet(s):
            return "sherpa_onnx"
        if self._has_gigaam(s):
            return "gigaam"
        return "parakeet"

    def describe_route(self, language: str = "auto") -> str:
        """Human-readable label of the exact ASR model selected for `language`."""
        s = self.settings
        lang = (language or "auto").strip().lower()
        pid = self.resolve_provider_id(lang)
        if pid == "gigaam":
            model_name = (s.gigaam_model_name or "gigaam-v4-e2e-rnnt").strip()
            ready = self._has_gigaam(s)
            suffix = "" if ready else " [модель не найдена]"
            return f"GigaAM ({model_name}, CPU: RU + EN){suffix}"
        if pid == "sherpa_onnx":
            if lang in SherpaOnnxProvider._PARAKEET_LANGS and self._has_sherpa_parakeet(s):
                return "sherpa-onnx Parakeet v3 (CPU)"
            if lang != "auto" and self._has_sherpa_whisper(s):
                return f"sherpa-onnx Whisper Turbo (CPU, язык {lang.upper()})"
            if self._has_sherpa_parakeet(s):
                return "sherpa-onnx Parakeet v3 (CPU)"
            if self._has_sherpa_whisper(s):
                return "sherpa-onnx Whisper Turbo (CPU)"
            return "sherpa-onnx [модели не найдены]"
        if pid == "whisper_cpp":
            backend = "CPU" if s.asr_device == "cpu" else "Vulkan"
            suffix = "" if self._has_whisper_cpp(s) else " [не найден]"
            return f"whisper.cpp ({backend}){suffix}"
        if pid == "parakeet":
            ok = bool(s.parakeet_model_path) and Path(s.parakeet_model_path).exists()
            suffix = "" if ok else " [модель не найдена]"
            return f"parakeet.dll (легаси){suffix}"
        return pid

    def supports_forced_language(self) -> bool:
        s = self.settings
        configured = (s.asr_provider or "auto").strip().lower()
        if configured == "whisper_cpp":
            return True
        if configured == "sherpa_onnx":
            return self._has_sherpa_whisper(s)
        if configured in ("parakeet", "gigaam"):
            return False
        return self._has_whisper_cpp(s) or self._has_sherpa_whisper(s)

    def _build_key(self, provider_id: str, s: AppSettings) -> tuple:
        if provider_id == "gigaam":
            return (
                provider_id,
                s.gigaam_model_dir,
                s.gigaam_model_name,
                s.gigaam_quantization,
                s.asr_threads,
            )
        if provider_id == "parakeet":
            runtime_dir = s.parakeet_cuda_dir if s.asr_device == "cuda" else s.parakeet_cpu_dir
            return (provider_id, s.asr_device, s.parakeet_model_path, runtime_dir)
        if provider_id == "sherpa_onnx":
            return (provider_id, s.sherpa_parakeet_dir, s.sherpa_whisper_dir, s.asr_threads)
        if provider_id == "whisper_cpp":
            return (provider_id, s.asr_device, s.whisper_cli_exe, s.whisper_model_path)
        return (provider_id,)

    def _create_provider(self, provider_id: str, s: AppSettings) -> ASRProvider:
        if provider_id == "gigaam":
            return GigaAMProvider(
                model_dir=Path(s.gigaam_model_dir),
                model_name=s.gigaam_model_name,
                quantization=s.gigaam_quantization,
                num_threads=s.asr_threads if s.asr_threads > 0 else None,
            )
        if provider_id == "parakeet":
            runtime_dir = s.parakeet_cuda_dir if s.asr_device == "cuda" else s.parakeet_cpu_dir
            return ParakeetProvider(
                model_path=Path(s.parakeet_model_path),
                runtime_dir=Path(runtime_dir),
                device=s.asr_device,
            )
        if provider_id == "sherpa_onnx":
            prov = SherpaOnnxProvider(
                parakeet_dir=Path(s.sherpa_parakeet_dir) if s.sherpa_parakeet_dir else None,
                whisper_dir=Path(s.sherpa_whisper_dir) if s.sherpa_whisper_dir else None,
                num_threads=s.asr_threads if s.asr_threads > 0 else None,
            )
            prov.set_hotwords(self._hotwords)
            return prov
        if provider_id == "whisper_cpp":
            backend = "cpu" if s.asr_device == "cpu" else "vulkan"
            return WhisperCppProvider(
                cli_exe=Path(s.whisper_cli_exe),
                model_path=Path(s.whisper_model_path),
                backend=backend,
            )
        raise NotImplementedError(
            f"ASR-провайдер '{provider_id}' пока не подключён. "
            "Доступные: 'auto', 'gigaam', 'sherpa_onnx', 'whisper_cpp', 'parakeet'."
        )

    def get_provider(self, language: str = "auto") -> ASRProvider:
        with self._lock:
            provider_id = self.resolve_provider_id(language)
            # Release other loaded ASR providers when switching engines to keep RAM lean.
            for other_id in list(self._providers.keys()):
                if other_id != provider_id:
                    other = self._providers.pop(other_id, None)
                    self._keys.pop(other_id, None)
                    if other is not None:
                        other.close()

            key = self._build_key(provider_id, self.settings)
            existing = self._providers.get(provider_id)
            if existing is not None and self._keys.get(provider_id) == key:
                return existing
            if existing is not None:
                existing.close()
            prov = self._create_provider(provider_id, self.settings)
            self._providers[provider_id] = prov
            self._keys[provider_id] = key
            return prov

    def warmup(self, language: str = "auto") -> None:
        """Pre-load the active ASR model in memory so the first dictation is instant."""
        provider = self.get_provider(language=language)
        provider.load()

    def transcribe_wav(self, wav_path: Path, language: str = "auto") -> ASRResult:
        provider = self.get_provider(language=language)
        return provider.transcribe_wav(wav_path, language=language)

    def transcribe_samples(
        self,
        samples,
        sample_rate: int = 16000,
        language: str = "auto",
    ) -> ASRResult:
        """Transcribe in-memory PCM samples; falls back to an auto-cleaned tmp WAV if needed."""
        provider = self.get_provider(language=language)
        fn = getattr(provider, "transcribe_samples", None)
        if callable(fn):
            return cast(ASRResult, fn(samples, sample_rate, language=language))

        import numpy as np

        arr = np.asarray(samples)
        if arr.dtype != np.int16:
            arr = (np.clip(arr, -1.0, 1.0) * 32767.0).astype(np.int16)
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        tmp_wav = TMP_DIR / f"_vb_chunk_{uuid.uuid4().hex}.wav"
        try:
            with wave.open(str(tmp_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(int(sample_rate))
                wf.writeframes(arr.tobytes())
            return provider.transcribe_wav(tmp_wav, language=language)
        finally:
            try:
                tmp_wav.unlink(missing_ok=True)
            except OSError:
                pass

    def close_all(self) -> None:
        with self._lock:
            for prov in self._providers.values():
                prov.close()
            self._providers.clear()
            self._keys.clear()

    def close(self) -> None:
        """Alias for `close_all()` so shutdown hooks can treat ASRManager like ASRProvider."""
        self.close_all()


def describe_asr_route(settings: AppSettings, language: str = "auto") -> str:
    """Stateless helper for UI to preview which ASR model will run for `language`."""
    return ASRManager(settings).describe_route(language)
