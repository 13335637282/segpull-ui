"use strict";

import {
  apiFetch,
  buildJobPayload,
  formatBytes,
  getSettings,
  isHttpUrl,
} from "./common.js";

const els = {
  urls: document.getElementById("urls"),
  dest: document.getElementById("dest"),
  threads: document.getElementById("threads"),
  verifyTls: document.getElementById("verify-tls"),
  send: document.getElementById("send"),
  grab: document.getElementById("grab"),
  message: document.getElementById("message"),
  jobs: document.getElementById("jobs"),
  healthDot: document.getElementById("health-dot"),
  healthText: document.getElementById("health-text"),
  retryHealth: document.getElementById("retry-health"),
  openWeb: document.getElementById("open-web"),
  options: document.getElementById("options"),
  serverLabel: document.getElementById("server-label"),
};

let currentSettings = null;
let refreshTimer = null;

const STATUS_LABELS = {
  queued: "排队中",
  running: "下载中",
  cancelling: "取消中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

function setMessage(text, kind = "") {
  els.message.textContent = text;
  els.message.className = `message ${kind}`.trim();
}

function collectLinksInPage() {
  const seen = new Set();
  const links = [];
  for (const anchor of document.querySelectorAll("a[href], video[src], audio[src], source[src]")) {
    const raw = anchor.href || anchor.src;
    if (!raw) {
      continue;
    }
    try {
      const url = new URL(raw, document.baseURI);
      if (!["http:", "https:"].includes(url.protocol) || seen.has(url.href)) {
        continue;
      }
      seen.add(url.href);
      links.push(url.href);
      if (links.length >= 200) {
        break;
      }
    } catch {
      // Ignore malformed URLs.
    }
  }
  return links;
}

async function currentTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  return tabs[0] || null;
}

async function prefillFromTab() {
  try {
    const tab = await currentTab();
    if (tab?.url && isHttpUrl(tab.url)) {
      els.urls.value = tab.url;
    }
  } catch {
    // The URL stays editable even when the active tab cannot be read.
  }
}

async function refreshHealth() {
  try {
    const health = await apiFetch(currentSettings.serverUrl, "/api/health");
    els.healthDot.className = "dot online";
    els.healthText.textContent = `已连接 · ${health.backend} 后端 · segpull ${health.segpull_version}`;
    return true;
  } catch (error) {
    els.healthDot.className = "dot offline";
    els.healthText.textContent = "未连接，请先运行 segpull-ui.exe web";
    return false;
  }
}

function statusLabel(status) {
  return STATUS_LABELS[status] || status || "未知";
}

function addJobAction(container, label, handler) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", handler);
  container.appendChild(button);
}

async function jobAction(job, operation) {
  try {
    if (operation === "remove") {
      await apiFetch(currentSettings.serverUrl, `/api/jobs/${encodeURIComponent(job.id)}`, {
        method: "DELETE",
      });
      setMessage("已移除任务", "ok");
    } else {
      await apiFetch(currentSettings.serverUrl, `/api/jobs/${encodeURIComponent(job.id)}/${operation}`, {
        method: "POST",
      });
      setMessage(operation === "cancel" ? "已请求取消" : "已重新加入队列", "ok");
    }
  } catch (error) {
    setMessage(error.message, "error");
  }
  await refreshJobs();
}

function renderJobs(jobs) {
  els.jobs.replaceChildren();
  if (jobs.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "还没有任务，粘贴链接后点击「添加到 segpull」。";
    els.jobs.appendChild(empty);
    return;
  }

  const ordered = jobs.slice().reverse().slice(0, 20);
  for (const job of ordered) {
    const progress = job.progress || {};
    const percent = Math.max(0, Math.min(100, Number(progress.percent) || 0));
    const card = document.createElement("div");
    card.className = "job";

    const head = document.createElement("div");
    head.className = "job-head";
    const name = document.createElement("div");
    name.className = "job-name";
    name.textContent = progress.filename || job.url;
    name.title = job.url;
    const badge = document.createElement("span");
    badge.className = `badge ${job.status}`;
    badge.textContent = statusLabel(job.status);
    head.append(name, badge);

    const bar = document.createElement("div");
    bar.className = "bar";
    const fill = document.createElement("span");
    fill.style.width = `${percent}%`;
    bar.appendChild(fill);

    const meta = document.createElement("div");
    meta.className = "job-meta";
    const stats = document.createElement("span");
    const parts = [`${percent.toFixed(percent >= 100 ? 0 : 1)}%`];
    if (progress.total) {
      parts.push(`${formatBytes(progress.downloaded)} / ${formatBytes(progress.total)}`);
    } else if (progress.downloaded) {
      parts.push(formatBytes(progress.downloaded));
    }
    if (job.status === "running" && progress.speed) {
      parts.push(`${formatBytes(progress.speed)}/s`);
    }
    stats.textContent = parts.join(" · ");
    meta.appendChild(stats);

    const actions = document.createElement("div");
    actions.className = "job-actions";
    if (["queued", "running", "cancelling"].includes(job.status)) {
      addJobAction(actions, "取消", () => jobAction(job, "cancel"));
    }
    if (["failed", "cancelled"].includes(job.status)) {
      addJobAction(actions, "重试", () => jobAction(job, "retry"));
    }
    if (["completed", "failed", "cancelled"].includes(job.status)) {
      addJobAction(actions, "移除", () => jobAction(job, "remove"));
    }
    meta.appendChild(actions);

    card.append(head, bar, meta);
    els.jobs.appendChild(card);
  }
}

