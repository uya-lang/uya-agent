# 「打印切片乱码」深度复查报告（W1–W6）

> 用户原话：「深度复查一下打印切片乱码的问题」。
> 设计与分工见 `docs/print-slice-garble-audit-design.md`；上一轮的取证见
> `docs/tui-notice-clip-utf8.md`。本文是这一轮的**裁定表**：每条候选都带
> `file:line`、裁定（已修 / 非问题+理由 / 待修）、修法与能区分修前/修后的判据。

## 0. 一句话结论

六路只读审计覆盖 `src/` 229 个文件 / 19.5 万行，把「字节 → 屏幕 / 模型正文 /
日志」这条收口上的缺陷按类全量裁定：**切片长度 10 处错写法、C 串契约 6 处产品
代码 + 18 处自测代码、字节切点 9 处 + 3 处可疑、格式化打印 1 处 + 1 条空转审计、
旧修复 1 条遗留未修**。其中产品代码的 20 余处逐条修掉（各带红线用例），
自测侧的 18 处按「假绿/脏输出」清单记录（其中 2 个文件 3 处已修）。

## 1. 方法与覆盖（可复核）

| 路 | 范围 | 覆盖计数 |
|----|------|----------|
| W1 切片长度 | 全 `src/` 的 `[a: b]` 切片 | 2,278 个括号候选 → 736 个真切片（670 起点 0 + 44 非零起点 + 22 数组字面量误判） |
| W2 C 串契约 | 全 `src/` 的 C 串口径函数与调用点 | 5,308 个函数 / 358 个 C 串参数位 / 28,877 个调用点（直接集 12,247） |
| W3 字节切点 | 全 `src/` 的上限与截断 | 1,272 命中 / 155 个上限常量 / 88 个文本截断点逐条读 |
| W4 格式化打印 | 打印口清单 + 调用点 | 46 个打印口 / 2,630 个调用点（`.ptr` 实参 1,773 处） |
| W5 真实证据 | 4,298 份会话日志 2.76 GB + 475 个 `/tmp` 日志 + 85 张截图 | 非法 UTF-8 命中 83（10-21 后 0）；字面 U+FFFD 54 万字符 / 29 万游程 |
| W6 旧修复复核 | `tui-notice-clip-utf8.md` 六处 + 一条遗留 | 六处全在；用例 5 条真红线 / 1 条覆盖缺口 |

审计纪律：只读、不跑 `git`、不并发跑共用 `build/`；每条候选给证据行，禁止
「看着对」。

## 2. W1 切片长度口径（踩坑 51/54/161）：10 处

uya 的 `p[a: b]` **第二个操作数是长度，不是终点**。`p[0: n]` 两种语义同形，
把非零起点的错掩盖了。44 条非零起点切片逐条判定：**10 处 BUG-END**（第二参
是终点），34 处 OK-LEN。

| 文件:行 | 写法 | 症状 | 状态 |
|---------|------|------|------|
| `pm/pm_ingest.uya:307/309/311/314/317` | `text[from: stop]` | `stop` 是行尾下标 ⇒ 窗口跨到下一行；信号词可能来自后一行而摘录取自本行；大输出时越界读 | 已修 `85816f1` |
| `media/imgx.uya:647` | `js[i: j + 1]` | 多附件时从第二项起每项读飘 `i` 字节，metadata 串项 | 已修 `85816f1` |
| `media/imgx.uya:742` | `obj[start: end]` | 同族笔误（同行第三参已是 `end - start`）；防御性修复 | 已修 `85816f1` |
| `net/proxyx.uya:182` | `v.ptr[i: al]` | `al` 是 `@` 下标 ⇒ 缺密码的 userinfo 被收下 + `pass_len` 下溢 | 已修 `450abac` |
| `selftest/st_sessions.uya:1689` | `data.ptr[from: e]` | 行边界失真（已修，`sess-selftest` 绿） | 已修 `450abac` |
| `selftest/st_title.uya:104` | 同上 | 同上 | 已修 `450abac` |

修复基线（三处历史坑现状）：`pm_seed.uya:485`、`term/watch.uya:501`
（`rendered.len - rel`）、`agent/ag_tui_replay.uya:210`（`r.data.ptr[start: len]`）
——均在 HEAD 上正确。

