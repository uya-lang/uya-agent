# 认领工人「未接管前显示日志正文」（P191）设计

用户原话：**「恢复会话，没有显示」**。

## 1. 现场与根因

P190（`docs/worker-claim-tui-reattach-design.md`）让认领活着的工人时父进程新开一对
PTY，把从设备路径写进 `<worker dir>/attach`，工人下一次泵（`tui_poll_keys` 的
`g_tui_keys_dead` 分支）自己 `open` 从设备并 `tui_term_enter` 重画。
**P193 补记**：工人每拍 `tui_poll_keys` 都试 `tui_reattach_try()`，不再依赖
`g_tui_keys_dead`（旧 master 可能被继承 fd 攥着，HUP 永不到来），见
`docs/worker-claim-tui-reattach-design.md` §7。

问题：父进程一认领就 `atabs_pane_ensure` 建出 `ATAB_K_AGENT` 的 pane，而 pane 的
emu 网格要等**工人接管后写来第一批字节**才有内容。中间这段窗口里：

- 显示层看到 `pane != null` ⇒ 活动标签整块画 pane 的网格（空网格）⇒ 标签条以下
  **一片空白**，标签条底部还写着 pane 态的 `shift+拖选 = 原生选择`；
- 工人若是**老二进制**（升级前派出去的工人，没有 P190 的 `tui_reattach_*` 代码）或
  一直卡在非泵点，`attach` 文件永远没人消费 ⇒ 这块空白**永远**不会自己好
  （P190 设计 §5 只写了「标签先空着」，没写它可能是永久空白）。

### 1.1 复现（真现场）

- 用户 05:29 在 c6os 恢复监工会话 `session-b232d6f7…`（`--continue`）：
  日志 seq 12487 有 `subagent/detach id=123 pid=3774894 sid=session-58b0da71…`，
  认领成功（`bg/notify` 有「[监工] sub-123 已认领，仍在运行」），
  `workers/sub-123/attach` 落盘但**从未被消费**（工人 3774894 跑的是
  `/home/winger/.local/bin/uya-agent (deleted)`，P190 之前的二进制）；
- 父会话日志在 05:29:58 与 05:31:20 各有一条 `goal/idle gate=keyboard` ——
  正是用户 `Ctrl+B n` 切到 sub-123 标签、又 `Ctrl+B p` 切回主标签的那两下；
- 本机夹具复现（同一份日志的副本，把 detach 事件改指向一个活着的 `sleep`）：
  `--resume` 后主屏正文正常（回放 + 子代理面板），`Ctrl+B n` 之后整屏只剩
  `main [sub-123: Chrome：EXPORT_MAX 提升并重跑拿… ● ×]   shift+拖选 = 原生选择`，
  正文区全是空格 —— 这就是「恢复会话，没有显示」。

**不是**主屏回放的问题：`--resume` 的回放、标题、任务条、子代理面板在本机都能
显示（3.5 MB / 11 MB / 2.3 MB 三份日志都验过）。

## 2. 方案：pane 收到第一个字节之前，标签仍按日志级正文显示

不杀工人、不重试认领、不动 P190 的会合协议与 D 腿不变量；只改**显示层拿到的
pane 指针**：pane 照建（要读 master 才能知道工人接管了没有），但**没收到过字节
的 pane 不交给显示层**，标签继续按 `ATAB_K_LOG` 的日志级正文显示（P190 之前的
行为：读工人自己的会话日志，实时更新）。第一个字节到达（工人接管后的
`tui_term_enter`）那一刻，标签升级成 `ATAB_K_AGENT`，整块切到 pane。

改动集中在 `src/agent/ag_tabs.uya`：

1. `atabs_pane_ensure`：建出 pane 之后**不再**把 `kind` 置成 `ATAB_K_AGENT`
   —— `kind` 保持 `ATAB_K_LOG`。`a.pane != null && a.kind == ATAB_K_LOG` 就是
   「已建 pane、还没收到第一个字节（隐藏态）」。
2. `atabs_push_tui`：`kind == ATAB_K_LOG` 时推给显示层的 `pane` 是 `null`
   （`body` 仍是 `&a.w.rendered`）—— 显示层据此画日志正文、底部提示仍是
   「输入仍发给主代理」，键盘也不进 pane（`tabsbar_active_pane()` 为 null）。
3. `atabs_drain_pty`：`pane_read` 的 `got > 0` 时（与 `deleg_pty_hold_drop`
   同一处）：若 `a.kind == ATAB_K_LOG` ⇒ `a.kind = ATAB_K_AGENT`、
   `g_atabs_changed = true`、记 `promoted`；本拍末尾与 `created` 一起
   `atabs_push_tui()` + `tui_mark_dirty()`（立刻切到 pane，不等 1 Hz 对账）。
4. `atabs_pump_active`：早退条件从 `a.kind != ATAB_K_LOG || pane != null` 改成
   `a.kind != ATAB_K_LOG` —— 隐藏态的标签要继续读工人的会话日志（这正是用户
   要看的内容）。
5. `atabs_oldest_body` / `atabs_drop_body`：同样去掉 `pane == 0` 的限制
   （隐藏态标签的日志正文也参与 2 MiB 上限的回收；活动标签照旧不动）。
