# 字符串中间 `` —— HEAD 只读复核（P196 之后）

> 任务：列出当前 HEAD（`70fe38e`）上**还能**让 `` 出现在字符串**中间**的全部
> 现役路径，并逐条判定是不是 UTF-8 层面的问题。只读：不改 `src/`、不跑
> `make build|check|selftest`（本 worktree 没有 `build/`，共用产物不碰）。
> 前一轮的裁定见 [print-slice-garble-audit.md](print-slice-garble-audit.md)；
> 本文只写「HEAD 现状」与该文档**不一致**的地方。

## 0. 裁定

**是 UTF-8 边界问题，但不是「我们的编码器造出非法字节」。**
全仓 5 个 `` 生成点（§1）全是**替身**：字节已经坏了才折成 。
真正把它送到「字符串中间」的是**逐块交付**——同一条合法字节流被我们在
码点中间切成两块（§2 三条活口 + §3 的逐 delta 清洗），每一块的半截尾巴各
折一个 ，而两块又拼进**同一个**字符串（工具结果 / 同一条助手条目）。
所以「中间」的形状来自**切点**，不是来自解码器，也不是字符集选错。

## 1. U+FFFD 的全部生成点（产品码）

| # | file:line | 机制 | 触发者 | 形状 |
|---|-----------|------|--------|------|
| 1 | `foundation/jsonx.uya:423-427`（`append_utf8`，调用点 `:539`） | `cp < 0 / > U+10FFFF / 代理项` → 写 `EF BF BD` | provider 把一个码点的 `\uD8xx\uDxxx` 拆成**两帧** delta | 同一字 2 个 ，落在正文中间 |
| 2 | `foundation/jsonx.uya:110-114`（`jw_write_replacement` ← `jw_str:166`） | 请求体编码器，**逐字节**替身 | 任何非法字节进请求体 | 1 汉字 → 3 个 |
| 3 | `session/session.uya:584,593-603`（`jw_str_into`） | 会话日志编码器，同上口径 | 工具结果里的非法字节 | 同上，且**永久进历史** |
| 4 | `term/tui/entry.uya:456-457,606`（`g_tui_repl` ← `tui_clean_ex_into`） | 屏幕清洗：一个**游程**折一个 ，预算 `TUI_BAD_MAX = 8` + 一句计数 | 条目接口 / fd 2 收到坏字节 | 偶发一个；整块折成一句 |
| 5 | `term/emu.uya:1042-1053`（`emu_json_str`） | 子代理画面 JSON，逐字节替身 | pane 里的外来字节 | 整块 |

`agent/ag_tabs.uya:231-236` 是**反向**的（把解出来的  折成空格），不是生成点。
`web/dshget.uya:217` 的 `` 只出现在注释里。

**判定**：5 处生成点行为都正确，且都不是「自己造非法字节」。要消的是
**喂给它们的半截序列**，不是替身本身。

## 2. 现役字节切点（无 UTF-8 边界回退）

### 2.1 三条活口（能解释「中间」）

1. **`term/tui/watch.uya:69-71` —— /watch 浮层兜底按字节切，且切点后还有拼接。**
   `cut == 0` 时 `cut = TUI_OV_BODY_MAX`（`131072 % 3 == 2`），`:72` 截断，
   `:73` 紧接 `buf_append_cstr("…（更早的内容已省略）\n")` ⇒ 半截汉字的
   尾巴**夹在正文中间**，而不是在末尾。
   同形状的 `overlay.uya:658-665` 在 `4362d23` 里补了 `tty_is_cont` 回退，
   **watch.uya 这一条漏了**（`git log -S tty_is_cont -- src/term/tui/watch.uya`
   为空）。旧文档 §4 把这两处一起记成「均已按同口径修」——**HEAD 上不成立**。
   可达路径：`agent/ag_worktree.uya:1777` → `tui_overlay_watch_update`。
   是 UTF-8 问题：是（纯边界）。

2. **`tools/jobs.uya:653-672`（`job_emit_redacted`）—— §9.6 仍会。**
   `take = end - j.read_off` 原样拷 `buf[read_off..end)`，切点**无**回退；
   `:757` 交付后 `:763-772` 又紧跟 `"\n[output truncated]"` /
   `"\n[status: …]"` ⇒ 缝上的那半个字落在**结果中间**。
   `Job` 没有「半字符待补」字段（`:80-96` 结构体逐条核对）。
   对照：**丢前缀那一侧已修**（`:227-235` 回退到字符起点 + 推到行首），
   漏的是**交付那一侧**。deleg 同族。是 UTF-8 问题：是。

3. **`agent/deleg.uya:1208-1211`（`deleg_take_output`）与 `:1737-1740`
   （`deleg_tool_output`）—— 与 2 逐字同形状。**
   `:1740-1743` 之后同样紧跟 `"\n[status: …]"`。丢前缀侧已修（`:1250-1254`）。
   是 UTF-8 问题：是。

### 2.2 已确认在 HEAD 上正确（不再列进候选）

