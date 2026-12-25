from __future__ import annotations

import io
import math
import struct
import sys
import threading
import wave


def build_chime_wav(
    freq_start: float = 660.0,
    freq_end: float = 880.0,
    duration_ms: int = 85,
    volume: float = 0.16,
    sample_rate: int = 22050,
) -> bytes:
    """Generate a soft, short sine chime WAV in memory (zero dependencies, zero disk I/O).

    Uses a smooth linear frequency glide with sine fade-in/out envelope so it sounds gentle
    instead of a harsh system beep.
    """
    dur_s = max(0.02, min(0.5, duration_ms / 1000.0))
    n_samples = int(sample_rate * dur_s)
    amp = max(0.01, min(0.5, float(volume))) * 32767.0
    frames = bytearray(n_samples * 2)

    phase = 0.0
    for i in range(n_samples):
        t = i / max(1, n_samples - 1)
        freq = freq_start + (freq_end - freq_start) * t
        # Smooth raised-sine envelope (fast soft attack, gentle decay)
        env = math.sin(math.pi * t) ** 0.85
        phase += 2.0 * math.pi * freq / sample_rate
        sample = int(max(-32767, min(32767, round(math.sin(phase) * amp * env))))
        struct.pack_into("<h", frames, i * 2, sample)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(frames)
    return buf.getvalue()


_START_CHIME: bytes | None = None
_STOP_CHIME: bytes | None = None


def _get_start_chime() -> bytes:
    global _START_CHIME
    if _START_CHIME is None:
        # Clear upward ping (660 Hz -> 960 Hz, 110 ms)
        _START_CHIME = build_chime_wav(660.0, 960.0, duration_ms=110, volume=0.28)
    return _START_CHIME


def _get_stop_chime() -> bytes:
    global _STOP_CHIME
    if _STOP_CHIME is None:
        # Clear downward confirmation ping (780 Hz -> 480 Hz, 95 ms)
        _STOP_CHIME = build_chime_wav(780.0, 480.0, duration_ms=95, volume=0.24)
    return _STOP_CHIME


def _play_wav_sync(wav_bytes: bytes) -> None:
    if sys.platform != "win32":
        return
    import winsound

    # Python's winsound forbids combining SND_MEMORY with SND_ASYNC, so run synchronously
    # on a short daemon thread instead of passing SND_ASYNC.
    winsound.PlaySound(wav_bytes, winsound.SND_MEMORY | winsound.SND_NODEFAULT)


def _play_wav_async(wav_bytes: bytes) -> None:
    if sys.platform != "win32":
        return
    def _worker() -> None:
        try:
            _play_wav_sync(wav_bytes)
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def play_start_sound() -> None:
    """Play a brief, non-blocking soft chime when recording starts."""
    _play_wav_async(_get_start_chime())


def play_stop_sound() -> None:
    """Play a brief, non-blocking soft chime when recording stops."""
    _play_wav_async(_get_stop_chime())
