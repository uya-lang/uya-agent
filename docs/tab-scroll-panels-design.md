# 标签条全量展示 + 面板滚动（P192）

状态：设计定稿，实施中。
用户原话：

> 修复标签的展示方式：全部展示，下拉按钮左边添加左右滚动标签的按钮，左右滚动保持main始终再第一个标签，下拉选择和只是将选中的标签高亮选中，main tui 里的 agents 支持上下翻滚，支持鼠标和键盘滚动，点击直接跳转到选中的标签
>
> tasks也支持滚动

## 1. 目标

1. **标签条全量展示**：取消 P189 的紧凑折叠（`main` + 活动格 + `▾`）。
   有子标签时标签条始终占 1 行；放不下的标签用**左右滚动按钮**翻看，
   `main` 永远固定在第一格（列 0）。
2. **滚动按钮在 `▾` 左边**：右侧固定 6 列控制区，依次是
   ` ◂`（左滚）、` ▸`（右滚）、` ▾`（下拉列表）；**每个按钮恰好 2 个字符宽**
   （2 显示列：1 列前导空格 + 1 列字形），三个按钮合计 6 列：
   `◂` = `[cols-6, cols-4)`，`▸` = `[cols-4, cols-2)`，`▾` = `[cols-2, cols)`。
   可滚方向用 `TUI_ST_ACCENT`，不可滚方向用 `TUI_ST_DIM`。
3. **下拉列表**：打开时**不切换**活动标签；`* ` 前缀标在当前活动标签那一行，
   初始高亮 `g_tui_ov_sel` 也停在该行。↑/↓（以及滚轮）只移动高亮/选中行，
   不切标签；回车或鼠标点击某一行才直接跳到该标签（既有 `atabs_ov_pick`）。
4. **tasks / agents 常驻块可上下滚动**：
   * 块内容不再因为终端矮而退化/截断（TUI 下保留完整内容，最多受字节上限约束）；
   * 视口高度 = `min(总行数, room)`，可滚动查看全部行；
   * 鼠标滚轮在块上滚动块（不在块上仍滚转录）；
   * 键盘：点击块（非子代理行）聚焦，`↑/↓` 逐行、`pgup/pgdn` 翻页、
     `home/end` 顶/底、`esc` 取消聚焦；其它按键先取消聚焦再照常处理；
   * 点击 agents 箱体里的子代理行（`│ ● sub-N ...`）直接跳到该 `sub-N` 标签；
   * 滚轮事件开始携带坐标（SGR x/y），`tui_handle_one` 对滚轮也恰好消费一次坐标。

非目标：不改转录区滚动键位（PgUp/PgDn、Ctrl+↑/↓、Ctrl+Home/End、滚轮）；
不改窗口列表条目顺序/文案；不改 `--tui-demo` 零标签/零任务快照。

## 2. 标签条契约（`src/term/tui/tabs.uya`）

* `tabsbar_height()` 仍只在「只有 main」时为 0；有任意子标签/用户标签时为 1。
* 新增全局：
  * `g_tabsbar_left0/left1`、`g_tabsbar_right0/right1`（每帧重算；无条/高度 0 清 0）
  * `g_tabsbar_scroll_id: i32 = 0`（窗口第一个非 main 标签的 id；0 = 从第一个子标签起）
* 新增导出：
  * `tabsbar_left_hit(r, c) bool` / `tabsbar_right_hit(r, c) bool`
  * `tabsbar_scroll_left() bool` / `tabsbar_scroll_right() bool`
    （移动窗口一格，返回是否变化并置脏）
  * `tabsbar_scroll_can_left() bool` / `tabsbar_scroll_can_right() bool`
