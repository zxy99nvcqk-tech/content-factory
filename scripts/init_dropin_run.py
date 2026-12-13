"""Initialize or attach to a standardized Content Factory run for arbitrary drop-in stages."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from collectors.common import get_output_dir, load_config  # noqa: E402

SUPPORTED_STAGES = (
    "collect",
    "brief_to_multi",
    "xhs_copy",
    "xhs_script",
    "xhs_cover",
    "wechat_layout",
    "wechat_write",
    "x_write",
    "x_push",
    "cover_any",
    "review",
)

SUPPORTED_PLATFORMS = ("x", "xhs", "wechat")
SUPPORTED_XHS_MODES = ("video", "image_text")


def _sanitize_slug(raw: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower()).strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)
    if not cleaned:
        cleaned = re.sub(r"[^a-z0-9_]+", "_", fallback.strip().lower()).strip("_")
    return (cleaned or "dropin")[:24].rstrip("_") or "dropin"


def _resolve_run_id(run_id: str | None, slug: str | None, stage: str) -> str:
    if run_id and run_id.strip():
        return run_id.strip()
    now = datetime.now()
    date_prefix = now.strftime("%Y%m%d")
    fallback_slug = f"{stage}_{now.strftime('%H%M%S')}"
    safe_slug = _sanitize_slug(slug or "", fallback_slug)
    if re.match(r"^\d{8}_", safe_slug):
        return safe_slug
    return f"{date_prefix}_{safe_slug}"


def _resolve_xhs_mode(stage: str, xhs_mode: str | None) -> str:
    if xhs_mode and xhs_mode.strip():
        val = xhs_mode.strip().lower()
        if val in ("image", "image_text", "图文"):
            return "image_text"
        if val in ("video", "视频"):
            return "video"
        raise ValueError(f"Unsupported --xhs-mode: {xhs_mode}")
    if stage == "xhs_copy":
        return "image_text"
    return "video"


def _resolve_stage_target(
    stage: str,
    run_id: str,
    xhs_mode: str,
    platform: str,
    cfg: dict[str, Any],
) -> tuple[str, Path, dict[str, str]]:
    """Determine default tab, stage target directory, and standard run paths (without creating unused dirs)."""
    brief_dir = get_output_dir("briefs", run_id, cfg)
    x_dir = get_output_dir("x_articles", run_id, cfg)
    xhs_v_dir = get_output_dir("xhs_video", run_id, cfg)
    xhs_i_dir = get_output_dir("xhs_image", run_id, cfg)
    wechat_dir = get_output_dir("wechat", run_id, cfg)
    review_dir = get_output_dir("review", None, cfg)

    xhs_dir = xhs_i_dir if xhs_mode == "image_text" else xhs_v_dir
    all_dirs = {
        "briefs": str(brief_dir),
        "x_articles": str(x_dir),
        "xhs_video": str(xhs_v_dir),
        "xhs_image": str(xhs_i_dir),
        "wechat": str(wechat_dir),
        "review": str(review_dir),
    }

    if stage == "collect":
        return "brief", brief_dir / "01_raw", all_dirs
    if stage == "brief_to_multi":
        return "brief", brief_dir, all_dirs
    if stage in ("xhs_copy", "xhs_script", "xhs_cover"):
        return "xhs", xhs_dir, all_dirs
    if stage in ("wechat_layout", "wechat_write"):
        return "wechat", wechat_dir, all_dirs
    if stage in ("x_write", "x_push"):
        return "x", x_dir, all_dirs
    if stage == "cover_any":
        if platform == "x":
            return "x", x_dir, all_dirs
        if platform == "wechat":
            return "wechat", wechat_dir, all_dirs
        return "xhs", xhs_dir, all_dirs
    if stage == "review":
        return "brief", review_dir, all_dirs
    raise ValueError(f"Unsupported stage: {stage}")


def init_dropin_run(
    stage: str,
    run_id: str | None = None,
    slug: str | None = None,
    xhs_mode: str | None = None,
    platform: str = "xhs",
    source_text: str | None = None,
    source_file: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Create or attach to a run folder for a drop-in stage and update run_meta.json."""
    if stage not in SUPPORTED_STAGES:
        raise ValueError(f"Unsupported stage '{stage}'. Must be one of: {', '.join(SUPPORTED_STAGES)}")
    norm_platform = (platform or "xhs").strip().lower()
    if norm_platform not in SUPPORTED_PLATFORMS:
        raise ValueError(f"Unsupported platform '{platform}'. Must be one of: {', '.join(SUPPORTED_PLATFORMS)}")

    cfg = load_config()
    resolved_run_id = _resolve_run_id(run_id, slug, stage)
    resolved_xhs_mode = _resolve_xhs_mode(stage, xhs_mode)
    default_tab, target_dir, all_dirs = _resolve_stage_target(
        stage=stage,
        run_id=resolved_run_id,
        xhs_mode=resolved_xhs_mode,
        platform=norm_platform,
        cfg=cfg,
    )

    brief_dir = Path(all_dirs["briefs"])
    brief_dir.mkdir(parents=True, exist_ok=True)
    target_dir.mkdir(parents=True, exist_ok=True)

    meta_path = brief_dir / "run_meta.json"
    brief_path = brief_dir / "02_brief.md"

    existing_meta: dict[str, Any] = {}
    if meta_path.exists():
        try:
            existing_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing_meta = {}

    if "entry_mode" in existing_meta:
        entry_mode = str(existing_meta["entry_mode"])
    elif brief_path.exists():
        entry_mode = "full"
    else:
        entry_mode = "dropin"

    stages: list[str] = []
    for s in existing_meta.get("stages") or []:
        if isinstance(s, str) and s not in stages:
            stages.append(s)
    if stage not in stages:
        stages.append(stage)

    raw_source = ""
    if source_file:
        src_p = Path(source_file)
        if not src_p.exists():
            raise FileNotFoundError(f"Source file not found: {src_p}")
        raw_source = src_p.read_text(encoding="utf-8", errors="replace")
    elif source_text:
        raw_source = source_text

    source_path_str = ""
    if raw_source.strip():
        src_out = brief_dir / "00_source_input.md"
        src_out.write_text(raw_source, encoding="utf-8")
        source_path_str = str(src_out)

        if stage == "brief_to_multi" and not brief_path.exists():
            brief_content = (
                f"# 用户自带素材插入式接入 ({resolved_run_id})\n\n"
                f"> 来源模式：插入式生产（跳过全网采集，直接基于用户提供素材生成）。\n"
                + (f"> 补充说明：{note.strip()}\n" if note and note.strip() else "")
                + "\n## 原始输入素材\n\n"
                + raw_source.strip()
                + "\n"
            )
            brief_path.write_text(brief_content, encoding="utf-8")

    merged_note = (note or "").strip() or str(existing_meta.get("note") or "").strip()
    meta_payload: dict[str, Any] = {
        "run_id": resolved_run_id,
        "entry_mode": entry_mode,
        "stages": stages,
        "default_tab": default_tab,
        "xhs_mode": resolved_xhs_mode,
        "note": merged_note,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    meta_path.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "run_id": resolved_run_id,
        "entry_mode": entry_mode,
        "stage": stage,
        "default_tab": default_tab,
        "xhs_mode": resolved_xhs_mode,
        "target_dir": str(target_dir),
        "meta_path": str(meta_path),
        "source_path": source_path_str,
        "brief_path": str(brief_path) if brief_path.exists() else "",
        "all_dirs": all_dirs,
    }


