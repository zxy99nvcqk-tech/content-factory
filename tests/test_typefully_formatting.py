"""Regression tests for Typefully X Article Markdown normalization & style gate guards."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from publishers.typefully_client import _normalize_x_article_markdown, prepare_x_article_markdown  # noqa: E402
from scripts.x_article_style_gate import evaluate_article  # noqa: E402


class TestTypefullyFormattingAndGate(unittest.TestCase):
    def test_dedents_indented_fenced_code_blocks(self) -> None:
        md = (
            "# 标题测试\n\n"
            "正文：\n\n"
            "   ```bash\n"
            "   curl -fL https://example.com\n"
            "   mkdir -p ~/Applications\n"
            "   ```\n"
        )
        out = _normalize_x_article_markdown(md)
        self.assertIn("\n```bash\ncurl -fL https://example.com\nmkdir -p ~/Applications\n```\n", out)

    def test_cleans_malformed_bold_spacing_and_slash(self) -> None:
        md = "# 标题测试\n\n高敏资料**/**照片，使用** AES **加密，**Eject** 推出。\n"
        out = _normalize_x_article_markdown(md)
        self.assertIn("高敏资料/照片，使用**AES**加密，**Eject** 推出。", out)
        self.assertNotIn("** AES **", out)
        self.assertNotIn("**/**", out)

        # Two separate bold spans on the same line must NEVER have spaces between them stripped!
        multi = "# 标题\n\n纯中文里 **1 个汉字约消耗 0.6 到 0.7 个 token**（反过来 **1 个 token 约 1.5 到 1.6 个汉字**）。\n"
        out_multi = _normalize_x_article_markdown(multi)
        self.assertEqual(out_multi.strip(), multi.strip())

    def test_strips_inline_backticks_but_preserves_fenced_code(self) -> None:
        md = (
            "# 标题测试\n\n"
            "重型模型 `qwen3.8-flash-next` 与 `max_tokens` 设置。\n\n"
            "```bash\n"
            "echo `uname`\n"
            "```\n"
        )
        out = _normalize_x_article_markdown(md)
        self.assertIn("重型模型 qwen3.8-flash-next 与 max_tokens 设置。", out)
        self.assertIn("echo `uname`", out)

        bad_res = evaluate_article(md, allow_long=True)
        self.assertIn("inline_backticks_warning", {w["code"] for w in bad_res["warnings"]})

        clean_res = evaluate_article(out, allow_long=True)
        self.assertNotIn("inline_backticks_warning", {w["code"] for w in clean_res["warnings"]})

    def test_converts_interrupted_ordered_list_but_preserves_tight_list(self) -> None:
        md = (
            "# 标题测试\n\n"
            "## 一、紧凑列表不变\n\n"
            "1. 第一项\n"
            "2. 第二项\n\n"
            "## 二、被打断的长列表要转换\n\n"
            "1. **步骤一**：说明\n\n"
            "2. **步骤二**：含代码块\n\n"
            "   ```bash\n"
            "   echo ok\n"
            "   ```\n\n"
            "3. **步骤三**：收尾\n"
        )
        out, _ = prepare_x_article_markdown(
            markdown_text=md,
            title="标题测试",
            article_dir=None,
            base_url="https://api.typefully.com/v2",
            api_key="dummy",
            social_set_id=1,
            dry_run=True,
        )
        self.assertIn("1. 第一项\n2. 第二项", out)
        self.assertIn("**1、步骤一**", out)
        self.assertIn("**2、步骤二**", out)
        self.assertIn("**3、步骤三**", out)
        self.assertIn("\n```bash\necho ok\n```\n", out)

    def test_style_gate_catches_new_formatting_errors(self) -> None:
        bad_md = (
            "# 标题测试\n\n"
            "## 一、测试节\n\n"
            "高敏资料**/**照片，使用** AES **加密。\n\n"
            "1. 第一步\n\n"
            "   ```bash\n"
            "   echo hi\n"
            "   ```\n\n"
            "2. 第二步\n"
        )
        res = evaluate_article(bad_md, allow_long=True)
        codes = {e["code"] for e in res["errors"]}
        self.assertIn("indented_fenced_code", codes)
        self.assertIn("malformed_bold_spacing", codes)
        self.assertIn("interrupted_ordered_list", codes)

    def test_style_gate_accepts_clean_formatting(self) -> None:
        good_md = (
            "# 标题测试\n\n"
            "## 一、测试节\n\n"
            "高敏资料/照片，使用 **AES** 加密。\n\n"
            "**第一步：操作**\n\n"
            "```bash\n"
            "echo hi\n"
            "```\n\n"
            "**第二步：验证**\n\n"
            "测试通过。\n"
        )
        res = evaluate_article(good_md, allow_long=True)
        codes = {e["code"] for e in res["errors"]}
        self.assertNotIn("indented_fenced_code", codes)
        self.assertNotIn("malformed_bold_spacing", codes)
        self.assertNotIn("interrupted_ordered_list", codes)


if __name__ == "__main__":
    unittest.main()
