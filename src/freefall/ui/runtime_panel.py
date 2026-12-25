"""Transactional Local Model Switcher Popover & Live Latency Waterfall Instrument."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class RuntimeModelPopover(QFrame):
    """Floating dark-glass runtime control panel: 1-click GGUF hot-swap, VRAM meter, and latency waterfall."""

    def __init__(
        self,
        on_select_model: Callable[[str], None],
        on_refresh: Callable[[], None],
        vram_total_gb: float = 12.0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._on_select = on_select_model
        self._on_refresh = on_refresh
        self._vram_total_gb = vram_total_gb
        self._active_id: str = ""
        self._models: list[dict[str, Any]] = []

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.Popup
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(408)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        card = QFrame()
        card.setObjectName("RuntimeCard")
        card.setStyleSheet(
            """
            QFrame#RuntimeCard {
                background: rgba(9, 14, 26, 246);
                border: 1px solid rgba(56, 189, 248, 0.34);
                border-radius: 16px;
            }
            QLabel#SectionHdr {
                color: #7dd3fc;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 1.8px;
            }
            QPushButton#ModelRowBtn {
                background: rgba(17, 26, 45, 200);
                border: 1px solid rgba(148, 163, 184, 0.18);
                border-radius: 10px;
                color: #e2e8f0;
                font-size: 11px;
                font-weight: 600;
                text-align: left;
                padding: 8px 10px;
            }
            QPushButton#ModelRowBtn:hover {
                background: rgba(30, 48, 82, 235);
                border-color: rgba(56, 189, 248, 0.55);
            }
            QPushButton#ModelRowBtn[active="true"] {
                background: rgba(16, 185, 129, 0.16);
                border: 1px solid rgba(52, 211, 153, 0.65);
                color: #ecfdf5;
            }
            QProgressBar#VramBar {
                background: rgba(30, 41, 59, 200);
                border: none;
                border-radius: 4px;
                height: 7px;
            }
            QProgressBar#VramBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #06b6d4, stop:1 #10b981);
                border-radius: 4px;
            }
            """
        )
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr_row = QHBoxLayout()
        hdr = QLabel("LOCAL RUNTIME · HOT-SWAP MODELS")
        hdr.setObjectName("SectionHdr")
        hdr_row.addWidget(hdr, stretch=1)

        ref_btn = QPushButton("↻")
        ref_btn.setFixedSize(26, 22)
        ref_btn.setStyleSheet(
            "background: rgba(30,41,59,190); border: 1px solid rgba(148,163,184,0.28); "
            "border-radius: 6px; color: #cbd5e1; font-weight: 700;"
        )
        ref_btn.clicked.connect(self._on_refresh)
        hdr_row.addWidget(ref_btn)
        lay.addLayout(hdr_row)

        self._list_box = QVBoxLayout()
        self._list_box.setSpacing(5)
        lay.addLayout(self._list_box)

        # VRAM Bar
        vram_hdr = QHBoxLayout()
        vram_lbl = QLabel("ESTIMATED GPU WEIGHTS")
        vram_lbl.setObjectName("SectionHdr")
        vram_hdr.addWidget(vram_lbl, stretch=1)
        self._vram_val = QLabel(f"4.86 / {vram_total_gb:.0f} GB VRAM")
        self._vram_val.setStyleSheet(
            "color: #6ee7b7; font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 10px; font-weight: 700;"
        )
        vram_hdr.addWidget(self._vram_val)
        lay.addLayout(vram_hdr)

        self._vram_bar = QProgressBar()
        self._vram_bar.setObjectName("VramBar")
        self._vram_bar.setRange(0, 100)
        self._vram_bar.setValue(41)
        self._vram_bar.setTextVisible(False)
        lay.addWidget(self._vram_bar)

        # Latency Waterfall
        wf_hdr = QLabel("LIVE LATENCY WATERFALL")
        wf_hdr.setObjectName("SectionHdr")
        lay.addWidget(wf_hdr)

        self._waterfall_lbl = QLabel(
            "UIA: — ms  ·  Capture: — ms\n"
            "TTFT: — ms ·  TTFA: — ms   ·  Peak: — APM"
        )
        self._waterfall_lbl.setStyleSheet(
            "color: #cbd5e1; font-family: 'Cascadia Mono', 'Consolas', monospace; "
            "font-size: 10px; background: rgba(15, 23, 42, 200); "
            "border: 1px solid rgba(148, 163, 184, 0.16); border-radius: 8px; padding: 7px 9px;"
        )
        lay.addWidget(self._waterfall_lbl)

    def set_models(self, models: list[dict[str, Any]], active_id: str) -> None:
        self._models = models
        self._active_id = active_id
        # Clear previous buttons immediately so adjustSize computes exact height with zero overlap
        while self._list_box.count():
            item = self._list_box.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        active_low = (active_id or "").lower()
        active_gb = 4.86
        for m in models[:6]:
            mid = str(m.get("id") or "")
            name = str(m.get("name") or mid)
            size_gb = float(m.get("size_gb") or 0.0)
            has_vis = bool(m.get("has_vision"))
            has_mtp = bool(m.get("has_mtp"))
            is_act = bool(active_low and (name.lower() in active_low or mid.lower() == active_low))
            if is_act and size_gb > 0:
                active_gb = size_gb

            badges = []
            if has_vis:
                badges.append("VISION")
            else:
                badges.append("UIA-ONLY")
            if has_mtp:
                badges.append("MTP")
            badges.append(f"{size_gb:.2f} GB")

            dot = "●" if is_act else "○"
            btn = QPushButton(f"{dot}  {name}\n    {' · '.join(badges)}")
            btn.setObjectName("ModelRowBtn")
            btn.setProperty("active", is_act)
            btn.clicked.connect(lambda _chk=False, target=mid: self._pick(target))
            self._list_box.addWidget(btn)

        pct = min(100, int(round((active_gb / max(1.0, self._vram_total_gb)) * 100)))
        self._vram_bar.setValue(pct)
        self._vram_val.setText(f"{active_gb:.2f} / {self._vram_total_gb:.0f} GB VRAM")
        if self.layout():
            self.layout().activate()
        self.adjustSize()

    def update_waterfall(self, ev) -> None:
        self._waterfall_lbl.setText(
            f"UIA: {ev.uia_ms:5.1f} ms  ·  Capture: {ev.capture_ms:4.1f} ms  ·  Step: {ev.step_ms:5.0f} ms\n"
            f"TTFT: {ev.ttft_ms:4.0f} ms  ·  TTFA: {ev.ttfa_ms:5.0f} ms     ·  Speed: {ev.apm:4.0f} APM"
        )

    def _pick(self, model_id: str) -> None:
        self.hide()
        self._on_select(model_id)
