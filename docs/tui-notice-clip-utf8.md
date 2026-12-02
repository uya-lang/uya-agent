# TUI 转录尾部「多余输出」：NOTICE 512 B 截断切在多字节字符中间

> 用户报告：「修复多余的输出，看看是不是和切片打印有关」。
> 本文是这条线的设计 / 取证记录。同一条线落了三处修复（NOTICE 截断的 UTF-8
> 边界、结算通知的 C 串误用、`watch_since` 的切片长度），见 §9。

## 1. 现象（截图取证）

截图 1592×124，deepin-terminal，字体 Noto Mono 15px（**一格 9px、宽字符 18px**），
16 色档。红框内 3 行、红框上方 1 行上下文：

| 行 | 颜色 | 内容 |
|----|------|------|
| A（框外） | 绿 = SGR `32`（`TUI_ST_OK` / `TUI_ST_ADD`） | 工具块 / diff 的绿色行 |
| B | 灰 = SGR `2`（`TUI_ST_DIM`） | `118 tok/s \| 缓存命中 99% \| 输入 18.4M tok · 输出 78.6K tok` |
| C | 灰 | **一个 `�`（U+FFFD）** + 一条 **163 列**宽、`─` 拼成的制表线 |
| D | 灰 | `…（诊断已截断，全文见会话日志 diag/dump 与 --debug-dump）` |

## 2. 已确认的事实

1. **B 行是 `st_line` 的尾部**（`src/session/stats.uya:711`）：` | ` 分组的字段
   顺序、` tok/s`、`缓存命中 N%`、`输入 … tok · 输出 … tok` 三项逐字吻合。
   数字 `18.4M / 78.6K / 99%` 与 rtos-c6 的 ralph 子会话
   `session-79780535-…-r1`（sub-135 第 1 轮）**10:19:30** 的累计账目逐位吻合
   （billed 18,432,397 → `18.4M`；out 78,577 → `78.6K`）。它是**诊断文本里夹带的
   统计行**，不是脚注：脚注只有一个字节起点、且永远在屏幕最后一行（`tui_build_chat`
   的 `footer_h = 1`），而 C、D 两行在它下面。
2. **D 行是 `TUI_NOTICE_CUT`**（`src/term/tui/entry.uya:255`）→ B、C、D 三行属于
   **同一条被 512 B 上限截断的 NOTICE**。
3. **C 行的菱形是 U+FFFD**：把 Noto Mono 15px 的 U+FFFD 渲染出来与截图逐像素比对，
   形状（菱形 + 中间笔划）与尺寸一致。也就是说屏幕上那个「多余的字」是**替换字符**。
4. 条目 text 的不变量是「**清洗之后**的屏幕文本」（`src/term/tui/entry.uya:1147`
   起的注释、踩坑 169）。绘制路径不再清洗，所以条目 text 里出现的孤立续字节会被
   终端各画成一个 `�`。

## 3. 根因

`tui_notice_append`（`entry.uya:259-279`）的 512 B 上限用的是**字节**切片：

```uya
} else if e.text.len + take > TUI_NOTICE_MAX {
    take = TUI_NOTICE_MAX - e.text.len;   // ← 字节数，可能落在字符中间
```

`p` 在进来之前已经清洗过（`tui_notice_append_foreign` → `tui_clean_into`），
但**截断发生在清洗之后**：切点落在多字节字符中间时，条目 text 末尾留下 1–2 个
孤立续字节。绘制路径按「已经清洗过」处理、不做二次清洗 ⇒ 屏幕上多出 `�`。

这与 §19 踩坑 51/54/161 是同一族：**长度按字节算，边界却没按编码算**。

## 4. 方案

* `tui_notice_append`：算出 `take` 之后，**回退到字符边界**
  （`while take > 0 && tty_is_cont(p[take]) { take = take - 1; }`）。
  切点正好落在边界上时 `p[take]` 是引导字节，循环不进。
* 512 B 上限、`TUI_NOTICE_CUT` 文案、`tui_clean_into` 的折叠口径**都不动**
  （它们是踩坑 169 的成果）。
* 自测：源文本 171 个「中」（513 B），进一条 NOTICE → 截断点必然落在第 171 个
  「中」的中间；断言条目 text 在截断标记之前**以完整字符结尾**、屏幕里没有孤立
  `�`、截断标记仍然出现。

## 5. 验收

* A1 `make tui-selftest` 通过（含新增用例）。
* A2 `make build`、`make lint-size`、`make codegen-audit` 通过。
* A3 512 B 诊断文本块的**生产者**审计有结论（file:line + 调用链，或明确证据
  说明不在已知 fd 2 写入口里）。已知：本机 30 小时内所有会话日志里**没有**任何
  `diag/dump` 事件同时含 `tok` 或 `─`，所以这条 NOTICE 不是 `out_diag` 打的，
  而是某处直接写 fd 2 的成品文本块。

## 6. 附带发现（同一族：按长度/按 C 串打印，审计 sub-3 报告）

这几处与「多余的输出」同源，按修一条、提交一条的顺序处理：

1. **CSTR（最可能是截图那条 NOTICE 的生产者）**
   `src/term/view.uya:1482`（`view_jobs_note`）、`:1535`（`view_agents_note`）、
   `src/agent/ag_workspace_model.uya:661`（`/workspace` 无参回执）：
   `tty_puts(&tty_ui, 2, line.ptr)` 的契约是 **C 串**（`tty_puts` 内部
   `bufx_cstr_len`），而实参是没有 NUL 结尾的 `Buf.ptr` ⇒ 从 `len` 一路扫到堆里
   第一个 0，把**堆尾巴**写进 fd 2。TUI 里这段进通道 2 = 一条 NOTICE，
   堆尾巴里如果是刚释放的 `g_tui_stats` / 面板块，就正好是「统计行 + 制表线 +
   非 UTF-8 字节（→ `�`）」。修法一行：`tty_write(&tty_ui, 2, line.ptr, line.len)`。