## 3. W2 C 串契约（踩坑 22 同族）：产品 6 处 / 自测 18 处

口径：`buf_new` 不清零、`buf_append*` 不补 NUL；把 `Buf.ptr` 传给 C 串口径
（`bufx_cstr_len` / `sys_open` / `execve`）会读进未初始化堆。正确范式
`agent/prompt.uya:266-278`（`buf_append_byte(b,0)` → 传 → 长度减回）。

**产品代码 6 处**（全部已修或已排修）：

| 文件:行 | 实参 | 症状 | 状态 |
|---------|------|------|------|
| `web/websrv.uya:802` | `buf_append_cstr(&cand, home.ptr)` | 会话日志路径拼进堆残留 | 已修（见 §8） |
| `web/whost.uya:2911` | `dwh_start(…, events.ptr, …)` | `--dsh-web` 的 events 路径未补 0 | 已修（见 §8） |
| `agent/agent.uya:603` | `dsh_cfg_load(cfg.dsh_home.ptr, …)` | `buf_from_cstr` 不补 0 ⇒ 读错 preset 目录 | 已修（见 §8） |
| `agent/ag_request_stream.uya:2542` | `dshs_find(&ss, cfg.resume_dsh.ptr)` | 同上（前缀 resume 时窗口被垃圾尾拉长） | 已修（见 §8） |
| `agent/ag_title_prompt.uya:1475` | `sess_has_events(rpath.ptr)` | 垃圾尾 ⇒ 误判「空会话」而新开会话 | 已修（见 §8） |
| `agent/ag_title_prompt.uya:1873` | `prompt_texts_init(cfg.dsh_root.ptr, …)` | 垃圾尾 ⇒ preset 树找不到、persona/plan 丢失 | 已修（见 §8） |

**自测代码 18 处**（低风险，记录在案）：`tuis_sessions_big:136/167`、
`st_web:869`、`st_goal_idle:113`、`st_goal_sess:241`、`selftest:465`、
`st_pm:208/235/245`、`tuis_exit_cmd:714`、`st_core:108`、`st_pm2:916`、
`st_view_watch:1985`、`st_vision:59`、`st_title:1314`、`st_tasks_ws:2497/2616`、
`st_tty_sse:780/838`。其中「断言时把 Buf.ptr 当字面量第三参」
（`st_pm2:916`、`st_tty_sse:780/838`）会让用例**永远为假/靠堆字节碰巧为 0**，
属假绿来源 —— 已单独修（见 §8）；其余是测试输出/夹具脏数据，不影响产品行为。

## 4. W3 字节切点（无 UTF-8 边界回退）：9 处 + 3 可疑

| 文件:行 | 上限 | 症状 | 状态 |
|---------|------|------|------|
| `tools/shxwait.uya:57` | `max_tool_out`(65536) | bash 输出尾字节切在汉字中间 → 模型收到非法 UTF-8 | 已修（G1） |
| `tools/search.uya:90` | `SEARCH_OUT_MAX`(8M) | 同上（32768 块） | 已修（G1） |
| `tools/jobs.uya:178` | `JOB_BUF_MAX`(1M) | 保留段首字节是孤立续字节 → 结果开头 `` | 已修（G1） |
| `agent/deleg.uya:1171` | `DELEG_BUF_MAX`(256K) | 子代理输出首字节半个字 → 屏幕 + 模型 | 已修（G2） |
| `term/tui/queue.uya:279/297` | `TUI_QUEUE_LINE_MAX`(512) | 排队块行尾 `` | 已修（G2） |
| `term/tui/ask.uya:974` | `TUI_IN_MAX_TEXT - 8` | 编辑框里半个汉字、且会被当答案提交 | 已修（G2） |
| `term/tty.uya:1071` | `TTY_LINE_MAX`(8192) | 逐字节插入 ⇒ 引导字节进、续字节被拒 | 已修（G2） |
| `web/dshget.uya:214` | `DSHGET_OUT_CAP`(65536) | dsh 失败时 npm stderr 半个字打到屏幕 | 已修（G3） |
| `pm/pm_ingest.uya:325` | `PM_ING_ERR_MAX`(200) | 错误摘要末尾半个字进项目记忆 → 下一轮 prompt | 已修（G2b） |

