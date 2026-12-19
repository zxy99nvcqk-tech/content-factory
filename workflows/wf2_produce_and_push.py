"""Antigravity Workflow 2: Hot-sync x-writing-agent -> selective/3-line parallel production -> review dashboard."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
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


def _resolve_output_root(config_path=None, env_path=None) -> Path:
    try:
        if str(FACTORY_ROOT) not in sys.path:
            sys.path.insert(0, str(FACTORY_ROOT))
        from collectors.common import resolve_output_root as _common_resolve

        return _common_resolve(config_path=config_path, env_path=env_path)
    except Exception:
        pass

    cmd = [PYTHON_BIN, "-B", "-m", "collectors.common", "--print-output-root"]
    if config_path is not None:
        cmd.extend(["--config", str(config_path)])
    if env_path is not None:
        cmd.extend(["--env-file", str(env_path)])
    try:
        out = subprocess.check_output(cmd, cwd=str(FACTORY_ROOT), text=True, timeout=10).strip()
        if out:
            return Path(out)
    except Exception:
        pass

    raw = (os.environ.get("CONTENT_OUTPUT_ROOT") or "").strip() or DEFAULT_OUTPUT_ROOT
    return Path(os.path.expanduser(raw))


def _build_subprocess_env() -> dict:
    env = os.environ.copy()
    if _VENV_BIN_DIR.is_dir():
        cur_path = env.get("PATH", "")
        env["PATH"] = f"{_VENV_BIN_DIR}{os.pathsep}{cur_path}" if cur_path else str(_VENV_BIN_DIR)
    return env


def _resolve_xhs_compliance_paths() -> tuple[Path, Path, Path, list[str]]:
    try:
        if str(FACTORY_ROOT) not in sys.path:
            sys.path.insert(0, str(FACTORY_ROOT))
        from collectors.common import resolve_xhs_compliance_paths

        return resolve_xhs_compliance_paths(factory_root=FACTORY_ROOT)
    except Exception:
        pass

    def _inspect(skill_dir: Path) -> tuple[Path, Path, Path, list[str]]:
        skill_md = skill_dir / "SKILL.md"
        compliance_md = skill_dir / "references" / "copywriting_compliance.md"
        missing: list[str] = []
        if not skill_dir.is_dir():
            missing.append(str(skill_dir))
        if not skill_md.is_file():
            missing.append(str(skill_md))
        if not compliance_md.is_file():
            missing.append(str(compliance_md))
        return skill_dir, skill_md, compliance_md, missing

    raw_dir = (os.environ.get("XHS_COMPLIANCE_SKILL_DIR") or "").strip()
    if raw_dir:
        return _inspect(Path(os.path.expanduser(raw_dir)))

    candidates = [
        Path.home() / ".gemini" / "config" / "skills" / "xiaohongshu-promo-studio",
        FACTORY_ROOT.parent / "video-studio" / "plugin" / "skills" / "video",
    ]
    first_result = None
    for cand in candidates:
        res = _inspect(cand)
        if first_result is None:
            first_result = res
        if not res[3]:
            return res
    assert first_result is not None
    return first_result


OUTPUT_ROOT = _resolve_output_root()

LINE_ALIASES = {
    "x": "x",
    "twitter": "x",
    "xhs": "xhs",
    "xiaohongshu": "xhs",
    "小红书": "xhs",
    "wechat": "wechat",
    "wx": "wechat",
    "gzh": "wechat",
    "公众号": "wechat",
}


def _normalize_lines(raw_lines) -> list[str]:
    if raw_lines is None or raw_lines == "":
        return ["x", "xhs", "wechat"]
    if isinstance(raw_lines, str):
        tokens = [t.strip() for t in raw_lines.split(",") if t.strip()]
    elif isinstance(raw_lines, (list, tuple, set)):
        tokens = [str(t).strip() for t in raw_lines if str(t).strip()]
    else:
        raise ValueError(f"Unsupported args['lines'] type: {type(raw_lines).__name__}")
    resolved: list[str] = []
    for tok in tokens:
        mapped = LINE_ALIASES.get(tok.lower()) or LINE_ALIASES.get(tok)
        if not mapped:
            raise ValueError(f"Unsupported line '{tok}'. Valid options: x, xhs, wechat")
        if mapped not in resolved:
            resolved.append(mapped)
    if not resolved:
        raise ValueError("args['lines'] resolved to empty list; specify at least one of x, xhs, wechat")
    return resolved


def _resolve_run_id(raw_run_id: str, raw_slug: str) -> str:
    if raw_run_id:
        return raw_run_id
    now = datetime.now()
    date_prefix = now.strftime("%Y%m%d")
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw_slug.lower()).strip("_") if raw_slug else ""
    slug = (cleaned or f"dropin_{now.strftime('%H%M%S')}")[:24].rstrip("_") or "dropin"
    if re.match(r"^\d{8}_", slug):
        return slug
    return f"{date_prefix}_{slug}"


selected_lines = _normalize_lines(args.get("lines"))
raw_run_id = str(args.get("run_id") or "").strip()
raw_slug = str(args.get("slug") or "").strip()
run_id = _resolve_run_id(raw_run_id, raw_slug)

angle = str(args.get("angle") or "按母素材包推荐的默认主切入角度执行").strip()
xhs_mode = str(args.get("xhs_mode") or "video").strip().lower()
push_typefully = bool(args.get("push_typefully", True))
task_mode = str(args.get("task_mode") or "full").strip().lower()
custom_instruction = str(args.get("custom_instruction") or "").strip()
source_text = str(args.get("source_text") or "").strip()
source_file = str(args.get("source_file") or "").strip()
use_local_llm = bool(args.get("use_local_llm", True))
use_local_image = bool(args.get("use_local_image", True))
image_quality = str(args.get("image_quality") or "default").strip().lower()
if image_quality not in ("default", "high"):
    image_quality = "default"
skip_sync = (
    bool(args["skip_sync"])
    if "skip_sync" in args and args["skip_sync"] is not None
    else ("x" not in selected_lines)
)

brief_dir = OUTPUT_ROOT / "00_情报与选题库" / run_id
brief_path = brief_dir / "02_brief.md"
meta_path = brief_dir / "run_meta.json"

existing_meta = {}
if meta_path.exists():
    try:
        existing_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        existing_meta = {}

entry_mode = str(existing_meta.get("entry_mode") or ("full" if brief_path.exists() else "dropin"))

if not brief_path.exists():
    raw_input_text = ""
    if source_file:
        src_p = Path(source_file)
        if not src_p.exists():
            raise FileNotFoundError(f"Source file not found: {src_p}")
        raw_input_text = src_p.read_text(encoding="utf-8", errors="replace").strip()
    elif source_text:
        raw_input_text = source_text

    if not raw_input_text:
        raise FileNotFoundError(
            f"Brief file not found: {brief_path}. "
            "For drop-in execution without WF1, pass args['source_text'] or args['source_file']."
        )

    brief_dir.mkdir(parents=True, exist_ok=True)
    (brief_dir / "00_source_input.md").write_text(raw_input_text, encoding="utf-8")
    brief_doc = (
        f"# 用户自带素材插入式接入 ({run_id})\n\n"
        f"> 来源模式：插入式生产（跳过全网采集，直接基于用户提供素材执行 `task_mode={task_mode}`）。\n"
        + (f"> 补充要求：{custom_instruction}\n" if custom_instruction else "")
        + "\n## 原始输入素材\n\n"
        + raw_input_text
        + "\n"
    )
    brief_path.write_text(brief_doc, encoding="utf-8")
    entry_mode = "dropin"

    merged_stages = list(existing_meta.get("stages") or [])
    if "brief_to_multi" not in merged_stages:
        merged_stages.append("brief_to_multi")
    meta_payload = {
        "run_id": run_id,
        "entry_mode": entry_mode,
        "stages": merged_stages,
        "default_tab": selected_lines[0],
        "xhs_mode": "image_text" if xhs_mode in ("image", "image_text", "图文") else "video",
        "note": custom_instruction or str(existing_meta.get("note") or ""),
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    meta_path.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")

phase("Phase 1: 对标库热同步 (x-writing-agent)")
if skip_sync:
    sync_info = {"status": "skipped", "reason": "X line not selected or skip_sync=True"}
    log("已跳过 x-writing-agent 对标库热同步（本次未选 X 线或显式跳过）。")
else:
    sync_proc = await asyncio.create_subprocess_exec(
        PYTHON_BIN,
        str(FACTORY_ROOT / "scripts" / "sync_x_writing_agent.py"),
        "--json",
        cwd=str(FACTORY_ROOT),
        env=_build_subprocess_env(),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    sync_out, sync_err = await sync_proc.communicate()
    sync_txt = sync_out.decode("utf-8", errors="replace").strip()
    sync_info = {"status": "error", "error": sync_err.decode("utf-8", errors="replace")}
    if sync_txt:
        try:
            sync_info = json.loads(sync_txt)
        except json.JSONDecodeError:
            sync_info = {"status": "error", "error": sync_txt}

    if sync_info.get("status") == "ok":
        log(f"对标库热同步成功 @ {sync_info.get('commit', '')[:8]}，共 {sync_info.get('corpus_count', 0)} 篇对标样本。")
    else:
        log(f"[警告] 对标库热同步失败，将使用降级写作规范（请检查 .env 中的 GITHUB_X_WRITING_PAT）: {sync_info.get('error')}")

phase(f"Phase 2: 并发生产 ({', '.join(selected_lines)} | task_mode={task_mode} | local_llm={use_local_llm} | local_img={use_local_image})")
extra_rule_block = (
    f"\n额外强制约束（task_mode={task_mode}）：{custom_instruction}\n"
    if custom_instruction
    else f"\n当前任务模式：task_mode={task_mode}。\n"
)

if use_local_llm:
    local_llm_guidance = (
        f"\n- **本地文案大模型优先（tenet / qwen4-35b）**：撰写或去 AI 味润色长文/口播/图文文案时，优先将完整指令与素材写入临时 prompt 文件，在 `{FACTORY_ROOT}` 下运行 "
        f'`"{PYTHON_BIN}" -B -m local_models.llm_client --role copywriting --prompt-file "<tmp_prompt.txt>" --out "<目标文件>" --json`（深度对比分析可用 `--role analysis` 调用 `qwen4-35b`）；'
        "若返回非 0（如本地服务离线），无缝回退由你直接完成写作。\n"
    )
else:
    local_llm_guidance = "\n- **文案模型模式**：本次显式关闭本地大模型（V1 回退模式），直接由你完成写作。\n"


def _build_local_image_step(platform: str, target_path: Path, desc: str) -> str:
    if not use_local_image:
        return desc
    q_flag = " --quality high" if image_quality == "high" else ""
    return (
        f"{desc} 生图流程：先整理英文/中英混合生图 prompt 写入临时文件，在 `{FACTORY_ROOT}` 下运行 "
        f'`"{PYTHON_BIN}" -B -m local_models.image_client --platform {platform}{q_flag} --prompt-file "<tmp_img_prompt.txt>" --out "{target_path}" --json` '
        f"（默认 `z-image-turbo`，如失败或达不到要求再追加 `--quality high` 用 `qwen-image-2.1-uncensored` 重绘）；"
        f"出图后**必须用 `read_file` 亲自查看 `{target_path}` 检验文字/构图/质感**；若本地生图彻底离线，再回退宿主生图或记录原因跳过。"
    )


async def run_x_line():
    x_dir = OUTPUT_ROOT / "01_X推特长文" / run_id
    x_dir.mkdir(parents=True, exist_ok=True)
    x_agent_dir = FACTORY_ROOT / "vendor" / "x-writing-agent"
    x_writing_protocol = FACTORY_ROOT / "plugin" / "skills" / "produce" / "references" / "x_article_writing_protocol.md"
    x_style_gate = FACTORY_ROOT / "scripts" / "x_article_style_gate.py"
    x_visual_playbook = FACTORY_ROOT / "plugin" / "skills" / "produce" / "references" / "x_article_visual_playbook.md"
    punk_skill = FACTORY_ROOT / "vendor" / "Punk-Posters" / "skills" / "punk-cover" / "SKILL.md"
    mode_guidance = {
        "cover_only": "本次仅需读取文章/母素材并生成 16:9 横版封面保存到 cover.png，无需重写 article.md。",
        "push_only": "本次仅需读取已有 article.md（若不存在再按母素材补全）并推送到 Typefully 草稿箱。",
        "format_only": "本次为润色与去 AI 味排版模式：在不改变用户核心原意与结构的前提下优化节奏并保存至 article.md。",
        "layout_only": "本次为润色与去 AI 味排版模式：在不改变用户核心原意与结构的前提下优化节奏并保存至 article.md。",
    }.get(task_mode, "完整执行 X 长文撰写、16:9 封面生成与可选 Typefully 草稿推送。")
    article_path = x_dir / "article.md"
    cover_path = x_dir / "cover.png"
    draft_path = x_dir / "typefully_draft.json"
    cover_step = (
        "本次为 push_only 模式，跳过封面生成。"
        if task_mode == "push_only"
        else _build_local_image_step(
            "x",
            cover_path,
            f"读取 `{punk_skill}`（若有），生成 16:9 横版封面保存到 `{cover_path}`。",
        )
    )
    if push_typefully and task_mode != "cover_only":
        push_step = (
            f'在仓库根目录 `{FACTORY_ROOT}` 下运行 `"{PYTHON_BIN}" -B -m publishers.typefully_client`（默认 `--mode article`，参数：`--title "<文章标题>" '
            f'--article "{article_path}" --out "{draft_path}"`，若有封面加上 `--cover "{cover_path}"`）'
            "将文章推入 Typefully 原生 `x_article` 未发布草稿箱（严禁自动发布）。"
        )
    else:
        push_step = "本次配置不推送 Typefully，仅保存本地产物。"
    try:
        res = await agent(
            prompt=f"""你是 X（推特）长文主笔与视觉制片人。
