# 状态栏 ctx 与 /status 口径一致（修复 100% 卡住）

## 症状

用户报告：状态栏的 `ctx` 不更新，`/status` 显示 7%，状态栏却显示 100%。

## 根因（已由代码路径确认）

* `/status`：`agent_status_stats_block` → `agent_ctx_used`（仅父会话压力），
  `st_ctx_percent(st_pressure(), cfg.context_window)`。本会话最近一次请求的
  prompt 用量约 72K / 1M ≈ 7%，与用户看到的一致。
* 状态栏：`agent_stats_sync` → `agent_ctx_sync` → `agent_ctx_used_with_workers`
  → `agent_ctx_used_extra(..., dtok_total(&g_dtok), ...)`。
  `deleg_tokens.uya` 把**每个 worker 会话日志里累积的 assistant 四桶 token**
  全部加起来，再塞进 `st_ctx_projected` 的**样本**里。
* worker 是**独立上下文**，它们的 token 不能与父会话的窗口相加；槽位又保留
  已结束 worker 的累计值（`dtok_refresh` 只在槽位换 worker 时清零）。随着会话
  里派过的 worker 越多，`sample` 单调增长直至超过 `cfg.context_window`，
  `st_ctx_percent` 夹到 100，`tui_set_ctx` 因为「值没变就不重绘」而永远停在 100%。

这是 `ae85e88`（feat(status): 底部 ctx 统计计入子代理 token）引入的语义错误：
`docs/status-token-include-subagents-design.md` 当初的目标是把 worker token
计入百分比，现场证明该口径会让状态栏失去意义。

## 决策

1. 状态栏 `ctx N%` 与 `/status` 使用**同一口径**：父会话压力
   `agent_ctx_used` → `st_ctx_percent(used, cfg.context_window)`。
2. 不再把 `dtok_total` 并入父会话样本；删除已无调用者的
   `agent_ctx_used_extra` / `agent_ctx_used_with_workers` 与
   `src/agent/deleg_tokens.uya`（含 Makefile 源列表、selftest 中与 worker 抬高
   ctx 相关的断言）。worker 的 token 统计若日后需要展示，应作为**独立字段**，
   不得改写 `ctx` 百分比。
3. 保留 `agent_ctx_used` 的锚点与压缩闸门口径不变（避免连带改到压缩行为）。

## 验收

* `make build`、`make lint-size` 通过（三条硬指标由 `make lint-size` 判）。
* `stats-context` 轮通过（新增回归断言：底部展示值 == `/status` 父会话口径，
  `72366/1M == 7%`）。完整 `make selftest` 被改动范围外的**既有**失败挡住：
  `doc-cover` 在 `src/term/watch.uya` 缺函数注释，直接跑二进制另有
  `api-negotiate`/`web-childcfg` 失败 —— 均非本任务引入，不在此修。
* 纯函数复核：`st_ctx_percent(72366, 1000000) == 7`；worker token 不再参与展示值。
* 报告中给出实际跑过的命令与退出码；监工复核 diff 后仅提交本任务路径。

## 风险

* 功能回退：撤销用户早前「状态栏包含子代理 token」的要求 —— 由本次现场
  证据（100% 卡住、与 /status 7% 分叉）justify，并在旧设计文档标注废弃。
* 删除文件涉及 Makefile 源列表和 selftest 引用，需确认无残留引用后再删。
* 不改 `st_ctx_projected`/压缩阈值，避免影响自动压缩行为。
