# 子代理标签页（pane）自动推进时闪一下

状态：设计与取证定稿；实现派工中。
现场：用户报「子代理自己的 TUI 标签页里滚屏会闪」，触发方式是**新内容自动推进**
（不是手滚），表现为整块 pane「抖一下 / 闪一下」。

## 1. 现象与范围

- 只发生在**子代理自己的 TUI 标签页**（`ATAB_K_AGENT`，子代理在 PTY 上跑的那套
  TUI，父层把它的 emu 网格整块 blit 上来）。
- 主代理标签页不闪（同一份帧写出代码，见 §2 的差别）。
- 不需要手动滚动：子代理流式输出把转录尾行往上顶（贴尾跟随）时就闪。

## 2. 机制（读代码定位）

### 2.1 子代理那套 TUI：一滚就整屏 CLEAR

`src/term/tui/frame.uya:324`：

```
const full: bool = viol != 0 || (all > 0 && changed * 10 > all * 6)
    || g_tui_prev_nrows > g_tui_nrows;
```

`full == true` 时先往 payload 头塞 `TUI_SEQ_CLEAR`（`frame.uya:338`）——
`ESC[2J ESC[H`（`src/term/tui/style.uya:122`），**整屏清空再从头画每一行**。

贴尾跟随时新来一行 → 转录区整体上移一行 → 可见行**每一行内容都变了** →
`changed ≈ all` → 远超声明的 60% 阈值 → **每来一行流式输出就整屏 CLEAR 一次**。
1592 列的终端上整屏重画是几百 KB。

### 2.2 父层 pane 只读到半帧就 blit

`src/term/pane.uya:35-36`：`PANE_READ_PUMP = 4`、`PANE_READ_CHUNK = 16384` ——
一次 `pane_read` 最多读 64 KiB；读满 4 轮就返回（`pane_read` 只按「短读」判空，
对端 write 被阻塞时也会出现短读）。`src/agent/ag_tabs.uya:1148 atabs_drain_pty`
之后父层就置 dirty → 下一帧 blit。

于是父层完全可能**在 `ESC[2J` 刚被吃掉、各行还没画回来时**采样网格：
一帧全白（或者上半新、下半旧的半帧）被 blit 上屏 → 用户看到「闪一下」。

### 2.3 为什么主代理标签页不闪

主代理的帧由父进程 `tui_flush` 直接写给用户终端，整帧在**一次 write** 里，
终端（deepin-terminal / QTermWidget）按最终状态渲染，中间的 `ESC[2J` 看不见。
只有 pane 这条路是「先落到 emu 网格、再由父层另一帧采样」，中间态才会被看见。

## 3. 方案

### A（主修）子代理侧：贴尾推进不许整屏 CLEAR

- **A1（保底）**：`full` 不再因「>60% 行变了」而为真，改为逐行差分写出
  （每行 `cursor_to + ESC[2K + 内容`）。任何时刻网格都不会整体变空，
  最坏只剩「上半新、下半旧」的轻微撕裂。
- **A2（首选，若测试允许）**：识别**追尾位移**——新帧 = 旧帧在转录区内向上移 k 行、
  底部补 k 行新内容，且转录区外的行（标签条 / 输入面板 / 状态区 / 脚注）逐字节不变。
  命中时用 `DECSTBM` 限定转录区 + `ESC[<k>S` 真滚，再只写底部 k 行新内容，
  最后 `ESC[r` 复位。帧从数百 KB 降到几 KB，一帧一次 read 就能读完，
  父层不可能采样到中间态；对 SSH / 慢终端也是实打实的带宽优化。
- 转录区上下界必须来自**本帧排版**的结果（标签条以下、输入面板之上），
  不许写常量；有浮层 / tasks 块 / 待发块 / 尺寸变化时一律退回普通差分（A1 路径）。

### B（父层兜底，只在 A 不足时做）

`pane_read` 把「预算打满、可能还有残留」告诉调用方；`atabs_drain_pty` 在这种情况下
不立刻置 dirty（或把 blit 推迟一拍），避免在 burst 中间采样。

## 4. 验收

1. `make build`、`make tui-selftest`、`make panel-selftest`、`make lint-size`、
   `make codegen-audit` 全绿。
2. **新回归判据**（字节级，无头可跑）：构造「贴尾推进一行」的前后两帧，抓
   `tui_flush` 写出的字节，断言：
   * 不含 `ESC[2J`（清屏）；
   * A2 命中时，字节量 ≤ 2 行宽度、且含转录区滚动序列；
   * 把字节喂回 emu 网格后，**最终网格内容与整屏重画逐字节一致**（防止滚错行）；
   * 帧快照（`tui_screen_text`）与改动前逐字节相同。
3. 红前凭据：新判据在未修版本上必须红（贴尾推进一次 → 抓到 `ESC[2J`）。

## 5. 风险 / 非目标

