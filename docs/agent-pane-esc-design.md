# 工人 pane 的裸 Esc：回到 main，不断工人（P160）

状态：已被 P163 取代（见 docs/worker-esc-stop-resume-design.md）—— 本文件仅作
P160 的历史记录，下文的口径**全部已撤销**。
起因：用户报「修复切换到工人 tui 时，esc 直接把工人中断的问题」。

## 1. 现象与根因（P160 当时）

> 以下现象与链路是 **P160 之前**的行为，P163 已撤销本节依据的修法：现在工人
> pane 的裸 `Esc` **原样转发**给工人（停本回合），不再当视图键。

切到子代理（工人）的 TUI 标签后按一下 `Esc`，工人的当前回合当场被中断。

链路（全部在已有代码上核实过）：

1. 活动标签带 pane 时，`tui_poll_keys` 把键盘字节整批交给
   `term/tui/panein.uya`（`panein_feed`），父层键状态机不参与；
2. `panein_byte` 见 `0x1b` 先进「可能是鼠标序列」的 pending
   （`panein_mouse_put`），40 ms 内没有后续字节就由 `panein_mouse_stale`
   → `panein_mouse_raw` 把这一字节**原样**写进 pane 的写队列；
3. `pane_flush` 把它写进工人的 PTY master；
4. 工人自己那套 TUI 收到 `Esc`：`hook.uya` 的 `TUI_K_ESC` 分支在
   `g_tui_run != TUI_RUN_IDLE` 时置 `g_tui_interrupt` ⇒ **中断本回合**。

所以「看工人」的视图键，被原始字节转发变成了「叫停工人」的信号。
USER 终端（`/tty` 的 `$SHELL`）不在此列：vim/htop 那类程序需要裸 Esc。

## 2. 当时的口径（P160 定死，已被 P163 撤销）

> 下表是 P160 定下的口径，**已全部撤销**：工人 pane 的裸 `Esc` 现在原样写进
> 工人 PTY（工人自己中断本回合），离开工人视图改用 `Ctrl+B n/p`、点标签条或
> `/tab main`。保留此表只为解释 P160 当时改了什么。

活动 pane 是 **工人**（`Pane.kind == PANE_K_AGENT`）时（**已撤销**）：

| 输入 | P160 当时的行为（已撤销） |
|---|---|
| 裸 `Esc`（40 ms 内无后续字节） | **不转发**；回 `main` + 一条提示（见 §3） |
| 连按两次 `Esc`（同一个 pending 窗口 / 同一次 read） | 只回一次 `main`；两个字节都不进工人 |
| `ESC [` / `ESC O` / `Alt+键` / 鼠标序列 | 照旧逐字节转发（序列里的 Esc 不是裸 Esc） |
| `Ctrl+C` | 照旧转发（明确的终端信号；叫停入口仍是 `/stop sub-N`） |

活动 pane 是 **USER**（`tty-N`）或没有 pane（main）时：行为**一律不变**。
裸 `Esc` 仍原样到用户 shell；main 上的 `Esc` 仍按主界面语义（中断/清选区/清输入）。
这条与 P163 一致，未撤销。

## 3. 当时的实现落点（P160，已在 P163 删除/回滚）

> 历史记录：`panein_agent_active()`、`PANEIN_ESC_NOTICE` 与第 ⑦ 条不变量
> 已在 P163 删掉，`panein_mouse_stale` 恢复「裸 `Esc` 照旧转发」。

只改 `src/term/tui/panein.uya`（显示层的输入分流就在这里，不新增文件）：

* 新增 `panein_agent_active()`：活动 pane 非空且 `kind == PANE_K_AGENT`；
* `panein_mouse_put`：pending 恰好是 `[ESC]` 且新字节又是 `ESC` 时，丢掉前一个
  （第二按是新一次超时的开头）—— 两次按键只回一次 main，且一个字节都不进工人；