1. 读取母素材包：{brief_path}
2. 选定切入角度：{angle}
3. {mode_guidance}{extra_rule_block}{local_llm_guidance}（注意：若调用 `local_models.llm_client` 返回非 0 如 `HTTP 507` 内存不足，务必在回执中显式标注失败模型与具体错误原因，严禁静默隐瞒。）
4. 请先读取 `{x_writing_protocol}`（唯一权威写作与排期口径）；若目录 `{x_agent_dir}` 存在，同时读取其中的 `SKILL.md`、`rules/x-style.md`、`rules/x-risk.md` 与 `assets/style-library/爆款画像-按领域.md`（对应题材节）及 `corpus/` 对标样本，严格执行：单篇目标 **2,000–3,500 字**（硬上限 3,800 字，除非用户明确要求超长版）、行内加粗 ≤6（推荐 ≤3）、总加粗 ≤16、正文段落 20–60 字（超 120 字长段 ≤1 且禁超 160 字）、引号用「」、禁破折号、禁 AI 套话与自我打分词、严禁混入上游原作者人设，且禁止机械塞词刷分。
5. **排版格式、双脚本硬验收与 Punk 手机友好配图铁律（严禁拆成推文串，严禁高信息密度文字墙）**：首行用 `# <文章主标题>`，正文仅使用二级章节 `## `（不使用 `###` 三级标题，可用独立 `**小节标题**` 代替）、`>` 金句引用块与结构化列表。同时请读取 `{punk_skill}` 与 `{x_visual_playbook}`（若存在），除非本次为 `cover_only` / `push_only`，否则封面与正文插图统一使用 `vendor/Punk-Posters/styles/` 中互不重复的风格原子：为每个 `##` 章节定制 1 张 `4:3` 手机友好极简隐喻插图（一图只讲一个核心隐喻 + 大留白 + 极短大字标题 ≤10 字，严禁多格文字墙或密集数据看板），落盘至 `{x_dir / 'images'}` 并**逐张 `read_file` 核验汉字零错字与手机可读性**后，再以 `![一句话图注](images/fig_0X_....png)` 嵌入对应节承接句之后（禁放 `##` 正下方），将 X 长文终稿保存到 `{article_path}`（若 `task_mode=='cover_only'` 且文件已存在则保留）。完成正文后必须依次跑通双脚本硬验收：`"{PYTHON_BIN}" "{x_agent_dir / 'scripts' / 'originality_quality_gate.py'}" -a "{article_path}" -s "{brief_path}"` 与 `"{PYTHON_BIN}" "{x_style_gate}" --article "{article_path}"`（全过再进入推送）。
6. {cover_step}（封面同样严格遵循 `{punk_skill}` 选定一套 Punk 风格编译提示词，X 请求 `5:2` 按最接近支持比例 `21:9` 生成或居中裁切至 `21:9` 并 `read_file` 验收）。
7. {push_step}
返回生成文件路径与草稿状态总结。""",
            schema={"type": "string"},
            role="X Line Producer",
            model="inherit",
        )
        return {"line": "x", "ok": True, "detail": res}
    except Exception as exc:
        return {"line": "x", "ok": False, "detail": f"X 线异常: {exc}"}


async def run_xhs_line():
    is_img = xhs_mode in ("image", "image_text", "图文")
    xhs_dir = OUTPUT_ROOT / "02_小红书" / ("图文辅线" if is_img else "视频主线") / run_id
    xhs_dir.mkdir(parents=True, exist_ok=True)
    punk_skill = FACTORY_ROOT / "vendor" / "Punk-Posters" / "skills" / "punk-cover" / "SKILL.md"
    xhs_style_playbook = FACTORY_ROOT / "plugin" / "skills" / "produce" / "references" / "xhs_style_playbook.md"
    xhs_skill_dir, xhs_skill_md, xhs_compliance_md, missing_xhs = _resolve_xhs_compliance_paths()
    if missing_xhs:
        return {
            "line": "xiaohongshu",
            "ok": False,
            "detail": (
                f"小红书线已中止：缺少必需的合规规范路径（{', '.join(missing_xhs)}）。"
                f"请将 xiaohongshu-promo-studio 规范目录迁入 `{xhs_skill_dir}`，"
                "或设置环境变量 `XHS_COMPLIANCE_SKILL_DIR` 指向规范目录后重试。"
            ),
        }
    try:
        if task_mode == "cover_only":
            xhs_cover_target = xhs_dir / ("cover_3x4.png" if is_img else "cover_xhs_3x4.png")
            xhs_cover_desc = (
                f"严格按 `{xhs_style_playbook}` 模板生成小红书 3:4 竖版封面保存到 `{xhs_cover_target}`"
                "（黑/深灰底 `#0B0D10`/`#161A20` 配键盘/代码暗纹或真实软件界面截图、居中工具 Logo、"
                "3–4 行大字采用白字为主/绿色强调/红或橙色做对比词、沿用笔记/视频短标题；"
                "严禁真人/一次性人脸、箭头、红框、圆圈、卖点爆炸贴与二维码）"
                + (f"（如需视频号同步，请额外用 `--platform sph` 生成浅暖米白笔记体 `{xhs_dir / 'cover_sph_6x7.png'}`）" if not is_img else "")
                + "。"
            )
            res = await agent(
                prompt=f"""你是小红书视觉封面制作人。
