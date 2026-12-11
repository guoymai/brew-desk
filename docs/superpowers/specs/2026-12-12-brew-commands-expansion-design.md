# Brew Desk：Homebrew 常用命令扩展设计

日期：2026-12-12

## 目标与意图

把 Homebrew 里对桌面管理面板真正有价值的命令，按用户心智放到合适的位置，而不是把所有命令平铺成按钮。目标是让 Brew Desk 从「升级/卸载管理器」变成更完整的本机 Homebrew 控制台：能更新索引、识别顶层包、查看依赖、锁定版本、自动清理无用依赖、诊断环境、管理服务。

## 已实现能力

- 查看已安装 formulae/casks：list/outdated/info
- 仓库搜索：search
- 安装：install
- 升级：upgrade
- 卸载：uninstall（cask 支持 zap）
- 清理垃圾：cleanup（带 dry-run 预览）
- 占用空间：size_mb
- 后台任务与浮动任务窗口

## 本轮纳入的功能与位置

### 1. 顶栏「更新索引」按钮

对应命令：`brew update`

- 放在顶部工具栏，靠近「刷新」。
- 单独按钮，文案「更新索引」。
- 点击后弹确认说明：更新 Homebrew 自身和 tap 元数据，不一定升级已安装包。
- 进入共享任务系统，浮动任务窗口显示实时输出。
- 完成后自动刷新已安装列表。
- 不把「刷新」默认改成自动 update，避免每次打开页面都写 Homebrew 元数据。

### 2. 已安装列表的「锁定 / 解锁」按钮

对应命令：`brew pin` / `brew unpin`

- 只适用于 formula；cask 不显示。
- 每行已有 pinned 状态 badge；增加「锁定」或「解锁」按钮。
- 锁定用于防止该 formula 被 `brew upgrade` 升级。
- 操作进入共享任务系统，显示实时输出，完成后刷新。
- 二次确认文案说明：锁定后该包不会被升级，直到解锁。

### 3. 已安装列表的「顶层安装」过滤

对应命令：`brew leaves`

- 放在已安装视图的过滤区，作为第三类过滤：
  - 全部
  - Formulae
  - Casks
  - 顶层安装（leaves）
- 后端在 `/api/packages` 中为每个 formula 增加 `leaf: bool` 字段：
  - 调 `brew leaves --installed-on-request`，得到用户主动安装且不是其他包依赖的 formula 名集合。
  - 命令失败时全部 `leaf=false`，不报错。
- 前端过滤时按 `leaf === true` 显示 formula；cask 不参与 leaf 过滤。
- 这是一个只读、低成本、高价值的过滤项。

### 4. 每行「详情」抽屉：依赖 / 被依赖 / 日志

对应命令：

- `brew deps --installed --direct --formula <name>`
- `brew uses --installed --formula <name>`
- `brew log --oneline -n 8 --formula <name>`

位置：

- 每个已安装包行增加「详情」按钮（图标按钮或文字按钮）。
- 点击后右侧滑出抽屉，显示：
  - 基本信息：名称、类型、安装版本、最新版本、占用空间、主页、是否锁定、是否顶层安装。
  - Dependencies：当前直接依赖。
  - Dependents：哪些已安装包依赖它。
  - Recent log：最近 8 条提交/更新记录。
  - 危险操作区：卸载 / 深度卸载（cask）。
- 依赖和日志都是只读 API，按需加载，不进入任务窗口。
- 如果命令返回空，显示「无」。

### 5. 「自动清理无用依赖」按钮

对应命令：`brew autoremove`

- 放在「🧹 清理垃圾」旁边或清理区的二级入口，文案「自动清理依赖」。
- 点击后先执行 `brew autoremove --dry-run`，弹窗展示将卸载的 formula 列表。
- 用户确认后执行 `brew autoremove`，进入共享任务系统。
- 与 `brew cleanup` 区分：
  - cleanup：删旧版本、缓存、下载文件。
  - autoremove：卸载不再需要的依赖包。
- 必须在 UI 中明确说明差异。

### 6. 「诊断」视图

对应命令：`brew doctor`、`brew config`

- 顶部视图切换增加第三个选项：「诊断」。
- 诊断页两张卡：
  - Homebrew 健康检查：执行 `brew doctor`，显示完整输出；退出码非 0 时标黄/红。
  - 环境配置：执行 `brew config`，显示完整输出。