可疑 3 处（低频、无现场，同族收口）：`agent/ag_bg_notes.uya:172`
（label 无上限才触到）、`term/tui/overlay.uya:655` 与 `watch.uya:66`
（128 KiB 内一个 `\n` 都没有时按字节切）—— 均已按同口径修。
另有 62 处 OK-CHAR（按显示列裁剪 / 有边界回退）与 14 处 OK-INTERNAL
（协议头 / PTY 原始队列 / 死代码 `src/tools.uya`）。

> **更正（P197）**：上面那句「均已按同口径修」在 HEAD `70fe38e` 上**不成立**。
> 三处里 `/watch` 那条兜底切点当时仍是裸的 `if cut == 0 { cut =
> TUI_OV_BODY_MAX; }`（`git show 70fe38e:src/term/tui/watch.uya` 第 69–71
> 行，没有任何回退）；`4362d23` 只补了 reader 型的 `term/tui/overlay.uya`
> （该处现在在 `:663`）。真正补齐是 **P197 的 `e0cf43f`**：现在
> `src/term/tui/watch.uya:76` 走同一张 `tty_is_cont` 回退表（:69–79 那段
> 注释直接写明「当时只改了那一处，这条 /watch 重推的漏了」），判据轮
> `tui-ov-utf8` 也为此多开一条 `tuis_ou_watch_case`
> （`src/selftest/tuis_ov_utf8.uya:108`）。另两处复核过，确实已在：
> `src/agent/ag_bg_notes.uya:241-246`（label 截尾回退；上文的 `:172` 是
> 审计当时的行号）与 `overlay.uya:663`。

## 5. W4 格式化打印口：1 处 CSTR + 2 处重复 + 1 条空转审计

- `MISMATCH-LEN`（指针与长度不成对）：**0 处**。1,773 个 `.ptr` 实参逐条核对，
  带偏移的 9 处全部同步减了偏移（`llm.uya:330/609`、`httpc.uya:1979/2016`、
  `frame.uya:155`、`status.uya:956`、`tty.uya:1631`、`mcprun.uya:576`、
  `be_events.uya:306`、`ag_interactive_tasks.uya:1750`）。
- `&"字面量"[a:b]` 传给 `*const byte`：源码侧 **0 处**（100 处该形状里 4 处
  传给 `&const byte`，生成物证实编译器取 `.ptr`，合法）。
- **`make codegen-audit` 一直在空转**：grep 根写成 `build/uyacache/uya-agent`
  （不存在），错误被 `2>/dev/null || true` 吞掉 ⇒ 这条守踩坑 22 的审计**不可能
  失败**。已改真路径（`build/uyacache/src`）并补「路径不存在 ⇒ 失败退出」（见 §8）。

## 6. W5 真实证据：活跃乱码源只剩四条

扫 4,298 份会话日志（2.76 GB）：非法 UTF-8 命中 83 处，**10-21 之后
`session.jsonl` 零命中**；字面 U+FFFD 54 万字符 / 29 万游程。分类后：

| # | 活跃源 | 证据 | 处置 |
|---|--------|------|------|
| A | 模型可见文本里偶发整字丢失（1 个汉字 → 3 个 ``） | 近一周 9 处 / 3 会话；同一 message 内「一坏一好」⇒ 上游解码切点 | 非本仓写侧；建议加 diag 钉 provider（未做） |
| B | 二进制按文本进历史 | 单会话 124–327 KB（JPEG 当文本）；`tools/fsx.uya` read 无二进制判定 | 建议用现成 `clipkind_of` 挡（未做） |
| C | **模型自己用 `cut -c` / `head -c` 按字节切** | 某会话 239 条含 `` 的 tool/result 中 **237 条**是 `cut -c` 造成（占近一周 87%） | 建议 `prompt.uya` 的 bash 节加一句（未做，见 §9） |
| D | index 里一条 10-02 的陈旧截断标题 | `index.jsonl:1` title 恰好 40 B，末字节 `0xE4` | append-only，不重写；现行写侧已走 `jw_str_into` |

