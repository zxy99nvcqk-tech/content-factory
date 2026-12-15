"""Unit tests for local_models configuration, LLM client, Image client, and health probe."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from local_models.config import (
    LocalImageConfig,
    LocalLLMConfig,
    resolve_local_image_config,
    resolve_local_llm_config,
)
from local_models.health import check_all_health
from local_models.image_client import (
    check_image_health,
    generate_image,
    resolve_image_size,
    validate_image_bytes,
)
from local_models.llm_client import (
    chat,
    chat_json,
    check_llm_health,
    strip_think_blocks,
)

FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 2048
FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 2048
FAKE_WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 2048


def _make_response(status_code: int = 200, json_data=None, text: str = "", content: bytes = b"", headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {"Content-Type": "application/json"}
    resp.content = content
    if json_data is not None:
        resp.json.return_value = json_data
        resp.text = text or json.dumps(json_data)
    else:
        resp.text = text
        resp.json.side_effect = ValueError("No JSON")
    return resp


class TestConfigAndRedaction(unittest.TestCase):
    def test_precedence_and_secret_masking(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            yaml_path = tmp / "pipeline.yaml"
            yaml_path.write_text(
                """
local_models:
  llm:
    base_url: 'http://127.0.0.1:8000/v1'
    default_model: 'yaml-llm'
  image:
    base_url: 'http://127.0.0.1:8189/v1'
    default_model: 'yaml-img'
    fallback_model: 'yaml-img-fb'
