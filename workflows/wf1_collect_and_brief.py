"""Antigravity Workflow 1: 6-platform progressive collection -> deduplication -> 02_brief.md."""

import asyncio
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

FACTORY_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_ROOT = "~/Projects/cloud-ok/_内容生产"
_VENV_BIN_DIR = FACTORY_ROOT / ".venv" / "bin"
_VENV_PYTHON = _VENV_BIN_DIR / "python"
PYTHON_BIN = (
    str(_VENV_PYTHON)
    if _VENV_PYTHON.exists()
    else (shutil.which("python3") or shutil.which("python") or sys.executable)
)


def _strip_quotes(val: str) -> str:
    s = (val or "").strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1].strip()
    return s


def _read_dotenv_key(env_path: Path, key: str) -> str:
    if not env_path.is_file():
        return ""
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            trimmed = line.strip()
            if not trimmed or trimmed.startswith("#") or "=" not in trimmed:
                continue
            k, v = trimmed.split("=", 1)
            if k.strip() == key:
                return _strip_quotes(v)
    except OSError:
        return ""
    return ""


def _read_yaml_output_root(cfg_path: Path) -> str:
    if not cfg_path.is_file():
        return ""
    try:
        raw = cfg_path.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^\s*content_output_root\s*:\s*(.+?)\s*$", raw, re.MULTILINE)
        if not m:
            return ""
        return _strip_quotes(re.sub(r"\s+#.*$", "", m.group(1)))
    except OSError:
        return ""


def _resolve_output_root() -> Path:
    raw = (
        (os.environ.get("CONTENT_OUTPUT_ROOT") or "").strip()
        or _read_dotenv_key(FACTORY_ROOT / ".env", "CONTENT_OUTPUT_ROOT")
        or _read_yaml_output_root(FACTORY_ROOT / "config" / "pipeline_config.yaml")
        or DEFAULT_OUTPUT_ROOT
    )
    return Path(os.path.expanduser(raw))


def _build_subprocess_env() -> dict:
    env = os.environ.copy()
    if _VENV_BIN_DIR.is_dir():
        cur_path = env.get("PATH", "")
        env["PATH"] = f"{_VENV_BIN_DIR}{os.pathsep}{cur_path}" if cur_path else str(_VENV_BIN_DIR)
    return env


OUTPUT_ROOT = _resolve_output_root()
OUTPUT_BRIEF_ROOT = OUTPUT_ROOT / "00_情报与选题库"

idea = str(args.get("idea") or "").strip()
if not idea:
    raise ValueError("Workflow 1 requires args['idea']")

custom_slug = str(args.get("slug") or "").strip()
platforms_arg = args.get("platforms")

phase("Phase 1: 查询词裂变与目录规划")
log(f"Idea: {idea}")

