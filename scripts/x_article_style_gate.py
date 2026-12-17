"""Hard style & safety gate for X Article (native X Article Markdown)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

AI_FILLER_RE = re.compile(
    r"值得注意的是|需要指出的是|总的来说|综上所述|不难发现|由此可见|不可否认|毋庸置疑|"
    r"在这个时代|在当今社会|赋能|助力|深耕|本文|笔者认为|首先[，,]|其次[，,]|最后[，,]|"
    r"接下来我们看|说到这儿"
)
SELF_PRAISE_RE = re.compile(r"最关键|最核心|最值钱|最大的意义|真正重要的是")
ABSOLUTE_NEG_RE = re.compile(r"不是[^，。；\n]{1,20}[，,]而是")
COLLOQUIAL_IN_BOLD_RE = re.compile(r"你会发现|你可能|说白了|讲真|这事儿|换句话说")
ESCAPED_PUNCT_RE = re.compile(r"(?:^|[^\\])\\([.+_*#])")

STANCE_WORDS = (
    "我认为",
    "我更倾向于",
    "我的判断是",
    "我不认同",
    "我支持",
    "我反对",
    "在我看来",
)
COLLOQUIAL_WORDS = (
    "说白了",
    "讲真",
    "这事儿",
    "换句话说",
    "先别急",
    "你想想",
    "你会发现",
    "你可能",
)

SENSITIVE_PATTERNS = (
    ("local_user_path", re.compile(r"/Users/[A-Za-z0-9_.-]+")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9]{16,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})\b")),
)


def _strip_fenced_code_blocks(text: str) -> str:
    """Replace fenced code blocks with empty lines while keeping line structure."""
    lines = text.splitlines()
    out: list[str] = []
    in_fence = False
    fence_char = ""
    for line in lines:
        stripped = line.lstrip()
        if not in_fence:
            m = re.match(r"^(`{3,}|~{3,})", stripped)
            if m:
                in_fence = True
                fence_char = m.group(1)[0]
                out.append("")
                continue
            out.append(line)
        else:
            if stripped.startswith(fence_char * 3):
                in_fence = False
                fence_char = ""
            out.append("")
    return "\n".join(out)


def _strip_inline_code_and_urls(text: str) -> str:
    """Strip inline backtick spans and Markdown link/image URL targets."""
    cleaned = re.sub(r"`[^`\n]+`", " ", text)
    cleaned = re.sub(r"(!?\[[^\]]*\])\([^)\n]+\)", r"\1()", cleaned)
    return cleaned


def _non_ws_len(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def _strip_inline_bold_markers(text: str) -> str:
    return text.replace("**", "")


def evaluate_article(
    text: str,
    *,
    max_chars: int = 3800,
    allow_long: bool = False,
    max_inline_bold: int = 6,
    max_total_bold: int = 16,
    max_long_paras: int = 1,
    forbid_patterns: list[str] | None = None,
) -> dict[str, Any]:
    """Evaluate a native X Article markdown string against style, format, and safety rules."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    norm_text = re.sub(r"\r\n?", "\n", text or "")
    no_fence = _strip_fenced_code_blocks(norm_text)
    prose_no_code = _strip_inline_code_and_urls(no_fence)

    # 1. Title check
    non_empty_lines = [ln.strip() for ln in no_fence.splitlines() if ln.strip()]
    first_line = non_empty_lines[0] if non_empty_lines else ""
    title_text = ""
    if not first_line.startswith("# "):
        errors.append(
            {
                "code": "title_format",
                "message": "首行非空文本必须为 `# 主标题`（原生 X Article 标题）。",
                "detail": first_line[:60],
            }
        )
    else:
        title_text = first_line[2:].strip()
        title_len = _non_ws_len(title_text)
        if title_len == 0:
            errors.append({"code": "title_format", "message": "主标题不能为空。"})
        elif title_len > 26:
            errors.append(
                {
                    "code": "title_too_long",
                    "message": f"主标题过长（{title_len} 字，硬上限 26 字，建议 <=22 字）。",
                    "detail": title_text,
                }
            )
        elif title_len > 22:
            warnings.append(
                {
                    "code": "title_length_warning",
                    "message": f"主标题偏长（{title_len} 字，建议压缩到 22 字以内）。",
                    "detail": title_text,
                }
            )
        if "?" in title_text or "？" in title_text:
            errors.append(
                {
                    "code": "title_question_mark",
                    "message": "主标题禁止使用问句（不得包含 `?` 或 `？`）。",
                    "detail": title_text,
                }
            )

    # 2. Heading hierarchy (forbid ###+ and require ## for articles >= 800 chars)
    h3_lines = [ln.strip() for ln in no_fence.splitlines() if re.match(r"^#{3,6}\s+", ln.strip())]
    if h3_lines:
        errors.append(
            {
                "code": "no_h3_headings",
                "message": f"X Article 正文禁止出现 `###` 及以上级别标题（命中 {len(h3_lines)} 处），请改用独立加粗小节名。",
                "detail": h3_lines[:5],
            }
        )

    h2_lines = [ln.strip() for ln in no_fence.splitlines() if re.match(r"^##\s+", ln.strip())]

    # 3. No image directly below heading
    raw_lines = no_fence.splitlines()
    img_under_heading_hits: list[str] = []
    idx = 0
    while idx < len(raw_lines):
        cur = raw_lines[idx].strip()
        if re.match(r"^#{1,2}\s+", cur):
            j = idx + 1
            while j < len(raw_lines) and not raw_lines[j].strip():
                j += 1
            if j < len(raw_lines) and re.match(r"^!\[[^\]]*\]\([^)]+\)$", raw_lines[j].strip()):
                img_under_heading_hits.append(f"{cur} -> {raw_lines[j].strip()}")
        idx += 1
    if img_under_heading_hits:
        errors.append(
            {
                "code": "no_image_under_heading",
                "message": "禁止把图片紧贴在标题正下方，图片前必须先有一句正文或承接句。",
                "detail": img_under_heading_hits,
            }
        )

    # 4. Character count
    char_count_text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", no_fence)
    char_count_text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", char_count_text)
    char_count = _non_ws_len(char_count_text)

    if char_count >= 800 and not h2_lines:
        errors.append(
            {
                "code": "has_h2_sections",
                "message": "正文 >= 800 字时至少应包含 1 个 `## ` 二级章节标题。",
            }
        )

    if not allow_long and char_count > max_chars:
        errors.append(
            {
                "code": "char_count_exceeded",
                "message": f"正文非空白字符数 {char_count} 超过上限 {max_chars}（默认目标 2000-3500 字；仅在用户明确要求超长版时加 --allow-long）。",
                "detail": {"char_count": char_count, "max_chars": max_chars},
            }
        )

    # 5. Bold density & colloquial-inside-bold check
    standalone_bold_count = 0
    inline_bold_count = 0
    colloquial_in_bold_hits: list[str] = []

    for line in prose_no_code.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.fullmatch(r"\*\*[^*\n]+\*\*", s):
            standalone_bold_count += 1
            inner = s[2:-2]
            if COLLOQUIAL_IN_BOLD_RE.search(inner):
                colloquial_in_bold_hits.append(s)
            continue
        matches = re.findall(r"\*\*([^*\n]+)\*\*", s)
        for inner in matches:
            inline_bold_count += 1
            if COLLOQUIAL_IN_BOLD_RE.search(inner):
                colloquial_in_bold_hits.append(f"**{inner}**")

    total_bold_count = standalone_bold_count + inline_bold_count
    if inline_bold_count > max_inline_bold:
        errors.append(
            {
                "code": "inline_bold_exceeded",
                "message": f"正文行内加粗 {inline_bold_count} 处，超过上限 {max_inline_bold} 处（建议全文核心判断 <= 3 处）。",
                "detail": {"inline_bold": inline_bold_count, "standalone_bold": standalone_bold_count},
            }
        )
    if total_bold_count > max_total_bold:
        errors.append(
            {
                "code": "total_bold_exceeded",
                "message": f"全文总加粗 {total_bold_count} 处（含小节名 {standalone_bold_count} + 行内 {inline_bold_count}），超过上限 {max_total_bold} 处。",
                "detail": {"total_bold": total_bold_count, "max_total_bold": max_total_bold},
            }
        )
    if colloquial_in_bold_hits:
        errors.append(
            {
                "code": "colloquial_in_bold",
                "message": "禁止把口语水词塞进加粗金句中。",
                "detail": colloquial_in_bold_hits[:5],
            }
        )

    # 6. Paragraph length check
    blocks = [b.strip() for b in re.split(r"\n\s*\n", no_fence) if b.strip()]
    long_paras: list[dict[str, Any]] = []
    max_para_chars = 0
    para_count = 0

    for block in blocks:
        first_b_line = block.splitlines()[0].strip()
        if (
            re.match(r"^#{1,6}\s+", first_b_line)
            or re.match(r"^!\[[^\]]*\]\([^)]+\)$", block)
            or first_b_line.startswith(">")
            or re.match(r"^(?:[-*+]|\d+\.)\s+", first_b_line)
            or re.fullmatch(r"\*\*[^*\n]+\*\*", block)
        ):
            continue
        para_count += 1
        plain = _strip_inline_bold_markers(_strip_inline_code_and_urls(block))
        plen = _non_ws_len(plain)
        if plen > max_para_chars:
            max_para_chars = plen
        if plen > 120:
            long_paras.append({"chars": plen, "preview": plain.replace("\n", " ")[:50]})

    if len(long_paras) > max_long_paras or max_para_chars > 160:
        errors.append(
            {
                "code": "paragraph_too_long",
                "message": (
                    f"超 120 字长段共 {len(long_paras)} 处（上限 {max_long_paras} 处），"
                    f"最长段 {max_para_chars} 字（单段硬上限 160 字）。"
                ),
                "detail": long_paras[:5],
            }
        )

    # 7. Punctuation, banned AI fillers, self-praise, absolute negation, escaped markdown
    em_dashes = len(re.findall(r"——", prose_no_code))
    if em_dashes > 0:
        errors.append(
            {
                "code": "em_dash_forbidden",
                "message": f"禁止使用破折号 `——`（命中 {em_dashes} 处），说明请改用冒号或逗号。",
            }
        )

    curly_quotes = len(re.findall(r"[“”]", prose_no_code))
    if curly_quotes > 0:
        errors.append(
            {
                "code": "curly_quotes_forbidden",
                "message": f"禁止使用中文弯引号 `“` `”`（命中 {curly_quotes} 处），请统一改为 `「` `」`。",
            }
        )

    escaped_hits = ESCAPED_PUNCT_RE.findall(prose_no_code)
    if escaped_hits:
        errors.append(
            {
                "code": "escaped_markdown_residue",
                "message": f"检测到未清理的 Markdown 反斜杠转义符（命中 {len(escaped_hits)} 处）。",
                "detail": escaped_hits[:5],
            }
        )

    ai_fillers = AI_FILLER_RE.findall(prose_no_code)
    if ai_fillers:
        errors.append(
            {
                "code": "ai_filler_forbidden",
                "message": f"命中 AI 套话/过渡词（{len(ai_fillers)} 处）。",
                "detail": sorted(set(ai_fillers)),
            }
        )

    self_praise = SELF_PRAISE_RE.findall(prose_no_code)
    if self_praise:
        errors.append(
            {
                "code": "self_praise_forbidden",
                "message": f"命中自我打分/夸饰词（{len(self_praise)} 处）。",
                "detail": sorted(set(self_praise)),
            }
        )

    abs_neg = ABSOLUTE_NEG_RE.findall(prose_no_code)
    if abs_neg:
        errors.append(
            {
                "code": "absolute_negation_forbidden",
                "message": f"命中绝对否定句式「不是 A，而是 B」（{len(abs_neg)} 处），请改写为「不只是……更重要的是……」或直接陈述。",
                "detail": abs_neg[:5],
            }
        )

    # 7b. Typefully / X Article layout regression guards
    # (1) Indented fenced code blocks
    indented_fences = [
        ln.strip()
        for ln in norm_text.splitlines()
        if re.match(r"^[ \t]+(?:`{3,}|~{3,})", ln)
    ]
    if indented_fences:
        errors.append(
            {
                "code": "indented_fenced_code",
                "message": f"检测到带前导缩进的围栏代码块（{len(indented_fences)} 处），会导致 X Article 排版错位，请顶格对齐。",
                "detail": indented_fences[:5],
            }
        )

    # (2) Malformed bold spacing like `** AES **` or standalone `**/**`
    # Check each balanced `**...**` token on the line (non-greedy inside single line)
    bad_bold_hits: list[str] = []
    for ln in prose_no_code.splitlines():
        for m in re.finditer(r"\*\*([^\n]+?)\*\*", ln):
            inner = m.group(1)
            if not inner or "*" in inner:
                continue
            if re.fullmatch(r"[/\\|·•\-—]+", inner) or inner[0] in " \t" or inner[-1] in " \t":
                bad_bold_hits.append(m.group(0))
    if bad_bold_hits:
        errors.append(
            {
                "code": "malformed_bold_spacing",
                "message": f"检测到无效加粗写法（星号内侧带空格或仅加粗斜杠，{len(bad_bold_hits)} 处），发布后会露出原始 `**` 符号。",
                "detail": bad_bold_hits[:5],
            }
        )

    # (3) Interrupted ordered lists within the same ## section (Typefully resets numbering to 1.)
    sec_chunks = re.split(r"(?m)(?=^#{1,2}\s+)", no_fence)
    interrupted_ol_hits: list[str] = []
    for chunk in sec_chunks:
        c_lines = chunk.splitlines()
        ol_idx = [idx_l for idx_l, l in enumerate(c_lines) if re.match(r"^\d+\.\s+", l)]
        if len(ol_idx) >= 2:
            for k in range(len(ol_idx) - 1):
                a, b = ol_idx[k], ol_idx[k + 1]
                between = c_lines[a + 1 : b]
                if any(
                    (not bl.strip())
                    or bl.lstrip().startswith(("```", "~~~", "- ", "* ", "+ ", ">"))
                    or (bl.strip() and not re.match(r"^\d+\.\s+", bl))
                    for bl in between
                ):
                    interrupted_ol_hits.append(c_lines[a].strip()[:40])
                    break
    if interrupted_ol_hits:
        errors.append(
            {
                "code": "interrupted_ordered_list",
                "message": "同一章节内存在被空行/代码块/子列表打断的有序列表，Typefully 导入会全部重置为 `1.`；请改用 `**第一步：…**` 或紧凑单行列表。",
                "detail": interrupted_ol_hits[:5],
            }
        )

    # (4) Inline backticks outside fenced code blocks (X Article shows raw backtick characters)
    inline_bt_hits = re.findall(r"`[^`\n]+`", no_fence)
    if inline_bt_hits:
        warnings.append(
            {
                "code": "inline_backticks_warning",
                "message": f"检测到正文行内反引号（{len(inline_bt_hits)} 处），X Article 会露出原始小点 `` ` ``（推送 Typefully 时会自动剥离，建议直接去掉）。",
                "detail": inline_bt_hits[:6],
            }
        )

    # Check trailing keyword-line residue
    if non_empty_lines:
        last_line = non_empty_lines[-1]
        if (
            not last_line.startswith(("#", ">", "-", "*", "!"))
            and not re.search(r"[。！？.!?…]$", last_line)
            and len(last_line.split()) >= 4
        ):
            warnings.append(
                {
                    "code": "trailing_keywords_warning",
                    "message": "文末最后一行疑似残留空格分隔的关键词标签行，建议移除或放到平台 tags 字段。",
                    "detail": last_line,
                }
            )

    # 8. Sensitive patterns & custom --forbid-regex
    for label, pat in SENSITIVE_PATTERNS:
        hits = pat.findall(norm_text)
        if hits:
            errors.append(
                {
                    "code": f"sensitive_{label}",
                    "message": f"检测到敏感路径或密钥特征（{label}），严禁出现在公开成稿中。",
                    "detail": hits[:3],
                }
            )

    for raw_pat in forbid_patterns or []:
        if not raw_pat:
            continue
        compiled = re.compile(raw_pat, re.IGNORECASE)
        hits = compiled.findall(norm_text)
        if hits:
            errors.append(
                {
                    "code": "forbidden_pattern_hit",
                    "message": f"命中禁止词正则 `{raw_pat}`（{len(hits)} 处）。",
                    "detail": sorted(set(hits))[:8],
                }
            )

    # 9. Anti-gaming check
    stance_types = [w for w in STANCE_WORDS if w in prose_no_code]
    colloquial_types = [w for w in COLLOQUIAL_WORDS if w in prose_no_code]
    total_distinct_gate_tokens = len(stance_types) + len(colloquial_types)
    anti_gaming_warning = len(stance_types) >= 4 or total_distinct_gate_tokens >= 7
    if anti_gaming_warning:
        warnings.append(
            {
                "code": "anti_gaming_warning",
                "message": (
                    f"疑似机械堆砌评分词表（命中 {len(stance_types)} 种立场词 + {len(colloquial_types)} 种口语词），"
                    "请检查是否为了拉高 humanity 分而硬塞词表。"
                ),
                "detail": {"stance_types": stance_types, "colloquial_types": colloquial_types},
            }
        )

    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "anti_gaming_warning": anti_gaming_warning,
        "metrics": {
            "title": title_text,
            "title_chars": _non_ws_len(title_text),
            "char_count": char_count,
            "h2_count": len(h2_lines),
            "h3_count": len(h3_lines),
            "para_count": para_count,
            "long_paras_gt_120": len(long_paras),
            "max_para_chars": max_para_chars,
            "inline_bold_count": inline_bold_count,
            "standalone_bold_count": standalone_bold_count,
            "total_bold_count": total_bold_count,
            "em_dash_count": em_dashes,
            "curly_quote_count": curly_quotes,
            "ai_filler_count": len(ai_fillers),
            "self_praise_count": len(self_praise),
            "absolute_neg_count": len(abs_neg),
            "stance_word_types": stance_types,
            "colloquial_word_types": colloquial_types,
        },
        "errors": errors,
        "warnings": warnings,
    }


