"use strict";

import {
  SEGPULL_DEFAULTS,
  apiFetch,
  getSettings,
  normalizeServerUrl,
  saveSettings,
} from "./common.js";

const els = {
  form: document.getElementById("settings-form"),
  serverUrl: document.getElementById("server-url"),
  threads: document.getElementById("threads"),
  dest: document.getElementById("dest"),
  verifyTls: document.getElementById("verify-tls"),
  test: document.getElementById("test"),
  reset: document.getElementById("reset"),
  status: document.getElementById("status"),
};

function setStatus(text, kind = "") {
  els.status.textContent = text;
  els.status.className = `status ${kind}`.trim();
}

function fill(settings) {
  els.serverUrl.value = settings.serverUrl;
  els.threads.value = String(settings.threads);
  els.dest.value = settings.dest;
  els.verifyTls.checked = settings.verifyTls;
}

function readForm() {
  return {
    serverUrl: els.serverUrl.value,
    threads: els.threads.value,
    dest: els.dest.value,
    verifyTls: els.verifyTls.checked,
  };
}

async function init() {
  fill(await getSettings());

  els.form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const saved = await saveSettings(readForm());
      fill(saved);
      setStatus("设置已保存。", "ok");
    } catch (error) {
      setStatus(error.message, "error");
    }
  });

  els.test.addEventListener("click", async () => {
    let serverUrl;
    try {
      serverUrl = normalizeServerUrl(els.serverUrl.value);
    } catch (error) {
      setStatus(error.message, "error");
      return;
    }
    els.test.disabled = true;
    setStatus("正在连接…");
    try {
      const health = await apiFetch(serverUrl, "/api/health");
      setStatus(
        `连接成功：segpull-ui ${health.ui_version} · segpull ${health.segpull_version} · ${health.backend} 后端。`,
        "ok",
      );
    } catch (error) {
      setStatus(error.message, "error");
    } finally {
      els.test.disabled = false;
    }
  });

  els.reset.addEventListener("click", async () => {
    fill(SEGPULL_DEFAULTS);
    try {
      await saveSettings(SEGPULL_DEFAULTS);
      setStatus("已恢复默认设置并保存。", "ok");
    } catch (error) {
      setStatus(error.message, "error");
    }
  });
}

document.addEventListener("DOMContentLoaded", init);
