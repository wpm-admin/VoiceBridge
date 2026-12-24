from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import TMP_DIR, AppSettings, DictionaryRule, Preset
from .dictionary import dictionary_prompt_hint

THINK_RE = re.compile(r"<think>.*?</think>", flags=re.S | re.I)


@dataclass
class ServerStatus:
    state: str  # "stopped" | "starting" | "ready_external" | "ready_owned" | "error"
    base_url: str
    active_model: str = ""
    we_started: bool = False
    pid: int | None = None
    message: str = ""


class LLMServerManager:
    """Manages connection & owned lifecycle of ik_llama.cpp llama-server (CPU-only, 0 VRAM).

    - If a server is already responding on base_url when we check/start:
      we attach to it, set `we_started = False`, and NEVER stop it on exit.
    - If no server is responding and auto-start is enabled:
      we spawn our own llama-server.exe with the configured small GGUF model,
      track its PID, set `we_started = True`, and terminate ONLY our PID on full exit.
    """

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._we_started = False
        self._active_model = ""
        self._state = "stopped"
        self._message = "Сервер не проверен"

    def update_settings(self, settings: AppSettings) -> None:
        with self._lock:
            self.settings = settings

    @property
    def we_started(self) -> bool:
        with self._lock:
            return self._we_started

    def get_status(self) -> ServerStatus:
        with self._lock:
            return ServerStatus(
                state=self._state,
                base_url=self.settings.llm_base_url,
                active_model=self._active_model,
                we_started=self._we_started,
                pid=self._proc.pid if self._proc and self._proc.poll() is None else None,
                message=self._message,
            )

    def probe(self, timeout: float = 2.0) -> tuple[bool, str]:
        """Check if an OpenAI-compatible server is already alive at llm_base_url."""
        url = f"{self.settings.llm_base_url}/models"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    models = data.get("data") or []
                    model_id = str(models[0].get("id", "")) if models else "loaded"
                    return True, model_id
        except Exception:
            pass
        return False, ""

    def refresh_status(self) -> ServerStatus:
        alive, model_id = self.probe(timeout=1.5)
        with self._lock:
            if alive:
                self._active_model = model_id
                if self._we_started and self._proc and self._proc.poll() is None:
                    self._state = "ready_owned"
                    self._message = f"Запущен VoiceBridge (PID {self._proc.pid})"
                else:
                    self._we_started = False
                    self._proc = None
                    self._state = "ready_external"
                    self._message = "Подключён к уже работающему серверу (не закроем при выходе)"
            else:
                if self._proc and self._proc.poll() is None:
                    self._state = "starting"
                    self._message = f"Загружается модель… (PID {self._proc.pid})"
                else:
                    self._proc = None
                    self._we_started = False
                    self._active_model = ""
                    self._state = "stopped"
                    self._message = "Сервер остановлен"
            return ServerStatus(
                state=self._state,
                base_url=self.settings.llm_base_url,
                active_model=self._active_model,
                we_started=self._we_started,
                pid=self._proc.pid if self._proc and self._proc.poll() is None else None,
                message=self._message,
            )

    def ensure_started(
        self,
        on_status: Callable[[ServerStatus], None] | None = None,
    ) -> ServerStatus:
        """Probe first; spawn owned CPU-only llama-server only if nothing is listening."""
        alive, model_id = self.probe(timeout=2.0)
        if alive:
            with self._lock:
                self._active_model = model_id
                if not (self._we_started and self._proc and self._proc.poll() is None):
                    self._we_started = False
                    self._proc = None
                    self._state = "ready_external"
                    self._message = "Внешний сервер уже запущен — работаем с ним"
                else:
                    self._state = "ready_owned"
                    self._message = f"Запущен VoiceBridge (PID {self._proc.pid})"
            st = self.get_status()
            if on_status:
                on_status(st)
            return st

        exe = Path(self.settings.llama_server_exe)
        model = Path(self.settings.llm_model_path)
        if not exe.exists():
            return self._set_error(f"Не найден llama-server.exe: {exe}", on_status)
        if not model.exists():
            return self._set_error(f"Не найдена модель GGUF: {model}", on_status)

        TMP_DIR.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["CUDA_VISIBLE_DEVICES"] = "-1"
        env["GGML_CUDA_NO_PINNED"] = "1"
        env["TEMP"] = str(TMP_DIR)
        env["TMP"] = str(TMP_DIR)

        cmd = [
            str(exe),
            "-m",
            str(model),
            "--alias",
            model.stem,
            "-ngl",
            "0",
            "-t",
            str(self.settings.llm_threads),
            "-tb",
            str(self.settings.llm_threads),
            "-c",
            str(self.settings.llm_context),
            "-fa",
            "auto",
            "--jinja",
            "--host",
            self.settings.llm_host,
            "--port",
            str(self.settings.llm_port),
            "--no-webui",
        ]

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with self._lock:
            self._state = "starting"
            self._we_started = True
            self._message = f"Запускаю {model.name} в RAM (0 VRAM)…"
        if on_status:
            on_status(self.get_status())

        try:
            proc = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
                text=True,
            )
        except Exception as exc:
            return self._set_error(f"Не удалось запустить llama-server: {exc}", on_status)

        with self._lock:
            self._proc = proc
            self._we_started = True

        deadline = time.time() + max(10, int(self.settings.llm_startup_timeout_sec))
        while time.time() < deadline:
            if proc.poll() is not None:
                return self._set_error(
                    f"llama-server завершился при старте (код {proc.returncode})", on_status
                )
            ok, mid = self.probe(timeout=1.5)
            if ok:
                with self._lock:
                    self._active_model = mid or model.stem
                    self._state = "ready_owned"
                    self._message = f"Готово (PID {proc.pid}, 0 VRAM)"
                st = self.get_status()
                if on_status:
                    on_status(st)
                return st
            time.sleep(0.5)

        return self._set_error("Таймаут ожидания запуска llama-server", on_status)

    def shutdown_if_owned(self) -> bool:
        """Stop llama-server ONLY if this app instance spawned it. Returns True if stopped."""
        with self._lock:
            proc = self._proc
            owned = self._we_started
            self._proc = None
            self._we_started = False
            self._state = "stopped"
            self._active_model = ""
            self._message = "Сервер остановлен" if owned else "Отключено (внешний сервер оставлен)"

        if not owned or proc is None or proc.poll() is not None:
            return False

        try:
            proc.terminate()
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception:
                pass
        except Exception:
            pass
        return True

    def _set_error(
        self,
        msg: str,
        on_status: Callable[[ServerStatus], None] | None,
    ) -> ServerStatus:
        with self._lock:
            self._state = "error"
            self._message = msg
            self._we_started = False
            self._proc = None
        st = self.get_status()
        if on_status:
            on_status(st)
        return st

    def chat_complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.15,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str:
        url = f"{self.settings.llm_base_url}/chat/completions"
        model_id = self._active_model or Path(self.settings.llm_model_path).stem
        body: dict = {
            "model": model_id,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        raw = self._post_json(url, body)
        choices = raw.get("choices") or []
        if not choices:
            raise RuntimeError("Пустой ответ от LLM-сервера")
        content = str(choices[0].get("message", {}).get("content", "")).strip()
        content = THINK_RE.sub("", content).strip()
        if content.startswith('"') and content.endswith('"') and len(content) >= 2:
            if content.count('"') == 2:
                content = content[1:-1].strip()
        return content

    def _post_json(self, url: str, body: dict) -> dict:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                req, timeout=self.settings.llm_request_timeout_sec
            ) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:300]
            raise RuntimeError(f"HTTP {exc.code} от LLM-сервера: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Нет связи с LLM-сервером ({url}): {exc.reason}") from exc

    def process_text(
        self,
        text: str,
        preset: Preset,
        rules: list[DictionaryRule],
    ) -> str:
        """Run cleanup/translation via the active LLM server. Handles Gemma-style templates."""
        clean_input = text.strip()
        if not clean_input:
            return ""
        if not preset.use_llm or not preset.system_prompt.strip():
            return clean_input

        sys_prompt = preset.system_prompt.strip()
        hint = dictionary_prompt_hint(rules) if preset.use_dictionary else ""
        if hint:
            sys_prompt = f"{sys_prompt}\n\n{hint}"

        messages = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": clean_input},
        ]
        try:
            return self.chat_complete(
                messages,
                temperature=preset.temperature,
                max_tokens=max(256, min(2048, len(clean_input) * 3)),
            )
        except RuntimeError as exc:
            # Gemma/TranslateGemma templates occasionally reject the "system" role.
            if "system" in str(exc).lower() or "400" in str(exc) or "500" in str(exc):
                merged = [
                    {
                        "role": "user",
                        "content": f"{sys_prompt}\n\nText:\n{clean_input}",
                    }
                ]
                return self.chat_complete(
                    merged,
                    temperature=preset.temperature,
                    max_tokens=max(256, min(2048, len(clean_input) * 3)),
                )
            raise

    def translate_cue_batch(
        self,
        cues: list[tuple[str, str, str]],
        preset: Preset,
        rules: list[DictionaryRule],
        prev_context: list[str] | None = None,
        max_retries: int = 2,
    ) -> dict[str, str]:
        """Translate a chunk of SRT cues preserving 1:1 IDs."""
        expected_ids = [idx for idx, _, _ in cues]
        payload_obj: dict = {"cues": {idx: txt for idx, _, txt in cues}}
        if prev_context:
            payload_obj["prev_context"] = prev_context[-3:]

        sys_prompt = preset.system_prompt.strip()
        hint = dictionary_prompt_hint(rules) if preset.use_dictionary else ""
        if hint:
            sys_prompt = f"{sys_prompt}\n\n{hint}"

        user_content = json.dumps(payload_obj, ensure_ascii=False)
        last_err: Exception | None = None

        for _ in range(max_retries):
            try:
                content = self.chat_complete(
                    [
                        {"role": "user", "content": f"{sys_prompt}\n\n{user_content}"},
                    ],
                    temperature=preset.temperature,
                    max_tokens=max(512, min(4096, len(user_content) * 2)),
                    json_mode=True,
                )
                content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S).strip()
                parsed = json.loads(content)
                if isinstance(parsed, dict) and isinstance(parsed.get("cues"), dict):
                    parsed = parsed["cues"]
                if not isinstance(parsed, dict):
                    raise ValueError(f"Ожидался JSON-объект, получено: {type(parsed).__name__}")
                out = {str(k).strip(): str(v).strip() for k, v in parsed.items()}
                missing = [cid for cid in expected_ids if not out.get(cid)]
                if not missing:
                    return {cid: out[cid] for cid in expected_ids}
                last_err = ValueError(f"Пропущены ключи: {missing[:5]}")
            except Exception as exc:
                last_err = exc

        # Fallback: translate cues one-by-one so subtitle timing never breaks.
        fallback_prompt = (
            f"Translate this subtitle line from {preset.source_lang} to {preset.target_lang}. "
            "Keep it concise and natural. Return ONLY the translated line."
        )
        if hint:
            fallback_prompt = f"{fallback_prompt}\n\n{hint}"

        result: dict[str, str] = {}
        for cid, _, txt in cues:
            try:
                tr = self.chat_complete(
                    [{"role": "user", "content": f"{fallback_prompt}\n\n{txt}"}],
                    temperature=preset.temperature,
                    max_tokens=256,
                )
                result[cid] = tr or txt
            except Exception:
                if last_err:
                    result[cid] = txt
                else:
                    result[cid] = txt
        return result
