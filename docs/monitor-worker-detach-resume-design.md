# 监工 worker：我退出 agent 后 worker 不许半途死掉，恢复会话后要自动接着干

状态：**F1、F2 已实现**（F1 见 §6；F2 见 §7；2026-12 用户现场）

用户原话（两段，同一件事）：
- 「修复监工模式，有工人没有完成任务就退出，回话后工人要能继续工作」
- 「就是工人执行中我手动退出agent，再次恢复会话，工人要自动继续」

## 1. 现场（代码路径，已核对）

P6 的 detach 契约写得很清楚（deleg_persist.uya 头注释 ①）：
**只在进程退出路径 detach：写一条 `subagent/detach` 事件后放手，子进程继续跑
它自己的回合**，`--resume` 据此重建槽位、认领回来。

但真 TUI worker 上这条契约**不成立**：

1. worker 的 TUI 子进程 fork 时把自己的 0/1/2 都 dup 到 PTY slave
   （`deleg_spawn` 的 `use_tui` 分支）。
2. 主进程退出 → 它持有的 PTY **master** 随进程关闭 →
   worker 的 fd 0 立刻 `POLLHUP`。
3. `tty_read_stdin` 把「真 EOF / POLLHUP 下读失败」报成 **-2**
   （term/tty.uya:279-329 的专用哨兵）。
4. `tui_poll_keys` 的 -2 分支**直接置 `g_tui_quit = true`**
   （term/tui/hook.uya:730 附近），注释里写的是「这里必须收工」。
5. `tui_abort_state()` 于是返回 `TUI_ABORT_QUIT`；
   `agent_turn_loop` 在下一个 step 边界按中断收口（AGENT_INTERRUPTED）。
6. `deleg_tui_round` 进「等输入」循环，而那个循环第一件事就是查
   `tui_quit_wanted()` → 立刻收工 → `deleg_tui_finish` 写 result → 退出。

⇒ 用户看到的就是「工人没做完就退出」，而且退出得几乎和主进程同时。
（result 是空答复 / 半截答复；父层已退出，管道 EPIPE 不致命。）

恢复会话时（`deleg_resume_scan`）对**已经死掉的** detach 槽位只有一条路：
结算成 DONE → 读 `<dir>/result`，读不到就回退 worker 会话日志的最后一条
assistant 正文 → 补一条完成通知。**没有任何「没做完，自动续跑」的分支** ——
用户回来只看到一句 idle，工人的活就停在那里，要人再推一句。

## 2. 目标

1. **F1 工人不许半途死掉**：主进程退出（detach）之后，真 TUI worker 必须把
   **当前回合跑完**（P6 的原话），跑完照常写 result 并退出。它只是再也收不到
   键盘输入而已，不是「用户要停」。
2. **F2 恢复会话自动续跑**：`--resume` / `/resume` 时，若某个 detached worker
   已经死了、而且**没做完**（没有 `subagent/end`；result 缺失/为空，或对监工
   派发的worker来说 result 里没有 `STATUS: DONE`），就**自动续跑**：
   同一个会话 id + 固定续跑提示词 + 新槽位，挂完成通知，并在监工上下文里留一条
   「sub-N 被中断，已自动续跑为 sub-M（同一会话）」。用户回来第一眼就能看到
   工人又动起来了，不用自己说「继续」。

## 3. 落点

### 3.1 F1（term/tui/hook.uya + agent/deleg_tui.uya）

- 新增 worker 态：`tui_worker_mode()`（或等价命名），由 `deleg_tui_child`
  在起 TUI 之前置上（headless 子代理不置；主 TUI 不置）。
- `tui_poll_keys` 的 -2 分支：worker 态下**不置 quit**，改为标记
  「键盘通道已经没了」（`g_tui_keys_dead`），并且此后**不再 poll fd 0**
  （否则 HUP 会让 poll 立刻返回 ⇒ 100% CPU 空转）。
- 主 TUI 与滚动模式：**一个字节都不变**（HUP 照旧收工）。
- `deleg_tui_wait_line`：键盘通道没了就直接收工（写 result 退出）——
  等一个永远不会来的输入没有意义；没做完的活交给 F2 自动续跑。
- worker 写 PTY（帧/渲染）失败必须继续忽略，不许升级成退出（核对现状）。

### 3.2 F2（已落 `agent/deleg_persist.uya`）

