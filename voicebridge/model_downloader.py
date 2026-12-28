from __future__ import annotations

import shutil
import tarfile
import threading
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from .asr.gigaam import has_gigaam_model_files
from .asr.manager import asr_model_statuses
from .config import MODELS_DIR, AppSettings

_ALLOWED_DOWNLOAD_SUFFIXES = (
    "github.com",
    "githubusercontent.com",
    "huggingface.co",
    "hf.co",
)


@dataclass(frozen=True)
class ModelSpec:
    id: str
    title: str
    subtitle: str
    size_mb: int
    category: str  # "asr" | "translator"
    kind: str  # "tar_bz2" | "onnx_asr" | "file"
    target_rel: str
    url: str = ""
    onnx_model_name: str = ""
    quantization: str = ""
    default_checked: bool = False


MODEL_CATALOG: tuple[ModelSpec, ...] = (
    ModelSpec(
        id="parakeet_v3",
        title="Английский, украинский и европейские языки (EN / UK / IT / FR / DE…)",
        subtitle="Parakeet TDT v3 ONNX · международный дефолт для Auto, быстрый CPU (0 VRAM)",
        size_mb=641,
        category="asr",
        kind="tar_bz2",
        target_rel="sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
            "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2"
        ),
        default_checked=True,
    ),
    ModelSpec(
        id="gigaam_v4",
        title="Русский + Английский (максимальная точность RU + EN)",
        subtitle="GigaAM v4 e2e int8 · встроенная пунктуация и «ё», быстрый CPU (0 VRAM)",
        size_mb=241,
        category="asr",
        kind="onnx_asr",
        target_rel="gigaam-v4-e2e-rnnt",
        onnx_model_name="gigaam-v4-e2e-rnnt",
        quantization="int8",
        default_checked=False,
    ),
    ModelSpec(
        id="whisper_turbo",
        title="Белорусский, японский, китайский (BE / JA / ZH)",
        subtitle="Whisper Turbo ONNX · принудительная фиксация языка (CPU)",
        size_mb=989,
        category="asr",
        kind="tar_bz2",
        target_rel="sherpa-onnx-whisper-turbo",
        url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
            "sherpa-onnx-whisper-turbo.tar.bz2"
        ),
        default_checked=False,
    ),
    ModelSpec(
        id="hymt_18b",
        title="Офлайн-переводчик между всеми языками (опционально)",
        subtitle="Tencent HY-MT1.5-1.8B Q8_0 · локальный llama.cpp (CPU или Vulkan GPU)",
        size_mb=1820,
        category="translator",
        kind="file",
        target_rel="HY-MT1.5-1.8B-Q8_0.gguf",
        url=(
            "https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF/resolve/main/"
            "HY-MT1.5-1.8B-Q8_0.gguf"
        ),
        default_checked=False,
    ),
)


def get_model_spec(model_id: str) -> ModelSpec:
    for spec in MODEL_CATALOG:
        if spec.id == model_id:
            return spec
    raise KeyError(f"Неизвестная модель: {model_id}")


def format_size_mb(size_mb: int) -> str:
    if size_mb >= 1024:
        return f"~{size_mb / 1024.0:.2f} ГБ"
    return f"~{size_mb} МБ"


def validate_download_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"Разрешены только HTTPS-ссылки для загрузки моделей: {url}")
    host = (parsed.hostname or "").lower()
    if not any(host == suf or host.endswith(f".{suf}") for suf in _ALLOWED_DOWNLOAD_SUFFIXES):
        raise ValueError(f"Недоверенный хост для загрузки модели: {host}")


def is_model_installed(spec: ModelSpec, models_dir: Path = MODELS_DIR) -> bool:
    target = Path(models_dir) / spec.target_rel
    if spec.kind == "file":
        return target.is_file() and target.stat().st_size > 1024 * 1024
    if spec.kind == "onnx_asr":
        return has_gigaam_model_files(target)
    if not target.is_dir():
        return False
    has_onnx = any(target.glob("*.onnx"))
    has_tokens = any(target.glob("*tokens*.txt"))
    return has_onnx and has_tokens


def has_any_asr_model(settings: AppSettings, models_dir: Path | None = None) -> bool:
    """Return True if at least one usable ASR model exists (configured or in models_dir)."""
    if any(asr_model_statuses(settings).values()):
        return True
    base = Path(models_dir) if models_dir is not None else MODELS_DIR
    return any(
        is_model_installed(spec, base)
        for spec in MODEL_CATALOG
        if spec.category == "asr"
    )


