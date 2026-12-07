"use strict";

const jobs = new Map();
const filters = { text: "", status: "all" };
let renderQueued = false;
let toastTimer = null;

const dom = {
  form: document.getElementById("download-form"),
  urls: document.getElementById("urls"),
  dest: document.getElementById("dest"),
  threads: document.getElementById("threads"),
  threadMode: document.getElementById("thread-mode"),
  minThreads: document.getElementById("min-threads"),
  maxThreads: document.getElementById("max-threads"),
  rateLimit: document.getElementById("rate-limit"),
  chunkSize: document.getElementById("chunk-size"),
  maxRetries: document.getElementById("max-retries"),
  retryLimitPerMinute: document.getElementById("retry-limit-per-minute"),
  timeoutMs: document.getElementById("timeout-ms"),
  stallTimeoutMs: document.getElementById("stall-timeout-ms"),
  refreshTimeoutMs: document.getElementById("refresh-timeout-ms"),
  reassignAt: document.getElementById("reassign-at"),
  lowSpeedLimit: document.getElementById("low-speed-limit"),
  lowSpeedTime: document.getElementById("low-speed-time"),
  proxy: document.getElementById("proxy"),
  headers: document.getElementById("headers"),
  pluginStrategy: document.getElementById("plugin-strategy"),
  pluginScheduler: document.getElementById("plugin-scheduler"),
  pluginPanels: document.getElementById("plugin-panels"),
  detailDialog: document.getElementById("detail-dialog"),
  detailBody: document.getElementById("detail-body"),
  detailClose: document.getElementById("detail-close"),
  expectedHash: document.getElementById("expected-hash"),
  verifyTls: document.getElementById("verify-tls"),
  overwrite: document.getElementById("overwrite"),
  submit: document.getElementById("submit-btn"),
  clear: document.getElementById("clear-btn"),
  jobs: document.getElementById("jobs"),
  jobSearch: document.getElementById("job-search"),
  jobStatusFilter: document.getElementById("job-status-filter"),
  retryFailed: document.getElementById("retry-failed"),
  empty: document.getElementById("empty-state"),
  backendPill: document.getElementById("backend-pill"),
  backendLabel: document.getElementById("backend-label"),
  toast: document.getElementById("toast"),
  stats: {
    total: document.getElementById("stat-total"),
    running: document.getElementById("stat-running"),
    completed: document.getElementById("stat-completed"),
    failed: document.getElementById("stat-failed"),
  },
};

