# docs/anthropic-messages-support-design.md — 接入 Anthropic Messages 线协议（claude）

状态：设计中（2026-02）。负责人：monitor 会话 ca226187。

## 0. 目标与非目标

**目标**：新增第三种线协议 `anthropic-messages`，让 Claude（及任何 Anthropic Messages 兼容
端点，如 DeepSeek 的 `/anthropic/v1`）能跑完整 agent 回合：工具调用、思考流、图片输入、
`--no-stream`、自动压缩、标题侧路、子代理派发。

**入口**（三种都要通）：
* `--api=anthropic`（简写 `anthropic` / `claude` / `claude-messages`）
* `UYA_AGENT_API=anthropic`
* settings.yaml 提供方 `api: anthropic-messages`（**正式名**，与 DSH web 设置 schema 的
  union 完全一致，见 src/web/dwhschema.uya 的 api 节点 153/155/157）

**非目标**（本轮不做，留口子）：prompt caching 的 `cache_control` 主动标注；thinking 的
`budget_tokens` 发送（只**收** thinking_delta）；MCP 之外的 server tools；`count_tokens`。

**存量不动**：默认协议仍是 responses + 一次性协商；没写 anthropic 的请求与解析逐字节不变。

## 1. 协议事实（实现照这个来）

### 1.1 端点与头
* 端点 `POST {base_url}/messages`：`llm_endpoint_path(LLM_STYLE_ANTHROPIC)` 返回
  `"messages"`；base_url 惯例以 `/v1` 结尾（`https://api.anthropic.com/v1`）。
  **防呆**：base_url 已以 `/messages` 结尾时不再追加（避免 `/v1/messages/messages`）。
* 头：`x-api-key: <key>` + `anthropic-version: 2023-06-01`，**不发** `Authorization: Bearer`
  （兼容口子：`UYA_AGENT_ANTHROPIC_AUTH=bearer` 时改发 Bearer 并保留 x-api-key）。
  Content-Type / Accept / 会话身份头（x-deepseek-harness-session-id、Session-Id、
  x-uya-subagent）照旧发。
* 凭据来源链：`ANTHROPIC_API_KEY` → `ANTHROPIC_AUTH_TOKEN` → settings.yaml 的
  `apiKeyEnv` → cfg.api_key。base_url 默认：用户显式给过就不动；没给且选了 anthropic
  风格 → `https://api.anthropic.com/v1`（显式优先纪律不变）。

### 1.2 请求体（流式与非流式同形）
```
{"model":…,"max_tokens":…,"system":[{type:text,text:…}],"messages":[…],
 "tools":[{"name","description","input_schema"}],"stream":true}
```
* `system`：History 的 ROLE_SYSTEM 收进顶层 `system`（一个 text block 的数组）。
* ROLE_USER → `{"role":"user","content":[{type:text,…},图片块…]}`；
  图片 = `{"type":"image","source":{"type":"base64","media_type":…,"data":…}}`。
* ROLE_ASSISTANT_CALLS 的 extra（OpenAI tool_calls JSON）→ 同一条 assistant 消息里的
  `{"type":"tool_use","id":…,"name":…,"input":<arguments parse 后的 JSON>}`；
  arguments 为空/解析失败 → `input: {}`。
* ROLE_TOOL → **user** 消息里的
  `{"type":"tool_result","tool_use_id":<extra>,"content":[{type:text,text:…}]}`；
  **连续 ROLE_TOOL 合并成一条 user 消息**（多个 tool_result 块）。
* 相邻同 role 合并成一个 content 数组；第一条 message 必须是 user；
  **思考文本不回传**（Anthropic 回传裸 thinking 会 400，需要签名块）。
* `max_tokens` 必填：显式配置原样发；未配置时 `min(有效值, 64000)`（Anthropic 输出上限
  远小于 256000 的通用默认帽），仍走 `clamp_output_to_window`。
* `temperature` 仅 cfg.temperature >= 0 才发（Claude 新模型拒绝该字段，默认 -1 不发）。
* 不发 reasoning_effort / store / stream_options / metadata.session_id。

