from __future__ import annotations

import threading
from typing import Callable

from pynput import keyboard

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


def _key_to_modifier(key: keyboard.Key | keyboard.KeyCode) -> str | None:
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


class GlobalHotkeyManager:
    """Manages a global toggle hotkey.

    Supports both modifier-only chords like '<alt>+<win>' (edge-triggered,
    either press order, safe non-suppressing listener) and standard
    combinations like '<ctrl>+<alt>+v'.
    """

    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._lock = threading.Lock()
        self._listener: keyboard.Listener | keyboard.GlobalHotKeys | None = None
        self._current_combo = ""

    @property
    def current_combo(self) -> str:
        with self._lock:
            return self._current_combo

    def start(self, combo: str) -> None:
        combo = combo.strip()
        if not combo:
            self.stop()
            return
        with self._lock:
            self._stop_locked()
            chord = parse_modifier_chord(combo)
            if chord is not None:
                listener = self._create_chord_listener(chord)
            else:
                normalized = _normalize_global_combo(combo)
                listener = keyboard.GlobalHotKeys({normalized: self._on_trigger})
            listener.daemon = True
            listener.start()
            self._listener = listener
            self._current_combo = combo

    def _create_chord_listener(self, target: frozenset[str]) -> keyboard.Listener:
        pressed: set[str] = set()
        armed = True

        def on_press(key: keyboard.Key | keyboard.KeyCode) -> None:
            nonlocal armed
            mod = _key_to_modifier(key)
            if mod is None:
                return
            pressed.add(mod)
            if armed and target.issubset(pressed):
                armed = False
                self._on_trigger()

        def on_release(key: keyboard.Key | keyboard.KeyCode) -> None:
            nonlocal armed
            mod = _key_to_modifier(key)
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
