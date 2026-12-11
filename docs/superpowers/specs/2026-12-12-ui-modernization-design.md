# Brew Desk UI 现代化设计

日期：2026-12-12

## 目标

替换浏览器原生 `confirm`/`alert`，把 shell 输出做成终端风格进度面板，并把整体视觉从工具表格升级为大胆、现代、深色优先的控制台界面。

## 范围与约束

- 只改 `brew_desk/index.html`（单文件）；后端 API 不变。
- 不使用外部字体/CDN/JS；全部原生 HTML/CSS/JS。
- 继续保持 brew 输出只走 textContent，不解析为 HTML。
- 保留现有所有功能：已安装列表、仓库搜索、安装、升级、卸载、清理、体积、任务进度。

## 方案（采用）

### 1. 自定义 Modal 系统

- 一个 Promise 式 `showModal({ title, body, tone, confirmText, cancelText, extra })`。
- `tone`: `info` / `warning` / `danger`，决定强调色与图标。
- 结构：遮罩 `backdrop-filter: blur(8px)`，面板圆角 18px、渐变描边、scale+opacity 入场动画。
- 交互：Esc 取消；点击遮罩取消；确定/取消按钮；键盘焦点落在主按钮。
- 替换点：
  - 单项升级 / 升级全部 → info/warning modal
  - 安装 → info modal
  - 卸载 formula → danger modal
  - 卸载 cask → **一个** danger modal，内含“同时深度卸载（--zap）”勾选项及说明，取消即普通卸载
  - 清理垃圾 → warning modal，展示预览统计和前几条路径的可滚动区域
  - 请求失败提示 → error modal（替代 alert）

### 2. 终端风格日志面板

- 深色终端容器（浅色模式下也保持深色），顶部工具栏：标题、状态芯片、命令、耗时、复制按钮、清空按钮。
- 日志区等宽字体；`==>` 开头的阶段行高亮为强调色；错误行（含 `Error:`/`error:`）标红。
- 自动滚动到底部；轮询增量追加仍用 textContent。
- 成功后状态芯片绿色，失败红色，运行中蓝色脉冲点。

### 3. 整体视觉

- 深色优先：深蓝黑背景、半透明 card、柔和渐变高光、细边框。
- 顶部 hero：大标题 + 统计卡片（已装 / 可升级 / 占用空间合计）。
- 列表改为卡片行：更强层级、状态 chip、悬停抬升、按钮分组。
- 过滤/搜索控件 pill 化，视图切换用分段控件。
- 强调色渐变（蓝→紫），危险色珊瑚红，成功色青绿，警告色琥珀。
- 浅色模式单独定义一套变量，不是简单反转。
- 响应式：<800px 时列表列折叠为两行。

## 非目标

- 不做主题切换按钮（跟随系统 `prefers-color-scheme`）。
- 不改后端与 API。
- 不引入图表；没有数据可视化需求。

## 测试与验证

- 静态断言：HTML 不含原生 `confirm(` / `alert(` 调用；包含 modal 结构、终端面板 class。
- 现有 21 个后端测试必须继续通过。
- 构建 app 后冒烟：页面 200；`/api/packages` 正常。
- 用浏览器截图/检查确认视觉与弹窗（如工具可用）。

## 交付

修改 `brew_desk/index.html`，重新 py2app 构建并覆盖 `~/Applications/Brew Desk.app`。
