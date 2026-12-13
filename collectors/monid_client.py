"""Wrapper around Monid CLI (`monid run`) with retries and clean JSON parsing."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from typing import Any


def _is_executable_file(path_str: str) -> bool:
    if not path_str or not os.path.isfile(path_str):
        return False
    if os.name == "nt":
        return True
    return os.access(path_str, os.X_OK)


def _find_monid_cmd() -> list[str]:
    exe = shutil.which("monid")
    if exe and _is_executable_file(exe):
        return [exe]
    candidates = [
        os.path.join(os.environ.get("APPDATA", ""), "npm", "monid.cmd"),
        "/opt/homebrew/bin/monid",
        "/usr/local/bin/monid",
        os.path.expanduser("~/.npm-global/bin/monid"),
    ]
    non_exec_found: list[str] = []
    for candidate in candidates:
        if not candidate or not os.path.isfile(candidate):
            continue
        if _is_executable_file(candidate):
            return [candidate]
        non_exec_found.append(candidate)
    if non_exec_found:
        raise RuntimeError(
            f"检测到 monid 文件但缺少可执行权限：{', '.join(non_exec_found)}。"
            f"请先执行 `chmod +x {non_exec_found[0]}` 后重试。"
        )
    raise RuntimeError(
        "未检测到 monid CLI（Monid 采集工具未安装或不在 PATH 中）。"
        "如需采集 X / 小红书 / Reddit / 微信公众号，请先手动执行：`npm install -g @monid-ai/cli`。"
    )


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
    try:
        base_cmd = _find_monid_cmd()
    except RuntimeError as exc:
        return {"ok": False, "provider": provider, "endpoint": endpoint, "data": None, "error": str(exc)}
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
        except OSError as exc:
            return {
                "ok": False,
                "provider": provider,
                "endpoint": endpoint,
                "data": None,
                "error": f"执行 monid CLI 失败（{type(exc).__name__}）: {exc}",
            }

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
