"""Source-supported arc, hole-note and deterministic label placement regressions."""
import math

from core.arc_geometry import ccw_arc_extrema, angle_on_ccw_arc, arc_candidate_angles
from core.config_manager import DrawingConfig
from core.models import (
    Arc2D, Circle2D, FeatureSummary3D, PlacedView2D, PlannedDimension,
    Segment2D, SheetLayoutResult,
)
from dxf.auto_dimension import _is_equal_spaced_hole_ring, format_dim_value, plan_all_dimensions
from dxf.global_deoverlap import enforce_zero_occlusion, estimate_dim_text_rect
from engine.hlr_projector import _merge_coaxial_arcs_into_circles


def test_arc_bounds_and_trimmed_anchor_candidates():
    assert ccw_arc_extrema(0., 0., 10., 0., 90.) == (10 * math.cos(math.pi / 2), 0., 10., 10.)
    x0, y0, x1, y1 = ccw_arc_extrema(0., 0., 5., 330., 30.)
    assert abs(x0 - 5 * math.cos(math.pi / 6)) < 1e-10
    assert abs(x1 - 5) < 1e-10
    assert abs(y0 + 2.5) < 1e-10 and abs(y1 - 2.5) < 1e-10
    candidates = arc_candidate_angles(350., 5., (-135., 45., 90.))
    assert candidates and all(angle_on_ccw_arc(a,350.,5.) for a in candidates)


def test_almost_complete_occluded_arc_is_not_filled_in():
    cir, arcs = _merge_coaxial_arcs_into_circles([], [Arc2D(0.,0.,10.,0.,350.)])
    assert not cir and len(arcs)==1 and arcs[0].end_angle_deg==350.
    # Preserve distinct near-by miniature arcs rather than merging into a
    # synthetic circle because of a large absolute tolerance.
    cir, arcs = _merge_coaxial_arcs_into_circles([], [
        Arc2D(0.,0.,.04,0.,180.),
        Arc2D(.02,0.,.04,180.,360.),
    ])
    assert not cir and len(arcs)==2


def test_equal_spaced_ring_is_measured_not_inferred_from_count():
    ring = Circle2D(50.,60.,20.,layer="CENTER",is_hole=False)
    holes = [Circle2D(50+20*math.cos(a),60+20*math.sin(a),4.)
             for a in (0.,math.pi/2,math.pi,3*math.pi/2)]
    assert _is_equal_spaced_hole_ring(holes, ring)
    irregular = holes[:-1] + [Circle2D(50+20*math.cos(4.9),60+20*math.sin(4.9),4.)]
    assert not _is_equal_spaced_hole_ring(irregular, ring)
    displaced = holes[:-1] + [Circle2D(50.,39.,4.)]
    assert not _is_equal_spaced_hole_ring(displaced, ring)


def _layout(circles=(), arcs=(), visible=None):
    vs = visible if visible is not None else [
        Segment2D(100,100,180,100), Segment2D(180,100,180,180),
        Segment2D(180,180,100,180), Segment2D(100,180,100,100)]
    pv = PlacedView2D(view_name="FRONT",offset_x=100,offset_y=100,
        bbox_sheet=(100,100,180,180),model_width=80,model_height=80,
        visible_segments=vs,circles=list(circles),arcs=list(arcs))
    return SheetLayoutResult(placed_views={"FRONT":pv},sheet_width_mm=420,sheet_height_mm=297)


def test_planner_radius_anchors_and_no_fabricated_thread_depth():
    cfg=DrawingConfig()
    cfg.dim_enable_avoidance=False
    cfg.dim_enable_overall=cfg.dim_enable_steps=cfg.dim_enable_hole_pos=False
    cfg.dim_enable_chamfer=False
    cfg.enable_gdt_annotations=cfg.enable_roughness_symbols=False
    arc=Arc2D(140,140,8,350.,10.)
    holes=[Circle2D(140+25*math.cos(a),140+25*math.sin(a),4.)
           for a in (0.,math.pi/2,math.pi,3*math.pi/2)]
    holes.append(Circle2D(140,140,25,layer="CENTER",is_hole=False))
    ds=plan_all_dimensions(_layout(holes,[arc]),FeatureSummary3D(),cfg,dim_mode="PART")
    radius=[d for d in ds if d.kind=="RADIUS_LEADER"]
    assert radius, "the real arc must still be dimensioned"
    for d in radius:
        dx,dy=d.arrow_tip[0]-arc.cx,d.arrow_tip[1]-arc.cy
        assert abs(math.hypot(dx,dy)-arc.radius)<1e-8
        assert angle_on_ccw_arc(math.degrees(math.atan2(dy,dx)),arc.start_angle_deg,arc.end_angle_deg)
    labels=[d.text for d in ds if d.kind=="DIAMETER_LEADER"]
    assert any("4×%%c8" in t for t in labels)
    assert not any("M8" in t or "深16" in t for t in labels)
    cfg.linear_precision=1
    assert format_dim_value(.02,cfg)=="0.02"
    assert format_dim_value(.025,cfg)=="0.025"
    assert format_dim_value(.217161,cfg)=="0.217"
    assert format_dim_value(.221075,cfg)=="0.221"
    assert format_dim_value(.07,cfg)=="0.07"


