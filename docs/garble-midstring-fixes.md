# 字符串中间 `` 的六条修复（P197 收口）

> 本文是 P197 那一族的**落地清单**：每条给「症状形状 / `file:line` / 根因 /
> 判据轮名 / commit / 验收命令」。所有 `file:line` 与符号名都在父分支 tip
> （`3e8fad7`）那棵树上 grep 验过（取数命令见 §6）；路径一律省 `src/` 前缀。
>
> 相关文档：`docs/garble-midstring-scan.md`（现网取证）、
> `docs/garble-midstring-codeaudit.md`（HEAD 只读复核）、
> `docs/print-slice-garble-audit.md`（上一轮裁定，两处已过时 —— 见 §3）、
> `DESIGN.md` 踩坑 187。

## 1. 一句话裁定

**不是 UTF-8 编解码的问题。** 全仓只有 5 个 U+FFFD 生成点，每一个都是
**替身**（只在已经拿到非法字节 / 非法码点时才写），没有一处能把合法字节
解坏：`foundation/jsonx.uya:446`（`append_utf8`，钳位在 `:449-450`）、
`foundation/jsonx.uya:132`（`jw_write_replacement`，字节在 `:134-136`）、
`session/session.uya:638`（`jw_str_into`，替身在 `:649-660`）、
`term/tui/entry.uya:527`（`tui_clean_ex_into`，游程折一个在 `:606`）、
`term/emu.uya:1020`（`emu_json_str`，逐字节在 `:1047-1049`）。

⇒ 屏幕上 / 历史里那个夹在**中间**的 ``，形状由**切点**决定：有人在字节
中间下了一刀（交付切点、按字节的命令、跨帧的 delta），或者把二进制当
文本读。本仓既不是解码器故障，也不该被当成元凶 —— 但它是**放大器**，
放大器这一半本轮关掉了（§2 的 `e0cf43f`）。

## 2. 落地清单

验收命令列的 `C*` 对应 §2.2；判红绿只认 `./build/uya-agent --selftest` 的
rc 与它打印的轮名（`make X-selftest` 的 rc=2 是 make 自己的码）。

### 2.1 六条修复

一行一条，字段顺序固定：`症状形状 | file:line | 根因 | 判据轮名 |
commit | 验收`。file:line 列只写文件名与行号（省 `src/` 与目录前缀），
全路径见 §2.3 与 §6 的取数命令。

- 中间 1 汉字变 3 替身 | prompt.uya:142 | SEC_BASH 未禁字节切 | prompt-budget | 48578eb | C1
- 整块替身铺满历史（B 类主体） | tools/fsx.uya:720 | read 无二进制闸门 | read-bin | 1470fc2 | C2
- /watch 浮层正文中间 1 个 | tui/watch.uya:76 | 兜底切点无码点回退 | tui-ov-utf8 | e0cf43f | C3
- 接缝处 2–3 个替身 | tui/entry.uya:1378 | sink 逐块清洗不跨块 | tui-bad-bytes | e0cf43f | C3
- 结果中间半个字 | bufx.uya:586 | 增量交付切点按字节 | redact-jobs | 58d732b | C4
- 同上（子代理交付缝） | deleg.uya:1225 | 同一条缝 | redact-deleg | 58d732b | C4
- 无（纯诊断计数） | llm.uya:351/366 | 缺自证计数 | resp-split-resp | 319429a | C5
- 无（纯诊断计数） | session.uya:649 | 替身不落数 | json-escape | 319429a | C5
- 中间少一个字且无标记 | bufx.uya:618 | 先销账后写替身 | redact-jobs | 3e8fad7 | C4
- 终态尾巴半个字进通知 | jobs.uya:734 | 快照无下一批可补 | redact-deleg | 3e8fad7 | C4
- 同上（终答读回封口） | deleg_persist.uya:326 | 同上 | redact-deleg | 3e8fad7 | C4

### 2.2 验收命令

* **C1**：`UYA_SELFTEST_PROMBUDGET_ONLY=1 ./build/uya-agent --selftest`
  （钉子：`selftest/st_prompt_budget.uya:62` 的 `PBM_PIN_BYTECUT`）
* **C2**：`UYA_SELFTEST_READBIN_ONLY=1 ./build/uya-agent --selftest`
  （轮入口：`selftest/st_read_bin.uya:153`，两条腿 `:34` / `:99`）
* **C3**：`UYA_SELFTEST_TUI_ONLY=1 ./build/uya-agent --selftest`
  （`tui-ov-utf8` 见 `selftest/tuis_ov_utf8.uya:108` 的
  `tuis_ou_watch_case`；`tui-bad-bytes` 见
  `selftest/tuis_bad_bytes.uya:698` 的腿 ⑮）
