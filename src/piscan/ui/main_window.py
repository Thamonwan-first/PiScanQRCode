"""Main 480x800 portrait kiosk window for prize QR scanning and Web API sync."""

from __future__ import annotations

from PySide6.QtCore import Signal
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
    """Fullscreen portrait (480x800) kiosk window."""

    _frame_signal = Signal(object)
    _scan_signal = Signal(object)
    _update_signal = Signal(object)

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
        self._last_ai_badge_cls = ""
        self._last_api_badge_cls = ""
        self._active_scan_id: int | None = None

        self.setWindowTitle(config.display.window_title)
        self.setFixedSize(config.display.width, config.display.height)
        self.setStyleSheet(KIOSK_QSS)

        self._frame_signal.connect(self._on_frame_ui)
        self._scan_signal.connect(self._on_scan_ui)
        self._update_signal.connect(self._on_record_updated_ui)

        self._build_ui()
        self._refresh_history()

        if config.display.fullscreen and not windowed:
            self.showFullScreen()

    def emit_frame(self, snapshot: PipelineSnapshot) -> None:
        self._frame_signal.emit(snapshot)

    def emit_scan(self, record: ScanRecord) -> None:
        self._scan_signal.emit(record)

    def emit_record_updated(self, record: ScanRecord) -> None:
        self._update_signal.emit(record)

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("RootWidget")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)

        # 1. Top status bar
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(6, 4, 6, 4)
        top_layout.setSpacing(6)

        self._title_lbl = QLabel("สแกนรับรางวัล")
        self._title_lbl.setObjectName("TitleLabel")
        top_layout.addWidget(self._title_lbl)
        top_layout.addStretch()

        self._af_badge = QLabel("AF: ...")
        self._af_badge.setProperty("class", "Badge")
        top_layout.addWidget(self._af_badge)

        self._ai_badge = QLabel("AI: ...")
        self._ai_badge.setProperty("class", "Badge")
        top_layout.addWidget(self._ai_badge)

        self._api_badge = QLabel("API")
        self._api_badge.setProperty("class", "Badge")
        top_layout.addWidget(self._api_badge)

        layout.addWidget(top_bar)

        # 2. Mirror camera preview
        self._preview = CameraPreviewWidget(center_reticle_ratio=self._config.qr.center_reticle_ratio)
        self._preview.set_mirror_mode(self._mirror_mode)
        self._preview.set_show_ai_boxes(self._show_ai_boxes)
        self._preview.tapped.connect(self._on_preview_tapped)
        layout.addWidget(self._preview, stretch=5)

        # 3. Winner / Prize result card
        self._result_card = QFrame()
        self._result_card.setObjectName("ResultCard")
        card_layout = QVBoxLayout(self._result_card)
        card_layout.setContentsMargins(10, 8, 10, 8)
        card_layout.setSpacing(3)

        self._status_banner = QLabel("พร้อมสแกนคิวอาร์โค้ดผู้โชคดี")
        self._status_banner.setObjectName("StatusBanner")
        card_layout.addWidget(self._status_banner)

        self._winner_label = QLabel("นำ QR Code มาจ่อในกรอบด้านบน")
        self._winner_label.setObjectName("WinnerLabel")
        self._winner_label.setWordWrap(True)
        card_layout.addWidget(self._winner_label)

        self._payload_label = QLabel("")
        self._payload_label.setObjectName("PayloadLabel")
        self._payload_label.setWordWrap(True)
        card_layout.addWidget(self._payload_label)

        layout.addWidget(self._result_card)

        # 4. Recent history list
        self._history_list = QListWidget()
        self._history_list.setObjectName("HistoryList")
        self._history_list.setMaximumHeight(125)
        layout.addWidget(self._history_list, stretch=2)

        # 5. Bottom touch control buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self._pause_btn = QPushButton("พักสแกน")
        self._pause_btn.setProperty("class", "ControlBtn")
        self._pause_btn.clicked.connect(self._toggle_pause)
        btn_row.addWidget(self._pause_btn)

        self._sync_btn = QPushButton("ซิงค์ API")
        self._sync_btn.setProperty("class", "ControlBtn")
        self._sync_btn.clicked.connect(self._pipeline.trigger_sync_now)
        btn_row.addWidget(self._sync_btn)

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

            if not self._config.api.enabled:
                self._api_badge.setText("Local")
                api_cls = "Badge"
            elif st.pending_sync_count > 0:
                self._api_badge.setText(f"ค้างส่ง {st.pending_sync_count}")
                api_cls = "Badge BadgeWarn"
            else:
                self._api_badge.setText("API OK")
                api_cls = "Badge BadgeOk"
            if api_cls != self._last_api_badge_cls:
                self._last_api_badge_cls = api_cls
                self._api_badge.setProperty("class", api_cls)
                self._api_badge.style().polish(self._api_badge)

    def _on_scan_ui(self, record: ScanRecord) -> None:
        self._active_scan_id = record.id
        self._render_record_card(record)
        self._refresh_history()

    def _on_record_updated_ui(self, record: ScanRecord) -> None:
        if self._active_scan_id == record.id:
            self._render_record_card(record)
            self._preview.trigger_flash(record.sync_status)
        self._refresh_history()

    def _render_record_card(self, rec: ScanRecord) -> None:
        self._result_card.setProperty("state", rec.sync_status)
        self._result_card.style().polish(self._result_card)

        if rec.sync_status == "claimed":
            self._status_banner.setText("บันทึกผู้ได้รับรางวัลสำเร็จ")
        elif rec.sync_status == "already_claimed":
            self._status_banner.setText("รหัสนี้รับรางวัลไปแล้ว")
        elif rec.sync_status == "invalid":
            self._status_banner.setText("ไม่พบสิทธิ์ / รหัสไม่ถูกต้อง")
        elif rec.sync_status == "pending":
            self._status_banner.setText("กำลังส่งเข้า Web API (รอซิงค์)...")
        else:
            self._status_banner.setText("สแกนสำเร็จ (บันทึกในเครื่อง)")

        winner_parts = [p for p in [rec.winner_name, rec.prize_name] if p]
        if winner_parts:
            self._winner_label.setText(" — ".join(winner_parts))
        elif rec.api_message:
            self._winner_label.setText(rec.api_message)
        else:
            self._winner_label.setText(f"รหัส: {rec.payload}")

        self._payload_label.setText(f"QR: {rec.payload}  |  {rec.scanned_at}")

    def _refresh_history(self) -> None:
        self._history_list.clear()
        records = self._store.get_recent_scans(limit=self._config.storage.max_history_ui)
        status_icon = {
            "claimed": "[ผ่าน]",
            "already_claimed": "[ซ้ำ]",
            "invalid": "[ไม่ผ่าน]",
            "pending": "[รอส่ง]",
            "local_only": "[บันทึก]",
        }
        for rec in records:
            tag = status_icon.get(rec.sync_status, "[?]")
            who = rec.winner_name or rec.payload
            prize = f" ({rec.prize_name})" if rec.prize_name else ""
            item = QListWidgetItem(f"{tag} {who}{prize} — {rec.scanned_at[11:19]}")
            self._history_list.addItem(item)

    def _on_preview_tapped(self) -> None:
        self._pipeline.trigger_autofocus()

    def _toggle_pause(self) -> None:
        paused = not self._pipeline.is_paused
        self._pipeline.set_paused(paused)
        self._pause_btn.setText("สแกนต่อ" if paused else "พักสแกน")
        self._pause_btn.setProperty("active", "true" if paused else "false")
        self._pause_btn.style().polish(self._pause_btn)

    def _toggle_mirror(self) -> None:
        self._mirror_mode = not self._mirror_mode
        self._preview.set_mirror_mode(self._mirror_mode)
        self._mirror_btn.setProperty("active", "true" if self._mirror_mode else "false")
        self._mirror_btn.style().polish(self._mirror_btn)

    def _toggle_ai_boxes(self) -> None:
        self._show_ai_boxes = not self._show_ai_boxes
        self._preview.set_show_ai_boxes(self._show_ai_boxes)
        self._ai_btn.setProperty("active", "true" if self._show_ai_boxes else "false")
        self._ai_btn.style().polish(self._ai_btn)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._pipeline.stop()
        super().closeEvent(event)
