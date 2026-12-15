import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

const state = {
  engineMode: "v2",
  health: null,
  runs: [],
  selectedRunId: "",
  detail: null,
  activeTab: "brief",
  activeXhsDoc: "",
  composerMode: "full",
  explicitTab: false,
  canMessage: false,
  busy: false,
};

const app = new App({ name: "content-factory-studio", version: "1.0.0" }, {});

function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 2800);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function unwrapToolJson(result) {
  if (!result) return null;
  if (result.structuredContent) return result.structuredContent;
  const textBlock = (result.content || []).find((c) => c.type === "text" && c.text);
  if (textBlock) {
    try {
      return JSON.parse(textBlock.text);
    } catch {
      return { text: textBlock.text };
    }
  }
  return null;
}

function applyHostTheme(ctx) {
  if (!ctx) return;
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles && ctx.styles.variables) applyHostStyleVariables(ctx.styles.variables);
}

function renderEngineMode() {
  const titleEl = document.getElementById("brand-title");
  const toggleBtn = document.getElementById("btn-toggle-engine");
  const isV1 = state.engineMode === "v1";
  if (titleEl) {
    titleEl.textContent = isV1 ? "生产力 V1 · 内容工厂（云端回退）" : "生产力 V2 · 内容工厂（本地增强）";
  }
  if (toggleBtn) {
    toggleBtn.textContent = isV1 ? "当前: V1 云端（切到 V2）" : "当前: V2 本地（切到 V1）";
  }
}

async function copyPromptFallback(text, okMsg) {
  try {
    await navigator.clipboard.writeText(text);
    showToast(okMsg);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    showToast(okMsg);
  }
}

function renderHealth() {
  renderEngineMode();
  const host = document.getElementById("health-pills");
  if (!host) return;
  const h = state.health;
  if (!h) {
    host.innerHTML = '<span class="pill">检查中...</span>';
    return;
  }
  const pills = [];
  if (state.engineMode === "v1") {
    pills.push({ label: "V1 纯云端模式", ok: true });
  } else {
    pills.push({
      label: `8000 ${h.local_llm_model || "tenet"} ${h.local_llm_online ? "在线" : "离线"}`,
      ok: !!h.local_llm_online,
    });
    pills.push({
      label: `8189 ${h.local_image_model || "z-image-turbo"} ${h.local_image_online ? "在线" : "离线"}`,
      ok: !!h.local_image_online,
    });
  }
  pills.push(
    { label: `Monid ${h.monid_cli ? "就绪" : "缺失"}`, ok: !!h.monid_cli && !!h.monid_key },
    { label: `Typefully ${h.typefully_key ? "已连" : "未配"}`, ok: !!h.typefully_key },
    {
      label: `对标库 ${h.x_writing_synced ? `(${h.corpus_count || 0})` : "未同步"}`,
      ok: !!h.x_writing_synced,
    }
  );
  host.innerHTML = pills
    .map((p) => `<span class="pill ${p.ok ? "ok" : "warn"}">${escapeHtml(p.label)}</span>`)
    .join("");
}

function renderRunsList() {
  const host = document.getElementById("runs-list");
  if (!host) return;
  if (!state.runs.length) {
    host.innerHTML = '<div style="color:var(--color-text-secondary,#9aa4b2);font-size:12px;">暂无历史生产批次。<br/>可点击上方「发起 6 路采集」或切换「⚡ 插入式单环节」开始。</div>';
    return;
  }
  host.innerHTML = state.runs
    .map((r) => {
      const active = r.run_id === state.selectedRunId ? "active" : "";
      const isDropin = r.entry_mode === "dropin";
      const dropinBadge = isDropin ? '<span class="run-badge-dropin">⚡ 插入式</span>' : "";
      const dots = [
        r.has_brief ? "母包" : "",
        r.has_x ? "X" : "",
        r.has_xhs_video || r.has_xhs_image ? "小红书" : "",
        r.has_wechat ? "公众号" : "",
      ]
        .filter(Boolean)
        .map((tag) => `<span>· ${tag}</span>`)
        .join(" ");
      const stageHint =
        !dots && Array.isArray(r.entry_stages) && r.entry_stages.length
          ? `<span>${escapeHtml(r.entry_stages.join(", "))}</span>`
          : "";
      return `
        <button class="run-item ${active}" data-run-id="${escapeHtml(r.run_id)}">
          <div class="run-head">
            <div class="run-id">${escapeHtml(r.run_id)}</div>
            ${dropinBadge}
          </div>
          <div class="run-dots">${dots || stageHint || "<span>仅原始采集</span>"}</div>
        </button>`;
    })
    .join("");

  host.querySelectorAll(".run-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.explicitTab = false;
      selectRun(btn.dataset.runId);
    });
  });
}

