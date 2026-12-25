#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PySide6 + cadquery-ocp (OCP) 极简三维 STEP 模型外形查看与结构树联动组件 (`src/gui/occ_3d_viewer.py`)。

设计定位（去除与主界面重复的导出、材料表等冗余控件，专注三维模型查看与联动）：
1. 顶部工具条仅保留：
   - `3D 样式`: `着色边线`、`纯着色`、`线框`
   - `标准视角`: `等轴测 (Iso)`、`主视 (Front)`、`俯视 (Top)`、`左视 (Left)`、`右视 (Right)`、`全屏适应 (Fit)`
   - `独立 3D 窗口`（内嵌模式下可一键弹出独立大图查看窗口）
2. 左侧面板仅保留：
   - 模型尺寸/体积/质量概要信息栏
   - 全高 `STEP 结构树`（支持复选框勾选零件显隐、点击树节点高亮并聚焦三维零件、在 3D 视口中点选零件反向高亮结构树节点）。
3. 底层稳定性保障：
   - 窗口显式映射 (`showEvent` 且 `canvas.width() >= 100`) 后再执行 `init_occt()`，杜绝 Windows 下 `TKOpenGl.WinSystem` 报错；
   - 自动将 `LoadedStepModel` 解析或重建为原生 C++ `TopoDS_Shape` 并缓存在 `_NATIVE_TOPODS_CACHE` 与 `self.ais_cache` 中，杜绝 `new_AIS_Shape` 类型错误。
