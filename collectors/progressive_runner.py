"""Concurrent 6-platform progressive collection orchestrator."""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from collectors import (
    github_collector,
    reddit_collector,
    wechat_collector,
    x_collector,
    xhs_collector,
    youtube_collector,
)
from collectors.common import get_output_dir, load_config, load_project_env

COLLECTORS: dict[str, Callable[..., dict[str, Any]]] = {
    "x": x_collector.run_progressive,
    "xiaohongshu": xhs_collector.run_progressive,
    "reddit": reddit_collector.run_progressive,
    "wechat": wechat_collector.run_progressive,
    "youtube": youtube_collector.run_progressive,
    "github": github_collector.run_progressive,
}


def make_run_id(slug: str) -> str:
    clean = re.sub(r'[\\/:*?"<>|\s]+', "_", (slug or "topic").strip()).strip("_")[:48] or "topic"
    date_prefix = datetime.now().strftime("%Y%m%d")
    return clean if clean.startswith(date_prefix) else f"{date_prefix}_{clean}"


def run_all_collectors(
    idea: str,
    run_id: str,
    queries_json: str | None = None,
    platforms: list[str] | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Run selected platform collectors in parallel and persist 01_raw JSON files."""
    load_project_env()
    cfg = load_config()
    col_cfg = cfg.get("collection", {})
    max_items = int(col_cfg.get("max_per_platform", 10))
    min_target = int(col_cfg.get("min_target_per_platform", 4))
    windows = col_cfg.get("windows_days", [7, 15, 30, 90, 180])

    selected = [p for p in (platforms or list(COLLECTORS.keys())) if p in COLLECTORS]
    raw_dir = out_dir or (get_output_dir("briefs", run_id, cfg) / "01_raw")
    raw_dir.mkdir(parents=True, exist_ok=True)

    results: dict[str, dict[str, Any]] = {}

    def _run_one(name: str) -> tuple[str, dict[str, Any]]:
        try:
            res = COLLECTORS[name](
                idea=idea,
                queries_json=queries_json,
                max_items=max_items,
                min_target=min_target,
                windows=windows,
            )
        except Exception as exc:
            res = {
                "platform": name,
                "ok": False,
                "count": 0,
                "window_days_hit": None,
                "windows_tried": [],
                "errors": [str(exc)],
                "items": [],
            }
        (raw_dir / f"{name}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        return name, res

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(selected)))) as pool:
        futures = {pool.submit(_run_one, name): name for name in selected}
        for fut in as_completed(futures):
            name, res = fut.result()
            results[name] = res

    summary = {
        "run_id": run_id,
        "idea": idea,
        "raw_dir": str(raw_dir),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "platforms": {
            name: {
                "ok": r.get("ok"),
                "count": r.get("count", 0),
                "window_days_hit": r.get("window_days_hit"),
                "windows_tried": r.get("windows_tried", []),
                "errors": r.get("errors", []),
                "file": str(raw_dir / f"{name}.json"),
            }
            for name, r in results.items()
        },
        "total_items": sum(int(r.get("count", 0)) for r in results.values()),
    }
    (raw_dir / "collection_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run progressive multi-platform collection.")
    parser.add_argument("--idea", required=True)
    parser.add_argument("--slug", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--queries-json", default=None)
    parser.add_argument("--platforms", default=None, help="Comma-separated platform names")
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args()

    run_id = args.run_id or make_run_id(args.slug or args.idea)
    platforms = [p.strip() for p in args.platforms.split(",") if p.strip()] if args.platforms else None
    out_dir = Path(args.out_dir) if args.out_dir else None

    summary = run_all_collectors(
        idea=args.idea,
        run_id=run_id,
        queries_json=args.queries_json,
        platforms=platforms,
        out_dir=out_dir,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
