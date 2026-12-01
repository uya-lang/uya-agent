# 转录区多标签 v2：结束即收、手动关闭、主转录同款正文

> **已被 v3 取代**：用户要求改成 tmux 式 PTY + 真 TUI（见
> [tui-agent-tabs-v3-design.md](tui-agent-tabs-v3-design.md)）。本文件保留作为
> 「为什么日志级渲染看不到逐字思考」的分析与 v2 试错记录，实施以 v3 为准。

状态：已被 v3 取代；其中「结束即收」（§1 目标 1）由 P157 落地到日志级标签，
正文渲染口径以 v3 为准（见 [tab-auto-close-design.md](tab-auto-close-design.md)）。
对应需求（用户原话）：

> 已结束的子代理就应该删除标签，除非再用 `/watch` 查看，要有关闭标签的入口和
> 快捷方式，子代理的输出格式也要和监工的转录显示一样，能实时显示。

## 1. 目标

1. **结束即收**：子代理进终态（DONE/FAILED/KILLED 或槽位被回收）后，标签自动
   删除；活动标签被删则回 main。想回看已结束子代理的过程，继续用 `/watch sub-N`
   （槽位还在时照旧可用；`/watch` 的数据源是会话日志，与标签无关）。
2. **手动关闭有入口有快捷方式**：
   * 标签条每个子标签右侧画一个 `×`，鼠标左键点它关掉该标签（点标签名仍是切换）；
   * `Ctrl+X`（0x18）关掉**当前**标签（活动是 main 时无动作）；
   * `/tab close`（裸）关当前标签；`/tab close <N|done>` 保留。
3. **正文格式与主转录一致**：子标签正文不再直接贴 `/watch` 的扁平文本（带
   `[step N]` 标记、没有角色小标题、思考压成一行），而是按**主转录条目**的口径
   渲染：
   * 助手正文 → `◆ 助手` 小标题 + mdview 排版（标题/列表/代码块同款）；
   * 思考 → `✻ 思考` 小标题 + 普通折行、暗显；
   * 工具结果 → 主代理的工具块（`✓/✗` 行 + 摘要/正文），样式按工具行分类；
   * `[turn 开始]` / `[step N]` / `[started]` 等标记行**不显示**（主转录也不显示）。
4. **实时**：活动子标签的日志泵从 1 Hz 提到 200 ms 一档（同一毫秒去重照旧），
   对账（建/删标签、状态字形）仍 1 Hz；非活动标签照旧不读盘。

**不是**让子代理以 `--tui` 运行：子代理是 headless（`quiet=true`、fd 1/2 →
`/dev/null`、自成会话），它只把事件实时写进自己的会话日志；父进程的标签是这份
日志的增量渲染视图。给子代理开 TUI 会与「管道只承载终态答复」「子进程不碰终端」
这两条既有协议冲突，也解决不了格式问题。

## 2. 结构：agent 产「块」，显示层按主转录条目排版

旧链路：`Watch.rendered`（扁平文本）→ `mdv_layout_into` 整块 → 画。
新链路：

```
会话日志增量行 ──watch_block_of──▶ Buf blocks（逐块编码）──tabsbar_sync_row──▶
显示层 tabsbar_layout：逐块用主转录条目的排版/样式口径 → rows + sty（逐字节样式）
```

* **块编码**（agent 层写、显示层读，`tabsbar_blk_put` 是唯一写入口）：

  ```
  每个块 = kind:1 字节 | len:8 字节小端 | text:len 字节（不含结尾换行）
  kind: 1 = 助手正文（markdown） 2 = 思考（纯文本） 3 = 工具块（主代理口径的整块）
  ```

* **事件 → 块**（`term/watch.uya` 新增 `watch_block_of`，只给标签用，`/watch`
  的 `watch_render_event_w` 一个字节都不动）：
  * `assistant/message` → ASSIST，text = `content` 原文（空 content 的
    tool_calls 消息跳过）；
  * `assistant/reasoning` → REASON，text = `reasoning_content` 原文；
  * `tool/call` → 只把 `callId/name/arguments` 暂存进 `Watch.call`，**不出块**
    （主转录也是结果到了才出工具块，避免「先出头、再出整块」重复）；
  * `tool/result` → TOOL，配对成功用 `view_replay_block(name,args,result,
    view_lines())` 重画（子代理是 `--quiet`，日志里没有 `display`，这是主代理
    回放用的同一条渲染器）；配不上退化成主代理的裸结果首尾行；
  * 其余类型（turn/step/session/stats/…）→ 不出块。