"""
from __future__ import annotations

import ctypes
import math
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from xml.sax.saxutils import escape

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.i18n import tr
from core.models import LoadedStepModel, SolidPartSpec
from engine.occ_guard import occ_locked
from gui.logo_icon import get_app_icon

try:
    from OCP.AIS import AIS_Shape, AIS_Shaded, AIS_WireFrame
    from OCP.Aspect import Aspect_TOL_SOLID
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Builder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.Graphic3d import (
        Graphic3d_MaterialAspect,
        Graphic3d_NOM_DEFAULT,
        Graphic3d_TOR_SPECULAR,
    )
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Prs3d import Prs3d_IsoAspect, Prs3d_LineAspect
    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Compound, TopoDS_Shape

    HAS_OCC_CORE = True
except Exception:
    HAS_OCC_CORE = False
    TopoDS_Shape = Any  # type: ignore
    AIS_Shape = Any  # type: ignore

try:
    from OCP.AIS import (
        AIS_InteractiveContext,
        AIS_SelectionScheme_Replace,
        AIS_SelectionScheme_XOR,
    )
    from OCP.Aspect import Aspect_DisplayConnection, Aspect_NeutralWindow
    from OCP.OpenGl import OpenGl_GraphicDriver
    from OCP.V3d import V3d_Viewer

    HAS_OCC_VIEW = HAS_OCC_CORE
except Exception:
    HAS_OCC_VIEW = False
    AIS_InteractiveContext = Any  # type: ignore
    AIS_SelectionScheme_Replace = None  # type: ignore
    AIS_SelectionScheme_XOR = None  # type: ignore
    Aspect_DisplayConnection = Any  # type: ignore
    Aspect_NeutralWindow = Any  # type: ignore
    OpenGl_GraphicDriver = Any  # type: ignore
    V3d_Viewer = Any  # type: ignore


def _make_win_capsule(win_id: int) -> Any:
    """将 Qt 原生窗口句柄封装为 PyCapsule，供 Aspect_NeutralWindow.SetNativeHandle 使用。"""
    py_capsule_new = ctypes.pythonapi.PyCapsule_New
    py_capsule_new.restype = ctypes.py_object
    py_capsule_new.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
    return py_capsule_new(ctypes.c_void_p(int(win_id)), None, None)


def _enum_attr(cls: Any, flat_name: str, enum_cls_name: str) -> Any:
    """兼容 OCCT 7.x / 8.x scoped enum 的安全读取 helper。"""
    if hasattr(cls, flat_name):
        return getattr(cls, flat_name)
    enum_cls = getattr(cls, enum_cls_name, None)
    if enum_cls is not None and hasattr(enum_cls, flat_name):
        return getattr(enum_cls, flat_name)
    raise AttributeError(f"Cannot resolve enum {cls.__name__}.{flat_name} (or .{enum_cls_name}.{flat_name})")


_PROJ_MAP: Dict[str, Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = {
    "front": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "top": ((0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
    "left": ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    "iso": ((1.0, 1.0, 1.0), (0.0, 1.0, 0.0)),
}


_DEV_COEFF = 0.001
_DEV_ANGLE = 0.12
_MATTE_COLOR = (0.66, 0.69, 0.72)
_HIGHLIGHT_COLOR = (1.00, 0.42, 0.00)
_BG_COLOR = (0.14, 0.17, 0.21)
_WHEEL_ZOOM = 1.18
_PAN_SCALE = 0.72
_DRAG_ZOOM_SCALE = 0.72

_MATERIAL_COLORS: Dict[str, Tuple[float, float, float]] = {
    "q235": (0.62, 0.66, 0.70),
    "q235-a": (0.62, 0.66, 0.70),
    "q235a": (0.62, 0.66, 0.70),
    "q235b": (0.62, 0.66, 0.70),
    "45钢": (0.66, 0.69, 0.73),
    "45": (0.66, 0.69, 0.73),
    "35钢": (0.70, 0.71, 0.73),
    "35": (0.70, 0.71, 0.73),
    "40cr": (0.60, 0.65, 0.72),
    "ht250": (0.52, 0.55, 0.59),
    "尼龙": (0.80, 0.76, 0.68),
    "nylon": (0.80, 0.76, 0.68),
}

_NATIVE_TOPODS_CACHE: Dict[str, Tuple[Any, List[Any]]] = {}


def _is_valid_topods_shape(shp: Any) -> bool:
    """严格校验对象是否为非空原生 C++ `TopoDS_Shape`。"""
    if not HAS_OCC_CORE or shp is None:
        return False
    if not isinstance(shp, TopoDS_Shape):
        return False
    try:
        return not shp.IsNull()
    except Exception:
        return False


def _iter_nodes(nodes: Iterable[dict]):
    for node in nodes or []:
        yield node
        children = node.get("children") or []
        if children:
            yield from _iter_nodes(children)


def _iter_leaves(nodes: Iterable[dict]):
    for node in nodes or []:
        children = node.get("children") or []
        if children:
            yield from _iter_leaves(children)
        else:
            yield node


def _node_key(node: dict, fallback: str = "") -> str:
    return str(node.get("key") or node.get("id") or node.get("name") or fallback)


def _compound_of(shapes):
    if not HAS_OCC_CORE:
        return None
    valid = [s for s in (shapes or []) if _is_valid_topods_shape(s)]
    if not valid:
        return None
    if len(valid) == 1:
        return valid[0]
    with occ_locked():
        builder = BRep_Builder()
        comp = TopoDS_Compound()
        builder.MakeCompound(comp)
        for shp in valid:
            builder.Add(comp, shp)
        return comp


def _build_topods_from_parsed_step(
    shape_or_dict: Any,
    fallback_bbox: Tuple[float, float, float, float, float, float] = (0.0, 0.0, 0.0, 100.0, 80.0, 40.0),
) -> Optional[TopoDS_Shape]:
    if not HAS_OCC_CORE:
        return None
    with occ_locked():
        if _is_valid_topods_shape(shape_or_dict):
            return shape_or_dict

        parsed = shape_or_dict.get("parsed_step") if isinstance(shape_or_dict, dict) else None
        if not isinstance(parsed, dict):
            x0, y0, z0, x1, y1, z1 = fallback_bbox
            dx = max(1.0, float(x1 - x0))
            dy = max(1.0, float(y1 - y0))
            dz = max(1.0, float(z1 - z0))
            try:
                return BRepPrimAPI_MakeBox(gp_Pnt(float(x0), float(y0), float(z0)), dx, dy, dz).Shape()
            except Exception:
                return None

        cyls = list(parsed.get("cylinders_3d") or [])
        has_ext_cyls = any(c.get("is_external", False) for c in cyls)
        bboxes = list(parsed.get("solid_bboxes") or [])
        if not bboxes and not has_ext_cyls:
            if parsed.get("planar_bbox"):
                bboxes = [parsed["planar_bbox"]]
            elif parsed.get("bbox"):
                bboxes = [parsed["bbox"]]
            else:
                bboxes = [fallback_bbox]

        solids_with_bounds: List[Tuple[TopoDS_Shape, Tuple[float, float, float, float, float, float]]] = []

        ext_cyl_boxes: List[Tuple[float, float, float, float, float, float]] = []
        for _c in cyls:
            if not _c.get("is_external", False):
                continue
            _r = float(_c.get("radius", 0.0))
            _ps = _c.get("p_start")
            _pe = _c.get("p_end")
            if _r > 0.5 and _ps and _pe:
                _ax = _c.get("axis") or (1.0, 0.0, 0.0)
                _vx = float(_pe[0]) - float(_ps[0])
                _vy = float(_pe[1]) - float(_ps[1])
                _vz = float(_pe[2]) - float(_ps[2])
                _sp = math.hypot(_vx, _vy, _vz)
                if _sp > 0.5:
                    _nx, _ny, _nz = abs(_vx / _sp), abs(_vy / _sp), abs(_vz / _sp)
                else:
                    _n = math.hypot(float(_ax[0]), float(_ax[1]), float(_ax[2])) or 1.0
                    _nx, _ny, _nz = abs(float(_ax[0]) / _n), abs(float(_ax[1]) / _n), abs(float(_ax[2]) / _n)
                _rx = _r * math.sqrt(max(0.0, 1.0 - _nx * _nx))
                _ry = _r * math.sqrt(max(0.0, 1.0 - _ny * _ny))
                _rz = _r * math.sqrt(max(0.0, 1.0 - _nz * _nz))
                ext_cyl_boxes.append((
                    min(float(_ps[0]), float(_pe[0])) - _rx,
                    min(float(_ps[1]), float(_pe[1])) - _ry,
                    min(float(_ps[2]), float(_pe[2])) - _rz,
                    max(float(_ps[0]), float(_pe[0])) + _rx,
                    max(float(_ps[1]), float(_pe[1])) + _ry,
                    max(float(_ps[2]), float(_pe[2])) + _rz,
                ))

        def _bbox_is_cylinder_wrapper(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> bool:
            if not ext_cyl_boxes:
                return False
            for cx0, cy0, cz0, cx1, cy1, cz1 in ext_cyl_boxes:
                if (
                    abs(x0 - cx0) <= 2.5 and abs(x1 - cx1) <= 2.5
                    and abs(y0 - cy0) <= 2.5 and abs(y1 - cy1) <= 2.5
                    and abs(z0 - cz0) <= 2.5 and abs(z1 - cz1) <= 2.5
                ):
                    return True
            if len(bboxes) == 1 and len(ext_cyl_boxes) >= 2:
                ux0 = min(b[0] for b in ext_cyl_boxes)
                uy0 = min(b[1] for b in ext_cyl_boxes)
                uz0 = min(b[2] for b in ext_cyl_boxes)
                ux1 = max(b[3] for b in ext_cyl_boxes)
                uy1 = max(b[4] for b in ext_cyl_boxes)
                uz1 = max(b[5] for b in ext_cyl_boxes)
                if (
                    abs(x0 - ux0) <= 3.0 and abs(x1 - ux1) <= 3.0
                    and abs(y0 - uy0) <= 3.0 and abs(y1 - uy1) <= 3.0
                    and abs(z0 - uz0) <= 3.0 and abs(z1 - uz1) <= 3.0
                ):
                    return True
            return False

        for sb in bboxes:
            if not sb or len(sb) < 6:
                continue
            x0, y0, z0, x1, y1, z1 = [float(v) for v in sb[:6]]
            if _bbox_is_cylinder_wrapper(x0, y0, z0, x1, y1, z1):
                continue
            dx = max(0.5, x1 - x0)
            dy = max(0.5, y1 - y0)
            dz = max(0.5, z1 - z0)
            try:
                solid = BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), dx, dy, dz).Shape()
                if _is_valid_topods_shape(solid):
                    solids_with_bounds.append((solid, (x0, y0, z0, x1, y1, z1)))
            except Exception:
                continue

        for c in cyls:
            if not c.get("is_external", False):
                continue
            try:
                r = float(c.get("radius", 0.0))
                ps = c.get("p_start")
                pe = c.get("p_end")
                ax = c.get("axis") or (1.0, 0.0, 0.0)
                if r > 0.5 and ps and pe:
                    vx = float(pe[0]) - float(ps[0])
                    vy = float(pe[1]) - float(ps[1])
                    vz = float(pe[2]) - float(ps[2])
                    span = math.hypot(vx, vy, vz)
                    if span > 0.5:
                        nx, ny, nz = vx / span, vy / span, vz / span
                    else:
                        span = max(1.0, span)
                        nx, ny, nz = float(ax[0]), float(ax[1]), float(ax[2])
                        norm = math.hypot(nx, ny, nz) or 1.0
                        nx, ny, nz = nx / norm, ny / norm, nz / norm
                    ext_cyl = BRepPrimAPI_MakeCylinder(
                        gp_Ax2(gp_Pnt(float(ps[0]), float(ps[1]), float(ps[2])), gp_Dir(nx, ny, nz)),
                        r,
                        span,
                    ).Shape()
                    if _is_valid_topods_shape(ext_cyl):
                        cx0 = min(float(ps[0]), float(pe[0])) - r
                        cy0 = min(float(ps[1]), float(pe[1])) - r
                        cz0 = min(float(ps[2]), float(pe[2])) - r
                        cx1 = max(float(ps[0]), float(pe[0])) + r
                        cy1 = max(float(ps[1]), float(pe[1])) + r
                        cz1 = max(float(ps[2]), float(pe[2])) + r
                        solids_with_bounds.append((ext_cyl, (cx0, cy0, cz0, cx1, cy1, cz1)))
            except Exception:
                pass

        solids_out: List[TopoDS_Shape] = []
        for solid, (x0, y0, z0, x1, y1, z1) in solids_with_bounds:
            dx = max(1.0, x1 - x0)
            dy = max(1.0, y1 - y0)
            dz = max(1.0, z1 - z0)
            for c in cyls:
                if c.get("is_external", False):
                    continue
                try:
                    r = float(c.get("radius", 0.0))
                    if r <= 0.2:
                        continue
                    ps = c.get("p_start") or c.get("center")
                    pe = c.get("p_end") or c.get("center")
                    ax = c.get("axis") or (0.0, 0.0, 1.0)
                    cx, cy, cz = c.get("center", ps)
                    if not (
                        x0 - r - 4.0 <= cx <= x1 + r + 4.0
                        and y0 - r - 4.0 <= cy <= y1 + r + 4.0
                        and z0 - r - 4.0 <= cz <= z1 + r + 4.0
                    ):
                        continue
                    span = math.dist(ps, pe) if (ps and pe) else 0.0
                    if span > 0.5 and ps and pe:
                        mcx = 0.5 * (float(ps[0]) + float(pe[0]))
                        mcy = 0.5 * (float(ps[1]) + float(pe[1]))
                        mcz = 0.5 * (float(ps[2]) + float(pe[2]))
                        nx = (float(pe[0]) - float(ps[0])) / span
                        ny = (float(pe[1]) - float(ps[1])) / span
                        nz = (float(pe[2]) - float(ps[2])) / span
                        cut_len = span + 2.0
                    else:
                        mcx, mcy, mcz = float(cx), float(cy), float(cz)
                        nx, ny, nz = float(ax[0]), float(ax[1]), float(ax[2])
                        norm = math.hypot(nx, ny, nz) or 1.0
                        nx, ny, nz = nx / norm, ny / norm, nz / norm
                        cut_len = max(dx, dy, dz) * 1.6
                    orig = gp_Pnt(
                        mcx - nx * (cut_len * 0.5),
                        mcy - ny * (cut_len * 0.5),
                        mcz - nz * (cut_len * 0.5),
                    )
                    cyl_s = BRepPrimAPI_MakeCylinder(gp_Ax2(orig, gp_Dir(nx, ny, nz)), r, cut_len).Shape()
                    cut_op = BRepAlgoAPI_Cut(solid, cyl_s)
                    if cut_op.IsDone() and _is_valid_topods_shape(cut_op.Shape()):
                        solid = cut_op.Shape()
                except Exception:
                    pass
            if _is_valid_topods_shape(solid):
                solids_out.append(solid)

        return _compound_of(solids_out)


def _read_native_step_file_safe(step_path: Path) -> Optional[TopoDS_Shape]:
    if not HAS_OCC_CORE or not step_path or not step_path.exists():
        return None
    tmp_path: Optional[Path] = None
    try:
        path_is_ascii = True
        try:
            str(step_path).encode("ascii")
        except UnicodeEncodeError:
            path_is_ascii = False

        if path_is_ascii:
            with occ_locked():
                reader = STEPControl_Reader()
                status = reader.ReadFile(str(step_path))
                if status == IFSelect_RetDone:
                    reader.TransferRoots()
                    main_shape = reader.OneShape()
                    if _is_valid_topods_shape(main_shape):
                        exp_f = TopExp_Explorer(main_shape, TopAbs_FACE)
                        if exp_f.More():
                            return main_shape

        fd, tmp_name = tempfile.mkstemp(suffix=".stp", prefix="step2dxf_occ3d_")
        os.close(fd)
        tmp_path = Path(tmp_name)
        tmp_path.write_bytes(step_path.read_bytes())
        with occ_locked():
            reader = STEPControl_Reader()
            status = reader.ReadFile(str(tmp_path))
            if status == IFSelect_RetDone:
                reader.TransferRoots()
                main_shape = reader.OneShape()
                if _is_valid_topods_shape(main_shape):
                    exp_f = TopExp_Explorer(main_shape, TopAbs_FACE)
                    if exp_f.More():
                        return main_shape
    except Exception:
        pass
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
    return None


def _resolve_model_topods_shapes(
    model: LoadedStepModel,
    step_path: Optional[Path] = None,
) -> Tuple[Optional[TopoDS_Shape], List[Optional[TopoDS_Shape]]]:
    if not HAS_OCC_CORE:
        return model.shape, [it.part_shape for it in model.bom_items]

    raw_fp = str(step_path or model.file_path or "").split("#")[0]
    p = Path(raw_fp) if raw_fp else None

    # Built-in parametric STEP samples generated by step2dxf store holes as HCIR cylinders
    # without inner FACE_BOUND loops on box faces; synthesize boolean-cut 3D solids for those
    # so every hole shown in 2D is accurately drilled in 3D shaded view too!
    is_step2dxf_sample = False
    if p is not None and p.exists():
        try:
            head_txt = p.read_bytes()[:800].decode("utf-8", errors="ignore")
            is_step2dxf_sample = ("STEP AP214 Generator" in head_txt) or ("'step2dxf'" in head_txt)
        except Exception:
            is_step2dxf_sample = False

    has_parsed_cyls = bool(
        isinstance(model.shape, dict)
        and isinstance(model.shape.get("parsed_step"), dict)
        and model.shape["parsed_step"].get("cylinders_3d")
    )

    # For real external CAD STEP files (SolidWorks/NX/Creo/CATIA/Inventor), prefer the native OCC B-Rep directly.
    from engine.step_reader import get_occ_shape
    if not (is_step2dxf_sample and has_parsed_cyls):
        attached_main = get_occ_shape(model.shape)
        if not _is_valid_topods_shape(attached_main) and _is_valid_topods_shape(model.shape):
            attached_main = model.shape
        if _is_valid_topods_shape(attached_main):
            part_shapes = []
            for it in model.bom_items:
                part = get_occ_shape(it.part_shape)
                if not _is_valid_topods_shape(part) and _is_valid_topods_shape(it.part_shape):
                    part = it.part_shape
                part_shapes.append(part if _is_valid_topods_shape(part) else attached_main)
            return attached_main, part_shapes
    cache_key = ""
    if p is not None and p.exists():
        try:
            st = p.stat()
            cache_key = f"{p.resolve()}|{st.st_mtime_ns}|{st.st_size}|{len(model.bom_items)}"
        except Exception:
            cache_key = str(p)

    if cache_key and cache_key in _NATIVE_TOPODS_CACHE:
        return _NATIVE_TOPODS_CACHE[cache_key]

    has_parsed_cyls = bool(
        isinstance(model.shape, dict)
        and isinstance(model.shape.get("parsed_step"), dict)
        and model.shape["parsed_step"].get("cylinders_3d")
    )
    native_main = None if has_parsed_cyls else (_read_native_step_file_safe(p) if (p is not None and p.exists()) else None)
    if _is_valid_topods_shape(native_main):
        solids: List[TopoDS_Shape] = []
        with occ_locked():
            exp = TopExp_Explorer(native_main, TopAbs_SOLID)
            while exp.More():
                try:
                    s_item = TopoDS.Solid(exp.Current())
                    if _is_valid_topods_shape(s_item):
                        solids.append(s_item)
                except Exception:
                    pass
                exp.Next()

        if len(solids) == len(model.bom_items) and len(solids) > 0:
            part_shapes = solids
        elif len(solids) > 0 and len(model.bom_items) == 1:
            part_shapes = [native_main]
        elif len(solids) > 0:
            part_shapes = [solids[i % len(solids)] for i in range(len(model.bom_items))]
        else:
            part_shapes = [native_main for _ in model.bom_items]

        res_pair = (native_main, part_shapes)
        if cache_key:
            _NATIVE_TOPODS_CACHE[cache_key] = res_pair
        return res_pair

    if len(model.bom_items) <= 1:
        main_built = _build_topods_from_parsed_step(model.shape, fallback_bbox=model.bbox_3d)
        part_shapes_built = [main_built] if (_is_valid_topods_shape(main_built) and model.bom_items) else []
        res_pair = (main_built, part_shapes_built)
        if cache_key and _is_valid_topods_shape(main_built):
            _NATIVE_TOPODS_CACHE[cache_key] = res_pair
        return res_pair

    part_shapes_built: List[Optional[TopoDS_Shape]] = []
    covered_ext_keys = set()
    for it in model.bom_items:
        ips = it.part_shape.get("parsed_step") if isinstance(it.part_shape, dict) else None
        if isinstance(ips, dict):
            for _c in (ips.get("cylinders_3d") or []):
                if _c.get("is_external", False):
                    _ps = _c.get("p_start") or (0, 0, 0)
                    _pe = _c.get("p_end") or (0, 0, 0)
                    covered_ext_keys.add((
                        round(float(_c.get("radius", 0.0)), 1),
                        round(float(_ps[0]), 1), round(float(_ps[1]), 1), round(float(_ps[2]), 1),
                        round(float(_pe[0]), 1), round(float(_pe[1]), 1), round(float(_pe[2]), 1),
                    ))
        p_shp = _build_topods_from_parsed_step(it.part_shape, fallback_bbox=it.bbox)
        part_shapes_built.append(p_shp if _is_valid_topods_shape(p_shp) else None)

    # Collect any external cylinders on the main assembly that were NOT owned by individual box bom_items
    # (e.g., GB-301..305 motor/gearbox drums, heat exchanger shells, hydraulic cylinders, shafts)
    extra_ext_cyls = []
    main_ps = model.shape.get("parsed_step") if isinstance(model.shape, dict) else None
    if isinstance(main_ps, dict):
        all_main_cyls = list(main_ps.get("cylinders_3d") or [])
        all_holes = [c for c in all_main_cyls if not c.get("is_external", False)]
        for _c in all_main_cyls:
            if not _c.get("is_external", False):
                continue
            _ps = _c.get("p_start") or (0, 0, 0)
            _pe = _c.get("p_end") or (0, 0, 0)
            ckey = (
                round(float(_c.get("radius", 0.0)), 1),
                round(float(_ps[0]), 1), round(float(_ps[1]), 1), round(float(_ps[2]), 1),
                round(float(_pe[0]), 1), round(float(_pe[1]), 1), round(float(_pe[2]), 1),
            )
            if ckey not in covered_ext_keys:
                extra_ext_cyls.append(_c)
        if extra_ext_cyls:
            extra_shape = _build_topods_from_parsed_step(
                {"parsed_step": {"solid_bboxes": [], "cylinders_3d": extra_ext_cyls + all_holes}},
                fallback_bbox=model.bbox_3d,
            )
            if _is_valid_topods_shape(extra_shape):
                part_shapes_built.append(extra_shape)

    valid_parts = [ps for ps in part_shapes_built if _is_valid_topods_shape(ps)]
    main_built = _compound_of(valid_parts)
    if not _is_valid_topods_shape(main_built):
        main_built = _build_topods_from_parsed_step(model.shape, fallback_bbox=model.bbox_3d)

    if not valid_parts and _is_valid_topods_shape(main_built):
        part_shapes_built = [main_built for _ in model.bom_items]
    else:
        part_shapes_built = [ps if _is_valid_topods_shape(ps) else main_built for ps in part_shapes_built]

    res_pair = (main_built, part_shapes_built)
    if cache_key and _is_valid_topods_shape(main_built):
        _NATIVE_TOPODS_CACHE[cache_key] = res_pair
    return res_pair


def _apply_drawer(drw, *, face_boundary: bool = False, line_aspect=None):
    if not HAS_OCC_CORE or drw is None:
        return
    drw.SetDeviationCoefficient(_DEV_COEFF)
    drw.SetDeviationAngle(_DEV_ANGLE)
    drw.SetIsoOnPlane(False)
    drw.SetIsoOnTriangulation(False)
    gray = Quantity_Color(0.50, 0.50, 0.50, Quantity_TOC_RGB)
    for get_asp, set_asp in (
        (drw.UIsoAspect, drw.SetUIsoAspect),
        (drw.VIsoAspect, drw.SetVIsoAspect),
    ):
        asp = get_asp()
        if asp is None:
            set_asp(Prs3d_IsoAspect(gray, Aspect_TOL_SOLID, 1.0, 0))
        else:
            asp.SetNumber(0)
    if face_boundary:
        drw.SetFaceBoundaryDraw(True)
        if line_aspect is not None:
            drw.SetFaceBoundaryAspect(line_aspect)
    else:
        drw.SetFaceBoundaryDraw(False)


def _trim_float(value: float, decimals: int) -> str:
    text = f"{float(value):.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def format_length_mm(value_mm) -> str:
    v = float(value_mm or 0.0)
    if abs(v) >= 10000:
        return f"{_trim_float(v / 1000.0, 3)} m"
    return f"{v:,.1f} mm"


def format_area_mm2(value_mm2) -> str:
    v = float(value_mm2 or 0.0)
    if abs(v) >= 1_000_000:
        return f"{_trim_float(v / 1_000_000.0, 3)} m²"
    return f"{v:,.1f} mm²"


def format_volume_mm3(value_mm3) -> str:
    v = float(value_mm3 or 0.0)
    av = abs(v)
    if av >= 10_000_000:
        return f"{_trim_float(v / 1_000_000_000.0, 3)} m³"
    if av >= 1000:
        return f"{v / 1000.0:,.1f} cm³"
    return f"{v:,.1f} mm³"


def format_mass_kg(value_kg) -> str:
    v = float(value_kg or 0.0)
    if abs(v) >= 1000:
        return f"{_trim_float(v / 1000.0, 3)} t"
    return f"{v:.2f} kg"


def format_bbox_mm(size) -> str:
    sx, sy, sz = float(size[0]), float(size[1]), float(size[2])
    if max(abs(sx), abs(sy), abs(sz)) >= 10000:
        return f"{sx / 1000.0:.3f} × {sy / 1000.0:.3f} × {sz / 1000.0:.3f} m"
    return f"{sx:.1f} × {sy:.1f} × {sz:.1f} mm"


def format_qty_text(text: str) -> str:
    def _num(group: str) -> float:
        return float(group.replace(",", ""))

    def bbox_repl(m):
        return format_bbox_mm((_num(m.group(1)), _num(m.group(2)), _num(m.group(3))))

    def vol_repl(m):
        return format_volume_mm3(_num(m.group(1)))

    def area_repl(m):
        return format_area_mm2(_num(m.group(1)))

    def len_repl(m):
        return format_length_mm(_num(m.group(1)))

    text = re.sub(
        r"(-?[\d,]+(?:\.\d+)?)\s*[×xX]\s*(-?[\d,]+(?:\.\d+)?)\s*[×xX]\s*(-?[\d,]+(?:\.\d+)?)\s*mm(?![²³\w^])",
        bbox_repl,
        text,
    )
    text = re.sub(r"(-?[\d,]+(?:\.\d+)?)\s*mm(?:³|\^3)", vol_repl, text)
    text = re.sub(r"(-?[\d,]+(?:\.\d+)?)\s*mm(?:²|\^2)", area_repl, text)
    text = re.sub(r"(-?[\d,]+(?:\.\d+)?)\s*mm(?![²³\w^])", len_repl, text)
    return text


def _norm_material(mat) -> str:
    return " ".join(str(mat or "").strip().split())


def _color_for_material(mat) -> Tuple[float, float, float]:
    raw = _norm_material(mat)
    key = raw.lower().replace(" ", "")
    if key in _MATERIAL_COLORS:
        return _MATERIAL_COLORS[key]
    if "尼龙" in raw or "nylon" in key:
        return _MATERIAL_COLORS["尼龙"]
    if key.startswith("q235") or raw.upper().startswith("Q235"):
        return _MATERIAL_COLORS["q235"]
    if raw.startswith("35"):
        return _MATERIAL_COLORS["35钢"]
    if raw.startswith("45"):
        return _MATERIAL_COLORS["45钢"]
    return _MATTE_COLOR


def _shape_owns(container: TopoDS_Shape, picked: TopoDS_Shape) -> bool:
    if not _is_valid_topods_shape(container) or not _is_valid_topods_shape(picked):
        return False
    with occ_locked():
        if picked.IsSame(container):
            return True
        exp = TopExp_Explorer(container, picked.ShapeType())
        while exp.More():
            if exp.Current().IsSame(picked):
                return True
            exp.Next()
        return False


def export_xlsx(path, headers, rows) -> None:
    """不依赖第三方库，写一份 Excel 能打开的标准 OpenXML `.xlsx` 文件（供材料表编辑弹窗复用）。"""
    def col_name(idx: int) -> str:
        name = ""
        while idx:
            idx, rem = divmod(idx - 1, 26)
            name = chr(65 + rem) + name
        return name

    def cell_xml(col, row, value):
        ref = f"{col_name(col)}{row}"
        if isinstance(value, bool):
            text = escape(str(value))
            return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'
        if isinstance(value, (int, float)):
            return f'<c r="{ref}" t="n"><v>{value}</v></c>'
        text = escape("" if value is None else str(value))
        return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'

    body = []
    for r, row in enumerate([list(headers)] + [list(x) for x in rows], start=1):
        cells = "".join(cell_xml(c, r, v) for c, v in enumerate(row, start=1))
        body.append(f'<row r="{r}">{cells}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(body)}</sheetData></worksheet>'
    )
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>
"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>
"""
    workbook = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="材料表" sheetId="1" r:id="rId1"/></sheets>
