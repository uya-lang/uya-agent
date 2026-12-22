# docs/anthropic-messages-spec.md — Anthropic Messages 线协议事实备忘

核查日期 2026-02，事实取自官方文档原文。**P** =
`https://platform.claude.com/docs/en/`，`[S1]` = **P** + `api/messages`，
映射见文末；标 **未证实** = 官方没明说。逐条核对
[支持设计文档 §1](anthropic-messages-support-design.md)。

## 1. 端点与必填头

* `POST {base}/v1/messages`；流式与非流式同一个 body，只靠 `stream` 区分；第一方
  base_url 惯例 `https://api.anthropic.com/v1` [S1]。
* `anthropic-version`：最新 `2026-10-21`（推荐）、`2023-06-01` 旧版；版本页说
  「必须发送」、参考页标 optional → 按必发实现 [S2][S1]。
* 用 `2026-10-21` 的代价：`temperature`/`top_p`/`top_k` **被移除**，传任一 → 每个
  模型都 400；`assistant` 消息里放 `document` 块 → 400 [S2]。
* 鉴权首选 `Authorization: Bearer <access token 或 Developer API key>`；`x-api-key`
  已降级为 **legacy 回退**，且 access token **不能**放进它 [S3]。`content-type` 必填。

## 2. 请求体字段

* `max_tokens` 必填、`minimum: 0`；`0` = 只预热 prompt cache 不生成（空 content +
  `stop_reason:"max_tokens"`）；带 `thinking` 时 `0` → 400 [S1][S13]。
* `system`：`string` 或 `TextBlockParam[]`；`messages` =
  `User|Assistant|SystemMessageParam` —— **`role:"system"` 也能进 messages**
  （中途系统消息，放在某个 user 轮之后）[S1][S15]。
* role **不要求交替**：连续的 user 或 assistant 由服务端合并成一轮；现行文档已无
  「首条必须 user」的说法 [S1]。
* 硬约束在**末条**：以 `assistant` 结尾即 prefill，Claude 4.6+ / Mythos Preview
  不支持 → 400 `The conversation must end with a user message.` [S4][S15]。
* `tool_result`：放进**紧跟**含 `tool_use` 的 assistant 消息的那条 user 消息，且必须
  排在 `content` 最前（文字块在其后），中间不得插消息；无 `tool`/`function` 角色 [S10]。
* `tools[]`：`{name, description?, input_schema}`；name 限 `^[a-zA-Z0-9_-]{1,128}
  $`；
  `input_schema.type` 必须是 `"object"` [S1]。
* `tool_choice`：`auto|any|tool{name}|none`；不支持 forced tool use 的模型 `any`/`tool`
  直接 400 [S1][S4]。
* `stop_sequences`：命中 → `stop_sequence` + 响应给出命中串；thinking 开时只在
  thinking 之外匹配 [S1][S12]。

## 3. thinking

* 四值 `adaptive|disabled|between_tools|enabled`；`enabled`+`budget_tokens` 是
  **已废弃**的 extended thinking：Claude 4.7+ 直接 400（让改用 `adaptive` +
  `output_config.effort`）；`enabled` 只剩 Mythos Preview 与 4.5 系 [S13][S4]。
* budget [S13]：`>=1024`（小 → 400）；`< max_tokens`（等于或大于 → 400）；开
  interleaving 时上限换成「上下文窗口」；budget 是目标、`max_tokens` 才是硬限。
* 冲突字段 [S13][S12]：`tool_choice` 只许 `auto`/`none`、`max_tokens:0` → 400、
  prefill 使该轮 thinking off。
* beta 头 `interleaved-thinking-2025-05-14` 现只对 extended thinking 的
  4.5/4.x/Sonnet 4.6 有意义；adaptive 模型**原生交错、不需要头** [S13]。
* **`display` 默认 `omitted`**（Claude 4.7+ 含全部 5.x）：thinking 块只流一个空串
  `thinking_delta` 再给 `signature_delta`；要看到思考文本必须显式
  `display:"summarized"`（与 `disabled`/`between_tools` 同发 → 400）[S7][S12]。
