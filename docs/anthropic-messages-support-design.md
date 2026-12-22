# docs/anthropic-messages-support-design.md — 接入 Anthropic Messages 线协议（claude）

状态：设计中（2026-02）。负责人：monitor 会话 ca226187。
**§1 已按 [anthropic-messages-spec.md](anthropic-messages-spec.md) 的核查修订**
（该文档 §12 与其「设计文档 §1 需要修正」逐条）。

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
发送（只**收** thinking_delta / signature 并留存）；MCP 之外的 server tools；
`count_tokens`；fine-grained-tool-streaming beta 头。

**存量不动**：默认协议仍是 responses + 一次性协商；没写 anthropic 的请求与解析逐字节不变。

## 1. 协议事实（实现照这个来）

### 1.1 端点与头
* 端点 `POST {base_url}/messages`：`llm_endpoint_path(LLM_STYLE_ANTHROPIC)` 返回
  `"messages"`；base_url 惯例以 `/v1` 结尾（Anthropic 是 `api.anthropic.com/v1`、
  OpenRouter 是 `/api/v1`、DeepSeek 是 `/anthropic/v1`）。
  **防呆**：base_url 已以 `/messages` 结尾时不再追加（避免 `/v1/messages/messages`）。
* 头：**`Authorization: Bearer` 是一等公民**（OpenRouter 只认 Bearer、阿里云百炼走
  `ANTHROPIC_AUTH_TOKEN`），`x-api-key` 是 legacy 回退；默认发 Bearer，
  `UYA_AGENT_ANTHROPIC_AUTH=x-api-key` 切旧口径。`anthropic-version` 默认 **`2023-06-01`**
  （最新稳定值 `2026-10-21` 会禁用 sampling 字段，旧网关只认旧值），可用
  `UYA_AGENT_ANTHROPIC_VERSION` 覆盖。Content-Type / Accept / 会话身份头
  （x-deepseek-harness-session-id、Session-Id、x-uya-subagent）照旧发。
* 凭据来源链：`ANTHROPIC_API_KEY` → `ANTHROPIC_AUTH_TOKEN` → settings.yaml 的
  `apiKeyEnv` → cfg.api_key。base_url：用户显式给过就不动；没给且选了 anthropic
  → `https://api.anthropic.com/v1`（显式优先纪律不变）。

### 1.2 请求体（流式与非流式同形）
```
{"model":…,"max_tokens":…,"system":[{type:text,text:…}],"messages":[…],
 "tools":[{"name","description","input_schema"}],"stream":true}
```
* `system`：History 的 ROLE_SYSTEM 收进顶层 `system`（块数组）。
* ROLE_USER → `{"role":"user","content":[{type:text,…},图片块…]}`；
  图片 = `{"type":"image","source":{"type":"base64","media_type":…,"data":…}}`
  （media_type 仅 jpeg/png/gif/webp）。
* ROLE_ASSISTANT_CALLS 的 extra（OpenAI tool_calls JSON）→ 同一条 assistant 消息里的
  `{"type":"tool_use","id":…,"name":…,"input":<arguments parse 后的 JSON>}`；
  arguments 为空/解析失败 → `input: {}`。
* ROLE_TOOL → **user** 消息里的
  `{"type":"tool_result","tool_use_id":<extra>,"content":[{type:text,text:…}]}`；
  **连续 ROLE_TOOL 合并成一条 user 消息**，且 tool_result 块排在同条 content **最前**。
* 不要求「首条必须是 user」（那是 prefill 语义）；守两条即可：**末条不能是空的
  assistant prefill**、tool_result 不被拆散。
* **思考**：默认一个 thinking 块都不回传（整条丢干净；「改一部分/只删
  `redacted_thinking`」才是 400 的那条路）。要回传必须连 `signature` 一起原样带回。
* `max_tokens` 必填：显式配置原样发；未配置时按模型能力夹（现售代 **128K**，
  Opus 4.5 / Haiku 4.5 才 64K；`64000` 只当**保守常量**，真帽走目录的 `maxTokens`），
  仍过 `clamp_output_to_window`。
