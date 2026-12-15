"""Configuration resolution for local LLM and Image endpoints with secret masking."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

from collectors.common import DEFAULT_CONFIG_PATH, PROJECT_ROOT, load_config

DEFAULT_LLM_BASE_URL = "http://127.0.0.1:8000/v1"
DEFAULT_LLM_MODEL = "tenet"
DEFAULT_LLM_ANALYSIS_MODEL = "qwen4-35b"
DEFAULT_LLM_ROUTING_MODEL = "qwen3.8-flash-next"
DEFAULT_LLM_TIMEOUT_SEC = 180

DEFAULT_IMAGE_BASE_URL = "http://127.0.0.1:8189/v1"
DEFAULT_IMAGE_ENDPOINT = "/images/generations"
DEFAULT_IMAGE_MODEL = "z-image-turbo"
DEFAULT_IMAGE_FALLBACK_MODEL = "qwen-image-2.1-uncensored"
DEFAULT_IMAGE_TIMEOUT_SEC = 300

DEFAULT_SIZE_PRESETS: dict[str, str] = {
    "x": "1280x720",
    "16:9": "1280x720",
    "xhs": "768x1024",
    "3:4": "768x1024",
    "sph": "768x896",
    "6:7": "768x896",
    "wechat": "1344x576",
    "21:9": "1344x576",
    "2.35:1": "1344x576",
    "1:1": "1024x1024",
}


def _read_dotenv_map(env_path: Path | None = None) -> dict[str, str]:
    target = env_path if env_path is not None else (PROJECT_ROOT / ".env")
    if not target.is_file():
        return {}
    raw = dotenv_values(target)
    return {str(k): str(v) for k, v in raw.items() if k and v is not None}


def _pick_str(
    env_key: str,
    dotenv_map: dict[str, str],
    yaml_val: Any,
    default: str,
) -> str:
    proc_val = (os.environ.get(env_key) or "").strip()
    if proc_val:
        return proc_val
    dot_val = (dotenv_map.get(env_key) or "").strip()
    if dot_val:
        return dot_val
    if yaml_val is not None and str(yaml_val).strip():
        return str(yaml_val).strip()
    return default


def _pick_int(
    env_key: str,
    dotenv_map: dict[str, str],
    yaml_val: Any,
    default: int,
) -> int:
    raw = _pick_str(env_key, dotenv_map, yaml_val, "")
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    if isinstance(yaml_val, int):
        return yaml_val
    return default


@dataclass
class LocalLLMConfig:
    provider: str = "openai_compatible"
    base_url: str = DEFAULT_LLM_BASE_URL
    api_key: str = ""
    default_model: str = DEFAULT_LLM_MODEL
    analysis_model: str = DEFAULT_LLM_ANALYSIS_MODEL
    routing_model: str = DEFAULT_LLM_ROUTING_MODEL
    timeout_sec: int = DEFAULT_LLM_TIMEOUT_SEC
    temperatures: dict[str, float] = field(
        default_factory=lambda: {"copywriting": 0.7, "analysis": 0.4, "routing": 0.2}
    )
    fallback_order: dict[str, list[str]] = field(
        default_factory=lambda: {
            "copywriting": [DEFAULT_LLM_MODEL, DEFAULT_LLM_ANALYSIS_MODEL],
            "analysis": [DEFAULT_LLM_ANALYSIS_MODEL, DEFAULT_LLM_MODEL],
            "routing": [DEFAULT_LLM_ROUTING_MODEL, DEFAULT_LLM_MODEL],
        }
    )

    def __repr__(self) -> str:
        masked = "***" if self.api_key else ""
        return (
            f"LocalLLMConfig(provider={self.provider!r}, base_url={self.base_url!r}, "
            f"api_key={masked!r}, default_model={self.default_model!r}, "
            f"analysis_model={self.analysis_model!r}, routing_model={self.routing_model!r}, "
            f"timeout_sec={self.timeout_sec!r})"
        )

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "api_key_set": bool(self.api_key),
            "default_model": self.default_model,
            "analysis_model": self.analysis_model,
            "routing_model": self.routing_model,
            "timeout_sec": self.timeout_sec,
            "temperatures": dict(self.temperatures),
            "fallback_order": {k: list(v) for k, v in self.fallback_order.items()},
        }


@dataclass
class LocalImageConfig:
    provider: str = "openai_images_compatible"
    base_url: str = DEFAULT_IMAGE_BASE_URL
    api_key: str = ""
    endpoint: str = DEFAULT_IMAGE_ENDPOINT
    default_model: str = DEFAULT_IMAGE_MODEL
    fallback_model: str = DEFAULT_IMAGE_FALLBACK_MODEL
    auto_fallback: bool = True
    timeout_sec: int = DEFAULT_IMAGE_TIMEOUT_SEC
    size_presets: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_SIZE_PRESETS))

    def __repr__(self) -> str:
        masked = "***" if self.api_key else ""
        return (
            f"LocalImageConfig(provider={self.provider!r}, base_url={self.base_url!r}, "
            f"api_key={masked!r}, endpoint={self.endpoint!r}, "
            f"default_model={self.default_model!r}, fallback_model={self.fallback_model!r}, "
            f"auto_fallback={self.auto_fallback!r}, timeout_sec={self.timeout_sec!r})"
        )

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "api_key_set": bool(self.api_key),
            "endpoint": self.endpoint,
            "default_model": self.default_model,
            "fallback_model": self.fallback_model,
            "auto_fallback": self.auto_fallback,
            "timeout_sec": self.timeout_sec,
            "size_presets": dict(self.size_presets),
        }


def resolve_local_llm_config(
    config: dict[str, Any] | None = None,
    config_path: Path | None = None,
    env_path: Path | None = None,
) -> LocalLLMConfig:
    """Resolve local LLM settings with precedence: process env > .env > pipeline_config.yaml > defaults."""
    cfg = config if config is not None else load_config(config_path or DEFAULT_CONFIG_PATH)
    dotenv_map = _read_dotenv_map(env_path)
    llm_cfg = (cfg.get("local_models") or {}).get("llm") or {}
    models_cfg = llm_cfg.get("models") or {}

    copy_cfg = models_cfg.get("copywriting") or {}
    analysis_cfg = models_cfg.get("analysis") or {}
    routing_cfg = models_cfg.get("routing") or {}

    base_url = _pick_str(
        "LOCAL_LLM_BASE_URL",
        dotenv_map,
        llm_cfg.get("base_url"),
        DEFAULT_LLM_BASE_URL,
    ).rstrip("/")
    api_key = _pick_str("LOCAL_LLM_API_KEY", dotenv_map, llm_cfg.get("api_key"), "")
    default_model = _pick_str(
        "LOCAL_LLM_MODEL",
        dotenv_map,
        copy_cfg.get("model") or llm_cfg.get("default_model"),
        DEFAULT_LLM_MODEL,
    )
    analysis_model = _pick_str(
        "LOCAL_LLM_ANALYSIS_MODEL",
        dotenv_map,
        analysis_cfg.get("model"),
        DEFAULT_LLM_ANALYSIS_MODEL,
    )
    routing_model = _pick_str(
        "LOCAL_LLM_ROUTING_MODEL",
        dotenv_map,
        routing_cfg.get("model"),
        DEFAULT_LLM_ROUTING_MODEL,
    )
    timeout_sec = _pick_int(
        "LOCAL_LLM_TIMEOUT_SEC",
        dotenv_map,
        llm_cfg.get("timeout_sec"),
        DEFAULT_LLM_TIMEOUT_SEC,
    )

    temperatures = {
        "copywriting": float(copy_cfg.get("temperature", 0.7)),
        "analysis": float(analysis_cfg.get("temperature", 0.4)),
        "routing": float(routing_cfg.get("temperature", 0.2)),
    }

    raw_fb = llm_cfg.get("fallback_order") or {}
    fallback_order = {
        "copywriting": [str(x) for x in (raw_fb.get("copywriting") or [default_model, analysis_model])],
        "analysis": [str(x) for x in (raw_fb.get("analysis") or [analysis_model, default_model])],
        "routing": [str(x) for x in (raw_fb.get("routing") or [routing_model, default_model])],
    }

    return LocalLLMConfig(
        provider=str(llm_cfg.get("provider") or "openai_compatible"),
        base_url=base_url,
        api_key=api_key,
        default_model=default_model,
        analysis_model=analysis_model,
        routing_model=routing_model,
        timeout_sec=timeout_sec,
        temperatures=temperatures,
        fallback_order=fallback_order,
    )


def resolve_local_image_config(
    config: dict[str, Any] | None = None,
    config_path: Path | None = None,
    env_path: Path | None = None,
) -> LocalImageConfig:
    """Resolve local image settings with precedence: process env > .env > pipeline_config.yaml > defaults."""
    cfg = config if config is not None else load_config(config_path or DEFAULT_CONFIG_PATH)
    dotenv_map = _read_dotenv_map(env_path)
    img_cfg = (cfg.get("local_models") or {}).get("image") or {}

    base_url = _pick_str(
        "LOCAL_IMAGE_BASE_URL",
        dotenv_map,
        img_cfg.get("base_url"),
        DEFAULT_IMAGE_BASE_URL,
    ).rstrip("/")
    api_key = _pick_str("LOCAL_IMAGE_API_KEY", dotenv_map, img_cfg.get("api_key"), "")
    endpoint = str(img_cfg.get("endpoint") or DEFAULT_IMAGE_ENDPOINT)
    if not endpoint.startswith("/"):
        endpoint = f"/{endpoint}"
    default_model = _pick_str(
        "LOCAL_IMAGE_MODEL",
        dotenv_map,
        img_cfg.get("default_model"),
        DEFAULT_IMAGE_MODEL,
    )
    fallback_model = _pick_str(
        "LOCAL_IMAGE_FALLBACK_MODEL",
        dotenv_map,
        img_cfg.get("fallback_model"),
        DEFAULT_IMAGE_FALLBACK_MODEL,
    )
    timeout_sec = _pick_int(
        "LOCAL_IMAGE_TIMEOUT_SEC",
        dotenv_map,
        img_cfg.get("timeout_sec"),
        DEFAULT_IMAGE_TIMEOUT_SEC,
    )
    auto_fallback = bool(img_cfg.get("auto_fallback", True))

    presets = dict(DEFAULT_SIZE_PRESETS)
    raw_presets = img_cfg.get("size_presets") or {}
    for k, v in raw_presets.items():
        if str(k).strip() and str(v).strip():
            presets[str(k).strip().lower()] = str(v).strip()

    return LocalImageConfig(
        provider=str(img_cfg.get("provider") or "openai_images_compatible"),
        base_url=base_url,
        api_key=api_key,
        endpoint=endpoint,
        default_model=default_model,
        fallback_model=fallback_model,
        auto_fallback=auto_fallback,
        timeout_sec=timeout_sec,
        size_presets=presets,
    )