> **更正（P197）**：A 行的处置口径「非本仓写侧」**偏保守**。上游确实先坏
> （provider 截断 / 网关按字节分帧），但**本仓是放大器**：`tui_sink_bytes`
> （`src/term/tui/entry.uya:1378`）旧实现每块各自过一遍 `tui_clean_into`，
> 一个被 delta 拆开的汉字在两块接缝处**各折一个** `` ⇒ 屏幕上看见 2–3 个
> 而不是 1 个。P197 把放大与归因分两笔做掉：跨块暂存 `g_tui_blk`
> （`entry.uya:1240-1330`，所有收尾路径都 flush，`e0cf43f`）+ 计数落点
> （`319429a`：`src/net/llm.uya:351/366` 记跨帧切点，
> `src/foundation/jsonx.uya:133/449` 与 `src/session/session.uya:649` 记
> 替身）。所以准确说法是：**本仓不是制造者，但曾是放大器；现在放大器已
> 关掉，且每条缝都有计数可以自证**。分布数字见
> `docs/garble-midstring-scan.md`（A 类只占 1.8%）。

上一轮那条「统计行 + `─` 长线 + `` 多余输出」：85 张截图里 3 张含 `tok/s`
的截图**全部早于** 12-02 的修复；12-03 之后截图无 CUT、无该块。源码侧
`tty_puts(…, *.ptr)` 已清零 ⇒ **该症状无活跃实例**。

## 7. W6 旧修复复核：六处全在，一条遗留

- 六处（NOTICE 512 B 回退 / 头部整块截断 / 尾部接缝 / 输入上限 / `watch_since`
  长度 / 三处通知改 `tty_write`）**全部在 HEAD 上且逻辑正确**；用例 5 条真红线
  （断言的是边界性质，不是「不崩」）、`agents-note-tail` 只有 `view_agents_note`
  一处覆盖（`view_jobs_note` 与 `/workspace` 回执零覆盖，属覆盖面缺口）。
- 遗留项（上一轮记为「不同类、未修」）：`term/tui/watch.uya` 浮层动作行的
  **非饱和减法**（`avail - 3` / `avail - 2`）。循环条件只保证进入时 `avail > 2`，
  `avail ∈ {3,4}` 且 `i > 0` 时回绕成 `2^64-2` ⇒ 动作项整段画出框外。
  静态可达：**非全屏 32/33 列**终端 + plan 审阅浮层（`PLAN_ITEMS` 3 项），
  `body_w = 22/23`。真实数据无痕迹（浮层不进日志）⇒ 已修（见 §8）。

## 8. 修复与提交清单

| 提交 | 内容 |
|------|------|
| `e6c00e9` | `uya_notes` 速查表补 4 条本仓高频坑（切片第二参是长度 / `Buf.ptr` 非 C 串 / 字节切点回退 UTF-8 边界 / 切片字面量取址） |
| `450abac` | proxyx userinfo 窗口 + `st_sessions`/`st_title` 行切片 + httpsrv 错误注释 |
| `85816f1` | pm_ingest 5 处 + imgx 2 处切片长度 + 两条纯函数腿 |
| `aa5e395` | `codegen-audit` 扫真生成物（230 个 .c / 229k 行），扫描根不存在即失败 |
| `725b0de` | pm 信号行摘要按字符边界回退（`PM_ING_ERR_MAX`=200） |
| `28735a0` | `web_log_path` 按长度拼 home（`buf_append_cstr` 会扫进回收堆） |
| `52aab03` | reader 浮层动作行先判后画（堵 usize 回绕顶破右边框）+ 32/33 列回归片 |
| `4362d23` | dshget stderr / bg_notes 入队 / overlay 正文三处切点回退 |
| `62f68e8` | `--dsh-web` 事件源路径三支补 NUL（收口成 `dwh_events_path`） |
| `c9cc0da` | 工具输出三处切点（bash `cap` / rg 8 MiB / 后台任务 1 MiB 丢前缀） |
| `b40580e` | deleg 丢前缀 / 待发块 512 B / title 预填 4088 B / 行编辑器 8192 B |
| `e5181ec` | 自测断言按长度走 `bufx_mem_eq`（`st_pm2` 诱饵堆钉住假绿；`st_tty_sse` 同族） |
| `f351f31` | agent 侧四处 C 串误用（dsh_home / resume_dsh / rpath / dsh_root） |
| `f5d400d` | 注册并挂接六个新回归分片（Makefile SRC + 两个轮次入口） |
| `247a396` | `sess_has_events` 把 `session/*` 元数据一律跳过（元数据-only 日志不丢 id） |