- 不改进程模型、不改标签条、不改 pane 的输入转发、不改 emu 的解析。
- DECSTBM + `ESC[S` 在窄高终端、CJK 宽字符、最后一列宽字、光标隐藏下都要成立；
  一旦转录区边界不可信就退回逐行差分（正确性优先于字节数）。
- `frame.uya` 现 737 行、`ag_tabs.uya` 1895 行，都还有余量，但要守住
  ≤2000 行 / 函数 ≤100 行 / 行宽 ≤80（`make lint-size`）。

## 6. 涉及文件（预期）

| 文件 | 改动 |
|------|------|
| `src/term/tui/frame.uya` | 帧写出法：去掉「多行变 ⇒ CLEAR」；追尾位移时滚动区 + 只写新行 |
| `src/selftest/tuis_*.uya` | 新的字节级判据（红前先红） |
| `src/agent/ag_tabs.uya` | 仅当 B 需要时才动 |

## 7. 落地记录（已实施）

只做了 A1 + A2，**没做 B**：A2 把贴尾推进的一帧压到「一行那么点」之后，一帧
连一次 16 KiB 的 `pane_read` 分片都填不满，父层的「半帧 blit」不再有机会发生
（B 留作后续，不是正确性所需）。

| 文件 | 实际改动 |
|------|----------|
| `src/term/tui/frame.uya` | 删掉 `changed * 10 > all * 6`（A1）；新增 `tui_row_bytes_eq_at` / `tui_shift_ok` / `tui_tail_shift` / `tui_emit_region_scroll`（A2）；`tui_invalidate` 连上一帧的转录区一起作废 |
| `src/term/tui/style.uya` | 转录区字段（本帧 / 上一帧各一组）+ `tui_region_set` / `tui_region_get`；`tui_frame_begin` 默认清成「不登记」 |
| `src/term/tui/screen.uya` | `tui_build_chat` 末尾按「平铺 + 贴尾 + 无浮层/任务块/待发块」登记转录区 |
| `src/selftest/tuis_pane_scroll.uya` | 新轮 `tui-pane-scroll`（字节级：无 `ESC[2J` / 字节量 / DECSTBM+SU / emu 网格 == 整屏重画 == 快照） |

判据落地成三条**逐字节**比较（`tui_tail_shift`）：① 两帧登记的转录区边界相同；
② 区内 `new[top+i] == prev[top+k+i]`（k ≤ 8）；③ 区外每一行逐字节不变。任何一条
不成立 ⇒ 退回逐行差分（手滚、浮层、任务块、待发块、尺寸变化全部走这条）。

200×40（转录区 = 第 0..37 行）实测 `tui_flush` 一帧的字节：

| 场景 | 改动前 | 改动后 | `ESC[2J` |
|------|--------|--------|----------|
| 基线帧（整屏重画） | 9004 | 8997 | 1 → 1（进屏本来就该清） |
| 贴尾推进 1 行 | 9001 | **247** | 1 → **0** |
| 贴尾推进 2 行 | 8995 | **467** | 1 → **0** |
| 手滚 3 行 | 8992 | 8243 | 1 → **0**（A1） |
| 输入框打字 | 8994 | 8487 | 1 → **0**（A1） |

按行宽线性外推：1592 列的终端上，「推进一行」由「40 行 × ~1620 B ≈ 65 KB」
降到「1 行 ≈ 1.6 KB」—— 40 倍，且**一帧一次 16 KiB 读得完**。

## 8. 合入与验收（68342da）

| 命令 | 结果 |
|------|------|
| `make build` | 通过（link-audit：真静态） |
| `selftest[tui-pane-scroll]` | ok（贴尾推进不清屏 + 滚屏区/上滚 + 网格与整屏重画逐字节一致） |
| `make tui-selftest` | `SELFTEST TUI PASS`（既有全部帧快照断言未改） |
| `make panel-selftest` | `SELFTEST PANEL PASS` |
| `make lint-size` | 通过（改动 5 个文件） |
| `make codegen-audit` | 通过 |

红前凭据（同一用例，临时恢复旧行为）：贴尾推进 1 行抓到 `ESC[2J` 1 处、
帧 9001 B，三条判据全红（字节量 / 清屏 / 没走滚屏区）；恢复后 247 B、0 处。

未覆盖（诚实记账）：

- 没有在真终端里人工看「子代理 pane 自动推进」的观感。字节级判据 + 把同一串字节
  喂回 `emu` 网格（**pane 用的就是这一份 emu**）已经证明不会有空网格被 blit；
  主标签页也走这条写出法，真终端是主流 VT（DECSTBM + SU 是标准序列），但没有在
  deepin-terminal / QTermWidget 上逐帧录屏核对。
- 父层兜底 B 没做（A2 之后一帧 < 1 个读分片，采样到中间态的机会已不存在）；
  若将来出现「子代理一帧本来就很大」的场景（例如一次贴超大图），再回头做 B。