</workbook>
"""
    wb_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>
"""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)


class _Fallback3dProjectionCanvas(QWidget):
    def __init__(self, viewer_widget: "Occ3dViewerWidget", parent=None) -> None:
        super().__init__(parent)
        self.viewer_widget = viewer_widget
        self.yaw_deg = 45.0
        self.pitch_deg = 30.0
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._last_pos = None

    def set_view_angles(self, mode: str) -> None:
        angles = {
            "iso": (45.0, 30.0),
            "front": (0.0, 0.0),
            "top": (0.0, 90.0),
            "left": (-90.0, 0.0),
            "right": (90.0, 0.0),
        }
        if mode in angles:
            self.yaw_deg, self.pitch_deg = angles[mode]
        if mode == "fit":
            self.zoom = 1.0
            self.pan_x = 0.0
            self.pan_y = 0.0
        if hasattr(self, "update"):
            self.update()

    def paintEvent(self, event) -> None:
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QPainter, QPen
        p = QPainter(self)
        p.fillRect(0, 0, self.width(), self.height(), QColor("#1e293b"))
        model = getattr(self.viewer_widget, "loaded_model", None)
        if not model or not isinstance(model.shape, dict):
            p.end()
            return
        parsed = model.shape.get("parsed_step", {})
        bbox = parsed.get("bbox", model.bbox_3d)
        cx = 0.5 * (bbox[0] + bbox[3])
        cy = 0.5 * (bbox[1] + bbox[4])
        cz = 0.5 * (bbox[2] + bbox[5])
        span = max(10.0, bbox[3] - bbox[0], bbox[4] - bbox[1], bbox[5] - bbox[2])
        sc = (min(self.width(), self.height()) * 0.68 / span) * self.zoom
        yaw = math.radians(self.yaw_deg)
        pitch = math.radians(self.pitch_deg)
        cy_w, sy_w = math.cos(yaw), math.sin(yaw)
        cp_w, sp_w = math.cos(pitch), math.sin(pitch)
        ox = self.width() * 0.5 + self.pan_x
        oy = self.height() * 0.5 + self.pan_y

        def _proj(pt):
            dx, dy, dz = pt[0] - cx, pt[1] - cy, pt[2] - cz
            rx = dx * cy_w - dy * sy_w
            ry = dx * sy_w + dy * cy_w
            uz = dz * cp_w - ry * sp_w
            return QPointF(ox + rx * sc, oy - uz * sc)

        p.setPen(QPen(QColor("#93c5fd"), 1.3))
        for p1, p2 in parsed.get("segments_3d", []):
            p.drawLine(_proj(p1), _proj(p2))
        p.setPen(QPen(QColor("#38bdf8"), 1.2))
        for cir in parsed.get("circles_3d", []):
            cc = cir["center"]
            r = cir["radius"]
            ax = cir["axis"]
            u = (1.0, 0.0, 0.0) if abs(ax[0]) < 0.9 else (0.0, 1.0, 0.0)
            v = (ax[1]*u[2]-ax[2]*u[1], ax[2]*u[0]-ax[0]*u[2], ax[0]*u[1]-ax[1]*u[0])
            pts = [
                _proj((
                    cc[0] + r * (u[0]*math.cos(a) + v[0]*math.sin(a)),
                    cc[1] + r * (u[1]*math.cos(a) + v[1]*math.sin(a)),
                    cc[2] + r * (u[2]*math.cos(a) + v[2]*math.sin(a)),
                ))
                for a in [k * math.pi / 12.0 for k in range(25)]
            ]
            for idx_pt in range(len(pts) - 1):
                p.drawLine(pts[idx_pt], pts[idx_pt + 1])
        p.end()


