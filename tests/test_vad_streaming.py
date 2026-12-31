from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import numpy as np

from voicebridge.asr.base import ASRResult
from voicebridge.asr.manager import ASRManager
from voicebridge.config import AppSettings, DictionaryRule, ModeConfig
from voicebridge.llm_server import LLMServerManager
from voicebridge.pipeline import DictationPipeline
from voicebridge.storage import HistoryStore
from voicebridge.stream_pipeline import ChunkedStreamSession, join_chunk_texts
from voicebridge.text_processor import LocalLlamaProcessor, RegexCleanupProcessor
from voicebridge.vad_chunker import AudioChunk, VadChunker


def _tone(duration_sec: float, amp: int = 4000, sr: int = 16000) -> np.ndarray:
    n = int(round(duration_sec * sr))
    t = np.arange(n, dtype=np.float32) / float(sr)
    return (np.sin(2.0 * np.pi * 220.0 * t) * amp).astype(np.int16)


def _silence(duration_sec: float, sr: int = 16000) -> np.ndarray:
    return np.zeros(int(round(duration_sec * sr)), dtype=np.int16)


def _start_ordered_mock_llm() -> tuple[HTTPServer, int, list[str]]:
    prompts: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args) -> None:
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
                self._send_json(200, {"data": [{"id": "HY-MT1.5-1.8B-Q8_0"}]})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            user_msg = body["messages"][-1]["content"]
            prompts.append(user_msg)
            segment = user_msg.split("\n\n")[-1].strip()
            self._send_json(
                200,
                {"choices": [{"message": {"role": "assistant", "content": f"EN({segment})"}}]},
            )

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port, prompts


class TestVadChunker(unittest.TestCase):
    def test_splits_on_pause_with_monotonic_seq_and_releases_buffer(self) -> None:
        chunker = VadChunker(
            sample_rate=16000,
            min_speech_sec=0.8,
            silence_sec=0.5,
            max_chunk_sec=10.0,
        )
        c1 = chunker.feed(np.concatenate([_silence(0.3), _tone(1.2), _silence(0.7)]))
        self.assertEqual(len(c1), 1)
        self.assertEqual(c1[0].seq, 0)
        self.assertFalse(c1[0].is_final)
        self.assertGreater(c1[0].duration_sec, 1.0)
        c1[0].release()
        self.assertIsNone(c1[0].samples)

        c2 = chunker.feed(np.concatenate([_tone(1.1), _silence(0.7)]))
        self.assertEqual(len(c2), 1)
        self.assertEqual(c2[0].seq, 1)

        # Trailing silence only -> flush() must return None and leave empty buffers
        self.assertIsNone(chunker.flush())
        self.assertEqual(chunker.current_open_samples_count(), 0)

    def test_max_chunk_sec_splits_nonstop_speech_and_flush_emits_final(self) -> None:
        chunker = VadChunker(
            sample_rate=16000,
            min_speech_sec=0.6,
            silence_sec=0.5,
            max_chunk_sec=3.0,
        )
        # Nonstop speech with a brief quiet dip around 2.5s
        signal = np.concatenate([_tone(2.4, amp=5000), _tone(0.2, amp=400), _tone(1.4, amp=5000)])
        chunks = chunker.feed(signal)
        self.assertGreaterEqual(len(chunks), 1)
        self.assertEqual([c.seq for c in chunks], list(range(len(chunks))))

        tail = chunker.flush()
        self.assertIsNotNone(tail)
        assert tail is not None
        self.assertTrue(tail.is_final)
        self.assertEqual(tail.seq, len(chunks))

    def test_quiet_speech_fallback_for_first_chunk_and_pure_silence_ignored(self) -> None:
        chunker_sil = VadChunker(sample_rate=16000)
        self.assertEqual(chunker_sil.feed(_silence(1.0)), [])
        self.assertIsNone(chunker_sil.flush())

        chunker_quiet = VadChunker(sample_rate=16000, rms_threshold=0.005)
        # amp=100 -> RMS ~0.0022 (< 0.005 threshold, but real quiet speech above 0.0005)
        self.assertEqual(chunker_quiet.feed(_tone(1.2, amp=100)), [])
        fb = chunker_quiet.flush()
        self.assertIsNotNone(fb)
        assert fb is not None
        self.assertEqual(fb.seq, 0)
        self.assertTrue(fb.is_final)
        self.assertGreater(fb.duration_sec, 1.0)

    def test_quiet_speech_fallback_after_first_chunk(self) -> None:
        chunker = VadChunker(sample_rate=16000, min_speech_sec=0.8, silence_sec=0.5)
        c0 = chunker.feed(np.concatenate([_tone(1.1, amp=4000), _silence(0.7)]))
        self.assertEqual(len(c0), 1)
        self.assertEqual(c0[0].seq, 0)

        # Quiet speech (amp=75 -> RMS ~0.0016) after seq=0 must NOT be discarded on Stop
        c1_mid = chunker.feed(_tone(1.2, amp=75))
        self.assertEqual(c1_mid, [])
        c1_tail = chunker.flush()
        self.assertIsNotNone(c1_tail)
        assert c1_tail is not None
        self.assertEqual(c1_tail.seq, 1)
        self.assertTrue(c1_tail.is_final)
        self.assertGreater(c1_tail.duration_sec, 1.0)

    def test_join_chunk_texts(self) -> None:
        self.assertEqual(
            join_chunk_texts(["  Привет мир. ", "", "   Как   дела?  "]),
            "Привет мир. Как дела?",
        )
        self.assertEqual(join_chunk_texts(["", "   "]), "")


