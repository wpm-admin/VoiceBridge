from __future__ import annotations

import threading
import time
from pathlib import Path

from .config import DATA_DIR

DEFAULT_MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MiB
_LOCK = threading.Lock()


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
    try:
        with _LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and max_bytes > 0 and target.stat().st_size >= max_bytes:
                backup = target.with_suffix(target.suffix + ".1")
                if backup.exists():
                    backup.unlink()
                target.replace(backup)
            with target.open("a", encoding="utf-8") as fh:
                fh.write(line)
    except OSError:
        pass
