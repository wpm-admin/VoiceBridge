# Упаковка VoiceBridge для Windows (`feat/windows-packaging`)

- **Зачем:** Собрать автономный Windows-установщик (`~150–200 МБ` без весов моделей) и portable-сборку, чтобы пользователи запускали VoiceBridge без установки Python, а нужные ASR-модели и переводчик (`HY-MT1.5` + `llama-server.exe`) скачивал встроенный Мастер моделей.
- **Границы (не трогаем):**
  - не включаем `.onnx` / `.gguf` модели и `llama-server.exe` внутрь установщика;
  - не меняем логику ASR/VAD/regex-очистки и визуальный дизайн;
  - не меняем системные настройки Windows (`PATH`, реестр вне per-user установщика, `ExecutionPolicy`) и не устанавливаем `PyInstaller` / `Inno Setup 6` без отдельного подтверждения пользователя.

## Шаги

1. **Единое разрешение путей для dev / portable / frozen-сборки**
   - `voicebridge/config.py`: добавить `is_frozen()`, `get_app_root()`, `get_assets_dir()` (`sys._MEIPASS/voicebridge/assets` в frozen-режиме), `BIN_DIR` и автовыбор базовой папки данных (`%LOCALAPPDATA%\VoiceBridge` для установленной frozen-сборки без маркера `portable.txt` и без `VOICEBRIDGE_*_DIR`).
   - `voicebridge/ui/app.py`, `voicebridge/ui/main_window.py`, `voicebridge/ui/theme.py`: перевести 4 прямые ссылки `Path(__file__).../assets` (иконки и шрифты `Onest-*.ttf`) на `get_assets_dir()`.
   - Сохранить 100% обратную совместимость с запуском из исходников и `VOICEBRIDGE_*_DIR`.

2. **Автопроверка и загрузка `llama-server.exe` в Мастере моделей**
   - `voicebridge/model_downloader.py`: добавить спеку и безопасную загрузку/распаковку zip (с защитой от Zip Slip и HTTPS-allowlist) официального Windows-релиза `ggml-org/llama.cpp` (`CPU` по умолчанию + опционально `Vulkan`) в `BIN_DIR/llama-cpu` и `BIN_DIR/llama-vulkan`.
   - `voicebridge/ui/model_manager.py`: при установке `HY-MT1.5-1.8B` проверять наличие `llama-server.exe`; если его нет — автоматически докачивать `llama-cpu` и прописывать путь в `settings.json` (плюс показывать статус бинарника переводчика).

3. **Конфигурация сборки (`PySide6-Essentials` + `PyInstaller --onedir` + `Inno Setup 6`)**
   - `requirements-build.txt`: зависимости сборки с `PySide6-Essentials` вместо полного `PySide6` (убираем `QtWebEngine`, `QtPdf`, `QtMultimedia` — экономия ~300+ МБ).
   - `packaging/VoiceBridge.spec`: `PyInstaller --onedir --windowed`, иконка `.ico`, бандл `voicebridge/assets/**` (включая `fonts/Onest-*.ttf`), сбор нативных DLL `sherpa_onnx`, `onnxruntime`, `onnx_asr`, `sounddevice`, `pynput`.
   - `packaging/VoiceBridge.iss`: `Inno Setup 6` (per-user установка в `{localappdata}\Programs\VoiceBridge` без UAC, ярлыки в Пуск / Рабочий стол, опция автозапуска по желанию пользователя, при удалении не трогаем пользовательскую историю без подтверждения).
   - `scripts/build_windows.ps1`: воспроизводимая сборка в отдельном `.venv-build` (`PyInstaller` → опционально `ISCC.exe` → контрольные суммы `SHA256`).

## Проверка

- Автотесты (`unittest` + `ruff` + `pyright` — 0 ошибок):
  - разрешение путей в режимах `dev`, `frozen + installed`, `frozen + portable.txt`, `VOICEBRIDGE_*_DIR`;
  - безопасная распаковка `.zip` (блокировка path traversal / Zip Slip) и проверка авто-докачки `llama-server.exe` (mocked).
- Ручной smoke-тест `dist\VoiceBridge\VoiceBridge.exe` с изолированной `VOICEBRIDGE_DATA_DIR`:
  - запуск без консоли, загрузка шрифта `Onest` и иконки в трее;
  - Мастер первого запуска → скачивание модели ASR и переводчика (`HY-MT1.5` + `llama-server.exe`);
  - проверка диктовки (`GigaAM` / `Parakeet` / `Whisper`) и перевода `RU → EN`.

## Риски

- **Windows Defender SmartScreen** на неподписанном `.exe`: снижаем риск выбором `--onedir` (вместо `--onefile`) и публикацией `SHA256SUMS.txt` в GitHub Release.
- **Пропущенные DLL** (`onnxruntime`, `sherpa-onnx`, `portaudio`) в сборке PyInstaller: страхуем явным сбором бинарников в `.spec` и обязательным smoke-тестом всех 3 ASR-движков из `dist\`.
- **Изменение URL / rate-limit GitHub Releases для `llama.cpp`**: закрепляем проверенный тег официального релиза в `model_downloader.py` (без лишних вызовов GitHub API) с понятным сообщением об ошибке при отсутствии сети.
