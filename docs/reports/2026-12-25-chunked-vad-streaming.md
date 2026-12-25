# Отчёт: Чанкинг речи по паузам, живой оверлей, звуковой отклик и экономия RAM (`feat/chunked-vad-streaming`)

- **Дата:** 2026-12-25
- **Ветка:** `feat/chunked-vad-streaming` (от `main` / `54961ff`)

## Что сделано

1. **Нарезка речи по паузам (RMS VAD) и упорядоченный конвейер:**
   - `voicebridge/vad_chunker.py`: чистый сегментер `VadChunker` и `AudioChunk` с адаптивным порогом от шумового фона (`0.0022`–`0.004`), гистерезисом, `min_speech_sec=1.2 с`, `silence_sec=0.65 с`, `pre_roll_sec=0.16 с`, потолком `max_chunk_sec=22.0 с` (срез по минимальному RMS), fallback для тихих фраз на любом `seq` и строгой нумерацией `seq = 0, 1, 2...`.
   - `voicebridge/stream_pipeline.py`: `ChunkedStreamSession` — опрос микрофона → FIFO-очередь ASR (с внутричанковым live-предпросмотром до первой паузы и немедленным `chunk.release()`) → FIFO-очередь `TextProcessor` (`HY-MT1.5` на Vulkan; пустые чанки в перевод не отправляются) → сборка `raw_text` / `final_text` по `seq` и очистка всех промежуточных очередей/буферов после `Stop`.
2. **Работа из памяти без лишних временных файлов:**
   - `voicebridge/audio.py`: `AudioRecorder.drain_samples()` и `stop_and_drain()` отдают `int16`-массивы без записи `_vb_dictation.wav` / `_vb_cancel.wav` на диск.
   - `voicebridge/asr/sherpa.py`: `SherpaOnnxProvider.transcribe_samples()` декодирует `numpy`-сэмплы напрямую в памяти.
   - `voicebridge/asr/manager.py`: `ASRManager.transcribe_samples()` предпочитает прогон в памяти и удаляет временный WAV в `finally` при fallback.
3. **Экономия ~0.6–1 ГБ RAM (`sherpa-onnx`):**
   - `SherpaOnnxProvider._load_parakeet()` и `_load_whisper()` автоматически выгружают неиспользуемую модель (`_whisper` / `_parakeet` + `gc.collect()`) при переключении языка между `auto` / европейскими (`Parakeet`) и `ja`/`zh` (`Whisper`).
4. **Живой текст над пилюлей, тихий трей, звук и диагностика ошибок:**
   - `voicebridge/ui/overlay.py`: добавлен клик-сквозной баннер `_LivePreviewBanner` над пилюлей во время записи и статус `«Пусто»` при нераспознанной тишине.
   - `voicebridge/ui/app.py`: убрано навязчивое системное уведомление «Свёрнуто в трей».
   - `voicebridge/sound_fx.py`: исправлен давний баг `winsound.PlaySound` (`SND_MEMORY | SND_ASYNC` запрещён в Python и молча падал с `RuntimeError`), перенесено на синхронный вызов в daemon-потоке; установлен одиночный мягкий сигнал старта (`C5`, `105 мс`) и стопа (`G4`, `95 мс`).
   - `voicebridge/logging_utils.py`: `append_error_trace()` пишет строку с точным местом сбоя (`file:line (func)`) в `data/voicebridge.log` и полный traceback в `data/voicebridge.err.log` (без текста диктовки).
5. **Инструмент E2E-проверки речи:**
   - `scripts/verify_streaming_e2e.py`: прогон синтезированных Windows `System.Speech` фраз (включая тихую фразу `rms=0.00593` после паузы) через `ChunkedStreamSession + VadChunker + Parakeet v3` с проверкой 100% сохранения порядка и слов.

## Что проверено

- **Синтаксис (`compileall`) и полный набор тестов (`tests/`):** **`60 / 60` OK** (включая юнит-тесты `VadChunker`, fallback для тихих фраз на `seq >= 1`, `ChunkedStreamSession` с mock `HY-MT1.5`, `append_error_trace`, `FloatingOverlay` preview banner, `TestSoundFxRegression` и `TestSherpaModelUnload`).
- **Реальный TTS + Parakeet E2E-прогон (`scripts/verify_streaming_e2e.py`):** **`E2E_STREAMING_PASS`** — 4/4 чанка, `total_asr=840ms`, `stop_wait=0ms`, все фразы (включая тихую) сохранены в точном порядке.
- **Живые прогоны с микрофона (`data/voicebridge.log`):**
  - `223.10s` (`11` чанков) → `8516ms` суммарно;
  - `80.96s` (`4` чанка) → `3233ms`;
  - `37.12s` (`6` чанков) → `1292ms`;
  - короткая фраза `4.10s` → `188ms`;
  - single-instance через `QLocalServer` проверен (лишних процессов-дублей VoiceBridge нет).

## Остаточные риски

- На очень тихой/быстрой речи в фоне (`Whisper JA/ZH`) чанкинг пока отключён намеренно (используется однопроходный режим), чтобы не нагружать CPU тяжёлым декодером на лету.
- Реальная живая диктовка с включённым переводом `HY-MT1.5` в новой потоковой схеме проверена в функциональном тесте с mock-сервером, но ещё не прогнана на длинном живом монологе с микрофона.
