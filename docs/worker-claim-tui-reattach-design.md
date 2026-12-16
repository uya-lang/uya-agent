# 认领工人 TUI 接管（P190）设计

用户原话：**「顺便修复，恢复工人会话后，不是tui模式」**。

## 1. 现场与根因

`--continue` / `--resume` / `/resume` 恢复一个监工会话时，`agent_history_begin`
里的 `deleg_resume_scan`（`src/agent/deleg_persist.uya`）会扫描父会话日志里的
`subagent/start|detach|end|handoff`，把「还活着」的 detach 工人**认领**回槽位
（D 腿口径：活着必须认领，不许续跑第二个）。

问题出在认领只重建了记账、没重建**显示通道**：

1. 工人的 TUI 画在派生时那一对 PTY 上（`deleg_spawn` 的 `pty_open` +
   `dup2(slave, 0/1/2)`），master fd 只活在**旧父进程**里；
2. 旧父进程退出时 master 被关掉 → 工人 `tui_poll_keys` 读到 HUP → 置
   `g_tui_keys_dead = true`（F1：worker 不收工、不画帧、不 poll fd 0，把当前
   回合跑完）；
3. 新父进程认领时 `d.pty` 只能是 `-1`（旧 master 没了）→
   `atabs_pane_ensure` 见 `deleg_pty_fd(id) < 0` 直接 return → 标签停在
   `ATAB_K_LOG`（日志级正文）→ `atabs_pump_active` 读会话日志渲染出
   `[started]` / `[turn 开始]` / `[step 1]` 那种日志视图，底部还是主代理的
   `Monitor` chip 与「输入仍发给主代理」提示。

**这就是「恢复工人会话后不是 TUI 模式」**：`/msg` 续跑（空闲 → 新 spawn）与
F2 自动续跑（死 → 新 spawn）两条路都是新进程 + 新 PTY，本来就是 TUI；只有
**认领活着的工人**这一条路没有 pane。

## 2. 方案：文件会合 + 新 PTY 接管（reattach）

不杀工人、不重放会话、不改 detach / 认领的既有语义（D 腿不变量全部保留），
只补一条「新父进程把新 PTY 的从设备路径交给工人，工人自己换过去」的通道。

落地位置：父层一半在 `src/agent/deleg_persist.uya`（`deleg_claim_reattach` /
`deleg_claim_reattach_write`），从设备 fd 的记账与放开在 `Deleg.pty_hold`
（`src/agent/deleg.uya`）与 `deleg_pty_hold_drop`（`src/agent/deleg_tui.uya`，
与 `deleg_pty_close_id` 同族），工人一半在 `src/term/tui/hook.uya`
（`tui_reattach_dir_set` / `tui_reattach_try` / `tui_reattach_enter`），
`src/term/pty.uya` 补 `pty_open_slave`。

### 2.1 父进程侧（`deleg_persist.uya` 的 `deleg_resume_scan`，alive 分支）

新函数 `deleg_claim_reattach(cfg, t, si, d) bool`（`si` 是 `deleg_resume_scan`
的循环下标，`d` 是刚认领的槽位）：

- 闸门：`tui_active()` && `tui_cols() >= 32` && `tui_rows() >= 9`
  （与 `deleg_want_tui` 同一套：滚动模式 / 自测 headless / 太小的终端没有 pane
  可建，保持现状即可）&& `d.dir.len > 0`；
- `pty_open(&pm, &ps)` → `pty_slave_path(pm, &spath)`（`src/term/pty.uya` 已有，
  带尾 NUL，Linux `/dev/pts/N` / Darwin `/dev/ttysNNN`）→
  `pty_set_winsize(pm, cols, rows - 1)`（与 `deleg_tui_pty` 同一口径）；
- 原子落盘：写 `<dir>/attach.tmp`（`spath` 去掉尾 NUL + `\n`）→
  `sys_rename` 成 `<dir>/attach`；
