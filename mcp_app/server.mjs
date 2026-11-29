import fs from "node:fs";
import path from "node:path";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";
import { z } from "zod";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import {
  registerAppResource,
  registerAppTool,
  RESOURCE_MIME_TYPE,
} from "@modelcontextprotocol/ext-apps/server";

const execFileAsync = promisify(execFile);

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FACTORY_ROOT = path.resolve(__dirname, "..");
const DEFAULT_HTML_PATH = path.join(__dirname, "dist", "app.html");
const APP_URI = "ui://content-factory/app.html";

const PYTHON_BIN = fs.existsSync(
  "C:\\Users\\Mr Zhang\\AppData\\Local\\Python\\pythoncore-3.14-64\\python.exe"
)
  ? "C:\\Users\\Mr Zhang\\AppData\\Local\\Python\\pythoncore-3.14-64\\python.exe"
  : "python";

function loadDotEnv() {
  const envMap = {};
  const envPath = path.join(FACTORY_ROOT, ".env");
  try {
    if (!fs.existsSync(envPath)) return envMap;
    const raw = fs.readFileSync(envPath, "utf8");
    for (const line of raw.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) continue;
      const eqIdx = trimmed.indexOf("=");
      if (eqIdx <= 0) continue;
      const k = trimmed.slice(0, eqIdx).trim();
      const v = trimmed.slice(eqIdx + 1).trim();
      envMap[k] = v;
    }
  } catch (err) {
    console.error("[content-factory] Failed reading .env:", err);
  }
  return envMap;
}

function getOutputDirs() {
  const envMap = loadDotEnv();
  const root =
    process.env.CONTENT_OUTPUT_ROOT ||
    envMap.CONTENT_OUTPUT_ROOT ||
    "F:\\_内容生产";
  return {
    root,
    briefs: path.join(root, "00_情报与选题库"),
    x_articles: path.join(root, "01_X推特长文"),
    xhs_video: path.join(root, "02_小红书", "视频主线"),
    xhs_image: path.join(root, "02_小红书", "图文辅线"),
    wechat: path.join(root, "03_微信公众号"),
    review: path.join(root, "04_总览验收台"),
  };
}

function readTextSafe(filePath, maxChars = 40000) {
  try {
    if (!fs.existsSync(filePath)) return "";
    const txt = fs.readFileSync(filePath, "utf8");
    return txt.length > maxChars ? txt.slice(0, maxChars) : txt;
  } catch {
    return "";
  }
}

function readJsonSafe(filePath, fallback = {}) {
  try {
    if (!fs.existsSync(filePath)) return fallback;
    return JSON.parse(fs.readFileSync(filePath, "utf8"));
  } catch {
    return fallback;
  }
}

function imageToDataUri(filePath, maxBytes = 350 * 1024) {
  try {
    if (!fs.existsSync(filePath)) return "";
    const stat = fs.statSync(filePath);
    if (!stat.isFile() || stat.size > maxBytes) return "";
    const ext = path.extname(filePath).toLowerCase();
    const mime =
      ext === ".jpg" || ext === ".jpeg"
        ? "image/jpeg"
        : ext === ".webp"
          ? "image/webp"
          : "image/png";
    const b64 = fs.readFileSync(filePath).toString("base64");
    return `data:${mime};base64,${b64}`;
  } catch {
    return "";
  }
}

function extractGzhSection(htmlText) {
  if (!htmlText) return "";
  const match = htmlText.match(
    /(<section id="gzh-content"[\s\S]*?<\/section>)\s*<\/div>/
  );
  if (match) return match[1];
  const start = htmlText.indexOf('<section id="gzh-content"');
  if (start >= 0) {
    const end = htmlText.lastIndexOf("</section>");
    if (end > start) return htmlText.slice(start, end + "</section>".length);
  }
  return "";
}

function countFilesRecursive(dirPath) {
  let count = 0;
  try {
    if (!fs.existsSync(dirPath)) return 0;
    for (const entry of fs.readdirSync(dirPath, { withFileTypes: true })) {
      const full = path.join(dirPath, entry.name);
      if (entry.isDirectory()) count += countFilesRecursive(full);
      else if (entry.isFile()) count += 1;
    }
  } catch {
    return count;
  }
  return count;
}

function collectHealth() {
  const envMap = loadDotEnv();
  const dirs = getOutputDirs();
  const monidCmd = path.join(process.env.APPDATA || "", "npm", "monid.cmd");
  const monidCli =
    fs.existsSync(monidCmd) ||
    (process.env.PATH || "")
      .split(path.delimiter)
      .some((p) => p && (fs.existsSync(path.join(p, "monid.cmd")) || fs.existsSync(path.join(p, "monid"))));
  const xDir = path.join(FACTORY_ROOT, "vendor", "x-writing-agent");
  const corpusCount = countFilesRecursive(path.join(xDir, "corpus"));

  return {
    monid_cli: monidCli,
    monid_key: Boolean((process.env.MONID_API_KEY || envMap.MONID_API_KEY || "").trim()),
    typefully_key: Boolean((process.env.TYPEFULLY_API_KEY || envMap.TYPEFULLY_API_KEY || "").trim()),
    typefully_social_set_id: (process.env.TYPEFULLY_SOCIAL_SET_ID || envMap.TYPEFULLY_SOCIAL_SET_ID || "").trim(),
    x_writing_synced: fs.existsSync(path.join(xDir, ".git")),
    corpus_count: corpusCount,
    output_root: dirs.root,
  };
}

