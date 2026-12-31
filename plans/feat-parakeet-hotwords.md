# Бустинг терминов Parakeet (`feat/parakeet-hotwords`)

- **Зачем:** Термины словаря (правильные написания) подаются как hotwords в Parakeet, чтобы имена и технические термины распознавались точнее. По мотивам FluidVoice (GPLv3, реализуем с нуля).
- **Границы (не трогаем):** быстрый greedy-путь Parakeet по умолчанию; Whisper и GigaAM (hotwords только для Parakeet transducer); логику словарных замен.
- **Проверено:** sherpa-onnx 2.0.4 `from_transducer(decoding_method='modified_beam_search', modeling_unit='bpe', bpe_vocab=..., hotwords_score=...)` + `create_stream(hotwords)` работает на модели Parakeet (в папке есть `bpe.vocab` и `test_wavs`).
- **Шаги:**
  1. `dictionary.py`: `hotwords_from_rules(rules)` — термины `replace_with`, дедуп, лимит 256, многословные через `/`.
  2. `asr/sherpa.py`: `set_hotwords()`; отдельный ленивый beam-recognizer (`_parakeet_hotwords`) с `bpe.vocab`; при активных hotwords Parakeet декодирует через него, иначе greedy. Нет `bpe.vocab` → greedy-фолбэк.
  3. `asr/manager.py`: `set_hotwords()` пробрасывает в sherpa-провайдер (в т. ч. при создании).
  4. `config.py`: `asr_hotwords_enabled` (выкл.). Контроллер синхронизирует hotwords при старте, сохранении настроек и словаря.
  5. Настройки → ASR: чекбокс бустинга; `docs/settings.example.json`.
  6. Тесты: `hotwords_from_rules`; реальный прогон `test_wavs/en.wav` с hotword (skip если модели нет).
- **Проверка:** `unittest`, `pyright` 0 ошибок, реальный прогон hotwords на тестовом WAV.
- **Риски:** beam-поиск медленнее greedy (opt-in); hotwords только для Parakeet; формат многословных терминов через `/`.
