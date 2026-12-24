"""Portrait kiosk UI supporting compact non-focus-stealing top overlay or standalone 480x800 view."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from piscan.config import AppConfig
from piscan.pipeline.scanner_service import PipelineSnapshot, ScannerPipeline
from piscan.storage.sqlite_store import SQLiteStore, ScanRecord
from piscan.ui.styles import KIOSK_QSS
from piscan.ui.widgets import CameraPreviewWidget


class MainWindow(QMainWindow):
    """Mirror QR scanner window (overlay above Chromium or standalone 480x800 kiosk)."""

    _frame_signal = Signal(object)
    _scan_signal = Signal(object)

    def __init__(
        self,
        config: AppConfig,
        pipeline: ScannerPipeline,
        store: SQLiteStore,
        windowed: bool = False,
    ) -> None:
        super().__init__()
        self._config = config
        self._pipeline = pipeline
        self._store = store
        self._mirror_mode = config.display.mirror_mode
        self._show_ai_boxes = config.display.show_ai_boxes
        self._overlay_mode = config.display.overlay_mode and not windowed
        self._last_ai_badge_cls = ""
        self._last_kbd_badge_cls = ""
        self._last_waiting_for_close = False

        self.setWindowTitle(config.display.window_title)
        self.setStyleSheet(KIOSK_QSS)

        self._frame_signal.connect(self._on_frame_ui)
        self._scan_signal.connect(self._on_scan_ui)

        if self._overlay_mode:
            # Keep standard xdg_toplevel window so labwc SnapToEdge snaps it flush under the taskbar
            self.setMinimumSize(320, 200)
            self.resize(config.display.width, config.display.overlay_height)
            self._build_overlay_ui()
        else:
            self.setFixedSize(config.display.width, config.display.height)
            self._build_standalone_ui()
            self._refresh_history()
            if config.display.fullscreen and not windowed:
                self.showFullScreen()

    def emit_frame(self, snapshot: PipelineSnapshot) -> None:
        self._frame_signal.emit(snapshot)

    def emit_scan(self, record: ScanRecord) -> None:
        self._scan_signal.emit(record)

    def _build_top_bar(self) -> QFrame:
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(6, 4, 6, 4)
        top_layout.setSpacing(6)

        self._title_lbl = QLabel("สแกน QR")
        self._title_lbl.setObjectName("TitleLabel")
        top_layout.addWidget(self._title_lbl)
        top_layout.addStretch()

        self._af_badge = QLabel("AF: ...")
        self._af_badge.setProperty("class", "Badge")
        top_layout.addWidget(self._af_badge)

        self._ai_badge = QLabel("AI: ...")
        self._ai_badge.setProperty("class", "Badge")
        top_layout.addWidget(self._ai_badge)

        self._kbd_badge = QLabel("KBD")
        self._kbd_badge.setProperty("class", "Badge")
        top_layout.addWidget(self._kbd_badge)
        return top_bar

    def _build_overlay_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("RootWidget")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)
        layout.addWidget(self._build_top_bar())

        self._preview = CameraPreviewWidget(center_reticle_ratio=self._config.qr.center_reticle_ratio)
        self._preview.setMinimumSize(460, 140)
        self._preview.set_mirror_mode(self._mirror_mode)
        self._preview.set_show_ai_boxes(self._show_ai_boxes)
        self._preview.tapped.connect(self._on_preview_tapped)
        layout.addWidget(self._preview, stretch=1)

        footer = QHBoxLayout()
        footer.setSpacing(6)

        self._last_qr_lbl = QLabel("คลิกช่องกรอกบนเว็บ แล้วส่อง QR ด้านบน")
        self._last_qr_lbl.setObjectName("PayloadLabel")
        footer.addWidget(self._last_qr_lbl, stretch=1)

        self._pause_btn = QPushButton("พัก")
        self._pause_btn.setProperty("class", "ControlBtn")
        self._pause_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._pause_btn.clicked.connect(self._toggle_pause)
        footer.addWidget(self._pause_btn)

        self._mirror_btn = QPushButton("Mirror")
        self._mirror_btn.setProperty("class", "ControlBtn")
        self._mirror_btn.setProperty("active", "true" if self._mirror_mode else "false")
        self._mirror_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._mirror_btn.clicked.connect(self._toggle_mirror)
        footer.addWidget(self._mirror_btn)

        self._ai_btn = None
        self._history_list = None
        self._result_card = None
        layout.addLayout(footer)

    def _build_standalone_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("RootWidget")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self._build_top_bar())

        self._preview = CameraPreviewWidget(center_reticle_ratio=self._config.qr.center_reticle_ratio)
        self._preview.set_mirror_mode(self._mirror_mode)
        self._preview.set_show_ai_boxes(self._show_ai_boxes)
        self._preview.tapped.connect(self._on_preview_tapped)
        layout.addWidget(self._preview, stretch=5)

        self._result_card = QFrame()
        self._result_card.setObjectName("ResultCard")
        card_layout = QVBoxLayout(self._result_card)
        card_layout.setContentsMargins(10, 8, 10, 8)
        card_layout.setSpacing(3)

        self._status_banner = QLabel("พร้อมสแกนคิวอาร์โค้ด")
        self._status_banner.setObjectName("StatusBanner")
        card_layout.addWidget(self._status_banner)

        self._last_qr_lbl = QLabel("นำ QR Code มาจ่อในกรอบด้านบน")
        self._last_qr_lbl.setObjectName("WinnerLabel")
        self._last_qr_lbl.setWordWrap(True)
        card_layout.addWidget(self._last_qr_lbl)

        self._time_lbl = QLabel("")
        self._time_lbl.setObjectName("PayloadLabel")
        card_layout.addWidget(self._time_lbl)

        layout.addWidget(self._result_card)

        self._history_list = QListWidget()
        self._history_list.setObjectName("HistoryList")
        self._history_list.setMaximumHeight(130)
        layout.addWidget(self._history_list, stretch=2)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self._pause_btn = QPushButton("พักสแกน")
        self._pause_btn.setProperty("class", "ControlBtn")
        self._pause_btn.clicked.connect(self._toggle_pause)
        btn_row.addWidget(self._pause_btn)

        self._mirror_btn = QPushButton("Mirror")
        self._mirror_btn.setProperty("class", "ControlBtn")
        self._mirror_btn.setProperty("active", "true" if self._mirror_mode else "false")
        self._mirror_btn.clicked.connect(self._toggle_mirror)
        btn_row.addWidget(self._mirror_btn)

        self._ai_btn = QPushButton("กรอบ AI")
        self._ai_btn.setProperty("class", "ControlBtn")
        self._ai_btn.setProperty("active", "true" if self._show_ai_boxes else "false")
        self._ai_btn.clicked.connect(self._toggle_ai_boxes)
        btn_row.addWidget(self._ai_btn)

        layout.addLayout(btn_row)

    def _on_frame_ui(self, snapshot: PipelineSnapshot) -> None:
        self._preview.update_snapshot(snapshot)
        if snapshot.stats is not None:
            st = snapshot.stats
            self._af_badge.setText(f"AF: {st.af_state}")
            if st.ai_accelerated:
                self._ai_badge.setText(f"Hailo {st.infer_ms:.0f}ms")
                ai_cls = "Badge BadgeCyan"
            elif self._config.hailo.enabled:
                self._ai_badge.setText(f"No Hailo ({st.fps:.0f}fps)")
                ai_cls = "Badge BadgeWarn"
            else:
                self._ai_badge.setText(f"CPU {st.fps:.0f}fps")
                ai_cls = "Badge"
            if ai_cls != self._last_ai_badge_cls:
                self._last_ai_badge_cls = ai_cls
                self._ai_badge.setProperty("class", ai_cls)
                self._ai_badge.style().polish(self._ai_badge)

            if st.keyboard_backend != "none":
                self._kbd_badge.setText(f"KBD: {st.keyboard_backend}")
                kbd_cls = "Badge BadgeOk"
            else:
                self._kbd_badge.setText("No KBD")
                kbd_cls = "Badge BadgeWarn"
            if kbd_cls != self._last_kbd_badge_cls:
                self._last_kbd_badge_cls = kbd_cls
                self._kbd_badge.setProperty("class", kbd_cls)
                self._kbd_badge.style().polish(self._kbd_badge)

            if st.waiting_for_close != self._last_waiting_for_close:
                self._last_waiting_for_close = st.waiting_for_close
                self._update_pause_button(self._pipeline.is_paused or st.waiting_for_close)
                if self._result_card is None:
                    if st.waiting_for_close:
                        self._last_qr_lbl.setText("ปิดผลบนเว็บเพื่อสแกนคนถัดไป")
                    elif not self._pipeline.is_paused:
                        self._last_qr_lbl.setText("พร้อมสแกนคนถัดไป")

    def _on_scan_ui(self, record: ScanRecord) -> None:
        self._preview.trigger_flash("claimed")
        if self._result_card is not None:
            self._result_card.setProperty("state", "claimed")
            self._result_card.style().polish(self._result_card)
            self._status_banner.setText("สแกนสำเร็จ (ส่งพิมพ์เข้าช่องกรอกแล้ว)")
            self._last_qr_lbl.setText(record.payload)
            self._time_lbl.setText(f"เวลา: {record.scanned_at}  |  ROI: {record.source_roi}")
            self._refresh_history()
        else:
            short = record.payload if len(record.payload) <= 28 else f"{record.payload[:25]}..."
            self._last_qr_lbl.setText(f"สแกนแล้ว: {short}")

    def _refresh_history(self) -> None:
        if self._history_list is None:
            return
        self._history_list.clear()
        for rec in self._store.get_recent_scans(limit=self._config.storage.max_history_ui):
            self._history_list.addItem(QListWidgetItem(f"{rec.payload} — {rec.scanned_at[11:19]}"))

    def _on_preview_tapped(self) -> None:
        self._pipeline.trigger_autofocus()

    def _update_pause_button(self, paused_or_waiting: bool) -> None:
        self._pause_btn.setText("สแกนต่อ" if paused_or_waiting else ("พัก" if self._overlay_mode else "พักสแกน"))
        self._pause_btn.setProperty("active", "true" if paused_or_waiting else "false")
        self._pause_btn.style().polish(self._pause_btn)

    def _toggle_pause(self) -> None:
        if self._pipeline.is_waiting_for_close:
            self._pipeline.resume_scanning()
            self._last_waiting_for_close = False
            self._update_pause_button(False)
            if self._result_card is None:
                self._last_qr_lbl.setText("พร้อมสแกนคนถัดไป")
            return
        paused = not self._pipeline.is_paused
        self._pipeline.set_paused(paused)
        self._update_pause_button(paused)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and self._pipeline.is_waiting_for_close:
            self._pipeline.resume_scanning()
            self._last_waiting_for_close = False
            self._update_pause_button(False)
            if self._result_card is None:
                self._last_qr_lbl.setText("พร้อมสแกนคนถัดไป")
            event.accept()
            return
        super().keyPressEvent(event)

    def _toggle_mirror(self) -> None:
        self._mirror_mode = not self._mirror_mode
        self._preview.set_mirror_mode(self._mirror_mode)
        self._mirror_btn.setProperty("active", "true" if self._mirror_mode else "false")
        self._mirror_btn.style().polish(self._mirror_btn)

    def _toggle_ai_boxes(self) -> None:
        if self._ai_btn is None:
            return
        self._show_ai_boxes = not self._show_ai_boxes
        self._preview.set_show_ai_boxes(self._show_ai_boxes)
        self._ai_btn.setProperty("active", "true" if self._show_ai_boxes else "false")
        self._ai_btn.style().polish(self._ai_btn)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._pipeline.stop()
        super().closeEvent(event)