query_plan = await agent(
    prompt=f"""你是资深全网情报架构师。针对用户输入的主题 idea：「{idea}」
请完成以下拆解（严禁泛娱乐关键词）：
1. 生成目录安全短标识 slug（小写英文+数字+下划线，不超过 24 字符，例如 ai_agent_workflow）。
2. 为“趋势全景（trend）”、“最新实操玩法/工作流（workflow）”、“痛点对比/踩坑（pain_diff）”三类维度各生成 2 条精准检索词（英文为主，兼顾中文工具圈高频词），用于 6 平台并发检索。
只返回 JSON。""",
    schema={
        "type": "object",
        "properties": {
            "slug": {"type": "string"},
            "queries": {
                "type": "object",
                "properties": {
                    "trend": {"type": "array", "items": {"type": "string"}},
                    "workflow": {"type": "array", "items": {"type": "string"}},
                    "pain_diff": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["trend", "workflow", "pain_diff"],
            },
        },
        "required": ["slug", "queries"],
    },
    role="Query Planner",
    model="flash",
)

slug = custom_slug or query_plan["slug"]
date_prefix = datetime.now().strftime("%Y%m%d")
run_id = slug if slug.startswith(date_prefix) else f"{date_prefix}_{slug}"
run_dir = OUTPUT_BRIEF_ROOT / run_id
raw_dir = run_dir / "01_raw"
raw_dir.mkdir(parents=True, exist_ok=True)
log(f"Run ID: {run_id} | Raw Dir: {raw_dir}")

phase("Phase 2: 6 路渐进式并发采集 (7d->15d->30d->90d->180d)")
cmd = [
    PYTHON_BIN,
    "-m",
    "collectors.progressive_runner",
    "--idea",
    idea,
    "--run-id",
    run_id,
    "--queries-json",
    json.dumps(query_plan["queries"], ensure_ascii=False),
    "--out-dir",
    str(raw_dir),
]
if platforms_arg:
    if isinstance(platforms_arg, list):
        cmd.extend(["--platforms", ",".join(platforms_arg)])
    else:
        cmd.extend(["--platforms", str(platforms_arg)])

proc = await asyncio.create_subprocess_exec(
    *cmd,
    cwd=str(FACTORY_ROOT),
    env=_build_subprocess_env(),
    stdout=asyncio.subprocess.PIPE,
    stderr=asyncio.subprocess.PIPE,
)
stdout_b, stderr_b = await proc.communicate()
stdout_txt = stdout_b.decode("utf-8", errors="replace")
stderr_txt = stderr_b.decode("utf-8", errors="replace")
if proc.returncode != 0:
    raise RuntimeError(f"progressive_runner failed ({proc.returncode}): {stderr_txt or stdout_txt}")

summary_path = raw_dir / "collection_summary.json"
summary_data = json.loads(summary_path.read_text(encoding="utf-8"))
log(f"采集完成，总计保留 {summary_data.get('total_items', 0)} 条去重样本。")

phase("Phase 3: 分平台清洗与高信号提炼")
platform_entries = list((summary_data.get("platforms") or {}).items())


async def refine_one(entry):
    pname, pinfo = entry
    raw_file = Path(pinfo["file"])
    if not raw_file.exists() or int(pinfo.get("count", 0)) == 0:
        return {"platform": pname, "ok": False, "digest": f"{pname}: 本次未采集到有效条目（errors={pinfo.get('errors')}）。"}
    try:
        res = await agent(
            prompt=f"""请阅读平台 `{pname}` 的原始采集数据文件：{raw_file}
要求：
1. 剔除漏网的泛娱乐、纯情绪鸡汤、水贴或同质化洗稿内容；
2. 保留真实技术趋势、具体实操步骤/玩法、工具优缺点与用户真实吐槽；
3. 按结构输出精炼中文摘要，每条核心洞察必须保留原文 URL、作者、发布时间及高赞评论原话（如有）。""",
            schema={"type": "string"},
            role=f"Refine {pname}",
            model="flash",
        )
        return {"platform": pname, "ok": True, "digest": res}
    except Exception as exc:
        return {"platform": pname, "ok": False, "digest": f"{pname} 提炼异常已降级跳过: {exc}"}


refined_list = await parallel(platform_entries, refine_one)
for item in refined_list:
    log(f"[{item['platform']}] ok={item['ok']}")

phase("Phase 4: 生成母素材包 02_brief.md")
brief_path = run_dir / "02_brief.md"
refined_bundle = "\n\n---\n\n".join(f"### {x['platform']}\n{x['digest']}" for x in refined_list)

brief_result = await agent(
    prompt=f"""请基于以下 6 平台精炼情报，围绕主题「{idea}」撰写母素材包并保存到 `{brief_path}`：

{refined_bundle}

必须严格按以下四大板块组织 Markdown（所有事实必须附原帖链接与真实数据来源，禁止编造）：
# {idea} · 全网情报母素材包 ({run_id})
## 一、全球主流趋势情况（海外 X / Reddit / YouTube / GitHub 一线共识与数据信号）
## 二、最新玩法方法或类似玩法（具体工作流、开源工具链、可复刻实操路径）
## 三、中国与国外差异对比（国内小红书/公众号关注点 vs 海外关注点、落地信息差）
## 四、3 个推荐选题切入角度与人工把关清单（供用户 1 分钟拍板，含默认小红书视频主线/可选图文辅线确认项）

请使用 write_file 写入 `{brief_path}`，并在完成后用一句话总结核心发现与推荐角度。""",
    schema={"type": "string"},
    role="Master Brief Synthesizer",
    model="inherit",
)

log(f"母素材包已生成: {brief_path}")
print(json.dumps({"run_id": run_id, "brief_path": str(brief_path), "summary": brief_result}, ensure_ascii=False, indent=2))
