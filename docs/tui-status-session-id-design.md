# TUI /status 浮层补 session id

状态：设计定稿；与「空输入框显示标题」合并为同一批 TUI 改动，排在
子代理面板实时输出任务之后。

## 1. 目标

全屏 TUI 里敲 `/status` 打开的「状态（esc 关闭）」浮层，补一行当前
**会话 id**。滚动模式的那份 `/status` 早已打印 `session=<id> …`；TUI
这份（`src/agent/ag_plan_pump.uya` 的 `/status` 分支）没有，两边要一致。

## 2. 口径

* 在浮层文本 `title` / `title_auto` 之后、`permission` 之前，加一行：
  `session     <g_sess.id>`（`g_sess.id` 是当前会话 id，跟 `/resume`
  能用的那个相同）；没有会话（空 id）时写 `(无会话)`，不要空着。
* 只读 `g_sess.id`，不新建字段、不改会话日志 schema、不改滚动模式
  既有 `session=` 行的文案。
* 不额外加 logging/events 等滚动模式专有信息，除非顺手共用同一个
  拼装函数（若共用，不能改变滚动模式现有逐字节输出）。

## 3. 边界 / 验收

* 改动文件限于 `src/agent/ag_plan_pump.uya` 与对应 TUI 自测
  （`tuis_exit_cmd` / `tuis_core` 等钉 `/status` 浮层正文的轮次）。
* 现有自测中按整块逐字节断言 `/status` 文本的地方要同步更新，不能靠
  放宽断言通过。
* `make build`、`make lint-size`、`make tui-selftest` 通过；自测断言
  浮层里出现 session id 行、空 id 回退文案。

## 4. 风险

* `g_sess.id` 在会话尚未打开时可能为空：必须回退文案，不能把 NUL 或
  空字节塞进浮层（已有「正文层不许出现 NUL」的不变量）。
* 浮层行数增加会影响滚动 / 翻页断言：先看 `tui_overlay_list` 的布局，
  再决定插在哪一行。
