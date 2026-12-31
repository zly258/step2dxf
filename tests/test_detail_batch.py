import json
from pathlib import Path
import pytest
import ezdxf

from cli.detail_batch import parse_part_seqs, missing_part_seqs
from cli.runner_cli import main
from engine.step_generator import write_twin_lug_assembly_step_file


def test_detail_selection_parser_and_hash_bound_missing_manifest():
    assert parse_part_seqs("4,2-4,7") == [4, 2, 3, 7]
    for bad in ("", "0", "3-2", "1;2", "1,,2", "-1", "1-100001"):
        with pytest.raises(ValueError):
            parse_part_seqs(bad)
    report = {"status":"ok","command":"convert","source_sha256":"a","original_bom":True,
              "selected_part_seq":None,"is_assembly":True,"geometry_backend":"native_brep","original_occurrence_signature":"sig","primary_drawing":{
              "bom_annotation_coverage":{"total_bom_items":3,"annotated_bom_items":1,
              "annotated_item_ids":[2],"unannotated_item_ids":[1,3]}}}
    assert missing_part_seqs(report, "a", {1,2,3}, "sig") == [1,3]
    with pytest.raises(ValueError):
        missing_part_seqs(report, "b", {1,2,3}, "sig")
    with pytest.raises(ValueError):
        missing_part_seqs(report, "a", {1,2,4}, "sig")
    with pytest.raises(ValueError):
        missing_part_seqs({**report,"original_bom":False}, "a", {1,2,3}, "sig")


def test_real_cli_selected_detail_batch_continues_failure_and_refuses_overwrite(tmp_path):
    source=write_twin_lug_assembly_step_file(tmp_path / "A_batch.stp")
    out=tmp_path/"details"; mf=tmp_path/"manifest.json"
    args=["convert",str(source),"--part-seqs","1,999,2","--detail-limit","3","--out-dir",str(out),
          "--json","--dim-policy","none","--json-out",str(mf),"--no-cache"]
    assert main(args)==1
    result=json.loads(mf.read_text())
    assert result["generated_count"]==2 and result["failed_count"]==1
    assert result["page_occurrence_ids"]==[1,999,2]
    assert result["items"][1]["status"]=="failed" and result["items"][1]["source_part_seq"]==999
    for item in (result["items"][0],result["items"][2]):
        assert item["status"]=="ok" and item["drawing"]["source_part_seq"]==item["source_part_seq"]
        assert not ezdxf.readfile(item["drawing"]["dxf_file"]).audit().errors
    old=mf.read_bytes(); prev=(out/"A_batch_part_1.dxf").read_bytes()
    assert main(args)==2 and mf.read_bytes()==old
    assert (out/"A_batch_part_1.dxf").read_bytes()==prev
    mf2=tmp_path/"manifest2.json"
    args[args.index(str(mf))]=str(mf2)
    assert main(args)==1 and json.loads(mf2.read_text())["generated_count"]==0
    assert (out/"A_batch_part_1.dxf").read_bytes()==prev


def test_real_cli_missing_bom_pages_use_source_sha(tmp_path):
    source=write_twin_lug_assembly_step_file(tmp_path/"B_batch.stp")
    ov=tmp_path/"overview.json"
    assert main(["convert",str(source),"--mode","assembly_only","--no-balloons","--json",
                 "--json-out",str(ov),"-o",str(tmp_path/"overview.dxf"),"--projects-dir",str(tmp_path/"project")])==0
    overview=json.loads(ov.read_text())
    assert overview["source_sha256"] and overview["original_bom"] is True
    mf=tmp_path/"first.json"; out=tmp_path/"details"
    args=["convert",str(source),"--missing-from",str(ov),"--out-dir",str(out),
          "--detail-limit","1","--json-out",str(mf),"--dim-policy","none","--json"]
    assert main(args)==0
    result=json.loads(mf.read_text())
    assert result["generated_count"]==1 and result["next_offset"]==1
    count=overview["solid_count"]
    assert result["remaining_after_page"]==count-1
    mf2=tmp_path/"second.json"; args[args.index(str(mf))]=str(mf2); args+=["--detail-offset",str(count-1)]
    assert main(args)==0
    assert json.loads(mf2.read_text())["next_offset"] is None
    # Stale same-name JSON cannot select a different source file.
    overview["source_sha256"]="0"*64;ov.write_text(json.dumps(overview))
    mf3=tmp_path/"stale.json"; args[args.index(str(mf2))]=str(mf3)
    assert main(args)==2 and not mf3.exists()


def test_external_step_has_no_text_bridge_fallback(tmp_path, monkeypatch):
    from engine import step_reader
    source=tmp_path/"actual_external.stp"
    source.write_text("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('external'), '2;1');\nENDSEC;\nEND-ISO-10303-21;")
    monkeypatch.setattr(step_reader,"HAS_NATIVE_PYOCC",True)
    monkeypatch.setattr(step_reader,"occ_backend_version",lambda:"7.8.1.1")
    with pytest.raises(step_reader.NativeGeometryError) as exc:
        step_reader.load_step_model(source)
    assert exc.value.code=="unsupported_native_backend_version"
    monkeypatch.setattr(step_reader,"occ_backend_version",lambda:"8.0.1.2")
    monkeypatch.setattr(step_reader,"_load_native_occ_shape",lambda _: (None,[]))
    with pytest.raises(step_reader.NativeGeometryError) as exc:
        step_reader.load_step_model(source)
    assert exc.value.code=="native_step_transfer_failed"
    monkeypatch.setattr(step_reader,"HAS_NATIVE_PYOCC",False)
    with pytest.raises(step_reader.NativeGeometryError) as exc:
        step_reader.load_step_model(source)
    assert exc.value.code=="native_backend_unavailable"


def test_native_occurrence_bounds_reuse_only_same_topology_and_transform():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Trsf, gp_Vec, gp_Ax1, gp_Pnt, gp_Dir
    from OCP.TopLoc import TopLoc_Location
    from engine.step_reader import _native_occurrence_bbox, compute_exact_bbox_pyocc
    shape=BRepPrimAPI_MakeBox(10,20,3).Shape()
    shift=gp_Trsf();shift.SetTranslation(gp_Vec(5,-9,0.25))
    moved=shape.Moved(TopLoc_Location(shift))
    rot=gp_Trsf();rot.SetRotation(gp_Ax1(gp_Pnt(0,0,0),gp_Dir(0,0,1)),0.5)
    turned=shape.Moved(TopLoc_Location(rot))
    other=BRepPrimAPI_MakeBox(10,20,3).Shape()
    cache={}
    for sh in (shape,moved,turned,other):
        actual=_native_occurrence_bbox(sh,cache)
        expected=compute_exact_bbox_pyocc(sh,optimal=True,refine_trimmed=False)
        assert actual==pytest.approx(expected,abs=1e-7)
    assert len(cache)==3