def safe_extract_tar_bz2(
    archive_path: Path,
    dest_dir: Path,
    expected_dir_name: str,
    *,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Safely extract a `.tar.bz2` archive using `filter='data'` and path-traversal checks."""
    dest_dir = Path(dest_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp_root = dest_dir / f".{expected_dir_name}.tmp_{uuid.uuid4().hex[:8]}"
    final_dir = dest_dir / expected_dir_name
    tmp_root.mkdir(parents=True, exist_ok=True)

    try:
        with tarfile.open(archive_path, "r:bz2") as tf:
            members = tf.getmembers()
            for m in members:
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("Загрузка отменена пользователем.")
                if m.issym() or m.islnk():
                    raise ValueError(f"Архив содержит небезопасную ссылку: {m.name}")
                raw_name = m.name.replace("\\", "/")
                parts = Path(raw_name).parts
                if raw_name.startswith("/") or ".." in parts or (parts and ":" in parts[0]):
                    raise ValueError(f"Небезопасный путь в архиве: {m.name}")
            tf.extractall(tmp_root, filter="data")

        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Загрузка отменена пользователем.")

        candidate = tmp_root / expected_dir_name
        if not candidate.is_dir():
            dirs = [p for p in tmp_root.iterdir() if p.is_dir()]
            if len(dirs) == 1:
                candidate = dirs[0]
            else:
                candidate = tmp_root

        if final_dir.exists():
            shutil.rmtree(final_dir)
        shutil.move(str(candidate), str(final_dir))
        return final_dir
    finally:
        if tmp_root.exists():
            shutil.rmtree(tmp_root, ignore_errors=True)


def _download_file(
    url: str,
    dest_path: Path,
    *,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    label: str = "",
    pct_start: int = 0,
    pct_end: int = 100,
) -> Path:
    validate_download_url(url)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_name(dest_path.name + f".part_{uuid.uuid4().hex[:8]}")

    req = urllib.request.Request(url, headers={"User-Agent": "VoiceBridge/0.2"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            total_hdr = resp.headers.get("Content-Length")
            total_bytes = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0
            done_bytes = 0
            with part_path.open("wb") as out:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError("Загрузка отменена пользователем.")
                    chunk = resp.read(128 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    done_bytes += len(chunk)
                    if on_progress is not None:
                        if total_bytes > 0:
                            ratio = min(1.0, done_bytes / float(total_bytes))
                            pct = pct_start + int(ratio * (pct_end - pct_start))
                            mb_done = done_bytes / (1024 * 1024)
                            mb_tot = total_bytes / (1024 * 1024)
                            on_progress(pct, f"{label}: {mb_done:.0f} / {mb_tot:.0f} МБ")
                        else:
                            mb_done = done_bytes / (1024 * 1024)
                            on_progress(pct_start, f"{label}: {mb_done:.0f} МБ…")
        if dest_path.exists():
            dest_path.unlink()
        part_path.replace(dest_path)
        return dest_path
    except Exception:
        part_path.unlink(missing_ok=True)
        raise


def download_model(
    spec: ModelSpec,
    models_dir: Path = MODELS_DIR,
    *,
    on_progress: Callable[[int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download and install a single model into `models_dir` atomically."""
    models_dir = Path(models_dir)
    models_dir.mkdir(parents=True, exist_ok=True)
    target = models_dir / spec.target_rel

    if is_model_installed(spec, models_dir):
        if on_progress:
            on_progress(100, f"{spec.title} — уже установлена")
        return target

    if spec.kind == "file":
        return _download_file(
            spec.url,
            target,
            on_progress=on_progress,
            cancel_event=cancel_event,
            label=spec.target_rel,
            pct_start=0,
            pct_end=100,
        )

    if spec.kind == "tar_bz2":
        archive = models_dir / f"{spec.target_rel}.tar.bz2"
        try:
            _download_file(
                spec.url,
                archive,
                on_progress=on_progress,
                cancel_event=cancel_event,
                label=spec.target_rel,
                pct_start=0,
                pct_end=85,
            )
            if on_progress:
                on_progress(90, f"Распаковка {spec.target_rel}…")
            extracted = safe_extract_tar_bz2(
                archive,
                models_dir,
                spec.target_rel,
                cancel_event=cancel_event,
            )
            if on_progress:
                on_progress(100, f"Готово: {spec.target_rel}")
            return extracted
        finally:
            archive.unlink(missing_ok=True)

    if spec.kind == "onnx_asr":
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Загрузка отменена пользователем.")
        if on_progress:
            on_progress(15, f"Загрузка {spec.onnx_model_name} ({spec.quantization})…")
        try:
            from onnx_asr.model_specs import create_asr_resolver
        except ImportError as exc:
            raise RuntimeError(
                "Пакет onnx-asr не установлен. Установите: pip install \"onnx-asr[cpu,hub]\""
            ) from exc

        tmp_dir = models_dir / f".{spec.target_rel}.tmp_{uuid.uuid4().hex[:8]}"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            resolver = create_asr_resolver(
                spec.onnx_model_name,
                local_dir=tmp_dir,
                offline=False,
            )
            resolver.resolve_model(quantization=spec.quantization or None)
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Загрузка отменена пользователем.")
            if target.exists():
                shutil.rmtree(target)
            shutil.move(str(tmp_dir), str(target))
            if on_progress:
                on_progress(100, f"Готово: {spec.onnx_model_name}")
            return target
        finally:
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)

    raise ValueError(f"Неподдерживаемый тип модели: {spec.kind}")


