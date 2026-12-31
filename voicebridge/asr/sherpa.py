from __future__ import annotations

import gc
import os
import threading
import wave
from pathlib import Path

from .base import ASRResult


def auto_asr_threads(cpu_count: int | None = None) -> int:
    """Pick safe ASR thread count from the host CPU (min 4 when available, never exceeds cores)."""
    total = int(cpu_count if cpu_count is not None else (os.cpu_count() or 4))
    total = max(1, total)
    return min(total, max(4, total // 2))


class SherpaOnnxProvider:
    """Unified CPU-first adapter for k2-fsa/sherpa-onnx (~14-22 MB wheel).

    Routes automatically inside one runtime:
    - language == 'auto' -> Parakeet TDT v3 ONNX (ultra-fast on CPU, 25 EU langs incl. RU/EN/IT)
    - explicit language   -> Whisper ONNX (forced `language="..."`, covers IT/RU/EN/FR/DE/JA/ZH)
    """

    supported_languages = ("auto", "ru", "en", "uk", "be", "it", "fr", "de", "ja", "zh")

    def __init__(
        self,
        *,
        parakeet_dir: Path | None = None,
        whisper_dir: Path | None = None,
        num_threads: int | None = None,
    ) -> None:
        self.parakeet_dir = Path(parakeet_dir) if parakeet_dir else None
        self.whisper_dir = Path(whisper_dir) if whisper_dir else None
        # 0/None -> auto-detect from host CPU count (min 4 when available, never exceeds cores).
        self.num_threads = int(num_threads) if num_threads and int(num_threads) > 0 else auto_asr_threads()
        self.name = "sherpa-onnx (CPU)"
        self._lock = threading.Lock()
        self._parakeet = None
        self._whisper = None
        self._whisper_lang = ""
        self._parakeet_hotwords = None
        self._hotwords_str = ""

    def set_hotwords(self, hotwords: str) -> None:
        """Set boosted terms for Parakeet (empty disables). Rebuilds the beam recognizer lazily."""
        hw = (hotwords or "").strip()
        if hw == self._hotwords_str:
            return
        self._hotwords_str = hw
        with self._lock:
            self._parakeet_hotwords = None

    @property
    def supports_forced_language(self) -> bool:
        return self.whisper_dir is not None and self.whisper_dir.exists()

    def has_parakeet(self) -> bool:
        return self.parakeet_dir is not None and self.parakeet_dir.exists()

    # Languages natively covered by Parakeet TDT v3 (fast ~0.5 s on CPU)
    _PARAKEET_LANGS = ("auto", "ru", "en", "it", "fr", "de", "es", "pt", "nl", "pl", "uk")

    def select_engine_kind(self, language: str) -> str:
        """Keep fast Parakeet v3 ONNX for auto & European languages; use Whisper for JA/ZH."""
        lang = (language or "auto").strip().lower()
        if lang in self._PARAKEET_LANGS and self.has_parakeet():
            return "parakeet"
        if lang != "auto" and self.supports_forced_language:
            return "whisper"
        if self.has_parakeet():
            return "parakeet"
        if self.supports_forced_language:
            return "whisper"
        raise FileNotFoundError(
            "Модели sherpa-onnx не найдены. Укажите папку Parakeet ONNX или Whisper ONNX в настройках."
        )

    def is_loaded(self) -> bool:
        with self._lock:
            return self._parakeet is not None or self._whisper is not None

    def load(self) -> None:
        """Pre-warm the default Parakeet recognizer (or Whisper if Parakeet isn't present)."""
        with self._lock:
            if self.has_parakeet():
                self._load_parakeet()
            elif self.supports_forced_language:
                self._load_whisper("ru")

    def _import_sherpa(self):
        try:
            import sherpa_onnx

            return sherpa_onnx
        except ImportError as exc:
            raise RuntimeError(
                "Пакет sherpa-onnx не установлен. Установите: pip install sherpa-onnx"
            ) from exc

    def _load_parakeet(self):
        if self._parakeet is not None:
            return self._parakeet
        assert self.parakeet_dir is not None
        if self._whisper is not None:
            self._whisper = None
            self._whisper_lang = ""
            gc.collect()
        sherpa = self._import_sherpa()
        enc = _find_onnx(self.parakeet_dir, "encoder")
        dec = _find_onnx(self.parakeet_dir, "decoder")
        joi = _find_onnx(self.parakeet_dir, "joiner")
        tok = self.parakeet_dir / "tokens.txt"
        factory = getattr(sherpa.OfflineRecognizer, "from_transducer", None) or getattr(
            sherpa.OfflineRecognizer, "from_nemo_transducer"
        )
        self._parakeet = factory(
            encoder=str(enc),
            decoder=str(dec),
            joiner=str(joi),
            tokens=str(tok),
            model_type="nemo_transducer",
            provider="cpu",
            num_threads=self.num_threads,
        )
        return self._parakeet

    def _load_parakeet_hotwords(self):
        """Separate beam-search recognizer for hotword biasing; keeps the fast greedy path intact."""
        if self._parakeet_hotwords is not None:
            return self._parakeet_hotwords
        assert self.parakeet_dir is not None
        bpe = self.parakeet_dir / "bpe.vocab"
        if not bpe.exists():
            return None
        sherpa = self._import_sherpa()
        enc = _find_onnx(self.parakeet_dir, "encoder")
        dec = _find_onnx(self.parakeet_dir, "decoder")
        joi = _find_onnx(self.parakeet_dir, "joiner")
        tok = self.parakeet_dir / "tokens.txt"
        factory = getattr(sherpa.OfflineRecognizer, "from_transducer", None) or getattr(
            sherpa.OfflineRecognizer, "from_nemo_transducer"
        )
        self._parakeet_hotwords = factory(
            encoder=str(enc),
            decoder=str(dec),
            joiner=str(joi),
            tokens=str(tok),
            model_type="nemo_transducer",
            provider="cpu",
            num_threads=self.num_threads,
            decoding_method="modified_beam_search",
            modeling_unit="bpe",
            bpe_vocab=str(bpe),
            hotwords_score=2.0,
        )
        return self._parakeet_hotwords

    def _load_whisper(self, language: str):
        assert self.whisper_dir is not None
        lang = "" if language == "auto" else language
        if self._whisper is not None and self._whisper_lang == lang:
            return self._whisper
        unloaded = False
        if self._parakeet is not None:
            self._parakeet = None
            unloaded = True
        if self._whisper is not None:
            self._whisper = None
            self._whisper_lang = ""
            unloaded = True
        if unloaded:
            gc.collect()
        sherpa = self._import_sherpa()
        enc = _find_onnx(self.whisper_dir, "encoder")
        dec = _find_onnx(self.whisper_dir, "decoder")
        tok = _find_tokens(self.whisper_dir)
        self._whisper = sherpa.OfflineRecognizer.from_whisper(
            encoder=str(enc),
            decoder=str(dec),
            tokens=str(tok),
            language=lang,
            task="transcribe",
            provider="cpu",
            num_threads=self.num_threads,
        )
        self._whisper_lang = lang
        return self._whisper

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
            arr = arr.astype(np.float32) / 32768.0
        duration = len(arr) / float(sample_rate) if sample_rate > 0 else 0.0
        if len(arr) == 0:
            kind = self.select_engine_kind(language)
            label = (
                "sherpa-onnx Parakeet v3 (CPU)"
                if kind == "parakeet"
                else f"sherpa-onnx Whisper ({language.upper()}, CPU)"
            )
            return ASRResult(text="", words=[], language=language, model_name=label, duration_sec=0.0)

        kind = self.select_engine_kind(language)
        with self._lock:
            hotwords_active = kind == "parakeet" and bool(self._hotwords_str)
            if kind == "parakeet":
                recognizer = (
                    self._load_parakeet_hotwords() if hotwords_active else None
                ) or self._load_parakeet()
            else:
                recognizer = self._load_whisper(language)
            use_hotwords = hotwords_active and recognizer is self._parakeet_hotwords
            stream = recognizer.create_stream(self._hotwords_str if use_hotwords else None)
            stream.accept_waveform(int(sample_rate), arr)
            decode_stream = getattr(recognizer, "decode_stream", None)
            if callable(decode_stream):
                decode_stream(stream)
            else:
                decode_legacy = getattr(recognizer, "decode", None)
                if callable(decode_legacy):
                    decode_legacy(stream)
                else:
                    raise AttributeError(
                        "sherpa-onnx OfflineRecognizer has neither decode_stream nor decode"
                    )
            text = str(stream.result.text).strip()
            detected = str(getattr(stream.result, "lang", "") or language)

        model_label = (
            "sherpa-onnx Parakeet v3 (CPU)"
            if kind == "parakeet"
            else f"sherpa-onnx Whisper ({language.upper()}, CPU)"
        )
        return ASRResult(
            text=text,
            words=[],
            language=detected or language,
            model_name=model_label,
            duration_sec=duration,
        )

    def transcribe_wav(self, wav_path: Path, language: str = "auto") -> ASRResult:
        wav_path = Path(wav_path).resolve()
        samples, sample_rate, _duration = _read_wav_float32(wav_path)
        return self.transcribe_samples(samples, sample_rate, language=language)

    def close(self) -> None:
        with self._lock:
            self._parakeet = None
            self._parakeet_hotwords = None
            self._whisper = None
            self._whisper_lang = ""


def _find_onnx(folder: Path, prefix: str) -> Path:
    candidates = sorted(folder.glob(f"*{prefix}*.int8.onnx")) or sorted(folder.glob(f"*{prefix}*.onnx"))
    if not candidates:
        raise FileNotFoundError(f"Не найден файл *{prefix}*.onnx в {folder}")
    return candidates[0]


def _find_tokens(folder: Path) -> Path:
    candidates = sorted(folder.glob("*tokens*.txt"))
    if not candidates:
        raise FileNotFoundError(f"Не найден tokens.txt в {folder}")
    return candidates[0]


def _read_wav_float32(wav_path: Path):
    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    duration = n / float(sr) if sr else 0.0
    return samples, sr, duration
