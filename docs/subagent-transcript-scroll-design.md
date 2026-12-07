# 子代理标签的转录区无法滚动 —— 复现与修复（设计）

状态：完成（P167）。复现与根因见 §3，实现与自测见 §8，验收证据见 §8.2。

## 1. 目标

子代理标签（`sub-N`，活动标签带 `pane`、显示区是子代理自己那套 TUI 的屏幕）里
**能回看它的转录**：

* 键盘：`pgup` / `pgdn`、`ctrl+home` / `ctrl+end`、`ctrl+↑/↓`；
* 滚轮：一格 5 行（与 main 转录同一种手感）。

两条路都必须真的让屏幕出现更早/更晚的内容；回到最底恢复贴尾跟随。

## 2. 现状（已按代码确认的事实）

1. 活动标签带 pane 时，父层 `tui_build` 第一条分支就 `paneblit_build()` 整块 blit
   子代理的 emu 网格，父层转录一个字节都不画（`src/term/tui/screen.uya`
   的 `tabsbar_pane_active()` 分支）。
2. 键盘字节在 `term/tui/panein.uya` 里**原样**写进 pane 的 PTY（`panein_byte` →
   `pane_write`），所以 `pgup`（`ESC[5~`）理论上到得了子代理那套 TUI，由它自己滚。
3. 滚轮走的是 SGR 鼠标序列（`ESC[<64;x;yM` / `65`）：`panein_mouse_state()` 判成
   「完整鼠标序列」→ `tui_key_feed` → 父层键队列 → `hook.uya` 的 `TUI_K_WHEEL_UP`
   分支开头 `if tabsbar_pane_active() { return; }`：**父层不滚，子层也收不到**。
   所以滚轮在子代理标签里是彻底无效的（这一条不用跑就能证）。
4. `term/emu.uya` 没有 scrollback 行缓冲（v3 设计里「滚动回看」属 E3，未做），
   所以父层没法自己翻 pane 的历史 —— 只能把「滚」的意图送到**能滚的那一层**。

## 3. 复现结论（真 PTY，探针见 §7）

键盘那条路**是好的**：`pgup` / `ctrl+↑` / `ctrl+home` / `ctrl+end` 都能让子代理
标签里出现更早/更晚的转录，切走再切回位置还在。坏的只有**滚轮**：

| 输入 | 结果 |
|---|---|
| `pgup`（`ESC[5~`） | 可见行 378–400 → 354–377（真滚） |
| `ctrl+↑`（`ESC[1;5A`） | 378–400 → 349–372 |
| `ctrl+home` / `ctrl+end` | 到 `LINE-001` / 回尾 |
| 滚轮上/下（`ESC[<64;…M` / `65`） | **一行都不动**（正文区 diff = 0） |

断点（三处已交叉验证，不是猜）：

1. `term/tui/panein.uya` 的 `panein_mouse_state()` 把滚轮序列判成「完整 SGR 鼠标」
   → 整条路由给父层 `tui_key_feed`（**不进 pane**，这是不变量 ⑥ 的本意：点标签条
   要用它）；
2. `term/tui/keys.uya` 把它折成 `TUI_K_WHEEL_UP/DOWN`；
3. `term/tui/hook.uya` 的 WHEEL 两支在 `tabsbar_pane_active()` 时直接 `return` ——
   父层不滚（它的转录被 pane 盖着、也不该滚），pane 里的工人一个字节也收不到。
   交叉证据：同一条路上的 SGR 左键点标签条**能**切回 main（说明序列确实到了父层、
   被处理了），只有 WHEEL 两支被丢。

### 落点

**把滚轮序列原样转发进 AGENT pane 的 PTY**（`pane_write`），由工人自己那套 TUI
滚它自己的转录（`WHEEL_UP` → 5 行，与 main 同一种手感）。不新增父层滚动状态、
不另存 pane 历史 —— 子代理那份 `follow_tail`/`scroll` 只有一份，父层再造一份必然
漂。

