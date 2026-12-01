# 转录区多标签（main / sub-N）：设计

状态：已实现（B1 `ebee1d3` / B2 `2a83ea3` / B3 本轮收口）。
对应需求：用户提出「转录区能不能在 main 与各子代理之间切换，子代理也在虚拟 TUI 里，
像 tmux；就像 web 页面一样多标签」。

## 1. 目标

全屏 TUI 的**转录区**变成多标签：

* 标签条一行，至少两个标签时出现，形如
  `[main] · sub-1 ● · sub-2 ✓`；当前标签反显，状态字形跟随任务状态
  （运行中 ● / 完成 ✓ / 失败 ✗ / 被杀 ■，取自 `view_status_glyph`）。
* 每个**子代理一个标签**，内容 = 该子代理的实时过程消息，**按主代理转录同款
  渲染**（思考 / 正文 markdown / 工具行，复用 `watch_render_event_w` +
  mdview 那份唯一实现，禁止另抄样式）。
* 切换：`Ctrl+B` 循环下一个；鼠标左键点标签条；命令 `/tab`（清单）、
  `/tab main|sub-N|next|prev|close <id>`。
* 每标签独立的滚动位置与贴尾跟随（上滚停跟随、回到底恢复跟随）。
* `main` 标签 = **今天的转录区，一个字节都不改**；没有子代理时标签条不出现，
  零开销、零视觉变化。

## 2. 非目标（明确不做）

* 不在子进程里真跑一套 TUI。子代理仍是无头进程（fd 1/2 → /dev/null），
  标签只是父进程里对**子代理会话日志**的一份渲染视图（P42 `/watch` 同一份数据源）。
* 不做分屏 / tmux 面板（用户要的是「切换」）。
* 不改子代理协议、不改会话日志 schema、不改 `/watch` 浮层（并存）。
* 输入行仍只属于 main：在子标签上打字仍是给主代理的；给 worker 插话仍走
  `/msg sub-N`。状态行给一行提示「正在看 sub-N（输入仍发给主代理）」。

## 3. 现状（已核实）

* 子代理 = fork 出来的同二进制进程，父进程只从管道拿**终态答复**；
  过程消息唯一来源是子代理的会话日志（`term/watch.uya` 增量读盘）。
* `/watch` 已有单跟随态 `g_watch`（`ag_config.uya` 定义、`ag_worktree.uya`
  驱动）：`Watch{path, off, partial, rendered, dropped, ended, call}`，
  `watch_poll` 1 Hz 节流读增量，`agent_watch_present` 推给 TUI 浮层。
* TUI 浮层（`term/tui/watch.uya`，`TUI_OVK_WATCH`）是**模态**的，
  正文走 mdview 排版；这不是用户要的「转录区标签」。
* TUI 转录区 = `entry.uya` 的条目 + 折行索引 + `screen.uya` 的滚动状态；
  main 标签继续用它。
* 键位：`keys.uya` 的 `TUI_K_*` 里 **`Ctrl+B`（0x02）未被占用**；
  鼠标事件已解码（P85）。

## 4. 结构方案

新增两个文件（都受 AGENTS.md 三条硬指标约束，且要加进 Makefile `SRC`）：

1. `src/term/tui/tabs.uya` —— 纯 TUI 层：标签模型（种类 / 标题 / 状态字形 /
   活动下标）、**标签条绘制**、命中测试（鼠标点选）、溢出滚动。
   不含任何 agent 知识（不认识 deleg / 日志）。
2. `src/agent/ag_tabs.uya` —— agent 层：每标签一份 `Watch`（`g_tabs: [Watch; N]`）、
   按 `deleg_watch_path` 定位日志、1 Hz 增量轮询（只轮活跃标签 + 低频补
   后台标签）、`/watch` 与标签的共用渲染、切标签时的跟随状态管理、
   `deleg start/settle` 时建/收标签、会话切换时整表清空。

改动点（研究任务负责给出精确函数与行号锚点）：

