# V3 实施计划：pane 输入转发 + tmux 前缀 + 窗口列表

状态：V2a 已提交（`4ce71a5`），V2b（`/tty` 用户终端）在 sub-11 手里。本文件只写 V3
的落点与判据，避免下一批 worker 重新摸一遍。

## 1. 目标与不变量

活动标签带 pane 时，键盘**一个字节都不进父层输入行**，而是原样写进 pane 的 PTY
master；`Ctrl+B` 是唯一的父层转义前缀（tmux 口径）：

| 前缀后 | 动作 |
|---|---|
| `c` | `/tty`：新开一个用户 `$SHELL` 标签（V2b 的 `atabs_user_open`） |
| `n` / `p` | 下一个 / 上一个窗口（`tabsbar_cycle` / `n-1` 次） |
| `g` / `w` | 窗口列表浮层（`TUI_OVK_TABS`），全量 + 「＋ 新建终端」 |
| `x` | 关掉活动窗口；用户终端 = 杀进程组 + 收尸 + 删标签 |
| `Esc` / 其他 | 取消前缀，不转发这个字节 |

不变量：

1. **原始字节优先**：转发路径不经过 `tui_key_feed` 的解码（方向键、Alt、粘贴、
   UTF-8 半包都原样到 master）。`Ctrl+B`（0x02）在**任何**模式下都由父层吃掉。
2. **前缀跨 read 边界**：`Ctrl+B` 与下一字节可能落在两次 `read` 里，状态必须跨调用。
3. **不丢写**：master 非阻塞，`write` 返回 EAGAIN 时把剩余字节留在 `Pane.out`，
   下一拍继续；队列上限 256 KiB，超了丢最旧并记一次「输入被截断」。
4. **切换即恢复**：从 pane 切回 main 时把鼠标、光标、键状态恢复；反向切进 pane
   时 `tui_set_mouse(false)`，避免点选落在父层。
5. **关标签不误杀**：关 USER 终端先 `kill(-pid, SIGHUP/SIGKILL)` 再收尸，`pid`
   清零后才 `pane_free`；AGENT 的 fd 归 `Deleg`，只调 `deleg_pty_close_id`。
6. **零标签零影响**：`--tui-demo` 逐字节不变（65021 B）。

## 2. 代码落点

### 2.1 新文件 `src/term/tui/panein.uya`（~250 行）

```
g_pi_prefix: bool          // 刚吃掉 Ctrl+B，等下一字节
export fn panein_want() bool                 // 活动 pane != null || g_pi_prefix
export fn panein_feed(p: &const byte, n: usize) void
export fn panein_reset() void                // 切 main / 自测复位
```

`panein_feed` 逐字节：

* `g_pi_prefix`：
  * `c` → `atabs_user_cmd_open()`（V2b 导出；无 TUI 时回执）
  * `n` / `p` → `tabsbar_cycle()` / `count-1` 次 cycle
  * `g` / `w` → `panein_open_list()`
  * `x` → `atabs_close_active()`（ag_tabs/ag_user 统一收口）
  * 其余（含 `Esc`）→ 只清前缀；
  * 处理完 `g_pi_prefix=false`，本字节**不转发**。
* 非前缀且 `b == 0x02` → `g_pi_prefix=true`，不转发。
* 非前缀且活动 pane → `pane_write(p, &b, 1)`（逐字节也行；能按游程合并更好）。
* 非前缀且 main → `tui_key_feed(&b, 1)`（保持原键机器行为）。

`panein_feed` 只处理**一批**；`tui_poll_keys` 在 `oscin_feed` 之后按
`panein_want()` 分流。`g_pi_prefix` 为真时即使 pane 已被关掉，也要把前缀状态消化
完（`c` 仍可开新终端，`n/p` 切标签）。

### 2.2 `Pane.out` + 写队列（`src/term/pane.uya`）

```
out: Buf            // 待写往 master 的字节（pane_new 里 buf_new(0)）
export fn pane_write(p, src, n) void
export fn pane_flush(p) void      // 非阻塞 write；w>0 drop 前缀；w<0 留到下拍
export fn pane_take_resp(p, out: &Buf) void  // DSR/DA 应答追加到 out 再写回
```

`pane_flush` 在 `atabs_drain_pty` 的 pane 循环里每拍调（读之前/之后都行）。
master 已 `O_NONBLOCK`，`sys_write` 返回 -1 时**不能**当致命错误清空队列：USER
终端的 slave 可能只是暂时满。只有 `p.eof` 才丢弃队列。
`pane_take_resp`：V2a 的 `emu_take_resp` 直接把应答追加到 `p.out`，子进程的
DSR/DA 才不会等到超时（全屏程序初始化会问）。

### 2.3 `src/term/tui/hook.uya`

`tui_poll_keys` 里 `pass.len > 0` 之后：

```
if panein_want() { panein_feed(pass.ptr, pass.len); }
else { tui_key_feed(pass.ptr, pass.len); }
```

并且 `tui_key_flush_esc()` 只在 `!panein_want()` 时调（否则裸 ESC 会被同时落实成
父层 Esc + 转发）。`tui_handle_keys()` 在 `panein_want()` 时跳过（键队列里可能
还有切走前的旧事件；`panein_reset` 里 `tui_key_reset()` 更稳）。

