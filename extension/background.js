"use strict";

import {
  apiFetch,
  buildJobPayload,
  getSettings,
  isHttpUrl,
} from "./common.js";

const MENU_LINK = "segpull-download-link";
const MENU_PAGE = "segpull-download-page";
const MENU_ALL_LINKS = "segpull-download-all-links";
const MAX_BATCH = 200;

function registerMenus() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_LINK,
      title: "使用 segpull 下载此链接",
      contexts: ["link"],
    });
    chrome.contextMenus.create({
      id: MENU_PAGE,
      title: "使用 segpull 下载当前页面",
      contexts: ["page", "video", "audio"],
    });
    chrome.contextMenus.create({
      id: MENU_ALL_LINKS,
      title: "使用 segpull 下载页面中的链接…",
      contexts: ["page"],
    });
  });
}

chrome.runtime.onInstalled.addListener(registerMenus);
chrome.runtime.onStartup.addListener(registerMenus);

function notify(title, message) {
  chrome.notifications.create(`segpull-${Date.now()}`, {
    type: "basic",
    iconUrl: chrome.runtime.getURL("icons/icon128.png"),
    title,
    message,
  });
}

async function enqueueOne(settings, url, overrides = {}) {
  const data = await apiFetch(settings.serverUrl, "/api/jobs", {
    method: "POST",
    body: JSON.stringify(buildJobPayload(settings, url, overrides)),
  });
  return data.job;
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
      // Ignore malformed URLs on the page.
    }
  }
  return links;
}

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const settings = await getSettings();
  if (info.menuItemId === MENU_LINK) {
    if (!info.linkUrl || !isHttpUrl(info.linkUrl)) {
      notify("segpull", "这个链接不是 http(s) 地址，无法下载。");
      return;
    }
    try {
      const job = await enqueueOne(settings, info.linkUrl);
      notify("已发送到 segpull", `已加入队列：${job.url}`);
    } catch (error) {
      notify("segpull 发送失败", error.message);
    }
    return;
  }

  if (info.menuItemId === MENU_PAGE) {
    const url = info.pageUrl || tab?.url;
    if (!url || !isHttpUrl(url)) {
      notify("segpull", "当前页面不是 http(s) 地址，无法下载。");
      return;
    }
    try {
      const job = await enqueueOne(settings, url);
      notify("已发送到 segpull", `已加入队列：${job.url}`);
    } catch (error) {
      notify("segpull 发送失败", error.message);
    }
    return;
  }

  if (info.menuItemId === MENU_ALL_LINKS) {
    if (!tab?.id) {
      notify("segpull", "找不到当前标签页。");
      return;
    }
    try {
      const results = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: collectLinksInPage,
      });
      const links = (results[0]?.result || []).filter(isHttpUrl).slice(0, MAX_BATCH);
      if (links.length === 0) {
        notify("segpull", "当前页面没有找到可下载的 http(s) 链接。");
        return;
      }
      let queued = 0;
      let failed = 0;
      for (const link of links) {
        try {
          await enqueueOne(settings, link);
          queued += 1;
        } catch {
          failed += 1;
        }
      }
      notify(
        "segpull 批量发送完成",
        `已加入队列 ${queued} 个链接${failed ? `，失败 ${failed} 个` : ""}${links.length === MAX_BATCH ? "（最多 200 个）" : ""}。`,
      );
    } catch (error) {
      notify("segpull 发送失败", error.message);
    }
  }
});
