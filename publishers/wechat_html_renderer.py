"""WeChat Official Account HTML renderer following vendor/xiaowan-wechat-layout parameters."""

from __future__ import annotations

import argparse
import html
import re
import tempfile
from pathlib import Path

BASE_FONT = "-apple-system,system-ui,PingFang SC,Hiragino Sans GB,Microsoft YaHei,sans-serif"


def _format_inline(text: str) -> str:
    """Convert inline markdown and xiaowan three-tier emphasis into inline-styled spans."""
    escaped = html.escape(text, quote=False)

    # Links [label](url) -> clean readable label + subtle domain note (WeChat strips external clickable links cleanly)
    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^)]+)\)",
        r'<span style="font-weight:500;color:#b17816;">\1</span>',
        escaped,
    )
    # Bold: **主判断** -> black bold #24251f
    escaped = re.sub(
        r"\*\*([^*]+)\*\*",
        r'<span style="font-weight:700;color:#24251f;">\1</span>',
        escaped,
    )
    # Concept/label: `概念` -> warm amber #b17816 medium
    escaped = re.sub(
        r"`([^`]+)`",
        r'<span style="font-weight:500;color:#b17816;">\1</span>',
        escaped,
    )
    # Action emphasis: __短动作__ -> normal weight amber underline (never border-bottom)
    escaped = re.sub(
        r"__([^_]+)__",
        r'<span style="text-decoration:underline 1px #c48a30;">\1</span>',
        escaped,
    )
    return escaped


def _render_first_screen(
    column_name: str,
    date_str: str,
    title_line1: str,
    title_line2: str,
    subtitle: str,
    header_en: str,
    header_zh: str,
    digest: str,
) -> str:
    line2_html = (
        f'<p style="margin:0;font-size:21px;font-weight:850;line-height:1.4;color:#b17816;">{html.escape(title_line2)}</p>'
        if title_line2
        else ""
    )
    sub_html = (
        f'<p data-role="subtitle" style="margin:14px 0 0;font-size:12px;line-height:1.75;color:#777870;">{html.escape(subtitle)}</p>'
        if subtitle
        else ""
    )
    return f"""
<section data-gzh-role="first-screen" style="border:1px solid #d1d1c9;border-radius:6px;overflow:hidden;margin:0 0 28px;">
 <section style="padding:24px 22px 23px;">
  <p data-role="metadata" style="margin:0 0 22px;font-size:9px;font-weight:700;letter-spacing:2.4px;color:#777870;">{html.escape(column_name)}<span style="color:#a1a19a;font-weight:500;letter-spacing:1px;">　·　{html.escape(date_str)}</span></p>
  <section style="display:flex;align-items:center;">
   <section data-role="title" style="flex:1;min-width:0;">
    <p style="margin:0;font-size:21px;font-weight:850;line-height:1.4;color:#24251f;">{html.escape(title_line1)}</p>
    {line2_html}
   </section>
  </section>
  {sub_html}
 </section>
 <section style="background:#24251f;padding:10px 14px;">
  <p data-role="header-bar" style="margin:0;font-size:8px;font-weight:800;letter-spacing:1px;color:#ffffff;white-space:nowrap;">{html.escape(header_en)}<span style="color:#c8a96b;font-weight:500;">　{html.escape(header_zh)}</span></p>
 </section>
 <section style="padding:18px 20px 20px;">
  <p data-role="caption" style="margin:0;font-size:14px;line-height:1.95;color:#4f504b;text-align:left;">{html.escape(digest)}</p>
 </section>
</section>""".strip()


