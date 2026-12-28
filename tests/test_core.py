from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from voicebridge.audio import resolve_input_device
from voicebridge.config import AppSettings, DictionaryRule
from voicebridge.hotkey import parse_modifier_chord
from voicebridge.dictionary import (
    apply_dictionary,
    export_dictionary_json,
    import_dictionary_json,
)
from voicebridge.llm_server import LLMServerManager
from voicebridge.storage import HistoryStore


class TestDictionary(unittest.TestCase):
    def test_cyrillic_and_latin_replacements(self) -> None:
        rules = [
            DictionaryRule(heard=["чикауке", "чекаут"], replace_with="checkout"),
            DictionaryRule(heard=["фетка"], replace_with="ветка"),
            DictionaryRule(heard=["prot"], replace_with="prod"),
            DictionaryRule(heard=["выкл"], replace_with="OFF", enabled=False),
        ]
        out, hits = apply_dictionary("В чикауке упала фетка на Prot выкл", rules)
        self.assertEqual(out, "В checkout упала ветка на prod выкл")
        self.assertEqual(hits, 3)

    def test_export_and_import_json(self) -> None:
        rules = [DictionaryRule(heard=["гитхаб", "get hub"], replace_with="GitHub")]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "dict.json"
            export_dictionary_json(rules, p)
            loaded = import_dictionary_json(p)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].replace_with, "GitHub")
            self.assertEqual(loaded[0].heard, ["гитхаб", "get hub"])


class TestHistoryStore(unittest.TestCase):
    def test_crud_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = HistoryStore(Path(td) / "history.db")
            e1 = store.add(
                raw_text="привет мир",
                dict_text="привет мир",
                final_text="hello world",
                source_lang="ru",
                target_lang="en",
                preset_id="ru_to_en",
                preset_name="RU → EN",
                asr_model="parakeet",
                llm_model="tg4b",
                duration_sec=1.5,
            )
            e2 = store.add(
                raw_text="вторая запись",
                dict_text="вторая запись",
                final_text="second note",
                source_lang="ru",
                target_lang="en",
                preset_id="ru_to_en",
                preset_name="RU → EN",
                asr_model="parakeet",
                llm_model="tg4b",
                duration_sec=2.0,
            )
            self.assertEqual(len(store.list_entries()), 2)
            self.assertEqual(len(store.list_entries(search="second")), 1)
            store.update_result(
                e1.id,
                dict_text="привет мир",
                final_text="Привет, мир!",
                preset_id="clean_ru",
                preset_name="Очистка RU",
                target_lang="ru",
                llm_model="tg4b",
            )
            self.assertEqual(store.get(e1.id).final_text, "Привет, мир!")
            self.assertEqual(store.delete_many([e2.id]), 1)
            self.assertEqual(len(store.list_entries()), 1)
            self.assertEqual(store.clear_all(), 1)
            self.assertEqual(len(store.list_entries()), 0)