* 布局：
  * `avail = cols > 6 ? cols - 6 : 0`；控制区固定在 `[cols-6, cols)`（窄屏保证
    `dd0/dd1` 仍是 `[cols-2, cols)`，其余按钮放不下时热区为 0）。
  * `main` 永远从列 0 开始画（宽超过 `avail` 时按既有 `tabsbar_draw_clipped`
    截断并记录实际列区间）。
  * 非 main 标签按槽位顺序从 `first`（由 `g_tabsbar_scroll_id` 定位）开始画，
    整格放得下就画完整格；第一个非 main 格放不下时允许截断显示（保证右滚后
    至少有进展）；后续放不下就停。本帧没画出的槽位 `col0/col1/close0/close1=0`。
  * 若从 `first` 开始所有剩余标签都能放下且 `first > 1`，窗口回卷到起点
    （`scroll_id = 0`），即没有溢出时按钮只是占位，不保留无用偏移。
  * 提示行 `tabsbar_hint_draw(col, avail)`，右边界为 `avail`，不与控制区重叠。
* 自动露出活动标签：在 `tabsbar_switch` 里调整窗口：
  * 活动是 main：`scroll_id = 0`；
  * 活动标签已在当前窗口内：**不动**窗口（点可见标签不跳回起点）；
  * 否则令新的 `first` 为满足「main + first..active 的宽度 ≤ avail」的最小
    槽位；若活动格单独都放不下则 `first = active`。
  * 关闭/对账后 `scroll_id` 指向的标签不存在时回卷到 0。
* `hook.uya` PRESS 分支：在 `tabsbar_dd_hit` 之后、`tabsbar_hit` 之前判
  `tabsbar_left_hit` / `tabsbar_right_hit`，命中就调用对应滚动函数并 return。
* `tabsbar_hit/pick/close_hit` 不包含控制区；`tabsbar_dd_hit` 仍只认 `▾` 两列。

## 3. 下拉列表契约（`src/agent/ag_tabs.uya` + `src/term/tui/diff.uya`）

* `atabs_ov_open`：
  * **删除** `tabsbar_show_main()` 调用；不切活动标签。
  * 条目：第一行 `main` 或 `* main`（活动是 main 时）；每个 used atab 一行
    `规范名 [标题]`，活动那行前缀 `* `；末尾 `＋ 新建终端`（永不 `*`）。
  * 记录活动条目下标 `sel`（main=0；否则 1 + 在 used atab 中的序号；找不到回 0）。
  * `tui_overlay_list(...)` 之后调 `tui_ov_sel_set(sel)`。
* `diff.uya` 新增 `export fn tui_ov_sel_set(i: usize) void`：
  夹取到 `[0, g_tui_ov_n)`，设置 `g_tui_ov_sel`，调 `tui_ov_sel_into_window()`，
  置脏；`g_tui_ov_n == 0` 时 sel/top 归 0。
* `tui_ov_key` 列表分支：`TUI_K_WHEEL_UP` / `TUI_K_WHEEL_DOWN` 映射为
  `tui_ov_sel_move(TUI_K_UP/DOWN)`（只动高亮，不切标签；reader/diff 自己的
  滚轮分支在前面已处理）。
* `tui_ov_tabs_click` 既有行为不变：按当前窗口映射行 → 设 `g_tui_ov_sel` →
  `tui_ov_accept()` → 泵点/主循环 `atabs_ov_pick` 切标签。
* `screen.uya` 的 `tui_build` pane 分支条件改为
  `tabsbar_pane_active() && !tui_overlay_open()`，保证 pane 活动时浮层也画得出来。

## 4. tasks / agents 块契约（`src/term/tasks.uya` + `src/term/view.uya` + `src/term/tui/screen.uya`）

* `view_agents_text`：去掉 `VIEW_AG_MAX=4` 截断，显示**全部**运行中子代理
  （仍只收 `DELEG_RUNNING`）；头部 `agent/agents r/used`、每代理 2 行、底框不变。
* `tasks_try`：
  * TUI 下 `box_rows = TASKS_TUI_BOX_MAX`（64），不再受 `TASKS_BLOCK_MAX_ROWS`
    截断；
  * 行数 ≤ room 的检查只对非 TUI（tty 面板块）生效；TUI 允许完整内容超出
    room，由视口滚动查看；字节预算仍生效。
