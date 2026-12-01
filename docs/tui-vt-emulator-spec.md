# 内置终端：真 VT 仿真规格（E1 / E2）

配套设计：[tui-agent-tabs-v3-design.md](tui-agent-tabs-v3-design.md)。本文是
`src/term/emu.uya`（由 `src/web/ttyemu.uya` 迁来）升级为实现规格；E1/E2 的
worker 按本文实现、按 §9 的向量自测。

> **状态（E1/E2 已落地）**：`src/term/emu.uya` + `emu_op.uya` + `emu_vt.uya`
> 已提交（`508bc86` / `d7ca7e5`），§9 的 32 条向量在
> `src/selftest/emu_vt.uya` 全绿，挂在 `make tui-selftest` 的
> `selftest[emu-vt]`；`--web` 与 TUI pane 共用这套解释器，`make web-selftest`
> 无回归。下面的规格保留为**实现契约**，不是待办。

## 1. 目标 / 非目标

* 目标：把现有「只认 TUI 6 类序列」的解释器升级成能给 `$SHELL`、`less`、
  `vim`、`htop` 用的 VT 仿真；web 的 `--web` 用同一个解释器，必须不回归。
* 非目标（E3 再做）：滚动回看/复制模式、鼠标上报转发、括号粘贴注入、
  OSC 52 剪贴板、sixel/kitty 图形、DCS 里的终端查询（除 DSR/DA 外）。
* 鼠标/粘贴**只跟踪模式标志**（`?1000/1002/1006/2004`），不实现转发；E3 用。

## 2. 文件拆分（硬指标：文件 ≤2000 行、函数 ≤100 行、行宽 ≤80 码点）

原 `src/web/ttyemu.uya`（1450 行；E1 起纯移动成 `src/term/emu*.uya`，原文件已删）
加 VT 必然超。拆成（Makefile `SRC` 里按顺序）：

| 文件 | 内容 |
|---|---|
| `src/term/emu.uya` | `EmuCell`/`EmuGrid`、`emu_init/free/resize/clear`、网格读写、`emu_row_text/emu_text/emu_snapshot/frame_changed/invalidate`、JSON 输出、响应缓冲 |
| `src/term/emu_vt.uya` | 解析器：C0、ESC、CSI（参数/私有标记/中间字节）、OSC/DCS、UTF-8 跨包、`emu_feed` 主体、SGR |
| `src/term/emu_op.uya` | 编辑操作：滚屏（LF/RI/IND/NEL/SU/SD/IL/DL）、擦除（ED/EL/ECH）、插入删除（ICH/DCH）、光标移动/定位/保存恢复、制表位、字符集、备用屏切换 |

* 符号仍然并入同一个命名空间；`web/*` 里的调用点不改名（`emu_*`）。
* 大函数按终字节/语义拆小（每个 ≤100 行）；不要用函数指针表（uya 不便），
  用「if 终字节 → 调一个 helper」的扁平分派，helper 每个只做一组。
* 文件头注释写清不变量（现在的三条要保留并扩展）。

## 3. 状态模型

```
EmuCell { ch: u32, fg: i32, bg: i32, fg_v: i32, bg_v: i32, obj_id: i32,
          attr: u8, wide: u8 }            // wide: 0 普通 / 1 宽字首 / 2 续格
EmuGrid {
  cells: &EmuCell, alt_cells: &EmuCell,   // 动态分配；alt 惰性
  cols, rows, ncell: usize,
  cx, cy: usize,                          // 0 基
  wrap_pending: bool,                     // 最后一列刚写满，下一个字符要折行
  cursor_on: bool,
  fg, bg, fg_v, bg_v, attr,               // 当前 SGR
  saved: 8 组 {cx,cy,fg,bg,fg_v,bg_v,attr,charset,origin}（ESC7/8 与 CSI s/u 共用一组即可，但嵌套要能存）
  top, bot: usize,                        // 滚屏区，含端点，0 基
  origin_mode: bool, autowrap: bool, insert_mode: bool,
  g0, g1: u8, gl: u8,                     // 字符集：0=ASCII / 1=DEC 图形
  tabs: [bool: EMU_MAX_COLS],             // 制表位；resize 时重建
  st: u8, params[16]: i32, nparam, priv: u8, inter: u8,
  osc: Buf, osc_kind: u8, title: Buf, resp: Buf,
  pend[4], pend_n,                        // 半个 UTF-8
  prev: [Buf: EMU_MAX_ROWS], prev_st: [Buf: EMU_MAX_ROWS],
  have_prev: bool,
}
```

