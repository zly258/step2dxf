"""Regression tests for real-source geometry and selected-occurrence detail export."""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ezdxf
import pytest
from shapely.geometry import LineString

from core.config_manager import DrawingConfig
from engine.hlr_projector import _geometry_config_for_slender_poly_ortho, clean_and_overkill_2d_lines


def test_slender_freeform_preserves_subpoint_one_mm_actual_edges():
    cfg = DrawingConfig()
    cfg.min_edge_length_mm = 0.1
    use = _geometry_config_for_slender_poly_ortho(cfg, (8.0, 8.0, 251.0))
    assert cfg.min_edge_length_mm == 0.1
    assert 0.0 < use.min_edge_length_mm < 0.005
    tiny_edge = LineString([(0.0, 0.0), (0.02, 0.0)])
    before, _ = clean_and_overkill_2d_lines([tiny_edge], [], cfg)
    after, _ = clean_and_overkill_2d_lines([tiny_edge], [], use)
    assert not before
    assert len(after) == 1
    assert (after[0].x1, after[0].x2) == (0.0, 0.02)
    assert _geometry_config_for_slender_poly_ortho(cfg, (60.0, 80.0, 200.0)) is cfg


def test_trimmed_bezier_support_matches_trim_parameter_extrema():
    pytest.importorskip("OCP")
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.Geom import Geom_BezierSurface
    from OCP.collections import Array2_gp_Pnt
    from OCP.gp import gp_Pnt
    from engine.step_reader import compute_exact_bbox_pyocc
    poles = Array2_gp_Pnt(1, 3, 1, 3)
    for i in range(1, 4):
        for j in range(1, 4):
            poles.SetValue(i, j, gp_Pnt((i-1)*50.0, (j-1)*25.0, 30.0 if i==j==2 else 0.0))
    surface = Geom_BezierSurface(poles)
    trimmed = BRepBuilderAPI_MakeFace(surface, .25, .75, .2, .8, 1e-7).Face()
    a = compute_exact_bbox_pyocc(trimmed, optimal=True)
    assert a[0] == pytest.approx(25, abs=1e-5)
    assert a[3] == pytest.approx(75, abs=1e-5)
    assert a[1] == pytest.approx(10, abs=1e-5)
    assert a[4] == pytest.approx(40, abs=1e-5)
    # The z peak at the center is 30 * quadratic_Bernstein(.5)^2.
    assert a[5] == pytest.approx(7.5, abs=1e-5)


def test_cli_selected_occurrence_is_not_whole_assembly(tmp_path):
    from cli.runner_cli import main
    from engine.step_generator import write_twin_lug_assembly_step_file
    inp = write_twin_lug_assembly_step_file(tmp_path / "A_assembly.stp")
    dxf = tmp_path / "detail.dxf"
    out = tmp_path / "detail.json"
    rc = main(["convert",str(inp),"--part-seq","2","-o",str(dxf),
               "--json", "--json-out",str(out),"--projects-dir",str(tmp_path/"projects"),
               "--dim-policy","none","--no-cache"])
    assert rc == 0
    result = json.loads(out.read_text(encoding="utf8"))
    assert result["selected_part_seq"] == 2
    assert result["primary_drawing"]["source_part_seq"] == 2
    assert result["total_generated_dxf_count"] == 1
    assert result["solid_count"] == 1
    assert result["primary_drawing"]["drawing_no"].endswith("-2")
    assert result["primary_drawing"]["stats"]["dimensions"] == 0
    assert not ezdxf.readfile(dxf).audit().errors
    bad = tmp_path / "bad.dxf"
    rc = main(["convert",str(inp),"--part-seq","999","-o",str(bad),"--json","--projects-dir",str(tmp_path/"projects")])
    assert rc == 2
    assert not bad.exists()
    assert main(["convert",str(inp),"--part-seq","0","-o",str(bad),"--json"]) == 2
    assert not bad.exists()
    assert main(["batch",str(tmp_path),"--part-seq","2","--json"]) == 2


def test_wide_sheet_is_not_broken_but_true_slender_beam_is():
    from core.models import ProjectedView2D, Segment2D
    from engine.broken_view import apply_broken_view_if_needed
    def rect(name,w,h):
        return ProjectedView2D(view_name=name,bbox_2d=(0,0,w,h),visible_segments=[
            Segment2D(0,0,w,0),Segment2D(w,0,w,h),Segment2D(w,h,0,h),Segment2D(0,h,0,0)])
    cfg=DrawingConfig()
    # Real new roof-sheet case was shortened only due to edge-on width/thickness.
    plate={"FRONT":rect("FRONT",840,25),"TOP":rect("TOP",840,2000),"LEFT":rect("LEFT",2000,25)}
    assert apply_broken_view_if_needed(plate,cfg,source_size_xyz=(840,2000,25)) is plate
    beam={"FRONT":rect("FRONT",2400,35),"TOP":rect("TOP",2400,40),"LEFT":rect("LEFT",40,35)}
    result=apply_broken_view_if_needed(beam,cfg,source_size_xyz=(2400,40,35))
    assert result["FRONT"].break_info["axis"]=="X"
    assert result["FRONT"].break_info["true_span_model"]==2400
