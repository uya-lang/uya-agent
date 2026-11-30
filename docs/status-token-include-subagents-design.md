# 底部状态栏 token 统计包含子代理

> ## ⚠️ 已废弃 / Superseded
>
> 本文提出的「把 worker token 并入底部 ctx 百分比」**已被撤销**，仅为历史
> 记录，不再实施。
>
> **撤销理由**：现场复现出底部状态栏的 `ctx` 被累计的 worker token 顶到
> 100% 且不再更新（值不变则不再重绘），而同一时刻 `/status`（父会话口径）
> 只有 7%。worker 是**独立上下文**，其 token 不得改写父会话的 `ctx N%`。
>
> **现行口径**见 `docs/ctx-statusbar-consistency-design.md`。

状态：~~设计定稿~~ **已废弃**（见上方说明；下方正文仅为历史记录，不再实施）。

## 1. 目标

底部状态栏的 `ctx N%`（`src/term/tui/status.uya` 的 `g_tui_ctx_pct`，由
`agent_ctx_sync` → `agent_ctx_used` → `st_ctx_projected` 计算）现在只算
主代理自己的会话压力。用户要求把它改成**包含当前会话派出去的子代理**：
子代理烧掉的输入/输出 token 也要计入这个百分比。

## 2. 口径

* 聚合范围：当前 `DelegTable` 里登记过的 worker（含已经结束的），按它们
  各自会话日志中的 `assistant/message` 事件求和：
  `inputTokens + cacheReadTokens + cacheWriteTokens + outputTokens`
  （与 `st_assistant_message` 的四桶同口径；缺字段按 0）。
* 父会话自己的压力仍走 `st_pressure()`；展示值 =
  `st_ctx_projected(st_pressure() + worker_tokens, ...)`，百分比 =
  `st_ctx_percent(展示值, cfg.context_window)`。父会话还没有压力样本时
  仍显示 `-1`（不显示误导性的 0%）。
* 增量取数：每个槽位记绝对读偏移 + 已累计 token 数；只在
  `agent_ctx_sync` 的既有调用点读盘，节流不低于 1 Hz；没有 worker 时零 IO。
* 日志不可用 / `--no-save` / 半行未写完：跳过这一轮，等下一次；不把半行
  JSON 当事件计入。worker 目录换会话时随 `deleg_init` 一起清零。
* ralph 换轮按 `deleg_watch_path` 当前路径取数；旧轮日志已累计的量要保留
  （按槽位累计，不按路径归零）。

## 3. 边界

* 不改会话日志 schema、不改 `st_fold_line` 的回放语义、不改 worker 报告
  尾注；不动 `/status` 滚动模式那份统计的逐字节文案。
* 子代理是**独立上下文**，这里只按用户要求把 token 数合并展示，不改主
  代理的压缩阈值 / 上下文预算判断。
* 取数只读日志，不消费 worker 的终答管道（`d.buf` / `read_off` 不动）。

## 4. 验收

1. `make build`、`make lint-size`、`make tui-selftest` 通过。
2. 纯函数单测（放 `st_view_watch` 或 `st_stats_ctx` 的对应轮次）：
   * 给夹具 worker 日志写两行带 token 字段的 `assistant/message`，
     聚合结果等于四桶之和；
   * 增量读不会重复计数（第二次调用只新增的token）；
   * 无 worker / 无压力样本时保持 `-1`，不改现有行为。
3. 报告给出实际跑过的命令与结果。

## 5. 风险

* worker 日志会持续增长：必须按偏移增量读，不能每帧从头扫。
* 多 worker 同时写日志：各槽位独立偏移，互不影响；同时结束的结算通知
  仍只由 `deleg_settled` 发。
* 面板/取数任务也在改 `DelegTable` 与读日志路径：两批**串行**实施，避免
  同时改同一个结构体。
