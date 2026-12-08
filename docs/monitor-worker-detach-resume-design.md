# 监工 worker：我退出 agent 后 worker 不许半途死掉，恢复会话后要自动接着干

状态：**F1 已实现**（见 §6 实现记录）；F2（恢复会话自动续跑）待实现（2026-12 用户现场）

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

### 3.2 F2（agent/deleg_persist.uya，必要时新分片文件）

- `deleg_resume_scan` 的「已死」分支加一道判定（新函数，≤100 行）：
  - 没有 `subagent/end`（扫描第一遍已经收好 `ended` 集合，这条天然满足）；
  - `kind == SUB`（ralph 每轮全新，不续）；
  - `sid` 非空；
  - 没做完：`<dir>/result` 缺失 / 空 / 全文没有 `STATUS: DONE`。
- 满足 ⇒ 走 `send_message` 同一套续跑：同 sid + 固定提示词 + `notify_bg`，
  返回新的槽位；同时写一条 additive 事件 `subagent/handoff`
  （`from` 旧 id、`to` 新 id），让**下一次 resume 不再重复续跑同一条链**。
- 固定提示词（不可断的英文/中文都行，但要说清三件事）：
  上一回合被主进程退出打断；会话已恢复；先读现场（清单/改动/日志）从停下的
  地方接着做，别从头重做；报告契约照旧。
- 同一 sid 单写者：续跑前必须探活（活着的走「认领」，不 spawn）。
- 槽位不够 / `--no-save` / 探活不可信：按现状保守处理，不续跑（写清原因）。
- 每次 resume 的自动续跑条数受 `DELEG_MAX` 约束，不许把槽位打满到新任务
  派不出去（保留至少 1 个空槽，或按现有 reclaim 口径）。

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
- 红对照：老树（现状）上 A 的「工人仍活着」当场红，B 的续跑请求永不出现。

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

### 6.5 留给 F2（**本轮没做**，别当成已修）

* `deleg_resume_scan` 仍然只把「已 detach 且已死」的槽位结算成 DONE（读 result /
  回退会话日志最后一条 assistant 正文），**没有**「没做完就自动续跑」的分支。
  所以 F1 只保证「这一回合跑完」；真正被中途杀掉的工人（崩溃 / SIGKILL /
  本机掉电）仍旧要人再推一句。
* 判别「没做完」的判据（result 缺失 / 空 / 没有 `STATUS: DONE`）与
  `subagent/handoff` 去重事件都还没写。