- 都为只读命令，用请求触发，不进任务窗口。
- 提供「重新检查」按钮。
- 输出以纯文本展示，支持复制。

### 7. 「服务」视图

对应命令：`brew services list --json`、`brew services start/stop/restart <name>`

- 顶部视图切换增加第四个选项：「服务」。
- 服务页显示已注册服务列表：name / status / user / file。
- 每行提供启动、停止、重启按钮。
- 状态改变属于写操作，进入共享任务系统。
- 机器当前 `brew services list --json` 返回 `[]`，所以 UI 需要展示空状态提示：「当前没有 brew services」。
- 命令参数需严格白名单；服务名来自 JSON 输出，但使用前仍需验证。

### 8. 可选项：重装按钮

对应命令：`brew reinstall`

- 放在详情抽屉中，文案「重装」。
- 与升级不同：重装会卸载再安装同版本/当前版本，代价更高。
- 进入任务系统，二次确认后执行。
- 本轮纳入，因为它常用、实现与 install 类似，风险可控。

## 不纳入本轮

- `brew update-reset`、`brew migrate`：破坏性或极少用。
- `brew tap/untap`：管理 tap 源，容易影响安装来源，后续单独做。
- `brew bundle`：Brewfile 导入导出，属于工作流功能，后续单独做。
- `brew link/unlink`：不是可靠的版本切换机制，避免误导。
- `brew fetch`：用户已明确更关注安装到本机可用，不做纯下载。
- 所有 developer 命令、analytics、trust/untrust、mcp-server 等。

## API 设计

新增只读：

- `GET /api/leaf-names` → `{"names": [...]}`（或直接扩展 `/api/packages` 的 `leaf` 字段；推荐后者，减少请求）
- `GET /api/package-detail?name=<name>&kind=formula` → `{deps, dependents, log, error}`
- `GET /api/autoremove/preview` → `{lines, item_count, error}`
- `GET /api/doctor` → `{output, returncode, error}`
- `GET /api/config` → `{output, error}`
- `GET /api/services` → `{services: [{name,status,user,file}], error}`

新增写任务：

- `POST /api/update` → task
- `POST /api/pin` → task，body `{name, kind, pinned: bool}`，内部执行 pin/unpin
- `POST /api/autoremove` → task
- `POST /api/service` → task，body `{name, action: "start"|"stop"|"restart"}`
- `POST /api/reinstall` → task，body `{name, kind}`

所有写任务复用 token + Origin 校验 + 串行锁 + 浮动任务窗口。

## UI 结构

顶部视图切换变为：

`[已安装] [仓库搜索] [服务] [诊断]`

顶栏按钮：

`[刷新] [更新索引] [🧹 清理垃圾] [自动清理依赖] [升级全部]`

已安装过滤区：

`[全部] [Formulae] [Casks] [顶层安装] [搜索] [只看可升级]`

列表每行：

`名称 | 类型 | 版本 | 占用 | 描述 | [详情] [升级] [锁定/解锁] [卸载]`

详情抽屉：

右侧滑出，宽度 min(520px, 100vw)，含基本信息 / 依赖 / 被依赖 / 日志 / 危险操作。

## 安全与健壮性

- 所有命令用 argv 数组，禁止 shell。
- 所有包名/服务名验证：`^[A-Za-z0-9._@+-]+$`，非空，不以 `-` 开头。
- 写操作 full same-origin + token。
- doctor 返回非 0 不是错误，只是有警告；UI 显示为黄色状态。
- 命令输出全部 `textContent`。
- 截图/浏览器验证如果可用则做；否则至少静态断言和 API 冒烟。

## 测试

- 后端单测：
  - `/api/update`、`/api/pin`、`/api/autoremove`、`/api/service`、`/api/reinstall` 路由与校验。
  - autoremove preview 解析。
  - services JSON 解析。
  - package-detail 对三个命令的 argv。
  - leaf 字段合入 packages。
  - 所有写操作 token/origin 校验。
  - UTF-8 解码保持。
- 前端静态断言：
  - 视图切换包含服务/诊断。
  - 无原生 confirm/alert/innerHTML。
  - 详情抽屉、pin、autoremove、services 相关标识存在。
- 冒烟：只读端点验证 JSON；不执行写命令。

## 交付

- 修改 `brew_desk/server.py`、`brew_desk/index.html`、`tests/test_server.py`。
- py2app 重建，覆盖 `~/Applications/Brew Desk.app`。
- 记录测试结果与已知限制（当前机器 services 为空）。