- **从设备 fd `ps` 先攥在父进程手里**（槽位新字段 `d.pty_hold = ps`）：
  工人还没 `open` 新从设备之前，master 上一旦「没有从设备打开」就会 poll 出
  HUP / 读 EIO ⇒ `pane_read` 置 `p.eof` ⇒ 标签当场被收掉（还没接管就死了）。
  父层第一次从 master 读到字节（工人接管后第一件事就是 `tui_term_enter`
  写序列）就在 `atabs_drain_pty` 里 `deleg_pty_hold_drop(id)` 关掉它；
  槽位释放 / `deleg_pty_close_id` / `deleg_close_pty` 也一并关（幂等）；
- 成功则 `d.pty = pm`、`d.pty_cols = cols`、`d.pty_rows = rows - 1`
  （`d.fd` 仍是 -1：不是子进程管道，结算走 `deleg_check` 的认领分支）；
- 任一步失败：关掉已开的 fd，`d.pty` 保持 -1 —— 退化成今天的日志级标签，
  **不许**因此改成续跑（D 腿「认领而非续跑」的不变量优先）；
- 「已认领，仍在运行」通知文案**逐字节不变**（D 腿断言 `CLAIM_MARK`）。

父层不需要改 `ag_tabs_pty.uya`：`atabs_drain_pty` 看见 `deleg_pty_fd(id) >= 0` 就会
`atabs_pane_ensure` 建出 `ATAB_K_AGENT` pane，尺寸走 `deleg_pty_size`。

### 2.2 工人侧（`src/term/tui/hook.uya`）

- 新状态：`g_tui_reattach_dir: Buf`（会合目录）+ 节流时间戳；
  新口子 `tui_reattach_dir_set(p: &const byte, n: usize)`（幂等，空 = 关掉，
  `tui_reset_all` 清空）；
- `deleg_tui_child` 在 `deleg_tui_inherit_reset(wdir)` 之后调
  `tui_reattach_dir_set(wdir.ptr, wdir.len)`（只有 TUI 工人进程才设，主进程恒空）；
- `tui_poll_keys` 的 `if g_tui_keys_dead` 分支：先 `tui_reattach_try()`
  （`g_tui_worker` && 目录非空 && 距上次 ≥100ms 才试）：
  - 读 `<dir>/attach`（不存在/空/读失败 → false）；**无论成败都 unlink**；
  - 用 `pty_open_slave(path)`（`src/term/pty.uya` 新增：按平台带 `O_NOCTTY`
    打开从设备，返回 fd 或 -1）打开；
  - 成功：关旧 `g_tui_out_fd`（不是 0/1/2 时）→ `dup2(nfd,0/1/2)` → 关多余
    `nfd` → `tty_free(&tty_ui)` + `tty_init(&tty_ui, 0)` + `tty_refresh_size`
    + `tty_raw_on(&tty_ui, 0)` → `ofd = sys_dup(1)` → `tui_term_enter(ofd)`
    → `tui_invalidate()` → `g_tui_key_fd = 0` → `g_tui_keys_dead = false`
    → 返回 true；
  - 返回 true 后本次 `tui_poll_keys` **继续走正常路径**（poll 新 fd 0 读键）；
  - 返回 false：`tui_keys_dead_wait(timeout_ms); return 0;`（与今天逐字节同）；
- `tui_tick` 的 `if g_tui_keys_dead { return false; }` 不动：接管成功后
  `keys_dead` 已是 false，下一帧自然恢复画帧。

这样同一条路**可以反复走**：再 detach 一次 → 新 master 又关 → 工人又
`keys_dead`（F1 照旧不退出、跑完本回合）→ 再 `--continue` 再接管。

## 3. 不变量（不可破）

1. **F1**：detach 后工人不因键盘 HUP 收工，当前回合跑完写 result；
   `g_tui_keys_dead` 的粘性语义不变（只在接管成功时清）；
2. **F2 / D 腿**：活着必须认领、不重复 spawn；`handoff_count=0`、
   `start_count=1`、`resume_reqs=0`、`max_sleeps=1`、`sleep_in_orig`、
   `new_tree_worker=None`；接管失败只是没有 pane，**不许**触发续跑；
