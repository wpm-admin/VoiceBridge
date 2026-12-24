from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .asr.manager import ASRManager
from .config import DictionaryRule, Preset
from .dictionary import apply_dictionary
from .llm_server import LLMServerManager
from .storage import HistoryEntry, HistoryStore


@dataclass
class PipelineResult:
    entry: HistoryEntry
    dict_hits: int


class DictationPipeline:
    """Runs ASR -> Custom Dictionary -> LLM cleanup/translation -> History."""

    def __init__(
        self,
        asr: ASRManager,
        llm: LLMServerManager,
        history: HistoryStore,
    ) -> None:
        self.asr = asr
        self.llm = llm
        self.history = history

    def process_wav(
        self,
        wav_path: Path,
        preset: Preset,
        rules: list[DictionaryRule],
        *,
        on_stage: Callable[[str], None] | None = None,
    ) -> PipelineResult:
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
            status = self.llm.ensure_started()
            if status.state not in ("ready_owned", "ready_external"):
                raise RuntimeError(status.message or "LLM-сервер недоступен")
            llm_model = status.active_model
            final_text = self.llm.process_text(dict_text, preset, rules).strip()
            if not final_text:
                final_text = dict_text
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
        """Re-apply dictionary & LLM preset to an already-transcribed history entry."""
        dict_text, hits = (
            apply_dictionary(entry.raw_text, rules)
            if preset.use_dictionary
            else (entry.raw_text, 0)
        )

        llm_model = ""
        if preset.use_llm:
            status = self.llm.ensure_started()
            if status.state not in ("ready_owned", "ready_external"):
                raise RuntimeError(status.message or "LLM-сервер недоступен")
            llm_model = status.active_model
            final_text = self.llm.process_text(dict_text, preset, rules).strip() or dict_text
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
