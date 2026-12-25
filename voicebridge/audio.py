from __future__ import annotations

import threading
import wave
from pathlib import Path
from typing import Callable

from .audio_base import (
    NO_MIC_ERR,
    CrashTracker,
    LogDedup,
    ResolvedMic,
    deduplicate_input_devices,
    is_no_mic_error,
    resolve_input_device_from_list,
)

SAMPLE_RATE = 16000

__all__ = [
    "SAMPLE_RATE",
    "NO_MIC_ERR",
    "ResolvedMic",
    "CrashTracker",
    "LogDedup",
    "deduplicate_input_devices",
    "is_no_mic_error",
    "list_input_devices",
    "default_input_device",
    "resolve_input_device",
    "MicLevelTester",
    "AudioRecorder",
]


def _import_sd():
    import sounddevice as sd

    return sd


def _import_np():
    import numpy as np

    return np


def list_input_devices(
    *,
    refresh: bool = False,
    deduplicate: bool = True,
) -> list[tuple[int, str]]:
    """Return available microphone input devices as (index, name).

    When refresh=True, re-initializes PortAudio so newly plugged/unplugged USB
    headsets show up immediately without restarting the app.
    When deduplicate=True, collapses MME / DirectSound / WASAPI duplicates (preferring WASAPI).
    """
    try:
        sd = _import_sd()
    except Exception:
        return []

    if refresh:
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass

    hostapis: dict[int, str] = {}
    try:
        for h_idx, h in enumerate(sd.query_hostapis()):
            hostapis[h_idx] = str(h.get("name", ""))
    except Exception:
        pass

    raw: list[tuple[int, str, str]] = []
    try:
        for idx, dev in enumerate(sd.query_devices()):
            if int(dev.get("max_input_channels", 0)) > 0:
                h_name = hostapis.get(int(dev.get("hostapi", -1)), "")
                raw.append((idx, str(dev.get("name", f"Device {idx}")), h_name))
    except Exception:
        return []

    if deduplicate:
        raw = deduplicate_input_devices(raw)
    return [(idx, name) for idx, name, _ in raw]


def default_input_device() -> tuple[int, str] | None:
    try:
        sd = _import_sd()
        default_in = sd.default.device[0] if sd.default.device else None
        if default_in is None or default_in < 0:
            devs = list_input_devices()
            return devs[0] if devs else None
        dev = sd.query_devices(default_in)
        if int(dev.get("max_input_channels", 0)) > 0:
            return int(default_in), str(dev.get("name", f"Device {default_in}"))
    except Exception:
        pass
    devs = list_input_devices()
    return devs[0] if devs else None


def resolve_input_device(
    preferred_name: str = "",
    preferred_index: int | None = None,
    *,
    devices: list[tuple[int, str]] | None = None,
) -> ResolvedMic:
    """Resolve the best available microphone (name-first, safe fallback to system default)."""
    devs = devices if devices is not None else list_input_devices()
    fb = default_input_device() if devices is None else (devs[0] if devs else None)
    return resolve_input_device_from_list(preferred_name, preferred_index, devs, default_device=fb)


class MicLevelTester:
    """Lightweight live microphone level monitor (does not record to disk)."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self._stream = None
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    def start(
        self,
        *,
        device: int | None = None,
        on_level: Callable[[float], None],
    ) -> None:
        self.stop()
        sd = _import_sd()
        np = _import_np()

        def callback(indata, _frames: int, _time_info, _status) -> None:
            mono = indata[:, 0].astype(np.float32)
            rms = float(np.sqrt(np.mean(mono ** 2))) / 32768.0
            on_level(min(1.0, rms * 10.0))

        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="int16",
            blocksize=1024,
            device=device,
            callback=callback,
        )
        self._running = True
        self._stream.start()

    def stop(self) -> None:
        self._running = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None


class AudioRecorder:
    """Thread-safe 16 kHz mono int16 microphone recorder with live RMS level callback."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self._lock = threading.Lock()
        self._chunks: list = []
        self._stream = None
        self._recording = False
        self._level_cb: Callable[[float], None] | None = None

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(
        self,
        *,
        device: int | None = None,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        sd = _import_sd()
        np = _import_np()
        with self._lock:
            if self._recording:
                return
            self._chunks = []
            self._level_cb = on_level

            def callback(indata, _frames: int, _time_info, _status) -> None:
                mono = indata[:, 0].copy()
                with self._lock:
                    if not self._recording:
                        return
                    self._chunks.append(mono)
                    cb = self._level_cb
                if cb is not None:
                    rms = float(np.sqrt(np.mean(mono.astype(np.float32) ** 2))) / 32768.0
                    cb(min(1.0, rms * 10.0))

            self._stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="int16",
                blocksize=1024,
                device=device,
                callback=callback,
            )
            self._recording = True
            self._stream.start()

    def buffered_samples(self) -> int:
        with self._lock:
            return sum(len(c) for c in self._chunks)

    def drain_samples(self):
        """Return newly captured int16 samples since last drain and clear internal queue."""
        with self._lock:
            if not self._recording or not self._chunks:
                return None
            chunks = self._chunks
            self._chunks = []
        np = _import_np()
        return np.concatenate(chunks, axis=0)

    def stop_and_drain(self):
        """Stop recording, discard recorder buffer, and return trailing int16 samples."""
        with self._lock:
            stream = self._stream
            self._stream = None
            self._recording = False
            chunks = self._chunks
            self._chunks = []
            self._level_cb = None

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if not chunks:
            return None
        np = _import_np()
        return np.concatenate(chunks, axis=0)

    def snapshot_to_wav(self, out_path: Path) -> tuple[float, int]:
        """Write current recording buffer to WAV without stopping recording.

        Returns (duration_sec, sample_count).
        """
        with self._lock:
            if not self._recording or not self._chunks:
                return 0.0, 0
            chunks = list(self._chunks)

        np = _import_np()
        audio = np.concatenate(chunks, axis=0)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(audio.tobytes())
        return len(audio) / float(self.sample_rate), len(audio)

    def stop_to_wav(self, out_path: Path) -> float:
        """Stop recording, write PCM16 mono WAV, and return duration in seconds."""
        with self._lock:
            stream = self._stream
            self._stream = None
            self._recording = False
            chunks = self._chunks
            self._chunks = []
            self._level_cb = None

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if not chunks:
            return 0.0

        np = _import_np()
        audio = np.concatenate(chunks, axis=0)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(audio.tobytes())

        return len(audio) / float(self.sample_rate)
