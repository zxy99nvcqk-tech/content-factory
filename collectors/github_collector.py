"""GitHub repository collector using GitHub REST Search API + README/Release extraction."""

from __future__ import annotations

import argparse
import base64
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from collectors.common import (
    NormalizedItem,
    deduplicate_and_diversify,
    detect_language,
    is_low_value_entertainment,
    load_config,
    load_project_env,
    parse_queries_arg,
    parse_timestamp,
    to_iso_utc,
)


def _gh_headers(use_token: bool = True) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ContentFactoryCollector/1.0",
    }
    if use_token:
        tok = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
    return headers


def _gh_get(url: str, params: dict[str, Any] | None = None, timeout: int = 15) -> requests.Response:
    resp = requests.get(url, params=params, headers=_gh_headers(use_token=True), timeout=timeout)
    if resp.status_code in (401, 403) and "Authorization" in _gh_headers(use_token=True):
        resp = requests.get(url, params=params, headers=_gh_headers(use_token=False), timeout=timeout)
    return resp


def _fetch_readme_and_release(full_name: str) -> tuple[str, str]:
    readme_text = ""
    release_note = ""
    try:
        r = _gh_get(f"https://api.github.com/repos/{full_name}/readme", timeout=12)
        if r.status_code == 200:
            content_b64 = (r.json() or {}).get("content") or ""
            if content_b64:
                readme_text = base64.b64decode(content_b64).decode("utf-8", errors="replace")[:2500]
    except Exception:
        pass

    try:
        rel = _gh_get(f"https://api.github.com/repos/{full_name}/releases/latest", timeout=10)
        if rel.status_code == 200:
            rj = rel.json() or {}
            tag = rj.get("tag_name") or ""
            body = (rj.get("body") or "")[:600]
            if tag or body:
                release_note = f"Latest Release {tag}: {body}".strip()
    except Exception:
        pass

    return readme_text, release_note


def collect_github_for_window(
    queries: dict[str, list[str]],
    window_days: int,
    config: dict[str, Any] | None = None,
    enrich_top_n: int = 6,
) -> tuple[list[NormalizedItem], list[str]]:
    """Search GitHub repositories pushed within window_days."""
    load_project_env()
    cfg = config or load_config()
    now = datetime.now(timezone.utc)
    since_date = (now - timedelta(days=window_days)).strftime("%Y-%m-%d")

    errors: list[str] = []
    candidates: list[NormalizedItem] = []

    # Prefer English or ASCII keywords for GitHub repo search
    search_list: list[tuple[str, str]] = []
    for bucket, q_list in queries.items():
        for q in q_list:
            search_list.append((bucket, q))

    for bucket, q in search_list[:3]:
        gh_q = f"{q} pushed:>={since_date}"
        try:
            resp = _gh_get(
                "https://api.github.com/search/repositories",
                params={"q": gh_q, "sort": "stars", "order": "desc", "per_page": 10},
                timeout=15,
            )
            if resp.status_code != 200:
                errors.append(f"query '{q}': HTTP {resp.status_code} {resp.text[:200]}")
                continue
            rows = (resp.json() or {}).get("items") or []
        except Exception as exc:
            errors.append(f"query '{q}': {exc}")
            continue

        for row in rows:
            full_name = str(row.get("full_name") or "")
            desc = str(row.get("description") or "").strip()
            if is_low_value_entertainment(full_name, desc or full_name, cfg, min_chars=10):
                continue

            dt = parse_timestamp(row.get("pushed_at") or row.get("updated_at") or row.get("created_at"))
            topics = row.get("topics") or []
            body = desc
            if topics:
                body += f"\nTopics: {', '.join(topics[:8])}"

            candidates.append(
                NormalizedItem(
                    platform="github",
                    source_id=str(row.get("id") or full_name),
                    title=f"{full_name}: {desc[:70]}" if desc else full_name,
                    url=str(row.get("html_url") or ""),
                    author=str((row.get("owner") or {}).get("login") or "unknown"),
                    published_at=to_iso_utc(dt),
                    language=detect_language(desc) if desc else "en",
                    content_type="repository",
                    body=body,
                    top_comments=[],
                    metrics={
                        "stars": int(row.get("stargazers_count") or 0),
                        "forks": int(row.get("forks_count") or 0),
                        "open_issues": int(row.get("open_issues_count") or 0),
                    },
                    window_days_hit=window_days,
                    query_bucket=bucket,
                    raw_meta={"full_name": full_name, "repo_language": row.get("language") or ""},
                )
            )

    if enrich_top_n > 0 and candidates:
        top_slice = deduplicate_and_diversify(candidates, max_total=enrich_top_n, max_per_author=2, max_single_type_ratio=1.0)
        for item in top_slice:
            full_name = item.raw_meta.get("full_name", "")
            if full_name:
                readme, rel = _fetch_readme_and_release(full_name)
                parts = [item.body]
                if rel:
                    parts.append(rel)
                if readme:
                    parts.append(f"README excerpt:\n{readme}")
                item.body = "\n\n".join(p for p in parts if p).strip()

    return candidates, errors


def run_progressive(
    idea: str,
    queries_json: str | None = None,
    max_items: int = 10,
    min_target: int = 4,
    windows: list[int] | None = None,
) -> dict[str, Any]:
    """Execute staircase time-window collection on GitHub."""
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
        items, errs = collect_github_for_window(queries, w, config=cfg)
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
        "platform": "github",
        "ok": len(all_items) > 0 or not errors,
        "count": len(all_items),
        "window_days_hit": hit_window,
        "windows_tried": windows_tried,
        "errors": errors,
        "items": [x.to_dict() for x in all_items],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect GitHub repositories.")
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