def run_smoke_test() -> int:
    """Verify new drop-in run creation, existing run attachment, and directory isolation."""
    prev_root = os.environ.get("CONTENT_OUTPUT_ROOT")
    with tempfile.TemporaryDirectory(prefix="cf_dropin_smoke_") as tmpdir:
        os.environ["CONTENT_OUTPUT_ROOT"] = tmpdir
        try:
            res1 = init_dropin_run(
                stage="xhs_copy",
                slug="smoke_xhs_format",
                source_text="测试小红书原始文案：用本地 AI 整理工作流。",
                note="只做排版与合规优化",
            )
            assert res1["entry_mode"] == "dropin"
            assert res1["default_tab"] == "xhs"
            assert res1["xhs_mode"] == "image_text"
            assert Path(res1["target_dir"]).exists()
            assert Path(res1["source_path"]).exists()
            assert not Path(res1["all_dirs"]["wechat"]).exists(), "Unused platform dir should not be pre-created"
            assert not Path(res1["all_dirs"]["x_articles"]).exists(), "Unused platform dir should not be pre-created"

            # Simulate an existing full run with 02_brief.md and attach wechat_layout
            full_run_id = "20261130_existing_full"
            full_brief_dir = Path(tmpdir) / "00_情报与选题库" / full_run_id
            full_brief_dir.mkdir(parents=True, exist_ok=True)
            (full_brief_dir / "02_brief.md").write_text("# Existing brief", encoding="utf-8")

            res2 = init_dropin_run(stage="wechat_layout", run_id=full_run_id, note="补排公众号 HTML")
            assert res2["run_id"] == full_run_id
            assert res2["entry_mode"] == "full"
            assert res2["default_tab"] == "wechat"
            meta2 = json.loads(Path(res2["meta_path"]).read_text(encoding="utf-8"))
            assert meta2["stages"] == ["wechat_layout"]
            print(f"[SMOKE OK] init_dropin_run verified new={res1['run_id']} attach={res2['run_id']}")
        finally:
            if prev_root is None:
                os.environ.pop("CONTENT_OUTPUT_ROOT", None)
            else:
                os.environ["CONTENT_OUTPUT_ROOT"] = prev_root
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Initialize or attach to a Content Factory drop-in run.")
    parser.add_argument("--stage", choices=SUPPORTED_STAGES, help="Drop-in stage name")
    parser.add_argument("--run-id", default=None, help="Existing run_id to attach to")
    parser.add_argument("--slug", default=None, help="Short slug for new run_id")
    parser.add_argument("--xhs-mode", choices=SUPPORTED_XHS_MODES, default=None, help="Xiaohongshu line mode")
    parser.add_argument("--platform", choices=SUPPORTED_PLATFORMS, default="xhs", help="Target platform for cover_any")
    parser.add_argument("--source-text", default=None, help="Inline source text to save into 00_source_input.md")
    parser.add_argument("--source-file", default=None, help="Path to source text/markdown file")
    parser.add_argument("--note", default=None, help="Optional production constraint or note")
    parser.add_argument("--smoke-test", action="store_true", help="Run self-check in a temporary directory")
    args = parser.parse_args()

    if args.smoke_test:
        return run_smoke_test()
    if not args.stage:
        parser.error("--stage is required unless --smoke-test is passed")

    result = init_dropin_run(
        stage=args.stage,
        run_id=args.run_id,
        slug=args.slug,
        xhs_mode=args.xhs_mode,
        platform=args.platform,
        source_text=args.source_text,
        source_file=args.source_file,
        note=args.note,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