class _OcctNeutralViewport(QWidget):
    """OCP 原生 Aspect_NeutralWindow + OpenGl_GraphicDriver + V3d_View + AIS_InteractiveContext 视口组件。"""

    sig_topods_selected = Signal(list)
    _CLICK_PX = 6

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        wa = getattr(Qt, "WidgetAttribute", None)
        for attr_name in (
            "WA_PaintOnScreen",
            "WA_NoSystemBackground",
            "WA_NativeWindow",
            "WA_DontCreateNativeAncestors",
        ):
            flag = getattr(wa, attr_name, None) if wa is not None else getattr(Qt, attr_name, None)
            if flag is not None and hasattr(self, "setAttribute"):
                try:
                    self.setAttribute(flag, True)
                except Exception:
                    pass
        if hasattr(self, "setMouseTracking"):
            try:
                self.setMouseTracking(True)
            except Exception:
                pass
        fp = getattr(Qt, "FocusPolicy", None)
        strong_focus = getattr(fp, "StrongFocus", None) if fp is not None else getattr(Qt, "StrongFocus", None)
        if strong_focus is not None and hasattr(self, "setFocusPolicy"):
            try:
                self.setFocusPolicy(strong_focus)
            except Exception:
                pass

        self._ready = False
        self._display_conn: Any = None
        self._driver: Any = None
        self._viewer: Any = None
        self._view: Any = None
        self._win: Any = None
        self._context: Any = None

        self._drag_mode = ""  # "orbit" | "pan" | "zoom"
        self._press_pos: Any = None
        self._last_pos: Any = None
        self._orbit_started = False

    def paintEngine(self) -> Any:
        return None

    def paintEvent(self, _event: Any) -> None:
        if self._ready and self._view is not None and self.isVisible():
            try:
                with occ_locked():
                    self._view.Redraw()
            except Exception:
                pass

    def _dpr(self) -> float:
        try:
            return max(1.0, float(self.devicePixelRatioF()))
        except Exception:
            try:
                return max(1.0, float(self.devicePixelRatio()))
            except Exception:
                return 1.0

    def _phys(self, lx: float, ly: float) -> Tuple[int, int]:
        d = self._dpr()
        return int(round(lx * d)), int(round(ly * d))

    def _phys_size(self) -> Tuple[int, int]:
        d = self._dpr()
        return (
            max(1, int(round(max(1, self.width()) * d))),
            max(1, int(round(max(1, self.height()) * d))),
        )

    def _event_pos(self, event: Any) -> Any:
        return event.position().toPoint() if hasattr(event, "position") else event.pos()

    def init_occt(self) -> bool:
        if self._ready:
            return True
        if not HAS_OCC_VIEW or not HAS_OCC_CORE:
            return False
        if not hasattr(self, "winId"):
            return False
        with occ_locked():
            self._display_conn = Aspect_DisplayConnection()
            self._driver = OpenGl_GraphicDriver(self._display_conn)
            self._viewer = V3d_Viewer(self._driver)
            self._viewer.SetDefaultLights()
            self._viewer.SetLightOn()
            self._view = self._viewer.CreateView()

            w, h = self._phys_size()
            self._win = Aspect_NeutralWindow()
            self._win.SetNativeHandle(_make_win_capsule(int(self.winId())))
            self._win.SetSize(w, h)
            self._view.SetWindow(self._win)
            if not self._win.IsMapped():
                self._win.Map()

            self._view.SetBackgroundColor(Quantity_Color(*_BG_COLOR, Quantity_TOC_RGB))
            try:
                params = self._view.ChangeRenderingParams()
                params.NbMsaaSamples = 0
            except Exception:
                pass

            self._context = AIS_InteractiveContext(self._viewer)
            self._context.SetDisplayMode(AIS_Shaded, False)
            _apply_drawer(self._context.DefaultDrawer())

            proj, up = _PROJ_MAP["iso"]
            self._view.SetProj(*proj)
            self._view.SetUp(*up)
            self._view.MustBeResized()
            self._view.Redraw()
            self._ready = True
        return True

    def sync_size(self) -> None:
        if not self._ready or self._win is None or self._view is None:
            return
        w, h = self._phys_size()
        try:
            with occ_locked():
                self._win.SetSize(w, h)
                self._view.MustBeResized()
        except Exception:
            pass

    def set_standard_view(self, mode: str, fit: bool = True) -> None:
        if not self._ready or self._view is None:
            return
        with occ_locked():
            if mode in _PROJ_MAP:
                proj, up = _PROJ_MAP[mode]
                self._view.SetProj(*proj)
                self._view.SetUp(*up)
            self._view.MustBeResized()
            if fit or mode == "fit":
                self._view.FitAll(0.05, False)
                self._view.ZFitAll()
            self._view.Redraw()

    def fit_all(self) -> None:
        if not self._ready or self._view is None:
            return
        with occ_locked():
            self._view.FitAll(0.05, False)
            self._view.ZFitAll()
            self._view.Redraw()

    def _collect_selected_shapes(self) -> List[TopoDS_Shape]:
        picked: List[TopoDS_Shape] = []
        if self._context is None:
            return picked
        self._context.InitSelected()
        while self._context.MoreSelected():
            shp = None
            try:
                shp = self._context.SelectedShape()
            except Exception:
                shp = None
            if not _is_valid_topods_shape(shp):
                try:
                    inter = self._context.SelectedInteractive()
                    if inter is not None and hasattr(inter, "Shape"):
                        shp = inter.Shape()
                except Exception:
                    shp = None
            if _is_valid_topods_shape(shp):
                picked.append(shp)
            self._context.NextSelected()
        return picked

    def mousePressEvent(self, event: Any) -> None:
        if not self._ready or self._view is None:
            return
        pt = self._event_pos(event)
        self._last_pos = pt
        btn = event.button()
        if btn == Qt.MouseButton.LeftButton:
            self._press_pos = pt
            self._drag_mode = "orbit"
            self._orbit_started = False
        elif btn == Qt.MouseButton.MiddleButton:
            self._drag_mode = "pan"
        elif btn == Qt.MouseButton.RightButton:
            self._drag_mode = "zoom"

    def mouseMoveEvent(self, event: Any) -> None:
        if not self._ready or self._view is None:
            return
        pt = self._event_pos(event)
        buttons = event.buttons()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        dpr = self._dpr()

        if buttons == Qt.MouseButton.LeftButton and not shift and self._drag_mode == "orbit":
            if self._press_pos is not None:
                dx = abs(pt.x() - self._press_pos.x())
                dy = abs(pt.y() - self._press_pos.y())
                if max(dx, dy) <= self._CLICK_PX:
                    return
                with occ_locked():
                    if not self._orbit_started:
                        spx, spy = self._phys(self._press_pos.x(), self._press_pos.y())
                        self._view.StartRotation(spx, spy)
                        self._orbit_started = True
                    px, py = self._phys(pt.x(), pt.y())
                    self._view.Rotation(px, py)
                    self._view.Redraw()
            self._last_pos = pt
            return

        if buttons == Qt.MouseButton.MiddleButton and self._drag_mode == "pan":
            if self._last_pos is not None:
                dx = int(round((pt.x() - self._last_pos.x()) * _PAN_SCALE * dpr))
                dy = int(round((pt.y() - self._last_pos.y()) * _PAN_SCALE * dpr))
                if dx != 0 or dy != 0:
                    with occ_locked():
                        self._view.Pan(dx, -dy)
                        self._view.Redraw()
            self._last_pos = pt
            return

        if buttons == Qt.MouseButton.RightButton and not shift and self._drag_mode == "zoom":
            if self._last_pos is not None:
                sx, sy = self._phys(self._last_pos.x(), self._last_pos.y())
                ex = sx + int(round((pt.x() - self._last_pos.x()) * _DRAG_ZOOM_SCALE * dpr))
                ey = sy + int(round((pt.y() - self._last_pos.y()) * _DRAG_ZOOM_SCALE * dpr))
                if ex != sx or ey != sy:
                    with occ_locked():
                        try:
                            self._view.StartZoomAtPoint(sx, sy)
                            self._view.ZoomAtPoint(sx, sy, ex, ey)
                            self._view.Redraw()
                        except Exception:
                            try:
                                delta_y = self._last_pos.y() - pt.y()
                                self._view.SetZoom(1.0 + delta_y * 0.005)
                                self._view.Redraw()
                            except Exception:
                                pass
            self._last_pos = pt
            return

    def mouseReleaseEvent(self, event: Any) -> None:
        if not self._ready or self._view is None:
            return
        pt = self._event_pos(event)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if event.button() == Qt.MouseButton.LeftButton:
            is_click = (
                self._press_pos is not None
                and max(abs(pt.x() - self._press_pos.x()), abs(pt.y() - self._press_pos.y())) <= self._CLICK_PX
            )
            if is_click and self._context is not None:
                px, py = self._phys(pt.x(), pt.y())
                picked: List[TopoDS_Shape] = []
                try:
                    with occ_locked():
                        self._context.MoveTo(px, py, self._view, False)
                        scheme = AIS_SelectionScheme_XOR if shift else AIS_SelectionScheme_Replace
                        if scheme is not None:
                            self._context.SelectDetected(scheme)
                        else:
                            self._context.SelectDetected()
                        picked = self._collect_selected_shapes()
                        self._view.Redraw()
                except Exception:
                    picked = []
                self.sig_topods_selected.emit(picked)
        self._press_pos = None
        self._drag_mode = ""
        self._orbit_started = False

    def wheelEvent(self, event: Any) -> None:
        if not self._ready or self._view is None or not self.isVisible():
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        notches = max(1, abs(int(round(delta / 120.0)))) if abs(delta) >= 60 else 1
        factor = _WHEEL_ZOOM ** notches if delta > 0 else (1.0 / _WHEEL_ZOOM) ** notches
        pt = self._event_pos(event)
        px, py = self._phys(pt.x(), pt.y())
        try:
            with occ_locked():
                self._view.StartZoomAtPoint(px, py)
                dx = int(round(120.0 * (factor - 1.0)))
                self._view.ZoomAtPoint(px, py, px + dx, py)
                self._view.Redraw()
        except Exception:
            try:
                with occ_locked():
                    self._view.SetZoom(factor)
                    self._view.Redraw()
            except Exception:
                pass
        if hasattr(event, "accept"):
            event.accept()


