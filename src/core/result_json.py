"""AI-friendly ConversionResult JSON serializer (shared by CLI and LLM review)."""

from typing import Any, Dict

from core.models import ConversionResult


def result_to_json_dict(res: ConversionResult) -> Dict[str, Any]:
    """Serialize a `ConversionResult` (and any decomposed `part_drawings`) into an AI-friendly JSON dict."""
    dx, dy, dz = res.model.size_xyz
    # Explicitly report geometry that could not fit; a saved DXF is not
    # evidence of a collision-free or engineering-approved drawing.
    def overlaps(a,b):
        return min(a[2],b[2])-max(a[0],b[0])>1e-6 and min(a[3],b[3])-max(a[1],b[1])>1e-6
    layout_conflicts=[]
    views=list(res.placed_views.items())
    for i,(name,view) in enumerate(views):
        for j,zone in enumerate(res.forbidden_zones):
            if overlaps(view.bbox_sheet,zone):
                layout_conflicts.append({"view":name,"forbidden_zone":j})
        for other_name,other_view in views[:i]:
            if overlaps(view.bbox_sheet,other_view.bbox_sheet):
                layout_conflicts.append({"view":name,"other_view":other_name})
    expected={"FRONT":(dx,dz),"TOP":(dx,dy),"LEFT":(dy,dz),"RIGHT":(dy,dz),"BOTTOM":(dx,dy)}
    projection_checks=[]
    for name,view in views:
        if name not in expected or getattr(view,"break_info",None):
            continue
        span=(view.max_x-view.min_x,view.max_y-view.min_y)
        target=tuple(v*view.view_scale for v in expected[name])
        delta=tuple(abs(a-b) for a,b in zip(span,target))
        projection_checks.append({"view":name,"expected_extent_mm":list(target),
                                  "projected_extent_mm":list(span),"absolute_delta_mm":list(delta)})
    bom_item_ids = {int(item.seq) for item in res.model.bom_items} if res.model.is_assembly else set()
    tagged_item_ids = set()
    for d in res.dimension_blocks:
        if d.get("dimType") != "DATUM_SYMBOL":
            continue
        try:
            tagged_item_ids.add(int(d["text"]))
        except (KeyError, ValueError, TypeError):
            continue
    tagged_item_ids &= bom_item_ids
    coverage = None
    if bom_item_ids:
        omitted = sorted(bom_item_ids - tagged_item_ids)
        coverage = {"total_bom_items": len(bom_item_ids), "annotated_bom_items": len(tagged_item_ids),
                    "annotated_item_ids": sorted(tagged_item_ids), "unannotated_item_ids": omitted,
                    "complete": not omitted,
                    "anchor_provenance": "native_occurrence_visible_hlr_edge" if any(v.source_solid_anchors is not None for _,v in views) else "unverified_or_internal_sample",
                    "source_visible_edge_anchors_mm": {str(k): list(pt) for _,v in views for k,pt in (v.source_solid_anchors or {}).items()},
                    "note": "Overview only; unannotated BOM items require detail/subassembly drawings or manual callouts." if omitted else "All BOM item IDs have an overview callout."}
    sheet_dict: Dict[str, Any] = {
        "dxf_file": str(res.dxf_file),
        "preview_png": str(res.preview_png) if res.preview_png else None,
        "drawing_no": res.model.drawing_no,
        "source_part_seq": res.model.solid_index or None,
        "part_name": res.model.part_name,
        "material": res.model.material,
        "dim_mode": res.dim_mode,
        "scale": res.scale_label,
        "workspace_dir": res.workspace_dir,
        "color_pdf_file": res.color_pdf_file,
        "bw_pdf_file": res.bw_pdf_file,
        "bom_json_file": res.bom_json_file,
        "sheet_width_mm": res.sheet_width_mm,
        "sheet_height_mm": res.sheet_height_mm,
        "bbox_3d_mm": list(res.model.bbox_3d),
        "size_xyz_mm": [dx, dy, dz],
        "weight_kg": res.model.total_weight_kg,
        "engineering_metadata_note": "Material, weight, technical requirements and tolerances may be template assumptions; verify against source documentation before manufacturing.",
        "layout_geometry_conflicts": layout_conflicts,
        "bom_annotation_coverage": coverage,
        "bom_occurrences": [
            {"seq": item.seq, "code": item.code, "name": item.name,
             "source_product_name": item.source_product_name or None,
             "source_product_path": list(item.source_product_path),
             "bbox_3d_mm": list(item.bbox)} for item in res.model.bom_items
        ],
        "projection_extent_checks": projection_checks,
        "broken_views": {name: dict(view.break_info) for name, view in views if getattr(view, "break_info", None)},
        "forbidden_zones_mm": [list(z) for z in res.forbidden_zones],
        "views": list(res.placed_views.keys()),
        "view_positions_mm": {
            vn: {
                "min_x": pv.min_x,
                "min_y": pv.min_y,
                "max_x": pv.max_x,
                "max_y": pv.max_y,
                "width": round(pv.max_x - pv.min_x, 2),
                "height": round(pv.max_y - pv.min_y, 2),
            }
            for vn, pv in res.placed_views.items()
        },
        "hlr_cache_hit": res.hlr_cache_hit,
        "elapsed_ms": round(res.elapsed_ms, 2),
        "stats": res.stats,
        "layer_counts": res.layer_counts,
        "dimensions": [
            {
                "block": d["blockName"],
                "type": d["dimType"],
                "text": d["text"],
                "measurement": d["measurement"],
                "text_pos": d["textMidPoint"],
                "view": d.get("viewName"),
                "primary_text": d.get("primaryText", d["text"]),
                "sub_text": d.get("subText", ""),
                "sub_text_pos": d.get("subTextMidPoint"),
                "rotation_deg": d.get("rotationDeg", 0.0),
                "definition_points": [d.get("defPoint1"), d.get("defPoint2")],
                "dimension_line_point": d.get("dimLinePoint"),
                "arrow_tip": d.get("arrowTip"),
                "center_point": d.get("centerPoint"),
            }
            for d in res.dimension_blocks
        ],
    }
    return sheet_dict