验收口径（每条修复）：`make build` + 对应分域轮次 + `make lint-size`；
全量收口 `rm -rf build && make build`、`make check`、`make selftest`、
`make codegen-audit`、`make doc-cover`。

## 8.1 顺带裁定的「非问题」（有证据，不改）

- `pm_ingest` 的 `commands` 键在 `PM_ING_CMD_MAX`(512) 处逐字节 break（同样会切中
  汉字）：但 `pm_ing_truncated` 在存库前就拒掉「归一化后触到 512」的命令
  （`n >= PM_ING_CMD_MAX` ⇒ 拒），而归一化只缩短不增长 ⇒ 切点对**落库数据**不可达。
  非问题。
- `agent.uya` 的 `--dsh-web-addr` 同样 `buf_new(len+1)` + 不补 0，但它喂
  `dwh_parse_addr(addr, an, …)` 是**长度口径**，无此 bug。
- `tui_draw_overlay_reader` 183 行（>100）：历史存量，本轮只动动作行分支。
- `&"lit"[a:b]` 传 `&const byte` 的 4 处：编译器取 `.ptr`，不生成描述符强转。

## 9. 建议但**未做**（超出「修字节路径」的边界，需另行拍板）

1. `agent/prompt.uya` 的 bash 节加一句「别用 `cut -c` / `head -c` 截可能含中文
   的输出（GNU `cut -c` 按字节），用 `cut -b` / `awk substr` 或直接少打」——
   近一周 87% 的 `` 来自这条，收益最大；但会改每轮请求前缀。
2. `tools/fsx.uya` 的 read 路径用现成 `clipkind_of` 挡二进制（B 类噪声一次性消掉）。
3. `jsonx`/`session` 的折叠器把尾部残缺序列折成一个 `…` 而不是逐字节 ``
   （D 类屏幕症状消失，老 index 不必重写）。
4. `codegen-audit` 之外再立一条「切片形状」静态审计（本轮证明 44 条非零起点
   切片可静态判定），但会引入误报维护成本，暂不落。
5. `ag_request_stream` 的 delta 拼接处加「UTF-8 连续性命中即写 diag」，
   把 A 类根因钉死在 provider 还是本仓。
6. `jobs_tool_output` 的**增量交接**（`buf[read_off..buf.len]`）：某次 read 正好
   切在汉字中间时，单条工具结果尾部仍可能半个字符（下一次调用会补齐）。要根治
   得给 `Job` 加「半个字符待补」字段，属设计改动。
7. `search.uya` 的 `bufx_utf8_prefix_bytes(lsv.ptr, n, search_line_max)` 第三参是
   **码点**数而非字节（注释写「按字节截断到 2000」）：不产生非法 UTF-8，但字节
   预算比文档宽 3 倍，是文档/行为不符。
8. 自测侧其余 15 处「`Buf.ptr` 当 C 串」仍按测试夹具脏数据处理（不影响产品行为；
   `st_pm2`/`st_tty_sse` 里的 3 处假绿源头已修）。

