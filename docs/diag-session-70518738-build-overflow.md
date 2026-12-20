# 现场：工具结果里的二进制字节撑爆请求缓冲 → 构请求失败 + 自动继续死循环（session-70518738）

## 症状

会话 `session-70518738-4136-4363-b653-f51f80b59708`
（标题 `C6模拟自进化生命体`，cwd `/media/winger/_dde_data/c6wk/lift`）
从 turn 3 起每一步都只打一行：

```
error: cannot build request（历史可能过大，试 /compact 或 --context-window）
```

随后 `[turn-retry]` 自动替人打一句「继续」再跑一回合，**无限循环**
（日志：turn 3→13、attempt 1→11，用户 esc 打断后手敲「继续」又从头 1→2）。
`/status` 显示 `任务 0/1 0%`，会话完全无法继续。

## 证据（session.jsonl，150 行 / 258 KB）

- turn 1：`你用程序实现`；turn 2：`你用c6程序实现最简单的生命体，它会自我进化`；
  模型在 turn 2 / turn 3 正常调用 `bash` 探索 c6 工具链。
- **罪魁是 turn 3 / step 2 的 `bash` 工具结果（seq 75）**：
  命令里有 `cat $(which c6)`，把 `c6c` 的 **ELF 二进制**（49,061 字节，
  其中 27,481 个 NUL、32 种控制字节）原样打进了 `tool/result.content`。
- 整份历史原始字节约 75 KB，`h.bytes` 也只有这个量级；
  但 `jw_str`（`src/foundation/jsonx.uya:174`）把除 `\n\r\t\b\f` 之外的
  控制字节（`< 0x20`）写成 6 字节 `\u00XX`：
  这条工具结果转义后 **205,784 字节（4.19 倍）**，整份请求体转义后约 233 KB。
- 旧 `request_bytes_needed`（`src/agent/ag_tools_schema.uya`）按
  `h.bytes * 2 + 8192 + tools_max + model.len*2 + img_extra` 估算：
  75,368×2 + 16,384 + ~14,242 + 模型名 ≈ 182 KB < 实际 233 KB+ →
  `jw_init` 缓冲不够 → `jw_overflow` → `build_model_request` 返回 false →
  `error: cannot build request…` → `AGENT_PROTO`。

## 为什么会无限循环

1. 失败发生在**发请求之前**：`g_tr_fail_status` 仍是 0。
2. 回合级自动继续（P96）对所有非 OK/非中断收场无限续；
   `[turn-retry]` 每回合往历史尾部压一条「继续」，`tr_hist_real_len` 会把它剥掉，
   所以「签名」每回合都相同。
3. 但窄闸门 `tr_sig_eligible`（`src/agent/ag_turn_retry.uya`）只认
   `rc == AGENT_PROTO && g_tr_fail_status >= 400`；
   构请求失败的状态码是 0 ⇒ **永远不落闸** ⇒ 每 0.5–3 s 重复同一句报错。
4. 报错文案也误导：`历史可能过大，试 /compact 或 --context-window`，
   实际根因是「缓冲估算低估了 JSON 转义膨胀」，`/compact` 在构请求成功前
   根本发不出去（摘要请求同样构不出来）。

## 根因（两处）

1. **`request_bytes_needed` 低估最坏转义膨胀**：只按 `h.bytes * 2` 算，
   而 `jw_str` 对控制字节最坏是 **6 倍**（`\u00XX`）。
2. **构请求失败这一档没有进窄闸门**：`turn_retry_gate` 只认 HTTP 状态码 ≥ 400，
   本地确定性失败（缓冲溢出 / `resp_emit_calls` 解析失败）签名恒为 0 ⇒
   自动继续无上限烧下去。

## 修法（最终实现）

