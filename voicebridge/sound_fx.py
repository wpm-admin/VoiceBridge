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


def build_soft_marimba_wav(
    notes: tuple[tuple[float, int, int], ...],
    *,
    volume: float = 0.25,
    sample_rate: int = 22050,
) -> bytes:
    """Generate a warm two-note marimba/kalimba UI chime WAV in memory.

    Each note is `(freq_hz, offset_ms, duration_ms)`. Uses fixed musical pitches
    with a soft 5 ms attack, natural exponential decay, and gentle 2nd harmonic
    (avoids robotic frequency-sweep sci-fi blips).
    """
    if not notes:
        return build_chime_wav(volume=volume, sample_rate=sample_rate)

    total_ms = max(off + dur for _, off, dur in notes)
    n_total = max(1, int(round(sample_rate * (total_ms / 1000.0))))
    mix = [0.0] * n_total
    amp = max(0.01, min(0.5, float(volume)))

    for freq, off_ms, dur_ms in notes:
        start_idx = max(0, int(round(sample_rate * (off_ms / 1000.0))))
        n_note = max(1, int(round(sample_rate * (dur_ms / 1000.0))))
        attack_n = max(1, int(round(sample_rate * 0.005)))
        for j in range(n_note):
            idx = start_idx + j
            if idx >= n_total:
                break
            t = j / float(sample_rate)
            att = min(1.0, j / float(attack_n))
            tail = 1.0 if j < n_note - attack_n else max(0.0, (n_note - j) / float(attack_n))
            env = att * tail * math.exp(-t * 16.0)
            tone = (
                0.82 * math.sin(2.0 * math.pi * freq * t)
                + 0.14 * math.sin(2.0 * math.pi * (2.0 * freq) * t)
                + 0.04 * math.sin(2.0 * math.pi * (3.0 * freq) * t)
            )
            mix[idx] += tone * env * amp

    frames = bytearray(n_total * 2)
    for i, val in enumerate(mix):
        sample = int(max(-32767, min(32767, round(max(-0.95, min(0.95, val)) * 32767.0))))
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
        # Warm ascending C5 -> E5 marimba chime (185 ms total)
        _START_CHIME = build_soft_marimba_wav(
            ((523.25, 0, 95), (659.25, 55, 130)),
            volume=0.26,
        )
    return _START_CHIME


def _get_stop_chime() -> bytes:
    global _STOP_CHIME
    if _STOP_CHIME is None:
        # Gentle descending E5 -> C5 confirmation chime (165 ms total)
        _STOP_CHIME = build_soft_marimba_wav(
            ((659.25, 0, 80), (523.25, 45, 120)),
            volume=0.22,
        )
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