* **只对 `PANE_K_AGENT`**：AGENT pane 的子进程必然是**我们自己那套开了鼠标上报的
  TUI**（`deleg_want_tui` 只在真 TUI 父层、一层子代理、≥32×9 时派生），它认识
  SGR 滚轮。USER pane 的 `$SHELL` 没开鼠标上报，硬灌序列就是往输入行里插垃圾
  字节 —— 所以 USER pane 保持现状（滚轮 noop），跟 v3 设计里「滚动回看属 E3」
  一致。
* 点/拖/抬**照旧**进父层（标签条点选、P163 的裸 `Esc` 转发都不动）。
* `hook.uya` 的 WHEEL 早退**保留**（防御：USER pane 的滚轮仍然会到父层，绝不许
  在看不见的父层转录上滚），只更新注释说明真正的修复点在 panein。

### 不在本轮

* 工人 TUI 里 `^` 指示行是空白（一个 400 行的大条目，`tui_entries_dropped()==0`
  时那一行只占位不写字）—— 与滚动无关，另开一轮。
* `deleg_clone_cfg` 不拷 `tool_lines`：工人 TUI 里一条 bash 的 400 行 stdout
  只显示一行（`agent/deleg.uya` 的 clone 段 + `ag_tools_schema.uya`）—— 是另一个
  缺陷，本轮只记录。
* USER pane 的滚动回看（需要 emu scrollback + 跟踪子进程的 1000/1002/1006），属 E3。

## 4. 分解

| 步 | 内容 | 产物 |
|---|---|---|
| T1 | 真 PTY 复现：假网关让工人产出 300+ 行转录，切到 sub-N，分别量 `pgup` / 滚轮 / `ctrl+end` 对屏幕的作用 | /tmp 下的探针脚本 + 证据（屏文本 diff，**不进仓**） |
| T2 | 按证据把 §3 定稿（写死根因与落点） | 本文件 §3 |
| T3 | 实现 + 自测：路由改动点 + `selftest[tui-panein]` / `[tui-pane-scroll]` / `[tui-tabs]` 的增删；撞旧不变量就同步改断言与注释 | 源码 + 自测 |
| T4 | 验证：`make build`、`make codegen-audit`、`make doc-audit`、`make lint-size`、相关 selftest、T1 的探针复跑 | 证据 |

## 5. 验收

1. 真 PTY：子代理标签里 `pgup` 与滚轮**各**让屏幕出现更早的内容（证据 = 屏文本
   里 `LINE-001` 这类更早的行出现）；`ctrl+end` 回底后恢复贴尾。
2. main 转录的滚动位置不被 pane 上的操作改变（切回 main 位置照旧）。
3. 标签条点选、`ctrl+b` 前缀、裸 `Esc` 转发（P163 的承诺）一个都不许回退。
4. `make lint-size` / `make doc-audit` / `make codegen-audit` 绿；`tui-panein`、
   `tui-pane-scroll`、`tui-tabs`、`tui-user`（USER pane）相关轮次绿。
5. 新增/改动的行 ≤80 列、函数 ≤100 行、文件 ≤2000 行（本仓三条硬指标）。

## 6. 风险

* **USER pane 被灌垃圾**：滚轮序列硬转发给 `$SHELL` / vim，会变成看不见的输入
  或误触发。落点必须按「子进程到底开了鼠标上报没有」或 pane 种类分开。
* **撞旧不变量**：`panein.uya` 的 ⑥「鼠标序列不进 pane」是写进 L 段断言的；
  放宽它必须同步改断言、注释与本文档，不许只改代码。
* **贴尾跟随**：子代理还在流式输出时，滚上去之后它自己的 TUI 会停跟随（`^` 还在），
  父层只需把输入送到位，别自己再造一套滚动状态（会与子代理那份漂）。
