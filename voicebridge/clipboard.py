from __future__ import annotations

import ctypes
import os
import sys
import time

import pyperclip

VK_CONTROL = 0x11
VK_V = 0x56
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C
KEYEVENTF_KEYUP = 0x0002


def _foreground_pid() -> tuple[int, int]:
    """Return (hwnd, pid) of the current foreground window on Windows."""
    if sys.platform != "win32":
        return 1, -1
    user32 = ctypes.windll.user32
    hwnd = int(user32.GetForegroundWindow() or 0)
    if not hwnd:
        return 0, 0
    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return hwnd, int(pid.value)


def _send_ctrl_v_win32() -> None:
    """Send layout-independent Ctrl+V using explicit Win32 virtual key codes.

    Unlike character-based `pynput.press("v")`, explicit VK_V (0x56) works reliably
    even when the active Windows keyboard layout is Russian (RU), Japanese, etc.
    """
    user32 = ctypes.windll.user32
    # Release Alt/Win ONLY if currently held down, so we don't fire Alt+Ctrl+V or Win+Ctrl+V.
    for mod_vk in (VK_MENU, VK_LWIN, VK_RWIN):
        if user32.GetAsyncKeyState(mod_vk) & 0x8000:
            user32.keybd_event(mod_vk, 0, KEYEVENTF_KEYUP, 0)

    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def copy_and_optionally_paste(
    text: str,
    *,
    auto_paste: bool = True,
    delay_ms: int = 120,
    _paste_fn=None,
) -> bool:
    """Copy text to clipboard and attempt layout-independent Ctrl+V into the active window.

    Text ALWAYS stays in the clipboard so if no external window is focused (or paste fails),
    the user can focus the target app and press Ctrl+V manually.
    """
    if not text:
        return False

    pyperclip.copy(text)
    if not auto_paste:
        return False

    try:
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)

        hwnd, fg_pid = _foreground_pid()
        # No active window, or VoiceBridge itself is focused (its result fields are read-only)
        if _paste_fn is None and sys.platform == "win32":
            if not hwnd or fg_pid == os.getpid():
                return False

        if _paste_fn is not None:
            _paste_fn()
        elif sys.platform == "win32":
            _send_ctrl_v_win32()
        else:
            from pynput.keyboard import Controller, Key

            ctl = Controller()
            with ctl.pressed(Key.ctrl):
                ctl.press("v")
                ctl.release("v")
        return True
    except Exception:
        return False