1. 先读取 `{xhs_style_playbook}` 与 `{xhs_compliance_md}`，读取母素材包：{brief_path}（聚焦角度：{angle}）。严守黑/深灰底工具书模板与无二维码规范（**不套用 Punk-Posters 海报风**）。{extra_rule_block}
2. {_build_local_image_step("xhs", xhs_cover_target, xhs_cover_desc)}
返回产出文件路径列表。""",
                schema={"type": "string"},
                role="XHS Cover Producer",
                model="inherit",
            )
        elif task_mode in ("format_only", "layout_only"):
            target_file = xhs_dir / ("post.md" if is_img else "copywriting.md")
            res = await agent(
                prompt=f"""你是小红书 AI 实操文案排版与合规编辑。
1. 先读取 `{xhs_style_playbook}` 与 `{xhs_compliance_md}`，严格遵守「工具书型（收藏 > 点赞）」默认风格与 2026 合规红线（禁导流谐音/绝对化用语、前 4-5 个 AI 主赛道标签 + 1-2 个场景词）。
2. 读取输入素材：{brief_path}（切入角度：{angle}）。{extra_rule_block}{local_llm_guidance}
3. 在尽量保留用户原有核心信息与事实的前提下，完成标题备选（2-3 个，平均约 22 字、`工具/对象 + 收益/动作 + 教程/攻略` 三段式、工具名保留英文、陈述结果少问句、无花哨符号）、工具书式干货正文（结尾干净收口，不加点赞关注三连引导）、合规 `#` 标签配比，写入 `{target_file}`。
返回产出文件路径及修改/合规检查要点。""",
                schema={"type": "string"},
                role="XHS Copy Formatter",
                model="inherit",
            )
        elif not is_img:
            xhs_vid_cover = xhs_dir / "cover_xhs_3x4.png"
            sph_vid_cover = xhs_dir / "cover_sph_6x7.png"
            res = await agent(
                prompt=f"""你是小红书 AI 实操视频主线策划。