* **字节稳定性**：`--tui-demo` / 零标签路径必须逐字节不变（新路由只能在
  `panein_want()` 为真的分支里生效）。

## 7. 复现探针（不进仓，只在 /tmp）

```bash
cd <repo-root>
bash /tmp/scrollprobe/run.sh 60 90   # 工人 sleep 秒数 / 总预算；约 24s，rc=0
```

判据行（`---- VERDICT ----` 之后）：`keyboard_pgup_ctrlup` / `keyboard_ctrl_home_*`
/ `keyboard_ctrl_end_back_to_tail` / `scroll_pos_kept_across_switch` 应恒为 OK；
修前 `wheel_up`、`wheel_down` 是 `NOOP`（正文区 diff = 0），修完必须变 OK；
`user_pane_wheel` 修完仍是 `NOOP`（有意为之，见 §3）。

## 8. 实现（P167）

### 8.1 改动

| 文件 | 改了什么 |
|---|---|
| `src/term/tui/panein.uya` | 新增 `panein_wheel_of` / `panein_wheel_dir` / `panein_wheel_to_pane`；`panein_mouse_put` 的「收全了」分支先问一句是不是 AGENT pane 的滚轮：是就 `pane_write` 原样转发（坐标不重编码，滚轮链不读 x/y），否则照旧交父层。不变量 ⑥ 重写成「完整鼠标序列里只有 AGENT pane 的滚轮进 pane」 |
| `src/term/tui/hook.uya` | 只改注释：WHEEL 早退保留（USER pane / 防御），逻辑零改动 |
| `src/selftest/tuis_panein.uya` | 新增 L3 段（`tuis_pi_wheel_case` + `tuis_pi_wheel_user`）与 `tuis_pi_feed_flush` 夹具：AGENT 滚轮逐字节进管道、父层键队列无事件、`tui_scroll_pos()` 不动；左键 / 水平滚轮 66 / USER pane 三路都是 0 字节 |
| `DESIGN.md` / `README.md` / `README.en.md` | 交互表滚轮一行、§11.10.1 的「滚轮的口径」、已知限制、自测清单、踩坑 179 |

不动的东西：`hook` 的早退、点 / 拖 / 抬与标签条命中的路由、`--tui-demo` 的
字节（新分支只在 `panein_want()` 为真且滚轮 + AGENT pane 时成立）。

### 8.2 验收记录

* `make build` 绿（`link-audit: 通过（无 PT_INTERP、无 NEEDED，真静态）`）。
* `UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent --selftest` 绿：`tui-panein` /
  `tui-pane-scroll` / `tui-tabs` / `tui-user` 全 ok。
* 红检（防假绿）：把 `panein_wheel_to_pane()` 临时短路成 false 重编 ⇒
  `selftest[tui-panein] FAIL: AGENT pane 的滚轮还压进了父层键队列` /
  `滚轮上没有逐字节进管道（工人滚不动）` / `滚轮下没有逐字节进管道`。
* `make lint-size` 绿（本次改动 3 个 .uya 满足三条硬指标）；
  `make codegen-audit` / `make doc-audit` 绿。
* 真 PTY 探针（§7）修后：`wheel_up` / `wheel_down` 均 OK（正文区各变 25 行），
  `keyboard_*` 三条 + `scroll_pos_kept_across_switch` 仍 OK，`user_pane_wheel`
  仍 NOOP（有意）。

### 8.3 已知遗留（本轮不改，各记一句）

* 工人 TUI 上滚时顶部那行 `^` 是空白（一个 400 行的大条目，
  `tui_entries_dropped()==0` 时那一行只占位不写字）。
* `deleg_clone_cfg`（`src/agent/deleg.uya`）不拷 `tool_lines`，工人 TUI 里
  一条 bash 的 stdout 只显示一行。
* 带修饰的滚轮（`b=68/69`）在 pane 内外都是空转：本轮不放行，`keys.uya` 的
  `tui_mouse_finish` 也不折这两支。