* `ag_config.uya`：`g_watch` 旁边加标签表（或把单跟随改成表 + 兼容别名）。
* `ag_worktree.uya`（2147 行，**已超 2000**：新代码一律进新文件）：
  只做最少接线。
* `tui/entry.uya` 或 `screen.uya`：转录区在「main 标签」时走现有路径；
  「子标签」时画标签内容（mdview 排版成行），滚动状态按标签隔离。
* `tui/hook.uya`：`Ctrl+B` → 切标签请求；`/tab` 命令分派。
* `tui/frame.uya` / 快照：标签条同样进 `--tui-demo` 纯文本快照（自测断言源）。

### 4.1 内存上限

* 每标签 `rendered` 缓冲沿用 `WATCH_BUF_MAX = 262144`，超出丢前缀；
  标签数上限 `TABS_MAX = 1 + DELEG_MAX`。20 个长跑 worker 的最坏
  5 MB 级 —— 只对**真的建过标签**的子代理分配（`/tab close` 释放）。
* 后台标签不做全速轮询：活跃标签 1 Hz，后台标签更低频（或切过去时
  一次性追平、单帧字节预算封顶）。**没有子代理时不读盘、不分配**。

### 4.2 生命周期

| 事件 | 行为 |
|---|---|
| 子代理 start | 建标签（不抢焦点：main 仍是活动标签） |
| 子代理 settle | 标签留驻，状态字形变终态，补一行结束语 |
| `/tab close <id>` | 释放该标签缓冲；活动标签被关则回 main |
| `/new` `/resume` `tui_transcript_clear` | 整表清空，回 main |
| 子代理进程不再是子进程（detach / resume 认领） | 同 start：按 `deleg_watch_path` 重新定位日志 |

> **P157 更新**：v3 起「子代理 settle」这一行改成**结束即收** —— 日志级标签在
> 终态宽限一拍后自动关（有 pane 的走 PTY EOF / shell 退出），见
> [tab-auto-close-design.md](tab-auto-close-design.md)。

## 5. 键位与命令

| 输入 | 行为 |
|---|---|
| `Ctrl+B` | 切到下一个标签（循环；只有 main 时不动作） |
| 鼠标左键点标签条 | 切到该标签（与拖选不冲突：标签条区域优先） |
| `/tab` | 列出现役标签（编号、状态、用时、日志路径尾段） |
| `/tab next` / `/tab prev` | 循环 |
| `/tab main` / `/tab 3` / `/tab sub-3` | 直接切 |
| `/tab close 3` / `/tab close done` | 关标签（`done` = 关所有已终态） |

## 6. 验收判据

1. `make build`、`make lint-size` 通过（新增行 ≤80 列、新函数 ≤100 行、
   新文件 ≤2000 行）。
2. `make tui-selftest`、`make panel-selftest` 通过。
3. 新增断言（不靠真 fork，用夹具日志）：
   * 标签条文本逐字节快照：0 子代理时**不出现**；2 个子代理时布局/字形/反显正确；
     超宽时窗口滑动、活动标签始终可见；
   * `Ctrl+B` 循环顺序与 `/tab` 直接切换；
   * 子标签内容 = `/watch` 同一份 `watch_render_event_w` 输出（逐字节比对），
     不是另写一份渲染；
   * 每标签滚动隔离：子标签上滚后 main 的滚动位置不变，反之亦然；
   * 终态标签：状态字形变化 + 结束行；`/tab close` 释放后不再读盘；
   * 会话切换（`tui_transcript_clear`）后标签表清空、回 main；
   * 无子代理时 `--tui-demo` 快照与改动前**逐字节一致**（零视觉回归）。
4. 全量 `make selftest` 通过（跑一遍干净环境，排除模型环境变量干扰）。
5. AI 自动重画不能把「隐藏标签」的日志每帧重读（1 Hz 节流有断言）。

## 7. 风险

