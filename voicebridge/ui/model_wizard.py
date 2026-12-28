from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from ..config import MODELS_DIR
from ..model_downloader import (
    MODEL_CATALOG,
    ModelSpec,
    delete_model,
    download_model,
    format_size_mb,
    is_model_installed,
)
from .theme import apply_windows_titlebar_theme, get_palette


class ModelManagerDialog(QDialog):
    """One-screen language-first model selector and downloader for first run & Settings."""

    _sig_progress = Signal(int, str)
    _sig_item_done = Signal(str)
    _sig_finished = Signal(list, str)  # downloaded_ids, error_message

    def __init__(
        self,
        *,
        models_dir: Path = MODELS_DIR,
        theme: str = "dark",
        color_scheme: str = "aurora",
        first_run: bool = False,
        on_before_delete: Callable[[ModelSpec], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.models_dir = Path(models_dir)
        self._theme = theme
        self._color_scheme = color_scheme
        self._first_run = first_run
        self._on_before_delete = on_before_delete
        self._cancel_event = threading.Event()
        self._worker: threading.Thread | None = None
        self.downloaded_ids: list[str] = []
        self.deleted_ids: list[str] = []
        self._checkboxes: dict[str, QCheckBox] = {}
        self._status_badges: dict[str, QLabel] = {}
        self._delete_buttons: dict[str, QPushButton] = {}

        self.setWindowTitle(
            "Первый запуск VoiceBridge — выбор языков"
            if first_run
            else "Управление локальными моделями"
        )
        self.setMinimumWidth(620)
        self.setModal(True)

        self._sig_progress.connect(self._on_progress)
        self._sig_item_done.connect(self._on_item_done)
        self._sig_finished.connect(self._on_finished)

        self._build_ui()
        self._refresh_cards()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_windows_titlebar_theme(self, self._theme, self._color_scheme)

    def _build_ui(self) -> None:
        pal = get_palette(self._theme, self._color_scheme)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        title = QLabel("На каких языках вы говорите?")
        title.setStyleSheet("font-size: 18px; font-weight: 700;")
        root.addWidget(title)

        intro = QLabel(
            "VoiceBridge автоматически подбирает оптимальную офлайн-модель под каждый язык "
            "и выгружает неиспользуемые из памяти. Отметьте нужные языки — скачаем только их."
        )
        intro.setWordWrap(True)
        intro.setObjectName("MutedText")
        root.addWidget(intro)

        for spec in MODEL_CATALOG:
            card = self._build_model_card(spec, pal)
            root.addWidget(card)

        self.summary_lbl = QLabel()
        self.summary_lbl.setStyleSheet(f"color: {pal.accent}; font-weight: 600;")
        root.addWidget(self.summary_lbl)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setObjectName("MutedText")
        root.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_close = QPushButton("Пропустить" if self._first_run else "Закрыть")
        self.btn_close.clicked.connect(self._on_close_clicked)
        self.btn_download = QPushButton("Скачать выбранные")
        self.btn_download.setObjectName("PrimaryBtn")
        self.btn_download.clicked.connect(self._on_download_clicked)
        btn_row.addWidget(self.btn_close)
        btn_row.addWidget(self.btn_download)
        root.addLayout(btn_row)

    def _build_model_card(self, spec: ModelSpec, pal) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(4)

        top = QHBoxLayout()
        chk = QCheckBox(spec.title)
        chk.setStyleSheet("font-weight: 600;")
        chk.toggled.connect(self._update_summary)
        badge = QLabel()
        badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        btn_del = QPushButton("Удалить")
        btn_del.setObjectName("DangerBtn")
        btn_del.setToolTip(f"Удалить модель с диска ({format_size_mb(spec.size_mb)})")
        btn_del.clicked.connect(lambda _checked=False, sp=spec: self._on_delete_clicked(sp))
        top.addWidget(chk, 1)
        top.addWidget(badge)
        top.addWidget(btn_del)
        lay.addLayout(top)

        sub = QLabel(f"{spec.subtitle}  ·  {format_size_mb(spec.size_mb)}")
        sub.setWordWrap(True)
        sub.setObjectName("MutedText")
        lay.addWidget(sub)

        self._checkboxes[spec.id] = chk
        self._status_badges[spec.id] = badge
        self._delete_buttons[spec.id] = btn_del
        return card

    def _refresh_cards(self) -> None:
        pal = get_palette(self._theme, self._color_scheme)
        any_installed = False
        busy = self._worker is not None
        for spec in MODEL_CATALOG:
            installed = is_model_installed(spec, self.models_dir)
            chk = self._checkboxes[spec.id]
            badge = self._status_badges[spec.id]
            btn_del = self._delete_buttons[spec.id]
            chk.blockSignals(True)
            if installed:
                any_installed = True
                chk.setChecked(True)
                chk.setEnabled(False)
                badge.setText("✓ Установлена")
                badge.setStyleSheet(f"color: {pal.accent}; font-weight: 600;")
                btn_del.setVisible(True)
                btn_del.setEnabled(not busy)
            else:
                chk.setEnabled(not busy)
                if self._first_run and not any_installed and spec.id not in self.deleted_ids:
                    chk.setChecked(spec.default_checked)
                elif spec.id in self.deleted_ids:
                    chk.setChecked(False)
                badge.setText(format_size_mb(spec.size_mb))
                badge.setStyleSheet(f"color: {pal.text_muted};")
                btn_del.setVisible(False)
            chk.blockSignals(False)
        self._update_summary()

    def _on_delete_clicked(self, spec: ModelSpec) -> None:
        if self._worker is not None:
            return
        reply = QMessageBox.question(
            self,
            "Удалить модель?",
            f"Удалить локальную модель:\n«{spec.title}» ({format_size_mb(spec.size_mb)})?\n\n"
            "Её можно будет скачать заново в любой момент.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            if self._on_before_delete is not None:
                self._on_before_delete(spec)
            removed = delete_model(spec, self.models_dir)
        except Exception as exc:
            self.status_lbl.setText(f"Не удалось удалить модель: {exc}")
            return
        if removed:
            if spec.id not in self.deleted_ids:
                self.deleted_ids.append(spec.id)
            if spec.id in self.downloaded_ids:
                self.downloaded_ids.remove(spec.id)
            self.status_lbl.setText(f"Удалена: {spec.title}")
        self._refresh_cards()

    def selected_pending_specs(self) -> list[ModelSpec]:
        out: list[ModelSpec] = []
        for spec in MODEL_CATALOG:
            chk = self._checkboxes[spec.id]
            if chk.isEnabled() and chk.isChecked() and not is_model_installed(spec, self.models_dir):
                out.append(spec)
        return out

    def _update_summary(self) -> None:
        pending = self.selected_pending_specs()
        if not pending:
            self.summary_lbl.setText("Все отмеченные модели уже установлены.")
            self.btn_download.setEnabled(False)
            return
        total_mb = sum(s.size_mb for s in pending)
        self.summary_lbl.setText(
            f"К загрузке: {len(pending)} шт. ({format_size_mb(total_mb)}) → {self.models_dir}"
        )
        self.btn_download.setEnabled(self._worker is None)

    def _on_download_clicked(self) -> None:
        if self._worker is not None:
            self._cancel_event.set()
            self.btn_download.setEnabled(False)
            self.status_lbl.setText("Отменяю загрузку…")
            return

        pending = self.selected_pending_specs()
        if not pending:
            return

        self._cancel_event.clear()
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.btn_download.setText("Отменить загрузку")
        self.btn_close.setEnabled(False)
        for chk in self._checkboxes.values():
            chk.setEnabled(False)
        for btn_del in self._delete_buttons.values():
            btn_del.setEnabled(False)

        def job() -> None:
            done_ids: list[str] = []
            err = ""
            total = len(pending)
            try:
                for idx, spec in enumerate(pending):
                    if self._cancel_event.is_set():
                        raise InterruptedError("Загрузка отменена пользователем.")
                    base_pct = int((idx / float(total)) * 100)
                    span_pct = int((1.0 / float(total)) * 100)

                    def on_prog(item_pct: int, msg: str, b=base_pct, sp=span_pct) -> None:
                        overall = min(99, b + int((item_pct / 100.0) * sp))
                        self._sig_progress.emit(overall, f"[{idx + 1}/{total}] {msg}")

                    download_model(
                        spec,
                        self.models_dir,
                        on_progress=on_prog,
                        cancel_event=self._cancel_event,
                    )
                    done_ids.append(spec.id)
                    self._sig_item_done.emit(spec.id)
                self._sig_progress.emit(100, "Все выбранные модели успешно загружены.")
            except InterruptedError as exc:
                err = str(exc)
            except Exception as exc:
                err = f"Ошибка загрузки: {exc}"
            self._sig_finished.emit(done_ids, err)

        self._worker = threading.Thread(target=job, daemon=True)
        self._worker.start()

    def _on_progress(self, pct: int, message: str) -> None:
        self.progress_bar.setValue(max(0, min(100, pct)))
        self.status_lbl.setText(message)

    def _on_item_done(self, model_id: str) -> None:
        if model_id not in self.downloaded_ids:
            self.downloaded_ids.append(model_id)
        pal = get_palette(self._theme, self._color_scheme)
        badge = self._status_badges.get(model_id)
        if badge is not None:
            badge.setText("✓ Установлена")
            badge.setStyleSheet(f"color: {pal.accent}; font-weight: 600;")

    def _on_finished(self, done_ids: list, error: str) -> None:
        for mid in done_ids:
            if mid not in self.downloaded_ids:
                self.downloaded_ids.append(mid)
        self._worker = None
        self.btn_download.setText("Скачать выбранные")
        self.btn_close.setEnabled(True)
        self.btn_close.setText("Готово" if self.downloaded_ids else "Закрыть")
        self._refresh_cards()
        if error:
            self.status_lbl.setText(error)
        elif self.downloaded_ids:
            self.status_lbl.setText("Готово! Модели подключены и готовы к офлайн-диктовке.")

    def _on_close_clicked(self) -> None:
        if self._worker is not None:
            self._cancel_event.set()
            return
        if self.downloaded_ids or self.deleted_ids:
            self.accept()
        else:
            self.reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._worker is not None:
            self._cancel_event.set()
            event.ignore()
            return
        super().closeEvent(event)
