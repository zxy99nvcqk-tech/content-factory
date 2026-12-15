import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFile, execFileSync } from "node:child_process";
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

const DEFAULT_OUTPUT_ROOT = "~/Projects/cloud-ok/_内容生产";

function expandHome(inputPath) {
  const text = String(inputPath || "").trim();
  if (text === "~") return os.homedir();
  if (text.startsWith("~/") || text.startsWith("~\\")) {
    return path.join(os.homedir(), text.slice(2));
  }
  return text;
}

function stripQuotes(val) {
  const s = String(val || "").trim();
  if ((s.startsWith('"') && s.endsWith('"')) || (s.startsWith("'") && s.endsWith("'"))) {
    return s.slice(1, -1).trim();
  }
  return s;
}

function resolvePythonBin() {
  if (process.env.PYTHON_BIN) return process.env.PYTHON_BIN;
  const candidates = [
    path.join(FACTORY_ROOT, ".venv", "bin", "python"),
    path.join(FACTORY_ROOT, ".venv", "bin", "python3"),
    path.join(FACTORY_ROOT, ".venv", "Scripts", "python.exe"),
  ];
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) return candidate;
  }
  return process.platform === "win32" ? "python" : "python3";
}

const PYTHON_BIN = resolvePythonBin();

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
      const v = stripQuotes(trimmed.slice(eqIdx + 1));
      envMap[k] = v;
    }
  } catch (err) {
    console.error("[content-factory] Failed reading .env:", err);
  }
  return envMap;
}

function resolveOutputRoot(options = {}) {
  const args = ["-B", "-m", "collectors.common", "--print-output-root"];
  if (options.configPath) args.push("--config", String(options.configPath));
  if (options.envPath) args.push("--env-file", String(options.envPath));
  try {
    const out = execFileSync(PYTHON_BIN, args, {
      cwd: FACTORY_ROOT,
      encoding: "utf8",
      timeout: 10000,
    }).trim();
    if (out) return out;
  } catch {
    // Fallback when .venv or Python dependencies are unavailable
  }
  const rawRoot = (process.env.CONTENT_OUTPUT_ROOT || "").trim() || DEFAULT_OUTPUT_ROOT;
  return expandHome(rawRoot);
}

