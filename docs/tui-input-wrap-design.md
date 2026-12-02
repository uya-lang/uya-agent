# 输入框自动折行（本轮设计）

## 目标

TUI 输入面板里，**一行文本超过面板可用宽度时按显示列自动折到下一行**，
面板随显示行数长高（仍受现有上限约束），超过上限时随光标滚动；
硬换行（`ctrl+j` / `alt+enter`）语义、空输入首帧、历史行为不变。

用户现场：敲一长段话时输入行只画得下前 N 列（后面被 `…` 裁掉），
光标跑到屏幕外——折行是"看得全 + 光标看得见"的正面修法。

## 现状与根因

* `src/term/tui/screen.uya` 的 `tui_input_lines()` 只数 `'\n'`，
  `tui_draw_panel_rows()` 每个逻辑行画一次 `tui_put_clipped(..., width - 2)`：
  一行太长就被裁，折行不存在。
* `tui_input_cursor_line_col()` 的"行"是逻辑行；`tui_cursor_place()` 直接
  用它算屏幕行，所以长行的光标列会超出 `cols`（终端夹到最后一列）。
* `tui_panel_height(in_lines)` 拿"输入行数"算面板高（上限 10、且 ≤ rows-6），
  这里要换成"显示行数"，其余不变。
* `src/term/tui/keys.uya` 的 `tui_in_up/down()`：单逻辑行走历史，多逻辑行
  按显示列对齐——折行之后要改成"单显示行走历史，多显示行按显示列对齐"。

## 几何口径（唯一来源）

* 文本起点列 = `TUI_BODY_COL + 2 = 6`（`❯ ` 占 `TUI_BODY_COL..+1`，
  续行 `tui_pad_to(content_col + 2)` 对齐到同一列）。
* 绘制侧今天写的是 `width = cols - 5`、`tui_put_clipped(..., width - 2)`；
  即每行**最多画 `cols - 7` 个显示列**，最后一列留给插入点。
  折行宽度就取这个数：
  `W = cols > 7 ? cols - 7 : 1`
  （`6 + W == cols - 1`，插入点最多落在最后一列）。
* 不改正文/转录侧的折行（`tui_wrap_into`）——两者职责不同，别合并。

## 行模型（display row）

1. 按 `'\n'` 切逻辑行，区间 `[ls, le)`（`le` 是 `'\n'` 或缓冲尾）。
2. 每个逻辑行至少 1 行；行内用 `tui_in_step()`（与光标同一口径：
   TAB=4 列、ESC 序列=1 列、控制字节=1 列、宽字符按 `tty_char_cols`）
   贪心装满 `W` 列就换行；**绝不切开一个 UTF-8 字符/宽字**。
   单个字宽 > `W`（只有 `W < 2` 的退化终端）时独自占一行，由
   `tui_put_clipped` 兜底。
3. 恰好 `W` 列宽的文本 == **1 行**（不产生空尾行）；插入点允许落在列 `W`
   （即终端最后一列）。
4. 尾随 `'\n'` 仍是"多一个空逻辑行"（与今天的 `tui_input_lines` 一致，
   `"a\n"` = 2 行）。

## 光标映射

* `(row, col)` → 字节：光标属于满足 `cur <= le` 的第一个逻辑行；
  - `cur == le` → 该行最后一行，`col = 该行显示宽`（可 == W）；
  - 否则取 `start <= cur < end` 的显示行（折行边界上的光标自动落到
    **下一行第 0 列**，这是本轮的固定口径），`col = 显示宽([start, cur))`。
* `(row, col)` → 字节（↑/↓ 用）：目标行里第一个"显示宽 >= col"的偏移，
  夹到该行行尾；`col >= 行宽` 时：
  - 目标行是逻辑行的**最后一个**显示行（行尾 = `le`）→ 落在行尾（插入点可在行尾）；
  - 目标行是**折行边界**行（行尾 = 下一显示行首字节，不是 `'\n'`/缓冲尾）→
    落在**最后一个显示单元的起点**。为什么不能直接返回行尾：那个字节位置在正向
    映射里属于下一行第 0 列，一次 ↑ 就只会横跳、不竖移（`len % W == 0` 时必现）。
* `tui_input_cursor_line_col()`（export，自测在用）**只改口径**：
  line 变成显示行号，col 是显示列。TAB 用例（100 列 → (0, 6)）不变。

## 接线

* `screen.uya` 新增（全部 `fn`，本仓模块级名字全局合并，keys 直接调用）：
  `tui_input_wrap_width()`、`tui_input_rows(width)`、
  `tui_input_row_range(width, row, off&, len&)`、
  `tui_input_cursor_rowcol(width, row&, col&)`、
  `tui_input_rowcol_off(width, row, col)`。
* `tui_build_home()` / `tui_build_chat()`：`in_lines = tui_input_rows(W)`；
  `g_tui_in_lines` 从此表示**显示行数**（它的两个读者 `tui_cursor_place` /
  浮层重画都用这同一个口径，改一处即可）。
* `tui_draw_panel_rows()`：按显示行取 `[off, len)` 画；`ln == 0` 仍画
  `❯ `（非空输入）或占位，其余行 `pad_to(content_col + 2)`；
  现有 `panel_h` 上限与"视图起点随光标"逻辑一行不改。
  * 该函数已有 167 行（存量），新增逻辑放进新函数，别继续往里堆。
* `keys.uya`：`tui_in_up/down()` 改为
  "显示行数 == 1 → 历史；否则同显示列上下移一行（首/末行 no-op）"。
  Home/End/ctrl+a/ctrl+e/ctrl+k 仍按**逻辑行**（不动）。
