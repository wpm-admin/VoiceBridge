from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from voicebridge.asr.base import ASRResult, WordTimestamp
from voicebridge.config import AppSettings, DictionaryRule, Preset


class TestTextCleanup(unittest.TestCase):
    def test_strips_ru_en_it_fillers_and_preserves_real_words(self) -> None:
        from voicebridge.text_cleanup import clean_fillers

        self.assertEqual(
            clean_fillers("Ээ, ну привет , эмм как дела хм?"),
            "Привет, как дела?",
        )
        self.assertEqual(
            clean_fillers("Um, so uh basically erm we ship this."),
            "So basically we ship this.",
        )
        self.assertEqual(
            clean_fillers("Ehm, ciao allora eh come va?"),
            "Ciao allora come va?",
        )
        # Real words must NOT be mangled
        real = "Экономика, белый, меню, метафора, umbrella, immer, итальянский."
        self.assertEqual(clean_fillers(real), real)

    def test_preserves_code_identifiers_and_paths(self) -> None:
        from voicebridge.text_cleanup import clean_fillers

        s = r"Ээ открой C:\VoiceBridge\voicebridge\config.py и проверь user_id."
        self.assertEqual(
            clean_fillers(s),
            r"Открой C:\VoiceBridge\voicebridge\config.py и проверь user_id.",
        )

    def test_collapses_simple_stutters(self) -> None:
        from voicebridge.text_cleanup import clean_fillers

        self.assertEqual(clean_fillers("Это это тест тест."), "Это тест.")
        self.assertEqual(clean_fillers("We we need to deploy."), "We need to deploy.")
        # Comma/ellipsis stutter emitted by GigaAM v4
        self.assertEqual(
            clean_fillers("Организовать, организовать работу."),
            "Организовать работу.",
        )

    def test_no_sentence_capitalization_after_ellipsis(self) -> None:
        from voicebridge.text_cleanup import clean_fillers

        self.assertEqual(
            clean_fillers("ну это... потом сделаем. и ещё раз", language="ru"),
            "Ну это... потом сделаем. И ещё раз",
        )
        self.assertEqual(
            clean_fillers("вот так.. и дальше", language="ru"),
            "Вот так.. и дальше",
        )

    def test_preserves_units_german_abbreviations_cli_and_legitimate_repeats(self) -> None:
        from voicebridge.text_cleanup import clean_fillers

        # Never strip German pronoun "er" or uppercase acronym "ER"
        self.assertEqual(clean_fillers("Heute geht er nach Hause.", language="de"), "Heute geht er nach Hause.")
        self.assertEqual(clean_fillers("Проверь ER-диаграмму и ER модель.", language="ru"), "Проверь ER-диаграмму и ER модель.")
        # Never strip units after digits
        self.assertEqual(clean_fillers("Размер 10 mm, батарея 5 Ah, зазор 100 um."), "Размер 10 mm, батарея 5 Ah, зазор 100 um.")
        # Never mangle legitimate repeats or short real responses
        self.assertEqual(clean_fillers("I know that that had had effect.", language="en"), "I know that that had had effect.")
        self.assertEqual(clean_fillers("Чуть чуть подожди, очень очень важно.", language="ru"), "Чуть чуть подожди, очень очень важно.")
        self.assertEqual(clean_fillers("Ага", language="ru"), "Ага")
        self.assertEqual(clean_fillers("Нет, ну ты посмотри.", language="ru"), "Нет, ну ты посмотри.")
        # Never return empty when input was non-empty
        self.assertEqual(clean_fillers("Ээ хм", language="ru"), "Ээ хм")
        # Preserve lowercase after abbreviations & CLI commands
        self.assertEqual(clean_fillers("Сделай быстро, т.е. без задержки.", language="ru"), "Сделай быстро, т.е. без задержки.")
        self.assertEqual(clean_fillers("git status && npm run build", language="en"), "git status && npm run build")

    def test_cleanup_levels_and_custom_fillers(self) -> None:
        from voicebridge.text_cleanup import clean_fillers

        phrase = "Ээ, в общем, организовать, организовать работу, короче."
        # soft: only vocal hesitation, keeps stutter & discourse words
        self.assertEqual(
            clean_fillers(phrase, language="ru", level="soft"),
            "В общем, организовать, организовать работу, короче.",
        )
        # standard: vocal hesitation + comma stutter, keeps "в общем"/"короче"
        self.assertEqual(
            clean_fillers(phrase, language="ru", level="standard"),
            "В общем, организовать работу, короче.",
        )
        # aggressive: removes discourse fillers too
        self.assertEqual(
            clean_fillers(phrase, language="ru", level="aggressive"),
            "Организовать работу.",
        )
        # custom filler list works on any level
        self.assertEqual(
            clean_fillers("Слушай, ну типа сделай деплой.", language="ru", level="standard", custom_fillers="ну типа, слушай"),
            "Сделай деплой.",
        )


class TestNetGuard(unittest.TestCase):
    def test_local_only_allows_private_and_blocks_public(self) -> None:
        from voicebridge.net_guard import NetGuardError, assert_url_allowed, is_allowed_url

        self.assertTrue(is_allowed_url("http://127.0.0.1:18080/v1/models", local_only=True))
        self.assertTrue(is_allowed_url("http://localhost:11434/v1", local_only=True))
        self.assertTrue(is_allowed_url("http://[::1]:18080/v1", local_only=True))
        self.assertTrue(is_allowed_url("http://192.168.1.50:8080/v1", local_only=True))
        self.assertTrue(is_allowed_url("http://10.0.0.5:8080/v1", local_only=True))
        self.assertTrue(is_allowed_url("http://169.254.1.2:8080/v1", local_only=True))

        self.assertFalse(is_allowed_url("https://api.openai.com/v1/chat/completions", local_only=True))
        self.assertFalse(is_allowed_url("http://8.8.8.8:8080/v1", local_only=True))
        with self.assertRaises(NetGuardError):
            assert_url_allowed("https://api.openai.com/v1", local_only=True)

        self.assertTrue(is_allowed_url("https://api.openai.com/v1", local_only=False))


