# VoiceBridge

**English** | [Русский](README.ru.md)

Local, privacy-first Windows desktop app for voice dictation with auto-paste, instant speech cleanup, custom replacement dictionary, multilingual offline translation (`EN / RU / UK / BE / IT / FR / DE / JA / ZH`), and `.srt` / `.ass` subtitle generation.

## Features

- **Clear, predictable dictation modes:**
  - `Speech language` (`Auto` / `EN` / `RU` / `UK` / `BE` / `IT` / `FR` / `DE` / `JA` / `ZH`);
  - **`Translate`** toggle (when off, output stays in the spoken language; when on, translates to the selected target language);
  - **`Clean speech`** toggle (instant 0 ms regex filler/stutter removal; optional LLM editing when using an instruct model).
- **Modern PySide6 UI:**
  - Dark and Light themes with a live `☀` / `☾` toggle, warm amber accent, and the bundled **Onest** font;
  - Clean two-row header, collapsible translator panel, floating HUD overlay with live VAD-chunked preview, and system tray icon.
- **Smart per-language offline ASR routing:**
  - Download only the models for the languages you actually use. VoiceBridge picks the best local model for the selected speech language and unloads inactive models from RAM:
    - **RU + EN dictation only:** download just `GigaAM v4` (`~241 MB`). When it is the only ASR model installed, `Auto` uses it automatically.
    - **Other European languages (`UK` / `IT` / `FR` / `DE` / ...):** download `Parakeet TDT v3` (`~641 MB`, 25 EU languages).
    - **`BE` / `JA` / `ZH`:** download `Whisper Turbo` (`~989 MB`).
  - Default routing (any engine can still be pinned manually in Settings):

| Speech language / task | Default local model | Size |
|---|---|---|
| **`Auto` (default) / `UK` / `IT` / `FR` / `DE`** | `Parakeet TDT v3 ONNX` (`sherpa-onnx`, CPU, 25 EU langs) | `~641 MB` |
| **`RU` / `EN`** | `GigaAM v4 e2e int8` (`onnx-asr`, CPU, bilingual RU+EN with punctuation) | `~241 MB` |
| **`BE` / `JA` / `ZH`** | `Whisper Turbo ONNX` (`sherpa-onnx`, CPU) | `~989 MB` |
| **Translation** *(only when Translate is enabled)* | `HY-MT1.5-1.8B-Q8_0` (`llama.cpp`, CPU or Vulkan GPU) | `~1.78 GB` |

  - With both models installed, `Auto` prefers Parakeet; switch the priority to GigaAM in Settings → ASR.
  - Optional `whisper.cpp` (CPU/Vulkan) and legacy `parakeet.dll` adapters are also supported.
- **Local translator (`llama.cpp`):**
  - Standard `llama-server.exe` (CPU `0 VRAM` by default, or universal **Vulkan GPU** for NVIDIA / AMD / Intel);
  - When `Translate` is off, `HY-MT1.5-1.8B` is **never called** and the owned server shuts down automatically;
  - Smart server ownership: connects to an already running local `llama-server` and never kills external instances on exit.
- **Windows reliability & privacy:**
  - Microphone deduplication (`WASAPI > DirectSound > MME > WDM-KS`), unplugged-device detection (`NO_MIC_ERR`), auto-reset after 2 consecutive failures, and `local_only = True` by default (blocks non-local APIs and `0.0.0.0` binds).
- **History, dictionary, subtitles:**
  - Local SQLite history (`data/history.db`, text only), `Custom Dictionary`, and batch audio/video transcription to `.srt` / `.ass` / `.txt`.
- **Dictation extras (opt-in, off by default):**
  - Spoken punctuation: «знак запятая» → `,`, «знак точка» → `.`, plus dashes, quotes, brackets and line breaks (RU/EN; the «знак» prefix guards against false triggers and is configurable, e.g. `sign` for English);
  - Chat text styles: `Chat` drops the final period; `Chat minimal` lowercases the text and removes prose punctuation while keeping URLs, numbers and abbreviations like `т.е.`;
  - Parakeet hotwords: dictionary terms are fed as hotwords (beam search) so names and jargon are recognized more accurately;
  - Insert Last: a tray action re-pastes the last result into the active window, guarded against double-paste while recording.
- **Local Bridge API (opt-in, `127.0.0.1:18090`):**
  - OpenAI-compatible `POST /v1/audio/transcriptions` (WAV), `POST /v1/postprocess`, `GET /v1/history` and dictionary endpoints; browser requests (`Origin`) are rejected, so local agents can transcribe without the cloud.
