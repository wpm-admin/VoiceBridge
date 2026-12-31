from __future__ import annotations

import unittest

from voicebridge.config import MODELS_DIR, DictionaryRule
from voicebridge.dictionary import hotwords_from_rules


class TestHotwordsFromRules(unittest.TestCase):
    def test_build_dedup_disable_cap_and_phrase(self) -> None:
        rules = [
            DictionaryRule(heard=["войс бридж"], replace_with="Voice Bridge"),
            DictionaryRule(heard=["x"], replace_with="voice bridge"),
            DictionaryRule(heard=["y"], replace_with="sherpa"),
            DictionaryRule(heard=["z"], replace_with="off", enabled=False),
            DictionaryRule(heard=["w"], replace_with="  "),
        ]
        self.assertEqual(hotwords_from_rules(rules), "Voice/Bridge sherpa")
        self.assertEqual(hotwords_from_rules(rules, max_terms=1), "Voice/Bridge")
        self.assertEqual(hotwords_from_rules([]), "")


class TestParakeetHotwordsReal(unittest.TestCase):
    def test_hotwords_beam_recognition_on_test_wav(self) -> None:
        from voicebridge.asr.sherpa import SherpaOnnxProvider

        model_dir = MODELS_DIR / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
        wav = model_dir / "test_wavs" / "en.wav"
        if not wav.exists():
            self.skipTest("Parakeet model / test wav not installed")
        prov = SherpaOnnxProvider(parakeet_dir=model_dir, num_threads=4)
        try:
            prov.set_hotwords("country")
            res = prov.transcribe_wav(wav, language="en")
            self.assertIn("country", res.text.lower())
        finally:
            prov.close()


if __name__ == "__main__":
    unittest.main()
