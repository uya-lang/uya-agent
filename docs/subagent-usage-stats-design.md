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
   现有输出逐字节不变）；
2. `/status` 统计块追加一小块：子代理会话数 + 输入/输出 + 缓存读/写。

## 非目标（v1）

* 不改 `g_stats` / `st_pressure` / `st_line` 的父会话口径；压缩闸门、缓存命中率、
  tok/s、`--show-usage` 的单步语义一律不动；
* 不统计子代理再派生的孙代理（嵌套），记为已知限制；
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
  结束后**保留**，总量不因槽位回收而下降；表满（64 条）时把最老条目折进
  `archived_*`，总量仍然不降。
* **增量读**：按绝对偏移续读 + 半行缓冲，未换行的尾行不计入；日志被截断则从 0
  重读；日志不存在/不可读静默跳过，已计量值保留。
* **resume**：进程内第一次统计同步时扫一遍父会话日志的 `subagent/start`，按 `sid`
  用 `sess_find` 定位子日志并建条目（从 0 读）。新会话/切会话时整表复位。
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

## 已知限制（v1）

* 子代理再派生的孙代理不计（只统计根会话直接派生的 worker）；
* resume 时按父日志里 `subagent/start` 记录的 `sid` 定位已结束 worker 的日志；
  父日志里没有可用 `sid` 的轮次（例如某些带 `watch_base` 的 ralph 轮）不计 ——
  入口只按**已知日志路径**入账，不猜路径；
* 日志被删/`--no-save` 会话没有可读日志：已计量的值保留，不再增长。

## 判据

* `make build` 通过；`make lint-size` 通过（新文件/新行三指标）；
* `./build/uya-agent --selftest` 全绿，新轮 `subagent-usage` 有 `ok`；
* 既有 `stats-context`（"worker 累计不抬高底部 ctx"）仍然绿；
* 无子代理时脚注输出与改动前逐字节一致。

## 风险

半行与并发写；ralph 换轮路径变化；槽位复用与 `send_message` 续写；resume 后
已结束 worker 的日志定位；日志删除；每帧 IO 预算（1 Hz + 64 KB 上限）。
