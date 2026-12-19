# AGENTS.md · 生产力系统 V2（Content Factory V2）跨智能体调用协议

本文档面向任意接入本仓库的 AI 智能体（Claude Code、Codex、Cursor、Antigravity、OpenClaw 等）。当你接到用户指令“使用 生产力系统 V2 / content-factory 跑内容生产 / 采集情报 / 渲染公众号 / 推送 X 草稿”时，请严格按以下协议执行（若用户明确指定 `/produce-v1` 回退模式，则跳过本地模型，全程使用宿主推理与生图）。

---

## 0. 环境前置检查

执行任何采集或发布前，先确认：
1. 当前工作目录为仓库根目录（包含 `collectors/`、`publishers/`、`config/`）。
2. 已安装 Python 依赖：`pip install -r requirements.txt`（需使用装有依赖的系统 Python，避免调用空隔离解释器）。
3. 根目录存在 `.env` 文件（参考 `.env.example`），至少配置所需环节的环境变量：
   - 采集 X / 小红书 / Reddit / 公众号：需要 `MONID_API_KEY` 且本机可运行 `monid` CLI
   - 推送 X 草稿：需要 `TYPEFULLY_API_KEY` 与 `TYPEFULLY_SOCIAL_SET_ID`
   - 热同步私有对标库：需要 `GITHUB_X_WRITING_PAT`
   - 自定义产出目录：设置 `CONTENT_OUTPUT_ROOT`（默认读取 `config/pipeline_config.yaml` 中的 `paths.content_output_root`）
   - 本地大模型与生图（V2 默认开启）：`LOCAL_LLM_*`（`127.0.0.1:8000/v1`，`tenet` / `qwen4-35b` / `qwen3.8-flash-next`）与 `LOCAL_IMAGE_*`（`127.0.0.1:8189/v1`，`z-image-turbo` 默认 + `qwen-image-2.1-uncensored` 备选）。可通过 `.venv/bin/python -B -m local_models.health` 探活；离线时自动回退宿主模型。

---

## 1. 标准两阶段生产 SOP

### 第一阶段：情报采集与母素材提炼

1. **生成查询词裂变（JSON）**：针对用户的主题 `idea`，生成目录安全 `slug`（小写英文/数字/下划线，≤24 字符）及三维度检索词：
   ```json
   {
     "trend": ["...", "..."],
     "workflow": ["...", "..."],
     "pain_diff": ["...", "..."]
   }
   ```
2. **执行 6 路并发采集**：
   ```bash
   python -m collectors.progressive_runner \
     --idea "<主题>" \
     --run-id "<YYYYMMDD_slug>" \
     --queries-json '<上述JSON>'
   ```
   - 如只需部分平台，可加 `--platforms x,github,reddit,youtube,xiaohongshu,wechat`。
   - 采集结果写入 `<CONTENT_OUTPUT_ROOT>/00_情报与选题库/<run_id>/01_raw/`，汇总索引为 `collection_summary.json`。
3. **清洗并生成母素材包 `02_brief.md`**：
   - 读取 `01_raw/*.json`，剔除泛娱乐/纯鸡汤/水贴，保留真实实操步骤、数据与原帖 URL。
   - 写入 `<CONTENT_OUTPUT_ROOT>/00_情报与选题库/<run_id>/02_brief.md`，包含四大板块：
     1. 全球主流趋势情况
     2. 最新玩法方法或类似玩法
     3. 中国与国外差异对比
     4. 3 个推荐选题切入角度与人工把关清单
4. **人工把关确认（必停顿）**：
   - 向用户汇报 3 句精华总结，请用户确认：
     - 切入角度（从 3 个推荐角度中选 1 个）
     - 小红书形态（`video` 视频主线 或 `image_text` 图文辅线）
     - 是否将 X 长文推入 Typefully 草稿箱（`true` / `false`）

### 第二阶段：多平台并发生产与验收

收到用户确认后，依次或并发执行：

1. **（可选）热同步 X 对标写作库**：
   ```bash
   python scripts/sync_x_writing_agent.py --json
   ```
   若成功，可参考 `vendor/x-writing-agent/` 中的写作规范与最新语料；若未配置 PAT，则直接降级使用一线构建者高密度长文口吻。

