"""Wrapper around Monid CLI (`monid run`) with retries and clean JSON parsing."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from typing import Any


def _find_monid_cmd() -> list[str]:
    exe = shutil.which("monid")
    if exe:
        return [exe]
    appdata = os.environ.get("APPDATA", "")
    candidate = os.path.join(appdata, "npm", "monid.cmd")
    if os.path.exists(candidate):
        return [candidate]
    npx = shutil.which("npx")
    if npx:
        return [npx, "monid"]
    raise RuntimeError("Monid CLI not found on PATH. Run `npm install -g @monid-ai/cli`.")


def run_monid_endpoint(
    provider: str,
    endpoint: str,
    body: dict[str, Any] | None = None,
    query_params: dict[str, Any] | None = None,
    path_params: dict[str, Any] | None = None,
    timeout_sec: int = 90,
    retries: int = 1,
) -> dict[str, Any]:
    """Execute a Monid endpoint synchronously (`--wait --json`) and return structured status."""
    base_cmd = _find_monid_cmd()
    cmd = [*base_cmd, "run", "-p", provider, "-e", endpoint, "--wait", "--json"]
    if body is not None:
        cmd.extend(["-i", json.dumps(body, ensure_ascii=False)])
    if query_params is not None:
        cmd.extend(["--query", json.dumps(query_params, ensure_ascii=False)])
    if path_params is not None:
        cmd.extend(["--path", json.dumps(path_params, ensure_ascii=False)])

    use_shell = base_cmd[0].lower().endswith((".cmd", ".bat"))
    last_err = ""

    for attempt in range(retries + 1):
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
                shell=use_shell,
            )
        except subprocess.TimeoutExpired:
            last_err = f"timeout after {timeout_sec}s"
            continue

        raw_out = (proc.stdout or "").strip()
        raw_err = (proc.stderr or "").strip()

        parsed: Any = None
        if raw_out:
            try:
                parsed = json.loads(raw_out)
            except json.JSONDecodeError:
                # Some CLI outputs prefix logs before JSON
                idx = raw_out.find("{")
                if idx >= 0:
                    try:
                        parsed = json.loads(raw_out[idx:])
                    except json.JSONDecodeError:
                        parsed = None

        if proc.returncode == 0 and parsed is not None and not (isinstance(parsed, dict) and parsed.get("error")):
            return {"ok": True, "provider": provider, "endpoint": endpoint, "data": parsed, "error": None}

        if isinstance(parsed, dict) and parsed.get("error"):
            err_obj = parsed["error"]
            last_err = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
        else:
            last_err = raw_err or raw_out or f"exit code {proc.returncode}"

        if attempt < retries and ("ECONNRESET" in last_err or "NETWORK_ERROR" in last_err or "timeout" in last_err):
            time.sleep(1.5)
            continue
        break

    return {"ok": False, "provider": provider, "endpoint": endpoint, "data": None, "error": last_err}


def unwrap_items(payload: Any) -> list[dict[str, Any]]:
    """Extract list of records from varying Monid provider response envelopes."""
    if payload is None:
        return []
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return []

    # Monid `run --json` often wraps output in `result` / `data` / `output`
    for key in ("result", "output", "data", "items", "results", "notes", "articles", "tweets", "posts", "comments"):
        val = payload.get(key)
        if isinstance(val, list):
            return [x for x in val if isinstance(x, dict)]
        if isinstance(val, dict):
            nested = unwrap_items(val)
            if nested:
                return nested
    return []