* `cells` 按 `cols*rows` 用 `malloc(cols*rows*@size_of(EmuCell))` 分配，失败则
  `emu_init` 返回 false；`emu_free` 幂等；`emu_init` 可重复调用（先 free）。
* `alt_cells` 在第一次 `?1049h/?47h` 时分配并清零；`?1049l` 后保留不 free
  （再进备用屏直接 reuse，进时清屏）。
* **索引一律 `y*g.cols + x`**，删掉所有 `y*EMU_MAX_COLS` 写法；`EMU_MAX_ROWS/COLS`
  只做上限夹取（保持 200/500）。
* resize：分配新主缓冲，旧内容按左上角 `min` 拷贝，其余填空白；备用屏同样；
  `top=0, bot=rows-1`；`cx/cy` 夹取；`wrap_pending=false`；`tabs` 重建（8 列
  默认 + 旧制表位落在新宽内的保留）；`prev` 失效。
* 空白格：`ch=' '`、`wide=0`、`attr=0`、`obj_id=0`；fg/bg 用默认值（0）。
  **擦除/滚屏产生的新格用当前 bg/fg/attr**（BCE：vim 等依赖背景色擦除）。

## 4. 解析器

* 状态：GROUND / ESC / CSI / OSC / OSC_ESC / STR（DCS/PM/APC/SOS 吞到 ST）/
  ESC_INTER（`ESC (` 等）。
* GROUND 控制字节：
  * `0x07` BEL：忽略（不响铃；将来可回调）。
  * `0x08` BS：`cx>0` 则 `cx--`；清 `wrap_pending`。
  * `0x09` HT：跳到下一个制表位（不超过 `cols-1`）；清 `wrap_pending`。
  * `0x0a` LF、`0x0b` VT、`0x0c` FF：换行（区域内滚动，见 §5）。
  * `0x0d` CR：`cx=0`；清 `wrap_pending`。
  * `0x0e` SO / `0x0f` SI：选 G1/G0。
  * 其余 C0、`0x7f`：忽略。