* `ag_worktree.uya` 2147 行、`ag_config.uya` 2220 行都已超限：新逻辑必须落新文件，
  老文件只做接线（新增行仍受 lint-size 约束）。
* `Watch` 单例 → 表：`deleg_check`/`deleg_drain` 内的泵点回调会重入
  （已有一个 `g_watch_in_tick` 闸门，必须扩展成表级闸门，别造无限递归）。
* 主转录的 mdview 布局是共享状态（`g_mdv`）：子标签复用不能污染 main 的折行缓存。
* 子代理日志大量增长时，切标签要追平；单帧字节预算 + 前缀裁剪必须写死，
  否则切过去会卡一帧几秒。
* 鼠标点标签条与既有拖选、滚轮的事件顺序：命中标签条时不启动拖选。
* 键位 `Ctrl+B` 若与某些终端绑定冲突，`/tab` 命令是兜底（文档两个都写）。

## 8. 分批

1. **B1**：标签模型 + 标签条 + `Ctrl+B` + 鼠标点选 + `/tab` 清单与切换；
   main 标签行为不变；子标签先支持单一跟随（内容只读）。
2. **B2**：每标签独立 `Watch`（后台补读）+ 独立滚动/跟随 + settle 字形与结束行。
3. **B3**：生命周期收口（close/session 清空/detach 重定位）+ 内存上限 + 全量自测。

## 9. 定稿决策（v2，研究回填后）

以下决策**取代**前文的模糊处，实现以本节为准。

1. **标签条位置 = 转录区顶部（第 0 行），浏览器式**。几何：`t_top` 的基数从
   `tabsbar_height()` 起算（`g_tui_scroll > 0` 时再加 1 行给 `^`），
   `view_rows = t_bottom - t_top`；`tabsbar_draw_bar` 在 `tui_draw_top_indicator`
   之前画。没有子标签时 `tabsbar_height() == 0`，几何/快照逐字节不变。
2. **0 个子标签不显示标签条**（避免 `--tui-demo` 快照变化）；只有 main 一个标签时
   也不显示（`height() == 0`）。
3. **不碰 `/watch` 的单例 `g_watch`**。标签各有一份 `Watch`，只复用
   `term/watch.uya` 的纯函数（`watch_begin/poll/render_event_w/mark_ended/...`）。
   两条路互不共享状态；`/watch` 浮层原样保留（模态 → 用户切到标签看是另一条）。
4. **不挂钩 `deleg_spawn/settled`，改为 1 Hz 从 `g_deleg` 对账**：标签「建过就留驻」，
   槽位消失只把状态字形改终态并停读盘。对账**只读字段**，绝不调
   `deleg_check/deleg_drain`（那两条内部走泵点，会把 `/watch` 踩过的重入蛇请进来）。
5. **正文缓冲归 agent 层所有**（`ag_tabs.uya`），TUI 层只拿 `&const Buf` + `gen`
   代号做排版缓存；内容变了才重排。内存上限：活动标签 256 KiB、非活动标签
   **不轮询**（切过去时从日志尾部播种/增量追平，单拍字节预算 64 KiB），
   全局正文上限 2 MiB，超了从最老的**非活动**标签回收（下次切过去重新播种）。
6. **滚动状态跟着活动标签走**：切标签时把 `g_tui_scroll / g_tui_follow_tail /
   pin_*` 存进旧标签、从新标签读出。这样 `tui_scroll_up/down/home/end`、
   `PgUp/PgDn`、滚轮**一行都不用改**，每标签天然独立。
   **夹取数学只有一份实现**（把 `tui_auto_end_scroll` 里那段折算抽成共享函数，
   main 与标签都调它），不复制第二份。
7. **键位**：`Ctrl+B`（`TUI_K_CTRL_B = 37`，0x02 空闲）= 循环下一个标签；
   鼠标左键点标签条（命中标签条时不启动拖选，`tui_sel_*` 自带 `!drag` 闸门）；
   `/tab` 命令族兜底。**绝不新增裸 `tab` 标识符**（`TUI_K_TAB` 已被「切模式」占用）。