1. 先读取 `{xhs_style_playbook}`、`{xhs_skill_md}` 及 `{xhs_compliance_md}`，严格遵守「工具书型（收藏 > 点赞）」默认风格与 2026 合规红线（禁导流谐音/绝对化用语、前 4-5 个 AI 主赛道标签 + 1-2 个场景词）。
2. 读取母素材包：{brief_path}（聚焦角度：{angle}）。{extra_rule_block}{local_llm_guidance}
3. 为本次选题输出完整视频筹备包至 `{xhs_dir}`：
   - `oral_script.md`：工具书型口播与分镜脚本（纯电脑录屏不露脸、手机测试仅露手；底部居中白字黑边字幕；开头 0–30s 先给成品结果再切 1 屏对比数据卡；中段按装环境/官方命令/实跑推进，每 10–20s 录屏与文字卡交替，对比卡仅占 2–3 屏，可插极简章节卡；结尾回到总结数字表，口播「好，今天的视频就到这里」干净收口，**不加点赞关注/三连/片尾模板**）；
   - `teleprompter.html`：离线大字滚动提词器网页；
   - `copywriting.md`：标题备选（平均约 22 字、`工具/对象 + 收益/动作 + 教程/攻略` 三段式、工具名保留英文、陈述结果少问句、无花哨符号）+ 小红书/视频号双平台合规正文（无点赞关注引导）+ 精确到秒 `📌 视频章节：` 占位与合规标签；
   - {_build_local_image_step("xhs", xhs_vid_cover, f"严格按 `{xhs_style_playbook}` 生成小红书 3:4 封面 `{xhs_vid_cover}`（黑/深灰底暗纹或真实界面截图 + 居中工具 Logo + 3–4 行白主/绿强调/红橙对比大字；严禁人脸、箭头、红框、圆圈、爆炸贴与二维码）；视频号 6:7 封面 `{sph_vid_cover}` 保持浅暖米白笔记体区隔（请用 `--platform sph`）。")}