- **Ready for v0.3:** lightweight `TTSProvider` contract for future voice responses.

## Quick Start (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# Multilingual dictation: Parakeet (Auto / UK / IT / FR / DE) + Whisper (BE / JA / ZH):
powershell -ExecutionPolicy Bypass -File .\scripts\download_sherpa_models.ps1
# RU + EN only? Skip the line above and download just GigaAM (~241 MB) — Auto will use it:
powershell -ExecutionPolicy Bypass -File .\scripts\download_gigaam_model.ps1
# Optional — local translator HY-MT1.5-1.8B (~1.78 GB):
powershell -ExecutionPolicy Bypass -File .\scripts\download_model.ps1
```

Launch with a double-click:
- `Start VoiceBridge.bat` (no lingering console window)
- `start_hidden.vbs` (completely hidden launch)

Default hotkey: `<alt>+<win>`.

### Environment Variables (multi-drive / portable)

- `VOICEBRIDGE_DATA_DIR` — settings, dictionary, history, and logs;
- `VOICEBRIDGE_MODELS_DIR` — `ONNX` / `GGUF` models folder;
- `VOICEBRIDGE_TMP_DIR` — temporary WAV files.

### CPU Requirements & Thread Tuning

- **4+ logical CPU threads** are recommended for fast CPU dictation (2-thread machines are safely clamped to available cores).
- CPU thread count for `sherpa-onnx` and `onnx-asr` is **auto-detected** (`auto_asr_threads()` in `voicebridge/asr/sherpa.py`: half of logical cores, minimum `4`, capped at host thread count).
- Manual override: `"asr_threads"` in `data/settings.json` (`0` = auto) and `llm_threads` for translation.

For developers, [mise.toml](mise.toml) provides `mise run setup`, `mise run test`, `mise run run`, and `mise run check` (not required for end users).

## Disk Footprint

| Profile | Included components | Approx. size |
|---|---|---|
| **Minimal `RU + EN`** *(dictation only)* | App + `GigaAM v4 e2e int8` (`241 MB`) | **`~0.4–0.5 GB`** |
| **Minimal `EN / EU`** *(dictation only)* | App + `Parakeet TDT v3 ONNX` (`641 MB`) | **`~0.8 GB`** |
| **Recommended** *(dictation + translation)* | + `llama.cpp` (`43 MB`) + `HY-MT1.5-1.8B-Q8_0` (`1.78 GB`) | **`~2.3–2.8 GB`** |
| **Full** *(all languages `UK/BE/JA/ZH` + general LLM)* | + `Whisper Turbo ONNX` (`989 MB`) + `Qwen3-4B-Instruct-2507-Q4_K_M` (`2.33 GB`) | **`~4.4–6.2 GB`** |

*Note:* the developer `.venv` is currently larger because it installs full `PySide6`; release builds will target `PySide6-Essentials` (`~100–160 MB`). The Vulkan build of `llama.cpp` (`~40–60 MB`) works across NVIDIA, AMD, and Intel GPUs.

## Tests

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

## Documentation

- [README.ru.md](README.ru.md) — Russian README.
- [docs/README.md](docs/README.md) — workflow pipeline (`idea → plan → code & tests → report → commit`).
- [docs/ARCHITECTURE_TZ.md](docs/ARCHITECTURE_TZ.md) — architecture specification.
- [docs/ideas/BACKLOG.md](docs/ideas/BACKLOG.md) — ideas & priorities backlog.
- [docs/reports/](docs/reports/) — release reports.

## Authors & Credits

- **Owner & creator:** [@wpm-admin](https://github.com/wpm-admin)
- **Architecture & development co-author:** Antigravity (Google DeepMind AI assistant)
- **Development co-author:** Qwen Code (Alibaba Group AI coding agent)
- **Open-source engines & models:**
  - [istupakov/onnx-asr](https://github.com/istupakov/onnx-asr) + [GigaAM v4](https://huggingface.co/istupakov/gigaam-v4-onnx) — fast bilingual (`RU + EN`) ASR with built-in punctuation;
  - [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0) — offline speech recognition (`Parakeet TDT v3`, `Whisper Turbo`);
  - [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT) — local translation inference (`HY-MT1.5-1.8B`, `Qwen3-4B-Instruct-2507`).