async function refreshJobs() {
  try {
    const data = await apiFetch(currentSettings.serverUrl, "/api/jobs");
    renderJobs(data.jobs || []);
  } catch {
    els.jobs.replaceChildren();
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "未连接到本机 segpull 服务。";
    els.jobs.appendChild(empty);
  }
}

async function sendDownloads() {
  const lines = els.urls.value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  const urls = [...new Set(lines.filter(isHttpUrl))];
  if (urls.length === 0) {
    setMessage("请输入至少一个 http(s) 链接。", "error");
    return;
  }

  els.send.disabled = true;
  setMessage(`正在发送 ${urls.length} 个链接…`);
  let queued = 0;
  let failed = 0;
  let firstError = "";
  try {
    for (const url of urls) {
      try {
        await apiFetch(currentSettings.serverUrl, "/api/jobs", {
          method: "POST",
          body: JSON.stringify(
            buildJobPayload(currentSettings, url, {
              dest: els.dest.value,
              threads: els.threads.value,
              verifyTls: els.verifyTls.checked,
            }),
          ),
        });
        queued += 1;
      } catch (error) {
        failed += 1;
        if (!firstError) {
          firstError = error.message;
        }
      }
    }
    const skipped = lines.length - urls.length;
    const parts = [`已加入 ${queued} 个任务`];
    if (failed) {
      parts.push(`失败 ${failed} 个`);
    }
    if (skipped) {
      parts.push(`忽略 ${skipped} 个非 http(s) 行`);
    }
    if (firstError) {
      parts.push(`首个错误：${firstError}`);
    }
    setMessage(parts.join("；"), failed ? "error" : "ok");
  } finally {
    els.send.disabled = false;
    await refreshJobs();
  }
}

async function grabPageLinks() {
  try {
    const tab = await currentTab();
    if (!tab?.id) {
      setMessage("找不到当前标签页。", "error");
      return;
    }
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: collectLinksInPage,
    });
    const links = results[0]?.result || [];
    if (links.length === 0) {
      setMessage("当前页面没有找到可下载的链接。", "error");
      return;
    }
    els.urls.value = links.join("\n");
    setMessage(`已抓取 ${links.length} 个链接（最多 200 个），可编辑后发送。`, "ok");
  } catch (error) {
    setMessage(`抓取失败：${error.message}`, "error");
  }
}

async function init() {
  currentSettings = await getSettings();
  els.serverLabel.textContent = new URL(currentSettings.serverUrl).host;
  els.threads.value = String(currentSettings.threads);
  els.dest.value = currentSettings.dest;
  els.verifyTls.checked = currentSettings.verifyTls;

  els.send.addEventListener("click", sendDownloads);
  els.grab.addEventListener("click", grabPageLinks);
  els.options.addEventListener("click", () => chrome.runtime.openOptionsPage());
  els.openWeb.addEventListener("click", () => chrome.tabs.create({ url: currentSettings.serverUrl }));
  els.retryHealth.addEventListener("click", async () => {
    await refreshHealth();
    await refreshJobs();
  });

  await prefillFromTab();
  await refreshHealth();
  await refreshJobs();
  refreshTimer = window.setInterval(refreshJobs, 2500);
}

window.addEventListener("unload", () => {
  if (refreshTimer !== null) {
    window.clearInterval(refreshTimer);
  }
});

document.addEventListener("DOMContentLoaded", init);