function updateDropinAttachState() {
  const cb = document.getElementById("dropin-attach");
  const txt = document.getElementById("dropin-attach-text");
  if (!cb || !txt) return;
  if (state.selectedRunId) {
    cb.disabled = false;
    txt.textContent = `附着到当前批次 (${state.selectedRunId})`;
  } else {
    cb.checked = false;
    cb.disabled = true;
    txt.textContent = "附着到当前选中批次（请先选择）";
  }
}

function renderDetail() {
  const wf2Bar = document.getElementById("wf2-bar");
  const host = document.getElementById("tab-content");
  updateDropinAttachState();
  if (!host) return;

  if (!state.selectedRunId) {
    if (wf2Bar) wf2Bar.classList.add("hidden");
    host.innerHTML = '<div class="content-card">请在左侧选择一个批次，或使用上方「0→1 全链路 / ⚡ 插入式单环节」发起生产任务。</div>';
    return;
  }

  if (wf2Bar) {
    wf2Bar.classList.toggle("hidden", !state.canMessage);
  }

  const d = state.detail;
  if (!d) {
    host.innerHTML = '<div class="content-card">正在加载批次详情...</div>';
    return;
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === state.activeTab);
  });

  if (state.activeTab === "brief") {
    const badges = Object.entries(d.collection_platforms || {})
      .map(([name, info]) => `<span class="pill ${info.ok ? "ok" : "warn"}">${escapeHtml(name)}: ${info.count || 0} 条 (${info.window_days_hit || "-"}d)</span>`)
      .join(" ");
    const dropinPill =
      d.entry_mode === "dropin"
        ? `<span class="pill ok">⚡ 插入式生产${d.entry_stages?.length ? ` · ${escapeHtml(d.entry_stages.join(", "))}` : ""}</span>`
        : "";
    const briefContent = d.brief_md || d.source_input_md || "";
    const briefTitle =
      !d.brief_md && d.source_input_md
        ? "00 · 插入式输入素材（00_source_input.md）"
        : "00 · 全网情报母素材包";
    host.innerHTML = `
      <div class="content-card">
        <div class="card-header">
          <strong>${briefTitle}</strong>
          <div class="card-actions">
            <button id="btn-copy-brief">复制母包</button>
          </div>
        </div>
        <div class="health-pills">${dropinPill} ${badges || (!dropinPill ? '<span class="pill">无采集记录</span>' : "")}</div>
        <pre class="doc-box">${escapeHtml(briefContent || "暂无 02_brief.md / 00_source_input.md")}</pre>
      </div>`;
    document.getElementById("btn-copy-brief")?.addEventListener("click", () => copyPlainText(briefContent));
    return;
  }

  if (state.activeTab === "x") {
    const coverHtml = d.x_cover_data_uri
      ? `<img class="cover-preview" src="${d.x_cover_data_uri}" alt="X Cover" />`
      : "";
    host.innerHTML = `
      <div class="content-card">
        <div class="card-header">
          <strong>01 · X（推特）长文</strong>
          <div class="card-actions">
            <button id="btn-copy-x">复制 X 文稿</button>
            <button class="primary" id="btn-push-tf" ${d.x_article_md ? "" : "disabled"}>推送 Typefully 草稿</button>
          </div>
        </div>
        ${coverHtml}
        <pre class="doc-box">${escapeHtml(d.x_article_md || "尚未生成 X 长文（article.md）")}</pre>
        <div style="font-size:12px;color:var(--color-text-secondary,#9aa4b2);">Typefully 草稿回执：</div>
        <pre class="doc-box" style="max-height:150px;">${escapeHtml(d.typefully_draft_json || "尚未推送")}</pre>
      </div>`;
    document.getElementById("btn-copy-x")?.addEventListener("click", () => copyPlainText(d.x_article_md || ""));
    document.getElementById("btn-push-tf")?.addEventListener("click", () => pushTypefully(d.run_id));
    return;
  }

  if (state.activeTab === "xhs") {
    const files = (d.xhs_files || []).join(", ") || "暂无文件";
    const docs = Array.isArray(d.xhs_docs) ? d.xhs_docs : [];
    const activeDoc =
      docs.find((doc) => doc.name === state.activeXhsDoc) ||
      docs[0] ||
      null;
    if (activeDoc) {
      state.activeXhsDoc = activeDoc.name;
    }
    const displayedText = activeDoc ? activeDoc.content : (d.xhs_text || "");
    const coverHtml = d.xhs_cover_data_uri
      ? `<img class="cover-preview" src="${d.xhs_cover_data_uri}" alt="XHS Cover" />`
      : "";
    const docTabsHtml =
      docs.length > 1
        ? `<div class="xhs-doc-tabs">${docs
            .map(
              (doc) =>
                `<button type="button" class="doc-tab-btn ${doc.name === state.activeXhsDoc ? "active" : ""}" data-doc-name="${escapeHtml(doc.name)}">${escapeHtml(doc.name)}</button>`
            )
            .join("")}</div>`
        : "";
    host.innerHTML = `
      <div class="content-card">
        <div class="card-header">
          <strong>02 · 小红书生产线（${escapeHtml(d.xhs_mode_label || "未生成")}）</strong>
          <div class="card-actions">
            <button id="btn-copy-xhs">复制文稿/口播</button>
          </div>
        </div>
        <div style="font-size:12px;color:var(--color-text-secondary,#9aa4b2);">目录文件：${escapeHtml(files)}</div>
        ${coverHtml}
        ${docTabsHtml}
        <pre class="doc-box">${escapeHtml(displayedText || "尚未生成小红书内容")}</pre>
      </div>`;
    host.querySelectorAll(".doc-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeXhsDoc = btn.dataset.docName || "";
        renderDetail();
      });
    });
    document.getElementById("btn-copy-xhs")?.addEventListener("click", () => copyPlainText(displayedText));
    return;
  }

  if (state.activeTab === "wechat") {
    const coverHtml = d.wechat_cover_data_uri
      ? `<img class="cover-preview" src="${d.wechat_cover_data_uri}" alt="WeChat Cover" />`
      : "";
    host.innerHTML = `
      <div class="content-card">
        <div class="card-header">
          <strong>03 · 微信公众号长文</strong>
          <div class="card-actions">
            <button id="btn-copy-wx-md">复制 Markdown</button>
            <button class="amber" id="btn-copy-wx-rich" ${d.wechat_gzh_section ? "" : "disabled"}>一键复制小晚同款富文本</button>
          </div>
        </div>
        ${coverHtml}
        <pre class="doc-box">${escapeHtml(d.wechat_article_md || "尚未生成公众号文章")}</pre>
      </div>`;
    document.getElementById("btn-copy-wx-md")?.addEventListener("click", () => copyPlainText(d.wechat_article_md || ""));
    document.getElementById("btn-copy-wx-rich")?.addEventListener("click", () => copyWeChatRich(d.wechat_gzh_section || ""));
  }
}

