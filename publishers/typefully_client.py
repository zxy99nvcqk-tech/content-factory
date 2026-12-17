"""Typefully API v2 client: check connection, upload media, and create unpublished drafts."""

from __future__ import annotations

import argparse
import json
import os
import re
import textwrap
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


def _normalize_x_article_markdown(text: str) -> str:
    """Normalize Markdown to prevent Typefully X Article formatting glitches.

    1. Strip unintended leading indentation on fenced code blocks and their contents.
    2. Convert interrupted multi-block ordered lists (which Typefully resets to `1.`)
       into safe non-resetting `1、` / `**1、标题**` markers while preserving tight lists.
    3. Clean malformed inline bold spacing like `** AES **` or standalone `**/**`.
    4. Strip inline backticks (`code`) outside fenced code blocks since X Article renders them literally.
    """
    lines = re.sub(r"\r\n?", "\n", text).split("\n")

    # Pass 1: normalize fenced code blocks (dedent common leading spaces)
    pass1: list[str] = []
    i = 0
    while i < len(lines):
        m_open = re.match(r"^[ \t]*(`{3,}|~{3,})(.*)$", lines[i])
        if m_open:
            fence = m_open.group(1)
            info = m_open.group(2).strip()
            fence_char = fence[0]
            j = i + 1
            body: list[str] = []
            closed = False
            while j < len(lines):
                if re.match(rf"^[ \t]*{re.escape(fence_char)}{{{len(fence)},}}[ \t]*$", lines[j]):
                    closed = True
                    break
                body.append(lines[j])
                j += 1
            if closed:
                dedented = textwrap.dedent("\n".join(body))
                pass1.append(f"{fence}{info}")
                if dedented:
                    pass1.extend(dedented.split("\n"))
                pass1.append(fence)
                i = j + 1
                continue
        pass1.append(lines[i])
        i += 1

    # Pass 2: fix malformed bold spacing & standalone punctuation bold outside code fences
    pass2: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for ln in pass1:
        m_f = re.match(r"^(`{3,}|~{3,})", ln.strip())
        if not in_fence and m_f:
            in_fence = True
            fence_char = m_f.group(1)[0]
            fence_len = len(m_f.group(1))
            pass2.append(ln)
            continue
        if in_fence:
            if re.match(rf"^{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", ln.strip()):
                in_fence = False
            pass2.append(ln)
            continue

        # Clean bold wrapping only punctuation like `**/**`
        fixed = re.sub(r"\*\*([/\\|·•\-—]+)\*\*", r"\1", ln)
        # Fix each balanced `**...**` token individually so we never pair across two separate bold spans
        def _clean_bold_span(m: re.Match[str]) -> str:
            inner = m.group(1)
            if not inner or "*" in inner:
                return m.group(0)
            stripped = inner.strip(" \t")
            return f"**{stripped}**" if stripped else ""

        fixed = re.sub(r"\*\*([^\n]+?)\*\*", _clean_bold_span, fixed)
        # Strip inline backticks outside fenced code blocks (X Article does not render inline code)
        fixed = re.sub(r"`([^`\n]+)`", r"\1", fixed)
        pass2.append(fixed)

    # Pass 3: detect interrupted ordered lists inside each section (separated by blank lines / code / bullets)
    # Process per ##/ # section so separate sections don't bleed into each other.
    sections: list[list[str]] = []
    cur_sec: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for ln in pass2:
        m_f = re.match(r"^(`{3,}|~{3,})", ln.strip())
        if not in_fence and m_f:
            in_fence = True
            fence_char = m_f.group(1)[0]
            fence_len = len(m_f.group(1))
            cur_sec.append(ln)
            continue
        if in_fence:
            if re.match(rf"^{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", ln.strip()):
                in_fence = False
            cur_sec.append(ln)
            continue
        if re.match(r"^#{1,2}\s+", ln) and cur_sec:
            sections.append(cur_sec)
            cur_sec = [ln]
        else:
            cur_sec.append(ln)
    if cur_sec:
        sections.append(cur_sec)

    out_lines: list[str] = []
    for sec in sections:
        # Find ordered list runs inside this section (ignoring code fences)
        ol_indices: list[int] = []
        sec_in_fence = False
        sec_fc = ""
        sec_fl = 0
        for idx_ln, ln in enumerate(sec):
            mf = re.match(r"^(`{3,}|~{3,})", ln.strip())
            if not sec_in_fence and mf:
                sec_in_fence = True
                sec_fc = mf.group(1)[0]
                sec_fl = len(mf.group(1))
                continue
            if sec_in_fence:
                if re.match(rf"^{re.escape(sec_fc)}{{{sec_fl},}}[ \t]*$", ln.strip()):
                    sec_in_fence = False
                continue
            if re.match(r"^\d+\.\s+", ln):
                ol_indices.append(idx_ln)

        # Determine if ordered items in this section are interrupted by blank lines, bullets, or code blocks
        interrupted_indices: set[int] = set()
        if len(ol_indices) >= 2:
            # Group contiguous or interrupted runs
            for k in range(len(ol_indices) - 1):
                a, b = ol_indices[k], ol_indices[k + 1]
                between = sec[a + 1 : b]
                has_interruption = any(
                    (not bl.strip())
                    or bl.lstrip().startswith(("```", "~~~", "- ", "* ", "+ ", ">"))
                    or (bl.strip() and not re.match(r"^\d+\.\s+", bl))
                    for bl in between
                )
                if has_interruption:
                    interrupted_indices.add(a)
                    interrupted_indices.add(b)
            # If any items in a contiguous-looking run at the end share the same sequence after an interrupted item,
            # convert all items in that interrupted group (>=2 items) so numbering stays consistent.
            if interrupted_indices:
                first_int = min(interrupted_indices)
                last_int = max(interrupted_indices)
                # Expand to include all ol_indices from first_int through the end of the trailing run
                for idx_ln in ol_indices:
                    if idx_ln >= first_int and idx_ln <= last_int:
                        interrupted_indices.add(idx_ln)
                # Include trailing contiguous items right after last_int
                last_pos = ol_indices.index(last_int)
                for m_idx in range(last_pos + 1, len(ol_indices)):
                    prev_ln = ol_indices[m_idx - 1]
                    cur_ln = ol_indices[m_idx]
                    between = sec[prev_ln + 1 : cur_ln]
                    if all(bl.strip() == "" or re.match(r"^\d+\.\s+", bl) for bl in between):
                        interrupted_indices.add(cur_ln)
                    else:
                        break

        # Re-number converted items sequentially starting at 1 within the interrupted group
        seq_num = 0
        for idx_ln, ln in enumerate(sec):
            if idx_ln in interrupted_indices:
                seq_num += 1
                m_item = re.match(r"^(\d+)\.\s+(.*)$", ln)
                if m_item:
                    rest = m_item.group(2)
                    if rest.startswith("**"):
                        rest_clean = rest[2:]
                        out_lines.append(f"**{seq_num}、{rest_clean}")
                    else:
                        out_lines.append(f"{seq_num}、{rest}")
                    continue
            out_lines.append(ln)

    return "\n".join(out_lines)