返回产出文件列表与录屏/配音下一步指引。""",
                schema={"type": "string"},
                role="XHS Video Producer",
                model="inherit",
            )
        else:
            xhs_img_cover = xhs_dir / "cover_3x4.png"
            res = await agent(
                prompt=f"""你是小红书 AI 图文主理人。
1. 先读取 `{xhs_style_playbook}` 与 `{xhs_compliance_md}`，读取母素材包：{brief_path}（聚焦角度：{angle}）。严格遵守「工具书型（收藏 > 点赞）」默认风格与 2026 合规要求。{extra_rule_block}{local_llm_guidance}
2. 编写小红书工具书型高收藏图文脚本保存到 `{xhs_dir / 'post.md'}`：标题备选（平均约 22 字、`工具/对象 + 收益/动作 + 教程/攻略` 三段式、工具名保留英文、陈述结果少问句、无花哨符号）、克制干货正文（可复制命令/步骤/数据对比，结尾不加点赞关注三连引导）、合规标签（前 4-5 个 AI 主赛道词 + 末尾 1-2 个场景词）。
3. {_build_local_image_step("xhs", xhs_img_cover, f"严格按 `{xhs_style_playbook}` 生成 3:4 竖版封面 `{xhs_img_cover}`（黑/深灰底暗纹或真实界面截图 + 居中工具 Logo + 3–4 行白主/绿强调/红橙对比大字；严禁人脸、箭头、红框、圆圈、爆炸贴与二维码）及黑/深灰工具书数据卡组图 `{xhs_dir / 'card_01.png'}`（成品结果/对比数字表）、`{xhs_dir / 'card_02.png'}`（总结数字表收尾）。")}
返回产出文件列表。""",
                schema={"type": "string"},
                role="XHS Image-Text Producer",
                model="inherit",
            )
        return {"line": "xiaohongshu", "ok": True, "detail": res}
    except Exception as exc:
        return {"line": "xiaohongshu", "ok": False, "detail": f"小红书线异常: {exc}"}


async def run_wechat_line():
    wx_dir = OUTPUT_ROOT / "03_微信公众号" / run_id
    wx_dir.mkdir(parents=True, exist_ok=True)
    xiaowan_skill = FACTORY_ROOT / "vendor" / "xiaowan-wechat-layout" / "SKILL.md"
    punk_skill = FACTORY_ROOT / "vendor" / "Punk-Posters" / "skills" / "punk-cover" / "SKILL.md"
    renderer = FACTORY_ROOT / "publishers" / "wechat_html_renderer.py"
    is_layout_only = task_mode in ("layout_only", "format_only")
    try:
        if task_mode == "cover_only":
            wx_cover_path = wx_dir / "cover_2.35x1.png"
            res = await agent(
                prompt=f"""你是微信公众号视觉封面制作人。
