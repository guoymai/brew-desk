# Brew Desk 仓库搜索与安装进度设计

日期：2026-12-12

## 目标与意图

在 Brew Desk 现有「已安装管理」之外增加仓库搜索和安装：用户在浏览器里搜索 Homebrew 仓库中的 formula/cask，点击安装到本机立即可用，并在浏览器里看到 brew 的实时输出进度。

这不是一次性脚本，而是对现有可交付 macOS app 的功能扩展；沿用现有 py2app 打包、localhost-only 服务和现有安全模型。

## 范围

- 新增「仓库搜索」视图（与「已安装」切换）。
- 搜索已配置 tap 中的 formulae / casks，区分类型。
- 点击安装执行 `brew install <name>` 或 `brew install --cask <token>`。
- 安装输出增量展示（下载、pour、编译等阶段），显示运行中 / 成功 / 失败。
- 安装成功后刷新已安装列表。

## 非目标 / 反目标

- 不做 GitHub 网页爬取；只用 Homebrew CLI。
- 不做「只下载不安装」模式；用户已明确要装到本机可用。
- 不做自动安装、批量安装、定时安装。
- 不做卸载 / 切换版本。
- 不做 SSE / WebSocket；使用 500ms 轮询（方案 B）。

## 约束与现有架构

- 后端：Python 标准库 `http.server.ThreadingHTTPServer`，`brew_desk/server.py`。
- 前端：`brew_desk/index.html` 单文件，token 从 HTML 占位符注入，升级请求带 `X-Brew-Desk-Token` 和 Origin/Host 校验。
- 安全模型：
  - 只监听 `127.0.0.1`。
  - 所有写操作（升级、安装）必须 same-origin + token。
  - 包名白名单：`^[A-Za-z0-9._@+-]+$`，拒绝前导 `-`，argv 用 `--` 分隔。
  - 所有 brew 调用设置 `HOMEBREW_NO_AUTO_UPDATE=1`、`HOMEBREW_NO_ENV_HINTS=1`。
  - 所有 brew 写操作共用一个串行锁，避免多个 brew 写进程并发。
- 已实现 API：`GET /api/packages`、`GET /api/token`、`POST /api/upgrade`。

## 方案选择

### 方案 A：一次性 POST，完成后返回全部日志

后端同步跑 `brew install`，前端只显示「安装中…」。改动最小，但安装耗时几十秒到几分钟，用户看不到下载进度，不满足核心需求。淘汰。

### 方案 B：后台任务 + 轮询日志（采用）

创建任务 ID，后台线程运行 brew，前端定时轮询增量日志。实现可控、兼容现有服务，任务输出保存在内存中，页面刷新后仍可取回。轮询间隔 500ms，用户感知不到明显延迟。

### 方案 C：SSE / WebSocket 流式推送

真流式，但标准库实现长连接和缓冲处理复杂，收益不足以覆盖本工具规模。不采用。

## 接口设计

### `GET /api/search?q=<query>`

- 校验 query 非空、长度 <= 100、仅允许安全字符（字母数字、点、横线、下划线、@、+）。
- 调用 `brew search --json <query>` 和 `brew search --cask --json <query>`。
- 返回：

```json
{
  "results": [
    {
      "name": "ripgrep",
      "kind": "formula",
      "installed": false
    },
    {
      "name": "visual-studio-code",
      "kind": "cask",
      "installed": true
    }
  ],
  "error": null
}
```

- `installed` 通过当前已安装包名集合计算（复用一次 `build_packages` 会重跑 brew，改为单独缓存轻量集合：调用 `brew list --json --versions` 一次即可；若失败则 `installed: false`）。
- 搜索失败返回 HTTP 200 + `error` 字段，不抛异常。

### `POST /api/install`

- 请求体：`{"name": "<name>", "kind": "formula"|"cask"}`。
- 必须 same-origin + token（与 `/api/upgrade` 一致）。
- 校验 name 安全、kind 合法。
- 创建任务并记录：

```json
{"task_id": "<uuid>", "status": "running"}
```

- 后台线程执行 `brew install [--cask] -- <name>`，共用 `upgrade_lock`（写操作锁）。
- 输出重定向：使用 `subprocess.Popen(stdout=PIPE, stderr=STDOUT, bufsize=1, text=True)`，逐行追加到任务的 `output` 列表，并打时间戳。
- 任务状态：`running` / `success` / `failed`，含 `returncode` 和完整 `output`。

### `GET /api/task/<id>`

- 返回任务当前状态与自 `since` 参数之后的新日志（默认 0）：

```json
{
  "status": "running",
  "output": "==> Downloading ...\n",
  "returncode": null,
  "done": false
}
```

- 任务不存在返回 404。
- 任务输出在内存中保留 1 小时，之后可被清理（简单定时扫描或惰性清理）。
- 为防止内存无界增长，每个任务输出上限 200 KB，超过后保留尾部。

## 前端界面

- 顶部加入视图切换：`[已安装] [仓库搜索]`。
- 已安装视图保持现有列表和升级功能。
- 仓库搜索视图：
  - 输入框（search），输入后 300ms debounce 自动搜索。
  - 类型过滤：全部 / Formulae / Casks。
  - 结果行：名称、类型徽章、已安装标记、安装按钮（已安装则禁用）。
  - 每个安装按钮带确认弹窗。
- 安装进度面板（固定在页面底部或搜索视图内）：
  - 显示命令、状态徽章（运行中/成功/失败）、实时滚动日志 `<pre>`。
  - 安装成功后自动刷新已安装列表（更新顶栏计数）。
  - 支持同时发起多个安装任务？不做：安装按钮全局禁用，直到当前任务结束（与串行锁一致）。

## 安全细节

- 复用 `CSRF_TOKEN`，前端所有 POST 带 `X-Brew-Desk-Token`。
- Origin 校验：存在且与 Host 不一致则 403。
- Host 校验：请求 Host 必须是 `127.0.0.1:<port>`（绑定地址已限制，防御 DNS rebinding）。
- 包名校验：`n` 非空、不以 `-` 开头、匹配白名单。
- 不把 brew 输出当 HTML 解析：全部用 `textContent` 追加。
- 搜索 query 不直接拼接 shell，作为 argv 参数传入；仍校验长度和字符。

## 测试

- 后端单测（unittest + mock）：
  - 搜索结果合并 formula/cask、标记已安装。
  - 搜索失败返回 error 字段。
  - 安装校验：非法 name / kind 不创建任务、不启动 brew。
  - 安装任务执行正确 argv，带 `--` 和 `--cask`。
  - 任务轮询增量输出、完成状态、404。
  - 写操作共用锁（安装与升级不能并发）。
  - token / Origin / Host 校验。
- 前端静态检查：无 `innerHTML`；安装请求带 token header。
- 冒烟测试：构建 app，启动后请求 `/api/search?q=gh`，确认返回 JSON；不实际安装。

## 构建与交付

- 修改 `brew_desk/server.py`、`brew_desk/index.html`、`tests/test_server.py`。
- 重新运行 py2app 构建，覆盖 `~/Applications/Brew Desk.app`。
- 记录最终测试与冒烟结果。

## 留待实现阶段的具体决定

- 搜索结果数量由 brew 自身限制；不做截断，除非发现过多（预计每个 query 返回十几到几十条）。
- 进度面板在已安装视图与搜索视图之间是否共享：默认共享，安装成功后无论当前在哪个视图都更新顶栏计数。
