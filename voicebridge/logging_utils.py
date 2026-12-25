from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path

from .config import DATA_DIR

DEFAULT_MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MiB
_LOCK = threading.Lock()


def _write_rotated(target: Path, text: str, max_bytes: int = DEFAULT_MAX_LOG_BYTES) -> None:
    try:
        with _LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and max_bytes > 0 and target.stat().st_size >= max_bytes:
                backup = target.with_suffix(target.suffix + ".1")
                if backup.exists():
                    backup.unlink()
                target.replace(backup)
            with target.open("a", encoding="utf-8") as fh:
                fh.write(text)
    except OSError:
        pass


def append_log_line(
    message: str,
    *,
    log_path: Path | None = None,
    max_bytes: int = DEFAULT_MAX_LOG_BYTES,
) -> None:
    """Append a metadata-only timestamped line with simple 1-file rotation (.1)."""
    target = Path(log_path) if log_path is not None else (DATA_DIR / "voicebridge.log")
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"{ts} | {message.rstrip()}\n"
    _write_rotated(target, line, max_bytes=max_bytes)


def append_error_trace(
    context: str,
    exc: BaseException,
    *,
    log_path: Path | None = None,
    err_log_path: Path | None = None,
    max_bytes: int = DEFAULT_MAX_LOG_BYTES,
) -> None:
    """Log error summary + failure location to voicebridge.log and full traceback to voicebridge.err.log."""
    frames = traceback.extract_tb(exc.__traceback__) if exc.__traceback__ else []
    vb_frames = [f for f in frames if "voicebridge" in f.filename.replace("\\", "/")]
    site_frame = (vb_frames[-1] if vb_frames else (frames[-1] if frames else None))
    if site_frame is not None:
        fname = Path(site_frame.filename).name
        where = f"{fname}:{site_frame.lineno} ({site_frame.name})"
    else:
        where = "unknown"

    msg_clean = " ".join(str(exc).splitlines()).strip()[:200]
    append_log_line(
        f"error | {context} | {where} | {type(exc).__name__}: {msg_clean}",
        log_path=log_path,
        max_bytes=max_bytes,
    )

    err_target = Path(err_log_path) if err_log_path is not None else (DATA_DIR / "voicebridge.err.log")
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    tb_text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip()
    _write_rotated(err_target, f"{ts} | {context} | {where}\n{tb_text}\n\n", max_bytes=max_bytes)
