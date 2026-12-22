---
name: produce-v1
description: 生产力系统 V1 原版回退技能（纯云端宿主模型推理与宿主生图）。当本地 MLX/MFLUX 服务离线、未开启，或需要与 V1 原版行为完全一致的回退模式时使用。触发词：「/produce-v1」「回退V1」「用原版生产力系统」。
---

# `/produce-v1` · 生产力系统 V1（原版回退技能）

> 本技能为 **生产力系统 V1 原版保留版本**，全程仅使用宿主自带推理与生图能力（不主动路由至本地 `127.0.0.1:8000` / `127.0.0.1:8189` 服务）。如需使用本地大模型与本地生图加速，请切换到 **`/produce`（生产力系统 V2）**。

本 Skill 配合插件内置的 **「生产力系统 V2」MCP App 面板**（工具 `open_content_studio`）以及 `content-factory` 编排工程（默认位于 `~/Projects/cloud-ok/_工具制作/content-factory`）工作。支持 **三大入口**：看面板、0→1 全链路、任意环节插入式接入（Drop-In Entry）。

---

## 入口 A：仅看面板 / 历史成品

- **用户只说“打开内容工厂 / 看面板 / 看历史成品”**：直接调用 `open_content_studio()` 即可在右侧辅屏拉起可视化控制面板（不需跑采集）。

---

## 入口 B：0→1 全链路生产（用户输入 `/produce-v1 <idea>` 或指定使用原版 V1）

按以下两段式交互 SOP 执行：

### 第一阶段：6 路情报采集与母素材提炼（Workflow 1，强制关闭本地模型）

1. 调用 `run_workflow` 执行：
   - `ScriptPath`: `workflows/wf1_collect_and_brief.py`
   - `Cwd`: `~/Projects/cloud-ok/_工具制作/content-factory`
   - `Args`: `{"idea": "<用户输入的 idea>", "use_local_llm": false}`
2. Workflow 1 完成后，读取生成的 `~/Projects/cloud-ok/_内容生产/00_情报与选题库/<run_id>/02_brief.md`（若配置了 `CONTENT_OUTPUT_ROOT` 则以其为准），向用户展示 **3 句精华总结**与点击链接，同时**不要让用户手动打字**，而是直接调用 **`ask_question`** 弹出结构化交互点选卡片，请用户一次性确认 3 个问题：
   - **问题 1（单选）：本次切入角度选哪个？**
     - 将 `02_brief.md` 提炼的 3 个推荐角度列为选项（最推荐的放第一位并带 `(Recommended)` 前缀）。
   - **问题 2（单选）：小红书这次做哪种形态？**
     - `(Recommended) 视频主线（输出唠嗑口播稿 + 提词器 + 双平台差异化封面 + 合规文案）`
     - `图文辅线（输出高收藏图文脚本 + 3:4 封面与信息卡片组图）`
   - **问题 3（单选）：X 推特长文是否同步推送到 Typefully 草稿箱？**
     - `(Recommended) 推送到 Typefully 草稿箱（只存草稿，绝不自动发布）`
     - `仅保存本地 Markdown，暂不推送`

### 第二阶段：热同步与三线并发生产（Workflow 2，强制关闭本地模型）

收到用户点选结果后，立即调用 `run_workflow` 执行：
- `ScriptPath`: `workflows/wf2_produce_and_push.py`
- `Cwd`: `~/Projects/cloud-ok/_工具制作/content-factory`
- `Args`:
  ```json
  {
    "run_id": "<run_id>",
    "angle": "<用户选择的切入角度>",
    "xhs_mode": "video 或 image_text",
    "push_typefully": true,
    "use_local_llm": false,
    "use_local_image": false
  }
  ```

Workflow 2 完成后：
1. 调用 **`open_content_studio(run_id="<run_id>")`** 在右侧辅屏自动打开/刷新「生产力系统 V2」控制面板，方便用户直接预览文稿、封面图、一键复制小晚同款公众号富文本或核验 Typefully 草稿回执；
2. 同时附上 `~/Projects/cloud-ok/_内容生产/04_总览验收台/<run_id>_review.html`（或 `$CONTENT_OUTPUT_ROOT/04_总览验收台/<run_id>_review.html`）与各分类产出目录链接。