""",
                encoding="utf-8",
            )
            env_path = tmp / ".env"
            env_path.write_text(
                "LOCAL_LLM_API_KEY=dummy-env-secret-123\n"
                "LOCAL_LLM_MODEL=tenet\n"
                "LOCAL_IMAGE_API_KEY=dummy-img-secret-456\n",
                encoding="utf-8",
            )
            clean_env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith("LOCAL_LLM_") and not k.startswith("LOCAL_IMAGE_")
            }
            clean_env["LOCAL_LLM_MODEL"] = "proc-override-model"
            with patch.dict(os.environ, clean_env, clear=True):
                llm_cfg = resolve_local_llm_config(config_path=yaml_path, env_path=env_path)
                img_cfg = resolve_local_image_config(config_path=yaml_path, env_path=env_path)

            self.assertEqual(llm_cfg.default_model, "proc-override-model")
            self.assertEqual(llm_cfg.api_key, "dummy-env-secret-123")
            self.assertNotIn("dummy-env-secret-123", repr(llm_cfg))
            pub_llm = llm_cfg.to_public_dict()
            self.assertTrue(pub_llm["api_key_set"])
            self.assertNotIn("api_key", pub_llm)

            self.assertEqual(img_cfg.default_model, "yaml-img")
            self.assertEqual(img_cfg.fallback_model, "yaml-img-fb")
            self.assertNotIn("dummy-img-secret-456", repr(img_cfg))
            pub_img = img_cfg.to_public_dict()
            self.assertTrue(pub_img["api_key_set"])
            self.assertNotIn("api_key", pub_img)


class TestLLMClient(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = LocalLLMConfig(
            base_url="http://127.0.0.1:8000/v1",
            api_key="dummy-llm-key",
            default_model="tenet",
            analysis_model="qwen4-35b",
            routing_model="qwen3.8-flash-next",
        )

    def test_strip_think_blocks(self) -> None:
        raw = "<think>internal thoughts</think>\n\n最终去AI味正文。"
        self.assertEqual(strip_think_blocks(raw), "最终去AI味正文。")
        self.assertEqual(strip_think_blocks("<THINK>abc</THINK>hello"), "hello")

    def test_role_routing_and_fallback(self) -> None:
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(json["model"])
            if json["model"] == "tenet":
                return _make_response(status_code=503, text="service busy dummy-llm-key")
            return _make_response(
                status_code=200,
                json_data={
                    "choices": [{"message": {"content": "<think>plan</think>降级成功"}}],
                    "usage": {"total_tokens": 20},
                },
            )

        with patch("local_models.llm_client.requests.post", side_effect=fake_post):
            res = chat("写一段文案", role="copywriting", cfg=self.cfg)

        self.assertTrue(res["ok"])
        self.assertEqual(calls, ["tenet", "qwen4-35b"])
        self.assertEqual(res["model_used"], "qwen4-35b")
        self.assertTrue(res["fallback_triggered"])
        self.assertEqual(res["content"], "降级成功")
        self.assertNotIn("dummy-llm-key", json.dumps(res))

    def test_chat_json_and_response_format_retry(self) -> None:
        payloads = []

        def fake_post(url, headers=None, json=None, timeout=None):
            payloads.append(dict(json))
            if "response_format" in json:
                return _make_response(status_code=400, text="unsupported parameter: response_format")
            return _make_response(
                status_code=200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": '```json\n{"slug": "ai_demo", "queries": {"trend": ["a"], "workflow": ["b"], "pain_diff": ["c"]}}\n```'
                            }
                        }
                    ]
                },
            )

        with patch("local_models.llm_client.requests.post", side_effect=fake_post):
            res = chat_json("裂变关键词", role="routing", cfg=self.cfg)

        self.assertTrue(res["ok"])
        self.assertEqual(res["model_used"], "qwen3.8-flash-next")
        self.assertEqual(len(payloads), 2)
        self.assertIn("response_format", payloads[0])
        self.assertNotIn("response_format", payloads[1])
        self.assertEqual(res["data"]["slug"], "ai_demo")

    def test_check_llm_health(self) -> None:
        resp = _make_response(
            status_code=200,
            json_data={"data": [{"id": "tenet"}, {"id": "qwen4-35b"}]},
        )
        with patch("local_models.llm_client.requests.get", return_value=resp):
            info = check_llm_health(cfg=self.cfg)
        self.assertTrue(info["reachable"])
        self.assertEqual(info["missing_models"], ["qwen3.8-flash-next"])
        self.assertNotIn("dummy-llm-key", json.dumps(info))


class TestImageClient(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = LocalImageConfig(
            base_url="http://127.0.0.1:8189/v1",
            api_key="dummy-img-key",
            default_model="z-image-turbo",
            fallback_model="qwen-image-2.1-uncensored",
        )

    def test_resolve_image_size_precedence(self) -> None:
        self.assertEqual(resolve_image_size(size="512x512", ratio="3:4", platform="wechat", cfg=self.cfg), "512x512")
        self.assertEqual(resolve_image_size(ratio="2.35:1", platform="xhs", cfg=self.cfg), "1344x576")
        self.assertEqual(resolve_image_size(platform="xhs", cfg=self.cfg), "768x1024")
        self.assertEqual(resolve_image_size(platform="sph", cfg=self.cfg), "768x896")
        self.assertEqual(resolve_image_size(platform="x", cfg=self.cfg), "1280x720")
        self.assertEqual(resolve_image_size(cfg=self.cfg), "1024x1024")

    def test_validate_image_bytes(self) -> None:
        self.assertEqual(validate_image_bytes(FAKE_PNG), (True, "png"))
        self.assertEqual(validate_image_bytes(FAKE_JPEG), (True, "jpeg"))
        self.assertEqual(validate_image_bytes(FAKE_WEBP), (True, "webp"))
        self.assertFalse(validate_image_bytes(b"short")[0])
        self.assertFalse(validate_image_bytes(b"X" * 2048)[0])

    def test_generate_b64_and_auto_fallback(self) -> None:
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(json["model"])
            if json["model"] == "z-image-turbo":
                return _make_response(status_code=500, text="oom")
            return _make_response(
                status_code=200,
                json_data={"data": [{"b64_json": base64.b64encode(FAKE_PNG).decode("ascii")}]},
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "cover.png"
            with patch("local_models.image_client.requests.post", side_effect=fake_post):
                res = generate_image("cyberpunk poster", out, platform="x", cfg=self.cfg)
            self.assertTrue(res["ok"])
            self.assertEqual(calls, ["z-image-turbo", "qwen-image-2.1-uncensored"])
            self.assertEqual(res["model_used"], "qwen-image-2.1-uncensored")
            self.assertTrue(res["fallback_triggered"])
            self.assertEqual(out.read_bytes(), FAKE_PNG)

    def test_generate_url_and_raw_bytes_and_high_quality(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_url = Path(tmpdir) / "from_url.png"
            out_raw = Path(tmpdir) / "from_raw.webp"

            post_url = _make_response(
                status_code=200,
                json_data={"data": [{"url": "http://127.0.0.1:8189/files/1.png"}]},
            )
            get_url = _make_response(
                status_code=200,
                headers={"Content-Type": "image/png"},
                content=FAKE_PNG,
            )
            with patch("local_models.image_client.requests.post", return_value=post_url) as mock_post, patch(
                "local_models.image_client.requests.get", return_value=get_url
            ):
                res1 = generate_image("hq poster", out_url, platform="wechat", quality="high", cfg=self.cfg)
            self.assertTrue(res1["ok"])
            self.assertEqual(mock_post.call_args.kwargs["json"]["model"], "qwen-image-2.1-uncensored")
            self.assertEqual(out_url.read_bytes(), FAKE_PNG)

            post_raw = _make_response(
                status_code=200,
                headers={"Content-Type": "image/webp"},
                content=FAKE_WEBP,
            )
            with patch("local_models.image_client.requests.post", return_value=post_raw):
                res2 = generate_image("raw image", out_raw, platform="xhs", cfg=self.cfg)
            self.assertTrue(res2["ok"])
            self.assertEqual(res2["format"], "webp")
            self.assertEqual(out_raw.read_bytes(), FAKE_WEBP)

    def test_response_format_400_retry(self) -> None:
        seen = []

        def fake_post(url, headers=None, json=None, timeout=None):
            seen.append(dict(json))
            if "response_format" in json:
                return _make_response(status_code=422, text="Extra inputs are not permitted: response_format")
            return _make_response(
                status_code=200,
                json_data={"data": [{"b64_json": base64.b64encode(FAKE_JPEG).decode("ascii")}]},
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "retry.jpg"
            with patch("local_models.image_client.requests.post", side_effect=fake_post):
                res = generate_image("retry test", out, cfg=self.cfg)
            self.assertTrue(res["ok"])
            self.assertEqual(len(seen), 2)
            self.assertIn("response_format", seen[0])
            self.assertNotIn("response_format", seen[1])
            self.assertEqual(out.read_bytes(), FAKE_JPEG)

    def test_check_image_health_404_tolerant(self) -> None:
        resp_404 = _make_response(status_code=404, text="Not Found")
        with patch("local_models.image_client.requests.get", return_value=resp_404):
            info = check_image_health(cfg=self.cfg)
        self.assertTrue(info["reachable"])
        self.assertIn("404", info["note"])
        self.assertNotIn("dummy-img-key", json.dumps(info))

    def test_check_all_health_aggregates(self) -> None:
        with patch("local_models.health.check_llm_health", return_value={"reachable": True}), patch(
            "local_models.health.check_image_health", return_value={"reachable": False}
        ):
            agg = check_all_health()
        self.assertFalse(agg["ok"])
        self.assertTrue(agg["llm"]["reachable"])
        self.assertFalse(agg["image"]["reachable"])


class TestXhsComplianceFallback(unittest.TestCase):
    def test_xhs_compliance_fallback_to_sibling_video_studio(self) -> None:
        from collectors.common import PROJECT_ROOT, resolve_xhs_compliance_paths

        with tempfile.TemporaryDirectory() as fake_home:
            clean_env = {k: v for k, v in os.environ.items() if k != "XHS_COMPLIANCE_SKILL_DIR"}
            with patch.dict(os.environ, clean_env, clear=True):
                skill_dir, skill_md, compliance_md, missing = resolve_xhs_compliance_paths(
                    factory_root=PROJECT_ROOT,
                    home_dir=Path(fake_home),
                )
        self.assertEqual(missing, [])
        self.assertEqual(skill_dir, PROJECT_ROOT.parent / "video-studio" / "plugin" / "skills" / "video")
        self.assertTrue(skill_md.is_file())
        self.assertTrue(compliance_md.is_file())

    def test_xhs_compliance_env_override(self) -> None:
        from collectors.common import PROJECT_ROOT, resolve_xhs_compliance_paths

        with tempfile.TemporaryDirectory() as td:
            custom_dir = Path(td) / "custom_xhs_skill"
            (custom_dir / "references").mkdir(parents=True)
            (custom_dir / "SKILL.md").write_text("# custom\n", encoding="utf-8")
            (custom_dir / "references" / "copywriting_compliance.md").write_text("# comp\n", encoding="utf-8")
            with patch.dict(os.environ, {"XHS_COMPLIANCE_SKILL_DIR": str(custom_dir)}, clear=False):
                skill_dir, skill_md, compliance_md, missing = resolve_xhs_compliance_paths(
                    factory_root=PROJECT_ROOT,
                )
        self.assertEqual(missing, [])
        self.assertEqual(skill_dir, custom_dir)
        self.assertEqual(skill_md, custom_dir / "SKILL.md")
        self.assertEqual(compliance_md, custom_dir / "references" / "copywriting_compliance.md")


if __name__ == "__main__":
    unittest.main()