- `deleg_resume_scan` 的「已死」分支加一道判定 `deleg_resume_verdict`
  （新函数，≤100 行；真值表见 §7.2）：
  - 会话起始模式必须是 `MODE_MONITOR`，且只在顶层（非子代理）扫描时启用；
  - 没有 `subagent/end`（扫描第一遍已经收好 `ended` 集合，这条天然满足）；
  - `kind == SUB`（ralph 每轮全新，不续）；
  - `sid` 非空；
  - 没做完：`<dir>/result` 缺失 / 空 / 全文没有 `STATUS: DONE`。
- 满足 ⇒ 走与 `send_message` 相同的续跑：同 sid + `deleg_resume_prompt`
  固定提示词 + 新槽位 + `notify_bg`；同时写一条 additive 事件
  `subagent/handoff`（`from` 旧 id、`to` 新 id、`sid`），并补老 id 的
  `subagent/end` —— **两条腿都写**，下一次 resume 才不会再续同一条链。
- 固定提示词（`deleg_resume_prompt`）说清三件事：上一回合被主进程退出
  打断（不是你要停）；会话已恢复；先读现场从停下的地方接着做，别从头
  重做；报告契约照旧。
- 同一 sid 单写者：`deleg_sid_live` 只认 `RUNNING` 且 sid 相同的槽位；
  续跑前必须探活，**读不到 starttime 一律当活着** ⇒ 走认领、不续跑。
- 槽位不够 / `--no-save` / 探活不可信：按现状保守处理，不续跑
  （判定顺序里 `BUDGET` 先于 `DONE`）。
- 额度：`DELEG_RESUME_AUTO_MAX = 3`；每次按「至少留 1 个空槽」现算
  （`deleg_resume_budget`），不许把槽位打满到新任务派不出去。
- 起不来只发 `deleg_resume_fail_note`，绝不写半截事件（先 spawn 成功
  才写 handoff / end / 通知）。

## 4. 验收

### 4.1 单测（selftest）

- F1：worker 态的 -2 分支**不置 quit**、且之后不再 poll fd 0；
  主 TUI 态（非 worker）的 -2 分支**必须置 quit**（红对照）。
- F2：判定函数真值表 —— detach+无 end+result 缺失 ⇒ 续；result 里有
  `STATUS: DONE` ⇒ 不续；ralph ⇒ 不续；已有 handoff ⇒ 不续；
  sid 空 ⇒ 不续；活着 ⇒ 走认领不续跑。每条都要有「把判据改回去会红」的对照。

### 4.2 端到端（新 `make e2e-sub-detach`，真 TUI + 假网关 + PTY 驱动）

- A（F1）：父代理派工人 → 工人跑慢 bash → 驱动给父进程发 ctrl+d（优雅退出）→
  断言父进程退出码 0、**工人进程 2 秒后仍活着**、工人跑完那条 bash 并给出
  `CHILD-DONE-OK`（含 `STATUS: DONE`）、`<dir>/result` 落盘；再 `--resume` →
  断言收到该工人的完成通知、**没有**多余的自动续跑。
- B（F2）：同上，但父进程退出后由驱动 SIGKILL 工人（模拟崩掉/被杀），
  然后 `--resume` → 断言**新工人进程**起来、假网关收到带续跑提示的请求、
  该轮给出 `CHILD-DONE-OK`、监工上下文出现「已自动续跑为」那一行。
- C（F2 复核补丁，`--leg b` 内）：自动续跑过 sub-2 之后在同一个会话里再派一发，
  断言新工人拿到 id 3、`workers/sub-2/result` 不被覆盖（next_id 只抬不降）。
- D（认领腿，`--leg d`，**独立 workspace + 独立假网关**）：退出时工人**还在跑**，
  而且很快就 `--continue` 回来了 —— 正确行为是「认领 + 让它接着跑 + 跑完叫醒
  监工」，**绝不能**再续跑出一个重复的工人（F2 的 `alive` gate 就是为它设的）：
  1. 同 A 拿到 ctrl+d 退出码 0 与 `subagent/detach` 事件，但判活的时间点是
     **退出那一刻**（A 判的是「2 s 后仍活着」）；
  2. **工人还活着**时立刻 `--continue` 起新 TUI；断言认领而不是续跑：
     日志/屏上出现「已认领，仍在运行」、假网关收到 parent-claim 回话、
     父会话日志**没有** `subagent/handoff` 也没有第二条 `subagent/start`
     （`"id":2` 不许出现）、`resume_reqs` 恒 0；
  3. 真进程：认领来的工人**不在**新 TUI 的子树里（父进程一退它就被 init 收养），
     所以判据是「全局只有一条 `sh -c sleep N`」+「它仍在原工人的子树里」+
     「新 TUI 子树里一个工人都没有」；
  4. 原工人跑完：`workers/sub-1/result` 含 `STATUS: DONE`；随后完成通知把监工
     叫醒（假网关 `parent_done_reqs` ≥ 1、屏上 `PARENT-WOKE-OK`），且
     `[子代理完成] sub-1` 在父会话日志里**只出现一次**（去重）；再 ctrl+d
     退出码 0。
