"""Unified single-pane Tree + List + Isometric Preview browser dialog for built-in STEP samples."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)


@dataclass
class SampleEntry:
    category: str
    name: str
    bbox: str
    volume_cm3: str
    type_str: str
    stp_path: Path
    thumb_path: Optional[Path]
    search_blob: str


class SampleBrowserDialog(QDialog):
    """Single-pane searchable QTreeWidget listing categorized STEP samples with inline isometric thumbnails."""

    def __init__(self, samples_dir: Path, lang: str = "zh_CN", parent=None) -> None:
        super().__init__(parent)
        self.samples_dir = Path(samples_dir)
        self.lang = lang
        self.selected_path: Optional[Path] = None
        self._entries: List[SampleEntry] = []

        is_en = (lang == "en_US")
        self.setWindowTitle("Load Built-in STEP Sample" if is_en else "加载内置 STEP 案例")
        self.resize(740, 580)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        # Top search row
        row_search = QHBoxLayout()
        row_search.setSpacing(6)
        self.edt_search = QLineEdit(self)
        self.edt_search.setPlaceholderText(
            "Search by name, code, or category (e.g. flange, gear, valve, assembly)..."
            if is_en
            else "搜索案例编号、名称或类别（如 法兰、齿轮、阀体、装配）..."
        )
        if hasattr(self.edt_search, "setClearButtonEnabled"):
            self.edt_search.setClearButtonEnabled(True)
        self.edt_search.textChanged.connect(self._apply_filter)
        self.lbl_count = QLabel("", self)
        row_search.addWidget(self.edt_search, 1)
        row_search.addWidget(self.lbl_count)
        lay.addLayout(row_search)

        # Single unified Tree + List + inline isometric thumbnail (no two-column split, no alternating row colors)
        self.tree = QTreeWidget(self)
        self.tree.setAlternatingRowColors(False)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(False)
        self.tree.setIconSize(QSize(96, 72))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setHeaderLabels(
            ["Sample (Preview / Name)", "BBox (mm)", "Type"]
            if is_en
            else ["案例（轴测图 / 名称）", "包围盒 (mm)", "类型"]
        )
        hdr = self.tree.header()
        if hdr is not None:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        lay.addWidget(self.tree, 1)

        # Bottom detail & buttons
        row_btn = QHBoxLayout()
        self.lbl_detail = QLabel(
            "Double-click any sample or click 'Load & View' to open."
            if is_en
            else "双击任意案例或点击「加载查看」直接出图",
            self,
        )
        row_btn.addWidget(self.lbl_detail, 1)
        self.btn_load = QPushButton("Load & View" if is_en else "加载查看", self)
        self.btn_load.setDefault(True)
        self.btn_load.setEnabled(False)
        self.btn_load.clicked.connect(self._on_accept_selected)
        self.btn_cancel = QPushButton("Cancel" if is_en else "取消", self)
        self.btn_cancel.clicked.connect(self.reject)
        row_btn.addWidget(self.btn_load)
        row_btn.addWidget(self.btn_cancel)
        lay.addLayout(row_btn)

        self._entries = self._load_entries()
        self._populate_tree()
        self.edt_search.setFocus()

    def _load_entries(self) -> List[SampleEntry]:
        entries: List[SampleEntry] = []
        seen: set[str] = set()
        is_en = (self.lang == "en_US")

        manifest = self.samples_dir / "manifest.csv"
        if manifest.is_file():
            try:
                with manifest.open("r", encoding="utf-8-sig", newline="") as fh:
                    for row in csv.DictReader(fh):
                        name = str(row.get("模型名称", "") or "").strip()
                        cat = str(row.get("类别", "") or "").strip() or ("Other" if is_en else "其他案例")
                        bbox = str(row.get("包围盒_mm", "") or "").strip()
                        vol = str(row.get("体积_cm3", "") or "").strip()
                        thumb_rel = str(row.get("缩略图", "") or "").strip()
                        try:
                            n_solids = int(str(row.get("实体数", "1") or "1").strip())
                        except Exception:
                            n_solids = 1
                        type_str = (
                            (f"Assembly ({n_solids})" if is_en else f"装配体 · {n_solids}件")
                            if n_solids > 1
                            else ("Part" if is_en else "零件")
                        )
                        cand = self.samples_dir / f"{name}.stp"
                        if not cand.is_file():
                            cand = self.samples_dir / "stp" / f"{name}.stp"
                        if not cand.is_file():
                            continue
                        t_path: Optional[Path] = None
                        if thumb_rel:
                            tp = self.samples_dir / thumb_rel
                            if tp.is_file():
                                t_path = tp
                        if t_path is None:
                            tp2 = self.samples_dir / "thumbs" / f"{name}.png"
                            if tp2.is_file():
                                t_path = tp2
                        entries.append(
                            SampleEntry(
                                category=cat,
                                name=name,
                                bbox=bbox,
                                volume_cm3=vol,
                                type_str=type_str,
                                stp_path=cand,
                                thumb_path=t_path,
                                search_blob=f"{cat} {name} {bbox} {type_str}".lower(),
                            )
                        )
                        seen.add(cand.name.lower())
            except Exception:
                pass

        return entries

    def _populate_tree(self) -> None:
        self.tree.clear()
        cat_nodes: Dict[str, QTreeWidgetItem] = {}
        cat_counts: Dict[str, int] = {}

        for ent in self._entries:
            parent_item = cat_nodes.get(ent.category)
            if parent_item is None:
                parent_item = QTreeWidgetItem(self.tree, [ent.category, "", ""])
                parent_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                cat_nodes[ent.category] = parent_item
                cat_counts[ent.category] = 0

            leaf = QTreeWidgetItem(parent_item, [ent.name, ent.bbox, ent.type_str])
            leaf.setData(0, Qt.ItemDataRole.UserRole, ent)
            leaf.setData(0, Qt.ItemDataRole.UserRole + 1, ent.search_blob)
            leaf.setSizeHint(0, QSize(240, 78))
            if ent.thumb_path is not None and ent.thumb_path.is_file():
                pm = QPixmap(str(ent.thumb_path))
                if not pm.isNull():
                    leaf.setIcon(0, QIcon(pm))
            cat_counts[ent.category] += 1

        for cat, node in cat_nodes.items():
            node.setText(0, f"{cat} ({cat_counts[cat]})")
            node.setExpanded(True)

        self._update_count_label(len(self._entries))

    def _update_count_label(self, matched: int) -> None:
        total = len(self._entries)
        if self.lang == "en_US":
            txt = f"{matched} / {total} samples" if matched != total else f"{total} samples"
        else:
            txt = f"匹配 {matched} / {total} 个" if matched != total else f"共 {total} 个案例"
        self.lbl_count.setText(txt)

    def _apply_filter(self, query: str) -> None:
        terms = [t for t in str(query or "").strip().lower().split() if t]
        matched = 0
        for i in range(self.tree.topLevelItemCount()):
            cat_item = self.tree.topLevelItem(i)
            cat_vis = False
            for j in range(cat_item.childCount()):
                ch = cat_item.child(j)
                hay = str(ch.data(0, Qt.ItemDataRole.UserRole + 1) or "")
                vis = all(t in hay for t in terms) if terms else True
                ch.setHidden(not vis)
                if vis:
                    cat_vis = True
                    matched += 1
            cat_item.setHidden(not cat_vis)
            if cat_vis and terms:
                cat_item.setExpanded(True)
        self._update_count_label(matched)

    def _current_entry(self) -> Optional[SampleEntry]:
        items = self.tree.selectedItems()
        if not items:
            return None
        ent = items[0].data(0, Qt.ItemDataRole.UserRole)
        return ent if isinstance(ent, SampleEntry) else None

    def _on_selection_changed(self) -> None:
        ent = self._current_entry()
        self.btn_load.setEnabled(ent is not None and ent.stp_path.is_file())
        if ent is None:
            return
        parts = [ent.name, ent.category, ent.type_str]
        if ent.bbox:
            parts.append(f"{ent.bbox} mm")
        if ent.volume_cm3:
            parts.append(f"{ent.volume_cm3} cm³")
        self.lbl_detail.setText("  |  ".join(parts))

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        ent = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(ent, SampleEntry) and ent.stp_path.is_file():
            self.selected_path = ent.stp_path
            self.accept()

    def _on_accept_selected(self) -> None:
        ent = self._current_entry()
        if ent is not None and ent.stp_path.is_file():
            self.selected_path = ent.stp_path
            self.accept()