3. **P163**：工人 pane 裸 Esc 原样转发；中断后等「继续」；
   headless 工人路径逐字节不变（`tui_reattach_dir` 只在 TUI 工人里设）；
4. **P189**：标签条 / 溢出下拉 / 零标签 `--tui-demo` 逐字节不变（本改动不碰
   标签条与浮层）；
5. **同 sid 单写者**：不新起进程、不换 sid；
6. 工人换过去之后**没有控制终端**（`O_NOCTTY`，与 `pty.uya` 文件头 ④ 同一条）：
   不许把新从设备变成工人的 ctty，否则会收父终端那套信号。
7. **P195 卡死判据**：认领槽（`fd < 0`）的 `deleg_check` 判卡死时，日志静默
   超 `stuck_ms` 之外还要求「PTY 未活跃且接管宽限期已过」；PTY 仍在出字节
   （`deleg_pty_note_out` 记活跃）或刚接管在 10s 宽限期内都不杀。

## 4. 验收

- 新 selftest（接进现有 round，不新起文件）：
  - 工人侧：fork 子进程（`tui_worker_mode_on` + `tui_key_fd_set(hup 管道)`）→
    父建 PTY、写 `<dir>/attach` → 子 `tui_poll_keys` 接管成功 → 子往 fd 1 写
    字节 → 父从 master 读到同样字节；断言 `tui_keys_dead()` 由真变假、
    `<dir>/attach` 被消费掉；
  - 父层：临时目录 + 假槽位调 `deleg_claim_reattach` → `d.pty >= 0`、
    `attach` 文件内容是以 `/dev/` 开头且尾 `\n` 的路径；
  - 负向：没有 `attach` 文件 / 路径不存在 → `tui_keys_dead()` 保持 true。
- `testdata/pty_drive_detach.py` D 腿（`make e2e-sub-detach` 的 `--leg d`）：
  认领之后切到工人标签（Ctrl+B n），断言屏上是工人自己的 TUI（`Build` chip +
  `shift+拖选` 提示，不是 `Monitor` / 「输入仍发给主代理」），再切回主标签；
  其余既有断言逐条不变。
- 命令：`make build`、`make lint-size`、`UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent
  --selftest`、`make e2e-sub-detach`、`make e2e-sub-esc`。

## 5. 风险

- 工人卡在非泵点（不调 `tui_poll_keys`）时接管要等它下一次泵：标签先空着，
  等工人泵到就出现画面；工人退出则 pane EOF 收口，不会挂死。
  **P191 修正**：这段窗口（含老二进制工人永不接管）改为按日志级正文显示，
  不再整块空白，见 `docs/worker-claim-pending-log-design.md`。
- 旧 `attach` 文件残留：工人每次读完都 unlink；父进程每次认领都重写。
- 新 PTY 的 slave 在工人 `open` 之前由父进程攥着（`d.pty_hold`），master 不会
  误报 HUP；工人接管后第一次写字节，父层读到就把 `pty_hold` 关掉。
- 工人接管后把 `g_tui_key_fd` 复位成 0（生产恒为 0；自测接缝才换别的 fd）。

## 6. 验收实测（本机）

- `make build` rc=0；`make lint-size` 通过；`make doc-cover` 通过。
- `UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent --selftest` → `SELFTEST TUI PASS`
  （新增轮 `selftest[tui-deleg-reattach] ok（认领接管：父层写会合点 / 工人侧
  接管 / 找不到文件不动）`）。
- D 腿（`testdata/pty_drive_detach.py --leg d`，真 TUI + 假网关 + PTY 驱动）：
  `claim_tab_switched=True`、`claim_tab_pane=True`、`claim_tab_hint=True`、
  `claim_tab_back=True`，同时既有认领不变量全绿（`claim_note=True`、
  `parent_claim_reqs=1`、`handoff_count=0`、`start_count=1`、`start_id2=False`、
  `resume_reqs=0`、`max_sleeps=1`、`sleep_in_orig=True`、`new_tree_worker=None`、
  `parent_done_reqs=1`、`done_note_count=1`、`exit2_code=0`），`VERDICT: PASS`。
