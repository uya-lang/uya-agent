# 监工在工具调用中途被叫醒（worker 完成事件）

## 现场（session-606b7203，2026-12-07，时间取会话日志）

* 21:26:43 `subagent/end sub-12`（工人真跑完，结算入队）。
* 21:25:38 监工正在一步里跑前台 `bash -c 'sleep 300; …'`；21:30:37 它才返回。
* 21:30:38 `bg/notify sub-12`（完成通知**投递**进历史）—— 距工人结束 3m55s。
* 21:31:24 监工又起 `sleep 280`；21:33:48 被人按停（`turn/end aborted`），
  人改口「多开工人」才继续。

结论：通知没丢，**投递点只在 step 边界**（`ag_request_stream.uya:2042-2043`
`bg_notes_collect` + `bg_notes_deliver`）与空闲检查点（`bg_notes_drive`）。一步
被前台工具调用堵住多久，监工就「睡」多久 —— 产品承诺的「完成事件会自动唤醒」
（`ag_plan_pump.uya` 的 `agent_monitor_wait_sync`）在一整步里是空的。

已完成工人的**收集**是及时的（前台 bash 等进程时帧回调 → `agent_pump_block` →
`tui_tick` → `tasks_tick`（1 Hz）→ `tasks_poll` → `deleg_poll_all` → 结算入队）；
晚的只有**投递**。所以「做完事（这一步）之后才处理已经完成的工人」是准确描述。

## 目标

monitor 模式下，工人完成 → 监工在 **~1 秒**内被叫醒，即使它正卡在前台工具调用里；
且**不杀**正在跑的命令、不丢输出。

## 方案（让路 + 收养成后台任务）

1. `agent/ag_bg_notes.uya`：新 `bg_notes_has_pending()`（纯读队列非空）。
   不变式：一步开始时队列必空（step 边界必投递），所以等待期间「队列非空」
   ⇔「这一步里刚有完成事件」。
2. `tools/jobs.uya`：`Job` 加 `efd`（第二路管道，-1 = 无/已合并），`job_empty`
   / `job_register` 置 -1；`job_drain` 第二路也要读空（内容并进同一条 buf，
   首次进 stderr 时补一行 `[stderr]`）；`job_check` / `jobs_free` 收尾关它。
   新 `jobs_has_free()` + `job_adopt(t, pid, rfd, efd, label, label_len,
   start_ms)` —— 收养一个**还在跑**的前台进程（不 fork、不 waitpid、不关 fd）。
   既有后台任务（rfd 单管、stderr 已并进 stdout）行为**逐字节不变**。
3. `tools/shxwait.uya`：`ShWaitOut` 加 `yielded`；等待步顶部判「该让路」：
   `cfg` 非子代理 + `g_plan.mode == MODE_MONITOR` + `bg_notes_has_pending()`
   + 已等 ≥ `SHX_YIELD_GRACE_MS`（1000ms）+ `jobs_has_free()` ⇒
   `yielded = true; done = true`，**不杀进程、不 waitpid**。
   取消 / 超时 / 被停住三条判据仍**优先**于让路（原地不动）。
4. `tools/shellx.uya`：`sh_run_foreground` 见到 `yielded` → `job_adopt`（标签 =
   那条 `description`，与 `run_in_background` 同口径）；结果里追加一行
   `[yielded: 有完成通知在等；命令已转后台 job-N（用 job_output 读后续输出）]`，
   **不**打 `[exit code: N]`、不关 fd。`job_adopt` 失败（理论上不会，前面已查
   空位）→ 按「没让路」继续等（把让路关掉）。
5. `selftest/st_bg_notify.uya`：新腿（绿 + 红对照）：
   * 绿：monitor 模式 + 队列里先放一条通知 + `bash sleep 30`
     ⇒ 2 s 内返回、结果有 `[yielded:` 与 `job-N`、`g_jobs` 里该槽 RUNNING、
     队列里那条通知**还在**；`jobs_tool_kill` 能收掉（无僵尸、无泄漏）。
     顺带断言收养后 stderr 不丢（命令 `printf a; printf b >&2; sleep 30`，
     `job_output` 里两段都在）。
   * 红：队列空（monitor 模式）同样命令 + `timeoutMs` 1.2 s ⇒ 没有 `[yielded:`；
     非 monitor 模式 + 队列有货 ⇒ 也没有 `[yielded:`（闸门是模式级的）。

## 分解

* W1（改代码）：上面 1–5，一个 worker。工作区 = 本 worktree，逐文件改完自测。
* W2（只读审计、不改文件）：把「结算 → 入队 → 收集 → 投递 → 下一回合」整条链
  再扫一遍，逐条判「还会不会再让监工睡死」（队列满丢弃、`bgn_enabled` 开关、
  `agent_bg_input_pending` / `bgn_ui_busy` / steer 常真、`AGENT_INTERRUPTED` 清队、
  TUI 空闲循环早退、滚动模式阻塞读、resume/claimed worker、会话收尾），
  并对本方案挑毛病（fd 归属、双 waitpid、`view_enabled()` 为假时 1 Hz 心跳不跑、
  Windows 分支）。
* 监工（我）：验收、逐任务提交、DESIGN.md 记踩坑、跑全量门禁。

## 验收

* `make build` exit 0。
* `make notify-selftest` exit 0（新腿绿；红对照可回退成红）。
* `make shell-selftest` exit 0（前台/后台/超时/`[stderr]` 文案不变）。
* `make lint-size` exit 0（新行 ≤80 列、新函数 ≤100 行、文件 ≤2000 行）。
* `make doc-cover` exit 0（改过的文件头补「不变量：」/依赖）。
* 反假绿：把让路判据删掉 → 新腿必红（worker 报告里贴两次输出）。
* 不新增僵尸 / 泄漏进程（让路后 `job_kill` 收干净）。