- 红对照：老树（现状）上 A 的「工人仍活着」当场红，B 的续跑请求永不出现；
  D 把 F2 的 `alive` 探活短路成恒 false ⇒ 多一个工人（`subagent/handoff`、
  `"id":2`、`resume_reqs` 全被写出来），D 腿当场红。

### 4.3 回归

```bash
make build
make lint-size
make selftest            # 至少 SELFTEST_TUI / NOTIFY / SESS 相关轮
make tui-selftest
make e2e-sub-esc         # P163 那条不许回退
make e2e-sub-detach      # 新增
make e2e-watch
make doc-audit doc-cover
```

## 5. 风险

- **空转**：worker 态下不 poll fd 0 必须一次到位；否则 HUP 会让循环打满 CPU
  （P122 记过同款现场）。
- **孤儿**：F1 让 detached worker 活到回合跑完，这是 P6 的本意；回合结束后
  照常退出，不留长期挂着的进程。
- **重复续跑**：靠 `subagent/handoff` 事件去重；没有它每次 resume 都会再造
  一个工人（与「补发旧通知」是同一族坑）。
- **误续**：result 缺失也可能是「写盘失败但活干完了」。续跑提示词要求先读现场
  再动手，最多重做一小步，不从头推倒。
- **模式**：F2 只在会话起始模式是 monitor 时启用（用户口径就是监工模式）；
  别的模式的 detach 行为一个字节都不改。

**F2 的风险处置（落地口径）**：

- 重复续跑：handoff 在 `deleg_resume_scan` 第一遍收集进 `handed`，第二遍
  `deleg_ended_has(&handed, wid)` 直接跳过；同时给老 id 补 `subagent/end`，
  这样「只认 end 的读者」和「只认 handoff 的读者」都不会再续。
- 误续：`deleg_result_state` 只认 `STATUS: DONE`（大小写敏感、全文包含），
  缺 result / 空 result 都算没做完；提示词要求先读现场再动手，最多重做
  一小步，不从头推倒。
- 空转 / 孤儿：沿用 F1（worker 回合跑完照常退出）；F2 只在新进程里跑，
  旧槽位立刻置 DONE 并关通知，不会两条链同时活着。
- 额度：`DELEG_RESUME_AUTO_MAX = 3` 且每次现算空槽（至少留 1 个），
  不会因为一次恢复把 `DELEG_MAX` 打满。

## 6. 实现记录（F1）

> 本轮只做 **F1**。F2（恢复会话自动续跑）**没做**，见本节末尾的「留给 F2」。

### 6.1 代码落点

| 文件 | 改了什么 |
|---|---|
| `src/term/tui/hook.uya` | 新增 worker 态（`g_tui_worker`）与「键盘通道没了」（`g_tui_keys_dead`）；`tui_poll_keys` 的 -2 分支分叉；keys_dead 之后不再 poll 输入 fd；新增四个只读/自测口（见下） |
| `src/agent/deleg_tui.uya` | `deleg_tui_child` 在 `agent_tui_start` **之后**置 worker 态；`deleg_tui_wait_line` 一发现键盘没了就收工 |
| `src/selftest/st_deleg_detach.uya`（新） | `tui-deleg-detach` 轮：真 HUP 管道上的五段判据 |
| `testdata/mock_gateway_detach.py` / `testdata/pty_drive_detach.py`（新） | `make e2e-sub-detach` 的假网关与 PTY 驱动 |
| `Makefile` | `e2e-sub-detach` 目标 + `.PHONY` + `SRC` 里那一个自测片 |

新增的公开口（都在 `hook.uya`）：

