import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import * as esbuild from "esbuild";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const cssPath = path.join(__dirname, "ui", "styles.css");
const jsPath = path.join(__dirname, "ui", "app.js");
const outPath = path.join(__dirname, "dist", "app.html");

const css = fs.readFileSync(cssPath, "utf8");
const bundled = await esbuild.build({
  entryPoints: [jsPath],
  bundle: true,
  minify: true,
  format: "iife",
  write: false,
  platform: "browser",
  target: ["es2022"],
});

const jsCode = bundled.outputFiles[0].text;
const html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>内容工厂 · Content Factory Studio</title>
<style>${css}</style>
</head>
<body>
<div class="app-shell">
  <header class="topbar">
    <div class="brand">
      <span id="brand-title" class="brand-title">生产力 V2 · 内容工厂</span>
      <div id="health-pills" class="health-pills"></div>
    </div>
    <div class="toolbar-actions">
      <button id="btn-toggle-engine" type="button">当前: V2 本地（切到 V1）</button>
      <button id="btn-sync" type="button">热同步对标库</button>
      <button id="btn-refresh" type="button">刷新</button>
    </div>
  </header>

  <section id="composer-bar" class="composer-bar">
    <div class="composer-top">
      <div class="mode-switch" role="tablist" aria-label="生产模式切换">
        <button id="mode-btn-full" class="mode-btn active" type="button" data-mode="full">0→1 全链路</button>
        <button id="mode-btn-dropin" class="mode-btn" type="button" data-mode="dropin">⚡ 插入式单环节</button>
      </div>
      <span class="composer-hint">支持从 0 采集，或直接粘入草稿/素材走任意单个内容工厂环节</span>
    </div>

    <div id="full-panel" class="composer-row">
      <input id="idea-input" type="text" placeholder="输入选题 Idea，例如：AI Agent 本地自动化最新玩法..." />
      <button id="btn-start-wf1" class="primary" type="button">① 发起 6 路采集与提炼</button>
    </div>

    <div id="dropin-panel" class="dropin-panel hidden">
      <div class="dropin-controls">
        <select id="dropin-stage" aria-label="选择内容工厂环节">
          <option value="xhs_copy">小红书文案排版与合规优化</option>
          <option value="xhs_script">小红书真人唠嗑口播 / 提词器</option>
          <option value="wechat_layout">微信公众号小晚风格排版（转 HTML）</option>
          <option value="wechat_write">微信公众号写稿 + 小晚排版</option>
          <option value="x_write">X 推特长文写作 / 去 AI 味润色</option>
          <option value="x_push">X 文案直接推 Typefully 草稿箱</option>
          <option value="cover_any">生成平台封面图（Punk 风格）</option>
          <option value="brief_to_multi">自带素材跳过采集 → 多线并发生产</option>
        </select>
        <label id="dropin-attach-wrap" class="check-label">
          <input id="dropin-attach" type="checkbox" />
          <span id="dropin-attach-text">附着到当前选中批次</span>
        </label>
        <button id="btn-start-dropin" class="amber" type="button">⚡ 走内容工厂该环节</button>
      </div>
      <textarea id="dropin-input" rows="3" placeholder="粘贴你的原始文案、素材要点或本地文件路径（也可顺便写上要求，例如：正文已定稿不要改字，只做小晚排版）..."></textarea>
    </div>
  </section>

  <div id="global-notice" class="notice-bar hidden">
    当前为全局独立视图（支持浏览批次、一键复制公众号排版、热同步对标库与推 Typefully 草稿）。如需让 AI 新建采集或插入式改写/排版，请在任意对话中直接输入 <code>/produce 你的idea</code> 或直接说“按内容工厂流程把这段小红书文案排版”。
  </div>

  <div class="main-layout">
    <aside class="sidebar">
      <h3 class="sidebar-title">生产批次 (_内容生产)</h3>
      <div id="runs-list"></div>
    </aside>

    <main class="workspace">
      <div id="wf2-bar" class="wf2-panel hidden">
        <div class="wf2-lines">
          <label class="check-label"><input id="wf2-line-x" type="checkbox" checked /> X长文</label>
          <label class="check-label"><input id="wf2-line-xhs" type="checkbox" checked /> 小红书</label>
          <label class="check-label"><input id="wf2-line-wechat" type="checkbox" checked /> 公众号</label>
        </div>
        <input id="wf2-angle" type="text" placeholder="确认切入角度（留空默认按母包推荐主角度）" />
        <select id="wf2-xhs-mode">
          <option value="video">小红书：视频主线（默认）</option>
          <option value="image_text">小红书：图文辅线</option>
        </select>
        <select id="wf2-push-tf">
          <option value="true">X：推 Typefully 草稿</option>
          <option value="false">X：仅存本地</option>
        </select>
        <button id="btn-start-wf2" class="amber" type="button">② 所选产线开跑</button>
      </div>

      <div class="tabs">
        <button class="tab-btn active" data-tab="brief">情报母包</button>
        <button class="tab-btn" data-tab="x">X 推特长文</button>
        <button class="tab-btn" data-tab="xhs">小红书</button>
        <button class="tab-btn" data-tab="wechat">微信公众号</button>
      </div>

      <div id="tab-content"></div>
    </main>
  </div>
</div>

<div id="gzh-copy-stage"></div>
<div id="toast" class="toast hidden"></div>

<script>${jsCode}</script>
</body>
</html>`;

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, html, "utf8");
const bytes = Buffer.byteLength(html, "utf8");
if (bytes >= 1024 * 1024) {
  throw new Error(`Bundled app.html too large: ${bytes} bytes`);
}
console.log(`[OK] Built ${outPath} (${bytes} bytes)`);
