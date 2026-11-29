"""WeChat Official Account collector using Monid everyinfra:/wechat_oa/article_search + /article_detail."""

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
from collectors.monid_client import run_monid_endpoint, unwrap_items


def _fetch_article_detail(article_url: str, cfg: dict[str, Any]) -> str:
    if not article_url or "mp.weixin.qq.com" not in article_url:
        return ""
    ep = cfg.get("monid", {}).get("endpoints", {}).get("wechat_detail", {})
    res = run_monid_endpoint(
        provider=ep.get("provider", "everyinfra"),
        endpoint=ep.get("endpoint", "/wechat_oa/article_detail"),
        body={"url": article_url},
    )
    if not res["ok"] or not isinstance(res["data"], dict):
        return ""
    d = res["data"].get("result") or res["data"].get("data") or res["data"]
    if isinstance(d, dict):
        return str(d.get("content_text") or "").strip()
    return ""


def collect_wechat_for_window(
    queries: dict[str, list[str]],
    window_days: int,
    config: dict[str, Any] | None = None,
    enrich_top_n: int = 4,
) -> tuple[list[NormalizedItem], list[str]]:
    """Search WeChat Official Account articles inside window_days."""
    load_project_env()
    cfg = config or load_config()
    ep = cfg.get("monid", {}).get("endpoints", {}).get("wechat_search", {})
    now = datetime.now(timezone.utc)

    errors: list[str] = []
    candidates: list[NormalizedItem] = []

    flat_queries: list[tuple[str, str]] = []
    for bucket, q_list in queries.items():
        for q in q_list:
            flat_queries.append((bucket, q))

    for bucket, q in flat_queries[:3]:
        res = run_monid_endpoint(
            provider=ep.get("provider", "everyinfra"),
            endpoint=ep.get("endpoint", "/wechat_oa/article_search"),
            body={
                "keyword": q,
                "category": ep.get("category", "LATEST"),
                "limit": int(ep.get("limit", 20)),
            },
        )
        if not res["ok"]:
            errors.append(f"query '{q}': {res['error']}")
            continue

        for row in unwrap_items(res["data"]):
            dt = parse_timestamp(row.get("posted_at") or row.get("relative_time"))
            if dt and not is_within_window(dt, window_days, now=now):
                continue

            title = str(row.get("title") or "").strip()
            summary = str(row.get("summary") or "").strip()
            if is_low_value_entertainment(title, summary, cfg, min_chars=25):
                continue

            url = str(row.get("url") or "").strip()
            candidates.append(
                NormalizedItem(
                    platform="wechat",
                    source_id=str(row.get("id") or url or title),
                    title=title,
                    url=url,
                    author=str(row.get("account_name") or "unknown"),
                    published_at=to_iso_utc(dt),
                    language=detect_language(f"{title} {summary}"),
                    content_type="article",
                    body=summary or title,
                    top_comments=[],
                    metrics={},
                    window_days_hit=window_days,
                    query_bucket=bucket,
                    raw_meta={"kind": row.get("kind") or ""},
                )
            )

    if enrich_top_n > 0 and candidates:
        top_slice = deduplicate_and_diversify(candidates, max_total=enrich_top_n, max_per_author=2, max_single_type_ratio=1.0)
        for item in top_slice:
            full_text = _fetch_article_detail(item.url, cfg)
            if full_text and len(full_text) > len(item.body or ""):
                item.body = full_text[:8000]

    return candidates, errors


def run_progressive(
    idea: str,
    queries_json: str | None = None,
    max_items: int = 10,
    min_target: int = 4,
    windows: list[int] | None = None,
) -> dict[str, Any]:
    """Execute staircase time-window collection on WeChat OA."""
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
        items, errs = collect_wechat_for_window(queries, w, config=cfg)
        errors.extend(errs)
        all_items.extend(items)
        filtered = deduplicate_and_diversify(
            all_items,
            max_total=max_items,
            max_per_author=int(col_cfg.get("max_per_author", 2)),
            max_single_type_ratio=1.0,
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
            max_single_type_ratio=1.0,
            jaccard_threshold=float(col_cfg.get("jaccard_dedup_threshold", 0.72)),
        )

    return {
        "platform": "wechat",
        "ok": len(all_items) > 0 or not errors,
        "count": len(all_items),
        "window_days_hit": hit_window,
        "windows_tried": windows_tried,
        "errors": errors,
        "items": [x.to_dict() for x in all_items],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect WeChat Official Account articles.")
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
