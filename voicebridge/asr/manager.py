from __future__ import annotations

import threading
import uuid
import wave
from pathlib import Path

from ..config import TMP_DIR, AppSettings
from .base import ASRProvider, ASRResult
from .parakeet import ParakeetProvider
from .sherpa import SherpaOnnxProvider
from .whisper_cpp import WhisperCppProvider


class ASRManager:
    """Registry, lazy loader, and smart router for ASR providers.

    In `asr_provider='auto'` mode:
    - `language == 'auto'`: prefers fast Parakeet (sherpa-onnx if installed, else FluidVoice parakeet.dll).
    - explicit language (e.g. 'it', 'ru', 'en', 'ja', 'zh'): routes to a provider that
      supports forced language (`whisper_cpp` or `sherpa_onnx` Whisper) when configured,
      and gracefully falls back to `parakeet` otherwise.
    """

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._providers: dict[str, ASRProvider] = {}
        self._keys: dict[str, tuple] = {}

    def update_settings(self, settings: AppSettings) -> None:
        with self._lock:
            self.settings = settings

    def _has_whisper_cpp(self, s: AppSettings) -> bool:
        return Path(s.whisper_cli_exe).exists() and Path(s.whisper_model_path).exists()

    def _has_sherpa_parakeet(self, s: AppSettings) -> bool:
        return Path(s.sherpa_parakeet_dir).exists()

    def _has_sherpa_whisper(self, s: AppSettings) -> bool:
        return Path(s.sherpa_whisper_dir).exists()

    def resolve_provider_id(self, language: str = "auto") -> str:
        """Determine which ASR provider ID should handle the requested language."""
        s = self.settings
        configured = (s.asr_provider or "auto").strip().lower()
        if configured != "auto":
            return configured

        lang = (language or "auto").strip().lower()
        if lang != "auto":
            if self._has_whisper_cpp(s):
                return "whisper_cpp"
            if self._has_sherpa_whisper(s):
                return "sherpa_onnx"
            # Fallback to parakeet (caller/UI can warn that forced language isn't supported)
            return "sherpa_onnx" if self._has_sherpa_parakeet(s) else "parakeet"

        if self._has_sherpa_parakeet(s):
            return "sherpa_onnx"
        return "parakeet"

    def supports_forced_language(self) -> bool:
        s = self.settings
        configured = (s.asr_provider or "auto").strip().lower()
        if configured == "whisper_cpp":
            return True
        if configured == "sherpa_onnx":
            return self._has_sherpa_whisper(s)
        if configured == "parakeet":
            return False
        return self._has_whisper_cpp(s) or self._has_sherpa_whisper(s)

    def _build_key(self, provider_id: str, s: AppSettings) -> tuple:
        if provider_id == "parakeet":
            runtime_dir = s.parakeet_cuda_dir if s.asr_device == "cuda" else s.parakeet_cpu_dir
            return (provider_id, s.asr_device, s.parakeet_model_path, runtime_dir)
        if provider_id == "sherpa_onnx":
            return (provider_id, s.sherpa_parakeet_dir, s.sherpa_whisper_dir)
        if provider_id == "whisper_cpp":
            return (provider_id, s.asr_device, s.whisper_cli_exe, s.whisper_model_path)
        return (provider_id,)

    def _create_provider(self, provider_id: str, s: AppSettings) -> ASRProvider:
        if provider_id == "parakeet":
            runtime_dir = s.parakeet_cuda_dir if s.asr_device == "cuda" else s.parakeet_cpu_dir
            return ParakeetProvider(
                model_path=Path(s.parakeet_model_path),
                runtime_dir=Path(runtime_dir),
                device=s.asr_device,
            )
        if provider_id == "sherpa_onnx":
            return SherpaOnnxProvider(
                parakeet_dir=Path(s.sherpa_parakeet_dir) if s.sherpa_parakeet_dir else None,
                whisper_dir=Path(s.sherpa_whisper_dir) if s.sherpa_whisper_dir else None,
                num_threads=s.asr_threads if s.asr_threads > 0 else None,
            )
        if provider_id == "whisper_cpp":
            backend = "cpu" if s.asr_device == "cpu" else "vulkan"
            return WhisperCppProvider(
                cli_exe=Path(s.whisper_cli_exe),
                model_path=Path(s.whisper_model_path),
                backend=backend,
            )
        raise NotImplementedError(
            f"ASR-провайдер '{provider_id}' пока не подключён. "
            "Доступные: 'auto', 'parakeet', 'sherpa_onnx', 'whisper_cpp'."
        )

    def get_provider(self, language: str = "auto") -> ASRProvider:
        with self._lock:
            provider_id = self.resolve_provider_id(language)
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
            return fn(samples, sample_rate, language=language)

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
            if tmp_wav.exists():
                try:
                    tmp_wav.unlink()
                except OSError:
                    pass

    def close(self) -> None:
        with self._lock:
            for prov in self._providers.values():
                try:
                    prov.close()
                except Exception:
                    pass
            self._providers.clear()
            self._keys.clear()
