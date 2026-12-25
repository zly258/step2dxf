"""AI-friendly ConversionResult JSON serializer (shared by CLI and LLM review)."""

from typing import Any, Dict

from core.models import ConversionResult


def result_to_json_dict(res: ConversionResult) -> Dict[str, Any]:
    """Serialize a `ConversionResult` (and any decomposed `part_drawings`) into an AI-friendly JSON dict."""
    dx, dy, dz = res.model.size_xyz
    sheet_dict: Dict[str, Any] = {
        "dxf_file": str(res.dxf_file),
        "preview_png": str(res.preview_png) if res.preview_png else None,
        "drawing_no": res.model.drawing_no,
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
            }
            for d in res.dimension_blocks
        ],
    }
    return sheet_dict
