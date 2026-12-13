"""YouTube collector using yt-dlp search + youtube-transcript-api full transcripts."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from typing import Any

from youtube_transcript_api import YouTubeTranscriptApi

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


def _fetch_transcript(video_id: str) -> tuple[str, str]:
    """Fetch English or Chinese transcript text for a YouTube video."""
    if not video_id:
        return "", ""
    try:
        api = YouTubeTranscriptApi()
        transcript = api.fetch(video_id, languages=["en", "en-US", "zh-Hans", "zh-CN", "zh-Hant", "zh"])
        snippets = [getattr(seg, "text", "") or (seg.get("text", "") if isinstance(seg, dict) else "") for seg in transcript]
        text = " ".join(s.strip() for s in snippets if s and s.strip())
        lang = getattr(transcript, "language_code", "") or detect_language(text)
        return text[:10000], lang
    except Exception:
        return "", ""


def _yt_dlp_search(query: str, count: int = 12) -> tuple[list[dict[str, Any]], str | None]:
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--dump-json",
        "--no-warnings",
        "--skip-download",
        "--flat-playlist",
        f"ytsearch{count}:{query}",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
    except Exception as exc:
        return [], str(exc)

    if proc.returncode != 0 and not proc.stdout.strip():
        return [], proc.stderr.strip() or f"yt-dlp exit {proc.returncode}"

    items = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return items, None


def collect_youtube_for_window(
    queries: dict[str, list[str]],
    window_days: int,
    config: dict[str, Any] | None = None,
    transcript_top_n: int = 6,
) -> tuple[list[NormalizedItem], list[str]]:
    """Search YouTube videos inside window_days and attach transcripts."""
    load_project_env()
    cfg = config or load_config()
    now = datetime.now(timezone.utc)

    errors: list[str] = []
    candidates: list[NormalizedItem] = []

    flat_queries: list[tuple[str, str]] = []
    for bucket, q_list in queries.items():
        for q in q_list:
            flat_queries.append((bucket, q))

    for bucket, q in flat_queries[:3]:
        rows, err = _yt_dlp_search(q, count=12)
        if err:
            errors.append(f"query '{q}': {err}")
            continue

        for row in rows:
            duration = float(row.get("duration") or 0)
            if 0 < duration < 60:
                continue  # skip shorts / short entertainment clips

            dt = parse_timestamp(row.get("upload_date") or row.get("timestamp") or row.get("release_timestamp"))
            if dt and not is_within_window(dt, window_days, now=now):
                continue

            vid = str(row.get("id") or "")
            url = str(row.get("webpage_url") or row.get("url") or "")
            if url and not url.startswith("http"):
                url = f"https://www.youtube.com/watch?v={vid}"
            title = str(row.get("title") or "").strip()
            desc = str(row.get("description") or "").strip()
            if is_low_value_entertainment(title, f"{title} {desc}", cfg, min_chars=15):
                continue

            candidates.append(
                NormalizedItem(
                    platform="youtube",
                    source_id=vid or url,
                    title=title,
                    url=url,
                    author=str(row.get("channel") or row.get("uploader") or "unknown"),
                    published_at=to_iso_utc(dt),
                    language=detect_language(f"{title} {desc}"),
                    content_type="video_transcript",
                    body=desc[:1500] or title,
                    top_comments=[],
                    metrics={
                        "views": int(row.get("view_count") or 0),
                        "likes": int(row.get("like_count") or 0),
                        "duration_sec": int(duration),
                    },
                    window_days_hit=window_days,
                    query_bucket=bucket,
                    raw_meta={"channel_url": row.get("channel_url") or ""},
                )
            )

    if transcript_top_n > 0 and candidates:
        top_slice = deduplicate_and_diversify(candidates, max_total=transcript_top_n, max_per_author=2, max_single_type_ratio=1.0)
        for item in top_slice:
            transcript, lang = _fetch_transcript(item.source_id)
            if transcript:
                item.body = transcript
                if lang:
                    item.language = lang

    return candidates, errors


def run_progressive(
    idea: str,
    queries_json: str | None = None,
    max_items: int = 10,
    min_target: int = 4,
    windows: list[int] | None = None,
) -> dict[str, Any]:
    """Execute staircase time-window collection on YouTube."""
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
        items, errs = collect_youtube_for_window(queries, w, config=cfg)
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
        "platform": "youtube",
        "ok": len(all_items) > 0 or not errors,
        "count": len(all_items),
        "window_days_hit": hit_window,
        "windows_tried": windows_tried,
        "errors": errors,
        "items": [x.to_dict() for x in all_items],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect YouTube videos and transcripts.")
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
