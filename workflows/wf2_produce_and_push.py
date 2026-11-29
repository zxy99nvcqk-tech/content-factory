"""Antigravity Workflow 2: Hot-sync x-writing-agent -> 3-line parallel production -> review dashboard."""

import asyncio
import json
import shutil
import sys
from pathlib import Path

PYTHON_BIN = shutil.which("python") or shutil.which("python3") or sys.executable

FACTORY_ROOT = Path(r"F:\_产品制作\content-factory")
OUTPUT_ROOT = Path(r"F:\_内容生产")

run_id = str(args.get("run_id") or "").strip()
if not run_id:
    raise ValueError("Workflow 2 requires args['run_id']")

angle = str(args.get("angle") or "按母素材包推荐的默认主切入角度执行").strip()
xhs_mode = str(args.get("xhs_mode") or "video").strip().lower()
push_typefully = bool(args.get("push_typefully", True))

brief_path = OUTPUT_ROOT / "00_情报与选题库" / run_id / "02_brief.md"
if not brief_path.exists():
    raise FileNotFoundError(f"Brief file not found: {brief_path}")

phase("Phase 1: 对标库热同步 (x-writing-agent)")
sync_proc = await asyncio.create_subprocess_exec(
    PYTHON_BIN,
    str(FACTORY_ROOT / "scripts" / "sync_x_writing_agent.py"),
    "--json",
    cwd=str(FACTORY_ROOT),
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

phase("Phase 2: 三线并发生产 (X / 小红书 / 公众号)")


async def run_x_line():
    x_dir = OUTPUT_ROOT / "01_X推特长文" / run_id
    x_dir.mkdir(parents=True, exist_ok=True)
    x_agent_dir = FACTORY_ROOT / "vendor" / "x-writing-agent"
    punk_skill = FACTORY_ROOT / "vendor" / "Punk-Posters" / "skills" / "punk-cover" / "SKILL.md"
    try:
        res = await agent(
            prompt=f"""你是 X（推特）长文主笔与视觉制片人。
1. 读取母素材包：{brief_path}
2. 选定切入角度：{angle}
3. 若目录 `{x_agent_dir}` 存在，请先读取其中的 `SKILL.md`、`rules/` 与 `corpus/` 最新对标文章，严格按其网感、结构与去 AI 味规则写作；若该目录尚未同步成功，则用专业一线构建者口吻撰写高密度长文（带实操证据与原链接）。
4. 将 X 长文终稿保存到 `{x_dir / 'article.md'}`。
5. 读取 `{punk_skill}`（若有），调用生图能力生成 16:9 横版封面保存到 `{x_dir / 'cover.png'}`（若生图失败则跳过封面仅记录原因）。
6. {"调用 `" + str(FACTORY_ROOT / "publishers" / "typefully_client.py") + "`（参数：`--title \"<文章标题>\" --article \"" + str(x_dir / 'article.md') + "\" --out \"" + str(x_dir / 'typefully_draft.json') + "\"`，若有封面加上 `--cover \"" + str(x_dir / 'cover.png') + "\"`）将文章推入 Typefully 未发布草稿箱（严禁自动发布）。" if push_typefully else "本次配置不推送 Typefully，仅保存本地 article.md。"}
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
    try:
        if not is_img:
            res = await agent(
                prompt=f"""你是小红书 AI 实操视频主线策划。
1. 先读取 `C:\\Users\\Mr Zhang\\.gemini\\config\\skills\\xiaohongshu-promo-studio\\SKILL.md` 及 `references/copywriting_compliance.md`，严格遵守「AI 领域实操与工具教程博主」主定位与 2026 合规红线（禁导流谐音/绝对化用语、前 4-5 个 AI 主赛道标签 + 1-2 个场景词）。
2. 读取母素材包：{brief_path}（聚焦角度：{angle}）。
3. 为本次选题输出完整视频筹备包至 `{xhs_dir}`：
   - `oral_script.md`：真人唠嗑口播逐字稿 + 对应分段时长估算；
   - `teleprompter.html`：离线大字滚动提词器网页；
   - `copywriting.md`：小红书 + 视频号双平台合规标题、正文、章节时间轴占位与评论区引导模板；
   - 调用生图能力生成双平台差异化封面草图（`cover_xhs_3x4.png` 与 `cover_sph_6x7.png`，参考 `{punk_skill}`）。
返回产出文件列表与录屏/配音下一步指引。""",
                schema={"type": "string"},
                role="XHS Video Producer",
                model="inherit",
            )
        else:
            res = await agent(
                prompt=f"""你是小红书 AI 图文主理人。
1. 读取母素材包：{brief_path}（聚焦角度：{angle}），并遵守 `C:\\Users\\Mr Zhang\\.gemini\\config\\skills\\xiaohongshu-promo-studio\\references\\copywriting_compliance.md` 的 2026 合规要求。
2. 编写小红书高收藏干货图文脚本（标题备选、正文、标签）保存到 `{xhs_dir / 'post.md'}`。
3. 参考 `{punk_skill}`，调用生图能力生成 3:4 竖版封面 `cover_3x4.png` 及核心信息卡片组图 `card_01.png`、`card_02.png` 落入 `{xhs_dir}`。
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
    try:
        res = await agent(
            prompt=f"""你是微信公众号深度专栏主笔与排版编辑。
1. 读取母素材包：{brief_path}（切入角度：{angle}）。重点深挖「中国与国外差异对比」与可落地实操框架。
2. 先阅读 `{xiaowan_skill}`，了解小晚同款阅读节奏、段落层级与三种同字号强调标记规则（`**黑粗主判断**`、`` `橙色概念` ``、`__橙细下划线短动作__`，`## 大章标题 | EN LABEL`）。
3. 撰写深度长文 Markdown 并保存至 `{wx_dir / 'article.md'}`。
4. 运行命令 `python "{renderer}" --input "{wx_dir / 'article.md'}" --output "{wx_dir / 'wechat_paste.html'}"` 生成可直接一键复制粘贴进公众号后台的移动端排版 HTML。
5. 参考 `{punk_skill}`，生成 `21:9`（近似 `2.35:1`）公众号头图保存到 `{wx_dir / 'cover_2.35x1.png'}`。
返回生成文件路径。""",
            schema={"type": "string"},
            role="WeChat Producer",
            model="inherit",
        )
        return {"line": "wechat", "ok": True, "detail": res}
    except Exception as exc:
        return {"line": "wechat", "ok": False, "detail": f"公众号线异常: {exc}"}


line_results = await parallel(
    [run_x_line, run_xhs_line, run_wechat_line],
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
            "sync": sync_info,
            "lines": line_results,
            "review_html": str(review_html),
        },
        ensure_ascii=False,
        indent=2,
    )
)
