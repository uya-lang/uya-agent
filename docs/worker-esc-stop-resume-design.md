# 工人 Esc：停本回合 + 输入「继续」接着跑（P163）

状态：已实现并验收（P163，验收记录见 §6）
用户口径（原话）：「修复工人esc不能停止执行的问题」+「用户输入继续工人的执行可以继续」。

## 1. 现状（两个事实叠在一起）

1. **P160 把工人 pane 的裸 `Esc` 拦成了视图键**（见
   [agent-pane-esc-design.md](agent-pane-esc-design.md)）：活动标签是工人
   （`Pane.kind == PANE_K_AGENT`）时，`term/tui/panein.uya` 的 pending 超时分支
   **不转发**这一个字节，父层切回 `main` 并留一句提示。工人那套 TUI 收不到
   `Esc`，所以 Esc 停不了工人的执行。
2. **工人是「一次性」TUI**（`src/agent/deleg_tui.uya` 的 `deleg_tui_round`）：
   跑完一个 `agent_turn_loop` 就 `agent_session_close` + 写 result + `sys_exit`。
   被 `Esc` 打断（`AGENT_INTERRUPTED`）也是同一条收尾 —— 即便把 `Esc` 转发回去，
   工人也只是「回合停了 → 进程没了」，没有任何机会接着跑。

两条合起来就是用户看到的：**工人标签页里按 Esc，既不停执行，也没法再继续。**

## 2. 口径（这次定死）

| 场景 | 行为 |
|---|---|
| 工人标签页、裸 `Esc`（40 ms 窗口内无后续字节） | **原样写进工人 PTY** ⇒ 工人自己中断本回合（撤销 P160 的 ⑦） |
| 连按两次 `Esc`（同一个 pending 窗口 / 同一次 read） | 两个字节都转发（第二下落在工人的 IDLE 态＝清输入行） |
| `ESC [` / `ESC O` / `Alt+键` / 鼠标序列 | 照旧逐字节转发（序列里的 `Esc` 不是裸 `Esc`） |
| USER 标签（`tty-N`）与 `main` 上的 `Esc` | 一个字节都不变 |
| 工人被 `Esc` 中断之后 | **进程不退出**；转录留一行提示；进入等输入状态 |
| 等输入时用户敲一行 + Enter（「继续」就是一条普通输入） | 该行作为新的 user 消息进**同一份历史 / 同一个会话**，开新回合 |
| 等输入时 ctrl+c 两次 / `/exit` / `/quit` | 收工：写 result + 退出（父层按原路径结算） |
| 工人回合**正常**收口（`AGENT_OK` / 截断 / 其它错误） | 与今天完全一致：写 result + 退出 ⇒ 父层完成通知 |
| headless 工人（无 TUI / 自测 / 孙代理） | 与今天**逐字节一致**（等待分支只在 TUI 跑法里） |

**离开工人视图不再是 `Esc`**：用 `Ctrl+B n/p` 切窗口、点标签条、或 `/tab main`。

等输入时留在屏幕上的提示（e2e 与自测共用这一句，改它与改测试是同一件事）：

```
(已中断：输入「继续」接着跑 · ctrl+c 两次退出)
```

## 3. 落点

### 3.1 输入分流：`src/term/tui/panein.uya`（撤销 P160）

* 删 `panein_agent_active()`、`PANEIN_ESC_NOTICE`、`panein_mouse_put` 里的
  「连按两次只留一个」去重、`panein_mouse_stale` 里的视图键分支；
* 头注释的不变量 ⑦ 改写为「裸 `Esc` 照旧转发（工人要靠它停回合）」；
* 依赖表去掉不再引用的 `term/tui/entry`（`betui_add_notice`）与
  `tabsbar_show_main`（若本文件再无别的调用）。

不改 `hook.uya`：工人 pane 活动时父层本来就不解码按键，`Esc` 的语义只能在
`panein` 收口。

### 3.2 工人侧：`src/agent/deleg_tui.uya`（回合不再一次性）

`deleg_tui_round` 改成多回合：

* 历史 `h` **跨回合保活**（与主 TUI 的 `agent_run_tui_body` 同一个形状），
  不再每回合 `agent_history_begin` / `agent_session_close`；
* `agent_turn_loop` 收口时看返回码：
  * `AGENT_INTERRUPTED`：`agent_tui_turn_done()` 之后**不写 result、不退出**，
    打上面那句提示，进入等输入循环；
  * 其它：照旧 `agent_session_close` + 写 result + 退出；
* 等输入循环（新函数）：`tui_poll_keys(80)` + `tui_tick(tui_now_ms())` +
  `tui_render()`；`tui_quit_wanted()` 为真 ⇒ 收工（写 result 后退出）；
* 收到非空行 ⇒ `agent_push_user_with_imgs` + `agent_log_user_att` +
  `tui_add_user` + `agent_echo_imgs` + `tui_interrupt_clear()` +
  `tui_set_run(TUI_RUN_THINK, …)` ⇒ 再跑一次 `agent_turn_loop`；
* `/exit` / `/quit` 两个词在等输入循环里当退出（别的 `/命令` 一律当输入交给
  模型 —— 工人没有主会话那一整套命令表，别在这里偷偷开一份）；
