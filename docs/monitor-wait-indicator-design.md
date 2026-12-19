# 监工静默等待的可见指示 + 后台 job 完成唤醒

状态：设计定稿；实现按 `docs/monitor-wait-indicator-todo.md` 执行。

## 1. 目标

1. monitor 模式在空闲等完成事件时，TUI 输入面板上方常驻一条**会动的**状态行，
   例如 `⠹ 监工等待中 · 已等 12s · worker 2 · 后台任务 1 · 完成事件会自动唤醒`。
   用户不必再怀疑进程卡死。
2. 后台 bash job 的完成通知不再被 `job_output` 提前销掉：还在跑时瞄一眼输出，
   不再丢唤醒；job 真正结算时监工仍会被完成事件叫醒。

## 2. 现场与根因

### 2.1 屏幕看起来「死了」

状态区只在 `g_tui_run != IDLE` 或 `tui_bg_active()`（P107）时出现。monitor 派完
worker / 后台 job 就结束回合，此后 `g_tui_run == IDLE `、状态区 0 行；屏幕上
最多只剩 1 Hz 的面板 / 任务块心跳，没有任何「监工在等」的标识 —— 于是分不清
「监工在等完成事件」与「进程卡死」。

### 2.2 后台 job 唤醒丢失

`src/tools/jobs.uya` 的 `jobs_tool_output()` 在**入口处无条件**把
`t.items[si].noted = true`。`wait=false` 时结果里只有 `[status: running]`，
但通知被永久销掉：job 稍后结算时 `job_note_terminal()` 因 `noted` 已真而跳过
`bg_notes_push_job` ⇒ 没有 `bg/notify` ⇒ 空闲的监工等不到完成事件
（`bg_notes_drive` 队列为空）。与 `d965a5b` 修的 `subagent_output` 同族
（那次修的是 `deleg_tool_output` 的同一形状）。

## 3. 分解

### A. TUI 等待指示

* `term/tui/status.uya`：仿 P107 的 `tui_bg_*` 新增
  `tui_wait_begin / tui_wait_end / tui_wait_active / tui_wait_elapsed_ms /
  tui_wait_text`；`tui_status_rows()` 在 IDLE 下把 wait 忙也算 1 行。
* `term/tui/screen.uya`：`tui_draw_status_block` 的 IDLE 分支 —— 后台忙优先
  （原样），否则 wait 忙时画
  `监工等待中 · 已等 <时长> · <正文> · 完成事件会自动唤醒`；
  回合运行中（THINK/STREAM/TOOL）主状态优先，不画等待行。
* `term/tui/hook.uya`：`spin_active` 加 `tui_wait_active()`；空闲读键超时 80 ms。
* `agent/ag_bg_notes.uya`：`bg_notes_wait_text_counts(out, workers, jobs)`
  （纯函数）+ `bg_notes_wait_text(out)`（扫 `g_deleg` / `g_jobs` 统计 RUNNING）。
* `agent/ag_plan_pump.uya`：`agent_monitor_wait_sync()`，条件 =
  `g_plan.mode == MODE_MONITOR && tui_run_kind() == TUI_RUN_IDLE &&
  bg_notes_watch()`；TUI 主循环每圈开头（`tui_render()` 之前）调一次。
* 显示层状态由 agent 推入（依赖方向仍是 agent → term）；开工 / 退出时同步清除。

### B. 后台 job 完成唤醒

* `tools/jobs.uya`：`jobs_tool_output()` 仍先销通知（避免「工具结果已给终态 +
  又来一条通知」的重复），但**返回时若该 job 仍是 RUNNING**（`wait=false`
  瞄一眼、`wait=true` 超时 / 被中断）就恢复原来的 `noted` 值（正常是 false）
  —— 之后真正结算时 `job_note_terminal()` 照常入队、叫醒监工。
* `selftest/st_bg_notify.uya`：新增 `job-peek-notify` 回归（真 fork 的子进程 +
  本地 JobTable）：RUNNING 时 `wait=false` 瞄一眼后 `noted` 必须仍为假、
  结算后队列里必须有一条 `[后台任务完成]`；`wait=true` 超时腿同理。
  旧写法（无条件销通知）必须让该腿变红（对照）。

## 4. 验收

* A：`make build` / `make tui-selftest` / `make lint-size` 全绿；新断言覆盖
  0 行 → 1 行 → 回 0 行、屏上有「监工等待中 / 已等 / worker / 后台任务 /
  完成事件会自动唤醒」、运行中主状态优先、agent 侧让路真值表。
* B：`make build` / `make notify-selftest` / `make lint-size` 全绿；
  `job-peek-notify` 红 / 绿对照成立；`job_output` 的增量语义（`read_off`）不变。
* 两任务各自一次合并（当时的分工：监工整合 + 提交；现行是监工把树交给
  会话里固定的一位验收工人验证并 `worker-finish`，见
  [monitor-fixed-worker-design.md](monitor-fixed-worker-design.md)）。

## 5. 风险

* 状态区多一行只在 wait 忙时出现；默认关闭，`--tui-demo` 与既有快照不变。
* 窄终端上等待行会被跑马灯裁尾；`已等` 放在 `监工等待中` 之后，先保留。
* 计数扫描是 O(DELEG_MAX + JOB_MAX)，每圈一次，可忽略。
* 两个 worker 共用同一 `build/` 目录：构建 / 自测调用走 `flock` 串行，
  避免缓存与链接互踩。
* B 的「恢复 noted」只在仍 RUNNING 时发生；已结算路径仍只给一份终态。
* 不改 `agent_goal_drive` 对 JOB_RUNNING 的让路（本轮只修唤醒丢失），
  也不改面板 / 任务块排版与 `--print` 行为。

## 6. 边界（不做）

* 不做「监工等待」的浮层 / 动画素材；只一行文本 + 既有 braille 转轮。
* 不给后台 job 增加计数接口以外的能力。
