"""OpenAI Images-compatible local image generation client (MFLUX / custom HTTP)."""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import requests

from local_models.config import (
    DEFAULT_SIZE_PRESETS,
    LocalImageConfig,
    resolve_local_image_config,
)


def _sanitize_error(msg: str, api_key: str) -> str:
    text = str(msg or "")
    if api_key:
        text = text.replace(api_key, "***")
    return text


def _build_headers(api_key: str, is_json: bool = True) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if is_json:
        headers["Content-Type"] = "application/json"
    return headers


def resolve_image_size(
    size: str | None = None,
    ratio: str | None = None,
    platform: str | None = None,
    cfg: LocalImageConfig | None = None,
) -> str:
    """Resolve output pixel dimensions with precedence: size > ratio > platform > 1024x1024."""
    if size and size.strip():
        return size.strip()
    presets = cfg.size_presets if cfg is not None else DEFAULT_SIZE_PRESETS
    if ratio and ratio.strip():
        hit = presets.get(ratio.strip().lower())
        if hit:
            return hit
    if platform and platform.strip():
        hit = presets.get(platform.strip().lower())
        if hit:
            return hit
    return presets.get("1:1", "1024x1024")


def validate_image_bytes(data: bytes) -> tuple[bool, str]:
    """Validate minimum payload size and magic header (PNG / JPEG / WebP)."""
    if not data or len(data) < 1024:
        return False, f"Image payload too small ({len(data) if data else 0} bytes)"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True, "png"
    if data.startswith(b"\xff\xd8\xff"):
        return True, "jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True, "webp"
    return False, "Unrecognized image magic header"


def check_image_health(
    cfg: LocalImageConfig | None = None,
    timeout: int = 5,
) -> dict[str, Any]:
    """Probe local image endpoint without leaking credentials."""
    resolved = cfg or resolve_local_image_config()
    result: dict[str, Any] = {
        "configured": bool(resolved.base_url),
        "api_key_set": bool(resolved.api_key),
        "base_url": resolved.base_url,
        "endpoint": resolved.endpoint,
        "reachable": False,
        "default_model": resolved.default_model,
        "fallback_model": resolved.fallback_model,
        "models_available": [],
        "note": None,
        "error": None,
    }
    if not resolved.base_url:
        result["error"] = "Missing LOCAL_IMAGE_BASE_URL"
        return result

    url = f"{resolved.base_url}/models"
    try:
        resp = requests.get(
            url,
            headers=_build_headers(resolved.api_key, is_json=False),
            timeout=timeout,
        )
        if resp.status_code == 200:
            payload = resp.json() if resp.text.strip() else {}
            raw_list = payload.get("data") or payload.get("models") or []
            available = []
            for item in raw_list:
                if isinstance(item, dict):
                    mid = str(item.get("id") or item.get("model") or "").strip()
                else:
                    mid = str(item).strip()
                if mid and mid not in available:
                    available.append(mid)
            result["reachable"] = True
            result["models_available"] = available
            return result

        if resp.status_code in (404, 405):
            result["reachable"] = True
            result["note"] = f"/models returned HTTP {resp.status_code}; server reachable"
            return result

        result["error"] = _sanitize_error(
            f"HTTP {resp.status_code}: {resp.text[:240]}",
            resolved.api_key,
        )
        return result
    except Exception as exc:
        result["error"] = _sanitize_error(str(exc), resolved.api_key)
        return result


def _candidate_models(
    cfg: LocalImageConfig,
    explicit_model: str | None,
    quality: str,
    allow_fallback: bool,
) -> list[str]:
    if explicit_model and explicit_model.strip():
        m = explicit_model.strip()
        candidates = [m]
        if allow_fallback and cfg.auto_fallback and m == cfg.default_model and cfg.fallback_model and cfg.fallback_model != m:
            candidates.append(cfg.fallback_model)
        return candidates

    if (quality or "default").strip().lower() == "high":
        return [cfg.fallback_model or cfg.default_model]

    candidates = [cfg.default_model]
    if allow_fallback and cfg.auto_fallback and cfg.fallback_model and cfg.fallback_model != cfg.default_model:
        candidates.append(cfg.fallback_model)
    return candidates