async function copyPlainText(text) {
  if (!text) {
    showToast("当前内容为空");
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    showToast("已复制到剪贴板");
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    showToast("已复制到剪贴板");
  }
}

function copyWeChatRich(gzhSectionHtml) {
  if (!gzhSectionHtml) {
    showToast("尚未生成 wechat_paste.html");
    return;
  }
  const stage = document.getElementById("gzh-copy-stage");
  stage.innerHTML = gzhSectionHtml;
  const target = stage.querySelector("#gzh-content") || stage;
  const range = document.createRange();
  range.selectNodeContents(target);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
  const ok = document.execCommand("copy");
  sel.removeAllRanges();
  stage.innerHTML = "";
  showToast(ok ? "已复制公众号富文本！去公众号后台 Ctrl+V 粘贴" : "复制受限，请直接打开 wechat_paste.html");
}

async function callServer(name, args = {}) {
  const res = await app.callServerTool({ name, arguments: args });
  return unwrapToolJson(res);
}

async function refreshAll(preferRunId = "") {
  try {
    const [healthData, runsData] = await Promise.all([
      callServer("app_check_health", {}),
      callServer("app_list_runs", {}),
    ]);
    if (healthData) state.health = healthData;
    if (runsData && Array.isArray(runsData.runs)) {
      state.runs = runsData.runs;
    }
    renderHealth();
    if (preferRunId && state.runs.some((r) => r.run_id === preferRunId)) {
      state.selectedRunId = preferRunId;
    } else if (!state.selectedRunId && state.runs.length) {
      state.selectedRunId = state.runs[0].run_id;
    }
    renderRunsList();
    if (state.selectedRunId) {
      await selectRun(state.selectedRunId);
    } else {
      renderDetail();
    }
  } catch (err) {
    showToast(`刷新失败: ${err.message || err}`);
  }
}

