import sys
import tempfile
import unittest
from pathlib import Path as _Path
from unittest.mock import patch

_ROOT = _Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine.occ_bridge import load_step_via_occ_bridge, parse_raw_step_geometry
from engine.step_reader import (
    HAS_NATIVE_PYOCC,
    get_occ_shape,
    load_step_model,
    parse_step_length_to_mm_factor,
)


def _inch_header_and_context() -> tuple[str, str]:
    header = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('STEP AP214 Solid Model INCH-CUBE'), '2;1');
FILE_NAME('inch_cube.stp', '2026-11-17T00:00:00', (''), (''), 'STEP AP214 Generator', 'step2dxf', '');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
"""
    context = """#1 = APPLICATION_CONTEXT('automotive design');
#2 = APPLICATION_PROTOCOL_DEFINITION('international standard', 'automotive_design', 2000, #1);
#3 = PRODUCT_CONTEXT('', #1, 'mechanical');
#4 = PRODUCT('INCH-CUBE', 'InchCube', '', (#3));
#5 = PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE('1', '', #4, .NOT_KNOWN.);
#6 = PRODUCT_DEFINITION_CONTEXT('part definition', #1, 'design');
#7 = PRODUCT_DEFINITION('design', '', #5, #6);
#8 = PRODUCT_DEFINITION_SHAPE('', '', #7);
#9 = ( CONVERSION_BASED_UNIT('INCH',#10) LENGTH_UNIT() NAMED_UNIT(*) );
#10 = LENGTH_MEASURE(25.4);
#11 = ( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($, .RADIAN.) );
#12 = ( NAMED_UNIT(*) SI_UNIT($, .STERADIAN.) SOLID_ANGLE_UNIT() );
#13 = UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.0E-06), #9, 'distance_accuracy_value', 'confusion accuracy');
#14 = ( GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#13)) GLOBAL_UNIT_ASSIGNED_CONTEXT((#9, #11, #12)) REPRESENTATION_CONTEXT('Context3D', '3D Context') );
#15 = CARTESIAN_POINT('Origin', (0.0, 0.0, 0.0));
#16 = DIRECTION('X', (1.0, 0.0, 0.0));
#17 = DIRECTION('Y', (0.0, 1.0, 0.0));
#18 = DIRECTION('Z', (0.0, 0.0, 1.0));
#19 = DIRECTION('-X', (-1.0, 0.0, 0.0));
#20 = DIRECTION('-Y', (0.0, -1.0, 0.0));
#21 = DIRECTION('-Z', (0.0, 0.0, -1.0));
#22 = AXIS2_PLACEMENT_3D('RootAx', #15, #18, #16);
"""
    return header, context


def write_one_inch_cube_step(output_path: _Path) -> _Path:
    """Write a 1 in x 1 in x 1 in cube (file units = inch) as a minimal AP214 solid."""
    header, context = _inch_header_and_context()
    # Cube from (0,0,0) to (1,1,1) inches. A 1-inch edge must become 25.4 mm after ingest.
    body = """#23 = CARTESIAN_POINT('B0_P0', (0.0000, 0.0000, 0.0000));