def test_final_deoverlap_checks_text_and_frame_even_without_contours_and_keeps_manual():
    pv=_layout(visible=[]).placed_views["FRONT"]
    auto=PlannedDimension("*D1","FRONT","LINEAR_H","20",20,x1=110,y1=120,x2=130,y2=120,
                         dim_line_coord=90,text_pos=(120,92))
    fixed=PlannedDimension("*D2","FRONT","LINEAR_H","20",20,x1=110,y1=120,x2=130,y2=120,
                          dim_line_coord=90,text_pos=(120,92))
    original=(auto.x1,auto.y1,auto.x2,auto.y2,auto.measurement,auto.text)
    relocated=enforce_zero_occlusion([auto,fixed],{"FRONT":pv},(0,0,300,220),(),1.,3.5,
                                     locked_blocks=("*D2",))
    assert relocated==1 and auto.text_pos!=fixed.text_pos
    assert fixed.text_pos==(120,92)
    assert (auto.x1,auto.y1,auto.x2,auto.y2,auto.measurement,auto.text)==original


def test_bom_columns_reserve_all_rows_and_stay_inside_sheet():
    from dxf.title_bom_block import plan_bom_columns
    plan,row_h=plan_bom_columns(38,25.,10.,831.,584.,180.,36.,1.)
    assert sum(n for _,n,_ in plan)==38
    assert len(plan)==4
    for i,(start,n,box) in enumerate(plan):
        assert box[0]>=25 and box[2]<=831 and box[3]<584
        assert start==sum(p[1] for p in plan[:i])
        if i: assert box[2]<plan[i-1][2][0]


def test_empty_primary_brep_is_rejected_instead_of_fake_bounds():
    import pytest
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    from engine.step_reader import compute_exact_bbox_pyocc
    shape=TopoDS_Compound()
    BRep_Builder().MakeCompound(shape)
    with pytest.raises(ValueError, match="no geometric bounds"):
        compute_exact_bbox_pyocc(shape, optimal=True)


def test_micro_model_geometry_precision_scales_without_mutating_user_config():
    from shapely.geometry import LineString
    from engine.hlr_projector import _geometry_config_for_extent, clean_and_overkill_2d_lines
    cfg = DrawingConfig()
    micro = _geometry_config_for_extent(cfg, 0.3)
    assert micro.min_edge_length_mm <= 0.0003 + 1e-12
    assert micro.chordal_deflection_mm <= 0.00009 + 1e-12
    assert cfg.min_edge_length_mm == 0.10
    assert micro.centerline_overshoot_mm <= 0.0075 + 1e-12
    # Two genuine, distinct 0.003-mm projected lines are not collapsed
    # by the formerly fixed 0.01-mm endpoint grid.
    visible,_ = clean_and_overkill_2d_lines([
        LineString([(0.0,0.0),(0.003,0.0)]),
        LineString([(0.0,0.002),(0.003,0.002)])
    ], [], micro)
    assert len(visible) == 2


def test_projection_line_dedup_preserves_layer_semantics_and_precision():
    from dxf.layer_dxf_writer import GbDxfDocumentAdapter
    writer = GbDxfDocumentAdapter(DrawingConfig())
    assert writer.add_line(0,0,1,0,layer="VISIBLE") is not None
    assert writer.add_line(1,0,0,0,layer="VISIBLE") is None
    assert writer.add_line(0,0,1,0,layer="HIDDEN") is not None
    assert writer.add_line(0,0,1,0,layer="DIMENSION") is not None
    assert writer.add_line(0,0,1,0,layer="DIMENSION") is not None