8. **状态字形复用 `view_status_glyph`**（`src/term/view.uya`），由 agent 层取好、
   以字节串推给 TUI 层，TUI 层不认识 deleg。
9. **`/tab` 只读**：与 `/watch` 同一类命令（TUI 面板清单、泵点当场派发、滚动模式
   给一句「只在 TUI 里」）。裸 `/tab` 打一行清单 notice，不新增浮层 kind。
10. **提示行**：活动标签是子代理时，标签条右侧（宽度够时）显示
    `输入仍发给主代理`；main 标签时零字节。不改 `tui_draw_status_block`。
11. **会话切换/自测复位**：`agent_tui_session_switched` → `atabs_clear_all()`；
    `tui_transcript_clear` 尾部 → `tabsbar_clear()`（覆盖 `tui_reset_all` 那条路）。
12. **新文件与 SRC 顺序**：`src/term/tui/tabs.uya` 放在 `overlay.uya` 之后
    （用 `TuiLineIdx` / `tui_lineidx_*`）、`hook.uya` 之前；
    `src/agent/ag_tabs.uya` 放在 `deleg_persist.uya` 之后、`ag_plan_pump.uya` 之前；
    `src/selftest/tuis_tabs.uya` 放进 `tuis_*` 段（`tuis_tail.uya` 之后）。

### 9.1 接口契约（B1 冻结，B2 只加不改）

```uya
// term/tui/tabs.uya —— 纯显示层，不认识 deleg / 日志
export const TABS_MAX: usize = 21;          // 1 + DELEG_MAX
export const TABS_K_MAIN: u8 = 0;
export const TABS_K_SUB: u8 = 1;
export struct TabView {
    used: bool, kind: u8, id: i32, status: u8,
    label: Buf, glyph: Buf,
    body: &const Buf, gen: usize, seen_gen: usize,
    rows: Buf, md: Buf, ix: TuiLineIdx, w: usize, n: usize,
    scroll: usize, follow: bool, ended: bool,
}
export fn tabsbar_clear() void
export fn tabsbar_sync_begin() void
// 对账时逐行推；id 相同的已有项**保留** body/排版缓存/scroll
export fn tabsbar_sync_row(kind: u8, id: i32, status: u8,
    label: &const byte, ln: usize, glyph: &const byte, gn: usize,
    body: &const Buf, gen: usize) void
export fn tabsbar_sync_end() void            // 没出现的项释放；active 没了回 main
export fn tabsbar_active() i32               // 0 = main
export fn tabsbar_count() usize
export fn tabsbar_sub_active() bool
export fn tabsbar_height() usize             // 0 / 1
export fn tabsbar_cycle() void               // 存旧标签滚动 → 切 → 取新标签滚动
export fn tabsbar_pick(col: usize) bool
export fn tabsbar_hit(r: usize, c: usize) bool
export fn tabsbar_draw_bar(r_in: usize) usize
export fn tabsbar_draw_body(top: usize, bottom: usize) usize
```

```uya
// agent/ag_tabs.uya —— 标签的 agent 侧（B1：对账 + /tab；B2：Watch 正文）
export fn atabs_tick() void                  // 1 Hz 节流；只读 g_deleg
export fn atabs_cmd(cfg: &const Config, args: &const byte, n: usize, out: &Buf) i32
export fn atabs_clear_all() void
export fn atabs_active_id() i32              // 自测用
export fn atabs_count() usize                // 自测用
export fn atabs_live_bytes() usize           // 自测用（B2 起非 0）
```

`screen.uya` 新增两枚跨文件滚动存取口（B1 就要，B2 用现成的）：
```uya
export fn tui_scroll_state(out_scroll: &usize, out_follow: &bool) void
export fn tui_scroll_set(scroll: usize, follow: bool) void
```

### 9.2 验收基线（改动前已存）