## 风险

* 收养要保住两路管道：只收养 stdout 会让子进程后续写 stderr 时吃 SIGPIPE
  或被 64 KB 管道塞死 —— 这是**必须**加 `efd` 的理由，不许简化成单管。
* 让路判据必须**只**是 monitor 模式：build / chat / plan 与子代理进程一步都不许变，
  否则「跑着长命令时被无故转后台」会成为新 bug。
* 队列里的旧通知（上一步没投递掉的）会让新一步的第一次前台命令立刻让路；
  历史原因：`bg_notes_deliver` 只有 `!bgn_enabled` 才清队，正常一步必投递 ——
  若审计发现别的残队路径，W2 报告，别在 W1 里顺手改投递语义。
* 让路后那条命令**还是**会发一条 job 完成通知（它现在是后台任务）：可接受
  （一条 sleep 的完成通知），但不得自转（通知只在真结算时产生）。
* `st_bg_notify.uya` 已 1778 行，新腿要压在 2000 行内；超了就先抽公共 helper。

## W2 审计结论（只读，已逐条自查成立）

第一版实现（让路 + 收养）跑通自测，但审计挑出 4 个 P0 —— 都是「自测绿、真机
静默失效」的形状，必须在同一份改动里修掉：

* **P0-A job 槽位永不回收。** `job_slot` 只认 `!used`，`job_check` /
  `jobs_tool_kill` 都不回收（`job_empty` 只在 `jobs_init` / `jobs_free`）。
  累计 8 个 job 后 `jobs_has_free` 永假 ⇒ 让路**静默停摆**，而自测每次都在
  干净表上跑，看不见。修法：`job_adopt` 在无空槽时回收**最老的一条已结算槽位**
  （`reaped && status != JOB_RUNNING`），旧 id 经 `job_adopt_last_reclaimed()`
  上报、写进 `[yielded: …]` 那行；`jobs_has_free` → `jobs_can_adopt`
  （有空槽**或**有可回收槽）。`job_register` 的既有「表满返回 -1」语义不动。
* **P0-B 让路判据没看通知开关。** `g_plan.mode` 出厂就是 `MODE_MONITOR`
  （`plan.uya:71`），而 `bg_notes_push_*` 不看 `bgn_enabled` ⇒ `--no-bg-notify`、
  子代理、非交互进程也会把前台命令转后台。修法：新增
  `bg_notes_wake_wanted(cfg)` = `bgn_enabled(cfg) && len > 0`，判据用它。
* **P0-C 非 TUI 下让路不生效。** 通知的产生端只有 TUI 1 Hz 心跳
  （`hook.uya:266-273` 非 TUI 分支不调 `tasks_tick`；`tasks_tick` 又在
  `view_enabled()` 为假时早退）⇒ `--no-tui` / 滚动模式下整个一步里没人收集，
  队列永远空。修法：判据前加一次节流（≥250 ms）的 `bg_notes_collect()`
  （只 drain/poll，不投递、不起回合）。
* **P0-D 自测文件撑爆 2000 行。** 让路腿把 `st_bg_notify.uya` 顶到 1997 行
  （限额 2000，加不动第二条腿）。修法：让路腿整体挪到
  `src/selftest/st_bg_wake.uya`（`Makefile` 的 `SRC` 加一行，紧随
  `st_bg_notify.uya`），腿首 `jobs_free(&g_jobs)` 清场。

两处**接受的代价**（写进文件头，不改行为）：收养后 stdout/stderr 的真实交错
顺序丢失（两路各读各的，只保留「先 stdout 段、后 stderr 段」）；让路前那段
输出在工具结果与 `job_output` 里各出现一次（`sh_yield_seed` 要保证
`job_output` 从第一字节就能读，重复一次比缺一段好）。

## 监工对 P1 的裁定（本轮不改，记在此处）

* **P1-1 中断清整队**（`ag_bg_notes.uya` 的 `AGENT_INTERRUPTED` / 异常收场）：
  **保留现状**。人按 esc 的语义就是「别再自己动起来」，留着队列会让空闲检查点
  立刻再起一回合 —— 那正是 P96 家族「按停无效」的复现。代价是这一步里别人
  已结算、未投递的那几条一起消失（`noted` 已销、`dropped` 不计）。若是
  「人叫停后它们该在下一句人类输入时补投」的需求，另立任务做「暂停投递」位，
  不在这里改成不清队。
* **P1-2 `/new` `/resume` 经 `fsctx_init` 无条件重建三表**（在跑的 worker /
  job 被抹掉：fd 与僵尸泄漏、管道塞死、通知永不产生）：**真 bug，另立任务**。
  属会话生命周期，与本修复的让路链路正交，混做会把两条链一起改坏。
* **P1-3 浮层开着 ⇒ `bgn_ui_busy` 常真 ⇒ 永不投递**：**保留现状**（推迟，
  不丢）。浮层是用户自己打开的，投递进去等于抢屏；队列不丢，浮层一关下一次
  空闲检查点就补投。`agent_goal_drive` 没有这道闸是既有的不一致，另记。
* **P1-4 队列满 8 条丢最旧且不点名**：`BGN_MAX` = 8 与 `JOB_MAX` 同量级，
  而一拍里最多可能有 `DELEG_MAX`(20) + `JOB_MAX`(8) = 28 次结算。**另立任务**
  （抬到 32 + 文案点名最旧那条），本轮不动 —— 它改的是队列容量与一条既有腿的
  断言，与让路无关。
* **P2** push 失败（OOM）永久丢、Windows 与 `workflow` / `search` / `gitx` /
  `dshget` / `mcprun` 的长等待路径不让路：已知未覆盖，不在本轮。