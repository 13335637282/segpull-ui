# segpull Chrome 扩展

把 Chrome 里的链接发送到**本机运行的 segpull 服务**，由 segpull 负责多线程下载、断点续传和分片合并。扩展本身不实现下载器，也不会把链接发到公网。

## 它能做什么

- 点击工具栏图标打开弹窗：粘贴一个或多个链接、设置本次保存目录/线程数/SSL 校验，直接加入 segpull 队列。
- 「抓取当前页链接」：读取当前标签页的 `a[href]`、`video/audio/source[src]`，去重后最多填入 200 个链接。
- 右键菜单：
  - 「使用 segpull 下载此链接」
  - 「使用 segpull 下载当前页面」
  - 「使用 segpull 下载页面中的链接…」
- 查看最近 20 个任务的状态、进度、速度，支持取消、重试、移除。
- 设置页可改本机服务地址（仅 `127.0.0.1` / `localhost`）、默认线程数、默认保存目录和默认 SSL 校验。

## 前置条件

1. 先启动 segpull UI 服务，例如：

   ```powershell
   segpull-ui.exe web
   # 或安装后：
   segpull-web
   # 默认地址 http://127.0.0.1:8765
   ```

2. 服务必须监听在 `127.0.0.1` 或 `localhost`。扩展通过 Manifest V3 的宿主权限访问本机服务。

## 安装（开发者模式）

1. Chrome 打开 `chrome://extensions/`。
2. 打开右上角「开发者模式」。
3. 点击「加载已解压的扩展程序」，选择本目录 `extension/`。
4. 固定工具栏中的 segpull 图标即可使用。

也可以把 `extension/` 内的文件打成 zip 上传到 Chrome Web Store；仓库暂不包含商店发布流程。

## 权限说明

| 权限 | 用途 |
| --- | --- |
| `host_permissions`（`http://127.0.0.1/*`、`http://localhost/*`） | 访问本机 segpull REST API |
| `contextMenus` | 右键菜单 |
| `activeTab` | 读取当前标签页 URL，预填和抓取页面链接 |
| `scripting` | 在当前页面执行只读的链接收集脚本 |
| `storage` | 保存服务地址、默认线程数等设置 |
| `notifications` | 右键发送成功/失败提示 |

## 限制

- 浏览器扩展无法直接做多线程下载；必须运行本机 segpull 服务。
- 保存目录是**运行 segpull 服务的电脑上的路径**，不是 Chrome 的下载目录。
- 页面链接抓取最多 200 个；右键批量发送最多 200 个，逐个加入队列。
- 当前只允许 `http://127.0.0.1:<端口>` 或 `http://localhost:<端口>` 作为服务地址。
- 没有 Chrome Web Store 发布、自动更新或 Native Messaging 本地程序。

## 文件

- `manifest.json`：Manifest V3 清单
- `background.js`：右键菜单与后台队列发送
- `popup.html` / `popup.css` / `popup.js`：工具栏弹窗
- `options.html` / `options.css` / `options.js`：设置页
- `common.js`：设置、API 请求和格式化辅助函数
- `icons/`：扩展图标