def _create_occ_qt_canvas(parent_widget: QWidget):
    if not HAS_OCC_VIEW:
        return _Fallback3dProjectionCanvas(parent_widget, parent_widget), False
    try:
        canvas = _OcctNeutralViewport(parent_widget)
        return canvas, True
    except Exception:
        return _Fallback3dProjectionCanvas(parent_widget, parent_widget), False


class Occ3dViewerWidget(QWidget):
    """
    精简纯粹的 PySide6 + OCCT 三维 STEP 模型查看与结构树联动组件：
    - 去除重复的导出与材料表表格控件，仅保留三维显示样式切换、标准视角切换、以及左侧全高 `STEP 结构树`；
    - 支持勾选结构树节点显隐零件、点击结构树节点橙色高亮并聚焦零件、在 3D 视口中点击零件同步定位结构树节点。
    """

    status_message_changed = Signal(str)
    part_sheet_requested = Signal(int)

    def __init__(self, parent=None, allow_popout: bool = False, lang: str = "zh_CN") -> None:
        super().__init__(parent)
        self.allow_popout = False
        self.lang = lang
        self.part_title = tr("occ_no_model", lang)
        self.current_step_path: Optional[Path] = None
        self.loaded_model: Optional[LoadedStepModel] = None

        self.final_shape: Optional[TopoDS_Shape] = None
        self.feature_tree: List[Dict[str, Any]] = []
        self.volume_mm3 = 0.0
        self.mass_kg = 0.0
        self.status_lines: List[str] = []
        self.tree_mode = "assembly"
        self.current_style_idx = 0
        self.hidden_keys = set()
        self.selected_key: Optional[str] = None
        self.selected_keys = set()
        self.part_material = "45钢"
        self.bom_rows: List[Dict[str, Any]] = []
        self._syncing_selection = False
        self._tree_updating = False
        self._standalone_dlg: Optional[QDialog] = None

        self.ais_cache: Dict[Tuple[str, str], Any] = {}
        self.displayed = set()
        self._occ_inited = False
        self._model_ready = False
        self._need_fit = False

        self.display = None
        self.context = None
        self.view = None

        self._build_ui()

    def _build_ui(self) -> None:
        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(4)

        # 顶部精简工具条：仅保留 3D 样式切换、标准视角切换、独立窗口按钮
        ctrl_bar = QWidget(self)
        ctrl_lay = QHBoxLayout(ctrl_bar)
        ctrl_lay.setContentsMargins(8, 6, 8, 4)
        ctrl_lay.setSpacing(6)

        self.lbl_style_hdr = QLabel("<b>样式:</b>")
        ctrl_lay.addWidget(self.lbl_style_hdr)
        self.style_group = QButtonGroup(self)
        if hasattr(self.style_group, "setExclusive"):
            self.style_group.setExclusive(True)
        self._style_buttons: List[QRadioButton] = []
        for idx, label in enumerate(["着色边线", "纯着色", "线框"]):
            rb = QRadioButton(label)
            rb.setChecked(idx == 0)
            if hasattr(self.style_group, "addButton"):
                self.style_group.addButton(rb, idx)
            rb.clicked.connect(lambda _=False, i=idx: self._on_style_changed(i))
            ctrl_lay.addWidget(rb)
            self._style_buttons.append(rb)

        self.lbl_view_hdr = QLabel("  |  <b>视角:</b>")
        ctrl_lay.addWidget(self.lbl_view_hdr)
        self._view_buttons: List[QPushButton] = []
        for label, mode in [
            ("等轴测", "iso"),
            ("主视", "front"),
            ("俯视", "top"),
            ("左视", "left"),
            ("右视", "right"),
            ("全屏居中", "fit"),
        ]:
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, m=mode: self._set_standard_view(m))
            ctrl_lay.addWidget(btn)
            self._view_buttons.append(btn)

        ctrl_lay.addStretch(1)
        self.btn_open_2d_sheet = QPushButton(tr("occ_btn_open_2d_sheet", self.lang))
        self.btn_open_2d_sheet.clicked.connect(self.request_open_selected_part_2d_sheet)
        ctrl_lay.addWidget(self.btn_open_2d_sheet)
        root_lay.addWidget(ctrl_bar)

        # 中部左右分栏：左侧全高 STEP 结构树（显隐与高亮联动），右侧 OCCT 3D 交互视口
        splitter = QSplitter(Qt.Horizontal, self)
        self._splitter = splitter
        root_lay.addWidget(splitter, 1)

        left_panel = QWidget(splitter)
        left_panel.setMinimumWidth(240)
        left_panel.setMaximumWidth(320)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(6, 4, 6, 6)
        left_layout.setSpacing(6)

        self.hdr = QLabel("<b>STEP 结构树</b>")
        if hasattr(self.hdr, "setWordWrap"):
            self.hdr.setWordWrap(True)
        left_layout.addWidget(self.hdr)

        self.tree = QTreeWidget(left_panel)
        if hasattr(self.tree, "setAlternatingRowColors"):
            self.tree.setAlternatingRowColors(False)
        if hasattr(self.tree, "setHeaderLabels"):
            self.tree.setHeaderLabels(["零件节点", "材料 / 数量"])
        if hasattr(self.tree, "setColumnWidth"):
            self.tree.setColumnWidth(0, 185)
        if hasattr(self.tree, "itemClicked"):
            self.tree.itemClicked.connect(self._on_tree_item_clicked)
        if hasattr(self.tree, "itemDoubleClicked"):
            self.tree.itemDoubleClicked.connect(self._on_tree_item_double_clicked)
        if hasattr(self.tree, "itemChanged"):
            self.tree.itemChanged.connect(self._on_tree_item_changed)
        left_layout.addWidget(self.tree, 1)

        self.canvas, self._has_native_occ_canvas = _create_occ_qt_canvas(self)
        if hasattr(self.canvas, "setMinimumSize"):
            self.canvas.setMinimumSize(420, 320)

        splitter.addWidget(left_panel)
        splitter.addWidget(self.canvas)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([270, 990])

    def _emit_status(self, msg: str) -> None:
        self.status_message_changed.emit(msg)

    def _is_canvas_ready_for_gl(self) -> bool:
        if not self._has_native_occ_canvas:
            return False
        try:
            return (
                bool(self.isVisible())
                and bool(self.canvas.isVisible())
                and int(self.canvas.width()) >= 100
                and int(self.canvas.height()) >= 100
            )
        except Exception:
            return False

    def showEvent(self, event) -> None:
        super().showEvent(event)
        try:
            QTimer.singleShot(0, self._boot_viewport)
        except Exception:
            self._boot_viewport()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._resize_view_and_maybe_fit()

    def _resize_view_and_maybe_fit(self) -> None:
        if not self._occ_inited or not self._has_native_occ_canvas or self.view is None:
            return
        try:
            if hasattr(self.canvas, "sync_size"):
                self.canvas.sync_size()
            else:
                with occ_locked():
                    self.view.MustBeResized()
            if (
                self._need_fit
                and self._model_ready
                and self.canvas.width() >= 100
                and self.canvas.height() >= 100
            ):
                with occ_locked():
                    self.view.FitAll(0.05, False)
                    self.view.ZFitAll()
                    self.view.Redraw()
                self._need_fit = False
        except Exception:
            pass

    def _boot_viewport(self) -> None:
        if not self._has_native_occ_canvas:
            self._occ_inited = True
            return
        if not self._is_canvas_ready_for_gl():
            if hasattr(self, "isVisible") and self.isVisible():
                try:
                    QTimer.singleShot(40, self._boot_viewport)
                except Exception:
                    pass
            return
        if not self._occ_inited:
            self._ensure_occ_viewport_inited()
        if self._model_ready:
            self.refresh_display(recompute_hlr=False)
            self._resize_view_and_maybe_fit()

    def _fallback_to_projection_canvas(self) -> None:
        self._has_native_occ_canvas = False
        self.display = None
        self.context = None
        self.view = None
        self._occ_inited = True
        if isinstance(self.canvas, _Fallback3dProjectionCanvas):
            return
        try:
            fb = _Fallback3dProjectionCanvas(self, self)
            if hasattr(fb, "setMinimumSize"):
                fb.setMinimumSize(420, 320)
            old_canvas = self.canvas
            splitter = getattr(self, "_splitter", None)
            if splitter is not None and hasattr(splitter, "replaceWidget") and hasattr(splitter, "indexOf"):
                idx = splitter.indexOf(old_canvas)
                if idx >= 0:
                    splitter.replaceWidget(idx, fb)
                    if hasattr(old_canvas, "deleteLater"):
                        old_canvas.deleteLater()
                    self.canvas = fb
                    return
            self.canvas = fb
        except Exception:
            pass

    def _ensure_occ_viewport_inited(self) -> None:
        if self._occ_inited:
            return
        if not self._has_native_occ_canvas:
            self._occ_inited = True
            return
        if not self._is_canvas_ready_for_gl():
            return
        try:
            ok = bool(self.canvas.init_occt())
            if not ok or self.canvas._context is None or self.canvas._view is None:
                self._fallback_to_projection_canvas()
                return
            self.display = None
            self.context = self.canvas._context
            self.view = self.canvas._view
            self._occ_inited = True
            try:
                self.canvas.sig_topods_selected.connect(self._on_shapes_selected)
            except Exception:
                pass
        except Exception:
            self._fallback_to_projection_canvas()

    def load_step_file(self, step_path: Path | str) -> None:
        from engine.step_reader import load_step_model

        p = Path(step_path)
        if not p.exists():
            return
        model = load_step_model(p)
        self.load_loaded_step_model(model, step_path=p)

    def queue_loaded_step_model(self, model: LoadedStepModel, step_path: Optional[Path | str] = None) -> None:
        """Defer heavy 3D AIS/OpenGL tessellation until the 3D tab is actually visible."""
        self._pending_step_payload = (model, step_path)
        self.loaded_model = model

    def flush_pending_model(self) -> None:
        payload = getattr(self, "_pending_step_payload", None)
        if payload is None:
            return
        self._pending_step_payload = None
        model, step_path = payload
        self.load_loaded_step_model(model, step_path=step_path)

    def load_loaded_step_model(self, model: LoadedStepModel, step_path: Optional[Path | str] = None) -> None:
        self._pending_step_payload = None
        self.loaded_model = model
        raw_fp = str(step_path or model.file_path or "").split("#")[0]
        self.current_step_path = Path(raw_fp) if raw_fp else None
        self.part_title = f"{model.drawing_no}_{model.part_name}".strip("_") or "STEP_MODEL"
        self.part_material = _norm_material(model.material) or "45钢"
        self.mass_kg = float(model.total_weight_kg or 0.0)
        self.volume_mm3 = (self.mass_kg / 7.85e-6) if self.mass_kg > 0 else (model.size_x * model.size_y * model.size_z * 0.45)

        main_topods, part_topods_list = _resolve_model_topods_shapes(model, self.current_step_path)
        self.final_shape = main_topods

        self._erase_all_displayed()
        self.ais_cache.clear()
        self.hidden_keys.clear()
        self.selected_key = None
        self.selected_keys.clear()

        self.feature_tree = []
        self.bom_rows = []
        if len(model.bom_items) > 1:
            self.tree_mode = "assembly"
            for idx_item, item in enumerate(model.bom_items):
                key = f"PART_{item.seq}"
                vol_i = (item.unit_weight_kg / 7.85e-6) if item.unit_weight_kg > 0 else 0.0
                p_shape = part_topods_list[idx_item] if idx_item < len(part_topods_list) else main_topods
                self.feature_tree.append({
                    "key": key,
                    "id": f"#{item.seq:02d}",
                    "name": f"{item.seq:02d}. {item.code} {item.name}".strip(),
                    "category": f"{item.material} ({item.qty}件)",
                    "shape": p_shape,
                    "material": item.material,
                    "steel_vol": vol_i,
                    "steel_mass": item.total_weight_kg,
                })
                self.bom_rows.append({
                    "no": item.seq,
                    "code": item.code,
                    "name": item.name,
                    "material": item.material,
                    "qty": item.qty,
                    "mass": item.total_weight_kg,
                    "note": item.remark or "机加工",
                    "keys": [key],
                })
            if len(part_topods_list) > len(model.bom_items):
                extra_cyl_shp = part_topods_list[len(model.bom_items)]
                if extra_cyl_shp is not None:
                    extra_seq = len(model.bom_items) + 1
                    extra_key = f"PART_{extra_seq}"
                    extra_name = "回转筒体/轴系主组件" if self.lang == "zh_CN" else "Cylindrical Drum & Shaft Sub-Assembly"
                    self.feature_tree.append({
                        "key": extra_key,
                        "id": f"#{extra_seq:02d}",
                        "name": f"{extra_seq:02d}. {extra_name}",
                        "category": f"{self.part_material} (主体)",
                        "shape": extra_cyl_shp,
                        "material": self.part_material,
                        "steel_vol": 0.0,
                        "steel_mass": 0.0,
                    })
        else:
            self.tree_mode = "assembly"
            item0 = model.bom_items[0] if model.bom_items else SolidPartSpec(
                seq=1,
                code=model.drawing_no,
                name=model.part_name,
                qty=1,
                material=model.material,
                unit_weight_kg=model.total_weight_kg,
                total_weight_kg=model.total_weight_kg,
                remark="机加工",
            )
            key0 = "PART_1"
            p_shape0 = part_topods_list[0] if part_topods_list else main_topods
            self.feature_tree.append({
                "key": key0,
                "id": "#01",
                "name": f"01. {item0.code} {item0.name}".strip(),
                "category": f"{item0.material} (单件实体)",
                "shape": p_shape0,
                "material": item0.material,
                "steel_vol": self.volume_mm3,
                "steel_mass": item0.total_weight_kg,
            })
            self.bom_rows.append({
                "no": 1,
                "code": item0.code,
                "name": item0.name,
                "material": item0.material,
                "qty": item0.qty,
                "mass": item0.total_weight_kg,
                "note": item0.remark or "机加工",
                "keys": [key0],
            })

        self._model_ready = True
        self._need_fit = True
        self._update_header_and_tree_i18n()

        if self._occ_inited or self._is_canvas_ready_for_gl():
            self._boot_viewport()
            self._set_standard_view("fit")
        elif not self._has_native_occ_canvas:
            self.refresh_display(recompute_hlr=False)

        self._emit_status(f"3D 模型已就绪: {self.part_title} ({format_bbox_mm(model.size_xyz)}, {format_mass_kg(self.mass_kg)})")

    def _update_header_and_tree_i18n(self) -> None:
        if not self._model_ready or self.loaded_model is None:
            self.hdr.setText(tr("occ_tree_header_empty", self.lang))
            return
        model = self.loaded_model
        self.hdr.setText(tr(
            "occ_tree_header_loaded",
            self.lang,
            title=self.part_title,
            vol=format_volume_mm3(self.volume_mm3),
            mass=format_mass_kg(self.mass_kg),
            bbox=format_bbox_mm(model.size_xyz),
            parts=len(model.bom_items),
        ))
        self._populate_tree()

    def retranslate_ui(self, lang: str = "zh_CN") -> None:
        self.lang = lang
        self.lbl_style_hdr.setText(tr("occ_style_hdr", lang))
        style_keys = ["occ_style_shaded_edges", "occ_style_shaded", "occ_style_wireframe"]
        for idx, rb in enumerate(self._style_buttons):
            if idx < len(style_keys):
                rb.setText(tr(style_keys[idx], lang))
        self.lbl_view_hdr.setText(tr("occ_view_hdr", lang))
        view_keys = ["occ_view_iso", "occ_view_front", "occ_view_top", "occ_view_left", "occ_view_right", "occ_view_fit"]
        for idx, btn in enumerate(self._view_buttons):
            if idx < len(view_keys):
                btn.setText(tr(view_keys[idx], lang))
        if hasattr(self, "btn_open_2d_sheet"):
            self.btn_open_2d_sheet.setText(tr("occ_btn_open_2d_sheet", lang))
        if hasattr(self.tree, "setHeaderLabels"):
            self.tree.setHeaderLabels([
                tr("occ_tree_col_node", lang),
                tr("occ_tree_col_mat", lang),
            ])
        self._update_header_and_tree_i18n()

    def _populate_tree(self) -> None:
        self._tree_updating = True
        self.tree.clear()
        if not hasattr(QTreeWidgetItem, "__init__"):
            self._tree_updating = False
            return
        try:
            root_item = QTreeWidgetItem(self.tree, [self.part_title, "装配体" if len(self.feature_tree) > 1 else "零件"])
            if hasattr(root_item, "setExpanded"):
                root_item.setExpanded(True)
            if hasattr(Qt, "ItemIsUserCheckable") and hasattr(root_item, "setCheckState"):
                root_item.setFlags(
                    Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | getattr(Qt, "ItemIsAutoTristate", 0)
                )
                root_item.setCheckState(0, Qt.Checked)
            if hasattr(root_item, "setData") and hasattr(Qt, "UserRole"):
                root_item.setData(0, Qt.UserRole, {
                    "kind": "ROOT",
                    "shape": self.final_shape,
                    "key": "__ROOT__",
                    "steel_vol": self.volume_mm3,
                    "steel_mass": self.mass_kg,
                })

            for node in self.feature_tree:
                it = QTreeWidgetItem(root_item, [node["name"], node.get("category", "PART")])
                if hasattr(Qt, "ItemIsUserCheckable") and hasattr(it, "setCheckState"):
                    it.setFlags(
                        Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | getattr(Qt, "ItemIsAutoTristate", 0)
                    )
                    it.setCheckState(0, Qt.Checked)
                if hasattr(it, "setData") and hasattr(Qt, "UserRole"):
                    it.setData(0, Qt.UserRole, {
                        "kind": "NODE",
                        "shape": node.get("shape"),
                        "key": _node_key(node),
                        "steel_vol": node.get("steel_vol", 0.0),
                        "steel_mass": node.get("steel_mass", 0.0),
                        "material": node.get("material"),
                    })
        except Exception:
            pass
        self._tree_updating = False

    def _sync_tree_selection_from_key(self, target_key: Optional[str]) -> None:
        """当用户在 3D 视口中直接点选零件时，反向同步高亮左侧结构树中的对应节点。"""
        if not hasattr(self.tree, "topLevelItem"):
            return
        root = self.tree.topLevelItem(0)
        if root is None:
            return
        try:
            for i in range(root.childCount()):
                ch = root.child(i)
                data = (ch.data(0, Qt.UserRole) if hasattr(ch, "data") else None) or {}
                is_match = bool(target_key and data.get("key") == target_key)
                if hasattr(ch, "setSelected"):
                    ch.setSelected(is_match)
                if is_match and hasattr(self.tree, "scrollToItem"):
                    self.tree.scrollToItem(ch)
        except Exception:
            pass

    def _make_matte_ais(self, shape: TopoDS_Shape, show_edges: bool) -> Optional[AIS_Shape]:
        if not _is_valid_topods_shape(shape):
            return None
        with occ_locked():
            return self._make_matte_ais_unlocked(shape, show_edges)

    def _make_matte_ais_unlocked(self, shape: TopoDS_Shape, show_edges: bool) -> Optional[AIS_Shape]:
        ais = AIS_Shape(shape)
        mat = Graphic3d_MaterialAspect(Graphic3d_NOM_DEFAULT)
        mat.SetReflectionModeOff(Graphic3d_TOR_SPECULAR)
        ais.SetMaterial(mat)
        ais.SetColor(Quantity_Color(*_MATTE_COLOR, Quantity_TOC_RGB))
        edge_aspect = Prs3d_LineAspect(
            Quantity_Color(0.08, 0.10, 0.14, Quantity_TOC_RGB),
            Aspect_TOL_SOLID,
            1.2,
        )
        _apply_drawer(ais.Attributes(), face_boundary=show_edges, line_aspect=edge_aspect)
        return ais

    def _make_wire_ais(self, shape: TopoDS_Shape) -> Optional[AIS_Shape]:
        if not _is_valid_topods_shape(shape):
            return None
        with occ_locked():
            return self._make_wire_ais_unlocked(shape)

    def _make_wire_ais_unlocked(self, shape: TopoDS_Shape) -> Optional[AIS_Shape]:
        ais = AIS_Shape(shape)
        wire_col = Quantity_Color(0.92, 0.95, 0.98, Quantity_TOC_RGB)
        line_asp = Prs3d_LineAspect(wire_col, Aspect_TOL_SOLID, 1.2)
        drw = ais.Attributes()
        _apply_drawer(drw, face_boundary=True, line_aspect=line_asp)
        drw.SetWireAspect(line_asp)
        return ais

    def _cached_ais(self, key: str, kind: str, shape: TopoDS_Shape):
        ck = (key, kind)
        ais = self.ais_cache.get(ck)
        if ais is None and _is_valid_topods_shape(shape):
            with occ_locked():
                if kind in ("matte_edges", "matte", "pick"):
                    ais = self._make_matte_ais_unlocked(shape, show_edges=(kind == "matte_edges"))
                else:
                    ais = self._make_wire_ais_unlocked(shape)
            if ais is not None:
                self.ais_cache[ck] = ais
        return ais

    def _erase_all_displayed(self) -> None:
        if not self._occ_inited or not self._has_native_occ_canvas or self.context is None:
            self.displayed.clear()
            return
        with occ_locked():
            for ck in list(self.displayed):
                ais = self.ais_cache.get(ck)
                if ais is not None:
                    try:
                        self.context.Erase(ais, False)
                    except Exception:
                        try:
                            self.context.Remove(ais, False)
                        except Exception:
                            pass
        self.displayed.clear()

    def _display_ais(self, key: str, kind: str, ais, mode) -> None:
        if not self._has_native_occ_canvas or self.context is None or ais is None:
            return
        ck = (key, kind)
        with occ_locked():
            try:
                ais.SetDisplayMode(mode)
            except Exception:
                pass
            if ck in self.displayed:
                try:
                    self.context.SetDisplayMode(ais, mode, False)
                except Exception:
                    pass
                return
            try:
                self.context.Display(ais, mode, 0, False)
            except Exception:
                try:
                    self.context.Display(ais, False)
                    self.context.SetDisplayMode(ais, mode, False)
                except Exception:
                    pass
        self.displayed.add(ck)

    def _style_kind(self) -> str:
        return {0: "matte_edges", 1: "matte", 2: "wire"}.get(self.current_style_idx, "matte_edges")

    def _apply_part_style(self, ais, *, highlight: bool, material: str = "", style_idx: Optional[int] = None, redisplay: bool = True) -> None:
        if not HAS_OCC_CORE or ais is None:
            return
        if style_idx is None:
            style_idx = self.current_style_idx
        if highlight:
            body = _HIGHLIGHT_COLOR
            edge = (1.00, 0.85, 0.15)
            width = 3.2
        else:
            body = _color_for_material(material or self.part_material)
            edge = (0.08, 0.10, 0.14) if style_idx in (0, 1) else (0.92, 0.95, 0.98)
            width = 1.2
        with occ_locked():
            col = Quantity_Color(*body, Quantity_TOC_RGB)
            edge_col = Quantity_Color(*edge, Quantity_TOC_RGB)
            line_asp = Prs3d_LineAspect(edge_col, Aspect_TOL_SOLID, width)
            try:
                ais.SetColor(col)
            except Exception:
                pass
            try:
                ais.SetWidth(width)
            except Exception:
                pass
            drw = ais.Attributes()
            show_edges = highlight or style_idx != 1
            _apply_drawer(drw, face_boundary=show_edges, line_aspect=line_asp)
            try:
                drw.SetWireAspect(line_asp)
                drw.SetSeenLineAspect(line_asp)
            except Exception:
                pass
            if redisplay and self.context is not None:
                try:
                    self.context.Redisplay(ais, False)
                except Exception:
                    pass

    def _iter_display_groups(self):
        if not self.feature_tree:
            if _is_valid_topods_shape(self.final_shape):
                yield "__FINAL__", self.final_shape, self.part_material
            return
        for node in _iter_leaves(self.feature_tree):
            key = _node_key(node)
            if key in self.hidden_keys:
                continue
            shp = node.get("shape")
            if not _is_valid_topods_shape(shp):
                continue
            mat = _norm_material(node.get("material")) or self.part_material or "45钢"
            yield key, shp, mat

    def _enable_ais_pick(self, ais) -> None:
        if not self._has_native_occ_canvas or self.context is None or ais is None:
            return
        with occ_locked():
            try:
                # Activate whole-shape selection only (avoids building expensive per-face BVH trees on main thread)
                self.context.Activate(ais, 0, True)
            except Exception:
                pass

    def refresh_display(self, recompute_hlr: bool = False) -> None:
        if not self._model_ready:
            return
        if not self._occ_inited:
            self._ensure_occ_viewport_inited()
        if not self._occ_inited or not self._has_native_occ_canvas or self.context is None:
            if hasattr(self.canvas, "update"):
                self.canvas.update()
            return

        style_idx = self.current_style_idx
        kind = self._style_kind()
        mode = AIS_Shaded if style_idx in (0, 1) else AIS_WireFrame
        selected = set(self.selected_keys or ({self.selected_key} if self.selected_key else set()))
        selected = {k for k in selected if k and k not in self.hidden_keys and k not in ("__ROOT__", "__FINAL__")}

        with occ_locked():
            self._erase_all_displayed()
            for vis_key, vis_shape, mat in self._iter_display_groups():
                ais = self._cached_ais(vis_key, kind, vis_shape)
                if ais is None:
                    continue
                is_hl = vis_key in selected
                self._apply_part_style(ais, highlight=is_hl, material=mat, style_idx=style_idx, redisplay=False)
                self._display_ais(vis_key, kind, ais, mode)
                self._enable_ais_pick(ais)

            try:
                self.context.UpdateCurrentViewer()
            except Exception:
                pass

    def _on_style_changed(self, idx: int) -> None:
        self.current_style_idx = int(idx)
        for i, rb in enumerate(self._style_buttons):
            rb.setChecked(i == self.current_style_idx)
        if self._model_ready:
            self.refresh_display(recompute_hlr=False)

    def _set_standard_view(self, mode: str) -> None:
        if not self._occ_inited:
            self._ensure_occ_viewport_inited()
        if not self._occ_inited or not self._has_native_occ_canvas or self.view is None:
            if hasattr(self.canvas, "set_view_angles"):
                self.canvas.set_view_angles(mode)
            return
        try:
            if hasattr(self.canvas, "set_standard_view"):
                self.canvas.set_standard_view(mode, fit=True)
            else:
                with occ_locked():
                    if mode in _PROJ_MAP:
                        proj, up = _PROJ_MAP[mode]
                        self.view.SetProj(*proj)
                        self.view.SetUp(*up)
                    self.view.MustBeResized()
                    self.view.FitAll(0.05, False)
                    self.view.ZFitAll()
                    self.view.Redraw()
        except Exception:
            pass

    def _fit_shape(self, shape: TopoDS_Shape) -> None:
        if not self._occ_inited or not self._has_native_occ_canvas or self.view is None or not _is_valid_topods_shape(shape):
            return
        try:
            with occ_locked():
                box = Bnd_Box()
                BRepBndLib.Add_s(shape, box)
                if box.IsVoid():
                    self.view.FitAll(0.05, False)
                else:
                    self.view.FitAll(box, 0.2, False)
                self.view.ZFitAll()
                self.view.Redraw()
        except Exception:
            if self.view is not None:
                try:
                    with occ_locked():
                        self.view.FitAll(0.05, False)
                        self.view.ZFitAll()
                        self.view.Redraw()
                except Exception:
                    pass

    def _shape_for_key(self, key: Optional[str]):
        if key in (None, "__ROOT__", "__FINAL__"):
            return self.final_shape
        for node in _iter_nodes(self.feature_tree):
            if _node_key(node) == key:
                return node.get("shape")
        return None

    def _on_tree_item_changed(self, item, col: int) -> None:
        if self._tree_updating or col != 0 or not self._model_ready:
            return
        self._tree_updating = True
        try:
            state = item.checkState(0)
            for i in range(item.childCount()):
                ch = item.child(i)
                ch.setCheckState(0, state)
            self.hidden_keys.clear()
            root = self.tree.topLevelItem(0) if hasattr(self.tree, "topLevelItem") else None
            if root is not None:
                for i in range(root.childCount()):
                    ch = root.child(i)
                    if ch.checkState(0) == Qt.Unchecked:
                        data = ch.data(0, Qt.UserRole) or {}
                        k = data.get("key")
                        if k:
                            self.hidden_keys.add(k)
        except Exception:
            pass
        finally:
            self._tree_updating = False
        self.selected_keys = {k for k in self.selected_keys if k not in self.hidden_keys}
        if self.selected_key in self.hidden_keys:
            self.selected_key = next(iter(self.selected_keys), None)
        self.refresh_display()

    def _on_tree_item_clicked(self, item, col: int) -> None:
        if not self._model_ready or item is None:
            return
        data = (item.data(0, Qt.UserRole) if hasattr(item, "data") else None) or {}
        key = data.get("key")
        shp = data.get("shape")
        if key in (None, "__ROOT__", "__FINAL__"):
            self._select_keys([], source="tree")
            if _is_valid_topods_shape(shp):
                self._fit_shape(shp)
            return
        self._select_keys([key], fit=True, source="tree")

    def _on_tree_item_double_clicked(self, item, _col: int = 0) -> None:
        self._on_tree_item_clicked(item, 0)
        self.request_open_selected_part_2d_sheet()

    def request_open_selected_part_2d_sheet(self) -> Optional[int]:
        key = self.selected_key
        if not key or not str(key).startswith("PART_"):
            if self.loaded_model and not self.loaded_model.is_assembly:
                self.part_sheet_requested.emit(0)
                return 0
            return None
        try:
            seq = int(str(key).split("_", 1)[1])
            self.part_sheet_requested.emit(seq)
            return seq
        except Exception:
            return None

    def _on_shapes_selected(self, shapes) -> None:
        if not self._model_ready or self._syncing_selection:
            return
        hit_keys: List[str] = []
        picked = [s for s in (shapes or []) if _is_valid_topods_shape(s)]
        for shp in picked:
            for node in _iter_leaves(self.feature_tree):
                key = _node_key(node)
                if key in self.hidden_keys:
                    continue
                body = node.get("shape")
                if _is_valid_topods_shape(body) and (_shape_owns(body, shp) or _shape_owns(shp, body)):
                    if key not in hit_keys:
                        hit_keys.append(key)
                    break
        self._select_keys(hit_keys, fit=False, source="view")

    def _select_keys(self, keys: List[str], *, fit: bool = False, source: str = "") -> None:
        if self._syncing_selection or not self._model_ready:
            return
        cleaned = [k for k in keys if k and k not in ("__ROOT__", "__FINAL__") and k not in self.hidden_keys]
        self._syncing_selection = True
        try:
            self.selected_keys = set(cleaned)
            self.selected_key = cleaned[0] if cleaned else None
            if source == "view":
                self._sync_tree_selection_from_key(self.selected_key)
            self.refresh_display()
            shp = self._shape_for_key(self.selected_key) if self.selected_key else None
            if fit and _is_valid_topods_shape(shp):
                self._fit_shape(shp)
            if self.selected_key:
                for cand in _iter_nodes(self.feature_tree):
                    if _node_key(cand) == self.selected_key:
                        self._emit_status(
                            f"3D 选中零件: {cand.get('name')} | 材料: {cand.get('material', self.part_material)} | 质量: {format_mass_kg(cand.get('steel_mass', 0.0))}"
                        )
                        break
        finally:
            self._syncing_selection = False

    def export_bom_to_xlsx(self, out_path: Path | str) -> Path:
        """无弹窗导出当前三维模型材料表为 `.xlsx` 文件（保留底层接口供测试与主程序调用）。"""
        out_p = Path(out_path)
        headers = ["序号", "代号", "名称", "材料", "数量", "质量(kg)", "备注"]
        rows = []
        for r_idx, row in enumerate(self.bom_rows, start=1):
            mass = row.get("mass")
            rows.append([
                row.get("no") or r_idx,
                row.get("code") or f"PART-{r_idx}",
                row.get("name") or "",
                row.get("material") or self.part_material,
                row.get("qty") if row.get("qty") is not None else 1,
                round(float(mass or 0.0), 2),
                row.get("note") or "",
            ])
        export_xlsx(str(out_p), headers, rows)
        return out_p

    def _on_open_standalone_window(self) -> None:
        self._standalone_dlg = Occ3dViewerDialog(
            parent=self,
            initial_model=self.loaded_model,
            initial_step=self.current_step_path,
        )
        self._standalone_dlg.show()
        if hasattr(self._standalone_dlg, "raise_"):
            self._standalone_dlg.raise_()


