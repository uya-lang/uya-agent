# 转录区多标签 v3：内置 tmux（子代理标签 + 用户终端标签）

状态：设计定稿（v2 的日志级渲染作废，保留在
[tui-agent-tabs-v2-design.md](tui-agent-tabs-v2-design.md) 作分析记录）。

用户定案（原话，按时间顺序）：

> 已结束的子代理就应该删除标签，除非再用 `/watch` 查看，要有关闭标签的入口和
> 快捷方式，子代理的输出格式也要和监工的转录显示一样，能实时显示。
>
> 就是要 tmux 式的多路复用模式，还用能直接开 tty。
>
> 把标签区域之外的都当 tmux 的显示区不就简单很多吗。
>
> 我想要自己创建一个可以交互的 tty 和代理没关系的。
>
> 当 tmux 用。

结论：这个功能不再只是「子代理标签」，而是**内置一个 tmux**：

1. **用户终端标签**：用户随时新建一个真 PTY，里面跑 `$SHELL`（或后续的任意
   命令），与 agent 无关；自己敲命令、跑 vim/htop，当成日常终端用。
2. **子代理标签**：子代理在它自己的 PTY 里跑真 TUI；用户可看可打字（steer），
   跑完自动关。
3. 二者是同一套 **pane**：同一种 PTY/终端仿真/键盘转发/resize/列表/关闭，
   顶部 1 行窗口条，其余整块显示区给当前 pane。

## 2. 结构

```
父 TUI（唯一真终端）
 ├─ 顶部 1 行：窗口条（当前 pane + 运行中数量 + 前缀提示）
 ├─ main 标签：父代理原来的转录/状态/输入/面板（原样）
 ├─ pane 标签：每个 pane 一个独立标签 = 一个独立 TTY 会话
 │    ├─ kind=USER：用户 `/tty` / 前缀 c 起的 $SHELL（或命令）
 │    └─ kind=AGENT：task 派生的子代理，跑一轮就退出
 │    其显示区 = 该 pane 的 TUI 屏幕（emu 网格，rows-1 行 × cols 列）
 │    其数据源 = PTY master ← 子进程 TUI（fd0/1/2 = PTY slave）
 ├─ 窗口列表：前缀 g / `/tab` 弹出全量列表（↑↓/Enter/x/Esc，鼠标可点）
 └─ 键盘：pane 活动时按 tmux 前缀规则转发；前缀键是 Ctrl+B
```

* **pane 表**（显示/agent 层统一管理，容量 `DELEG_MAX + 用户终端上限`）：
  `kind / key / label / master / pid / cols / rows / emu / pending / ended`。
  * kind=AGENT 的 key = `Deleg.id`：对账（1 Hz）从 `g_deleg` 的 RUNNING 槽位 +
    `deleg_pty_fd(id)` 建/删；结束时自动删标签。
  * kind=USER 的 key = 自增 `tty-N`：`/tty` 或前缀 `c` 创建；shell 退出即自动删。
* **子进程**：
  * AGENT：`deleg_spawn` 开 PTY；fork 出的 child 在 slave 上起干净 TUI，把任务
    当用户输入跑一轮，写结果管道后退出（V1 已实现）。
  * USER：`pane_spawn_shell` 开 PTY；fork + `setsid` + `TIOCSCTTY` + dup2 slave +
    `execve($SHELL)`；shell 用控制终端，Ctrl+C/Ctrl+Z 的作业控制正常。
* **父进程**：每拍非阻塞 drain 所有 master → `emu_feed`；活动 pane 把网格 blit
  到整块显示区；写队列把键盘字节送回 master；resize 同步 `TIOCSWINSZ` +
  显式 `kill(SIGWINCH)`（只在真的变了时发）。
* **生命周期**仍以进程状态为准；`deleg_check` 的收尸/结果管道一行不改。

## 3. 终端仿真（这是「当 tmux 用」的关键）

仓库现有的 `src/web/ttyemu.uya` 只实现了 `tui_flush` 会发的 6 类序列（H/f、
2J、2K、SGR、私模式 25/1049、正文），**不够给 shell / vim / htop 用**：LF 到底行
不滚、CSI A–G 光标移动全部丢弃、没有备用屏双缓冲、没有插入/删除/滚屏区、没有
制表位/DEC 字符集。要当 tmux 用，必须把它升级成**真正的 VT 仿真**。

分三步：