* 多轮回传 [S14][S4]：整条 assistant **原样**发回 = 正解；改动 / 重排 / 删掉一串里的
  **部分**块 → **400**（`thinking`/`redacted_thinking` blocks cannot be modified）；
  **全部**丢掉 → 不报错但丢掉推理；留 `thinking` 却删 `redacted_thinking` → 可能 400。
* 签名绑前缀：改了 `system`/`tools`/该块之前的内容 → 400「Invalid `signature` ...
  bound to a different conversation」；解法 = beta
  `thinking-binding-controls-2026-08-01` +
  `block_binding.prefix_mismatch_behavior:"drop_block"`，或剥掉其后所有块 [S4]。

## 4. fine-grained tool streaming（影响工具参数拼接）

* **已 stable**，开关是每工具字段 `eager_input_streaming: true`；beta 头
  `fine-grained-tool-streaming-2025-05-14` 是「把没设该字段的工具默认打开」的老口径，
  已被 per-tool 字段取代，且**不能**与 computer/browser toolset 同请求 [S9]。
* 不加（默认 buffered）：服务端把 `input` 每个 key/value **攒齐**再切成多个
  `input_json_delta` → 仍是合法 partial JSON，只是首块更慢；加了则不缓冲不校验，
  **拼出的串不保证合法 JSON**、`max_tokens` 截断会切一半 → parse 必须 guard [S9][S7]。
* 「前置 `{}` / 空白预填充」：文档只保证 (a) `content_block_start` 的 `input` 是占位
  空对象 `{}`（不是数据）、(b) 首个 `partial_json` 可为空串；未记载「不加 beta 会塞
  `{}`/空白前缀」→ **未证实** [S9][S7]。
* 契约 [S9]：start 时 `input_json=""` → 每个 delta `+= partial_json` → stop 时
  parse；**只在 `stop_reason=="tool_use"` 时执行工具**（strict 调用可能整块最后到齐、
  甚至**不发 `content_block_stop`**）[S7]。

## 5. SSE 事件词表

* **每个 data 载荷都自带 `"type"`**（每事件既用 SSE event 名、也在 data 里带同样的
  `type`）→ 「只看 data、不看 `event:` 行」有官方保证；`2023-06-01` 起事件全部具名、
  **没有** `data: [DONE]` [S7][S2]。
* 骨架：`message_start`（`message` 完整但 `content:[]`、`stop_reason:null`，`usage`
  带 input/cache_*）→ 若干（start → delta* → stop）→ **一个或多个** `message_delta`
  → `message_stop`；`ping` 可穿插；未知事件类型**必须优雅忽略** [S7][S1]。
* `content_block_start`：`index` + `content_block`（12 种：text、thinking、
  `redacted_thinking`、`tool_use{id,name,input:{}}`、server tool 结果等）[S1]。
* `content_block_delta`：`index` + `delta`；`delta` 恰好 5 种：`text_delta.text`、
  `input_json_delta.partial_json`、`thinking_delta.thinking`、
  `signature_delta.signature`、`citations_delta.citation` [S1]。
* `content_block_stop` 只有 `index`；`message_stop`/`ping` 无字段；`message_delta`：
  `delta{stop_reason,stop_sequence,stop_details}` + `usage`（**累计**）[S7][S1]。
* `error`：`error{type,message}`，**发生在 HTTP 200 之后**、无状态码可依据，判据只能
  是 `error.type`（再看 `error.details.error_code`）[S5][S4]。

## 6. stop_reason 全取值（现枚举 8 个，不是 6 个）

* `end_turn` 自然说完；`tool_use` 在调客户端工具 → 执行并回传；`stop_sequence`
  命中自定义串；`max_tokens` = 到了你的上限**或模型的上限** → **截断**、可续 [S6][S1]。
* `pause_turn`：server tool 循环撞迭代上限（默认 10 次/请求）→ **未完成**：把该响应的
  `content` 原样作为 assistant 消息发回、保持同样 `tools` [S6]。
* `refusal`：拒绝 → 读 `stop_details{type:"refusal",category,explanation}` [S6][S1]。
* `model_context_window_exceeded`：输出填满上下文 → **按截断处理** [S6][S11]；
  `schema_enforcement_failed`：输出没匹配上 schema → 丢弃、**不要**执行 tool_use [S6]。

