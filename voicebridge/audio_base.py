from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

# PortAudio / Windows errors that mean "microphone is absent or unplugged" rather than a bug.
# Adapted from reference audio adapter (core/ears_base.py).
NO_MIC_ERR: tuple[str, ...] = (
    "device -1",
    "No Default Input",
    "Invalid device",
    "out of range for your system",
    "Undefined external error",
    "PaErrorCode -9986",
    "PaErrorCode -9999",
)

# Priority order when deduplicating identical physical microphones across Windows Host APIs.
_HOSTAPI_RANK: dict[str, int] = {
    "windows wasapi": 4,
    "wasapi": 4,
    "windows directsound": 3,
    "directsound": 3,
    "mme": 2,
    "windows wdm-ks": 1,
    "wdm-ks": 1,
}


@dataclass
class ResolvedMic:
    device_index: int | None
    display_name: str
    fallback_used: bool = False
    available: bool = True
    message: str = ""
    hostapi: str = ""


def is_no_mic_error(err: BaseException | str) -> bool:
    """Return True if an audio error represents an unplugged/missing microphone."""
    msg = str(err or "")
    return any(marker in msg for marker in NO_MIC_ERR)


def _norm_mic_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", (name or "").strip().lower())
    # Strip trailing PortAudio truncation noise if identical base name appears across APIs
    return cleaned


def _hostapi_priority(hostapi: str) -> int:
    key = (hostapi or "").strip().lower()
    return _HOSTAPI_RANK.get(key, 0)


def deduplicate_input_devices(
    devices: list[tuple[int, str, str]],
) -> list[tuple[int, str, str]]:
    """Deduplicate identical physical microphones exposed via MME / DirectSound / WASAPI / WDM-KS.

    Input items: (device_index, device_name, hostapi_name).
    Keeps the highest-priority host API entry per normalized device name while preserving order.
    """
    best: dict[str, tuple[int, str, str, int]] = {}
    order: list[str] = []
    for idx, name, hostapi in devices:
        key = _norm_mic_name(name)
        rank = _hostapi_priority(hostapi)
        if key not in best:
            best[key] = (idx, name, hostapi, rank)
            order.append(key)
        elif rank > best[key][3]:
            best[key] = (idx, name, hostapi, rank)
    return [(best[k][0], best[k][1], best[k][2]) for k in order]


def resolve_input_device_from_list(
    preferred_name: str,
    preferred_index: int | None,
    devices: list[tuple[int, str]],
    default_device: tuple[int, str] | None = None,
) -> ResolvedMic:
    """Pure microphone resolver (no PortAudio/sounddevice dependency)."""
    if not devices:
        return ResolvedMic(
            device_index=None,
            display_name="Не найден",
            fallback_used=False,
            available=False,
            message="Микрофоны не обнаружены. Подключите устройство и нажмите «Обновить».",
        )

    by_name = preferred_name.strip().lower()
    if by_name:
        for idx, name in devices:
            if name.lower() == by_name:
                return ResolvedMic(idx, name, False, True, f"Активен: {name}")
        for idx, name in devices:
            if by_name in name.lower():
                return ResolvedMic(idx, name, False, True, f"Активен: {name}")

    if preferred_index is not None and not by_name:
        for idx, name in devices:
            if idx == preferred_index:
                return ResolvedMic(idx, name, False, True, f"Активен: {name}")

    fallback = default_device if default_device is not None else devices[0]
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


class CrashTracker:
    """Tracks consecutive audio failures on the same device and triggers auto-reset on the 2nd hit."""

    def __init__(self, marker_path: Path, threshold: int = 2) -> None:
        self.marker_path = Path(marker_path)
        self.threshold = max(1, int(threshold))

    def _read(self) -> dict:
        try:
            if self.marker_path.exists():
                data = json.loads(self.marker_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {"device": "", "count": 0}

    def _write(self, payload: dict) -> None:
        try:
            self.marker_path.parent.mkdir(parents=True, exist_ok=True)
            self.marker_path.write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    def record_failure(self, device_name: str) -> bool:
        """Record a failure for device_name. Returns True when auto-reset threshold is reached."""
        state = self._read()
        dev = (device_name or "").strip()
        count = int(state.get("count", 0)) + 1 if state.get("device") == dev else 1
        if count >= self.threshold:
            self._write({"device": "", "count": 0})
            return True
        self._write({"device": dev, "count": count})
        return False

    def record_success(self) -> None:
        self._write({"device": "", "count": 0})


class LogDedup:
    """Suppresses identical consecutive audio error messages in UI/logs."""

    def __init__(self) -> None:
        self._last: str | None = None

    def should_log(self, message: str) -> bool:
        msg = str(message or "")
        if msg == self._last:
            return False
        self._last = msg
        return True

    def reset(self) -> None:
        self._last = None
