"""X (Twitter) collector using Monid anyapi:/twitter.search + x-article-fetch / FxTwitter."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from collectors.common import (
    PROJECT_ROOT,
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

X_ARTICLE_FETCH_SCRIPT = PROJECT_ROOT / "vendor" / "x-article-fetch" / "scripts" / "x_article_fetch.py"


def _extract_status_id(url: str) -> str:
    m = re.search(r"/status/(\d+)", url or "")
    return m.group(1) if m else ""


def _fetch_article_via_vendor(tweet_url: str) -> tuple[str, str]:
    """Try free vendor x_article_fetch.py first; fallback to api.fxtwitter.com."""
    if X_ARTICLE_FETCH_SCRIPT.exists() and tweet_url:
        try:
            proc = subprocess.run(
                [sys.executable, str(X_ARTICLE_FETCH_SCRIPT), tweet_url],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=35,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                out_path = Path(proc.stdout.strip().splitlines()[-1].strip())
                if out_path.exists():
                    content = out_path.read_text(encoding="utf-8", errors="replace")
                    lines = content.splitlines()
                    title = ""
                    body = content
                    if lines and lines[0].startswith("TITLE:"):
                        title = lines[0][6:].strip()
                        body = "\n".join(lines[1:]).strip()
                    if len(body) > 80:
                        return title, body
        except Exception:
            pass

    status_id = _extract_status_id(tweet_url)
    if not status_id:
        return "", ""
    try:
        resp = requests.get(
            f"https://api.fxtwitter.com/2/status/{status_id}",
            headers={"User-Agent": "ContentFactory/1.0"},
            timeout=15,
        )
        if resp.status_code == 200:
            data = resp.json()
            tweet = data.get("tweet") or data.get("status") or {}
            article = tweet.get("article") or {}
            blocks = ((article.get("content") or {}).get("blocks")) or []
            if blocks:
                body = "\n\n".join(str(b.get("text") or "") for b in blocks if b.get("text")).strip()
                return str(article.get("title") or "").strip(), body
            if tweet.get("text"):
                return "", str(tweet.get("text")).strip()
    except Exception:
        pass
    return "", ""


def collect_x_for_window(
    queries: dict[str, list[str]],
    window_days: int,
    config: dict[str, Any] | None = None,
    enrich_articles: bool = True,
) -> tuple[list[NormalizedItem], list[str]]:
    """Run X search across categorized queries inside a given day window."""
    load_project_env()
    cfg = config or load_config()
    ep = cfg.get("monid", {}).get("endpoints", {}).get("x_search", {})
    provider = ep.get("provider", "anyapi")
    endpoint = ep.get("endpoint", "/twitter.search")
    route = ep.get("route", "lynx")
    query_type = ep.get("queryType", "Latest")

    now = datetime.now(timezone.utc)
    since_epoch = int((now - timedelta(days=window_days)).timestamp())
    until_epoch = int(now.timestamp())

    errors: list[str] = []
    candidates: list[NormalizedItem] = []

    # Build ~70% en, ~30% zh search passes across buckets
    search_jobs: list[tuple[str, str, str]] = []
    for bucket, q_list in queries.items():
        for q in q_list:
            lang = detect_language(q)
            if lang == "zh":
                search_jobs.append((bucket, q, "zh"))
            else:
                search_jobs.append((bucket, q, "en"))
                search_jobs.append((bucket, f"{q} lang:zh", "zh"))

    # Deduplicate jobs while capping API calls
    seen_jobs: set[str] = set()
    filtered_jobs: list[tuple[str, str, str]] = []
    for bucket, q, lang_hint in search_jobs:
        key = q.strip().lower()
        if key not in seen_jobs:
            seen_jobs.add(key)
            filtered_jobs.append((bucket, q, lang_hint))

    for bucket, raw_q, lang_hint in filtered_jobs[:4]:
        # Clean query: use concise phrase + time operators + exclude replies
        q_expr = f"{raw_q} since_time:{since_epoch} until_time:{until_epoch} -filter:replies"
        if lang_hint == "en" and "lang:" not in raw_q:
            q_expr += " lang:en"

        res = run_monid_endpoint(
            provider=provider,
            endpoint=endpoint,
            body={"query": q_expr, "queryType": query_type, "route": route},
        )
        if not res["ok"]:
            errors.append(f"query '{raw_q}': {res['error']}")
            continue

        rows = unwrap_items(res["data"])
        for row in rows:
            tweet_id = str(row.get("id") or "")
            tweet_url = str(row.get("url") or "").strip()
            text = str(row.get("text") or "").strip()
            if not tweet_url and tweet_id:
                handle = row.get("authorUsername") or "i/web"
                tweet_url = f"https://x.com/{handle}/status/{tweet_id}"

            dt = parse_timestamp(row.get("createdUtc"))
            if dt and not is_within_window(dt, window_days, now=now):
                continue

            is_article_link = "x.com/i/article/" in text or "twitter.com/i/article/" in text
            ctype = "article" if is_article_link else ("thread" if len(text) > 280 else "tweet")
            title = text.splitlines()[0][:80] if text else f"X post {tweet_id}"
            body = text

            if enrich_articles and is_article_link and tweet_url:
                art_title, art_body = _fetch_article_via_vendor(tweet_url)
                if art_body:
                    title = art_title or title
                    body = art_body
                    ctype = "article"

            if is_low_value_entertainment(title, body, cfg, min_chars=25 if is_article_link else None):
                continue

            candidates.append(
                NormalizedItem(
                    platform="x",
                    source_id=tweet_id or tweet_url,
                    title=title,
                    url=tweet_url,
                    author=str(row.get("authorUsername") or row.get("authorName") or "unknown"),
                    published_at=to_iso_utc(dt),
                    language=str(row.get("lang") or detect_language(body)),
                    content_type=ctype,
                    body=body,
                    top_comments=[],
                    metrics={
                        "likes": int(row.get("likeCount") or 0),
                        "retweets": int(row.get("retweetCount") or 0),
                        "replies": int(row.get("replyCount") or 0),
                        "bookmarks": int(row.get("bookmarkCount") or 0),
                        "views": int(row.get("viewCount") or 0),
                        "quotes": int(row.get("quoteCount") or 0),
                    },
                    window_days_hit=window_days,
                    query_bucket=bucket,
                    raw_meta={"author_followers": row.get("authorFollowers")},
                )
            )

    return candidates, errors


def run_progressive(
    idea: str,
    queries_json: str | None = None,
    max_items: int = 10,
    min_target: int = 4,
    windows: list[int] | None = None,
) -> dict[str, Any]:
    """Execute staircase time-window collection on X."""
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
        items, errs = collect_x_for_window(queries, w, config=cfg)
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
        "platform": "x",
        "ok": len(all_items) > 0 or not errors,
        "count": len(all_items),
        "window_days_hit": hit_window,
        "windows_tried": windows_tried,
        "errors": errors,
        "items": [x.to_dict() for x in all_items],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect X (Twitter) posts and articles.")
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