`shxwait.uya:85-88,105-133`（`shx_utf8_trim_tail`，收尾处调一次）、
`search.uya:131-134`、`jobs.uya:227-235`、`deleg.uya:1250-1254`、
`queue.uya:286,311`、`ask.uya:981`、`overlay.uya:663`、
`ag_bg_notes.uya:243-249` 与 `bgn_tail_into:329-332`、
`dshget.uya:228-241,246-259`、`view.uya:1100,1170`、
`entry.uya:279,379,405,1105`、`ag_config.uya:1257-1263`（`hist_fit_text`）、
`tty.uya:1105-1130`（行编辑器逐字节闸门）、`status.uya:671`、
`keys.uya:939`。

### 2.3 非文本侧 / 口径不符（不产 ，记录不追）

* `term/pane.uya:186-194`：`PANE_OUT_MAX` 按字节丢前缀 —— PTY **原始队列**，
  不画我们的屏幕；坏的是子进程看到的粘贴文本首字节。
* `tools/search.uya:521` 第三参是**码点**数，`file:25` 注释写「2000 字节」；
  `agent/instr.uya:261-263` 把 `max_bytes` 直接当码点传。
  两处只让字节预算与文档不符（AGENTS.md 注入段可能超预算），**不产非法 UTF-8**。

## 3. 拼接接缝（多段 → 同一字符串）

* **`term/tui/entry.uya:1270-1290`（`tui_sink_bytes`）逐块清洗**：
  `llm.uya:330/609` 每个 delta 一块 `tty_stream_write(1, …)`，本层对
  **每一块独立**跑 `tui_clean_into`。一个汉字被拆成 `E4` / `BD A0` 两帧时，
  第一块尾折 1 个 、第二块头再折 1 个，而两块都进**同一条**助手条目
  （`tui_sink_assist:1056-1078`）⇒ 屏幕上正文**中间** 2-3 个 ，
  前后邻居字完好（旧文档 §6-A 那句「同一 message 内一坏一好」正是它）。
  合法序列跨块同样被拆：`bufx_utf8_seq_len` 只看当前块。
  是 UTF-8 问题：是（边界 + 分块），且**这一条我们能修**（不是 provider 的锅）。
* `tui_put_clipped` / `tui_put_clipped_tail`（`style.uya:776-805`）与跑马灯
  （`tui_mq_draw:650-695`）走 `tty_clip_bytes` / `tty_clip_tail_bytes`
  （`tty.uya:988-1024`），逐码点 ⇒ **安全**。
* 脚注 / 通知：`bgn_tail_into`、`view.uya:1100,1170` 都有回退 ⇒ 安全。
* `ag_request_stream.uya:1507-1516`（fold 协议把多条工具结果拼成一条 user
  消息）本身不切字节，但它会把 §2.1-2/-3 的缝**搬到中间**去显示。

## 4. `prompt.uya` 的 bash 节写了什么（§9.1 现状）

`agent/prompt.uya:141`（注入点 `:602`）整条只有一句：

> `SEC_BASH = "Check the [exit code: N] marker on every bash result;
> investigate failures before moving on."`

**没有**任何 `cut -c` / `head -c` / 按字节切的提示（全 `src/` grep `cut -`
只命中变量名 `cut`）。`:938` 的 `UYA_LANG_NOTES` 确实有「roll the cut back
to a UTF-8 character boundary」那一句，但那是给**写 .uya 代码**的速查表，
不是 bash 工具的引导 ⇒ 旧文档 §9.1 **仍未做**。

## 5. `tools/fsx.uya` read 的二进制闸门（§9.2 现状）

* 现状：`fs_read_window`（`:646-…`）与 read 工具主体（`:540-630`）**没有任何**
  二进制/非法 UTF-8 判定（`grep -c 'clipkind|bufx_utf8_valid|binary'` = 0）
  ⇒ B 类噪声（JPEG 当文本进历史，单会话 124–327 KB）照旧。
* 现成判据：`media/clipkind.uya:59`
  `export fn clipkind_of(p: &const byte, n: usize) u8`
  （`imgx_sniff` 魔数 → `clipkind_text_ok:34`：无 NUL + 控制字节 <1% +
  `bufx_utf8_valid`），返回 `CLIPKIND_EMPTY/TEXT/IMAGE/BINARY`。
* **落地的真实约束**：`Makefile` 的 `SRC` 里 `src/tools/`（`:171`）排在
  `src/media/`（`:178`）**之前**，uya 是单遍合并命名空间 ⇒ 直接在 fsx 里调
  `clipkind_of` 要看编译器是否要求前向声明；最省事的替代是 fsx 自带
  「NUL + `bufx_utf8_valid`」两条判据（`foundation/bufx` 在最前，可直接用），
  或把 `media/clipkind.uya` 提到 `src/tools/` 之前。

## 6. 折叠器与 delta 拼接：有没有「UTF-8 连续性」diag（§9.3/§9.5）

**三处都没有** diag，只有替身。最小落点（只给位置，不写代码）：

1. `foundation/jsonx.uya:539`（`append_utf8` 的调用点）——「本码点被替身」命中计数。
2. `session/session.uya:593-603`（`jw_str_into` 的 `sl == 0` 分支）——日志侧替身计数；
   现成通道 `session.uya:153 sess_diag_write` 就在同一个文件里。