* `screen.uya` 状态（`tasks_free` 调 `tui_tasks_scroll_reset()` 复位）：
  * `g_tui_tasks_off: usize` 当前滚动行偏移；
  * `g_tui_tasks_h: usize` 上一帧视口行数；`g_tui_tasks_row0: usize` 块首行；
  * `g_tui_tasks_focus: bool` 块聚焦态。
* 新增导出（`screen.uya`）：
  * `tui_tasks_scroll_up(n) bool` / `tui_tasks_scroll_down(n) bool`
  * `tui_tasks_scroll_home()` / `tui_tasks_scroll_end()`
  * `tui_tasks_wheel(up: bool)`（内部步长 `TUI_TASKS_WHEEL_STEP=3`）
  * `tui_tasks_scroll_pos() usize` / `tui_tasks_scroll_total() usize` /
    `tui_tasks_scroll_rows() usize`
  * `tui_tasks_scroll_reset()`
  * `tui_tasks_focus() bool` / `tui_tasks_focus_set(on: bool)`
  * `tui_tasks_block_hit(r, c) bool`：行在
    `[row0, row0 + h)`，列在 `[TUI_PREFIX_COL, cols-2)`（极窄回退 `[0, cols)`）。
  * `tui_tasks_agent_at(r, c) i32`：命中块且该绝对行含 `│ ● sub-N` 时返回 N，
    否则 0（只认 agents 箱体头行，不认 tasks 箱体的 `子代理` 汇总行）。
  * `tui_tasks_key(ev) bool`：未聚焦返回 false；聚焦时
    `↑/↓` 1 行、`pgup/pgdn` 一页（`max(h-1,1)`）、`home/end` 顶/底、`esc`
    取消聚焦，均返回 true；其它键取消聚焦并返回 false。
* 绘制 `tui_draw_tasks_block(tasks_h, r_in)`：
  * `tasks_h == 0`：清 `h/row0/off/focus` 后返回。
  * 记录 `row0 = r_in`、`h = tasks_h`；夹取 `off ≤ max(total - tasks_h, 0)`。
  * 若 `off + tasks_h < total`：画 `tasks_h - 1` 行内容（从 `off` 起），
    末行画 `… 还有 N 行`（`N = total - (off + tasks_h - 1)`）；
    否则画 `tasks_h` 行内容（到底时最后一行就是内容最后一行，不再显示尾巴）。
  * 每行仍走 `tui_pad_to(TUI_PREFIX_COL)` + `tui_marquee_put(TUI_MQ_TASKS_BASE+drawn, ..., avail_c, TUI_ST_DIM)` + `tui_fill_row(cols)`。
  * 函数保持 ≤100 行，超了就拆 helper。
* `tui_tasks_prepare(room)` 不变：返回 `min(g_tui_tasks_n, room)`。
* `tui_build` pane 分支：进入前清 `g_tui_tasks_h = 0`、`g_tui_tasks_focus = false`。
* `tui_draw_tasks_block` 在 home/chat 都调用，两处都记录 row0，点击/滚轮都可用。

## 5. 鼠标 / 键盘路由（`src/term/tui/keys.uya` + `src/term/tui/hook.uya`）

* `keys.uya` 的 `tui_mouse_finish`：滚轮分支解析 `ix=arg1, iy=arg2`，改调
  `tui_mouse_push(ix, iy, TUI_K_WHEEL_UP/DOWN)`（不再无坐标 `tui_ev_push`）。
  注释同步：PRESS/DRAG/RELEASE/WHEEL 都带坐标。