> **更正（P197）——逐条现状**（编号同上：1/2/5/6 已做，3/4/7/8 仍未做）：
>
> * **1 已做**（`48578eb`）：`src/agent/prompt.uya:142` 的 SEC_BASH 现在写明
>   别用 `cut -c`/`head -c`/`tail -c` 切可能含中文的输出；逐字钉子在
>   `src/selftest/st_prompt_budget.uya:62`（轮名 `prompt-budget`）。
> * **2 已做**（`1470fc2`）：**没有**复用 `clipkind_of` —— `Makefile` 的 SRC
>   把 `tools/` 排在 `media/` 之前，跨域要动依赖顺序，所以
>   `src/tools/fsx.uya:720` 自带同口径判定 `fs_window_binary`（调用点
>   `:564`），回执 `fs_append_bin_note`（`:778`）；判据轮 `read-bin`
>   （`src/selftest/st_read_bin.uya:153`）。
> * **3 仍未做**：屏幕侧早已折游程（`src/term/tui/entry.uya:606`，预算
>   `TUI_BAD_MAX` 在 `:465`），但两个编码器仍**逐字节**替身
>   （`src/foundation/jsonx.uya:134-136`、`src/session/session.uya:652-658`）
>   ⇒ 一个被切坏的汉字在历史里仍是 3 个 ``。没做的原因：改口径要同步
>   `src/selftest/st_view_watch.uya:153-211` 的既有期望（「非法字节各变一个」），
>   而切点收口之后这条只在**上游真坏**时才触发，收益下降，另轮立项。
> * **4 仍未做**：新的「切片形状」静态审计要背误报维护成本；门槛沿用
>   `make codegen-audit`（`Makefile:441`，`aa5e395` 起才扫真生成物）。
> * **5 已做**（`319429a`）：`src/net/llm.uya:351/366`（`llm_split_note` /
>   `llm_split_scan`）记跨帧切点，收尾一行进会话日志的 `diag/dump` ——
>   `src/agent/ag_request_stream.uya:899`（`agent_note_split`，调用点
>   `:1009`，落点 `:935`）。判据：`resp-split-resp` / `resp-split-chat`
>   （`src/selftest/selftest.uya:950/951`）与 `json-escape` 轮的
>   `jsonesc_repl`（`src/selftest/st_view_watch.uya:232`：替身计数与坏字节
>   逐一对应，合法代理对**不**计数）。
> * **6 已做**（`58d732b` + `3e8fad7`）：没加「待补字段」那么重的设计 ——
>   交付切点统一退到完整码点（`src/foundation/bufx.uya:586`
>   `bufx_utf8_cut_tail`），欠账记进 `tail_lost`（`src/tools/jobs.uya:96`、
>   `src/agent/deleg.uya:121`），终态由 `bufx_utf8_pay_repl`
>   （`src/foundation/bufx.uya:618`）折成恰好一个 ``。判据：`redact-jobs`
>   的 `rdj_leg_lost`/`rdj_leg_notetail`/`rdj_leg_oom`
>   （`src/selftest/st_redact_jobs.uya:632/730/799`）与 `redact-deleg` 的
>   `rdg_test_lost`/`rdg_test_oom`/`rdg_test_rescut`
>   （`src/selftest/st_redact_deleg.uya:723/814/952`）。
> * **7 仍未做**：`src/tools/search.uya:521` 第三参仍是**码点**数、注释仍写
>   「按字节截断」—— 文档/行为不符、不产非法字节；收口轮只写文档、不动
>   `src/`，留作后续单独拍板。
> * **8 仍未做**：自测侧余下的「`Buf.ptr` 当 C 串」仍按夹具脏数据处理，
>   不影响产品行为（§3 那 3 处假绿源头已修的结论不变）。

## 10. 未覆盖 / 风险

- 全量验收在本机跑 `rm -rf build && make build`（rc=0）、`make check`（rc=0）、
  `make codegen-audit`（232 个 .c / 230k 行，rc=0）、`make doc-audit`/`doc-cover`/
  `ui-audit`（rc=0）、`make lint-size`（rc=0）全绿；`make selftest` 在
  `e2e-accept-nudge` 处红：该目标用 `sleep 0.4` 等 `mock_gateway_accept.py` 打出
  `PORT n`，本机 load average 37 时 python 冷启动要 1.0–1.5 s ⇒ 读不到 PORT。
  **与本次改动无关**（该脚本与那行 sleep 都没动过），属等待阈值过紧的环境型
  flake，记一条不追。轮内证据用 `./build/uya-agent --selftest` 全量轮覆盖。
- 屏幕字节（NOTICE / 脚注 / 浮层 / 状态栏）不进任何日志 ⇒ 只能靠源码 + 截图判；
  12-03 之后的全屏截图样本量不足以证明「已不复现」。
- W2 的传递闭包（1,207 个函数 / 1,441 个参数位）只对非自测的 174 个契约函数
  逐个回溯；`sidx_*` / `dsh_cfg_load` / `mx_load` 一族的其余入口按「产出者补 0」
  抽查，未逐条覆盖。
- W3 的 `src/web/whost.uya` WS 大消息上限只抽查 `dshget`/`dwhchild` 两条链。
- 自测侧 15 处 C 串误用（§3 清单里未修的）仍是测试夹具脏数据，未动。