* `temperature` / `top_p` / `top_k`：**Anthropic 腿一个都不发**（新版本+新模型上是纯 400
  触发器，top_p 与 top_k 还从不同时接受）；cfg.temperature 只作用于 OpenAI 两腿。
* 不发 reasoning_effort / store / stream_options / metadata.session_id。
* **思考档位（定稿）**：请求侧**默认不发 `thinking` 字段** —— 现售代 Claude 走自适应
  思考，发 `{"type":"enabled","budget_tokens":…}` 在新版本上是 400 触发器，而 DeepSeek
  忽略 budget。代价是**看不到思考文本**（不发 `display:"summarized"` 时 thinking_delta
  恒为空串），这是**有意**的：本仓 `show_reasoning` 在 claude 路线上显示为空属正常。
  留存 signature/思考块的回传口子留给后续（P2 不实现，只留 TODO 注释与解析侧字段）。
* 工具表：`name` 匹配 `^[a-zA-Z0-9_-]{1,128}$`，`input_schema` 顶层必须
  `{"type":"object",…}`；**DeepSeek 腿 `tools[]` 不许带 `type` 字段**（给了 422）。

### 1.3 SSE 解析（只看 data 的 "type"，不看 event: 行 —— SseReader 不用改）
| data.type | 处理 |
|---|---|
| message_start | usage.input_tokens / cache_read_input_tokens / cache_creation_input_tokens 记账 |
| content_block_start | content_block.type = text / tool_use{id,name}（`input:{}` 占位**忽略**）/ thinking；按 index 开槽（llm_slot 同语义） |
| content_block_delta | text_delta→正文；input_json_delta→参数分片拼接（partial_json 原文）；thinking_delta→思考；signature_delta→**存下**；未知类型（含 citations_delta）忽略 |
| content_block_stop / ping | 忽略（此处可 parse 参数，**容忍半截 JSON**） |
| message_delta | delta.stop_reason + 累计 usage（**可出现多次**） |
| message_stop | 终局：置 saw_done |
| error | 终局错误：finish=LLM_FINISH_ERROR，message 进 err_text |
| 顶层无 `type` 但带 `error` | 同样按错误处理 —— DeepSeek 超时就发这种裸帧，漏了会静默吞错 |

* stop_reason 映射：`end_turn|stop_sequence`→STOP；`tool_use`→TOOL_CALLS（**只有**
  stop_reason 真是 tool_use 才按工具调用收口）；`max_tokens|
  model_context_window_exceeded`→MAX_TOKENS（截断）；`refusal|pause_turn`→STOP（refusal 记日志）；
  `schema_enforcement_failed`→错误。
* **usage 是累计值**：字段级合并、后到者**覆盖**，**绝不相加**。
* 没见 `message_stop` 就断开 = 截断：`saw_done=false` ⇒ `error.LlmStreamClosed`（可重试）。

### 1.4 非流式与错误体
* `{"content":[blocks],"stop_reason":…,"usage":{input_tokens,output_tokens,
  cache_read_input_tokens,cache_creation_input_tokens,iterations?}}`
  → `anthropic_out_from_nonstream`（对齐 chat_out_from_nonstream 的语义）。
* 错误体 `{"type":"error","error":{"type":…,"message":…}}`，type 取值含
  `invalid_request_error` / `authentication_error` / `permission_error` /
  `not_found_error` / `request_too_large` / `rate_limit_error` / `api_error` /
  `overloaded_error`；诊断里带上 `request-id` 头。
* 重试判据优先级：响应头 **`x-should-retry`** → `retry-after` → 状态码
  {408,409,429,500,504,529}；其余 4xx（含 **422**/400/401）不重试。体内错误帧认
  `error.type`：overloaded_error / rate_limit_error / api_error / timeout 瞬时，
  invalid_request_error 不瞬时。

## 2. 代码落点与文件所有权

