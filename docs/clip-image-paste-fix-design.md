# 剪贴板粘图两处修复：回合运行中贴不上 + 图片被当乱码文本

> 现场：deepin-terminal 1592 列、TUI 标签页；两次粘贴的截图回执。
> 结论先行：两个症状是**两条独立的缺陷**，各由一处代码修掉，改的文件不重叠。

## 1. 现象（用户报告的两种）

1. **回合运行中按 ctrl+v 贴图没有反应** —— 模型在思考 / 流式输出 / 跑工具时贴图，
   图既没挂上，文本也没进输入行（没有任何回执）。
2. **图片有时被当文本贴上** —— 回执是「已粘贴剪贴板文本（9156 字节），回车发送」，
   **没有来源后缀**，输入行是一串乱码。9156 字节正是那张 PNG 的大小。

## 2. 已确认的事实（读代码 + 现场）

### 2.1 症状 1：请求槽是单槽，泵点不取 PASTE

- `src/term/tui/hook.uya`：ctrl+v 只是把 `TUI_REQ_PASTE` 写进**唯一**的请求槽
  `g_tui_req`（`src/term/tui/hook.uya:58`）。
- 空闲主循环会用 `tui_take_request()` 取走并执行 `agent_clip_paste(cfg)`；
  但回合运行中的主循环是 `agent_pump_block()`（`src/agent/ag_plan_pump.uya` 路径），
  它**只**取自己关心的那些请求（tasks / mode / copy / queue-undo / sess-all），
  **没有 PASTE 的取用口** —— 于是在运行中按 ctrl+v，请求一直躺在槽里没人执行，
  而任何后续按键（tab、ctrl+t……）写槽时又把它覆盖掉 → 「按了没反应」。
- 实测：`selftest[tui-select]` 里原有用例只覆盖了空闲路径。

### 2.2 症状 2：X11 读方向三处「该拒没拒」

现场环境（已核对）：`XDG_SESSION_TYPE=x11`、`DISPLAY=:0`；PATH 里**没有**
`xclip` / `wl-paste` / `xsel` / `pngpaste`；deepin-terminal 6.5.21 不实现 OSC 5522。
因此这次粘贴只能走 `src/media/clipx.uya` 的 X11 支路，且 `clip_src_hint()` 对
「X11 且非 SSH」返回空串 —— 与回执里**没有来源后缀**完全吻合。

`src/media/clipx.uya` 里三处缺陷叠加：

1. `clipx_convert()` 只按「事件类型 31」认领 SelectionNotify，**不校验
   requestor / selection / target**。上一次 `image/png` 转换的**迟到**应答会被
   这一次 `UTF8_STRING` 的等待窗口收下（`XSelectionEvent` 的 target 是图片 atom，
   但函数直接返回了它的 property）。
2. `clipx_getprop()` 用 `AnyPropertyType` 读、**不回传属性类型**，`clipx_read_target()`
   也不校验 —— owner 对 `UTF8_STRING` 请求回一段属性类型为 `image/png` 的字节，
   照样被塞进 `CLIP_TEXT` 的 Buf。
3. 属性 atom 整轮复用，`buf_reset(out)` 在**取数之后**才执行，上一档的字节串到下一档。

顺带查出两个**既有** bug（都会让「对端拒绝」失效）：

- `SelectionNotify.property` 读的是 `[16]`（= target），正确是 `[20]`（已对照
  `/usr/include/xcb/xproto.h:1129-1138` 的 `xcb_selection_notify_event_t` 线格式）。
  property 永远非 0 → 「对端拒绝（property=None）」这条分支从未触发过。
- `GetProperty` 用 **4 字节对齐后的应答长度**当数据长度（67 字节的 PNG 被读成 68，
  多出的 1 个填充字节进了文本）。

## 3. 方案（两条线，改的文件互不重叠）

### 线 A：泵点当场执行 PASTE（`src/term/tui/hook.uya` + `src/agent/ag_plan_pump.uya`）

- 新增 `tui_take_paste_request()`：**只**认 PASTE，其它请求原样留在槽里
  （不能抢别人的请求 —— 槽是单槽，抢错一个就会吞掉 tab / mode 的意图）。
- `agent_pump_block()` 每轮开头调 `agent_pump_paste_request()`：`g_pump_cfg == null`
  时**不取**，留给空闲主循环（否则会把请求吞掉且不执行）。
- `selftest[tui-select]` 增加「泵点确实取到了 ctrl+v 置的 PASTE」判据。

### 线 B：X11 读方向三重校验 + 字节兜底

- `clipx_convert` 改为三元认领（`clipx_notify_ok`），不匹配的应答**跳过继续等**；
  转换前先 `DeleteProperty` 清属性（`clipx_clear_prop`），`read_target` 入口清 out。
- `clipx_getprop` 回传类型 atom 与 `format`，按 `n-items × format/8` 取**精确**字节数，
  并循环处理 `bytes-after`。
- `clipx_type_ok`：图片档的属性类型必须**就是**那一档的 atom；文本档只认
  `UTF8_STRING` / `STRING` / `TEXT` / `text/plain`；TARGETS 只认 `ATOM`；
  两档都接受 `INCR`（大图必然走这条）。
