from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from voicebridge.asr.base import ASRResult
from voicebridge.config import AppSettings, DictionaryRule, ModeConfig
from voicebridge.llm_server import LLMServerManager
from voicebridge.pipeline import DictationPipeline
from voicebridge.storage import HistoryStore
from voicebridge.text_processor import LocalLlamaProcessor


class _FakeASR:
    def __init__(self, text: str) -> None:
        self._text = text
        self.last_language: str | None = None

    def transcribe_wav(self, _wav_path: Path, language: str = "auto") -> ASRResult:
        self.last_language = language
        return ASRResult(
            text=self._text,
            language=language,
            model_name="FakeASR",
            duration_sec=1.2,
        )


def _start_mock_llm_server(state: dict) -> tuple[HTTPServer, int]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args) -> None:  # silence test output
            return

        def _send_json(self, code: int, payload: dict) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.endswith("/v1/models"):
                if state.get("loading"):
                    self._send_json(503, {"error": {"message": "Loading model"}})
                else:
                    self._send_json(200, {"data": [{"id": state.get("model_id", "HY-MT1.5-1.8B-Q8_0")}]})
            elif self.path.endswith("/props"):
                self._send_json(200, {"default_generation_settings": {"n_ctx": 4096}})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            state["requests"].append(body)
            reply = state.get("reply", "Ciao!")
            self._send_json(
                200,
                {
                    "choices": [
                        {"message": {"role": "assistant", "content": reply}}
                    ]
                },
            )

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