const STATUS_LABELS = {
  queued: "排队中",
  running: "下载中",
  cancelling: "取消中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function formatBytes(value) {
  if (!Number.isFinite(value) || value <= 0) return "0 B";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size >= 100 || unit === 0 ? size.toFixed(0) : size.toFixed(1)} ${units[unit]}`;
}

function formatSpeed(value) {
  return Number.isFinite(value) && value > 0 ? `${formatBytes(value)}/s` : "—";
}

function formatEta(value) {
  if (!Number.isFinite(value) || value < 0) return "—";
  if (value < 1) return "<1s";
  if (value < 60) return `${Math.round(value)}s`;
  if (value < 3600) return `${Math.floor(value / 60)}m ${Math.round(value % 60)}s`;
  return `${Math.floor(value / 3600)}h ${Math.round((value % 3600) / 60)}m`;
}

function filenameOf(job) {
  if (job.progress && job.progress.filename) return job.progress.filename;
  if (job.result && job.result.path) {
    const parts = String(job.result.path).split(/[\\/]/);
    return parts[parts.length - 1] || job.result.path;
  }
  try {
    const url = new URL(job.url);
    const name = decodeURIComponent(url.pathname.split("/").filter(Boolean).pop() || "");
    return name || url.hostname;
  } catch {
    return job.url;
  }
}

function progressPercent(job) {
  if (job.status === "completed") return 100;
  if (job.progress && Number.isFinite(job.progress.percent)) {
    return Math.max(0, Math.min(100, job.progress.percent));
  }
  if (job.result && job.result.size > 0 && job.progress && job.progress.total) {
    return Math.min(100, (job.progress.downloaded / job.progress.total) * 100);
  }
  return 0;
}

function setStats() {
  const counts = { total: jobs.size, running: 0, completed: 0, failed: 0 };
  for (const job of jobs.values()) {
    if (["running", "queued", "cancelling"].includes(job.status)) counts.running += 1;
    if (job.status === "completed") counts.completed += 1;
    if (job.status === "failed") counts.failed += 1;
  }
  dom.stats.total.textContent = String(counts.total);
  dom.stats.running.textContent = String(counts.running);
  dom.stats.completed.textContent = String(counts.completed);
  dom.stats.failed.textContent = String(counts.failed);
}

function renderJob(job) {
  const card = el("article", `job ${job.status}`);
  card.dataset.id = job.id;

  const top = el("div", "job-top");
  const identity = el("div", "job-identity");
  identity.style.minWidth = "0";
  identity.appendChild(el("div", "job-name", filenameOf(job)));
  identity.appendChild(el("div", "job-url", job.url));
  top.appendChild(identity);
  top.appendChild(el("span", `status ${job.status}`, STATUS_LABELS[job.status] || job.status));
  card.appendChild(top);

  const percent = progressPercent(job);
  const track = el("div", "progress-track");
  const fill = el("div", "progress-fill");
  fill.style.width = `${percent.toFixed(1)}%`;
  track.appendChild(fill);
  card.appendChild(track);

  const meta = el("div", "job-meta");
  const progress = job.progress || {};
  const strong = el("span", "strong", `${percent.toFixed(1)}%`);
  meta.appendChild(strong);
  meta.appendChild(el("span", "", `${formatBytes(progress.downloaded || 0)} / ${progress.total ? formatBytes(progress.total) : "—"}`));
  meta.appendChild(el("span", "", formatSpeed(progress.speed)));
  meta.appendChild(el("span", "", `剩余 ${formatEta(progress.eta)}`));
  const threadCount = job.threads && job.threads.threads ? job.threads.threads.length : (progress.threads || job.result?.threads || 0);
  if (threadCount) meta.appendChild(el("span", "", `${threadCount} 线程`));
  if (job.result && job.result.retries) meta.appendChild(el("span", "", `重试 ${job.result.retries}`));
  const elapsed = job.threads && Number.isFinite(job.threads.elapsed) ? job.threads.elapsed : null;
  if (elapsed !== null) meta.appendChild(el("span", "", `已用 ${formatEta(elapsed)}`));
  const redirectCount = job.result && Array.isArray(job.result.redirects) ? job.result.redirects.length : 0;
  if (redirectCount) meta.appendChild(el("span", "", `重定向 ${redirectCount}`));
  card.appendChild(meta);

  const threadList = job.threads && Array.isArray(job.threads.threads) ? job.threads.threads : [];
  if (threadList.length > 1) {
    const strip = el("div", "thread-strip");
    strip.title = "各线程进度";
    for (const thread of threadList) {
      const chip = el("span", `thread-chip${thread.status === "running" ? " active" : ""}`);
      const bar = document.createElement("i");
      const value = Number.isFinite(thread.percent) ? thread.percent : 0;
      bar.style.width = `${Math.max(0, Math.min(100, value))}%`;
      chip.appendChild(bar);
      strip.appendChild(chip);
    }
    card.appendChild(strip);
  }

  if (job.error) {
    card.appendChild(el("div", "job-error", job.error));
  }

  const footer = el("div", "job-footer");
  const destination = job.result && job.result.path ? job.result.path : (job.dest || "默认下载目录");
  footer.appendChild(el("span", "job-dest", destination));
  const actions = el("div", "actions");
  const detail = el("button", "action", "详情");
  detail.type = "button";
  detail.dataset.action = "detail";
  detail.dataset.id = job.id;
  actions.appendChild(detail);
  if (["queued", "running", "cancelling"].includes(job.status)) {
    if (job.status === "running") {
      const reassign = el("button", "action", "重新分配");
      reassign.type = "button";
      reassign.dataset.action = "reassign";
      reassign.dataset.id = job.id;
      actions.appendChild(reassign);
    }
    const cancel = el("button", "action danger", job.status === "cancelling" ? "取消中…" : "取消");
    cancel.type = "button";
    cancel.dataset.action = "cancel";
    cancel.dataset.id = job.id;
    cancel.disabled = job.status === "cancelling";
    actions.appendChild(cancel);
  } else {
    const retry = el("button", "action", "重试");
    retry.type = "button";
    retry.dataset.action = "retry";
    retry.dataset.id = job.id;
    actions.appendChild(retry);
    const remove = el("button", "action danger", "移除");
    remove.type = "button";
    remove.dataset.action = "remove";
    remove.dataset.id = job.id;
    actions.appendChild(remove);
  }
  footer.appendChild(actions);
  card.appendChild(footer);
  return card;
}

function matchesFilter(job) {
  const text = filters.text.trim().toLowerCase();
  if (text) {
    const haystack = `${filenameOf(job)} ${job.url || ""}`.toLowerCase();
    if (!haystack.includes(text)) return false;
  }
  if (filters.status === "all") return true;
  if (filters.status === "active") {
    return ["queued", "running", "cancelling"].includes(job.status);
  }
  return job.status === filters.status;
}

function render() {
  renderQueued = false;
  const fragment = document.createDocumentFragment();
  const ordered = [...jobs.values()]
    .sort((a, b) => (a.created_at || 0) - (b.created_at || 0))
    .filter(matchesFilter);
  for (const job of ordered) fragment.appendChild(renderJob(job));
  dom.jobs.replaceChildren();
  if (!ordered.length) {
    const empty = el("div", "empty");
    empty.id = "empty-state";
    empty.appendChild(el("div", "empty-icon", "↓"));
    empty.appendChild(el("h3", "", jobs.size ? "没有匹配的任务" : "队列为空"));
    empty.appendChild(
      el(
        "p",
        "",
        jobs.size
          ? "调整搜索关键词或状态筛选条件。"
          : "在左侧粘贴一个或多个下载链接，任务会实时出现在这里。",
      ),
    );
    dom.jobs.appendChild(empty);
  } else {
    dom.jobs.appendChild(fragment);
  }
  setStats();
}

function scheduleRender() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(render);
}

function applySnapshot(payload) {
  jobs.clear();
  for (const job of payload.jobs || []) jobs.set(job.id, job);
  scheduleRender();
}

function applyJob(job) {
  if (!job || !job.id) return;
  jobs.set(job.id, job);
  scheduleRender();
}

function showToast(message, isError = false) {
  clearTimeout(toastTimer);
  dom.toast.textContent = message;
  dom.toast.classList.toggle("error", isError);
  dom.toast.classList.add("show");
  toastTimer = setTimeout(() => dom.toast.classList.remove("show"), 3600);
}

async function requestJSON(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail = payload && payload.detail ? payload.detail : `HTTP ${response.status}`;
    throw new Error(detail);
  }
  return payload;
}

async function loadHealth() {
  try {
    const health = await requestJSON("/api/health");
    dom.backendPill.classList.toggle("native", Boolean(health.native));
    dom.backendPill.classList.toggle("fallback", !health.native);
    dom.backendLabel.textContent = health.native
      ? `C++ 后端 · segpull ${health.segpull_version}`
      : `Python 回退 · segpull ${health.segpull_version}`;
  } catch {
    dom.backendLabel.textContent = "服务不可用";
  }
}

async function loadJobs() {
  try {
    const payload = await requestJSON("/api/jobs");
    applySnapshot(payload);
  } catch {
    showToast("无法读取任务列表", true);
  }
}

function connectEvents() {
  const source = new EventSource("/api/events");
  source.addEventListener("snapshot", (event) => {
    applySnapshot(JSON.parse(event.data));
  });
  const updateTypes = ["job.created", "job.updated", "job.progress", "job.threads"];
  for (const type of updateTypes) {
    source.addEventListener(type, (event) => {
      const payload = JSON.parse(event.data);
      applyJob(payload.job);
    });
  }
  source.addEventListener("job.removed", (event) => {
    const payload = JSON.parse(event.data);
    jobs.delete(payload.id);
    scheduleRender();
  });
  source.addEventListener("open", () => {
    loadHealth();
  });
  source.addEventListener("error", () => {
    dom.backendLabel.textContent = "实时连接断开，正在重连…";
  });
}

function parseHeaders(text) {
  const headers = {};
  for (const line of String(text || "").split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const colon = trimmed.indexOf(":");
    if (colon <= 0) throw new Error(`请求头格式错误：${trimmed}`);
    headers[trimmed.slice(0, colon).trim()] = trimmed.slice(colon + 1).trim();
  }
  return headers;
}

async function submitForm(event) {
  event.preventDefault();
  const urls = dom.urls.value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  if (!urls.length) {
    showToast("至少粘贴一个下载链接", true);
    return;
  }

  const base = {};
  if (dom.dest.value.trim()) base.dest = dom.dest.value.trim();
  if (dom.threads.value) base.threads = Number(dom.threads.value);
  if (dom.threadMode.value) base.thread_mode = dom.threadMode.value;
  if (dom.minThreads.value) base.min_threads = Number(dom.minThreads.value);
  if (dom.maxThreads.value) base.max_threads = Number(dom.maxThreads.value);
  if (dom.rateLimit.value.trim()) base.rate_limit = dom.rateLimit.value.trim();
  if (dom.chunkSize.value.trim()) base.chunk_size = dom.chunkSize.value.trim();
  if (dom.maxRetries.value) base.max_retries = Number(dom.maxRetries.value);
  if (dom.retryLimitPerMinute.value) base.retry_limit_per_minute = Number(dom.retryLimitPerMinute.value);
  if (dom.timeoutMs.value) base.timeout_ms = Number(dom.timeoutMs.value);
  if (dom.stallTimeoutMs.value) base.stall_timeout_ms = Number(dom.stallTimeoutMs.value);
  if (dom.refreshTimeoutMs.value) base.refresh_timeout_ms = Number(dom.refreshTimeoutMs.value);
  if (dom.reassignAt.value) base.reassign_at = Number(dom.reassignAt.value) / 100;
  if (dom.lowSpeedLimit.value.trim()) base.low_speed_limit = dom.lowSpeedLimit.value.trim();
  if (dom.lowSpeedTime.value) base.low_speed_time = Number(dom.lowSpeedTime.value);
  if (dom.proxy.value.trim()) base.proxy = dom.proxy.value.trim();
  try {
    const headers = parseHeaders(dom.headers.value);
    if (Object.keys(headers).length) base.headers = headers;
  } catch (error) {
    showToast(error.message, true);
    return;
  }
  if (dom.pluginStrategy.value) base.plugin_strategy = dom.pluginStrategy.value;
  if (dom.pluginScheduler.value) base.plugin_scheduler = dom.pluginScheduler.value;
  if (dom.expectedHash.value.trim()) base.expected_hash = dom.expectedHash.value.trim();
  base.verify_tls = dom.verifyTls.checked;
  if (dom.overwrite.checked) base.overwrite = true;

  dom.submit.disabled = true;
  dom.submit.classList.add("loading");
  let ok = 0;
  const failures = [];
  for (const url of urls) {
    try {
      const payload = await requestJSON("/api/jobs", {
        method: "POST",
        body: JSON.stringify({ ...base, url }),
      });
      applyJob(payload.job);
      ok += 1;
    } catch (error) {
      failures.push(`${url}: ${error.message}`);
    }
  }
  dom.submit.disabled = false;
  dom.submit.classList.remove("loading");
  if (ok) {
    dom.urls.value = "";
    showToast(`已加入 ${ok} 个任务${failures.length ? `，${failures.length} 个失败` : ""}`, failures.length > 0);
  } else {
    showToast(failures[0] || "任务创建失败", true);
  }
}

function detailRow(label, value) {
  const row = el("div", "detail-row");
  row.appendChild(el("span", "detail-label", label));
  row.appendChild(el("span", "detail-value", value === null || value === undefined ? "—" : String(value)));
  return row;
}

function renderDetail(job, detail) {
  const body = dom.detailBody;
  body.replaceChildren();
  body.appendChild(el("h3", "detail-title", filenameOf(job)));
  const grid = el("div", "detail-grid");
  grid.appendChild(detailRow("状态", STATUS_LABELS[job.status] || job.status));
  grid.appendChild(detailRow("原始 URL", job.url));
  grid.appendChild(detailRow("最终 URL", detail.final_url || (job.result && job.result.final_url) || "—"));
  grid.appendChild(detailRow("已用时间", formatEta(detail.elapsed)));
  grid.appendChild(detailRow("累计重试", detail.retries ?? 0));
  grid.appendChild(detailRow("断点续传字节", formatBytes(detail.resume_bytes || 0)));
  grid.appendChild(detailRow("重分配次数", detail.reassignments ?? 0));
  grid.appendChild(detailRow("线程", detail.active_threads ?? (detail.threads ? detail.threads.length : 0)));
  body.appendChild(grid);

  const redirects = Array.isArray(detail.redirects) ? detail.redirects : [];
  if (redirects.length) {
    body.appendChild(el("h4", "detail-subtitle", "重定向链"));
    const chain = el("ol", "redirect-chain");
    for (const url of redirects) chain.appendChild(el("li", "", url));
    body.appendChild(chain);
  }

  body.appendChild(el("h4", "detail-subtitle", "分片进度"));
  const table = el("table", "segment-table");
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const name of ["#", "起点", "终点", "进度", "重试", "状态"]) headRow.appendChild(el("th", "", name));
  head.appendChild(headRow);
  table.appendChild(head);
  const tbody = document.createElement("tbody");
  const segments = Array.isArray(detail.segments) ? detail.segments : [];
  for (const segment of segments) {
    const row = document.createElement("tr");
    row.appendChild(el("td", "", segment.index + 1));
    row.appendChild(el("td", "", formatBytes(segment.start)));
    row.appendChild(el("td", "", segment.end === null ? "—" : formatBytes(segment.end + 1)));
    row.appendChild(el("td", "", `${Number(segment.percent || 0).toFixed(1)}%`));
    row.appendChild(el("td", "", segment.retries || 0));
    row.appendChild(el("td", "", segment.status || (segment.completed ? "已完成" : "等待")));
    tbody.appendChild(row);
  }
  if (!segments.length) {
    const row = document.createElement("tr");
    const cell = el("td", "muted", "暂无分片数据（可能尚未开始探测）");
    cell.colSpan = 6;
    row.appendChild(cell);
    tbody.appendChild(row);
  }
  table.appendChild(tbody);
  body.appendChild(table);
}

async function openDetail(jobId) {
  const job = jobs.get(jobId);
  if (!job) return;
  try {
    const payload = await requestJSON(`/api/jobs/${jobId}/detail`);
    renderDetail(job, payload.detail || {});
  } catch {
    renderDetail(job, job.detail || (job.threads || {}));
  }
  dom.detailDialog.showModal();
}

function renderPluginPanels(panels) {
  dom.pluginPanels.replaceChildren();
  for (const panel of panels) {
    const card = el("article", "plugin-panel");
    card.appendChild(el("h3", "plugin-title", panel.title || panel.id || "插件面板"));
    if (panel.description) card.appendChild(el("p", "plugin-description", panel.description));
    const fields = Array.isArray(panel.fields) ? panel.fields : [];
    if (fields.length) {
      const chips = el("div", "plugin-fields");
      for (const field of fields) chips.appendChild(el("span", "plugin-chip", String(field)));
      card.appendChild(chips);
    }
    dom.pluginPanels.appendChild(card);
  }
}

async function loadPlugins() {
  try {
    const payload = await requestJSON("/api/plugins");
    for (const name of payload.strategies || []) {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      dom.pluginStrategy.appendChild(option);
    }
    for (const name of payload.schedulers || []) {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      dom.pluginScheduler.appendChild(option);
    }
    renderPluginPanels(payload.panels || []);
  } catch {
    // Plugin discovery is optional; the default policy remains usable.
  }
}

async function handleAction(event) {
  const button = event.target.closest(".action");
  if (!button) return;
  const { id, action } = button.dataset;
  if (!id || !action) return;
  button.disabled = true;
  try {
    if (action === "detail") {
      await openDetail(id);
    } else if (action === "reassign") {
      await requestJSON(`/api/jobs/${id}/reassign`, { method: "POST" });
      showToast("已请求重新分配剩余任务");
    } else if (action === "cancel") {
      await requestJSON(`/api/jobs/${id}/cancel`, { method: "POST" });
      showToast("已请求取消");
    } else if (action === "retry") {
      const payload = await requestJSON(`/api/jobs/${id}/retry`, { method: "POST" });
      applyJob(payload.job);
      showToast("已重新加入队列");
    } else if (action === "remove") {
      await requestJSON(`/api/jobs/${id}`, { method: "DELETE" });
      jobs.delete(id);
      scheduleRender();
    }
  } catch (error) {
    showToast(error.message, true);
    button.disabled = false;
  }
}

async function retryAllFailed() {
  const failed = [...jobs.values()].filter((job) => job.status === "failed");
  if (!failed.length) {
    showToast("没有失败任务需要重试");
    return;
  }
  dom.retryFailed.disabled = true;
  let retried = 0;
  try {
    for (const job of failed) {
      try {
        const payload = await requestJSON(`/api/jobs/${job.id}/retry`, { method: "POST" });
        applyJob(payload.job);
        retried += 1;
      } catch (error) {
        showToast(`${filenameOf(job)}：${error.message}`, true);
        break;
      }
    }
  } finally {
    dom.retryFailed.disabled = false;
  }
  showToast(`已重试 ${retried} 个失败任务`);
}

dom.form.addEventListener("submit", submitForm);
dom.clear.addEventListener("click", () => {
  dom.urls.value = "";
  dom.urls.focus();
});
dom.jobSearch.addEventListener("input", () => {
  filters.text = dom.jobSearch.value;
  scheduleRender();
});
dom.jobStatusFilter.addEventListener("change", () => {
  filters.status = dom.jobStatusFilter.value;
  scheduleRender();
});
dom.retryFailed.addEventListener("click", retryAllFailed);
dom.urls.addEventListener("dragover", (event) => {
  event.preventDefault();
  dom.urls.classList.add("drop-target");
});
dom.urls.addEventListener("dragleave", () => dom.urls.classList.remove("drop-target"));
dom.urls.addEventListener("drop", (event) => {
  event.preventDefault();
  dom.urls.classList.remove("drop-target");
  const dropped = event.dataTransfer.getData("text/uri-list") || event.dataTransfer.getData("text/plain");
  const lines = String(dropped || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"));
  if (!lines.length) return;
  dom.urls.value = [dom.urls.value.trim(), ...lines].filter(Boolean).join("\n");
  dom.urls.focus();
});
dom.jobs.addEventListener("click", handleAction);
dom.detailClose.addEventListener("click", () => dom.detailDialog.close());
dom.detailDialog.addEventListener("click", (event) => {
  if (event.target === dom.detailDialog) dom.detailDialog.close();
});

loadHealth();
loadPlugins();
loadJobs();
connectEvents();
