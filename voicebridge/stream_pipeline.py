from __future__ import annotations

import queue
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, cast

from .asr.base import ASRResult
from .config import DictionaryRule, ModeConfig
from .dictionary import apply_dictionary
from .live_preview import is_preview_fresh_enough, should_refresh_preview
from .spoken_punctuation import apply_spoken_punctuation
from .text_cleanup import apply_text_style
from .text_processor import TextProcessor
from .vad_chunker import AudioChunk, VadChunker

# Cap for the single-pass full-audio re-decode on Stop. Longer recordings keep the
# chunk-joined result to bound latency and memory.
FULL_REDECODE_MAX_SEC = 180.0


def join_chunk_texts(parts: list[str]) -> str:
    """Join ordered chunk transcripts/translations cleanly without extra spaces."""
    cleaned = [p.strip() for p in parts if p and p.strip()]
    if not cleaned:
        return ""
    return re.sub(r"\s{2,}", " ", " ".join(cleaned)).strip()


@dataclass
class StreamResult:
    raw_text: str
    dict_text: str
    final_text: str
    dict_hits: int
    asr_ms: int
    mt_ms: int
    audio_sec: float
    asr_model: str
    llm_model: str
    chunk_count: int


class ChunkedStreamSession:
    """Ordered VAD-chunked ASR -> Dictionary/MT streaming pipeline.

    Lifecycle:
    1. `start()` polls `recorder.drain_samples()` and feeds `VadChunker`.
    2. Closed `AudioChunk(seq=0, 1, 2...)` flow strictly FIFO through ASR, releasing
       each chunk's PCM buffer immediately after decode.
    3. Non-empty ASR chunks flow strictly FIFO through Dictionary + `TextProcessor`
       (e.g. background `HY-MT1.5` on Vulkan).
    4. `finish()` drains trailing audio from `recorder.stop_and_drain()`, flushes the
       last chunk, waits for queues, assembles final strings in `seq` order, and
       clears all intermediate buffers.
    """

    def __init__(
        self,
        *,
        recorder,
        asr,
        processor: TextProcessor,
        mode: ModeConfig,
        rules: list[DictionaryRule],
        chunker: VadChunker | None = None,
        on_preview: Callable[[str, str], None] | None = None,
        poll_interval_sec: float = 0.08,
        enable_intra_preview: bool = True,
    ) -> None:
        self._recorder = recorder
        self._asr = asr
        self._processor = processor
        self._mode = mode
        self._rules = list(rules)
        self._sample_rate = int(getattr(recorder, "sample_rate", 16000))
        self._chunker = chunker or VadChunker(sample_rate=self._sample_rate)
        self._on_preview = on_preview
        self._poll_interval_sec = max(0.03, float(poll_interval_sec))
        self._enable_intra_preview = bool(enable_intra_preview)

        self._chunker_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._stop_event = threading.Event()

        self._asr_queue: queue.Queue[AudioChunk | None] = queue.Queue()
        self._mt_queue: queue.Queue[tuple[int, str] | None] = queue.Queue()

        self._poll_thread: threading.Thread | None = None
        self._asr_thread: threading.Thread | None = None
        self._mt_thread: threading.Thread | None = None

        self._total_samples = 0
        self._chunk_count = 0
        self._asr_ms = 0
        self._mt_ms = 0
        self._dict_hits = 0
        self._asr_model = ""
        self._llm_model = ""
        self._error: Exception | None = None

        self._raw_parts: dict[int, str] = {}
        self._dict_parts: dict[int, str] = {}
        self._final_parts: dict[int, str] = {}

        self._open_preview_seq = -1
        self._open_preview_samples = 0
        self._open_preview_dur = 0.0
        self._open_preview_text = ""
        self._open_preview_ms = 0

        # Full recording kept for a single-pass re-decode on Stop (non-translation only),
        # so final punctuation/casing span the whole utterance instead of per-chunk fragments.
        # None = recording exceeded FULL_REDECODE_MAX_SEC; keep the chunk-joined result.
        self._full_audio_parts: list | None = []
        self._full_audio_samples = 0

    def start(self) -> None:
        if self._poll_thread is not None and self._poll_thread.is_alive():
            return
        self._stop_event.clear()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._asr_thread = threading.Thread(target=self._asr_loop, daemon=True)
        self._mt_thread = threading.Thread(target=self._mt_loop, daemon=True)
        self._asr_thread.start()
        self._mt_thread.start()
        self._poll_thread.start()

    def _transcribe_samples(self, samples, sample_rate: int) -> ASRResult:
        fn = getattr(self._asr, "transcribe_samples", None)
        if callable(fn):
            return cast(ASRResult, fn(samples, sample_rate, language=self._mode.source_lang))
        raise RuntimeError("ASR провайдер не поддерживает transcribe_samples")

    def _emit_preview(self) -> None:
        if self._on_preview is None:
            return
        with self._state_lock:
            raw_list = [self._raw_parts[k] for k in sorted(self._raw_parts)]
            if self._open_preview_text and self._open_preview_seq not in self._raw_parts:
                raw_list.append(self._open_preview_text)
            raw_joined = join_chunk_texts(raw_list)
            final_joined = join_chunk_texts(
                [self._final_parts[k] for k in sorted(self._final_parts)]
            )
        if raw_joined or final_joined:
            self._on_preview(raw_joined, final_joined)

    def _collect_full_audio(self, block) -> None:
        if self._full_audio_parts is None:
            return
        self._full_audio_parts.append(block)
        self._full_audio_samples += len(block)
        if self._full_audio_samples > int(FULL_REDECODE_MAX_SEC * self._sample_rate):
            self._full_audio_parts = None

    def _poll_loop(self) -> None:
        while not self._stop_event.wait(self._poll_interval_sec):
            if not getattr(self._recorder, "is_recording", False):
                break
            block = self._recorder.drain_samples()
            if block is None or len(block) == 0:
                continue
            self._collect_full_audio(block)
            with self._chunker_lock:
                self._total_samples += len(block)
                closed = self._chunker.feed(block)
            for ch in closed:
                self._asr_queue.put(ch)

    def _try_intra_chunk_preview(self) -> None:
        if not self._enable_intra_preview or self._on_preview is None:
            return
        with self._chunker_lock:
            snap = self._chunker.snapshot_open_samples()
        if snap is None:
            return
        open_samples, n_samples, open_seq = snap
        last_n = self._open_preview_samples if self._open_preview_seq == open_seq else 0
        if not should_refresh_preview(n_samples, last_n, self._sample_rate):
            return
        t0 = time.perf_counter()
        try:
            res = self._transcribe_samples(open_samples, self._sample_rate)
            text = res.text.strip()
        except Exception:
            return
        finally:
            del open_samples
        elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
        if text:
            with self._state_lock:
                self._open_preview_seq = open_seq
                self._open_preview_samples = n_samples
                self._open_preview_dur = n_samples / float(self._sample_rate)
                self._open_preview_text = text
                self._open_preview_ms = elapsed_ms
                if res.model_name and not self._asr_model:
                    self._asr_model = res.model_name
            self._emit_preview()

    def _asr_loop(self) -> None:
        try:
            while True:
                try:
                    chunk = self._asr_queue.get(timeout=0.35)
                except queue.Empty:
                    if not self._stop_event.is_set():
                        self._try_intra_chunk_preview()
                    continue

                if chunk is None:
                    break

                try:
                    if chunk.samples is None or len(chunk.samples) == 0:
                        continue
                    self._chunk_count += 1
                    reused = (
                        chunk.seq == self._open_preview_seq
                        and is_preview_fresh_enough(
                            chunk.duration_sec,
                            self._open_preview_dur,
                            self._open_preview_text,
                            max_gap_sec=0.35,
                        )
                    )
                    if reused:
                        text = self._open_preview_text
                        elapsed_ms = self._open_preview_ms
                        model_name = self._asr_model
                    else:
                        t0 = time.perf_counter()
                        res = self._transcribe_samples(chunk.samples, chunk.sample_rate)
                        elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
                        text = res.text.strip()
                        model_name = res.model_name
                except Exception as exc:
                    with self._state_lock:
                        if self._error is None:
                            self._error = exc
                    continue
                finally:
                    chunk.release()

                with self._state_lock:
                    self._asr_ms += elapsed_ms
                    if model_name:
                        self._asr_model = model_name
                    self._raw_parts[chunk.seq] = text
                    if self._open_preview_seq <= chunk.seq:
                        self._open_preview_text = ""
                self._emit_preview()

                if text:
                    self._mt_queue.put((chunk.seq, text))
                else:
                    with self._state_lock:
                        self._dict_parts[chunk.seq] = ""
                        self._final_parts[chunk.seq] = ""
        finally:
            self._mt_queue.put(None)

    def _mt_loop(self) -> None:
        while True:
            item = self._mt_queue.get()
            if item is None:
                break
            seq, raw_chunk = item
            try:
                raw_chunk = apply_spoken_punctuation(
                    raw_chunk,
                    language=self._mode.source_lang,
                    enabled=self._mode.spoken_punctuation_enabled,
                    prefix=self._mode.spoken_punctuation_prefix,
                )
                dict_chunk, hits = (
                    apply_dictionary(raw_chunk, self._rules)
                    if self._mode.use_dictionary
                    else (raw_chunk, 0)
                )
                t0 = time.perf_counter()
                processed, llm_model = self._processor.process(
                    dict_chunk, self._mode, self._rules
                )
                elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
                final_chunk = processed.strip() or dict_chunk
            except Exception as exc:
                with self._state_lock:
                    if self._error is None:
                        self._error = exc
                continue

            with self._state_lock:
                self._dict_hits += hits
                self._mt_ms += elapsed_ms
                if llm_model:
                    self._llm_model = llm_model
                self._dict_parts[seq] = dict_chunk
                self._final_parts[seq] = final_chunk
            if self._mode.translate_enabled:
                self._emit_preview()

    def finish(self) -> StreamResult:
        """Stop recording, drain remaining audio, await workers, and clean up all chunks."""
        self._stop_event.set()
        if self._poll_thread is not None and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=2.0)

        tail = self._recorder.stop_and_drain()
        with self._chunker_lock:
            if tail is not None and len(tail) > 0:
                self._collect_full_audio(tail)
                self._total_samples += len(tail)
                for ch in self._chunker.feed(tail):
                    self._asr_queue.put(ch)
            del tail
            final_chunk = self._chunker.flush()
        if final_chunk is not None:
            self._asr_queue.put(final_chunk)

        self._asr_queue.put(None)
        if self._asr_thread is not None and self._asr_thread.is_alive():
            self._asr_thread.join()
        if self._mt_thread is not None and self._mt_thread.is_alive():
            self._mt_thread.join()

        try:
            with self._state_lock:
                if self._error is not None:
                    raise self._error
                audio_sec = self._total_samples / float(self._sample_rate)
                keys = sorted(self._raw_parts)
                raw_text = join_chunk_texts([self._raw_parts[k] for k in keys])
                dict_text = join_chunk_texts(
                    [self._dict_parts.get(k, "") for k in keys]
                )
                final_text = join_chunk_texts(
                    [self._final_parts.get(k, "") for k in keys]
                )
                dict_hits = self._dict_hits
                asr_ms = self._asr_ms
                mt_ms = self._mt_ms
                asr_model = self._asr_model
                llm_model = self._llm_model
                chunk_count = self._chunk_count

            # Single-pass re-decode of the whole recording: the model sees the full
            # utterance, so punctuation/casing follow real sentence boundaries instead
            # of per-chunk fragments. Optional enhancement: on any failure or empty
            # result keep the chunk-joined text.
            if (
                self._full_audio_parts
                and chunk_count > 1
                and audio_sec <= FULL_REDECODE_MAX_SEC
                and not self._mode.translate_enabled
                and not llm_model
            ):
                try:
                    import numpy as np

                    full_samples = np.concatenate(self._full_audio_parts, axis=0)
                    t0 = time.perf_counter()
                    res = self._transcribe_samples(full_samples, self._sample_rate)
                    asr_ms += int(round((time.perf_counter() - t0) * 1000))
                    full_raw = res.text.strip()
                    if full_raw:
                        raw_text = full_raw
                        if res.model_name:
                            asr_model = res.model_name
                except Exception:
                    pass

            # For non-LLM paths (no translation and no instruct LLM), re-run dictionary
            # + 0 ms regex cleanup on the joined or fully re-decoded text so cross-pause
            # matches also work.
            if raw_text and not self._mode.translate_enabled and not llm_model:
                raw_text = apply_spoken_punctuation(
                    raw_text,
                    language=self._mode.source_lang,
                    enabled=self._mode.spoken_punctuation_enabled,
                    prefix=self._mode.spoken_punctuation_prefix,
                )
                dict_text, dict_hits = (
                    apply_dictionary(raw_text, self._rules)
                    if self._mode.use_dictionary
                    else (raw_text, 0)
                )
                t0 = time.perf_counter()
                processed, llm_model = self._processor.process(
                    dict_text, self._mode, self._rules
                )
                mt_ms += int(round((time.perf_counter() - t0) * 1000))
                final_text = processed.strip() or dict_text

            return StreamResult(
                raw_text=raw_text,
                dict_text=dict_text,
                final_text=apply_text_style(final_text or dict_text or raw_text, self._mode.text_style),
                dict_hits=dict_hits,
                asr_ms=asr_ms,
                mt_ms=mt_ms,
                audio_sec=audio_sec,
                asr_model=asr_model or "sherpa-onnx (stream)",
                llm_model=llm_model,
                chunk_count=chunk_count,
            )
        finally:
            self.cleanup()

    def cleanup(self) -> None:
        """Discard all intermediate chunk buffers, dicts, and queued audio."""
        self._stop_event.set()
        with self._chunker_lock:
            self._chunker.clear()
        while True:
            try:
                item = self._asr_queue.get_nowait()
                if item is not None:
                    item.release()
            except queue.Empty:
                break
        while True:
            try:
                self._mt_queue.get_nowait()
            except queue.Empty:
                break
        with self._state_lock:
            self._raw_parts.clear()
            self._dict_parts.clear()
            self._final_parts.clear()
            self._open_preview_text = ""
            self._open_preview_samples = 0
            self._open_preview_dur = 0.0
            self._full_audio_parts = None
            self._full_audio_samples = 0