- `make e2e-sub-detach` 全腿（A/B/D）通过。
- 既有无关失败（**非本次改动引入**）：`make e2e-sub-esc` 报「输入『继续』之后没
  看到 CHILD-DONE-OK」—— `testdata/mock_gateway_subesc.py` 的终答只有
  `CHILD-DONE-OK`、没有交付行（STATUS / REMAINING），而 turn-nudge（P 后于 P163
  落地）会在无交付行时按「续跑额度用尽」收口；两条历史提交先后如此，本次未动
  这两处。

## 7. P193 补记：接管不再依赖 HUP / 不再泄漏旧 master

### 7.1 现场

- 会话目录
  `/home/winger/.uya-agent/sessions/---media-winger-_dde_data-superc--/session-4e93fcda-fc8f-44f5-8beb-8266f6590c3d`：
  `sub-33`（pid 2580762）08:05:50 被 detach，08:06:05 新父进程认领并写了
  `workers/sub-33/attach`（内容 `/dev/pts/6\n`），可这个会合文件**从未被工人
  读走 / unlink**；工人一直活到 08:13:40 才退出并写 result。新父层 pane 停在
  P191 的日志级视图，工人不是 TUI —— 用户报的「修复恢复工人的会话时，工人不是
  以 TUI 方式运行」。

### 7.2 根因 A/B

- **A（工人侧）**：`tui_poll_keys` 只在 `g_tui_keys_dead` 为真时才调
  `tui_reattach_try()`。原假设是旧父退出 → 旧 PTY master 关闭 → 工人 slave
  收到 HUP → keys_dead 置真。可旧 master 还被别的进程持有 ⇒ slave 永远收不到
  HUP ⇒ keys_dead 恒假 ⇒ `tui_reattach_try()` 一次都不调，attach 无人消费。
- **B（fd 泄漏）**：旧 master 被谁持有 ——
  1. `deleg_spawn` 是 fork 不 exec，子进程只关了自己新 `pm`/`ps`，**没关从父
     进程继承来的其它槽位 `pty` / `pty_hold`**，于是后生的弟弟/孙进程攥着哥哥
     的 master；
  2. `pty_open` / `pty_open_slave` 没设 `FD_CLOEXEC`，父进程 fork+exec 出去
     的子进程（bash 工具 / 后台 job / `/tty` 用户终端 / workflow / web helper
     等）exec 时也不会自动关掉继承来的 worker PTY master，父退出后它们成为
     旧 master 的长期持有者。
  两个漏洞叠加 ⇒ 永不 HUP、永不接管。

### 7.3 修法

- **A 工人侧**（`src/term/tui/hook.uya` 的 `tui_poll_keys`）：在 headless 早退
  之后、`oscin_borrowed()` 之前，每拍都调一次 `tui_reattach_try()`，**无论
  `g_tui_keys_dead` 真假**（函数自身有 100ms 节流与 `!g_tui_worker ||
  dir.len == 0` 门禁）。接管成功 ⇒ `keys_dead` 清、fd 0 已换新从设备，继续走
  正常读键路径；没接上且 keys_dead 真 ⇒ 照旧 `tui_keys_dead_wait` + 返回 0；
  没接上且 keys_dead 假 ⇒ 照旧正常读键（主 TUI / 非 worker 一个字节不变）。
  新父写 `<dir>/attach` 的会合点才是可靠信号。F1 语义（`tui_abort_state` /
  `g_tui_keys_dead` 粘性）不变。
- **B 设 CLOEXEC**（`src/term/pty.uya`）：`pty_open` 的 master/slave 与
  `pty_open_slave` 返回的从设备都设 `FD_CLOEXEC`（`sys_fcntl(fd, F_SETFD,
  FD_CLOEXEC)`）。`dup2(slave, 0/1/2)` 会清掉副本的 CLOEXEC，TUI 工人 / `/tty`
  正常读写不受影响；fork 不 exec 的 worker 子进程由 C 的显式关闭覆盖。
  `deleg_claim_reattach_write` 用的 `pty_open` 因此自动带上 CLOEXEC。
