# segpull UI

[`segpull`](https://pypi.org/project/segpull/) 的 Web 与 Qt 图形界面。下载、探测、分片、断点续传、限速、校验全部复用 `segpull` 核心；本仓库只负责任务队列、进度呈现和交互。

> 状态：`0.1.0`，已发布到 [PyPI](https://pypi.org/project/segpull-ui/)。Web MVP 与 Qt MVP 已可用。原生 C++ 后端由 `segpull` 提供；不可用时自动回退到纯 Python。

## 功能

- 多 URL 批量入队，逐文件并发下载
- 每个任务独立设置线程数、线程模式、分片大小、限速、重试、超时和 SHA-256
- 可选择是否校验 HTTPS/SSL 证书；关闭后支持自签名或过期证书（仅建议可信内网）
- 实时进度：百分比、速度、剩余时间、线程条、重试次数
- 取消、重试、移除任务；失败信息直接显示在卡片上
- Web 端使用 SSE 推送，刷新页面不丢任务状态
- Qt 端使用 PySide6，支持同样的任务操作和打开保存目录
- 自动显示当前下载后端（C++ 原生 / Python 回退）

## 安装

要求 Python 3.11+。`segpull` 会作为依赖自动安装。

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

## 使用

1. 在左侧粘贴一个或多个 URL（每行一个）。
2. 可选填写保存目录、线程数、限速、分片大小、期望哈希。
3. 点击「开始下载」；任务会立即出现在右侧队列，并通过 SSE 实时更新。
4. 运行中的任务可取消；结束的任务可重试或移除。

保存目录留空时，文件保存在启动进程的当前目录。分片文件和 `.segpull-state.json` 由核心按 `{filename}.part-N` 规则管理；成功后默认清理，失败时保留以便续传。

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
| `DELETE` | `/api/jobs/{id}` | 移除已结束任务 |
| `GET` | `/api/events` | SSE 事件流 |

创建任务示例：

```json
{
  "url": "https://example.com/big.iso",
  "dest": "D:\\Downloads",
  "threads": 8,
  "thread_mode": "fixed",
  "rate_limit": "2M",
  "chunk_size": "4M",
  "expected_hash": "0123...",
  "max_retries": 5,
  "timeout_ms": 3000,
  "verify_tls": true
}
```

SSE 事件类型：`snapshot`、`job.created`、`job.updated`、`job.progress`、`job.threads`、`job.removed`。

`verify_tls` 默认为 `true`；设为 `false` 后忽略 HTTPS 证书校验，适用于自签名证书或测试环境，不建议在不可信网络使用。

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

Web 测试使用 `fastapi.testclient` 和 `FakeDownloader`，不会访问公网。核心下载行为由 `segpull` 自己的 61 个测试覆盖。

## 限制

- Web 端目前是单进程内存队列；重启后任务列表不保留（文件本身可断点续传）。
- 不支持通过 Web API 传入自定义 `thread_rule` 可调用对象；固定/动态模式可用，复杂规则请直接用 Python API。
- 两个 URL 解析成同一文件名时会互相覆盖；请给它们指定不同的 `dest`。
- Qt 端未做移动端适配。

## 发布

`segpull-ui` 0.1.0 已发布到 PyPI；GitHub tag `v0.1.0` 对应同一版本。发布前检查：

1. `pyproject.toml`、`__init__.py` 版本一致。
2. Web 与 Qt 冒烟通过。
3. wheel 内包含 `web/static/*`、`py.typed`。
4. 不提交 token、`dist/`、`build/`、日志。

## License

MIT
