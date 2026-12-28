# AGENTS.md — инструкция для AI-агентов (установка и разработка VoiceBridge)

Этот файл предназначен для любого AI-агента (Claude, Gemini, Codex и др.), которому пользователь дал ссылку на репозиторий `https://github.com/wpm-admin/VoiceBridge`.

> Если в корне проекта существует локальный файл `AGENTS.local.md` (он в `.gitignore`), прочитай его тоже — там личные настройки конкретной машины владельца.

---

## 1. Что такое VoiceBridge

Локальное Windows-приложение (**Python 3.13 + PySide6**) для:
- голосовой диктовки с авто-вставкой в активное окно;
- мгновенной очистки слов-паразитов (0 мс regex);
- словаря замен и истории (локальная SQLite);
- многоязычного перевода (`RU / EN / UK / BE / IT / FR / DE / JA / ZH`) через локальный `llama.cpp` (CPU или Vulkan GPU);
- генерации субтитров `.srt` / `.ass`.

**Движки:**
- **ASR (умный автоподбор по языку речи, CPU, выгрузка неиспользуемой модели из RAM):**
  - `GigaAM v4 e2e int8` (`onnx-asr`, `~241 МБ`) — для `ru/en` (билингвальная, с пунктуацией и регистром; опционально приоритет для `auto`);
  - `Parakeet TDT v3 int8` (`sherpa-onnx`, `~641 МБ`) — `auto` по умолчанию, `uk` и европейские языки (`it/fr/de/...`);
  - `Whisper Turbo ONNX` (`sherpa-onnx`, `~989 МБ`) — для `be/ja/zh` (или явного выбора).
  - *Примечание:* готовых Windows-wheel `sherpa-onnx` с Vulkan/DirectML нет — только CPU (~20 МБ) или тяжёлая CUDA.
- **Переводчик (`ggml-org/llama.cpp`):**
  - `llama-server.exe` — CPU (`0 VRAM` по умолчанию) или универсальный **Vulkan** (работает на NVIDIA, AMD и Intel);
  - модель по умолчанию: `HY-MT1.5-1.8B-Q8_0.gguf` (`~1.78 ГБ`);
  - альтернатива для сравнения: `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` (`~2.33 ГБ`).

---

## 2. Пошаговая установка для нового пользователя

Если пользователь попросил **«установи / настрой VoiceBridge»**, действуй по этому чек-листу.

### Шаг 0. Сначала проверь систему и спроси профиль установки

Проверь (только read-only командами PowerShell):
- ОС (Windows 10/11) и наличие **Python 3.11–3.13** (`py -0` или `python --version`);
- число логических потоков CPU (`[Environment]::ProcessorCount`) — для комфортного CPU ASR желательно **4+** потока;
- свободное место на диске;
- есть ли дискретная или встроенная GPU с поддержкой Vulkan (если пользователь хочет быстрый перевод).

**Перед скачиванием гигабайтов моделей и установкой пакетов спроси подтверждение пользователя** и предложи один из профилей:

| Профиль | Что скачивается | Примерный размер |
|---|---|---|
| **Минимум** (только диктовка и очистка) | `.venv` + `Parakeet TDT v3 ONNX` | `~0.8–1.4 ГБ` (зависит от `.venv`) |
| **Рекомендуемый** (диктовка + перевод) | + `llama.cpp` (CPU или Vulkan) + `HY-MT1.5-1.8B-Q8_0.gguf` | `~2.6 ГБ` |
| **Расширенный** (все языки `JA/ZH` + универсальная LLM) | + `Whisper Turbo ONNX` + `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` | `~4.2–6.0 ГБ` |

### Шаг 1. Клонирование и виртуальное окружение (PowerShell)

> В Windows PowerShell 5.1 **не используй** `&&` / `||` — используй `;` и проверку `$LASTEXITCODE`.

```powershell
git clone https://github.com/wpm-admin/VoiceBridge.git
cd VoiceBridge
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Если нужны отдельные папки (portable / другой диск), задай переменные окружения:
- `VOICEBRIDGE_DATA_DIR` — настройки, словарь, история, логи;
- `VOICEBRIDGE_MODELS_DIR` — модели `ONNX` / `GGUF`;
- `VOICEBRIDGE_TMP_DIR` — временные WAV.

### Шаг 2. Загрузка ASR-моделей (`onnx-asr` и `sherpa-onnx`)

```powershell
# GigaAM v4 e2e int8 (~241 МБ — лучшее качество для RU + EN):
powershell -ExecutionPolicy Bypass -File .\scripts\download_gigaam_model.ps1

# Обе модели sherpa-onnx (Parakeet для Auto/UK/EU + Whisper Turbo для BE/JA/ZH):
powershell -ExecutionPolicy Bypass -File .\scripts\download_sherpa_models.ps1