---

## 入口 C：任意环节插入式生产（Drop-In Entry）

当用户带着现成草稿、局部需求或“走内容工厂 V1 原版流程处理某一步”介入时（未提供全链路采集需求），**不强跑 6 路采集**，而是精准路由到对应环节：

### 11 环节标准路由表

| 用户意图关键词 | `stage` | 核心规范 / 执行脚本 | 落盘目标目录 | 面板 Tab |
| :--- | :--- | :--- | :--- | :--- |
| 只要全网采集 / 只要情报母包 | `collect` | 运行 `workflows/wf1_collect_and_brief.py`（`use_local_llm: false`，止步于 `02_brief.md`） | `00_情报与选题库/<run_id>/` | `brief` |
| 自带素材 / 已有文案跳过采集多线生产 | `brief_to_multi` | `wf2_produce_and_push.py`（传 `lines`、`source_text`/`source_file`、`task_mode`，并设 `use_local_llm: false`、`use_local_image: false`） | 各选中平台 `<run_id>/` | `brief` 或首条选中产线 |
| 小红书文案排版 / 改写 / 2026 合规检查 | `xhs_copy` | **先读 `../produce/references/xhs_style_playbook.md`** + 读取 `xiaohongshu-promo-studio/references/copywriting_compliance.md` | `02_小红书/图文辅线/<run_id>/post.md`（或视频主线 `copywriting.md`） | `xhs` |
| 小红书口播稿 / 提词器 / 视频脚本 | `xhs_script` | **先读 `../produce/references/xhs_style_playbook.md`** + 读取 `xiaohongshu-promo-studio/SKILL.md` 与 `copywriting_compliance.md` | `02_小红书/视频主线/<run_id>/oral_script.md` 等 | `xhs` |
| 小红书 / 视频号封面设计 | `xhs_cover` | **小红书封面先读 `../produce/references/xhs_style_playbook.md`**（黑/深灰底+居中Logo+白绿红橙大字、无人脸/箭头/红框/圆圈/爆炸贴）+ `copywriting_compliance.md`；视频号维持暖白笔记体区隔 | `02_小红书/<主线或辅线>/<run_id>/cover_*.png` | `xhs` |
| 公众号小晚风格排版 / 转一键复制 HTML | `wechat_layout` | 读取 `vendor/xiaowan-wechat-layout/SKILL.md`（模式 B）+ 运行 `.venv/bin/python publishers/wechat_html_renderer.py` | `03_微信公众号/<run_id>/article.md` + `wechat_paste.html` | `wechat` |
| 公众号写稿 + 小晚排版全套 | `wechat_write` | 读取 `vendor/xiaowan-wechat-layout/SKILL.md` + `.venv/bin/python publishers/wechat_html_renderer.py` + 可选 `cover_2.35x1.png` | `03_微信公众号/<run_id>/` | `wechat` |
| X 长文写作 / 去 AI 味润色 | `x_write` | 可选 `.venv/bin/python scripts/sync_x_writing_agent.py` + 读 `vendor/x-writing-agent/`（**默认产出原生 X Article 长文章格式：`#` 主标题 + `##` 章节 + `>` 引用 + 内嵌配图，严禁拆成推文串**） | `01_X推特长文/<run_id>/article.md` | `x` |
| X 文案直接存 Typefully 草稿箱 | `x_push` | 在仓库根目录运行 `.venv/bin/python -B -m publishers.typefully_client`（默认 `--mode article` 推原生 `x_article` 长文章，自动上传内嵌配图；严禁自动发布） | `01_X推特长文/<run_id>/typefully_draft.json` | `x` |
| 为任意平台生成封面图（Punk 风格） | `cover_any` | 读取 `vendor/Punk-Posters/skills/punk-cover/SKILL.md`，传 `--platform x\|xhs\|wechat` | 对应平台 `<run_id>/` | 对应平台 Tab |
| 刷新或重建总览验收台 HTML | `review` | 运行 `.venv/bin/python publishers/review_dashboard.py --run-id <run_id>` | `04_总览验收台/<run_id>_review.html` | `brief` |