`tui_handle_one` 里 `TUI_K_CTRL_B` 的旧分支（直接 `tabsbar_cycle()`）删除或改为
「前缀已由 panein 处理」；现有 `tui-tabs` 自测要改成 `Ctrl+B` + `n`。
`tui_tick` 的 `atabs_drain_pty()` 已覆盖 pane_flush。

鼠标：`tui_tick` 在活动 pane 变化时 `tui_set_mouse(false/true)`；pane 活动时
`TUI_K_MOUSE_*` 不处理（panein 分流后根本到不了）。

### 2.4 窗口列表

`src/term/tui/overlay.uya` 加 `TUI_OVK_TABS: u8 = 24`。
`panein_open_list` 用 `tui_overlay_list(TUI_OVK_TABS, "窗口（↑/↓ 选 · 回车切 · x 关 · esc）", ...)`，
条目一行一个：`main`、`tty-N`、`sub-N`，活动项前缀 `*`；末尾 `＋ 新建终端（tty）`。

**绘制前提**：`tui_build` 在活动 pane 时第一条分支就 `return`，浮层根本没机会画。
所以 `panein_open_list` 要**先切到 main**（新增 `tabsbar_show_main()`：只把
`g_tabsbar_active` 归 0，不切 pane 生命周期），再开列表；否则列表打开后屏幕还是
pane，用户看不见。切之前记住原来的 active id（`g_pi_prev`）：Esc/取消就切回它；
选中就切到选中项；选中 `＋ 新建终端` 就开新 tty 并切过去。这样列表永远画在
main 的聊天屏上，浮层几何不用为 pane 改。
`ask.uya` 的列表键已有 ↑/↓/Enter/Esc，`x` 需要新增一支（列表型浮层里删当前行并
不关浮层，或直接关活动窗口后关浮层——选后者，简单可证）。

结果收口：`ag_plan_pump` 主循环与 `agent_tui_poll_pending_cmd` 各加
`TUI_OVK_TABS` 分支，调新导出 `atabs_ov_pick(line)`：按行首名字找 id
（`main`/`tty-N`/`sub-N`），`＋ 新建终端` 调 `atabs_user_cmd_open`，认不出给
notice。`set_title` 式的阻塞输入不要用。

### 2.5 关活动窗口

`ag_tabs`/`ag_user` 新增：

```
export fn atabs_close_active() bool
```

* USER：`atabs_user_close(active)`（V2b）；
* AGENT：`deleg_pty_close_id(id)` + `atabs_remove(id)`（顺序同 V2a）；
* main：回执「main 不能关」。

## 3. 自测（新 `src/selftest/tuis_panein.uya`，注册 `tui-panein`）

1. **转发**：`pane_new` + `sys_pipe2`，`panein_feed("abc")` → 读管道 = `abc`；
   方向键 `ESC [ A`、UTF-8 半包 `E4 BD` + `A0` 原样到管道。
2. **前缀**：`Ctrl+B` + `c` 不写管道；`n` 切标签；`x` 关假 USER pane 后计数 0；
   `Ctrl+B` 跨两次 `panein_feed` 仍只吃一次。
3. **写队列**：把管道读端设满/不读，`pane_write` 多次 → `pane_flush` 不崩；
   读空后字节顺序正确；`pane_write` 超 256 KiB 丢最旧且不越界。
4. **应答**：`emu_feed("ESC[6n")` → `pane_take_resp` 后 `p.out` 含 `ESC[1;1R`。
5. **窗口列表**：`panein_open_list` 后 `tui_overlay_kind()==TUI_OVK_TABS`，
   条目含 `main`/`tty-1`/`＋ 新建终端`；`atabs_ov_pick("tty-1")` 切到 -1。
6. **零标签**：`panein_want()==false`，`Ctrl+B` 仍走原键机器（`tui-tabs` 轮改成
   `Ctrl+B`,`n` 后断言 cycle）。

## 4. 验收

```
make build
make lint-size
make tui-selftest        # tui-panein 绿；tui-tabs 的前缀断言改完仍绿
make panel-selftest
env -u UYA_AGENT_PROVIDER make web-selftest
./build/uya-agent --no-dsh-config --tui-demo | cmp - /tmp/demo-before.txt
```

再补一条**真 `/bin/sh`** 的 V4 级断言：`/tty` → 写 `echo hi\r` → 网格出现 hi →
`exit\r` → 标签自动关；`Ctrl+B c` 开第二个终端；`Ctrl+B x` 关正在 `sleep` 的
shell 后 `kill(pid,0)` 失败。真 PTY 端到端归 V4，但 V3 的转发用管道已能逐字节证。

## 5. 风险

* `oscin_feed` 仍在转发路径前面跑：终端应答（OSC 5522/DECRPM）与用户按键同路，
  不能把 `pass` 丢掉；pane 活动时父层不再发查询，保留即可。
* 逐字节 `pane_write` 的写放大：一帧键盘最多几十字节，可接受；粘贴大段时按游程
  追加（`pane_write` 接收整批）。
* `tui_key_reset` 会清掉 submit/interrupt 标志：只在**进入 pane** 和**切回 main**
  时各调一次，不要每拍调（否则 main 的待提交请求会被吞）。
* 窗口列表的 `x` 与「关活动窗口」是两件事：列表里 `x` 关的是**当前活动**窗口
  （与 tmux `prefix x` 同义），不是列表光标那一行；文案要写清。
