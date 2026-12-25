"""
Interactive Manual Dimensioning & Drag-Adjustment Controller (`gui/manual_dim_controller.py`).

Pure-Python stateful controller decoupled from Qt widgets so it can drive any
CAD 2D viewport (`QGraphicsView`, SVG preview, or headless tests):
  - Click-state placement for LINEAR (2-pt), DIAMETER (center+rim), ANGLE (3-pt),
    and CHAMFER / ROUGHNESS / GDT / LEADER_NOTE (1-pt).
  - Drag-offset updates (`move_dim_text`, `move_leader_elbow`).
  - Deletion (`delete_dim`) and visibility toggle (`toggle_hide_dim`).
  - Parallel dimension tier equalization (`equalize_parallel_spacing`).
  - Full undo/redo history stack and JSON-safe `to_dict()` / `from_dict()`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple


class ManualDimMode(str, Enum):
    """Interactive manual dimensioning tool modes."""

    NONE = "NONE"
    LINEAR = "LINEAR"
    DIAMETER = "DIAMETER"
    ANGLE = "ANGLE"
    CHAMFER = "CHAMFER"
    ROUGHNESS = "ROUGHNESS"
    GDT = "GDT"
    LEADER_NOTE = "LEADER_NOTE"


_ONE_POINT_MODES = {
    ManualDimMode.CHAMFER,
    ManualDimMode.ROUGHNESS,
    ManualDimMode.GDT,
    ManualDimMode.LEADER_NOTE,
}

_DEFAULT_ONE_POINT_TEXT = {
    ManualDimMode.CHAMFER: "C1",
    ManualDimMode.ROUGHNESS: "Ra 3.2",
    ManualDimMode.GDT: "⊥ 0.05 A",
    ManualDimMode.LEADER_NOTE: "NOTE",
}


def _pt_tuple(pt: Optional[Sequence[float]]) -> Optional[Tuple[float, float]]:
    if pt is None:
        return None
    return (float(pt[0]), float(pt[1]))


def _fmt_num(val: float) -> str:
    rounded = round(val, 2)
    if abs(rounded - round(rounded)) < 1e-6:
        return str(int(round(rounded)))
    return f"{rounded:.1f}"


@dataclass
class ManualDimensionRecord:
    """Persistent record for a user-created or drag-adjusted manual dimension."""

    dim_id: str
    mode: ManualDimMode
    view_name: str
    p1: Tuple[float, float]
    p2: Optional[Tuple[float, float]] = None
    text_pos: Tuple[float, float] = (0.0, 0.0)
    text_override: str = ""
    elbow_pos: Optional[Tuple[float, float]] = None
    pinned: bool = True
    hidden: bool = False
    source: str = "manual"
    p3: Optional[Tuple[float, float]] = None

    def clone(self) -> "ManualDimensionRecord":
        return ManualDimensionRecord(
            dim_id=self.dim_id,
            mode=self.mode,
            view_name=self.view_name,
            p1=(float(self.p1[0]), float(self.p1[1])),
            p2=(float(self.p2[0]), float(self.p2[1])) if self.p2 is not None else None,
            text_pos=(float(self.text_pos[0]), float(self.text_pos[1])),
            text_override=str(self.text_override),
            elbow_pos=(float(self.elbow_pos[0]), float(self.elbow_pos[1])) if self.elbow_pos is not None else None,
            pinned=bool(self.pinned),
            hidden=bool(self.hidden),
            source=str(self.source),
            p3=(float(self.p3[0]), float(self.p3[1])) if self.p3 is not None else None,
        )

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "dim_id": self.dim_id,
            "mode": self.mode.value if isinstance(self.mode, ManualDimMode) else str(self.mode),
            "view_name": self.view_name,
            "p1": [float(self.p1[0]), float(self.p1[1])],
            "p2": [float(self.p2[0]), float(self.p2[1])] if self.p2 is not None else None,
            "text_pos": [float(self.text_pos[0]), float(self.text_pos[1])],
            "text_override": self.text_override,
            "elbow_pos": [float(self.elbow_pos[0]), float(self.elbow_pos[1])] if self.elbow_pos is not None else None,
            "pinned": bool(self.pinned),
            "hidden": bool(self.hidden),
            "source": self.source,
        }
        if self.p3 is not None:
            data["p3"] = [float(self.p3[0]), float(self.p3[1])]
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ManualDimensionRecord":
        raw_mode = data.get("mode", ManualDimMode.LINEAR.value)
        mode = raw_mode if isinstance(raw_mode, ManualDimMode) else ManualDimMode(str(raw_mode))
        p1 = _pt_tuple(data["p1"])
        assert p1 is not None
        text_pos = _pt_tuple(data.get("text_pos")) or (0.0, 0.0)
        return cls(
            dim_id=str(data["dim_id"]),
            mode=mode,
            view_name=str(data.get("view_name", "")),
            p1=p1,
            p2=_pt_tuple(data.get("p2")),
            text_pos=text_pos,
            text_override=str(data.get("text_override", "")),
            elbow_pos=_pt_tuple(data.get("elbow_pos")),
            pinned=bool(data.get("pinned", True)),
            hidden=bool(data.get("hidden", False)),
            source=str(data.get("source", "manual")),
            p3=_pt_tuple(data.get("p3")),
        )


def equalize_parallel_spacing(
    dims: Sequence[ManualDimensionRecord],
    spacing_mm: float = 9.0,
) -> List[ManualDimensionRecord]:
    """Evenly space parallel linear dimension tiers in-place by `spacing_mm`.

    Groups visible `ManualDimMode.LINEAR` records by `(view_name, orientation)`
    where horizontal dims (`abs(dx) >= abs(dy)`) are spaced along Y and vertical
    dims (`abs(dy) > abs(dx)`) are spaced along X, anchored at the first tier.
    """
    spacing = max(1.0, float(spacing_mm))
    groups: Dict[Tuple[str, str], List[ManualDimensionRecord]] = {}

    for rec in dims:
        if rec.hidden or rec.mode != ManualDimMode.LINEAR or rec.p2 is None:
            continue
        dx = abs(rec.p2[0] - rec.p1[0])
        dy = abs(rec.p2[1] - rec.p1[1])
        orient = "H" if dx >= dy else "V"
        groups.setdefault((rec.view_name, orient), []).append(rec)

    for (_vname, orient), group in groups.items():
        if len(group) < 2:
            continue
        if orient == "H":
            group.sort(key=lambda r: (r.text_pos[1], r.dim_id))
            base_y = group[0].text_pos[1]
            for idx, rec in enumerate(group):
                rec.text_pos = (rec.text_pos[0], base_y + idx * spacing)
                rec.pinned = True
        else:
            group.sort(key=lambda r: (r.text_pos[0], r.dim_id))
            base_x = group[0].text_pos[0]
            for idx, rec in enumerate(group):
                rec.text_pos = (base_x + idx * spacing, rec.text_pos[1])
                rec.pinned = True

    return list(dims)


class ManualDimController:
    """Stateful controller for interactive manual dimensioning and drag adjustments."""

    def __init__(self, records: Optional[Sequence[ManualDimensionRecord]] = None) -> None:
        self._mode: ManualDimMode = ManualDimMode.NONE
        self._records: List[ManualDimensionRecord] = [r.clone() for r in (records or ())]
        self._pending_points: List[Tuple[float, float]] = []
        self._pending_view_name: str = ""
        self._next_seq: int = self._compute_next_seq(self._records)
        self._undo_stack: List[List[ManualDimensionRecord]] = []
        self._redo_stack: List[List[ManualDimensionRecord]] = []

    @staticmethod
    def _compute_next_seq(records: Sequence[ManualDimensionRecord]) -> int:
        max_n = 0
        for rec in records:
            if rec.dim_id.startswith("MDIM_"):
                try:
                    max_n = max(max_n, int(rec.dim_id.split("_", 1)[1]))
                except ValueError:
                    pass
        return max_n + 1

    @property
    def mode(self) -> ManualDimMode:
        return self._mode

    @property
    def records(self) -> List[ManualDimensionRecord]:
        return list(self._records)

    @property
    def pending_points(self) -> List[Tuple[float, float]]:
        return list(self._pending_points)

    @property
    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    def set_mode(self, mode: ManualDimMode | str) -> None:
        new_mode = mode if isinstance(mode, ManualDimMode) else ManualDimMode(str(mode))
        self._mode = new_mode
        self.cancel_pending()

    def cancel_pending(self) -> None:
        self._pending_points.clear()
        self._pending_view_name = ""

    def _snapshot(self) -> List[ManualDimensionRecord]:
        return [r.clone() for r in self._records]

    def _push_undo(self) -> None:
        self._undo_stack.append(self._snapshot())
        self._redo_stack.clear()

    def _alloc_dim_id(self) -> str:
        dim_id = f"MDIM_{self._next_seq:03d}"
        self._next_seq += 1
        return dim_id

    def get_dim(self, dim_id: str) -> Optional[ManualDimensionRecord]:
        for rec in self._records:
            if rec.dim_id == dim_id:
                return rec
        return None

    def add_record(self, record: ManualDimensionRecord) -> ManualDimensionRecord:
        self._push_undo()
        cloned = record.clone()
        self._records.append(cloned)
        self._next_seq = max(self._next_seq, self._compute_next_seq(self._records))
        return cloned

    def handle_click(
        self,
        x: float,
        y: float,
        view_name: str = "",
        text_override: str = "",
    ) -> Optional[ManualDimensionRecord]:
        """Process a viewport click according to the active `ManualDimMode`.

        Returns the newly created `ManualDimensionRecord` when the required
        click sequence completes, or `None` while collecting intermediate points.
        """
        if self._mode == ManualDimMode.NONE:
            return None

        pt = (float(x), float(y))
        if not self._pending_points:
            self._pending_view_name = view_name
        eff_view = view_name or self._pending_view_name

        # 1-point modes
        if self._mode in _ONE_POINT_MODES:
            elbow = (pt[0] + 10.0, pt[1] + 10.0)
            text_pos = (pt[0] + 22.0, pt[1] + 10.0)
            label = text_override or _DEFAULT_ONE_POINT_TEXT[self._mode]
            rec = ManualDimensionRecord(
                dim_id=self._alloc_dim_id(),
                mode=self._mode,
                view_name=eff_view,
                p1=pt,
                p2=None,
                text_pos=text_pos,
                text_override=label,
                elbow_pos=elbow,
                pinned=True,
                hidden=False,
                source="manual",
            )
            self._push_undo()
            self._records.append(rec)
            self.cancel_pending()
            return rec

        # 2-point modes: LINEAR, DIAMETER
        if self._mode in (ManualDimMode.LINEAR, ManualDimMode.DIAMETER):
            self._pending_points.append(pt)
            if len(self._pending_points) < 2:
                return None
            p1, p2 = self._pending_points[0], self._pending_points[1]
            self.cancel_pending()

            if self._mode == ManualDimMode.LINEAR:
                dx = p2[0] - p1[0]
                dy = p2[1] - p1[1]
                mid_x = 0.5 * (p1[0] + p2[0])
                mid_y = 0.5 * (p1[1] + p2[1])
                if abs(dx) >= abs(dy):
                    text_pos = (mid_x, max(p1[1], p2[1]) + 10.0)
                    meas = abs(dx)
                else:
                    text_pos = (max(p1[0], p2[0]) + 10.0, mid_y)
                    meas = abs(dy)
                label = text_override or _fmt_num(meas)
                rec = ManualDimensionRecord(
                    dim_id=self._alloc_dim_id(),
                    mode=ManualDimMode.LINEAR,
                    view_name=eff_view,
                    p1=p1,
                    p2=p2,
                    text_pos=text_pos,
                    text_override=label,
                    elbow_pos=None,
                    pinned=True,
                    hidden=False,
                    source="manual",
                )
            else:
                # DIAMETER: p1 = center, p2 = rim
                vx = p2[0] - p1[0]
                vy = p2[1] - p1[1]
                radius = math.hypot(vx, vy)
                ux, uy = (vx / radius, vy / radius) if radius > 1e-6 else (0.7071, 0.7071)
                elbow = (p2[0] + ux * 10.0, p2[1] + uy * 10.0)
                shelf_dir = 1.0 if ux >= 0.0 else -1.0
                text_pos = (elbow[0] + shelf_dir * 12.0, elbow[1])
                label = text_override or f"Φ{_fmt_num(2.0 * radius)}"
                rec = ManualDimensionRecord(
                    dim_id=self._alloc_dim_id(),
                    mode=ManualDimMode.DIAMETER,
                    view_name=eff_view,
                    p1=p1,
                    p2=p2,
                    text_pos=text_pos,
                    text_override=label,
                    elbow_pos=elbow,
                    pinned=True,
                    hidden=False,
                    source="manual",
                )

            self._push_undo()
            self._records.append(rec)
            return rec

        # 3-point mode: ANGLE (p1 = vertex, p2 = ray1, p3 = ray2)
        if self._mode == ManualDimMode.ANGLE:
            self._pending_points.append(pt)
            if len(self._pending_points) < 3:
                return None
            p1, p2, p3 = self._pending_points[0], self._pending_points[1], self._pending_points[2]
            self.cancel_pending()

            v1x, v1y = p2[0] - p1[0], p2[1] - p1[1]
            v2x, v2y = p3[0] - p1[0], p3[1] - p1[1]
            n1 = math.hypot(v1x, v1y)
            n2 = math.hypot(v2x, v2y)
            if n1 > 1e-6 and n2 > 1e-6:
                u1x, u1y = v1x / n1, v1y / n1
                u2x, u2y = v2x / n2, v2y / n2
                dot = max(-1.0, min(1.0, u1x * u2x + u1y * u2y))
                angle_deg = math.degrees(math.acos(dot))
                bx, by = u1x + u2x, u1y + u2y
                bn = math.hypot(bx, by)
                r_text = max(12.0, 0.6 * min(n1, n2))
                if bn > 1e-6:
                    text_pos = (p1[0] + (bx / bn) * r_text, p1[1] + (by / bn) * r_text)
                else:
                    text_pos = (p1[0] - u1y * r_text, p1[1] + u1x * r_text)
            else:
                angle_deg = 0.0
                text_pos = (p1[0] + 10.0, p1[1] + 10.0)

            label = text_override or f"{_fmt_num(angle_deg)}°"
            rec = ManualDimensionRecord(
                dim_id=self._alloc_dim_id(),
                mode=ManualDimMode.ANGLE,
                view_name=eff_view,
                p1=p1,
                p2=p2,
                p3=p3,
                text_pos=text_pos,
                text_override=label,
                elbow_pos=None,
                pinned=True,
                hidden=False,
                source="manual",
            )
            self._push_undo()
            self._records.append(rec)
            return rec

        return None

    def move_dim_text(self, dim_id: str, new_x: float, new_y: float) -> ManualDimensionRecord:
        rec = self.get_dim(dim_id)
        if rec is None:
            raise KeyError(f"Unknown dim_id: {dim_id}")
        self._push_undo()
        rec.text_pos = (float(new_x), float(new_y))
        rec.pinned = True
        return rec

    def move_leader_elbow(self, dim_id: str, new_x: float, new_y: float) -> ManualDimensionRecord:
        rec = self.get_dim(dim_id)
        if rec is None:
            raise KeyError(f"Unknown dim_id: {dim_id}")
        self._push_undo()
        rec.elbow_pos = (float(new_x), float(new_y))
        rec.pinned = True
        return rec

    def delete_dim(self, dim_id: str) -> bool:
        for idx, rec in enumerate(self._records):
            if rec.dim_id == dim_id:
                self._push_undo()
                self._records.pop(idx)
                return True
        return False

    def toggle_hide_dim(self, dim_id: str) -> bool:
        rec = self.get_dim(dim_id)
        if rec is None:
            raise KeyError(f"Unknown dim_id: {dim_id}")
        self._push_undo()
        rec.hidden = not rec.hidden
        return rec.hidden

    def equalize_parallel_spacing(
        self,
        dims: Optional[Sequence[ManualDimensionRecord]] = None,
        spacing_mm: float = 9.0,
    ) -> List[ManualDimensionRecord]:
        """Evenly space parallel linear dimensions by `spacing_mm`.

        When `dims` is `None` or references records owned by this controller,
        records an undo snapshot before adjusting positions.
        """
        if dims is None:
            self._push_undo()
            return equalize_parallel_spacing(self._records, spacing_mm=spacing_mm)

        owned_ids = {r.dim_id for r in self._records}
        touches_owned = any(r.dim_id in owned_ids for r in dims)
        if touches_owned:
            self._push_undo()
        return equalize_parallel_spacing(dims, spacing_mm=spacing_mm)

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(self._snapshot())
        self._records = self._undo_stack.pop()
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(self._snapshot())
        self._records = self._redo_stack.pop()
        return True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": 1,
            "mode": self._mode.value,
            "next_seq": self._next_seq,
            "records": [r.to_dict() for r in self._records],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ManualDimController":
        records = [ManualDimensionRecord.from_dict(item) for item in data.get("records", ())]
        ctrl = cls(records=records)
        if "mode" in data:
            ctrl.set_mode(data["mode"])
        if "next_seq" in data:
            ctrl._next_seq = max(ctrl._next_seq, int(data["next_seq"]))
        return ctrl


__all__ = [
    "ManualDimMode",
    "ManualDimensionRecord",
    "ManualDimController",
    "equalize_parallel_spacing",
]