6. **不动** `atabs_auto_close`：它仍只收 `kind == LOG && pane == null` 的终态标签；
   隐藏态标签（`pane != null`）的收口走 `atabs_drain_pty` 的 `atabs_pty_settled`
   那条路（宽限一拍 → `deleg_pty_close_id` + `atabs_closed_add` + `atabs_remove`），
   不会漏关 `d.pty` / `d.pty_hold`。

新派生的工人（`deleg_spawn` 走 `deleg_tui_pty`）同样是「先隐藏、第一拍读到字节
就升级」：它的 `tui_term_enter` 在 fork 之后立刻写出，第一个 tick 就升级，行为与
今天一致；即使没升级，显示的也是同一个标签的日志正文（不是空白）。

## 3. 不变量（不可破）

1. **P190 / D 腿**：认领不变量（`claim_note`、`handoff_count=0`、`start_count=1`、
   `resume_reqs=0`、`max_sleeps=1`、`sleep_in_orig`、`new_tree_worker=None`、
   `parent_done_reqs=1`、`done_note_count=1`）逐条不变；工人接管后标签仍是它自己的
   TUI pane（`claim_tab_pane` / `claim_tab_hint` / `claim_tab_back` 照绿）；
2. **F1**：detach 后工人不因键盘 HUP 收工；`g_tui_keys_dead` 粘性不变；
3. **pane 所有权**：pane 的生命周期仍在 agent 层（`atabs_free_slot` 释放，
   显示层只持指针）；隐藏态只是**不推指针**，不新开/不延迟释放任何 pane 或 fd；
4. **旧语义**：没有任何 PTY 的标签（headless 工人）行为逐字节不变；
5. **P189**：标签条 / 溢出下拉 / 浮层逐字节不变（本改动不碰 `term/tui/`）。

## 4. 验收

- 新 selftest（接进 `src/selftest/tuis_ptytab.uya` 的 D 段同族，不新起文件）：
  - 造一条 `DELEG_RUNNING` 槽 + 真 `pty_open`（**从设备留在父进程手里**、先不写
    任何字节）→ `atabs_create` → 断言：pane 已建（`atabs_pane_count()==1`）、
    但标签**不是** pane 态（切到该标签后 `tabsbar_pane_active()` 为假、屏上是
    日志级提示「输入仍发给主代理」）；
  - 父进程往从设备写一帧（`\x1b[Hhello`）→ `atabs_drain_pty()` → 断言标签升级成
    pane 态（`tabsbar_pane_active()` 为真、`shift+拖选` 提示、网格里有 `hello`）；
  - 负向：一直不写字节的槽位（工人没接管）标签停在日志级正文、不被 EOF / 自动
    收口误删；槽位结算后按 `atabs_pty_settled` 两拍收口并放掉 `d.pty`。
- `testdata/pty_drive_detach.py` D 腿（`make e2e-sub-detach`）：既有断言逐条不变。
- 命令：`make build`、`make lint-size`、`make doc-cover`、
  `UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent --selftest`、`make e2e-sub-detach`。

## 5. 风险

- 老二进制工人永远不接管：标签永久停在日志级正文（P190 之前的行为）——
  看得见工人在做什么，而不是空白；工人跑完仍按既有口径收口。
- 新派生工人有一拍（≤1 个 tick）是日志级：正文为空、底部是主代理提示，
  标签非活动时完全看不见；活动时下一拍即切 pane。
- 隐藏态 pane 的 emu 网格与普通 pane 一样占内存（`atabs_pane_count` 计数不变），
  `atabs_clear_all` / 收口路径照旧释放。

## 6. P194 补记：日志级正文隐藏 /watch 标记行

**现场**：恢复会话后，认领工人未接管前的标签正文（P191 的 `ATAB_K_LOG` 日志级
显示；headless / 孙代理标签也永久走这份正文）里出现 `[step 1]`、`[turn 开始]`、
`[started · …]` 这类 /watch 标记行，用户把它当成「工人回话」报了回来。**根因**：
标签正文与 /watch 浮层共用 `watch_render_event_w`，`watch_ev_mark` 会把
`turn/start`、`turn/end`、`step/start`、`subagent/start` 渲染成方括号标记；而
/watch 本身明确要求保留这些标记（`make e2e-watch` 断言 `[step]` 仍在），不能
直接删。

**修法**：`Watch` 新增 `hide_marks: bool`（`watch_empty()` 复位为 false），用
`watch_set_hide_marks(w, v)` 打开；内部渲染按它跳过四类标记事件（事件照旧被消费、
不往 `rendered` 追加字节），`[已结束 · …]` 与 `[轮次切换]` 保留。`ag_tabs` 的
`atabs_pump_active` 在每次 `watch_begin` 之后置 true（重播种同样生效，
`watch_retarget` 保留开关）；/watch 浮层与 CLI 入口默认 false，渲染逐字节不变。
**自测**：`tuis_tabs.uya` 的 F1 参考改用标签模式并补一条默认模式仍含
`[step 1]` 的断言；新增 `tuis_tabs_marks_case` 用含四类标记 + 助手正文 + 工具行
的夹具，断言标签正文/屏幕不含 `[step `、`[turn `、`[started`，而默认 Watch 仍
产出四类标记。
