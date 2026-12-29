# 根治：端点硬拒超大 max_tokens → 自动降上限并同一步重发

## 症状

- 会话 `session-cedabf37`（`UYA_AGENT_BASE_URL=http://127.0.0.1:8787/v1`、
  `UYA_AGENT_MODEL=deepseek-v4.1-flash`、`UYA_AGENT_API=openai-completions`、
  `UYA_AGENT_CONTEXT_WINDOW=1M`、`UYA_AGENT_REASONING_EFFORT=max`、
  `UYA_AGENT_MAX_TOKENS` 未设）。
- uya-agent 按 `effective_max_tokens()` 发 `max_tokens = 窗口 − 输入估算`，
  76K 输入时约 **924000**；上游（经 airouter 的 openscale）回 HTTP 400：

      {"error":{"message":"`max_tokens` is 924000, above the 384000-token output
      limit of 'deepseek/deepseek-v4.1-flash'.","type":"invalid_request_error",
      "param":"max_tokens","code":"max_tokens_exceeded"}}

- 这条 400 不在 `rtx_retryable_status` 里（不重试），也不匹配
  `rtx_context_overflow`（不是超窗）／`rtx_invalid_image` ⇒ 按协议错收口。
  回合级自动继续（P96）随即替人打一句「继续」、用**同一个** `max_tokens` 再发一次，
  直到同一签名 3 次落闸（P175）—— 整轮白烧。

## 根因

1. `effective_max_tokens` 在未配 `max_tokens`、窗口已知时把输出上限取成
   `context_window − 输入估算`（P199），窗口 1M 时这个值远大于具体端点的输出上限
   （openscale 的 `deepseek-v4.1-flash` 只有 384000，此前也没在配置里声明
   `max_output_tokens`）。
2. `net/retryx` 只认「超窗」与「图片被拒」两类确定性 400 的自愈，没有「输出上限被拒」
   这一类；P133 当时只补了 `UYA_AGENT_MAX_TOKENS` 这个手工旋钮（§5.4.4），
   从 400 原文**学到**上限并自动降下来那半没做。
3. `src_max_tokens = 4`（运行时学到的上限）在 `ag_config.uya` 的字段注释里已经留了码位，
   但 `agent_maxtokens_settle` 只把 env（2）/ cli（3）当钉子 —— 运行时上限会被模型目录的
   `maxTokens` 覆盖或被清成 0。

## 修法

1. `src/net/retryx.uya`：新增纯函数分类器
   `export fn rtx_max_tokens_limit(body: &const Buf, out_limit: &i64) bool`。
   - 只认**结构性**措辞（不拿散文泛匹配）：`max_tokens_exceeded`；
     `allows at most <N> output tokens`；`max_tokens exceeds limit <N>`（三个键名
     `max_tokens` / `max_output_tokens` / `max_completion_tokens` 各自绑定，不许脱离
     键名泛匹配 `exceeds limit`）；`above the <N>-token output limit`；
     `max_tokens: <A> > <B>` / `… is <A> > <B>`（取 B）；`maximum allowed number of
     output tokens`（后面跟 `is`/`are`/`:`/`=` 与数字时取它，后面直接跟 `for <模型名>`
     时**不猜**模型名里的数字）。
   - `out_limit` 给解析出的正整数上限；解析不到或数字溢出（> `RTX_MT_CAP_MAX`）时为 0
     —— 调用方看到 0 不改配置、落回普通协议错。
   - 反例（一律不认）：上下文超窗 / `context_length_exceeded`、只提到 `max_tokens` 而
     没有上限数、类型错、限流、鉴权、图片、泛 400/500、只有状态码、空体。
2. `src/agent/ag_request_stream.uya`：
   - 新增内部码 `STEP_RETRY_MAXTOK = 106`（默认上游出口）。
   - 新增 `agent_adapt_max_tokens(cfg, lim)`：只在 `lim > 0` 且
     `lim < 上一发实际发出去的上限`（`g_clamp_sent_tokens`，为 0 时退回 `cfg.max_tokens`）
     时把 `cfg.max_tokens = lim`、`cfg.src_max_tokens = 4`，并印一行人话
     `[max-tokens] 端点限制输出上限为 N，自动把 max_tokens 降到 N 并重发本步`。
   - **流式**（`agent_step_stream`）与**非流式**（`agent_step_plain`）两条非 200 路径
     都在 `rtx_context_overflow` / `rtx_invalid_image` 之后、瞬时状态码分类之前
     （含 `rtx_should_retry_status`）调分类器 + `agent_adapt_max_tokens`，命中回
     `STEP_RETRY_MAXTOK`；非流式路径返回前先 `resp_free(&resp)`（与其余支路同一条
     释放纪律）。`agent_step_plain` 的 `cfg` 形参由 `&const Config` 改成 `&Config`
     （唯一调用点在 step 循环里，本来就是可变 `&Config`）。
   - step 循环处理 `STEP_RETRY_MAXTOK`：`attempt = attempt - 1; continue;`（同一步重算
     请求体、不占 `--api-retry-max` 预算），与 `STEP_RETRY_REROUTE` / `DOWNGRADE` 同形。
   - **不循环**：配置已改成 `lim` 后，下一发上限 `<= lim` ⇒ `agent_adapt_max_tokens`
     回 false，落回原来的协议错收口（`turn_retry_note_proto_fail` + `AGENT_PROTO`）。
3. `src/agent/ag_workspace_model.uya::agent_maxtokens_settle`：把 `src_max_tokens == 4`
   与 env（2）/ cli（3）并列为钉子 —— 不被模型目录 `maxTokens` 覆盖、也不清成 0；
   `--no-dsh-config`（目录没加载）同样保留。`cfg_src_name(4)` 已印 `runtime`。
4. Anthropic Messages 腿：`ag_anth_req.uya::anth_max_tokens` 走同一个
   `effective_max_tokens` + `clamp_output_to_window`，`cfg.max_tokens` 降下来后自动生效；
   400 错误体在共享 step 循环里解析，因此 `anthropic-messages` 端点回的结构化上限错误
   同样会触发降上限重发（前提是错误体是上面那几种结构性措辞之一）。

## 判据

- `make build` 通过（静态链接 + link-audit）。
- `make lint-size` 退出 0（新增行 ≤80 列；新文件 `src/selftest/st_maxout.uya` ≤2000 行）。
- `UYA_SELFTEST_MAXOUT_ONLY=1 ./build/uya-agent --selftest` 通过：分类器 12 正例 /
  12 反例 / 溢出守卫；`effective_max_tokens` 尊重运行时上限；`agent_maxtokens_settle`
  保留 src=4（且目录命中仍 4096/1、env/cli 优先、`--no-dsh-config` 保留）；假网关下
  流式与非流式两条路各完成「400 上限 → 降上限 → 同一步重发成功」；同一个 400 再回
  一次时不循环、按 `AGENT_PROTO` 收口且无 `[retry]` 行。
- `UYA_SELFTEST_MODEL_ONLY=1 ./build/uya-agent --selftest` 通过（`maxout` 也挂在
  MODEL 轮，与 `maxtokens` 同处）。
- `make selftest-fast` 通过。