def prepare_x_article_markdown(
    markdown_text: str,
    title: str,
    article_dir: Path | None,
    base_url: str,
    api_key: str,
    social_set_id: int,
    dry_run: bool = False,
) -> tuple[str, list[str]]:
    """Format Markdown for Typefully X Article and upload/embed local inline images."""
    text = re.sub(r"\r\n?", "\n", markdown_text).strip()
    first_nonempty = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if not first_nonempty.startswith("# "):
        text = f"# {title.strip()}\n\n{text}"

    inline_media_ids: list[str] = []
    img_idx = 0
    pattern = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")

    def _replace_img(match: re.Match[str]) -> str:
        nonlocal img_idx
        alt = match.group(1).strip()
        raw_src = match.group(2).strip()
        if raw_src.startswith(("http://", "https://")):
            return match.group(0)

        candidate = Path(raw_src)
        if not candidate.is_absolute() and article_dir is not None:
            candidate = (article_dir / raw_src).resolve()
        if not candidate.exists():
            return match.group(0)

        img_idx += 1
        if dry_run:
            media_id = f"DRY_RUN_INLINE_MEDIA_{img_idx}"
        else:
            media_id = upload_media(base_url, api_key, social_set_id, candidate)
        inline_media_ids.append(media_id)
        caption = f"\n\n*{alt}*" if alt else ""
        return f'<typ:media media_id="{media_id}" />{caption}'

    converted = pattern.sub(_replace_img, text)
    # X Article body only supports level-1 (#) and level-2 (##) headings; downgrade ###+ to bold section headers
    converted = re.sub(r"(?m)^#{3,6}\s+(.+?)\s*$", r"**\1**", converted)
    converted = _normalize_x_article_markdown(converted)
    converted = re.sub(r"\n{3,}", "\n\n", converted).strip()
    return converted, inline_media_ids


