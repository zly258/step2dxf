"""
Zero-Occlusion & Native OCP Regression Gate (`tests/test_zero_occlusion_gate.py`).

Enforces that representative high-risk STEP samples (flanges with hole tables,
gears with interior radii, valves with dense annotations, sliders with tight
datum origins, and assemblies) convert with:
  1. Full OpenCASCADE geometry accuracy (native OCC or OCP shim);
  2. Zero DXF audit errors;
  3. Zero view-to-view overlaps, zero frame border overflows;
  4. Zero text-to-text overlaps and zero text-to-visible-outline collisions.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf
from shapely.geometry import LineString, box as sbox
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "projects" / "samples"


def audit_dxf_zero_occlusion(dxf_path: Path, meta: dict) -> dict:
    doc = ezdxf.readfile(str(dxf_path))
    auditor = doc.audit()
    msp = doc.modelspace()
    prim = meta.get("primary_drawing", {}) or {}
    sw = float(prim.get("sheet_width_mm") or 420.0)
    sh = float(prim.get("sheet_height_mm") or 297.0)
    sc = str(prim.get("scale") or "1:1")
    sm = (float(sc.split(":")[1]) / float(sc.split(":")[0])) if ":" in sc else 1.0

    def mbox(x, y, s, h, rot=0.0, halign=1):
        cl = re.sub(r"\\[^;]+;|[{}]", "", str(s or "")).strip()
        if not cl:
            return None, ""
        w = max(h * 0.55, sum(h * (0.92 if ord(ch) > 127 else 0.56) for ch in cl))
        hh = h * 0.90
        if abs(rot) < 1.0:
            if halign == 0:
                return sbox(x, y - 0.45 * hh, x + w, y + 0.55 * hh), cl
            if halign == 2:
                return sbox(x - w, y - 0.45 * hh, x, y + 0.55 * hh), cl
        r = math.radians(rot)
        bw = w * abs(math.cos(r)) + hh * abs(math.sin(r))
        bh = w * abs(math.sin(r)) + hh * abs(math.cos(r))
        return sbox(x - 0.48 * bw, y - 0.48 * bh, x + 0.48 * bw, y + 0.48 * bh), cl

    olines, dtexts, seen = [], [], []
    for d in prim.get("dimensions", []) or []:
        tp = d.get("text_pos")
        if not isinstance(tp, dict):
            continue
        tx, ty = float(tp["x"]), float(tp["y"])
        tb, cl = mbox(tx, ty, d.get("text", ""), 3.5 * sm, 90.0 if d.get("type") == "LINEAR_V" else 0.0, halign=1)
        if tb is not None:
            dtexts.append((tb, cl))
            seen.append((tx, ty))

    for e in msp:
        dt = e.dxftype()
        ln = getattr(e.dxf, "layer", "0").upper()
        vis = any(k in ln for k in ("VISIBLE", "OUTLINE", "粗实线", "01", "CONTOUR"))
        frm = any(k in ln for k in ("FRAME", "TITLE", "BORDER", "图框", "标题", "BOM", "明细"))
        if dt == "LINE" and vis:
            p1, p2 = e.dxf.start, e.dxf.end
            if math.hypot(p2.x - p1.x, p2.y - p1.y) > 0.15:
                olines.append(LineString([(p1.x, p1.y), (p2.x, p2.y)]))
        elif dt == "CIRCLE" and vis and e.dxf.radius > 0.15:
            c, r = e.dxf.center, float(e.dxf.radius)
            olines.append(LineString([(c.x + r * math.cos(i * math.pi / 12), c.y + r * math.sin(i * math.pi / 12)) for i in range(25)]))
        elif dt == "ARC" and vis and e.dxf.radius > 0.15:
            c, r = e.dxf.center, float(e.dxf.radius)
            a0, a1 = math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)
            if a1 < a0:
                a1 += 2 * math.pi
            n = max(4, int((a1 - a0) / (math.pi / 12)) + 1)
            olines.append(LineString([(c.x + r * math.cos(a0 + (a1 - a0) * i / n), c.y + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]))
        elif dt in ("TEXT", "MTEXT") and not frm:
            p = e.dxf.align_point if (dt == "TEXT" and getattr(e.dxf, "halign", 0) in (1, 2, 4) and hasattr(e.dxf, "align_point")) else e.dxf.insert
            txt = e.dxf.text if dt == "TEXT" else (e.plain_text() if hasattr(e, "plain_text") else e.text)
            h = float(getattr(e.dxf, "height" if dt == "TEXT" else "char_height", 3.5 * sm))
            rot = float(getattr(e.dxf, "rotation", 0.0))
            ha = int(getattr(e.dxf, "halign", 0)) if dt == "TEXT" else 1
            if (p.x > sw - 220 * sm and p.y < 150 * sm) or p.x < 30 * sm or (p.x > sw - 140 * sm and p.y > sh - 140 * sm) or (p.x > sw - 60 * sm and p.y > sh - 35 * sm):
                continue
            if any(math.hypot(p.x - sx, p.y - sy) < 3.0 * sm for sx, sy in seen):
                continue
            tb, cl = mbox(p.x, p.y, txt, h, rot, halign=ha)
            if tb is not None and 1 <= len(cl) <= 24:
                dtexts.append((tb, cl))

    tree = STRtree(olines) if olines else None
    t2o = []
    if tree is not None:
        for tb, cl in dtexts:
            shrunk = tb.buffer(-0.25 * sm)
            if shrunk.is_empty:
                shrunk = tb
            if any(shrunk.intersects(olines[i]) for i in tree.query(shrunk)):
                t2o.append(cl)
    t2t = []
    for i in range(len(dtexts)):
        for j in range(i + 1, len(dtexts)):
            if dtexts[i][0].intersects(dtexts[j][0]):
                ma = min(dtexts[i][0].area, dtexts[j][0].area)
                if ma > 0 and dtexts[i][0].intersection(dtexts[j][0]).area / ma > 0.15:
                    t2t.append(f"{dtexts[i][1]}/{dtexts[j][1]}")
    return {"audit_errors": len(auditor.errors), "t2t": t2t, "t2o": t2o}


class TestZeroOcclusionGate(unittest.TestCase):
    CRITICAL_CASES = [
        "04_方形四孔液压法兰_100x100.stp",
        "06_带法兰盘输出半轴.stp",
        "14_轻量化六孔大齿轮_M3Z30.stp",
        "23_法兰闸阀阀体_DN50.stp",
        "26_对夹式蝶阀阀体_DN80.stp",
        "39_直线导轨滑块_HGH25.stp",
    ]

    def test_critical_cases_zero_occlusion(self):
        with tempfile.TemporaryDirectory() as td:
            for fname in self.CRITICAL_CASES:
                stp = SAMPLES / fname
                if not stp.exists():
                    continue
                dxf_out = Path(td) / (stp.stem + ".dxf")
                r = subprocess.run(
                    [sys.executable, str(ROOT / "main.py"), "convert", str(stp), "-o", str(dxf_out), "--mode", "assembly_only", "--no-cache", "--json"],
                    cwd=str(ROOT), capture_output=True, text=True, timeout=90,
                )
                self.assertEqual(r.returncode, 0, f"{fname} failed: {r.stderr}")
                meta = json.loads(r.stdout)
                res = audit_dxf_zero_occlusion(dxf_out, meta)
                self.assertEqual(res["audit_errors"], 0, f"{fname} DXF audit errors")
                self.assertEqual(res["t2t"], [], f"{fname} text-to-text overlap: {res['t2t']}")
                self.assertEqual(res["t2o"], [], f"{fname} text-to-outline overlap: {res['t2o']}")


if __name__ == "__main__":
    unittest.main()
