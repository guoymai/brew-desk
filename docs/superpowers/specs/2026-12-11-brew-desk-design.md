# Brew Desk — macOS 本地 Brew 管理面板设计

日期：2026-12-11

## 目标与意图

做一个双击即可运行的 macOS 应用：启动后自动在后台跑一个本地 HTTP 服务，并打开系统默认浏览器显示一个 Web 管理端，用来查看和管理本机 Homebrew 安装的 formulae / casks（版本对比、过滤、升级）。

用户明确这不是一次性小工具，而是可交付的本机 `.app`。

## 非目标 / 反目标

- 不做跨机器通用分发（只在当前 Mac 可用即可）。
- 不做自动升级、定时升级、后台偷偷写系统状态。
- 不监听非 localhost 地址；不暴露到局域网。
- 不实现 brew 的全部功能，只覆盖「查看 + 单项升级 + 升级全部可升级项」。
- 不依赖第三方 Python 包在运行时存在（全部标准库）。

## 实测约束

- 本机 Homebrew 7.0.20 / macOS 27.3 / arm64。
- `brew list --json=v2` **不存在**；正确用法是 `brew list --json --versions`，输出 `{formulae: [...], casks: [...]}`。
- `brew outdated --json=v2` 可用，输出 `{formulae, casks}`，含 `installed_versions` / `current_version`。
- `brew info --json=v2 <name>` 可用，含描述、主页、版本等元数据。
- 本机 `python3` 是 pyenv 3.9.6；Homebrew Python 3.12 在 `/opt/homebrew/bin/python3.12`，可安装 py2app。

## 采用方案

**桌面壳 + 内嵌 Web 应用，用 py2app 打包成单个 `.app`。**

- 后端：`server.py`，Python 标准库 `http.server.ThreadingHTTPServer`，绑定 `127.0.0.1:0`（随机端口）。
- 前端：`index.html` 单文件（HTML/CSS/JS），由后端作为静态文件提供。
- 桌面入口：`app.py`，无 Dock 图标、菜单栏一个图标（退出菜单），启动后拉起后端线程并调用 `open` 打开浏览器。
- 打包：用 Homebrew Python 3.12 + py2app 构建，产出 `dist/Brew Desk.app`，随后复制到用户指定目录。

## 数据模型

后端合并三个 brew JSON 命令：

1. `brew list --json --versions`：得到已装包名 + 已装版本。
2. `brew outdated --json=v2`：得到哪些包可升级及最新稳定版本。
3. `brew info --json=v2 <name...>`：批量取每个包的描述、主页等；按 20 个一批调用以控制命令行长度；失败不致命（描述留空）。

合并后每条记录：

```
{
  name, kind: "formula"|"cask",
  installed: "1.2.3", latest: "1.2.4" | null,
  outdated: bool, pinned: bool,
  desc, homepage
}
```

## API

- `GET /api/packages` → `{ packages: [...], generated_at, brew_version }`
- `POST /api/upgrade` → body `{"names": ["gh", ...], "kind": "formula"|"cask"}`
  - 后端按 kind 分别执行 `brew upgrade <names...>` / `brew upgrade --cask <names...>`。
  - 返回 `{ ok, output, returncode }`；输出做尾部截断（比如 20KB）避免撑爆浏览器。

## 前端

- 顶栏：标题、已装数 / 可升级数、刷新按钮、升级全部按钮。
- 工具栏：类型过滤（全部 / Formulae / Casks）、文本搜索框、只显示可升级复选框。
- 列表：每行显示名称、类型徽章、已装版本 → 最新版本（可升级时高亮）、描述、主页链接、升级按钮（仅可升级项可点）。
- 升级操作：按钮点击后禁用并显示进度，调用 API 后刷新数据；用 toast/内联区域显示命令输出。
- 样式：原生 CSS，深色友好，简洁紧凑；不引外部资源。

## 健壮性

- brew 命令设置超时（列表类 60s，升级 600s），捕获 stderr。
- 并发升级请求用锁串行化，避免同时跑多个 brew 写操作。
- 浏览器打开失败不致命，服务继续运行并在终端/日志提示地址。
- 菜单栏提供「打开管理端」「刷新数据（重新打开）」「退出」。

## 构建与交付

- 在临时构建目录生成 `setup.py`，用 `/opt/homebrew/bin/python3.12 -m pip install py2app` 后构建。
- 产物放在当前 session 文件夹的 `dist/Brew Desk.app`。
- 构建后做一次冒烟测试：启动 app，确认 HTTP 200、页面加载、API 返回合理数据；升级操作只验证 API 路径而不实际执行升级。
- 把生成的 app 复制到用户指定的本机路径（默认 `~/Applications` 若存在，否则 `~`）。

## 留待实现阶段的具体决定

- 菜单栏用 `rumps`（第三方）会简化代码，但会增加打包复杂度；优先用纯 `PyObjC`（py2app 通常自带）或最简单的「无菜单栏、只留后台进程 + 浏览器」方案，按构建难度选择。
- 升级全部时的二次确认在前端用简单确认弹窗实现。
