# Brew Desk Swift 原生重写设计

日期：2026-12-12

## 目标

把 Brew Desk 从 py2app + Python 后端重写为 Swift 原生 macOS app，保留现有 Web UI 和全部功能，同时把安装包从 32 MB 降到几 MB 级。

## 范围

- Swift 原生可执行 app：启动本地 HTTP server、提供现有 `index.html`、调用 brew 命令。
- 保留现有所有 API 路径和行为：
  - GET: `/`, `/api/token`, `/api/packages`, `/api/search`, `/api/task/<id>`, `/api/package-detail`, `/api/autoremove/preview`, `/api/doctor`, `/api/config`, `/api/services`, `/api/cleanup/preview`
  - POST: `/api/upgrade`, `/api/install`, `/api/uninstall`, `/api/cleanup`, `/api/update`, `/api/pin`, `/api/autoremove`, `/api/service`, `/api/reinstall`
- 保留 HTML/CSS/JS 单文件 UI，仅替换 `__CSRF_TOKEN__` 占位符。
- 保留 token + Origin/Host 检查、包名白名单、写操作串行、UTF-8 容错输出、任务轮询。
- 生成 `.app`，清理旧 py2app 包。

## 架构

- Swift 6.4 / Foundation / Network.framework 或 POSIX socket HTTP server。
- 用 `DispatchQueue` 串行执行 brew 写操作，等价于 Python 的 `upgrade_lock`。
- 任务管理器：线程安全的 task dictionary，包含 status/output/returncode/done/createdAt/lock。
- brew 调用：`Process` + `Pipe`，统一 env：`HOMEBREW_NO_AUTO_UPDATE=1`, `HOMEBREW_NO_ENV_HINTS=1`。
- 输出解码：`String(data:encoding:.utf8) ?? String(decoding:data,as:UTF8.self)`，损坏字节替换，不再出现 ASCII 解码错误。
- HTTP server：绑定 `127.0.0.1:0`，随机端口，启动后用 `NSWorkspace.open(URL)` 打开浏览器。
- app 生命周期：CLI 可执行包装成 `.app`，保持运行；SIGTERM/退出时关闭 server。

## HTTP 与 JSON

- 使用 Foundation `JSONSerialization` 解析请求和生成响应。
- 解析 `brew list --json --versions` / `outdated --json=v2` / `info --json=v2`。
- 对 JSON 字段缺失容错，所有字段有默认值。
- 静态文件 `index.html` 放入 app bundle `Contents/Resources/`。
- Content-Type:
  - HTML: `text/html; charset=utf-8`
  - API: `application/json; charset=utf-8`

## 安全

- 每次启动生成随机 token：用 `UUID().uuidString` + 随机字节。
- Origin 检查：有 Origin 时必须等于 `http://<Host>`。
- POST 所有 `/api/*` 写端点必须带 `X-Brew-Desk-Token`。
- 名称校验：`^[A-Za-z0-9._@+-]+$`，非空，不以 `-` 开头。
- 所有 brew argv 用数组并加 `--` 分隔，禁止 shell。
- 请求体限制 64 KB。

## 命令映射

保留现有 Python 实现中的所有命令：
- 只读：list/outdated/info/search/leaves/deps/uses/log/services/doctor/config/autoremove --dry-run/cleanup -n/package-detail
- 写任务：install/upgrade/uninstall/cleanup/update/pin/unpin/autoremove/service/reinstall

## 打包

- `swiftc -O -swift-version 6 -o BrewDesk main.swift ...`
- 手工构造 `.app`：
  - `Contents/MacOS/BrewDesk`
  - `Contents/Resources/index.html`
  - `Contents/Info.plist`
- 预期体积：2–8 MB。

## 验证

- Swift 构建成功。
- 启动 app，验证：
  - 页面 200
  - `/api/packages` 结构含 `leaf`、`size_mb`
  - `/api/token` 存在
  - `/api/services`, `/api/doctor`, `/api/config`, `/api/cleanup/preview` 正常
  - 未授权 POST 返回 403
- 不执行真实写命令。
- 删除旧 64 MB app，安装新 app 到 `~/Applications/Brew Desk.app`。
- 计算新体积。

## 迁移策略

- Swift 版 API 与 UI 完全兼容，用同一份 `index.html`。
- Python 源码保留在 scratch workspace 作为参考/回退；安装目录只保留 Swift app。
- 若 Swift 版验证失败，恢复 Python 构建（但会有嵌套 Contents 风险，需整体替换而非复制子目录）。

## 风险

- Swift Foundation/network 实现 HTTP 的边界细节需测试。
- `brew info --json=v2` 批量解析与 cask 元数据兼容需逐项核对。
- 系统权限/签名：本地运行无需签名；Gatekeeper 可能提示，用户本机构建通常可打开。
