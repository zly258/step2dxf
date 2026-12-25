"""Phase 6: i18n coverage, language persistence, and _retranslate_ui source checks."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from core.config_manager import DrawingConfig
from core.i18n import I18N_DICT, detect_system_language, tr

_ROOT = Path(__file__).resolve().parents[1]
_PYSIDE_APP = _ROOT / "src" / "gui" / "pyside_app.py"

_BILINGUAL_LITERAL_RE = re.compile(
    r"""(["'])(?:[^"'\\]|\\.)*\1\s+if\s+.*?\s+else\s+(["'])(?:[^"'\\]|\\.)*\2""",
    re.S,
)


def _retranslate_ui_source() -> str:
    text = _PYSIDE_APP.read_text(encoding="utf-8")
    match = re.search(r"    def _retranslate_ui\(self\) -> None:\n", text)
    if match is None:
        raise AssertionError("_retranslate_ui not found in pyside_app.py")
    start = match.start()
    nxt = re.search(r"\n    def ", text[start + 1 :])
    if nxt is None:
        return text[start:]
    return text[start : start + 1 + nxt.start()]


class TestPhase6I18n(unittest.TestCase):
    def test_key_sets_identical_and_no_raw_key(self) -> None:
        zh = I18N_DICT["zh_CN"]
        en = I18N_DICT["en_US"]
        self.assertEqual(set(zh), set(en))
        self.assertGreater(len(zh), 0)
        for key in zh:
            self.assertNotEqual(tr(key, "zh_CN"), key, msg=key)
            self.assertNotEqual(tr(key, "en_US"), key, msg=key)

    def test_missing_key_and_unknown_language_fallback(self) -> None:
        self.assertEqual(tr("missing_key_xyz", "zh_CN"), "missing_key_xyz")
        self.assertEqual(tr("ok", "fr_FR"), tr("ok", "zh_CN"))

    def test_ui_language_default_and_json_roundtrip(self) -> None:
        sys_lang = detect_system_language()
        self.assertIn(sys_lang, ("zh_CN", "en_US"))
        cfg = DrawingConfig()
        self.assertEqual(cfg.ui_language, sys_lang)
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "drawing_config.json"
            cfg.ui_language = "en_US"
            cfg.save_json(path)
            loaded = DrawingConfig.load_json(path)
            self.assertEqual(loaded.ui_language, "en_US")
            cfg.ui_language = "zh_CN"
            cfg.save_json(path)
            loaded_zh = DrawingConfig.load_json(path)
            self.assertEqual(loaded_zh.ui_language, "zh_CN")
        self.assertEqual(DrawingConfig().ui_language, sys_lang)

    def test_retranslate_ui_has_no_bilingual_string_literals(self) -> None:
        src = _retranslate_ui_source()
        hits = []
        for match in _BILINGUAL_LITERAL_RE.finditer(src):
            snippet = match.group(0)
            if "zh_CN" in snippet or "en_US" in snippet or "is_en" in snippet:
                hits.append(snippet[:200])
        self.assertEqual(hits, [])
        self.assertIn("tr(", src)
        self.assertIn("L = self.lang", src)

    def test_live_wording_spot_checks(self) -> None:
        self.assertEqual(tr("ui_menu_file", "zh_CN"), "文件")
        self.assertEqual(tr("ui_menu_file", "en_US"), "File")
        self.assertEqual(tr("ui_m_open_stp", "zh_CN"), "打开 STEP 模型...")
        self.assertEqual(tr("ui_m_open_stp", "en_US"), "Open STEP Model...")
        self.assertEqual(tr("ok", "zh_CN"), "确定")
        self.assertEqual(tr("cancel", "zh_CN"), "取消")
        self.assertEqual(tr("ok", "en_US"), "OK")
        self.assertEqual(tr("cancel", "en_US"), "Cancel")


if __name__ == "__main__":
    unittest.main()
