"""
Core domain data structures (`core/models.py`) for 3D STEP models (including multi-part Assemblies),
individual solid components (`SolidPartSpec`), 2D HLR projected views (`ProjectedView2D`),
placed views (`PlacedView2D`), and conversion outputs (`ConversionResult`).
"""

from dataclasses import dataclass, field
import math
from typing import Any, Dict, List, Optional, Tuple

from core.config_manager import DimKind, ViewName


@dataclass
class SolidPartSpec:
    """Represents a single 3D solid component inside a STEP file (or an assembly BOM row)."""

    seq: int
    code: str
    name: str
    qty: int = 1
    material: str = "45钢"
    unit_weight_kg: float = 0.0
    total_weight_kg: float = 0.0
    thickness: float = 0.0
    width: float = 0.0
    length: float = 0.0
    remark: str = ""
    bbox: Tuple[float, float, float, float, float, float] = (0.0, 0.0, 0.0, 100.0, 100.0, 100.0)
    part_shape: Any = None
    # Exact XCAF product-name match at the original solid occurrence location.
    source_product_name: str = ""
    source_product_path: Tuple[str, ...] = ()


@dataclass
class LoadedStepModel:
    file_path: str
    drawing_no: str
    part_name: str
    material: str
    shape: Any
    bbox_3d: Tuple[float, float, float, float, float, float]
    bom_items: List[SolidPartSpec]
    total_weight_kg: float
    solid_index: int = 0  # 0 = full model/assembly; >=1 = extracted individual sub-part
    source_identity: str = ""  # Verified source snapshot for cached full-model conversion.

    @property
    def is_assembly(self) -> bool:
        """True if this STEP model is a multi-solid assembly (`len(bom_items) > 1` and `solid_index == 0`)."""
        return self.solid_index == 0 and len(self.bom_items) > 1

    @property
    def size_x(self) -> float:
        return round(self.bbox_3d[3] - self.bbox_3d[0], 3)

    @property
    def size_y(self) -> float:
        return round(self.bbox_3d[4] - self.bbox_3d[1], 3)

    @property
    def size_z(self) -> float:
        return round(self.bbox_3d[5] - self.bbox_3d[2], 3)

    @property
    def size_xyz(self) -> Tuple[float, float, float]:
        return (self.size_x, self.size_y, self.size_z)

    def extract_subpart_model(self, part_spec: SolidPartSpec) -> "LoadedStepModel":
        """Create an isolated `LoadedStepModel` for a single constituent part of an assembly."""
        if part_spec.part_shape is None:
            raise ValueError(f"Original geometry for BOM seq={part_spec.seq} is unavailable")
        single_bom = SolidPartSpec(
            seq=part_spec.seq,
            code=part_spec.code,
            name=part_spec.name,
            qty=part_spec.qty,
            material=part_spec.material,
            unit_weight_kg=part_spec.unit_weight_kg,
            total_weight_kg=part_spec.total_weight_kg,
            thickness=part_spec.thickness,
            width=part_spec.width,
            length=part_spec.length,
            remark=part_spec.remark,
            bbox=part_spec.bbox,
            part_shape=part_spec.part_shape,
            source_product_name=part_spec.source_product_name,
            source_product_path=part_spec.source_product_path,
        )
        return LoadedStepModel(
            file_path=f"{self.file_path}#part_{part_spec.seq}",
            drawing_no=part_spec.code,
            part_name=part_spec.name,
            material=part_spec.material,
            shape=part_spec.part_shape,
            bbox_3d=part_spec.bbox,
            bom_items=[single_bom],
            total_weight_kg=part_spec.unit_weight_kg,
            solid_index=part_spec.seq,
        )


@dataclass
class CylinderFeature3D:
    center: Tuple[float, float, float]
    axis: Tuple[float, float, float]
    radius: float
    u_span_rad: float
    bbox: Tuple[float, float, float, float, float, float]
    is_full_hole: bool

    @property
    def diameter(self) -> float:
        return round(self.radius * 2.0, 2)


@dataclass
class ChamferFeature3D:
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


@dataclass
class Circle2D:
    cx: float
    cy: float
    radius: float
    layer: str = "VISIBLE"
    is_hole: bool = True


@dataclass
class Arc2D:
    cx: float
    cy: float
    radius: float
    start_angle_deg: float
    end_angle_deg: float
    layer: str = "VISIBLE"


@dataclass
class Segment2D:
    x1: float
    y1: float
    x2: float
    y2: float
    layer: str = "VISIBLE"

    @property
    def length(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)