* `tui_worker_mode_on()` / `tui_worker_mode()` —— 置/读 worker 态。**只有**
  `deleg_tui_child` 调置；主 TUI、滚动模式、headless 子代理一次都不调，
  所以它们那条 HUP 收工的路**一个字节都没改**。
* `tui_keys_dead()` —— 「键盘通道已经没了」。`deleg_tui_wait_line` 靠它收工。
* `tui_key_fd_set(fd)` / `tui_key_read_count()` —— **自测专用**接缝：前者把
  「读哪个 fd」换成一条自己造的管道（自测进程的 fd 0 不可控），后者是「真去
  poll 输入 fd」的计数（钉「键盘没了之后不再读」）。生产路径一次都不调前者。

### 6.2 为什么这三处必须一起改

1. **置位位置**：`agent_tui_start` 内部的 `tui_begin_session` 会把进程级一次性
   状态（quit / interrupt / worker 位）清回默认 —— 提前置等于没置。所以
   `tui_worker_mode_on()` 排在 `agent_tui_start` **之后**、`deleg_tui_rounds`
   之前（那一轮循环才第一次读键）。
2. **不再 poll**：HUP 是**水平触发**的，`poll` 每圈都立刻返回；只「不置 quit」
   而不跳过 fd 0，就是 100% CPU 空转（P122 同款现场）。所以 keys_dead 之后
   `tui_poll_keys` 直接按「没读到键」作答 —— 但**照样把这次请求的等待时间睡掉**
   （`tui_keys_dead_wait`）：它的调用方全是「poll(ms) → 干活」的循环（审批浮层 /
   pager / 工人等输入），早退就等于把那些循环的节拍变成 0。
3. **等输入要收工**：worker 被 esc 中断过、正停在「等你敲一行」时父进程退出 ——
   那行永远不会来。`deleg_tui_wait_line` 见到 keys_dead 就返回 false，走既有的
   `deleg_tui_finish`（写 result → `deleg_tui_stop` → exit 0）。

### 6.3 写死掉的 PTY：核对结果（现状即安全，未改）

worker 的 1/2 在 `deleg_spawn` 的 `use_tui` 分支里 dup 到 PTY **slave**，主进程
退出后 master 关闭 ⇒ 对 slave 的 `write` 立刻返回 `EIO`。核对下来**已经有**三道
闸，没有一处会升级成退出：

* `tui_write_all`（`frame.uya`）：`sys_write` 的 `catch` 成 0，计数失败到 8192
  次才放手，返回值只用来决定「这一帧算不算画完」；
* `tui_term_enter` / `tui_term_leave` / 鼠标开关：全是 `_ = sys_write(...) catch {}`；
* 终答回写：`write_all_fd` 同样吞错误；子进程在 `deleg_spawn` 里 `sigx_ignore_pipe()`，
  所以父进程走后管道 EPIPE 也不会把它打死（`<dir>/result` 的原子 rename 才是真凭据）。

⇒ 按「不改无关文件」的边界，这一条**只核对、不改代码**。

### 6.4 判据（红/绿都跑过）

单测（`make tui-selftest` 的 `tui-deleg-detach` 轮，五段）：

* A worker 态 + **真 HUP 管道** ⇒ `tui_quit_wanted()` 仍假、`tui_abort_state()`
  仍是 `TUI_ABORT_NONE`、`tui_keys_dead()` 真；
* B 红对照：非 worker 态同一个 HUP ⇒ quit 真、`TUI_ABORT_QUIT`，且 keys_dead 假；
* C keys_dead 之后连续两拍 `tui_poll_keys` **不再增加读计数**；
* D keys_dead 之后 `tui_poll_keys(40)` 至少睡 20 ms（不许退化成 0 等待）；
* E `tui_reset_all` 把 worker 位 / keys_dead / 读计数清回初值（跨轮不串味）。

端到端（`make e2e-sub-detach`，真 TUI + 假网关 + PTY 驱动）：

* 绿：父进程 ctrl+d 后退出码 0 且打出 `[monitor] … detached`；**2 s 后工人仍
  活着**（`/proc` 的 state 非 Z / X，starttime 对得上）；随后
  `<会话目录>/workers/sub-1/result` 落盘、含 `STATUS: DONE` 与 `CHILD-DONE-OK`，
  工人会话日志里也有那句终答；工人自己随后退出（`worker_gone` 真）。
  实测 `elapsed_secs ≈ 14`（那条 `sleep 12` 是窗口）。