async function selectRun(runId) {
  state.selectedRunId = runId;
  state.detail = null;
  state.activeXhsDoc = "";
  renderRunsList();
  renderDetail();
  try {
    state.detail = await callServer("app_get_run_detail", { run_id: runId });
    if (
      !state.explicitTab &&
      state.activeTab === "brief" &&
      state.detail &&
      !state.detail.brief_md &&
      state.detail.recommended_tab
    ) {
      state.activeTab = state.detail.recommended_tab;
    }
    renderDetail();
  } catch (err) {
    showToast(`读取批次失败: ${err.message || err}`);
  }
}

async function syncBenchmark() {
  const btn = document.getElementById("btn-sync");
  if (btn) btn.disabled = true;
  showToast("正在同步 x-writing-agent 对标库...");
  try {
    const res = await callServer("app_sync_benchmark", {});
    showToast(res && res.status === "ok" ? `同步成功 (${res.corpus_count || 0} 篇语料)` : `同步失败: ${(res && res.error) || "未知错误"}`);
    await refreshAll(state.selectedRunId);
  } catch (err) {
    showToast(`同步失败: ${err.message || err}`);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function pushTypefully(runId) {
  showToast("正在推送至 Typefully 草稿箱...");
  try {
    const res = await callServer("app_push_typefully", { run_id: runId, dry_run: false });
    if (res && res.ok) {
      showToast("已写入 Typefully 草稿箱（未发布）");
      await selectRun(runId);
    } else {
      showToast(`推送失败: ${(res && res.error) || "请检查接口"}`);
    }
  } catch (err) {
    showToast(`推送异常: ${err.message || err}`);
  }
}

async function startWf1FromComposer() {
  const input = document.getElementById("idea-input");
  const idea = (input?.value || "").trim();
  if (!idea) {
    showToast("请先输入主题 Idea");
    return;
  }
  const cmdPrefix = state.engineMode === "v1" ? "/produce-v1" : "/produce";
  const text = `${cmdPrefix} ${idea}`;
  if (!state.canMessage) {
    await copyPromptFallback(text, `已复制 ${cmdPrefix} 指令，可粘贴到任意对话发送`);
    return;
  }
  try {
    await app.sendMessage({
      role: "user",
      content: [{ type: "text", text }],
    });
    showToast("已发起 6 路采集与母素材提炼，请在对话中留意进度");
    input.value = "";
  } catch (err) {
    showToast(`发送失败: ${err.message || err}`);
  }
}

function setComposerMode(mode) {
  state.composerMode = mode === "dropin" ? "dropin" : "full";
  document.getElementById("mode-btn-full")?.classList.toggle("active", state.composerMode === "full");
  document.getElementById("mode-btn-dropin")?.classList.toggle("active", state.composerMode === "dropin");
  document.getElementById("full-panel")?.classList.toggle("hidden", state.composerMode !== "full");
  document.getElementById("dropin-panel")?.classList.toggle("hidden", state.composerMode !== "dropin");
}

async function startDropinFromComposer() {
  const stageSel = document.getElementById("dropin-stage");
  const stage = stageSel?.value || "xhs_copy";
  const stageLabel = stageSel?.selectedOptions?.[0]?.textContent || stage;
  const rawInput = (document.getElementById("dropin-input")?.value || "").trim();
  if (!rawInput) {
    showToast("请先粘贴原始文案、素材或文件路径");
    return;
  }
  const cmdPrefix = state.engineMode === "v1" ? "/produce-v1" : "/produce";
  const attachChecked = Boolean(document.getElementById("dropin-attach")?.checked && state.selectedRunId);
  const attachPart = attachChecked ? `，附着到现有批次 ${state.selectedRunId}` : "";
  const msg =
    `${cmdPrefix} [插入式生产] 环节：${stage}（${stageLabel}）${attachPart}\n\n` +
    `请按内容工厂对应环节规范直接处理以下素材，落盘到标准目录并刷新总览验收台与内容工厂面板：\n` +
    `---\n${rawInput}`;
  if (!state.canMessage) {
    await copyPromptFallback(msg, `已复制 ${cmdPrefix} 插入式指令，可粘贴到对话发送`);
    return;
  }
  try {
    await app.sendMessage({
      role: "user",
      content: [{ type: "text", text: msg }],
    });
    showToast(`已发起插入式环节：${stageLabel}`);
    document.getElementById("dropin-input").value = "";
  } catch (err) {
    showToast(`发送失败: ${err.message || err}`);
  }
}

async function startWf2FromPanel() {
  if (!state.selectedRunId) return;
  const selectedLines = [];
  if (document.getElementById("wf2-line-x")?.checked) selectedLines.push("x");
  if (document.getElementById("wf2-line-xhs")?.checked) selectedLines.push("xhs");
  if (document.getElementById("wf2-line-wechat")?.checked) selectedLines.push("wechat");
  if (!selectedLines.length) {
    showToast("请至少勾选一条生产线");
    return;
  }
  const angle = (document.getElementById("wf2-angle")?.value || "").trim() || "按 02_brief.md 推荐主角度执行";
  const xhsMode = document.getElementById("wf2-xhs-mode")?.value || "video";
  const pushTf = document.getElementById("wf2-push-tf")?.value !== "false";
  const linesText = selectedLines.length === 3 ? "三线并发" : `指定产线 lines=${selectedLines.join(",")}`;
  const modeFlags = state.engineMode === "v1" ? "，use_local_llm=false，use_local_image=false" : "";
  const msg = `确认基于批次 ${state.selectedRunId} 执行第二阶段${linesText}生产（lines=${selectedLines.join(",")}）：切入角度「${angle}」，小红书模式=${xhsMode}，推送Typefully草稿=${pushTf}${modeFlags}。请运行 wf2_produce_and_push.py 并在完成后刷新内容工厂面板。`;
  if (!state.canMessage) {
    await copyPromptFallback(msg, "已复制第二阶段执行指令，可粘贴到对话发送");
    return;
  }
  try {
    await app.sendMessage({
      role: "user",
      content: [{ type: "text", text: msg }],
    });
    showToast(`已触发${linesText}生产`);
  } catch (err) {
    showToast(`触发失败: ${err.message || err}`);
  }
}

function wireEvents() {
  document.getElementById("btn-toggle-engine")?.addEventListener("click", () => {
    state.engineMode = state.engineMode === "v1" ? "v2" : "v1";
    renderHealth();
    showToast(`已切换为 ${state.engineMode === "v1" ? "V1 纯云端模式" : "V2 本地模型模式"}`);
  });
  document.getElementById("btn-refresh")?.addEventListener("click", () => refreshAll(state.selectedRunId));
  document.getElementById("btn-sync")?.addEventListener("click", syncBenchmark);
  document.getElementById("mode-btn-full")?.addEventListener("click", () => setComposerMode("full"));
  document.getElementById("mode-btn-dropin")?.addEventListener("click", () => setComposerMode("dropin"));
  document.getElementById("btn-start-wf1")?.addEventListener("click", startWf1FromComposer);
  document.getElementById("btn-start-dropin")?.addEventListener("click", startDropinFromComposer);
  document.getElementById("btn-start-wf2")?.addEventListener("click", startWf2FromPanel);
  document.getElementById("idea-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") startWf1FromComposer();
  });
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.explicitTab = true;
      state.activeTab = btn.dataset.tab;
      renderDetail();
    });
  });
}

