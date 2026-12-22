---
name: produce
description: 生产力系统 V2（本地大模型 + 本地生图全链路）：支持 0→1 全链路生产、任意单环节插队接入、本地 MLX 文案/分析/路由推理（tenet / qwen4-35b / qwen3.8-flash-next）、本地 MFLUX 生图（z-image-turbo 默认 + qwen-image-2.1-uncensored 备选）、离线无缝云端降级与可视化控制面板联动，同时保留 `/produce-v1` 原版回退技能。当用户输入「/produce」「跑内容生产：XXX」「选题：XXX」「启动内容生产」「启动生产力系统」「一鱼三吃内容生产」「打开内容工厂面板」，或要求按内容工厂/生产力系统流程处理任意单个环节时激活。
---

# `/produce` · 生产力系统 V2（本地大模型 + 本地生图全链路）

本 Skill 配合插件内置的 **「生产力系统 V2」MCP App 面板**（工具 `open_content_studio`）以及 `content-factory` 编排工程（默认位于 `~/Projects/cloud-ok/_工具制作/content-factory`）工作。支持 **三大入口**：看面板、0→1 全链路、任意环节插入式接入（Drop-In Entry）。

> **回退说明**：本技能（V2）优先调用本地 MLX 文本服务与本地 MFLUX 生图服务；若本地服务未启动，自动平滑降级到宿主推理/生图。**但针对 `x_write`（X 长文写作），若本地 `tenet` 因内存上限（如 `HTTP 507`）或服务异常失败，必须立即停下如实汇报并由用户拍板，严禁静默滑给轻量执行模型直接写稿。**如需强制使用 V1 纯云端原版链路，请改用保留技能 **`/produce-v1`**。

---

## 本地模型分工与质量闭环（V2 默认）

- **本地健康检查**：执行前可运行 `.venv/bin/python -B -m local_models.health` 确认服务在线情况（配置在 `.env` 与 `config/pipeline_config.yaml` 中，严禁打印密钥）。
- **本地文案与推理服务（OpenAI 兼容，端口 `8000`）**：
  - `copywriting`（`--role copywriting`）：默认 **`tenet`**（Gemma 4 26B 去 AI 味文案模型），负责 X 长文撰写/润色、小红书口播与图文、公众号深度正文撰写。**执行 X 长文写稿时，若 `tenet` 返回 `HTTP 507` 等异常，严禁静默滑落到轻量执行模型硬写，必须先停下告知用户。**
  - `analysis`（`--role analysis`）：默认 **`qwen4-35b`**，负责情报母包综合提炼、国内外差异深度对比与复杂逻辑推理。
  - `routing`（`--role routing`）：默认 **`qwen3.8-flash-next`**，负责查询词裂变与单平台原始采集样本提炼。
  - 调用 CLI：`.venv/bin/python -B -m local_models.llm_client --role <copywriting|analysis|routing> --prompt-file <file> --out <out_file>`
- **本地生图服务（OpenAI Images 兼容，端口 `8189`）**：
  - 默认模型：**`z-image-turbo`**（8 步约 60 秒）。
  - 备选高质量模型：**`qwen-image-2.1-uncensored`**（40 步约 75 秒）。
  - 调用 CLI：`.venv/bin/python -B -m local_models.image_client --platform <x|xhs|sph|wechat> --prompt-file <prompt_file> --out <out_png> [--quality high] --json`
  - **生图视觉把关铁律**：每次用默认模型 `z-image-turbo` 出图后，**必须调用 `read_file` 亲自查看生成的图片**；若文字乱码、构图失衡或质感未达预期，立即追加 `--quality high` 用备选模型 `qwen-image-2.1-uncensored` 重绘一次（切记如本地服务彻底离线，则自动回退宿主生图工具）。

---

## 入口 A：仅看面板 / 历史成品

- **用户只说“打开内容工厂 / 打开生产力系统 / 看面板 / 看历史成品”**：直接调用 `open_content_studio()` 即可在右侧辅屏拉起可视化控制面板（不需跑采集）。

---

## 入口 B：0→1 全链路生产（用户输入 `/produce <idea>`、`选题：<idea>` 或 `跑内容生产：<idea>`）

按以下两段式交互 SOP 执行：

### 第一阶段：6 路情报采集与母素材提炼（Workflow 1）