class TestAudioBase(unittest.TestCase):
    def test_no_mic_error_detection(self) -> None:
        from voicebridge.audio_base import is_no_mic_error

        self.assertTrue(is_no_mic_error("Error opening InputStream: Invalid device [PaErrorCode -9996]"))
        self.assertTrue(is_no_mic_error("PaErrorCode -9986"))
        self.assertTrue(is_no_mic_error("PaErrorCode -9999"))
        self.assertTrue(is_no_mic_error("device ID out of range for your system"))
        self.assertTrue(is_no_mic_error("Undefined external error"))
        self.assertTrue(is_no_mic_error("No Default Input Device Available"))
        self.assertFalse(is_no_mic_error("Permission denied on wav file"))

    def test_deduplicate_prefers_wasapi_over_directsound_and_mme(self) -> None:
        from voicebridge.audio_base import deduplicate_input_devices

        raw = [
            (0, "Microsoft Sound Mapper - Input", "MME"),
            (1, "Microphone (Blue Yeti)", "MME"),
            (5, "Microphone (Blue Yeti)", "Windows DirectSound"),
            (9, "Microphone (Blue Yeti)", "Windows WASAPI"),
            (12, "Microphone (Blue Yeti)", "Windows WDM-KS"),
            (14, "Headset Mic (Jabra)", "MME"),
        ]
        deduped = deduplicate_input_devices(raw)
        by_name = {name: (idx, api) for idx, name, api in deduped}
        self.assertEqual(by_name["Microphone (Blue Yeti)"], (9, "Windows WASAPI"))
        self.assertEqual(by_name["Headset Mic (Jabra)"], (14, "MME"))
        self.assertEqual(len(deduped), 3)

    def test_crash_tracker_resets_after_two_consecutive_failures(self) -> None:
        from voicebridge.audio_base import CrashTracker

        with tempfile.TemporaryDirectory() as td:
            tracker = CrashTracker(Path(td) / "mic_crash.json")
            self.assertFalse(tracker.record_failure("USB Yeti"))
            self.assertTrue(tracker.record_failure("USB Yeti"))
            # Reset after reporting so it doesn't loop forever
            tracker.record_success()
            self.assertFalse(tracker.record_failure("USB Yeti"))

    def test_log_dedup_suppresses_repeats(self) -> None:
        from voicebridge.audio_base import LogDedup

        dedup = LogDedup()
        self.assertTrue(dedup.should_log("no mic"))
        self.assertFalse(dedup.should_log("no mic"))
        self.assertTrue(dedup.should_log("recovered"))
        self.assertTrue(dedup.should_log("no mic"))


class TestConfigAndModes(unittest.TestCase):
    def test_italian_supported_and_mode_config_labels(self) -> None:
        from voicebridge.config import SUPPORTED_LANGUAGES, ModeConfig

        self.assertIn("it", SUPPORTED_LANGUAGES)
        self.assertIn("ru", SUPPORTED_LANGUAGES)
        self.assertIn("en", SUPPORTED_LANGUAGES)

        m_same = ModeConfig(source_lang="ru", translate_enabled=False, target_lang="en", cleanup_enabled=True)
        self.assertEqual(m_same.effective_target_lang, "same")
        self.assertEqual(m_same.hud_label(), "RU · чист.")

        m_raw = ModeConfig(source_lang="auto", translate_enabled=False, target_lang="it", cleanup_enabled=False)
        self.assertEqual(m_raw.effective_target_lang, "same")
        self.assertEqual(m_raw.hud_label(), "Auto")

        m_tr = ModeConfig(source_lang="ru", translate_enabled=True, target_lang="it", cleanup_enabled=True)
        self.assertEqual(m_tr.effective_target_lang, "it")
        self.assertEqual(m_tr.hud_label(), "RU → IT")

    def test_env_path_overrides(self) -> None:
        import voicebridge.config as cfg

        with tempfile.TemporaryDirectory() as td:
            data_dir = str(Path(td) / "d")
            models_dir = str(Path(td) / "m")
            tmp_dir = str(Path(td) / "t")
            with patch.dict(
                os.environ,
                {
                    "VOICEBRIDGE_DATA_DIR": data_dir,
                    "VOICEBRIDGE_MODELS_DIR": models_dir,
                    "VOICEBRIDGE_TMP_DIR": tmp_dir,
                },
                clear=False,
            ):
                importlib.reload(cfg)
                self.assertEqual(cfg.DATA_DIR, Path(data_dir))
                self.assertEqual(cfg.MODELS_DIR, Path(models_dir))
                self.assertEqual(cfg.TMP_DIR, Path(tmp_dir))
        importlib.reload(cfg)