2. **X 推特长文线**（输出目录：`<CONTENT_OUTPUT_ROOT>/01_X推特长文/<run_id>/`）：
   - 严格遵循 `plugin/skills/produce/references/x_article_writing_protocol.md`（单篇 2,000–3,500 字、行内加粗 ≤6、短段 20–60 字、两段式大纲确认、禁止本地 `tenet` `HTTP 507` 静默滑给轻量模型），撰写长文终稿保存至 `article.md`。
   - 运行双脚本硬验收：`python3 vendor/x-writing-agent/scripts/originality_quality_gate.py -a "<x_dir>/article.md"` 与 `.venv/bin/python scripts/x_article_style_gate.py --article "<x_dir>/article.md"`。
   - （可选）按 `plugin/skills/produce/references/x_article_visual_playbook.md` 与 `vendor/Punk-Posters/skills/punk-cover/SKILL.md` 生成 `21:9` 封面 `cover.png` 与每节 `4:3` 极简隐喻图。
   - 若用户确认推送 Typefully，执行：
     ```bash
     .venv/bin/python -B -m publishers.typefully_client \
       --title "<文章标题>" \
       --article "<x_dir>/article.md" \
       --out "<x_dir>/typefully_draft.json"
     ```
     （如有封面追加 `--cover "<x_dir>/cover.png"`）。

3. **小红书线**（输出目录：`<CONTENT_OUTPUT_ROOT>/02_小红书/<视频主线|图文辅线>/<run_id>/`）：
   - 统一遵循 **`plugin/skills/produce/references/xhs_style_playbook.md`**（「工具书型 / 收藏高于点赞」默认风格：平均 `22` 字三段式标题、英文工具名保留、陈述结果少问句、无花哨符号；固定黑/深灰底+居中工具 Logo+白主/绿强调/红橙对比大字封面，无人脸/箭头/红框/圆圈/爆炸贴；视频纯录屏不露脸、白字黑边字幕、`0–30s` 先给成品再切对比数据卡、`10–20s` 交替、结尾数字表干货讲完就走无三连引导）。
   - **视频主线**：输出 `oral_script.md`（工具书型口播与分镜脚本）、`teleprompter.html`（离线滚动提词器）、`copywriting.md`（小红书 + 视频号双平台合规文案）及封面图。
   - **图文辅线**：输出 `post.md`（工具书型高收藏图文脚本）、3:4 封面与黑/深灰信息卡片组图。

4. **微信公众号线**（输出目录：`<CONTENT_OUTPUT_ROOT>/03_微信公众号/<run_id>/`）：
   - 撰写深度长文 Markdown 保存至 `article.md`（使用 `**黑粗主判断**`、`` `橙色概念` ``、`__橙细下划线短动作__`、`## 大章标题 | EN LABEL` 标记）。
   - 调用渲染器生成移动端一键复制 HTML：
     ```bash
     python publishers/wechat_html_renderer.py \
       --input "<wx_dir>/article.md" \
       --output "<wx_dir>/wechat_paste.html"
     ```

5. **生成总览验收台**：
   ```bash
   python publishers/review_dashboard.py --run-id "<run_id>"
   ```
   产出 `<CONTENT_OUTPUT_ROOT>/04_总览验收台/<run_id>_review.html`，并将所有产出目录路径汇报给用户。

---

## 2. 任意环节插入式生产（Drop-In Entry）

当用户不需要从 0 采集全网情报，而是直接从某个中间环节接入（如小红书文案排版、小晚风格公众号排版、X 文案推草稿、单平台封面或自带素材多线并发）时，按本节执行：

### 2.1 初始化或附着标准批次

```bash
python scripts/init_dropin_run.py \
  --stage <stage> \
  [--run-id "<已有run_id>"] \
  [--slug "<英文短标识>"] \
  [--xhs-mode video|image_text] \
  [--platform x|xhs|wechat] \
  [--source-file "<素材文件>" | --source-text "<原始文案>"] \
  [--note "<补充约束>"]
```

支持的 `--stage` 速查表：