* **C4**：两条都要跑 ——
  `UYA_SELFTEST_REDACTJOBS_ONLY=1 ./build/uya-agent --selftest`、
  `UYA_SELFTEST_RDELEG_ONLY=1 ./build/uya-agent --selftest`
  （58d732b 的腿：`st_redact_jobs.uya:541/632`、
  `st_redact_deleg.uya:647/723`；3e8fad7 的腿：
  `st_redact_jobs.uya:730/799`、`st_redact_deleg.uya:814/952`）
* **C5**：`./build/uya-agent --selftest`（全量）。`resp-split-resp` /
  `resp-split-chat` 在 `selftest/selftest.uya:950/951`，`json-escape` 在
  `:920`，三者**没有**单轮 env 闸门，只能走全量。

### 2.3 每条在说什么

* **`48578eb`（SEC_BASH）**：C 类占记录 68.8%（`garble-midstring-scan.md`
  §2 的结论表），源头是模型自己敲 `cut -c`。改的是提示词，不是写侧；
  代价是每轮请求前缀变了一句话，所以钉了一条逐字断言防它被顺手删掉。
* **`1470fc2`（read 的二进制闸门）**：判据与 `clipkind_of` 同口径
  （含 NUL / 控制字节 > 1% / 非法 UTF-8），但**没有**跨模块复用 ——
  `Makefile` 的 SRC 把 `tools/` 排在 `media/` 之前，跨域引用要动依赖顺序
  （`tools/fsx.uya:708-709` 的注释写着这件事）。回执是「短说明 + 大小 +
  前 64 字节 hex 预览」（`FS_BIN_PREVIEW` 在 `tools/fsx.uya:714`）。
* **`e0cf43f`（两件事）**：① `/watch` 重推浮层的兜底切点补上
  `tty_is_cont` 回退（与 reader 型 `term/tui/overlay.uya:663` 同一条口径，
  那一处 `4362d23` 就修了，这一处漏到 P197）；② sink 侧新增跨块暂存
  `g_tui_blk`（`term/tui/entry.uya:1240-1242`），把上一块扣下的前导字节
  与本块**连着**再清洗（`:1395`），尾巴留给下一块。
* **`58d732b`（交付缝）**：切点退到最后一个**完整码点**
  （`bufx_utf8_cut_tail`），欠下的半个字记进 `tail_lost`
  （`tools/jobs.uya:96`、`agent/deleg.uya:121`），下一批补齐再交付。
  「补不齐的成串坏字节照原样交」——扣住它等于把游标卡死
  （`foundation/bufx.uya:583-584`）。
* **`319429a`（归因计数）**：跨帧切点两种命中 `split_cont` / `split_lead`
  记在 `ChatOut`（`net/llm.uya:158-160`），细节只存前 8 条
  （`LLM_SPLIT_HITS`，`net/llm.uya:121`），收尾一行进会话日志的
  `diag/dump`（`agent/ag_request_stream.uya:899` 的 `agent_note_split`，
  调用点 `:1009`，落点 `:935`）。**纯诊断，零行为改动**。
* **`3e8fad7`（销账时机 + 终态尾巴）**：替身真的写进 `out` 之后才清账
  （`bufx_utf8_pay_repl`，`foundation/bufx.uya:618`）—— 旧写法先清账，
  OOM 那一刀把 `` 抹掉，用户看到的是「少一个字、还没有标记」。终态
  快照走 `bufx_utf8_fold_tail`（`:636`）：退到完整码点，被退掉的 1–3
  字节就地折成恰好一个 ``；折不动就 fail closed（正文换 `JOB_HOLD`）。

## 3. 与旧文档的出入

* `print-slice-garble-audit.md` §4 说「可疑 3 处……均已按同口径修」——
  在 HEAD `70fe38e` 上**不成立**：`term/tui/watch.uya` 那一支当时还是
  `if cut == 0 { cut = TUI_OV_BODY_MAX; }`（无回退），补齐在 `e0cf43f`。
  该文档已就地加了「更正（P197）」。
* 同文 §6 的 A 行写「非本仓写侧」——**偏保守**。上游先坏，但本仓的
  `tui_sink_bytes` 每块独立清洗，把一个被拆开的汉字在两块的接缝处各折
  一个替身 ⇒ 上游坏 1 个、屏幕上 2–3 个。准确说法：本仓不是制造者，
  但是放大器；`e0cf43f` 关掉放大，`319429a` 留下自证的计数。
* 取证数字（`garble-midstring-scan.md`，14 天窗口快照）：「中间」游程里
  **B 类（二进制 / 裸字节当文本）占 34014/34572 = 98.4%**（§0 与 §5）；
  按记录数 **C 类（按字节切文本）占 68.8%**（595 条，§2 结论表）、
  **A 类只占 1.8%**（16 条）。⇒ 先修 B（`1470fc2`）与 C（`48578eb`）
  是对的；A 类是上游，本仓只能归因（`319429a`）。

## 4. 已知边界外（本轮不做，逐项说明）