* `panein_mouse_stale`：超时后 pending 仍是单个 `ESC` 且活动 pane 是工人时，
  清 pending → `tabsbar_show_main()` → `betui_add_notice(PANEIN_ESC_NOTICE)`，
  不调 `panein_mouse_raw()`；
* 文件头注释补第 ⑦ 条不变量与 `entry`（notice）依赖。

不在 `hook.uya` 加分支：那里 `tabsbar_pane_active()` 时本来就早返回
（不落实裸 ESC），pane 内的 Esc 语义只能在 `panein` 收口。

## 4. 判据（`tui-panein` 轮扩段，P160 当时）

> 历史记录：这几条断言在 P163 已按新口径改写（裸 `Esc` 必须正好 1 字节进
> 管道、活动标签不动），见 worker-esc-stop-resume-design.md §4.1。

1. AGENT pane：`panein_feed("\x1b")` → 60 ms → `panein_sync()`：
   - 管道里 **0 字节**（修前是 1 字节 `0x1b` ⇒ 这条会红）；
   - `tabsbar_active() == 0`（回 main；修前仍是工人 id）；
   - `panein_want() == false`（下一拍键不再进 pane）。
2. AGENT pane：`"\x1b\x1b"` 一次喂完 → 超时后回 main 一次、管道 0 字节。
3. AGENT pane：`"\x1bx"`（Alt+x）→ 管道正好两个字节、仍停在该标签
   （序列不被误伤，这条同时防「一刀切拦掉所有 Esc」）。
4. AGENT pane：`"\x1b[A"`（方向键）→ 原样转发（既有 A 段已覆盖，保留）。
5. USER pane：`"\x1b"` → 超时后原样进管道、活动标签不动（既有鼠标段的
   「裸 Esc 还给 pane」断言迁到这里）。
6. 零标签 / main：行为不变（既有 D/F 段覆盖）。

防假绿：把 `panein_mouse_stale` 的新分支临时注释掉，断言 1/2 必须当场红
（管道出现 `0x1b`、活动 id 仍是工人）。

## 5. 边界与风险（P160 当时，已随 §2 撤销）

* **40 ms 的判据**沿用现有鼠标 pending 窗口：终端把 `ESC [ A` 切段时，
  后续字节仍会在窗口内到；真超过 40 ms 的残片会被当裸 Esc 并回 main
  （本地终端实测不会；这是拿「安全」换掉一个不现实的边界）。
* 回 main 之后**再按一次 Esc** 是 main 的 Esc（可能中断主代理的本回合）——
  这是视图已经切走后的正常语义，不再归本修复管。
* 工人自己的浮层/交互里若需要 Esc（例如取消它自己的选择器），P160 当时从父层
  不再转发，父层按 Esc 的语义是「离开工人视图」（**已撤销**：P163 后裸 `Esc`
  原样进工人，工人的浮层/交互能自己吃 `Esc`）。
* `--tui-demo` 零 pane 路径一个字节都不动（新分支要求 `panein_agent_active()`）。

## 6. 验收命令

```bash
rm -rf build && make build
make check
make tui-selftest        # 含 tui-panein 轮
make lint-size
make doc-cover
make doc-audit
```

## 7. 验收记录（P160）

* `rm -rf build && make build` / `make check` / `make tui-selftest` /
  `make lint-size` / `make doc-audit` 全绿（`selftest[tui-panein] ok`、
  `SELFTEST TUI PASS`）。
* 防假绿：把 `panein_mouse_stale` 的新分支临时停掉重编，`tui-panein` 当场
  7 条红（工人管道出现 `0x1b`、活动 id 仍是工人、`panein_want` 仍为真、
  连按两次有字节漏进工人）；USER 的「还给 shell」与 `Alt+x` 两条**不红**
  （证明没有一刀切）。恢复后全绿。
* `make doc-cover` 的两处红（`agent/workflow.uya:720`、
  `selftest/tuis_hint_caret.uya:240`）是既有欠账，本轮未动这两个文件。