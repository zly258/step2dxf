"""OpenAI-compatible LLM review settings, stored apart from DrawingConfig."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from core.app_paths import DEFAULT_LLM_CONFIG_JSON, ensure_standard_app_directories

ENV_API_KEY = "STEP2DXF_LLM_API_KEY"

_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_TIMEOUT_S = 120.0
_DEFAULT_N_CANDIDATES = 5


def clamp_n_candidates(value: Any, default: int = _DEFAULT_N_CANDIDATES) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(1, min(8, n))


def _as_float(value: Any, default: float) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    if n <= 0:
        return default
    return min(600.0, n)


@dataclass
class LlmConfig:
    base_url: str = _DEFAULT_BASE_URL
    model: str = ""
    api_key: str = ""
    n_candidates: int = _DEFAULT_N_CANDIDATES
    timeout_s: float = _DEFAULT_TIMEOUT_S
    enabled: bool = True

    def normalized(self) -> "LlmConfig":
        return LlmConfig(
            base_url=(self.base_url or _DEFAULT_BASE_URL).strip() or _DEFAULT_BASE_URL,
            model=(self.model or "").strip(),
            api_key=(self.api_key or "").strip(),
            n_candidates=clamp_n_candidates(self.n_candidates),
            timeout_s=_as_float(self.timeout_s, _DEFAULT_TIMEOUT_S),
            enabled=bool(self.enabled),
        )


def resolve_llm_config_path(explicit: str | Path | None = None) -> Path:
    if explicit is not None and str(explicit).strip():
        p = Path(explicit)
        return p if p.is_absolute() else (DEFAULT_LLM_CONFIG_JSON.parent / p)
    ensure_standard_app_directories()
    return DEFAULT_LLM_CONFIG_JSON


def effective_api_key(cfg: LlmConfig) -> str:
    """Return the file key if set, otherwise STEP2DXF_LLM_API_KEY. Never log this value."""
    key = (cfg.api_key or "").strip()
    if key:
        return key
    return (os.environ.get(ENV_API_KEY) or "").strip()


def llm_config_to_dict(cfg: LlmConfig) -> dict[str, Any]:
    data = asdict(cfg.normalized())
    return data


def llm_config_from_dict(data: Optional[dict[str, Any]]) -> LlmConfig:
    raw = data if isinstance(data, dict) else {}
    return LlmConfig(
        base_url=str(raw.get("base_url") or _DEFAULT_BASE_URL),
        model=str(raw.get("model") or ""),
        api_key=str(raw.get("api_key") or ""),
        n_candidates=clamp_n_candidates(raw.get("n_candidates"), _DEFAULT_N_CANDIDATES),
        timeout_s=_as_float(raw.get("timeout_s"), _DEFAULT_TIMEOUT_S),
        enabled=bool(raw.get("enabled", True)),
    ).normalized()


def load_llm_config(path: str | Path | None = None) -> LlmConfig:
    p = resolve_llm_config_path(path)
    if not p.exists():
        return LlmConfig()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return LlmConfig()
    return llm_config_from_dict(raw if isinstance(raw, dict) else None)


def save_llm_config(cfg: LlmConfig, path: str | Path | None = None) -> Path:
    p = resolve_llm_config_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(llm_config_to_dict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    return p