1. 调用 `run_workflow` 执行：
   - `ScriptPath`: `workflows/wf1_collect_and_brief.py`
   - `Cwd`: `~/Projects/cloud-ok/_工具制作/content-factory`
   - `Args`: `{"idea": "<用户输入的 idea>"}`
   - *(默认 `use_local_llm: true`：自动探活本地 `qwen3.8-flash-next` 做裂变与分平台清洗、`qwen4-35b` 综合撰写 `02_brief.md`；若本地未启动则自动回退宿主模型。)*
2. Workflow 1 完成后，读取生成的 `~/Projects/cloud-ok/_内容生产/00_情报与选题库/<run_id>/02_brief.md`（若配置了 `CONTENT_OUTPUT_ROOT` 则以其为准），向用户展示 **3 句精华总结**与点击链接，同时**不要让用户手动打字**，而是直接调用 **`ask_question`** 弹出结构化交互点选卡片，请用户一次性确认 3 个问题：
   - **问题 1（单选）：本次切入角度选哪个？**
     - 将 `02_brief.md` 提炼的 3 个推荐角度列为选项（最推荐的放第一位并带 `(Recommended)` 前缀）。
   - **问题 2（单选）：小红书这次做哪种形态？**
     - `(Recommended) 视频主线（输出唠嗑口播稿 + 提词器 + 双平台差异化封面 + 合规文案）`
     - `图文辅线（输出高收藏图文脚本 + 3:4 封面与信息卡片组图）`
   - **问题 3（单选）：X 推特长文是否同步推送到 Typefully 草稿箱？**
     - `(Recommended) 推送到 Typefully 草稿箱（只存草稿，绝不自动发布）`
     - `仅保存本地 Markdown，暂不推送`

### 第二阶段：热同步与三线并发生产（Workflow 2）

收到用户点选结果后，立即调用 `run_workflow` 执行：
- `ScriptPath`: `workflows/wf2_produce_and_push.py`
- `Cwd`: `~/Projects/cloud-ok/_工具制作/content-factory`
- `Args`:
  ```json
  {
    "run_id": "<run_id>",
    "angle": "<用户选择的切入角度>",
    "xhs_mode": "video 或 image_text",
    "push_typefully": true
  }
  ```

Workflow 2 完成后：
1. 调用 **`open_content_studio(run_id="<run_id>")`** 在右侧辅屏自动打开/刷新「生产力系统 V2」控制面板，方便用户直接预览文稿、封面图、一键复制小晚同款公众号富文本或核验 Typefully 草稿回执；
2. 同时附上 `~/Projects/cloud-ok/_内容生产/04_总览验收台/<run_id>_review.html`（或 `$CONTENT_OUTPUT_ROOT/04_总览验收台/<run_id>_review.html`）与各分类产出目录链接。
3. **自动在 Finder 打开成品文件夹（硬要求）**：对本次产出的 X 文章、小红书图文/视频或公众号文章目录，交付前自动执行 `open "<对应成品目录>"`（在 macOS Finder 中弹出该目录，免去用户手动查找）。

---

## 入口 C：任意环节插入式生产（Drop-In Entry）

当用户带着现成草稿、局部需求或“走内容工厂/生产力系统流程处理某一步”介入时（未提供全链路采集需求），**不强跑 6 路采集**，而是精准路由到对应环节：

### 11 环节标准路由表

