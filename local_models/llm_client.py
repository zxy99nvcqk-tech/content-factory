"""OpenAI-compatible local LLM client (MLX / llama.cpp / vLLM) with role routing & fallback."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import requests

from local_models.config import LocalLLMConfig, resolve_local_llm_config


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


def strip_think_blocks(text: str) -> str:
    """Strip <think>...</think> reasoning blocks returned by reasoning models."""
    if not text:
        return ""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*<think>[\s\S]*$", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _primary_model_for_role(cfg: LocalLLMConfig, role: str) -> str:
    r = (role or "copywriting").strip().lower()
    if r == "analysis":
        return cfg.analysis_model
    if r == "routing":
        return cfg.routing_model
    return cfg.default_model


def _candidate_models(
    cfg: LocalLLMConfig,
    role: str,
    explicit_model: str | None,
    allow_fallback: bool,
) -> list[str]:
    candidates: list[str] = []
    if explicit_model and explicit_model.strip():
        candidates.append(explicit_model.strip())
        if allow_fallback:
            for fb in cfg.fallback_order.get(role, [cfg.default_model, cfg.analysis_model]):
                if fb and fb not in candidates:
                    candidates.append(fb)
        return candidates

    primary = _primary_model_for_role(cfg, role)
    if primary:
        candidates.append(primary)
    if allow_fallback:
        for fb in cfg.fallback_order.get(role, [cfg.default_model, cfg.analysis_model]):
            if fb and fb not in candidates:
                candidates.append(fb)
    return candidates


def check_llm_health(
    cfg: LocalLLMConfig | None = None,
    timeout: int = 5,
) -> dict[str, Any]:
    """Probe local LLM /models endpoint without leaking credentials."""
    resolved = cfg or resolve_local_llm_config()
    configured_models: list[str] = []
    for m in (resolved.default_model, resolved.analysis_model, resolved.routing_model):
        if m and m not in configured_models:
            configured_models.append(m)

    result: dict[str, Any] = {
        "configured": bool(resolved.base_url),
        "api_key_set": bool(resolved.api_key),
        "base_url": resolved.base_url,
        "reachable": False,
        "default_model": resolved.default_model,
        "configured_models": configured_models,
        "models_available": [],
        "missing_models": [],
        "error": None,
    }
    if not resolved.base_url:
        result["error"] = "Missing LOCAL_LLM_BASE_URL"
        return result

    url = f"{resolved.base_url}/models"
    try:
        resp = requests.get(
            url,
            headers=_build_headers(resolved.api_key, is_json=False),
            timeout=timeout,
        )
        if resp.status_code != 200:
            result["error"] = _sanitize_error(
                f"HTTP {resp.status_code}: {resp.text[:240]}",
                resolved.api_key,
            )
            return result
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
        if available:
            avail_lower = {a.lower() for a in available}
            result["missing_models"] = [
                m for m in configured_models if m.lower() not in avail_lower
            ]
        return result
    except Exception as exc:
        result["error"] = _sanitize_error(str(exc), resolved.api_key)
        return result


def chat(
    prompt: str,
    *,
    system: str | None = None,
    role: str = "copywriting",
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: int | None = None,
    allow_fallback: bool = True,
    strip_think: bool = True,
    response_format: dict[str, Any] | None = None,
    cfg: LocalLLMConfig | None = None,
) -> dict[str, Any]:
    """Call OpenAI-compatible /chat/completions with role-based routing and fallback."""
    resolved = cfg or resolve_local_llm_config()
    norm_role = (role or "copywriting").strip().lower()
    candidates = _candidate_models(resolved, norm_role, model, allow_fallback)
    temp = (
        float(temperature)
        if temperature is not None
        else float(resolved.temperatures.get(norm_role, 0.7))
    )
    req_timeout = int(timeout if timeout is not None else resolved.timeout_sec)

    messages: list[dict[str, str]] = []
    if system and system.strip():
        messages.append({"role": "system", "content": system.strip()})
    messages.append({"role": "user", "content": prompt})

    url = f"{resolved.base_url}/chat/completions"
    headers = _build_headers(resolved.api_key, is_json=True)
    attempts: list[dict[str, Any]] = []
    t_start = time.monotonic()

    for idx, candidate in enumerate(candidates):
        payload: dict[str, Any] = {
            "model": candidate,
            "messages": messages,
            "temperature": temp,
        }
        if max_tokens is not None:
            payload["max_tokens"] = int(max_tokens)
        if response_format is not None:
            payload["response_format"] = response_format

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

            data = resp.json()
            choices = data.get("choices") or []
            raw_content = ""
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                raw_content = str(msg.get("content") or choices[0].get("text") or "")

            final_content = strip_think_blocks(raw_content) if strip_think else raw_content.strip()
            if not final_content:
                attempts.append({"model": candidate, "ok": False, "error": "Empty model response"})
                continue

            attempts.append({"model": candidate, "ok": True})
            return {
                "ok": True,
                "model_used": candidate,
                "role": norm_role,
                "content": final_content,
                "raw_content": raw_content,
                "usage": data.get("usage") or {},
                "elapsed_sec": round(time.monotonic() - t_start, 3),
                "fallback_triggered": idx > 0,
                "attempts": attempts,
            }
        except Exception as exc:
            attempts.append(
                {
                    "model": candidate,
                    "ok": False,
                    "error": _sanitize_error(str(exc), resolved.api_key),
                }
            )

    last_err = attempts[-1]["error"] if attempts else "No candidate models configured"
    return {
        "ok": False,
        "model_used": "",
        "role": norm_role,
        "content": "",
        "raw_content": "",
        "usage": {},
        "elapsed_sec": round(time.monotonic() - t_start, 3),
        "fallback_triggered": len(attempts) > 1,
        "attempts": attempts,
        "error": last_err,
    }


def _extract_json_text(raw: str) -> str:
    txt = (raw or "").strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", txt, flags=re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
    start_obj = txt.find("{")
    start_arr = txt.find("[")
    starts = [i for i in (start_obj, start_arr) if i >= 0]
    if starts:
        first = min(starts)
        opener = txt[first]
        closer = "}" if opener == "{" else "]"
        last = txt.rfind(closer)
        if last > first:
            return txt[first : last + 1]
    return txt


def chat_json(
    prompt: str,
    *,
    system: str | None = None,
    role: str = "routing",
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: int | None = None,
    allow_fallback: bool = True,
    cfg: LocalLLMConfig | None = None,
) -> dict[str, Any]:
    """Call local LLM and parse JSON output cleanly."""
    res = chat(
        prompt,
        system=system,
        role=role,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
        allow_fallback=allow_fallback,
        strip_think=True,
        response_format={"type": "json_object"},
        cfg=cfg,
    )
    if not res.get("ok"):
        return {**res, "data": None}

    candidate_txt = _extract_json_text(res["content"])
    try:
        parsed = json.loads(candidate_txt)
        return {**res, "data": parsed}
    except json.JSONDecodeError as exc:
        return {
            **res,
            "ok": False,
            "data": None,
            "error": f"Invalid JSON from model {res.get('model_used')}: {exc}",
        }


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Local LLM OpenAI-compatible client")
    parser.add_argument("--health", action="store_true", help="Check local LLM endpoint health")
    parser.add_argument(
        "--role",
        choices=("copywriting", "analysis", "routing"),
        default="copywriting",
        help="Model role preset",
    )
    parser.add_argument("--model", default=None, help="Explicit model ID override")
    parser.add_argument("--system", default=None, help="System prompt text")
    parser.add_argument("--system-file", type=Path, default=None, help="System prompt file")
    parser.add_argument("--prompt", default=None, help="User prompt text")
    parser.add_argument("--prompt-file", type=Path, default=None, help="User prompt file")
    parser.add_argument("--out", type=Path, default=None, help="Atomic output file path")
    parser.add_argument("--temperature", type=float, default=None, help="Temperature override")
    parser.add_argument("--max-tokens", type=int, default=None, help="Max tokens")
    parser.add_argument("--timeout", type=int, default=None, help="Request timeout in seconds")
    parser.add_argument("--no-fallback", action="store_true", help="Disable model fallback")
    parser.add_argument("--keep-think", action="store_true", help="Keep <think> blocks")
    parser.add_argument("--json", action="store_true", help="Print structured JSON output")
    ns = parser.parse_args()

    if ns.health:
        info = check_llm_health(timeout=ns.timeout or 5)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        sys.exit(0 if info.get("reachable") else 1)

    system_txt = ns.system
    if ns.system_file is not None:
        system_txt = ns.system_file.read_text(encoding="utf-8")

    prompt_txt = ns.prompt
    if ns.prompt_file is not None:
        prompt_txt = ns.prompt_file.read_text(encoding="utf-8")
    if not prompt_txt:
        parser.error("Provide --prompt or --prompt-file (unless using --health)")

    res = chat(
        prompt_txt,
        system=system_txt,
        role=ns.role,
        model=ns.model,
        temperature=ns.temperature,
        max_tokens=ns.max_tokens,
        timeout=ns.timeout,
        allow_fallback=not ns.no_fallback,
        strip_think=not ns.keep_think,
    )

    if ns.out is not None and res.get("ok"):
        _atomic_write_text(ns.out, res["content"])

    if ns.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if res.get("ok"):
            print(res["content"])
        else:
            print(res.get("error") or "Local LLM request failed", file=sys.stderr)

    sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