class TestASRManagerInMemorySamples(unittest.TestCase):
    def test_transcribe_samples_prefers_in_memory_and_cleans_fallback_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgr = ASRManager(AppSettings(asr_provider="sherpa_onnx"))

            class _MemProvider:
                def __init__(self) -> None:
                    self.called_in_memory = False

                def transcribe_samples(self, samples, sample_rate: int = 16000, language: str = "auto") -> ASRResult:
                    self.called_in_memory = True
                    return ASRResult(text="in-mem", language=language, duration_sec=len(samples) / float(sample_rate))

            mem_prov = _MemProvider()
            mgr._providers["sherpa_onnx"] = mem_prov
            mgr._keys["sherpa_onnx"] = mgr._build_key("sherpa_onnx", mgr.settings)
            res = mgr.transcribe_samples(_tone(0.5), 16000, language="auto")
            self.assertTrue(mem_prov.called_in_memory)
            self.assertEqual(res.text, "in-mem")

            # Fallback WAV-only provider: temp WAV must be removed after transcribe_samples
            class _WavOnlyProvider:
                seen_path: Path | None = None

                def transcribe_wav(self, wav_path: Path, language: str = "auto") -> ASRResult:
                    self.seen_path = wav_path
                    self.existed_during_call = wav_path.exists()
                    return ASRResult(text="wav-fb", language=language, duration_sec=0.5)

            wav_prov = _WavOnlyProvider()
            mgr2 = ASRManager(AppSettings(asr_provider="parakeet"))
            mgr2._providers["parakeet"] = wav_prov
            mgr2._keys["parakeet"] = mgr2._build_key("parakeet", mgr2.settings)
            with patch("voicebridge.asr.manager.TMP_DIR", Path(td)):
                res2 = mgr2.transcribe_samples(_tone(0.5), 16000, language="auto")
            self.assertEqual(res2.text, "wav-fb")
            self.assertTrue(wav_prov.existed_during_call)
            self.assertIsNotNone(wav_prov.seen_path)
            assert wav_prov.seen_path is not None
            self.assertFalse(wav_prov.seen_path.exists())
            self.assertEqual(list(Path(td).iterdir()), [])