`./build/uya-agent --no-dsh-config --tui-demo` 改动前的逐字节输出已存
`/tmp/tabs-baseline-tui-demo.txt`（374 行）；B1/B2/B3 每轮都要重跑并 `cmp`。

### 9.3 B2 算法定稿（预研回填）

1. **读盘预算**：`term/watch.uya` 新增 `export fn watch_poll_max(w, min_ms, max) usize`
   （返回本次读到的字节数）与内部 `watch_read_more_max(w, max)`；老的
   `watch_poll(w, min_ms) bool` 改成薄包装、等价于 `max = 64 × 16384`（老的 1 MiB 上限），
   **`/watch` 行为逐字节不变**。标签侧单拍预算 `ATABS_TICK_MAX = 64 KiB`，追平最多 4 拍/次 tick。
2. **播种**：`watch_begin` 之后、首次读盘之前，`w.off = atabs_tail_off(path, 64 KiB)`
   —— 从 `size - want` 往后找第一个 `'\n'`，返回其后一字节；找不到退 0（从头发，正确但慢）。
   `'\n'` 不会出现在 UTF-8 多字节序列内部 ⇒ 行首即字符边界，**不需要**再按 UTF-8 对齐。
   `dropped` 交给 `watch_begin` 归零，**禁止**在已有内容的 Watch 上直接改 `off`。
3. **终态**：`watch_mark_ended(w, deleg_status_name(st), secs)` 文案 `[已结束 · <name> <secs>s]`；
   之后 `w.ended = true`，pump 首行早退（`watch_poll` 自己不判 ended，标签侧必须判）。
   隐藏期间已终态的标签：切过去先播种+补读，再补结束行。
4. **内容变更才重排**：`gen` 只在 ① 首读/追平后 `abs_len` 变、② `watch_retarget`、
   ③ `mark_ended`、④ `watch_trim` 丢了前缀 这四处自增；显示层 `gen != seen_gen` 才重排。
5. **缓冲收缩**：`buf_reserve` 翻倍增长 ⇒ 256 KiB 文本实际可驻留 ~512 KiB；
   agent 层 pump 之后对 `rendered` 调 `buf_shrink`（`bufx.uya`），把 20 标签最坏占用
   从 ~10 MiB 压到 ~5 MiB。
6. **归属与释放顺序**：`rendered/partial/path/call` 只归 agent 层（`watch_stop` 释放），
   `rows/md/ix` 只归显示层（`tabsbar_sync_end`/`tabsbar_clear` 释放 + `tui_lineidx_reset`）。
   close 的顺序固定为「显示层先放手，agent 层后释放」。
7. **夹取唯一实现**：`screen.uya` 新增两个纯函数
   `tui_scroll_clamp(total, area_rows, sc_in, &pin_end, &pin_top) usize` 与
   `tui_win_start(total, view_rows, sc_in, &out_scroll, &out_pad) usize`；
   `tui_auto_end_scroll` 与 `tui_build_chat` 改调它们（分支顺序逐条照搬），
   标签路径只传 `total = v.n` / `area_rows`，并回写 6 个 `g_tui_visible_*` / `g_tui_more_*`。
8. **不许在绘制期调 agent 侧**：`tabsbar_draw_*` 只读 `TabView`；读盘与重排只发生在
   `atabs_tick` 推 sync 之前的一瞬间。
9. **自测计数口**：`atabs_reads()` / `atabs_reset_reads()` 放 agent 层，断言
   「同一毫秒两次 tick 只读一次盘」「非活动标签 0 次读盘」「close 后不再读盘」。

## 10. 实施与验收

### 10.1 落地位置（与 §9.1 契约一致）

