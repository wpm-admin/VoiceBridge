# Локальный Bridge API (`feat/local-bridge-api`)

- **Зачем:** Единый локальный сервис распознавания и очистки/перевода для других приложений и coding-агентов. OpenAI-совместимый `POST /v1/audio/transcriptions`, чтобы агенты транскрибировали аудио локально без облака.
- **Границы (не трогаем):** GUI-поток диктовки; llama-server (он отдельный, для MT); net_guard-политику исходящих запросов. Только loopback-бинд.
- **Шаги:**
  1. Новый модуль `voicebridge/local_api.py`: `LocalAPIServer` (ThreadingHTTPServer, daemon-поток, бинд 127.0.0.1). Эндпоинты v1: `GET /v1/health`, `POST /v1/audio/transcriptions` (multipart `file` WAV или raw WAV body, поле `language`), `POST /v1/postprocess` (JSON text → словарь/очистка/перевод/стиль), `GET /v1/history`, `GET/POST /v1/dictionary/replacements`.
  2. Безопасность: отказ при заголовке `Origin` (анти-браузер/CSRF) и не-loopback `Host`; лимит тела; только WAV (не-WAV → 415 с подсказкой); opt-in настройка.
  3. `config.py`: `local_api_enabled` (выкл.), `local_api_port` (18090). Контроллер стартует/останавливает сервер при сохранении настроек и на quit.
  4. Настройки: группа «Локальный API» (чекбокс + порт), sync/collect, `docs/settings.example.json`.
  5. Тесты: реальный HTTP на эфемерном порту со стаб-ASR/processor/history; health, transcribe (multipart и raw), postprocess, history, dictionary, отказ Origin.
- **Проверка:** `unittest` (весь набор), `pyright` 0 ошибок в изменённых модулях, ручной `curl` к `/v1/health` и `/v1/audio/transcriptions`.
- **Риски:** не-WAV форматы (mp3/m4a) в v1 не декодируются (415); порт может быть занят → понятная ошибка и сервер не падает; API выключен по умолчанию.
