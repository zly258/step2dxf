"""
Stage 2: 3D Topological & Geometric Feature Recognizer (`feature_recognizer.py`).
Directly inspects 3D `TopoDS_Face` via `BRepAdaptor_Surface` BEFORE 2D HLR projection to identify:
  1. Cylindrical through/blind holes (`GeomAbs_Cylinder` with full 2π angular span after half-cylinder merging)
  2. Cylindrical fillet / relief arcs (`GeomAbs_Cylinder` with partial angular span, e.g., R30 weld relief arc)
  3. 45° Chamfer planes (`GeomAbs_Plane` with normal inclined at 45° to two principal axes, e.g., 60×45°)
  4. Principal step planes (`GeomAbs_Plane` orthogonal to X, Y, or Z axes for step/thickness chain dimensions)
"""

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from engine.occ_guard import occ_locked

try:
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    HAS_NATIVE_PYOCC = True
except ImportError:
    HAS_NATIVE_PYOCC = False


@dataclass
class CylinderFeature3D:
    """Represents a 3D cylindrical hole or fillet/relief arc extracted from B-Rep faces."""
    center: Tuple[float, float, float]
    axis: Tuple[float, float, float]   # Unit direction vector (ax, ay, az)
    radius: float
    u_span_rad: float
    bbox: Tuple[float, float, float, float, float, float]
    is_full_hole: bool

    @property
    def diameter(self) -> float:
        return round(self.radius * 2.0, 2)


@dataclass
class ChamferFeature3D:
    """Represents a 45-degree planar chamfer extracted from 3D B-Rep faces."""
    leg_size: float
    angle_deg: float
    plane_normal: Tuple[float, float, float]
    midpoint: Tuple[float, float, float]
    bbox: Tuple[float, float, float, float, float, float]


@dataclass
class FeatureSummary3D:
    holes: List[CylinderFeature3D] = field(default_factory=list)
    fillet_arcs: List[CylinderFeature3D] = field(default_factory=list)
    chamfers: List[ChamferFeature3D] = field(default_factory=list)
    x_planes: List[float] = field(default_factory=list)
    y_planes: List[float] = field(default_factory=list)
    z_planes: List[float] = field(default_factory=list)


def _merge_unique_coords(vals: List[float], tol: float = 0.25) -> List[float]:
    if not vals:
        return []
    s = sorted(vals)
    out = [round(s[0], 2)]
    for v in s[1:]:
        if abs(v - out[-1]) > tol:
            out.append(round(v, 2))
    return out


