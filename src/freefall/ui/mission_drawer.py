"""Collapsible Glassmorphic Mission Checklist Drawer & Operational Thought-Stream Micro-Display."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class MissionChecklistDrawer(QFrame):
    """Live event-driven mission progress & operational micro-status drawer inside the HUD."""

    def __init__(self, on_steer_click: Callable[[], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._on_steer_click = on_steer_click
        self.setObjectName("MissionDrawer")
        self.setStyleSheet(
            """
            QFrame#MissionDrawer {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 rgba(13, 21, 38, 228), stop:1 rgba(10, 17, 31, 224));
                border: 1px solid rgba(56, 189, 248, 0.24);
                border-radius: 14px;
            }
            QLabel#MissionGoal {
                color: #f1f5f9;
                font-size: 12px;
                font-weight: 700;
            }
            QLabel#MissionMicro {
                color: #7dd3fc;
                font-size: 10.5px;
                font-weight: 500;
            }
            QLabel#MissionBound {
                color: #94a3b8;
                font-size: 10px;
                font-weight: 600;
            }
            QPushButton#SteerMiniBtn {
                background: rgba(56, 189, 248, 0.14);
                border: 1px solid rgba(56, 189, 248, 0.42);
                border-radius: 8px;
                color: #bae6fd;
                font-size: 10px;
                font-weight: 700;
                padding: 3px 10px;
            }
            QPushButton#SteerMiniBtn:hover {
                background: rgba(56, 189, 248, 0.28);
            }
            """
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(6)

        # Header: Goal + Elapsed Stopwatch + Status Pill
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self._goal_lbl = QLabel("No active mission")
        self._goal_lbl.setObjectName("MissionGoal")
        hdr.addWidget(self._goal_lbl, stretch=1)

        self._elapsed_lbl = QLabel("0.00s")
        self._elapsed_lbl.setStyleSheet(
            "color: #34d399; font-family: 'Cascadia Mono', 'Consolas', monospace; "
            "font-size: 10.5px; font-weight: 700; padding: 2px 8px; "
            "background: rgba(16, 185, 129, 0.14); border-radius: 8px;"
        )
        hdr.addWidget(self._elapsed_lbl)
        outer.addLayout(hdr)

        # Operational Thought-Stream Micro-Display (line 2, zero narration tokens)
        self._micro_lbl = QLabel("Ready — speak or type to start a mission")
        self._micro_lbl.setObjectName("MissionMicro")
        outer.addWidget(self._micro_lbl)

        # Dynamic milestone rows container (up to 5 crisp rows)
        self._rows_box = QVBoxLayout()
        self._rows_box.setContentsMargins(2, 2, 2, 2)
        self._rows_box.setSpacing(3)
        self._row_widgets: list[tuple[QWidget, QLabel, QLabel, QLabel]] = []
        for _ in range(5):
            row_w = QWidget()
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(7)
            ico = QLabel("○")
            ico.setFixedWidth(14)
            ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
            txt = QLabel("")
            txt.setStyleSheet("color: #cbd5e1; font-size: 11px;")
            ts = QLabel("")
            ts.setStyleSheet(
                "color: #64748b; font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 10px;"
            )
            rl.addWidget(ico)
            rl.addWidget(txt, stretch=1)
            rl.addWidget(ts)
            row_w.setVisible(False)
            self._rows_box.addWidget(row_w)
            self._row_widgets.append((row_w, ico, txt, ts))
        outer.addLayout(self._rows_box)

        # Footer: Bound Window/Tab Breadcrumb + Steer Button
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self._bound_lbl = QLabel("Bound: —")
        self._bound_lbl.setObjectName("MissionBound")
        foot.addWidget(self._bound_lbl, stretch=1)

        steer_btn = QPushButton("Steer Live")
        steer_btn.setObjectName("SteerMiniBtn")
        steer_btn.setToolTip("Focus command bar to steer or redirect this mission mid-flight")
        steer_btn.clicked.connect(self._handle_steer)
        foot.addWidget(steer_btn)
        outer.addLayout(foot)

        self.setVisible(False)

    def _handle_steer(self) -> None:
        if self._on_steer_click:
            self._on_steer_click()

    def update_mission(self, payload: dict[str, Any]) -> None:
        goal = str(payload.get("goal") or "").strip()
        status = str(payload.get("status") or "running")
        detail = str(payload.get("detail") or "").strip()
        bound = str(payload.get("bound") or "").strip()
        elapsed_s = float(payload.get("elapsed_s") or 0.0)
        items = list(payload.get("items") or [])[-5:]

        if goal:
            trimmed_goal = goal if len(goal) <= 78 else goal[:77] + "…"
            self._goal_lbl.setText(trimmed_goal)
        self._elapsed_lbl.setText(f"{elapsed_s:.2f}s")
        if status == "done":
            self._elapsed_lbl.setStyleSheet(
                "color: #4ade80; font-family: 'Cascadia Mono', 'Consolas', monospace; "
                "font-size: 10.5px; font-weight: 700; padding: 2px 8px; "
                "background: rgba(34, 197, 94, 0.18); border-radius: 8px;"
            )
            self._micro_lbl.setStyleSheet("color: #6ee7b7; font-size: 10.5px; font-weight: 600;")
            self._micro_lbl.setText(f"✓ {detail or 'Verified complete'}")
        elif status == "warn":
            self._elapsed_lbl.setStyleSheet(
                "color: #fbbf24; font-family: 'Cascadia Mono', 'Consolas', monospace; "
                "font-size: 10.5px; font-weight: 700; padding: 2px 8px; "
                "background: rgba(245, 158, 11, 0.18); border-radius: 8px;"
            )
            self._micro_lbl.setStyleSheet("color: #fcd34d; font-size: 10.5px; font-weight: 600;")
            self._micro_lbl.setText(f"⚠ {detail or 'Attention needed'}")
        else:
            self._elapsed_lbl.setStyleSheet(
                "color: #38bdf8; font-family: 'Cascadia Mono', 'Consolas', monospace; "
                "font-size: 10.5px; font-weight: 700; padding: 2px 8px; "
                "background: rgba(56, 189, 248, 0.16); border-radius: 8px;"
            )
            self._micro_lbl.setStyleSheet("color: #7dd3fc; font-size: 10.5px; font-weight: 500;")
            self._micro_lbl.setText(detail or "Executing…")

        self._bound_lbl.setText(f"Bound: {bound[:58]}" if bound else "Bound: Active Workspace")

        for idx, (row_w, ico, txt, ts) in enumerate(self._row_widgets):
            if idx < len(items):
                it = items[idx]
                st = it.get("state", "done")
                if st == "done":
                    ico.setText("✓")
                    ico.setStyleSheet("color: #4ade80; font-size: 11px; font-weight: 700;")
                    txt.setStyleSheet("color: #e2e8f0; font-size: 11px;")
                elif st == "warn":
                    ico.setText("⚠")
                    ico.setStyleSheet("color: #fbbf24; font-size: 11px; font-weight: 700;")
                    txt.setStyleSheet("color: #fde68a; font-size: 11px;")
                else:
                    ico.setText("▶")
                    ico.setStyleSheet("color: #38bdf8; font-size: 10px; font-weight: 700;")
                    txt.setStyleSheet("color: #bae6fd; font-size: 11px; font-weight: 600;")
                title = str(it.get("title") or "")
                txt.setText(title if len(title) <= 68 else title[:67] + "…")
                ts.setText(str(it.get("elapsed") or ""))
                row_w.setVisible(True)
            else:
                row_w.setVisible(False)