def build_x_article_payload(
    title: str,
    content_markdown: str,
    cover_media_id: str | None = None,
) -> dict[str, Any]:
    """Build Typefully v2 standalone x_article draft payload strictly omitting publish_at."""
    x_article_obj: dict[str, Any] = {
        "content_markdown": content_markdown,
    }
    if cover_media_id:
        x_article_obj["cover_media_id"] = cover_media_id
    payload: dict[str, Any] = {
        "draft_title": title[:120],
        "platforms": {
            "x_article": x_article_obj,
        },
    }
    # Safety guard: ensure publish_at is never present
    payload.pop("publish_at", None)
    return payload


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
    mode: str = "article",
    dry_run: bool = False,
    social_set_id_override: int | None = None,
    article_dir: Path | None = None,
) -> dict[str, Any]:
    base_url, api_key, social_set_id = _get_credentials(social_set_id_override)

    cover_media_id: str | None = None
    inline_media_ids: list[str] = []

    if mode == "article":
        if cover_path and cover_path.exists():
            if dry_run:
                cover_media_id = "DRY_RUN_COVER_MEDIA_ID"
            else:
                cover_media_id = upload_media(base_url, api_key, social_set_id, cover_path)
        content_md, inline_media_ids = prepare_x_article_markdown(
            markdown_text=markdown_text,
            title=title,
            article_dir=article_dir,
            base_url=base_url,
            api_key=api_key,
            social_set_id=social_set_id,
            dry_run=dry_run,
        )
        payload = build_x_article_payload(
            title=title,
            content_markdown=content_md,
            cover_media_id=cover_media_id,
        )
    else:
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
            "mode": mode,
            "social_set_id": social_set_id,
            "cover_media_id": cover_media_id,
            "inline_media_ids": inline_media_ids,
            "endpoint": f"{base_url}/social-sets/{social_set_id}/drafts",
            "payload": payload,
        }

    resp = requests.post(
        f"{base_url}/social-sets/{social_set_id}/drafts",
        headers=_headers(api_key),
        json=payload,
        timeout=30,
    )
    ok = resp.status_code in (200, 201)
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"raw": resp.text}
    return {
        "ok": ok,
        "dry_run": False,
        "mode": mode,
        "status_code": resp.status_code,
        "social_set_id": social_set_id,
        "cover_media_id": cover_media_id,
        "inline_media_ids": inline_media_ids,
        "draft": data,
    }


def update_unpublished_draft(
    draft_id: int | str,
    title: str,
    markdown_text: str,
    cover_path: Path | None = None,
    cover_media_id: str | None = None,
    mode: str = "article",
    dry_run: bool = False,
    social_set_id_override: int | None = None,
    article_dir: Path | None = None,
) -> dict[str, Any]:
    """Update an existing unpublished Typefully draft in place via PATCH (never publishes)."""
    base_url, api_key, social_set_id = _get_credentials(social_set_id_override)

    resolved_cover_id: str | None = cover_media_id
    inline_media_ids: list[str] = []

    if mode == "article":
        if not resolved_cover_id and cover_path and cover_path.exists():
            resolved_cover_id = (
                "DRY_RUN_COVER_MEDIA_ID"
                if dry_run
                else upload_media(base_url, api_key, social_set_id, cover_path)
            )
        content_md, inline_media_ids = prepare_x_article_markdown(
            markdown_text=markdown_text,
            title=title,
            article_dir=article_dir,
            base_url=base_url,
            api_key=api_key,
            social_set_id=social_set_id,
            dry_run=dry_run,
        )
        payload = build_x_article_payload(
            title=title,
            content_markdown=content_md,
            cover_media_id=resolved_cover_id,
        )
    else:
        posts_text = split_markdown_to_posts(markdown_text, mode=mode)
        media_ids: list[str] = []
        if cover_path and cover_path.exists():
            media_ids = (
                ["DRY_RUN_MEDIA_ID"]
                if dry_run
                else [upload_media(base_url, api_key, social_set_id, cover_path)]
            )
        payload = build_draft_payload(title=title, posts_text=posts_text, media_ids=media_ids)

    endpoint = f"{base_url}/social-sets/{social_set_id}/drafts/{draft_id}"
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "mode": mode,
            "draft_id": draft_id,
            "social_set_id": social_set_id,
            "cover_media_id": resolved_cover_id,
            "inline_media_ids": inline_media_ids,
            "endpoint": endpoint,
            "payload": payload,
        }

    resp = requests.patch(
        endpoint,
        headers=_headers(api_key),
        json=payload,
        timeout=30,
    )
    ok = resp.status_code in (200, 201)
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"raw": resp.text}
    return {
        "ok": ok,
        "dry_run": False,
        "mode": mode,
        "status_code": resp.status_code,
        "social_set_id": social_set_id,
        "cover_media_id": resolved_cover_id,
        "inline_media_ids": inline_media_ids,
        "draft": data,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Typefully v2 unpublished draft publisher.")
    parser.add_argument("--check", action="store_true", help="Verify Typefully API connection and list social sets.")
    parser.add_argument("--title", default="Untitled X Draft")
    parser.add_argument("--article", default=None, help="Path to markdown article file.")
    parser.add_argument("--cover", default=None, help="Optional cover image path.")
    parser.add_argument("--mode", choices=["article", "single", "thread"], default="article")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--update-draft-id", default=None, help="Update an existing draft ID via PATCH instead of creating a new one.")
    parser.add_argument("--cover-media-id", default=None, help="Reuse existing uploaded cover_media_id when updating.")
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

    if args.update_draft_id:
        result = update_unpublished_draft(
            draft_id=args.update_draft_id,
            title=args.title,
            markdown_text=md_text,
            cover_path=cover_path,
            cover_media_id=args.cover_media_id,
            mode=args.mode,
            dry_run=args.dry_run,
            article_dir=article_path.parent,
        )
    else:
        result = create_unpublished_draft(
            title=args.title,
            markdown_text=md_text,
            cover_path=cover_path,
            mode=args.mode,
            dry_run=args.dry_run,
            article_dir=article_path.parent,
        )
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
