# Архитектурное ТЗ для VoiceBridge v0.2+ (выжимка общих архитектурных паттернов)

Выжимка проверенных инженерных решений из внешнего референс-приложения, адаптированных под лёгкое локальное приложение голосовой диктовки и двустороннего перевода без переноса лишней тяжести ассистента.

## 1. UX-модель режимов диктовки (вместо матрицы пресетов)

Вместо смешивания языка, перевода и очистки в одном списке (`RU → EN`, `EN → RU`, `Очистка RU`, `Raw`):

1. **`Язык речи` (`source_lang`):** `auto`, `ru`, `en`, `it`, `fr`, `de`, `ja`, `zh`.
   - `Parakeet TDT v3` физически не поддерживает принудительный язык (только `auto`). UI честно сообщает об этом или роутер переключается на `Whisper` / `sherpa-onnx` Whisper.
2. **Чекбокс `Переводить` (`translate_enabled`, выкл. по умолчанию):**
   - выключен → вывод остаётся на языке произнесённой речи;
   - включён → активируется выпадашка **`На какой язык` (`target_lang`)**.
3. **Чекбокс `Очищать речь` (`cleanup_enabled`):**
   - всегда (0 мс) применяется безопасный regex-фильтр междометий и заиканий (`text_cleanup.py`);
   - при `translate_enabled = False` специализированная MT-модель (`HY-MT1.5-1.8B`) **не вызывается**, чтобы не было случайного перевода RU → EN;
   - при `translate_enabled = True` regex-чистка выполняется **до** MT, а затем уходит в модель по её **родному шаблону**;
   - при использовании универсальной `instruct`-LLM (не MT) возможна LLM-чистка и без перевода.

Существующие пресеты сохраняются для истории, стилей промпта и пакетной генерации субтитров `.srt` / `.ass`.

## 2. Адаптеры и единые контракты сервисов

- **`ASRProvider` (`voicebridge/asr/base.py`):** взаимозаменяемые движки с флагом `supports_forced_language`:
  - `parakeet` (`parakeet.cpp` / `parakeet.dll`, `supports_forced_language = False`);
  - `sherpa_onnx` (CPU ~14–22 МБ wheel, без компиляции; **Parakeet TDT v3 ONNX** для `auto` + **Whisper ONNX** для жёсткого выбора языка; Vulkan в официальных Windows-сборках отсутствует — не трогаем);
  - `whisper_cpp` (готовый Windows zip CPU/Vulkan ~10–30 МБ, явный `-l <lang>`, покрывает RU/EN/IT/FR/DE/JA/ZH);
  - будущий `onnx_asr` (например: `GigaAM v3` / `Parakeet TDT v3`).
- **`TextProcessor` (`voicebridge/text_processor.py`):**
  - `RegexCleanupProcessor` — 0 мс, локальный фильтр слов-паразитов;
  - `LocalLlamaProcessor` — `llama-server.exe` (`cpu` = `-ngl 0` / 0 VRAM или `vulkan` = `-ngl 99` для NVIDIA/AMD/Intel) или подключение к внешнему OpenAI-совместимому серверу (`ik_llama.cpp`, `Ollama`);
  - `OpenAICompatProcessor` — опциональный удалённый сервер, по умолчанию закрыт `net_guard.py`.
- **`TTSProvider` (`voicebridge/tts_base.py` — задел под v0.3):**
  - пустой тонкий контракт в потоковом стиле: `synth(text, voice_cfg, speed)` → итератор `(sample_rate, pcm_s16le_mono)`;
  - без установки TTS-зависимостей на текущем этапе; в будущем — `PiperTTS` (RU/EN/DE/IT, с защитой от не-ASCII путей Windows для `espeak`), `VoskTTS` или OpenAI-совместимый `/audio/speech` (например, `Qwen3-TTS`).
- **Проверка локального сервера:** `/props` и `/v1/models` (HTTP `503` = «модель ещё загружается», а не сбой) + строгое владение PID (`we_started`).
- **Чистые модули (`*_base.py`, `text_cleanup.py`, `net_guard.py`):** без GUI/DLL/микрофона — мгновенные юнит-тесты даже на голом Python.

## 3. Задел под «перевод на лету» (streaming / VAD)

- Сейчас основной поток — toggle-диктовка по хоткею (`start → stop → ASR → MT`).
- Архитектура `ASRProvider` и `AudioRecorder` готова к следующему этапу (VAD-чанкинг коротких сегментов для живого предпросмотра речи и перевода во время просмотра видео/разговора).

## 4. Сетевая изоляция (`local_only` по умолчанию)

- `voicebridge/net_guard.py`: при `local_only = True` разрешены только `loopback`, `private` и `link-local`.
- Все внешние эндпоинты требуют явного отключения `local_only`.

## 5. Отказоустойчивость микрофона на Windows (`voicebridge/audio_base.py`)

- Список `NO_MIC_ERR` (`device -1`, `No Default Input`, `Invalid device`, `out of range`, `Undefined external error`, `PaErrorCode -9986`, `-9999`).
- Дедупликация физических устройств между `WASAPI` / `DirectSound` / `MME` / `WDM-KS` (приоритет: `WASAPI > DirectSound > MME > WDM-KS`).
- `CrashTracker` — автосброс на устройство по умолчанию после 2 сбоев подряд на одном и том же микрофоне.
- Подавление повторяющихся ошибок в логах (`LogDedup`).

## 6. Multi-Drive, Portable и `mise` (для разработки)

- Env-переменные `VOICEBRIDGE_DATA_DIR`, `VOICEBRIDGE_MODELS_DIR`, `VOICEBRIDGE_TMP_DIR` с дефолтом относительно корня проекта.
- `mise.toml` — только для **разработчиков** (`python 3.13` + `uv` + задачи `setup/test/run/check`).
- Для **конечных пользователей GitHub** — будущий установщик / portable-сборка и мастер первого запуска с кнопкой загрузки выбранного движка и моделей.

## 7. Принцип обработки текста (`OWN_MATERIAL`)

- Текст пользователя обрабатывается **как есть** — без цензуры, нравоучений и дописывания смысла от себя.

## Порядок внедрения

```mermaid
flowchart LR
    A["v0.2a: Ядро + UX + Тесты<br/>Язык речи / Переводить / Очищать<br/>IT, regex, HY-MT template, NO_MIC_ERR"] --> B["v0.2b: Автономные движки<br/>sherpa-onnx CPU + whisper.cpp Vulkan<br/>llama.cpp Vulkan"]
    B --> C["v0.2c: Мастер запуска<br/>1-клик загрузка, portable / installer"]
    C --> D["v0.3: Live VAD и голос<br/>Streaming-чанки + TTSProvider"]
```