@dataclass
class ProjectedView2D:
    view_name: ViewName
    visible_segments: List[Segment2D] = field(default_factory=list)
    hidden_segments: List[Segment2D] = field(default_factory=list)
    center_segments: List[Segment2D] = field(default_factory=list)
    circles: List[Circle2D] = field(default_factory=list)
    arcs: List[Arc2D] = field(default_factory=list)
    bbox_2d: Tuple[float, float, float, float] = (0.0, 0.0, 100.0, 100.0)
    break_info: Optional[Dict[str, Any]] = None
    # Native ISO HLR visible-edge points keyed by the original occurrence ID.
    # None means this view has no per-occurrence native evidence.
    source_solid_anchors: Optional[Dict[int, Tuple[float, float]]] = None

    @property
    def hatch_segments(self) -> List[Segment2D]:
        return [s for s in self.visible_segments if s.layer == "SECTION_HATCH"]

    @property
    def width(self) -> float:
        return max(1e-3, self.bbox_2d[2] - self.bbox_2d[0])

    @property
    def height(self) -> float:
        return max(1e-3, self.bbox_2d[3] - self.bbox_2d[1])


@dataclass
class PlacedView2D:
    view_name: ViewName
    offset_x: float
    offset_y: float
    bbox_sheet: Tuple[float, float, float, float]
    view_scale: float = 1.0
    model_width: float = 100.0
    model_height: float = 100.0
    visible_segments: List[Segment2D] = field(default_factory=list)
    hidden_segments: List[Segment2D] = field(default_factory=list)
    center_segments: List[Segment2D] = field(default_factory=list)
    circles: List[Circle2D] = field(default_factory=list)
    arcs: List[Arc2D] = field(default_factory=list)
    break_info: Optional[Dict[str, Any]] = None
    # Native ISO HLR visible-edge points keyed by the original occurrence ID.
    # None means this view has no per-occurrence native evidence.
    source_solid_anchors: Optional[Dict[int, Tuple[float, float]]] = None

    @property
    def hatch_segments(self) -> List[Segment2D]:
        return [s for s in self.visible_segments if s.layer == "SECTION_HATCH"]

    @property
    def min_x(self) -> float:
        return self.bbox_sheet[0]

    @property
    def min_y(self) -> float:
        return self.bbox_sheet[1]

    @property
    def max_x(self) -> float:
        return self.bbox_sheet[2]

    @property
    def max_y(self) -> float:
        return self.bbox_sheet[3]


@dataclass
class SheetLayoutResult:
    placed_views: Dict[ViewName, PlacedView2D]
    sheet_width_mm: float
    sheet_height_mm: float
    view_scale: float = 1.0
    scale_label: str = "1:1"
    workspace_dir: str = ""
    color_pdf_file: Optional[str] = None
    bw_pdf_file: Optional[str] = None
    bom_json_file: Optional[str] = None
    forbidden_zones: List[Tuple[float, float, float, float]] = field(default_factory=list)


@dataclass
class PlannedDimension:
    block_name: str
    view_name: ViewName
    kind: DimKind
    text: str
    measurement: float
    sub_text: str = ""
    x1: float = 0.0
    y1: float = 0.0
    x2: float = 0.0
    y2: float = 0.0
    dim_line_coord: float = 0.0
    flip_arrows: bool = False
    text_pos: Tuple[float, float] = (0.0, 0.0)
    sub_text_pos: Tuple[float, float] = (0.0, 0.0)
    text_rotation_deg: float = 0.0
    arrow_tip: Tuple[float, float] = (0.0, 0.0)
    secondary_arrow_tip: Tuple[float, float] = (0.0, 0.0)
    center_point: Tuple[float, float] = (0.0, 0.0)
    leader_knee: Tuple[float, float] = (0.0, 0.0)
    shelf_end: Tuple[float, float] = (0.0, 0.0)
    gdt_cells: Tuple[str, str, str] = ("", "", "")


@dataclass
class ConversionResult:
    step_file: str
    dxf_file: str
    preview_png: Optional[str]
    model: LoadedStepModel
    features_3d: FeatureSummary3D
    sheet_width_mm: float
    sheet_height_mm: float
    entities: List[Dict[str, Any]]
    dimension_blocks: List[Dict[str, Any]]
    dxf_content: str
    stats: Dict[str, int]
    elapsed_ms: float = 0.0
    stage_timings_ms: Dict[str, float] = field(default_factory=dict)
    layer_counts: Dict[str, int] = field(default_factory=dict)
    placed_views: Dict[str, PlacedView2D] = field(default_factory=dict)
    raw_views: Dict[str, ProjectedView2D] = field(default_factory=dict)
    forbidden_zones: List[Tuple[float, float, float, float]] = field(default_factory=list)
    has_dimensions: bool = False
    hlr_cache_hit: bool = False
    dim_mode: str = "PART"  # "ASSEMBLY" or "PART"
    part_drawings: List["ConversionResult"] = field(default_factory=list)
    scale_label: str = "1:1"
    workspace_dir: str = ""
    color_pdf_file: Optional[str] = None
    bw_pdf_file: Optional[str] = None
    bom_json_file: Optional[str] = None
    block_defs: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    block_inserts: List[Dict[str, Any]] = field(default_factory=list)
    paper_format: str = ""
    dxf_template_file: str = ""
    dimscale: float = 0.0
    paper_width_mm: float = 0.0
    paper_height_mm: float = 0.0
    paper_margin_left_mm: float = 0.0
    paper_margin_other_mm: float = 0.0
