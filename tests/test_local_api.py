from __future__ import annotations

import http.client
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path

from voicebridge.asr.base import ASRResult
from voicebridge.config import DictionaryRule
from voicebridge.local_api import LocalAPIServer
from voicebridge.storage import HistoryStore
from voicebridge.text_processor import RegexCleanupProcessor


def _wav_bytes() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 1600)
    return buf.getvalue()


class _StubASR:
    def transcribe_wav(self, wav_path, language: str = "auto") -> ASRResult:
        return ASRResult(text="привет мир", language=language, model_name="stub", duration_sec=0.1)


def _multipart(boundary: str, fields: dict, file_field: str, filename: str, data: bytes) -> bytes:
    out = io.BytesIO()
    for name, val in fields.items():
        out.write(f"--{boundary}\r\n".encode())
        out.write(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        out.write(f"{val}\r\n".encode())
    out.write(f"--{boundary}\r\n".encode())
    out.write(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'.encode()
    )
    out.write(b"Content-Type: audio/wav\r\n\r\n")
    out.write(data)
    out.write(f"\r\n--{boundary}--\r\n".encode())
    return out.getvalue()


class TestLocalAPI(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.rules: list[DictionaryRule] = []
        self.history = HistoryStore(Path(self._td.name) / "h.db")
        self.server = LocalAPIServer(
            asr=_StubASR(),
            processor=RegexCleanupProcessor(),
            history=self.history,
            get_rules=lambda: self.rules,
            set_rules=self._set_rules,
            port=0,
        )
        self.server.start()
        self.port = self.server.port

    def _set_rules(self, rules: list[DictionaryRule]) -> None:
        self.rules = rules

    def tearDown(self) -> None:
        self.server.stop()
        self._td.cleanup()

    def _request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, json.loads(data) if data else {}
        finally:
            conn.close()

    def test_health(self) -> None:
        status, payload = self._request("GET", "/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")

    def test_transcribe_multipart_and_raw_wav(self) -> None:
        boundary = "----vbtest"
        body = _multipart(boundary, {"language": "ru"}, "file", "a.wav", _wav_bytes())
        status, payload = self._request(
            "POST",
            "/v1/audio/transcriptions",
            body,
            {"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"], "привет мир")
        self.assertEqual(payload["language"], "ru")

        status, payload = self._request(
            "POST", "/v1/audio/transcriptions", _wav_bytes(), {"Content-Type": "audio/wav"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"], "привет мир")

    def test_non_wav_rejected(self) -> None:
        status, payload = self._request(
            "POST", "/v1/audio/transcriptions", b"ID3fake-mp3", {"Content-Type": "audio/mpeg"}
        )
        self.assertEqual(status, 415)
        self.assertIn("WAV", payload["error"])

    def test_postprocess_cleanup_and_style(self) -> None:
        body = json.dumps({"text": "ээ привет как дела.", "source_lang": "ru", "text_style": "casual"}).encode()
        status, payload = self._request(
            "POST", "/v1/postprocess", body, {"Content-Type": "application/json"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"], "Привет как дела")

    def test_history_and_dictionary(self) -> None:
        self.history.add(
            raw_text="сырой", dict_text="сырой", final_text="готовый",
            source_lang="ru", target_lang="same", preset_id="p", preset_name="P",
            asr_model="stub", llm_model="", duration_sec=1.0,
        )
        status, payload = self._request("GET", "/v1/history")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["entries"]), 1)
        self.assertEqual(payload["entries"][0]["final_text"], "готовый")

        status, payload = self._request("GET", "/v1/dictionary/replacements")
        self.assertEqual(status, 200)
        self.assertEqual(payload["rules"], [])

        body = json.dumps({"heard": ["чикауке"], "replace_with": "checkout"}).encode()
        status, payload = self._request(
            "POST", "/v1/dictionary/replacements", body, {"Content-Type": "application/json"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(self.rules), 1)
        self.assertEqual(self.rules[0].replace_with, "checkout")

    def test_browser_origin_rejected(self) -> None:
        status, payload = self._request("GET", "/v1/health", headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertIn("origin", payload["error"])


if __name__ == "__main__":
    unittest.main()