| `stage` | 适用场景 | 目标目录 | 默认面板 Tab |
| :--- | :--- | :--- | :--- |
| `collect` | 仅跑 6 路采集与 `02_brief.md` | `00_情报与选题库/<run_id>/01_raw` | `brief` |
| `brief_to_multi` | 自带素材跳过采集，直接走多线并发 | `00_情报与选题库/<run_id>/` | `brief` |
| `xhs_copy` | 小红书文案排版与 2026 合规检查（先读 `plugin/skills/produce/references/xhs_style_playbook.md`） | `02_小红书/<图文辅线\|视频主线>/<run_id>/` | `xhs` |
| `xhs_script` | 小红书工具书型口播脚本与提词器（先读 `xhs_style_playbook.md`） | `02_小红书/视频主线/<run_id>/` | `xhs` |
| `xhs_cover` | 小红书黑底白绿红工具书封面（先读 `xhs_style_playbook.md`）/ 视频号暖白封面 | `02_小红书/<图文辅线\|视频主线>/<run_id>/` | `xhs` |
| `wechat_layout` | 公众号小晚风格排版（模式 B，不改正文）+ HTML | `03_微信公众号/<run_id>/` | `wechat` |
| `wechat_write` | 公众号深度撰稿 + 小晚排版 + 头图 | `03_微信公众号/<run_id>/` | `wechat` |
| `x_write` | X 推特长文写作（先走 `references/x_article_writing_protocol.md` 素材入账+大纲确认 + 双闸门硬验收 `scripts/x_article_style_gate.py`） | `01_X推特长文/<run_id>/` | `x` |
| `x_push` | X 已有成稿直接推 Typefully 未发布草稿 | `01_X推特长文/<run_id>/` | `x` |
| `cover_any` | 任意指定平台（`--platform x\|xhs\|wechat`）封面 | 对应平台 `<run_id>/` | 对应平台 Tab |
| `review` | 重建总览验收台 HTML | `04_总览验收台/` | `brief` |

### 2.2 Workflow 2 插入式参数（Antigravity `run_workflow`）

`workflows/wf2_produce_and_push.py` 除原有 `{run_id, angle, xhs_mode, push_typefully}` 外，新增以下可选参数：
- `lines`：指定运行产线子集（list 或逗号分隔字符串，如 `["xhs", "wechat"]` 或 `"xhs"`）；默认全选 `["x", "xhs", "wechat"]`。
- `slug`：`run_id` 为空时自动按 `YYYYMMDD_<slug>` 生成批次 ID。
- `source_text` / `source_file`：当 `02_brief.md` 不存在时自动生成自带素材母包并标记 `entry_mode: "dropin"`。
- `task_mode`：`full`（默认）| `format_only` | `layout_only` | `cover_only` | `push_only`。
- `custom_instruction`：透传给各选中产线的补充约束（如“正文已定稿不要改字”）。
- `skip_sync`：默认当未选 `x` 线时自动跳过 `x-writing-agent` 热同步。
- `use_local_llm` / `use_local_image`：默认 `true`（V2 优先使用本地 MLX 文案模型与 MFLUX 生图模型；传入 `false` 可切换 V1 纯宿主回退模式）。
- `image_quality`：`default`（默认 `z-image-turbo`）或 `high`（直接使用 `qwen-image-2.1-uncensored`）；无论默认还是高质量出图，均须用 `read_file` 查看图片验收，不满意再切 `--quality high` 重绘。

### 2.3 收尾验收与联动

单环节或子集生产完成后，统一执行：
```bash
python publishers/review_dashboard.py --run-id "<run_id>"
```
若已挂载 MCP Server，可调用 `open_content_studio(run_id="<run_id>", tab="<default_tab>")` 聚焦对应平台标签页。

---

## 3. 安全红线（所有智能体必须遵守）

- **严禁自动公开发布**：调用 `publishers/typefully_client.py` 只允许创建未发布草稿，绝不得自行修改代码添加 `publish_at` 或绕过人工审核直接发帖。
- **严禁泄露密钥**：不要在日志、回复、Markdown 成品或 Git 提交中打印或写入 `.env` 中的任何 API Key / PAT。
- **严禁编造信源**：`02_brief.md` 与各平台长文中的所有外部观点、数据、案例必须源自 `01_raw/` 真实采集记录并保留原链接。
- **Antigravity Workflow 特别提示**：`workflows/wf1_collect_and_brief.py` 与 `workflows/wf2_produce_and_push.py` 依赖 Antigravity `run_workflow` 运行时注入的 `args` / `agent` / `parallel` / `phase` / `log` 原语；非 Antigravity 智能体请直接按第 1 节调用 `collectors/`、`scripts/` 与 `publishers/` 下的标准 CLI。
