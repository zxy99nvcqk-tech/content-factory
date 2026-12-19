# 生产力系统 V2（Content Factory V2）· 本地大模型 + 本地生图全链路内容生产系统

一套面向 AI 智能体与创作者的纯本地全链路内容生产工程：支持 **0→1 全链路**（6 路渐进式全网情报采集、母素材提炼与人工把关、X 推特长文 / 小红书 / 微信公众号三线并发生产）与 **任意环节插入式生产**（自带文案直接走小红书合规排版、小晚公众号排版、X 润色/存草稿、单平台封面或跳采并发），并接入 **本地 MLX 文案/分析/路由推理** 与 **本地 MFLUX 生图后端**（离线自动回退云端，同时保留 `/produce-v1` 原版回退技能），配备 **Typefully 草稿箱安全推送** 与 **MCP App 可视化控制面板**。

> 如果你是其他 AI 智能体（如 Claude Code、Cursor、Codex、OpenClaw 或另一套 Antigravity 实例），请优先阅读根目录的 [`AGENTS.md`](./AGENTS.md) 获取标准化调用协议与命令行入口。

---

## 核心能力与架构

```text
content-factory/
├── collectors/                  # 6 路渐进式采集器 (7d -> 15d -> 30d -> 90d -> 180d)
│   ├── progressive_runner.py    # 并发采集总入口，输出 01_raw/ 与 collection_summary.json
│   ├── x_collector.py           # X (Twitter) 采集 (Monid)
│   ├── xhs_collector.py         # 小红书采集 (Monid)
│   ├── reddit_collector.py      # Reddit 帖子与热评采集 (Monid)
│   ├── wechat_collector.py      # 微信公众号文章采集 (Monid)
│   ├── youtube_collector.py     # YouTube 搜索 + 字幕抓取 (yt-dlp + youtube-transcript-api)
│   ├── github_collector.py      # GitHub 趋势与项目采集
│   ├── monid_client.py          # Monid CLI 封装与重试
│   └── common.py                # 清洗、反娱乐过滤、Jaccard 去重与路径配置
├── publishers/                  # 多平台发布渲染与验收
│   ├── wechat_html_renderer.py  # 小晚风格微信公众号移动端 HTML 一键复制渲染器
│   ├── typefully_client.py      # Typefully API v2 客户端（仅存草稿，严禁自动发布）
│   └── review_dashboard.py      # 生成单页暗色总览验收台 (*_review.html)
├── workflows/                   # Antigravity Workflow 编排脚本
│   ├── wf1_collect_and_brief.py # 第一阶段：查询词裂变 -> 6路采集 -> 清洗 -> 02_brief.md
│   └── wf2_produce_and_push.py  # 第二阶段：热同步对标库 -> 三线并发创作 -> review.html
├── scripts/
│   ├── init_dropin_run.py       # 11 环节插入式生产批次初始化与附着 CLI
│   ├── x_article_style_gate.py  # X Article 字数/加粗/短段/标点/防刷分/脱敏硬检查脚本
│   └── sync_x_writing_agent.py  # 只读热同步 X 写作对标库到 vendor/x-writing-agent
├── tests/                       # 本地模型封装与 X 长文硬检查单测
├── mcp_app/                     # MCP Server + 可视化前端控制面板 (open_content_studio)
├── local_models/                # 生产力系统 V2 本地大模型与本地生图封装
│   ├── config.py                # 读取 env / yaml 优先级解析与密钥脱敏
│   ├── llm_client.py            # OpenAI 兼容本地文案/分析/路由客户端 (tenet/qwen4-35b/qwen3.8-flash-next)
│   ├── image_client.py          # OpenAI Images 兼容本地生图客户端 (z-image-turbo + qwen-image-2.1-uncensored 备选)
│   └── health.py                # 本地大模型与生图服务统一探活 CLI
├── config/
│   ├── pipeline_config.yaml     # 采集时间窗、反娱乐黑名单、Monid 端点、本地模型预设与输出目录配置
│   └── monid_schemas.json       # Monid 端点 Schema 参考
├── plugin/                      # Antigravity 插件与 /produce（V2）+ /produce-v1（回退）Skill 模板
│   └── skills/produce/references/
│       ├── x_article_writing_protocol.md  # X 长文强制两段式大纲确认、防静默降级与双闸门硬协议
│       ├── x_article_visual_playbook.md   # X 长文 Punk 风格 × 手机端低认知负载视觉规范
│       └── xhs_style_playbook.md          # 小红书「工具书型（收藏>点赞）」图文 & 视频统一风格手册
├── .env.example                 # 环境变量模板（真实 .env 已被 .gitignore 忽略）
├── requirements.txt             # Python 依赖清单
└── AGENTS.md                    # 跨智能体调用协议与 CLI 速查手册
```

