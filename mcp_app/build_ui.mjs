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
      <span class="brand-title">内容工厂 Studio</span>
      <div id="health-pills" class="health-pills"></div>
    </div>
    <div class="toolbar-actions">
      <button id="btn-sync">热同步对标库</button>
      <button id="btn-refresh">刷新</button>
    </div>
  </header>

  <section id="composer-bar" class="composer-bar hidden">
    <input id="idea-input" type="text" placeholder="输入选题 Idea，例如：AI Agent 本地自动化最新玩法..." />
    <button id="btn-start-wf1" class="primary">① 发起 6 路采集与提炼</button>
  </section>

  <div id="global-notice" class="notice-bar hidden">
    当前为全局独立视图（支持浏览批次、一键复制公众号排版、热同步对标库与推 Typefully 草稿）。如需让 AI 新建采集或改写，请在任意对话中直接输入 <code>/produce 你的idea</code> 或从对话右侧 <code>+</code> 菜单打开「内容工厂」。
  </div>

  <div class="main-layout">
    <aside class="sidebar">
      <h3 class="sidebar-title">生产批次 (F:\_内容生产)</h3>
      <div id="runs-list"></div>
    </aside>

    <main class="workspace">
      <div id="wf2-bar" class="wf2-panel hidden">
        <input id="wf2-angle" type="text" placeholder="确认切入角度（留空默认按母包推荐主角度）" />
        <select id="wf2-xhs-mode">
          <option value="video">小红书：视频主线（默认）</option>
          <option value="image_text">小红书：图文辅线</option>
        </select>
        <select id="wf2-push-tf">
          <option value="true">X：推 Typefully 草稿</option>
          <option value="false">X：仅存本地</option>
        </select>
        <button id="btn-start-wf2" class="amber">② 三线并发开跑</button>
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
