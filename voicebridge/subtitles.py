from __future__ import annotations

import array
import re
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Callable

from .asr.base import WordTimestamp
from .asr.manager import ASRManager
from .config import TMP_DIR, DictionaryRule, Preset
from .dictionary import apply_dictionary
from .llm_server import LLMServerManager

SAMPLE_RATE = 16000
MAX_SINGLE_CHUNK_SEC = 240.0
TARGET_CHUNK_SEC = 210.0
SEARCH_WINDOW_SEC = 15.0

TIME_RE = re.compile(
    r"^(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})$"
)

ASS_HEADER_TEMPLATE = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},&H00FFFFFF,&H000000FF,&H00141414,&H88000000,0,0,0,0,100,100,0,0,1,2.2,1.0,2,80,80,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def fmt_srt_time(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_cues(words: list[WordTimestamp]) -> list[tuple[float, float, str]]:
    """Group word-level timestamps into natural, readable subtitle cues."""
    if not words:
        return []

    cues: list[tuple[float, float, str]] = []
    buf: list[WordTimestamp] = []

    def flush() -> None:
        if not buf:
            return
        start = buf[0].start
        end = max(buf[-1].end, start + 0.25)
        text = " ".join(w.word.strip() for w in buf if w.word.strip())
        if text:
            cues.append((start, end, text))
        buf.clear()

    for i, word in enumerate(words):
        w_text = word.word.strip()
        if not w_text:
            continue

        if buf:
            gap = word.start - buf[-1].end
            cur_dur = buf[-1].end - buf[0].start
            cur_chars = sum(len(x.word) + 1 for x in buf)
            if gap >= 0.70 and (len(buf) >= 3 or cur_chars >= 20):
                flush()
            elif (cur_chars + len(w_text) > 84) or (cur_dur >= 6.0):
                flush()

        buf.append(word)
        cur_dur = buf[-1].end - buf[0].start
        cur_chars = sum(len(x.word) + 1 for x in buf)
        next_gap = words[i + 1].start - word.end if i + 1 < len(words) else 99.0

        ends_sentence = w_text.endswith((".", "?", "!")) and not w_text.lower().endswith(
            ("mr.", "ms.", "dr.", "vs.", "e.g.", "i.e.")
        )
        ends_clause = w_text.endswith((",", ";", ":", "—", "-"))

        if ends_sentence and (cur_chars >= 24 or len(buf) >= 4 or next_gap >= 0.35):
            flush()
        elif ends_clause and (cur_chars >= 48 or cur_dur >= 3.8):
            flush()

    flush()

    cleaned: list[tuple[float, float, str]] = []
    for idx, (s, e, t) in enumerate(cues):
        if idx + 1 < len(cues):
            next_s = cues[idx + 1][0]
            if e > next_s:
                e = max(s + 0.1, next_s - 0.02)
        cleaned.append((s, e, t))
    return cleaned


def write_srt(cues: list[tuple[float, float, str]], out_path: Path) -> None:
    lines: list[str] = []
    for idx, (start, end, text) in enumerate(cues, start=1):
        lines.append(str(idx))
        lines.append(f"{fmt_srt_time(start)} --> {fmt_srt_time(end)}")
        lines.append(text)
        lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")


def write_srt_rows(rows: list[tuple[str, str, str]], out_path: Path) -> None:
    lines: list[str] = []
    for idx, timing, text in rows:
        lines.append(idx)
        lines.append(timing)
        lines.append(text)
        lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")


def parse_srt(path: Path) -> list[tuple[str, str, str]]:
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()
    if not text:
        return []
    blocks = re.split(r"\n{2,}", text)
    parsed: list[tuple[str, str, str]] = []
    for block in blocks:
        lines = [ln.rstrip() for ln in block.split("\n") if ln.strip() != ""]
        if len(lines) < 3:
            raise ValueError(f"{path.name}: malformed block: {block!r}")
        idx, timing, body = lines[0].strip(), lines[1].strip(), "\n".join(lines[2:]).strip()
        if not TIME_RE.match(timing):
            raise ValueError(f"{path.name}: bad timing line: {timing!r}")
        parsed.append((idx, timing, body))
    return parsed


def validate_srt_pair(src_path: Path, dst_path: Path) -> list[str]:
    if not src_path.exists():
        return [f"Missing source SRT: {src_path}"]
    if not dst_path.exists():
        return [f"Missing target SRT: {dst_path}"]
    src = parse_srt(src_path)
    dst = parse_srt(dst_path)
    if len(src) != len(dst):
        return [f"Cue count mismatch: {len(src)} vs {len(dst)}"]
    errors: list[str] = []
    for i, ((s_idx, s_time, _), (d_idx, d_time, d_body)) in enumerate(
        zip(src, dst), start=1
    ):
        if s_idx != d_idx or s_idx != str(i):
            errors.append(f"Block {i}: index mismatch {s_idx!r} vs {d_idx!r}")
        if s_time != d_time:
            errors.append(f"Block {i}: timing mismatch {s_time!r} vs {d_time!r}")
        if not d_body:
            errors.append(f"Block {i}: empty translated cue")
    return errors


def srt_to_ass(
    srt_path: Path,
    ass_path: Path,
    *,
    font: str = "Segoe UI",
    size: int = 46,
    margin_v: int = 96,
) -> int:
    rows = parse_srt(srt_path)
    events: list[str] = []
    for _idx, timing, body in rows:
        m = TIME_RE.match(timing)
        if not m:
            continue
        start = f"{int(m.group(1))}:{m.group(2)}:{m.group(3)}.{int(m.group(4)) // 10:02d}"
        end = f"{int(m.group(5))}:{m.group(6)}:{m.group(7)}.{int(m.group(8)) // 10:02d}"
        esc = body.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")
        events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{esc}")
    header = ASS_HEADER_TEMPLATE.format(font=font, size=size, margin_v=margin_v)
    ass_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return len(events)


def extract_wav(media_path: Path, wav_path: Path, mpv_path: str = "") -> None:
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    if wav_path.exists():
        wav_path.unlink()

    mpv = Path(mpv_path) if mpv_path else None
    if mpv and mpv.exists():
        cmd = [
            str(mpv),
            str(media_path),
            "--no-config",
            "--no-video",
            "--really-quiet",
            "--of=wav",
            "--oac=pcm_s16le",
            "--af=lavfi=[aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono]",
            f"--o={wav_path}",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and wav_path.exists() and wav_path.stat().st_size > 1000:
            return
        raise RuntimeError(f"mpv failed for {media_path.name}: {res.stderr.strip()}")

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(media_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and wav_path.exists() and wav_path.stat().st_size > 1000:
            return
        raise RuntimeError(f"ffmpeg failed for {media_path.name}: {res.stderr.strip()}")

    if media_path.suffix.lower() == ".wav":
        shutil.copy2(media_path, wav_path)
        return

    raise RuntimeError("Не найден ни mpv.com, ни ffmpeg для извлечения аудио из видео/аудио.")


def _find_quietest_split(samples: array.array, target_idx: int, sr: int) -> int:
    win = int(0.10 * sr)
    step = int(0.05 * sr)
    lo = max(0, target_idx - int(SEARCH_WINDOW_SEC * sr))
    hi = min(len(samples) - win, target_idx + int(SEARCH_WINDOW_SEC * sr))
    if hi <= lo:
        return target_idx

    best_pos = target_idx
    best_energy = None
    for pos in range(lo, hi, step):
        chunk = samples[pos : pos + win : 4]
        energy = sum(x * x for x in chunk)
        if best_energy is None or energy < best_energy:
            best_energy = energy
            best_pos = pos + win // 2
            if energy == 0:
                break
    return best_pos


def transcribe_wav_chunked(
    asr: ASRManager,
    wav_path: Path,
    language: str = "auto",
) -> list[WordTimestamp]:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        duration = n_frames / float(sr) if sr else 0.0
        if duration <= MAX_SINGLE_CHUNK_SEC:
            return asr.transcribe_wav(wav_path, language=language).words
        raw_bytes = wf.readframes(n_frames)

    samples = array.array("h")
    samples.frombytes(raw_bytes)
    total_len = len(samples)

    bounds = [0]
    cur = 0
    step_frames = int(TARGET_CHUNK_SEC * sr)
    min_tail = int(45.0 * sr)
    while total_len - cur > int(MAX_SINGLE_CHUNK_SEC * sr):
        target = cur + step_frames
        if total_len - target < min_tail:
            break
        split = _find_quietest_split(samples, target, sr)
        if split <= cur + int(30.0 * sr):
            split = target
        bounds.append(split)
        cur = split
    bounds.append(total_len)

    TMP_DIR.mkdir(parents=True, exist_ok=True)
    chunk_wav = TMP_DIR / "_vb_sub_chunk.wav"
    all_words: list[WordTimestamp] = []
    try:
        for s_idx, e_idx in zip(bounds, bounds[1:]):
            offset = s_idx / float(sr)
            with wave.open(str(chunk_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(samples[s_idx:e_idx].tobytes())
            res = asr.transcribe_wav(chunk_wav, language=language)
            for w in res.words:
                all_words.append(
                    WordTimestamp(
                        word=w.word,
                        start=w.start + offset,
                        end=w.end + offset,
                        confidence=w.confidence,
                    )
                )
    finally:
        if chunk_wav.exists():
            try:
                chunk_wav.unlink()
            except OSError:
                pass
    return all_words


def process_media_file(
    media_path: Path,
    *,
    asr: ASRManager,
    llm: LLMServerManager,
    preset: Preset,
    rules: list[DictionaryRule],
    output_dir: Path,
    mpv_path: str = "",
    write_ass: bool = True,
    write_txt: bool = False,
    chunk_size: int = 18,
    on_log: Callable[[str], None] | None = None,
) -> dict[str, Path]:
    """Full pipeline for one media file: WAV -> ASR -> source SRT -> translate -> target SRT/ASS."""
    def log(msg: str) -> None:
        if on_log:
            on_log(msg)

    output_dir.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    # Keep filename ASCII for safe DLL handling
    tmp_wav = TMP_DIR / "_vb_media_input.wav"

    src_lang = preset.source_lang if preset.source_lang != "auto" else "src"
    tgt_lang = preset.target_lang if preset.target_lang != "same" else src_lang
    outputs: dict[str, Path] = {}

    try:
        log(f"Извлекаю аудио: {media_path.name}")
        extract_wav(media_path, tmp_wav, mpv_path=mpv_path)

        log(f"Распознаю речь ({preset.source_lang})…")
        words = transcribe_wav_chunked(asr, tmp_wav, language=preset.source_lang)
        cues = build_cues(words)
        if not cues:
            raise RuntimeError("Не удалось распознать ни одной фразы.")

        if preset.use_dictionary and rules:
            cues = [(s, e, apply_dictionary(t, rules)[0]) for s, e, t in cues]

        src_srt = output_dir / f"{media_path.stem}.{src_lang}.srt"
        write_srt(cues, src_srt)
        outputs["src_srt"] = src_srt
        log(f"Сохранены исходные субтитры: {src_srt.name} ({len(cues)} реплик)")

        target_srt = src_srt
        if preset.use_llm and preset.system_prompt.strip():
            status = llm.ensure_started()
            if status.state not in ("ready_owned", "ready_external"):
                raise RuntimeError(status.message or "LLM-сервер недоступен")
            src_rows = parse_srt(src_srt)
            translated_rows: list[tuple[str, str, str]] = []
            prev_ctx: list[str] = []

            total_batches = (len(src_rows) + chunk_size - 1) // chunk_size
            for bi in range(0, len(src_rows), chunk_size):
                batch = src_rows[bi : bi + chunk_size]
                log(
                    f"Перевожу блок {bi // chunk_size + 1}/{total_batches} "
                    f"({len(batch)} реплик)…"
                )
                mapping = llm.translate_cue_batch(
                    batch, preset, rules, prev_context=prev_ctx
                )
                for cid, timing, orig_txt in batch:
                    tr_txt = mapping.get(cid, orig_txt).strip() or orig_txt
                    translated_rows.append((cid, timing, tr_txt))
                prev_ctx = [t for _, _, t in batch[-3:]]

            target_srt = output_dir / f"{media_path.stem}.{tgt_lang}.srt"
            write_srt_rows(translated_rows, target_srt)
            outputs["target_srt"] = target_srt

            errs = validate_srt_pair(src_srt, target_srt)
            if errs:
                log("Предупреждение проверки SRT: " + "; ".join(errs[:3]))
            else:
                log(f"SRT проверен 1:1: {target_srt.name}")

        if write_ass:
            ass_path = output_dir / f"{media_path.stem}.{tgt_lang}.ass"
            srt_to_ass(target_srt, ass_path)
            outputs["ass"] = ass_path
            log(f"Создан ASS: {ass_path.name}")

        if write_txt:
            txt_rows = parse_srt(target_srt)
            txt_path = output_dir / f"{media_path.stem}.{tgt_lang}.txt"
            txt_path.write_text("\n".join(body for _, _, body in txt_rows), encoding="utf-8")
            outputs["txt"] = txt_path
            log(f"Создан TXT: {txt_path.name}")

        return outputs
    finally:
        if tmp_wav.exists():
            try:
                tmp_wav.unlink()
            except OSError:
                pass
