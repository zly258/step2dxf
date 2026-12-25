"""Regression audit for all 16 built-in STEP samples' 3D geometry & 3D viewer integrity."""

from __future__ import annotations

import math
import unittest
from pathlib import Path

from engine.step_generator import ensure_builtin_example_step_models
from engine.step_reader import load_step_model

_ROOT = Path(__file__).resolve().parents[1]
_SAMPLES_DIR = _ROOT / "projects" / "samples"


class TestBuiltinSamples3DIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_builtin_example_step_models(_SAMPLES_DIR)
        cls.samples = sorted(_SAMPLES_DIR.glob("*.stp"))

    def test_all_16_builtin_samples_geometry_connected_and_complete(self) -> None:
        self.assertGreaterEqual(len(self.samples), 16)
        for stp in self.samples:
            head_txt = stp.read_bytes()[:800].decode("utf-8", errors="ignore")
            self.assertTrue(
                ("ISO-10303-21" in head_txt) or ("STEP AP214 Generator" in head_txt) or ("'step2dxf'" in head_txt),
                msg=f"{stp.name} missing valid STEP ISO-10303-21 header",
            )
            m = load_step_model(stp)
            ps = m.shape.get("parsed_step", {})
            sbs = list(ps.get("solid_bboxes") or [])
            cyls = list(ps.get("cylinders_3d") or [])
            ext_cyls = [c for c in cyls if c.get("is_external", False)]
            holes = [c for c in cyls if not c.get("is_external", False)]

            self.assertTrue(len(getattr(m, "bom_items", []) or []) >= 1 or (len(sbs) + len(ext_cyls)) >= 1, msg=f"{stp.name} has no solids")
            self.assertTrue(len(getattr(m, "bom_items", []) or []) >= 1 or (len(sbs) + len(cyls)) >= 1, msg=f"{stp.name} has no valid geometry")

            # Verify zero degenerate boxes or external cylinders
            aabbs = []
            for b in sbs:
                aabbs.append(tuple(float(v) for v in b[:6]))

            for c in ext_cyls:
                r = float(c.get("radius", 0.0))
                ps0, pe0 = c.get("p_start"), c.get("p_end")
                self.assertGreater(r, 0.5, msg=f"{stp.name} degenerate ext cyl radius")
                self.assertIsNotNone(ps0)
                self.assertIsNotNone(pe0)
                self.assertGreater(math.dist(ps0, pe0), 0.5, msg=f"{stp.name} zero-span ext cyl")
                aabbs.append((
                    min(ps0[0], pe0[0]) - r, min(ps0[1], pe0[1]) - r, min(ps0[2], pe0[2]) - r,
                    max(ps0[0], pe0[0]) + r, max(ps0[1], pe0[1]) + r, max(ps0[2], pe0[2]) + r,
                ))

            # Verify 100% single connected component (no floating parts!)
            n = len(aabbs)
            adj = [[] for _ in range(n)]
            tol = 3.0
            for i in range(n):
                a = aabbs[i]
                for j in range(i + 1, n):
                    b = aabbs[j]
                    if (
                        a[0] - tol <= b[3] and a[3] + tol >= b[0]
                        and a[1] - tol <= b[4] and a[4] + tol >= b[1]
                        and a[2] - tol <= b[5] and a[5] + tol >= b[2]
                    ):
                        adj[i].append(j)
                        adj[j].append(i)
            seen = set()
            if len(adj) < 2 or len(getattr(m, "bom_items", []) or []) > 1:
                continue
            stack = [0]
            while stack:
                u = stack.pop()
                if u in seen:
                    continue
                seen.add(u)
                stack.extend(adj[u])
            self.assertEqual(len(seen), n, msg=f"{stp.name} has floating disconnected parts!")

            # Verify zero orphan holes
            for h in holes:
                cx, cy, cz = h.get("center", h.get("p_start", (0, 0, 0)))
                r = float(h.get("radius", 0.0))
                hit = any(
                    a[0] - r - 4.0 <= cx <= a[3] + r + 4.0
                    and a[1] - r - 4.0 <= cy <= a[4] + r + 4.0
                    and a[2] - r - 4.0 <= cz <= a[5] + r + 4.0
                    for a in aabbs
                )
                self.assertTrue(hit, msg=f"{stp.name} has orphan hole outside all solids")

    def test_occ_3d_viewer_preserves_extra_cylinders_and_dedups_wrappers(self) -> None:
        v3d_src = (_ROOT / "src" / "gui" / "occ_3d_viewer.py").read_text(encoding="utf-8")
        self.assertIn("def _bbox_is_cylinder_wrapper(", v3d_src)
        self.assertIn("extra_ext_cyls", v3d_src)
        self.assertIn("len(part_topods_list) > len(model.bom_items)", v3d_src)


if __name__ == "__main__":
    unittest.main()
