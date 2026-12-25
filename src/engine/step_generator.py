"""
Standard ISO-10303-21 (AP214) Solid & Assembly STEP Generator (`engine/step_generator.py`).
Generates 100% self-contained, public-standard textbook mechanical 3D B-Rep STEP models (`.stp`)
with zero external or user-uploaded file dependencies:
  1. `GB-101_法兰密封端盖.stp` (`SIMPLE_PART`) — Single-part flanged bearing seal cap (`120×120×24 mm`, `Φ36` bore, `4×Φ12`)
  4. `GB-104_超狭长数控直线导轨滑座梁.stp` (`SLENDER_ODD`) — 760 mm asymmetric 4-boss linear guideway gantry beam
  5. `GB-105_高压化工三通法兰截止阀体.stp` (`VALVE_BODY`) — High-pressure 3-way flanged control valve body (`280×180×210 mm`)
  6. `GB-106_五级重型圆柱齿轮传动轴.stp` (`STEPPED_GEAR_SHAFT`) — 5-step coaxial transmission gear shaft (`360×136×136 mm`)
  7. `GB-201_双耳液压支座焊接总成.stp` (`SIMPLE_ASM`) — 5-part welded twin-lug hydraulic bracket assembly (`180×110×120 mm`)
  8. `GB-202_大型辊道传动轴承座总成.stp` (`LARGE_MULTI_ASM`) — 8-part metallurgical roller table drive assembly (`680×280×240 mm`)
  9. `GB-203_重型多级减速机箱体总成.stp` (`COMPLEX_HEAVY`) — 10-part heavy multi-stage gearbox housing assembly (`480×260×245 mm`)
  10. `GB-204_多级离心泵组与底座总成.stp` (`PUMP_STATION_ASM`) — 12-part multi-stage centrifugal pump skid assembly (`820×340×290 mm`)
"""

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.app_paths import resolve_app_resource


