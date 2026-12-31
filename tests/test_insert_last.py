from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

import voicebridge.ui.app as appmod
from voicebridge.ui.app import VoiceBridgeController


class TestInsertLast(unittest.TestCase):
    def _dummy(self, busy: bool = False, recording: bool = False, last: str = "текст"):
        return cast(
            VoiceBridgeController,
            SimpleNamespace(
                _busy_dictation=busy,
                recorder=SimpleNamespace(is_recording=recording),
                _last_text=last,
                settings=SimpleNamespace(paste_delay_ms=0),
            ),
        )

    def test_guards_skip_and_normal_paste(self) -> None:
        calls: list[str] = []

        def _fake_paste(text: str, **_kw) -> bool:
            calls.append(text)
            return True

        with patch.object(appmod, "copy_and_optionally_paste", side_effect=_fake_paste):
            VoiceBridgeController.insert_last(self._dummy(busy=True))
            VoiceBridgeController.insert_last(self._dummy(recording=True))
            VoiceBridgeController.insert_last(self._dummy(last=""))
            self.assertEqual(calls, [])

            VoiceBridgeController.insert_last(self._dummy(last="привет"))
            self.assertEqual(calls, ["привет"])


if __name__ == "__main__":
    unittest.main()