2. **END（坑 161 同族，真越界读）** `src/term/watch.uya:497`
   `return w.rendered.ptr[rel: w.rendered.len];` —— 第二个操作数是**长度**，
   这里传的是**终点**；`rel > 0` 时多读 `rel` 字节堆内存，滚动模式 `/watch`
   逐拍把它写到 fd 2（越写越长）。应为
   `w.rendered.ptr[rel: w.rendered.len - rel]`。现有自测只测 `from = 0`
   （`src/selftest/st_view_watch.uya:603`），所以一直假绿。
3. **BYTECUT（同族，低优先）** `src/term/tui/entry.uya:370`（`p + (n - TUI_ENTRY_MAX)`
   头部整块截断）与 `:381`（尾部丢弃点）、`src/term/tui/keys.uya:901`（输入行上限）。
   大块/粘贴的切点落在汉字中间时，屏幕上（或提交给模型的正文里）多一个 `�`。

## 7. 生产者定位结论（审计 sub-2）

截图那条 NOTICE 的写入链已定死（与 §6.1 同一处）：

```
deleg_check → deleg_settled（子代理结算）
  → view_agents_note（src/term/view.uya:1528）
      → view_agents_note_text（收据行 + 子代理 PTY 末行预览）
      → tty_puts(&tty_ui, 2, line.ptr)          ← C 串契约，line 没有 NUL
          → tty_write(..., bufx_cstr_len(line.ptr))
              → tui_sink_bytes(2, …)            ← TUI 激活时
                  → tui_sink_line → tui_notice_append（512 B 上限 + CUT）
```

要点（逐条都有代码依据）：

* `buf_new` 是 `malloc` 不清零、`buf_append` 不补 NUL、`buf_reserve` 是 `realloc`
  ⇒ `bufx_cstr_len` 从 `line.len` 起把**回收堆里的上一任文本**一起写进 fd 2。
  这就是「一条短收据后面跟着一段与它无关的成品文本」的唯一形态；
  3622 个 `session.jsonl` 里都搜不到这段文本，正因为它从未被日志记录（不是 `out_diag`）。
* 条目（含 NOTICE）统一过 mdview 排版（`entry.uya` 的 `tui_entry_layout`），
  `---`/`***`/`___` 行会被渲染成 **`─` × bw 的规则行**（`MDV_ST_RULE → TUI_ST_DIM`），
  bw = 当时画布宽度 —— 截图 C 行的 163 列灰线就是这么来的。
* 统计行来自被越界读到的堆块：脚注文本 `g_tui_stats`（`ag_title_prompt.uya` 的
  `agent_stats_sync` → `st_line`）或子代理 PTY 末帧的脚注行（`deleg_drain` 原样进
  `d.buf`，`tui_clean_into` 只剥 ESC、保留行文本）。
* 越界读的起点落在 `─`（`E2 94 80`）中间时，孤立续字节被 `tui_clean_into` 折成
  `U+FFFD` ⇒ 截图 C 行开头的 `�`；512 B 字节切片再补 `TUI_NOTICE_CUT`
  （上一节已把切片修到字符边界）。

修法：三处 `tty_puts` 改 `tty_write(&tty_ui, 2, buf.ptr, buf.len)`（见 §6.1）。

## 8. 非目标 / 风险

* 不改转录区 / 脚注 / 状态区的排版。
* 不降低 `TUI_NOTICE_MAX`（上限本身是对的：一条 4 KiB 网关错误体会冲掉整屏）。
* 若 A3 定位到「成品面板块被直接写 fd 2」，再单开一条修复；本轮只出证据。

## 9. 落地清单（本线六处，各带一条回归判据）

| 症状 | 修复 | 回归判据 |
|------|------|----------|
| C 行开头的 `�`（512 B 切在字符中间） | `tui_notice_append` 截断回退到 UTF-8 字符边界 | `selftest[notice-utf8-clip]` |
| B/C/D 整块「多余的输出」（堆尾巴进 NOTICE） | 三处结算通知/回执改 `tty_write` + 显式长度 | `selftest[agents-note-tail]` |
| 滚动模式 `/watch` 每拍多撒一串垃圾（切片长度） | `watch_since` 用 `rendered.len - rel` | `selftest[watch-since-rel]` |
| 超大工具块/回放块的首字节是半个字 | `tui_entry_append` 头部整块截断跳过续字节 | `selftest[entry-head-utf8]` |
| 长流式正文中间一个坏字符（接缝） | 尾部丢弃先回退 `keep`，按实际丢弃记账 | `selftest[entry-seam-utf8]` |
| 超长粘贴末尾半个字（会发给模型） | `tui_in_insert` 的上限切点回退到字符边界 | `selftest[in-cap-utf8]` |

六处都用 `make build` + `make tui-selftest` + `make lint-size` +
`make codegen-audit` 验收；`selftest/st_view_watch.uya` 保持 2000 行
（新用例搬进 `selftest/tuis_watch_since.uya`）。三条「字节切点」用例都用
「把回退循环改成 `while false`」反证过会红。

审计里还剩一条**不同类**的可疑点（未修、另排期）：`src/term/tui/watch.uya`
的浮层行预算用非饱和减法（`avail - 3` / `avail - 2`，循环条件只保证
`avail > 2`），入口 `avail ∈ {3,4}` 时可能回绕成极大值，把动作项整段画到
右边框之外。它是「预算下溢」不是「切片长度」，与本线不同源。
