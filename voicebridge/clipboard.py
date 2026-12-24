from __future__ import annotations

import time

import pyperclip
from pynput.keyboard import Controller, Key

_controller = Controller()


def copy_and_optionally_paste(
    text: str,
    *,
    auto_paste: bool = True,
    delay_ms: int = 120,
) -> bool:
    """Copy text to clipboard and optionally send Ctrl+V.

    Text intentionally stays in the clipboard so if the target window misses focus,
    the user can focus it and press Ctrl+V manually (matches FluidVoice behavior).
    """
    if not text:
        return False

    pyperclip.copy(text)
    if not auto_paste:
        return False

    try:
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
        with _controller.pressed(Key.ctrl):
            _controller.press("v")
            _controller.release("v")
        return True
    except Exception:
        return False