class TestTextProcessorAndHYMT(unittest.TestCase):
    def test_model_kind_detection(self) -> None:
        from voicebridge.text_processor import detect_model_kind

        self.assertEqual(detect_model_kind("HY-MT1.5-1.8B-Q8_0.gguf"), "mt")
        self.assertEqual(detect_model_kind("translategemma-4b-it.Q4_K_M.gguf"), "mt")
        self.assertEqual(detect_model_kind("Qwen2.5-3B-Instruct-Q4_K_M.gguf"), "instruct")
        self.assertEqual(detect_model_kind("HY-MT1.5-1.8B-Q8_0.gguf", override="instruct"), "instruct")

    def test_native_hymt_prompt_for_translation(self) -> None:
        from voicebridge.text_processor import build_hymt_messages

        msgs = build_hymt_messages("Привет, мир!", target_lang="it")
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["role"], "user")
        self.assertIn("Italian", msgs[0]["content"])
        self.assertIn("Привет, мир!", msgs[0]["content"])
        self.assertNotIn("cleanup editor", msgs[0]["content"].lower())

        msgs_zh = build_hymt_messages("Hello world", target_lang="zh")
        self.assertEqual(msgs_zh[0]["role"], "user")
        self.assertIn("Hello world", msgs_zh[0]["content"])

    def test_clean_ru_with_hymt_never_calls_llm(self) -> None:
        """Regression for screenshot bug: 'Очистка RU' translated RU -> EN on HY-MT1.5."""
        from voicebridge.config import ModeConfig
        from voicebridge.text_processor import LocalLlamaProcessor

        fake_llm = MagicMock()
        fake_llm.settings = AppSettings(llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf")
        proc = LocalLlamaProcessor(fake_llm)
        mode = ModeConfig(source_lang="ru", translate_enabled=False, target_lang="en", cleanup_enabled=True)
        out, model_used = proc.process("Ээ, ну привет , мир!", mode, [])
        self.assertEqual(out, "Привет, мир!")
        self.assertEqual(model_used, "")
        fake_llm.ensure_started.assert_not_called()
        fake_llm.chat_complete.assert_not_called()

    def test_translation_runs_regex_cleanup_before_mt(self) -> None:
        from voicebridge.config import ModeConfig
        from voicebridge.text_processor import LocalLlamaProcessor

        fake_llm = MagicMock()
        fake_llm.settings = AppSettings(llm_model_path="HY-MT1.5-1.8B-Q8_0.gguf")
        fake_status = MagicMock(state="ready_owned", active_model="HY-MT1.5-1.8B-Q8_0", message="")
        fake_llm.ensure_started.return_value = fake_status
        fake_llm.chat_complete.return_value = "Ciao mondo!"
        proc = LocalLlamaProcessor(fake_llm)
        mode = ModeConfig(source_lang="ru", translate_enabled=True, target_lang="it", cleanup_enabled=True)
        rules = [DictionaryRule(heard=["чикаут"], replace_with="checkout")]
        out, model_used = proc.process("Ээ, привет эмм мир!", mode, rules)
        self.assertEqual(out, "Ciao mondo!")
        self.assertEqual(model_used, "HY-MT1.5-1.8B-Q8_0")
        sent_messages = fake_llm.chat_complete.call_args.args[0]
        self.assertNotIn("эмм", sent_messages[0]["content"].lower())
        self.assertNotIn("Preferred terms/dictionary", sent_messages[0]["content"])
        self.assertIn("Italian", sent_messages[0]["content"])

    def test_openai_compat_blocked_by_local_only(self) -> None:
        from voicebridge.config import ModeConfig
        from voicebridge.net_guard import NetGuardError
        from voicebridge.text_processor import OpenAICompatProcessor

        proc = OpenAICompatProcessor(
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            local_only=True,
        )
        mode = ModeConfig(source_lang="ru", translate_enabled=True, target_lang="en", cleanup_enabled=True)
        with self.assertRaises(NetGuardError):
            proc.process("Привет", mode, [])

    def test_regex_cleanup_processor(self) -> None:
        from voicebridge.config import ModeConfig
        from voicebridge.text_processor import RegexCleanupProcessor

        proc = RegexCleanupProcessor()
        mode = ModeConfig(source_lang="en", translate_enabled=False, target_lang="ru", cleanup_enabled=True)
        out, model = proc.process("Um, hello uh world!", mode, [])
        self.assertEqual(out, "Hello world!")
        self.assertEqual(model, "")


class TestLLMServerConfig(unittest.TestCase):
    def test_build_command_cpu_vs_vulkan(self) -> None:
        from voicebridge.llm_server import LLMServerManager

        cpu_mgr = LLMServerManager(AppSettings(llm_backend="cpu"))
        cpu_cmd, cpu_env = cpu_mgr.build_launch_spec(Path("llama-server.exe"), Path("model.gguf"))
        self.assertEqual(cpu_cmd[cpu_cmd.index("-ngl") + 1], "0")
        self.assertEqual(cpu_env.get("CUDA_VISIBLE_DEVICES"), "-1")

        vk_mgr = LLMServerManager(AppSettings(llm_backend="vulkan"))
        vk_cmd, vk_env = vk_mgr.build_launch_spec(Path("llama-server.exe"), Path("model.gguf"))
        self.assertEqual(vk_cmd[vk_cmd.index("-ngl") + 1], "99")
        self.assertNotIn("CUDA_VISIBLE_DEVICES", vk_env)

    def test_display_name_is_honest(self) -> None:
        from voicebridge.llm_server import LLMServerManager

        m_cpu = LLMServerManager(
            AppSettings(llama_server_exe=r"C:\VoiceBridge\bin\llama-cpu\llama-server.exe", llm_backend="cpu")
        )
        self.assertNotIn("ik_llama.cpp", m_cpu.backend_label())
        self.assertIn("CPU", m_cpu.backend_label())
        self.assertIn("0 VRAM", m_cpu.backend_label())

        m_vk = LLMServerManager(
            AppSettings(llama_server_exe=r"C:\VoiceBridge\bin\llama-vk\llama-server.exe", llm_backend="vulkan")
        )
        self.assertIn("Vulkan", m_vk.backend_label())


class TestASRAdaptersAndRouter(unittest.TestCase):
    def test_parakeet_declares_no_forced_language(self) -> None:
        from voicebridge.asr.parakeet import ParakeetProvider

        p = ParakeetProvider(Path("m.gguf"), Path("r"))
        self.assertFalse(p.supports_forced_language)
        self.assertIn("it", p.supported_languages)

    def test_sherpa_onnx_auto_vs_forced_language_plan(self) -> None:
        from voicebridge.asr.sherpa import SherpaOnnxProvider

        with tempfile.TemporaryDirectory() as td:
            p_dir = Path(td) / "parakeet"
            w_dir = Path(td) / "whisper"
            p_dir.mkdir()
            w_dir.mkdir()
            prov = SherpaOnnxProvider(parakeet_dir=p_dir, whisper_dir=w_dir)
            self.assertTrue(prov.supports_forced_language)
            self.assertEqual(prov.select_engine_kind("auto"), "parakeet")
            self.assertEqual(prov.select_engine_kind("ru"), "parakeet")
            self.assertEqual(prov.select_engine_kind("it"), "parakeet")
            self.assertEqual(prov.select_engine_kind("ja"), "whisper")
            self.assertEqual(prov.select_engine_kind("zh"), "whisper")

    def test_auto_asr_threads_scales_with_system_cpu(self) -> None:
        from voicebridge.asr.sherpa import auto_asr_threads

        self.assertEqual(auto_asr_threads(2), 2)
        self.assertEqual(auto_asr_threads(4), 4)
        self.assertEqual(auto_asr_threads(8), 4)
        self.assertEqual(auto_asr_threads(16), 8)
        self.assertEqual(auto_asr_threads(28), 14)

    def test_whisper_cpp_command_and_json_parser(self) -> None:
        from voicebridge.asr.whisper_cpp import WhisperCppProvider, parse_whisper_json

        prov = WhisperCppProvider(Path("whisper-cli.exe"), Path("ggml-large-v3-turbo-q5_0.bin"), backend="vulkan")
        self.assertTrue(prov.supports_forced_language)
        cmd = prov.build_command(Path("audio.wav"), language="it", out_prefix=Path("out"))
        self.assertIn("-l", cmd)
        self.assertEqual(cmd[cmd.index("-l") + 1], "it")
        self.assertIn("-oj", cmd)

        payload = {
            "result": {"language": "it"},
            "transcription": [
                {"timestamps": {"from": "00:00:00,000", "to": "00:00:01,500"}, "text": " Ciao mondo!"},
                {"timestamps": {"from": "00:00:01,600", "to": "00:00:02,800"}, "text": " Come va?"},
            ],
        }
        res = parse_whisper_json(payload, model_name="Whisper (Vulkan)", duration_sec=2.8)
        self.assertEqual(res.text, "Ciao mondo! Come va?")
        self.assertEqual(res.language, "it")
        self.assertEqual(len(res.words), 2)
        self.assertAlmostEqual(res.words[1].start, 1.6, places=2)

    def test_asr_manager_routes_explicit_language(self) -> None:
        from voicebridge.asr.manager import ASRManager

        with tempfile.TemporaryDirectory() as td:
            w_exe = Path(td) / "whisper-cli.exe"
            w_model = Path(td) / "ggml-turbo.bin"
            w_exe.write_bytes(b"exe")
            w_model.write_bytes(b"model")
            settings = AppSettings(
                asr_provider="auto",
                gigaam_model_dir=str(Path(td) / "missing_gigaam"),
                whisper_cli_exe=str(w_exe),
                whisper_model_path=str(w_model),
                sherpa_parakeet_dir=str(Path(td) / "missing_parakeet"),
                sherpa_whisper_dir=str(Path(td) / "missing_whisper"),
            )
            mgr = ASRManager(settings)
            chosen_it = mgr.resolve_provider_id("it")
            self.assertEqual(chosen_it, "whisper_cpp")
            chosen_auto = mgr.resolve_provider_id("auto")
            self.assertEqual(chosen_auto, "parakeet")

            # When sherpa-onnx Parakeet dir exists, auto mode prefers sherpa_onnx over legacy parakeet.dll
            s_parakeet = Path(td) / "sherpa_parakeet"
            s_parakeet.mkdir()
            settings_sherpa = AppSettings(
                asr_provider="auto",
                gigaam_model_dir=str(Path(td) / "missing_gigaam"),
                sherpa_parakeet_dir=str(s_parakeet),
                sherpa_whisper_dir=str(Path(td) / "missing_whisper"),
                whisper_cli_exe=str(Path(td) / "missing_whisper.exe"),
                whisper_model_path=str(Path(td) / "missing_whisper.bin"),
            )
            self.assertEqual(ASRManager(settings_sherpa).resolve_provider_id("auto"), "sherpa_onnx")

    def test_uk_and_be_languages_and_smart_gigaam_routing(self) -> None:
        from voicebridge.asr.manager import ASRManager, asr_model_statuses, describe_asr_route
        from voicebridge.asr.sherpa import SherpaOnnxProvider
        from voicebridge.config import LANGUAGE_ENGLISH_NAMES, SUPPORTED_LANGUAGES

        self.assertIn("uk", SUPPORTED_LANGUAGES)
        self.assertIn("be", SUPPORTED_LANGUAGES)
        self.assertEqual(LANGUAGE_ENGLISH_NAMES["uk"], "Ukrainian")
        self.assertEqual(LANGUAGE_ENGLISH_NAMES["be"], "Belarusian")

        with tempfile.TemporaryDirectory() as td:
            g_dir = Path(td) / "gigaam"
            g_dir.mkdir()
            (g_dir / "v4_rnnt_encoder.int8.onnx").write_bytes(b"fake-onnx")
            p_dir = Path(td) / "sherpa_parakeet"
            w_dir = Path(td) / "sherpa_whisper"
            p_dir.mkdir()
            w_dir.mkdir()

            sherpa = SherpaOnnxProvider(parakeet_dir=p_dir, whisper_dir=w_dir)
            self.assertEqual(sherpa.select_engine_kind("uk"), "parakeet")
            self.assertEqual(sherpa.select_engine_kind("be"), "whisper")

            # Default for general users: auto -> Parakeet, ru/en -> GigaAM, uk -> Parakeet, be -> Whisper
            s_default = AppSettings(
                asr_provider="auto",
                asr_auto_default="parakeet",
                gigaam_model_dir=str(g_dir),
                sherpa_parakeet_dir=str(p_dir),
                sherpa_whisper_dir=str(w_dir),
                whisper_cli_exe=str(Path(td) / "missing.exe"),
                whisper_model_path=str(Path(td) / "missing.bin"),
            )
            mgr = ASRManager(s_default)
            self.assertEqual(mgr.resolve_provider_id("auto"), "sherpa_onnx")
            self.assertEqual(mgr.resolve_provider_id("ru"), "gigaam")
            self.assertEqual(mgr.resolve_provider_id("en"), "gigaam")
            self.assertEqual(mgr.resolve_provider_id("uk"), "sherpa_onnx")
            self.assertEqual(mgr.resolve_provider_id("be"), "sherpa_onnx")
            self.assertIn("GigaAM", describe_asr_route(s_default, "ru"))
            self.assertIn("Parakeet", describe_asr_route(s_default, "uk"))
            self.assertIn("Whisper", describe_asr_route(s_default, "be"))

            st = asr_model_statuses(s_default)
            self.assertTrue(st["gigaam"])
            self.assertTrue(st["sherpa_parakeet"])
            self.assertTrue(st["sherpa_whisper"])
            self.assertFalse(st["whisper_cpp"])

            # User preference: auto -> GigaAM (for RU+EN-first workflow)
            s_giga_auto = AppSettings(
                asr_provider="auto",
                asr_auto_default="gigaam",
                gigaam_model_dir=str(g_dir),
                sherpa_parakeet_dir=str(p_dir),
                sherpa_whisper_dir=str(w_dir),
                whisper_cli_exe=str(Path(td) / "missing.exe"),
                whisper_model_path=str(Path(td) / "missing.bin"),
            )
            self.assertEqual(ASRManager(s_giga_auto).resolve_provider_id("auto"), "gigaam")
            self.assertEqual(ASRManager(s_giga_auto).resolve_provider_id("uk"), "sherpa_onnx")

            # Users who prefer Parakeet even for RU can choose explicit sherpa_onnx
            s_force_parakeet = AppSettings(
                asr_provider="sherpa_onnx",
                gigaam_model_dir=str(g_dir),
                sherpa_parakeet_dir=str(p_dir),
                sherpa_whisper_dir=str(w_dir),
            )
            self.assertEqual(ASRManager(s_force_parakeet).resolve_provider_id("ru"), "sherpa_onnx")

    def test_gigaam_provider_samples_and_ram_unload_on_switch(self) -> None:
        import numpy as np
        from voicebridge.asr.gigaam import GigaAMProvider
        from voicebridge.asr.manager import ASRManager

        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "no_model"
            p_missing = GigaAMProvider(model_dir=missing)
            self.assertFalse(p_missing.has_model())
            with self.assertRaises(FileNotFoundError):
                p_missing.load()

            g_dir = Path(td) / "gigaam"
            g_dir.mkdir()
            (g_dir / "encoder.int8.onnx").write_bytes(b"fake")

            class _FakeModel:
                def __init__(self) -> None:
                    self.calls: list[tuple[int, int]] = []

                def recognize(self, arr, sample_rate: int = 16000):
                    self.calls.append((len(arr), sample_rate))
                    return "Привет, world!"

            fake_model = _FakeModel()
            prov = GigaAMProvider(model_dir=g_dir, model_name="gigaam-v4-e2e-rnnt", num_threads=4)
            prov._model = fake_model  # inject mock model
            self.assertTrue(prov.is_loaded())

            pcm = np.zeros(16000, dtype=np.int16)
            res = prov.transcribe_samples(pcm, 16000, language="ru")
            self.assertEqual(res.text, "Привет, world!")
            self.assertAlmostEqual(res.duration_sec, 1.0, places=2)
            self.assertIn("gigaam-v4-e2e-rnnt", res.model_name)
            self.assertEqual(fake_model.calls, [(16000, 16000)])

            prov.close()
            self.assertFalse(prov.is_loaded())

            # Verify ASRManager closes the previous provider when switching provider_id
            p_dir = Path(td) / "sherpa_parakeet"
            p_dir.mkdir()
            s = AppSettings(
                asr_provider="auto",
                gigaam_model_dir=str(g_dir),
                sherpa_parakeet_dir=str(p_dir),
                sherpa_whisper_dir=str(Path(td) / "missing_w"),
                whisper_cli_exe=str(Path(td) / "missing.exe"),
                whisper_model_path=str(Path(td) / "missing.bin"),
            )
            mgr = ASRManager(s)
            p_ru = mgr.get_provider("ru")
            self.assertIsInstance(p_ru, GigaAMProvider)
            p_ru._model = fake_model
            self.assertTrue(p_ru.is_loaded())
            p_uk = mgr.get_provider("uk")
            self.assertNotIsInstance(p_uk, GigaAMProvider)
            self.assertFalse(p_ru.is_loaded())
            # Regression: ASRManager.close() must alias close_all() for shutdown hooks
            mgr.close()
            self.assertEqual(mgr._providers, {})

    def test_quit_app_always_closes_window_and_quits_even_if_cleanup_raises(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch
        from voicebridge.ui.app import VoiceBridgeController

        called: list[str] = []

        def _boom() -> None:
            called.append("asr_boom")
            raise RuntimeError("simulated cleanup error")

        dummy = SimpleNamespace(
            _gpu_prewarm_timer=SimpleNamespace(stop=lambda: called.append("timer")),
            _preview_worker=None,
            _stream_session=None,
            hotkey=SimpleNamespace(stop=lambda: called.append("hotkey")),
            mic_tester=SimpleNamespace(is_running=False, stop=lambda: None),
            recorder=SimpleNamespace(is_recording=False, stop_and_drain=lambda: None),
            asr=SimpleNamespace(close_all=_boom),
            llm=SimpleNamespace(shutdown_if_owned=lambda: called.append("llm")),
            overlay=SimpleNamespace(hide=lambda: called.append("overlay_hide")),
            tray=SimpleNamespace(hide=lambda: called.append("tray_hide")),
            window=SimpleNamespace(
                allow_real_close=lambda: called.append("allow_close"),
                close=lambda: called.append("win_close"),
            ),
            app=SimpleNamespace(quit=lambda: called.append("app_quit")),
        )
        with patch("voicebridge.ui.app.append_error_trace"):
            VoiceBridgeController.quit_app(dummy)
        self.assertIn("asr_boom", called)
        self.assertIn("llm", called)
        self.assertIn("allow_close", called)
        self.assertIn("win_close", called)
        self.assertEqual(called[-1], "app_quit")


class TestTTSSeam(unittest.TestCase):
    def test_tts_provider_protocol_contract(self) -> None:
        from voicebridge.tts_base import TTSProvider, TTSResultChunk

        chunk = TTSResultChunk(sample_rate=22050, pcm_s16le=b"\x00\x00")
        self.assertEqual(chunk.sample_rate, 22050)
        self.assertTrue(hasattr(TTSProvider, "synth"))


class TestSoundFeedback(unittest.TestCase):
    def test_build_chime_wav_is_valid_short_mono_pcm(self) -> None:
        import io
        import wave

        from voicebridge.sound_fx import build_chime_wav

        raw = build_chime_wav(660.0, 920.0, duration_ms=85, volume=0.14)
        self.assertTrue(raw.startswith(b"RIFF"))
        with wave.open(io.BytesIO(raw), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            dur = wf.getnframes() / float(wf.getframerate())
            self.assertGreater(dur, 0.05)
            self.assertLess(dur, 0.2)


class TestClipboardAutoPaste(unittest.TestCase):
    def test_copies_and_triggers_paste_when_external_window_focused(self) -> None:
        from voicebridge import clipboard

        called = []
        with patch.object(clipboard.pyperclip, "copy") as mock_copy, patch.object(
            clipboard, "_foreground_pid", return_value=(12345, 999999)
        ):
            ok = clipboard.copy_and_optionally_paste(
                "Привет!",
                auto_paste=True,
                delay_ms=0,
                _paste_fn=lambda: called.append(True),
            )
            self.assertTrue(ok)
            mock_copy.assert_called_once_with("Привет!")
            self.assertEqual(called, [True])

    def test_skips_paste_when_no_text_or_disabled(self) -> None:
        from voicebridge import clipboard

        called = []
        with patch.object(clipboard.pyperclip, "copy") as mock_copy:
            self.assertFalse(
                clipboard.copy_and_optionally_paste(
                    "Привет",
                    auto_paste=False,
                    delay_ms=0,
                    _paste_fn=lambda: called.append(True),
                )
            )
            mock_copy.assert_called_once_with("Привет")
            self.assertEqual(called, [])
            self.assertFalse(clipboard.copy_and_optionally_paste("", auto_paste=True, delay_ms=0))


class TestSingleInstanceGuard(unittest.TestCase):
    def test_second_instance_activates_first(self) -> None:
        import uuid

        try:
            from PySide6.QtCore import QCoreApplication
            from voicebridge.ui.single_instance import SingleInstanceGuard
        except ImportError:
            self.skipTest("PySide6 not available")

        app = QCoreApplication.instance() or QCoreApplication([])
        key = f"vb-test-{uuid.uuid4().hex}"
        activated = []
        primary = SingleInstanceGuard(key, on_activate=lambda: activated.append(True))
        secondary = SingleInstanceGuard(key)
        try:
            self.assertTrue(primary.listen())
            self.assertTrue(secondary.try_notify_existing(timeout_ms=500))
            for _ in range(10):
                app.processEvents()
            self.assertEqual(activated, [True])
        finally:
            primary.close()


class TestASRManagerWarmup(unittest.TestCase):
    def test_warmup_calls_provider_load(self) -> None:
        from voicebridge.asr.manager import ASRManager

        mgr = ASRManager(AppSettings())
        fake_prov = MagicMock()
        with patch.object(mgr, "get_provider", return_value=fake_prov):
            mgr.warmup(language="auto")
            fake_prov.load.assert_called_once()


class TestSecurityAndLogging(unittest.TestCase):
    def test_local_only_blocks_binding_llama_server_to_all_interfaces(self) -> None:
        from voicebridge.llm_server import LLMServerManager

        mgr = LLMServerManager(AppSettings(llm_host="0.0.0.0", local_only=True))
        with self.assertRaises(ValueError):
            mgr.build_launch_spec(Path("llama-server.exe"), Path("model.gguf"))

        mgr_ok = LLMServerManager(AppSettings(llm_host="127.0.0.1", local_only=True))
        cmd, _ = mgr_ok.build_launch_spec(Path("llama-server.exe"), Path("model.gguf"))
        self.assertEqual(cmd[cmd.index("--host") + 1], "127.0.0.1")

    def test_log_rotation_creates_backup_file(self) -> None:
        from voicebridge.logging_utils import append_log_line

        with tempfile.TemporaryDirectory() as td:
            log_p = Path(td) / "vb.log"
            append_log_line("first line " + ("x" * 120), log_path=log_p, max_bytes=100)
            append_log_line("second line", log_path=log_p, max_bytes=100)
            self.assertTrue(log_p.exists())
            self.assertTrue((Path(td) / "vb.log.1").exists())
            self.assertIn("second line", log_p.read_text(encoding="utf-8"))


class TestLivePreview(unittest.TestCase):
    def test_refresh_and_freshness_helpers(self) -> None:
        from voicebridge.live_preview import is_preview_fresh_enough, should_refresh_preview

        # Too short (< 1.0 s)
        self.assertFalse(should_refresh_preview(8000, 0, 16000))
        # Enough total and delta (>= 0.8 s)
        self.assertTrue(should_refresh_preview(20000, 0, 16000))
        # Too little new audio since last pass
        self.assertFalse(should_refresh_preview(25000, 20000, 16000))

        self.assertTrue(is_preview_fresh_enough(5.2, 5.0, "Привет мир"))
        self.assertFalse(is_preview_fresh_enough(6.0, 5.0, "Привет мир"))
        self.assertFalse(is_preview_fresh_enough(5.2, 5.0, ""))
        # Stops full-buffer re-decode past max_total_sec (regression for 154s -> 22s stall)
        self.assertFalse(should_refresh_preview(16000 * 15, 0, 16000, max_total_sec=12.0))

    def test_worker_keeps_completed_result_when_stop_fires_mid_decode(self) -> None:
        import time as _time
        from voicebridge.live_preview import LivePreviewWorker

        class _StubRec:
            sample_rate = 16000
            is_recording = True

            def buffered_samples(self) -> int:
                return 32000  # 2.0 s

            def snapshot_to_wav(self, p: Path) -> tuple[float, int]:
                p.write_bytes(b"wav")
                return 2.0, 32000

        class _SlowASR:
            def __init__(self) -> None:
                self.started = False

            def transcribe_wav(self, _wav: Path, language: str = "auto") -> ASRResult:
                self.started = True
                _time.sleep(0.15)
                return ASRResult(text="Готовый результат", language=language, duration_sec=2.0)

        with tempfile.TemporaryDirectory() as td:
            asr = _SlowASR()
            worker = LivePreviewWorker(
                recorder=_StubRec(),
                asr=asr,
                wav_path=Path(td) / "prev.wav",
                interval_sec=0.5,
            )
            worker.start()
            deadline = _time.time() + 2.0
            while not asr.started and _time.time() < deadline:
                _time.sleep(0.02)
            self.assertTrue(asr.started)
            text, dur = worker.stop(timeout_sec=1.0)
            self.assertEqual(text, "Готовый результат")
            self.assertAlmostEqual(dur, 2.0, places=2)


class TestThemeQss(unittest.TestCase):
    def test_dark_and_light_tables_define_alternate_row_color(self) -> None:
        from voicebridge.ui.theme import COLOR_SCHEMES, build_qss, get_palette

        for sc_id, _lbl in COLOR_SCHEMES:
            for mode in ("dark", "light"):
                pal = get_palette(mode, sc_id)
                qss = build_qss(mode, sc_id)
                self.assertIn(f"alternate-background-color: {pal.table_alt};", qss)
                if mode == "dark":
                    # Dark mode must never fall back to white stripes
                    self.assertNotEqual(pal.table_alt.lower(), "#ffffff")

    def test_main_window_theme_switch_refreshes_status_badge_and_split_mode(self) -> None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from voicebridge.config import AppSettings, ModeConfig, default_presets
        from voicebridge.ui.main_window import MainWindow
        from voicebridge.ui.theme import get_palette

        QApplication.instance() or QApplication([])
        win = MainWindow(AppSettings(theme="dark", color_scheme="orange"), default_presets(), [])
        try:
            win.set_dictation_state("idle", "Готово за 1.2 с (вставлено).")
            self.assertIn(get_palette("dark", "orange").text, win.asr_state_lbl.styleSheet())
            win.apply_theme("light", "nordic")
            self.assertIn(get_palette("light", "nordic").text, win.asr_state_lbl.styleSheet())

            win.sync_mode(ModeConfig(source_lang="ru", translate_enabled=True, target_lang="en"))
            self.assertTrue(win._doc_split_mode)
            self.assertTrue(win.mode_translate_chk.isChecked())
            win.sync_mode(ModeConfig(source_lang="ru", translate_enabled=False, target_lang="en"))
            self.assertFalse(win._doc_split_mode)
            self.assertFalse(win.mode_translate_chk.isChecked())
        finally:
            win.allow_real_close()
            win.close()

    def test_adaptive_nav_layout_auto_top_left_right(self) -> None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from voicebridge.config import AppSettings, default_presets
        from voicebridge.ui.main_window import MainWindow

        QApplication.instance() or QApplication([])
        win = MainWindow(AppSettings(nav_layout="auto"), default_presets(), [])
        try:
            # Auto: narrow -> top, wide -> left
            win.resize(1100, 680)
            win._apply_nav_layout_for_width()
            self.assertEqual(win._effective_nav_side, "top")
            self.assertFalse(win._top_bar.isHidden())
            self.assertTrue(win._sidebar.isHidden())

            win.resize(1440, 820)
            win._apply_nav_layout_for_width()
            self.assertEqual(win._effective_nav_side, "left")
            self.assertTrue(win._top_bar.isHidden())
            self.assertFalse(win._sidebar.isHidden())
            self.assertEqual(win._sidebar.property("side"), "left")
            self.assertEqual(win._recent_rail.property("side"), "right")

            # Explicit right -> sidebar on right, recent rail moves to left
            win.set_nav_layout("right")
            self.assertEqual(win._effective_nav_side, "right")
            self.assertEqual(win._sidebar.property("side"), "right")
            self.assertEqual(win._recent_rail.property("side"), "left")

            # Explicit top -> stays top even on wide screen
            win.set_nav_layout("top")
            self.assertEqual(win._effective_nav_side, "top")
            self.assertFalse(win._top_bar.isHidden())
            self.assertTrue(win._sidebar.isHidden())
        finally:
            win.allow_real_close()
            win.close()

    def test_statusbar_compute_segment_and_expand_toggle(self) -> None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from voicebridge.config import AppSettings, default_presets
        from voicebridge.ui.main_window import MainWindow

        QApplication.instance() or QApplication([])
        win = MainWindow(AppSettings(llm_backend="cpu"), default_presets(), [])
        try:
            emitted: list[str] = []
            win.compute_mode_changed.connect(emitted.append)

            self.assertTrue(win.btn_compute_cpu.isChecked())
            self.assertEqual(win.btn_compute_cpu.text(), "CPU · 0 VRAM")
            self.assertEqual(win.btn_compute_gpu.text(), "GPU")

            win.btn_compute_gpu.click()
            self.assertEqual(emitted, ["vulkan"])
            self.assertTrue(win.btn_compute_gpu.isChecked())
            self.assertEqual(win.btn_compute_cpu.text(), "CPU")
            self.assertEqual(win.btn_compute_gpu.text(), "GPU · Vulkan")

            win.sync_compute_button("cpu")
            self.assertEqual(emitted, ["vulkan"])  # sync must not re-emit
            self.assertTrue(win.btn_compute_cpu.isChecked())
            self.assertEqual(win.btn_compute_cpu.text(), "CPU · 0 VRAM")

            self.assertEqual(win.btn_srv_expand.text(), "Подробнее ▴")
            win._toggle_srv_details()
            self.assertTrue(win.btn_srv_expand.isChecked())
            self.assertEqual(win.btn_srv_expand.text(), "Скрыть ▾")
        finally:
            win.allow_real_close()
            win.close()

    def test_history_original_button_shows_raw_text_even_when_unchanged(self) -> None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QPushButton

        from voicebridge.config import AppSettings, default_presets
        from voicebridge.storage import HistoryEntry
        from voicebridge.ui.main_window import MainWindow

        QApplication.instance() or QApplication([])
        win = MainWindow(AppSettings(), default_presets(), [])
        try:
            self.assertFalse(win.btn_hist_original.isEnabled())
            entry = HistoryEntry(
                id=1,
                created_at="2026-12-31T10:00:00+00:00",
                raw_text="ну это проверка оригинала",
                dict_text="ну это проверка оригинала",
                final_text="ну это проверка оригинала",
                source_lang="ru",
                target_lang="",
                preset_id="raw",
                preset_name="Raw",
                asr_model="gigaam",
                llm_model="",
                duration_sec=1.0,
            )
            win.sync_history([entry])
            # raw == final: the inline raw box stays hidden, but the button must work
            self.assertTrue(win._hist_raw_box.isHidden())
            self.assertTrue(win.btn_hist_original.isEnabled())

            with patch.object(QDialog, "exec", return_value=0):
                win.btn_hist_original.click()
            dlg = win.findChild(QDialog)
            assert dlg is not None
            view = dlg.findChild(QPlainTextEdit)
            assert view is not None
            self.assertEqual(view.toPlainText(), entry.raw_text)

            copied: list[str] = []
            win.copy_text_requested.connect(copied.append)
            btn_copy = next(
                b for b in dlg.findChildren(QPushButton) if b.text() == "Копировать"
            )
            btn_copy.click()
            self.assertEqual(copied, [entry.raw_text])
            dlg.close()
        finally:
            win.allow_real_close()
            win.close()


class TestSpokenPunctuation(unittest.TestCase):
    def test_ru_phrases_with_prefix_and_spacing(self) -> None:
        from voicebridge.spoken_punctuation import apply_spoken_punctuation

        kw = {"language": "ru", "enabled": True, "prefix": "знак"}
        self.assertEqual(
            apply_spoken_punctuation("привет знак запятая как дела знак вопросительный знак", **kw),
            "привет, как дела?",
        )
        self.assertEqual(
            apply_spoken_punctuation("первое знак точка с запятой второе", **kw),
            "первое; второе",
        )
        self.assertEqual(
            apply_spoken_punctuation("слово знак тире слово", **kw),
            "слово — слово",
        )
        self.assertEqual(
            apply_spoken_punctuation("кое знак дефис как", **kw),
            "кое-как",
        )
        self.assertEqual(
            apply_spoken_punctuation("он сказал знак кавычки привет знак кавычки", **kw),
            'он сказал "привет"',
        )
        self.assertEqual(
            apply_spoken_punctuation("первая знак новая строка вторая знак новый абзац третья", **kw),
            "первая\nвторая\n\nтретья",
        )

    def test_prefix_guard_disabled_and_empty_prefix(self) -> None:
        from voicebridge.spoken_punctuation import apply_spoken_punctuation

        text = "запятая и точка обычные слова"
        self.assertEqual(
            apply_spoken_punctuation(text, language="ru", enabled=True, prefix="знак"), text
        )
        self.assertEqual(
            apply_spoken_punctuation(text, language="ru", enabled=False, prefix="знак"), text
        )
        self.assertEqual(
            apply_spoken_punctuation("привет запятая как дела", language="ru", enabled=True, prefix=""),
            "привет, как дела",
        )

    def test_case_insensitive_idempotent_and_en(self) -> None:
        from voicebridge.spoken_punctuation import apply_spoken_punctuation

        once = apply_spoken_punctuation(
            "привет Знак Запятая мир", language="ru", enabled=True, prefix="знак"
        )
        self.assertEqual(once, "привет, мир")
        self.assertEqual(
            apply_spoken_punctuation(once, language="ru", enabled=True, prefix="знак"), once
        )
        self.assertEqual(
            apply_spoken_punctuation(
                "hello symbol comma how are you symbol question mark",
                language="en",
                enabled=True,
                prefix="symbol",
            ),
            "hello, how are you?",
        )

    def test_pipeline_applies_spoken_punctuation_before_cleanup(self) -> None:
        from voicebridge.config import ModeConfig
        from voicebridge.pipeline import DictationPipeline
        from voicebridge.storage import HistoryStore
        from voicebridge.text_processor import RegexCleanupProcessor

        class _StubASR:
            def transcribe_wav(self, wav_path, language: str = "auto") -> ASRResult:
                return ASRResult(
                    text="ээ привет знак запятая как дела знак вопросительный знак",
                    language=language,
                    model_name="stub",
                    duration_sec=1.0,
                )

        with tempfile.TemporaryDirectory() as td:
            store = HistoryStore(Path(td) / "h.db")
            pipe = DictationPipeline(
                _StubASR(), None, store, processor=RegexCleanupProcessor(), timing_log=False
            )
            mode = ModeConfig(
                source_lang="ru",
                translate_enabled=False,
                cleanup_enabled=True,
                spoken_punctuation_enabled=True,
            )
            res = pipe.process_mode_wav(Path(td) / "x.wav", mode, [])
            self.assertEqual(res.entry.final_text, "Привет, как дела?")


class TestTextStyle(unittest.TestCase):
    def test_casual_drops_only_final_period(self) -> None:
        from voicebridge.text_cleanup import apply_text_style

        self.assertEqual(apply_text_style("Привет, как дела.", "casual"), "Привет, как дела")
        self.assertEqual(apply_text_style("Привет...", "casual"), "Привет...")
        self.assertEqual(apply_text_style("Первое. Второе.", "casual"), "Первое. Второе")
        self.assertEqual(apply_text_style("Привет", "formal"), "Привет")

    def test_very_casual_preserves_urls_decimals_units(self) -> None:
        from voicebridge.text_cleanup import apply_text_style

        src = "Привет, как дела? Ссылка https://x.com/a.b и 3.14, т.е. быстро, 10 KB."
        self.assertEqual(
            apply_text_style(src, "very_casual"),
            "привет как дела ссылка https://x.com/a.b и 3.14 т.е. быстро 10 KB",
        )

    def test_pipeline_applies_text_style_to_final(self) -> None:
        from voicebridge.config import ModeConfig
        from voicebridge.pipeline import DictationPipeline
        from voicebridge.storage import HistoryStore
        from voicebridge.text_processor import RegexCleanupProcessor

        class _StubASR:
            def transcribe_wav(self, wav_path, language: str = "auto") -> ASRResult:
                return ASRResult(
                    text="ээ привет, как дела.",
                    language=language,
                    model_name="stub",
                    duration_sec=1.0,
                )

        with tempfile.TemporaryDirectory() as td:
            store = HistoryStore(Path(td) / "h.db")
            pipe = DictationPipeline(
                _StubASR(), None, store, processor=RegexCleanupProcessor(), timing_log=False
            )
            mode = ModeConfig(
                source_lang="ru",
                translate_enabled=False,
                cleanup_enabled=True,
                text_style="casual",
            )
            res = pipe.process_mode_wav(Path(td) / "x.wav", mode, [])
            self.assertEqual(res.entry.final_text, "Привет, как дела")


if __name__ == "__main__":
    unittest.main()
