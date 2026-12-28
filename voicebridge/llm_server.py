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

from .config import DATA_DIR, TMP_DIR, AppSettings, DictionaryRule, ModeConfig, Preset
from .dictionary import dictionary_prompt_hint
from .logging_utils import append_log_line
from .net_guard import assert_url_allowed, is_local_host
from .text_cleanup import clean_fillers
from .text_processor import build_hymt_messages, detect_model_kind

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
    """Manages connection & owned lifecycle of llama-server (CPU 0 VRAM or Vulkan GPU).

    - Probes /v1/models (and treats HTTP 503 as "model is still loading", not an error).
    - If a server is already running when we check/start: attaches (`we_started=False`)
      and NEVER stops it on exit.
    - If no server is running: spawns our own llama-server.exe, tracks its PID,
      and terminates ONLY our PID on full exit.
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

    def _has_vulkan_runtime(self, exe: Path) -> bool:
        if not exe.exists():
            return False
        if "llama-cpu" in str(exe).lower():
            return False
        return (exe.parent / "ggml-vulkan.dll").exists() or "vulkan" in str(exe).lower()

    def resolve_server_exe(self) -> Path:
        """Pick the Vulkan llama-server.exe when GPU mode is enabled and available, else CPU."""
        cpu_exe = Path(self.settings.llama_server_exe)
        if (self.settings.llm_backend or "cpu").strip().lower() == "vulkan":
            vk_exe = Path(self.settings.llama_vulkan_exe) if self.settings.llama_vulkan_exe else Path()
            if vk_exe and self._has_vulkan_runtime(vk_exe):
                return vk_exe
            if self._has_vulkan_runtime(cpu_exe):
                return cpu_exe
        return cpu_exe

    def effective_backend(self) -> str:
        """Return the REAL backend ('vulkan' or 'cpu') based on the resolved executable."""
        if (self.settings.llm_backend or "cpu").strip().lower() != "vulkan":
            return "cpu"
        exe = self.resolve_server_exe()
        return "vulkan" if self._has_vulkan_runtime(exe) else "cpu"

    def backend_label(self) -> str:
        """Honest human-readable label for the actual resolved LLM server binary and backend."""
        exe = self.resolve_server_exe()
        exe_name = exe.name.lower()
        engine = "ik_llama.cpp" if "ik_llama" in exe_name else "llama.cpp"
        want_vk = (self.settings.llm_backend or "cpu").strip().lower() == "vulkan"
        if self.effective_backend() == "vulkan":
            return f"{engine} · Vulkan / GPU"
        if want_vk:
            return f"{engine} · CPU (нет Vulkan-сборки)"
        return f"{engine} · CPU / 0 VRAM"

    def build_launch_spec(self, exe: Path, model: Path) -> tuple[list[str], dict[str, str]]:
        """Build command line and environment variables for CPU or Vulkan launch."""
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        want_vk = (self.settings.llm_backend or "cpu").strip().lower() == "vulkan"
        use_vk = want_vk and (
            self._has_vulkan_runtime(exe)
            or (not exe.exists() and "llama-cpu" not in str(exe).lower())
        )
        if use_vk:
            env.pop("CUDA_VISIBLE_DEVICES", None)
            ngl = "99"
        else:
            env["CUDA_VISIBLE_DEVICES"] = "-1"
            env["GGML_CUDA_NO_PINNED"] = "1"
            ngl = "0"
        env["TEMP"] = str(TMP_DIR)
        env["TMP"] = str(TMP_DIR)

        bind_host = (self.settings.llm_host or "127.0.0.1").strip()
        if self.settings.local_only and (
            bind_host in ("0.0.0.0", "::", "") or not is_local_host(bind_host)
        ):
            raise ValueError(
                f"Запуск llama-server на «{bind_host}» заблокирован режимом local_only. "
                "Используйте 127.0.0.1 или localhost."
            )

        cmd = [
            str(exe),
            "-m",
            str(model),
            "--alias",
            model.stem,
            "-ngl",
            ngl,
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
            bind_host,
            "--port",
            str(self.settings.llm_port),
            "--no-webui",
        ]
        return cmd, env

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

    def probe_detailed(self, timeout: float = 2.0) -> tuple[str, str]:
        """Return (probe_state, model_id) where probe_state is 'ready' | 'loading' | 'down'."""
        base_url = self.settings.llm_base_url
        assert_url_allowed(base_url, local_only=self.settings.local_only)
        url = f"{base_url}/models"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    models = data.get("data") or []
                    model_id = str(models[0].get("id", "")) if models else "loaded"
                    return "ready", model_id
        except urllib.error.HTTPError as exc:
            # llama.cpp returns HTTP 503 while weights are still loading into RAM/VRAM.
            if exc.code == 503:
                return "loading", ""
        except Exception:
            pass
        return "down", ""

    def probe(self, timeout: float = 2.0) -> tuple[bool, str]:
        """Check if an OpenAI-compatible server is ready at llm_base_url."""
        state, model_id = self.probe_detailed(timeout=timeout)
        return (state == "ready"), model_id

    def refresh_status(self) -> ServerStatus:
        try:
            probe_state, model_id = self.probe_detailed(timeout=1.5)
        except Exception:
            # Keep backward compatibility with tests that patch `probe()`
            ok, model_id = self.probe(timeout=1.5)
            probe_state = "ready" if ok else "down"

        with self._lock:
            if probe_state == "ready":
                self._active_model = model_id
                if self._we_started and self._proc and self._proc.poll() is None:
                    self._state = "ready_owned"
                    self._message = f"Запущен VoiceBridge (PID {self._proc.pid})"
                else:
                    self._we_started = False
                    self._proc = None
                    self._state = "ready_external"
                    self._message = "Подключён к уже работающему серверу (не закроем при выходе)"
            elif probe_state == "loading":
                self._state = "starting"
                if self._proc and self._proc.poll() is None:
                    self._message = f"Модель ещё загружается… (PID {self._proc.pid})"
                else:
                    self._message = "Внешний сервер отвечает HTTP 503: модель ещё загружается…"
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
        """Probe first; spawn owned llama-server only if nothing is listening."""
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

        exe = self.resolve_server_exe()
        model = Path(self.settings.llm_model_path)
        if not exe.exists():
            return self._set_error(f"Не найден llama-server.exe: {exe}", on_status)
        if not model.exists():
            return self._set_error(f"Не найдена модель GGUF: {model}", on_status)

        try:
            cmd, env = self.build_launch_spec(exe, model)
        except ValueError as exc:
            append_log_line(f"llm_error | blocked bind: {exc}")
            return self._set_error(str(exc), on_status)

        backend_hint = "Vulkan GPU" if self.effective_backend() == "vulkan" else "RAM (0 VRAM)"
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with self._lock:
            self._state = "starting"
            self._we_started = True
            self._message = f"Запускаю {model.name} ({backend_hint})…"
        if on_status:
            on_status(self.get_status())

        err_log_path = DATA_DIR / "llama-server.err.log"
        err_fh = None
        try:
            err_log_path.parent.mkdir(parents=True, exist_ok=True)
            err_fh = err_log_path.open("w", encoding="utf-8", errors="replace")
            proc = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=err_fh,
                creationflags=creation_flags,
                text=True,
            )
            err_fh.close()
            err_fh = None
        except Exception as exc:
            if err_fh is not None:
                err_fh.close()
            append_log_line(f"llm_error | spawn failed ({backend_hint}): {exc}")
            return self._set_error(f"Не удалось запустить llama-server: {exc}", on_status)

        with self._lock:
            self._proc = proc
            self._we_started = True
        append_log_line(f"llm_start | backend={self.effective_backend()} | exe={exe.name} | model={model.name} | pid={proc.pid}")

        deadline = time.time() + max(10, int(self.settings.llm_startup_timeout_sec))
        while time.time() < deadline:
            if proc.poll() is not None:
                tail = ""
                try:
                    if err_log_path.exists():
                        raw_tail = err_log_path.read_text(encoding="utf-8", errors="ignore").strip()
                        tail = raw_tail.splitlines()[-1][:240] if raw_tail else ""
                except OSError:
                    pass
                detail = f" ({tail})" if tail else ""
                append_log_line(f"llm_error | exit={proc.returncode} | backend={self.effective_backend()}{detail}")
                return self._set_error(
                    f"llama-server завершился при старте (код {proc.returncode}){detail}", on_status
                )
            ok, mid = self.probe(timeout=1.5)
            if ok:
                with self._lock:
                    self._active_model = mid or model.stem
                    self._state = "ready_owned"
                    self._message = f"Готово (PID {proc.pid}, {backend_hint})"
                st = self.get_status()
                append_log_line(f"llm_ready | backend={self.effective_backend()} | model={st.active_model} | pid={proc.pid}")
                if on_status:
                    on_status(st)
                return st
            time.sleep(0.5)

        append_log_line(f"llm_error | timeout | backend={self.effective_backend()}")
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
        assert_url_allowed(url, local_only=self.settings.local_only)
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
        """Run cleanup/translation via the active LLM server (safe for MT-only models)."""
        clean_input = (
            clean_fillers(
                text,
                language=preset.source_lang,
                level=getattr(self.settings, "cleanup_level", "standard"),
                custom_fillers=getattr(self.settings, "cleanup_custom_words", ""),
            )
            if preset.use_llm
            else text.strip()
        )
        if not clean_input:
            return ""
        if not preset.use_llm:
            return clean_input

        model_hint = self._active_model or self.settings.llm_model_path
        kind = detect_model_kind(model_hint, override=self.settings.llm_model_kind)
        is_same_lang = preset.target_lang in ("", "same") or preset.target_lang == preset.source_lang
        hint = dictionary_prompt_hint(rules) if preset.use_dictionary else ""

        if kind == "mt":
            # Safeguard: never send same-language cleanup prompts into HY-MT1.5!
            if is_same_lang:
                return clean_input
            messages = build_hymt_messages(
                clean_input,
                preset.target_lang,
                source_lang=preset.source_lang,
                glossary_hint=hint,
            )
            return self.chat_complete(
                messages,
                temperature=preset.temperature,
                max_tokens=max(256, min(2048, len(clean_input) * 3)),
            )

        sys_prompt = preset.system_prompt.strip()
        if not sys_prompt:
            mode = ModeConfig(
                source_lang=preset.source_lang,
                translate_enabled=not is_same_lang,
                target_lang="en" if is_same_lang else preset.target_lang,
                cleanup_enabled=True,
                temperature=preset.temperature,
                use_dictionary=preset.use_dictionary,
            )
            from .text_processor import build_instruct_messages

            messages = build_instruct_messages(clean_input, mode, glossary_hint=hint)
        else:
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
            except Exception:
                continue

        # Fallback: translate cues one-by-one so subtitle timing never breaks.
        result: dict[str, str] = {}
        for cid, _, txt in cues:
            try:
                msgs = build_hymt_messages(
                    txt,
                    preset.target_lang,
                    source_lang=preset.source_lang,
                    glossary_hint=hint,
                )
                tr = self.chat_complete(
                    msgs,
                    temperature=preset.temperature,
                    max_tokens=256,
                )
                result[cid] = tr or txt
            except Exception:
                result[cid] = txt
        return result