#24 = VERTEX_POINT('B0_V0', #23);
#25 = CARTESIAN_POINT('B0_P1', (1.0000, 0.0000, 0.0000));
#26 = VERTEX_POINT('B0_V1', #25);
#27 = CARTESIAN_POINT('B0_P2', (1.0000, 1.0000, 0.0000));
#28 = VERTEX_POINT('B0_V2', #27);
#29 = CARTESIAN_POINT('B0_P3', (0.0000, 1.0000, 0.0000));
#30 = VERTEX_POINT('B0_V3', #29);
#31 = CARTESIAN_POINT('B0_P4', (0.0000, 0.0000, 1.0000));
#32 = VERTEX_POINT('B0_V4', #31);
#33 = CARTESIAN_POINT('B0_P5', (1.0000, 0.0000, 1.0000));
#34 = VERTEX_POINT('B0_V5', #33);
#35 = CARTESIAN_POINT('B0_P6', (1.0000, 1.0000, 1.0000));
#36 = VERTEX_POINT('B0_V6', #35);
#37 = CARTESIAN_POINT('B0_P7', (0.0000, 1.0000, 1.0000));
#38 = VERTEX_POINT('B0_V7', #37);
#39 = VECTOR('B0_VEC0', #16, 1.0);
#40 = LINE('B0_LN0', #23, #39);
#41 = EDGE_CURVE('B0_EC0', #24, #26, #40, .T.);
#42 = VECTOR('B0_VEC1', #17, 1.0);
#43 = LINE('B0_LN1', #25, #42);
#44 = EDGE_CURVE('B0_EC1', #26, #28, #43, .T.);
#45 = VECTOR('B0_VEC2', #19, 1.0);
#46 = LINE('B0_LN2', #27, #45);
#47 = EDGE_CURVE('B0_EC2', #28, #30, #46, .T.);
#48 = VECTOR('B0_VEC3', #20, 1.0);
#49 = LINE('B0_LN3', #29, #48);
#50 = EDGE_CURVE('B0_EC3', #30, #24, #49, .T.);
#51 = VECTOR('B0_VEC4', #16, 1.0);
#52 = LINE('B0_LN4', #31, #51);
#53 = EDGE_CURVE('B0_EC4', #32, #34, #52, .T.);
#54 = VECTOR('B0_VEC5', #17, 1.0);
#55 = LINE('B0_LN5', #33, #54);
#56 = EDGE_CURVE('B0_EC5', #34, #36, #55, .T.);
#57 = VECTOR('B0_VEC6', #19, 1.0);
#58 = LINE('B0_LN6', #35, #57);
#59 = EDGE_CURVE('B0_EC6', #36, #38, #58, .T.);
#60 = VECTOR('B0_VEC7', #20, 1.0);
#61 = LINE('B0_LN7', #37, #60);
#62 = EDGE_CURVE('B0_EC7', #38, #32, #61, .T.);
#63 = VECTOR('B0_VEC8', #18, 1.0);
#64 = LINE('B0_LN8', #23, #63);
#65 = EDGE_CURVE('B0_EC8', #24, #32, #64, .T.);
#66 = VECTOR('B0_VEC9', #18, 1.0);
#67 = LINE('B0_LN9', #25, #66);
#68 = EDGE_CURVE('B0_EC9', #26, #34, #67, .T.);
#69 = VECTOR('B0_VEC10', #18, 1.0);
#70 = LINE('B0_LN10', #27, #69);
#71 = EDGE_CURVE('B0_EC10', #28, #36, #70, .T.);
#72 = VECTOR('B0_VEC11', #18, 1.0);
#73 = LINE('B0_LN11', #29, #72);
#74 = EDGE_CURVE('B0_EC11', #30, #38, #73, .T.);
#75 = AXIS2_PLACEMENT_3D('B0_FAX0', #23, #21, #16);
#76 = PLANE('B0_PLN0', #75);
#77 = ORIENTED_EDGE('', *, *, #41, .F.);
#78 = ORIENTED_EDGE('', *, *, #50, .F.);
#79 = ORIENTED_EDGE('', *, *, #47, .F.);
#80 = ORIENTED_EDGE('', *, *, #44, .F.);
#81 = EDGE_LOOP('B0_EL0', (#77, #78, #79, #80));
#82 = FACE_OUTER_BOUND('B0_FOB0', #81, .T.);
#83 = ADVANCED_FACE('B0_AF0', (#82), #76, .T.);
#84 = AXIS2_PLACEMENT_3D('B0_FAX1', #31, #18, #16);
#85 = PLANE('B0_PLN1', #84);
#86 = ORIENTED_EDGE('', *, *, #53, .T.);
#87 = ORIENTED_EDGE('', *, *, #56, .T.);
#88 = ORIENTED_EDGE('', *, *, #59, .T.);
#89 = ORIENTED_EDGE('', *, *, #62, .T.);
#90 = EDGE_LOOP('B0_EL1', (#86, #87, #88, #89));
#91 = FACE_OUTER_BOUND('B0_FOB1', #90, .T.);
#92 = ADVANCED_FACE('B0_AF1', (#91), #85, .T.);
#93 = AXIS2_PLACEMENT_3D('B0_FAX2', #23, #20, #16);
#94 = PLANE('B0_PLN2', #93);
#95 = ORIENTED_EDGE('', *, *, #41, .T.);
#96 = ORIENTED_EDGE('', *, *, #68, .T.);
#97 = ORIENTED_EDGE('', *, *, #53, .F.);
#98 = ORIENTED_EDGE('', *, *, #65, .F.);
#99 = EDGE_LOOP('B0_EL2', (#95, #96, #97, #98));
#100 = FACE_OUTER_BOUND('B0_FOB2', #99, .T.);
#101 = ADVANCED_FACE('B0_AF2', (#100), #94, .T.);
#102 = AXIS2_PLACEMENT_3D('B0_FAX3', #27, #17, #19);
#103 = PLANE('B0_PLN3', #102);
#104 = ORIENTED_EDGE('', *, *, #47, .T.);
#105 = ORIENTED_EDGE('', *, *, #74, .T.);
#106 = ORIENTED_EDGE('', *, *, #59, .F.);
#107 = ORIENTED_EDGE('', *, *, #71, .F.);
#108 = EDGE_LOOP('B0_EL3', (#104, #105, #106, #107));
#109 = FACE_OUTER_BOUND('B0_FOB3', #108, .T.);
#110 = ADVANCED_FACE('B0_AF3', (#109), #103, .T.);
#111 = AXIS2_PLACEMENT_3D('B0_FAX4', #23, #19, #17);
#112 = PLANE('B0_PLN4', #111);
#113 = ORIENTED_EDGE('', *, *, #50, .T.);
#114 = ORIENTED_EDGE('', *, *, #65, .T.);
#115 = ORIENTED_EDGE('', *, *, #62, .F.);
#116 = ORIENTED_EDGE('', *, *, #74, .F.);
#117 = EDGE_LOOP('B0_EL4', (#113, #114, #115, #116));
#118 = FACE_OUTER_BOUND('B0_FOB4', #117, .T.);
#119 = ADVANCED_FACE('B0_AF4', (#118), #112, .T.);
#120 = AXIS2_PLACEMENT_3D('B0_FAX5', #25, #16, #17);
#121 = PLANE('B0_PLN5', #120);
#122 = ORIENTED_EDGE('', *, *, #44, .T.);
#123 = ORIENTED_EDGE('', *, *, #71, .T.);
#124 = ORIENTED_EDGE('', *, *, #56, .F.);
#125 = ORIENTED_EDGE('', *, *, #68, .F.);
#126 = EDGE_LOOP('B0_EL5', (#122, #123, #124, #125));
#127 = FACE_OUTER_BOUND('B0_FOB5', #126, .T.);
#128 = ADVANCED_FACE('B0_AF5', (#127), #121, .T.);
#129 = CLOSED_SHELL('B0_SHELL', (#83, #92, #101, #110, #119, #128));
#130 = MANIFOLD_SOLID_BREP('InchCube', #129);
#131 = ADVANCED_BREP_SHAPE_REPRESENTATION('InchCube', (#22, #130), #14);
#132 = SHAPE_DEFINITION_REPRESENTATION(#8, #131);
ENDSEC;
END-ISO-10303-21;
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(header + context + body, encoding="ascii")
    return output_path


