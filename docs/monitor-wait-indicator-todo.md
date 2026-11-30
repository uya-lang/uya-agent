# 监工等待指示 + 后台 job 唤醒 — 任务清单

设计见 [monitor-wait-indicator-design.md](monitor-wait-indicator-design.md)。

## A. TUI 监工等待指示

- [x] A1 `term/tui/status.uya`：`tui_wait_begin / end / active / elapsed_ms /
      text`；`tui_status_rows()` 的 IDLE 分支把 wait 忙算 1 行。
- [x] A2 `term/tui/screen.uya`：IDLE 状态行画
      `监工等待中 · 已等 <dur> · <正文> · 完成事件会自动唤醒`；后台忙优先；
      运行中主状态优先。
- [x] A3 `term/tui/hook.uya`：`spin_active` 含 `tui_wait_active()`。
- [x] A4 `agent/ag_bg_notes.uya`：`bg_notes_wait_text_counts`（纯函数）+
      `bg_notes_wait_text`（扫表统计 RUNNING worker / job）。
- [x] A5 `agent/ag_plan_pump.uya`：`agent_monitor_wait_sync()`（monitor +
      IDLE + `bg_notes_watch()`），TUI 主循环每圈调一次；空闲超时 80 ms。
- [x] A6 `selftest/tuis_mem_menu.uya`：`tmm_monitor_wait_indicator` 回归
      （0 行 → 1 行 → 回 0 行、屏上文案、运行中主状态优先、agent 侧真值表、
      计数文本真值表）。

验收：`make build` / `make tui-selftest` / `make lint-size` 全绿。
提交：`12341ac`（`feat(tui): monitor 静默等待完成事件时显示「监工等待中」
状态行（P108）`）。`tui-selftest` 输出
`selftest[tui-memory] ok（… 监工等待行（worker/后台任务计数、运行中不画、
换模式即收）…）` + `SELFTEST TUI PASS`，0 FAIL。

## B. 后台 job 完成唤醒

- [x] B1 `tools/jobs.uya`：`jobs_tool_output()` 返回时若 job 仍 RUNNING，
      恢复原 `noted`（不丢完成通知）；已结算路径仍不重复通知。
- [x] B2 `selftest/st_bg_notify.uya`：`bgn_job_peek_round`（`job-peek-notify`）
      两条腿：`wait=false` 瞄一眼 RUNNING、`wait=true` 超时；结算后队列
      必须有 `[后台任务完成]`。
- [x] B3 红 / 绿对照：临时恢复旧的「入口无条件销通知」写法，该腿必须变红；
      恢复修复后变绿（证据写进报告）。

验收：`make build` / `make notify-selftest` / `make lint-size` 全绿。
提交：`7f7bae9`（`fix(jobs): job_output 瞄一眼 RUNNING 不再吞掉完成通知（修
后台 job 唤不醒监工）`）。红：4 条 `FAIL: …（监工会睡死）` + `SELFTEST
NOTIFY FAIL`；绿：`selftest[job-peek-notify] ok（瞄一眼 / 等超时都保留通知；
完工照常入队）` + `SELFTEST NOTIFY PASS`。

## 整合（监工）

- [x] I1 A 验收 + 只暂存 A 的路径，提交一次。
- [x] I2 B 验收 + 只暂存 B 的路径，提交一次。
- [x] I3 全量确认（合并后同一棵树上跑）：
      `make build` rc=0；
      `make tui-selftest` rc=0（`SELFTEST TUI PASS`，0 FAIL）；
      `make notify-selftest` rc=0（`SELFTEST NOTIFY PASS`，0 FAIL）；
      `make lint-size` rc=0（`本次改动的 8 个文件满足 AGENTS.md 三条指标`）。
- [x] I4 收尾：由本次 `worktree action=finish` 合并回 main
      （本文件是合并前的最后一版）。

## 风险与已知残留（不在本轮修）

- `job_note_terminal` 里「先置 `noted` 再 push」在入队分配失败（OOM）时会丢
  一条唤醒（既有残留，概率极低）。
- `jobs_tool_kill` 与结算竞态时可能**重复**通知一次（宁可重复，不可睡死）。
- `job-peek-notify` 腿 1 依赖 400 ms 的子进程仍在跑；机器极忙时可把
  `bgn_job_fork_sleep(400)` 调到 600 ms，判据不变。
- 监工的「已等」从第一次点亮算起：期间若用户插话跑了一轮，时长会把那一轮
  也算进去（跨轮累计，语义可接受，未改）。
