from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Protocol


@dataclass
class TTSResultChunk:
    """Streaming PCM chunk contract aligned with reference TTS adapter (core/tts.py)."""

    sample_rate: int
    pcm_s16le: bytes


class TTSProvider(Protocol):
    """Future extension seam for local/remote voice replies (v0.3).

    Planned backends:
    - PiperTTS (local CPU, RU/EN/DE/IT — ensure ASCII/8.3 path for eSpeak on Windows)
    - VoskTTS (local CPU)
    - OpenAI-compatible /audio/speech (e.g. Qwen3-TTS with voice cloning)
    """

    name: str
    supported_languages: tuple[str, ...]

    def is_ready(self) -> bool: ...

    def synth(
        self,
        text: str,
        *,
        language: str = "ru",
        voice_id: str = "",
        speed: float = 1.0,
    ) -> Iterator[TTSResultChunk]: ...
