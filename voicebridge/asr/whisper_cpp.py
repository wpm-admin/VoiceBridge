from __future__ import annotations

import json
import os
import subprocess
import threading
import wave
from pathlib import Path

from ..config import TMP_DIR
from .base import ASRResult, WordTimestamp


def _parse_ts(ts: str) -> float:
    """Parse Whisper JSON timestamp 'HH:MM:SS,mmm' to seconds."""
    raw = (ts or "").strip().replace(".", ",")
    if "," not in raw:
        return 0.0
    hms, ms_s = raw.split(",", 1)
    parts = hms.split(":")
    if len(parts) != 3:
        return 0.0
    try:
        h, m, s = int(parts[0]), int(parts[1]), int(parts[2])
        ms = int(ms_s[:3].ljust(3, "0"))
        return h * 3600 + m * 60 + s + ms / 1000.0
    except ValueError:
        return 0.0


def parse_whisper_json(
    payload: dict,
    *,
    model_name: str = "whisper.cpp",
    duration_sec: float = 0.0,
) -> ASRResult:
    """Convert whisper-cli `-oj` JSON output into a normalized ASRResult."""
    lang = str((payload.get("result") or {}).get("language") or "auto")
    words: list[WordTimestamp] = []
    texts: list[str] = []

    for seg in payload.get("transcription") or []:
        t = str(seg.get("text", "")).strip()
        if not t:
            continue
        ts = seg.get("timestamps") or {}
        start = _parse_ts(str(ts.get("from", "")))
        end = _parse_ts(str(ts.get("to", "")))
        texts.append(t)
        words.append(WordTimestamp(word=t, start=start, end=max(start, end)))

    return ASRResult(
        text=" ".join(texts).strip(),
        words=words,
        language=lang,
        model_name=model_name,
        duration_sec=duration_sec,
    )


class WhisperCppProvider:
    """Wrapper over whisper.cpp CLI (`whisper-cli.exe`, CPU or Vulkan).

    Supports deterministic forced language selection (`-l ru|en|it|fr|de|ja|zh`)
    and works on NVIDIA / AMD / Intel GPUs via prebuilt Vulkan binaries without CUDA bloat.
    """

    supports_forced_language = True
    supported_languages = ("auto", "ru", "en", "uk", "be", "it", "fr", "de", "ja", "zh")

    def __init__(
        self,
        cli_exe: Path,
        model_path: Path,
        *,
        backend: str = "vulkan",
        threads: int | None = None,
    ) -> None:
        self.cli_exe = Path(cli_exe)
        self.model_path = Path(model_path)
        self.backend = (backend or "vulkan").strip().lower()
        self.threads = threads or max(2, min(8, (os.cpu_count() or 4) // 2))
        self.name = f"Whisper ({self.backend.capitalize()})"
        self._lock = threading.Lock()

    def is_loaded(self) -> bool:
        return self.cli_exe.exists() and self.model_path.exists()

    def load(self) -> None:
        if not self.cli_exe.exists():
            raise FileNotFoundError(f"Не найден whisper-cli.exe: {self.cli_exe}")
        if not self.model_path.exists():
            raise FileNotFoundError(f"Не найдена модель Whisper: {self.model_path}")

    def build_command(
        self,
        wav_path: Path,
        *,
        language: str = "auto",
        out_prefix: Path,
    ) -> list[str]:
        lang = (language or "auto").strip().lower()
        cmd = [
            str(self.cli_exe),
            "-m",
            str(self.model_path),
            "-f",
            str(wav_path),
            "-l",
            lang,
            "-t",
            str(self.threads),
            "-oj",
            "-of",
            str(out_prefix),
            "-nt" if False else "-np",
        ]
        if self.backend == "cpu":
            cmd.append("-ng")
        return cmd

    def transcribe_wav(self, wav_path: Path, language: str = "auto") -> ASRResult:
        self.load()
        wav_path = Path(wav_path).resolve()
        duration = _wav_duration(wav_path)
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        out_prefix = TMP_DIR / "_vb_whisper_out"
        out_json = out_prefix.with_suffix(".json")
        if out_json.exists():
            try:
                out_json.unlink()
            except OSError:
                pass

        cmd = self.build_command(wav_path, language=language, out_prefix=out_prefix)
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with self._lock:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creation_flags,
                timeout=180,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()[:300]
                raise RuntimeError(f"whisper-cli ошибка (код {proc.returncode}): {detail}")
            if not out_json.exists():
                raise RuntimeError("whisper-cli не создал JSON-файл результата")
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            try:
                out_json.unlink()
            except OSError:
                pass

        return parse_whisper_json(payload, model_name=self.name, duration_sec=duration)

    def close(self) -> None:
        return


def _wav_duration(wav_path: Path) -> float:
    try:
        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            return wf.getnframes() / float(sr) if sr else 0.0
    except Exception:
        return 0.0