function collectRuns() {
  const dirs = getOutputDirs();
  const runIds = new Set();
  for (const dirPath of [dirs.briefs, dirs.x_articles, dirs.xhs_video, dirs.xhs_image, dirs.wechat]) {
    try {
      if (!fs.existsSync(dirPath)) continue;
      for (const entry of fs.readdirSync(dirPath, { withFileTypes: true })) {
        if (entry.isDirectory()) runIds.add(entry.name);
      }
    } catch {
      // ignore unreadable directories (e.g. sandboxed probe)
    }
  }

  return Array.from(runIds)
    .sort((a, b) => b.localeCompare(a))
    .map((rid) => ({
      run_id: rid,
      has_brief: fs.existsSync(path.join(dirs.briefs, rid, "02_brief.md")),
      has_x: fs.existsSync(path.join(dirs.x_articles, rid, "article.md")),
      has_xhs_video: fs.existsSync(path.join(dirs.xhs_video, rid)),
      has_xhs_image: fs.existsSync(path.join(dirs.xhs_image, rid)),
      has_wechat: fs.existsSync(path.join(dirs.wechat, rid, "article.md")),
    }));
}

function loadRunDetail(runId) {
  const dirs = getOutputDirs();
  const briefDir = path.join(dirs.briefs, runId);
  const xDir = path.join(dirs.x_articles, runId);
  const xhsVDir = path.join(dirs.xhs_video, runId);
  const xhsIDir = path.join(dirs.xhs_image, runId);
  const wxDir = path.join(dirs.wechat, runId);

  const summary = readJsonSafe(path.join(briefDir, "01_raw", "collection_summary.json"), {});
  const hasVideo = fs.existsSync(xhsVDir);
  const hasImage = fs.existsSync(xhsIDir);
  const xhsDir = hasVideo ? xhsVDir : xhsIDir;
  const xhsModeLabel = hasVideo ? "视频主线" : hasImage ? "图文辅线" : "未生成";

  let xhsFiles = [];
  try {
    if (fs.existsSync(xhsDir)) {
      xhsFiles = fs
        .readdirSync(xhsDir, { withFileTypes: true })
        .filter((e) => e.isFile())
        .map((e) => e.name)
        .sort();
    }
  } catch {
    xhsFiles = [];
  }

  let xhsText = "";
  for (const fname of ["oral_script.md", "copywriting.md", "post.md", "README.md"]) {
    const p = path.join(xhsDir, fname);
    if (fs.existsSync(p)) {
      xhsText = readTextSafe(p);
      break;
    }
  }

  const wxHtmlRaw = readTextSafe(path.join(wxDir, "wechat_paste.html"), 120000);
  return {
    run_id: runId,
    collection_platforms: summary.platforms || {},
    brief_md: readTextSafe(path.join(briefDir, "02_brief.md")),
    x_article_md: readTextSafe(path.join(xDir, "article.md")),
    x_cover_data_uri: imageToDataUri(path.join(xDir, "cover.png")),
    typefully_draft_json: readTextSafe(path.join(xDir, "typefully_draft.json"), 8000),
    xhs_mode_label: xhsModeLabel,
    xhs_files: xhsFiles,
    xhs_text: xhsText,
    wechat_article_md: readTextSafe(path.join(wxDir, "article.md")),
    wechat_cover_data_uri: imageToDataUri(path.join(wxDir, "cover_2.35x1.png")),
    wechat_gzh_section: extractGzhSection(wxHtmlRaw),
  };
}

function asJsonToolResult(obj) {
  return {
    content: [{ type: "text", text: JSON.stringify(obj) }],
    structuredContent: obj,
  };
}

const server = new McpServer({
  name: "content-factory-studio",
  version: "1.0.0",
});

registerAppResource(
  server,
  "Content Factory Studio UI",
  APP_URI,
  {
    description: "Interactive UI panel for Content Factory Studio",
    _meta: {
      ui: {
        prefersBorder: false,
      },
    },
  },
  async () => {
    const htmlPath = process.env.CONTENT_FACTORY_APP_HTML || DEFAULT_HTML_PATH;
    const html = fs.readFileSync(htmlPath, "utf8");
    return {
      contents: [
        {
          uri: APP_URI,
          mimeType: RESOURCE_MIME_TYPE,
          text: html,
          _meta: {
            ui: {
              prefersBorder: false,
            },
          },
        },
      ],
    };
  }
);