| 阶段 | 工人 | 拥有的文件 |
|---|---|---|
| P1 | W0 协议备忘 | **新** docs/anthropic-messages-spec.md（带出处的核查，§12 是结论） |
| P1 | W1 net 核心 | src/net/llm.uya（`LLM_STYLE_ANTHROPIC=2`、name/endpoint 映射、stream 分派、按需导出私有助手；逼近 2000 行就把 responses 一族**纯搬移**到 src/net/llm_resp.uya）；**新** src/net/llm_anth.uya（SSE + 非流式解析）；src/net/allm.uya（异步腿分派，同一处理函数）；**新** src/selftest/st_anthropic.uya（纯解析用例，导出 `anth_round()`）；src/selftest/selftest.uya（接一行调用）；Makefile（SRC 两行） |
| P2 | W2 请求构建 | **新** src/agent/ag_anth_req.uya（build_anthropic_request + 头 + 工具表转换 + 思考/签名回传口子）；src/agent/ag_tools_schema.uya（build_model_request 分派、build_headers 的 anthropic 分支）；st_anthropic.uya 追加构建用例（在 anth_round 内部串）；Makefile 若新增文件才动 SRC |
| P2 | W3 配置与文档 | src/agent/ag_config.uya、src/agent/agent.uya、src/agent/ag_interactive_tasks.uya、src/agent/ag_worktree.uya(帮助文本)、src/session/dshcfg.uya、src/selftest/st_responses.uya(:1344 改期望)、DESIGN.md §4.8、README.md/README.en.md |
| P3 | W4 端到端 | src/selftest/st_mock_server.uya（LLM 腿 /messages：请求体含 `web_search_20250305` 才走 web_search 腿，否则按 anthropic LLM 响应）、src/selftest/selftest.uya（anth 回合接线）、src/agent/ag_request_stream.uya（agent_parse_nonstream 分派 + 体内错误提取 + x-should-retry）、src/net/retryx.uya（error.type 这条腿）、Makefile（`e2e-anthropic` 目标并挂进 selftest） |

## 3. 验收命令（每阶段）

```bash
make check          # 类型检查
make build          # 清缓存编译
make selftest-fast  # 快速回归
make lint-size      # AGENTS.md 三条硬指标
make doc-cover      # 文件头四行 + 每函数注释
# P3 结束后全量：
make selftest
```

编码纪律：AGENTS.md 三条（文件 ≤2000 行、函数 ≤100 行、行宽 ≤80 Unicode 码点，
不可断字面量上方写 `// 行宽豁免：理由`）；新文件第 1 行是路径注释 + 头四段
（本文件 / 不变量 / 依赖 / 命名）。

## 4. 风险与已知坑
* st_mock_server.uya:220 的 `/messages` 分支现在是 web_search 的 provider 请求；
  anthropic LLM 请求也打 `/messages`，必须按请求体分流（见 §2 P3）。
* st_responses.uya:1344 现在断言 `api: anthropic` **不被**识别 → W3 改成识别
  anthropic-messages（src_api=1 落 cfg.api_style）。
* `api_may_negotiate` / `api_style_now`：anthropic 是显式协议，永不参与 404 协商回退。
* 每处 `if style == LLM_STYLE_RESPONSES … else chat` 的二元分支都要过一遍
  （grep `LLM_STYLE_` 全仓）：落进 else 的 anthropic 会被当 chat 发错形状。
* allm.uya（异步腿）与 llm.uya（同步腿）必须走**同一个** payload 处理函数。
* 网关差异比 Anthropic 官方更多（DeepSeek 忽略 anthropic-version/budget_tokens/is_error，
  还会发裸 error 帧）：解析层要「宽松收、严格判」，请求层要「少发字段」。
* 压缩/剪枝路径（compact.uya）与标题侧路（ag_title_prompt.uya）复用
  build_model_request，anthropic 分支必须同样可用，否则压缩在 claude 路线上必炸。

## 5. P3-W4 工作单（P2 合入后照这张表开工）

行号来自 P1 已合入后的父分支，动手前先 grep 确认。**只列必须做且尚未做的**：