- `clipx_paste` 把 TARGETS 读**一次**再本地比对（`clipx_list_has`），四档图片依次试，
  最后试文本。
- 兜底（`src/media/clipkind.uya`，纯函数 + `agent_clip_paste` 调用）：`CLIP_TEXT`
  只说明「来源说是文本」，不说明字节真是文本 —— 按字节再判一次：认识的图片走
  `agent_image_attach_bytes`，二进制明确回一句「不像文本，已忽略」，**绝不插进输入行**。
- `selftest[clip-x11]`：应答三元 / 属性类型闸门 / TARGETS 本地比对 / 载荷分类。

## 4. 验收

| 命令 | 结果 |
|------|------|
| `make build` | 通过（link-audit：无 PT_INTERP、无 NEEDED） |
| `make tui-selftest` | 通过（在修复工作区与 `/tmp` 下全绿；主检出的环境注记见 §5） |
| `UYA_SELFTEST_CLIP_ONLY=1 ./build/uya-agent --selftest` | 通过（6 轮，含新增 `clip-x11`） |
| `make lint-size` | 通过（改动 5 个文件满足 AGENTS.md 三条指标） |
| `make codegen-audit` | 通过（没有切片描述符强转） |

红前证据（两个 worker 各自先做红再转绿）：

- 线 A：把 `tui_take_paste_request` 临时改成 `return false` →
  `selftest[tui-select] FAIL: ctrl+v 置的粘贴请求泵点没有取到`。
- 线 B：把三元认领 / 属性类型 / 列表比对临时改成 `return true` →
  `selftest[clip] FAIL: 文本档收下了 image/png 的属性（PNG 字节会被当文本）` 等 8 条失败。

## 5. 非目标 / 风险

- **不改**桌面剪贴板来源的仲裁顺序（终端 OSC 5522 → Windows → X11 → helper）。
- **不改** `CLIPT_READ_MS = 10000`（慢 SSH 下的读预算，既有风险，另案）。
- X11 支路的理论最坏停顿仍是「每档图片各有一次 2.5 s 等待」；稳态实测 < 10 ms。
  本次没有引入新的等待，反而把 TARGETS 的往返从「每档一次」减成「整轮一次」。
- `src/agent/ag_interactive_tasks.uya` 已 **2289 行**（>2000 属既有欠账，本次 +22 行）；
  `clipx_paste` 拆成 `clipx_setup` + `clipx_try_image` 是因为原函数已到 98/100 行。
  两处都记在这里，不假装「已修」。
- 归因注记（不是本改动的回归）：在**主检出**（`/home/winger/uya-agent`）里跑
  `make tui-selftest` 会红在 `tui-worktree: wt_provision 没建出 worktree`
  （note=「already inside a session worktree」）。同一个二进制在 `/tmp` 与
  修复用的 linked worktree 里跑**全绿**，说明它取决于主检出这一份工作区状态
  （本机 `.git/dsh-worktrees/` 下有 30 个注册 worktree），与本补丁的代码无关；
  换新工作区验证即通过。

## 6. 文件清单（谁改谁）

| 文件 | 改动 |
|------|------|
| `src/term/tui/hook.uya` | +`tui_take_paste_request()`（只认 PASTE） |
| `src/agent/ag_plan_pump.uya` | 泵点每轮调 `agent_pump_paste_request()` |
| `src/selftest/tuis_sel.uya` | 泵点取 PASTE 的判据 |
| `src/media/clipx.uya` | 三元认领 / 类型闸门 / 清属性 / 精确字节数 / TARGETS 一次读 |
| `src/media/clipkind.uya`（新） | 载荷分类纯函数 |
| `src/agent/ag_interactive_tasks.uya` | `CLIP_TEXT` 按字节兜底分类 |
| `src/selftest/st_clip.uya` | 新增 `clip-x11` 轮 |
| `src/selftest/selftest.uya` | 注册 `clip-x11` |
| `Makefile` | `clipkind.uya` 入 SRC |

## 7. 落地清单（合入后补）

| 症状 | 修复 | 回归判据 |
|------|------|----------|
| 回合运行中 ctrl+v 贴图没反应 | 泵点新增 PASTE 取用口，`g_pump_cfg == null` 时留给空闲主循环（`a5f89b9`） | `selftest[tui-select]`：「粘贴只认自己」+ 泵点取到 PASTE |
| 图片被当乱码文本贴上 | SelectionNotify 三元认领 + 属性类型闸门 + 精确字节数 + 载荷分类兜底（`6ad36f9`） | `selftest[clip-x11]`：应答三元 / 类型闸门 / TARGETS 比对 / 载荷分类；现场 9156 字节那一类 PNG 必须判为 `CLIPKIND_IMAGE` |

未覆盖（诚实记账）：

- 没有 PTY 级断言最终回执**措辞**（只有函数级判据 + 真机夹具）；
- `latepng`（迟到应答）只在真机夹具上跑过修复后行为，修复前行为由纯函数用例证明；
- 没有在 deepin-terminal 里做一次「运行中贴图」的人工回归（需要图形终端交互）。