def delete_model(spec: ModelSpec, models_dir: Path = MODELS_DIR) -> bool:
    """Safely remove a downloaded model folder or file inside `models_dir`."""
    base = Path(models_dir).resolve()
    target = (base / spec.target_rel).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"Отказ удаления за пределами папки моделей: {target}") from exc
    if target == base or not target.exists():
        return False
    if target.is_file():
        target.unlink()
        return True
    if target.is_dir():
        shutil.rmtree(target)
        return True
    return False


def apply_downloaded_models_to_settings(
    settings: AppSettings,
    models_dir: Path = MODELS_DIR,
    *,
    newly_downloaded_ids: set[str] | None = None,
) -> AppSettings:
    """Point `settings` to newly installed models without clobbering existing working paths."""
    base = Path(models_dir)
    downloaded = set(newly_downloaded_ids or ())
    updated = replace(settings)

    parakeet_spec = get_model_spec("parakeet_v3")
    gigaam_spec = get_model_spec("gigaam_v4")
    whisper_spec = get_model_spec("whisper_turbo")
    hymt_spec = get_model_spec("hymt_18b")

    has_parakeet = is_model_installed(parakeet_spec, base)
    has_gigaam = is_model_installed(gigaam_spec, base)
    has_whisper = is_model_installed(whisper_spec, base)
    has_hymt = is_model_installed(hymt_spec, base)

    if has_parakeet and ("parakeet_v3" in downloaded or not Path(updated.sherpa_parakeet_dir).exists()):
        updated.sherpa_parakeet_dir = str(base / parakeet_spec.target_rel)
    if has_gigaam and ("gigaam_v4" in downloaded or not has_gigaam_model_files(Path(updated.gigaam_model_dir) if updated.gigaam_model_dir else None)):
        updated.gigaam_model_dir = str(base / gigaam_spec.target_rel)
        updated.gigaam_model_name = gigaam_spec.onnx_model_name
        updated.gigaam_quantization = gigaam_spec.quantization
    if has_whisper and ("whisper_turbo" in downloaded or not Path(updated.sherpa_whisper_dir).exists()):
        updated.sherpa_whisper_dir = str(base / whisper_spec.target_rel)
    if has_hymt and ("hymt_18b" in downloaded or not Path(updated.llm_model_path).exists()):
        updated.llm_model_path = str(base / hymt_spec.target_rel)

    # Smart Auto default: if only GigaAM was installed (without Parakeet), use GigaAM for Auto;
    # if GigaAM was removed while Parakeet remains, fall back to Parakeet.
    if has_gigaam and not has_parakeet:
        updated.asr_auto_default = "gigaam"
    elif has_parakeet and not has_gigaam and updated.asr_auto_default == "gigaam":
        updated.asr_auto_default = "parakeet"
    if updated.asr_provider in ("", "parakeet") and (has_parakeet or has_gigaam or has_whisper):
        updated.asr_provider = "auto"

    return updated