### 1.3 SSE 解析（**只看 data 的 "type"，不看 event: 行** —— SseReader 不用改）
| data.type | 处理 |
|---|---|
| message_start | usage.input_tokens / cache_read_input_tokens 记账 |
| content_block_start | content_block.type = text / tool_use{id,name} / thinking；按 index 开槽（llm_slot 同语义） |
| content_block_delta | delta.type：text_delta→正文；input_json_delta→工具参数分片拼接（partial_json 原文）；thinking_delta→思考；signature_delta 忽略 |
| content_block_stop / ping | 忽略 |
| message_delta | delta.stop_reason + usage.output_tokens（与 message_start 的合并，不是覆盖） |
| message_stop | 终局：置 saw_done |
| error | 终局错误：finish=LLM_FINISH_ERROR，message 进 err_text |

stop_reason 映射：`end_turn|stop_sequence|pause_turn|refusal`→STOP、`tool_use`→TOOL_CALLS、
`max_tokens`→MAX_TOKENS。

### 1.4 非流式与错误体
* `{"content":[blocks],"stop_reason":…,"usage":{input_tokens,output_tokens,cache_read_input_tokens}}`
  → `anthropic_out_from_nonstream`（对齐 chat_out_from_nonstream 的语义）。
* 错误体 `{"type":"error","error":{"type":"overloaded_error","message":…}}`：
  瞬时判据认 `error.type`（overloaded_error / rate_limit_error / api_error / timeout 已在
  retryx 表内；提取器要补「anthropic 形状」这条腿）。

## 2. 代码落点与文件所有权

| 阶段 | 工人 | 拥有的文件 |
|---|---|---|
| P1 | W1 net 核心 | src/net/llm.uya（改：`LLM_STYLE_ANTHROPIC=2`、name/endpoint 映射、stream 分派、导出 llm_anth 需要的私有助手）；**新** src/net/llm_anth.uya（SSE + 非流式解析）；**新** src/selftest/st_anthropic.uya（纯解析用例）；Makefile（SRC 两行） |
| P1 | W0 协议备忘 | docs/anthropic-messages-spec.md（带来源的事实核查，供后续工人引用） |
| P2 | W2 请求构建 | **新** src/agent/ag_anth_req.uya（build_anthropic_request + anthropic 头 + 工具表转换）；src/agent/ag_tools_schema.uya（build_model_request 分派、build_headers 的 anthropic 分支）；st_anthropic.uya 追加构建用例；selftest.uya 接线 |
| P2 | W3 配置与文档 | src/agent/ag_config.uya、src/agent/agent.uya、src/agent/ag_interactive_tasks.uya、src/agent/ag_worktree.uya(帮助文本)、src/session/dshcfg.uya、src/selftest/st_responses.uya(:1344 改期望)、DESIGN.md §4.8、README.md/README.en.md |
| P3 | W4 端到端 | src/selftest/selftest.uya（anth 回合接线）、src/selftest/st_mock_server.uya（LLM 腿 /messages：**判据 = 请求体含 web_search_20250305 才走 web_search 腿**，否则按 anthropic LLM 响应）；src/agent/ag_request_stream.uya（agent_parse_nonstream 分派 + 体内错误提取 + allm 异步腿核对）；Makefile（e2e-anthropic 目标并挂进 selftest） |

## 3. 验收命令（每阶段）

```bash
make check          # 类型检查
make build          # 清缓存编译
make selftest-fast  # 快速回归
make lint-size      # AGENTS.md 三条硬指标
# P3 结束后全量：
make selftest
```

编码纪律：AGENTS.md 三条（文件 ≤2000 行、函数 ≤100 行、行宽 ≤80 码点，豁免写
`// 行宽豁免：…`）；新文件头四行（本文件 / 不变量 / 依赖 / 命名）+ 第 1 行路径 +
每个 fn 上方一行注释（doc-cover 会查）。

## 4. 风险与已知坑
* st_mock_server.uya:220 的 `/messages` 分支现在是 web_search 的 provider 请求；
  anthropic LLM 请求也打 `/messages`，必须按请求体分流（见 §2 P3）。
* st_responses.uya:1344 现在断言 `api: anthropic` **不被**识别 → W3 改成识别
  anthropic-messages（src_api=1 落 cfg.api_style）。
* `api_may_negotiate` / `api_style_now`：anthropic 是显式协议，永不参与 404 协商回退。
* 每处 `if style == LLM_STYLE_RESPONSES … else chat` 的二元分支都要过一遍
  （grep `LLM_STYLE_` 全仓）：落进 else 的 anthropic 会被当 chat 发错形状。
* allm.uya（异步腿）与 llm.uya（同步腿）必须走**同一个** payload 处理函数。
