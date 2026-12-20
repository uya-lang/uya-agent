# 现场：resume 历史漏计思考，折出来仍超窗（session-326154ad）

## 症状（真机日志 `~/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter--/session-326154ad-da31-44fc-a83a-1cfe89f969a7/session.jsonl`）

- 会话在 16:41/16:51 两步 `turn/end reason=max-tokens`（输出 32768 全花在思考、正文空，
  属已知形态）。
- 16:52 进程退出，`agent_session_close` 回收了会话自己的 worktree。
- 17:30 新构建（P198/P199/P200）后，17:32 起用户反复 `继续` → resume：
  * HTTP 200 内嵌 error frame（uya-agent 记 `diag/dump kind=gateway-error`）：
    `Input length (1194854 tokens) exceeds the maximum allowed length (1048566 tokens).
    This model's maximum context length is 1048566 tokens on this server. Use a shorter
    input or enable --allow-auto-truncate.`
  * 另一路 HTTP 400 body：
    `{"error":{"message":"Input tokens (1193628) exceed the model context limit 1048576.
    Please shorten the input.","type":"invalid_request_error","param":"",
    "code":"400001"}}`
- 每次失败都 `turn/retry reason=protocol-error`；in-band error 那次 `g_tr_fail_status=0`
  不在窄闸门 eligible 集合里，若人不按停就是无限自动续跑。

## 数据（从 session.jsonl 量出来的）

- 折出来的历史约 4.1 MB：`assistant/reasoning` 思考 3.13 MB、`tool/result` 0.87 MB、
  其余正文/tool_calls 约 0.12 MB。
- 实时那一发端点报 `inputTokens+cacheReadTokens = 392,936`（provider 口径不含思考）；
  resume 后同一份请求体在新上游按含思考口径数出 1,193,628 / 1,194,854 tokens，
  超过 1,048,576 窗口。
- `agent_hist_from_log` 的 P198 播种因此在 fit 闸门放行后把压力/输出上限估算钉在
  约 40 万 token，`clamp_starved` 不亮，P198 的发前强制压缩闸门也拦不住。

## 根因（四处）

1. `src/agent/compact.uya`：`cmp_fit_start` 的保守估算只算 `text_len + extra_len`，
   **漏了 `reasoning_len`**。`cmp_fit_history` 因此认为 4.1 MB 历史装在 1M 窗口里
   （实际含思考 1.19M token > 1.048M），resume 时一条都不丢。
2. `src/agent/ag_worktree.uya`：`agent_pressure_tokens` 的无实测兜底
   `(text_len + extra_len) / 4` 同样漏 `reasoning_len`，与 `h.bytes` 不同口径。
3. `src/net/retryx.uya`：`rtx_context_overflow` 不认 400001 的措辞
   `Input tokens (N) exceed the model context limit M.`（`maximum context length`
   那条本来认得）。
4. `src/agent/ag_request_stream.uya`：`agent_finish_step` 的 in-band
   `o.finish == LLM_FINISH_ERROR` 分支完全不查 `rtx_context_overflow`，只打
   `gateway-error` 返回 `AGENT_PROTO`，不走 `STEP_RETRY_OVERFLOW` → 就地压缩；
   HTTP `status != 200` 的溢出分支和 in-band 分支也没有给 `turn_retry_note_proto_fail`
   留签名，压缩失败后 turn-retry 窄闸门无账可数。

## 修法

- `cmp_fit_start` 按 `text_len + extra_len + reasoning_len` 算保守估算；
  `cmp_fit_history` 跟着计入思考。摘要路径 `agent_summary_input` 的 tmp 只拷
  text/extra、不拷 reasoning，改用新入口 `cmp_fit_start_text`（仅 text+extra）。
- `agent_pressure_tokens` 的 `/4` 兜底计入 `reasoning_len`。
- `rtx_context_overflow` 增加 `exceed(s) the model context limit` 两条确定性措辞。
- `agent_finish_step` 的 in-band `LLM_FINISH_ERROR` 先认超窗：命中则记
  `RTX_K_OVERFLOW`（`g_rtx_status=0`）+ `turn_retry_note_proto_fail(400, body)`，
  返回 `STEP_RETRY_OVERFLOW`。流式/非流式 `status != 200` 的超窗分支也补记
  turn-retry 签名（用真实状态码），压缩失败时同签名三次落闸。
- `st_sess_clamp_resume` 夹具：思考总量缩到 fit 预算内（每条 22000 字节 × 20 ≈
  440 KB，保守估 ~176K < 255K 预算，仍 > 实测 150K），保留 P198「字节估算虚高」
  形状；starve 反证改用显式超大请求体触发钳到 16。
- `st_ctxfit` 增加回归：400001 措辞、含大 `reasoning_len` 的 `cmp_fit_start` /
  `cmp_fit_history`、`cmp_fit_start_text` 对 reasoning 不敏感。

## 判据

- `make build` 通过。
- `UYA_SELFTEST_SESS_ONLY=1 ./build/uya-agent --selftest` 通过。
- `./build/uya-agent --selftest` 全离线轮通过（`overflow-pred` / `ctx-fit-start` /
  `ctx-fit-history` / `overflow-recover` 绿）。
- `make lint-size` 通过。
