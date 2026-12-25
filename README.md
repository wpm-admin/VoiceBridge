# VoiceBridge

Локальное Windows-приложение для голосовой диктовки, быстрой очистки речи, словаря замен, многоязычного перевода (`RU / EN / IT / FR / DE / JA / ZH`) и генерации субтитров `.srt` / `.ass`.

## Возможности (v0.2.0)

- **Понятные режимы без путаницы:**
  - `Язык речи` (`Auto` / `RU` / `EN` / `IT` / `FR` / `DE` / `JA` / `ZH`);
  - галочка **`Переводить`** (если выключена — текст остаётся на языке произнесённой речи; если включена — выбор целевого языка);
  - галочка **`Очищать речь`** (мгновенная regex-чистка паразитов и заиканий за 0 мс, при универсальной LLM — ещё и редактура).
- **Интерфейс PySide6:**
  - тёмная и светлая тема с живым переключателем `☀` / `☾`, тёплый янтарно-оранжевый акцент и шрифт **Rubik**;
  - двухстрочная верхняя панель (без обрезания вкладок), компактный сворачиваемый блок переводчика, плавающий HUD-оверлей и иконка в трее.
- **Автономное распознавание речи (`sherpa-onnx`):**
  - `Parakeet TDT v3 ONNX` (~641 МБ) — сверхбыстрый CPU-движок для авторежима (`0.54 с` warm на CPU);
  - `Whisper Turbo ONNX` (~989 МБ) — жёсткая фиксация языка речи (`RU/EN/IT/FR/DE/JA/ZH`);
  - также поддерживаются адаптеры `whisper.cpp` (CPU/Vulkan) и legacy `parakeet.dll`.
- **Локальный переводчик (`llama.cpp`):**
  - стандартный `llama-server.exe` (CPU `0 VRAM` по умолчанию или опция **Vulkan GPU**);
  - при выключенной галочке `Переводить` модель перевода (`HY-MT1.5-1.8B`) **не вызывается**;
  - умное владение процессом: подключается к уже работающему локальному серверу и не закрывает его при выходе.
- **Надёжность Windows:**
  - дедупликация микрофонов (`WASAPI > DirectSound > MME > WDM-KS`), распознавание отключённых устройств (`NO_MIC_ERR`), автосброс после 2 сбоев подряд, `local_only` по умолчанию.
- **История, словарь, субтитры:**
  - локальная SQLite (`data/history.db`, только текст), `Custom Dictionary`, пакетная обработка аудио/видео в `.srt` / `.ass` / `.txt`.
- **Задел на v0.3:** тонкий контракт `TTSProvider` для будущего голосового ответа.

## Быстрый старт (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\scripts\download_sherpa_models.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\download_model.ps1
```

Запуск двойным кликом:
- `Start VoiceBridge.bat` (без остающегося окна консоли)
- `start_hidden.vbs` (полностью скрытый запуск)

### Переменные окружения (multi-drive / portable)

- `VOICEBRIDGE_DATA_DIR` — папка настроек, словаря и истории;
- `VOICEBRIDGE_MODELS_DIR` — папка моделей (`ONNX` / `GGUF`);
- `VOICEBRIDGE_TMP_DIR` — папка временных WAV.

### Требования к CPU и настройка потоков

- Для комфортной скорости распознавания на CPU **желательно 4+ логических потока** (на 2-поточных системах безопасно ограничивается реальным числом потоков).
- По умолчанию число потоков `sherpa-onnx` **определяется автоматически** из системы (`auto_asr_threads()` в `voicebridge/asr/sherpa.py`: половина логических потоков, минимум `4`, не больше общего числа потоков ПК).
- Ручное переопределение: параметр `"asr_threads"` в `data/settings.json` (`0` = авто) или `llm_threads` для переводчика.

Для разработчиков доступен [mise.toml](mise.toml) (`mise run setup`, `mise run test`, `mise run run`, `mise run check`). Обычным пользователям `mise` не требуется.

## Размер на диске

| Набор | Что входит | Примерный размер |
|---|---|---|
| **Минимум** *(только диктовка)* | Приложение (`~150 МБ` в сборке) + `Parakeet TDT v3 ONNX` (`641 МБ`) | **`~0.8 ГБ`** |
| **Рекомендуемый** *(диктовка + перевод)* | Приложение + `llama.cpp` (`43 МБ`) + `Parakeet` (`641 МБ`) + `HY-MT1.5-1.8B-Q8_0` (`1.78 ГБ`) | **`~2.6 ГБ`** |
| **Расширенный** *(все языки + умная LLM)* | + `Whisper Turbo ONNX` (`989 МБ`) + `Qwen3-4B-Instruct-2507-Q4_K_M` (`2.33 ГБ`) | **`~4.2–6.0 ГБ`** |

*Примечание:* текущий `.venv` разработчика занимает `~779 МБ` (включая лишние `PySide6-WebEngine`/`Pdf`); для релизной сборки планируется `PySide6-Essentials` (`~100–160 МБ`). `llama.cpp` Vulkan-сборка (`~40–60 МБ`) работает на видеокартах NVIDIA, AMD и Intel без привязки к производителю.

## Тесты

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

## Документация

- [docs/README.md](docs/README.md) — рабочий пайплайн (`идея → план → реализация и тесты → отчёт → git commit`).
- [docs/ARCHITECTURE_TZ.md](docs/ARCHITECTURE_TZ.md) — архитектурное ТЗ.
- [docs/ideas/BACKLOG.md](docs/ideas/BACKLOG.md) — бэклог идей и приоритетов.
- [docs/reports/](docs/reports/) — отчёты о релизах.

## Авторы и благодарности

- **Владелец и автор идеи:** [@wpm-admin](https://github.com/wpm-admin)
- **Соавтор по архитектуре и разработке:** Antigravity (AI-ассистент Google DeepMind)
- **Используемые открытые движки и модели:**
  - [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0) — распознавание речи (`Parakeet TDT v3`, `Whisper Turbo`);
  - [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT) — локальный запуск моделей перевода (`HY-MT1.5-1.8B`, `Qwen3-4B-Instruct-2507`).
