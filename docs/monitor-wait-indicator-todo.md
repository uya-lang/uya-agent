# 监工等待指示 + 后台 job 唤醒 — 任务清单

设计见 [monitor-wait-indicator-design.md](monitor-wait-indicator-design.md)。

## A. TUI 监工等待指示

- [ ] A1 `term/tui/status.uya`：`tui_wait_begin / end / active / elapsed_ms /
      text`；`tui_status_rows()` 的 IDLE 分支把 wait 忙算 1 行。
- [ ] A2 `term/tui/screen.uya`：IDLE 状态行画
      `监工等待中 · 已等 <dur> · <正文> · 完成事件会自动唤醒`；后台忙优先；
      运行中主状态优先。
- [ ] A3 `term/tui/hook.uya`：`spin_active` 含 `tui_wait_active()`。
- [ ] A4 `agent/ag_bg_notes.uya`：`bg_notes_wait_text_counts`（纯函数）+
      `bg_notes_wait_text`（扫表统计 RUNNING worker / job）。
- [ ] A5 `agent/ag_plan_pump.uya`：`agent_monitor_wait_sync()`（monitor +
      IDLE + `bg_notes_watch()`），TUI 主循环每圈调一次；空闲超时 80 ms。
- [ ] A6 `selftest/tuis_mem_menu.uya`：`tmm_monitor_wait_indicator` 回归
      （0 行 → 1 行 → 回 0 行、屏上文案、运行中主状态优先、agent 侧真值表、
      计数文本真值表）。

验收：`make build` / `make tui-selftest` / `make lint-size` 全绿。

## B. 后台 job 完成唤醒

- [ ] B1 `tools/jobs.uya`：`jobs_tool_output()` 返回时若 job 仍 RUNNING，
      恢复原 `noted`（不丢完成通知）；已结算路径仍不重复通知。
- [ ] B2 `selftest/st_bg_notify.uya`：`bgn_job_peek_round`（`job-peek-notify`）
      两条腿：`wait=false` 瞄一眼 RUNNING、`wait=true` 超时；结算后队列
      必须有 `[后台任务完成]`。
- [ ] B3 红 / 绿对照：临时恢复旧的「入口无条件销通知」写法，该腿必须变红；
      恢复修复后变绿（证据写进报告）。

验收：`make build` / `make notify-selftest` / `make lint-size` 全绿。

## 整合（监工）

- [ ] I1 A 验收 + 只暂存 A 的路径，提交一次。
- [ ] I2 B 验收 + 只暂存 B 的路径，提交一次。
- [ ] I3 全量确认：`make build`、`make tui-selftest`、`make notify-selftest`、
      `make lint-size`；更新本文件勾选与提交 hash。
- [ ] I4 `worktree action=finish` 合并回 main。