* ESC：
  * `7` 保存光标+属性+字符集/原点模式；`8` 恢复。
  * `D` IND（下移/滚）、`E` NEL（CR+下移）、`M` RI（上移/反滚）。
  * `H` HTS（在 cx 设制表位）。
  * `c` RIS：整屏复位（清主/备、光标 0,0、默认属性、默认滚屏区、制表位复位、
    G0/G1 复位、原点/自动换行/插入模式复位）。
  * `(` `)` `*` `+` + 终字节：G0/G1/G2/G3 字符集，只认 `0`（DEC 图形）与
    `B`（ASCII），其余忽略；`ESC # 8` = DECALN（全屏 'E'，光标回 0,0）。
  * `]` OSC：按 kind（0/1/2）存标题，其他忽略；BEL 或 `ESC \` 结束。
  * `[` CSI。
  * `P` `X` `^` `_`：字符串，吞到 ST（`ESC \`）或 BEL。
  * 其他终字节：忽略（`=`/`>` 键盘模式、`N`/`O` 等）。
* CSI 解析：参数字节 `0-9`、`;`（空参数按缺省）、`:`（SGR 子参数，先当 `;`）、
  私有标记 `< = > ?`（只认 `?`）、中间字节 `0x20-0x2f`（累加，通常忽略）、
  终字节 `0x40-0x7e`。参数上限 16 个，多余丢弃。
* CSI 终字节（E1+E2 全做）：
  * `@` ICH、`A` CUU、`B` CUD、`C` CUF、`D` CUB、`E` CNL、`F` CPL、
    `G` CHA、`H`/`f` CUP、`I` CHT、`J` ED、`K` EL、`L` IL、`M` DL、
    `P` DCH、`S` SU、`T` SD、`X` ECH、`Z` CBT、`` ` `` HPA、`a` HPR、
    `d` VPA、`e` VPR、`g` TBC、`h`/`l` SM/RM（含私有）、`m` SGR、
    `n` DSR、`c` DA、`r` DECSTBM、`s` 保存光标、`u` 恢复光标、
    `b` REP（重复上一字符 n 次）、`q` DECSCUSR（忽略）、`t` 窗口操作（忽略）。
  * 缺省参数：A/B/C/D/E/F/G/H/f/I/L/M/P/S/T/X/Z/`/a/d/e/I 为 1；J/K 为 0；
    r 缺省 `1;rows`；SGR 缺省 0。
  * 所有移动都夹在 `0..cols-1` / `0..rows-1`（原点模式下夹在滚屏区内）。
* OSC：`0`/`2` = 标题（存 `title`，E3 用）；`1` 图标名忽略；`8` 超链接忽略；
  `52` 剪贴板忽略；未知忽略。到 BEL/ST 结束，最长 512 字节。

## 5. 操作语义

* **换行 LF**：`cy < bot` → `cy++`；`cy == bot` → 区域内上滚 1 行；
  `cy > bot`（在滚屏区下方）→ `cy = min(cy+1, rows-1)`。`wrap_pending=false`。
* **RI**：`cy > top` → `cy--`；`cy == top` → 区域内下滚 1 行。
* **IND = LF（不 CR）、NEL = CR + LF**。
* **上滚 n**：区域内每行上移 n（区域外的行不动），底部 n 行用当前属性填空白；
  光标不动、`wrap_pending=false`。**下滚 n** 反之。
* **SU/SD** = 上滚/下滚 n（默认 1）。
* **DECSTBM `r`**：`top=p0-1`、`bot=p1-1`，夹取到 `0..rows-1` 且 `top<bot`；
  光标回到 `(top,0)`（原点模式）或 `(0,0)`；`wrap_pending=false`。
* **CUP/HVP**：1 基；原点模式下行号相对 `top`；夹取。
* **CUU/CUD/CNL/CPL/VPA**：在滚屏区内/外都夹到 `0..rows-1`；原点模式限制在
  滚屏区。**CUF/CUB/CHA/HPA**：夹 `0..cols-1`；清 `wrap_pending`。
* **ED**：0=光标到屏幕尾（含光标格）、1=屏幕头到光标（含）、2=整屏、
  3=滚回缓冲（E3 忽略）。**EL**：0/1/2 同理（行内）。用当前属性填空白。
* **ECH n**：从光标起 n 格填空白（不移动光标）。
* **ICH n**：行内光标处插入 n 空格，右侧右移出界丢弃；**DCH n**：删 n 格，
  右侧左移，行尾补空白。光标不动。
* **IL n**：`cy..bot` 内插入 n 空行（下方移出区域丢弃），光标列 0。
  **DL n**：删 n 行，下方上移，底部补空行，光标列 0。
* **TAB**：默认每 8 列；HTS 设当前列；TBC 0=清当前、3=全清。
* **REP**：把上一次打印的字符重复 n 次（默认 1）。
* **字符集**：G0/G1 为 DEC 图形时，0x60–0x7e 映射为 vt100 制表符：
  `` ` ``→◆、`a`→▒、`b`→␉、`c`→␌、`d`→␍、`e`→␊、`f`→°、`g`→±、`h`→␤、
  `i`→␋、`j`→┘、`k`→┐、`l`→┌、`m`→└、`n`→┼、`o`→⎺、`p`→⎻、`q`→─、
  `r`→⎼、`s`→⎽、`t`→├、`u`→┤、`v`→┴、`w`→┬、`x`→│、`y`→≤、`z`→≥、
  `{`→π、`|`→≠、`}`→£、`~`→·。
* **SGR**：保留现有 16/256/truecolor；补 22/23/24/25/27/28/29（关闭对应属性）、
  39/49（默认前景/背景）；未知/不支持（如 4:3）忽略。

## 6. 光标 / 折行 / 宽字符

* 打印字符：若 `wrap_pending` → 先 CR+LF（区域内滚动），再清标志；若
  `insert_mode` → 先 ICH 1。
* 宽字符（宽度 2）：若当前行剩余空间不足 2 格 → 先折行（若 `cx==cols-1` 且
  `autowrap`）或把整字放到下一行；放 `(cx,cx+1)`，`wide=1/2`，`cx+=2`；
  若 `cx>=cols` → `cx=cols-1`、`wrap_pending=true`。
* 单宽字符写在最后一列 → `cx=cols-1`、`wrap_pending=true`（`autowrap` 关时不
  折行，下一次打印覆盖最后一列）。
* CR/LF/光标移动/擦除/清屏都清 `wrap_pending`。
* 零宽组合字符丢弃（单元格只存一个 u32）。
* UTF-8 半个码点跨 `emu_feed` 调用保留（现有 `pend` 逻辑）；非法序列按 U+FFFD。

## 7. 模式

* 标准模式：`4` IRM 插入、`20` LNM 忽略、`12` 本地回显忽略。
* 私有 `?`：`1` DECCKM 只跟踪、`3` DECCOLM 忽略、`6` DECOM 原点、`7` DECAWM
  自动换行、`12` 光标闪烁忽略、`25` 光标可见、`47`/`1047`/`1049` 备用屏、
  `1000/1002/1006` 鼠标跟踪标志、`2004` 括号粘贴标志、`2026` 同步输出忽略。
* 未知模式静默忽略（绝不猜语义）。
* 备用屏：
  * `?1049h`：保存光标+属性+字符集+原点模式；分配/清空 alt；`cells=alt`；
    光标 `(0,0)`；`?1049l`：`cells=main`；恢复光标+属性+模式。
  * `?47h/l`：只切缓冲，不清屏、不保存/恢复光标；`?1047h/l`：切换并在进时清
    alt（47 的兼容变体）。
  * 主/备各自保留自己的内容，切换不拷贝。
* 响应通道：
  * `CSI 6n` → `ESC[{cy+1};{cx+1}R`（1 基，夹取）。
  * `CSI 5n` → `ESC[0n`。
  * `CSI c` → `ESC[?1;2c`（VT100 + AVO）。
  * `CSI > c` → `ESC[>0;10;1c`（xterm 次要 DA，可选）。
  * 追加进 `g.resp`（上限 256 字节）；新 API `emu_take_resp(g,&dst)` 取走并清空。
  * web 层不消费也没关系；pane 层每拍取走写回 master。

## 8. 与现有调用方/差分输出的兼容

* `emu_row_text`/`emu_text` 只输出 `ch != 0` 的可见文本，宽字续格跳过（现有
  逻辑保留）；`emu_row_json`/`emu_json_frame` 的 JSON 字段不变。
* `prev`/`prev_st` 差分：每次 `emu_feed` 后仍按「行文本变化」标记；
  `emu_frame_changed` 的语义不变。
* `emu_snapshot`/`emu_invalidate` 不变；`emu_resize` 后 `prev` 失效。
* `webpump`/`webhttp`/`st_web`/`tuis_marquee_row`/`st_mp4` 的调用点不改；
  但 `EmuGrid` 里 `cells` 变成指针后，**不要再按值声明大结构体**（栈上会小很多，
  这是收益）；`web_table_heap_new` 那种 `@size_of` 分配照抄。
* `src/selftest/st_web.uya` 里所有 `emu_init` 仍是 `(g, cols, rows)`，返回值
  false 的处理不变。

## 9. 测试向量（离线，不需要 PTY）

每个用例：`cols×rows`、喂入字节、断言（网格行文本 / 光标 / resp / 特殊格）。
`·` 表示空格。

**E1（基础）**

> E1 实现时按真 VT 语义校正了 #5/#7/#8/#12 的算术：原稿把裸 `\n` 当成 CR+LF、
> 把「打印前」的光标位置写成「打印后」。E2 又校正了 #20（2L 插两行 ⇒ 落到 r2）。
> 以本表 + `src/selftest/emu_vt.uya` 为准（表里 `·` 是行内空格，
> `emu_row_text` 会去掉行尾空白）。

| # | 尺寸 | 喂入 | 断言 |
|---|---|---|---|
| 1 | 5×3 | `abc` | r0=`abc··`，光标 (0,3) |
| 2 | 5×3 | `abcde` | 光标 (0,4)，wrap_pending |
| 3 | 5×3 | `abcdef` | r0=`abcde`，r1=`f····`，光标 (1,1) |
| 4 | 5×3 | `abc\r\ndef` | r0=`abc··`，r1=`def··` |
| 5 | 5×2 | `a\nb\nc` | 裸 LF 不回车：r0=`·b`、r1=`··c`（`emu_row_text` 去行尾空白） |
| 6 | 5×2 | `1\r\n2\r\n3` | r0=`2`、r1=`3` |
| 7 | 5×3 | `\e[2;3HX` | r1=`··X`，光标 (1,3)（打印后） |
| 8 | 5×3 | `\e[H\e[9A\e[9DX` | 夹取，r0=`X`，光标 (0,1) |
| 9 | 5×3 | `\e[2J` | 全空，光标 (0,0)（清屏是否归零按现有实现：`emu_clear` 归零） |
| 10 | 5×3 | `abc\e[1K` | r0 空（1K=光标及左侧擦除到光标含），光标 (0,3) |
| 11 | 5×3 | `abc\e[2K` | r0 全空 |
| 12 | 5×3 | `abcd\e[1;3H\e[2X` | 光标到第 3 列再擦 2 格：r0=`ab`，光标 (0,2) |
| 13 | 8×2 | `a\tb` | b 在最后一列（0 基 7）：r0=`a······b`，光标 (0,7)、wrap_pending；再写 `c` 折到 r1 |
| 14 | 5×3 | `\e[1;3r\e[3;1H\n\n` | 滚屏区 1–3，行为符合 |
| 15 | 5×3 | `\e[2S` | 上滚 2 行 |
| 16 | 5×3 | `\e[2T` | 下滚 2 行 |
| 17 | 5×3 | `\e[3b` 前置 `a` | r0=`aaaa` |

**E2（全屏）**

| # | 尺寸 | 喂入 | 断言 |
|---|---|---|---|
| 18 | 5×3 | `main\e[?1049h\e[Halt\e[?1049l` | r0=`main·`（主屏恢复） |
| 19 | 5×3 | `\e[?6h\e[2;3r\e[HX` | 原点模式，X 在 (top=1,0) |
| 20 | 5×3 | `abc\e[1;1H\e[2L` | 插 2 行：r0/r1 空，r2=`abc`；光标列回 0（E2 按真 VT 校正：表格原写 r1 是 1L 的结果，另测 1L） |
| 21 | 5×3 | `abc\e[1;1H\e[1M` | r0=`·····`（整行删掉） |
| 22 | 5×2 | `abcde\e[1;1H\e[2P` | r0=`cde··` |
| 23 | 5×2 | `abc\e[1;3H\e[2@` | r0=`ab··c` |
| 24 | 5×3 | `\e(0lqk\e(B` | r0=`┌─┐··` |
| 25 | 5×2 | `\e[?7labcdef` | 不折行，r0=`abcd`+最后一列 `f` |
| 26 | 4×2 | `中`（宽字在最后两格） | (0,0) wide=1、(0,1) wide=2、光标 (0,2) |
| 27 | 4×2 | `abc中` | 中折到 r1 |
| 28 | 5×3 | `\e[6n` | resp=`\e[1;1R` |
| 29 | 5×3 | `\e[c` | resp=`\e[?1;2c` |
| 30 | 5×3 | `\e[31mX\e[0m` | X 的 fg=red |
| 31 | 5×3 | 逐字节拆 `\e[2;3HX` | 同 #7（跨 feed） |
| 32 | 5×3 | `\e[?1049h` 后再 resize 5→3 | alt 内容夹取，不崩 |

**回归**：`make web-selftest`、`make tui-selftest` 现有轮全绿；`st_web` 的
100×30 帧 JSON 与改动前一致（除新增能力不该触发的路径）。

## 10. 验收

* ✅ `make build`、`make lint-size`、`make web-selftest`、`make tui-selftest`、
  `make panel-selftest`。
* ✅ 向量并入 `make tui-selftest`（`selftest[emu-vt]`，不单独加
  `make emu-selftest`）：`src/selftest/emu_vt.uya` 注册在 `tui_selftest_all`，
  PTY 不可用不影响它。
* ✅ `--tui-demo` 与 `/tmp/demo-before.txt` 逐字节相同（emu 不参与 TUI 渲染，
  但防误伤）：实际 65021 B / stderr 0。
* ✅ 文件/函数/行宽硬指标不破；新增文件≤2000 行（`emu.uya` / `emu_op.uya` /
  `emu_vt.uya` 均在限内）。

## 11. uya 踩坑提醒

* `const` 临时变量赋值、赋值目标上的 if 表达式会生成只读临时（现有注释
  `emu_move_to` 处）；大段赋值先算后赋。
* `malloc` 可能失败：`emu_init` 返回 false，调用方已有兜底；`alt_cells` 分配
  失败就忽略切换（print 一次不崩）。
* 大结构体不要按值传；`&EmuGrid` 传参。
* 宽字/折行边界先写用例再写实现；`cols=1` 的宽字直接丢弃（没有两格可放）。
* 行宽 80 码点：长表格/长注释换行，别超。