- **C worker 子进程关闭继承槽位**（`src/agent/deleg.uya` 的 `deleg_spawn`）：
  fork 后 `if pid64 == 0` 分支、进 `if use_tui` / `deleg_child_main` 之前，
  遍历 `t.items[0..DELEG_MAX)`，对 `used` 槽位调 `pty_close(d.pty)` 与
  `pty_close(d.pty_hold)`（只关子进程的 fd 表，不动 parent 字段语义；新槽位
  此刻还没入表，不会误关自己的 `pm`/`ps`）。

### 7.4 自测与验收

- `src/selftest/st_deleg_detach.uya` 的 reattach 轮新增 **J 段（无 HUP 接管）**：
  fork 子进程演工人 —— 旧键盘通道是一条**不挂断**的 pipe（写端保留），
  `tui_poll_keys(0)` 后断言 `tui_keys_dead()` 为假；设好会合目录（父层预先
  `deleg_claim_reattach_write` 落盘 `<dir>/attach`）后，在 `!keys_dead` 状态
  下 `tui_poll_keys(0)` 必须消费 attach（`tuis_dr_read_attach` 打不开）、把
  fd 1 换到新从设备并写 `REATTACH-OK-NOHUP\n`，父层从 `d.pty` master 读到它、
  子进程退出码 0。修前本段必红（attach 还在、父层读不到字节）。
- G 段补 `FD_CLOEXEC` 断言：`pty_open` 两个 fd、`pty_open_slave` 返回的 fd、
  `deleg_claim_reattach_write` 落盘的 `d.pty` / `d.pty_hold` 都带该位。
- 验收命令与结果：`make build` rc=0、`make lint-size` rc=0、
  `UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent --selftest` → `SELFTEST TUI PASS`
  （`tui-deleg-reattach` 含 J 段）、`make e2e-sub-detach` → `VERDICT: PASS`、
  `make doc-cover` / `make doc-audit` 通过。

## 8. P195 补记：认领卡死判定把 PTY 活跃算作存活

### 8.1 现场与根因

`deleg_check` 的认领槽分支（`d.fd < 0`）只按工人会话日志 mtime 判卡死：
`deleg_path_quiet_ms(&pp) > d.stuck_ms`（默认 `2*(120s+120s)=480s`）且无 result
就 `deleg_kill_claimed_stuck` 整树杀掉、状态置 `DELEG_KILLED` / code 137。
但工人执行 bash 长工具调用时（模型可传 `timeoutMs`，`src/tools/shellx.uya`
上限 3600000ms；`make test` 实测约 5 分钟，负载高更久），会话日志只在
`tool/call` 与 `tool/result` 两个边界写，中间完全静默 ⇒ 480s 一到就被误杀。

新二进制工人接管（P193）后 TUI 是活的：工具等待期间 `shx_wait_run` 帧回调 →
`agent_pump_block` → `tui_abort_check` → `tui_tick` 每 ≤50ms 一次，spinner 驱动
重画，PTY master 持续有字节，父层 `atabs_drain_pty` 每拍读空并喂给 pane。
旧二进制冻结工人（attach 未消费）的新 PTY 永远没有字节，仍应在阈值后被当作
卡死杀掉（行为保持不变）。另外，刚认领（resume/接管）时工人可能还来不及消费
`attach` 出第一批字节；若日志此前已静默超阈值，首次 `deleg_check`
（`quiet_checked_ms == 0`）可能当场误杀，需要接管宽限期。

### 8.2 修法

- `src/agent/deleg.uya`：`Deleg` 加两个**运行期**字段（不写进 `subagent/*`
  持久化事件）：`pty_active_ms: u64`（父层最近一次从该槽位 PTY 读到字节的
  `ua_now_ms()`；0 = 认领后从未读到过）与 `pty_claim_ms: u64`（认领接管建 PTY
  的时刻；0 = 未建 PTY）。`deleg_empty()` 都初始化为 0。
