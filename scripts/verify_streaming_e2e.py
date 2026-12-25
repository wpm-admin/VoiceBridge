"""Real-audio functional E2E test for ChunkedStreamSession + VadChunker + Parakeet v3.

Synthesizes real spoken phrases via Windows System.Speech TTS (normal volume + a quiet
post-pause phrase simulating soft microphone input), then compares:
1) Single-shot Parakeet v3 on the full audio (baseline)
2) Real-time block-by-block ChunkedStreamSession + VadChunker + Parakeet v3

Verifies zero dropped phrases (including the quiet post-pause segment) and strict order.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from voicebridge.asr.sherpa import SherpaOnnxProvider  # noqa: E402
from voicebridge.config import MODELS_DIR, ModeConfig  # noqa: E402
from voicebridge.stream_pipeline import ChunkedStreamSession  # noqa: E402
from voicebridge.text_processor import RegexCleanupProcessor  # noqa: E402
from voicebridge.vad_chunker import VadChunker  # noqa: E402


def _synth_tts_pcm16(text: str, wav_path: Path, prefer_lang: str = "ru") -> np.ndarray:
    """Use Windows System.Speech to synthesize 16 kHz mono int16 speech."""
    ps_script = rf"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = $s.GetInstalledVoices() | ForEach-Object {{ $_.VoiceInfo }}
$chosen = $voices | Where-Object {{ $_.Culture.TwoLetterISOLanguageName -eq '{prefer_lang}' }} | Select-Object -First 1
if (-not $chosen) {{ $chosen = $voices | Select-Object -First 1 }}
if ($chosen) {{ $s.SelectVoice($chosen.Name) }}
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$s.SetOutputToWaveFile('{str(wav_path).replace("'", "''")}', $fmt)
$s.Speak('{text.replace("'", "''")}')
$s.Dispose()
Write-Output ($chosen.Culture.TwoLetterISOLanguageName)
"""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=True,
    )
    with wave.open(str(wav_path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    _ = res.stdout.strip()
    return np.frombuffer(raw, dtype=np.int16).copy()


def _detect_ru_voice() -> bool:
    ps = "Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; $v=$s.GetInstalledVoices() | Where-Object {$_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'ru'}; if($v){'YES'}else{'NO'}"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, check=True)
    return "YES" in out.stdout


class _BlockRecorder:
    sample_rate = 16000

    def __init__(self, blocks: list[np.ndarray], interval_sec: float = 0.03) -> None:
        self._lock = threading.Lock()
        self._pending = list(blocks)
        self._ready: list[np.ndarray] = []
        self._interval = interval_sec
        self.is_recording = True
        self._feeder = threading.Thread(target=self._feed_loop, daemon=True)

    def start_feed(self) -> None:
        self._feeder.start()

    def _feed_loop(self) -> None:
        while self._pending:
            blk = self._pending.pop(0)
            with self._lock:
                self._ready.append(blk)
            time.sleep(self._interval)

    def wait_fed(self) -> None:
        self._feeder.join(timeout=30.0)

    def drain_samples(self):
        with self._lock:
            if not self._ready:
                return None
            out = np.concatenate(self._ready, axis=0)
            self._ready.clear()
            return out

    def stop_and_drain(self):
        with self._lock:
            self.is_recording = False
            if not self._ready:
                return None
            out = np.concatenate(self._ready, axis=0)
            self._ready.clear()
            return out


def main() -> int:
    parakeet_dir = MODELS_DIR / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
    if not parakeet_dir.exists():
        print(f"SKIP: Parakeet model not found at {parakeet_dir}")
        return 0

    use_ru = _detect_ru_voice()
    if use_ru:
        phrases = [
            ("Первая тестовая фраза для проверки диктовки.", ["первая", "диктовки"], 1.0),
            ("Вторая короткая пауза и проверка очереди.", ["вторая", "очереди"], 1.0),
            ("Третья очень тихая фраза после паузы не должна пропасть.", ["третья", "пропасть"], 0.10),
            ("Четвертая финальная проверка сборки результата.", ["четвертая", "результата"], 1.0),
        ]
        lang_hint = "ru"
    else:
        phrases = [
            ("First test sentence for dictation streaming check.", ["first", "dictation"], 1.0),
            ("Second phrase after a short pause in the queue.", ["second", "queue"], 1.0),
            ("Third very quiet sentence after pause must never disappear.", ["third", "disappear"], 0.10),
            ("Fourth final verification of assembled output.", ["fourth", "assembled"], 1.0),
        ]
        lang_hint = "en"

    asr = SherpaOnnxProvider(parakeet_dir=parakeet_dir)
    asr.load()

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        segments: list[np.ndarray] = []
        sil = np.zeros(int(0.95 * 16000), dtype=np.int16)
        for idx, (text, _kw, gain) in enumerate(phrases):
            pcm = _synth_tts_pcm16(text, td_path / f"p{idx}.wav", prefer_lang=lang_hint)
            if gain != 1.0:
                pcm = np.clip(pcm.astype(np.float32) * gain, -32767, 32767).astype(np.int16)
            rms = float(np.sqrt(np.mean((pcm.astype(np.float32) / 32768.0) ** 2)))
            print(f"  Phrase {idx} ({len(pcm)/16000:.2f}s, rms={rms:.5f}): {text}")
            segments.append(pcm)
            segments.append(sil)

        full_audio = np.concatenate(segments, axis=0)
        t0 = time.perf_counter()
        ref = asr.transcribe_samples(full_audio, 16000, language="auto")
        ref_ms = int((time.perf_counter() - t0) * 1000)
        print(f"\n[Reference single-shot] ({ref_ms}ms): {ref.text}")

        blocks = [full_audio[i : i + 1024] for i in range(0, len(full_audio), 1024)]
        rec = _BlockRecorder(blocks, interval_sec=0.015)
        previews: list[tuple[str, str]] = []
        session = ChunkedStreamSession(
            recorder=rec,
            asr=asr,
            processor=RegexCleanupProcessor(),
            mode=ModeConfig(source_lang="auto", translate_enabled=False, cleanup_enabled=True),
            rules=[],
            chunker=VadChunker(sample_rate=16000),
            on_preview=lambda r, f: previews.append((r, f)),
            poll_interval_sec=0.04,
            enable_intra_preview=True,
        )
        session.start()
        rec.start_feed()
        rec.wait_fed()
        time.sleep(0.15)
        t1 = time.perf_counter()
        stream_res = session.finish()
        finish_wait_ms = int((time.perf_counter() - t1) * 1000)

        print(
            f"[Chunked streaming] ({stream_res.chunk_count} chunks, total_asr={stream_res.asr_ms}ms, "
            f"stop_wait={finish_wait_ms}ms, previews={len(previews)}): {stream_res.raw_text}"
        )

        low = stream_res.raw_text.lower()
        last_pos = -1
        missing: list[str] = []
        for _text, kws, _gain in phrases:
            for kw in kws:
                pos = low.find(kw, last_pos + 1)
                if pos < 0:
                    missing.append(kw)
                else:
                    last_pos = pos

        if missing:
            print(f"FAIL: Missing or out-of-order keywords: {missing}")
            return 1
        print("E2E_STREAMING_PASS: all normal + quiet post-pause phrases preserved in exact order.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
