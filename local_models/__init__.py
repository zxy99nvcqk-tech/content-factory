"""Local model integration package for Productivity System V2 (MLX LLM + MFLUX Image)."""

from __future__ import annotations

from typing import Any

_EXPORTS = {
    "LocalImageConfig": ("local_models.config", "LocalImageConfig"),
    "LocalLLMConfig": ("local_models.config", "LocalLLMConfig"),
    "resolve_local_image_config": ("local_models.config", "resolve_local_image_config"),
    "resolve_local_llm_config": ("local_models.config", "resolve_local_llm_config"),
    "check_llm_health": ("local_models.llm_client", "check_llm_health"),
    "chat": ("local_models.llm_client", "chat"),
    "chat_json": ("local_models.llm_client", "chat_json"),
    "strip_think_blocks": ("local_models.llm_client", "strip_think_blocks"),
    "check_image_health": ("local_models.image_client", "check_image_health"),
    "generate_image": ("local_models.image_client", "generate_image"),
    "resolve_image_size": ("local_models.image_client", "resolve_image_size"),
    "validate_image_bytes": ("local_models.image_client", "validate_image_bytes"),
    "check_all_health": ("local_models.health", "check_all_health"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    mod = __import__(mod_name, fromlist=[attr_name])
    return getattr(mod, attr_name)
