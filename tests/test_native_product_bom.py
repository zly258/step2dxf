from pathlib import Path
import pytest
import ezdxf

from core.config_manager import DrawingConfig
from core.models import SolidPartSpec, LoadedStepModel
from dxf.title_bom_block import _bom_text_width_factor, draw_gb_sheet_border_and_title_block
from dxf.auto_dimension import estimate_gb_text_width
from dxf.layer_dxf_writer import GbDxfDocumentAdapter
from engine.step_reader import load_step_model, _native_occurrence_volume, _occ_volume_mm3


def _write_occurrence_fixture(path: Path):
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString as Ext
    from OCP.TDataStd import TDataStd_Name
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.TopLoc import TopLoc_Location
    from OCP.IFSelect import IFSelect_RetDone
    doc = TDocStd_Document(Ext("MDTV-XCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    root = tool.NewShape()
    TDataStd_Name.Set_s(root, Ext("PARENT ASSEMBLY"))
    a = tool.AddShape(BRepPrimAPI_MakeBox(5, 6, 7).Shape(), False)
    b = tool.AddShape(BRepPrimAPI_MakeBox(5, 6, 7).Shape(), False)
    TDataStd_Name.Set_s(a, Ext("Named product A"))
    TDataStd_Name.Set_s(b, Ext("Named product B"))
    for label, x in ((a, 40), (b, 20), (a, 0)):
        tr = gp_Trsf()
        tr.SetTranslation(gp_Vec(x, 0, 0))
        tool.AddComponent(root, label, TopLoc_Location(tr))
    tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    assert writer.Transfer(doc)
    assert writer.Write(str(path)) == IFSelect_RetDone


def test_named_xcaf_repeated_occurrences_use_native_world_identity(tmp_path):
    p = tmp_path / "real_labels.step"
    _write_occurrence_fixture(p)
    model = load_step_model(p)
    assert len(model.bom_items) == 3
    observed = {round(row.bbox[0]): row.source_product_name for row in model.bom_items}
    assert observed == {0: "Named product A", 20: "Named product B", 40: "Named product A"}
    assert all(row.source_product_path[0] == "PARENT ASSEMBLY" for row in model.bom_items)
    assert all(row.source_product_path[-1] == row.source_product_name for row in model.bom_items)
    assert [row.seq for row in model.bom_items] == [1, 2, 3]
    selected = model.extract_subpart_model(model.bom_items[1])
    assert selected.bom_items[0].source_product_name == model.bom_items[1].source_product_name
    assert selected.bom_items[0].source_product_path == model.bom_items[1].source_product_path


def test_native_volume_cache_matches_uncached_with_rotated_and_distinct_shapes():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Trsf, gp_Vec, gp_Ax1, gp_Pnt, gp_Dir
    from OCP.TopLoc import TopLoc_Location
    s = BRepPrimAPI_MakeBox(5, 6, 7).Shape()
    tr = gp_Trsf(); tr.SetTranslation(gp_Vec(60, 20, 40))
    r = gp_Trsf(); r.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(0,0,1)),0.7)
    cache = {}
    for sh in (s, s.Moved(TopLoc_Location(tr)), s.Moved(TopLoc_Location(r)),BRepPrimAPI_MakeBox(5,6,7).Shape()):
        assert _native_occurrence_volume(sh,cache) == pytest.approx(_occ_volume_mm3(sh), abs=1e-8)
    assert len(cache)==3


def test_assembly_bom_keeps_every_id_even_when_identical_and_fits_cells(tmp_path):
    cfg = DrawingConfig()
    cfg.dxf_export_mode = "NATIVE_R2010"
    cfg.enable_bom_table = True
    cfg.bom_merge_identical = True
    cfg.dimscale = 1.0
    cfg.dxf_template_file = "templates/frames/GB_A3_Horizontal.dxf"
    cfg.enable_tech_reqs = False
    name="M3×6 ISO7380 long product label DIN fastener with manufacturer suffix"
    rows=[SolidPartSpec(seq=i,code=f"PART-{i}",name=name,qty=1) for i in (2, 7, 12)]
    model=LoadedStepModel("fixture.step","DRW","Assembly","steel",None,(0,0,0,10,10,10),rows,0)
    writer=GbDxfDocumentAdapter(cfg)
    draw_gb_sheet_border_and_title_block(writer,420.,297.,model,cfg)
    p=tmp_path/"bom.dxf"; writer.save_dxf(p)
    doc=ezdxf.readfile(p); assert not doc.audit().errors
    texts=[ent.dxf.text for ent in doc.modelspace().query("TEXT")]
    assert all(str(i) in texts for i in (2,7,12))
    assert texts.count(name.replace("×","x")) == 3
    for text in ["普通中文混合文本 Very long manufacturer part number", "M3×6 ISO7380"]:
        wf=_bom_text_width_factor(text,3.,.8,30.)
        assert estimate_gb_text_width(text,3.,wf) <= 30.*.84+1e-8