class _StubStreamRecorder:
    sample_rate = 16000

    def __init__(self, blocks: list[np.ndarray]) -> None:
        self._lock = threading.Lock()
        self._queue = list(blocks)
        self.is_recording = True
        self.drained_final = False

    def drain_samples(self):
        with self._lock:
            if not self._queue:
                return None
            return self._queue.pop(0)

    def stop_and_drain(self):
        with self._lock:
            self.is_recording = False
            self.drained_final = True
            if not self._queue:
                return None
            rem = np.concatenate(self._queue, axis=0)
            self._queue.clear()
            return rem


class _ReplyStubASR:
    """Sequential replies; records the sample count of every decode call."""

    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls: list[int] = []

    def transcribe_samples(self, samples, sample_rate: int = 16000, language: str = "auto") -> ASRResult:
        self.calls.append(len(samples))
        i = len(self.calls) - 1
        txt = self._replies[i] if i < len(self._replies) else ""
        return ASRResult(
            text=txt,
            language=language,
            model_name="FakeParakeet",
            duration_sec=len(samples) / float(sample_rate),
        )


def _run_stream_session(blocks: list[np.ndarray], asr, mode: ModeConfig):
    rec = _StubStreamRecorder(blocks)
    session = ChunkedStreamSession(
        recorder=rec,
        asr=asr,
        processor=RegexCleanupProcessor(),
        mode=mode,
        rules=[],
        chunker=VadChunker(sample_rate=16000, min_speech_sec=0.8, silence_sec=0.5),
        poll_interval_sec=0.03,
        enable_intra_preview=False,
    )
    session.start()
    deadline = time.time() + 2.0
    while rec._queue and time.time() < deadline:
        time.sleep(0.03)
    return session.finish()


