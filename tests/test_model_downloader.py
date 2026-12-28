from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from voicebridge.config import AppSettings
from voicebridge.model_downloader import (
    MODEL_CATALOG,
    apply_downloaded_models_to_settings,
    delete_model,
    format_size_mb,
    get_model_spec,
    has_any_asr_model,
    is_model_installed,
    safe_extract_tar_bz2,
    validate_download_url,
)


class TestModelDownloader(unittest.TestCase):
    def test_catalog_has_international_parakeet_default_and_valid_urls(self) -> None:
        defaults = [s.id for s in MODEL_CATALOG if s.default_checked]
        self.assertEqual(defaults, ["parakeet_v3"])
        for spec in MODEL_CATALOG:
            if spec.url:
                validate_download_url(spec.url)
        self.assertEqual(format_size_mb(241), "~241 МБ")
        self.assertEqual(format_size_mb(1820), "~1.78 ГБ")

    def test_validate_download_url_blocks_http_and_untrusted_hosts(self) -> None:
        with self.assertRaises(ValueError):
            validate_download_url("http://github.com/a/b")
        with self.assertRaises(ValueError):
            validate_download_url("https://evil.example.com/model.tar.bz2")
        validate_download_url("https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF/resolve/main/m.gguf")

    def test_is_model_installed_and_has_any_asr_model(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            models_dir = Path(td)
            empty_s = AppSettings(
                gigaam_model_dir=str(models_dir / "gigaam-v4-e2e-rnnt"),
                sherpa_parakeet_dir=str(models_dir / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"),
                sherpa_whisper_dir=str(models_dir / "sherpa-onnx-whisper-turbo"),
                whisper_cli_exe=str(models_dir / "missing.exe"),
                whisper_model_path=str(models_dir / "missing.bin"),
                parakeet_model_path="",
            )
            self.assertFalse(has_any_asr_model(empty_s, models_dir))

            g_dir = models_dir / "gigaam-v4-e2e-rnnt"
            g_dir.mkdir()
            (g_dir / "encoder.int8.onnx").write_bytes(b"onnx")
            self.assertTrue(is_model_installed(get_model_spec("gigaam_v4"), models_dir))
            self.assertTrue(has_any_asr_model(empty_s, models_dir))

            # Parakeet needs both *.onnx and *tokens*.txt
            p_dir = models_dir / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
            p_dir.mkdir()
            (p_dir / "encoder.int8.onnx").write_bytes(b"onnx")
            self.assertFalse(is_model_installed(get_model_spec("parakeet_v3"), models_dir))
            (p_dir / "tokens.txt").write_text("a\n", encoding="utf-8")
            self.assertTrue(is_model_installed(get_model_spec("parakeet_v3"), models_dir))

    def test_safe_extract_tar_bz2_extracts_valid_and_blocks_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            good_arc = root / "good.tar.bz2"
            with tarfile.open(good_arc, "w:bz2") as tf:
                data = b"model-bytes"
                info = tarfile.TarInfo("my-model/encoder.int8.onnx")
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            out_dir = safe_extract_tar_bz2(good_arc, root / "out", "my-model")
            self.assertTrue((out_dir / "encoder.int8.onnx").is_file())

            bad_arc = root / "bad.tar.bz2"
            with tarfile.open(bad_arc, "w:bz2") as tf:
                data = b"pwn"
                info = tarfile.TarInfo("../escape.txt")
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            with self.assertRaises(ValueError):
                safe_extract_tar_bz2(bad_arc, root / "out2", "my-model")

    def test_apply_downloaded_models_sets_paths_and_smart_auto_default(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            models_dir = Path(td)
            g_dir = models_dir / "gigaam-v4-e2e-rnnt"
            g_dir.mkdir()
            (g_dir / "encoder.int8.onnx").write_bytes(b"onnx")

            base_s = AppSettings(
                asr_provider="parakeet",
                asr_auto_default="parakeet",
                gigaam_model_dir=str(models_dir / "missing_gigaam"),
                sherpa_parakeet_dir=str(models_dir / "missing_parakeet"),
                sherpa_whisper_dir=str(models_dir / "missing_whisper"),
            )
            # Only GigaAM installed -> Auto defaults to gigaam and provider switches to auto
            updated = apply_downloaded_models_to_settings(
                base_s, models_dir, newly_downloaded_ids={"gigaam_v4"}
            )
            self.assertEqual(updated.asr_provider, "auto")
            self.assertEqual(updated.asr_auto_default, "gigaam")
            self.assertEqual(updated.gigaam_model_dir, str(g_dir))

            # When Parakeet is also installed alongside GigaAM, existing parakeet default stays
            p_dir = models_dir / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
            p_dir.mkdir()
            (p_dir / "encoder.int8.onnx").write_bytes(b"onnx")
            (p_dir / "tokens.txt").write_text("a\n", encoding="utf-8")
            updated_both = apply_downloaded_models_to_settings(
                base_s, models_dir, newly_downloaded_ids={"parakeet_v3", "gigaam_v4"}
            )
            self.assertEqual(updated_both.asr_auto_default, "parakeet")
            self.assertEqual(updated_both.sherpa_parakeet_dir, str(p_dir))

    def test_model_manager_dialog_renders_empty_and_installed_offscreen(self) -> None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from voicebridge.ui.model_wizard import ModelManagerDialog

        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            models_dir = Path(td)
            dlg = ModelManagerDialog(models_dir=models_dir, theme="dark", first_run=True)
            self.assertEqual([s.id for s in dlg.selected_pending_specs()], ["parakeet_v3"])
            self.assertTrue(dlg.btn_download.isEnabled())
            dlg.close()

            g_dir = models_dir / "gigaam-v4-e2e-rnnt"
            g_dir.mkdir()
            (g_dir / "encoder.int8.onnx").write_bytes(b"onnx")
            dlg2 = ModelManagerDialog(models_dir=models_dir, theme="light", first_run=False)
            self.assertEqual(dlg2.selected_pending_specs(), [])
            self.assertFalse(dlg2.btn_download.isEnabled())
            self.assertFalse(dlg2._delete_buttons["gigaam_v4"].isHidden())
            self.assertTrue(dlg2._delete_buttons["parakeet_v3"].isHidden())
            dlg2.close()

    def test_delete_model_removes_dir_and_file_safely(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            models_dir = Path(td)
            g_spec = get_model_spec("gigaam_v4")
            h_spec = get_model_spec("hymt_18b")
            self.assertFalse(delete_model(g_spec, models_dir))

            g_dir = models_dir / g_spec.target_rel
            g_dir.mkdir()
            (g_dir / "encoder.int8.onnx").write_bytes(b"onnx")
            self.assertTrue(delete_model(g_spec, models_dir))
            self.assertFalse(g_dir.exists())

            h_file = models_dir / h_spec.target_rel
            h_file.write_bytes(b"0" * 1024)
            self.assertTrue(delete_model(h_spec, models_dir))
            self.assertFalse(h_file.exists())


if __name__ == "__main__":
    unittest.main()
