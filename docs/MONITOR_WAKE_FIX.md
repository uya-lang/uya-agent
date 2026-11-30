# 修复「子代理完成后偶尔唤不醒监工」

## 目标

monitor 模式里，`agent_goal_drive` 见到 `DELEG_RUNNING` 就让路；把监工叫醒的
是 `deleg_settled → bg_notes_push_agent → bg_notes_drive`。发现一条确定会丢
唤醒的路：`src/agent/deleg.uya:1528-1532` 的 `deleg_tool_output()` 在**入口处
无条件**把 `d.notify_bg = false`（注释说「模型自己看到了」，但此时模型**还没
看到任何终态**——worker 可能仍在跑）。只要有人用 `subagent_output` 瞄一眼
输出（wait=false 或 wait=true 都算），完成通知就被永久销掉：worker 后来跑完
时 `deleg_settled` 不再 push note，监工停在 idle 等不到事件 ⇒「偶尔唤不醒」。

## 分解

1. Worker D：把 `notify_bg=false` 改成**有条件**——仅当调用时该槽位已经结算
   （`status != DELEG_RUNNING`）才销通知（工具结果里已有终态）；仍在跑就保留
   `notify_bg=true`，完成时的 `deleg_settled` 必须照常 push note 并叫醒监工。
   在 `src/selftest/st_bg_notify.uya` 加回归：造一个 RUNNING 的槽位 → 调
   `deleg_tool_output`（wait=false，只瞄一眼）→ 模拟完成 → 断言队列里确实有
   完成通知；对照：旧的无条件清零写法必须让该腿红。
2. Worker E（只读、不改文件）：审计其它能把完成通知丢掉的路径（所有
   `notify_bg=false` 写入点、`bg_notes_drive` 的各道闸门、`deleg_check` 的
   claimed-worker 探活），给出「会不会再造成监工睡死」的逐条判断与建议；
   不改代码、不跑 git。**审计已确认第二条真实的条件触发路径**：resume
   认领的 worker（`fd<0`）只靠 `deleg_claimed_alive` 判活；`start_ticks==0`
   或 `/proc` 读不到时它保守返回 true，一旦 pid 被复用，`deleg_check` 永远
   不结算、`agent_goal_drive` 永远让路、无通知 ⇒ 睡死，还会占满 `DELEG_MAX`。
   待 D 集成后另派 worker 在 `deleg_check` 的 claimed 分支加**有界超时兜底**
   结算（宁可假完成不可睡死），并加 selftest 回归。E 的其它结论：
   `bg_notes_drive` 的 `bgn_ui_busy`/`g_steer` 闸门不清队且主循环每圈重试，
   安全；`/stop`/abort 清 `notify_bg` 是设计使然，安全。

## 验收

- `make build` exit 0。
- `UYA_SELFTEST_NOTIFY_ONLY=1 ./build/uya-agent --selftest` exit 0，bg-notify
  一族全绿，新回归可红/绿对照；若全量 `make selftest` 被既有失败挡住
  （`workflow` 生成物 NUL、`doc-cover` 存量缺注释），如实报告即可。
- `make lint-size` exit 0，新增行满足 2000/100/80。
- `/stop` 与被中断的 worker 仍不补发通知（不要让「叫停」变成一次假完成）。
- 第二条修复必须证明：claimed worker 有 `<dir>/result` 或探活不可信且已超时
  时能结算并 push 通知；RALPH 槽位不被 10 分钟兜底误杀；本地子进程分支
  （`fd>=0`）不变。

## 进度

- 第一条（D）：已独立验收并提交 `d965a5b`（`make build` / notify 自测 /
  `make lint-size` 全绿，新腿 `subagent-peek-notify` 通过；无条件清零对照红）。
- 第二条（F）：已独立验收并提交 `6e33199`（`make build` / notify 自测 /
  `make lint-size` 全绿；新增 `worker-claim-result`、`worker-claim-stale`、
  `worker-claim-ralph` 三腿通过；删判据对照 red，恢复 green）。
- 全量 `make selftest` 仍被既有 `doc-cover` 缺注释挡住，与本任务无关，未修。

## 风险

- 修完后 `wait=true` 的路径可能同时拿到工具结果里的终态和一条完成通知（重复
  告知）。可接受：宁可重复，不可睡死；但不得引入自转（通知只在一次真结算时
  产生、投递后即出队）。
- `notify_bg` 在 resume/claim 路径上有其它写入点，不能顺手改它们的语义。
- 两个 worker 文件边界不重叠，monitor 顺序集成、逐任务提交。