| # | 落点 | 要做的事 | 判据 |
|---|---|---|---|
| W4-1 | `src/selftest/st_mock_server.uya:221` | `/messages` 现在整段判成 web_search 的 provider 请求（体里没有 `web_search_20250305` 就 verdict=93）。按**请求体**分流：含 `web_search_20250305` 才走搜索腿（原逻辑一字不改），否则走新的 LLM 腿（发 Anthropic SSE 脚本帧） | 既有轮号断言整批不错位（搜索腿**不占** chat 轮次；LLM 腿占轮次） |
| W4-1b | `src/selftest/st_mock_server.uya:244` 的 `mock_next` | **非流式腿必须自带分支**：`mock_next` 只走 `mock_wait_turn(300000000)`（300 秒）等 chat 轮次，而 `/messages` 的 LLM 腿不占 chat 轮 ⇒ 非流式请求直接超时。加一条独立 canned 分支（现成例：:419 的 `mock_next_tool_message`） | `--no-stream` 端到端腿不超时 |
| W4-2 | canned 回复放 `st_mock_server.uya`（别放 `st_read_window.uya:744` —— 它已 1997 行，别推过 2000；`mock_send_messages` 是 web_search 的 provider 响应，不改） | 补一条 anthropic 形状的 canned 回复（text + tool_use + thinking + signature），交给 W4-3 用 | 单测可脱网跑 |
| W4-3 | `src/selftest/selftest.uya:939-977` 的 `round_run_api` 族（定义在 `st_read_window.uya:936`） | 新增 style=2 的端到端腿：完整回合（assistant→tool_result→assistant）、`--no-stream` 两条都要（新增 mock_mode 号）。**只新增调用**，`selftest.uya:899` 的 default-api 腿与既有轮次不许动 | `make selftest-fast` 绿 |
| W4-4 | `src/agent/ag_request_stream.uya:2318` `agent_parse_nonstream` | 加第三分支 → `anthropic_out_from_nonstream`（现落 else 走 chat，成功的回复被判 `AGENT_PROTO`） | `--no-stream` 下 claude 路线出正文 |
| W4-5 | `src/agent/ag_request_stream.uya:1286` | `h.style == 0 ? '0' : '1'` 的二元打印改成三分支（或直接印十进制），否则诊断里 anthropic 显示成 responses | 打印与 `--print-config` 一致 |
| W4-6 | `src/net/retryx.uya:170`/`:266` | 重试集合补 **409**；body code 补 `rate_limit_error`；`invalid_request_error` 与 4xx（含 422/400/401）**不重试** | 单测：429/529 重试、422 不重试 |
| W4-7 | `src/net/httpc.uya:2929` 附近 | 提取 **`x-should-retry`** 响应头，优先级排在状态码与 `retry-after` 之前（Anthropic 官方语义）；`retry-after` 已支持 | 头部 `x-should-retry: false` + 5xx ⇒ 不重试 |
| W4-8 | `Makefile`（`e2e-api`:2381 / `selftest`:571） | 加 `e2e-anthropic` 目标并挂进 `selftest`（**只新增**，旧 grep 串一个都不改） | `make e2e-anthropic` 单独可跑 |
| W4-9 | 侧路复跑（不改码） | 压缩（`ag_worktree.uya:713`）、标题（`ag_title_prompt.uya:190`）、子代理（`deleg.uya:849` + `websrv.uya:527` env）三条侧路在 style=2 下各跑一次 | 全量 `make selftest` 绿 |
| W4-10 | `src/agent/ag_oc_route.uya:420-470` | 反应式改路后**验证** `/messages` 后缀仍正确（判据本身不许动，见审计 §5） | 改路腿的 URL 断言 |

红线（审计 §5 的「不许动」族在 P3 依旧成立）：`api_may_negotiate`
（`ag_config.uya:553`）已经保证显式协议永不协商，**不许为「让 claude 也回退」
放宽**；`ag_oc_route.uya:770` 的 429 降级判据 `style != CHAT ⇒ false` 保持原样；
`net/webx.uya` 的 provider 搜索腿与 `llm_anth.uya` 只共用 HTTP 客户端，不合流。

P3 收尾即全量验收：`make check build selftest lint-size doc-cover` 五条全绿后，
由固定验收工人把 W4 树合入，再 `worktree finish` 合回 main。