3. `net/llm.uya:320`（chat 的 `sv_unescape`）与 `:602`（responses 同）——
   记「本帧首字节是续字节」/「上一帧尾是截断引导」两种命中，
   这才是钉死 §1-1 / §3 到底是 provider 还是本仓的那一颗。
   `llm.uya` 侧没有 `out_err`/diag（grep 无命中），落点应放在 agent 收尾：
   `agent/ag_request_stream.uya` 里 `o`（ChatOut）交还处，或给 `ChatOut`
   加两个计数由 agent 打诊断。

## 7. 审计目标的现状（只读核对 Makefile）

* `codegen-audit`：`Makefile:441`，`CG_ROOT := $(CURDIR)/build/uyacache`
  （`:438`），根不存在 ⇒ `exit 1`（`:445-448`）——**真路径**（旧文档 §5 的
  空转已修）。`make -n codegen-audit` 显示它先 `build`；本 worktree 无
  `build/`，故只做 dry-run，没有实跑。
* `lint-size`：`Makefile:548` → `python3 scripts/lint_size.py --changed`
  （脚本在，14270 B）。本文行宽按同一口径自查。
* `./build/uya-agent --selftest --list`：**该开关不存在**
  （只有 `--selftest`，`agent.uya:945` → `selftest_main`，无 `--list` 参数），
  按边界要求不自己造二进制。

## 8. 候选修复清单（按「证据强度 × 改动风险」排序）

| # | 症状形状 | file:line | 根因 | UTF-8? | 修法 | 判据（修前必红） |
|---|---------|-----------|------|--------|------|------------------|
| 1 | 中间（浮层正文） | `term/tui/watch.uya:69-73` | 字节切 + 切点后拼接 | 是 | 照 `overlay.uya:663` 补 `tty_is_cont` 回退 | `tuis_ov_utf8.uya` 现只测 `tui_overlay_reader`（`:42`）；加一条 `tui_overlay_watch_update` 无换行 >128 K 的 case ⇒ 断言 `bufx_utf8_valid(g_tui_ov_body)` |
| 2 | 尾部→中间（工具结果） | `tools/jobs.uya:653-672` | 增量交付缝无回退 | 是 | 交付切点退到**最后一个完整字符**，余字节留给下一次（不动 `read_off` 语义），末尾真终态时再 flush | `st_bg_notify.uya` / `st_redact_jobs.uya` 加「一次 read 正好切在汉字中间 ⇒ 结果里无孤续字节、且末尾合法」 |
| 3 | 同上（子代理） | `agent/deleg.uya:1208-1211,1737-1740` | 同 2 | 是 | 同 2（两处共用一条腿） | `st_redact_deleg.uya` 同形状 case |
| 4 | 中间（屏幕正文） | `term/tui/entry.uya:1270-1290` | 逐块清洗不跨块 | 是 | 清洗前把上一块**未完成的尾巴**（<4 B）并进本块；条目侧列宽/折行记账跟着走 | `tuis_bad_bytes.uya` 加「同一个汉字拆两块喂 ⇒ 屏幕上 `` 恰好 0 个」 |
| 5 | 中间（模型可见） | `agent/prompt.uya:141` | 模型用 `cut -c`（字节） | 源头非 UTF-8 | SEC_BASH 补一句「别用 `cut -c`/`head -c` 截可能含中文的输出」 | `st_prompt_budget` 的逐字断言 + 旧文档 §6-C 的近一周 87% 计数回落 |
| 6 | 整块 | `tools/fsx.uya:540-630` | 非 UTF-8 源直进历史 | 否（源头是二进制） | read 结果先过 `clipkind_of`（或自带 NUL + `bufx_utf8_valid`，见 §5 分层约束） | `st_read_window.uya` 加「读 JPEG ⇒ 回二进制提示，不吐正文」 |
| 7 | 尾部残字（屏幕） | `jsonx.uya:166` / `session.uya:593-603` / `emu.uya:1042` | 逐字节替身 | 是（口径） | 尾部**残缺序列**折成一个 `…`，整块仍按 §1-4 计数 | `st_view_watch.uya:149-211` 现有期望是「逐字节各一个 」——改口径要同步这条轮 |
| 8 | 无（文档/行为不符） | `search.uya:521`、`instr.uya:261-263` | 码点当字节注释 | 否 | 改注释或改参，二选一 | 不需要红线（不产非法字节） |

## 9. 与旧文档的差异（要改的地方）

* 旧 §4「可疑 3 处……均已按同口径修」**不成立**：`watch.uya:69` 未修（本文 §2.1-1）。
* 旧 §9.5 把 A 类整体判成「非本仓写侧」**偏保守**：跨 delta 拆字在
  `tui_sink_bytes` 这一侧被放大成 2-3 个 （本文 §3 第一条），这一条**可修**。
* 其余（§9.1 / §9.2 / §9.3 / §9.6 / §9.7）在 HEAD 上的现状与旧文档一致。
