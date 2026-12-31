# VoiceBridge

[English](README.md) | **Русский**

Локальное Windows-приложение для голосовой диктовки, быстрой очистки речи, словаря замен, многоязычного перевода (`RU / EN / UK / BE / IT / FR / DE / JA / ZH`) и генерации субтитров `.srt` / `.ass`.

## Возможности

- **Понятные режимы без путаницы:**
  - `Язык речи` (`Auto` / `RU` / `EN` / `UK` / `BE` / `IT` / `FR` / `DE` / `JA` / `ZH`);
  - галочка **`Переводить`** (если выключена — текст остаётся на языке произнесённой речи; если включена — выбор целевого языка);
  - галочка **`Очищать речь`** (мгновенная regex-чистка паразитов и заиканий за 0 мс, при универсальной LLM — ещё и редактура).
- **Интерфейс PySide6:**
  - тёмная и светлая тема с живым переключателем `☀` / `☾`, тёплый янтарно-оранжевый акцент и шрифт **Rubik**;
  - двухстрочная верхняя панель (без обрезания вкладок), компактный сворачиваемый блок переводчика, плавающий HUD-оверлей и иконка в трее.
- **Умный автоподбор локальной ASR-модели под язык речи:**
  - VoiceBridge автоматически выбирает оптимальную офлайн-модель под выбранный язык и выгружает неиспользуемые из RAM — достаточно скачать только нужные вам языки (при желании любой движок можно зафиксировать вручную в Настройках):

| Язык речи / задача | Модель по умолчанию | Размер |
|---|---|---|
| **`Auto` (дефолт) / `UK` / `IT` / `FR` / `DE`** | `Parakeet TDT v3 ONNX` (`sherpa-onnx`, CPU) | `~641 МБ` |
| **`RU` / `EN`** *(и опционально приоритет `Auto`)* | `GigaAM v4 e2e int8` (`onnx-asr`, CPU, RU+EN с пунктуацией) | `~241 МБ` |
| **`BE` / `JA` / `ZH`** *(фикс. язык)* | `Whisper Turbo ONNX` (`sherpa-onnx`, CPU) | `~989 МБ` |
| **Перевод** *(только при галочке «Переводить»)* | `HY-MT1.5-1.8B-Q8_0` (`llama.cpp`, CPU / Vulkan GPU) | `~1.78 ГБ` |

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
# Европейские языки + Auto / UK / BE / JA / ZH (Parakeet + Whisper):
powershell -ExecutionPolicy Bypass -File .\scripts\download_sherpa_models.ps1
# Лучшее качество для RU + EN (~241 МБ):
powershell -ExecutionPolicy Bypass -File .\scripts\download_gigaam_model.ps1
# Опционально — локальный переводчик HY-MT1.5-1.8B:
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
- По умолчанию число потоков `sherpa-onnx` и `onnx-asr` **определяется автоматически** из системы (`auto_asr_threads()` в `voicebridge/asr/sherpa.py`: половина логических потоков, минимум `4`, не больше общего числа потоков ПК).
- Ручное переопределение: параметр `"asr_threads"` в `data/settings.json` (`0` = авто) или `llm_threads` для переводчика.

Для разработчиков доступен [mise.toml](mise.toml) (`mise run setup`, `mise run test`, `mise run run`, `mise run check`). Обычным пользователям `mise` не требуется.

## Размер на диске

| Набор | Что входит | Примерный размер |
|---|---|---|
| **Минимум `RU + EN`** *(диктовка)* | Приложение + `GigaAM v4 e2e int8` (`241 МБ`) | **`~0.4–0.5 ГБ`** |
| **Минимум `EN / EU`** *(диктовка)* | Приложение + `Parakeet TDT v3 ONNX` (`641 МБ`) | **`~0.8 ГБ`** |
| **Рекомендуемый** *(диктовка + перевод)* | + `llama.cpp` (`43 МБ`) + `HY-MT1.5-1.8B-Q8_0` (`1.78 ГБ`) | **`~2.3–2.8 ГБ`** |
| **Полный** *(все языки `UK/BE/JA/ZH` + умная LLM)* | + `Whisper Turbo ONNX` (`989 МБ`) + `Qwen3-4B-Instruct-2507-Q4_K_M` (`2.33 ГБ`) | **`~4.4–6.2 ГБ`** |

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
- **Соавтор по разработке:** Qwen Code (AI-агент Alibaba Group)
- **Используемые открытые движки и модели:**
  - [istupakov/onnx-asr](https://github.com/istupakov/onnx-asr) + [GigaAM v4](https://huggingface.co/istupakov/gigaam-v4-onnx) — быстрая билингвальная (`RU + EN`) модель распознавания речи с пунктуацией;
  - [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0) — распознавание речи (`Parakeet TDT v3`, `Whisper Turbo`);
  - [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT) — локальный запуск моделей перевода (`HY-MT1.5-1.8B`, `Qwen3-4B-Instruct-2507`).
