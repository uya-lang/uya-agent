# 子代理用量统计：在 token 统计里包含子代理（设计）

## 背景

当前所有 token 数字都只来自**根会话自己那份日志**的折叠：

* TUI 脚注统计行（`st_line`）与 `/status` 统计块（`st_stats_detail`）读 `g_stats`，
  由 `st_assistant_message` 在本进程每步累加；
* `--show-usage` 打单个 `ChatOut`；
* 压缩闸门 / 脚注 `ctx N%` 读 `g_last_prompt_tokens` / `st_pressure`。

子代理（`subagent` / `subagent_fork` / `ralph`）是 **fork 出去的独立进程**，各自
另开一份会话日志（`parentSession` 指向父）；父日志里的 `subagent/start|end|detach`
载荷只有 id/kind/pid/sid/目录/标签，**不带 usage**。所以脚注会低估整个会话树的
真实消耗。

历史：`ae85e88` 曾把 worker token 并进父上下文压力，被 `d9b2f3b` 回退。回退原因
是**口径错**，不是技术不可行：worker 的 token 不占父窗口，混入后 `st_ctx_percent`
把占用率夹到 100%，`tui_set_ctx` 见值未变不再重绘，状态栏永远停在 100%。
`docs/status-token-include-subagents-design.md` 相应标记废弃。

## 目标

在**不改父会话上下文压力**的前提下，新增"整个会话树（父 + 子代理）的累计 token
用量"：

1. 脚注统计行追加一段：`子代理 N 个 · 输入 X tok · 输出 Y tok`（无子代理时不出现，
   现有输出逐字节不变）；**v1.1 已修订为「合计进脚注的输入/输出」，见下节**；
2. `/status` 统计块追加一小块：子代理会话数 + 输入/输出 + 缓存读/写。

## v1.1 修订（P162）：脚注报整树合计，/status 补合计行

v1 的脚注形状是「父会话一行 + 子代理一段带自己的 token」。用户要求脚注的
「输入/输出」就是**整个会话树的总和**，于是修订为：

* 脚注「输入/输出」= 父会话 billed + `dtok` 合计（`st_line_tree` 的两个 extra 参数）；
* 脚注子代理段只报会话数（`子代理 N 个`）—— token 已进上一段的合计，同一行再报
  一份会出现两个「输入」且小的是子集；子代理输入/输出/缓存明细仍在 `/status`；
* `/status` 在父行 + 子代理两行之后新增 `整树合计` 行，数字与脚注逐位相同；
* 其余数字（`ctx`、缓存命中率、tok/s、轮/步、时长）仍是父会话口径（tok/s 的**速度**
  取最近一次调用，P187，见 DESIGN.md §4.6.2 —— 「父会话」这条不变），理由见
  [footer-token-tree-total-design.md](footer-token-tree-total-design.md)；
* 无子代理时脚注逐字节不变（`st_line` = `st_line_tree(out, 0, 0)`）；
* **递归到所有后代**：读任意一份会话日志时顺带解析它的 `subagent/start`
  （sid → `sess_find` → 登记子日志），所以 `dtok` 表里是**整棵子树**。任何 agent
  进程的脚注 = 它自己 + 它整棵子树（工人进程里同样成立，不是全局数）；原 v1
  「不统计孙代理」的限制作废。`DTOK_MAX` 64 → 256（表里是子树的日志）。
  递归登记点在读取循环**之后**（`dtok_ensure` 会折/复用条目，不能持有 entry 时改表）。

## 非目标（v1；v1.1 已把「孙代理不计」改为递归）

* 不改 `g_stats` / `st_pressure` / `st_line` 的父会话口径；压缩闸门、缓存命中率、
  tok/s、`--show-usage` 的单步语义一律不动（tok/s 的**聚合窗口**后来从整会话改成
  最近一次调用，P187，见 DESIGN.md §4.6.2 —— 父会话口径与单步语义不变）；
* 不统计子代理再派生的孙代理（嵌套），记为已知限制；**v1.1 已改：递归到所有后代**
  （见上节），这条只保留为历史；
* 不改 web 客户端；不改 `subagent/start|end` 事件格式（不新增带 usage 的字段）。

## 语义

* **数据源**：每个 worker 会话日志（`<home>/sessions/--<cwd>--/<sid>/session.jsonl`）
  里的 `assistant/message` 事件，四桶 `inputTokens` / `cacheReadTokens` /
  `cacheWriteTokens` / `outputTokens`；缺字段/负值按 0。