def _format_human_report(res: dict[str, Any], article_path: str) -> str:
    m = res["metrics"]
    lines = [
        f"=== X Article Style Gate ({'PASS' if res['passed'] else 'FAIL'}) ===",
        f"file: {article_path}",
        (
            f"title={m['title_chars']}字 | chars={m['char_count']} | h2={m['h2_count']} | "
            f"inline_bold={m['inline_bold_count']} | total_bold={m['total_bold_count']} | "
            f"long_paras(>120)={m['long_paras_gt_120']} (max={m['max_para_chars']})"
        ),
    ]
    if res["errors"]:
        lines.append(f"\n[ERRORS: {res['error_count']}]")
        for err in res["errors"]:
            detail = f" -> {err['detail']}" if "detail" in err else ""
            lines.append(f"  - ({err['code']}) {err['message']}{detail}")
    if res["warnings"]:
        lines.append(f"\n[WARNINGS: {res['warning_count']}]")
        for warn in res["warnings"]:
            detail = f" -> {warn['detail']}" if "detail" in warn else ""
            lines.append(f"  - ({warn['code']}) {warn['message']}{detail}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Hard style and safety gate for native X Article Markdown.")
    parser.add_argument("--article", required=True, help="Path to the X Article markdown file")
    parser.add_argument("--max-chars", type=int, default=3800, help="Max non-whitespace chars unless --allow-long")
    parser.add_argument("--allow-long", action="store_true", help="Allow exceeding --max-chars when user approved long format")
    parser.add_argument("--max-inline-bold", type=int, default=6, help="Max inline bold spans inside body text")
    parser.add_argument("--max-total-bold", type=int, default=16, help="Max total bold spans including standalone subheads")
    parser.add_argument("--max-long-paras", type=int, default=1, help="Max body paragraphs exceeding 120 chars")
    parser.add_argument(
        "--forbid-regex",
        action="append",
        default=[],
        help="Case-insensitive regex for forbidden words/tokens (can be repeated)",
    )
    parser.add_argument("--json", action="store_true", help="Output structured JSON")
    ns = parser.parse_args(argv)

    article_path = Path(ns.article)
    if not article_path.is_file():
        print(f"Article file not found: {article_path}", file=sys.stderr)
        return 2

    text = article_path.read_text(encoding="utf-8")
    res = evaluate_article(
        text,
        max_chars=ns.max_chars,
        allow_long=ns.allow_long,
        max_inline_bold=ns.max_inline_bold,
        max_total_bold=ns.max_total_bold,
        max_long_paras=ns.max_long_paras,
        forbid_patterns=ns.forbid_regex,
    )
    if ns.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(_format_human_report(res, str(article_path)))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