* 红（把 `tui_poll_keys` 的 -2 分支临时改回「一律置 quit」重编）：单测 A 段三条 +
  C 段两条当场红；e2e 在「detach 之后 2 s 工人就没了」与「result 没落盘」上红，
  且 `child_reqs` 停在 1（工人拿到 bash 调用之后就没了，第 2 发永远不发）。
  改回后两条都恢复绿。

### 6.5 留给 F2（已由 §7 落地）

* 本节记录 F1 收尾时的缺口；F2 已按 §7 补齐，下面这段保留作历史对照。
* `deleg_resume_scan` 原来只把「已 detach 且已死」的槽位结算成 DONE（读 result /
  回退会话日志最后一条 assistant 正文），**没有**「没做完就自动续跑」的分支。
  所以 F1 只保证「这一回合跑完」；真正被中途杀掉的工人（崩溃 / SIGKILL /
  本机掉电）仍旧要人再推一句。
* 判别「没做完」的判据（result 缺失 / 空 / 没有 `STATUS: DONE`）与
  `subagent/handoff` 去重事件都还没写。

## 7. 实现记录（F2）

### 7.1 代码落点

| 文件 | 改了什么 |
|---|---|
| `src/agent/deleg_persist.uya` | 新增 `DELEG_RESUME_AUTO_MAX=3`、`deleg_result_state`、`deleg_sid_live`、`deleg_resume_budget`、`deleg_resume_verdict`、`deleg_resume_prompt`、`deleg_handoff_event`、`deleg_resume_note` / `deleg_resume_fail_note`、`deleg_resume_autospawn`；`deleg_resume_scan` 五处接入（handed/auto_done、第一遍收 handoff、`next_id` 提前、第二遍跳过、死分支判定 + 续跑） |
| `src/selftest/st_resume_auto.uya`（新） | 判定真值表 11 行精确原因码、`deleg_result_state` 5 行、四段「判据说 NO」扫描夹具、handoff 去重与 next_id 腿 |
| `src/selftest/st_bg_notify.uya` | `bgn_resume_round` 的旧 result 夹具补 `STATUS: DONE`（否则会被 F2 正确判成「没做完」）；`bg_notify_rounds` 末尾调用 `resume_auto_rounds` |
| `Makefile` | `SRC` 加 `st_resume_auto.uya`；`e2e-sub-detach` 加 B 腿（独立 workspace，`--leg b`，sleep 18s） |
| `testdata/mock_gateway_detach.py` | B 腿增量：`RESUME_MARK` / `PARENT_NOTE_MARK`、`resume_reqs` / `resume_done_reqs` / `parent_note_reqs` / `parent_spawns` 计数器与对应响应 |
| `testdata/pty_drive_detach.py` | `--leg a|b`；B 腿：父 ctrl+d → 断言旧 result 未 done → SIGKILL 整棵子树 → `--continue` → 三层断言 → 再 ctrl+d 断言不重复续跑 |

### 7.2 判定真值表（`deleg_resume_verdict`）

顺序即优先级；命中即返回对应原因码（`DELEG_RSM_*`）：

| # | 条件 | 结果 |
|---|---|---|
| 1 | 非 `MODE_MONITOR` | `MODE`（不续） |
| 2 | `!top`（子代理自己恢复） | `DEPTH`（不续） |
| 3 | 已有 `subagent/end` | `ENDED`（不续） |
| 4 | `kind == RALPH` | `RALPH`（不续） |
| 5 | sid 为空 | `NOSID`（不续） |
| 6 | 同 sid 有 RUNNING 槽（`deleg_sid_live`） | `BUSY`（不续，走认领） |
| 7 | 无额度（`deleg_resume_budget(..., done_auto) <= 0`） | `BUDGET`（不续） |
| 8 | result 状态 `DONE` | `DONE`（不续） |
| 9 | 其余（res=缺失/空/未完成） | `YES`（续跑） |

「活着」的判定：`deleg_sid_live` 只看 `RUNNING`；`deleg_resume_scan` 里探活
`alive == false` 才进判定，读不到 starttime 一律当活着 ⇒ 走认领、不续。
`deleg_resume_budget(t, done_auto) = min(DELEG_RESUME_AUTO_MAX - done_auto,
free - 1)` 再夹 0；`done_auto` 是本轮扫描已经续跑的条数（每次现算）。