class TestLLMServerFunctional(unittest.TestCase):
    def test_probe_handles_503_loading_and_200_ready(self) -> None:
        state = {"loading": True, "requests": [], "model_id": "HY-MT1.5-1.8B-Q8_0"}
        srv, port = _start_mock_llm_server(state)
        try:
            mgr = LLMServerManager(AppSettings(llm_port=port, llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf"))
            st_loading = mgr.refresh_status()
            self.assertEqual(st_loading.state, "starting")
            self.assertIn("загружается", st_loading.message.lower())

            state["loading"] = False
            st_ready = mgr.refresh_status()
            self.assertEqual(st_ready.state, "ready_external")
            self.assertEqual(st_ready.active_model, "HY-MT1.5-1.8B-Q8_0")
        finally:
            srv.shutdown()
            srv.server_close()


class TestPipelineFunctional(unittest.TestCase):
    def test_clean_ru_mode_skips_hymt_and_saves_cleaned_russian(self) -> None:
        state = {"loading": False, "requests": [], "reply": "SHOULD NOT BE CALLED"}
        srv, port = _start_mock_llm_server(state)
        try:
            with tempfile.TemporaryDirectory() as td:
                store = HistoryStore(Path(td) / "history.db")
                llm = LLMServerManager(AppSettings(llm_port=port, llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf"))
                asr = _FakeASR("Ээ, обнови пожалуйста эмм контекст в чикауке.")
                pipe = DictationPipeline(asr, llm, store, processor=LocalLlamaProcessor(llm), timing_log=False)
                mode = ModeConfig(source_lang="ru", translate_enabled=False, target_lang="en", cleanup_enabled=True)
                rules = [DictionaryRule(heard=["чикауке"], replace_with="checkout")]

                res = pipe.process_mode_wav(Path(td) / "fake.wav", mode, rules)

                self.assertEqual(asr.last_language, "ru")
                self.assertEqual(len(state["requests"]), 0)
                self.assertEqual(res.entry.final_text, "Обнови пожалуйста контекст в checkout.")
                self.assertEqual(res.dict_hits, 1)
                self.assertEqual(res.entry.target_lang, "same")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_ru_to_it_mode_strips_fillers_applies_dict_and_uses_native_hymt(self) -> None:
        state = {"loading": False, "requests": [], "reply": "Controlla il branch checkout."}
        srv, port = _start_mock_llm_server(state)
        try:
            with tempfile.TemporaryDirectory() as td:
                store = HistoryStore(Path(td) / "history.db")
                llm = LLMServerManager(AppSettings(llm_port=port, llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf"))
                asr = _FakeASR("Ээ, проверь фетка в чикауке хм.")
                pipe = DictationPipeline(asr, llm, store, processor=LocalLlamaProcessor(llm), timing_log=False)
                mode = ModeConfig(source_lang="ru", translate_enabled=True, target_lang="it", cleanup_enabled=True)
                rules = [
                    DictionaryRule(heard=["фетка"], replace_with="ветка"),
                    DictionaryRule(heard=["чикауке"], replace_with="checkout"),
                ]

                res = pipe.process_mode_wav(Path(td) / "fake.wav", mode, rules)

                self.assertEqual(asr.last_language, "ru")
                self.assertEqual(len(state["requests"]), 1)
                prompt = state["requests"][0]["messages"][0]["content"]
                self.assertIn("Italian", prompt)
                self.assertIn("ветка", prompt)
                self.assertIn("checkout", prompt)
                self.assertNotIn("хм", prompt.lower())
                self.assertEqual(res.entry.final_text, "Controlla il branch checkout.")
                self.assertEqual(res.entry.source_lang, "ru")
                self.assertEqual(res.entry.target_lang, "it")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_en_to_ru_strips_english_fillers_before_mt(self) -> None:
        state = {"loading": False, "requests": [], "reply": "Давайте выпустим этот патч."}
        srv, port = _start_mock_llm_server(state)
        try:
            with tempfile.TemporaryDirectory() as td:
                store = HistoryStore(Path(td) / "history.db")
                llm = LLMServerManager(AppSettings(llm_port=port, llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf"))
                asr = _FakeASR("Um, let's uh erm ship this patch.")
                pipe = DictationPipeline(asr, llm, store, processor=LocalLlamaProcessor(llm), timing_log=False)
                mode = ModeConfig(source_lang="en", translate_enabled=True, target_lang="ru", cleanup_enabled=True)

                res = pipe.process_mode_wav(Path(td) / "fake.wav", mode, [])

                prompt = state["requests"][0]["messages"][0]["content"]
                self.assertIn("Russian", prompt)
                self.assertNotIn("Um,", prompt)
                self.assertNotIn("erm", prompt)
                self.assertEqual(res.entry.final_text, "Давайте выпустим этот патч.")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_explicit_italian_passes_it_to_asr_without_translation(self) -> None:
        state = {"loading": False, "requests": []}
        srv, port = _start_mock_llm_server(state)
        try:
            with tempfile.TemporaryDirectory() as td:
                store = HistoryStore(Path(td) / "history.db")
                llm = LLMServerManager(AppSettings(llm_port=port, llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf"))
                asr = _FakeASR("Ehm, buongiorno a tutti!")
                pipe = DictationPipeline(asr, llm, store, processor=LocalLlamaProcessor(llm), timing_log=False)
                mode = ModeConfig(source_lang="it", translate_enabled=False, target_lang="ru", cleanup_enabled=True)

                res = pipe.process_mode_wav(Path(td) / "fake.wav", mode, [])

                self.assertEqual(asr.last_language, "it")
                self.assertEqual(len(state["requests"]), 0)
                self.assertEqual(res.entry.final_text, "Buongiorno a tutti!")
                self.assertEqual(res.entry.source_lang, "it")
                self.assertEqual(res.entry.target_lang, "same")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_rerun_text_save_as_new_preserves_original_and_ui_emits_flag(self) -> None:
        import os
        from voicebridge.config import Preset, default_presets

        state = {"loading": False, "requests": [], "reply": "Hello world!"}
        srv, port = _start_mock_llm_server(state)
        try:
            with tempfile.TemporaryDirectory() as td:
                store = HistoryStore(Path(td) / "history.db")
                llm = LLMServerManager(AppSettings(llm_port=port, llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf"))
                asr = _FakeASR("Привет мир")
                pipe = DictationPipeline(asr, llm, store, processor=LocalLlamaProcessor(llm), timing_log=False)

                orig = store.add(
                    raw_text="Привет мир",
                    dict_text="Привет мир",
                    final_text="Привет мир",
                    source_lang="ru",
                    target_lang="same",
                    preset_id="raw_asr",
                    preset_name="RU (как есть)",
                    asr_model="onnx-asr gigaam-v4-e2e-rnnt (CPU)",
                    llm_model="",
                    duration_sec=2.5,
                )
                ru_to_en = Preset(
                    id="ru_to_en",
                    name="RU → EN",
                    short_label="RU→EN",
                    source_lang="ru",
                    target_lang="en",
                    system_prompt="",
                    use_llm=True,
                )

                res_new = pipe.rerun_text(orig, ru_to_en, [], save_as_new=True)
                self.assertNotEqual(res_new.entry.id, orig.id)
                self.assertEqual(len(store.list_entries()), 2)
                self.assertEqual(store.get(orig.id).final_text, "Привет мир")
                self.assertEqual(res_new.entry.final_text, "Hello world!")

                # Offscreen Qt History tab check
                os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
                from PySide6.QtWidgets import QApplication
                from voicebridge.ui.main_window import MainWindow

                QApplication.instance() or QApplication([])
                win = MainWindow(AppSettings(), default_presets(), [])
                win.sync_history(store.list_entries())
                self.assertEqual(win.hist_count_lbl.text(), "Записей: 2")
                self.assertIn("gigaam-v4", win.hist_meta_lbl.text())

                emitted: list[tuple] = []
                win.history_rerun_requested.connect(lambda eid, pid, as_new: emitted.append((eid, pid, as_new)))
                win.hist_save_as_new.setChecked(True)
                win._rerun_selected_history()
                self.assertEqual(len(emitted), 1)
                self.assertTrue(emitted[0][2])

                copied: list[str] = []
                win.copy_text_requested.connect(copied.append)
                win._on_history_double_clicked(0, 0)
                self.assertEqual(len(copied), 1)

                win.allow_real_close()
                win.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