---

## 快速部署

### 1. 安装 Python 依赖

建议使用 Python 3.11+：

```bash
pip install -r requirements.txt
```

### 2. 安装外部 CLI 依赖

- **Monid CLI**（用于 X / 小红书 / Reddit / 公众号采集）：
  ```bash
  npm install -g @monid-ai/cli
  ```
- **MCP 控制面板依赖**（如需在 Antigravity / Claude Desktop / Cursor 中挂载 MCP Server）：
  ```bash
  cd mcp_app
  npm install
  ```

### 3. 配置 `.env`

复制 `.env.example` 为 `.env` 并填入你自己的密钥（`.env` 不会被提交到 Git）：

```env
MONID_API_KEY=你的_monid_api_key
TYPEFULLY_API_KEY=你的_typefully_api_key
TYPEFULLY_SOCIAL_SET_ID=你的_social_set_id
GITHUB_X_WRITING_PAT=你的_github_pat（仅需拉取私有对标库时填写）
CONTENT_OUTPUT_ROOT=~/Projects/cloud-ok/_内容生产

# 生产力系统 V2 本地模型配置
LOCAL_LLM_BASE_URL=http://127.0.0.1:8000/v1
LOCAL_LLM_API_KEY=你的_local_llm_api_key
LOCAL_LLM_MODEL=tenet
LOCAL_LLM_ANALYSIS_MODEL=qwen4-35b
LOCAL_LLM_ROUTING_MODEL=qwen3.8-flash-next
LOCAL_IMAGE_BASE_URL=http://127.0.0.1:8189/v1
LOCAL_IMAGE_API_KEY=你的_local_image_api_key
LOCAL_IMAGE_MODEL=z-image-turbo
LOCAL_IMAGE_FALLBACK_MODEL=qwen-image-2.1-uncensored
```

> 跨平台/其他机器使用时，可通过 `CONTENT_OUTPUT_ROOT` 覆盖默认产出根目录（也可在 `config/pipeline_config.yaml` 中调整）；若推送到自己的 Typefully 账号，请在 `.env` 中覆盖 `TYPEFULLY_SOCIAL_SET_ID`。

### 4. 拉取 `vendor/` 外部规范库（不入库，按需克隆）

为遵守第三方版权与私有语料隔离边界，`vendor/` 已被 `.gitignore` 忽略。新环境复刻时请按需要拉取：

```bash
# 1. 封面与 X 长文手机友好插图风格库（Punk-Posters）
git clone https://github.com/adrianpunk/Punk-Posters.git vendor/Punk-Posters

# 2. 小晚风格公众号排版规范
git clone https://github.com/cyberxiaowan/xiaowan-wechat-layout-skill.git vendor/xiaowan-wechat-layout

# 3. （可选）热同步私有 X 写作对标库（需在 .env 配置 GITHUB_X_WRITING_PAT；不配也可直接按 x_article_writing_protocol.md 执行）
python scripts/sync_x_writing_agent.py --json
```

> **小红书合规规范提示**：运行小红书产线时，可通过环境变量 `XHS_COMPLIANCE_SKILL_DIR` 指向包含 `SKILL.md` 与 `references/copywriting_compliance.md` 的合规规范目录。

---

## 独立 CLI 用法（不依赖特定框架）

所有核心能力均可通过标准命令行直接调用，任意智能体或自动化脚本皆可复用：

### 1. 运行 6 路渐进式采集

```bash
python -m collectors.progressive_runner \
  --idea "AI Agent 本地内容生产工作流" \
  --run-id "20261129_ai_agent_workflow"
```