| 步 | 目标 | 内容 |
|---|---|---|
| E1 | 行式 shell 可用 | LF 到底行滚屏、CR/BS/BEL、TAB（8 列制表位）、CSI A/B/C/D/E/F/G/H/f/d/`、CSI s/u、ESC 7/8、ED/EL（J/K 0/1/2/3）、ECH X、SU/SD（S/T） |
| E2 | 全屏程序可用 | 备用屏双缓冲（`?1049h/l` 保存/恢复主屏）、IL/DL（L/M）、ICH/DCH（@/P）、滚屏区（r）+ IND/RI/NEL（D/M/E）、DEC 特殊图形字符集（`ESC ( 0` / `ESC ( B`）、光标可见性（已有 25）、resize 后重排 |
| E3 | tmux 级体验 | 滚动回看 + 复制模式（前缀 `[`）、鼠标上报转发（1000/1002/1006）、括号粘贴（2004）、OSC 标题/52 剪贴板 |

* E1/E2 是「能当终端用」的硬门槛；E3 是「好用」。
* 每个 E 步都用**字节序列喂入 → 断言网格文本/光标**的离线自测钉住，并跑
  `web-selftest` 回归（web 用同一个 emu）。
* 内存：现 `EmuGrid` 固定 100000 格 × 28B ≈ 2.8 MiB/个；先把
  `src/web/ttyemu.uya` **纯移动**到 `src/term/emu.uya`（term 不再反向依赖 web），
  再把 `cells` 改成按实际 `cols*rows` 动态分配（120×40 ≈ 134 KiB/个），
  alt-screen 双缓冲另加一块。20 个 pane 约 5–10 MiB。
* 已知不做（E3 之前）：滚动回看/复制模式、鼠标转发、括号粘贴、外部终端 attach。
* 窗口标题（P155，E3 之前只落到本层）：每个标签显示一份显示名，优先级
  `/tab rename` 自定义名 > pane 实时标题（OSC 0/2）> 派发描述 > 规范名；单行
  清洗 + 32 列截断（补 `…`），标签条 / 窗口列表 / `/tab` 清单共用。
  **不**把标题转发给外层终端。

## 4. 子进程：单次 TUI（AGENT）

`deleg_spawn` 在父 TUI 里（`src.tui && !src.tui_headless && tui_active() &&
src.deleg_depth == 0`）为子代理开 PTY：`(cols, rows-1)`；child 分支不接
`/dev/null`，而是 `setsid + dup2(slave,0/1/2)`，调 `deleg_tui_child`：

```
tui_child_detach; tui_reset_all; atabs_clear_all; tty_title_detach
tty_init(0); tty_refresh_size; agent_tui_start
agent_history_begin; push_user(task); tui_add_user; tui_set_run
agent_turn_loop           // 实时画帧；转发键经泵点做 steer/中断
ans = agent_last_answer；写结果管道 + <dir>/result
agent_tui_stop; g_agent_exit_detach=false; tty_free; exit(0)
```

RALPH 在同一 TUI 里一轮一轮跑（新会话 + `tui_add_notice("── Round N/M ──")`）。
非 TUI 父进程、孙代理、web 会话保持 headless（见 §9）。

## 5. 用户终端标签（USER）

* 入口：`/tty`（裸）或 pane 里前缀 `c`；窗口列表里也有 `＋ 新建终端` 一行。
* 子进程：`setsid` + 打开 slave 拿控制终端（TIOCSCTTY）+ dup2 0/1/2 +
  `execve($SHELL, ["$SHELL"], env)`；`$SHELL` 缺失按 `/bin/bash` → `/bin/sh`
  退档；工作目录 = 当前 agent cwd；环境继承。
* 关闭：前缀 `x`（关活动窗口）或 `/tab close tty-N` ⇒ `kill(-pid, SIGHUP)`
  （再 SIGKILL 兜底）+ 收尸 + 关 master + `emu_free`。**用户终端是用户自己的
  进程，关标签就是杀它**。窗口条每格右侧的 `×` 已做（P156，点它直接关那一格，
  见 [tab-close-button-design.md](tab-close-button-design.md)）；窗口**列表行**
  上的鼠标点行已由 P189 落地（`TUI_OVK_TABS` 浮层接受鼠标点击选中），`×`
  仍缺（只画在窗口条上）。
* 退出：shell `exit` / EOF ⇒ 自动关标签（若活动则回 main 或下一个 pane）。
* 改名：`/tab rename <新名字>` 改**活动窗口**（main 不改；`tty-*`/`sub-*` 都行，
  空名字 = 恢复默认 `tty-N` / `sub-N`）。名字只影响显示层（窗口条 + 列表），
  id 仍是 `tty-N` / `sub-N`，`/tab` 切换与关闭的解析口径不变。
* 首版不做 `/tty <cmd>` 的任意命令（先把 shell 跑稳；后续可加）。

## 6. 键盘（tmux 前缀）

pane 活动时（AGENT 或 USER 一样）：

* `Ctrl+B` 是**前缀键**，本身不转发；进入前缀态后：
  `c` 新建终端 / `n` `p` 上一个下一个 / `g` 或 `w` 窗口列表 /
  `x` 关当前 / `[` 滚动回看（E3）/ `Esc` 取消。
* **前缀必须看得见**：按下后窗口条右侧换成
  `前缀：c 新终端 · n/p 切 · g 列表 · x 关 · esc 取消`；main（零窗口条）时
  画在脚注那一行。再按一个键（无论认不认识）提示消失 —— 这也是「Ctrl+B
  没反应」的第一诊断口：有提示 = 前缀进来了，没提示 = 字节根本没到（外层
  tmux / 旧进程 / 终端占用）。
* 前缀态之外的**所有字节原样转发**（回车、方向键、Ctrl+C、Ctrl+Z、Ctrl+X、
  括号粘贴序列），父输入行一个字符都不收。
* **工人 pane 的裸 `Esc`：原样转发**（P163，撤销 P160 的视图键口径）：工人的
  TUI 把它当「中断本回合」，所以裸 `Esc` **一个字节都不拦** —— 要停工人就按
  `Esc`。离开工人视图**不再**用 `Esc`：用 `Ctrl+B n/p` 切窗口、点标签条、
  或 `/tab main`。`ESC [` / `ESC O` / `Alt+键` / 鼠标序列与 USER 终端的裸
  `Esc` 照旧逐字节转发。P160 的旧口径（不转发 + 回 `main`）已被 P163 撤销，
  见 [worker-esc-stop-resume-design.md](worker-esc-stop-resume-design.md)。
* 实现：`tui_key_feed` 把到达字节原样 tee 进 pane 的待写 Buf（不解析），现有
  解码器只用来识别前缀键；`tui_handle_one` 在 pane 模式下只处理前缀态。粘贴态
  （`g_tui_esc==5/6`）里的 0x02 不当前缀。
* **main 也走前缀**（v3 实际口径）：零标签时按 `Ctrl+B c` 开第一个终端；
  `n`/`p` 在 main 与现有窗口之间切，`g` 弹列表。旧 B1 的「`Ctrl+B` 循环」已删。
* 鼠标 v1 不转发，但**上报一直开着**（关掉就点不中标签条）：pane 活动时只有
  标签条那一行的按下/拖动/抬起被本层消费，其余事件丢弃；`shift+拖选` 走宿主
  终端原生选择。每个鼠标事件的坐标**只消费一次**（`tui_handle_one` 入口读）。

## 7. 窗口条与窗口列表

* 顶部 1 行：窗口条。前缀态右侧换成
  `前缀：c 新终端 · n/p 切 · g 列表 · x 关 · esc 取消`；main 时画在脚注
  （零标签不占行，`--tui-demo` 逐字节不变）。
* **裸 `/tab` = 弹列表**（TUI 里；滚动模式仍打一行文字清单）：
  `* main` / `  tty-1 winger@box: ~/src $` / `  sub-3 构建监视 ● 运行 12s`，
  底部 `＋ 新建终端`；每行 = 规范名 + 空格 + 标题（标题与规范名逐字节相同就
  不重复追加，如 `tty-1` 还没有标题时只有规范名）；↑↓ 选、Enter 切、Esc 取消。
  `Ctrl+B g` / `w` 同一张表。**点选只按规范名第一段认窗口**，标题里出现什么
  字符都不影响解析。
* **改名**：`/tab rename <名字>` 改活动窗口；窗口条与列表都显示新名字，
  列表行仍以 `tty-N` / `sub-N` 开头（解析口径不靠显示名）。
* **溢出紧凑模式（P189）**：窗口条总宽超过终端列数时收成 `main` + 活动格 +
  最右 `▾`（最多 2 格）；鼠标点 `▾` 或既有快捷键（`Ctrl+B g` / `Ctrl+B w` /
  裸 `/tab`）都走既有 `TUI_OVK_TABS` 窗口列表，列表内鼠标点行选中后即替换
  活动标签（`main` 留在第一格）。非溢出时窗口条逐字节不变。
* 列表打开期间 pane 继续 drain/渲染；Esc 取消留在 main（回原 pane 的记账
  留 E3）。列表行的 `×`、`c` 新建仍是增强项，不在本轮（窗口条的 `×` 已在
  P156 落地；列表内鼠标点行已由 P189 落地，`×` 仍缺）。

## 8. 几何 / resize / 生命周期

* pane 活动时顶部只留 1 行，其余 `rows-1` 行 × `cols` 列全部给 pane；父层不画
  转录/状态/输入/面板。PTY winsize **在 fork 前**设成 `(cols, rows-1)`。
* 父终端 resize：对所有 pane **只在尺寸真的变了时** `emu_resize` +
  `TIOCSWINSZ` + `kill(pid, SIGWINCH)`（防抖；状态区出现会触发一次）。
* AGENT 标签：`deleg_check` 结算后自动删（用户定案）；关闭视图不杀 worker。
  P157 起 EOF 收口同时记 closed，下一拍对账不会把结束的槽位重建成日志标签。
  日志级标签（headless / 孙代理 / 认领 worker）同样结束即收：终态宽限一拍后
  自动关（P157，见 [tab-auto-close-design.md](tab-auto-close-design.md)）。
  收尸**不许**立刻关 master：V1 目前 `deleg_check` 里直接 `deleg_close_pty`，V2 要
  改成「置结算标记、留着 fd」，由 pane 层 drain 到 EOF、画完最后一帧再调
  `deleg_pty_close(id)`；`deleg_release`/`deleg_free`/abort 仍兜底关。
* USER 标签：shell 退出自动删；关闭 = 杀进程组。子进程侧：`pty_open` 的 slave 带
  `O_NOCTTY`，所以 USER 的 child 必须 `setsid()` 之后对 slave 发 `TIOCSCTTY`（再
  dup2 0/1/2），否则作业控制（Ctrl+C/Ctrl+Z）没有前台进程组可发。
* 先 drain 到 EOF 再 `emu_free`（最后一屏/最后的输出不能丢在管道里）。多拍读完：
  非阻塞读 `n<=0` 且 `errno==EIO` 才算 EOF；EAGAIN 留到下一拍，不许当 EOF 删标签。

## 9. 分批

| 批 | 文件（实际） | 内容 | 状态 |
|---|---|---|---|
| V1 | `term/pty*.uya`、`agent/deleg*.uya`、`agent/ag_tabs.uya`、`term/tui/hook.uya`、`Makefile` | AGENT PTY spawn + child 单次 TUI + 结果管道 + 父层安全 drain | ✅ `895e384` |
| E1 | `term/emu.uya`（由 `web/ttyemu.uya` 纯移动）、`emu_op.uya`、`emu_vt.uya`、`Makefile` | 动态 cells；行式 shell 的滚屏/光标/擦除/制表位 | ✅ `508bc86` |
| E2 | `term/emu*.uya` | 备用屏双缓冲、插入/删除/滚屏区、DEC 字符集、DSR/DA、resize；`web-selftest` 回归 | ✅ `d7ca7e5` |
| V2 | `term/pane.uya`、`term/tui/paneblit.uya`、`term/tui/tabs.uya`、`term/tui/screen.uya`、`term/tui/hook.uya`、`agent/ag_user.uya` | 用户终端 spawn、drain→emu、整块显示区 blit、光标、resize、自动收口、`/tty`。落地分两批：**V2a** = pane 抽象 + AGENT PTY 显示/自动收口；**V2b** = USER `/tty` spawn + 命令/关闭/真 shell 往返 | ✅ `4ce71a5` / `7ab7a71` |
| V3 | `term/pane.uya`（写队列）、`term/tui/panein.uya`（新）、`term/tui/hook.uya`、`term/tui/overlay.uya`、`term/tui/tabs.uya`、`agent/ag_tabs.uya`、`agent/ag_user.uya`、`agent/ag_plan_pump.uya` | 前缀态 + 原始字节转发 + 写队列；`Ctrl+B` 前缀 `c/n/p/g/w/x`、`TUI_OVK_TABS` 列表（含新建终端）；鼠标开关 | ✅ `b62b605` |
| P155 | `term/tui/tabs.uya`、`term/tui/hook.uya`、`agent/ag_tabs.uya`、`selftest/tuis_tabs.uya`、`selftest/tuis_panein.uya` | 标签显示名（三处共用）、鼠标坐标每事件一次、`tabsbar_sync_end` 搬列区间、pane 提示改 `shift+拖选 = 原生选择` | ✅（本轮） |
| E3 | `term/emu.uya`、`term/tui/*` | 滚动回看/复制模式、鼠标上报转发、括号粘贴、OSC 52/8 | 下一批（本文 §12） |
| V4 | `selftest/tuis_ptytab.uya`（新）+ `tuiselftest.uya` 注册、`Makefile` | 合成 PTY 帧、网格==显示区文本、真实 `/bin/sh` 往返、前缀/转发、resize、退出→自动关、AGENT PTY EOF 自动关、列表、零标签快照 | ✅ `c49b1be` |
| V4 | `DESIGN.md` §11.10 / §11.10.1、README、本文件 | 文档收口 | ✅（本轮） |

## 10. 验收判据（已执行口径）

1. ✅ `make build` / `make lint-size` / `make tui-selftest` / `make panel-selftest`
   通过；文件/函数硬指标不破。
2. ✅ emu 离线测试：E1/E2 的字节序列（滚屏、光标、ED/EL、插入/删除、备用屏、
   滚屏区、DEC 字符集、DSR/DA）逐条断言网格文本/光标；宽字符跨 feed 切分；
   `web-selftest` 不回归。
3. ✅ 合成 PTY 测试（不依赖网络）：
   * 活动 pane 的整块显示区（顶部 1 行之外）文本与 `emu_row_text` 逐行相同；
     切走再切回不丢屏；父层状态/输入/面板一个都不画。覆盖在 `tui-pane` /
     `tui-ptytab`。
   * 键盘：前缀态外字节原样到 master（假子进程回显）；前缀键与 `c/n/p/g/x`
     被父层吃掉；前缀跨 read 边界；关标签后子进程收尸、自动消失、活动回
     main/下一 pane。覆盖在 `tui-panein` / `tui-ptytab`。
   * **裸 `Esc`（P163，撤销 P160）**：AGENT pane 原样转发（管道正好 1 字节、
     活动标签不动；连按两次两个字节都转发）；`Alt+键` 与 USER pane 的裸
     `Esc` 仍原样转发。覆盖在 `tui-panein`。
   * 用户终端（真 `/bin/sh`）：`/tty` 出现 `tty-1`；注入 `echo hi\r` 后网格有
     `hi`；`exit\r` 后标签自动关；`x` 关一个正在 sleep 的 shell 后进程组没了。
     覆盖在 `tui-user` / `tui-panein` / `tui-ptytab`。
   * resize：`TIOCGWINSZ == (cols, rows-1)`；尺寸没变不重发 SIGWINCH。
   * 列表：多窗口时 `g` 全量列表、↑↓/Enter/Esc、`＋ 新建终端`、自动收口后行
     消失且选中不越界。**与旧计划的偏差**：列表里不绑 `x`（用前缀 `x` 关活动
     窗口）；Esc 取消后留在 main（恢复原 pane 的 `g_pi_prev` 留 E3）；列表选项
     本身不接鼠标（通用浮层只认键盘；P189 起 `TUI_OVK_TABS` 列表例外，接受
     鼠标点行），但**浮层打开时鼠标坐标照样按事件消费**
     ——漏读一个，关掉浮层后的标签点选就整体错位（P155 修的就是这个）。这是
     刻意的范围收敛，不是漏测。
4. ⚠️ 全屏程序冒烟（vim/htop）：**本轮没做**。E1/E2 的向量已覆盖 `~` 行、
   滚屏、备用屏、光标定位，但「真 vim 起得来」属于 E3 的验收；不写成已过。
5. ✅ `./build/uya-agent --no-dsh-config --tui-demo` 与改动前快照逐字节相同
   （65021 B / stderr 0）。
6. ⚠️ 全量 `make selftest`：**不跑**。本仓已知环境性红（`web-childcfg` 需
   `env -u UYA_AGENT_PROVIDER` 等），本轮按 `CODING.md` 跑分项套件；不把
   「全量绿」写成已证。

## 11. 风险

* 终端仿真是这个功能里最大的一块：E1/E2 的正确性直接决定「能不能当 tmux 用」；
  每条序列都要有离线断言，不能靠人眼看。
* fork 不 exec 起 TUI 的继承污染（AGENT 侧）：`tui_child_detach` 只清 7 个标志，
  标签表/atabs/oscin/键状态/termios 必须显式复位；一个字节写到父终端就花屏。
* winsize 差一行裁掉子 TUI 的输入行/状态行；状态区一出现会触发 resize，要防抖。
* 键盘前缀与转发边界：粘贴态、X10 鼠标序列、裸 ESC 落实、Ctrl+B 前缀；
  转发错一个字节可能把子 TUI 卡在粘贴模式。
* `EmuGrid` 内存与每拍 drain 的 CPU：动态 cells + 上限，20 个 pane 也要有账。
* 鼠标坐标队列是全局 FIFO：`TUI_K_MOUSE_{PRESS,DRAG,RELEASE}` 必须**每个事件
  恰好一次** `tui_mouse_xy`，任何早返回分支漏读/多读都会让后续点击错位；
  新增分支时把「入口读一次」当铁律（`tui_handle_one` 已经这么写）。
* 退出与最后一帧竞态：先 drain 到 EOF 再删 pane/`emu_free`。
* 用户终端绕过 agent 的审批/沙箱（它就是你自己的 shell，与 tmux 同权限）；
  文档写明这是用户显式动作。
* web 会话里的嵌套多路复用、PTY 不可用的环境（打不开 `/dev/ptmx`）按既有惯例
  跳过/退回 headless。

## 12. 首版不做

* **外部终端 attach**：一个 pane 的 PTY master 只有父进程一个读者；另开一个真实
  tty 去读会把字节流分走。要做需 tmux server 式 unix socket + `attach` 客户端，
  后续再加。
* 子代理**工具命令**的 stdio 仍是管道（bash 工具没有 pty 分配）；本版只给子代理
  的 TUI 一个 PTY。
* 滚动回看/复制模式、鼠标转发、括号粘贴、OSC 52 剪贴板 = E3。
* `/tty <命令>` 任意命令、窗口分屏（split）、多客户端共享 = 后续。

## 13. 落地记录

| 批 | 提交 | 一句话 |
|---|---|---|
| V1 | `895e384` | 子代理在独立 PTY 上跑真 TUI，结果管道照旧 |
| E1 | `508bc86` | `term/emu*.uya` 拆分 + 动态 cells + 行式滚屏/光标/擦除 |
| E2 | `d7ca7e5` | 备用屏双缓冲、IL/DL/ICH/DCH、滚屏区、DEC 字符集、DSR/DA |
| V2a | `4ce71a5` | `Pane` + `paneblit`：AGENT PTY 整块显示、光标、resize、EOF 收口 |
| V2b | `7ab7a71` | `/tty`：真 `$SHELL`、控制终端、进程组、关闭/自动关 |
| V3 | `b62b605` | 原始字节转发 + `Ctrl+B` 前缀 + 写队列 + 窗口列表 |
| V4 | `c49b1be` + 本提交 | `tui-ptytab` 端到端 + 本文/DESIGN/README 收口 |
| P156 | 本轮 | 窗口条 `×` 关闭按钮：点哪格关哪格（几何/命中/hook 派发/`atabs_close_id` + 自测），另见 [tab-close-button-design.md](tab-close-button-design.md) |
| P157 | 本轮 | 结束即收：终态日志标签宽限一拍后自动关、EOF 收口记 closed 防重建、`/tab close done` 同一判据，另见 [tab-auto-close-design.md](tab-auto-close-design.md) |
| P189 | 本轮 | 标签条溢出紧凑模式（`main` + 活动格 + `▾`）+ 下拉点开 `TUI_OVK_TABS` + 列表内鼠标点行替换最后一格，见 [tab-bar-overflow-dropdown-design.md](tab-bar-overflow-dropdown-design.md) |

V3 提交前的验收（监工独立重跑）：`make build`、`make lint-size`、
`make tui-selftest`（含 `selftest[tui-panein] ok`）、`make panel-selftest`、
`env -u UYA_AGENT_PROVIDER make web-selftest` 全 rc=0；`--tui-demo` 65021 B /
stderr 0、与基线逐字节相同。V2b 之前同样的五条 + `tui-user` 真 shell 往返。
V4 的验收命令与结果见最终提交说明；不把没跑过的「全量 selftest」写进记录。