- **`fsx` 判定的明确边界**：`tools/fsx.uya:720` 的 `fs_window_binary`
  （阈值 `FS_BIN_CTRL_PCT` 在 `:713`）只认「当文本读一定坏」的形态 ——
  窗口内**无 NUL、无非法 UTF-8、控制字节 ≤1%** 的纯 ASCII 伪装
  （minified JS、超长单行日志）仍按文本返回；源码注释 `:717-719`
  明写「本轮不追」，理由是误伤正常源码比漏判更糟。
- **`session/session.uya` 行数**：实测 **1998 行 / 顶 2000**
  （`wc -l`），只剩 2 行余量 —— **后续任何新诊断腿必须另置文件**，
  不要再往这个文件加行。
- **`read-bin` 轮不在快集**：`Makefile:590` 的 `FAST_ROUNDS` 没有
  `READBIN`（该轮要读写真实文件）；全量 `--selftest` 覆盖它
  （`selftest/selftest.uya:321/836`），只跑 `make selftest-fast`
  等于没跑这条。
- **resume 装载处的 `tail_lost` 初值**：`agent/deleg_persist.uya:397`
  的 `deleg_answer_from_log`（回退装载在 `:439-446`）只过
  `redact_buf`，**不过** `bufx_utf8_cut_tail` ⇒ `tail_lost` 保持槽位
  初值 `false`（`agent/deleg.uya:180`）。跨进程恢复的兜底终答因此
  不带封口；补它属 `src/` 改动，本轮只写文档。
- **OOM 时被退掉的字节**：`foundation/bufx.uya:636-643` 的
  `bufx_utf8_fold_tail` 在 `put_repl` 失败时缓冲**已经**退到码点边界，
  被退掉的 1–3 字节不做回滚；契约是「返回 false ⇒ 调用方整段丢弃」
  （`tools/jobs.uya:734-737`）。没有 `tail_lost_bytes` 这类字节数记账
  （全仓无此符号），要精确记账得另立设计。
- **`sess_diag_repl` 无条数上限**：`session/session.uya:216`（调用点
  `:650`），开了 `UYA_SESS_DIAG` 时**每次替身一行**，长会话能把诊断
  输出撑大。限条数要与 `llm` 侧「细节只存前 8 条」的口径一起设计
  （`net/llm.uya:121`），本轮没动。
- **编码器的逐字节替身**：`jsonx.uya:134-136`、
  `session/session.uya:652-658`、`emu.uya:1047-1049` 仍逐字节；
  屏幕侧的游程折一早已做（`tui/entry.uya:606`）。改口径要同步
  `selftest/st_view_watch.uya:153-211` 的既有期望，另轮拍板。

## 5. A 类遗留（归因已就位，修复不在本仓）

`garble-midstring-codeaudit.md` §1 的裁定：A 类的字节在进入本仓之前就已坏
（provider 在 `finish_reason` 落在多字节中间时截断、网关按字节分帧）。
本轮做的是**把归因钉成计数**，不是修上游：

* 现网若发生，`resp-split-resp` / `resp-split-chat` 会先看到
  `split_cont` / `split_lead` 与细节命中（`net/llm.uya:351/366`），
  会话日志的 `diag/dump` 里有 `stream/split` 那一行；
* 本仓的 SSE 侧**按 `\n` 切记录**（`net/sse.uya:51` 的 `sse_next`，
  找行尾在 `:62`），payload 内部不再下刀；`llm_split_note` /
  `llm_split_scan`（`net/llm.uya:351/366`）只在**帧之间**看字节 ⇒
  本仓不是上游替身的制造者；
* A 类只占记录 1.8%（16 条，`garble-midstring-scan.md` §2），
  修复要落在提供方 / 网关，本仓这边保持「有计数、能排除嫌疑」即可。

## 6. 本文的取数方式（可复核）

```sh
# 5 个替身生成点
grep -n "fn append_utf8\|fn jw_write_replacement" src/foundation/jsonx.uya
grep -n "fn jw_str_into\|fn sess_diag_repl" src/session/session.uya
grep -n "fn tui_clean_ex_into\|fn tui_sink_bytes" src/term/tui/entry.uya
grep -n "fn emu_json_str" src/term/emu.uya
# 交付缝与销账
grep -n "bufx_utf8_cut_tail\|bufx_utf8_pay_repl" src/tools/jobs.uya \
    src/agent/deleg.uya src/agent/deleg_persist.uya
grep -n "fn bufx_utf8_" src/foundation/bufx.uya
# 切点回退（reader 与 /watch）
grep -n "tty_is_cont" src/term/tui/overlay.uya src/term/tui/watch.uya
# 轮名与快集
grep -n "FAST_ROUNDS" Makefile
grep -n '"read-bin"\|"resp-split-\|"prompt-budget"\|"json-escape"' \
    src/selftest/selftest.uya
# 行数硬顶
wc -l src/session/session.uya
```