def _bbox_axis_spans(bbox) -> tuple[float, float, float]:
    return (
        float(bbox[3] - bbox[0]),
        float(bbox[4] - bbox[1]),
        float(bbox[5] - bbox[2]),
    )


class TestParseStepLengthToMmFactor(unittest.TestCase):
    def test_si_milli_metre_is_one(self) -> None:
        text = """
#9 = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI., .METRE.) );
#10 = ( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($, .RADIAN.) );
#11 = ( GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT((#9, #10)) REPRESENTATION_CONTEXT('Context3D', '3D Context') );
"""
        self.assertEqual(parse_step_length_to_mm_factor(text), 1.0)

    def test_si_metre_is_one_thousand(self) -> None:
        text = """
#9 = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT($, .METRE.) );
#10 = ( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($, .RADIAN.) );
#11 = ( GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT((#9, #10)) REPRESENTATION_CONTEXT('Context3D', '3D Context') );
"""
        self.assertEqual(parse_step_length_to_mm_factor(text), 1000.0)

    def test_inch_conversion_based_unit_is_25_4(self) -> None:
        text = """
#1 = ( CONVERSION_BASED_UNIT('INCH',#2) LENGTH_UNIT() NAMED_UNIT(*) );
#2 = LENGTH_MEASURE(25.4);
#3 = ( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($, .RADIAN.) );
#4 = ( GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT((#1, #3)) REPRESENTATION_CONTEXT('Context3D', '3D Context') );
"""
        self.assertEqual(parse_step_length_to_mm_factor(text), 25.4)

    def test_ambiguous_header_defaults_to_millimetres(self) -> None:
        self.assertEqual(parse_step_length_to_mm_factor(""), 1.0)
        self.assertEqual(parse_step_length_to_mm_factor("#1 = CARTESIAN_POINT('', (0.,0.,0.));"), 1.0)


