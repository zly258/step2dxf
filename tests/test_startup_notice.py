import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.version import get_app_version  # noqa: E402
from gui.startup_notice import (  # noqa: E402
    clean_release_notes,
    default_state_path,
    is_newer_version,
    make_step2dxf_notice_config,
    mark_sponsor_shown,
    parse_version,
    should_show_sponsor,
)


class TestVersionCompare(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(parse_version("v1.2.3")[0], (1, 2, 3))
        self.assertEqual(parse_version("4.0.11")[0], (4, 0, 11))
        self.assertIsNone(parse_version("not-a-version"))

    def test_is_newer_version(self):
        self.assertTrue(is_newer_version("v4.1.0", "4.0.11"))
        self.assertTrue(is_newer_version("5.0.0", "4.0.11"))
        self.assertFalse(is_newer_version("4.0.11", "4.0.11"))
        self.assertFalse(is_newer_version("4.0.9", "4.0.11"))

    def test_semver_prerelease(self):
        # 正式版比同名预发布版新
        self.assertTrue(is_newer_version("3.4.0", "3.4.0-beta"))


class TestReleaseNotes(unittest.TestCase):
    def test_clean_notes(self):
        body = (
            "<h2>简体中文 | English</h2>\n"
            "## Added\n"
            "- [新特性 A](https://example.com) 说明\n"
            "* **修复** B 问题\n"
            "| 文件名 | 大小 |\n|---|---|\n"
            "```\ncode\n```\n"
            "---\n"
        )
        notes = clean_release_notes(body)
        joined = "\n".join(notes)
        self.assertIn("新特性 A 说明", joined)
        self.assertIn("修复 B 问题", joined)
        self.assertNotIn("<", joined)
        self.assertNotIn("|", joined)
        self.assertNotIn("```", joined)
        self.assertNotIn("https://example.com", joined)


class TestSponsorSchedule(unittest.TestCase):
    def test_first_run_shows(self):
        self.assertTrue(should_show_sponsor({}, now=1000.0))

    def test_within_seven_days_hidden(self):
        st = {}
        mark_sponsor_shown(st, now=1000.0)
        self.assertFalse(should_show_sponsor(st, now=1000.0 + 86400))
        self.assertFalse(should_show_sponsor(st, now=1000.0 + 6 * 86400))

    def test_after_seven_days_shows(self):
        st = {}
        mark_sponsor_shown(st, now=1000.0)
        self.assertTrue(should_show_sponsor(st, now=1000.0 + 8 * 86400))

    def test_clock_rollback_shows(self):
        st = {}
        mark_sponsor_shown(st, now=100000.0)
        self.assertTrue(should_show_sponsor(st, now=1000.0))

    def test_dont_show_flag(self):
        self.assertFalse(should_show_sponsor({"sponsor_dont_show": True}, now=10.0))


class TestStep2DxfConfig(unittest.TestCase):
    def test_config_fields(self):
        cfg = make_step2dxf_notice_config("zh")
        self.assertEqual(cfg.app_name, "STEP2DXF")
        self.assertEqual(cfg.product_slug, "step2dxf")
        self.assertEqual(cfg.repo, "zly258/step2dxf")
        self.assertIn("GPL", cfg.license_name)
        self.assertEqual(cfg.current_version, get_app_version())
        self.assertTrue(cfg.gitee_url.startswith("https://gitee.com/"))
        self.assertIn("@qq.com", cfg.email)
        # 二维码资源存在且被解析
        self.assertTrue(Path(cfg.qr_path).is_file(), f"QR missing: {cfg.qr_path}")

    def test_english_config(self):
        cfg = make_step2dxf_notice_config("en")
        self.assertEqual(cfg.language, "en")
        self.assertEqual(cfg.repo, "zly258/step2dxf")

    def test_state_path(self):
        p = default_state_path("step2dxf", state_dir=str(_ROOT / ".tmp"))
        self.assertEqual(p.name, "startup-notice.json")
        self.assertEqual(p.parent, _ROOT / ".tmp")
        self.assertEqual(default_state_path("step2dxf").parent.name, "step2dxf")


if __name__ == "__main__":
    unittest.main()
