from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from voicebridge.asr.base import WordTimestamp
from voicebridge.subtitles import (
    build_cues,
    parse_srt,
    srt_to_ass,
    validate_srt_pair,
    write_srt,
)


class TestSubtitles(unittest.TestCase):
    def test_build_cues_srt_ass_and_validate(self) -> None:
        words = [
            WordTimestamp("Hello", 0.0, 0.4),
            WordTimestamp("world.", 0.45, 0.9),
            WordTimestamp("This", 1.8, 2.0),
            WordTimestamp("is", 2.05, 2.2),
            WordTimestamp("a", 2.25, 2.3),
            WordTimestamp("test.", 2.35, 2.8),
        ]
        cues = build_cues(words)
        self.assertGreaterEqual(len(cues), 1)
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "sample.en.srt"
            dst = Path(td) / "sample.ru.srt"
            ass = Path(td) / "sample.ru.ass"
            write_srt(cues, src)
            rows = parse_srt(src)
            self.assertEqual(len(rows), len(cues))
            write_srt([(s, e, "Привет мир") for s, e, _ in cues], dst)
            self.assertEqual(validate_srt_pair(src, dst), [])
            count = srt_to_ass(dst, ass)
            self.assertEqual(count, len(cues))
            content = ass.read_text(encoding="utf-8")
            self.assertIn("Dialogue: 0,", content)
            self.assertIn("Привет мир", content)


if __name__ == "__main__":
    unittest.main()
