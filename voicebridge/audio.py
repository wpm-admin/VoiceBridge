from __future__ import annotations

import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000


@dataclass
class ResolvedMic:
    device_index: int | None
    display_name: str
    fallback_used: bool = False
    available: bool = True
    message: str = ""


def list_input_devices(*, refresh: bool = False) -> list[tuple[int, str]]:
    """Return available microphone input devices as (index, name).

    When refresh=True, re-initializes PortAudio so newly plugged/unplugged USB
    headsets show up immediately without restarting the app.
    """
    if refresh:
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass

    result: list[tuple[int, str]] = []
    try:
        for idx, dev in enumerate(sd.query_devices()):
            if int(dev.get("max_input_channels", 0)) > 0:
                result.append((idx, str(dev.get("name", f"Device {idx}"))))
    except Exception:
        pass
    return result


def default_input_device() -> tuple[int, str] | None:
    try:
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
    """Resolve the best available microphone.

    Prefers matching by device name (stable across USB replugs when indices shift),
    then by index, then cleanly falls back to the system default microphone.
    """
    devs = devices if devices is not None else list_input_devices()
    if not devs:
        return ResolvedMic(
            device_index=None,
            display_name="Не найден",
            fallback_used=False,
            available=False,
            message="Микрофоны не обнаружены. Подключите устройство и нажмите «Обновить».",
        )

    by_name = preferred_name.strip().lower()
    if by_name:
        for idx, name in devs:
            if name.lower() == by_name:
                return ResolvedMic(idx, name, False, True, f"Активен: {name}")
        for idx, name in devs:
            if by_name in name.lower():
                return ResolvedMic(idx, name, False, True, f"Активен: {name}")

    if preferred_index is not None and not by_name:
        for idx, name in devs:
            if idx == preferred_index:
                return ResolvedMic(idx, name, False, True, f"Активен: {name}")

    fallback = default_input_device() if devices is None else devs[0]
    if fallback is None:
        return ResolvedMic(
            device_index=None,
            display_name="Не найден",
            fallback_used=True,
            available=False,
            message="Не удалось выбрать микрофон по умолчанию.",
        )
    fb_idx, fb_name = fallback
    if by_name or preferred_index is not None:
        want = preferred_name or f"#{preferred_index}"
        return ResolvedMic(
            fb_idx,
            fb_name,
            True,
            True,
            f"«{want}» отключён — используется по умолчанию: {fb_name}",
        )
    return ResolvedMic(fb_idx, fb_name, False, True, f"По умолчанию: {fb_name}")


class MicLevelTester:
    """Lightweight live microphone level monitor (does not record to disk)."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self._stream: sd.InputStream | None = None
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

        def callback(indata: np.ndarray, _frames: int, _time_info, _status) -> None:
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
        self._chunks: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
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
        with self._lock:
            if self._recording:
                return
            self._chunks = []
            self._level_cb = on_level

            def callback(indata: np.ndarray, _frames: int, _time_info, _status) -> None:
                mono = indata[:, 0].copy()
                with self._lock:
                    if not self._recording:
                        return
                    self._chunks.append(mono)
                    cb = self._level_cb
                if cb is not None:
                    rms = float(np.sqrt(np.mean(mono.astype(np.float32) ** 2))) / 32768.0
                    # Scale nicely for visual HUD bars (0.0 .. 1.0)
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

        audio = np.concatenate(chunks, axis=0)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(audio.tobytes())

        return len(audio) / float(self.sample_rate)