### 4 步插入式标准 SOP

1. **初始化或附着标准批次**：
   运行命令行获取标准化 `run_id`、落盘路径并写入 `run_meta.json`（若用户指定继续完善某个已有批次，则传 `--run-id <已有run_id>` 附着复用）：
   ```bash
   .venv/bin/python scripts/init_dropin_run.py \
     --stage <stage> \
     [--run-id "<已有run_id>"] \
     [--slug "<英文短标识>"] \
     [--xhs-mode video|image_text] \
     [--platform x|xhs|wechat] \
     [--source-file "<本地文件路径>"] \
     [--note "<用户补充约束>"]
   ```
   （如素材文本较短或方便写文件，可先写入 `00_source_input.md` 或传 `--source-text`。）

2. **按环节类型执行内容工厂流程**：
   - **轻量单环节直通执行（如 `xhs_copy` / `wechat_layout` / `x_push` / `cover_any` / `xhs_script` / `wechat_write` / `x_write`）**：
     无需拉起重型多 Agent 编排，直接在当前会话严格读取上表对应的规范文件（如 **`../produce/references/xhs_style_playbook.md`**、`copywriting_compliance.md`、`xiaowan-wechat-layout/SKILL.md`、`x-writing-agent`、`punk-cover/SKILL.md`）并执行对应渲染/推送脚本，将成品写回 `target_dir`。
     - **小红书「工具书型（图文 & 视频）」铁律**：凡产出小红书内容，均默认遵循 **`../produce/references/xhs_style_playbook.md`**（约 `22` 字三段标题+英文工具名+陈述结果无花哨符号；黑/深灰底+居中Logo+白绿红橙封面且无人脸/箭头/红框/圆圈/爆炸贴；视频纯录屏不露脸、白字黑边字幕、开头先给结果再切对比卡、10–20s 交替、结尾数字表干货讲完就走无三连）。
     - **保原意约束**：排版与润色默认保留用户核心原意与信息点；若用户明确表示“正文已定稿不要改字”，则严格遵循模式 B，**绝不擅自删改正文句子**，仅做结构加标、HTML 渲染与合规风险提示。
   - **自带素材多线并发（`brief_to_multi`）**：
     调用 `run_workflow` 运行 `workflows/wf2_produce_and_push.py`，传入 `lines`（如 `["xhs", "wechat"]`）、`source_text` 或 `source_file`、`task_mode`（`full` / `format_only` / `layout_only` / `cover_only` / `push_only`）、`custom_instruction`、`xhs_mode` / `push_typefully`，以及 `use_local_llm: false`、`use_local_image: false`。
   - **仅情报采集（`collect`）**：
     调用 `run_workflow` 运行 `workflows/wf1_collect_and_brief.py`（传入 `idea`、`slug`、`platforms` 及 `use_local_llm: false`），生成 `02_brief.md` 后直接交付结果，不自动进入 WF2。

3. **刷新总览验收台**：
   ```bash
   .venv/bin/python publishers/review_dashboard.py --run-id "<run_id>"
   ```

4. **联动侧边面板并直接交付成品**：
   - 调用 `open_content_studio(run_id="<run_id>", tab="<default_tab>")` 自动在右侧辅屏定位到对应平台标签页；
   - **自动在 Finder 打开成品文件夹（硬要求）**：凡完成 X 文章、小红书图文/视频或公众号文章生产/修改，交付前必须执行 `open "<target_dir>"` 在 macOS Finder 中打开对应成品目录；
   - 在对话回复中**直接给出成品全文或核心结果**（方便用户即拿即用），附上落盘文件与 `review.html` 点击链接，并提示用户可随时基于同一个 `run_id` 继续接力下一环节。