## 7. usage 字段

* 完整 `Usage`（非流式响应与 `message_start.message.usage`）：`input_tokens`、
  `output_tokens`、`cache_creation_input_tokens`、`cache_read_input_tokens`、
  `cache_creation:{ephemeral_5m_input_tokens,ephemeral_1h_input_tokens}`、
  `server_tool_use`、`output_tokens_details.thinking_tokens`、`service_tier` [S1]。
* `message_delta.usage`：只有累计口径的 input/output/cache_*、
  `output_tokens_details`、`server_tool_use`；**没有** `cache_creation` 细分；除
  `output_tokens` 外都可能缺省 [S1]。
* **累计语义**（官方 Warning）：它是整条消息的累计值 → 字段级合并、值**覆盖**：
  `input_tokens` 留 `message_start` 的、`output_tokens` 取最后一次 delta，**绝不能相加**；
  总输入 = input + cache_creation + cache_read [S7][S1]。
* `usage.iterations[]` **只在响应示例里出现**、`Usage` 类型未列 → **未证实**，
  按可选字段读 [S16]。

## 8. 错误与重试

* 状态码 → `error.type`：400 `invalid_request_error`（花费上限也走 400）、
  401 `authentication_error`、402 `billing_error`、403 `permission_error`、
  404 `not_found_error`、409 `conflict_error`、413 `request_too_large`、
  429 `rate_limit_error`、500 `api_error`、504 `timeout_error`、529
    `overloaded_error`
  —— **文档没有 422**（422 来自 DeepSeek，见 §11）[S4]。
* 错误体 `{"type":"error","error":{"type":…,"message":…},"request_id":"req_…"}`
  —— 顶层另有 `request_id`（设计文档 §1.4 漏了）；部分错误另有
  `error.details.error_code` [S4]。
* 该重试 [S4]：先看响应头 `x-should-retry`；无该头时重试连接错误、超时与
  **408/409/429/500+**；有 `retry-after` 就等它给的秒数，否则 0.5–8 s 指数退避。
* 不该重试 [S4][S20]：400/401/402/403/404/413，以及**花费上限型的 429**（无
  `retry-after`、一直失败）→ 用 `error_code` 区分，别匹配 message 文案。
* 请求体上限 128 MB（超出 413）；>约 32K token 的思考建议走 batch 或流式避超时 [S4]。

## 9. 模型上限与上下文

* 现售代（Fable 5.2 / Opus 5.6 / Sonnet 5.6 / Haiku 5.5）：**1M 上下文 / 128K 输出**；
  Opus 4.6、Sonnet 4.6 亦 1M/128K；**Opus 4.5、Haiku 4.5 是 200K / 64K**；已退役的
  Sonnet 4.5、Sonnet 4 为 200K/64K，Opus 4.1/4 为 200K/32K [S8]。
* 超限 `max_tokens` 是 400 还是被夹？文档无「400」说法，且 stop_reason 释义写「到了你
  的上限**或模型的上限**」→ 读作服务端夹到模型上限；是否直接 400 **未证实** [S1][S6]。
* 输入本身超窗 → **400（"prompt is too long"）**，所有模型一致；`input + max_tokens`
  超窗在 4.5+ **照收**，撞到窗口以 `model_context_window_exceeded` 结束（更早模型要
  beta `model-context-window-exceeded-2025-08-26`）[S11]。
* SDK 坑（裸 HTTP 不受影响）：非流式 `max_tokens>21333` 时 Python/TS/Go/Ruby/Rust
  SDK 自己抛错，**API 无此规则** [S12]。
* sampling：`2026-10-21` 下三字段一律 400；`2023-06-01` 下 4.7+ 只接受 `temperature=1`、
  `top_p=0.99`（`top_k` 不接受），且同时带 temperature 与 top_p 时每个模型都 400 [S12]。

## 10. 图片块与 tool_result 形状

* 图片 `{type:"image", source:{type:"base64", media_type, data}}`（另有 `url`、
  `file`+`file_id`）；`media_type` 仅 jpeg/png/gif/webp [S1]。