def test_occluded_native_occurrence_has_no_visible_balloon_anchor():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    from OCP.gp import gp_Pnt, gp_Dir, gp_Ax2
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
    from OCP.HLRAlgo import HLRAlgo_Projector
    from engine.hlr_projector import _native_visible_occurrence_anchors, _serialize_projected_view, _deserialize_projected_view
    from core.models import ProjectedView2D, Segment2D, SheetLayoutResult, FeatureSummary3D
    from dxf.view_layout import translate_view_1to1
    from dxf.auto_dimension import plan_all_dimensions
    # Outer solid fully occludes the inner solid in the same native HLR scene.
    # This is a visibility regression fixture, not a claimed real assembly.
    outer=BRepPrimAPI_MakeBox(20,20,20).Shape()
    inner=BRepPrimAPI_MakeBox(gp_Pnt(5,5,5),5,5,5).Shape()
    compound=TopoDS_Compound(); builder=BRep_Builder(); builder.MakeCompound(compound)
    builder.Add(compound,outer);builder.Add(compound,inner)
    BRepMesh_IncrementalMesh(compound,.1,False,.25,False)
    poly=HLRBRep_PolyAlgo();poly.Load(compound)
    poly.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(),gp_Dir(1,-1,1),gp_Dir(1,1,0))));poly.Update()
    visible=HLRBRep_PolyHLRToShape();visible.Update(poly)
    cfg=DrawingConfig()
    anchors=_native_visible_occurrence_anchors(visible,compound,cfg)
    assert set(anchors)=={1}
    # Cache round trip and view placement cannot change the occurrence ID.
    raw=ProjectedView2D("ISO",visible_segments=[Segment2D(0,0,20,20)],
                         bbox_2d=(0,0,20,20),source_solid_anchors={1:(10,10)})
    placed=translate_view_1to1(_deserialize_projected_view(_serialize_projected_view(raw)),100,100,2.0)
    assert placed.source_solid_anchors=={1:(120,120)}
    rows=[SolidPartSpec(1,"A","outer",bbox=(0,0,0,20,20,20)),
          SolidPartSpec(2,"B","inner",bbox=(5,5,5,10,10,10))]
    model=LoadedStepModel("test.step","A","fixture","steel",{"occ_shape":compound},(0,0,0,20,20,20),rows,0)
    layout=SheetLayoutResult({"ISO":placed},420,297)
    dims=plan_all_dimensions(layout,FeatureSummary3D(),cfg,model=model,dim_mode="ASSEMBLY")
    balloons=[d for d in dims if d.kind=="DATUM_SYMBOL"]
    assert [d.text for d in balloons]==["1"]
    assert balloons[0].arrow_tip==(120,120)


def test_uncross_native_balloons_swaps_slots_not_source_anchors():
    from core.models import PlacedView2D, SheetLayoutResult, PlannedDimension
    from dxf.auto_dimension import _uncross_source_balloon_routes
    iso=PlacedView2D("ISO",100,100,(100,100,200,200),source_solid_anchors={1:(120,130),2:(120,170)})
    layout=SheetLayoutResult({"ISO":iso},420,297)
    a=PlannedDimension("A","ISO","DATUM_SYMBOL","1",1,arrow_tip=(120,130),leader_knee=(90,180),shelf_end=(70,180),text_pos=(80,184))
    b=PlannedDimension("B","ISO","DATUM_SYMBOL","2",2,arrow_tip=(120,170),leader_knee=(90,120),shelf_end=(70,120),text_pos=(80,124))
    assert _uncross_source_balloon_routes([a,b],layout,(10,10,410,287),1.,3.,.8,set())==1
    assert a.arrow_tip==(120,130) and b.arrow_tip==(120,170)
    assert a.leader_knee==(90,120) and b.leader_knee==(90,180)
    assert a.text=="1" and b.text=="2"
