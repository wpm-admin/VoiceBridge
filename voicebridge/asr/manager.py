from __future__ import annotations

import threading
from pathlib import Path

from ..config import AppSettings
from .base import ASRProvider, ASRResult
from .parakeet import ParakeetProvider


class ASRManager:
    """Registry and lazy loader for speech-to-text providers.

    Currently ships with FluidVoice's Parakeet TDT v3 (CPU default / CUDA optional).
    Designed so GigaAM v3 (RU) and Whisper (JA/ZH/FR/DE) can plug in without UI changes.
    """

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._provider: ASRProvider | None = None
        self._key: tuple[str, str, str, str] | None = None

    def update_settings(self, settings: AppSettings) -> None:
        with self._lock:
            self.settings = settings

    def _build_key(self, settings: AppSettings) -> tuple[str, str, str, str]:
        runtime_dir = (
            settings.parakeet_cuda_dir
            if settings.asr_device == "cuda"
            else settings.parakeet_cpu_dir
        )
        return (
            settings.asr_provider,
            settings.asr_device,
            settings.parakeet_model_path,
            runtime_dir,
        )

    def get_provider(self) -> ASRProvider:
        with self._lock:
            key = self._build_key(self.settings)
            if self._provider is not None and self._key == key:
                return self._provider

            if self._provider is not None:
                self._provider.close()
                self._provider = None

            provider_id, device, model_path, runtime_dir = key
            if provider_id == "parakeet":
                self._provider = ParakeetProvider(
                    model_path=Path(model_path),
                    runtime_dir=Path(runtime_dir),
                    device=device,
                )
            else:
                # Future extension point: gigaam / whisper
                raise NotImplementedError(
                    f"ASR-провайдер '{provider_id}' пока не подключён. Выберите 'parakeet'."
                )
            self._key = key
            return self._provider

    def transcribe_wav(self, wav_path: Path, language: str = "auto") -> ASRResult:
        provider = self.get_provider()
        return provider.transcribe_wav(wav_path, language=language)

    def close(self) -> None:
        with self._lock:
            if self._provider is not None:
                self._provider.close()
                self._provider = None
                self._key = None