// Register lifecycle handlers BEFORE connect()
app.ontoolinput = () => {};

app.ontoolresult = (result) => {
  const payload = unwrapToolJson(result);
  if (!payload) return;
  if (payload.engine_mode) state.engineMode = payload.engine_mode;
  if (payload.health) state.health = payload.health;
  if (Array.isArray(payload.runs)) state.runs = payload.runs;
  if (payload.selected_run_id) state.selectedRunId = payload.selected_run_id;
  if (payload.selected_tab) {
    state.activeTab = payload.selected_tab;
    state.explicitTab = true;
  }
  if (payload.detail) state.detail = payload.detail;
  renderHealth();
  renderRunsList();
  if (state.selectedRunId && !state.detail) {
    selectRun(state.selectedRunId);
  } else {
    renderDetail();
  }
};

app.onhostcontextchanged = (ctx) => applyHostTheme(ctx);

async function boot() {
  wireEvents();
  await app.connect();
  applyHostTheme(app.getHostContext());
  const caps = app.getHostCapabilities() || {};
  state.canMessage = !!caps.message;
  document.getElementById("composer-bar")?.classList.remove("hidden");
  document.getElementById("global-notice")?.classList.toggle("hidden", state.canMessage);
  renderEngineMode();
  await refreshAll(state.selectedRunId);
}

boot().catch((err) => {
  const el = document.getElementById("tab-content");
  if (el) el.textContent = `初始化失败: ${err.message || err}`;
});