def _render_section_header(num: int, title: str, en_label: str = "INSIGHT") -> str:
    # Split long title into <=2 clean lines if needed
    clean_title = title.strip()
    m = re.match(r"^(?:\d{1,2}[.、\s]+)?(.+?)(?:\s*[|｜]\s*([A-Za-z0-9\s\-&/]+))?$", clean_title)
    main_t = m.group(1).strip() if m else clean_title
    if m and m.group(2):
        en_label = m.group(2).strip().upper()

    if len(main_t) > 16 and "：" in main_t:
        p1, p2 = main_t.split("：", 1)
        t_lines = [f"{p1}：", p2]
    elif len(main_t) > 18:
        mid = len(main_t) // 2
        t_lines = [main_t[:mid], main_t[mid:]]
    else:
        t_lines = [main_t]

    title_ps = "\n   ".join(
        f'<p style="margin:0;font-size:21px;font-weight:800;line-height:1.35;color:#b17816;text-align:left;">{html.escape(ln)}</p>'
        for ln in t_lines[:2]
    )
    return f"""
<section style="margin:72px 0 0;">
 <section style="display:flex;align-items:baseline;">
  <section style="width:48px;flex-shrink:0;margin-right:10px;"><p data-role="number" style="margin:0;font-size:34px;font-weight:800;line-height:1;letter-spacing:-1.5px;color:#b17816;white-space:nowrap;word-break:keep-all;">{num:02d}</p></section>
  <section data-role="title" style="flex:1;min-width:0;">
   {title_ps}
  </section>
 </section>
 <section style="display:flex;align-items:center;margin-top:8px;">
  <p data-role="metadata" style="margin:0 10px 0 0;width:48px;flex-shrink:0;font-size:8px;font-weight:800;letter-spacing:2px;color:#b17816;">PART</p>
  <p data-role="metadata" style="margin:0;font-size:10px;line-height:1.4;font-weight:700;letter-spacing:1.5px;color:#777870;">{html.escape(en_label)}</p>
 </section>
</section>""".strip()


def _render_image_block(src: str, alt: str, caption: str = "") -> str:
    cap_html = (
        f'\n <p data-role="caption" style="margin:8px 0 0;font-size:11px;line-height:1.7;color:#8b8c84;text-align:center;letter-spacing:0;">{html.escape(caption)}</p>'
        if caption
        else ""
    )
    return f"""
<section style="margin:48px 0;">
 <section style="border:1px solid #d7d7d0;border-radius:5px;overflow:hidden;padding:4px;"><img src="{html.escape(src)}" alt="{html.escape(alt)}" style="width:100%;height:auto;display:block;border-radius:4px;"></section>{cap_html}
</section>""".strip()


