"""Xiaohongshu (RedNote) collector using Monid everyinfra:/xiaohongshu/search + /xiaohongshu/note."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from typing import Any

from collectors.common import (
    NormalizedItem,
    deduplicate_and_diversify,
    detect_language,
    is_low_value_entertainment,
    is_within_window,
    load_config,
    load_project_env,
    parse_queries_arg,
    parse_timestamp,
    to_iso_utc,
)
from collectors.monid_client import run_monid_endpoint


def _map_date_range(window_days: int) -> str:
    if window_days <= 7:
        return "last_7_days"
    if window_days <= 30:
        return "last_30_days"
    return "last_6_months"


def _extract_note_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for k in ("result", "output", "data", "items", "notes", "results"):
            val = payload.get(k)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
            if isinstance(val, dict):
                nested = _extract_note_list(val)
                if nested:
                    return nested
    return []


def _fetch_note_detail(note_url: str, cfg: dict[str, Any]) -> dict[str, Any]:
    ep = cfg.get("monid", {}).get("endpoints", {}).get("xhs_detail", {})
    res = run_monid_endpoint(
        provider=ep.get("provider", "everyinfra"),
        endpoint=ep.get("endpoint", "/xiaohongshu/note"),
        body={"url": note_url},
    )
    if not res["ok"] or not isinstance(res["data"], dict):
        return {}
    d = res["data"]
    return d.get("result") or d.get("data") or d


def collect_xhs_for_window(
    queries: dict[str, list[str]],
    window_days: int,
    config: dict[str, Any] | None = None,
    enrich_top_n: int = 5,
) -> tuple[list[NormalizedItem], list[str]]:
    """Search Xiaohongshu notes in date_range and filter locally by posted_at."""
    load_project_env()
    cfg = config or load_config()
    ep = cfg.get("monid", {}).get("endpoints", {}).get("xhs_search", {})
    provider = ep.get("provider", "everyinfra")
    endpoint = ep.get("endpoint", "/xiaohongshu/search")
    date_range = _map_date_range(window_days)
    now = datetime.now(timezone.utc)

    errors: list[str] = []
    candidates: list[NormalizedItem] = []

    flat_queries: list[tuple[str, str]] = []
    for bucket, q_list in queries.items():
        for q in q_list:
            flat_queries.append((bucket, q))

    for bucket, q in flat_queries[:3]:
        res = run_monid_endpoint(
            provider=provider,
            endpoint=endpoint,
            body={
                "keyword": q,
                "date_range": date_range,
                "sort": ep.get("sort", "newest"),
                "content_type": "all",
            },
        )
        if not res["ok"]:
            errors.append(f"query '{q}': {res['error']}")
            continue

        for row in _extract_note_list(res["data"]):
            if row.get("is_goods_note") or row.get("is_cooperation_note"):
                continue
            dt = parse_timestamp(row.get("posted_at") or row.get("updated_at"))
            if dt and not is_within_window(dt, window_days, now=now):
                continue

            note_id = str(row.get("id") or "")
            note_url = str(row.get("url") or "").strip()
            title = str(row.get("title") or "").strip()
            text = str(row.get("text") or "").strip()
            if is_low_value_entertainment(title, text, cfg, min_chars=20):
                continue

            is_video = bool(row.get("is_video"))
            candidates.append(
                NormalizedItem(
                    platform="xiaohongshu",
                    source_id=note_id or note_url,
                    title=title or text[:50],
                    url=note_url,
                    author=str(row.get("author_name") or row.get("author_id") or "unknown"),
                    published_at=to_iso_utc(dt),
                    language=detect_language(f"{title} {text}"),
                    content_type="video_note" if is_video else "image_note",
                    body=text,
                    top_comments=[],
                    metrics={
                        "likes": int(row.get("like_count") or 0),
                        "collects": int(row.get("collect_count") or 0),
                        "comments": int(row.get("comment_count") or 0),
                        "shares": int(row.get("share_count") or 0),
                    },
                    window_days_hit=window_days,
                    query_bucket=bucket,
                    raw_meta={
                        "is_video": is_video,
                        "video_url": row.get("video_url") or "",
                        "duration_sec": row.get("duration_sec") or row.get("duration_seconds") or 0,
                    },
                )
            )

    # Enrich top N notes with full text body (if truncated excerpt)
    if enrich_top_n > 0 and candidates:
        col_cfg = cfg.get("collection", {})
        top_slice = deduplicate_and_diversify(
            candidates,
            max_total=enrich_top_n,
            max_per_author=int(col_cfg.get("max_per_author", 2)),
            max_single_type_ratio=float(col_cfg.get("max_single_type_ratio", 0.5)),
        )
        for item in top_slice:
            if item.url and len(item.body or "") < 260:
                detail = _fetch_note_detail(item.url, cfg)
                full_text = str(detail.get("text") or "").strip()
                if len(full_text) > len(item.body or ""):
                    item.body = full_text
                if detail.get("tags"):
                    item.raw_meta["tags"] = detail["tags"]

    return candidates, errors


def run_progressive(
    idea: str,
    queries_json: str | None = None,
    max_items: int = 10,
    min_target: int = 4,
    windows: list[int] | None = None,
) -> dict[str, Any]:
    """Execute staircase time-window collection on Xiaohongshu."""
    cfg = load_config()
    col_cfg = cfg.get("collection", {})
    win_list = windows or col_cfg.get("windows_days", [7, 15, 30, 90, 180])
    queries = parse_queries_arg(idea, queries_json)

    all_items: list[NormalizedItem] = []
    errors: list[str] = []
    windows_tried: list[int] = []
    hit_window = win_list[-1]

    for w in win_list:
        windows_tried.append(w)
        items, errs = collect_xhs_for_window(queries, w, config=cfg)
        errors.extend(errs)
        all_items.extend(items)
        filtered = deduplicate_and_diversify(
            all_items,
            max_total=max_items,
            max_per_author=int(col_cfg.get("max_per_author", 2)),
            max_single_type_ratio=float(col_cfg.get("max_single_type_ratio", 0.5)),
            jaccard_threshold=float(col_cfg.get("jaccard_dedup_threshold", 0.72)),
        )
        if len(filtered) >= min_target:
            hit_window = w
            all_items = filtered
            break
    else:
        all_items = deduplicate_and_diversify(
            all_items,
            max_total=max_items,
            max_per_author=int(col_cfg.get("max_per_author", 2)),
            max_single_type_ratio=float(col_cfg.get("max_single_type_ratio", 0.5)),
            jaccard_threshold=float(col_cfg.get("jaccard_dedup_threshold", 0.72)),
        )

    return {
        "platform": "xiaohongshu",
        "ok": len(all_items) > 0 or not errors,
        "count": len(all_items),
        "window_days_hit": hit_window,
        "windows_tried": windows_tried,
        "errors": errors,
        "items": [x.to_dict() for x in all_items],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect Xiaohongshu notes.")
    parser.add_argument("--idea", required=True)
    parser.add_argument("--queries-json", default=None)
    parser.add_argument("--window-days", type=int, default=None)
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()

    win = [args.window_days] if args.window_days else None
    result = run_progressive(args.idea, args.queries_json, max_items=args.limit, windows=win)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