* SUB 与 RALPH 同一口径：RALPH 的等待仍在该轮自己的会话里；
* headless 路径（`deleg_headless_child`）一个字节都不动。

## 4. 判据

### 4.1 单元：`tui-panein` 轮（改现有 L / L2 段）

1. AGENT pane：`panein_feed("\x1b")` → 60 ms → `panein_sync()`：
   管道里 **正好 1 字节 `0x1b`**（修前是 0 字节 ⇒ 这条当场红）；
   活动标签**仍是** `sub-3`；`panein_want()` 仍为真。
2. AGENT pane：`"\x1b\x1b"` 一次喂完 → 管道 **正好 2 字节**、仍停在该标签。
3. AGENT pane：`"\x1bx"`（Alt+x）→ 管道正好两个字节、仍停在该标签（序列不误伤）。
4. USER pane：`"\x1b"` → 超时后原样进管道、活动标签不动（既有断言保留）。
5. 防假绿：把 `panein_mouse_stale` 的转发临时改回 P160 的「不转发 + 回 main」
   重编 ⇒ 断言 1 / 2 当场红；恢复后全绿。

### 4.2 端到端：新 `make e2e-sub-esc`（真 TUI + 假网关 + PTY 驱动）

假网关 `testdata/mock_gateway_subesc.py`：

* 父代理第 1 发 → `subagent` 工具调用（提示词带 MARK）；
* 工人第 1 发 → `bash` 长命令（`sleep 30`，给中断留窗口）；
* 工人第 2 发（请求体里带「继续」）→ 终答 `CHILD-DONE-OK`；
* 父代理带工具结果那一发 → 终答收口。

驱动 `testdata/pty_drive_subesc.py`：

1. 起真 TUI，等工人标签出现、工人跑到慢 `bash`；
2. `Ctrl+B n` 切到工人标签，发**裸** `Esc`（单独一个字节，后面不跟东西）；
3. 断言：工人**还活着**（PTY 没有 EOF、标签仍在、进程存活）、转录出现
   `已中断`、result 还没写；
4. 打「继续」+ `\r`；
5. 断言：网关收到第 2 条工人请求且请求体含「继续」；工人给出
   `CHILD-DONE-OK`；父层最终收到 `sub-1` 的完成通知；退出码 0。

防假绿：老树（P160 + 一次性工人）上第 3 步就会红（工人进程直接收掉 /
第 2 条请求永不出现）。

### 4.3 回归

```bash
rm -rf build && make build
make check
make tui-selftest
make e2e-sub-esc
make e2e-watch
make lint-size
make doc-audit
make doc-cover
```

## 5. 风险与代价

* **P160 的误触回归**：用户明确要「Esc 停工人」这条语义；离开视图改用
  `Ctrl+B` / 点标签条。P160 的设计文档会被标注为「已被本口径取代」。
* **等输入期间父层仍显示 RUNNING**（不加新状态位）：monitor 的空闲等待指示
  会一直亮。要收口用 `/stop sub-N`，或在工人里 ctrl+c 两次。
* **工人自己的浮层 / 交互现在能吃 `Esc`**（以前被父层拦着）—— 这是把键还给
  工人的必然结果。
* **等输入期间不写 result**：父层完成通知要等下一回合正常收口。这是「停但
  不杀」的代价，也正是用户要的语义。
* 工人等输入时若父层直接退出，工人被 `deleg_free` 收掉（既有退出路径不变）。
## 6. 验收记录（P163）

* `rm -rf build && make build` / `make check` / `make tui-selftest` /
  `make lint-size` / `make doc-audit` / `make doc-cover` 全绿
  （`selftest[tui-panein] ok`、`SELFTEST TUI PASS`、doc-cover 223/223）。
* `make e2e-sub-esc`：`VERDICT: PASS`（4.1 s）—— 判据读数
  `worker_spawned / tab_seen / pane_seen / alive_before_esc / interrupted_seen /
  alive_after_esc = True`、`done_before_resume = False`、`child_done = True`、
  `child_reqs = 2`、`child_continue_reqs = 1`、`child_bash_calls = 1`、
  `stray_reqs = 0`、`note_agents / note_idle = True`、`exit_code = 0`。
* `make e2e-watch`：PASS（回归：正常子代理仍收口退出、`/watch` 仍实时）。
* 防假绿（两处都实测过）：
  * 单元：把 `panein_mouse_stale` 的转发临时改回「不转发 + 回 main」，`tui-panein`
    当场 8 条红（1 字节 / 2 字节 / 标签被切走 / `panein_want` 为假），恢复后全绿。
  * 端到端：在 `deleg_tui_wait_line` 开头临时插一行 `return false;`（模拟「中断后
    不等待」），`make e2e-sub-esc` 四条判据当场红 —— 屏上没有「已中断」、工人进程
    没了、没有 `CHILD-DONE-OK`、网关没有带「继续」的工人请求（`VERDICT: FAIL`）；
    删掉该行恢复后 `VERDICT: PASS`，且 `git diff` 与实验前逐字节相同。