### 7.3 去重两条腿

1. `subagent/handoff`：`{"id":新,"from":旧,"to":新,"sid":"…"}`，`agent_log_simple`
   写；第二遍遇到第一遍收集到 `handed` 里的旧 id 直接 `continue`（不结算、
   不续跑、不通知）。
2. 老 id 的 `subagent/end`：续跑成功后按正常父事件写一条（`deleg_parent_event`），
   老槽 `reaped=true / status=DONE / code=0 / notify_bg=false / ended_noted=true`，
   **不发完成通知**（只发「已自动续跑为」那条）。
3. 先 handoff 再 end；`t.next_id = maxid +% 1` 在第二遍**之前**赋值，避免续跑
   时用的还是旧 next_id。

### 7.4 验收（命令与实测）

见本轮报告：`make build` / `make lint-size` / `make notify-selftest` /
`make tui-selftest` / `make e2e-sub-detach`（A+B）/ `make e2e-sub-esc` /
`make doc-audit` / `make doc-cover`。红对照两轮：① F2 判定临时改回
「一律不续」⇒ B 腿在新工人不存在 / `resume_reqs==0` 上红；② 去掉
handoff/end 去重 ⇒ 第二次 `--continue` 又续一个（`resume_reqs` 继续涨 /
handoff 两条）。恢复后两轮都绿。
## 8. F1/F2 复核补丁（监工复核出来的两个真坑）

### 8.1 补丁 1：`deleg_resume_scan` 末尾把 `next_id` 改小了（撞编号）

现场：`deleg_spawn` 用 `t.next_id` 定编号并在成功后 `t.next_id = wid +% 1`；
F2 让 `deleg_resume_scan` 的第二遍**会 spawn**。函数开头第一遍算出的 `maxid`
是「扫描开始时日志里的最大 id」，**不含这次新 spawn 的 id**，而函数末尾那句老
代码 `t.next_id = maxid +% 1;` 又把 spawn 推到的 `nid+1` 改回 `maxid+1`。

后果（实测）：旧工人 id=1 → `maxid=1` → 第二遍 `next_id=2` → 自动续跑出 sub-2
并 `next_id=3` → 末尾改回 2 ⇒ 用户回来再派一个新工人拿到 **id=2**，与自动续跑
的那个撞同一个 `workers/sub-2` 目录、同一个 `/watch`（result 互相覆盖、编号链
断）。

修法（只抬不降，就在末尾那一处）：

```uya
const floor: i32 = maxid +% 1;
if t.next_id < floor {
    t.next_id = floor;
}
```

验收（e2e `--leg b` 的 C 腿）：等自动续跑出来的 sub-2 把 result 写到
`STATUS: DONE`，**在同一个会话里**再派一个新任务（假网关独立标记
`PARENT2_TASK`/`MARK2`，判据见 `testdata/mock_gateway_detach.py` 文件头），
断言 ① 新工人拿到 **id 3**（`subagent/start` 的 `"id":3` 事件 +`workers/sub-3`
目录 + 该 result 含 `STATUS: DONE`）；② `workers/sub-2/result` 内容一字不变。
红对照：末尾改回 `t.next_id = maxid +% 1;` → 新工人拿 2、sub-2 的 result 被
覆盖，C 腿当场红。

### 8.2 补丁 2：detach 之后工人卡在浮层里永远等不到回答（F1 遗留）

F1 让 worker 在键盘通道 HUP 之后不再把「读不到键」当成「用户要停」，
`tui_poll_keys` 在 `tui_keys_dead()` 之后一律返回 0（并把 timeout 睡掉）。
但**等用户回答**的那几条循环不认这个状态：`tui_decide_wait`
（`src/term/tui/diff.uya`，confirm / ask / reader / input 四档浮层共用）只认
`g_tui_quit` / `g_tui_interrupt` / headless done，`ask_tui_line`
（`src/tools/askuser.uya` 的 TUI 输入行回落通道）同理。工人 detach 之后一旦走到
审批 / ask 浮层就永远等下去（每圈只睡 50ms，不烧 CPU，但回合不结束、槽位不
释放、result 不写 —— 用户回来看到一个活着的僵尸）。