registerAppTool(
  server,
  "open_content_studio",
  {
    title: "内容工厂",
    description:
      "打开「内容工厂」可视化控制面板，查看全网情报母包、X/小红书/公众号成品、一键复制公众号排版或推送 Typefully 草稿。",
    inputSchema: {
      run_id: z.string().optional().describe("Optional run_id to focus"),
    },
    _meta: {
      ui: {
        resourceUri: APP_URI,
      },
      "com.google.antigravity/ui": {
        entrypoints: [
          { type: "aux_pane", title: "内容工厂" },
          { type: "global", title: "内容工厂" },
        ],
      },
    },
  },
  async ({ run_id } = {}) => {
    const health = collectHealth();
    const runs = collectRuns();
    const selected = (run_id || "").trim() || (runs[0] ? runs[0].run_id : "");
    const structured = {
      health,
      runs,
      selected_run_id: selected,
    };
    const summaryText =
      `已打开内容工厂控制面板：共 ${runs.length} 个生产批次` +
      (selected ? `，当前聚焦 ${selected}` : "") +
      `；对标库语料 ${health.corpus_count} 篇。`;
    return {
      content: [{ type: "text", text: summaryText }],
      structuredContent: structured,
    };
  }
);

registerAppTool(
  server,
  "app_check_health",
  {
    title: "Check System Health",
    description: "Return environment, Monid, Typefully, and benchmark sync status.",
    inputSchema: {},
    _meta: {
      ui: {
        visibility: ["app"],
      },
    },
  },
  async () => asJsonToolResult(collectHealth())
);

registerAppTool(
  server,
  "app_list_runs",
  {
    title: "List Production Runs",
    description: "List all production run folders under F:\\_内容生产.",
    inputSchema: {},
    _meta: {
      ui: {
        visibility: ["app"],
      },
    },
  },
  async () => asJsonToolResult({ runs: collectRuns() })
);

registerAppTool(
  server,
  "app_get_run_detail",
  {
    title: "Get Run Detail",
    description: "Return full artifacts, preview snippets, and cover thumbnails for a run.",
    inputSchema: {
      run_id: z.string(),
    },
    _meta: {
      ui: {
        visibility: ["app"],
      },
    },
  },
  async ({ run_id }) => asJsonToolResult(loadRunDetail(run_id))
);

registerAppTool(
  server,
  "app_sync_benchmark",
  {
    title: "Sync Benchmark Repo",
    description: "Pull latest read-only commits from zxy99nvcqk-tech/x-writing-agent.",
    inputSchema: {},
    _meta: {
      ui: {
        visibility: ["app"],
      },
    },
  },
  async () => {
    try {
      const { stdout } = await execFileAsync(
        PYTHON_BIN,
        [path.join(FACTORY_ROOT, "scripts", "sync_x_writing_agent.py"), "--json"],
        { cwd: FACTORY_ROOT, timeout: 45000, encoding: "utf8" }
      );
      return asJsonToolResult(JSON.parse(stdout.trim()));
    } catch (err) {
      return asJsonToolResult({
        status: "error",
        error: err.stderr || err.message || String(err),
      });
    }
  }
);

registerAppTool(
  server,
  "app_push_typefully",
  {
    title: "Push Typefully Draft",
    description: "Push X article.md (and cover.png if present) to Typefully unpublished drafts.",
    inputSchema: {
      run_id: z.string(),
      dry_run: z.boolean().optional(),
    },
    _meta: {
      ui: {
        visibility: ["app"],
      },
    },
  },
  async ({ run_id, dry_run = false }) => {
    const dirs = getOutputDirs();
    const xDir = path.join(dirs.x_articles, run_id);
    const articlePath = path.join(xDir, "article.md");
    if (!fs.existsSync(articlePath)) {
      return asJsonToolResult({ ok: false, error: `未找到 ${articlePath}` });
    }
    const mdText = readTextSafe(articlePath);
    const headingLine = mdText
      .split(/\r?\n/)
      .find((ln) => ln.trim().startsWith("#"));
    const title = headingLine ? headingLine.replace(/^#+\s*/, "").trim() : run_id;
    const coverPath = path.join(xDir, "cover.png");
    const args = [
      "-m",
      "publishers.typefully_client",
      "--title",
      title,
      "--article",
      articlePath,
    ];
    if (fs.existsSync(coverPath)) {
      args.push("--cover", coverPath);
    }
    if (dry_run) {
      args.push("--dry-run");
    } else {
      args.push("--out", path.join(xDir, "typefully_draft.json"));
    }

    try {
      const { stdout } = await execFileAsync(PYTHON_BIN, args, {
        cwd: FACTORY_ROOT,
        timeout: 45000,
        encoding: "utf8",
      });
      return asJsonToolResult(JSON.parse(stdout.trim()));
    } catch (err) {
      return asJsonToolResult({
        ok: false,
        error: err.stderr || err.message || String(err),
      });
    }
  }
);

const transport = new StdioServerTransport();
await server.connect(transport);
