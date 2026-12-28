from __future__ import annotations

import gc
import threading
import wave
from pathlib import Path

from .base import ASRResult
from .sherpa import auto_asr_threads


def has_gigaam_model_files(model_dir: Path | None) -> bool:
    """Return True if `model_dir` exists and contains at least one ONNX model file."""
    if model_dir is None:
        return False
    p = Path(model_dir)
    if not p.is_dir():
        return False
    return any(p.rglob("*.onnx"))


class GigaAMProvider:
    """CPU-first adapter for GigaAM (v4/v3 E2E) via lightweight `onnx-asr`.

    Loads strictly from a local model directory (`offline=True` via existing `path`)
    so dictation never makes network calls and respects `local_only=True`.
    GigaAM v4 E2E (`gigaam-v4-e2e-rnnt`) natively supports bilingual Russian + English
    with built-in punctuation, capitalization, and text normalization.
    """

    supported_languages = ("auto", "ru", "en")
    supports_forced_language = False

    def __init__(
        self,
        *,
        model_dir: Path,
        model_name: str = "gigaam-v4-e2e-rnnt",
        quantization: str = "int8",
        num_threads: int | None = None,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.model_name = (model_name or "gigaam-v4-e2e-rnnt").strip()
        self.quantization = (quantization or "").strip()
        self.num_threads = (
            int(num_threads) if num_threads and int(num_threads) > 0 else auto_asr_threads()
        )
        self.name = f"onnx-asr {self.model_name} (CPU)"
        self._lock = threading.Lock()
        self._model = None

    def has_model(self) -> bool:
        return has_gigaam_model_files(self.model_dir)

    def is_loaded(self) -> bool:
        with self._lock:
            return self._model is not None

    def _import_onnx_asr(self):
        try:
            import onnx_asr
            import onnxruntime

            return onnx_asr, onnxruntime
        except ImportError as exc:
            raise RuntimeError(
                "Пакет onnx-asr не установлен. Установите: pip install \"onnx-asr[cpu,hub]\""
            ) from exc

    def _load_locked(self):
        if self._model is not None:
            return self._model
        if not self.has_model():
            raise FileNotFoundError(
                f"Модель GigaAM не найдена: {self.model_dir}. "
                "Скачайте через scripts/download_gigaam_model.ps1"
            )
        onnx_asr, onnxruntime = self._import_onnx_asr()
        sess_options = onnxruntime.SessionOptions()
        sess_options.intra_op_num_threads = self.num_threads
        sess_options.inter_op_num_threads = 1
        self._model = onnx_asr.load_model(
            self.model_name,
            path=self.model_dir,
            quantization=self.quantization or None,
            sess_options=sess_options,
            providers=["CPUExecutionProvider"],
        )
        return self._model

    def load(self) -> None:
        with self._lock:
            self._load_locked()

    def transcribe_samples(
        self,
        samples,
        sample_rate: int = 16000,
        language: str = "auto",
    ) -> ASRResult:
        """Transcribe an in-memory 1D mono PCM array (int16 or float32) with zero disk I/O."""
        import numpy as np

        arr = np.asarray(samples).reshape(-1)
        if arr.dtype != np.float32:
            if np.issubdtype(arr.dtype, np.integer):
                arr = arr.astype(np.float32) / 32768.0
            else:
                arr = arr.astype(np.float32)
        arr = np.ascontiguousarray(arr, dtype=np.float32)

        sr = int(sample_rate) if sample_rate else 16000
        duration = len(arr) / float(sr) if sr > 0 else 0.0
        if len(arr) == 0:
            return ASRResult(
                text="",
                words=[],
                language=language or "auto",
                model_name=self.name,
                duration_sec=0.0,
            )

        with self._lock:
            model = self._load_locked()
            raw = model.recognize(arr, sample_rate=sr)

        if isinstance(raw, list):
            text = " ".join(str(x).strip() for x in raw if str(x).strip()).strip()
        else:
            text = str(raw or "").strip()

        return ASRResult(
            text=text,
            words=[],
            language=language or "auto",
            model_name=self.name,
            duration_sec=duration,
        )

    def transcribe_wav(self, wav_path: Path, language: str = "auto") -> ASRResult:
        wav_path = Path(wav_path).resolve()
        samples, sample_rate = _read_wav_float32(wav_path)
        return self.transcribe_samples(samples, sample_rate, language=language)

    def close(self) -> None:
        with self._lock:
            had_model = self._model is not None
            self._model = None
        if had_model:
            gc.collect()


def _read_wav_float32(wav_path: Path):
    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        ch = wf.getnchannels()
        raw = wf.readframes(n)
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        samples = samples.reshape(-1, ch).mean(axis=1)
    return samples, sr