修法：两条循环里各加一条 `tui_keys_dead()` 判据，语义**保守收口** ——
没人能回答 ⇒ 当作「没批准 / 没回答」返回 0（审批侧据此 fail closed，ask 侧回
的是 dismissed 那一句），回合以一次明确的工具失败 / 取消结束，照常写 result
退出；下次 resume 时 F2 会把它当「没做完」自动续跑。
`tui_poll_keys` 本身与 F1 的那几条判据一个字节都没改；主 TUI 路径
（`tui_keys_dead()` 恒假）行为不变。

验收：`make tui-selftest` 的 `tui-deleg-detach` 轮 F 段（真 HUP 管道 → 开一张
审批浮层 → `tui_decide_wait` 必须立刻返回 0 + 浮层收掉 + 没交出结果，且耗时
< 1s）。红对照：撤掉那条判据 ⇒ 该段立刻红（失败模式见 §9）。

### 8.3 D 腿：退出时工人还在跑 → `--continue` 必须**认领**（F2 `alive` gate 的端到端证据）

§7.2 真值表第 6 条是 `BUSY`（同 sid 有活着的槽位 ⇒ 只认领、不续跑），
`deleg_resume_scan` 里对应的是那句 `alive` 探活：`kill(pid, 0)` 成功且
starttime 对得上 ⇒ 只登记 RUNNING + 入队一条「已认领，仍在运行」，**不 spawn**。
在此之前这条 gate 只有单测（真值表 + 扫描夹具），没有真 TUI 的端到端证据；
而用户原话里更常见的现场恰好是这一半：**退出时工人还在跑，人很快就
`--continue` 回来了**。认错这一半的代价是「多出一个重复工人」：两个进程写同一个
sid、同一个 `<dir>/result`，`/watch` 也分不清谁是谁。

装置（`make e2e-sub-detach` 的第四条腿，`testdata/pty_drive_detach.py --leg d`）：
用**独立 workspace + 独立假网关**（计数器从 0 开始，不被 A/B 污染）。剧本：

1. 父代理派工人 → 工人跑到那条慢 bash（`sleep 15`）→ 父代理那一轮收口；
2. ctrl+d → 退出码 0 + `subagent/detach` 事件落盘；**退出那一刻**断言工人还活着
   （A 腿判的是「2 s 后仍活着」，D 腿必须更早，否则现场已经变成 A/B 那两条腿）；
3. 立刻 `--continue`（新 PTY、同 workspace / agent-home），断言**认领**：
   * 父会话日志/屏上出现「已认领，仍在运行」，假网关收到一发 parent-claim
     （`parent_claim_reqs == 1`）；
   * 父会话日志**没有** `subagent/handoff`、也没有第二条 `subagent/start`
     （不许出现 `"id":2`；父层 start 事件恰好 1 条）；`resume_reqs == 0`；
   * 真进程：认领来的工人**不是**新 TUI 的子进程（主进程一退出它就被 init
     收养），所以判据是「全局只有一条 `bash -c sleep N && echo …`」+「它仍在
     原工人的子树里」+「新 TUI 的子树里一个工人都没有」。这三条**边等认领
     通知边采样、取峰值**（`max_sleeps`）：只测「等完之后那一刻」会漏 ——
     两条 `sleep 15` 到那时都已经跑完了；
4. 原工人跑完写 `workers/sub-1/result`（含 `STATUS: DONE` / `CHILD-DONE-OK`）；
5. 完成通知把监工自动叫醒：假网关收到一发带「[子代理完成] sub-1」的请求
   （`parent_done_reqs == 1`）、屏上出现 `PARENT-WOKE-OK`，且这条通知在父会话
   日志里**只出现一次**（`done_note_count == 1`，去重）；再 ctrl+d ⇒ 退出码 0。

实测（本机，绿）：`elapsed_secs ≈ 17.2`，判据全绿（节选）——
`alive_at_exit=True`、`claim_note=True`、`claim_ok_seen=True`、
`parent_claim_reqs=1`、`handoff_count=0`、`start_count=1`、`start_id2=False`、
`resume_reqs=0`、`resume_done_reqs=0`、`max_sleeps=1`（认领窗口峰值）、
`sleep_in_orig=True`、`new_tree_worker=None`、`result1_has_done=True`、
`parent_done_reqs=1`、`done_note_count=1`（完成通知只一次）、`exit2_code=0`。