class TestHotkeyParser(unittest.TestCase):
    def test_modifier_chords_and_regular_combos(self) -> None:
        self.assertEqual(parse_modifier_chord("<alt>+<win>"), frozenset({"alt", "win"}))
        self.assertEqual(parse_modifier_chord("win+alt"), frozenset({"alt", "win"}))
        self.assertIsNone(parse_modifier_chord("<ctrl>+<alt>+v"))
        self.assertIsNone(parse_modifier_chord("f9"))

    def test_alt_win_chord_sends_menu_mask_key_once_per_edge(self) -> None:
        from types import SimpleNamespace
        from voicebridge.hotkey import GlobalHotkeyManager, chord_needs_menu_mask

        self.assertTrue(chord_needs_menu_mask(frozenset({"alt", "win"})))
        self.assertFalse(chord_needs_menu_mask(frozenset({"ctrl", "shift"})))

        events: list[str] = []
        captured: dict[str, object] = {}

        class _FakeKey:
            alt = "alt"
            alt_l = "alt_l"
            alt_r = "alt_r"
            alt_gr = "alt_gr"
            cmd = "cmd"
            cmd_l = "cmd_l"
            cmd_r = "cmd_r"
            ctrl = "ctrl"
            ctrl_l = "ctrl_l"
            ctrl_r = "ctrl_r"
            shift = "shift"
            shift_l = "shift_l"
            shift_r = "shift_r"

        def _fake_listener(on_press, on_release):
            captured["on_press"] = on_press
            captured["on_release"] = on_release
            return SimpleNamespace(start=lambda: None, stop=lambda: None)

        fake_kb = SimpleNamespace(Key=_FakeKey, Listener=_fake_listener)
        mgr = GlobalHotkeyManager(
            on_trigger=lambda: events.append("trigger"),
            mask_key_fn=lambda: events.append("mask"),
        )
        mgr._create_chord_listener(frozenset({"alt", "win"}), fake_kb)

        on_press = captured["on_press"]
        on_release = captured["on_release"]
        on_press(_FakeKey.alt_l)
        on_press(_FakeKey.cmd_l)
        # Key repeat while held must not re-fire
        on_press(_FakeKey.cmd_l)
        # Non-modifier key (e.g. mask key 0xE8) must be ignored
        on_press("other_vk")
        self.assertEqual(events, ["mask", "trigger"])

        # Release and press again -> re-armed
        on_release(_FakeKey.cmd_l)
        on_press(_FakeKey.cmd_l)
        self.assertEqual(events, ["mask", "trigger", "mask", "trigger"])

        # Ctrl+Shift chord must NOT send menu mask key
        events.clear()
        mgr._create_chord_listener(frozenset({"ctrl", "shift"}), fake_kb)
        captured["on_press"](_FakeKey.ctrl_l)
        captured["on_press"](_FakeKey.shift_l)
        self.assertEqual(events, ["trigger"])

    def test_hotkey_capture_state_handles_chords_combos_and_cancel(self) -> None:
        from voicebridge.hotkey import HotkeyCaptureState, format_hotkey_combo

        self.assertEqual(format_hotkey_combo({"win", "ctrl"}), "<ctrl>+<win>")
        self.assertEqual(format_hotkey_combo({"alt", "ctrl"}, "v"), "<ctrl>+<alt>+v")

        # 1. Modifier-only chord (<ctrl>+<win>) completes on first release and calls mask key
        masked: list[bool] = []
        st = HotkeyCaptureState(mask_key_fn=lambda: masked.append(True))
        self.assertEqual(st.handle_press("ctrl", None), ("update", "<ctrl>+…"))
        self.assertEqual(st.handle_press("win", None), ("update", "<ctrl>+<win>+…"))
        self.assertEqual(masked, [True])
        self.assertEqual(st.handle_release("win"), ("complete", "<ctrl>+<win>"))

        # 2. Regular combo (<ctrl>+<alt>+v) completes immediately on regular key press
        st2 = HotkeyCaptureState()
        st2.handle_press("alt", None)
        st2.handle_press("ctrl", None)
        self.assertEqual(st2.handle_press(None, "v"), ("complete", "<ctrl>+<alt>+v"))

        # 3. Single letter without modifier is rejected; standalone F9 is allowed
        st3 = HotkeyCaptureState()
        self.assertEqual(st3.handle_press(None, "a"), ("need_mod", "a"))
        self.assertEqual(st3.handle_press(None, "<f9>"), ("complete", "<f9>"))

        # 4. Esc without modifiers cancels cleanly
        st4 = HotkeyCaptureState()
        self.assertEqual(st4.handle_press(None, "esc"), ("cancel", ""))


class TestMicResolution(unittest.TestCase):
    def test_matches_by_name_after_index_shift(self) -> None:
        devs = [(0, "Built-in Mic"), (4, "USB Headset Mic")]
        r = resolve_input_device("USB Headset Mic", 2, devices=devs)
        self.assertTrue(r.available)
        self.assertFalse(r.fallback_used)
        self.assertEqual(r.device_index, 4)

    def test_fallback_when_saved_usb_unplugged(self) -> None:
        devs = [(0, "Built-in Mic")]
        r = resolve_input_device("USB Headset Mic", 2, devices=devs)
        self.assertTrue(r.available)
        self.assertTrue(r.fallback_used)
        self.assertEqual(r.device_index, 0)

    def test_no_microphones_available(self) -> None:
        r = resolve_input_device("", None, devices=[])
        self.assertFalse(r.available)
        self.assertIsNone(r.device_index)


class TestLLMServerOwnership(unittest.TestCase):
    def test_external_server_not_stopped_on_shutdown(self) -> None:
        mgr = LLMServerManager(AppSettings(llm_port=18080))
        with patch.object(mgr, "probe", return_value=(True, "existing-model")):
            st = mgr.ensure_started()
            self.assertEqual(st.state, "ready_external")
            self.assertFalse(st.we_started)
            self.assertEqual(st.active_model, "existing-model")
        # Must NOT terminate anything we did not start
        self.assertFalse(mgr.shutdown_if_owned())


if __name__ == "__main__":
    unittest.main()
