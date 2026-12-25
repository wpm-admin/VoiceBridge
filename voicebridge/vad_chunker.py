from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any


def _import_np():
    import numpy as np

    return np


@dataclass
class AudioChunk:
    """A contiguous 16 kHz mono int16 speech segment produced by VadChunker."""

    seq: int
    samples: Any  # np.ndarray[int16] | None after release()
    sample_rate: int
    duration_sec: float
    is_final: bool = False

    def release(self) -> None:
        """Drop audio buffer reference immediately once ASR no longer needs it."""
        self.samples = None


class VadChunker:
    """Incremental RMS VAD segmenter with hysteresis, pre-roll, and max-chunk cap.

    - Cuts on natural pauses (`silence_sec` below threshold after `min_speech_sec`).
    - Cuts cleanly at the lowest-energy frame when nonstop speech hits `max_chunk_sec`.
    - Assigns strictly monotonic `seq` IDs (0, 1, 2...) so downstream ASR/MT stay ordered.
    """

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        frame_ms: int = 32,
        rms_threshold: float = 0.004,
        min_speech_sec: float = 1.2,
        silence_sec: float = 0.65,
        pre_roll_sec: float = 0.16,
        tail_keep_sec: float = 0.16,
        max_chunk_sec: float = 22.0,
    ) -> None:
        self.sample_rate = max(8000, int(sample_rate))
        self.frame_samples = max(160, int(round(self.sample_rate * (frame_ms / 1000.0))))
        self.rms_threshold = float(rms_threshold)
        self.min_rms_threshold = min(self.rms_threshold, 0.0022)
        self._noise_rms = 0.0012

        self.min_speech_frames = max(1, int(round(min_speech_sec * self.sample_rate / self.frame_samples)))
        self.silence_frames_limit = max(1, int(round(silence_sec * self.sample_rate / self.frame_samples)))
        self.pre_roll_frames = max(0, int(round(pre_roll_sec * self.sample_rate / self.frame_samples)))
        self.tail_keep_frames = max(0, int(round(tail_keep_sec * self.sample_rate / self.frame_samples)))
        self.max_chunk_frames = max(
            self.min_speech_frames + 2,
            int(round(max_chunk_sec * self.sample_rate / self.frame_samples)),
        )

        np = _import_np()
        self._np = np
        self._pending = np.zeros(0, dtype=np.int16)
        self._preroll: deque[tuple[Any, float]] = deque(maxlen=max(1, self.pre_roll_frames))
        self._frames: list[Any] = []
        self._frame_rms: list[float] = []
        self._quiet_fallback: list[tuple[Any, float]] = []
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0
        self._next_seq = 0
        self._open_seq = 0

    @property
    def current_open_seq(self) -> int:
        return self._open_seq

    def current_open_samples_count(self) -> int:
        return len(self._frames) * self.frame_samples

    def current_open_duration_sec(self) -> float:
        if not self._in_speech:
            return 0.0
        return self.current_open_samples_count() / float(self.sample_rate)

    def snapshot_open_samples(self) -> tuple[Any, int, int] | None:
        """Return (int16_samples_copy, sample_count, open_seq) for intra-chunk preview."""
        if not self._in_speech or not self._frames:
            return None
        frames = list(self._frames)
        seq = self._open_seq
        audio = self._np.concatenate(frames, axis=0)
        return audio, len(audio), seq

    def _frame_energy(self, frame) -> float:
        np = self._np
        return float(np.sqrt(np.mean((frame.astype(np.float32) / 32768.0) ** 2)))

    def _emit_frames(self, frames: list[Any], *, is_final: bool) -> AudioChunk | None:
        if not frames:
            return None
        audio = self._np.concatenate(frames, axis=0)
        dur = len(audio) / float(self.sample_rate)
        seq = self._next_seq
        self._next_seq += 1
        self._open_seq = self._next_seq
        return AudioChunk(
            seq=seq,
            samples=audio,
            sample_rate=self.sample_rate,
            duration_sec=dur,
            is_final=is_final,
        )

    def _reset_open(self) -> None:
        self._frames = []
        self._frame_rms = []
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0

    def _entry_threshold(self) -> float:
        return max(self.min_rms_threshold, min(self.rms_threshold, self._noise_rms * 2.5))

    def _process_frame(self, frame) -> AudioChunk | None:
        rms = self._frame_energy(frame)
        entry_thresh = self._entry_threshold()
        exit_thresh = entry_thresh * 0.7

        if not self._in_speech:
            if rms < 0.008:
                self._noise_rms = max(0.0004, min(0.005, 0.92 * self._noise_rms + 0.08 * rms))
            if rms >= entry_thresh:
                self._in_speech = True
                self._speech_frames = 1
                self._silence_frames = 0
                self._quiet_fallback.clear()
                if self.pre_roll_frames > 0 and self._preroll:
                    for pre_f, pre_r in self._preroll:
                        self._frames.append(pre_f)
                        self._frame_rms.append(pre_r)
                self._preroll.clear()
                self._frames.append(frame)
                self._frame_rms.append(rms)
            else:
                if self.pre_roll_frames > 0:
                    self._preroll.append((frame, rms))
                self._quiet_fallback.append((frame, rms))
                if len(self._quiet_fallback) >= self.max_chunk_frames:
                    max_q = max((r for _, r in self._quiet_fallback), default=0.0)
                    if max_q >= 0.0012:
                        q_frames = [f for f, _ in self._quiet_fallback]
                        self._quiet_fallback.clear()
                        return self._emit_frames(q_frames, is_final=False)
                    self._quiet_fallback.clear()
            return None

        self._frames.append(frame)
        self._frame_rms.append(rms)
        if rms >= exit_thresh:
            self._speech_frames += 1
            self._silence_frames = 0
        else:
            self._silence_frames += 1

        # 1) Natural pause after enough speech
        if (
            self._speech_frames >= self.min_speech_frames
            and self._silence_frames >= self.silence_frames_limit
        ):
            drop_sil = max(0, self._silence_frames - self.tail_keep_frames)
            emit_end = len(self._frames) - drop_sil
            to_emit = self._frames[:emit_end] if emit_end > 0 else self._frames
            self._preroll.clear()
            if drop_sil > 0 and self.pre_roll_frames > 0:
                for tail_f, tail_r in zip(
                    self._frames[-min(drop_sil, self.pre_roll_frames) :],
                    self._frame_rms[-min(drop_sil, self.pre_roll_frames) :],
                ):
                    self._preroll.append((tail_f, tail_r))
            self._reset_open()
            return self._emit_frames(to_emit, is_final=False)

        # 2) Hard ceiling: cut at lowest-energy frame in the trailing search window
        if len(self._frames) >= self.max_chunk_frames:
            search_back = min(len(self._frames) - 1, max(4, int(3.0 * self.sample_rate / self.frame_samples)))
            start_idx = max(1, len(self._frames) - search_back)
            end_idx = max(start_idx + 1, len(self._frames) - 2)
            window = self._frame_rms[start_idx:end_idx]
            rel_min = min(range(len(window)), key=window.__getitem__) if window else 0
            split_idx = start_idx + rel_min

            to_emit = self._frames[:split_idx]
            carry_frames = self._frames[split_idx:]
            carry_rms = self._frame_rms[split_idx:]
            chunk = self._emit_frames(to_emit, is_final=False)

            self._frames = carry_frames
            self._frame_rms = carry_rms
            self._in_speech = True
            self._speech_frames = sum(1 for r in carry_rms if r >= exit_thresh)
            sil = 0
            for r in reversed(carry_rms):
                if r < exit_thresh:
                    sil += 1
                else:
                    break
            self._silence_frames = sil
            return chunk

        return None

    def feed(self, samples) -> list[AudioChunk]:
        """Feed a block of 16 kHz mono int16 samples; returns any newly closed chunks."""
        np = self._np
        arr = np.asarray(samples, dtype=np.int16).reshape(-1)
        if len(arr) == 0:
            return []
        if len(self._pending) > 0:
            arr = np.concatenate((self._pending, arr), axis=0)

        emitted: list[AudioChunk] = []
        pos = 0
        step = self.frame_samples
        total = len(arr)
        while pos + step <= total:
            ch = self._process_frame(arr[pos : pos + step])
            if ch is not None:
                emitted.append(ch)
            pos += step

        self._pending = arr[pos:].copy() if pos < total else np.zeros(0, dtype=np.int16)
        return emitted

    def flush(self) -> AudioChunk | None:
        """Close and return the trailing speech chunk on Stop (or None if silent)."""
        np = self._np
        if len(self._pending) > 0:
            rem = self._pending
            self._pending = np.zeros(0, dtype=np.int16)
            if self._in_speech:
                self._frames.append(rem)
                self._frame_rms.append(self._frame_energy(rem))
            elif self._frame_energy(rem) >= self._entry_threshold():
                self._in_speech = True
                self._quiet_fallback.clear()
                if self.pre_roll_frames > 0 and self._preroll:
                    for pre_f, pre_r in self._preroll:
                        self._frames.append(pre_f)
                        self._frame_rms.append(pre_r)
                self._frames.append(rem)
                self._frame_rms.append(self._frame_energy(rem))

        if not self._in_speech or not self._frames:
            fallback_frames = [f for f, _ in self._quiet_fallback] if self._quiet_fallback else []
            max_fallback_rms = (
                max((r for _, r in self._quiet_fallback), default=0.0)
                if fallback_frames
                else 0.0
            )
            self.clear()
            if fallback_frames and max_fallback_rms >= 0.0012:
                return self._emit_frames(fallback_frames, is_final=True)
            return None

        frames = list(self._frames)
        self.clear()
        return self._emit_frames(frames, is_final=True)

    def clear(self) -> None:
        """Release all buffered audio frames immediately."""
        np = self._np
        self._pending = np.zeros(0, dtype=np.int16)
        self._preroll.clear()
        self._frames = []
        self._frame_rms = []
        self._quiet_fallback = []
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0