* **显示层逐块排版**：
  * ASSIST：`◆ 助手`（pad 4，强调色）+ `mdv_layout_into(budget = cols-3)`，
    逐字节按 `tui_style_from_mdv` 落样式；
  * REASON：`✻ 思考`（pad 4，暗显）+ `tui_wrap_into(budget)`，正文暗显；
  * TOOL：`tui_wrap_into(budget)`，每行按 `tui_tool_line_style` 选样式（主转录
    的同一判定），工具块自带的前导换行照留（主转录 `betui_add_tool_block` 也是
    整块进条目，前导空行是它的既有形状）；
  * 正文行统一 pad 2（`TUI_BODY_COL - 2`），预算 `cols - 3`（与
    `tui_entry_ensure_wrap` 的 `width - indent - 1` 同口径）。
  * `rows` 存**已含缩进的最终行**；`md` 改名语义为 `sty`（每字节一个
    `TUI_ST_*`），绘制时按同样式分段 `tui_put`，不再二次 pad。
* **`gen`**：块数/内容变化、重定位（ralph 换轮）、回收时自增；显示层
  `gen != seen_gen || w != width` 才重排。

## 3. 图片注释：生命周期

| 事件 | 行为 |
|---|---|
| 子代理 start（RUNNING 槽位出现） | 对账建标签（不抢焦点） |
| 子代理进终态（槽位 status != RUNNING） | **删除标签**；activity = 它时回 main；id 记进 closed 表（槽位还在时不重建） |
| 槽位被回收（used=false） | 删除标签（若还在）；closed 表随之忘记该 id |
| `Ctrl+X` / `×` / `/tab close`（裸） | 关当前标签；显示层先放手，agent 侧后释放 |
| `/tab close <N|done>` | 保留（`done` 在自动收口之后通常是空操作） |
| `/watch sub-N` | 与标签无关的模态跟随；已结束但槽位还在时照旧可看 |

* 「显示层先放手、agent 层后释放」顺序不变：`tabsbar_sync_*` → `watch_stop`
  + 标题/路径/块缓冲释放。
* 关标签时若 id 还在 `g_deleg` 且仍是 RUNNING，不重建（尊重「关」这个动作）；
  `/watch` 仍可看。

## 4. 实时口径

* `atabs_tick()` 从 `tui_tick()` 每帧调用（`tasks_tick` 里原来那个 1 Hz 心跳
  里挪出来；agent 泵点上那一次保留，内部自节流）。
* 两档节流（都不是 1 Hz 一刀切）：
  * **对账** `ATABS_TICK_MS = 1000`：读 `g_deleg` 建/删标签、更新字形；
  * **正文泵** `ATABS_PUMP_MS = 200`：只泵**活动**标签，单拍仍 64 KiB × 最多
    4 拍；同一毫秒不读第二次（自测钉）。
  * 活动标签变化（切标签）时两档都立即跑一拍。
* 正文有变化才 `gen++` + `tui_mark_dirty()`；无变化不置脏。
* 非活动标签仍一拍都不读盘（内存与 IO 纪律不变）。

**粒度必须说清：200 ms 不等于 token 级流式。** 会话日志是**事件级**的：
`assistant/message` 与 `assistant/reasoning` 要等这一步的模型响应**结束**才整块
落盘（`agent_log_assistant` / `agent_note_reasoning` 都在收尾处），只有
`tool/call` / `tool/result` 是逐次落盘。所以 200 ms 泵的真实收益是「事件落盘后
≤200 ms 上屏」，不是「一边想一边看」：思考块与正文都会在该步响应完整结束后
整段出现（主转录的转录区同样只在事件边界落条目；逐字思考是状态行的另一条
链路，那条链路的数据根本不在子代理日志里）。

想看到「思考中」的逐字过程，只能让子代理把思考增量写进日志（新事件类型或
只读 sidecar 文件），再让标签按增量聚合 —— 那会牵动 `--resume` 的历史折叠
口径与 `/watch` 的扁平渲染，本次不做；`/watch` 现有的粒度也是事件级。

## 5. 接口冻结（v2）

```uya
// term/tui/tabs.uya
export const TABS_BLK_ASSIST: u8 = 1;
export const TABS_BLK_REASON: u8 = 2;
export const TABS_BLK_TOOL: u8 = 3;
export fn tabsbar_blk_put(b: &Buf, kind: u8, p: &const byte, n: usize) bool
export fn tabsbar_close_req(id: i32) void          // hook 按键/鼠标只记意图
export fn tabsbar_close_take(out_id: &i32) bool    // agent 层消费
export fn tabsbar_close_at(col: usize, out_id: &i32) bool  // 本帧 × 的列命中
// tabsbar_sync_row 的 body 参数语义改为「块缓冲」；签名不变。

// term/watch.uya
export const WBLK_NONE: u8 = 0;
export const WBLK_ASSIST: u8 = 1;
export const WBLK_REASON: u8 = 2;
export const WBLK_TOOL: u8 = 3;
export fn watch_peek_line(w: &const Watch, from: usize, out: &Buf,
                          next: &usize) bool
export fn watch_read_ex(w: &Watch, max: usize) usize
export fn watch_block_of(line: &[byte], out: &Buf, call: &WatchCall) u8

// term/tui/entry.uya（主转录与标签共用同一份折行/画行）
export fn tui_entry_wrap_detached(e: &TuiEntry, width: usize) void
export fn tui_entry_draw_detached(e: &const TuiEntry, k: usize) bool

// agent/ag_tabs.uya
export fn atabs_test_pump_ms(ms: u64) void   // 自测改泵档（0 = 立即）
```