1. 读取母素材包：{brief_path}（切入角度：{angle}）。{extra_rule_block}
2. {_build_local_image_step("wechat", wx_cover_path, f"参考 `{punk_skill}`，生成 `21:9`（近似 `2.35:1`）公众号头图保存到 `{wx_cover_path}`。")}
返回生成文件路径。""",
                schema={"type": "string"},
                role="WeChat Cover Producer",
                model="inherit",
            )
        else:
            wx_cover_path = wx_dir / "cover_2.35x1.png"
            mode_block = (
                "3. 本次为**正文已定稿、只排版（模式 B）**：严格保留输入文章原文内容与结构，不得擅自删改正文句子，仅补充章节英文小标（`## 大章标题 | EN LABEL`）和三种同字号强调标记，保存至"
                if is_layout_only
                else "3. 撰写深度长文 Markdown 并保存至"
            )
            cover_step = (
                "5. 本次为纯排版模式，无需强制重新生图；若用户额外要求或目录暂无头图，可按需生成 `cover_2.35x1.png`。"
                if is_layout_only
                else f"5. {_build_local_image_step('wechat', wx_cover_path, f'参考 `{punk_skill}`，生成 `21:9`（近似 `2.35:1`）公众号头图保存到 `{wx_cover_path}`。')}"
            )
            res = await agent(
                prompt=f"""你是微信公众号深度专栏主笔与排版编辑。
