# 修复现场：resume 后冷启动把 max_tokens 压到 16（session-6b247cc9）

## 症状（真机日志 `~/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter--/session-6b247cc9-c978-463a-9d22-ae0de285f463/session.jsonl`，938 行，JSONL 完好）

- monitor 会话「协程调度线程数伸缩」，turns 1–6 反复 `turn/end reason=max-tokens`，
  每步烧满 32768（模型把预算花在思考上，属已知形态）。
- 进程重启后最后一条 `继续`（seq 927→933）：**in=514777, cr=0, out=16**，随即
  `turn/end max-tokens` —— 输出预算塌到下限，正文永远为空。此后每发 `继续` 同样塌。

## 根因（P134 修复的冷启动缺口）

P134（f2f1449）让输出上限钳制走**实测比例**：`clamp_note_prompt(tokens, body_bytes)`
只在 `ag_request_stream.uya:1455` 每次拿到活 usage 后写入；`clamp_est_input_tokens`
无实测时退回 `cmp_est_tokens`（compact.uya:856，保守口径 ~bytes/3）。

resume 路径**不恢复**这些量（`g_last_prompt_tokens` 只在 ag_request_stream.uya:1451
写、ag_worktree.uya:804 清零；无任何 resume 播种点）：

1. 3.65 MB 历史被估成 >1M token（真值 515k，虚高 ~2.4×）；
2. `clamp_output_to_window`（ag_tools_schema.uya ~853）算出 room<16 ⇒ 钉到
   `RESP_MSG_MIN_TOKENS=16` 照发 —— 这一发注定空正文；
3. 死锁：学比例需要一发成功请求，而第一发正是被估算毁掉的那一发。

次级缺口：钳制落到 `CLAMP_TINY_OUTPUT` 下限档时只打印「先 /compact」
（ag_request_stream.uya:1549-1556），**不会真的触发压缩**——而
`agent_maybe_compact` 就地压缩在 400-overflow 路径（:2326）已有现成入口。

## 修法（fix worker 的任务边界）

1. **resume 播种实测值**：会话加载（`agent_session_open`，ag_title_prompt.uya:1403，
   以及 TUI 侧 agent_tui_resume）回放 jsonl 时，取最后一条 `assistant/message` 的
   `usage`（inputTokens+cacheReadTokens，参照 stats.uya:645 的解析写法），写入
   `g_last_prompt_tokens` 与钳制的实测对（tokens 已知；body_bytes 无记录时可用
   「实测 tokens ↔ 历史字节」反推或直接以 g_last_prompt_tokens 作下限估算）。
2. **估算下限原则**：`clamp_est_input_tokens` / `agent_pressure_tokens` 在有实测
   prompt 时按 `实测 + 新增字节的保守估算` 算，绝不用裸比值外推整份历史。
3. **空预算请求不许发**：钳制结果 ≤ `CLAMP_TINY_OUTPUT` 且有实测压力超线时，
   先强制走一次 `agent_maybe_compact(force=true)`，压完重发，而不是发注定空正文的
   一发（对齐 :2326 的既有语义）。

## 判据

- `make lint-size` 退出 0（AGENTS.md 三条硬指标）。
- 新增/扩展 selftest（模式照抄 `src/selftest/st_sess_compact.uya` 的注册方式）：
  合成一份带 usage 记录的 session.jsonl，resume 后断言 (a) 压力=实测值而非虚高估算、
  (b) `clamp_output_to_window` 给出 ≥ 默认预算、(c) 超线场景触发压缩而非 16-token 请求。
- 相关既有 `*-selftest` 目标全绿。
