"""Typefully API v2 client: check connection, upload media, and create unpublished drafts."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import requests

from collectors.common import load_config, load_project_env


def _headers(api_key: str, is_json: bool = True) -> dict[str, str]:
    h = {"Authorization": f"Bearer {api_key}"}
    if is_json:
        h["Content-Type"] = "application/json"
    return h


def _get_credentials(social_set_id_override: int | None = None) -> tuple[str, str, int]:
    load_project_env()
    cfg = load_config()
    tf_cfg = cfg.get("typefully", {})
    api_key = os.environ.get("TYPEFULLY_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing TYPEFULLY_API_KEY in .env")
    base_url = str(tf_cfg.get("base_url") or "https://api.typefully.com/v2").rstrip("/")
    ssid_str = str(social_set_id_override or os.environ.get("TYPEFULLY_SOCIAL_SET_ID") or tf_cfg.get("social_set_id") or "").strip()
    if not ssid_str:
        raise RuntimeError("Missing TYPEFULLY_SOCIAL_SET_ID in .env or pipeline_config.yaml")
    return base_url, api_key, int(ssid_str)


def check_connection() -> dict[str, Any]:
    load_project_env()
    cfg = load_config()
    tf_cfg = cfg.get("typefully", {})
    api_key = os.environ.get("TYPEFULLY_API_KEY", "").strip()
    base_url = str(tf_cfg.get("base_url") or "https://api.typefully.com/v2").rstrip("/")
    if not api_key:
        return {"ok": False, "error": "Missing TYPEFULLY_API_KEY"}
    resp = requests.get(f"{base_url}/social-sets", headers=_headers(api_key, is_json=False), timeout=15)
    return {
        "ok": resp.status_code == 200,
        "status_code": resp.status_code,
        "data": resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text,
    }


def upload_media(base_url: str, api_key: str, social_set_id: int, image_path: Path) -> str:
    """Upload an image through Typefully v2 3-step media upload flow."""
    init_resp = requests.post(
        f"{base_url}/social-sets/{social_set_id}/media/upload",
        headers=_headers(api_key),
        json={"file_name": image_path.name},
        timeout=20,
    )
    init_resp.raise_for_status()
    init_data = init_resp.json()
    media_id = init_data["media_id"]
    upload_url = init_data["upload_url"]

    raw_bytes = image_path.read_bytes()
    put_resp = requests.put(upload_url, data=raw_bytes, timeout=60)
    put_resp.raise_for_status()

    for _ in range(15):
        status_resp = requests.get(
            f"{base_url}/social-sets/{social_set_id}/media/{media_id}",
            headers=_headers(api_key, is_json=False),
            timeout=15,
        )
        status_resp.raise_for_status()
        status = (status_resp.json() or {}).get("status")
        if status == "ready":
            return str(media_id)
        if status == "error":
            raise RuntimeError(f"Typefully media processing failed: {status_resp.text}")
        time.sleep(1.5)

    return str(media_id)


def split_markdown_to_posts(markdown_text: str, mode: str = "single", max_chars: int = 24000) -> list[str]:
    """Prepare X post blocks; single mode keeps long-form post for X Premium/Article editing in Typefully."""
    text = re.sub(r"\n{3,}", "\n\n", markdown_text.strip())
    if mode == "single" and len(text) <= max_chars:
        return [text]

    # Split into <=270-char thread chunks on paragraph boundaries if thread mode requested
    limit = 270 if mode == "thread" else max_chars
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    posts: list[str] = []
    current = ""
    for para in paragraphs:
        if not current:
            current = para
        elif len(current) + 2 + len(para) <= limit:
            current = f"{current}\n\n{para}"
        else:
            posts.append(current)
            current = para
    if current:
        posts.append(current)
    return posts or [text[:limit]]


def build_draft_payload(
    title: str,
    posts_text: list[str],
    media_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Build Typefully v2 draft payload strictly omitting publish_at so it stays unpublished."""
    post_objs: list[dict[str, Any]] = []
    for idx, txt in enumerate(posts_text):
        obj: dict[str, Any] = {"text": txt}
        if idx == 0 and media_ids:
            obj["media_ids"] = media_ids
        post_objs.append(obj)

    payload: dict[str, Any] = {
        "draft_title": title[:120],
        "platforms": {
            "x": {
                "enabled": True,
                "posts": post_objs,
            }
        },
    }
    # Safety guard: ensure publish_at is never present
    payload.pop("publish_at", None)
    return payload


def create_unpublished_draft(
    title: str,
    markdown_text: str,
    cover_path: Path | None = None,
    mode: str = "single",
    dry_run: bool = False,
    social_set_id_override: int | None = None,
) -> dict[str, Any]:
    base_url, api_key, social_set_id = _get_credentials(social_set_id_override)
    posts_text = split_markdown_to_posts(markdown_text, mode=mode)

    media_ids: list[str] = []
    if cover_path and cover_path.exists():
        if dry_run:
            media_ids = ["DRY_RUN_MEDIA_ID"]
        else:
            media_ids = [upload_media(base_url, api_key, social_set_id, cover_path)]

    payload = build_draft_payload(title=title, posts_text=posts_text, media_ids=media_ids)
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "social_set_id": social_set_id,
            "endpoint": f"{base_url}/social-sets/{social_set_id}/drafts",
            "payload": payload,
        }

    resp = requests.post(
        f"{base_url}/social-sets/{social_set_id}/drafts",
        headers=_headers(api_key),
        json=payload,
        timeout=25,
    )
    ok = resp.status_code in (200, 201)
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"raw": resp.text}
    return {
        "ok": ok,
        "dry_run": False,
        "status_code": resp.status_code,
        "social_set_id": social_set_id,
        "draft": data,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Typefully v2 unpublished draft publisher.")
    parser.add_argument("--check", action="store_true", help="Verify Typefully API connection and list social sets.")
    parser.add_argument("--title", default="Untitled X Draft")
    parser.add_argument("--article", default=None, help="Path to markdown article file.")
    parser.add_argument("--cover", default=None, help="Optional cover image path.")
    parser.add_argument("--mode", choices=["single", "thread"], default="single")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--out", default=None, help="Optional path to save response JSON.")
    args = parser.parse_args()

    if args.check:
        res = check_connection()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if not args.article:
        parser.error("--article is required unless --check is used")

    article_path = Path(args.article)
    md_text = article_path.read_text(encoding="utf-8")
    cover_path = Path(args.cover) if args.cover else None

    result = create_unpublished_draft(
        title=args.title,
        markdown_text=md_text,
        cover_path=cover_path,
        mode=args.mode,
        dry_run=args.dry_run,
    )
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