1. 读取母素材包：{brief_path}（切入角度：{angle}）。{"" if is_layout_only else "重点深挖「中国与国外差异对比」与可落地实操框架。"}{extra_rule_block}{"" if is_layout_only else local_llm_guidance}
2. 先阅读 `{xiaowan_skill}`，了解小晚同款阅读节奏、段落层级与三种同字号强调标记规则（`**黑粗主判断**`、`` `橙色概念` ``、`__橙细下划线短动作__`，`## 大章标题 | EN LABEL`）。
{mode_block} `{wx_dir / 'article.md'}`。
4. 运行命令 `"{PYTHON_BIN}" "{renderer}" --input "{wx_dir / 'article.md'}" --output "{wx_dir / 'wechat_paste.html'}"` 生成可直接一键复制粘贴进公众号后台的移动端排版 HTML。
{cover_step}
返回生成文件路径。""",
                schema={"type": "string"},
                role="WeChat Producer",
                model="inherit",
            )
        return {"line": "wechat", "ok": True, "detail": res}
    except Exception as exc:
        return {"line": "wechat", "ok": False, "detail": f"公众号线异常: {exc}"}


LINE_RUNNERS = {
    "x": run_x_line,
    "xhs": run_xhs_line,
    "wechat": run_wechat_line,
}
line_results = await parallel(
    [LINE_RUNNERS[line] for line in selected_lines],
    lambda fn: fn(),
)
for lr in line_results:
    log(f"[{lr['line']}] ok={lr['ok']}")

phase("Phase 3: 生成总览验收台 review.html")
dash_proc = await asyncio.create_subprocess_exec(
    PYTHON_BIN,
    str(FACTORY_ROOT / "publishers" / "review_dashboard.py"),
    "--run-id",
    run_id,
    cwd=str(FACTORY_ROOT),
    env=_build_subprocess_env(),
    stdout=asyncio.subprocess.PIPE,
    stderr=asyncio.subprocess.PIPE,
)
dash_out, dash_err = await dash_proc.communicate()
if dash_proc.returncode != 0:
    raise RuntimeError(f"review_dashboard failed: {dash_err.decode('utf-8', errors='replace')}")

review_html = OUTPUT_ROOT / "04_总览验收台" / f"{run_id}_review.html"
log(f"总览验收台已生成: {review_html}")
print(
    json.dumps(
        {
            "run_id": run_id,
            "entry_mode": entry_mode,
            "selected_lines": selected_lines,
            "task_mode": task_mode,
            "default_tab": selected_lines[0],
            "sync": sync_info,
            "lines": line_results,
            "review_html": str(review_html),
        },
        ensure_ascii=False,
        indent=2,
    )
)
