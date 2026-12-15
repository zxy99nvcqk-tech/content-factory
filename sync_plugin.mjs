import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pluginSrcDir = path.join(__dirname, "plugin");
const targetDir = path.join(os.homedir(), ".gemini", "config", "plugins", "content-factory");

function copyRecursive(src, dst) {
  if (!fs.existsSync(src)) {
    throw new Error(`源路径不存在: ${src}`);
  }
  const stat = fs.statSync(src);
  if (stat.isDirectory()) {
    fs.mkdirSync(dst, { recursive: true });
    for (const ent of fs.readdirSync(src)) {
      if (ent === "__pycache__" || ent === ".DS_Store") continue;
      copyRecursive(path.join(src, ent), path.join(dst, ent));
    }
  } else {
    fs.mkdirSync(path.dirname(dst), { recursive: true });
    fs.copyFileSync(src, dst);
  }
}

const distHtml = path.join(__dirname, "mcp_app", "dist", "app.html");
const serverMjs = path.join(__dirname, "mcp_app", "server.mjs");
if (!fs.existsSync(distHtml) || !fs.existsSync(serverMjs)) {
  throw new Error("请先运行 `node mcp_app/build_ui.mjs` 生成 dist/app.html");
}

if (fs.existsSync(targetDir)) {
  fs.rmSync(targetDir, { recursive: true, force: true });
}
fs.mkdirSync(targetDir, { recursive: true });

// Normalize plugin.json (drop $schema and keep top 3 suggestedPrompts)
const rawManifest = JSON.parse(fs.readFileSync(path.join(pluginSrcDir, "plugin.json"), "utf8"));
const cleanManifest = {
  name: rawManifest.name || "content-factory",
  displayName: rawManifest.displayName || "生产力 V2/V1 · 内容工厂",
  version: rawManifest.version || "2.0.0",
  description: rawManifest.description || "",
  logo: rawManifest.logo || "assets/logo.svg",
  suggestedPrompts: Array.isArray(rawManifest.suggestedPrompts)
    ? rawManifest.suggestedPrompts.slice(0, 3)
    : [],
};
fs.writeFileSync(path.join(targetDir, "plugin.json"), JSON.stringify(cleanManifest, null, 2) + "\n", "utf8");

copyRecursive(path.join(pluginSrcDir, "assets"), path.join(targetDir, "assets"));
copyRecursive(path.join(pluginSrcDir, "skills"), path.join(targetDir, "skills"));

const mcpConfig = {
  mcpServers: {
    "content-factory": {
      command: "node",
      args: [serverMjs],
    },
  },
};
fs.writeFileSync(path.join(targetDir, "mcp_config.json"), JSON.stringify(mcpConfig, null, 2) + "\n", "utf8");

console.log(`[OK] Synced content-factory plugin -> ${targetDir}`);
