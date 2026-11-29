"""Reddit English collector using Monid everyinfra:/reddit/search + anyapi:/reddit.post_comments."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from typing import Any

import requests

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


def _fallback_reddit_public_search(keyword: str, limit: int = 15) -> list[dict[str, Any]]:
    """Read-only fallback via Reddit JSON endpoint for >30d window when Monid search is 1-month capped."""
    try:
        resp = requests.get(
            "https://www.reddit.com/search.json",
            params={"q": keyword, "sort": "top", "t": "year", "limit": limit},
            headers={"User-Agent": "ContentFactoryResearch/1.0"},
            timeout=15,
        )
        if resp.status_code != 200:
            return []
        children = ((resp.json().get("data") or {}).get("children")) or []
        out = []
        for ch in children:
            d = ch.get("data") or {}
            permalink = d.get("permalink") or ""
            out.append(
                {
                    "id": d.get("id") or "",
                    "url": f"https://www.reddit.com{permalink}" if permalink else d.get("url", ""),
                    "title": d.get("title") or "",
                    "text": d.get("selftext") or "",
                    "author_username": d.get("author") or "unknown",
                    "community": d.get("subreddit_name_prefixed") or d.get("subreddit") or "",
                    "like_count": int(d.get("score") or 0),
                    "comment_count": int(d.get("num_comments") or 0),
                    "posted_at": d.get("created_utc"),
                }
            )
        return out
    except Exception:
        return []


def _fetch_top_comments(post_url: str, cfg: dict[str, Any], top_k: int = 8) -> list[dict[str, Any]]:
    if not post_url:
        return []
    ep = cfg.get("monid", {}).get("endpoints", {}).get("reddit_comments", {})
    res = run_monid_endpoint(
        provider=ep.get("provider", "anyapi"),
        endpoint=ep.get("endpoint", "/reddit.post_comments"),
        body={"url": post_url, "route": ep.get("route", "bison")},
    )
    if not res["ok"]:
        return []
    comments = unwrap_items(res["data"])
    cleaned = []
    for c in comments:
        body = str(c.get("body") or "").strip()
        if not body or body in ("[deleted]", "[removed]") or len(body) < 15:
            continue
        cleaned.append(
            {
                "author": str(c.get("author") or "unknown"),
                "score": int(c.get("score") or 0),
                "body": body[:600],
            }
        )
    cleaned.sort(key=lambda x: x["score"], reverse=True)
    return cleaned[:top_k]


def collect_reddit_for_window(
    queries: dict[str, list[str]],
    window_days: int,
    config: dict[str, Any] | None = None,
    comments_top_posts: int = 5,
) -> tuple[list[NormalizedItem], list[str]]:
    """Search English Reddit posts and fetch top comments for selected threads."""
    load_project_env()
    cfg = config or load_config()
    ep = cfg.get("monid", {}).get("endpoints", {}).get("reddit_search", {})
    now = datetime.now(timezone.utc)

    errors: list[str] = []
    candidates: list[NormalizedItem] = []

    en_queries: list[tuple[str, str]] = []
    for bucket, q_list in queries.items():
        for q in q_list:
            if detect_language(q) != "zh":
                en_queries.append((bucket, q))
    if not en_queries:
        for bucket, q_list in queries.items():
            for q in q_list:
                en_queries.append((bucket, q))

    for bucket, q in en_queries[:3]:
        rows: list[dict[str, Any]] = []
        if window_days <= 30:
            res = run_monid_endpoint(
                provider=ep.get("provider", "everyinfra"),
                endpoint=ep.get("endpoint", "/reddit/search"),
                body={"keyword": q, "sort": ep.get("sort", "relevance"), "limit": int(ep.get("limit", 20))},
            )
            if res["ok"]:
                rows = unwrap_items(res["data"])
            else:
                errors.append(f"query '{q}': {res['error']}")
                rows = _fallback_reddit_public_search(q)
        else:
            rows = _fallback_reddit_public_search(q)

        for row in rows:
            dt = parse_timestamp(row.get("posted_at"))
            if dt and not is_within_window(dt, window_days, now=now):
                continue

            title = str(row.get("title") or "").strip()
            body = str(row.get("text") or "").strip()
            if detect_language(f"{title} {body}") == "zh":
                continue
            if is_low_value_entertainment(title, body or title, cfg, min_chars=25):
                continue

            post_url = str(row.get("url") or "").strip()
            candidates.append(
                NormalizedItem(
                    platform="reddit",
                    source_id=str(row.get("id") or post_url),
                    title=title,
                    url=post_url,
                    author=str(row.get("author_username") or "unknown"),
                    published_at=to_iso_utc(dt),
                    language="en",
                    content_type="discussion",
                    body=body or title,
                    top_comments=[],
                    metrics={
                        "likes": int(row.get("like_count") or 0),
                        "comments": int(row.get("comment_count") or 0),
                    },
                    window_days_hit=window_days,
                    query_bucket=bucket,
                    raw_meta={"community": row.get("community") or "", "flair": row.get("flair") or ""},
                )
            )

    if comments_top_posts > 0 and candidates:
        top_slice = deduplicate_and_diversify(candidates, max_total=comments_top_posts, max_per_author=2)
        for item in top_slice:
            if item.url and int(item.metrics.get("comments", 0)) > 0:
                item.top_comments = _fetch_top_comments(item.url, cfg)

    return candidates, errors


def run_progressive(
    idea: str,
    queries_json: str | None = None,
    max_items: int = 10,
    min_target: int = 4,
    windows: list[int] | None = None,
) -> dict[str, Any]:
    """Execute staircase time-window collection on Reddit."""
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
        items, errs = collect_reddit_for_window(queries, w, config=cfg)
        errors.extend(errs)
        all_items.extend(items)
        filtered = deduplicate_and_diversify(
            all_items,
            max_total=max_items,
            max_per_author=int(col_cfg.get("max_per_author", 2)),
            max_single_type_ratio=1.0,  # Reddit posts are predominantly discussions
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
        "platform": "reddit",
        "ok": len(all_items) > 0 or not errors,
        "count": len(all_items),
        "window_days_hit": hit_window,
        "windows_tried": windows_tried,
        "errors": errors,
        "items": [x.to_dict() for x in all_items],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect English Reddit posts and top comments.")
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