def test_enlarged_drawing_export_preserves_actual_model_space_text_height(tmp_path):
    import ezdxf
    from dxf.layer_dxf_writer import GbDxfDocumentAdapter
    for export_mode in ("NATIVE_R2010", "COMPAT_R12"):
        config=DrawingConfig(dimscale=0.005,scale_label="200:1",dxf_export_mode=export_mode)
        writer=GbDxfDocumentAdapter(config)
        writer.add_text("R0.217", 0.1,0.1,height=0.0175,layer="LEADER_GDT")
        p=tmp_path/f"{export_mode}.dxf"
        writer.save_dxf(p)
        doc=ezdxf.readfile(p)
        text=next(iter(doc.modelspace().query("TEXT")))
        assert abs(text.dxf.height-0.0175)<=1e-6


def test_native_dimension_keeps_subthreshold_collision_avoidance_shift(tmp_path):
    import ezdxf
    from dxf.layer_dxf_writer import GbDxfDocumentAdapter, compile_dimensions_to_adapter
    for mode in ("COMPAT_R12", "NATIVE_R2010"):
        cfg=DrawingConfig(dimscale=1.0,scale_label="1:1",dxf_export_mode=mode)
        d=PlannedDimension("*D1","FRONT","LINEAR_H","38",38,
                           x1=161.3,y1=302.3,x2=199.3,y2=302.3,
                           dim_line_coord=344.0968,text_pos=(171.18,347.4157))
        adapter=GbDxfDocumentAdapter(cfg)
        compile_dimensions_to_adapter(adapter,[d],cfg)
        file=tmp_path/(mode+".dxf")
        adapter.save_dxf(file)
        doc=ezdxf.readfile(file)
        native=next(iter(doc.modelspace().query("DIMENSION")))
        assert abs(native.get_measurement()-38.0)<1e-5
        assert abs(native.dxf.text_midpoint.x-171.18)<1e-3
        assert abs(native.dxf.text_midpoint.y-347.4157)<1e-3


def test_native_font_envelope_covers_measured_four_character_dimension():
    from dxf.global_deoverlap import _label_rects
    d=PlannedDimension("*D1","FRONT","LINEAR_V","12.5",12.5,text_pos=(10,20))
    r = _label_rects(d,5.952,0.8)[0]
    # Actual ezdxf rendered envelope from independent DXF readback:
    # 5.952-mm MTEXT is 7.6503 x 16.3491 mm when vertical.
    assert r[2]-r[0]>=7.6503
    assert r[3]-r[1]>=16.3491


def test_dense_iso_balloons_do_not_compress_unlimited_occurrences():
    from core.models import LoadedStepModel,SolidPartSpec
    cfg=DrawingConfig()
    cfg.dimscale=1.0
    cfg.enable_roughness_symbols=False
    cfg.enable_gdt_annotations=False
    cfg.enable_bom_balloons=True
    cfg.dim_enable_avoidance=True
    views=_layout()
    views.placed_views.clear()
    views.placed_views["ISO"]=PlacedView2D(view_name="ISO",offset_x=120,offset_y=100,
        bbox_sheet=(120,100,200,180),model_width=80,model_height=80,
        visible_segments=[Segment2D(120,100,200,100),Segment2D(200,100,200,180),
                          Segment2D(200,180,120,180),Segment2D(120,180,120,100)])
    items=[SolidPartSpec(i,"P"+str(i),"P"+str(i),bbox=(i%8,i//8,0,i%8+1,i//8+1,1))
           for i in range(1,161)]
    # Major source component should be selected first, despite high ID.
    items[-1].bbox=(0,0,0,20,20,20)
    model=LoadedStepModel("mock.step","T","T","",None,(0,0,0,20,20,20),items,0.)
    ds=plan_all_dimensions(views,FeatureSummary3D(),cfg,model=model,dim_mode="ASSEMBLY")
    tags=[int(d.text) for d in ds if d.kind=="DATUM_SYMBOL"]
    assert 0<len(tags)<len(items)
    assert len(tags)==len(set(tags))
    assert 160 in tags
    assert len(model.bom_items)==160

    # An ordinary assembly that needs additional de-occlusion rows must
    # keep its full item coverage; the severe-overload overview gate is
    # not a generic annotation-deletion mechanism.
    model.bom_items=items[:35]
    moderate=plan_all_dimensions(views,FeatureSummary3D(),cfg,model=model,dim_mode="ASSEMBLY")
    moderate_tags=[int(d.text) for d in moderate if d.kind=="DATUM_SYMBOL"]
    assert len(moderate_tags)==35
    assert set(moderate_tags)==set(range(1,36))