## 6. 键盘 / 鼠标

| 输入 | 行为 |
|---|---|
| `Ctrl+X`（0x18） | 关当前标签（main 上无动作）；`TUI_K_CTRL_X = 38` |
| 标签条 `×`（每个子标签右侧） | 鼠标左键关该标签；点标签名仍切换 |
| 点标签条其它列 | 切换（行为不变） |
| `Ctrl+B` | 循环下一个（不变） |

帮助文本、`/tab` 用法、README 两处同步改。

## 7. 分批与文件

| 批 | 文件 | 内容 |
|---|---|---|
| V1（并行） | `term/tui/tabs.uya` | 块排版/绘制、`×` 与关闭请求/命中、`tabsbar_blk_put` |
| V1（并行） | `term/watch.uya`、`term/view.uya` | `watch_peek_line` / `watch_read_ex` / `watch_block_of`；`view_lines()` 取当前工具正文档位 |
| V2 | `agent/ag_tabs.uya`、`term/tasks.uya` | 块生产、自动收口、关闭消费、两档节流、`atabs_close`、上限记账 |
| V2（并行） | `term/tui/keys.uya`、`term/tui/hook.uya` | `Ctrl+X`、鼠标 `×`、帮助 |
| V3 | `selftest/tuis_tabs.uya` | 新规格断言（含主转录同款逐行/样式比对、自动收口、快捷键、200 ms 泵） |
| V3 | `docs/…`、`DESIGN.md` §11.10、README | 文档收口 |

## 8. 验收判据

1. `make build`、`make lint-size` 通过（新增行 ≤80 列、新函数 ≤100 行、
   `tabs.uya` / `ag_tabs.uya` / `tuis_tabs.uya` 均 ≤2000 行）。
2. `make tui-selftest`、`make panel-selftest` 通过。
3. 新断言：
   * 子代理进 DONE/FAILED/KILLED ⇒ 标签消失、活动回 main、id 不被重建；
     槽位消失同样删除；
   * `Ctrl+X` / 鼠标 `×` / `/tab close` 三条路都能关当前标签，关后
     `atabs_live_bytes() == 0` 且不再读盘；
   * 标签正文与主转录**同一份排版**：同一夹具事件在 headless 主转录与子标签
     两屏上逐行（文本 + 样式）相同；`[step`/`[turn`/`[started` 不出现；
     助手标题有 md 样式、思考标题暗显、工具行 `✓` 是 OK 样式；
   * 实时：把泵档调到 0，同一毫秒外的一次 tick 就能接上新增事件；非活动标签
     0 次读盘。
4. `./build/uya-agent --no-dsh-config --tui-demo` 与改动前快照逐字节相同
   （零标签零影响；本文件不改 main 转录那一行）。
5. 全量 `make selftest`：与预改动基线比较（已知 `workflow` 轮环境性红）。

## 9. 风险

* `tabs.uya` / `ag_tabs.uya` 都接近 1000 行，新增代码仍受三条硬指标约束；
  超过就拆文件（`tabsbar_` 显示层 / `atabs_` agent 层已分开）。
* `tui_entry_wrap_detached` / `tui_entry_draw_detached` 是从主转录抽出来的共享
  实现：抽取时必须**只搬移、不重写**，并用 `--tui-demo` 逐字节 + 全量
  `tui-selftest` 钉住主转录零回归。
* `view_replay_block` 会碰显示层的全局 scratch（`g_view_block` / diffx）：
  `/watch` 早已在泵点走同一条渲染器，标签沿用同一风险面；不在绘制期调用，
  只在 tick 推 sync 之前调用。
* 子代理日志没有 `display`（`quiet=true`）：工具块必须用
  `view_replay_block` 重画，不能等 `display`，也不能照抄 `/watch` 的
  `view_render_block(..., 0)`（那会只剩一行）。
* 自动收口后用户可能来不及看最后一眼：想看已结束的走 `/watch`（文档写明）。