class Occ3dViewerDialog(QDialog):
    """独立三维模型外形查看器弹窗（含 3D 样式切换、标准视角与 STEP 结构树双向联动）。"""

    def __init__(
        self,
        parent=None,
        initial_model: Optional[LoadedStepModel] = None,
        initial_step: Optional[Path | str] = None,
    ) -> None:
        super().__init__(parent)
        if hasattr(self, "setWindowIcon"):
            self.setWindowIcon(get_app_icon())
        title_sfx = f" - {initial_model.drawing_no} {initial_model.part_name}" if initial_model else ""
        self.setWindowTitle(f"三维视图{title_sfx}")
        self.resize(1240, 780)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.viewer = Occ3dViewerWidget(self, allow_popout=False)
        lay.addWidget(self.viewer, 1)

        if initial_model is not None:
            self.viewer.load_loaded_step_model(initial_model, step_path=initial_step)
        elif initial_step is not None:
            self.viewer.load_step_file(initial_step)


def launch_pyside6_cad_viewer(
    part_title: str,
    default_stp_path: str,
    build_fn: Optional[Callable[[], dict]] = None,
    export_fn: Optional[Callable[[TopoDS_Shape, list, str], None]] = None,
    tree_mode: str = "features",
    nominal_note: str = "",
) -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    dlg = Occ3dViewerDialog(initial_step=default_stp_path if Path(default_stp_path).exists() else None)
    dlg.setWindowTitle(f"三维视图 - {part_title}")
    dlg.show()
    app.exec()


def run_viewer_or_export(
    part_title: str,
    default_stp_path,
    build_fn: Callable[[], dict],
    export_fn: Callable[[TopoDS_Shape, list, str], None],
    *,
    tree_mode: str = "features",
    nominal_note: str = "",
) -> None:
    launch_pyside6_cad_viewer(
        part_title=part_title,
        default_stp_path=str(default_stp_path),
        build_fn=build_fn,
        export_fn=export_fn,
        tree_mode=tree_mode,
        nominal_note=nominal_note,
    )
