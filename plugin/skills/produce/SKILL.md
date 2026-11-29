---
name: produce
description: 纯本地全链路内容生产系统（方案1极简唤起+交互式点选确认，并联动内容工厂侧边面板）。当用户输入「/produce」「跑内容生产：XXX」「选题：XXX」「启动内容生产」「一鱼三吃内容生产」或要求「打开内容工厂面板」时激活。
---

# `/produce` · 全链路内容生产与交互控制

本 Skill 配合插件内置的 **「内容工厂」MCP App 面板**（工具 `open_content_studio`）以及 `F:\_产品制作\content-factory\` 编排工程工作。

## 快捷入口

- **用户只说“打开内容工厂 / 看面板 / 看历史成品”**：直接调用 `open_content_studio` 即可在右侧辅屏拉起可视化控制面板（不需跑采集）。
- **用户输入 `/produce <idea>` 或 `选题：<idea>` 或 `跑内容生产：<idea>`**：按以下两段式交互 SOP 执行。

---

## 第一阶段：6 路情报采集与母素材提炼（Workflow 1）

1. 调用 `run_workflow` 执行：
   - `ScriptPath`: `F:\_产品制作\content-factory\workflows\wf1_collect_and_brief.py`
   - `Cwd`: `F:\_产品制作\content-factory`
   - `Args`: `{"idea": "<用户输入的 idea>"}`
2. Workflow 1 完成后，读取生成的 `F:\_内容生产\00_情报与选题库\<run_id>\02_brief.md`，向用户展示 **3 句精华总结**与点击链接，同时**不要让用户手动打字**，而是直接调用 **`ask_question`** 弹出结构化交互点选卡片，请用户一次性确认 3 个问题：
   - **问题 1（单选）：本次切入角度选哪个？**
     - 将 `02_brief.md` 提炼的 3 个推荐角度列为选项（最推荐的放第一位并带 `(Recommended)` 前缀）。
   - **问题 2（单选）：小红书这次做哪种形态？**
     - `(Recommended) 视频主线（输出唠嗑口播稿 + 提词器 + 双平台差异化封面 + 合规文案）`
     - `图文辅线（输出高收藏图文脚本 + 3:4 封面与信息卡片组图）`
   - **问题 3（单选）：X 推特长文是否同步推送到 Typefully 草稿箱？**
     - `(Recommended) 推送到 Typefully 草稿箱（只存草稿，绝不自动发布）`
     - `仅保存本地 Markdown，暂不推送`

---

## 第二阶段：热同步与三线并发生产（Workflow 2）

收到用户点选结果后，立即调用 `run_workflow` 执行：
- `ScriptPath`: `F:\_产品制作\content-factory\workflows\wf2_produce_and_push.py`
- `Cwd`: `F:\_产品制作\content-factory`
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
1. 调用 **`open_content_studio(run_id="<run_id>")`** 在右侧辅屏自动打开/刷新「内容工厂」控制面板，方便用户直接预览文稿、封面图、一键复制小晚同款公众号富文本或核验 Typefully 草稿回执；
2. 同时附上 `F:\_内容生产\04_总览验收台\<run_id>_review.html` 与各分类产出目录链接。