# Только Parakeet (быстрый минимум для Auto / UK / EN / IT / FR / DE):
powershell -ExecutionPolicy Bypass -File .\scripts\download_sherpa_models.ps1 -IncludeWhisper:$false
```

При распаковке любых `.tar.*` архивов всегда используй Python `tarfile.extractall(..., filter='data')` (на Windows `tar.exe -xjf` может падать без `bzip2`, а `filter='data'` защищает от Tar Slip).

### Шаг 3. Опционально: переводчик (`llama.cpp` + `HY-MT1.5-1.8B`)

Нужен, только если пользователь выбрал профиль с переводом:

1. Скачай официальный Windows-релиз `ggml-org/llama.cpp`:
   - `llama-*-bin-win-cpu-x64.zip` → распакуй в `bin\llama-cpu\`;
   - `llama-*-bin-win-vulkan-x64.zip` → распакуй в `bin\llama-vulkan\` (универсально для NVIDIA / AMD / Intel).
2. Скачай модель перевода (**обязательно передай `-OutFile`**, чтобы сохранить её в папку проекта):
   ```powershell
   $RepoRoot = (Get-Location).Path
   powershell -ExecutionPolicy Bypass -File .\scripts\download_model.ps1 -OutFile (Join-Path $RepoRoot "models\HY-MT1.5-1.8B-Q8_0.gguf")
   ```
3. Проверь/создай `data\settings.json` (образец всех ключей: `docs/settings.example.json`; если файла ещё нет — запусти приложение один раз или пропиши пути):
   - `"asr_provider": "auto"` *(умный выбор: `RU/EN → GigaAM v4`, `UK/EU → Parakeet`, `BE/JA/ZH → Whisper`)*
   - `"asr_auto_default": "parakeet"` *(или `"gigaam"`, если приоритет — `RU + EN`)*
   - `"asr_threads": 0` *(авто: половина логических потоков, минимум 4, не больше числа потоков ПК)*
   - `"gigaam_model_dir"` → путь к `models\gigaam-v4-e2e-rnnt` *(если скачана)*
   - `"sherpa_parakeet_dir"` → путь к `models\sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8`
   - `"sherpa_whisper_dir"` → путь к `models\sherpa-onnx-whisper-turbo` *(если скачана)*
   - `"llama_server_exe"` → `bin\llama-cpu\llama-server.exe`
   - `"llama_vulkan_exe"` → `bin\llama-vulkan\llama-server.exe`
   - `"llm_model_path"` → `models\HY-MT1.5-1.8B-Q8_0.gguf`
   - `"mpv_path": ""` *(пусто = автопоиск `mpv` / `ffmpeg` в `PATH`)*
   - `"local_only": true`

### Шаг 4. Проверка и запуск

```powershell
# Тесты (без загрязнения рабочего лога):
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

Запуск для пользователя:
- `Start VoiceBridge.bat` — двойной клик без остающегося окна консоли;
- `start_hidden.vbs` — полностью скрытый запуск;
- `.\run.ps1` — запуск из PowerShell (удобно при отладке).

Хоткей по умолчанию: `<alt>+<win>` (edge-triggered, без `suppress`).

---

## 3. Безопасность и приватность

- **Не меняй** системные настройки Windows (`ExecutionPolicy`, `PATH`, реестр, автозагрузку) и не устанавливай глобальные пакеты без явного согласия пользователя.
- **Не читай и не выводи** `.env`, `.env.*`, ключи, токены, приватные конфиги и дампы БД.
- **Не коммить** `data/`, `models/`, `bin/`, `.venv/`, `*.gguf`, `*.onnx`, `*.wav`, `*.log`, `history.db`, `AGENTS.local.md`.
- **`data/voicebridge.log`** содержит **только метаданные** (длительность, тайминги, ошибки) — без текста диктовки.
- **`local_only = True`** по умолчанию: блокирует бинд `0.0.0.0`/`::` и нелокальные API-адреса.

---

## 4. Правила для разработки и контрибуции

- **Приоритет:** сначала **баги** (`fix/...`), потом **фичи** (`feat/...`).
- **Ветки и коммиты:** каждую задачу делай в отдельной ветке (`fix/...`, `feat/...`, `chore/...`, `test/...`), проверяй тестами перед слиянием; **все сообщения коммитов Git пиши строго на английском** (Conventional Commits, например `fix(app): ...`, `feat(asr): ...`).
- **Документация:**
  - `docs/README.md`, `docs/ARCHITECTURE_TZ.md` — архитектура;
  - `docs/ideas/BACKLOG.md` — сырые идеи;
  - `plans/README.md` — короткие планы ближайших задач (анти-разрастание: удалять план после merge в `main`).
- **Известные технические особенности (не ломать):**
  - `HY-MT1.5-1.8B` — **только MT-модель**: не отправляй в неё чистую очистку без перевода (работает 0 мс `RegexCleanupProcessor`); для перевода используй родной `user`-шаблон `HY-MT1.5`.
  - `sherpa-onnx` 2.0.4: методы переименованы (`from_transducer`, `decode_stream`) — в `voicebridge/asr/sherpa.py` есть fallback.
  - Авто-вставка (`voicebridge/clipboard.py`) использует Win32 `keybd_event` (`VK_CONTROL` + `VK_V`), чтобы работать на нелатинских раскладках (например, RU).
  - В функциональных тестах передавай `timing_log=False`, чтобы не засорять `data/voicebridge.log`.
  - `live_preview.py` ограничен `max_total_sec = 12.0` и сохраняет готовый результат при `Stop` посреди декодирования; учитывай `self._lock` в `sherpa-onnx`.
  - `llm_server.py`: если `http://127.0.0.1:18080/v1/models` уже отвечает — подключаемся и **не гасим** чужой процесс при выходе; при снятой галочке «Переводить» собственный `llama-server` автоматически выключается.
- **UX-инварианты:** рыжая улыбающаяся иконка + `SetCurrentProcessExplicitAppUserModelID`, встроенный шрифт `Onest` (`voicebridge/assets/fonts/`), цветовая схема по умолчанию `VoiceBridge Orange` (+ `Aurora Ink` / `Nordic Fjord`) в Dark/Light с DWM-заголовком, адаптивная навигация (`auto/top/left/right`) без обрезки вкладок, нативный `ToggleSwitch` для «Перевод» и «Очистка», спокойная оранжевая подсветка записи (без красных рамок/текста), сворачиваемая панель переводчика, single-instance через `QLocalServer` (`UserAccessOption`), отключённое колесо мыши на полях «Настроек».