* 限制 [S17]：单图 ≤ **8000×8000 px**、base64 后 ≤ **10 MB**（Bedrock 5 MB）；
  每请求 100 张（200K 上下文模型）/ 600 张（其余）；**>20 张**时启用更严边长帽（安全
  值每边 ≤3000 px，超了给 `invalid_request_error`）；`tool_result` 内嵌的图也计数。
* 超尺寸默认服务端 **downscale**（`transformations.oversized_image:"downsize"`），
  设 `"error"` 才 400；视觉 token = `⌈w/28⌉×⌈h/28⌉` [S1][S17]。
* `tool_result`：`{type, tool_use_id, content?, is_error?}`；`content` 可为字符串或
  块数组（text/image/document/search_result）；新字段 `status:"running|completed|
  failed"`（需 `wait_20261101` 工具）与 `is_error` **互斥**，`failed` 等价之 [S1][S10]。

## 11. 兼容端点差异

* **DeepSeek** `https://api.deepseek.com/anthropic` → `/v1/messages`（本仓
  `src/net/webx.uya` 的 `…/anthropic/v1` 等价）；`x-api-key` **或** Bearer 都吃；
  `claude-opus*`→`deepseek-v4-pro`、其它 `claude*`→`deepseek-flash`，不认识的非
  `claude` 名 → 400 [S18]。
* DeepSeek 字段差异 [S18]：`anthropic-version`/`anthropic-beta` **被忽略**；
  `max_tokens` 裸 HTTP 可省、实际帽随模型/思考/effort 且可能被抬高；`thinking` 只认
  `enabled`/`disabled`（`adaptive` 当 `enabled`）、**`budget_tokens` 忽略**；
  `temperature` 域 0–2（thinking 下固定 1.0）；`tools[]` **必须省略 `type`**（客户端工具
  给 `type:"custom"` → **422**）；`is_error` **忽略**；`redacted_thinking` 不支持。
* DeepSeek 流式（对我们最要紧）[S18]：正常事件带 event 名与 `data.type`、**不发**
  `data:[DONE]`；但等待生成超时**可能发一个既无 event 名、data 里也无顶层 `type` 的**
  `{"error":{"message":…}}` 帧然后断连 → 「只看 `data.type`」会**静默丢掉**它，必须补
  「有 `error` 无 `type`」这条腿；token 用最后一个 `message_delta.usage`。
* **Qwen / 阿里云百炼**：入口是给 Claude Code 用的
  `https://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/apps/anthropic`（另有
  token-plan、`coding-intl.dashscope` 变体），凭据走 **`ANTHROPIC_AUTH_TOKEN`
  （Bearer）**，模型名 `qwen*`；`qwen4-max` 1M 上下文、非思考下最大输出 131072；
  tools/signature 细节该页**未描述** → **未证实** [S19]。
* **OpenRouter** `https://openrouter.ai/api/v1/messages`：鉴权**只有** Bearer（无
  `x-api-key`）；称支持 text、image、PDF、tools、thinking，模型名用 catalog ID；
  是否要求 `anthropic-version`、是否回传 `signature` → **未证实** [S21]。
* **本地网关**（LiteLLM / new-api / claude-code-router）：本轮未核查 → **未证实**；别
  假设它们支持 thinking 回传或 `input_json_delta` 拼出合法 JSON。

## 12. 对本仓实现的结论（可执行清单）

1. 头：`content-type` + `anthropic-version` 必发；Bearer 一等公民、`x-api-key` 回退。
2. 版本显式决策：`2026-10-21` 禁 sampling、`2023-06-01` 兼容旧网关 → 默认旧值+开关。
3. `max_tokens` 必填、`system` 块数组、`input_schema.type=="object"`、工具名
   `^[a-zA-Z0-9_-]{1,128}$`：设计文档这四条照实现。
4. 别为「交替」做合并；守两条：末条不能是 prefill 式 assistant、`tool_result` 排最前。
5. 输出上限：现售代 128K、`Opus 4.5`/`Haiku 4.5` 才 64K；设计文档的 64000 只当保守常量。
6. 压缩阈值：输入超窗 = 400 "prompt is too long" 必须提前触发；`input+max_tokens`
   超窗在 4.5+ 不报错、回 `model_context_window_exceeded`。
