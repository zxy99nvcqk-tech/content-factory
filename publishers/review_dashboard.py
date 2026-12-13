"""Generate unified single-page HTML review dashboard for a production run."""

from __future__ import annotations

import argparse
import html
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from collectors.common import get_output_dir, load_config  # noqa: E402


def _read_text_safe(path: Path, max_chars: int = 8000) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")[:max_chars]


def _file_link(path: Path) -> str:
    normalized = str(path).replace("\\", "/")
    return f"file:///{normalized}"


def generate_dashboard(run_id: str, output_path: Path | None = None) -> Path:
    cfg = load_config()
    brief_dir = get_output_dir("briefs", run_id, cfg)
    x_dir = get_output_dir("x_articles", run_id, cfg)
    xhs_vid_dir = get_output_dir("xhs_video", run_id, cfg)
    xhs_img_dir = get_output_dir("xhs_image", run_id, cfg)
    wechat_dir = get_output_dir("wechat", run_id, cfg)
    review_dir = get_output_dir("review", None, cfg)
    review_dir.mkdir(parents=True, exist_ok=True)

    target_html = output_path or (review_dir / f"{run_id}_review.html")

    summary_file = brief_dir / "01_raw" / "collection_summary.json"
    summary_data: dict[str, Any] = {}
    if summary_file.exists():
        summary_data = json.loads(summary_file.read_text(encoding="utf-8"))

    meta_file = brief_dir / "run_meta.json"
    run_meta: dict[str, Any] = {}
    if meta_file.exists():
        try:
            run_meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            run_meta = {}

    brief_md = _read_text_safe(brief_dir / "02_brief.md", 6000)
    if not brief_md:
        brief_md = _read_text_safe(brief_dir / "00_source_input.md", 6000)
    x_article = _read_text_safe(x_dir / "article.md")
    x_draft_json = _read_text_safe(x_dir / "typefully_draft.json", 2000)
    wechat_article = _read_text_safe(wechat_dir / "article.md")

    has_vid = xhs_vid_dir.exists() and any(xhs_vid_dir.iterdir())
    has_img = xhs_img_dir.exists() and any(xhs_img_dir.iterdir())
    xhs_dirs: list[tuple[str, Path]] = []
    if has_vid:
        xhs_dirs.append(("视频主线", xhs_vid_dir))
    if has_img:
        xhs_dirs.append(("图文辅线", xhs_img_dir))
    xhs_active_dir = xhs_dirs[0][1] if xhs_dirs else (xhs_vid_dir if xhs_vid_dir.exists() else xhs_img_dir)

    xhs_files: list[str] = []
    for label, dpath in xhs_dirs:
        names = sorted(p.name for p in dpath.iterdir() if p.is_file())
        if len(xhs_dirs) > 1:
            xhs_files.extend(f"[{label}] {n}" for n in names)
        else:
            xhs_files.extend(names)

    xhs_script = ""
    for candidate in ("copywriting.md", "post.md", "oral_script.md", "README.md"):
        for _, dpath in xhs_dirs:
            cpath = dpath / candidate
            if cpath.exists():
                xhs_script = _read_text_safe(cpath)
                break
        if xhs_script:
            break

    xhs_cover_path: Path | None = None
    for cover_name in ("cover_xhs_3x4.png", "cover_3x4.png", "cover_sph_6x7.png"):
        for _, dpath in xhs_dirs:
            cp = dpath / cover_name
            if cp.exists():
                xhs_cover_path = cp
                break
        if xhs_cover_path:
            break

    platform_badges = []
    for pname, pinfo in (summary_data.get("platforms") or {}).items():
        status_cls = "ok" if pinfo.get("ok") else "warn"
        platform_badges.append(
            f'<span class="badge {status_cls}">{html.escape(pname)}: {pinfo.get("count", 0)} 条 (窗 {pinfo.get("window_days_hit")}d)</span>'
        )
    if not platform_badges and run_meta.get("entry_mode") == "dropin":
        stages_list = [str(s) for s in (run_meta.get("stages") or []) if str(s).strip()]
        stages_label = ", ".join(stages_list) if stages_list else "单环节接入"
        platform_badges.append(
            f'<span class="badge dropin">⚡ 插入式生产 · 环节: {html.escape(stages_label)}</span>'
        )
    badges_html = " ".join(platform_badges) or '<span class="badge">暂无采集统计</span>'
    xhs_dir_display = " / ".join(str(d) for _, d in xhs_dirs) if xhs_dirs else str(xhs_active_dir)

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>内容生产总览验收台 · {html.escape(run_id)}</title>
<style>
  :root {{ --bg:#0f1419; --card:#171f27; --border:#273340; --text:#e7e9ea; --muted:#8b98a5; --accent:#1d9bf0; --ok:#00ba7c; --warn:#f7931a; }}
  body {{ margin:0; padding:24px; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; }}
  .wrap {{ max-width:1280px; margin:0 auto; }}
  h1 {{ margin:0 0 8px; font-size:24px; }}
  .sub {{ color:var(--muted); margin-bottom:20px; font-size:14px; }}
  .badges {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:24px; }}
  .badge {{ padding:6px 12px; border-radius:999px; font-size:12px; background:#1e2732; border:1px solid var(--border); }}
  .badge.ok {{ border-color:var(--ok); color:#7ef2c5; }}
  .badge.warn {{ border-color:var(--warn); color:#ffd29d; }}
  .badge.dropin {{ border-color:var(--accent); color:#8ecdf8; background:#142638; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(360px, 1fr)); gap:16px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px; display:flex; flex-direction:column; gap:12px; }}
  .card h2 {{ margin:0; font-size:17px; display:flex; justify-content:space-between; align-items:center; }}
  .path {{ font-size:12px; color:var(--muted); word-break:break-all; }}
  .path a {{ color:var(--accent); text-decoration:none; }}
  pre {{ margin:0; white-space:pre-wrap; word-break:break-word; background:#0d1117; border:1px solid var(--border); border-radius:8px; padding:12px; max-height:360px; overflow:auto; font-size:13px; line-height:1.6; }}
  .actions {{ display:flex; gap:8px; flex-wrap:wrap; }}
  button, .btn {{ background:var(--accent); color:#fff; border:none; border-radius:8px; padding:8px 12px; font-size:13px; font-weight:600; cursor:pointer; text-decoration:none; display:inline-block; }}
  .btn.secondary {{ background:#273340; }}
  img.cover {{ max-width:100%; border-radius:8px; border:1px solid var(--border); }}
</style>
</head>
<body>
<div class="wrap">
  <h1>内容生产总览验收台 · {html.escape(run_id)}</h1>
  <div class="sub">人工最终验收与手动发布控制面（X 已进 Typefully 草稿箱，不自动发布）</div>
  <div class="badges">{badges_html}</div>

  <div class="grid">
    <div class="card">
      <h2>01 · X 推特长文</h2>
      <div class="path">目录：<a href="{_file_link(x_dir)}">{html.escape(str(x_dir))}</a></div>
      {"<img class='cover' src='" + _file_link(x_dir / "cover.png") + "' alt='X Cover'>" if (x_dir / "cover.png").exists() else ""}
      <pre id="x-text">{html.escape(x_article or "暂未生成 article.md")}</pre>
      <div class="actions">
        <button onclick="copyEl('x-text')">复制 X 文稿</button>
        <a class="btn secondary" href="https://typefully.com/" target="_blank">打开 Typefully 草稿箱</a>
      </div>
      <pre>{html.escape(x_draft_json or "暂无 Typefully 草稿回执")}</pre>
    </div>

    <div class="card">
      <h2>02 · 小红书生产线</h2>
      <div class="path">目录：<a href="{_file_link(xhs_active_dir)}">{html.escape(xhs_dir_display)}</a></div>
      <div class="path">文件清单：{html.escape(", ".join(xhs_files) if xhs_files else "暂无文件")}</div>
      {"<img class='cover' src='" + _file_link(xhs_cover_path) + "' alt='XHS Cover'>" if xhs_cover_path else ""}
      <pre id="xhs-text">{html.escape(xhs_script or "暂无口播/图文稿")}</pre>
      <div class="actions">
        <button onclick="copyEl('xhs-text')">复制小红书文稿</button>
      </div>
    </div>

    <div class="card">
      <h2>03 · 微信公众号长文</h2>
      <div class="path">目录：<a href="{_file_link(wechat_dir)}">{html.escape(str(wechat_dir))}</a></div>
      {"<img class='cover' src='" + _file_link(wechat_dir / "cover_2.35x1.png") + "' alt='WeChat Cover'>" if (wechat_dir / "cover_2.35x1.png").exists() else ""}
      <pre id="wx-text">{html.escape(wechat_article or "暂未生成 article.md")}</pre>
      <div class="actions">
        <button onclick="copyEl('wx-text')">复制 Markdown</button>
        {"<a class='btn' href='" + _file_link(wechat_dir / "wechat_paste.html") + "' target='_blank'>打开小晚同款一键复制 HTML</a>" if (wechat_dir / "wechat_paste.html").exists() else ""}
      </div>
    </div>

    <div class="card">
      <h2>00 · 情报母素材包</h2>
      <div class="path">目录：<a href="{_file_link(brief_dir)}">{html.escape(str(brief_dir))}</a></div>
      <pre>{html.escape(brief_md or "暂未生成 02_brief.md / 00_source_input.md")}</pre>
    </div>
  </div>
</div>
<script>
function copyEl(id) {{
  const text = document.getElementById(id).textContent;
  navigator.clipboard.writeText(text);
}}
</script>
</body>
</html>
"""
    target_html.write_text(page, encoding="utf-8")
    return target_html


def run_smoke_test() -> int:
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tf:
        tmp_path = Path(tf.name)
    out = generate_dashboard("20261129_smoke_test", output_path=tmp_path)
    content = out.read_text(encoding="utf-8")
    assert "内容生产总览验收台" in content
    size = out.stat().st_size
    out.unlink(missing_ok=True)
    print(f"[SMOKE OK] review_dashboard generated {size} bytes and cleaned temp file.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate unified HTML review dashboard.")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()

    if args.smoke_test:
        return run_smoke_test()
    if not args.run_id:
        parser.error("--run-id is required unless --smoke-test is passed")

    out_path = generate_dashboard(args.run_id, Path(args.out) if args.out else None)
    print(f"[OK] Generated review dashboard -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
