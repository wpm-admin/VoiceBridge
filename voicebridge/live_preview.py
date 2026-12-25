from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable


def should_refresh_preview(
    current_samples: int,
    last_samples: int,
    sample_rate: int = 16000,
    *,
    min_total_sec: float = 1.0,
    min_delta_sec: float = 0.8,
    max_total_sec: float = 12.0,
) -> bool:
    """Return True when enough new audio arrived to justify a live ASR preview pass.

    Stops refreshing full-buffer preview after `max_total_sec` so a multi-minute
    monologue can never lock ONNX Runtime or cause a 2x decode stall on Stop.
    """
    if sample_rate <= 0:
        return False
    total_sec = current_samples / float(sample_rate)
    if total_sec < min_total_sec or total_sec > max_total_sec:
        return False
    return ((current_samples - last_samples) / float(sample_rate)) >= min_delta_sec


def is_preview_fresh_enough(
    final_duration_sec: float,
    preview_duration_sec: float,
    preview_text: str,
    *,
    max_gap_sec: float = 0.35,
) -> bool:
    """Return True if the latest live preview already covers almost the entire utterance."""
    if not (preview_text or "").strip():
        return False
    if preview_duration_sec <= 0.0 or final_duration_sec <= 0.0:
        return False
    return (final_duration_sec - preview_duration_sec) <= max_gap_sec


class LivePreviewWorker:
    """Background daemon loop updating transcribed text live while recording.

    - Never auto-pastes during recording (avoids duplicated text in target apps).
    - Tracks the last decoded duration so Stop can skip a redundant ASR pass when fresh.
    """

    def __init__(
        self,
        *,
        recorder,
        asr,
        wav_path: Path,
        language: str = "auto",
        on_preview: Callable[[str], None] | None = None,
        interval_sec: float = 1.1,
    ) -> None:
        self._recorder = recorder
        self._asr = asr
        self._wav_path = Path(wav_path)
        self._language = language
        self._on_preview = on_preview
        self._interval_sec = max(0.5, float(interval_sec))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._last_text = ""
        self._last_duration_sec = 0.0

    @property
    def last_result(self) -> tuple[str, float]:
        with self._lock:
            return self._last_text, self._last_duration_sec

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout_sec: float = 1.5) -> tuple[str, float]:
        self._stop_event.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout_sec)
        self._thread = None
        if self._wav_path.exists():
            try:
                self._wav_path.unlink()
            except OSError:
                pass
        return self.last_result

    def _run(self) -> None:
        last_samples = 0
        sr = int(getattr(self._recorder, "sample_rate", 16000))
        while not self._stop_event.wait(self._interval_sec):
            if not getattr(self._recorder, "is_recording", False):
                break
            cur_samples = int(self._recorder.buffered_samples())
            if not should_refresh_preview(cur_samples, last_samples, sr):
                continue
            dur, n_samples = self._recorder.snapshot_to_wav(self._wav_path)
            if self._stop_event.is_set() or dur <= 0.0:
                break
            try:
                res = self._asr.transcribe_wav(self._wav_path, language=self._language)
                text = res.text.strip()
            except Exception:
                continue
            # Keep completed preview even if Stop fired mid-pass so Stop can reuse it
            # instead of decoding the same audio a second time.
            last_samples = n_samples
            with self._lock:
                if text:
                    self._last_text = text
                    self._last_duration_sec = dur
            if self._stop_event.is_set():
                break
            if text and self._on_preview is not None:
                self._on_preview(text)