- `src/agent/deleg_persist.uya`：
  - `deleg_claim_reattach_write` 成功落槽（设 `d.pty`/`d.pty_hold`）时写
    `d.pty_claim_ms = ua_now_ms()`（并清 `d.pty_active_ms = 0`）；
  - 新增 `DELEG_REATTACH_GRACE_MS = 10000` 与纯判据
    `export fn deleg_claimed_stuck(log_quiet_ms, now, stuck_ms,
    pty_present, pty_active_ms, pty_claim_ms) bool`：日志不静默
    （`log_quiet_ms <= stuck_ms`）→ 否；有 PTY 且 `pty_active_ms > 0` 且
    `now - pty_active_ms <= stuck_ms`（含时钟倒退 `now <= pty_active_ms` 按活跃
    处理）→ 否；有 PTY 且在接管宽限期内（`pty_claim_ms > 0` 且
    `now <= pty_claim_ms` 或 `now - pty_claim_ms <= DELEG_REATTACH_GRACE_MS`）
    → 否；其余（日志静默超阈值、PTY 从未出字节/已过期、宽限期已过；或没有
    PTY）→ 是；
  - `src/agent/deleg.uya` 的 `deleg_check` claimed 分支改用该纯函数（日志静默
    值由 `deleg_path_quiet_ms` 得到，`now` 用同一拍 `ua_now_ms()`），其余
    `deleg_kill_claimed_stuck` / 状态置位 / 日志文案 / 节流逻辑保持不变。
- `src/agent/deleg_tui.uya`：新增 `export fn deleg_pty_note_out(id: i32) void`，
  找到槽位就把 `pty_active_ms` 写成当前 `ua_now_ms()`，找不到/越界安全返回。
- `src/agent/ag_tabs.uya`：`atabs_drain_pty` 的两个真读到字节分支都调
  `deleg_pty_note_out(id)` —— 正常路径 `pane_read` 的 `got > 0`，以及用户已关
  标签的 `atabs_drain_discard(fd)`（改为返回读到的字节数，`> 0` 时记活跃）。
  （P196 起该函数已纯搬移到 `src/agent/ag_tabs_pty.uya`）

### 8.3 自测

- `src/selftest/st_deleg_detach.uya` 的 reattach 轮新增 K 段
  （`tuis_dr_stuck_case`，接进 `tui_deleg_reattach_round`，不动既有 G/H/I/J）：
  - 纯判据真值表：①日志静默 500s / stuck 480s / PTY 1s 前出过字节 ⇒ 不判卡死；
    ②日志静默 500s / `pty_active_ms=0` 且宽限已过（或没有 PTY）⇒ 判卡死；
    ③PTY 活跃在 500s 前（> stuck）⇒ 判卡死；④日志静默 10s（<= stuck）⇒ 不判
    卡死；⑤刚接管（`pty_claim_ms=now`，`pty_active_ms=0`）⇒ 宽限期内不判卡死；
    ⑥宽限期过期且仍无字节 ⇒ 判卡死；另补时钟倒退两条（活跃/接管时间戳在未来
    都按活着处理）；
  - `deleg_pty_note_out` 写槽位 `pty_active_ms`，未知/非法 id 不改其它槽位。
- 验收命令与结果：`make build` rc=0、`make lint-size` 通过、
  `UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent --selftest` → `SELFTEST TUI PASS`、
  `make e2e-sub-detach` → `VERDICT: PASS`、`make doc-cover` / `make doc-audit`
  通过。

### 8.4 边界

- `deleg_resume_scan`（`src/agent/deleg_persist.uya`）在认领前那处「日志静默超
  阈值就预杀」跑在建 PTY 之前、没有 PTY 活跃信号，并且承担 F2 自动续跑语义；
  **本次保持原样不改**。因此 resume 重放时若日志此前已静默超阈值，仍会先预杀
  （已知边界）。
- 旧二进制冻结工人（attach 未消费、`pty_active_ms=0`）仍会被杀，只是若已有
  `pty_claim_ms`，最多晚一个 `DELEG_REATTACH_GRACE_MS`（10s）宽限期。