| 用户意图关键词 | `stage` | 核心规范 / 执行脚本 | 落盘目标目录 | 面板 Tab |
| :--- | :--- | :--- | :--- | :--- |
| 只要全网采集 / 只要情报母包 | `collect` | 运行 `workflows/wf1_collect_and_brief.py`（止步于 `02_brief.md`） | `00_情报与选题库/<run_id>/` | `brief` |
| 自带素材 / 已有文案跳过采集多线生产 | `brief_to_multi` | `wf2_produce_and_push.py`（传 `lines`、`source_text`/`source_file`、`task_mode`） | 各选中平台 `<run_id>/` | `brief` 或首条选中产线 |
| 小红书文案排版 / 改写 / 2026 合规检查 | `xhs_copy` | **先读 `references/xhs_style_playbook.md`** + 读 `xiaohongshu-promo-studio/references/copywriting_compliance.md` + 可调用 `local_models.llm_client --role copywriting`（`tenet`） | `02_小红书/图文辅线/<run_id>/post.md`（或视频主线 `copywriting.md`） | `xhs` |
| 小红书口播稿 / 提词器 / 视频脚本 | `xhs_script` | **先读 `references/xhs_style_playbook.md`** + 读 `xiaohongshu-promo-studio/SKILL.md` 与 `copywriting_compliance.md` + `local_models.llm_client --role copywriting` | `02_小红书/视频主线/<run_id>/oral_script.md` 等 | `xhs` |
| 小红书 / 视频号封面设计 | `xhs_cover` | **小红书封面先读 `references/xhs_style_playbook.md`**（黑/深灰底+居中Logo+白绿红橙大字、无人脸/箭头/红框/圆圈/爆炸贴）+ `copywriting_compliance.md` + `local_models.image_client --platform xhs`（不满意切 `--quality high`）；视频号维持暖白笔记体区隔（`--platform sph`） | `02_小红书/<主线或辅线>/<run_id>/cover_*.png` | `xhs` |
| 公众号小晚风格排版 / 转一键复制 HTML | `wechat_layout` | 读 `vendor/xiaowan-wechat-layout/SKILL.md`（模式 B）+ 运行 `.venv/bin/python publishers/wechat_html_renderer.py` | `03_微信公众号/<run_id>/article.md` + `wechat_paste.html` | `wechat` |
| 公众号写稿 + 小晚排版全套 | `wechat_write` | 读 `vendor/xiaowan-wechat-layout/SKILL.md` + `local_models.llm_client --role copywriting` + `wechat_html_renderer.py` + `image_client --platform wechat` | `03_微信公众号/<run_id>/` | `wechat` |
| X 长文写作 / 去 AI 味润色 | `x_write` | **先读 `references/x_article_writing_protocol.md`** + 读 `vendor/x-writing-agent/`（先输出「素材入账 + 角度与大纲」停下等确认）+ `local_models.llm_client --role copywriting` + **双闸门硬验收（`originality_quality_gate.py` + `scripts/x_article_style_gate.py`）** + `punk-cover` & `x_article_visual_playbook.md`（原生 `#` + `##` + `>` + 2,000–3,500 字 + Punk `21:9` 封面 + 每节 `4:3` 极简隐喻图） | `01_X推特长文/<run_id>/article.md` | `x` |
| X 文案直接存 Typefully 草稿箱 | `x_push` | 在仓库根目录运行 `.venv/bin/python -B -m publishers.typefully_client`（默认 `--mode article` 推原生 `x_article` 长文章，自动上传内嵌配图；严禁自动发布） | `01_X推特长文/<run_id>/typefully_draft.json` | `x` |
| 为任意平台生成封面图（Punk 风格） | `cover_any` | 读 `vendor/Punk-Posters/skills/punk-cover/SKILL.md`，跑 `local_models.image_client --platform x\|xhs\|sph\|wechat`，`read_file` 自查不满再跑 `--quality high` | 对应平台 `<run_id>/` | 对应平台 Tab |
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
   - **轻量单环节直通执行（如 `xhs_copy` / `wechat_layout` / `x_push` / `cover_any` / `xhs_script` / `wechat_write`）**：
     无需拉起重型多 Agent 编排，直接在当前会话严格读取上表对应的规范文件（如 **`references/xhs_style_playbook.md`**、`copywriting_compliance.md`、`xiaowan-wechat-layout/SKILL.md`、`punk-cover/SKILL.md`），优先调用 `local_models.llm_client`（`tenet` 去 AI 味写作）与 `local_models.image_client`（`z-image-turbo` 默认出图 + `read_file` 验收不合格再用 `--quality high` 切换 `qwen-image-2.1-uncensored`；离线则回退宿主能力），并执行对应渲染/推送脚本，将成品写回 `target_dir`。
     - **小红书「工具书型（图文 & 视频）」铁律**：凡产出小红书内容，均默认遵循 **`references/xhs_style_playbook.md`**——标题约 `22` 字三段式并保留英文工具名、少问句直给结果、无花哨符号；封面固定黑/深灰底（暗纹或真实界面截图）+ 居中工具 Logo + 白主/绿强调/红橙对比大字（无人脸/箭头/红框/圆圈/爆炸贴）；视频纯录屏不露脸、白字黑边字幕、`0–30s` 先给结果再切对比数据卡、每 `10–20s` 交替、结尾数字表干货讲完就走（无点赞关注三连引导）。
     - **保原意约束**：排版与润色默认保留用户核心原意与信息点；若用户明确表示“正文已定稿不要改字”，则严格遵循模式 B，**绝不擅自删改正文句子**，仅做结构加标、HTML 渲染与合规风险提示。
   - **X 长文写作硬门禁（`x_write` 强制两段式确认 + 禁静默降级 + 双脚本验收）**：
     1. **必须先读 `references/x_article_writing_protocol.md`**，对齐字数、加粗、段落、标点与防刷分唯一口径。
     2. **写前必停（阶段 1）**：除非用户首句明确要求“跳过大纲直接出终稿”，否则必须先读取素材与 `vendor/x-writing-agent/rules/x-style.md`、`assets/style-library/爆款画像-按领域.md`（对应题材节），输出 **「📥 素材入账」「💭 内心独白」「📐 标题备选与分节大纲（含精华单篇 2,000–3,500 字 vs 上下篇拆分方案）」** 并用 `ask_question` 等用户拍板，**严禁未确认直接写终稿**。
     3. **写作模型门禁（严禁静默降级）**：调用本地 `tenet` 若报 `HTTP 507` 内存不足、超时或离线，必须停下如实汇报当前内存与错误并请用户选择「释放内存后重跑 `tenet`」或「切换云端强写作模型」，**严禁静默滑给轻量执行模型硬写**。
     4. **双脚本硬验收（缺一不可）**：正文写入 `article.md` 后，必须同时跑通 `python3 vendor/x-writing-agent/scripts/originality_quality_gate.py` 与 `.venv/bin/python scripts/x_article_style_gate.py`（禁对着词表硬塞立场/口语词刷分）。
     5. **X 长文「Punk 风格 × 手机端低认知负载」配图铁律**：执行配图时必须先读 `vendor/Punk-Posters/skills/punk-cover/SKILL.md` 与 `references/x_article_visual_playbook.md`。封面与全部正文插图**统一从 `vendor/Punk-Posters/styles/` 选取互不重复的风格原子**（封面按 X `5:2` → `21:9`，每节 `##` 插图优先 `4:3` 手机友好横幅），一图只讲一个清晰视觉隐喻 + 大留白 + 极短大字标题（≤10 字），**严禁高密度文字墙/复杂仪表盘/缩略图看不清的小字**。成品落盘到 `cover.png` 与 `images/` 后**逐张调用 `read_file` 核验汉字笔画与手机可读性**，再以 `![一句话图注](images/fig_0X_*.png)` 自然嵌入各节承接句之后。
   - **自带素材多线并发（`brief_to_multi`）**：
     调用 `run_workflow` 运行 `workflows/wf2_produce_and_push.py`，传入 `lines`（如 `["xhs", "wechat"]`）、`source_text` 或 `source_file`、`task_mode`（`full` / `format_only` / `layout_only` / `cover_only` / `push_only`）、`custom_instruction` 与 `xhs_mode` / `push_typefully`。
   - **仅情报采集（`collect`）**：
     调用 `run_workflow` 运行 `workflows/wf1_collect_and_brief.py`（传入 `idea`、`slug`、`platforms`），生成 `02_brief.md` 后直接交付结果，不自动进入 WF2。

3. **刷新总览验收台**：
   ```bash
   .venv/bin/python publishers/review_dashboard.py --run-id "<run_id>"
   ```

4. **联动侧边面板并直接交付成品**：
   - 调用 `open_content_studio(run_id="<run_id>", tab="<default_tab>")` 自动在右侧辅屏定位到对应平台标签页；
   - **自动在 Finder 打开成品文件夹（硬要求）**：凡完成 X 文章、小红书图文/视频或公众号文章生产/修改，交付前必须执行 `open "<target_dir>"` 在 macOS Finder 中打开对应成品目录；
   - 在对话回复中**直接给出成品全文或核心结果**（方便用户即拿即用），附上落盘文件与 `review.html` 点击链接，并提示用户可随时基于同一个 `run_id` 继续接力下一环节（例如：“下一步如需配封面、转公众号排版或推 Typefully 草稿，直接告诉我即可沿用批次 `<run_id>` 继续制作”）。