| 层 | 文件 | 职责 |
|---|---|---|
| 显示层 | `src/term/tui/tabs.uya` | `TabView` 标签表、标签条绘制/命中/滑窗、子标签正文排版缓存；`tabsbar_drop_layout` 供 agent 层回收正文前先放手 |
| agent 层 | `src/agent/ag_tabs.uya` | 1 Hz 只读对账、每标签一份 `Watch`、`/tab` 命令族、`Atab.started_ms` 秒数回退、2 MiB 全局上限回收 |
| 自测 | `src/selftest/tuis_tabs.uya` | `tui-tabs` 轮：夹具日志 + 假 `g_deleg` 槽位，不 spawn 真子进程 |

B3 相对 B1/B2 只做收口，三处功能补全：

1. **结束行秒数回退**：`Atab` 增加 `started_ms`（`atabs_create` / `atabs_update`
   从 `d.started_ms` 抄下来），`atabs_secs` 在槽位已被回收时回退到它 —— 否则标签
   留驻之后结束行永远是 `[已结束 · idle 0s]`。
2. **正文总量上限**：`ATABS_BODY_TOTAL_MAX = 2 MiB`，`g_atabs_cap` 可被自测口
   （`atabs_test_cap`）改小；`atabs_enforce_cap` 反复挑**最老的非活动且有正文**的
   标签回收（① `tabsbar_drop_layout` ② `watch_stop` + `watch_empty` ③
   `seeded = false; gen++`），活动标签一个字节都不动。`tabsbar_sync_row` 收到
   空正文指针时**真的**清 `body` / `has_body`。
3. **`/tab` 清单标出活动与已结束**：活动项前加 `*`（main 也标），`Atab.ended`
   的项尾巴加 `(已结束)`。既有逐字节断言相应更新两条（见 §10.2 的自测说明）。

### 10.2 验收命令与结论（B3 收口轮实测）

| 命令 | 结论 |
|---|---|
| `rm -rf build/uyacache && make build` | 通过：清缓存全量重编成功，链接后 `link-audit` 通过 |
| `make lint-size` | 通过：本次改动的 3 个 `.uya` 文件满足 AGENTS.md 三条指标 |
| `make tui-selftest` | 通过：`selftest[tui-tabs] ok（… /终态/上限/清空全过）` |
| `make panel-selftest` | 通过：`SELFTEST PANEL PASS`（`subagent-panel` / `live-cfg` 全绿） |
| `./build/uya-agent --no-dsh-config --tui-demo` 对比 `/tmp/tabs-baseline-tui-demo.txt` | 逐字节相同（`cmp` 无输出，`DEMO_IDENTICAL`） |
| 全量 `--selftest`（清掉模型环境变量，`UYA_BIN=./uya/bin/uya`） | 仅 `workflow` 轮红：真 `uya run` 子进程的既有失败，预-B1 基线同样红；其余轮次全绿。`san-shell` 偶发红，与本轮无关 |

> 零标签的判据是**逐字节**的：`--tui-demo` 快照 `cmp` 相同才算过，不是「看起来差不多」。

同步更新的既有断言（规格真的变了，不是为了让测试变绿）：

* `tuis_tabs_cmd_case` 的裸 `/tab` 清单：`标签：main · …` → `标签：*main · …`
  （活动项加 `*`）；并新增两条：切到 sub-2 之后清单是
  `标签：main · sub-1 ● · *sub-2 ✓（Ctrl+B 切换）`，槽位消失之后是
  `标签：*main · sub-1 ●(已结束)（Ctrl+B 切换）`。

### 10.3 已知限制

* 只播种日志尾部 64 KiB（`ATABS_SEED_MAX`）：更早的历史不回放，要全量看走 `/watch`。
* 子标签正文不支持拖选复制（main 支持）—— 拖选链路只认转录条目的编号。
* `/watch` 模态浮层保留，与标签是两条查看路径；两者状态完全隔离，不共享滚动位置。
* 标签位置固定在转录区顶部（设计 §9 定稿），不在面板下沿。
* 2 MiB 是**软闸门**：如果活动标签自己的正文就超上限，它不回收（用户正看着），
  上限只在有非活动正文可丢时生效。
