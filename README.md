# segpull UI

[`segpull`](https://pypi.org/project/segpull/) 的 Web 与 Qt 图形界面。下载、探测、分片、断点续传、限速、校验全部复用 `segpull` 核心；本仓库只负责任务队列、进度呈现和交互。

> 状态：`0.2.1`，已发布到 [PyPI](https://pypi.org/project/segpull-ui/)。Web 与 Qt 界面可用，支持队列持久化、批量限速、低速检测、代理/请求头、任务详情与插件扩展。原生 C++ 后端由 `segpull` 提供；不可用时自动回退到纯 Python。

## 功能

- 多 URL 批量入队，逐文件并发下载
- 每个任务独立设置线程数、固定/动态线程及 min/max 边界、分片大小、限速、重试、超时和 SHA-256
- 可选择是否校验 HTTPS/SSL 证书；关闭后支持自签名或过期证书（仅建议可信内网）
- 实时进度：百分比、速度、剩余时间、已用时间、线程条、重试次数、断点续传量
- 任务详情面板：每个分片的进度/重试/状态、重定向链、最终 URL、重试与重分配次数
- 运行中可手动重新分配剩余任务；可配置卡顿阈值、刷新超时和自动重分配进度
- 插件策略/调度器可在表单中选择；插件面板由 `/api/plugins` 提供
- 取消、重试、移除任务；失败信息直接显示在卡片上
- Web 端使用 SSE 推送，刷新页面不丢任务状态
- Qt 端使用 PySide6，支持同样的任务操作和打开保存目录
- 自动显示当前下载后端（C++ 原生 / Python 回退）

## 安装

要求 Python 3.11–3.14（暂不支持 3.15 alpha；其 `anyio` / `pydantic_core` 生态尚不兼容）。`segpull` 会作为依赖自动安装。

### 从 PyPI 安装

```powershell
python -m pip install "segpull-ui[web]"
```

Qt：

```powershell
python -m pip install "segpull-ui[qt]"
```

### 从源码安装

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e ".[web]"
```

启动：

```powershell
segpull-web
# 或
python -m segpull_ui.web.app --host 127.0.0.1 --port 8765
```

打开 <http://127.0.0.1:8765>。

### Qt

```powershell
python -m pip install -e ".[qt]"
segpull-qt
# 或
python -m segpull_ui.qt.app
```

Qt 用 PySide6（LGPL），不使用 PyQt6，避免 GPL 约束。

### 全部依赖

```powershell
python -m pip install -e ".[all]"
```

## Chrome 扩展

仓库的 `extension/` 是一个 Manifest V3 Chrome 扩展，用来把当前页面、链接或页面中的多个链接发送到**本机 segpull 服务**。扩展不包含下载器本身，下载、多线程调度、断点续传仍由 `segpull` 完成。

1. 先启动本机服务：`segpull-ui.exe web`（或 `segpull-web`），默认地址 `http://127.0.0.1:8765`。
2. Chrome 打开 `chrome://extensions/`，启用「开发者模式」，点击「加载已解压的扩展程序」，选择 `extension/` 目录。
3. 点击工具栏的 segpull 图标，或在链接/页面上使用右键菜单「使用 segpull 下载…」。
4. 扩展设置页可改本机服务地址（只支持 `127.0.0.1` / `localhost`）、默认线程数、默认保存目录及默认 SSL 证书校验。

扩展需要访问本机地址，保存目录是运行 segpull 服务的机器上的路径，而不是 Chrome 的下载目录。详细说明和权限列表见 [`extension/README.md`](extension/README.md)。

## 使用

1. 在左侧粘贴一个或多个 URL（每行一个）。
2. 可选填写保存目录、线程数、限速、分片大小、期望哈希。
3. 点击「开始下载」；任务会立即出现在右侧队列，并通过 SSE 实时更新。
4. 运行中的任务可取消；结束的任务可重试或移除。

保存目录留空时，文件保存在启动进程的当前目录。分片文件和 `.segpull-state.json` 由核心按 `{filename}.part-N` 规则管理；成功后默认清理，失败时保留以便续传。

任务队列会持久化到用户状态文件（Windows 默认 `%APPDATA%\segpull-ui\jobs.json`，其他平台 `~/.segpull-ui/jobs.json`），可用 `SEGPULL_UI_STATE` 指定路径。进程重启后，未结束的任务会重新入队，核心根据分片和状态文件继续下载；已完成/失败/取消的任务也会保留在列表中，方便查看或重试。

队列支持按文件名/URL 搜索、按状态筛选、一键重试全部失败任务，也可以把 URL 直接拖到链接输入框。浏览器的目录选择器不能给出服务器本机路径，保存目录仍需手动填写。

### Web 安全

- 默认只监听 `127.0.0.1`，且**没有身份认证**；不要直接暴露到公网，远程使用请放在带认证的反向代理后面。
- 不启用 CORS；页面只请求同源 API。
- 所有响应带 `Content-Security-Policy`、`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer` 等响应头。
- 任务只接受 `http://` / `https://` URL；服务端错误不会回显敏感配置。

## 单文件 EXE（Web + Qt）

PyInstaller 可以把 Web 和 Qt 两个界面打到一个 `segpull-ui.exe` 中，目标机器不需要安装 Python、FastAPI、Uvicorn 或 PySide6：

```powershell
py -3.11 -m pip install pyinstaller
py -3.11 -m PyInstaller --noconfirm --clean segpull-ui.spec
```

产物位于 `dist/segpull-ui.exe`。启动方式：

```powershell
# 默认启动 Qt 桌面窗口
.\dist\segpull-ui.exe

# 启动 Web 服务，默认 http://127.0.0.1:8765
.\dist\segpull-ui.exe web
.\dist\segpull-ui.exe web --host 127.0.0.1 --port 8765 --concurrency 3

# 显式指定 Qt
.\dist\segpull-ui.exe qt --concurrency 3

# 查看版本/帮助
.\dist\segpull-ui.exe --version
.\dist\segpull-ui.exe --help
```

说明：

- `segpull-ui.exe` 是 onefile 包，首次/冷启动需要解压到临时目录，可能等待数秒；exe 约 70 MB（含 PySide6 和 C++ 后端）。
- 内置了 `segpull` 及 `segpull._native`；Web 健康检查 `GET /api/health` 可确认 `"backend": "cpp", "native": true`。
- 仍可加载 `~/.segpull/plugins` 下的 `.py` 插件；任务状态仍写入用户状态目录，不写进 exe。
- 为保留 Web 日志和排错信息，exe 使用控制台模式；双击时会显示一个命令行窗口。
- exe 未做代码签名，Windows SmartScreen 可能提示“未知发布者”。

## HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/` | Web 单页 |
| `GET` | `/api/health` | UI/核心版本、当前后端 |
| `GET` | `/api/jobs` | 全部任务与统计 |
| `POST` | `/api/jobs` | 创建任务 |
| `GET` | `/api/jobs/{id}` | 单个任务 |
| `POST` | `/api/jobs/{id}/cancel` | 取消 |
| `POST` | `/api/jobs/{id}/retry` | 重试 |
| `POST` | `/api/jobs/{id}/reassign` | 手动重分配剩余任务 |
| `GET` | `/api/jobs/{id}/detail` | 分片、重定向、续传详情 |
| `GET` | `/api/plugins` | 插件策略/调度器/面板目录 |
| `DELETE` | `/api/jobs/{id}` | 移除已结束任务 |
| `GET` | `/api/events` | SSE 事件流 |

创建任务示例：

```json
{
  "url": "https://example.com/big.iso",
  "dest": "D:\\Downloads",
  "threads": 8,
  "thread_mode": "dynamic",
  "min_threads": 2,
  "max_threads": 16,
  "rate_limit": "2M",
  "chunk_size": "4M",
  "expected_hash": "0123...",
  "max_retries": 5,
  "retry_limit_per_minute": 30,
  "timeout_ms": 3000,
  "stall_timeout_ms": 15000,
  "refresh_timeout_ms": 5000,
  "low_speed_limit": "10K",
  "low_speed_time": 30,
  "proxy": "http://127.0.0.1:7890",
  "headers": {"Authorization": "Bearer ...", "Referer": "https://example.com"},
  "reassign_at": 0.6,
  "plugin_strategy": "steady",
  "verify_tls": true
}
```

SSE 事件类型：`snapshot`、`job.created`、`job.updated`、`job.progress`、`job.threads`、`job.removed`。

`verify_tls` 默认为 `true`；设为 `false` 后忽略 HTTPS 证书校验，适用于自签名证书或测试环境，不建议在不可信网络使用。

`retry_limit_per_minute` 默认为 `30`，是单个分片在滑动 60 秒窗口内的重试上限；设为 `0` 表示不限速率。`max_retries` 是绝对总次数上限，设为 `0` 表示不限总次数。大文件慢网络建议 `max_retries=0`，用每分钟上限控制。

## 详情、重分配与插件

- 列表中的「详情」打开分片表：每片的起点/终点、完成百分比、重试次数、状态；同时显示最终 URL、重定向链、断点续传字节、已用时间和重分配次数。
- 运行中点击「重新分配」会调用核心的 `Downloader.reassign()`；核心可以在达到 `reassign_at` 进度时自动重分配。
- `stall_timeout_ms` 控制多久没有新字节视为卡顿，`refresh_timeout_ms` 控制刷新签名链接的探测超时。
- 插件目录：`~/.segpull/plugins`、`SEGPULL_PLUGINS` 或当前目录 `.segpull/plugins`。插件是普通 `.py` 文件，可注册 `register_strategy`、`register_scheduler`、`register_panel`；Web 表单会自动列出策略和调度器。
- 插件代码在本地 Python 进程执行，没有沙箱；只加载可信文件。

### 网络与批量设置

- `low_speed_limit` / `low_speed_time`：持续低于该速度多少秒后按网络错误处理；`0` 关闭。
- `proxy`：HTTP/HTTPS 代理，Web 表单和 Qt 表单均可填写。
- `headers`：Web 支持每行 `Key: Value`；Qt 使用 JSON 对象。适合需要 `Authorization`、`Referer`、`Cookie` 的来源。
- `rate_limit`：单个任务的上限。核心的 `download_many()` 和 CLI 批量模式会在任务之间共享同一个令牌桶；Web/Qt 目前为每个 URL 创建独立任务，因此各自计算限速。需要整批总带宽时，优先用 CLI `--rate-limit`。

## 作为库使用

```python
from segpull import DownloadConfig
from segpull_ui import DownloadService

service = DownloadService(DownloadConfig(threads=8), concurrency=3)
job = service.add_job("https://example.com/file.zip", dest="downloads")

# 从任意线程轮询
for snapshot in service.snapshot():
    print(snapshot["status"], snapshot["progress"])

service.shutdown()
```

`DownloadService` 每个任务创建一个 `segpull.Downloader`，因为 `DownloadManager` 目前不暴露每个文件的线程快照。文件级并发由 `concurrency` 控制，单文件内部仍由 `segpull` 的线程池并行下载。

## 项目结构

| 路径 | 职责 |
| --- | --- |
| `src/segpull_ui/service.py` | 任务队列、取消/重试、线程安全快照 |
| `src/segpull_ui/events.py` | SSE 事件总线 |
| `src/segpull_ui/web/app.py` | FastAPI 路由、SSE |
| `src/segpull_ui/web/static/` | 无构建步骤的前端 |
| `src/segpull_ui/qt/main_window.py` | PySide6 主窗口与添加对话框 |
| `tests/test_service.py` | 服务层、取消、重试、事件总线 |
| `tests/test_web.py` | FastAPI 接口与静态资源 |

## 开发

```powershell
python -m pip install -e ".[web,dev]"
python -m unittest discover -s tests -v
python -m compileall -q src tests
node --check src/segpull_ui/web/static/app.js
```

Web 测试使用 `fastapi.testclient` 和 `FakeDownloader`，不会访问公网。核心下载行为由 `segpull` 自己的 84 个测试覆盖；UI 当前 30 个测试。

## 限制

- Web 端是单进程队列；默认使用持久化存储，重启后未完成任务会恢复为排队状态（文件本身也可断点续传）。
- 不支持通过 Web API 传入自定义 `thread_rule` 可调用对象；固定/动态模式可用，复杂规则请直接用 Python API。
- 两个 URL 解析成同一文件名时会互相覆盖；请给它们指定不同的 `dest`。
- Qt 端未做移动端适配。

## 发布

`segpull-ui` 0.2.1 发布到 PyPI；GitHub tag `v0.2.1` 对应同一版本。

> 0.2.0 / 0.2.1 的 PyPI 上传在 Trusted Publisher 尚未配置时使用了 token 手动完成。后续用 tag 自动发布前，需要先为仓库 `13335637282/segpull-ui`、工作流 `release.yml` 在 PyPI 添加 Trusted Publisher，否则 release workflow 的 publish job 会报 `invalid-publisher`。

发布前检查：

1. `pyproject.toml`、`__init__.py` 版本一致。
2. Web 与 Qt 冒烟通过。
3. wheel 内包含 `web/static/*`、`py.typed`。
4. 不提交 token、`dist/`、`build/`、日志。

| 版本 | 渠道 | 说明 |
| --- | --- | --- |
| `0.2.1` | PyPI / GitHub Release | 限制 Python `<3.15`，避免 3.15 alpha 的依赖不兼容；当前版本 |
| `0.2.0` | PyPI / GitHub Release | 队列持久化、低速/代理/请求头、Web 安全头、搜索与失败重试、Qt 网络配置 |
| `0.1.0` | PyPI / GitHub Release | 首个 Web + Qt MVP |

## License

MIT