class TestChunkedStreamSession(unittest.TestCase):
    def test_ordered_streaming_asr_and_background_hymt_with_cleanup(self) -> None:
        srv, port, prompts = _start_ordered_mock_llm()
        try:
            blocks = [
                _tone(1.0),
                _silence(0.75),  # closes chunk 0
                _tone(0.9),      # noise/empty chunk test
                _silence(0.75),  # closes chunk 1 (empty ASR -> must NOT hit HY-MT1.5)
                _tone(1.1),      # chunk 2 flushed on Stop
            ]
            rec = _StubStreamRecorder(blocks)
            decoded_texts = ["Ээ привет чикауке.", "", "Вторая фраза."]
            idx = {"i": 0}
            seen_samples: list[int] = []

            class _StubASR:
                def transcribe_samples(self, samples, sample_rate: int = 16000, language: str = "auto") -> ASRResult:
                    seen_samples.append(len(samples))
                    i = idx["i"]
                    idx["i"] += 1
                    txt = decoded_texts[i] if i < len(decoded_texts) else ""
                    return ASRResult(
                        text=txt,
                        language=language,
                        model_name="FakeParakeet",
                        duration_sec=len(samples) / float(sample_rate),
                    )

            with tempfile.TemporaryDirectory() as td:
                store = HistoryStore(Path(td) / "history.db")
                llm = LLMServerManager(AppSettings(llm_port=port, llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf"))
                pipe = DictationPipeline(_StubASR(), llm, store, processor=LocalLlamaProcessor(llm), timing_log=False)
                mode = ModeConfig(source_lang="ru", translate_enabled=True, target_lang="en", cleanup_enabled=True)
                rules = [DictionaryRule(heard=["чикауке"], replace_with="checkout")]

                previews: list[tuple[str, str]] = []
                chunker = VadChunker(sample_rate=16000, min_speech_sec=0.8, silence_sec=0.5, max_chunk_sec=20.0)
                session = ChunkedStreamSession(
                    recorder=rec,
                    asr=pipe.asr,
                    processor=pipe.processor,
                    mode=mode,
                    rules=rules,
                    chunker=chunker,
                    on_preview=lambda r, f: previews.append((r, f)),
                    poll_interval_sec=0.03,
                    enable_intra_preview=False,
                )
                session.start()
                deadline = time.time() + 2.0
                while rec._queue and time.time() < deadline:
                    time.sleep(0.03)
                stream_res = session.finish()

                self.assertTrue(rec.drained_final)
                # Only 2 non-empty chunks should have been sent to HY-MT1.5 in strict order
                self.assertEqual(len(prompts), 2)
                self.assertIn("Привет checkout.", prompts[0])
                self.assertIn("Вторая фраза.", prompts[1])
                self.assertEqual(stream_res.raw_text, "Ээ привет чикауке. Вторая фраза.")
                self.assertEqual(stream_res.final_text, "EN(Привет checkout.) EN(Вторая фраза.)")
                self.assertEqual(stream_res.chunk_count, 3)

                # Cleanup checks: all intermediate buffers and queues cleared
                self.assertEqual(len(session._raw_parts), 0)
                self.assertEqual(len(session._final_parts), 0)
                self.assertEqual(chunker.current_open_samples_count(), 0)
                self.assertTrue(session._asr_queue.empty())
                self.assertTrue(session._mt_queue.empty())

                # Pipeline persists 1 clean history entry
                p_res = pipe.record_stream_result(stream_res, mode)
                self.assertEqual(p_res.entry.raw_text, "Ээ привет чикауке. Вторая фраза.")
                self.assertEqual(p_res.entry.final_text, "EN(Привет checkout.) EN(Вторая фраза.)")
                self.assertEqual(len(store.list_entries()), 1)
                self.assertGreaterEqual(len(previews), 2)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_non_translate_mode_skips_hymt_and_redecodes_full_audio(self) -> None:
        srv, port, prompts = _start_ordered_mock_llm()
        try:
            blocks = [_tone(1.0), _silence(0.75), _tone(1.0)]
            rec = _StubStreamRecorder(blocks)
            replies = ["Ээ первая часть", "эмм вторая часть.", "Ээ первая часть, эмм вторая часть."]
            i = {"k": 0}
            seen: list[int] = []

            class _StubASR:
                def transcribe_samples(self, samples, sample_rate: int = 16000, language: str = "auto") -> ASRResult:
                    seen.append(len(samples))
                    t = replies[i["k"]]
                    i["k"] += 1
                    return ASRResult(text=t, language=language, model_name="FakeParakeet", duration_sec=1.0)

            llm = LLMServerManager(AppSettings(llm_port=port, llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf"))
            session = ChunkedStreamSession(
                recorder=rec,
                asr=_StubASR(),
                processor=LocalLlamaProcessor(llm),
                mode=ModeConfig(source_lang="ru", translate_enabled=False, cleanup_enabled=True),
                rules=[],
                chunker=VadChunker(sample_rate=16000, min_speech_sec=0.8, silence_sec=0.5),
                poll_interval_sec=0.03,
                enable_intra_preview=False,
            )
            session.start()
            deadline = time.time() + 2.0
            while rec._queue and time.time() < deadline:
                time.sleep(0.03)
            res = session.finish()

            self.assertEqual(len(prompts), 0)
            # 2 chunk decodes + 1 single-pass full re-decode over all 2.75 s
            self.assertEqual(i["k"], 3)
            self.assertEqual(seen[2], 44000)
            self.assertEqual(res.raw_text, "Ээ первая часть, эмм вторая часть.")
            self.assertEqual(res.final_text, "Первая часть, вторая часть.")
            self.assertIsNone(session._full_audio_parts)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_full_redecode_skipped_in_translate_mode(self) -> None:
        asr = _ReplyStubASR(["Первая.", "Вторая."])
        res = _run_stream_session(
            [_tone(1.0), _silence(0.75), _tone(1.0)],
            asr,
            ModeConfig(source_lang="ru", translate_enabled=True, target_lang="en", cleanup_enabled=True),
        )
        self.assertEqual(len(asr.calls), 2)
        self.assertEqual(res.raw_text, "Первая. Вторая.")

    def test_full_redecode_skipped_for_single_chunk(self) -> None:
        asr = _ReplyStubASR(["Одна фраза."])
        res = _run_stream_session(
            [_tone(1.0)],
            asr,
            ModeConfig(source_lang="ru", translate_enabled=False, cleanup_enabled=True),
        )
        self.assertEqual(len(asr.calls), 1)
        self.assertEqual(res.raw_text, "Одна фраза.")

    def test_full_redecode_skipped_over_cap(self) -> None:
        asr = _ReplyStubASR(["Первая.", "Вторая."])
        with patch("voicebridge.stream_pipeline.FULL_REDECODE_MAX_SEC", 0.5):
            res = _run_stream_session(
                [_tone(1.0), _silence(0.75), _tone(1.0)],
                asr,
                ModeConfig(source_lang="ru", translate_enabled=False, cleanup_enabled=True),
            )
        self.assertEqual(len(asr.calls), 2)
        self.assertEqual(res.raw_text, "Первая. Вторая.")

    def test_full_redecode_empty_result_keeps_joined_text(self) -> None:
        asr = _ReplyStubASR(["Ээ первая часть", "эмм вторая часть.", ""])
        res = _run_stream_session(
            [_tone(1.0), _silence(0.75), _tone(1.0)],
            asr,
            ModeConfig(source_lang="ru", translate_enabled=False, cleanup_enabled=True),
        )
        self.assertEqual(len(asr.calls), 3)
        self.assertEqual(res.raw_text, "Ээ первая часть эмм вторая часть.")
        self.assertEqual(res.final_text, "Первая часть вторая часть.")


class TestErrorTraceLogging(unittest.TestCase):
    def test_append_error_trace_logs_location_and_traceback(self) -> None:
        from voicebridge.logging_utils import append_error_trace

        with tempfile.TemporaryDirectory() as td:
            log_p = Path(td) / "vb.log"
            err_p = Path(td) / "vb.err.log"

            def _failing_helper() -> None:
                raise ValueError("тестовый сбой потока")

            try:
                _failing_helper()
            except Exception as exc:
                append_error_trace("dictation_stream", exc, log_path=log_p, err_log_path=err_p)

            summary = log_p.read_text(encoding="utf-8")
            trace = err_p.read_text(encoding="utf-8")
            self.assertIn("error | dictation_stream |", summary)
            self.assertIn("_failing_helper", summary)
            self.assertIn("ValueError: тестовый сбой потока", summary)
            self.assertIn("Traceback (most recent call last):", trace)
            self.assertIn("raise ValueError", trace)


class TestOverlayPreviewBanner(unittest.TestCase):
    def test_overlay_banner_shows_during_recording_and_hides_on_idle(self) -> None:
        import os
        import subprocess
        import sys

        from PySide6.QtCore import QCoreApplication
        from PySide6.QtWidgets import QApplication

        if QCoreApplication.instance() is not None and not isinstance(
            QCoreApplication.instance(), QApplication
        ):
            env = os.environ.copy()
            env["QT_QPA_PLATFORM"] = "offscreen"
            code = (
                "from PySide6.QtWidgets import QApplication; "
                "from voicebridge.ui.overlay import FloatingOverlay; "
                "app = QApplication([]); ov = FloatingOverlay(); ov.show(); "
                "ov.set_state('recording'); "
                "ov.set_live_preview_text('Первая фраза для проверки полоски над пилюлей'); "
                "assert ov._preview_banner.isVisible(); "
                "assert 'Первая фраза' in ov._preview_banner.label.text(); "
                "ov.set_state('idle'); "
                "assert not ov._preview_banner.isVisible(); "
                "assert ov._preview_banner.label.text() == ''; "
                "ov.close()"
            )
            res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            return

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from voicebridge.ui.overlay import FloatingOverlay

        app = QApplication.instance() or QApplication([])
        _ = app
        ov = FloatingOverlay()
        ov.show()
        ov.set_state("recording")
        ov.set_live_preview_text("Первая фраза для проверки полоски над пилюлей")
        self.assertTrue(ov._preview_banner.isVisible())
        self.assertIn("Первая фраза", ov._preview_banner.label.text())

        ov.set_state("idle")
        self.assertFalse(ov._preview_banner.isVisible())
        self.assertEqual(ov._preview_banner.label.text(), "")
        ov.close()


class TestSoundFxRegression(unittest.TestCase):
    def test_play_wav_sync_does_not_combine_snd_memory_and_snd_async(self) -> None:
        import sys
        import winsound
        from voicebridge import sound_fx

        if sys.platform != "win32":
            self.skipTest("Windows-only winsound check")

        calls: list[int] = []
        with patch.object(winsound, "PlaySound", side_effect=lambda _b, flags: calls.append(flags)):
            sound_fx._play_wav_sync(sound_fx._get_start_chime())
            sound_fx._play_wav_sync(sound_fx._get_stop_chime())

        self.assertEqual(len(calls), 2)
        for flags in calls:
            self.assertTrue(flags & winsound.SND_MEMORY)
            self.assertFalse(flags & winsound.SND_ASYNC)

    def test_marimba_chimes_are_valid_short_mono_pcm(self) -> None:
        import io
        import wave
        from voicebridge import sound_fx

        for raw in (sound_fx._get_start_chime(), sound_fx._get_stop_chime()):
            self.assertTrue(raw.startswith(b"RIFF"))
            with wave.open(io.BytesIO(raw), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                dur = wf.getnframes() / float(wf.getframerate())
                self.assertGreater(dur, 0.08)
                self.assertLess(dur, 0.2)


class TestSherpaModelUnload(unittest.TestCase):
    def test_switching_between_parakeet_and_whisper_unloads_unused_model(self) -> None:
        from types import SimpleNamespace
        from voicebridge.asr.sherpa import SherpaOnnxProvider

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p_dir = root / "parakeet"
            w_dir = root / "whisper"
            p_dir.mkdir()
            w_dir.mkdir()
            for name in ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"):
                (p_dir / name).write_bytes(b"x")
            for name in ("encoder.onnx", "decoder.onnx", "tokens.txt"):
                (w_dir / name).write_bytes(b"x")

            created: list[str] = []

            class _FakeRecognizer:
                def __init__(self, tag: str) -> None:
                    self.tag = tag

            class _FakeOffline:
                @staticmethod
                def from_transducer(**_kw):
                    created.append("parakeet")
                    return _FakeRecognizer("parakeet")

                @staticmethod
                def from_whisper(**kw):
                    lang = kw.get("language", "")
                    created.append(f"whisper:{lang}")
                    return _FakeRecognizer(f"whisper:{lang}")

            fake_sherpa = SimpleNamespace(OfflineRecognizer=_FakeOffline)
            prov = SherpaOnnxProvider(parakeet_dir=p_dir, whisper_dir=w_dir)
            with patch.object(prov, "_import_sherpa", return_value=fake_sherpa):
                p = prov._load_parakeet()
                self.assertEqual(p.tag, "parakeet")
                self.assertIsNotNone(prov._parakeet)
                self.assertIsNone(prov._whisper)

                w_ja = prov._load_whisper("ja")
                self.assertEqual(w_ja.tag, "whisper:ja")
                self.assertIsNone(prov._parakeet)
                self.assertIsNotNone(prov._whisper)

                w_zh = prov._load_whisper("zh")
                self.assertEqual(w_zh.tag, "whisper:zh")
                self.assertIsNone(prov._parakeet)

                p2 = prov._load_parakeet()
                self.assertEqual(p2.tag, "parakeet")
                self.assertIsNone(prov._whisper)
                self.assertEqual(prov._whisper_lang, "")

            self.assertEqual(created, ["parakeet", "whisper:ja", "whisper:zh", "parakeet"])


if __name__ == "__main__":
    unittest.main()