可选参数：
- `--platforms x,github,reddit,youtube,xiaohongshu,wechat`：指定要采集的平台子集
- `--queries-json '{"trend":[...],"workflow":[...],"pain_diff":[...]}'`：传入裂变后的精准查询词
- `--out-dir <path>`：自定义原始 JSON 输出目录

### 2. 热同步 X 写作对标库（可选）

```bash
python scripts/sync_x_writing_agent.py --json
```

### 3. 微信公众号 HTML 渲染（小晚风格一键复制）

```bash
python publishers/wechat_html_renderer.py \
  --input path/to/article.md \
  --output path/to/wechat_paste.html
```

支持三种同字号强调语法：
- `**黑粗主判断**`
- `` `橙色概念` ``
- `__橙细下划线短动作__`
- `## 大章标题 | EN LABEL`

### 4. 推送 X 长文到 Typefully 草稿箱（只存草稿）

```bash
.venv/bin/python -B -m publishers.typefully_client \
  --title "文章标题" \
  --article path/to/article.md \
  --cover path/to/cover.png \
  --out path/to/typefully_draft.json
```

### 5. 生成总览验收台

```bash
python publishers/review_dashboard.py --run-id "20261129_ai_agent_workflow"
```

### 6. 插入式单环节批次初始化（任意环节接入）

```bash
python scripts/init_dropin_run.py \
  --stage xhs_copy \
  --slug "xhs_copy_format" \
  --source-file path/to/draft.md \
  --note "保留原意，仅做小红书分段排版与合规词检查"
```

支持 `--stage`：`collect`、`brief_to_multi`、`xhs_copy`、`xhs_script`、`xhs_cover`、`wechat_layout`、`wechat_write`、`x_write`、`x_push`、`cover_any`、`review`。可通过 `--run-id` 附着已有批次继续接力下一环节。

### 7. X 长文硬验收与全量自测

```bash
# X Article 结构、字数、加粗、短段、防刷分与脱敏硬检查
.venv/bin/python scripts/x_article_style_gate.py \
  --article path/to/article.md \
  --forbid-regex "v6|v7"

# 运行单元测试（local_models 与 x_article_style_gate）
.venv/bin/python -m unittest tests/test_local_models.py tests/test_x_article_style_gate.py -v
```

### 8. 本地模型探活、文案推理与本地生图（V2 新增）

```bash
# 统一检查本地文案 (8000) 与本地生图 (8189) 在线状态
.venv/bin/python -B -m local_models.health

# 本地文案模型调用（copywriting=tenet / analysis=qwen4-35b / routing=qwen3.8-flash-next）
.venv/bin/python -B -m local_models.llm_client --role copywriting --prompt "把这段要点润色为去 AI 味口播稿" --json

# 本地生图调用（默认 z-image-turbo，出图后用 read_file 验收；不满可用 --quality high 切 qwen-image-2.1-uncensored）
.venv/bin/python -B -m local_models.image_client --platform wechat --prompt-file cover_prompt.txt --out cover_2.35x1.png --json
```

> 如需临时使用纯云端 V1 原版流程，可调用保留技能 **`/produce-v1`**。

---

## 作为 MCP Server 接入其他智能体

`mcp_app/server.mjs` 是一个标准 stdio MCP Server，可在任何支持 MCP 的客户端（Claude Desktop、Cursor、Claude Code、Antigravity 等）中注册：

```json
{
  "mcpServers": {
    "content-factory-studio": {
      "command": "node",
      "args": ["/absolute/path/to/content-factory/mcp_app/server.mjs"]
    }
  }
}
```

如果使用 Antigravity，可将 [`plugin/`](./plugin) 目录复制到本地插件目录，并修改 `plugin/mcp_config.json` 与 `plugin/skills/produce/SKILL.md` 中的仓库路径即可启用 `/produce` 快捷指令。

---

## 安全说明

- `.env`、`vendor/`、`node_modules/`、`__pycache__/` 均已加入 `.gitignore`，严禁将个人密钥或私有语料提交至仓库。
- `publishers/typefully_client.py` 强制省略 `publish_at` 字段，确保只写入未发布草稿箱，绝不自动公开发布。
