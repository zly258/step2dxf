"""OpenAI-compatible drawing review: compact payload, JSON parse, and safe config actions.

Pure logic — no Qt. Never executes arbitrary code or writes files from model output.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from core.config_manager import STANDARD_PAPER_FORMATS, STANDARD_SCALES, DrawingConfig
from core.llm_config import LlmConfig, effective_api_key
from core.models import ConversionResult
from core.result_json import result_to_json_dict

KNOWN_VIEW_CODES = frozenset(
    {"FRONT", "TOP", "LEFT", "ISO", "SECTION_AA", "DETAIL_B", "RIGHT", "BOTTOM"}
)

DIM_FLAG_FIELDS = {
    "overall": "dim_enable_overall",
    "steps": "dim_enable_steps",
    "hole_pos": "dim_enable_hole_pos",
    "hole_dia": "dim_enable_hole_dia",
    "chamfer": "dim_enable_chamfer",
    "radius": "dim_enable_radius",
    "gdt": "enable_gdt_annotations",
    "roughness": "enable_roughness_symbols",
    "balloons": "enable_bom_balloons",
}

_DXF_COUNT_TYPES = ("DIMENSION", "TEXT", "MTEXT", "LINE", "CIRCLE", "ARC", "INSERT", "LWPOLYLINE")
_DXF_EXCERPT_TYPES = frozenset({"DIMENSION", "TEXT", "MTEXT"})
_MAX_FULL_DXF_CHARS = 200_000
_MAX_EXCERPT_CHARS = 40_000
_MAX_IMAGE_BYTES = 2_000_000

_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


class LlmReviewError(Exception):
    """User-facing review failure (network, missing settings, or bad model output)."""


class ReviewParseError(LlmReviewError):
    """The model reply was not valid review JSON."""


@dataclass
class ReviewIssue:
    kind: str
    where: str
    detail: str


@dataclass
class ReviewCandidate:
    title: str
    summary: str
    actions: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class ReviewResult:
    issues: List[ReviewIssue] = field(default_factory=list)
    candidates: List[ReviewCandidate] = field(default_factory=list)
    raw_text: str = ""


@dataclass
class CandidateApplyResult:
    clear_dimensions: bool = False
    regenerate_dimensions: bool = False
    layout_changed: bool = False


def _as_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    return None


def _collect_dxf_text(result: ConversionResult) -> tuple[str, str]:
    path = str(result.dxf_file or "")
    if path:
        p = Path(path)
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8", errors="replace"), path
            except OSError:
                pass
    return str(result.dxf_content or ""), path


def _iter_dxf_entities(dxf_text: str):
    lines = dxf_text.splitlines()
    i = 0
    n = len(lines)
    while i < n - 1:
        if lines[i].strip() == "0":
            typ = lines[i + 1].strip().upper()
            start = i
            j = i + 2
            while j < n - 1 and lines[j].strip() != "0":
                j += 2
            if j <= start:
                j = min(start + 2, n)
            yield typ, "\n".join(lines[start:j])
            i = j
            continue
        i += 1


def compact_dxf_excerpt(dxf_text: str, path: str = "", max_full_chars: int = _MAX_FULL_DXF_CHARS) -> Dict[str, Any]:
    counts: Dict[str, int] = {k: 0 for k in _DXF_COUNT_TYPES}
    counts["other"] = 0
    excerpts: List[str] = []
    excerpt_chars = 0
    if dxf_text:
        for typ, block in _iter_dxf_entities(dxf_text):
            if typ in counts:
                counts[typ] += 1
            elif typ not in ("SECTION", "ENDSEC", "EOF", "TABLE", "ENDTAB", "BLOCK", "ENDBLK", "LAYER", "STYLE", "DIMSTYLE", "LTYPE", "APPID", "UCS", "VPORT", "VIEW", "BLOCK_RECORD"):
                counts["other"] += 1
            if typ in _DXF_EXCERPT_TYPES and excerpt_chars < _MAX_EXCERPT_CHARS:
                excerpts.append(block)
                excerpt_chars += len(block) + 1

    size_chars = len(dxf_text or "")
    out: Dict[str, Any] = {
        "path": path or None,
        "size_chars": size_chars,
        "entity_counts": counts,
    }
    if size_chars and size_chars <= max_full_chars:
        out["included"] = "full"
        out["content"] = dxf_text
    else:
        out["included"] = "excerpt"
        head = (dxf_text or "")[:4000]
        out["head"] = head
        out["entities"] = excerpts[:200]
    return out


def dim_flags_from_config(config: DrawingConfig) -> Dict[str, bool]:
    return {key: bool(getattr(config, field, False)) for key, field in DIM_FLAG_FIELDS.items()}


def build_review_payload(
    result: ConversionResult,
    config: Optional[DrawingConfig] = None,
    **_kwargs: Any,
) -> Dict[str, Any]:
    """Compact review package: drawing JSON, dim flags, forbidden zones, DXF excerpt. No raw_views."""
    drawing = result_to_json_dict(result)
    dxf_text, dxf_path = _collect_dxf_text(result)
    payload: Dict[str, Any] = {
        "drawing": drawing,
        "views": list(result.placed_views.keys()),
        "dimensions": drawing.get("dimensions") or [],
        "stats": result.stats or {},
        "forbidden_zones": [
            {"min_x": z[0], "min_y": z[1], "max_x": z[2], "max_y": z[3]}
            if isinstance(z, (list, tuple)) and len(z) >= 4
            else z
            for z in (result.forbidden_zones or [])
        ],
        "has_dimensions": bool(result.has_dimensions),
        "dxf": compact_dxf_excerpt(dxf_text, dxf_path),
        "preview_png": str(result.preview_png) if result.preview_png else None,
    }
    if config is not None:
        payload["enabled_views"] = list(config.enabled_views)
        payload["dim_flags"] = dim_flags_from_config(config)
        payload["paper"] = {
            "format": config.paper_format,
            "width_mm": config.paper_width_mm,
            "height_mm": config.paper_height_mm,
            "auto_recommend": bool(config.auto_recommend_paper),
        }
        payload["scale_label"] = config.scale_label
        payload["custom_view_positions"] = dict(config.custom_view_positions)
    return payload


def parse_review_response(text: str) -> ReviewResult:
    """Parse raw JSON or a markdown-fenced JSON block. Raises ReviewParseError on garbage."""
    if text is None or not str(text).strip():
        raise ReviewParseError("模型返回为空，无法解析审核结果。")
    raw = str(text).strip()
    source = raw
    fence = _FENCE_RE.search(raw)
    if fence:
        source = fence.group(1).strip()
    else:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            source = raw[start : end + 1]
    try:
        data = json.loads(source)
    except json.JSONDecodeError as exc:
        raise ReviewParseError(f"模型返回不是有效 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ReviewParseError("模型返回的 JSON 必须是包含 issues 与 candidates 的对象。")

    issues: List[ReviewIssue] = []
    raw_issues = data.get("issues") or []
    if raw_issues and not isinstance(raw_issues, list):
        raise ReviewParseError("issues 必须是数组。")
    for item in raw_issues:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "other").strip() or "other"
        issues.append(
            ReviewIssue(
                kind=kind,
                where=str(item.get("where") or ""),
                detail=str(item.get("detail") or ""),
            )
        )

    candidates: List[ReviewCandidate] = []
    raw_cands = data.get("candidates") or []
    if raw_cands and not isinstance(raw_cands, list):
        raise ReviewParseError("candidates 必须是数组。")
    for item in raw_cands:
        if not isinstance(item, dict):
            continue
        actions = item.get("actions") or []
        if not isinstance(actions, list):
            actions = []
        cleaned: List[Dict[str, Any]] = []
        for act in actions:
            if isinstance(act, dict) and act.get("op"):
                cleaned.append(dict(act))
        candidates.append(
            ReviewCandidate(
                title=str(item.get("title") or ""),
                summary=str(item.get("summary") or ""),
                actions=cleaned,
            )
        )
    return ReviewResult(issues=issues, candidates=candidates, raw_text=str(text))


def apply_candidate_actions(config: DrawingConfig, candidate: Any) -> CandidateApplyResult:
    """Apply a safe subset of actions to `config` in place. Unknown ops are ignored."""
    outcome = CandidateApplyResult()
    if candidate is None:
        return outcome
    if isinstance(candidate, ReviewCandidate):
        actions: Sequence[Any] = candidate.actions
    elif isinstance(candidate, dict):
        actions = candidate.get("actions") or []
    elif isinstance(candidate, (list, tuple)):
        actions = candidate
    else:
        actions = getattr(candidate, "actions", None) or []

    for act in actions:
        if not isinstance(act, dict):
            continue
        op = str(act.get("op") or act.get("action") or "").strip().lower()
        if not op:
            continue
        try:
            if op == "move_view":
                view = str(act.get("view") or "").strip().upper()
                if view not in KNOWN_VIEW_CODES:
                    continue
                if "min_x" not in act or "min_y" not in act:
                    continue
                config.custom_view_positions[view] = [float(act["min_x"]), float(act["min_y"])]
                outcome.layout_changed = True
            elif op == "set_enabled_views":
                raw_views = act.get("views") or act.get("enabled_views") or act.get("list")
                if not isinstance(raw_views, (list, tuple)):
                    continue
                filtered = [str(v).strip().upper() for v in raw_views if str(v).strip().upper() in KNOWN_VIEW_CODES]
                if filtered:
                    config.enabled_views = filtered
                    outcome.layout_changed = True
            elif op == "set_dim_flags":
                flags = act.get("flags") if isinstance(act.get("flags"), dict) else act
                for key, field in DIM_FLAG_FIELDS.items():
                    if key in flags:
                        parsed = _as_bool(flags[key])
                        if parsed is not None:
                            setattr(config, field, parsed)
            elif op == "set_paper":
                fmt = str(act.get("paper") or act.get("paper_format") or act.get("format") or "").strip().upper()
                if fmt in STANDARD_PAPER_FORMATS:
                    config.auto_recommend_paper = False
                    config.apply_paper_format(fmt)
                    outcome.layout_changed = True
            elif op == "set_scale":
                label = str(act.get("scale") or act.get("scale_label") or "").strip()
                if not label:
                    continue
                if label.upper() == "AUTO":
                    config.auto_view_scale = True
                    config.auto_dimscale = True
                    outcome.layout_changed = True
                elif label in STANDARD_SCALES:
                    config.auto_view_scale = False
                    config.auto_dimscale = False
                    config.scale_label = label
                    config.dimscale = STANDARD_SCALES[label]
                    outcome.layout_changed = True
            elif op == "clear_dimensions":
                outcome.clear_dimensions = True
            elif op == "regenerate_dimensions":
                outcome.regenerate_dimensions = True
            else:
                continue
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
    return outcome


def chat_completions_url(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise LlmReviewError("缺少接口地址 (base_url)。")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def build_chat_messages(
    payload: Dict[str, Any],
    n_candidates: int = 5,
    image_png_bytes: Optional[bytes] = None,
) -> List[Dict[str, Any]]:
    n = max(1, min(8, int(n_candidates or 5)))
    system = (
        "You are an engineering-drawing reviewer for 2D CAD layouts (GB/ISO style). "
        "Review view placement and dimensions for collisions, omissions, and unreasonable annotations. "
        "Reply with ONLY JSON (no markdown, no commentary) of the form:\n"
        "{\n"
        '  "issues": [{"kind": "collision|missing|unreasonable|other", "where": "...", "detail": "..."}],\n'
        '  "candidates": [\n'
        '    {"title": "...", "summary": "...", "actions": [{"op": "move_view", "view": "FRONT", "min_x": 0, "min_y": 0}]}\n'
        "  ]\n"
        "}\n"
        f"Return exactly {n} candidate plans (diverse, practical alternatives). "
        "Supported action ops only: move_view (view, min_x, min_y), set_enabled_views (views list), "
        "set_dim_flags (overall/steps/hole_pos/hole_dia/chamfer/radius/gdt/roughness/balloons), "
        "set_paper (paper_format A4/A3/A2/A1/A0), set_scale (scale_label such as 1:1 or AUTO), "
        "clear_dimensions, regenerate_dimensions. Do not invent other ops or write code."
    )
    user_text = "Review this drawing package and propose candidate fixes:\n" + json.dumps(
        payload, ensure_ascii=False, indent=2
    )
    if image_png_bytes and 0 < len(image_png_bytes) <= _MAX_IMAGE_BYTES:
        b64 = base64.standard_b64encode(image_png_bytes).decode("ascii")
        user_content: Any = [
            {"type": "text", "text": user_text},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ]
    else:
        user_content = user_text
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user_content},
    ]


def maybe_preview_png_bytes(result: ConversionResult, config: Optional[DrawingConfig] = None) -> Optional[bytes]:
    """Load an existing preview PNG, or try a compact render. Failures return None."""
    path = result.preview_png
    if path:
        p = Path(str(path))
        if p.is_file():
            try:
                data = p.read_bytes()
                if 0 < len(data) <= _MAX_IMAGE_BYTES:
                    return data
            except OSError:
                pass
    if config is None or not result.entities:
        return None
    try:
        import tempfile

        from dxf.vector_renderer import render_dxf_preview_image

        with tempfile.TemporaryDirectory(prefix="step2dxf_llm_prev_") as tmp:
            out = Path(tmp) / "review_preview.png"
            render_dxf_preview_image(
                result.entities,
                result.sheet_width_mm,
                result.sheet_height_mm,
                out,
                config,
                dpi=72,
            )
            if out.is_file():
                data = out.read_bytes()
                if 0 < len(data) <= _MAX_IMAGE_BYTES:
                    return data
    except Exception:
        return None
    return None


def request_review(
    llm_cfg: LlmConfig,
    payload: Dict[str, Any],
    image_png_bytes: Optional[bytes] = None,
) -> ReviewResult:
    """POST {base_url}/chat/completions and parse the assistant JSON. No API key is logged."""
    cfg = llm_cfg.normalized()
    api_key = effective_api_key(cfg)
    if not cfg.base_url or not cfg.model or not api_key:
        raise LlmReviewError("请先填写接口地址、模型和 API 密钥。")
    url = chat_completions_url(cfg.base_url)
    messages = build_chat_messages(payload, n_candidates=cfg.n_candidates, image_png_bytes=image_png_bytes)
    body = json.dumps(
        {
            "model": cfg.model,
            "messages": messages,
            "temperature": 0.4,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=float(cfg.timeout_s)) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            err_body = ""
        detail = err_body or (exc.reason if getattr(exc, "reason", None) else str(exc))
        raise LlmReviewError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LlmReviewError(f"网络错误: {getattr(exc, 'reason', exc)}") from exc
    except TimeoutError as exc:
        raise LlmReviewError("请求超时。") from exc

    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise LlmReviewError(f"接口返回不是有效 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LlmReviewError("接口返回格式无法识别。")
    if data.get("error"):
        err = data["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise LlmReviewError(str(msg) or "接口返回错误。")
    choices = data.get("choices") or []
    content = ""
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        if isinstance(msg, dict):
            content = msg.get("content") or ""
            if isinstance(content, list):
                parts = []
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        parts.append(str(part.get("text") or ""))
                    elif isinstance(part, str):
                        parts.append(part)
                content = "".join(parts)
    if not str(content).strip():
        raise ReviewParseError("模型没有返回可解析的内容。")
    return parse_review_response(str(content))
