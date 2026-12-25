from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import DictionaryRule, ModeConfig, Preset
from .dictionary import apply_dictionary
from .llm_server import LLMServerManager
from .logging_utils import append_log_line
from .storage import HistoryEntry, HistoryStore
from .text_processor import LocalLlamaProcessor, TextProcessor


def _append_timing_log(
    *,
    asr_ms: int,
    mt_ms: int,
    audio_sec: float,
    asr_model: str,
    llm_model: str,
) -> None:
    """Append metadata-only latency timings (no dictation text) with 2 MB rotation."""
    append_log_line(
        f"audio={audio_sec:.2f}s | asr={asr_ms}ms ({asr_model}) | "
        f"mt={mt_ms}ms ({llm_model or 'none'})"
    )


@dataclass
class PipelineResult:
    entry: HistoryEntry
    dict_hits: int
    asr_ms: int = 0
    mt_ms: int = 0


class DictationPipeline:
    """Runs ASR -> Custom Dictionary -> Regex/LLM cleanup & translation -> History."""

    def __init__(
        self,
        asr,
        llm: LLMServerManager,
        history: HistoryStore,
        *,
        processor: TextProcessor | None = None,
        timing_log: bool = True,
    ) -> None:
        self.asr = asr
        self.llm = llm
        self.history = history
        self.processor: TextProcessor = processor or LocalLlamaProcessor(llm)
        self.timing_log = timing_log

    def process_mode_wav(
        self,
        wav_path: Path,
        mode: ModeConfig,
        rules: list[DictionaryRule],
        *,
        on_stage: Callable[[str], None] | None = None,
        prefetched_text: str | None = None,
        prefetched_duration_sec: float = 0.0,
        prefetched_model_name: str = "",
    ) -> PipelineResult:
        """Primary v0.2 flow driven by (source_lang, translate_enabled, target_lang, cleanup_enabled)."""
        if prefetched_text is not None and prefetched_text.strip():
            asr_ms = 0
            raw_text = prefetched_text.strip()
            asr_model_name = prefetched_model_name or "live-preview"
            duration_sec = prefetched_duration_sec
        else:
            if on_stage:
                on_stage("transcribing")
            t_asr = time.perf_counter()
            asr_res = self.asr.transcribe_wav(wav_path, language=mode.source_lang)
            asr_ms = int(round((time.perf_counter() - t_asr) * 1000))
            raw_text = asr_res.text.strip()
            asr_model_name = asr_res.model_name
            duration_sec = asr_res.duration_sec
        if not raw_text:
            raise ValueError("Речь не распознана (пустая запись)")

        dict_text, hits = (
            apply_dictionary(raw_text, rules) if mode.use_dictionary else (raw_text, 0)
        )

        if on_stage and mode.translate_enabled:
            on_stage("translating")
        t_mt = time.perf_counter()
        final_text, llm_model = self.processor.process(dict_text, mode, rules)
        mt_ms = int(round((time.perf_counter() - t_mt) * 1000))
        final_text = final_text.strip() or dict_text

        if self.timing_log:
            _append_timing_log(
                asr_ms=asr_ms,
                mt_ms=mt_ms,
                audio_sec=duration_sec,
                asr_model=asr_model_name,
                llm_model=llm_model,
            )

        preset_like = mode.to_preset()
        entry = self.history.add(
            raw_text=raw_text,
            dict_text=dict_text,
            final_text=final_text,
            source_lang=mode.source_lang,
            target_lang=mode.effective_target_lang,
            preset_id=preset_like.id,
            preset_name=preset_like.name,
            asr_model=asr_model_name,
            llm_model=llm_model,
            duration_sec=duration_sec,
        )
        return PipelineResult(entry=entry, dict_hits=hits, asr_ms=asr_ms, mt_ms=mt_ms)

    def process_wav(
        self,
        wav_path: Path,
        preset: Preset,
        rules: list[DictionaryRule],
        *,
        on_stage: Callable[[str], None] | None = None,
    ) -> PipelineResult:
        """Backward-compatible preset-driven dictation pipeline."""
        if on_stage:
            on_stage("transcribing")
        asr_res = self.asr.transcribe_wav(wav_path, language=preset.source_lang)
        raw_text = asr_res.text.strip()
        if not raw_text:
            raise ValueError("Речь не распознана (пустая запись)")

        dict_text, hits = (
            apply_dictionary(raw_text, rules) if preset.use_dictionary else (raw_text, 0)
        )

        llm_model = ""
        if preset.use_llm:
            if on_stage:
                on_stage("translating")
            is_same = preset.target_lang in ("", "same") or preset.target_lang == preset.source_lang
            mode = ModeConfig(
                source_lang=preset.source_lang,
                translate_enabled=not is_same,
                target_lang="en" if is_same else preset.target_lang,
                cleanup_enabled=True,
                style_prompt=preset.system_prompt,
                temperature=preset.temperature,
                use_dictionary=preset.use_dictionary,
            )
            final_text, llm_model = self.processor.process(dict_text, mode, rules)
            final_text = final_text.strip() or dict_text
        else:
            final_text = dict_text

        entry = self.history.add(
            raw_text=raw_text,
            dict_text=dict_text,
            final_text=final_text,
            source_lang=preset.source_lang,
            target_lang=preset.target_lang,
            preset_id=preset.id,
            preset_name=preset.name,
            asr_model=asr_res.model_name,
            llm_model=llm_model,
            duration_sec=asr_res.duration_sec,
        )
        return PipelineResult(entry=entry, dict_hits=hits)

    def rerun_text(
        self,
        entry: HistoryEntry,
        preset: Preset,
        rules: list[DictionaryRule],
        *,
        save_as_new: bool = False,
    ) -> PipelineResult:
        """Re-apply dictionary & preset/mode to an already-transcribed history entry."""
        dict_text, hits = (
            apply_dictionary(entry.raw_text, rules)
            if preset.use_dictionary
            else (entry.raw_text, 0)
        )

        llm_model = ""
        if preset.use_llm:
            is_same = preset.target_lang in ("", "same") or preset.target_lang == preset.source_lang
            mode = ModeConfig(
                source_lang=preset.source_lang,
                translate_enabled=not is_same,
                target_lang="en" if is_same else preset.target_lang,
                cleanup_enabled=True,
                style_prompt=preset.system_prompt,
                temperature=preset.temperature,
                use_dictionary=preset.use_dictionary,
            )
            final_text, llm_model = self.processor.process(dict_text, mode, rules)
            final_text = final_text.strip() or dict_text
        else:
            final_text = dict_text

        if save_as_new:
            new_entry = self.history.add(
                raw_text=entry.raw_text,
                dict_text=dict_text,
                final_text=final_text,
                source_lang=preset.source_lang,
                target_lang=preset.target_lang,
                preset_id=preset.id,
                preset_name=preset.name,
                asr_model=entry.asr_model,
                llm_model=llm_model,
                duration_sec=entry.duration_sec,
            )
            return PipelineResult(entry=new_entry, dict_hits=hits)

        self.history.update_result(
            entry.id,
            dict_text=dict_text,
            final_text=final_text,
            preset_id=preset.id,
            preset_name=preset.name,
            target_lang=preset.target_lang,
            llm_model=llm_model,
        )
        updated = self.history.get(entry.id) or entry
        return PipelineResult(entry=updated, dict_hits=hits)
