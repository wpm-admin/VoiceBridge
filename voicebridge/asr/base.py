from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class WordTimestamp:
    word: str
    start: float
    end: float
    confidence: float = 1.0


@dataclass
class ASRResult:
    text: str
    words: list[WordTimestamp] = field(default_factory=list)
    language: str = "auto"
    model_name: str = ""
    duration_sec: float = 0.0


class ASRProvider(Protocol):
    name: str

    @property
    def supported_languages(self) -> tuple[str, ...]: ...

    @property
    def supports_forced_language(self) -> bool: ...

    def load(self) -> None: ...

    def is_loaded(self) -> bool: ...

    def transcribe_wav(self, wav_path: Path, language: str = "auto") -> ASRResult: ...

    def close(self) -> None: ...