* **“输入”口径与父会话一致**：父的“输入”是 billed = 非缓存 + 缓存读 + 缓存写
  （`st_billed_input`），子代理段也用这个合计，避免同一行里两个“输入”不可比；
  缓存读/写另在 `/status` 明细里单列。
* **去重键 = 日志路径**，不是槽位：同一路径只计量一次；槽位复用、ralph 换轮
  （`<watch_base>-rN`）、`send_message` 续写同一日志都能正确续算。条目在 worker
  结束后**保留**，总量不因槽位回收而下降；表满（v1.1 起 256 条）时把最老条目
  折进 `archived_*`，总量仍然不降。
* **增量读**：按绝对偏移续读 + 半行缓冲，未换行的尾行不计入；日志被截断则从 0
  重读；日志不存在/不可读静默跳过，已计量值保留。
* **resume**：进程内第一次统计同步时扫一遍父会话日志的 `subagent/start`，按 `sid`
  用 `sess_find` 定位子日志并建条目（从 0 读）。新会话/切会话时整表复位。
* **递归（v1.1）**：任何一份日志读进来时都顺带解析它的 `subagent/start`（要 sid；
  ralph 形只有 `watch_base`、子会话自身那条只有 parentSession —— 都不抓），
  随后在读取循环**之外**用 `sess_find` 登记子日志。于是子树的每一层都被同一张表
  覆盖；发现按 1 Hz 拍逐层展开。
* **节奏**：槽位路径发现与单条日志读取各 1 Hz 节流；单次每份日志最多读 64 KB；
  `--no-save` 会话直接不读盘。

## 结构

* 新文件 `src/agent/deleg_tokens.uya`（`dtok_*`、`g_dtok`）：条目表 + 增量读 +
  解析 + 合计 + 格式化。读日志内核对齐被删的旧实现
  （`git show ae85e88:src/agent/deleg_tokens.uya`），但**不再有并入父口径的出口**。
* `src/agent/ag_title_prompt.uya`：`agent_stats_sync` 里 seed + refresh，脚注
  `st_line` 之后追加 worker 段。
* `src/agent/ag_worktree.uya`：`agent_status_stats_block` 追加 `/status` 块；
  `agent_session_scoped_reset` 调 `dtok_reset(&g_dtok)`。
* `Makefile`：`SRC` 加新文件（agent 段与 selftest 段各一）。
* 新自测 `src/selftest/st_deleg_usage.uya`：解析、增量/半行、多会话合计、显示、
  复位，以及"喂 worker token 不改变 `st_pressure`"的反例。

## 已知限制

* 递归发现按 1 Hz 拍逐层展开，深树要几拍才齐；
* **嵌套 ralph 轮**不计：ralph 的 `subagent/start` 只有 `watch_base` 没有 sid，
  递归发现不到（直接工人的 ralph 轮仍由槽位发现按当前轮路径覆盖，旧轮条目保留）；
* resume 时按父日志里 `subagent/start` 记录的 `sid` 定位已结束 worker 的日志；
  父日志里没有可用 `sid` 的轮次（例如某些带 `watch_base` 的 ralph 轮）不计 ——
  入口只按**已知日志路径**入账，不猜路径；
* 日志被删/`--no-save` 会话没有可读日志：已计量的值保留，不再增长；
* 表上限 `DTOK_MAX`（v1.1 起 256）：满了折最老条目（总量不降），被折掉的路径若
  再次登记会从 0 重读 —— 既有策略，极端规模才可能碰到。

## 判据

* `make build`、`make lint-size`、`make doc-cover` 通过；
* `./build/uya-agent --selftest` 里 `subagent-usage` / `stats-line` / `stats-format` /
  `stats-fold` / `stats-context` 全绿；
* 既有 `stats-context`（"worker 累计不抬高底部 ctx"）仍然绿；
* 无子代理时脚注输出与改动前逐字节一致；
* 三层递归夹具（worker → grand → great）三拍后合计 = 三层之和，ralph 形/子会话
  自身事件不产生条目。

## 风险

半行与并发写；ralph 换轮路径变化；槽位复用与 `send_message` 续写；resume 后
已结束 worker 的日志定位；日志删除；每帧 IO 预算（1 Hz + 64 KB 上限）。
