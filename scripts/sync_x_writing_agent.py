"""Read-only hot sync for zxy99nvcqk-tech/x-writing-agent."""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO_URL = "https://github.com/zxy99nvcqk-tech/x-writing-agent.git"
DEFAULT_BRANCH = "master"


def build_auth_header(pat: str) -> str:
    token = base64.b64encode(f"x-access-token:{pat}".encode("utf-8")).decode("ascii")
    return f"Authorization: Basic {token}"


def run_git(args: list[str], cwd: Path | None = None, pat: str | None = None) -> subprocess.CompletedProcess[str]:
    cmd = ["git"]
    if pat:
        cmd.extend(["-c", f"http.extraHeader={build_auth_header(pat)}"])
    cmd.extend(args)
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def sync_repo(project_root: Path, branch: str = DEFAULT_BRANCH) -> dict:
    load_dotenv(project_root / ".env")
    pat = os.environ.get("GITHUB_X_WRITING_PAT", "").strip()
    if not pat:
        raise RuntimeError("Missing GITHUB_X_WRITING_PAT in .env")

    target_dir = project_root / "vendor" / "x-writing-agent"
    target_dir.parent.mkdir(parents=True, exist_ok=True)

    if not (target_dir / ".git").exists():
        res = run_git(
            ["clone", "--depth", "1", "--branch", branch, REPO_URL, str(target_dir)],
            pat=pat,
        )
        action = "clone"
    else:
        res = run_git(["fetch", "origin", branch, "--depth", "1"], cwd=target_dir, pat=pat)
        if res.returncode == 0:
            reset_res = run_git(["reset", "--hard", f"origin/{branch}"], cwd=target_dir)
            if reset_res.returncode != 0:
                res = reset_res
        action = "pull"

    if res.returncode != 0:
        safe_err = (res.stderr or res.stdout or "").replace(pat, "***")
        raise RuntimeError(f"git {action} failed: {safe_err.strip()}")

    log_res = run_git(["log", "-1", "--format=%H|%cI|%s"], cwd=target_dir)
    commit_hash, commit_date, commit_msg = ("", "", "")
    if log_res.returncode == 0 and "|" in log_res.stdout:
        parts = log_res.stdout.strip().split("|", 2)
        if len(parts) == 3:
            commit_hash, commit_date, commit_msg = parts

    corpus_dir = target_dir / "corpus"
    corpus_files = []
    if corpus_dir.exists():
        for p in sorted(corpus_dir.rglob("*")):
            if p.is_file():
                corpus_files.append(str(p.relative_to(target_dir)).replace("\\", "/"))

    return {
        "status": "ok",
        "action": action,
        "target_dir": str(target_dir),
        "branch": branch,
        "commit": commit_hash,
        "committed_at": commit_date,
        "subject": commit_msg,
        "corpus_count": len(corpus_files),
        "corpus_files": corpus_files,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync private x-writing-agent repository (read-only).")
    parser.add_argument(
        "--project-root",
        default=str(Path(__file__).resolve().parents[1]),
        help="Path to content-factory root",
    )
    parser.add_argument("--branch", default=DEFAULT_BRANCH)
    parser.add_argument("--json", action="store_true", help="Print JSON result")
    args = parser.parse_args()

    try:
        result = sync_repo(Path(args.project_root), branch=args.branch)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(
                f"[OK] {result['action']} x-writing-agent @ {result['commit'][:8]} "
                f"({result['committed_at']}) | corpus={result['corpus_count']}"
            )
            for item in result["corpus_files"][:20]:
                print(f"  - {item}")
        return 0
    except Exception as exc:
        if args.json:
            print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