function getOutputDirs(options = {}) {
  const root = resolveOutputRoot(options);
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

function isExecutableFile(filePath) {
  try {
    if (!filePath || !fs.existsSync(filePath)) return false;
    const stat = fs.statSync(filePath);
    if (!stat.isFile()) return false;
    if (process.platform === "win32") return true;
    fs.accessSync(filePath, fs.constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

function hasExecutableMonid() {
  const candidates = [
    path.join(process.env.APPDATA || "", "npm", "monid.cmd"),
    "/opt/homebrew/bin/monid",
    "/usr/local/bin/monid",
    path.join(os.homedir(), ".npm-global", "bin", "monid"),
  ];
  for (const candidate of candidates) {
    if (isExecutableFile(candidate)) return true;
  }
  const pathDirs = (process.env.PATH || "").split(path.delimiter).filter(Boolean);
  for (const dir of pathDirs) {
    if (isExecutableFile(path.join(dir, "monid.cmd")) || isExecutableFile(path.join(dir, "monid"))) {
      return true;
    }
  }
  return false;
}

function collectHealth() {
  const envMap = loadDotEnv();
  const dirs = getOutputDirs();
  const monidCli = hasExecutableMonid();
  const xDir = path.join(FACTORY_ROOT, "vendor", "x-writing-agent");
  const corpusCount = countFilesRecursive(path.join(xDir, "corpus"));

  const localLlmBaseUrl = (process.env.LOCAL_LLM_BASE_URL || envMap.LOCAL_LLM_BASE_URL || "http://127.0.0.1:8000/v1").trim().replace(/\/+$/, "");
  const localLlmKey = (process.env.LOCAL_LLM_API_KEY || envMap.LOCAL_LLM_API_KEY || "").trim();
  const localLlmModel = (process.env.LOCAL_LLM_MODEL || envMap.LOCAL_LLM_MODEL || "tenet").trim();
  const localImageBaseUrl = (process.env.LOCAL_IMAGE_BASE_URL || envMap.LOCAL_IMAGE_BASE_URL || "http://127.0.0.1:8189/v1").trim().replace(/\/+$/, "");
  const localImageKey = (process.env.LOCAL_IMAGE_API_KEY || envMap.LOCAL_IMAGE_API_KEY || "").trim();
  const localImageModel = (process.env.LOCAL_IMAGE_MODEL || envMap.LOCAL_IMAGE_MODEL || "z-image-turbo").trim();
  const localImageFallbackModel = (process.env.LOCAL_IMAGE_FALLBACK_MODEL || envMap.LOCAL_IMAGE_FALLBACK_MODEL || "qwen-image-2.1-uncensored").trim();

  return {
    monid_cli: monidCli,
    monid_key: Boolean((process.env.MONID_API_KEY || envMap.MONID_API_KEY || "").trim()),
    typefully_key: Boolean((process.env.TYPEFULLY_API_KEY || envMap.TYPEFULLY_API_KEY || "").trim()),
    typefully_social_set_id: (process.env.TYPEFULLY_SOCIAL_SET_ID || envMap.TYPEFULLY_SOCIAL_SET_ID || "").trim(),
    x_writing_synced: fs.existsSync(path.join(xDir, ".git")),
    corpus_count: corpusCount,
    output_root: dirs.root,
    local_llm_configured: Boolean(localLlmBaseUrl),
    local_llm_model: localLlmModel,
    local_image_configured: Boolean(localImageBaseUrl),
    local_image_model: localImageModel,
    local_image_fallback_model: localImageFallbackModel,
    _probe: {
      localLlmBaseUrl,
      localLlmKey,
      localImageBaseUrl,
      localImageKey,
    },
  };
}

async function probeEndpoint(baseUrl, apiKey, acceptNotFound = false) {
  if (!baseUrl) return false;
  try {
    const headers = apiKey ? { Authorization: `Bearer ${apiKey}` } : {};
    const resp = await fetch(`${baseUrl}/models`, {
      method: "GET",
      headers,
      signal: AbortSignal.timeout(1500),
    });
    if (resp.ok) return true;
    if (acceptNotFound && (resp.status === 404 || resp.status === 405)) return true;
    return false;
  } catch {
    return false;
  }
}

async function collectHealthAsync() {
  const base = collectHealth();
  const probe = base._probe || {};
  delete base._probe;
  const [localLlmOnline, localImageOnline] = await Promise.all([
    probeEndpoint(probe.localLlmBaseUrl, probe.localLlmKey, false),
    probeEndpoint(probe.localImageBaseUrl, probe.localImageKey, true),
  ]);
  return {
    ...base,
    local_llm_online: localLlmOnline,
    local_image_online: localImageOnline,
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
    .map((rid) => {
      const meta = readJsonSafe(path.join(dirs.briefs, rid, "run_meta.json"), {});
      const xDir = path.join(dirs.x_articles, rid);
      const wxDir = path.join(dirs.wechat, rid);
      return {
        run_id: rid,
        entry_mode: typeof meta.entry_mode === "string" ? meta.entry_mode : "full",
        entry_stages: Array.isArray(meta.stages) ? meta.stages : [],
        has_brief: fs.existsSync(path.join(dirs.briefs, rid, "02_brief.md")),
        has_x:
          fs.existsSync(path.join(xDir, "article.md")) ||
          fs.existsSync(path.join(xDir, "cover.png")) ||
          fs.existsSync(path.join(xDir, "typefully_draft.json")),
        has_xhs_video: countFilesRecursive(path.join(dirs.xhs_video, rid)) > 0,
        has_xhs_image: countFilesRecursive(path.join(dirs.xhs_image, rid)) > 0,
        has_wechat:
          fs.existsSync(path.join(wxDir, "article.md")) ||
          fs.existsSync(path.join(wxDir, "wechat_paste.html")) ||
          fs.existsSync(path.join(wxDir, "cover_2.35x1.png")),
      };
    });
}

function loadRunDetail(runId) {
  const dirs = getOutputDirs();
  const briefDir = path.join(dirs.briefs, runId);
  const xDir = path.join(dirs.x_articles, runId);
  const xhsVDir = path.join(dirs.xhs_video, runId);
  const xhsIDir = path.join(dirs.xhs_image, runId);
  const wxDir = path.join(dirs.wechat, runId);

  const meta = readJsonSafe(path.join(briefDir, "run_meta.json"), {});
  const summary = readJsonSafe(path.join(briefDir, "01_raw", "collection_summary.json"), {});
  const hasVideo = countFilesRecursive(xhsVDir) > 0;
  const hasImage = countFilesRecursive(xhsIDir) > 0;
  const xhsDirs = [];
  if (hasVideo) xhsDirs.push({ label: "视频主线", dir: xhsVDir });
  if (hasImage) xhsDirs.push({ label: "图文辅线", dir: xhsIDir });
  const xhsModeLabel =
    hasVideo && hasImage ? "视频主线 + 图文辅线" : hasVideo ? "视频主线" : hasImage ? "图文辅线" : "未生成";

  const xhsFiles = [];
  const docMap = new Map();
  for (const entry of xhsDirs) {
    try {
      const names = fs
        .readdirSync(entry.dir, { withFileTypes: true })
        .filter((e) => e.isFile())
        .map((e) => e.name)
        .sort();
      for (const name of names) {
        const displayName = xhsDirs.length > 1 ? `${entry.label}/${name}` : name;
        xhsFiles.push(displayName);
        if (/\.(md|txt)$/i.test(name)) {
          const content = readTextSafe(path.join(entry.dir, name));
          if (content) {
            docMap.set(displayName, { name: displayName, baseName: name, content });
          }
        }
      }
    } catch {
      // ignore unreadable xhs directory
    }
  }

  const docPriority = ["copywriting.md", "post.md", "oral_script.md", "README.md"];
  const xhsDocs = Array.from(docMap.values())
    .sort((a, b) => {
      const ia = docPriority.indexOf(a.baseName);
      const ib = docPriority.indexOf(b.baseName);
      const ra = ia === -1 ? 99 : ia;
      const rb = ib === -1 ? 99 : ib;
      if (ra !== rb) return ra - rb;
      return a.name.localeCompare(b.name);
    })
    .map(({ name, content }) => ({ name, content }));

  const xhsText = xhsDocs.length > 0 ? xhsDocs[0].content : "";

  let xhsCoverDataUri = "";
  for (const coverName of ["cover_xhs_3x4.png", "cover_3x4.png", "cover_sph_6x7.png"]) {
    for (const entry of xhsDirs) {
      const uri = imageToDataUri(path.join(entry.dir, coverName));
      if (uri) {
        xhsCoverDataUri = uri;
        break;
      }
    }
    if (xhsCoverDataUri) break;
  }

  const briefMd = readTextSafe(path.join(briefDir, "02_brief.md"));
  const sourceInputMd = readTextSafe(path.join(briefDir, "00_source_input.md"));
  const xArticleMd = readTextSafe(path.join(xDir, "article.md"));
  const xCoverDataUri = imageToDataUri(path.join(xDir, "cover.png"));
  const typefullyDraftJson = readTextSafe(path.join(xDir, "typefully_draft.json"), 8000);
  const wechatArticleMd = readTextSafe(path.join(wxDir, "article.md"));
  const wechatCoverDataUri = imageToDataUri(path.join(wxDir, "cover_2.35x1.png"));
  const wxHtmlRaw = readTextSafe(path.join(wxDir, "wechat_paste.html"), 120000);
  const wechatGzhSection = extractGzhSection(wxHtmlRaw);

  const tabHasContent = {
    brief: Boolean(briefMd || sourceInputMd),
    x: Boolean(xArticleMd || xCoverDataUri || typefullyDraftJson),
    xhs: Boolean(xhsText || xhsCoverDataUri || xhsFiles.length),
    wechat: Boolean(wechatArticleMd || wechatGzhSection || wechatCoverDataUri),
  };
  let recommendedTab = "brief";
  if (typeof meta.default_tab === "string" && tabHasContent[meta.default_tab]) {
    recommendedTab = meta.default_tab;
  } else {
    for (const candidate of ["brief", "xhs", "wechat", "x"]) {
      if (tabHasContent[candidate]) {
        recommendedTab = candidate;
        break;
      }
    }
  }

  return {
    run_id: runId,
    entry_mode: typeof meta.entry_mode === "string" ? meta.entry_mode : "full",
    entry_stages: Array.isArray(meta.stages) ? meta.stages : [],
    recommended_tab: recommendedTab,
    collection_platforms: summary.platforms || {},
    brief_md: briefMd,
    source_input_md: sourceInputMd,
    x_article_md: xArticleMd,
    x_cover_data_uri: xCoverDataUri,
    typefully_draft_json: typefullyDraftJson,
    xhs_mode_label: xhsModeLabel,
    xhs_files: xhsFiles,
    xhs_docs: xhsDocs,
    xhs_text: xhsText,
    xhs_cover_data_uri: xhsCoverDataUri,
    wechat_article_md: wechatArticleMd,
    wechat_cover_data_uri: wechatCoverDataUri,
    wechat_gzh_section: wechatGzhSection,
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
  version: "2.0.0",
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
    title: "生产力 V2 · 内容工厂",
    description:
      "打开「生产力 V2 · 内容工厂」可视化控制面板（本地 8000 文案 + 8189 生图全链路），查看全网情报母包、X/小红书/公众号成品、一键复制公众号排版或推送 Typefully 草稿。",
    inputSchema: {
      run_id: z.string().optional().describe("Optional run_id to focus"),
      tab: z
        .enum(["brief", "x", "xhs", "wechat"])
        .optional()
        .describe("Optional tab to focus"),
    },
    _meta: {
      ui: {
        resourceUri: APP_URI,
      },
      "com.google.antigravity/ui": {
        entrypoints: [
          { type: "aux_pane", title: "生产力 V2 · 内容工厂" },
          { type: "global", title: "生产力 V2 · 内容工厂" },
        ],
      },
    },
  },
  async ({ run_id, tab } = {}) => {
    const health = await collectHealthAsync();
    const runs = collectRuns();
    const selected = (run_id || "").trim() || (runs[0] ? runs[0].run_id : "");
    const structured = {
      engine_mode: "v2",
      health,
      runs,
      selected_run_id: selected,
      selected_tab: tab || "",
    };
    const summaryText =
      `已打开「生产力 V2 · 内容工厂」控制面板：共 ${runs.length} 个生产批次` +
      (selected ? `，当前聚焦 ${selected}` : "") +
      `；对标库语料 ${health.corpus_count} 篇；本地文案(${health.local_llm_model}): ${health.local_llm_online ? "在线" : "离线"}，本地生图(${health.local_image_model}): ${health.local_image_online ? "在线" : "离线"}。`;
    return {
      content: [{ type: "text", text: summaryText }],
      structuredContent: structured,
    };
  }
);

registerAppTool(
  server,
  "open_content_studio_v1",
  {
    title: "生产力 V1 · 内容工厂",
    description:
      "打开「生产力 V1 · 内容工厂」原版云端控制面板（/produce-v1 回退模式，全网情报母包、X/小红书/公众号成品、一键复制公众号排版或推送 Typefully 草稿）。",
    inputSchema: {
      run_id: z.string().optional().describe("Optional run_id to focus"),
      tab: z
        .enum(["brief", "x", "xhs", "wechat"])
        .optional()
        .describe("Optional tab to focus"),
    },
    _meta: {
      ui: {
        resourceUri: APP_URI,
      },
      "com.google.antigravity/ui": {
        entrypoints: [
          { type: "aux_pane", title: "生产力 V1 · 内容工厂" },
          { type: "global", title: "生产力 V1 · 内容工厂" },
        ],
      },
    },
  },
  async ({ run_id, tab } = {}) => {
    const health = await collectHealthAsync();
    const runs = collectRuns();
    const selected = (run_id || "").trim() || (runs[0] ? runs[0].run_id : "");
    const structured = {
      engine_mode: "v1",
      health,
      runs,
      selected_run_id: selected,
      selected_tab: tab || "",
    };
    const summaryText =
      `已打开「生产力 V1 · 内容工厂」原版云端控制面板：共 ${runs.length} 个生产批次` +
      (selected ? `，当前聚焦 ${selected}` : "") +
      `；对标库语料 ${health.corpus_count} 篇（V1 纯云端模式，不主动路由本地 8000/8189）。`;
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
    description: "Return environment, Monid, Typefully, benchmark sync, and local model status.",
    inputSchema: {},
    _meta: {
      ui: {
        visibility: ["app"],
      },
    },
  },
  async () => asJsonToolResult(await collectHealthAsync())
);

registerAppTool(
  server,
  "app_list_runs",
  {
    title: "List Production Runs",
    description: "List all production run folders under CONTENT_OUTPUT_ROOT.",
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
      "-B",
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
