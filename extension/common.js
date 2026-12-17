"use strict";

export const SEGPULL_DEFAULTS = Object.freeze({
  serverUrl: "http://127.0.0.1:8765",
  threads: 4,
  dest: "",
  verifyTls: true,
});

export function clampInt(value, min, max, fallback) {
  const parsed = Number.parseInt(value, 10);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.min(max, Math.max(min, parsed));
}

export function normalizeServerUrl(raw) {
  let url;
  try {
    url = new URL(String(raw || "").trim());
  } catch {
    throw new Error("服务地址格式无效，例如 http://127.0.0.1:8765");
  }
  if (url.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(url.hostname)) {
    throw new Error("服务地址仅支持 http://127.0.0.1:<端口> 或 http://localhost:<端口>");
  }
  return url.origin;
}

export function isHttpUrl(raw) {
  try {
    const url = new URL(raw);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

export async function getSettings() {
  const raw = await chrome.storage.sync.get(SEGPULL_DEFAULTS);
  const settings = { ...SEGPULL_DEFAULTS };
  try {
    settings.serverUrl = normalizeServerUrl(raw.serverUrl);
  } catch {
    settings.serverUrl = SEGPULL_DEFAULTS.serverUrl;
  }
  settings.threads = clampInt(raw.threads, 1, 64, SEGPULL_DEFAULTS.threads);
  settings.dest = String(raw.dest || "").trim();
  settings.verifyTls = raw.verifyTls !== false;
  return settings;
}

export async function saveSettings(settings) {
  const clean = {
    serverUrl: normalizeServerUrl(settings.serverUrl),
    threads: clampInt(settings.threads, 1, 64, SEGPULL_DEFAULTS.threads),
    dest: String(settings.dest || "").trim(),
    verifyTls: settings.verifyTls !== false,
  };
  await chrome.storage.sync.set(clean);
  return clean;
}

export function errorText(error) {
  if (typeof error === "string") {
    return error;
  }
  if (Array.isArray(error)) {
    return error.map((item) => item.msg || JSON.stringify(item)).join("; ");
  }
  if (error && typeof error === "object" && "message" in error) {
    return String(error.message);
  }
  return JSON.stringify(error);
}

export async function apiFetch(serverUrl, path, options = {}) {
  let response;
  try {
    response = await fetch(serverUrl + path, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      cache: "no-store",
    });
  } catch {
    throw new Error("无法连接本机 segpull 服务，请先运行 segpull-ui.exe web");
  }
  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!response.ok) {
    const detail = data && "detail" in data ? data.detail : `HTTP ${response.status}`;
    throw new Error(errorText(detail));
  }
  return data;
}

export function buildJobPayload(settings, url, overrides = {}) {
  const payload = {
    url,
    threads: clampInt(overrides.threads ?? settings.threads, 1, 64, settings.threads),
    verify_tls: overrides.verifyTls ?? settings.verifyTls,
  };
  let dest = String(overrides.dest ?? settings.dest ?? "").trim();
  if (dest && !/[\\/]$/.test(dest)) {
    dest += "/";
  }
  if (dest) {
    payload.dest = dest;
  }
  payload.dest_is_dir = true;
  return payload;
}

export function formatBytes(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) {
    return "0 B";
  }
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let index = 0;
  let size = n;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return `${size.toFixed(index === 0 ? 0 : 1)} ${units[index]}`;
}
