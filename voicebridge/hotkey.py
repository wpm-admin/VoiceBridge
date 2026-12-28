from __future__ import annotations

import ctypes
import sys
import threading
from typing import Callable

# Unassigned Win32 virtual-key code used as a harmless menu mask key (same trick as
# AutoHotkey / PowerToys): tapping it while Win/Alt is held prevents Windows from
# flashing the Start menu or focusing the active window's menu bar on key-up, without
# suppressing real Win/Alt events (zero risk of stuck modifier keys).
VK_MENU_MASK = 0xE8
_KEYEVENTF_KEYUP = 0x0002

_MOD_ALIASES: dict[str, str] = {
    "alt": "alt",
    "lalt": "alt",
    "ralt": "alt",
    "altgr": "alt",
    "win": "win",
    "cmd": "win",
    "super": "win",
    "lwin": "win",
    "rwin": "win",
    "ctrl": "ctrl",
    "control": "ctrl",
    "shift": "shift",
}


def parse_modifier_chord(combo: str) -> frozenset[str] | None:
    """Return canonical modifier set if combo is modifier-only (e.g. '<alt>+<win>').

    Returns None when the combo includes a regular key (handled by GlobalHotKeys).
    """
    parts = [p.strip().strip("<>").lower() for p in combo.split("+") if p.strip()]
    if len(parts) < 2:
        return None
    mods: set[str] = set()
    for part in parts:
        canonical = _MOD_ALIASES.get(part)
        if canonical is None:
            return None
        mods.add(canonical)
    return frozenset(mods) if len(mods) >= 2 else None


def _key_to_modifier(key, keyboard) -> str | None:
    if key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
        return "alt"
    if key in (keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r):
        return "win"
    if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
        return "ctrl"
    if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
        return "shift"
    return None


def _normalize_global_combo(combo: str) -> str:
    """Convert '<win>' aliases to pynput's '<cmd>' syntax for GlobalHotKeys."""
    out: list[str] = []
    for raw in combo.split("+"):
        token = raw.strip().lower()
        bare = token.strip("<>")
        if bare in ("win", "super", "lwin", "rwin"):
            out.append("<cmd>")
        elif bare in ("alt", "ctrl", "shift", "cmd"):
            out.append(f"<{bare}>")
        elif token:
            out.append(token)
    return "+".join(out)


def chord_needs_menu_mask(target: frozenset[str]) -> bool:
    """Return True when releasing keys in `target` could flash Start menu or Alt menu bar."""
    return "win" in target or "alt" in target


def send_menu_mask_key() -> bool:
    """Tap the unassigned Win32 VK 0xE8 key so Win/Alt key-up won't open Start/menu bar."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(VK_MENU_MASK, 0, 0, 0)
        user32.keybd_event(VK_MENU_MASK, 0, _KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False


class GlobalHotkeyManager:
    """Manages a global toggle hotkey.

    Supports both modifier-only chords like '<alt>+<win>' (edge-triggered,
    either press order, safe non-suppressing listener with menu mask key) and
    standard combinations like '<ctrl>+<alt>+v'.
    """

    def __init__(
        self,
        on_trigger: Callable[[], None],
        *,
        mask_key_fn: Callable[[], object] | None = None,
    ) -> None:
        self._on_trigger = on_trigger
        self._mask_key_fn = mask_key_fn if mask_key_fn is not None else send_menu_mask_key
        self._lock = threading.Lock()
        self._listener = None
        self._current_combo = ""

    def _safe_mask_key(self) -> None:
        try:
            self._mask_key_fn()
        except Exception:
            pass

    @property
    def current_combo(self) -> str:
        with self._lock:
            return self._current_combo

    def start(self, combo: str) -> None:
        combo = combo.strip()
        if not combo:
            self.stop()
            return
        from pynput import keyboard

        with self._lock:
            self._stop_locked()
            chord = parse_modifier_chord(combo)
            if chord is not None:
                listener = self._create_chord_listener(chord, keyboard)
            else:
                normalized = _normalize_global_combo(combo)
                listener = keyboard.GlobalHotKeys({normalized: self._on_trigger})
            listener.daemon = True
            listener.start()
            self._listener = listener
            self._current_combo = combo

    def _create_chord_listener(self, target: frozenset[str], keyboard):
        pressed: set[str] = set()
        armed = True

        def on_press(key) -> None:
            nonlocal armed
            mod = _key_to_modifier(key, keyboard)
            if mod is None:
                return
            pressed.add(mod)
            if armed and target.issubset(pressed):
                armed = False
                if chord_needs_menu_mask(target):
                    self._safe_mask_key()
                self._on_trigger()

        def on_release(key) -> None:
            nonlocal armed
            mod = _key_to_modifier(key, keyboard)
            if mod is None:
                return
            pressed.discard(mod)
            if not target.issubset(pressed):
                armed = True

        return keyboard.Listener(on_press=on_press, on_release=on_release)

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
            self._current_combo = ""