class TestInchCubeConvertedToMillimetres(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.cube_path = write_one_inch_cube_step(_Path(self.tmp_dir.name) / "inch_cube.stp")

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_factor_and_text_bridge_convert_one_inch_edge(self) -> None:
        text = self.cube_path.read_text(encoding="ascii")
        self.assertEqual(parse_step_length_to_mm_factor(text), 25.4)

        parsed = parse_raw_step_geometry(text)
        spans = _bbox_axis_spans(parsed["bbox"])
        for span in spans:
            self.assertAlmostEqual(span, 25.4, places=1)

        model = load_step_via_occ_bridge(
            path_obj=self.cube_path,
            drawing_no="INCH-CUBE",
            part_name="InchCube",
            material="45钢",
            density_kg_mm3=7.85e-6,
        )
        for span in _bbox_axis_spans(model.bbox_3d):
            self.assertAlmostEqual(span, 25.4, places=1)

    @unittest.skipUnless(HAS_NATIVE_PYOCC, "pythonocc is not installed")
    def test_occ_load_converts_one_inch_edge_without_double_scaling(self) -> None:
        model = load_step_model(self.cube_path)
        for span in _bbox_axis_spans(model.bbox_3d):
            self.assertAlmostEqual(span, 25.4, delta=0.2)
        occ = get_occ_shape(model.shape)
        self.assertIsNotNone(occ)
        # Analytic CIRCLE records may be attached from the already-read text; they
        # must not change the millimetre bbox of this solid cube.

    @unittest.skipUnless(HAS_NATIVE_PYOCC, "pythonocc is not installed")
    def test_successful_occ_load_does_not_run_text_bridge(self) -> None:
        # An in-memory parse_raw_step_geometry scan is allowed so CIRCLE holes can
        # be recovered; the file-level load_step_via_occ_bridge fallback must not run.
        with patch(
            "engine.occ_bridge.load_step_via_occ_bridge",
            side_effect=AssertionError("text bridge must not run after a successful OCC load"),
        ):
            model = load_step_model(self.cube_path)
        self.assertIsNotNone(get_occ_shape(model.shape))


class TestMultilineStepEntityParser(unittest.TestCase):
    def test_parse_raw_step_geometry_sees_multiline_cartesian_points(self) -> None:
        # Fields of CARTESIAN_POINT are split across lines. The existing regex
        # already matches this form; it is left unchanged because this test passes.
        fragment = """ISO-10303-21;
HEADER;
ENDSEC;
DATA;
#9 = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI., .METRE.) );
#20 = CARTESIAN_POINT(
  'P1',
  (10.0, 20.0, 30.0)
);
#21 = CARTESIAN_POINT(
  'P2',
  (40.0, 50.0, 60.0)
);
ENDSEC;
END-ISO-10303-21;
"""
        parsed = parse_raw_step_geometry(fragment)
        self.assertEqual(parsed["bbox"], (10.0, 20.0, 30.0, 40.0, 50.0, 60.0))


class TestOccShapeDictWrapperDoesNotForceBridge(unittest.TestCase):
    def test_get_occ_shape_prefers_wrapper_occ_shape(self) -> None:
        sentinel = object()
        wrapper = {"occ_shape": sentinel, "path": "x.stp", "solid_seq": 0}
        with patch("engine.step_reader._is_native_topods", side_effect=lambda obj: obj is sentinel):
            self.assertIs(get_occ_shape(wrapper), sentinel)
            self.assertIs(get_occ_shape(sentinel), sentinel)
            self.assertIsNone(get_occ_shape({"parsed_step": {"bbox": (0, 0, 0, 1, 1, 1)}, "path": "x.stp"}))
            self.assertIsNone(get_occ_shape({"path": "x.stp", "solid_seq": 0}))

    def test_recognize_and_project_skip_bridge_when_occ_shape_present(self) -> None:
        from engine.feature_extractor import recognize_3d_features
        from engine.hlr_projector import project_three_views
        from core.config_manager import DrawingConfig
        from core.models import FeatureSummary3D

        sentinel = object()
        wrapper = {"occ_shape": sentinel, "path": "x.stp", "solid_seq": 0}

        with patch("engine.step_reader._is_native_topods", side_effect=lambda obj: obj is sentinel), patch(
            "engine.occ_bridge.recognize_features_from_bridge",
            side_effect=AssertionError("dict wrapper with occ_shape must not take the text-bridge branch"),
        ):
            # Without a live TopoDS the native body cannot run; the invariant under
            # test is only that the dict is not treated as “always use the bridge”.
            try:
                recognize_3d_features(wrapper)
            except AssertionError:
                raise
            except Exception:
                pass

        class _FakeHlr:
            def Add(self, shape):
                self.added = shape

            def Projector(self, *_a, **_k):
                return None

            def Update(self):
                return None

            def Hide(self):
                return None

        class _FakeToShape:
            def __init__(self, hlr):
                self.hlr = hlr

            def VCompound(self):
                return None

            def OutLineVCompound(self):
                return None

            def Rg1LineVCompound(self):
                return None

            def HCompound(self):
                return None

            def OutLineHCompound(self):
                return None

            def Rg1LineHCompound(self):
                return None

        added_shapes: list = []

        class _RecordingHlr(_FakeHlr):
            def Add(self, shape):
                added_shapes.append(shape)
                self.added = shape

        with patch("engine.step_reader._is_native_topods", side_effect=lambda obj: obj is sentinel), patch(
            "engine.occ_bridge.project_views_via_bridge",
            side_effect=AssertionError("dict wrapper with occ_shape must not take the text-bridge branch"),
        ), patch("engine.hlr_projector.HAS_NATIVE_PYOCC", True), patch(
            "engine.hlr_projector.HLRBRep_Algo", _RecordingHlr, create=True
        ), patch(
            "engine.hlr_projector.HLRBRep_HLRToShape", _FakeToShape, create=True
        ), patch(
            "engine.hlr_projector.HLRAlgo_Projector", lambda *a, **k: None, create=True
        ), patch(
            "engine.hlr_projector.gp_Ax2", lambda *a, **k: None, create=True
        ), patch(
            "engine.hlr_projector.gp_Pnt", lambda *a, **k: None, create=True
        ), patch(
            "engine.hlr_projector.gp_Dir", lambda *a, **k: None, create=True
        ), patch(
            "engine.hlr_projector._extract_compound_edges_pyocc", return_value=([], [], [])
        ):
            cfg = DrawingConfig()
            cfg.enabled_views = ["FRONT", "TOP", "LEFT"]
            # The mock explicitly returns no edges. Native dispatch must
            # not fabricate a 100-mm empty view or use the text bridge.
            with self.assertRaisesRegex(RuntimeError, "No visible geometry recovered"):
                project_three_views(
                    wrapper,
                    FeatureSummary3D(),
                    cfg,
                    step_file_path=None,
                    force_recalculate=True,
                )
            self.assertGreaterEqual(len(added_shapes), 1)
            self.assertTrue(all(shape is sentinel for shape in added_shapes))


if __name__ == "__main__":
    unittest.main()
