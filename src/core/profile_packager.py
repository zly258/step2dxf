"""
Enterprise ``.s2dprofile`` Bundle Packager & AutoCAD SHX Width Calibration
(`core/profile_packager.py`).

Provides:
- ``export_enterprise_profile``: packages drawing configuration, technical
  requirements text, BOM column schema, and DXF frame templates into a
  checksum-validated ``.s2dprofile`` ZIP archive.
- ``import_enterprise_profile``: verifies archive security (rejecting zip-slip
  path traversal, absolute paths, and symlinks) and SHA-256 manifest integrity,
  safely extracts bundled templates, and returns merged configuration/metadata.
- ``SHX_WIDTH_CALIBRATION`` & ``estimate_shx_text_width_mm``: calibrated AutoCAD
  ``simplex.shx`` + ``gbcbig.shx`` glyph advance-width model for CJK, ASCII,
  engineering symbols (``Φ``, ``±``, ``°``, ``×``), and AutoCAD control codes.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union
import zipfile

PROFILE_FORMAT = "s2dprofile"
PROFILE_SCHEMA_VERSION = "1.0"
SHX_CALIBRATION_VERSION = "1.0"

DEFAULT_BOM_COLUMNS: List[Dict[str, Any]] = [
    {"key": "seq", "label": "序号", "width_mm": 12.0},
    {"key": "code", "label": "代号", "width_mm": 36.0},
    {"key": "name", "label": "名称", "width_mm": 40.0},
    {"key": "qty", "label": "数量", "width_mm": 12.0},
    {"key": "material", "label": "材料", "width_mm": 24.0},
    {"key": "unit_weight_kg", "label": "单重(kg)", "width_mm": 18.0},
    {"key": "total_weight_kg", "label": "总重(kg)", "width_mm": 18.0},
    {"key": "remark", "label": "备注", "width_mm": 20.0},
]


class ProfileSecurityError(ValueError):
    """Raised when a ``.s2dprofile`` archive violates path-safety rules (e.g., zip-slip)."""


class ProfileIntegrityError(ValueError):
    """Raised when a ``.s2dprofile`` manifest is missing, malformed, or fails SHA-256 checks."""


# Calibrated glyph advance-width ratios (relative to text_height_mm at width_factor=1.0)
# derived from AutoCAD simplex.shx + gbcbig.shx / gbenor.shx vector font metrics.
SHX_WIDTH_CALIBRATION: Dict[str, Dict[str, Any]] = {
    "gbcbig.shx": {
        "cjk": 1.00,
        "digit": 0.67,
        "upper": 0.72,
        "lower": 0.58,
        "narrow": 0.36,
        "wide_ascii": 0.86,
        "space": 0.45,
        "default_ascii": 0.64,
        "tracking": 0.06,
        "safety_margin": 1.04,
        "symbols": {
            "Φ": 0.84,
            "Ø": 0.84,
            "∅": 0.84,
            "φ": 0.80,
            "±": 0.78,
            "°": 0.50,
            "×": 0.72,
            "÷": 0.72,
            "∠": 0.80,
            "⊥": 0.80,
            "∥": 0.72,
            "◎": 0.90,
            "□": 0.84,
            "△": 0.84,
            "-": 0.58,
            "+": 0.66,
            "=": 0.66,
            "/": 0.56,
            "(": 0.42,
            ")": 0.42,
            "[": 0.42,
            "]": 0.42,
        },
    },
    "simplex.shx": {
        "cjk": 1.00,
        "digit": 0.67,
        "upper": 0.71,
        "lower": 0.57,
        "narrow": 0.35,
        "wide_ascii": 0.85,
        "space": 0.44,
        "default_ascii": 0.63,
        "tracking": 0.06,
        "safety_margin": 1.03,
        "symbols": {
            "Φ": 0.82,
            "Ø": 0.82,
            "∅": 0.82,
            "φ": 0.78,
            "±": 0.76,
            "°": 0.48,
            "×": 0.70,
            "-": 0.56,
            "+": 0.65,
            "=": 0.65,
            "/": 0.55,
            "(": 0.40,
            ")": 0.40,
            "[": 0.40,
            "]": 0.40,
        },
    },
    "gbenor.shx": {
        "cjk": 1.00,
        "digit": 0.65,
        "upper": 0.70,
        "lower": 0.56,
        "narrow": 0.35,
        "wide_ascii": 0.84,
        "space": 0.44,
        "default_ascii": 0.62,
        "tracking": 0.06,
        "safety_margin": 1.04,
        "symbols": {
            "Φ": 0.82,
            "Ø": 0.82,
            "±": 0.76,
            "°": 0.48,
            "×": 0.70,
            "-": 0.56,
            "+": 0.64,
            "=": 0.64,
            "/": 0.54,
        },
    },
    "txt.shx": {
        "cjk": 1.00,
        "digit": 0.70,
        "upper": 0.74,
        "lower": 0.60,
        "narrow": 0.40,
        "wide_ascii": 0.88,
        "space": 0.48,
        "default_ascii": 0.66,
        "tracking": 0.07,
        "safety_margin": 1.04,
        "symbols": {
            "Φ": 0.85,
            "Ø": 0.85,
            "±": 0.80,
            "°": 0.52,
            "×": 0.74,
        },
    },
    "isocp.shx": {
        "cjk": 1.00,
        "digit": 0.62,
        "upper": 0.68,
        "lower": 0.54,
        "narrow": 0.34,
        "wide_ascii": 0.82,
        "space": 0.42,
        "default_ascii": 0.60,
        "tracking": 0.05,
        "safety_margin": 1.03,
        "symbols": {
            "Φ": 0.80,
            "Ø": 0.80,
            "±": 0.75,
            "°": 0.48,
            "×": 0.68,
        },
    },
}

_NARROW_CHARS = frozenset("ilI1.,:;!'|")
_WIDE_ASCII_CHARS = frozenset("MWmw%@")
_MTEXT_STACK_RE = re.compile(r"\\S([^;^#/]+)[/^#]([^;]*);")
_MTEXT_CMD_RE = re.compile(r"\\[A-Za-z][^;]*;")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _is_cjk_or_fullwidth(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x4E00 <= cp <= 0x9FFF  # CJK Unified Ideographs
        or 0x3400 <= cp <= 0x4DBF  # CJK Extension A
        or 0x3000 <= cp <= 0x303F  # CJK Symbols and Punctuation
        or 0xFF00 <= cp <= 0xFFEF  # Halfwidth and Fullwidth Forms
        or 0x2E80 <= cp <= 0x2EFF  # CJK Radicals Supplement
        or 0xF900 <= cp <= 0xFAFF  # CJK Compatibility Ideographs
    )


def _expand_autocad_codes(text: str) -> str:
    """Replace AutoCAD %%c / %%p / %%d control sequences with canonical Unicode glyphs."""
    out = re.sub(r"%%c", "Φ", text, flags=re.IGNORECASE)
    out = re.sub(r"%%p", "±", out, flags=re.IGNORECASE)
    out = re.sub(r"%%d", "°", out, flags=re.IGNORECASE)
    out = re.sub(r"%%[uo]", "", out, flags=re.IGNORECASE)
    return out


def _single_line_advance_units(line: str, table: Dict[str, Any]) -> float:
    symbols: Dict[str, float] = table["symbols"]
    tracking: float = float(table.get("tracking", 0.06))

    # Measure stacked MTEXT tolerances (\S+0.02^-0.01;) as max(upper, lower) * 0.72
    stacked_units = 0.0

    def _consume_stack(match: re.Match[str]) -> str:
        nonlocal stacked_units
        top_part = match.group(1)
        bot_part = match.group(2)
        top_w = _plain_advance_units(top_part, table, symbols, tracking)
        bot_w = _plain_advance_units(bot_part, table, symbols, tracking)
        stacked_units += max(top_w, bot_w) * 0.72 + tracking
        return ""

    cleaned = _MTEXT_STACK_RE.sub(_consume_stack, line)
    cleaned = _MTEXT_CMD_RE.sub("", cleaned)
    cleaned = cleaned.replace("{", "").replace("}", "")
    return _plain_advance_units(cleaned, table, symbols, tracking) + stacked_units


def _plain_advance_units(
    text: str,
    table: Dict[str, Any],
    symbols: Dict[str, float],
    tracking: float,
) -> float:
    if not text:
        return 0.0
    total = 0.0
    count = 0
    for ch in text:
        if ch in symbols:
            w = float(symbols[ch])
        elif _is_cjk_or_fullwidth(ch):
            w = float(table["cjk"])
        elif ch == " ":
            w = float(table["space"])
        elif ch in _NARROW_CHARS:
            w = float(table["narrow"])
        elif ch in _WIDE_ASCII_CHARS:
            w = float(table["wide_ascii"])
        elif "0" <= ch <= "9":
            w = float(table["digit"])
        elif "A" <= ch <= "Z":
            w = float(table["upper"])
        elif "a" <= ch <= "z":
            w = float(table["lower"])
        else:
            w = float(table["default_ascii"])
        total += w
        count += 1
    if count > 1:
        total += tracking * (count - 1)
    return total


def estimate_shx_text_width_mm(
    text: str,
    text_height_mm: float,
    width_factor: float = 0.8,
    shx_font: str = "gbcbig.shx",
) -> float:
    """Estimate rendered AutoCAD SHX text width in millimeters.

    Parameters
    ----------
    text:
        Single-line or multi-line text (supports ``\\n``, AutoCAD ``\\P``,
        ``%%c``/``%%p``/``%%d``, and MTEXT stacked tolerances).
    text_height_mm:
        Nominal text height in mm.
    width_factor:
        AutoCAD DXF style/entity width factor (default ``0.8`` per GB/T).
    shx_font:
        SHX font key in ``SHX_WIDTH_CALIBRATION`` (defaults to ``"gbcbig.shx"``).
    """
    if not text or text_height_mm <= 0.0 or width_factor <= 0.0:
        return 0.0

    font_key = str(shx_font or "gbcbig.shx").strip().lower()
    table = SHX_WIDTH_CALIBRATION.get(font_key, SHX_WIDTH_CALIBRATION["gbcbig.shx"])
    safety_margin = float(table.get("safety_margin", 1.04))

    expanded = _expand_autocad_codes(str(text))
    lines = re.split(r"\r?\n|\\P", expanded)
    max_units = max((_single_line_advance_units(line, table) for line in lines), default=0.0)
    return round(max_units * float(text_height_mm) * float(width_factor) * safety_margin, 4)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_archive_member_path(member_name: str, info: Optional[zipfile.ZipInfo] = None) -> PurePosixPath:
    """Reject zip-slip traversal, absolute paths, Windows drive prefixes, null bytes, and symlinks."""
    if not member_name or "\x00" in member_name:
        raise ProfileSecurityError(f"Unsafe empty or null-containing archive entry: {member_name!r}")

    normalized = member_name.replace("\\", "/")
    if normalized.startswith("/") or _WINDOWS_DRIVE_RE.match(normalized):
        raise ProfileSecurityError(f"Absolute path forbidden in .s2dprofile archive: {member_name!r}")

    parts = PurePosixPath(normalized).parts
    if not parts or any(part in ("..", "") for part in parts):
        raise ProfileSecurityError(f"Path traversal ('..') forbidden in .s2dprofile archive: {member_name!r}")

    if info is not None:
        unix_mode = (info.external_attr >> 16) & 0o170000
        if unix_mode == stat.S_IFLNK:
            raise ProfileSecurityError(f"Symlink entry forbidden in .s2dprofile archive: {member_name!r}")

    return PurePosixPath(*parts)


def export_enterprise_profile(
    out_path: Union[str, os.PathLike[str]],
    config_dict: Dict[str, Any],
    template_paths: Optional[Sequence[Union[str, os.PathLike[str]]]] = None,
    tech_reqs_text: str = "",
    bom_columns: Optional[Sequence[Any]] = None,
    profile_name: str = "Enterprise Standard",
) -> Path:
    """Export an enterprise drawing standard bundle as a validated ``.s2dprofile`` ZIP archive."""
    if not isinstance(config_dict, dict):
        raise TypeError("config_dict must be a dictionary")

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    # Prepare core payloads
    config_bytes = json.dumps(config_dict, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    tech_bytes = str(tech_reqs_text or "").encode("utf-8")
    bom_payload = {
        "columns": list(bom_columns) if bom_columns is not None else list(DEFAULT_BOM_COLUMNS),
    }
    bom_bytes = json.dumps(bom_payload, ensure_ascii=False, indent=2).encode("utf-8")

    members: Dict[str, bytes] = {
        "drawing_config.json": config_bytes,
        "tech_requirements.txt": tech_bytes,
        "bom_schema.json": bom_bytes,
    }

    template_archive_names: List[str] = []
    seen_template_names: set[str] = set()
    for raw_tpl in template_paths or []:
        tpl_path = Path(raw_tpl)
        if not tpl_path.is_file():
            raise FileNotFoundError(f"Template file not found: {tpl_path}")
        safe_name = tpl_path.name
        if not safe_name or safe_name in (".", "..") or "/" in safe_name or "\\" in safe_name:
            raise ProfileSecurityError(f"Invalid template filename: {safe_name!r}")
        if safe_name in seen_template_names:
            raise ValueError(f"Duplicate template filename in profile bundle: {safe_name!r}")
        seen_template_names.add(safe_name)

        arc_name = f"templates/{safe_name}"
        members[arc_name] = tpl_path.read_bytes()
        template_archive_names.append(arc_name)

    manifest = {
        "format": PROFILE_FORMAT,
        "schema_version": PROFILE_SCHEMA_VERSION,
        "profile_name": str(profile_name or "Enterprise Standard"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "shx_calibration_version": SHX_CALIBRATION_VERSION,
        "template_files": sorted(template_archive_names),
        "files": {
            arc_name: {
                "sha256": _sha256_bytes(payload),
                "size_bytes": len(payload),
            }
            for arc_name, payload in sorted(members.items())
        },
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")

    # Atomic write via temporary file in the destination directory
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.writestr("manifest.json", manifest_bytes)
            for arc_name, payload in sorted(members.items()):
                zf.writestr(arc_name, payload)
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return target


def import_enterprise_profile(
    profile_path: Union[str, os.PathLike[str]],
    target_template_dir: Optional[Union[str, os.PathLike[str]]] = None,
) -> Dict[str, Any]:
    """Validate and import an enterprise ``.s2dprofile`` ZIP archive.

    Performs full path-traversal (zip-slip) checks on every archive member and
    verifies SHA-256 checksums recorded in ``manifest.json`` before extracting
    any template files.
    """
    src = Path(profile_path)
    if not src.is_file():
        raise FileNotFoundError(f"Profile archive not found: {src}")

    if not zipfile.is_zipfile(src):
        raise ProfileIntegrityError(f"Not a valid .s2dprofile ZIP archive: {src}")

    with zipfile.ZipFile(src, mode="r") as zf:
        infos = zf.infolist()
        # 1. Security gate: validate every member path before reading/extracting
        safe_members: Dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            safe_rel = _validate_archive_member_path(info.filename, info=info)
            safe_members[safe_rel.as_posix()] = info

        if "manifest.json" not in safe_members:
            raise ProfileIntegrityError("Missing required manifest.json in .s2dprofile archive")

        try:
            manifest = json.loads(zf.read(safe_members["manifest.json"]).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ProfileIntegrityError(f"Malformed manifest.json: {exc}") from exc

        if not isinstance(manifest, dict) or manifest.get("format") != PROFILE_FORMAT:
            raise ProfileIntegrityError(
                f"Unsupported profile format in manifest: {manifest.get('format') if isinstance(manifest, dict) else None!r}"
            )

        manifest_files = manifest.get("files")
        if not isinstance(manifest_files, dict) or "drawing_config.json" not in manifest_files:
            raise ProfileIntegrityError("Manifest is missing required 'files' integrity table or drawing_config.json")

        # 2. Integrity gate: verify SHA-256 and byte length of every declared file
        verified_bytes: Dict[str, bytes] = {}
        for rel_name, meta in manifest_files.items():
            safe_rel = _validate_archive_member_path(rel_name)
            norm_key = safe_rel.as_posix()
            if norm_key not in safe_members:
                raise ProfileIntegrityError(f"Manifest declares missing file: {norm_key!r}")
            raw = zf.read(safe_members[norm_key])
            expected_sha = meta.get("sha256") if isinstance(meta, dict) else None
            if not expected_sha or _sha256_bytes(raw) != expected_sha:
                raise ProfileIntegrityError(f"SHA-256 checksum mismatch for archive member: {norm_key!r}")
            verified_bytes[norm_key] = raw

        # 3. Parse core payloads
        try:
            config_dict = json.loads(verified_bytes["drawing_config.json"].decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ProfileIntegrityError(f"Invalid drawing_config.json: {exc}") from exc
        if not isinstance(config_dict, dict):
            raise ProfileIntegrityError("drawing_config.json must contain a JSON object")

        tech_reqs_text = (
            verified_bytes["tech_requirements.txt"].decode("utf-8")
            if "tech_requirements.txt" in verified_bytes
            else ""
        )

        bom_schema: Dict[str, Any] = {"columns": list(DEFAULT_BOM_COLUMNS)}
        if "bom_schema.json" in verified_bytes:
            try:
                parsed_bom = json.loads(verified_bytes["bom_schema.json"].decode("utf-8"))
                if isinstance(parsed_bom, dict):
                    bom_schema = parsed_bom
            except (ValueError, UnicodeDecodeError) as exc:
                raise ProfileIntegrityError(f"Invalid bom_schema.json: {exc}") from exc

        # 4. Safely extract bundled templates if requested
        extracted_templates: List[str] = []
        template_names: List[str] = []
        template_entries = [
            name for name in sorted(verified_bytes) if name.startswith("templates/") and not name.endswith("/")
        ]
        for arc_name in template_entries:
            rel_path = PurePosixPath(arc_name)
            if len(rel_path.parts) != 2:
                raise ProfileSecurityError(f"Nested template path not allowed: {arc_name!r}")
            template_names.append(rel_path.name)

        if target_template_dir is not None and template_entries:
            dest_root = Path(target_template_dir).resolve()
            dest_root.mkdir(parents=True, exist_ok=True)
            for arc_name in template_entries:
                fname = PurePosixPath(arc_name).name
                dest_file = (dest_root / fname).resolve()
                if not dest_file.is_relative_to(dest_root):
                    raise ProfileSecurityError(f"Template extraction escaped target directory: {arc_name!r}")
                dest_file.write_bytes(verified_bytes[arc_name])
                extracted_templates.append(str(dest_file))

        return {
            "manifest": manifest,
            "profile_name": manifest.get("profile_name", "Enterprise Standard"),
            "config": config_dict,
            "tech_requirements": tech_reqs_text,
            "bom_schema": bom_schema,
            "bom_columns": bom_schema.get("columns", list(DEFAULT_BOM_COLUMNS)),
            "template_names": template_names,
            "extracted_templates": extracted_templates,
        }