def write_valid_ap214_step_file(
    output_path: str | Path,
    part_name: str = "示例支座",
    drawing_no: str = "GB-0001",
    boxes: Optional[List[Tuple[float, float, float, float, float, float]]] = None,
    holes: Optional[List[Dict[str, Any]]] = None,
    external_cylinders: Optional[List[Dict[str, Any]]] = None,
    custom_planar_faces: Optional[List[Dict[str, Any]]] = None,
    fillet_arcs: Optional[List[Dict[str, Any]]] = None,
    box_names: Optional[List[str]] = None,
    single_solid: bool = False,
    cad_xy_front: bool = False,
) -> Path:
    """
    Write a standards-compliant ISO-10303-21 AP214 3D Solid B-Rep STEP file (`.stp`)
    supporting multi-solid assemblies, custom chamfered/slotted planar B-Rep faces,
    external coaxial stepped shafts/flanges (`external_cylinders`), internal cylindrical
    bores (`holes`), and relief fillet arcs (`fillet_arcs`).
    """
    raw = Path(output_path)
    out_p = raw.resolve() if raw.is_absolute() else resolve_app_resource(raw)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    if boxes is None and not custom_planar_faces:
        boxes = [
            (0.0, 0.0, 0.0, 160.0, 100.0, 20.0),
            (0.0, 0.0, 20.0, 28.0, 100.0, 110.0),
            (132.0, 0.0, 20.0, 160.0, 100.0, 85.0),
            (28.0, 38.0, 20.0, 132.0, 62.0, 58.0),
        ]
        if box_names is None:
            box_names = ["底板", "左立板", "右立板", "加强筋板"]
    if holes is None and boxes is not None and not custom_planar_faces and not external_cylinders:
        holes = [
            {"center": (55.0, 22.0, 10.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 20.0},
            {"center": (105.0, 22.0, 10.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 20.0},
            {"center": (55.0, 78.0, 10.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 20.0},
            {"center": (105.0, 78.0, 10.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 20.0},
            {"center": (14.0, 50.0, 75.0), "axis": (1.0, 0.0, 0.0), "radius": 14.0, "depth": 28.0},
        ]

    boxes = boxes or []
    holes = holes or []
    external_cylinders = external_cylinders or []
    custom_planar_faces = custom_planar_faces or []
    fillet_arcs = fillet_arcs or []

    orient_tag = " CAD_XY_FRONT" if cad_xy_front else ""
    lines: List[str] = [
        "ISO-10303-21;",
        "HEADER;",
        f"FILE_DESCRIPTION(('STEP AP214 Solid Model {drawing_no}{orient_tag}'), '2;1');",
        f"FILE_NAME('{drawing_no}.stp', '2026-11-16T00:00:00', (''), (''), 'STEP AP214 Generator', 'step2dxf', '');",
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));",
        "ENDSEC;",
        "DATA;",
    ]

    eid = 1

    def add_ent(defn: str) -> int:
        nonlocal eid
        cur = eid
        eid += 1
        lines.append(f"#{cur} = {defn};")
        return cur

    app_ctx = add_ent("APPLICATION_CONTEXT('automotive design')")
    add_ent(f"APPLICATION_PROTOCOL_DEFINITION('international standard', 'automotive_design', 2000, #{app_ctx})")
    prod_ctx = add_ent(f"PRODUCT_CONTEXT('', #{app_ctx}, 'mechanical')")
    prod = add_ent(f"PRODUCT('{drawing_no}', '{part_name}', '', (#{prod_ctx}))")
    pdf = add_ent(f"PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE('1', '', #{prod}, .NOT_KNOWN.)")
    pdc = add_ent(f"PRODUCT_DEFINITION_CONTEXT('part definition', #{app_ctx}, 'design')")
    pd = add_ent(f"PRODUCT_DEFINITION('design', '', #{pdf}, #{pdc})")
    pds = add_ent(f"PRODUCT_DEFINITION_SHAPE('', '', #{pd})")

    u_len = add_ent("( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI., .METRE.) )")
    u_ang = add_ent("( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($, .RADIAN.) )")
    u_sld = add_ent("( NAMED_UNIT(*) SI_UNIT($, .STERADIAN.) SOLID_ANGLE_UNIT() )")
    unc = add_ent(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.0E-06), #{u_len}, 'distance_accuracy_value', 'confusion accuracy')")
    geom_ctx = add_ent(
        f"( GEOMETRIC_REPRESENTATION_CONTEXT(3) "
        f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc})) "
        f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{u_len}, #{u_ang}, #{u_sld})) "
        f"REPRESENTATION_CONTEXT('Context3D', '3D Context') )"
    )

    orig_pt = add_ent("CARTESIAN_POINT('Origin', (0.0, 0.0, 0.0))")
    dir_x = add_ent("DIRECTION('X', (1.0, 0.0, 0.0))")
    dir_y = add_ent("DIRECTION('Y', (0.0, 1.0, 0.0))")
    dir_z = add_ent("DIRECTION('Z', (0.0, 0.0, 1.0))")
    dir_nx = add_ent("DIRECTION('-X', (-1.0, 0.0, 0.0))")
    dir_ny = add_ent("DIRECTION('-Y', (0.0, -1.0, 0.0))")
    dir_nz = add_ent("DIRECTION('-Z', (0.0, 0.0, -1.0))")
    root_ax = add_ent(f"AXIS2_PLACEMENT_3D('RootAx', #{orig_pt}, #{dir_z}, #{dir_x})")

    brep_items: List[int] = [root_ax]
    single_solid_shells: List[str] = []

    for b_idx, (x0, y0, z0, x1, y1, z1) in enumerate(boxes):
        pts_coords = [
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        ]
        p_ids = []
        v_ids = []
        for c_i, (px, py, pz) in enumerate(pts_coords):
            pid = add_ent(f"CARTESIAN_POINT('B{b_idx}_P{c_i}', ({px:.4f}, {py:.4f}, {pz:.4f}))")
            vid = add_ent(f"VERTEX_POINT('B{b_idx}_V{c_i}', #{pid})")
            p_ids.append(pid)
            v_ids.append(vid)

        edge_specs = [
            (0, 1, dir_x), (1, 2, dir_y), (2, 3, dir_nx), (3, 0, dir_ny),
            (4, 5, dir_x), (5, 6, dir_y), (6, 7, dir_nx), (7, 4, dir_ny),
            (0, 4, dir_z), (1, 5, dir_z), (2, 6, dir_z), (3, 7, dir_z),
        ]
        ec_ids = []
        for e_i, (va, vb, d_id) in enumerate(edge_specs):
            vec_id = add_ent(f"VECTOR('B{b_idx}_VEC{e_i}', #{d_id}, 1.0)")
            ln_id = add_ent(f"LINE('B{b_idx}_LN{e_i}', #{p_ids[va]}, #{vec_id})")
            ec_id = add_ent(f"EDGE_CURVE('B{b_idx}_EC{e_i}', #{v_ids[va]}, #{v_ids[vb]}, #{ln_id}, .T.)")
            ec_ids.append(ec_id)

        face_specs = [
            (0, dir_nz, dir_x,  [(0, False), (3, False), (2, False), (1, False)]),
            (4, dir_z,  dir_x,  [(4, True),  (5, True),  (6, True),  (7, True)]),
            (0, dir_ny, dir_x,  [(0, True),  (9, True),  (4, False), (8, False)]),
            (2, dir_y,  dir_nx, [(2, True),  (11, True), (6, False), (10, False)]),
            (0, dir_nx, dir_y,  [(3, True),  (8, True),  (7, False), (11, False)]),
            (1, dir_x,  dir_y,  [(1, True),  (10, True), (5, False), (9, False)]),
        ]
        adv_faces = []
        for f_i, (pt_idx, n_dir, r_dir, loop_edges) in enumerate(face_specs):
            ax_id = add_ent(f"AXIS2_PLACEMENT_3D('B{b_idx}_FAX{f_i}', #{p_ids[pt_idx]}, #{n_dir}, #{r_dir})")
            pln_id = add_ent(f"PLANE('B{b_idx}_PLN{f_i}', #{ax_id})")
            oes = []
            for edge_idx, sense in loop_edges:
                s_str = ".T." if sense else ".F."
                oe_id = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_ids[edge_idx]}, {s_str})")
                oes.append(f"#{oe_id}")
            el_id = add_ent(f"EDGE_LOOP('B{b_idx}_EL{f_i}', ({', '.join(oes)}))")
            fob_id = add_ent(f"FACE_OUTER_BOUND('B{b_idx}_FOB{f_i}', #{el_id}, .T.)")
            af_id = add_ent(f"ADVANCED_FACE('B{b_idx}_AF{f_i}', (#{fob_id}), #{pln_id}, .T.)")
            adv_faces.append(f"#{af_id}")

        cs_id = add_ent(f"CLOSED_SHELL('B{b_idx}_SHELL', ({', '.join(adv_faces)}))")
        if single_solid:
            single_solid_shells.append(f"#{cs_id}")
        else:
            solid_label = box_names[b_idx] if (box_names and b_idx < len(box_names)) else f"Part_{b_idx + 1}"
            msb_id = add_ent(f"MANIFOLD_SOLID_BREP('{solid_label}', #{cs_id})")
            brep_items.append(msb_id)

    if custom_planar_faces:
        pt_cache: Dict[Tuple[int, int, int], Tuple[int, int]] = {}
        edge_cache: Dict[Tuple[Tuple[int, int, int], Tuple[int, int, int]], int] = {}

        def _get_pt_vert(pt: Tuple[float, float, float]) -> Tuple[int, int, Tuple[int, int, int]]:
            key = (int(round(pt[0] * 1000)), int(round(pt[1] * 1000)), int(round(pt[2] * 1000)))
            if key not in pt_cache:
                pid_c = add_ent(f"CARTESIAN_POINT('', ({pt[0]:.4f}, {pt[1]:.4f}, {pt[2]:.4f}))")
                vid_c = add_ent(f"VERTEX_POINT('', #{pid_c})")
                pt_cache[key] = (pid_c, vid_c)
            return pt_cache[key][0], pt_cache[key][1], key

        def _get_edge_curve(pa: Tuple[float, float, float], pb: Tuple[float, float, float]) -> Tuple[int, bool]:
            pid_a, vid_a, ka = _get_pt_vert(pa)
            _pid_b, vid_b, kb = _get_pt_vert(pb)
            if (ka, kb) in edge_cache:
                return edge_cache[(ka, kb)], True
            if (kb, ka) in edge_cache:
                return edge_cache[(kb, ka)], False
            dx, dy, dz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            ln = math.hypot(dx, dy, dz) or 1.0
            d_id = add_ent(f"DIRECTION('', ({dx / ln:.4f}, {dy / ln:.4f}, {dz / ln:.4f}))")
            vec_id = add_ent(f"VECTOR('', #{d_id}, 1.0)")
            ln_id = add_ent(f"LINE('', #{pid_a}, #{vec_id})")
            ec_id = add_ent(f"EDGE_CURVE('', #{vid_a}, #{vid_b}, #{ln_id}, .T.)")
            edge_cache[(ka, kb)] = ec_id
            return ec_id, True

        custom_adv_faces: List[str] = []
        for f_idx, f_spec in enumerate(custom_planar_faces):
            pts_list: List[Tuple[float, float, float]] = f_spec["pts"]
            nx, ny, nz = f_spec["normal"]
            n_len = math.hypot(nx, ny, nz) or 1.0
            nx, ny, nz = nx / n_len, ny / n_len, nz / n_len
            is_closed_loop = bool(f_spec.get("closed", True))
            n_dir_id = add_ent(f"DIRECTION('CF_N{f_idx}', ({nx:.4f}, {ny:.4f}, {nz:.4f}))")
            ref_d_id = dir_x if abs(nx) < 0.9 else dir_y
            pid_0, _, _ = _get_pt_vert(pts_list[0])
            ax_id = add_ent(f"AXIS2_PLACEMENT_3D('CF_AX{f_idx}', #{pid_0}, #{n_dir_id}, #{ref_d_id})")
            pln_id = add_ent(f"PLANE('CF_PLN{f_idx}', #{ax_id})")

            oes_c: List[str] = []
            pair_count = len(pts_list) if is_closed_loop else (len(pts_list) - 1)
            for idx_p in range(pair_count):
                pa = pts_list[idx_p]
                pb = pts_list[(idx_p + 1) % len(pts_list)]
                if math.dist(pa, pb) < 1e-3:
                    continue
                ec_id, sense = _get_edge_curve(pa, pb)
                s_str = ".T." if sense else ".F."
                oe_id = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_id}, {s_str})")
                oes_c.append(f"#{oe_id}")
            if oes_c:
                el_id = add_ent(f"EDGE_LOOP('CF_EL{f_idx}', ({', '.join(oes_c)}))")
                fob_id = add_ent(f"FACE_OUTER_BOUND('CF_FOB{f_idx}', #{el_id}, .T.)")
                af_id = add_ent(f"ADVANCED_FACE('CF_AF{f_idx}', (#{fob_id}), #{pln_id}, .T.)")
                custom_adv_faces.append(f"#{af_id}")

        if custom_adv_faces:
            cs_id = add_ent(f"CLOSED_SHELL('CF_SHELL', ({', '.join(custom_adv_faces)}))")
            if single_solid:
                single_solid_shells.append(f"#{cs_id}")
            else:
                solid_label = (box_names[0] if box_names else part_name)
                msb_id = add_ent(f"MANIFOLD_SOLID_BREP('{solid_label}', #{cs_id})")
                brep_items.append(msb_id)

    if single_solid and single_solid_shells:
        solid_label = (box_names[0] if box_names else part_name)
        msb_id = add_ent(f"MANIFOLD_SOLID_BREP('{solid_label}', {', '.join(single_solid_shells)})")
        brep_items.append(msb_id)

    cyl_shells_for_brep: List[str] = []

    def _emit_cylinder_or_circle(c_idx: int, spec: Dict[str, Any], is_ext: bool) -> None:
        nx, ny, nz = spec["axis"]
        n_len = math.hypot(nx, ny, nz) or 1.0
        nx, ny, nz = nx / n_len, ny / n_len, nz / n_len
        r = float(spec["radius"])
        h_dir = add_ent(f"DIRECTION('CD_{c_idx}', ({nx:.4f}, {ny:.4f}, {nz:.4f}))")
        nh_dir = add_ent(f"DIRECTION('NCD_{c_idx}', ({-nx:.4f}, {-ny:.4f}, {-nz:.4f}))")
        ref_d = dir_x if abs(nx) < 0.9 else dir_y
        rx = 1.0 if abs(nx) < 0.9 else 0.0
        ry = 0.0 if abs(nx) < 0.9 else 1.0
        tag = "EXT_CIR" if is_ext else "HCIR"

        if spec.get("is_single_circle", False):
            px, py, pz = spec["center"]
            p_c = add_ent(f"CARTESIAN_POINT('CC_{c_idx}', ({px:.4f}, {py:.4f}, {pz:.4f}))")
            p_v = add_ent(f"CARTESIAN_POINT('CV_{c_idx}', ({px + r * rx:.4f}, {py + r * ry:.4f}, {pz:.4f}))")
            v_c = add_ent(f"VERTEX_POINT('VV_{c_idx}', #{p_v})")
            ax_c = add_ent(f"AXIS2_PLACEMENT_3D('CAX_{c_idx}', #{p_c}, #{h_dir}, #{ref_d})")
            cir = add_ent(f"CIRCLE('{tag}_{c_idx}', #{ax_c}, {r:.4f})")
            add_ent(f"EDGE_CURVE('CEC_{c_idx}', #{v_c}, #{v_c}, #{cir}, .T.)")
            add_ent(f"CYLINDRICAL_SURFACE('CSURF_{c_idx}', #{ax_c}, {r:.4f})")
            return

        if "p_start" in spec and "p_end" in spec:
            ps, pe = spec["p_start"], spec["p_end"]
        else:
            cx, cy, cz = spec["center"]
            depth = float(spec.get("depth", spec.get("length", 20.0)))
            ps = (cx - 0.5 * depth * nx, cy - 0.5 * depth * ny, cz - 0.5 * depth * nz)
            pe = (cx + 0.5 * depth * nx, cy + 0.5 * depth * ny, cz + 0.5 * depth * nz)

        # Build two 180-deg semicircular arcs at ps and pe + two axial generator lines
        p_cs = add_ent(f"CARTESIAN_POINT('CCS_{c_idx}', ({ps[0]:.4f}, {ps[1]:.4f}, {ps[2]:.4f}))")
        p_ce = add_ent(f"CARTESIAN_POINT('CCE_{c_idx}', ({pe[0]:.4f}, {pe[1]:.4f}, {pe[2]:.4f}))")
        p_vs0 = add_ent(f"CARTESIAN_POINT('CVS0_{c_idx}', ({ps[0] + r * rx:.4f}, {ps[1] + r * ry:.4f}, {ps[2]:.4f}))")
        p_vs1 = add_ent(f"CARTESIAN_POINT('CVS1_{c_idx}', ({ps[0] - r * rx:.4f}, {ps[1] - r * ry:.4f}, {ps[2]:.4f}))")
        p_ve0 = add_ent(f"CARTESIAN_POINT('CVE0_{c_idx}', ({pe[0] + r * rx:.4f}, {pe[1] + r * ry:.4f}, {pe[2]:.4f}))")
        p_ve1 = add_ent(f"CARTESIAN_POINT('CVE1_{c_idx}', ({pe[0] - r * rx:.4f}, {pe[1] - r * ry:.4f}, {pe[2]:.4f}))")

        vs0 = add_ent(f"VERTEX_POINT('VVS0_{c_idx}', #{p_vs0})")
        vs1 = add_ent(f"VERTEX_POINT('VVS1_{c_idx}', #{p_vs1})")
        ve0 = add_ent(f"VERTEX_POINT('VVE0_{c_idx}', #{p_ve0})")
        ve1 = add_ent(f"VERTEX_POINT('VVE1_{c_idx}', #{p_ve1})")

        ax_s = add_ent(f"AXIS2_PLACEMENT_3D('CAXS_{c_idx}', #{p_cs}, #{h_dir}, #{ref_d})")
        ax_e = add_ent(f"AXIS2_PLACEMENT_3D('CAXE_{c_idx}', #{p_ce}, #{h_dir}, #{ref_d})")
        ax_ns = add_ent(f"AXIS2_PLACEMENT_3D('CAXNS_{c_idx}', #{p_cs}, #{nh_dir}, #{ref_d})")

        cir_s = add_ent(f"CIRCLE('{tag}_{c_idx}_S', #{ax_s}, {r:.4f})")
        cir_e = add_ent(f"CIRCLE('{tag}_{c_idx}_E', #{ax_e}, {r:.4f})")

        # Closed full-circle edge curves + semicircular manifold edge curves
        ec_s_full = add_ent(f"EDGE_CURVE('CECS_{c_idx}', #{vs0}, #{vs0}, #{cir_s}, .T.)")
        ec_e_full = add_ent(f"EDGE_CURVE('CECE_{c_idx}', #{ve0}, #{ve0}, #{cir_e}, .T.)")
        ec_s0 = add_ent(f"EDGE_CURVE('CECS0_{c_idx}', #{vs0}, #{vs1}, #{cir_s}, .T.)")
        ec_s1 = add_ent(f"EDGE_CURVE('CECS1_{c_idx}', #{vs1}, #{vs0}, #{cir_s}, .T.)")
        ec_e0 = add_ent(f"EDGE_CURVE('CECE0_{c_idx}', #{ve0}, #{ve1}, #{cir_e}, .T.)")
        ec_e1 = add_ent(f"EDGE_CURVE('CECE1_{c_idx}', #{ve1}, #{ve0}, #{cir_e}, .T.)")

        vec_ax = add_ent(f"VECTOR('CVEC_{c_idx}', #{h_dir}, 1.0)")
        ln_g0 = add_ent(f"LINE('CLN0_{c_idx}', #{p_vs0}, #{vec_ax})")
        ln_g1 = add_ent(f"LINE('CLN1_{c_idx}', #{p_vs1}, #{vec_ax})")
        ec_g0 = add_ent(f"EDGE_CURVE('CECG0_{c_idx}', #{vs0}, #{ve0}, #{ln_g0}, .T.)")
        ec_g1 = add_ent(f"EDGE_CURVE('CECG1_{c_idx}', #{vs1}, #{ve1}, #{ln_g1}, .T.)")

        csurf = add_ent(f"CYLINDRICAL_SURFACE('CSURF_{c_idx}', #{ax_s}, {r:.4f})")

        # Attach planar end-cap normals for full circle edges so occ_bridge knows entry/exit plane orientations
        pln_s = add_ent(f"PLANE('CPLN_S_{c_idx}', #{ax_ns})")
        pln_e = add_ent(f"PLANE('CPLN_E_{c_idx}', #{ax_e})")
        oes_s0 = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_s0}, .F.)")
        oes_s1 = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_s1}, .F.)")
        oes_sf = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_s_full}, .F.)")
        el_cap_s = add_ent(f"EDGE_LOOP('CEL_S_{c_idx}', (#{oes_s0}, #{oes_s1}))")
        fob_cap_s = add_ent(f"FACE_OUTER_BOUND('CFOB_S_{c_idx}', #{el_cap_s}, .T.)")
        af_cap_s = add_ent(f"ADVANCED_FACE('CAF_S_{c_idx}', (#{fob_cap_s}), #{pln_s}, .T.)")

        oes_e0 = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_e0}, .T.)")
        oes_e1 = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_e1}, .T.)")
        oes_ef = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_e_full}, .T.)")
        el_cap_e = add_ent(f"EDGE_LOOP('CEL_E_{c_idx}', (#{oes_e0}, #{oes_e1}))")
        fob_cap_e = add_ent(f"FACE_OUTER_BOUND('CFOB_E_{c_idx}', #{el_cap_e}, .T.)")
        af_cap_e = add_ent(f"ADVANCED_FACE('CAF_E_{c_idx}', (#{fob_cap_e}), #{pln_e}, .T.)")

        sense_cyl = ".T." if is_ext else ".F."
        w0_a = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_s0}, .T.)")
        w0_b = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_g1}, .T.)")
        w0_c = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_e0}, .F.)")
        w0_d = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_g0}, .F.)")
        el_w0 = add_ent(f"EDGE_LOOP('CEL_W0_{c_idx}', (#{w0_a}, #{w0_b}, #{w0_c}, #{w0_d}))")
        fob_w0 = add_ent(f"FACE_OUTER_BOUND('CFOB_W0_{c_idx}', #{el_w0}, .T.)")
        af_w0 = add_ent(f"ADVANCED_FACE('CAF_W0_{c_idx}', (#{fob_w0}), #{csurf}, {sense_cyl})")

        w1_a = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_s1}, .T.)")
        w1_b = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_g0}, .T.)")
        w1_c = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_e1}, .F.)")
        w1_d = add_ent(f"ORIENTED_EDGE('', *, *, #{ec_g1}, .F.)")
        el_w1 = add_ent(f"EDGE_LOOP('CEL_W1_{c_idx}', (#{w1_a}, #{w1_b}, #{w1_c}, #{w1_d}))")
        fob_w1 = add_ent(f"FACE_OUTER_BOUND('CFOB_W1_{c_idx}', #{el_w1}, .T.)")
        af_w1 = add_ent(f"ADVANCED_FACE('CAF_W1_{c_idx}', (#{fob_w1}), #{csurf}, {sense_cyl})")

        if is_ext and (spec.get("as_solid") or spec.get("name")):
            # Emit a genuine watertight ISO-10303-21 MANIFOLD_SOLID_BREP for this cylindrical component
            cs_cyl = add_ent(f"CLOSED_SHELL('CS_CYL_{c_idx}', (#{af_cap_s}, #{af_cap_e}, #{af_w0}, #{af_w1}))")
            c_label = str(spec.get("name") or f"Cylinder_{c_idx + 1}")
            msb_c = add_ent(f"MANIFOLD_SOLID_BREP('{c_label}', #{cs_cyl})")
            brep_items.append(msb_c)
        elif is_ext and not boxes and not custom_planar_faces:
            cs_cyl = add_ent(f"CLOSED_SHELL('CS_CYL_{c_idx}', (#{af_cap_s}, #{af_cap_e}, #{af_w0}, #{af_w1}))")
            cyl_shells_for_brep.append(f"#{cs_cyl}")

    c_seq = 0
    for ext_c in external_cylinders:
        _emit_cylinder_or_circle(c_seq, ext_c, is_ext=True)
        c_seq += 1
    for int_h in holes:
        _emit_cylinder_or_circle(c_seq, int_h, is_ext=False)
        c_seq += 1

    for f_idx, fa in enumerate(fillet_arcs):
        cx, cy, cz = fa["center"]
        nx, ny, nz = fa.get("axis", (1.0, 0.0, 0.0))
        r = float(fa["radius"])
        p1 = fa.get("p1", (cx, cy + r, cz))
        p2 = fa.get("p2", (cx, cy, cz + r))
        f_dir = add_ent(f"DIRECTION('FD_{f_idx}', ({nx:.4f}, {ny:.4f}, {nz:.4f}))")
        ref_d = dir_x if abs(nx) < 0.9 else dir_y
        p_c = add_ent(f"CARTESIAN_POINT('FC_{f_idx}', ({cx:.4f}, {cy:.4f}, {cz:.4f}))")
        p_v1 = add_ent(f"CARTESIAN_POINT('FV1_{f_idx}', ({p1[0]:.4f}, {p1[1]:.4f}, {p1[2]:.4f}))")
        p_v2 = add_ent(f"CARTESIAN_POINT('FV2_{f_idx}', ({p2[0]:.4f}, {p2[1]:.4f}, {p2[2]:.4f}))")
        v_1 = add_ent(f"VERTEX_POINT('FVV1_{f_idx}', #{p_v1})")
        v_2 = add_ent(f"VERTEX_POINT('FVV2_{f_idx}', #{p_v2})")
        ax_f = add_ent(f"AXIS2_PLACEMENT_3D('FAX_{f_idx}', #{p_c}, #{f_dir}, #{ref_d})")
        cir_f = add_ent(f"CIRCLE('FILLET_ARC_{f_idx}', #{ax_f}, {r:.4f})")
        add_ent(f"EDGE_CURVE('FEC_{f_idx}', #{v_1}, #{v_2}, #{cir_f}, .T.)")

    if cyl_shells_for_brep and len(brep_items) == 1:
        solid_label = (box_names[0] if box_names else part_name)
        msb_cyl = add_ent(f"MANIFOLD_SOLID_BREP('{solid_label}', {', '.join(cyl_shells_for_brep)})")
        brep_items.append(msb_cyl)
    items_str = ", ".join(f"#{i}" for i in brep_items)
    absr = add_ent(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{drawing_no}', ({items_str}), #{geom_ctx})")
    add_ent(f"SHAPE_DEFINITION_REPRESENTATION(#{pds}, #{absr})")

    lines.extend(["ENDSEC;", "END-ISO-10303-21;"])
    out_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_p


def write_single_part_step_file(output_path: str | Path = "projects/samples/GB-101_法兰密封端盖.stp") -> Path:
    """
    1. Generate a Single-Part Flanged Bearing Cap (`GB-101_法兰密封端盖.stp`) with 1 central Φ36 bore and 4×Φ12 mounting holes.
    """
    boxes = [
        (0.0, 0.0, 0.0, 120.0, 120.0, 24.0),
    ]
    holes = [
        {"center": (60.0, 60.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 18.0, "depth": 24.0},
        {"center": (24.0, 24.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 24.0},
        {"center": (96.0, 24.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 24.0},
        {"center": (24.0, 96.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 24.0},
        {"center": (96.0, 96.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 24.0},
    ]
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="法兰密封端盖",
        drawing_no="GB-101",
        boxes=boxes,
        holes=holes,
        box_names=["法兰密封端盖"],
    )


def write_slender_eccentric_rail_step_file(
    output_path: str | Path = "projects/samples/GB-104_超狭长数控直线导轨滑座梁.stp",
) -> Path:
    """
    4. Generate an Ultra-Slender, Asymmetric Stepped Cantilever Guide Rail Single Part
    (`GB-104_超狭长数控直线导轨滑座梁.stp`, span 760 × 46 × 52 mm).
    """
    boxes = [
        (0.0, 10.0, 0.0, 760.0, 36.0, 22.0),
        (0.0, 0.0, 0.0, 95.0, 46.0, 52.0),
        (260.0, 4.0, 22.0, 345.0, 42.0, 44.0),
        (665.0, 6.0, 0.0, 760.0, 40.0, 38.0),
    ]
    holes = [
        {"center": (45.0, 23.0, 26.0), "axis": (0.0, 0.0, 1.0), "radius": 11.0, "depth": 52.0},
        {"center": (45.0, 23.0, 36.0), "axis": (0.0, 1.0, 0.0), "radius": 7.0, "depth": 46.0},
        {"center": (165.0, 23.0, 11.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0, "depth": 22.0},
        {"center": (215.0, 23.0, 11.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0, "depth": 22.0},
        {"center": (302.5, 23.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 9.0, "depth": 44.0},
        {"center": (302.5, 23.0, 33.0), "axis": (0.0, 1.0, 0.0), "radius": 6.0, "depth": 38.0},
        {"center": (395.0, 23.0, 11.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0, "depth": 22.0},
        {"center": (455.0, 23.0, 11.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0, "depth": 22.0},
        {"center": (515.0, 23.0, 11.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0, "depth": 22.0},
        {"center": (575.0, 23.0, 11.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0, "depth": 22.0},
        {"center": (625.0, 23.0, 11.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0, "depth": 22.0},
        {"center": (715.0, 23.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 38.0},
    ]
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="超狭长数控直线导轨滑座梁",
        drawing_no="GB-104",
        boxes=boxes,
        holes=holes,
        box_names=["数控直线导轨滑座梁"],
        single_solid=True,
    )


def write_high_pressure_valve_body_step_file(
    output_path: str | Path = "projects/samples/GB-105_高压化工三通法兰截止阀体.stp",
) -> Path:
    """
    5. Generate a Complex High-Pressure 3-Way Flanged Control Valve Body (`GB-105_高压化工三通法兰截止阀体.stp`, 280 × 180 × 210 mm).
    """
    boxes = [
        (40.0, 20.0, 0.0, 240.0, 160.0, 24.0),    # 底部安装座板
        (55.0, 30.0, 24.0, 225.0, 150.0, 145.0),  # 中央高压阀腔主体
        (85.0, 45.0, 145.0, 195.0, 135.0, 185.0), # 顶部阀盖颈部凸台
    ]
    external_cylinders = [
        {"p_start": (0.0, 90.0, 85.0), "p_end": (26.0, 90.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 68.0},
        {"p_start": (26.0, 90.0, 85.0), "p_end": (55.0, 90.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 48.0},
        {"p_start": (225.0, 90.0, 85.0), "p_end": (254.0, 90.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 48.0},
        {"p_start": (254.0, 90.0, 85.0), "p_end": (280.0, 90.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 68.0},
        {"p_start": (140.0, 90.0, 185.0), "p_end": (140.0, 90.0, 210.0), "axis": (0.0, 0.0, 1.0), "radius": 72.0},
    ]
    holes = [
        {"center": (140.0, 90.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 32.0, "depth": 280.0},
        {"center": (140.0, 90.0, 147.5), "axis": (0.0, 0.0, 1.0), "radius": 28.0, "depth": 125.0},
        {"center": (196.0, 90.0, 197.5), "axis": (0.0, 0.0, 1.0), "radius": 7.0, "depth": 25.0},
        {"center": (84.0, 90.0, 197.5), "axis": (0.0, 0.0, 1.0), "radius": 7.0, "depth": 25.0},
        {"center": (168.0, 138.5, 197.5), "axis": (0.0, 0.0, 1.0), "radius": 7.0, "depth": 25.0},
        {"center": (112.0, 138.5, 197.5), "axis": (0.0, 0.0, 1.0), "radius": 7.0, "depth": 25.0},
        {"center": (168.0, 41.5, 197.5), "axis": (0.0, 0.0, 1.0), "radius": 7.0, "depth": 25.0},
        {"center": (112.0, 41.5, 197.5), "axis": (0.0, 0.0, 1.0), "radius": 7.0, "depth": 25.0},
        {"center": (75.0, 45.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 24.0},
        {"center": (205.0, 45.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 24.0},
        {"center": (75.0, 135.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 24.0},
        {"center": (205.0, 135.0, 12.0), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 24.0},
        {"center": (140.0, 90.0, 85.0), "axis": (0.0, 1.0, 0.0), "radius": 8.0, "depth": 120.0},
        # 4xΦ14 bolt circle on Left Flange (X=0..26, Y=90±52, Z=85±52)
        {"center": (13.0, 142.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 26.0},
        {"center": (13.0, 38.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 26.0},
        {"center": (13.0, 90.0, 137.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 26.0},
        {"center": (13.0, 90.0, 33.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 26.0},
        # 4xΦ14 bolt circle on Right Flange (X=254..280, Y=90±52, Z=85±52)
        {"center": (267.0, 142.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 26.0},
        {"center": (267.0, 38.0, 85.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 26.0},
        {"center": (267.0, 90.0, 137.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 26.0},
        {"center": (267.0, 90.0, 33.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 26.0},
    ]
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="高压化工三通法兰截止阀体",
        drawing_no="GB-105",
        boxes=boxes,
        external_cylinders=external_cylinders,
        holes=holes,
        box_names=["高压化工三通法兰截止阀体"],
        single_solid=True,
    )


def write_multi_stage_gear_shaft_step_file(
    output_path: str | Path = "projects/samples/GB-106_五级重型圆柱齿轮传动轴.stp",
) -> Path:
    """
    6. Generate a Complex 5-Step Coaxial Transmission Gear Shaft (`GB-106_五级重型圆柱齿轮传动轴.stp`, 360 × 136 × 136 mm).
    """
    boxes: List[Tuple[float, float, float, float, float, float]] = []
    external_cylinders = [
        {"center": (0.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 23.0, "is_single_circle": True},
        {"p_start": (2.0, 0.0, 0.0), "p_end": (65.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 25.0},
        {"p_start": (65.0, 0.0, 0.0), "p_end": (135.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 34.0},
        {"p_start": (135.0, 0.0, 0.0), "p_end": (195.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 68.0},
        {"p_start": (195.0, 0.0, 0.0), "p_end": (285.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 42.0},
        {"p_start": (285.0, 0.0, 0.0), "p_end": (360.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 28.0},
    ]
    holes: List[Dict[str, Any]] = [
        {"p_start": (0.0, 0.0, 0.0), "p_end": (360.0, 0.0, 0.0), "center": (180.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 12.0},
    ]
    for ang_deg in (0.0, 60.0, 120.0, 180.0, 240.0, 300.0):
        rad = math.radians(ang_deg)
        hy = round(48.0 * math.cos(rad), 4)
        hz = round(48.0 * math.sin(rad), 4)
        holes.append({
            "p_start": (135.0, hy, hz),
            "p_end": (195.0, hy, hz),
            "center": (165.0, hy, hz),
            "axis": (1.0, 0.0, 0.0),
            "radius": 7.0,
        })
    holes.append({"center": (100.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 3.0, "depth": 68.0})
    holes.append({"center": (240.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 3.0, "depth": 84.0})

    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="五级重型圆柱齿轮传动轴",
        drawing_no="GB-106",
        boxes=boxes,
        external_cylinders=external_cylinders,
        holes=holes,
        box_names=["五级重型圆柱齿轮传动轴"],
        single_solid=True,
        cad_xy_front=True,
    )


def write_twin_lug_assembly_step_file(output_path: str | Path = "projects/samples/GB-201_双耳液压支座焊接总成.stp") -> Path:
    """
    7. Generate a 5-Solid Twin-Lug Hydraulic Bracket Assembly (`GB-201_双耳液压支座焊接总成.stp`) with 7 holes.
    """
    boxes = [
        (0.0, 0.0, 0.0, 180.0, 110.0, 20.0),
        (0.0, 0.0, 20.0, 30.0, 110.0, 120.0),
        (150.0, 0.0, 20.0, 180.0, 110.0, 120.0),
        (30.0, 42.0, 20.0, 150.0, 68.0, 65.0),
        (30.0, 94.0, 20.0, 150.0, 110.0, 95.0),
    ]
    names = ["底板", "左耳板", "右耳板", "加强横梁", "背部挡板"]
    holes = [
        {"center": (45.0, 25.0, 10.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 20.0},
        {"center": (135.0, 25.0, 10.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 20.0},
        {"center": (45.0, 85.0, 10.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 20.0},
        {"center": (135.0, 85.0, 10.0), "axis": (0.0, 0.0, 1.0), "radius": 8.0, "depth": 20.0},
        {"center": (15.0, 55.0, 82.0), "axis": (1.0, 0.0, 0.0), "radius": 16.0, "depth": 30.0},
        {"center": (165.0, 55.0, 82.0), "axis": (1.0, 0.0, 0.0), "radius": 16.0, "depth": 30.0},
        {"center": (90.0, 55.0, 42.5), "axis": (0.0, 1.0, 0.0), "radius": 9.0, "depth": 26.0},
    ]
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="双耳液压支座焊接总成",
        drawing_no="GB-201",
        boxes=boxes,
        holes=holes,
        box_names=names,
    )


def write_large_multi_sheet_roller_assembly_step_file(
    output_path: str | Path = "projects/samples/GB-202_大型辊道传动轴承座总成.stp",
) -> Path:
    """
    8. Generate a Large 8-Part Industrial Roller Table Bearing & Drive Bracket Assembly
    (`GB-202_大型辊道传动轴承座总成.stp`, 680 × 280 × 240 mm).
    """
    boxes = [
        (0.0, 0.0, 0.0, 680.0, 280.0, 32.0),
        (35.0, 30.0, 32.0, 115.0, 250.0, 240.0),
        (425.0, 30.0, 32.0, 505.0, 250.0, 240.0),
        (115.0, 90.0, 95.0, 425.0, 190.0, 195.0),
        (505.0, 55.0, 32.0, 645.0, 225.0, 185.0),
        (115.0, 30.0, 32.0, 425.0, 56.0, 115.0),
        (115.0, 224.0, 32.0, 425.0, 250.0, 115.0),
        (0.0, 75.0, 32.0, 35.0, 205.0, 175.0),
    ]
    names = [
        "辊道公用底架基板",
        "驱动侧重型轴承座",
        "从动侧重型轴承座",
        "中央主传动辊筒",
        "减速电机联接支座",
        "前侧抗扭箱型纵梁",
        "后侧抗扭箱型纵梁",
        "轴端止推端盖支架",
    ]
    holes = [
        {"center": (75.0, 50.0, 16.0), "axis": (0.0, 0.0, 1.0), "radius": 12.0, "depth": 32.0},
        {"center": (340.0, 50.0, 16.0), "axis": (0.0, 0.0, 1.0), "radius": 12.0, "depth": 32.0},
        {"center": (605.0, 50.0, 16.0), "axis": (0.0, 0.0, 1.0), "radius": 12.0, "depth": 32.0},
        {"center": (75.0, 230.0, 16.0), "axis": (0.0, 0.0, 1.0), "radius": 12.0, "depth": 32.0},
        {"center": (340.0, 230.0, 16.0), "axis": (0.0, 0.0, 1.0), "radius": 12.0, "depth": 32.0},
        {"center": (605.0, 230.0, 16.0), "axis": (0.0, 0.0, 1.0), "radius": 12.0, "depth": 32.0},
        {"center": (75.0, 140.0, 145.0), "axis": (1.0, 0.0, 0.0), "radius": 45.0, "depth": 80.0},
        {"center": (465.0, 140.0, 145.0), "axis": (1.0, 0.0, 0.0), "radius": 45.0, "depth": 80.0},
        {"center": (575.0, 140.0, 125.0), "axis": (1.0, 0.0, 0.0), "radius": 32.0, "depth": 140.0},
        {"center": (17.5, 140.0, 120.0), "axis": (1.0, 0.0, 0.0), "radius": 22.0, "depth": 35.0},
        {"center": (270.0, 43.0, 72.0), "axis": (0.0, 1.0, 0.0), "radius": 14.0, "depth": 26.0},
        {"center": (270.0, 237.0, 72.0), "axis": (0.0, 1.0, 0.0), "radius": 14.0, "depth": 26.0},
        {"center": (575.0, 100.0, 108.5), "axis": (0.0, 0.0, 1.0), "radius": 10.0, "depth": 153.0},
        {"center": (575.0, 180.0, 108.5), "axis": (0.0, 0.0, 1.0), "radius": 10.0, "depth": 153.0},
    ]
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="大型辊道传动轴承座总成",
        drawing_no="GB-202",
        boxes=boxes,
        holes=holes,
        box_names=names,
        single_solid=False,
    )


def write_complex_heavy_gearbox_assembly_step_file(
    output_path: str | Path = "projects/samples/GB-203_重型多级减速机箱体总成.stp",
) -> Path:
    """
    9. Generate an Ultra-Complex 10-Part Heavy Multi-Stage Gearbox Housing Assembly
    (`GB-203_重型多级减速机箱体总成.stp`, 480 × 260 × 245 mm).
    """
    boxes = [
        (0.0, 0.0, 0.0, 480.0, 260.0, 28.0),
        (25.0, 20.0, 28.0, 80.0, 240.0, 215.0),
        (195.0, 20.0, 28.0, 245.0, 240.0, 225.0),
        (395.0, 20.0, 28.0, 455.0, 240.0, 245.0),
        (80.0, 20.0, 28.0, 395.0, 44.0, 165.0),
        (80.0, 216.0, 28.0, 395.0, 240.0, 165.0),
        (80.0, 44.0, 165.0, 195.0, 216.0, 188.0),
        (245.0, 44.0, 165.0, 395.0, 216.0, 192.0),
        (115.0, 0.0, 28.0, 165.0, 20.0, 120.0),
        (455.0, 65.0, 75.0, 480.0, 195.0, 205.0),
    ]
    names = [
        "重型底座主板",
        "前级输入轴承座墙",
        "中级传动支撑隔板",
        "后级输出主轴承座",
        "前侧纵向箱体侧板",
        "后侧纵向箱体侧板",
        "一级传动顶部法兰盖座",
        "二级传动顶部检修盖板",
        "前侧外置油标凸台座",
        "尾部重型联接端法兰",
    ]
    holes = [
        {"center": (55.0, 45.0, 14.0), "axis": (0.0, 0.0, 1.0), "radius": 10.0, "depth": 28.0},
        {"center": (240.0, 45.0, 14.0), "axis": (0.0, 0.0, 1.0), "radius": 10.0, "depth": 28.0},
        {"center": (425.0, 45.0, 14.0), "axis": (0.0, 0.0, 1.0), "radius": 10.0, "depth": 28.0},
        {"center": (55.0, 215.0, 14.0), "axis": (0.0, 0.0, 1.0), "radius": 10.0, "depth": 28.0},
        {"center": (240.0, 215.0, 14.0), "axis": (0.0, 0.0, 1.0), "radius": 10.0, "depth": 28.0},
        {"center": (425.0, 215.0, 14.0), "axis": (0.0, 0.0, 1.0), "radius": 10.0, "depth": 28.0},
        {"center": (52.5, 130.0, 125.0), "axis": (1.0, 0.0, 0.0), "radius": 18.0, "depth": 55.0},
        {"center": (220.0, 130.0, 135.0), "axis": (1.0, 0.0, 0.0), "radius": 24.0, "depth": 50.0},
        {"center": (425.0, 130.0, 140.0), "axis": (1.0, 0.0, 0.0), "radius": 32.0, "depth": 60.0},
        {"center": (137.5, 130.0, 176.5), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 23.0},
        {"center": (320.0, 130.0, 178.5), "axis": (0.0, 0.0, 1.0), "radius": 22.0, "depth": 27.0},
        {"center": (140.0, 10.0, 75.0), "axis": (0.0, 1.0, 0.0), "radius": 8.0, "depth": 20.0},
        {"center": (310.0, 32.0, 95.0), "axis": (0.0, 1.0, 0.0), "radius": 12.0, "depth": 24.0},
        {"center": (310.0, 228.0, 95.0), "axis": (0.0, 1.0, 0.0), "radius": 12.0, "depth": 24.0},
        {"center": (467.5, 95.0, 140.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 25.0},
        {"center": (467.5, 165.0, 140.0), "axis": (1.0, 0.0, 0.0), "radius": 7.0, "depth": 25.0},
    ]
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="重型多级减速机箱体总成",
        drawing_no="GB-203",
        boxes=boxes,
        holes=holes,
        box_names=names,
        single_solid=False,
    )


def write_multistage_pump_station_assembly_step_file(
    output_path: str | Path = "projects/samples/GB-204_多级离心泵组与底座总成.stp",
) -> Path:
    """
    10. Generate a Flagship 12-Part Multi-Stage Centrifugal Pump Skid & Manifold Assembly
    (`GB-204_多级离心泵组与底座总成.stp`, 820 × 340 × 290 mm) with 12 named solids and 18 multi-axis bores.
    """
    boxes = [
        (0.0, 0.0, 0.0, 820.0, 340.0, 34.0),
        (45.0, 65.0, 34.0, 125.0, 275.0, 260.0),
        (125.0, 80.0, 58.0, 335.0, 260.0, 242.0),
        (335.0, 65.0, 34.0, 415.0, 275.0, 275.0),
        (415.0, 95.0, 34.0, 485.0, 245.0, 225.0),
        (485.0, 110.0, 85.0, 565.0, 230.0, 215.0),
        (565.0, 55.0, 34.0, 785.0, 285.0, 96.0),
        (580.0, 75.0, 96.0, 775.0, 265.0, 290.0),
        (0.0, 105.0, 95.0, 45.0, 235.0, 225.0),
        (345.0, 105.0, 275.0, 405.0, 235.0, 290.0),
        (125.0, 35.0, 34.0, 415.0, 65.0, 118.0),
        (125.0, 275.0, 34.0, 415.0, 305.0, 118.0),
    ]
    names = [
        "泵组公用重型底座基板",
        "前级低压进水蜗壳座",
        "多级增压叶轮导叶腔体",
        "后级高压出水蜗壳座",
        "中央主轴推力轴承支架",
        "联轴器安全防护罩座",
        "高压驱动电机安装台架",
        "防爆驱动电机主壳体",
        "轴向进水法兰接管座",
        "顶部高压出水法兰盖座",
        "前侧抗震纵向加强筋梁",
        "后侧抗震纵向加强筋梁",
    ]
    holes = [
        {"center": (65.0, 45.0, 17.0), "axis": (0.0, 0.0, 1.0), "radius": 13.0, "depth": 34.0},
        {"center": (280.0, 45.0, 17.0), "axis": (0.0, 0.0, 1.0), "radius": 13.0, "depth": 34.0},
        {"center": (520.0, 45.0, 17.0), "axis": (0.0, 0.0, 1.0), "radius": 13.0, "depth": 34.0},
        {"center": (755.0, 45.0, 17.0), "axis": (0.0, 0.0, 1.0), "radius": 13.0, "depth": 34.0},
        {"center": (65.0, 295.0, 17.0), "axis": (0.0, 0.0, 1.0), "radius": 13.0, "depth": 34.0},
        {"center": (280.0, 295.0, 17.0), "axis": (0.0, 0.0, 1.0), "radius": 13.0, "depth": 34.0},
        {"center": (520.0, 295.0, 17.0), "axis": (0.0, 0.0, 1.0), "radius": 13.0, "depth": 34.0},
        {"center": (755.0, 295.0, 17.0), "axis": (0.0, 0.0, 1.0), "radius": 13.0, "depth": 34.0},
        {"center": (22.5, 170.0, 160.0), "axis": (1.0, 0.0, 0.0), "radius": 42.0, "depth": 45.0},
        {"center": (85.0, 170.0, 160.0), "axis": (1.0, 0.0, 0.0), "radius": 52.0, "depth": 80.0},
        {"center": (375.0, 170.0, 160.0), "axis": (1.0, 0.0, 0.0), "radius": 48.0, "depth": 80.0},
        {"center": (450.0, 170.0, 160.0), "axis": (1.0, 0.0, 0.0), "radius": 34.0, "depth": 70.0},
        {"center": (677.5, 170.0, 193.0), "axis": (1.0, 0.0, 0.0), "radius": 55.0, "depth": 195.0},
        {"center": (375.0, 170.0, 282.5), "axis": (0.0, 0.0, 1.0), "radius": 34.0, "depth": 15.0},
        {"center": (230.0, 50.0, 76.0), "axis": (0.0, 1.0, 0.0), "radius": 14.0, "depth": 30.0},
        {"center": (230.0, 290.0, 76.0), "axis": (0.0, 1.0, 0.0), "radius": 14.0, "depth": 30.0},
        {"center": (675.0, 115.0, 65.0), "axis": (0.0, 0.0, 1.0), "radius": 11.0, "depth": 62.0},
        {"center": (675.0, 225.0, 65.0), "axis": (0.0, 0.0, 1.0), "radius": 11.0, "depth": 62.0},
    ]
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="多级离心泵组与底座总成",
        drawing_no="GB-204",
        boxes=boxes,
        holes=holes,
        box_names=names,
        single_solid=False,
    )




def _make_pcd_holes(
    cx: float,
    cy: float,
    cz: float,
    axis: Tuple[float, float, float],
    pcd_radius: float,
    hole_radius: float,
    count: int,
    depth: float,
    start_deg: float = 0.0,
) -> List[Dict[str, Any]]:
    """Generate a circular bolt-hole array (PCD) perpendicular to X, Y, or Z axis."""
    out: List[Dict[str, Any]] = []
    ax_x, ax_y, ax_z = axis
    for k in range(count):
        ang = math.radians(start_deg + k * (360.0 / max(1, count)))
        ca, sa = math.cos(ang), math.sin(ang)
        if abs(ax_z) > 0.9:
            pt = (round(cx + pcd_radius * ca, 3), round(cy + pcd_radius * sa, 3), cz)
        elif abs(ax_x) > 0.9:
            pt = (cx, round(cy + pcd_radius * ca, 3), round(cz + pcd_radius * sa, 3))
        else:
            pt = (round(cx + pcd_radius * ca, 3), cy, round(cz + pcd_radius * sa, 3))
        out.append({"center": pt, "axis": axis, "radius": hole_radius, "depth": depth})
    return out


def write_cnc_gantry_machine_frame_step_file(
    output_path: str | Path = "projects/samples/GB-301_龙门式五轴数控加工中心机架总成.stp",
) -> Path:
    """
    11. 14-Part 5-Axis CNC Gantry Machining Center Frame Assembly
    (`GB-301_龙门式五轴数控加工中心机架总成.stp`, 1200 × 680 × 760 mm)
    featuring a circular rotary worktable (Ø340 + 8-bolt PCD), cylindrical 5-axis electro-spindle
    barrel & nose taper, twin cylindrical hydraulic balance cylinders, and heavy gantry frame.
    """
    boxes = [
        (0.0, 0.0, 0.0, 1200.0, 680.0, 65.0),         # 1. 重型铸铁床身底座
        (210.0, 110.0, 65.0, 990.0, 570.0, 115.0),    # 2. Y向精密工作台滑座
        (60.0, 140.0, 65.0, 210.0, 540.0, 560.0),     # 3. 左侧门式重型立柱
        (990.0, 140.0, 65.0, 1140.0, 540.0, 560.0),   # 4. 右侧门式重型立柱
        (45.0, 130.0, 560.0, 1155.0, 520.0, 685.0),   # 5. 顶置高刚性箱式横梁
        (430.0, 115.0, 525.0, 770.0, 345.0, 720.0),   # 6. X向横向移动滑鞍
        (515.0, 70.0, 385.0, 685.0, 255.0, 755.0),    # 7. Z向主轴滑枕箱体
        (210.0, 165.0, 65.0, 265.0, 215.0, 250.0),    # 8. 左侧前加强斜肋板
        (210.0, 465.0, 65.0, 265.0, 515.0, 250.0),    # 9. 左侧后加强斜肋板
        (935.0, 165.0, 65.0, 990.0, 215.0, 250.0),    # 10. 右侧前加强斜肋板
        (935.0, 465.0, 65.0, 990.0, 515.0, 250.0),    # 11. 右侧后加强斜肋板
        (215.0, 290.0, 685.0, 355.0, 410.0, 735.0),   # 12. 横梁伺服驱动底座
        (845.0, 290.0, 685.0, 985.0, 410.0, 735.0),   # 13. 平衡缸顶置安装座
        (470.0, 240.0, 115.0, 730.0, 440.0, 140.0),   # 14. 摇篮转台支承基座
    ]
    names = [
        "重型铸铁床身底座",
        "Y向精密工作台滑座",
        "左侧门式重型立柱",
        "右侧门式重型立柱",
        "顶置高刚性箱式横梁",
        "X向横向移动滑鞍",
        "Z向主轴滑枕箱体",
        "左侧前加强肋板",
        "左侧后加强肋板",
        "右侧前加强肋板",
        "右侧后加强肋板",
        "横梁伺服驱动底座",
        "平衡缸顶置安装座",
        "五轴转台支承基座",
    ]
    external_cylinders = [
        # Circular C-axis rotary worktable (Ø340) + center chuck boss (Ø140)
        {"center": (600.0, 340.0, 165.0), "axis": (0.0, 0.0, 1.0), "radius": 170.0, "depth": 50.0},
        {"center": (600.0, 340.0, 202.0), "axis": (0.0, 0.0, 1.0), "radius": 70.0, "depth": 24.0},
        # Cylindrical 5-axis electro-spindle housing (Ø136) + spindle nose collar (Ø82)
        {"center": (600.0, 162.5, 325.0), "axis": (0.0, 0.0, 1.0), "radius": 68.0, "depth": 120.0},
        {"center": (600.0, 162.5, 240.0), "axis": (0.0, 0.0, 1.0), "radius": 41.0, "depth": 50.0},
        # Twin vertical cylindrical hydraulic balance cylinders & servo motor barrel on top of crossbeam
        {"center": (285.0, 350.0, 770.0), "axis": (0.0, 0.0, 1.0), "radius": 48.0, "depth": 70.0},
        {"center": (915.0, 350.0, 770.0), "axis": (0.0, 0.0, 1.0), "radius": 48.0, "depth": 70.0},
        # Side column rotary cable-reel hubs
        {"center": (45.0, 340.0, 320.0), "axis": (1.0, 0.0, 0.0), "radius": 58.0, "depth": 30.0},
        {"center": (1155.0, 340.0, 320.0), "axis": (1.0, 0.0, 0.0), "radius": 58.0, "depth": 30.0},
    ]
    holes = [
        {"center": (80.0, 70.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 18.0, "depth": 65.0},
        {"center": (600.0, 70.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 18.0, "depth": 65.0},
        {"center": (1120.0, 70.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 18.0, "depth": 65.0},
        {"center": (80.0, 610.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 18.0, "depth": 65.0},
        {"center": (600.0, 610.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 18.0, "depth": 65.0},
        {"center": (1120.0, 610.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 18.0, "depth": 65.0},
        {"center": (600.0, 162.5, 240.0), "axis": (0.0, 0.0, 1.0), "radius": 22.0, "depth": 50.0},
        {"center": (600.0, 340.0, 165.0), "axis": (0.0, 0.0, 1.0), "radius": 32.0, "depth": 50.0},
        {"center": (135.0, 340.0, 320.0), "axis": (1.0, 0.0, 0.0), "radius": 28.0, "depth": 180.0},
        {"center": (1065.0, 340.0, 320.0), "axis": (1.0, 0.0, 0.0), "radius": 28.0, "depth": 180.0},
    ] + _make_pcd_holes(600.0, 340.0, 165.0, (0.0, 0.0, 1.0), 132.0, 10.0, 8, 50.0, start_deg=22.5)
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="龙门式五轴数控加工中心机架总成",
        drawing_no="GB-301",
        boxes=boxes,
        holes=holes,
        external_cylinders=external_cylinders,
        box_names=names,
        single_solid=False,
    )


def write_shell_tube_heat_exchanger_step_file(
    output_path: str | Path = "projects/samples/GB-302_列管式高压换热器与鞍式支座总成.stp",
) -> Path:
    """
    12. 12-Part Shell-and-Tube High-Pressure Heat Exchanger & Saddle Support Assembly
    (`GB-302_列管式高压换热器与鞍式支座总成.stp`, 1100 × 420 × 475 mm)
    featuring a true cylindrical horizontal pressure vessel shell (Ø260), coaxial heavy tube-sheet
    flanges (Ø350) with 8-bolt PCD arrays, domed bonnets, and vertical flanged inlet/outlet nozzles.
    """
    boxes = [
        (170.0, 30.0, 0.0, 310.0, 390.0, 30.0),       # 1. 左侧鞍式支座底板
        (790.0, 30.0, 0.0, 930.0, 390.0, 30.0),       # 2. 右侧鞍式支座底板
        (195.0, 75.0, 30.0, 285.0, 345.0, 130.0),     # 3. 左侧鞍式支座主腹板
        (815.0, 75.0, 30.0, 905.0, 345.0, 130.0),     # 4. 右侧鞍式支座主腹板
        (175.0, 185.0, 30.0, 195.0, 235.0, 118.0),    # 5. 左支座外侧加强筋
        (285.0, 185.0, 30.0, 305.0, 235.0, 118.0),    # 6. 左支座内侧加强筋
        (795.0, 185.0, 30.0, 815.0, 235.0, 118.0),    # 7. 右支座内侧加强筋
        (905.0, 185.0, 30.0, 925.0, 235.0, 118.0),    # 8. 右支座外侧加强筋
        (170.0, 60.0, 120.0, 310.0, 360.0, 145.0),    # 9. 左鞍座弧形托垫板
        (790.0, 60.0, 120.0, 930.0, 360.0, 145.0),    # 10. 右鞍座弧形托垫板
        (480.0, 175.0, 355.0, 620.0, 245.0, 385.0),   # 11. 顶部双耳起吊支架座
        (495.0, 165.0, 30.0, 605.0, 255.0, 72.0),     # 12. 底部排污支脚框架
    ]
    names = [
        "左侧鞍式支座底板",
        "右侧鞍式支座底板",
        "左侧鞍式支座主腹板",
        "右侧鞍式支座主腹板",
        "左支座外侧加强筋",
        "左支座内侧加强筋",
        "右支座内侧加强筋",
        "右支座外侧加强筋",
        "左鞍座弧形托垫板",
        "右鞍座弧形托垫板",
        "顶部双耳起吊支架座",
        "底部排污支脚框架",
    ]
    external_cylinders = [
        # Main horizontal pressure vessel cylindrical shell (Ø260 x 800)
        {"center": (550.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 130.0, "depth": 800.0},
        # Left & Right heavy tube-sheet sealing flanges (Ø348 x 44)
        {"center": (128.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 174.0, "depth": 44.0},
        {"center": (972.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 174.0, "depth": 44.0},
        # Left & Right distribution bonnets / end heads (Ø240 x 82) + end boss (Ø130)
        {"center": (65.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 120.0, "depth": 82.0},
        {"center": (1035.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 120.0, "depth": 82.0},
        {"center": (12.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 65.0, "depth": 24.0},
        {"center": (1088.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 65.0, "depth": 24.0},
        # Top-Left shell-side inlet nozzle (Ø104) + top flange (Ø172)
        {"center": (315.0, 210.0, 405.0), "axis": (0.0, 0.0, 1.0), "radius": 52.0, "depth": 90.0},
        {"center": (315.0, 210.0, 460.0), "axis": (0.0, 0.0, 1.0), "radius": 86.0, "depth": 26.0},
        # Top-Right safety-valve nozzle (Ø92) + top flange (Ø156)
        {"center": (785.0, 210.0, 405.0), "axis": (0.0, 0.0, 1.0), "radius": 46.0, "depth": 90.0},
        {"center": (785.0, 210.0, 460.0), "axis": (0.0, 0.0, 1.0), "radius": 78.0, "depth": 26.0},
        # Bottom shell-side outlet nozzle (Ø104) + bottom flange (Ø164)
        {"center": (550.0, 210.0, 95.0), "axis": (0.0, 0.0, 1.0), "radius": 52.0, "depth": 60.0},
        {"center": (550.0, 210.0, 58.0), "axis": (0.0, 0.0, 1.0), "radius": 82.0, "depth": 22.0},
    ]
    holes = (
        [
            {"center": (210.0, 75.0, 15.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 30.0},
            {"center": (210.0, 345.0, 15.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 30.0},
            {"center": (890.0, 75.0, 15.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 30.0},
            {"center": (890.0, 345.0, 15.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 30.0},
            {"center": (315.0, 210.0, 420.0), "axis": (0.0, 0.0, 1.0), "radius": 34.0, "depth": 110.0},
            {"center": (785.0, 210.0, 420.0), "axis": (0.0, 0.0, 1.0), "radius": 28.0, "depth": 110.0},
            {"center": (550.0, 210.0, 82.0), "axis": (0.0, 0.0, 1.0), "radius": 34.0, "depth": 80.0},
            {"center": (12.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 38.0, "depth": 40.0},
            {"center": (1088.0, 210.0, 245.0), "axis": (1.0, 0.0, 0.0), "radius": 38.0, "depth": 40.0},
        ]
        + _make_pcd_holes(128.0, 210.0, 245.0, (1.0, 0.0, 0.0), 152.0, 10.0, 8, 44.0, start_deg=22.5)
        + _make_pcd_holes(972.0, 210.0, 245.0, (1.0, 0.0, 0.0), 152.0, 10.0, 8, 44.0, start_deg=22.5)
        + _make_pcd_holes(315.0, 210.0, 460.0, (0.0, 0.0, 1.0), 68.0, 8.0, 4, 26.0, start_deg=45.0)
        + _make_pcd_holes(785.0, 210.0, 460.0, (0.0, 0.0, 1.0), 62.0, 7.0, 4, 26.0, start_deg=45.0)
    )
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="列管式高压换热器与鞍式支座总成",
        drawing_no="GB-302",
        boxes=boxes,
        holes=holes,
        external_cylinders=external_cylinders,
        box_names=names,
        single_solid=False,
    )


def write_hydraulic_power_pack_step_file(
    output_path: str | Path = "projects/samples/GB-303_液压动力站与集成阀块泵组总成.stp",
) -> Path:
    """
    13. 16-Part Industrial Hydraulic Power Pack & Manifold Station Assembly
    (`GB-303_液压动力站与集成阀块泵组总成.stp`, 960 × 560 × 635 mm)
    featuring cylindrical vertical motor-pump barrels on flanged bell housings, twin cylindrical
    high-pressure oil filters, cylindrical bladder accumulator vessel, and fan-shroud oil cooler.
    """
    boxes = [
        (0.0, 0.0, 0.0, 960.0, 560.0, 40.0),          # 1. 槽钢焊接重型底座框架
        (30.0, 35.0, 40.0, 930.0, 525.0, 310.0),      # 2. 密闭焊接液压主油箱
        (20.0, 25.0, 310.0, 940.0, 535.0, 336.0),     # 3. 顶部加强型油箱盖板
        (75.0, 105.0, 336.0, 285.0, 315.0, 360.0),    # 4. 主泵组安装法兰底板
        (325.0, 115.0, 336.0, 505.0, 295.0, 358.0),   # 5. 循环泵安装法兰底板
        (555.0, 95.0, 336.0, 755.0, 295.0, 495.0),    # 6. 高压集成液压阀块体
        (578.0, 120.0, 495.0, 652.0, 200.0, 558.0),   # 7. 电液比例换向阀组A
        (668.0, 120.0, 495.0, 740.0, 200.0, 558.0),   # 8. 电磁溢流卸荷阀组B
        (790.0, 90.0, 336.0, 915.0, 465.0, 540.0),    # 9. 风冷板翅式油冷却器
        (75.0, 365.0, 336.0, 205.0, 495.0, 360.0),    # 10. 高压滤油器安装座板
        (240.0, 375.0, 336.0, 345.0, 480.0, 356.0),   # 11. 空气滤清加油口座板
        (385.0, 370.0, 336.0, 515.0, 490.0, 358.0),   # 12. 回油精过滤器安装座
        (570.0, 350.0, 336.0, 730.0, 490.0, 366.0),   # 13. 高压蓄能器固定支架座
        (30.0, 0.0, 110.0, 155.0, 35.0, 260.0),       # 14. 侧装液位温度计控制盒
        (405.0, 0.0, 95.0, 555.0, 35.0, 255.0),       # 15. 前置人孔清洗检修盖板
        (780.0, 0.0, 115.0, 900.0, 35.0, 245.0),      # 16. 压力表集成监控面板箱
    ]
    names = [
        "槽钢焊接重型底座框架",
        "密闭焊接液压主油箱",
        "顶部加强型油箱盖板",
        "主泵组安装法兰底板",
        "循环泵安装法兰底板",
        "高压集成液压阀块体",
        "电液比例换向阀组A",
        "电磁溢流卸荷阀组B",
        "风冷板翅式油冷却器",
        "高压滤油器安装座板",
        "空气滤清加油口座板",
        "回油精过滤器安装座",
        "高压蓄能器固定支架座",
        "侧装液位温度计控制盒",
        "前置人孔清洗检修盖板",
        "压力表集成监控面板箱",
    ]
    external_cylinders = [
        # Main vertical electric motor (Ø184) + bell housing (Ø204) + top fan cowl (Ø160)
        {"center": (180.0, 210.0, 392.0), "axis": (0.0, 0.0, 1.0), "radius": 96.0, "depth": 64.0},
        {"center": (180.0, 210.0, 512.0), "axis": (0.0, 0.0, 1.0), "radius": 88.0, "depth": 176.0},
        {"center": (180.0, 210.0, 616.0), "axis": (0.0, 0.0, 1.0), "radius": 76.0, "depth": 34.0},
        # Auxiliary circulation pump motor (Ø148) + bell housing (Ø164)
        {"center": (415.0, 205.0, 386.0), "axis": (0.0, 0.0, 1.0), "radius": 78.0, "depth": 56.0},
        {"center": (415.0, 205.0, 492.0), "axis": (0.0, 0.0, 1.0), "radius": 70.0, "depth": 156.0},
        # High-pressure cylindrical filter canister (Ø104)
        {"center": (140.0, 430.0, 428.0), "axis": (0.0, 0.0, 1.0), "radius": 52.0, "depth": 136.0},
        # Breather filler cap (Ø78)
        {"center": (292.5, 427.5, 402.0), "axis": (0.0, 0.0, 1.0), "radius": 39.0, "depth": 92.0},
        # Return fine oil filter cylinder (Ø106)
        {"center": (450.0, 430.0, 424.0), "axis": (0.0, 0.0, 1.0), "radius": 53.0, "depth": 132.0},
        # Bladder accumulator pressure bottle (Ø132 x 230) + top valve cap (Ø48)
        {"center": (650.0, 420.0, 480.0), "axis": (0.0, 0.0, 1.0), "radius": 66.0, "depth": 228.0},
        {"center": (650.0, 420.0, 608.0), "axis": (0.0, 0.0, 1.0), "radius": 24.0, "depth": 28.0},
        # Circular cooling fan shroud on side of oil cooler
        {"center": (927.0, 277.5, 438.0), "axis": (1.0, 0.0, 0.0), "radius": 84.0, "depth": 24.0},
    ]
    holes = (
        [
            {"center": (55.0, 55.0, 20.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 40.0},
            {"center": (480.0, 55.0, 20.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 40.0},
            {"center": (905.0, 55.0, 20.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 40.0},
            {"center": (55.0, 505.0, 20.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 40.0},
            {"center": (480.0, 505.0, 20.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 40.0},
            {"center": (905.0, 505.0, 20.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 40.0},
            {"center": (655.0, 195.0, 418.0), "axis": (0.0, 1.0, 0.0), "radius": 18.0, "depth": 200.0},
            {"center": (927.0, 277.5, 438.0), "axis": (1.0, 0.0, 0.0), "radius": 58.0, "depth": 24.0},
            {"center": (480.0, 17.5, 175.0), "axis": (0.0, 1.0, 0.0), "radius": 42.0, "depth": 35.0},
        ]
        + _make_pcd_holes(180.0, 210.0, 348.0, (0.0, 0.0, 1.0), 118.0, 8.0, 4, 24.0, start_deg=45.0)
        + _make_pcd_holes(415.0, 205.0, 347.0, (0.0, 0.0, 1.0), 96.0, 7.0, 4, 22.0, start_deg=45.0)
    )
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="液压动力站与集成阀块泵组总成",
        drawing_no="GB-303",
        boxes=boxes,
        holes=holes,
        external_cylinders=external_cylinders,
        box_names=names,
        single_solid=False,
    )


def write_robot_welding_positioner_step_file(
    output_path: str | Path = "projects/samples/GB-304_双工位工业机器人焊接变位机总成.stp",
) -> Path:
    """
    14. 13-Part Dual-Station Industrial Robot Welding Positioner Assembly
    (`GB-304_双工位工业机器人焊接变位机总成.stp`, 1360 × 460 × 445 mm)
    featuring a central circular slewing ring turret (Ø340 + 8-bolt PCD), twin rotary chuck
    faceplates (Ø210 + 6-bolt PCD), and cylindrical RV reducer drive barrels on both stations.
    """
    boxes = [
        (0.0, 0.0, 0.0, 1360.0, 460.0, 44.0),         # 1. 重型双工位焊接底架
        (575.0, 90.0, 44.0, 785.0, 370.0, 250.0),     # 2. 中央回转分度塔主座
        (65.0, 95.0, 44.0, 175.0, 365.0, 350.0),      # 3. A工位左端伺服头架箱
        (425.0, 120.0, 44.0, 510.0, 340.0, 340.0),    # 4. A工位右端从动尾架座
        (210.0, 145.0, 185.0, 405.0, 315.0, 255.0),   # 5. A工位翻转夹具横梁台
        (850.0, 120.0, 44.0, 935.0, 340.0, 340.0),    # 6. B工位左端从动尾架座
        (1185.0, 95.0, 44.0, 1295.0, 365.0, 350.0),   # 7. B工位右端伺服头架箱
        (955.0, 145.0, 185.0, 1150.0, 315.0, 255.0),  # 8. B工位翻转夹具横梁台
        (615.0, 140.0, 305.0, 745.0, 320.0, 445.0),   # 9. 中心防弧光隔离挡板架
        (615.0, 0.0, 44.0, 745.0, 90.0, 195.0),       # 10. 前置电气接线控制箱
        (175.0, 120.0, 44.0, 425.0, 155.0, 95.0),     # 11. A工位底部导轨加强梁
        (935.0, 120.0, 44.0, 1185.0, 155.0, 95.0),    # 12. B工位底部导轨加强梁
        (575.0, 370.0, 44.0, 785.0, 430.0, 165.0),    # 13. 后置集电环滑环维护箱
    ]
    names = [
        "重型双工位焊接底架",
        "中央回转分度塔主座",
        "A工位左端伺服头架箱",
        "A工位右端从动尾架座",
        "A工位翻转夹具横梁台",
        "B工位左端从动尾架座",
        "B工位右端伺服头架箱",
        "B工位翻转夹具横梁台",
        "中心防弧光隔离挡板架",
        "前置电气接线控制箱",
        "A工位底部导轨加强梁",
        "B工位底部导轨加强梁",
        "后置集电环滑环维护箱",
    ]
    external_cylinders = [
        # Central slewing ring rotary disc (Ø340 x 55)
        {"center": (680.0, 230.0, 277.5), "axis": (0.0, 0.0, 1.0), "radius": 170.0, "depth": 55.0},
        # Station A & B RV reducer drive barrels (Ø148 x 65) + servo motor caps (Ø96)
        {"center": (32.5, 230.0, 220.0), "axis": (1.0, 0.0, 0.0), "radius": 74.0, "depth": 65.0},
        {"center": (1327.5, 230.0, 220.0), "axis": (1.0, 0.0, 0.0), "radius": 74.0, "depth": 65.0},
        # Station A & B rotary chuck faceplates (Ø204 x 35)
        {"center": (192.5, 230.0, 220.0), "axis": (1.0, 0.0, 0.0), "radius": 102.0, "depth": 35.0},
        {"center": (1167.5, 230.0, 220.0), "axis": (1.0, 0.0, 0.0), "radius": 102.0, "depth": 35.0},
        # Tailstock spindle hubs (Ø110 x 20)
        {"center": (415.0, 230.0, 220.0), "axis": (1.0, 0.0, 0.0), "radius": 55.0, "depth": 20.0},
        {"center": (945.0, 230.0, 220.0), "axis": (1.0, 0.0, 0.0), "radius": 55.0, "depth": 20.0},
    ]
    holes = (
        [
            {"center": (65.0, 55.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 15.0, "depth": 44.0},
            {"center": (460.0, 55.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 15.0, "depth": 44.0},
            {"center": (900.0, 55.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 15.0, "depth": 44.0},
            {"center": (1295.0, 55.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 15.0, "depth": 44.0},
            {"center": (65.0, 405.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 15.0, "depth": 44.0},
            {"center": (460.0, 405.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 15.0, "depth": 44.0},
            {"center": (900.0, 405.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 15.0, "depth": 44.0},
            {"center": (1295.0, 405.0, 22.0), "axis": (0.0, 0.0, 1.0), "radius": 15.0, "depth": 44.0},
            {"center": (192.5, 230.0, 220.0), "axis": (1.0, 0.0, 0.0), "radius": 34.0, "depth": 180.0},
            {"center": (1167.5, 230.0, 220.0), "axis": (1.0, 0.0, 0.0), "radius": 34.0, "depth": 180.0},
            {"center": (680.0, 230.0, 277.5), "axis": (0.0, 0.0, 1.0), "radius": 48.0, "depth": 55.0},
        ]
        + _make_pcd_holes(680.0, 230.0, 277.5, (0.0, 0.0, 1.0), 138.0, 10.0, 8, 55.0, start_deg=22.5)
        + _make_pcd_holes(192.5, 230.0, 220.0, (1.0, 0.0, 0.0), 78.0, 8.0, 6, 35.0)
        + _make_pcd_holes(1167.5, 230.0, 220.0, (1.0, 0.0, 0.0), 78.0, 8.0, 6, 35.0)
    )
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="双工位工业机器人焊接变位机总成",
        drawing_no="GB-304",
        boxes=boxes,
        holes=holes,
        external_cylinders=external_cylinders,
        box_names=names,
        single_solid=False,
    )


def write_planetary_gearbox_brake_drive_step_file(
    output_path: str | Path = "projects/samples/GB-305_重型行星齿轮箱与盘式制动驱动总成.stp",
) -> Path:
    """
    15. 15-Part Heavy-Duty Planetary Gearbox & Disc Brake Drive Assembly
    (`GB-305_重型行星齿轮箱与盘式制动驱动总成.stp`, 980 × 480 × 445 mm)
    featuring true coaxial cylindrical drive motor barrel (Ø256), coupling guard (Ø188),
    large brake disc (Ø310) with caliper, 2-stage stepped planetary gearbox cylindrical drums
    (Ø316 & Ø360) with 8-bolt PCD end flange, and stepped splined output shaft (Ø132 -> Ø86).
    """
    boxes = [
        (0.0, 0.0, 0.0, 980.0, 480.0, 38.0),          # 1. 重型驱动底座平台
        (55.0, 105.0, 38.0, 235.0, 375.0, 118.0),     # 2. 高压主电机底部鞍座
        (55.0, 40.0, 38.0, 235.0, 105.0, 105.0),      # 3. 电机前侧支撑地脚肋
        (55.0, 375.0, 38.0, 235.0, 440.0, 105.0),     # 4. 电机后侧支撑地脚肋
        (105.0, 175.0, 352.0, 195.0, 305.0, 405.0),   # 5. 电机顶部防爆接线盒
        (340.0, 105.0, 38.0, 435.0, 375.0, 128.0),    # 6. 制动器底座支承架
        (355.0, 175.0, 365.0, 420.0, 305.0, 442.0),   # 7. 液压常闭盘式制动钳
        (455.0, 85.0, 38.0, 615.0, 395.0, 145.0),     # 8. 一级行星箱底部机脚
        (630.0, 65.0, 38.0, 805.0, 415.0, 155.0),     # 9. 二级行星箱重型底座
        (465.0, 42.0, 80.0, 795.0, 78.0, 140.0),      # 10. 前侧箱体冷却散热肋
        (465.0, 402.0, 80.0, 795.0, 438.0, 140.0),    # 11. 后侧箱体冷却散热肋
        (505.0, 165.0, 388.0, 595.0, 315.0, 425.0),   # 12. 一级箱顶部检修视窗
        (665.0, 165.0, 410.0, 765.0, 315.0, 445.0),   # 13. 强制润滑油路分配块
        (245.0, 130.0, 38.0, 325.0, 350.0, 118.0),    # 14. 联轴器下支撑护托架
        (820.0, 135.0, 38.0, 895.0, 345.0, 132.0),    # 15. 输出端轴承座托架
    ]
    names = [
        "重型驱动底座平台",
        "高压主电机底部鞍座",
        "电机前侧支撑地脚肋",
        "电机后侧支撑地脚肋",
        "电机顶部防爆接线盒",
        "制动器底座支承架",
        "液压常闭盘式制动钳",
        "一级行星箱底部机脚",
        "二级行星箱重型底座",
        "前侧箱体冷却散热肋",
        "后侧箱体冷却散热肋",
        "一级箱顶部检修视窗",
        "强制润滑油路分配块",
        "联轴器下支撑护托架",
        "输出端轴承座托架",
    ]
    external_cylinders = [
        # Coaxial heavy drive motor barrel (Ø252 x 195) + rear fan cowl (Ø224 x 40)
        {"center": (145.0, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 126.0, "depth": 195.0},
        {"center": (27.5, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 112.0, "depth": 40.0},
        # Elastic coupling cylindrical guard (Ø184 x 96)
        {"center": (290.5, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 92.0, "depth": 96.0},
        # Disc brake rotor disc (Ø306 x 34) + hub (Ø164 x 88)
        {"center": (387.5, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 153.0, "depth": 34.0},
        {"center": (387.5, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 82.0, "depth": 98.0},
        # Stage-1 planetary cylindrical drum (Ø312 x 175)
        {"center": (535.0, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 156.0, "depth": 175.0},
        # Stage-2 heavy planetary output drum (Ø356 x 190) + end flange collar (Ø376 x 28)
        {"center": (717.5, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 178.0, "depth": 190.0},
        {"center": (826.5, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 188.0, "depth": 28.0},
        # Output bearing cap (Ø196 x 60) + stepped splined output shaft (Ø124 x 42 -> Ø86 x 45)
        {"center": (870.5, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 98.0, "depth": 60.0},
        {"center": (921.5, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 62.0, "depth": 42.0},
        {"center": (965.0, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 43.0, "depth": 45.0},
    ]
    holes = (
        [
            {"center": (65.0, 50.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 38.0},
            {"center": (385.0, 50.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 38.0},
            {"center": (720.0, 50.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 38.0},
            {"center": (925.0, 50.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 38.0},
            {"center": (65.0, 430.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 38.0},
            {"center": (385.0, 430.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 38.0},
            {"center": (720.0, 430.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 38.0},
            {"center": (925.0, 430.0, 19.0), "axis": (0.0, 0.0, 1.0), "radius": 14.0, "depth": 38.0},
            {"center": (965.0, 240.0, 235.0), "axis": (1.0, 0.0, 0.0), "radius": 20.0, "depth": 45.0},
        ]
        + _make_pcd_holes(826.5, 240.0, 235.0, (1.0, 0.0, 0.0), 164.0, 11.0, 8, 28.0, start_deg=22.5)
        + _make_pcd_holes(870.5, 240.0, 235.0, (1.0, 0.0, 0.0), 78.0, 8.0, 6, 60.0)
    )
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="重型行星齿轮箱与盘式制动驱动总成",
        drawing_no="GB-305",
        boxes=boxes,
        holes=holes,
        external_cylinders=external_cylinders,
        box_names=names,
        single_solid=False,
    )




def write_hot_rolling_mill_housing_step_file(
    output_path: str | Path = "projects/samples/YM-401_热轧四辊轧机牌坊与轧辊轴承座总成.stp",
) -> Path:
    """
    16. Metallurgical Industry Flagship 1: 4-High Hot-Strip Rolling Mill Housing & Roll Chock Assembly
    (`YM-401_热轧四辊轧机牌坊与轧辊轴承座总成.stp`, 1240 × 620 × 1120 mm).
    All planar frames and cylindrical rolls/hydraulic screw-down cylinders are watertight MANIFOLD_SOLID_BREP solids.
    """
    boxes = [
        (0.0, 0.0, 0.0, 1240.0, 620.0, 65.0),         # 1. 重型轧机地脚轨座底板
        (70.0, 110.0, 65.0, 230.0, 510.0, 880.0),     # 2. 传动侧闭式轧机牌坊立柱
        (1010.0, 110.0, 65.0, 1170.0, 510.0, 880.0),  # 3. 操作侧闭式轧机牌坊立柱
        (70.0, 130.0, 880.0, 1170.0, 490.0, 995.0),   # 4. 牌坊顶置重型箱式横梁
        (230.0, 190.0, 65.0, 1010.0, 430.0, 145.0),   # 5. 下横梁与氧化铁皮导槽座
        (230.0, 165.0, 145.0, 345.0, 455.0, 365.0),   # 6. 下支承辊传动侧轴承座
        (895.0, 165.0, 145.0, 1010.0, 455.0, 365.0),  # 7. 下支承辊操作侧轴承座
        (230.0, 210.0, 365.0, 330.0, 410.0, 635.0),   # 8. 工作辊传动侧弯辊轴承座
        (910.0, 210.0, 365.0, 1010.0, 410.0, 635.0),  # 9. 工作辊操作侧弯辊轴承座
        (230.0, 165.0, 635.0, 345.0, 455.0, 855.0),   # 10. 上支承辊传动侧轴承座
        (895.0, 165.0, 635.0, 1010.0, 455.0, 855.0),  # 11. 上支承辊操作侧轴承座
    ]
    names = [
        "重型轧机地脚轨座底板",
        "传动侧闭式轧机牌坊立柱",
        "操作侧闭式轧机牌坊立柱",
        "牌坊顶置重型箱式横梁",
        "下横梁与氧化铁皮导槽座",
        "下支承辊传动侧轴承座",
        "下支承辊操作侧轴承座",
        "工作辊传动侧弯辊轴承座",
        "工作辊操作侧弯辊轴承座",
        "上支承辊传动侧轴承座",
        "上支承辊操作侧轴承座",
    ]
    external_cylinders = [
        # Bottom & Top Backup Rolls (Ø220 x 550 barrel) as real watertight solids
        {"name": "下大型合金锻钢支承辊", "as_solid": True, "center": (620.0, 310.0, 255.0), "axis": (1.0, 0.0, 0.0), "radius": 110.0, "depth": 550.0},
        {"name": "上大型合金锻钢支承辊", "as_solid": True, "center": (620.0, 310.0, 745.0), "axis": (1.0, 0.0, 0.0), "radius": 110.0, "depth": 550.0},
        # Bottom & Top Work Rolls (Ø130 x 580 barrel + drive necks) as real watertight solids
        {"name": "下高速钢热轧工作辊", "as_solid": True, "center": (620.0, 310.0, 435.0), "axis": (1.0, 0.0, 0.0), "radius": 65.0, "depth": 580.0},
        {"name": "上高速钢热轧工作辊", "as_solid": True, "center": (620.0, 310.0, 565.0), "axis": (1.0, 0.0, 0.0), "radius": 65.0, "depth": 580.0},
        # Twin Top Hydraulic AGC Screw-Down Cylinders (Ø164 x 135) + flanged caps
        {"name": "传动侧AGC液压压下油缸", "as_solid": True, "center": (260.0, 310.0, 1062.5), "axis": (0.0, 0.0, 1.0), "radius": 82.0, "depth": 135.0},
        {"name": "操作侧AGC液压压下油缸", "as_solid": True, "center": (980.0, 310.0, 1062.5), "axis": (0.0, 0.0, 1.0), "radius": 82.0, "depth": 135.0},
        # Drive-side work-roll coupling necks protruding left
        {"center": (25.0, 310.0, 435.0), "axis": (1.0, 0.0, 0.0), "radius": 38.0, "depth": 90.0},
        {"center": (25.0, 310.0, 565.0), "axis": (1.0, 0.0, 0.0), "radius": 38.0, "depth": 90.0},
    ]
    holes = (
        [
            {"center": (95.0, 65.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 20.0, "depth": 65.0},
            {"center": (420.0, 65.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 20.0, "depth": 65.0},
            {"center": (820.0, 65.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 20.0, "depth": 65.0},
            {"center": (1145.0, 65.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 20.0, "depth": 65.0},
            {"center": (95.0, 555.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 20.0, "depth": 65.0},
            {"center": (420.0, 555.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 20.0, "depth": 65.0},
            {"center": (820.0, 555.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 20.0, "depth": 65.0},
            {"center": (1145.0, 555.0, 32.5), "axis": (0.0, 0.0, 1.0), "radius": 20.0, "depth": 65.0},
        ]
        + _make_pcd_holes(260.0, 310.0, 1062.5, (0.0, 0.0, 1.0), 64.0, 8.0, 6, 135.0)
        + _make_pcd_holes(980.0, 310.0, 1062.5, (0.0, 0.0, 1.0), 64.0, 8.0, 6, 135.0)
    )
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="热轧四辊轧机牌坊与轧辊轴承座总成",
        drawing_no="YM-401",
        boxes=boxes,
        holes=holes,
        external_cylinders=external_cylinders,
        box_names=names,
        single_solid=False,
    )


def write_ccm_segment_roller_frame_step_file(
    output_path: str | Path = "projects/samples/YM-402_连铸机扇形段多辊矫直驱动框架总成.stp",
) -> Path:
    """
    17. Metallurgical Industry Flagship 2: Continuous Casting Machine (CCM) Multi-Roll Segment & Hydraulic Clamping Frame
    (`YM-402_连铸机扇形段多辊矫直驱动框架总成.stp`, 1160 × 680 × 640 mm).
    """
    boxes = [
        (0.0, 0.0, 0.0, 1160.0, 680.0, 55.0),         # 1. 扇形段重型焊接下底座
        (45.0, 45.0, 55.0, 1115.0, 145.0, 265.0),     # 2. 前侧多辊剖分轴承座梁
        (45.0, 535.0, 55.0, 1115.0, 635.0, 265.0),    # 3. 后侧多辊剖分轴承座梁
        (35.0, 40.0, 365.0, 1125.0, 640.0, 445.0),    # 4. 上部液压压紧箱式顶梁
        (95.0, 65.0, 265.0, 175.0, 145.0, 365.0),     # 5. 左前精密导向立柱套
        (985.0, 65.0, 265.0, 1065.0, 145.0, 365.0),   # 6. 右前精密导向立柱套
        (95.0, 535.0, 265.0, 175.0, 615.0, 365.0),    # 7. 左后精密导向立柱套
        (985.0, 535.0, 265.0, 1065.0, 615.0, 365.0),  # 8. 右后精密导向立柱套
        (470.0, 0.0, 95.0, 690.0, 45.0, 240.0),       # 9. 二冷水循环分配集管箱
    ]
    names = [
        "扇形段重型焊接下底座",
        "前侧多辊剖分轴承座梁",
        "后侧多辊剖分轴承座梁",
        "上部液压压紧箱式顶梁",
        "左前精密导向立柱套",
        "右前精密导向立柱套",
        "左后精密导向立柱套",
        "右后精密导向立柱套",
        "二冷水循环分配集管箱",
    ]
    external_cylinders = [
        # 4 Parallel Water-Cooled CCM Metallurgical Rollers (Ø136 x 390) along Y-axis
        {"name": "1#内水冷连铸矫直辊", "as_solid": True, "center": (200.0, 340.0, 240.0), "axis": (0.0, 1.0, 0.0), "radius": 68.0, "depth": 390.0},
        {"name": "2#内水冷连铸矫直辊", "as_solid": True, "center": (455.0, 340.0, 240.0), "axis": (0.0, 1.0, 0.0), "radius": 68.0, "depth": 390.0},
        {"name": "3#内水冷连铸矫直辊", "as_solid": True, "center": (705.0, 340.0, 240.0), "axis": (0.0, 1.0, 0.0), "radius": 68.0, "depth": 390.0},
        {"name": "4#内水冷连铸驱动辊", "as_solid": True, "center": (960.0, 340.0, 240.0), "axis": (0.0, 1.0, 0.0), "radius": 68.0, "depth": 390.0},
        # Twin Top Hydraulic Clamping Cylinders (Ø156 x 195)
        {"name": "左侧动态轻压下液压缸", "as_solid": True, "center": (290.0, 340.0, 542.5), "axis": (0.0, 0.0, 1.0), "radius": 78.0, "depth": 195.0},
        {"name": "右侧动态轻压下液压缸", "as_solid": True, "center": (870.0, 340.0, 542.5), "axis": (0.0, 0.0, 1.0), "radius": 78.0, "depth": 195.0},
    ]
    holes = (
        [
            {"center": (85.0, 35.0, 27.5), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 55.0},
            {"center": (580.0, 35.0, 27.5), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 55.0},
            {"center": (1075.0, 35.0, 27.5), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 55.0},
            {"center": (85.0, 645.0, 27.5), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 55.0},
            {"center": (580.0, 645.0, 27.5), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 55.0},
            {"center": (1075.0, 645.0, 27.5), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 55.0},
            {"center": (200.0, 340.0, 240.0), "axis": (0.0, 1.0, 0.0), "radius": 24.0, "depth": 600.0},
            {"center": (455.0, 340.0, 240.0), "axis": (0.0, 1.0, 0.0), "radius": 24.0, "depth": 600.0},
            {"center": (705.0, 340.0, 240.0), "axis": (0.0, 1.0, 0.0), "radius": 24.0, "depth": 600.0},
            {"center": (960.0, 340.0, 240.0), "axis": (0.0, 1.0, 0.0), "radius": 24.0, "depth": 600.0},
        ]
        + _make_pcd_holes(290.0, 340.0, 542.5, (0.0, 0.0, 1.0), 60.0, 7.0, 6, 195.0)
        + _make_pcd_holes(870.0, 340.0, 542.5, (0.0, 0.0, 1.0), 60.0, 7.0, 6, 195.0)
    )
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="连铸机扇形段多辊矫直驱动框架总成",
        drawing_no="YM-402",
        boxes=boxes,
        holes=holes,
        external_cylinders=external_cylinders,
        box_names=names,
        single_solid=False,
    )


def write_blast_furnace_hot_blast_valve_step_file(
    output_path: str | Path = "projects/samples/YM-403_高炉热风炉高温水冷法兰闸阀总成.stp",
) -> Path:
    """
    18. Metallurgical Industry Flagship 3: Blast Furnace Hot-Blast Stove Water-Cooled Flanged Gate Valve Assembly
    (`YM-403_高炉热风炉高温水冷法兰闸阀总成.stp`, 560 × 460 × 920 mm).
    """
    boxes = [
        (70.0, 30.0, 0.0, 490.0, 430.0, 42.0),        # 1. 热风阀重型地脚安装底座
        (135.0, 95.0, 42.0, 425.0, 365.0, 465.0),     # 2. 耐高温铸钢水冷主阀体
        (155.0, 115.0, 465.0, 405.0, 345.0, 645.0),   # 3. 闸板水冷上阀盖箱体
        (140.0, 100.0, 645.0, 420.0, 360.0, 680.0),   # 4. 阀盖与支架连接法兰板
        (185.0, 145.0, 680.0, 375.0, 315.0, 735.0),   # 5. 填料函密封压盖支架
        (210.0, 20.0, 140.0, 350.0, 95.0, 250.0),     # 6. 前侧循环冷却水接口座
        (210.0, 365.0, 140.0, 350.0, 440.0, 250.0),   # 7. 后侧循环冷却水接口座
    ]
    names = [
        "热风阀重型地脚安装底座",
        "耐高温铸钢水冷主阀体",
        "闸板水冷上阀盖箱体",
        "阀盖与支架连接法兰板",
        "填料函密封压盖支架",
        "前侧循环冷却水接口座",
        "后侧循环冷却水接口座",
    ]
    external_cylinders = [
        # Twin DN300 Heavy Circular Inlet/Outlet Flanges (Ø410 x 55) + Pipe Necks (Ø290 x 80)
        {"name": "进风侧DN300重型水冷法兰", "as_solid": True, "center": (27.5, 230.0, 260.0), "axis": (1.0, 0.0, 0.0), "radius": 205.0, "depth": 55.0},
        {"name": "进风侧耐火衬里短接管", "as_solid": True, "center": (95.0, 230.0, 260.0), "axis": (1.0, 0.0, 0.0), "radius": 145.0, "depth": 80.0},
        {"name": "出风侧DN300重型水冷法兰", "as_solid": True, "center": (532.5, 230.0, 260.0), "axis": (1.0, 0.0, 0.0), "radius": 205.0, "depth": 55.0},
        {"name": "出风侧耐火衬里短接管", "as_solid": True, "center": (465.0, 230.0, 260.0), "axis": (1.0, 0.0, 0.0), "radius": 145.0, "depth": 80.0},
        # Vertical Hydraulic Actuator Cylinder (Ø172 x 160) + Top Gear Flange (Ø220 x 26)
        {"name": "立式高压液压启闭油缸", "as_solid": True, "center": (280.0, 230.0, 815.0), "axis": (0.0, 0.0, 1.0), "radius": 86.0, "depth": 160.0},
        {"name": "顶置缓冲限位法兰盖盘", "as_solid": True, "center": (280.0, 230.0, 908.0), "axis": (0.0, 0.0, 1.0), "radius": 110.0, "depth": 26.0},
    ]
    holes = (
        [
            {"center": (110.0, 75.0, 21.0), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 42.0},
            {"center": (450.0, 75.0, 21.0), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 42.0},
            {"center": (110.0, 385.0, 21.0), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 42.0},
            {"center": (450.0, 385.0, 21.0), "axis": (0.0, 0.0, 1.0), "radius": 16.0, "depth": 42.0},
            # Main DN240 hot-blast circular through-bore
            {"center": (280.0, 230.0, 260.0), "axis": (1.0, 0.0, 0.0), "radius": 115.0, "depth": 560.0},
            # Water cooling inlet/outlet ports
            {"center": (280.0, 57.5, 195.0), "axis": (0.0, 1.0, 0.0), "radius": 26.0, "depth": 75.0},
            {"center": (280.0, 402.5, 195.0), "axis": (0.0, 1.0, 0.0), "radius": 26.0, "depth": 75.0},
        ]
        + _make_pcd_holes(27.5, 230.0, 260.0, (1.0, 0.0, 0.0), 178.0, 11.0, 12, 55.0, start_deg=15.0)
        + _make_pcd_holes(532.5, 230.0, 260.0, (1.0, 0.0, 0.0), 178.0, 11.0, 12, 55.0, start_deg=15.0)
        + _make_pcd_holes(280.0, 230.0, 908.0, (0.0, 0.0, 1.0), 92.0, 8.0, 6, 26.0)
    )
    return write_valid_ap214_step_file(
        output_path=output_path,
        part_name="高炉热风炉高温水冷法兰闸阀总成",
        drawing_no="YM-403",
        boxes=boxes,
        holes=holes,
        external_cylinders=external_cylinders,
        box_names=names,
        single_solid=False,
    )


def ensure_builtin_example_step_models(models_dir: str | Path = "projects/samples") -> Dict[str, Path]:
    """
    Ensure all 10 self-generated public-standard mechanical STEP models exist in `projects/samples/`:
      1. `GB-101_法兰密封端盖.stp` (`SIMPLE_PART`)
        """
    raw = Path(models_dir)
    d = raw.resolve() if raw.is_absolute() else resolve_app_resource(raw)
    d.mkdir(parents=True, exist_ok=True)
    return {
        "SIMPLE_PART": write_single_part_step_file(d / "GB-101_法兰密封端盖.stp"),
        "SLENDER_ODD": write_slender_eccentric_rail_step_file(d / "GB-104_超狭长数控直线导轨滑座梁.stp"),
        "VALVE_BODY": write_high_pressure_valve_body_step_file(d / "GB-105_高压化工三通法兰截止阀体.stp"),
        "STEPPED_GEAR_SHAFT": write_multi_stage_gear_shaft_step_file(d / "GB-106_五级重型圆柱齿轮传动轴.stp"),
        "SIMPLE_ASM": write_twin_lug_assembly_step_file(d / "GB-201_双耳液压支座焊接总成.stp"),
        "LARGE_MULTI_ASM": write_large_multi_sheet_roller_assembly_step_file(d / "GB-202_大型辊道传动轴承座总成.stp"),
        "COMPLEX_HEAVY": write_complex_heavy_gearbox_assembly_step_file(d / "GB-203_重型多级减速机箱体总成.stp"),
        "PUMP_STATION_ASM": write_multistage_pump_station_assembly_step_file(d / "GB-204_多级离心泵组与底座总成.stp"),
        "CNC_GANTRY_FRAME": write_cnc_gantry_machine_frame_step_file(d / "GB-301_龙门式五轴数控加工中心机架总成.stp"),
        "HEAT_EXCHANGER_ASM": write_shell_tube_heat_exchanger_step_file(d / "GB-302_列管式高压换热器与鞍式支座总成.stp"),
        "HYDRAULIC_POWER_PACK": write_hydraulic_power_pack_step_file(d / "GB-303_液压动力站与集成阀块泵组总成.stp"),
        "ROBOT_WELDING_POSITIONER": write_robot_welding_positioner_step_file(d / "GB-304_双工位工业机器人焊接变位机总成.stp"),
        "PLANETARY_GEARBOX_DRIVE": write_planetary_gearbox_brake_drive_step_file(d / "GB-305_重型行星齿轮箱与盘式制动驱动总成.stp"),
        "HOT_ROLLING_MILL": write_hot_rolling_mill_housing_step_file(d / "YM-401_热轧四辊轧机牌坊与轧辊轴承座总成.stp"),
        "CCM_SEGMENT_FRAME": write_ccm_segment_roller_frame_step_file(d / "YM-402_连铸机扇形段多辊矫直驱动框架总成.stp"),
        "HOT_BLAST_VALVE": write_blast_furnace_hot_blast_valve_step_file(d / "YM-403_高炉热风炉高温水冷法兰闸阀总成.stp"),
    }
