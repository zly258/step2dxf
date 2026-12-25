import os
import sys
import tempfile
import unittest
from pathlib import Path as _Path

_ROOT = _Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.app_paths import (
    APP_ROOT_DIR,
    DEFAULT_CONFIG_JSON,
    FRAMES_TEMPLATES_DIR,
    LEGACY_PROJECTS_CONFIG,
    as_app_relative,
    resolve_app_resource,
    resolve_global_config_path,
)


class TestAppPaths(unittest.TestCase):
    def test_resolve_app_resource_ignores_cwd(self) -> None:
        rel = "templates/frames/GB_A3_Horizontal.dxf"
        expected = (APP_ROOT_DIR / rel).resolve()
        other = tempfile.mkdtemp()
        prev = os.getcwd()
        try:
            os.chdir(other)
            resolved = resolve_app_resource(rel)
            self.assertEqual(resolved, expected)
            self.assertTrue(str(resolved).startswith(str(APP_ROOT_DIR.resolve())))
            self.assertEqual(
                resolve_app_resource("templates/frames/GB_A3_Horizontal.dxf"),
                (FRAMES_TEMPLATES_DIR / "GB_A3_Horizontal.dxf").resolve(),
            )
        finally:
            os.chdir(prev)

    def test_resolve_global_config_path_defaults_under_app_root_config(self) -> None:
        path = resolve_global_config_path()
        self.assertEqual(path, DEFAULT_CONFIG_JSON)
        self.assertEqual(path.parent, APP_ROOT_DIR / "config")
        self.assertTrue(str(path.resolve()).startswith(str((APP_ROOT_DIR / "config").resolve())))

    def test_resolve_logic_without_touching_real_config(self) -> None:
        self.assertEqual(
            resolve_app_resource("projects/drawing_config.json"),
            LEGACY_PROJECTS_CONFIG.resolve() if LEGACY_PROJECTS_CONFIG.is_absolute() else (APP_ROOT_DIR / "projects/drawing_config.json").resolve(),
        )
        self.assertEqual(
            resolve_app_resource("projects/drawing_config.json"),
            LEGACY_PROJECTS_CONFIG.resolve(),
        )
        self.assertEqual(
            resolve_global_config_path("config/drawing_config.json"),
            DEFAULT_CONFIG_JSON,
        )

    def test_as_app_relative_for_builtin_frame(self) -> None:
        self.assertEqual(
            as_app_relative(FRAMES_TEMPLATES_DIR / "GB_A3_Horizontal.dxf"),
            "templates/frames/GB_A3_Horizontal.dxf",
        )


if __name__ == "__main__":
    unittest.main()