**W4 落地记录（实测）**：W4A（运行时）与 W4B（端到端）分两棵树并行做完，
W4A 先合（`bde12a1`），W4B 后合（`91e7f45`）。合体后 8 条基础检查全绿，但
`UYA_SELFTEST_ANTHROPIC_ONLY=1` 唯一红点：`selftest[anthropic-compact] FAIL: mock
server verdict 3`（压缩未产出 checkpoint；全量亦 `false: x19`）。根因已定位为
**测试进程全局状态泄漏**：`round_run_api` 每轮不复位 `g_last_prompt_tokens` /
`cmp_last_compact_step` / `cmp_last_compact_pressure` / `cmp_growth_base_tokens`；
anthropic canned 回复带 usage（100+40=140）而 responses 不带（0 → 走字节估算），
于是 anthropic-compact 的 pressure=140 < `cmp_pressure_limit(200)=160`，且 x16 的
`cmp_last_compact_step=1` 在 x19（step=1）撞上 cooldown 2 步闸门 →
`cmp_should_compact_ctx` 直接 false。修法：`round_run_api` 每轮复位上述四枚全局
（测试侧、不改生产判据）。`UYA_SELFTEST_ANTHROPIC_ONLY=1` 是 W4B 新加的调试入口
（只跑 anthropic 那几轮），别把它当 selftest-fast 的替代。W4B 实测：mock 的
mode 54/55/56/57/58 分别覆盖流式完整回合、非流式、压缩、子代理、标题五条腿；
`/messages` 的 LLM 腿占 chat 轮次、搜索腿不占。

## 6. 实现期发现的坑（P1/P2 落地时确认，后续工人照此）
* `--dry-run`（`src/agent/ag_request_stream.uya:3491` `agent_dry_run`）会打印
  **整条请求体**（转义后）与 `api=<style>`；只有 `src_api == API_SRC_DEFAULT`
  才印 `negotiable`。所以 dry-run 输出可以直接当请求形状的验收凭据，且
  anthropic 腿的输出里**不应出现** `negotiable`。
* 同步腿 `llm_chat_style`（`src/net/llm.uya:1648`）与异步腿 `allm_stream_style`
  （`src/net/allm.uya:207`）在流没见到终局事件（anthropic 缺 `message_stop`）时
  都返回 `error.LlmStreamClosed`（可重试的截断）。
* 模型侧行为（非本仓缺陷，记录以免误判回归）：DeepSeek 的 anthropic 腿**不校验**
  `max_tokens`，会把输出长度封顶在 `model_max_output_tokens`（实测 60000，而非
  请求里的 8192），随后正常发 `message_delta`/`message_stop`；思考文本在
  `thinking_enabled=true` 下才有，且**不返回 signature**（⇒ 无法多轮成对回传）。
* 端点探测的判据是 404/405/501 触发协商回退 chat；anthropic 是显式协议，
  **永不参与**，所以任何「claude 端点返回 404 后回退 chat」的现象都是配置漏了
  `--api`/`api:` 声明，不是解析层问题。

## 7. 变更记录（按时间）
| 阶段 | 提交 | 内容 |
|---|---|---|
| P0 | `99d8cb2`→`1fddb17` | 设计稿 + 协议事实核查（`docs/anthropic-messages-spec.md`） |
| P1 | `e378c21` | 解析层：`LLM_STYLE_ANTHROPIC` + `llm_anth.uya` + 双路分派 + 15 条自测 |
| P1 | `6137399` | 分支点审计（`docs/anthropic-style-branch-audit.md`） |
| P2 | `7bda7cd` | 配置入口/凭据链/诊断/补全表/`e2e-api` anthropic 腿/DESIGN+README |
| P2 | `0473d04` | 请求侧：`ag_anth_req.uya` + `build_model_request`/`build_headers`/`api_url_into` + 8 条用例 |
| P3 | `6edc482` | 运行时：非流式分派 + style 三分 + retryx 409/`rate_limit_error` + `x-should-retry` |
| P3 | `91e7f45` | 端到端：mock `/messages` 分流 + `anthropic-nostream` + `e2e-anthropic` + 侧路 |
| P3 fix | 进行中 | `round_run_api` 每轮复位压缩全局 → 修 `anthropic-compact` verdict 3 |
