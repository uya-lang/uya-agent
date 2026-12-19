# /tty 标签（tty-N）莫名消失诊断与修复设计

## 症状（用户现场）
- 用户在 TUI 里用 `/tty` 创建的用户终端标签 `tty-N` 会莫名消失 / 被关闭。
- 用户没有主动 `/tab close tty-N`、没有点标签条 `×`、也没有在 shell 里 `exit`。
- 用户选择根因检查前先修这条；发版 v1.2.0 排在其后。

## 调查范围（现状）
- `src/agent/ag_user.uya`：`atabs_user_open` / `atabs_user_child` /
  `atabs_user_parent` / `atabs_user_drain` / `atabs_user_close` /
  `atabs_user_kill`（USER 的建、读、收尸、收口全在这里）。
- `src/agent/ag_tabs.uya` 与 `ag_tabs_pty.uya`：`atabs_remove` /
  `atabs_free_slot` / `atabs_clear_all` / `atabs_auto_close` /
  `atabs_close_done` / `atabs_close_id` / `atabs_sync_table` /
  `atabs_reconcile` / `atabs_tick` / `atabs_drain_pty`。
- `src/term/tui/tabs.uya`：`tabsbar_sync_*`、`tabsbar_close_hit`、
  `tabsbar_draw_*`、窗口滚动与命中热区。
- 输入 / 信号侧：`term/tui/panein.uya`、`pane_flush`、
  `atabs_panes_resize`、`term/pty.uya` 的 `FD_CLOEXEC` 与从设备/控制终端、
  `session/sigx.uya` 的信号复位。
- 会话切换：`agent_tui_session_switched` 会 `atabs_clear_all()`。

## 不变量（修复必须保住）
- 真 shell 退出（EOF / 收尸）、`/tab close tty-N`、点 `×`、Ctrl+B x
  仍按原语义杀进程组、收尸、删标签。
- shell 还活着时，暂时的 EOF / EIO / POLLHUP、重绘、标签条滚动窗口、
  resize、输入转发都不得删掉 USER 标签。
- 关标签 = 杀用户进程组；AGENT 标签关视图 ≠ 杀 worker。
- 单文件 ≤2000 行、函数 ≤100 行、新增行 ≤80 码点；函数前置注释与
  文件头四行齐（`make doc-cover`）；不做制表符。

## 验收
- 新自测回归：复现根因，并断言 shell 活着时 `tty-N` 不会消失；
  既有「shell 退出 / 显式关闭 ⇒ 自动关标签」仍成立。
- `make build`、`make lint-size`、`make selftest-fast`（含
  `tuis_ptytab` / `tuis_tabs` / `tuis_panein`）通过。
- 修复由固定的那一位验收工人验证并在通过后合并；生产者树保持未提交。

## 风险
- 如果根因只在真 PTY 时序下出现，纯内存夹具可能漏；优先用真 PTY 驱动。
- 不能为了保标签而把真实 shell 退出后的自动收口关掉。
- 改动会落在 `main` 前，发版门禁（含 `make shot` 一致性）在其后重跑。

## 根因确认与修复（sub-11，固定验收工人已验收合并 22a2104）
- 根因：TUI 子代理 fork 后走 `deleg_tui_inherit_reset`，它继承了父进程的
  `g_atabs`；USER 标签的 `pane.pid` 正是父还活着的 `/tty` shell pid。
  原来直接调 `atabs_clear_all()` → `atabs_free_slot` → USER 分支
  `atabs_user_kill` → `atabs_user_kill_pid` 跨 fork 对父 shell 的 pid/
  进程组发 `SIGKILL`；父下一拍 `atabs_user_drain` 收尸（`pid=0`、
  `eof=true`）→ `atabs_remove` 删掉 `tty-N`。
- 修复：`ag_user.uya` 新增 `atabs_user_inherit_detach()`，在子进程清标签
  表前把继承 USER pane 的 `pid` 清零；`deleg_tui_inherit_reset` 先调它。
  子进程仍 `pane_free` 释放自己那份 fd/内存副本，但不再发任何信号。
- 回归：`src/selftest/tuis_user.uya:tuis_user_inherit_reset_case` 用真
  `/bin/sh` 开 `tty-1`，再 fork 真子进程执行产品同一个
  `deleg_tui_inherit_reset`；修前 FAIL「父的 tty-N 凭空消失」，修后 ok。
- 既有语义保留：真 shell 退出/EOF 自动收口、显式关标签/点 `×` 杀进程组
  与 Ctrl+B x 均不变。