* `tui_handle_one`：
  * `has_xy = PRESS|DRAG|RELEASE|WHEEL_UP|WHEEL_DOWN`，在入口统一
    `tui_mouse_xy(&mrow, &mcol)` 恰好一次；
  * `nsel` 清理条件改为 `!(PRESS|DRAG|RELEASE) || ev == PRESS`（滚轮仍清）；
  * 浮层分支前若浮层开着：清 tasks 聚焦（可选），既有浮层处理不变；
  * PRESS 分支：
    * 顶部先 `tui_tasks_focus_set(false)`（点任意处先取消旧聚焦）；
    * 既有 `▾` / 标签条 / pane 早退不变；
    * pane 早退之后、`tui_sel_begin` 之前：
      `if tui_tasks_block_hit(mrow, mcol)`：
      `aid = tui_tasks_agent_at(mrow, mcol)`；`aid > 0` 且
      `atabs_has(aid)` → `atabs_switch_to(aid)`，置脏；否则落 notice；
      `aid == 0` → `tui_tasks_focus_set(true)`；都 return（不起选区）。
  * 滚轮分支（在 `tabsbar_pane_active()` 守卫之后）：
    `if tui_tasks_block_hit(mrow, mcol) { tui_tasks_wheel(ev == WHEEL_UP); return; }`
    否则走原 `tui_scroll_up/down(TUI_WHEEL_STEP)`。
  * 键盘：在鼠标分支之后、`TUI_K_CHAR` 之前插入
    `if (tui_tasks_key(ev)) { return; }`（仅键盘事件调用；鼠标分支已 return）。
  * 帮助文案补一句：点任务/子代理块聚焦后 ↑/↓/pgup/pgdn 滚动；点子代理行跳标签。

## 6. 改动文件与并行拆分

| 子任务 | 文件 |
|---|---|
| sub-001 标签条 | `src/term/tui/tabs.uya`、`src/term/tui/hook.uya`（仅滚动按钮点击）、`src/selftest/tuis_tabs.uya` |
| sub-002 下拉 | `src/agent/ag_tabs.uya`、`src/term/tui/diff.uya`、`src/agent/ag_plan_pump.uya`（注释）、`src/selftest/tuis_panein.uya`、`src/selftest/tuis_ptytab.uya` |
| sub-003 块内容+滚动 API | `src/term/view.uya`、`src/term/tasks.uya`、`src/term/tui/screen.uya`（含 pane 分支 `!tui_overlay_open()`）、`src/selftest/tuis_title_ask.uya`（E 段+直接 API）、`src/selftest/st_view_watch.uya` |
| sub-004 路由 | `src/term/tui/keys.uya`、`src/term/tui/hook.uya`（滚轮坐标/块点击/滚轮/聚焦键/帮助）、`src/selftest/tuis_sel.uya`、`src/selftest/tuis_tail.uya`、`src/selftest/tuis_title_ask.uya`（路由端到端测试） |
| sub-005 验收 | 全量命令 + 基线 cmp |

## 7. 验收

```bash
make build
make lint-size
make doc-cover
make tui-selftest
make panel-selftest
./build/uya-agent --no-dsh-config --tui-demo > /tmp/after.txt
cmp /tmp/blk-baseline-tui-demo.txt /tmp/after.txt
```

自测必须钉住：

1. 标签条：全部展示、控制区 6 列、main 固定列 0、左右滚窗口移动/回卷、
   活动自动露出、点击可见标签不重置窗口、隐藏格热区归零、`◂/▸/▾` 命中边界、
   28/40 列不超宽、零标签不占行。
2. 下拉：打开不切活动；`* ` 与初始高亮在活动行；↑/↓/滚轮只动高亮；
   回车/点击行跳转；pane 活动时浮层照常显示。
3. 块：完整内容（agents 全部运行中）；视口高度、滚动偏移/夹取、尾行
   `… 还有 N 行`、到底显示真正最后一行；滚轮在块上滚块、块外滚转录；
   点击非代理行聚焦、点击代理行跳 `sub-N`；聚焦后 ↑/↓/PgUp/PgDn/Home/End/Esc
   与其它键取消聚焦；滚轮坐标队列恰好消费一次。
4. 基线：`--tui-demo` 逐字节不变。