- `src/agent/ag_tools_schema.uya`：
  - 新增 `msg_request_bound`：每条消息按 512 字节固定外壳 + 正文/思考的
    `jw_str_esc_len` 精确转义长度 + `extra` 最坏膨胀累加。`extra`（非图片）
    按 `extra_len * 8 + 128` 留足（chat 侧 `jw_raw` 原长；responses 侧
    `resp_emit_calls` 会解析后把 `arguments` 等再做一次 `jw_str`，最坏 6 倍
    再加每条调用外壳）；user 带图片时 `extra` 只加 256（图片字节由
    `img_extra` 另算）。`history_request_bound` 逐条累加。
  - `request_bytes_needed` 改用 `history_request_bound`，保留 `overhead`、
    `tools_max`、`cfg.model.len * 2`、`img_extra`；`agent_request_img_extra`
    另加每张图 256 字节的 URI/JSON 外壳余量。`tools_json_max_bytes` 的临时
    缓冲不够时翻倍重试（最多 5 次），避免工具表/MCP 超过 16 KiB 时退回 8192
    低估。保证「按它开的 cap 一定能构出请求」（tools 自身序列化失败除外）。
  - 新增失败类别（`request_build_fail_kind()`）：`REQ_BUILD_FAIL_OVERFLOW=1`
    / `REQ_BUILD_FAIL_CALLS=2` / `REQ_BUILD_FAIL_OOM=3` /
    `REQ_BUILD_FAIL_TOOLS=4`，在 `build_chat_request` /
    `build_responses_request` 的各个 false 出口写入。
- `src/agent/ag_request_stream.uya`：
  - step 循环与 `--dry-run` 共用 `agent_request_build_fail_note(kind)`：
    缓冲溢出说清「历史过大或大量控制字节转义膨胀」并建议 `/compact`、
    `--context-window`、检查带二进制输出的工具结果；`tool_calls` 解析失败、
    OOM、工具 schema 失败各有独立文案，不再一律写成「历史可能过大」。
  - step 循环构请求失败时调 `turn_retry_note_build_fail(fk)`；请求缓冲
    分配失败（OOM）也记同类本地失败。
- `src/agent/ag_turn_retry.uya`：
  - 新增 `turn_retry_note_build_fail(kind)`：把本地失败映射成负哨兵
    `g_tr_fail_status`（-1 缓冲溢出 / -2 tool_calls 解析失败 / -3 OOM /
    -4 工具 schema 序列化失败），与真实 HTTP 状态码绝不冲突，同时清空旧
    body/code，免得旧 HTTP 现场混进本地签名。
  - `tr_sig_eligible` 改为 `g_tr_fail_status >= 400 || g_tr_fail_status < 0`：
    网络错 / 传输错 / 截断 / 空响应仍照旧无限续（P96 边界不变）；真实 HTTP
    ≥400 同签名闸门口径不变；人按 esc/ctrl+c 仍立刻停；落闸后退出码原样
    交回 `AGENT_PROTO`。
  - 落闸诊断走 `tr_no_heal_local_note`（按失败类别），日志沿用
    `turn/retry` 事件的 `outcome=no-self-heal`；历史尾部「继续」仍由
    `tr_hist_real_len` 剥掉，签名不会因每回合 +1 而失效。
- 回归自测：
  - `src/selftest/st_responses.uya::req_build_bounds_round`
    （`selftest[req-build-bounds]`，挂 `API_ONLY` 与全量）：构造 50 KB、
    27K NUL + 5K 其他控制字节的工具结果（另带含控制字节的思考与正常
    tool_calls），断言 `request_bytes_needed` 开出的缓冲在 chat / responses
    下都能 `build_model_request` 成功且 `req.len + 1 <= need`（修前必红）。
  - `src/selftest/st_turn_retry.uya::trbf_leg`（`build-fail-gate`，挂在
    `turnretry_gate_check`，随 `RETRY_ONLY` 跑）：纯函数 + 会话日志，模拟
    本地构请求失败连续 3 次（每回合压一条「继续」），断言第 3 次
    `turn_retry_gate` 落闸、转录里有可执行诊断、日志恰好一条
    `outcome=no-self-heal`，且不再有第 4 次自动继续。
- 文档：DESIGN.md 新增 §19.62（P203）。

## 判据

- `make build` 通过。
- `make lint-size` 退出 0（新增行 / 新函数满足 ≤100 行、≤80 列）。
- 相关 selftest 轮全绿（含新增回归腿）；全仓离线 `./build/uya-agent --selftest`
  不回归。
- 用修复后的二进制 `--dry-run --resume session-70518738-4136-4363-b653-f51f80b59708`
  （在临时 `UYA_AGENT_HOME` 下只读地）能构出请求并打印
  `[dry-run] ... request_bytes=...`，不再报 `cannot build request`。