7. `temperature`/`top_p`/`top_k`：默认一个都不发，且永不同时发后两者。
8. thinking：当前代发 `adaptive`（+ `output_config.effort`）才安全、发 `enabled` 会
   400；要看到思考文本必须带 `display:"summarized"`。
9. 多轮：整条 assistant 原样回传（含 signature）或一个 thinking 块都不留，别挑着删。
10. 工具参数：忽略 `content_block_start` 的 `input:{}` 占位；stop 时 parse 且容忍半截
    JSON；只在 `stop_reason=="tool_use"` 时执行工具。
11. 不发 fine-grained beta 头；要细粒度就在工具上加 `eager_input_streaming:true`。
12. SSE 补五件事：忽略未知类型、多个 `message_delta`、usage 累计覆盖（不相加）、
    兼容无 `type` 的裸 error 帧、没见 `message_stop` 即断开 = 可重试。
13. 补 `model_context_window_exceeded`（归截断）与 `schema_enforcement_failed`。
14. 重试：`x-should-retry` → `retry-after` → {408,409,429,500,504,529} 退避，
    4xx（除 429）不重试；日志带 `request_id`。
15. DeepSeek 腿：`budget_tokens`/`is_error`/`anthropic-version` 当忽略；`tools[].type`
    不塞 `"custom"`（422）。

### 设计文档 §1 需要修正（逐条）

* §1.1「不发 Bearer」→ **方向反了**：Bearer 首选、`x-api-key` 是 legacy 回退 [S3]。
* §1.1「`2023-06-01`」→ 那是**旧**稳定值，最新 `2026-10-21`；写死旧值要写明理由 [S2]。
* §1.2「第一条必须是 user」→ 改为「末条不能是 prefill 式 assistant」[S1][S4][S15]。
* §1.2「回传裸 thinking 会 400」→ 不准确：全部不回传不报错（只丢推理）；400 的是
  「改动 / 删部分 / 只删 `redacted_thinking`」[S14][S4]。
* §1.2「`temperature` 仅 >=0 才发」→ 新版本/新模型是纯 400 触发器，改「默认不发」[S12]。
* §1.2「输出夹到 64000」→ 现售代 **128K**，64K 只适用 Opus 4.5 / Haiku 4.5 [S8]。
* §1.3「usage 合并、不是覆盖」→ 字段级合并 + 累计值**覆盖**，**不得相加** [S7]。
* §1.3 表漏 `model_context_window_exceeded`、`schema_enforcement_failed`、
  `citations_delta`；未说未知 `delta.type` 要忽略 [S1][S6]。
* §1.3「`signature_delta` 忽略」→ 要多轮思考回传就必须存 signature 并原样回传 [S14]。
* §1.4 补 `request_id`/`error_code`；集合里没有 422；重试先看 `x-should-retry` [S4]。

## 来源

`[Sn]` = **P** + 路径；URL 一律省略 `https://` 前缀。

* S1 `api/messages` · S2 `api/versioning` · S3 `api/overview` · S4 `api/errors`
* S5 `api/handle-errors` · S20 `api/rate-limits`
* S6 `build-with-claude/handling-stop-reasons`
* S7 `build-with-claude/streaming` · S8 `about-claude/models/overview`
* S11 `build-with-claude/context-windows` · S17 `build-with-claude/vision`
* S16 `build-with-claude/prompt-caching`
* S15 `build-with-claude/working-with-messages`
* S9 `agents-and-tools/tool-use/fine-grained-tool-streaming`
* S10 `agents-and-tools/tool-use/handle-tool-calls`
* S12 `build-with-claude/thinking/reference/configuration`
* S13 `build-with-claude/extended-thinking/reference`
* S14 `build-with-claude/thinking/reference/tool-use`
* S22 `manage-claude/authentication`
* S18 api-docs.deepseek.com/guides/anthropic_api
* S19 www.alibabacloud.com/help/en/model-studio/claude-code
* S21 openrouter.ai/docs/api/api-reference/anthropic-messages/create-a-message
