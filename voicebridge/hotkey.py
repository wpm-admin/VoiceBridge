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


_MOD_ORDER: tuple[str, ...] = ("ctrl", "alt", "shift", "win")

_SPECIAL_KEY_NAMES: tuple[str, ...] = (
    "space",
    "tab",
    "enter",
    "backspace",
    "insert",
    "delete",
    "home",
    "end",
    "page_up",
    "page_down",
    "up",
    "down",
    "left",
    "right",
    "pause",
    "print_screen",
    "caps_lock",
    *(f"f{i}" for i in range(1, 13)),
)

_SAFE_SINGLE_TOKENS: frozenset[str] = frozenset(
    {*(f"<f{i}>" for i in range(1, 13)), "<pause>", "<insert>", "<print_screen>"}
)


def format_hotkey_combo(modifiers: set[str] | frozenset[str], regular_token: str | None = None) -> str:
    """Format canonical hotkey string like '<ctrl>+<win>' or '<ctrl>+<alt>+v'."""
    parts = [f"<{m}>" for m in _MOD_ORDER if m in modifiers]
    if regular_token:
        parts.append(regular_token)
    return "+".join(parts)


def _key_to_regular_token(key, keyboard) -> str | None:
    """Map a non-modifier pynput key to a layout-independent hotkey token (or 'esc')."""
    if key == getattr(keyboard.Key, "esc", None):
        return "esc"
    for name in _SPECIAL_KEY_NAMES:
        if key == getattr(keyboard.Key, name, None):
            return f"<{name}>"
    vk = getattr(key, "vk", None)
    if isinstance(vk, int):
        if vk == VK_MENU_MASK:
            return None
        if 0x41 <= vk <= 0x5A:
            return chr(vk).lower()
        if 0x30 <= vk <= 0x39:
            return chr(vk)
        if 0x70 <= vk <= 0x7B:
            return f"<f{vk - 0x6F}>"
    ch = getattr(key, "char", None)
    if isinstance(ch, str) and len(ch) == 1 and ch.isascii() and ch.isprintable() and not ch.isspace():
        return ch.lower()
    return None


class HotkeyCaptureState:
    """Pure state machine for one-shot interactive hotkey recording.

    - `Esc` (without modifiers) cancels capture.
    - Regular key + 1+ modifiers (or standalone F1..F12/Pause/Insert) completes immediately.
    - 2+ modifiers pressed together (e.g. Ctrl+Win, Alt+Win) complete on first key release.
    """

    def __init__(self, *, mask_key_fn: Callable[[], object] | None = None) -> None:
        self._mask_key_fn = mask_key_fn
        self.pressed_mods: set[str] = set()
        self.peak_mods: set[str] = set()
        self.finished: bool = False
        self._masked: bool = False

    def handle_press(self, mod: str | None, regular_token: str | None) -> tuple[str, str]:
        if self.finished:
            return ("ignore", "")
        if mod is not None:
            self.pressed_mods.add(mod)
            self.peak_mods.add(mod)
            if (
                not self._masked
                and len(self.peak_mods) >= 2
                and chord_needs_menu_mask(frozenset(self.peak_mods))
            ):
                self._masked = True
                if self._mask_key_fn is not None:
                    try:
                        self._mask_key_fn()
                    except Exception:
                        pass
            return ("update", format_hotkey_combo(self.pressed_mods) + "+…")

        if regular_token is None:
            return ("ignore", "")
        if regular_token == "esc" and not self.pressed_mods:
            self.finished = True
            return ("cancel", "")
        if not self.pressed_mods and regular_token not in _SAFE_SINGLE_TOKENS:
            return ("need_mod", regular_token)

        self.finished = True
        return ("complete", format_hotkey_combo(self.pressed_mods, regular_token))

    def handle_release(self, mod: str | None) -> tuple[str, str]:
        if self.finished or mod is None:
            return ("ignore", "")
        self.pressed_mods.discard(mod)
        if len(self.peak_mods) >= 2:
            self.finished = True
            return ("complete", format_hotkey_combo(self.peak_mods))
        if not self.pressed_mods:
            self.peak_mods.clear()
            return ("update", "")
        return ("update", format_hotkey_combo(self.pressed_mods) + "+…")


class HotkeyCaptureSession:
    """One-shot global key listener to record a hotkey interactively from Settings."""

    def __init__(
        self,
        *,
        on_captured: Callable[[str], None],
        on_cancelled: Callable[[], None],
        on_preview: Callable[[str], None] | None = None,
    ) -> None:
        self._on_captured = on_captured
        self._on_cancelled = on_cancelled
        self._on_preview = on_preview
        self._lock = threading.Lock()
        self._listener = None
        self._state = HotkeyCaptureState(mask_key_fn=send_menu_mask_key)

    def start(self) -> None:
        from pynput import keyboard

        self.stop()
        state = HotkeyCaptureState(mask_key_fn=send_menu_mask_key)
        self._state = state

        def on_press(key):
            mod = _key_to_modifier(key, keyboard)
            tok = None if mod is not None else _key_to_regular_token(key, keyboard)
            action, value = state.handle_press(mod, tok)
            if action == "update" and self._on_preview:
                self._on_preview(value)
            elif action == "need_mod" and self._on_preview:
                self._on_preview("Добавьте Ctrl/Alt/Win/Shift или нажмите F1–F12")
            elif action == "cancel":
                self._on_cancelled()
                return False
            elif action == "complete":
                self._on_captured(value)
                return False
            return None

        def on_release(key):
            mod = _key_to_modifier(key, keyboard)
            action, value = state.handle_release(mod)
            if action == "update" and self._on_preview:
                self._on_preview(value)
            elif action == "complete":
                self._on_captured(value)
                return False
            return None

        with self._lock:
            listener = keyboard.Listener(on_press=on_press, on_release=on_release)
            listener.daemon = True
            listener.start()
            self._listener = listener

    def stop(self) -> None:
        with self._lock:
            if self._listener is not None:
                try:
                    self._listener.stop()
                except Exception:
                    pass
                self._listener = None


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