红对照（实测）：把 `deleg_resume_scan` 里那段探活临时短路成 `alive = false`
（即「不看工人是否还活着」）、重编 ⇒ D 腿 **16 条 FAIL**，全指向「又续了一个
工人」：`claim_note=False` / `claim_ok_seen=False` / `parent_claim_reqs=0`
（认领通知整条不出现）、`handoff_count=1`（多了一条 handoff）、
`start_id2=True` / `start_count=2`（父层多了一条 `subagent/start`）、
`resume_reqs=2` / `resume_done_reqs=1`（续跑请求真的打进来了）、
`max_sleeps=2`（认领窗口里同时跑着两条 `sleep 15`）、`sleep_in_orig=False`、
`new_tree_worker=<pid>`（第二个工人挂在新 TUI 的子树里）、
`orig_worker_alive=False`、`parent_done_reqs=0` / `done_note_count=0`
（原工人的完成通知再也不会来了）。耗时 `≈150.2s` —— 认领通知永远不会出现，
D 腿是等满 deadline 才报红的（不是假挂：每段都有截止时间）。恢复探活后重跑
`make e2e-sub-detach` ⇒ A/B/C/D 四条腿全绿。

### 8.4 后续（P190）：认领来的工人标签必须是 TUI pane

§8.3 的认领只重建了记账：工人原来那对 PTY 的 master 随旧父进程退出一起没了，
新父进程 `d.pty = -1` ⇒ 工人标签停在 `ATAB_K_LOG`（读会话日志的日志级正文），
不是工人自己的 TUI。用户原话：「顺便修复，恢复工人会话后，不是tui模式」。
修复是「文件会合 + 新 PTY 接管」（工人自己 `open` 新从设备并重新进 TUI），
设计/不变量/验收见 `docs/worker-claim-tui-reattach-design.md`；D 腿也补了
「切到工人标签，屏上是工人 TUI（`Build` chip + `shift+拖选` 提示）」的断言。

## 9. F 段的失败模式（「挂住」改成一定自己收口并报红）

§8.2 那条 F 段原来在自测**主进程**里直接调 `tui_decide_wait`：补丁被撤掉时它
不返回 ⇒ 整轮 `make tui-selftest` 挂在那里，只剩 `timeout` 的 exit=124，看不出
是哪条红了。「挂住」比「假绿」更难查 —— CI 挂起时一行 FAIL 都没有。

改法（`src/selftest/st_deleg_detach.uya`）：整段搬进 `sys_fork()` 出来的子进程。
子进程按顺序做完「真 HUP 管道 → 开审批浮层 → `tui_decide_wait`」，把结论装进
**退出码**（0 = 全对；1 = 没置上 keys_dead；2 = 浮层没开起来；3 = 返回值不是 0；
4 = 浮层还开着；5 = 没人回答却交出结果；6 = 耗时 > 1s；9 = 建不出管道）。
父进程用 `waitpid(WNOHANG)` + 10ms 小睡做**有截止时间**（2s）的等待：

* 子进程按时退出 ⇒ 按退出码翻成一句 FAIL 文案（`tuis_dd_fail_text`）；
* 超过 2s 还没退 ⇒ `SIGKILL` 并报
  `F：keys_dead 之后浮层等了 >2s（判据不在循环里）`；
* 子进程被信号带走（`st & 127 != 0`）⇒ 也报红，别把崩溃读成绿。

两条实现上的坑（代码注释里各有一份）：

① 子进程复位只能做 TUI 那一套，**不能**调 `tuis_dd_reset` —— 它内部的
`tuis_tasks_clear` 会走 `jobs_free` / `deleg_free`，那是真的 `sh_kill_tree`；
fork 出来的副本杀的是**同一批真 pid**，会带走父进程正在跑的后台任务 / worker。
② 子进程先 `tui_child_detach()`（清掉继承来的终端与键盘状态），再置 F 段自己
的状态（`g_tui_on` 真、headless 假、key_fd = 那条真 HUP 的管道）。

红对照（实测）：把 `tui_decide_wait` 里那条 `if tui_keys_dead()` 注掉、`make
build`，再跑 `timeout 240 env UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent
--selftest` ⇒ **1m41s 自己退出**（exit=3，不是 124），并打印
`selftest[tui-deleg-detach] FAIL: F：keys_dead 之后浮层等了 >2s（判据不在循环里）`
＋ `SELFTEST TUI FAIL`；恢复补丁重编 ⇒ `SELFTEST TUI PASS`（2m12s，与改动前
同量级）。