def render_wechat_html(
    markdown_text: str,
    with_first_screen: bool = True,
    column_name: str = "AI 观察室",
    date_str: str = "",
    author_name: str = "老张用 AI",
    author_bio: str = "持续拆解全球 AI 工具前沿玩法、本地工作流与中外实操差异。",
) -> str:
    """Render Markdown article into WeChat-compatible inline HTML with one-click copy preview."""
    from datetime import datetime

    date_val = date_str or datetime.now().strftime("%Y.%m.%d")
    lines = markdown_text.splitlines()

    doc_title = "深度观察"
    subtitle = ""
    digest = ""
    body_lines: list[str] = []

    idx = 0
    while idx < len(lines):
        s = lines[idx].strip()
        if s.startswith("# ") and doc_title == "深度观察":
            doc_title = s[2:].strip()
            idx += 1
            continue
        if s.startswith("> ") and not digest and len(body_lines) == 0:
            digest = s[2:].strip()
            idx += 1
            continue
        body_lines.append(lines[idx])
        idx += 1

    # Derive 2-line title for first-screen
    if "：" in doc_title:
        t1, t2 = doc_title.split("：", 1)
        t1 += "："
    elif len(doc_title) > 15:
        mid = len(doc_title) // 2
        t1, t2 = doc_title[:mid], doc_title[mid:]
    else:
        t1, t2 = doc_title, ""

    blocks: list[str] = []
    if with_first_screen:
        first_para = next((ln.strip() for ln in body_lines if ln.strip() and not ln.strip().startswith("#")), "")
        blocks.append(
            _render_first_screen(
                column_name=column_name,
                date_str=date_val,
                title_line1=t1,
                title_line2=t2,
                subtitle=subtitle,
                header_en="FIELD NOTE · ANALYSIS",
                header_zh="深度拆解与中外对比",
                digest=digest or first_para[:90],
            )
        )

    chapter_idx = 0
    just_opened_chapter = False
    para_buffer: list[str] = []
    short_group_buffer: list[str] = []

    def _flush_short_group(is_last_para: bool = False) -> None:
        nonlocal short_group_buffer
        if not short_group_buffer:
            return
        for i, item in enumerate(short_group_buffer):
            mb = 18 if (i == len(short_group_buffer) - 1) else 8
            if is_last_para and i == len(short_group_buffer) - 1:
                mb = 48
            blocks.append(
                f'<p data-role="body" style="margin:0 0 {mb}px;font-size:15px;color:#4f504b;letter-spacing:0.05px;line-height:30px;text-align:left;">{_format_inline(item)}</p>'
            )
        short_group_buffer = []

    def _flush_para() -> None:
        nonlocal para_buffer, just_opened_chapter
        if not para_buffer:
            return
        text = " ".join(x.strip() for x in para_buffer if x.strip())
        para_buffer = []
        if not text:
            return
        mt = 47 if just_opened_chapter else 0
        just_opened_chapter = False
        blocks.append(
            f'<p data-role="body" style="margin:{mt}px 0 18px;font-size:15px;color:#4f504b;letter-spacing:0.05px;line-height:30px;text-align:justify;">{_format_inline(text)}</p>'
        )

    for raw_ln in body_lines:
        ln = raw_ln.strip()
        if not ln:
            _flush_para()
            _flush_short_group()
            continue

        if ln.startswith("## "):
            _flush_para()
            _flush_short_group()
            chapter_idx += 1
            blocks.append(_render_section_header(chapter_idx, ln[3:].strip()))
            just_opened_chapter = True
            continue

        if ln.startswith("### "):
            _flush_para()
            _flush_short_group()
            mt = 47 if just_opened_chapter else 30
            just_opened_chapter = False
            blocks.append(
                f'<p data-role="body" data-group-break style="margin:{mt}px 0 18px;font-size:16px;font-weight:700;color:#24251f;line-height:1.6;text-align:left;">{html.escape(ln[4:].strip())}</p>'
            )
            continue

        img_match = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", ln)
        if img_match:
            _flush_para()
            _flush_short_group()
            just_opened_chapter = False
            alt_text, src_url = img_match.group(1), img_match.group(2)
            blocks.append(_render_image_block(src_url, alt_text, alt_text))
            continue

        if ln.startswith("- ") or ln.startswith("* ") or re.match(r"^\d+\.\s+", ln):
            _flush_para()
            just_opened_chapter = False
            clean_item = re.sub(r"^(?:[-*]|\d+\.)\s+", "", ln)
            short_group_buffer.append(clean_item)
            continue

        if ln.startswith("> "):
            _flush_para()
            _flush_short_group()
            mt = 47 if just_opened_chapter else 30
            just_opened_chapter = False
            blocks.append(
                f'<p data-role="body" data-group-break style="margin:{mt}px 0 18px;font-size:15px;color:#24251f;font-weight:700;letter-spacing:0.05px;line-height:30px;text-align:justify;">{_format_inline(ln[2:].strip())}</p>'
            )
            continue

        _flush_short_group()
        para_buffer.append(ln)

    _flush_para()
    _flush_short_group(is_last_para=True)

    # Ensure final body paragraph leaves 48px space before author card
    for i in range(len(blocks) - 1, -1, -1):
        if 'data-role="body"' in blocks[i]:
            blocks[i] = re.sub(r"margin:(\d+)px 0 \d+px;", r"margin:\1px 0 48px;", blocks[i], count=1)
            break

    blocks.append(
        f"""<section data-role="tail" style="margin:0;border:1px solid #d1d1c9;border-radius:5px;padding:23px 16px;text-align:center;">
 <p style="margin:0 0 16px;font-size:13px;line-height:1.7;font-weight:700;color:#23251d;">{html.escape(author_name)}</p>
 <p style="margin:4px 0 0;font-size:13px;line-height:1.9;color:#595757;">{html.escape(author_bio)}</p>
</section>"""
    )

    inner_html = "\n\n".join(blocks)
    gzh_section = f'<section id="gzh-content" style="max-width:677px;padding:0;box-sizing:border-box;font-family:{BASE_FONT};">\n\n{inner_html}\n\n</section>'

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(doc_title)} · 公众号排版预览</title>
<style>
  body {{ margin:0; padding:0; background:#f7f7f4; font-family:{BASE_FONT}; }}
  .toolbar {{ position:sticky; top:0; z-index:99; background:#24251f; color:#fff; padding:12px 20px; display:flex; align-items:center; justify-content:space-between; gap:12px; }}
  .toolbar-meta {{ font-size:13px; color:#d1d1c9; }}
  .copy-btn {{ background:#b17816; color:#fff; border:none; border-radius:6px; padding:9px 16px; font-size:13px; font-weight:700; cursor:pointer; }}
  .copy-btn:hover {{ background:#c48a30; }}
  .viewport {{ max-width:390px; margin:24px auto 48px; background:#ffffff; padding:20px 16px; border:1px solid #e5e5df; border-radius:8px; box-shadow:0 4px 20px rgba(0,0,0,0.04); }}
</style>
</head>
<body>
<div class="toolbar">
  <div class="toolbar-meta">手机 390px 预览 · 直接点击右侧按钮复制富文本粘贴进公众号后台</div>
  <button class="copy-btn" onclick="copyToWeChat()">一键复制正文</button>
</div>
<div class="viewport">
{gzh_section}
</div>
<script>
function copyToWeChat() {{
  const el = document.getElementById('gzh-content');
  const range = document.createRange();
  range.selectNodeContents(el);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
  document.execCommand('copy');
  sel.removeAllRanges();
  const btn = document.querySelector('.copy-btn');
  btn.textContent = '已复制，去公众号后台 Ctrl+V 粘贴';
  setTimeout(() => btn.textContent = '一键复制正文', 3000);
}}
</script>
</body>
</html>
"""


def run_smoke_test() -> int:
    sample_md = """# AI Agent 工作流：国内外落地到底差在哪？

> 对比海外开源社区与国内创作者真实使用场景，拆解可复制的提效链路。

## 全球趋势正在变向 | GLOBAL SHIFT

过去半年，海外开发者正从单一对话转向 **多节点并发工作流**，核心关注 `reliability` 和 __可本地复现__。

- 海外强调用标准接口拼接工具链
- 国内创作者更看重低门槛成片与多平台分发效率

## 国内落地的三个差异点 | LOCAL GAP

1. 信息源分散导致人工筛选成本高
2. 跨平台排版与合规检查仍需本地化规则护航
"""
    html_out = render_wechat_html(sample_md, with_first_screen=True)
    assert 'id="gzh-content"' in html_out
    assert "max-width:677px" in html_out
    assert "border-bottom" not in html_out
    assert "PART" in html_out
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tf:
        tf.write(html_out)
        tmp_path = Path(tf.name)
    size = tmp_path.stat().st_size
    tmp_path.unlink(missing_ok=True)
    print(f"[SMOKE OK] wechat_html_renderer generated {size} bytes and cleaned temp file.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Render Markdown into WeChat-compatible inline HTML.")
    parser.add_argument("--input", default=None, help="Input article.md path")
    parser.add_argument("--output", default=None, help="Output wechat_paste.html path")
    parser.add_argument("--no-first-screen", action="store_true")
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()

    if args.smoke_test:
        return run_smoke_test()
    if not args.input or not args.output:
        parser.error("--input and --output are required unless --smoke-test is passed")

    md = Path(args.input).read_text(encoding="utf-8")
    out_html = render_wechat_html(md, with_first_screen=not args.no_first_screen)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(out_html, encoding="utf-8")
    print(f"[OK] Rendered WeChat HTML -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
