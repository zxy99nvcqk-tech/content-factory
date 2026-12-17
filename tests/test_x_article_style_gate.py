"""Unit tests for scripts.x_article_style_gate."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.x_article_style_gate import evaluate_article

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _make_valid_article() -> str:
    body_para = "我把这台机器改造成日常工作台之后，七成以上的文稿处理和资料检索都能在桌面端离线跑完，体验顺滑得多。"
    paras = "\n\n".join([body_para for _ in range(18)])
    return f"""# 128G 电脑改私人 AI：4 个坑与 6 步复刻

这几天，我把一台桌面主机改造成了本地优先、24 小时在线的私人工作站。

很多人想过这件事，真动手才发现和装个聊天软件完全不同。

## 一、为什么硬件装得下比跑得快更重要

选内存配置时，一个容易被忽略的事实是：**128GB 统一内存比更贵的 96GB 更稳。**

下面这张图能看清内存容量的分界线：

![内存容量与硬盘交换对比](images/fig_01_cloud_vs_local.png)

**1. 单并发与缓冲红线**

全局内存上限锁在 100GB，留出 28GB 给系统本身。

`示例路径 "quoted_in_code" 和 —— 破折号` 在代码块里应该被忽略：

```bash
echo "hello —— world"
```

{paras}

## 二、真机踩坑后的四次纠偏

当时在电脑上折腾后台服务，一上来就遇到权限和锁屏断连的问题。

这里只留第二个判断：**「人管主库，AI 只读不改」才是长期能用的结构。**

说白了，把边界划清之后，机器才能安安静静在后台干活。
"""


class TestXArticleStyleGate(unittest.TestCase):
    def test_valid_article_passes_and_cli_exits_zero(self) -> None:
        article = _make_valid_article()
        res = evaluate_article(article, forbid_patterns=["v6|v7|qingfeng"])
        self.assertTrue(res["passed"], msg=f"Unexpected errors: {res['errors']}")
        self.assertFalse(res["anti_gaming_warning"])

        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "ok.md"
            p.write_text(article, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "scripts" / "x_article_style_gate.py"), "--article", str(p), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["passed"])

    def test_catches_all_style_and_safety_violations(self) -> None:
        long_p_130 = "这是一段故意拉得很长的段落用于测试超过一百二十字的检查规则，" * 5
        long_p_170 = "这是一段故意突破一百六十字硬上限的段落用于测试单段超限失败逻辑，" * 6
        bad_article = f"""# 这是一个故意写得非常非常长而且绝对超过二十六字上限还带着问号的标题吗？

## 二级标题下方直接贴图

![图直接贴在标题下方](images/fig_01_bad.png)

### 非法三级标题

值得注意的是，这里有AI套话，也有“弯引号”和破折号——测试。

我觉得这事儿不是工具不好，而是你没配置好，这也是最核心的痛点。

1\\. 这里还有转义残余。

**1. 小节一** **2. 小节二** **3. 小节三** **4. 小节四** **5. 小节五**
**6. 小节六** **7. 小节七** **8. 小节八** **9. 小节九** **10. 小节十**
**11. 小节十一** **12. 小节十二** **13. 小节十三** **14. 小节十四** **15. 小节十五**
**16. 小节十六** **17. 小节十七**

**你会发现这句加粗里塞了口语词**

这个东西出自 V7 方案，本地路径是 /Users/qingfeng/secret.txt。

{long_p_130}

{long_p_170}
"""
        res = evaluate_article(
            bad_article,
            max_chars=300,
            forbid_patterns=["v6|v7|qingfeng"],
        )
        self.assertFalse(res["passed"])
        codes = {e["code"] for e in res["errors"]}
        expected = {
            "title_too_long",
            "title_question_mark",
            "no_h3_headings",
            "no_image_under_heading",
            "char_count_exceeded",
            "inline_bold_exceeded",
            "total_bold_exceeded",
            "colloquial_in_bold",
            "paragraph_too_long",
            "em_dash_forbidden",
            "curly_quotes_forbidden",
            "escaped_markdown_residue",
            "ai_filler_forbidden",
            "self_praise_forbidden",
            "absolute_negation_forbidden",
            "sensitive_local_user_path",
            "forbidden_pattern_hit",
        }
        missing = expected - codes
        self.assertFalse(missing, msg=f"Missing expected error codes: {missing}; got: {codes}")

    def test_allow_long_only_bypasses_char_count(self) -> None:
        base = _make_valid_article()
        extra = "\n\n".join(["这是合规补充短段，用来把整篇字数稳步拉高到四千字以上。" for _ in range(120)])
        long_valid = base + "\n\n" + extra

        strict_res = evaluate_article(long_valid, max_chars=3800, allow_long=False)
        self.assertFalse(strict_res["passed"])
        self.assertEqual([e["code"] for e in strict_res["errors"]], ["char_count_exceeded"])

        long_res = evaluate_article(long_valid, max_chars=3800, allow_long=True)
        self.assertTrue(long_res["passed"], msg=long_res["errors"])

        # Other violations still fail even with --allow-long
        long_with_dash = long_valid + "\n\n这里加一个破折号——应该继续报错。"
        dash_res = evaluate_article(long_with_dash, max_chars=3800, allow_long=True)
        self.assertFalse(dash_res["passed"])
        self.assertIn("em_dash_forbidden", {e["code"] for e in dash_res["errors"]})

    def test_anti_gaming_warning_triggers_on_keyword_stuffing(self) -> None:
        stuffed = _make_valid_article() + """

我认为这个方案可行。我更倾向于离线处理。我的判断是内存最重要。我不认同全量去云化。

讲真，这事儿没那么复杂。换句话说，你会发现它其实很稳。
"""
        res = evaluate_article(stuffed)
        self.assertTrue(res["anti_gaming_warning"])
        self.assertIn("anti_gaming_warning", {w["code"] for w in res["warnings"]})


if __name__ == "__main__":
    unittest.main()
