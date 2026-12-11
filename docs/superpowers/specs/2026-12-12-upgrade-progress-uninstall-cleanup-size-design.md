# Brew Desk：升级进度、卸载、清理、安装体积设计

日期：2026-12-12

## 目标与意图

在现有 Brew Desk 管理端上补齐四个用户最直接关心、也最容易被误操作的功能：升级时看得到实时进度；安全地卸载已安装包；安全地清理 Homebrew 垃圾并展示清理预览；在列表中看到每个已安装包占用多少磁盘空间。实现方式以“最健壮、用户最容易理解”为原则：所有破坏性动作先预览/确认，所有写操作都要有可见的进度和结果，所有危险参数都按白名单约束。

## 范围

1. 升级进度：把现有升级从“一次性 POST 后返回”升级为后台任务 + 轮询日志，复用安装任务系统。
2. 卸载：对已安装包列表中的 formula/cask 支持卸载；cask 明确区分“普通卸载”和“深度卸载（--zap）”；默认普通卸载，并在确认弹窗说明差异。
3. 清理垃圾：提供“清理 Homebrew 垃圾”按钮；先执行 `brew cleanup -n` 展示将删除内容与预计释放空间，用户确认后执行 `brew cleanup`，并把输出实时/完整显示。
4. 安装体积：在已安装包列表里显示磁盘占用 MB。formula 统计 `Cellar/<name>/<version>`，cask 统计 `Caskroom/<token>/<version>`，按当前显示版本计算。

## 非目标 / 反目标

- 不做自动清理、定时清理、卸载后自动清理。
- 不直接 `rm -rf` 任何路径；清理统一走 `brew cleanup`。
- 不把 `du` 结果当成下载包大小；UI 明确标注“占用空间（近似）”。
- 不支持批量卸载；每次只卸载一个，避免误操作范围过大。
- 不做应用级回收站/回滚；卸载前明确提示不可撤销。

## 现有架构约束

- 后端 Python 标准库 HTTP server；前端单文件 HTML。
- 所有 POST 需要 CSRF token、same-origin 检查。
- 所有 brew 写操作共用 `upgrade_lock` 串行执行；`HOMEBREW_NO_AUTO_UPDATE=1`。
- 安装已有后台任务模型：`start_install`、`get_task`、`_tasks`、`/api/install`、`/api/task/<id>`。
- 升级当前仍是同步 `POST /api/upgrade`，要迁移到任务模型。
- 前端列表用 textContent 渲染，不允许 innerHTML。

## 方案选择

### 升级进度

采用与安装一致的任务模型：`POST /api/upgrade` 创建任务，后台执行 `brew upgrade --formula/--cask -- <names...>`，前端轮询 `/api/task/<id>` 追加日志。这样安装、升级、卸载、清理四种写操作可以共享同一套进度 UI 和安全约束。现有“升级全部”按 formula/cask 分两次任务，按任务队列串行执行。

### 卸载

新增 `POST /api/uninstall` 创建后台任务，执行：
- `brew uninstall --formula -- <name>`
- `brew uninstall --cask -- <name>`
- cask 深度卸载：`brew uninstall --cask --zap -- <name>`

用户确认文案必须说明：普通卸载删除应用本体；深度卸载还会删除关联配置和数据，范围更大且不可撤销。

### 清理垃圾

新增：
- `GET /api/cleanup/preview` → `brew cleanup -n` 的 `would_remove` 行和释放空间估算。
- `POST /api/cleanup` → 创建后台任务，执行 `brew cleanup`。

预览必须展示“将删除的项目数量、预计释放空间、前若干条路径”，并明确不会自动执行；确认后才开始清理。预计释放空间通过解析 `brew cleanup -n` 行尾的 `123.4MB` / `1.2GB` / `8.3KB` / `0B` 得出，解析失败则显示“未知”。

### 安装体积

在 `build_packages()` 里为每个包增加 `size_mb` 字段，取当前显示版本对应的安装目录：
- formula: `/opt/homebrew/Cellar/<name>/<installed_version>`（若 linked/optlinked 版本为空则取存在的最高版本目录）
- cask: `/opt/homebrew/Caskroom/<token>/<installed_version>`

统计方式：Python 递归遍历目录 `os.walk` + `os.stat().st_blocks * 512` 累加实际磁盘占用，转换为 MB（1 MB = 1024 * 1024 bytes），四舍五入到 1 位小数。若目录不存在返回 `null`。为避免每次刷新都重新统计大量文件，做进程内 5 分钟缓存（key 为目录路径 + mtime 粗略值）。

## API 变更

- 修改 `POST /api/upgrade`：返回 `{"task_id", "status"}`；后续通过 `/api/task/<id>` 查询。
- 新增 `POST /api/uninstall` → 任务，body `{name, kind, zap?}`。
- 新增 `GET /api/cleanup/preview` → `{lines, item_count, estimated_mb, error}`。
- 新增 `POST /api/cleanup` → 任务。
- `build_packages()` 每个 package 新增 `size_mb: float | null`。

所有写操作仍要求 token + same-origin；所有包名沿用白名单校验；任务输出共用 200KB 上限。

## UI 变化

已安装列表每行新增：
- `占用 xxx MB` 列
- `卸载` 按钮
- cask 的卸载确认提供“深度卸载”选项（用浏览器 `confirm` 二次确认，文案明确说明）

顶部新增：
- `🧹 清理垃圾` 按钮。点击后先弹窗展示清理预览摘要（条数、预计释放空间），确认后执行并在共享进度面板显示输出，完成后提示结果。

进度面板改为通用组件：
- 标题显示操作类型（升级 / 安装 / 卸载 / 清理）
- 状态：运行中 / 成功 / 失败
- 实时日志滚动
- 完成后自动刷新已安装列表

## 测试

- 后端单测：
  - 升级返回 task_id，argv 为 `brew upgrade --formula/--cask -- <names>`。
  - 卸载校验 name/kind/zap，argv 正确，cask zap 带 `--zap`。
  - cleanup preview 解析释放空间、错误返回 error。
  - cleanup 创建任务执行 `brew cleanup`。
  - package 包含 size_mb。
  - 所有写操作 token/origin 校验。
  - 任务轮询增量输出（复用已有测试）。
- 前端静态断言：无 innerHTML；包含 `/api/uninstall`、`/api/cleanup`、卸载确认文案、size_mb 渲染。
- 冒烟测试：构建 app 后启动，验证 `/`、`/api/packages` 带 size_mb、`/api/cleanup/preview` 返回 JSON；不执行实际卸载/清理。

## 交付

修改 `brew_desk/server.py`、`brew_desk/index.html`、`tests/test_server.py`；重新 py2app 构建并覆盖 `~/Applications/Brew Desk.app`；记录测试结果。

## 留待 builder 的具体决定

- 升级“全部”目前分 formula/cask 两次任务；保持这一方式，避免混合 kind 的命令歧义。
- cask 深度卸载使用第二次 confirm，而不是自定义模态框，以保持单文件 HTML 简单。
- `size_mb` 的缓存简化为按目录路径缓存 5 分钟，不记录 mtime。