* `frame.uya`：补两个只读 getter `tui_cursor_row()` / `tui_cursor_col()`
  给自测断言真光标落点（现在只有 `tui_cursor_on()`）。

## 不改的语义（边界）

* 不做横向滚动（DESIGN.md 里"输入行不跑马灯"的口径继续成立）。
* ask 弹窗的自定义回答行、`/title` 的单行输入语义都是**单行**，不在本轮。
* `↑` 在折行首行仍是 no-op（与今天硬多行首行一致）；只有单显示行才翻历史。
* 空输入（1 显示行）时首帧必须与今天**逐字节相同**（`--tui-demo` 判据）。

## 自测（新轮 `tui-input-wrap`）

新文件 `src/selftest/tuis_input_wrap.uya`；`tuiselftest.uya` 里在
`tui-frame` 之后挂一轮。夹具一律 `tuis_reset` + `betui_add_user`（进对话态，
面板贴底、几何确定）：

1. **长单行折行**：80×24，`W=73`，200 个 `x` → 3 显示行、面板 4 行、
   `tui_panel_top_row() == 24 - 1 - 4`；三段逐行对得上；插入点
   `(2, 54)`；`tui_cursor_row/col` 落在面板第 3 个输入行、列 `6+54`。
2. **↑/↓ 按显示行**：40 列（`W=33`）100 字符 → 4 行；从尾 `(3,1)`
   ↑ 三次到 `(0,1)`，再 ↑ 不动；在 `(2,1)` 处插 `Q`，断言字节 67
   被替换（= 折行坐标到字节的反向映射）。
3. **硬换行不回归**：`"abc\ndefgh"` → 2 行、面板 3 行；尾部 ↑ + 插 `!`
   得到 `"abc!\ndefgh"`（与 tui-keys 老判据同形）。
4. **宽字符不切半**：40 列、18 个 `中` + `end` → 2 行（16 个 / 2 个 + end），
   逐行文本对得上，`tuis_scan_rows` 全绿（无 ESC/NUL、每行 ≤ cols）。
5. **面板封顶 + 随光标滚**：40×12 → 面板 6 行（≤ rows-6）、输入可见 5 行；
   300 字符（10 显示行，每行 33 列，段首带 `R0`…`R9` 标记）→ 屏幕上
   只有 `R5` 起的 5 行、`R0` 不在屏上；`tui_panel_top_row() == 12-1-6`；
   光标行/列可见（`tui_cursor_row` 落在面板内）。
6. **浮层重画**：长输入 + `tui_overlay_list(...)` + `tui_build()` 之后，
   面板仍是折行后的样子（`g_tui_in_lines` 口径对）且 `tui_nrows() == rows`。
   再加一档**带真滚动**的浮层（40×12 + 10 段标记）：视口仍从 R5 起、光标可见。
7. **边界**：恰好 `W` 列 → 光标 `(0, W)`、面板 1 输入行（无空尾行）；`W+1` →
   `(1, 1)`；`2W` → `(1, W)`；尾随 `'\n'`（`"33x\n"` → `(1, 0)`）；`"\n\n"` →
   `(2, 0)`；面板上限 10（40×40、13 段 → `panel_top == 40 - 1 - 10`）。
8. **`↑` 在 `col == W` 的退化**（F1 回归）：40 列 66 个 `x`（= `2W`）光标
   `(1, 33)`，按一次 ↑ 必须落到 `(0, 32)`（上一显示行的最后一个字起点），
   不许停在 `(1, 0)`；再按一次 ↑ 是首行 no-op。

反假绿对照（各自单独回退会当场红）：把 `tui_input_wrap_width` 改回
"返回超大值"（等价不折行）⇒ 1/4/5 红；把 ↑/↓ 改回逻辑行 ⇒ 2 红；
把绘制换回 `tui_input_lines()` ⇒ 1/5 红。

## 验收命令（改完只跑这一遍）

```bash
make build 2>&1 | tail -5          # 0
make lint-size                     # 0（--changed 口径）
make doc-cover                     # 0（新文件头四行 + 每个 fn 有注释）
UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent --selftest   # 全绿（含新轮）
./build/uya-agent --no-dsh-config --tui-demo | diff - /tmp/tui_demo_before.txt  # 空输入首帧逐字节不变
```

## 风险

* **口径漂移**：折行宽度与绘制裁剪必须同源（都取 `W`），否则行尾会多出
  `…` 或半个字。靠"每行内容都是整字 + 宽 ≤ W"这条不变量兜。
* **光标行错位**：`tui_cursor_place` 与 `tui_draw_panel_rows` 必须用同一份
  `(row, col)`；两者都走 `tui_input_cursor_rowcol`。
* **性能**：第一版实测 200 KB 单行每帧 ~146 ms（HEAD 18.6 ms）、200 KB/2000 行
  ~87 ms（HEAD 8 ms）：每定位一个可见显示行都从缓冲头重走一遍 + 每字节走
  `tty_utf8_next`/`tty_char_cols`。修法两条（本轮一起做）：
  ① `tui_in_step` 加 ASCII 快路（`0x20..0x7e` 直接 1 列 1 字节，与两条
  tty 函数对 ASCII 逐字节一致）；② 绘制时**一次遍历**收集可见显示行区间
  （≤ `panel_h-1` ≤ 9 行，固定数组），别再逐行从头重扫。
  目标：200 KB 单行每帧回到 ~3 趟全长扫描的量级（与 HEAD 同阶、常数 ≤2×）。
  输入上限 200 KB 不变。
* 回退：本轮只动输入面板与 ↑/↓ 路由，删除新函数并恢复
  `tui_input_lines()` 调用即可回到旧行为（selftest 单独一轮，可整轮摘掉）。