def recognize_3d_features(shape: Any) -> FeatureSummary3D:
    """
    Traverse 3D `TopoDS_Face` entities on `shape` using `BRepAdaptor_Surface` to extract
    exact holes, fillet arcs, 45° chamfers, and orthogonal step coordinate planes.
    """
    from engine.step_reader import get_occ_shape
    occ = get_occ_shape(shape)
    wrapper = shape if isinstance(shape, dict) else None
    if occ is None:
        if (wrapper is not None and "parsed_step" in wrapper) or not HAS_NATIVE_PYOCC:
            from engine.occ_bridge import recognize_features_from_bridge
            return recognize_features_from_bridge(shape)
        return FeatureSummary3D()

    shape = occ

    raw_cyls: List[Dict[str, Any]] = []
    chamfers: List[ChamferFeature3D] = []
    x_coords: List[float] = []
    y_coords: List[float] = []
    z_coords: List[float] = []

    with occ_locked():
        exp = TopExp_Explorer(shape, TopAbs_FACE)
        while exp.More():
            face = TopoDS.Face(exp.Current())
            surf = BRepAdaptor_Surface(face, False)
            stype = surf.GetType()
            if stype not in (GeomAbs_Cylinder, GeomAbs_Plane):
                exp.Next()
                continue

            box = Bnd_Box()
            BRepBndLib.Add_s(face, box)
            if box.IsVoid():
                exp.Next()
                continue
            cmin, cmax = box.CornerMin(), box.CornerMax()
            xmin, ymin, zmin = float(cmin.X()), float(cmin.Y()), float(cmin.Z())
            xmax, ymax, zmax = float(cmax.X()), float(cmax.Y()), float(cmax.Z())

            if stype == GeomAbs_Cylinder:
                cyl = surf.Cylinder()
                ax = cyl.Axis().Direction()
                loc = cyl.Location()
                r = round(float(cyl.Radius()), 3)
                u_span = abs(float(surf.LastUParameter() - surf.FirstUParameter()))
                raw_cyls.append({
                    "loc": (float(loc.X()), float(loc.Y()), float(loc.Z())),
                    "axis": (float(ax.X()), float(ax.Y()), float(ax.Z())),
                    "radius": r,
                    "u_span": u_span,
                    "bbox": (xmin, ymin, zmin, xmax, ymax, zmax),
                })

            elif stype == GeomAbs_Plane:
                pln = surf.Plane()
                n = pln.Axis().Direction()
                nx, ny, nz = abs(float(n.X())), abs(float(n.Y())), abs(float(n.Z()))

                # 1. Orthogonal step planes along X, Y, Z
                if nx > 0.999 and (ymax - ymin) > 2.0 and (zmax - zmin) > 2.0:
                    x_coords.append((xmin + xmax) * 0.5)
                elif ny > 0.999 and (xmax - xmin) > 2.0 and (zmax - zmin) > 2.0:
                    y_coords.append((ymin + ymax) * 0.5)
                elif nz > 0.999 and (xmax - xmin) > 2.0 and (ymax - ymin) > 2.0:
                    z_coords.append((zmin + zmax) * 0.5)

                # 2. 45-degree Chamfer plane in Front View (X-Z plane)
                elif ny < 1e-3 and abs(nx - math.sqrt(0.5)) < 0.03 and abs(nz - math.sqrt(0.5)) < 0.03:
                    dx = round(xmax - xmin, 1)
                    dz = round(zmax - zmin, 1)
                    if abs(dx - dz) < 0.5 and dx >= 2.0:
                        chamfers.append(
                            ChamferFeature3D(
                                leg_size=dx,
                                angle_deg=45.0,
                                plane_normal=(float(n.X()), float(n.Y()), float(n.Z())),
                                midpoint=((xmin + xmax) * 0.5, (ymin + ymax) * 0.5, (zmin + zmax) * 0.5),
                                bbox=(xmin, ymin, zmin, xmax, ymax, zmax),
                            )
                        )
            exp.Next()

    # Merge coaxial cylindrical faces sharing the same radius (bucketed by radius for O(N) performance)
    holes: List[CylinderFeature3D] = []
    fillet_arcs: List[CylinderFeature3D] = []
    used = [False] * len(raw_cyls)
    rad_buckets: Dict[int, List[int]] = {}
    for _idx_c, _cc in enumerate(raw_cyls):
        rb = int(round(_cc["radius"] * 20.0))
        rad_buckets.setdefault(rb, []).append(_idx_c)

    for i, c1 in enumerate(raw_cyls):
        if used[i]:
            continue
        used[i] = True
        total_u = c1["u_span"]
        bx0, by0, bz0, bx1, by1, bz1 = c1["bbox"]
        rb1 = int(round(c1["radius"] * 20.0))
        cand_js: List[int] = []
        for drb in (-1, 0, 1):
            cand_js.extend(rad_buckets.get(rb1 + drb, ()))

        for j in cand_js:
            if j <= i or used[j]:
                continue
            c2 = raw_cyls[j]
            if abs(c1["radius"] - c2["radius"]) > 0.02:
                continue
            dot = abs(
                c1["axis"][0] * c2["axis"][0]
                + c1["axis"][1] * c2["axis"][1]
                + c1["axis"][2] * c2["axis"][2]
            )
            if dot < 0.999:
                continue
            dx = c2["loc"][0] - c1["loc"][0]
            dy = c2["loc"][1] - c1["loc"][1]
            dz = c2["loc"][2] - c1["loc"][2]
            cross_norm = math.hypot(
                dy * c1["axis"][2] - dz * c1["axis"][1],
                dz * c1["axis"][0] - dx * c1["axis"][2],
                dx * c1["axis"][1] - dy * c1["axis"][0],
            )
            if cross_norm < 0.05:
                used[j] = True
                total_u += c2["u_span"]
                b2 = c2["bbox"]
                bx0, by0, bz0 = min(bx0, b2[0]), min(by0, b2[1]), min(bz0, b2[2])
                bx1, by1, bz1 = max(bx1, b2[3]), max(by1, b2[4]), max(bz1, b2[5])

        is_full = total_u >= (2.0 * math.pi - 0.15)
        feat = CylinderFeature3D(
            center=((bx0 + bx1) * 0.5, (by0 + by1) * 0.5, (bz0 + bz1) * 0.5),
            axis=c1["axis"],
            radius=c1["radius"],
            u_span_rad=min(2.0 * math.pi, total_u),
            bbox=(bx0, by0, bz0, bx1, by1, bz1),
            is_full_hole=is_full,
        )
        if is_full:
            holes.append(feat)
        else:
            fillet_arcs.append(feat)

    # Deduplicate chamfers by midpoint projection in X-Z
    unique_chamfers: List[ChamferFeature3D] = []
    for ch in chamfers:
        if not any(
            abs(ch.midpoint[0] - u.midpoint[0]) < 0.5 and abs(ch.midpoint[2] - u.midpoint[2]) < 0.5
            for u in unique_chamfers
        ):
            unique_chamfers.append(ch)

    summary = FeatureSummary3D(
        holes=holes,
        fillet_arcs=fillet_arcs,
        chamfers=unique_chamfers,
        x_planes=_merge_unique_coords(x_coords),
        y_planes=_merge_unique_coords(y_coords),
        z_planes=_merge_unique_coords(z_coords),
    )
    if wrapper is not None and wrapper.get("parsed_step") and not summary.holes:
        from engine.occ_bridge import recognize_features_from_bridge
        bridge = recognize_features_from_bridge(wrapper)
        if bridge.holes:
            summary.holes = bridge.holes
        if not summary.fillet_arcs and bridge.fillet_arcs:
            summary.fillet_arcs = bridge.fillet_arcs
    return summary