def _extract_image_bytes(
    resp: requests.Response,
    api_key: str,
    timeout: int,
) -> bytes:
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if ctype.startswith("image/"):
        return resp.content

    payload = resp.json()
    items = payload.get("data") or []
    if not items or not isinstance(items[0], dict):
        raise ValueError("Response JSON missing data[0]")
    first = items[0]

    b64_val = first.get("b64_json")
    if b64_val:
        raw_b64 = str(b64_val).strip()
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        return base64.b64decode(raw_b64)

    img_url = first.get("url")
    if img_url:
        dl = requests.get(
            str(img_url),
            headers=_build_headers(api_key, is_json=False),
            timeout=timeout,
        )
        if dl.status_code in (401, 403) and api_key:
            dl = requests.get(str(img_url), timeout=timeout)
        dl.raise_for_status()
        return dl.content

    raise ValueError("Response data[0] contains neither b64_json nor url")


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def generate_image(
    prompt: str,
    output_path: Path | str,
    *,
    platform: str | None = None,
    ratio: str | None = None,
    size: str | None = None,
    model: str | None = None,
    quality: str = "default",
    allow_fallback: bool = True,
    timeout: int | None = None,
    cfg: LocalImageConfig | None = None,
) -> dict[str, Any]:
    """Generate an image via OpenAI Images-compatible endpoint and write atomically."""
    resolved = cfg or resolve_local_image_config()
    out_path = Path(output_path)
    resolved_size = resolve_image_size(size=size, ratio=ratio, platform=platform, cfg=resolved)
    req_timeout = int(timeout if timeout is not None else resolved.timeout_sec)
    norm_quality = (quality or "default").strip().lower()
    candidates = _candidate_models(resolved, model, norm_quality, allow_fallback)

    url = f"{resolved.base_url}{resolved.endpoint}"
    headers = _build_headers(resolved.api_key, is_json=True)
    attempts: list[dict[str, Any]] = []
    t_start = time.monotonic()

    for idx, candidate in enumerate(candidates):
        payload: dict[str, Any] = {
            "model": candidate,
            "prompt": prompt,
            "size": resolved_size,
            "n": 1,
            "response_format": "b64_json",
        }
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=req_timeout)
            if (
                resp.status_code in (400, 422)
                and "response_format" in payload
                and "response_format" in resp.text.lower()
            ):
                retry_payload = dict(payload)
                retry_payload.pop("response_format", None)
                resp = requests.post(url, headers=headers, json=retry_payload, timeout=req_timeout)

            if resp.status_code != 200:
                err_txt = _sanitize_error(
                    f"HTTP {resp.status_code}: {resp.text[:300]}",
                    resolved.api_key,
                )
                attempts.append({"model": candidate, "ok": False, "error": err_txt})
                continue

            img_bytes = _extract_image_bytes(resp, resolved.api_key, req_timeout)
            valid, fmt_or_reason = validate_image_bytes(img_bytes)
            if not valid:
                attempts.append({"model": candidate, "ok": False, "error": fmt_or_reason})
                continue

            _atomic_write_bytes(out_path, img_bytes)
            attempts.append({"model": candidate, "ok": True, "format": fmt_or_reason})
            return {
                "ok": True,
                "model_used": candidate,
                "quality": norm_quality,
                "size": resolved_size,
                "output_path": str(out_path),
                "bytes": len(img_bytes),
                "format": fmt_or_reason,
                "elapsed_sec": round(time.monotonic() - t_start, 3),
                "fallback_triggered": idx > 0,
                "attempts": attempts,
                "error": None,
            }
        except Exception as exc:
            attempts.append(
                {
                    "model": candidate,
                    "ok": False,
                    "error": _sanitize_error(str(exc), resolved.api_key),
                }
            )

    last_err = attempts[-1]["error"] if attempts else "No image model configured"
    return {
        "ok": False,
        "model_used": "",
        "quality": norm_quality,
        "size": resolved_size,
        "output_path": str(out_path),
        "bytes": 0,
        "format": "",
        "elapsed_sec": round(time.monotonic() - t_start, 3),
        "fallback_triggered": len(attempts) > 1,
        "attempts": attempts,
        "error": last_err,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Local OpenAI-Images compatible client")
    parser.add_argument("--health", action="store_true", help="Check local image server health")
    parser.add_argument("--prompt", default=None, help="Image prompt text")
    parser.add_argument("--prompt-file", type=Path, default=None, help="Image prompt file")
    parser.add_argument("--out", type=Path, default=None, help="Output image path")
    parser.add_argument("--platform", default=None, help="Platform preset (x|xhs|sph|wechat)")
    parser.add_argument("--ratio", default=None, help="Aspect ratio preset (16:9|3:4|6:7|21:9|2.35:1|1:1)")
    parser.add_argument("--size", default=None, help="Explicit WxH pixel dimensions")
    parser.add_argument("--model", default=None, help="Explicit model ID override")
    parser.add_argument(
        "--quality",
        choices=("default", "high"),
        default="default",
        help="Quality tier: default (z-image-turbo) or high (qwen-image-2.1-uncensored)",
    )
    parser.add_argument("--no-fallback", action="store_true", help="Disable automatic fallback")
    parser.add_argument("--timeout", type=int, default=None, help="Request timeout in seconds")
    parser.add_argument("--json", action="store_true", help="Print structured JSON output")
    ns = parser.parse_args()

    if ns.health:
        info = check_image_health(timeout=ns.timeout or 5)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        sys.exit(0 if info.get("reachable") else 1)

    prompt_txt = ns.prompt
    if ns.prompt_file is not None:
        prompt_txt = ns.prompt_file.read_text(encoding="utf-8")
    if not prompt_txt:
        parser.error("Provide --prompt or --prompt-file (unless using --health)")
    if ns.out is None:
        parser.error("--out is required when generating an image")

    res = generate_image(
        prompt_txt,
        ns.out,
        platform=ns.platform,
        ratio=ns.ratio,
        size=ns.size,
        model=ns.model,
        quality=ns.quality,
        allow_fallback=not ns.no_fallback,
        timeout=ns.timeout,
    )

    if ns.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if res.get("ok"):
            print(f"[OK] {res['output_path']} ({res['model_used']}, {res['size']}, {res['bytes']} bytes)")
        else:
            print(res.get("error") or "Local image generation failed", file=sys.stderr)

    sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
