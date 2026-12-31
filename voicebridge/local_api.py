from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from email.parser import BytesParser
from email.policy import default as email_policy_default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import APP_NAME, __version__
from .config import TMP_DIR, DictionaryRule, ModeConfig
from .dictionary import apply_dictionary
from .spoken_punctuation import apply_spoken_punctuation
from .text_cleanup import apply_text_style

_MAX_BODY_BYTES = 64 * 1024 * 1024  # 64 MB audio upload cap
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class LocalAPIServer:
    """Loopback-only OpenAI-compatible bridge for local apps and coding agents.

    Opt-in. Binds 127.0.0.1, rejects browser Origin and non-loopback Host headers.
    Runs in a daemon thread; never touches the GUI dictation path.
    """

    def __init__(
        self,
        *,
        asr,
        processor,
        history,
        get_rules: Callable[[], list[DictionaryRule]],
        set_rules: Callable[[list[DictionaryRule]], None],
        port: int = 18090,
    ) -> None:
        self._asr = asr
        self._processor = processor
        self._history = history
        self._get_rules = get_rules
        self._set_rules = set_rules
        self._requested_port = int(port)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._httpd is not None

    @property
    def port(self) -> int:
        if self._httpd is None:
            return self._requested_port
        return int(self._httpd.server_address[1])

    def start(self) -> None:
        if self._httpd is not None:
            return
        handler = _make_handler(
            asr=self._asr,
            processor=self._processor,
            history=self._history,
            get_rules=self._get_rules,
            set_rules=self._set_rules,
        )
        self._httpd = ThreadingHTTPServer(("127.0.0.1", self._requested_port), handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        self._thread = None


def _make_handler(*, asr, processor, history, get_rules, set_rules):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"{APP_NAME}/{__version__}"

        def log_message(self, format: str, *args) -> None:
            return

        # ---- helpers ----
        def _json(self, code: int, payload: dict) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _guard(self) -> bool:
            if self.headers.get("Origin"):
                self._json(403, {"error": "browser origin rejected"})
                return False
            host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
            if host and host not in _LOOPBACK_HOSTS:
                self._json(403, {"error": "non-loopback host rejected"})
                return False
            return True

        def _read_body(self) -> bytes | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0:
                return b""
            if length > _MAX_BODY_BYTES:
                self._json(413, {"error": "body too large"})
                return None
            return self.rfile.read(length)

        # ---- routing ----
        def do_GET(self) -> None:
            if not self._guard():
                return
            path = urlsplit(self.path).path
            if path == "/v1/health":
                self._json(200, {"status": "ok", "app": APP_NAME, "version": __version__})
            elif path == "/v1/history":
                self._handle_history()
            elif path == "/v1/dictionary/replacements":
                rules = get_rules()
                self._json(200, {"rules": [_rule_to_dict(r) for r in rules]})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if not self._guard():
                return
            path = urlsplit(self.path).path
            body = self._read_body()
            if body is None:
                return
            if path in ("/v1/audio/transcriptions", "/v1/transcribe"):
                self._handle_transcribe(body)
            elif path == "/v1/postprocess":
                self._handle_postprocess(body)
            elif path == "/v1/dictionary/replacements":
                self._handle_dictionary_add(body)
            else:
                self._json(404, {"error": "not found"})

        # ---- endpoints ----
        def _handle_history(self) -> None:
            qs = parse_qs(urlsplit(self.path).query)
            try:
                limit = min(500, max(1, int(qs.get("limit", ["50"])[0])))
            except ValueError:
                limit = 50
            entries = history.list_entries(limit=limit)
            self._json(200, {"entries": [_entry_to_dict(e) for e in entries]})

        def _handle_transcribe(self, body: bytes) -> None:
            content_type = self.headers.get("Content-Type", "")
            audio, language = _extract_audio(body, content_type)
            if not audio:
                self._json(400, {"error": "no audio file provided (multipart field 'file' or raw WAV body)"})
                return
            if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
                self._json(415, {"error": "only WAV audio is supported in v1; decode mp3/m4a to WAV first"})
                return
            TMP_DIR.mkdir(parents=True, exist_ok=True)
            tmp = TMP_DIR / f"_vb_api_{uuid.uuid4().hex}.wav"
            try:
                tmp.write_bytes(audio)
                res = asr.transcribe_wav(tmp, language=language or "auto")
            except Exception as exc:
                self._json(500, {"error": f"transcription failed: {exc}"})
                return
            finally:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            self._json(200, {
                "text": res.text,
                "language": res.language,
                "model": res.model_name,
                "duration_sec": res.duration_sec,
            })

        def _handle_postprocess(self, body: bytes) -> None:
            try:
                data = json.loads(body or b"{}")
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid JSON"})
                return
            text = str(data.get("text", ""))
            if not text.strip():
                self._json(400, {"error": "empty text"})
                return
            mode = ModeConfig(
                source_lang=str(data.get("source_lang", "ru")),
                translate_enabled=bool(data.get("translate", False)),
                target_lang=str(data.get("target_lang", "en")),
                cleanup_enabled=bool(data.get("cleanup", True)),
                text_style=str(data.get("text_style", "formal")),
                spoken_punctuation_enabled=bool(data.get("spoken_punctuation", False)),
                spoken_punctuation_prefix=str(data.get("spoken_punctuation_prefix", "знак")),
            )
            rules = get_rules()
            raw = apply_spoken_punctuation(
                text,
                language=mode.source_lang,
                enabled=mode.spoken_punctuation_enabled,
                prefix=mode.spoken_punctuation_prefix,
            )
            dict_text, hits = apply_dictionary(raw, rules) if mode.use_dictionary else (raw, 0)
            try:
                final, llm_model = processor.process(dict_text, mode, rules)
            except Exception as exc:
                self._json(500, {"error": f"postprocess failed: {exc}"})
                return
            final = apply_text_style(final.strip() or dict_text, mode.text_style)
            self._json(200, {"text": final, "llm_model": llm_model, "dict_hits": hits})

        def _handle_dictionary_add(self, body: bytes) -> None:
            try:
                data = json.loads(body or b"{}")
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid JSON"})
                return
            heard = data.get("heard", [])
            if isinstance(heard, str):
                heard = [heard]
            heard = [str(h).strip() for h in heard if str(h).strip()]
            replace_with = str(data.get("replace_with", "")).strip()
            if not heard or not replace_with:
                self._json(400, {"error": "heard (list) and replace_with are required"})
                return
            rule = DictionaryRule(
                heard=heard,
                replace_with=replace_with,
                case_sensitive=bool(data.get("case_sensitive", False)),
                enabled=True,
            )
            rules = list(get_rules())
            rules.append(rule)
            set_rules(rules)
            self._json(200, {"ok": True, "count": len(rules)})

    return Handler


def _extract_audio(body: bytes, content_type: str) -> tuple[bytes, str]:
    if content_type.startswith("multipart/form-data"):
        header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
        msg = BytesParser(policy=email_policy_default).parsebytes(header + body)
        audio = b""
        language = "auto"
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            payload = part.get_payload(decode=True)
            if not isinstance(payload, bytes):
                continue
            if name == "file":
                audio = payload
            elif name == "language":
                language = payload.decode("utf-8", "replace").strip() or "auto"
        return audio, language
    return body, "auto"


def _rule_to_dict(r: DictionaryRule) -> dict:
    return {
        "heard": r.heard,
        "replace_with": r.replace_with,
        "case_sensitive": r.case_sensitive,
        "enabled": r.enabled,
    }


def _entry_to_dict(e) -> dict:
    return {
        "id": e.id,
        "created_at": e.created_at,
        "raw_text": e.raw_text,
        "dict_text": e.dict_text,
        "final_text": e.final_text,
        "source_lang": e.source_lang,
        "target_lang": e.target_lang,
        "preset_name": e.preset_name,
        "asr_model": e.asr_model,
        "llm_model": e.llm_model,
        "duration_sec": e.duration_sec,
    }
