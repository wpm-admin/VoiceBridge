from __future__ import annotations

import ctypes
import json
import os
import threading
import time
import wave
from pathlib import Path

from ..config import TMP_DIR
from .base import ASRResult, WordTimestamp


class ParakeetProvider:
    """Wrapper over parakeet.cpp's parakeet.dll (Parakeet TDT v3).

    Runs on CPU by default (0 MiB VRAM); CUDA can be selected in Settings.
    Note: Parakeet TDT v3 always auto-detects language (no forced-language API).
    """

    supports_forced_language = False
    supported_languages = (
        "auto",
        "ru",
        "en",
        "fr",
        "de",
        "es",
        "it",
        "pt",
        "nl",
        "pl",
        "uk",
    )

    def __init__(self, model_path: Path, runtime_dir: Path, device: str = "cpu") -> None:
        self.model_path = Path(model_path)
        self.runtime_dir = Path(runtime_dir)
        self.device = device
        self.name = f"Parakeet TDT v3 ({device.upper()})"
        self._lock = threading.Lock()
        self._dll: ctypes.CDLL | None = None
        self._ctx: int | None = None
        self._dll_dir_handle = None

    def is_loaded(self) -> bool:
        with self._lock:
            return self._ctx is not None

    def load(self) -> None:
        with self._lock:
            if self._ctx is not None:
                return
            if not self.runtime_dir.exists():
                raise FileNotFoundError(f"Не найден runtime parakeet: {self.runtime_dir}")
            dll_path = self.runtime_dir / "parakeet.dll"
            if not dll_path.exists():
                raise FileNotFoundError(f"Не найден parakeet.dll: {dll_path}")
            if not self.model_path.exists():
                raise FileNotFoundError(f"Не найдена модель Parakeet: {self.model_path}")

            if self._dll_dir_handle is None:
                self._dll_dir_handle = os.add_dll_directory(str(self.runtime_dir))
            dll = ctypes.CDLL(str(dll_path))
            dll.parakeet_capi_load.argtypes = [ctypes.c_char_p]
            dll.parakeet_capi_load.restype = ctypes.c_void_p
            dll.parakeet_capi_last_error.argtypes = [ctypes.c_void_p]
            dll.parakeet_capi_last_error.restype = ctypes.c_char_p
            dll.parakeet_capi_transcribe_path_json.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_int,
            ]
            dll.parakeet_capi_transcribe_path_json.restype = ctypes.c_void_p
            dll.parakeet_capi_free_string.argtypes = [ctypes.c_void_p]
            dll.parakeet_capi_free.argtypes = [ctypes.c_void_p]

            ctx = dll.parakeet_capi_load(str(self.model_path).encode("utf-8"))
            if not ctx:
                err = dll.parakeet_capi_last_error(None)
                detail = err.decode("utf-8", errors="ignore") if err else "unknown error"
                raise RuntimeError(f"parakeet_capi_load failed: {detail}")

            self._dll = dll
            self._ctx = ctx

    def transcribe_wav(self, wav_path: Path, language: str = "auto") -> ASRResult:
        self.load()
        wav_path = Path(wav_path).resolve()
        duration = _wav_duration(wav_path)

        with self._lock:
            assert self._dll is not None and self._ctx is not None
            use_path = wav_path
            cleanup_tmp = False
            try:
                encoded_path = str(use_path).encode("ascii")
            except UnicodeEncodeError:
                TMP_DIR.mkdir(parents=True, exist_ok=True)
                use_path = TMP_DIR / f"_vb_{int(time.time() * 1000)}.wav"
                use_path.write_bytes(wav_path.read_bytes())
                encoded_path = str(use_path).encode("ascii")
                cleanup_tmp = True

            try:
                ptr = self._dll.parakeet_capi_transcribe_path_json(
                    self._ctx, encoded_path, 0
                )
                if not ptr:
                    err = self._dll.parakeet_capi_last_error(self._ctx)
                    detail = err.decode("utf-8", errors="ignore") if err else "unknown error"
                    raise RuntimeError(f"parakeet_capi_transcribe_path_json failed: {detail}")
                raw = ctypes.string_at(ptr).decode("utf-8")
                self._dll.parakeet_capi_free_string(ptr)
            finally:
                if cleanup_tmp and use_path.exists():
                    try:
                        use_path.unlink()
                    except OSError:
                        pass

        data = json.loads(raw)
        words = [
            WordTimestamp(
                word=str(w.get("w", "")).strip(),
                start=float(w.get("start", 0.0)),
                end=float(w.get("end", 0.0)),
                confidence=float(w.get("conf", 1.0)),
            )
            for w in data.get("words", [])
            if str(w.get("w", "")).strip()
        ]
        text = str(data.get("text", "")).strip()
        if not text and words:
            text = " ".join(w.word for w in words)

        return ASRResult(
            text=text,
            words=words,
            language=str(data.get("language", language) or language),
            model_name=self.name,
            duration_sec=duration,
        )

    def close(self) -> None:
        with self._lock:
            if self._dll is not None and self._ctx is not None:
                try:
                    self._dll.parakeet_capi_free(self._ctx)
                except Exception:
                    pass
            self._ctx = None


def _wav_duration(wav_path: Path) -> float:
    try:
        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            return wf.getnframes() / float(sr) if sr else 0.0
    except Exception:
        return 0.0
