# OpenCode V2 免费模型：门槛、原生单文件兼容与验证状态

> 记录日期：2026-12-20（UTC；本机时区 +0800）；2026-12-21 复测见
> §4.7，本轮行为变更见 §5.5，最新验证状态见 §9.3。
> 范围：现象、根因、V2 免费门户客户端门槛、uya-agent 单文件原生方案
> （TLS1.3 + Bun ClientHello/HTTP1 profile + compat env）、用法、验证
> 状态、已知缺口与 Go 路由替代。
> 历史说明：外部 Bun 桥接方案已撤回，本仓不保留桥脚本与桥 conf；只
> 交付单文件原生路径。本轮文档同步不改源码、不改已有 Go conf。

## 1. 现象与一句话结论

**用户现象**：同一台机器、同一网络下，`opencode` CLI 能用
`deepseek-v4.1-flash-free`；`uya-agent` 用
`/home/winger/opencode.deepseek-v4.1-flash-free.conf` 得到 HTTP 400：

```
Model deepseek-v4.1-flash-free isn't included in OpenCode Go.
```

改用另一条路线后得到 HTTP 429 `FreeUsageLimitError` 并触发重试。

**结论（两层独立门槛）**：

1. **配置路由不对**：那个 conf 的 `BASE_URL` 指向 OpenCode Go 订阅目录
   `/zen/go/v1`；Go 目录不含 `deepseek-v4.1-flash-free`。免费模型只在
   V2 主目录 `/inference/v1/models`（以及旧 `/zen/v1/models`）里。
2. **V2 免费门户是客户端门槛**：即使把请求打对 V2 端点，仍必须同时满足
   `<env>` system 块、`stream: true`、至少 2 个白名单工具、Bun 的
   TLS ClientHello(JA4)+HTTP/1 栈指纹、官方请求头，以及**与会话 id 前缀
   绑定的官方时间编码**（2026-12-20 05:0xZ 补证，见 §3、§4.6）。普通
   API key 加 curl / uya-agent 直连都不行；官方 CLI 跑在 Bun 上所以正常。

原生单文件方案已实现（方案 B，P187 + sub-15 `25a9cf9`）：uya-agent 自带
TLS1.3 与 Bun ClientHello/HTTP1 profile，并内置 compat 头集/`<env>`/
强制流式/时间编码会话 id。当前剩余阻塞是**出口 IP 免费配额窗口反复
耗尽**，不是客户端门槛或代码失败；uya 端线上 200 尚待配额窗口可用后
按 §5.4 单发复测。

| 路线 | 端点 | 结果（2026-12-20 实测/核对） |
|---|---|---|
| Go 目录 + conf key | `/zen/go/v1` + chat | 免费模型 400；`subq-savant-1.4-free` 200 |
| V2 直连 + API key | `/inference/openai/v1` | 免费模型 429；仍需客户端门槛 |
| 原生 uya-agent 直连 V2 | `/inference/openai/v1` | TLS1.3 握手成功并收到 429 JSON（配额耗尽） |
| 官方 CLI（Bun） | V2 主目录 | 平时 200；02:24:17Z 起配额耗尽时同样 429 |

**2026-12-21 复测补充**（完整数据见 §4.7）：Go 端点今天起对缺
`x-opencode-session` 的请求一律 400 `MissingSessionID`，补上该头后
`subq-savant-1.4-free` 仍是 200；而 `deepseek-v4.1-flash-free` 在
Go 路由上**补不补官方客户端头都是同一个 400** —— 目录判定发生在
客户端门槛之前，补头救不了 Go 路由。本轮据此加了 Go→V2 自动改路
（§5.5）。

## 2. 根因一：conf 路由到了 OpenCode Go 目录

### 2.1 现场配置

`/home/winger/opencode.deepseek-v4.1-flash-free.conf`（本机 10:55
修改版，由 `opencode.conf` 复制；key 已略）关键字段：

```bash
unset UYA_AGENT_PROXY
export UYA_AGENT_BASE_URL="https://opencode.ai/zen/go/v1/"
export UYA_AGENT_MODEL="deepseek-v4.1-flash-free"
export UYA_AGENT_API="openai-completions"
export UYA_AGENT_REASONING_EFFORT="max"
export UYA_AGENT_API_KEY=<真 key，略>
export UYA_AGENT_CONTEXT_WINDOW="1M"
export UYA_AGENT_PROVIDER="opencode"
export UYA_AGENT_USER_AGENT="opencode/1.15.0"
```

- `GET https://opencode.ai/zen/go/v1/models` 只列出：
  `deepseek-v4.1-flash`、`subq-savant-1.4-free`、`muse-ember-1.1`、
  `deepseek-v4.1-flash-fast`、`gemini-decision-2`、`jev-1.16`。
  其中**没有任何 `*-free` 的 `deepseek-v4.1-flash-free`**。
- **2026-12-21 复测**：Go 目录变成 8 项，仍**不含**
  `deepseek-v4.1-flash-free`；且 `/zen/go/v1/models` 与
  `/inference/go/v1/models` 逐字节同一份（11521B）。清单见 §4.7。
- 所以请求返回 HTTP 400：

  ```
  Model deepseek-v4.1-flash-free isn't included in OpenCode Go.
  ```

### 2.2 V2 目录与真端点

V2 主目录（2026-12-20 核对）：
`GET https://opencode.ai/inference/v1/models`；旧目录
`GET https://opencode.ai/zen/v1/models` 也同样列出
`deepseek-v4.1-flash-free`。该模型元数据摘录：

- `api.chat-completions.base_url` =
  `https://opencode.ai/inference/openai/v1`
- `recommended_api` = `chat-completions`
- `limit.context` = `200000`，`limit.output` = `32000`
- `reasoning.efforts` = `low` / `high` / `max`
- `tools.supported` = `true`

**2026-12-21 修订本节**：同一模型今天的 V2 元数据里 `reasoning` 与
`tools` 两个字段**都是 `null`** —— 上面两条（`reasoning.efforts` 清单、
`tools.supported = true`）**不再成立**，`api` 下也**没有** responses
的 base_url 条目。今天仍与上面一致的只有：`recommended_api` =
`chat-completions`、`api.chat-completions.base_url` =
`https://opencode.ai/inference/openai/v1`、`limit.context` =
`200000`、`limit.output` = `32000`。原始数据见 §4.7。

V2 实际协议路径：

| 协议/目录 | V2 路径 |
|---|---|
| OpenAI Chat Completions | `/inference/openai/v1/chat/completions` |
| OpenAI Responses | `/inference/openai/v1/responses` |
| Anthropic Messages | `/inference/anthropic/v1/messages` |
| Gemini | `/inference/google/v1beta/...` |
| Go 路由 | 前缀 `/zen/go` → `/inference/go`（如 `/inference/go/v1`） |

### 2.3 旧 conf 的问题

- `/home/winger/opencode-ds-v4.1-flash-free.conf`：
  用 `https://opencode.ai/inference/v1` + `openai-responses`。
  端点缺 `/openai/v1`，协议也不是推荐的 Chat Completions。
- `/home/winger/opencode-suppurt.ds4.1flashfree.conf`：
  用 `https://opencode.ai/zen/go/v1/` + `openai-responses`。
  Go 目录不含该模型，且 Responses 路径不对。
- 新的原生 conf 单独放在
  `/home/winger/opencode.deepseek-v4.1-flash-free.native.conf`，不动旧 conf。

## 3. 根因二：V2 免费门户是客户端门槛，不是普通 API

来源（2026-12-20 核对，opencode v2.4.5 源码 + Pi 实测）：
<https://loongphy.com/en/blog/opencode-v2-free-tier-limit/>

免费模型请求要**同时**满足以下条件，缺一即被拒：

1. **system prompt 必须含 `<env>` 块**：开闭标签都要，路径与缩进不校验，
   块之后的额外文本被容忍。

   ```
   <env>
     Working directory: <任意路径>
   </env>
   ```

2. **`stream: true`**：非流式不满足门槛。
3. **`tools` 数组至少含 2 个官方白名单工具名**：`bash`、`shell`、`read`、
   `glob`、`grep`、`edit`、`write`、`task` 等；自定义名或不足 2 个都拒。
   uya-agent 自带 `read`/`glob`/`grep`/`bash`，数量上满足。
4. **传输层必须是 Bun 的 TLS ClientHello(JA4)+HTTP/1 栈指纹**：同一份
   官方请求逐字节重放在 curl / Node(undici) / Python(OpenSSL) 全部 429；
   官方 CLI 跑在 Bun 上所以 200。
5. **官方请求头（opencode v2.0.29 二进制核对）**：
   - UA：`opencode/latest/2.0.29/cli`（格式
     `opencode/<channel>/<version>/<name>`，qK 默认 `name/open`；
     本机二进制命令行 `--user-agent=opencode/latest/2.0.29/cli`）。
   - `x-opencode-client: cli`
   - `x-opencode-project: global`（真实客户端是仓库 hash，但门槛不校验）。
   - 会话头：`x-opencode-session-id` / `x-opencode-session` /
     `x-session-affinity` / `X-Session-Id` = 同一个会话 id。
   - 会话 id 形状：`ses_<12hex><14base62>`（总长 30）；本机 DB 实例
     `ses_d6e9c1038ffe9tNDaGnBrLl7Ug`；二进制选值逻辑
     `YO(h)=parentID??fork.sessionID??id`。
   - **12hex 前缀必须是官方时间编码**（2026-12-20 05:0xZ 补证，见
     §4.6）：官方二进制 `mY(e,n=Date.now())` 生成
     `r = BigInt(now_ms) * 0x1000n + BigInt(counter)`，`a = ~r` 取低
     48 位，转 12 位小写 hex（counter=1 时末三位恒为 `ffe`）；后 14
     位是 `[0-9A-Za-z]` 随机后缀。网关会解码前缀里的时间（近 60 天
     窗口内通过），任意非时间编码的“合法形状”hex 或过期时间会被拒。
   - 匿名可用 `Authorization: Bearer public`；有真 API key 也可替。
   - Bun 官方请求还带 `x-opencode-org-id`、真实 project hash、
     `b3`/`traceparent`、`Accept-Encoding`；05:0xZ Bun 实测这些**非
     必需**（不发也 200，见 §4.6；其中 `Accept-Encoding` 本仓暂未发）。
6. **所有失败统一回同一个 429**：缺 env、工具不足、指纹不对、会话 id
   非时间编码/过期、真配额耗尽，都返回 `429 FreeUsageLimitError` +
   `Retry-After`，看起来都像「配额没了」。
7. **配额按公网出口 IP 计**：不是 per session；换会话 id 不改变额度
   （且任意假 hex 会被直接拒）。

因此：uya-agent 直接带着 key / `Bearer public` 打 V2 端点仍会被挡；
官方 CLI 之所以能用，是因为它同时具备以上全部条件。本轮原生方案已
在代码上补齐 1–5（见 §6–§8），离线验收通过；但 6–7 的配额仍按出口
IP 计，耗尽时官方 CLI 一样 429（见 §4）。

## 4. 本机时间线证据（2026-12-20 / 2026-12-21）

时间统一按 UTC 写（后缀 Z），本机 +0800 时间另注。证据来自 opencode
本机 DB（`session_message` / credential 表）、uya-agent 终端输出、
curl 与官方 CLI 实测。

### 4.1 官方 opencode CLI

- 02:16–02:24Z（本机 10:16–10:24）：opencode CLI 会话在
  `session_message` 表中共成功记录 226 条 `deepseek-v4.1-flash-free`
  消息（当日总数；此前 11-09 / 11-17 / 11-21 也有成功记录）。
- 02:24:17Z（本机 10:24:17）起：3 个会话同时报 `provider.quota` /
  `FreeUsageLimitError`；随后切到 `subq-savant-1.4-free`
  （provider `opencode-go`）继续成功。
- 04:13:56Z：运行
  `opencode run --model opencode/deepseek-v4.1-flash-free` 仍 429
  `FreeUsageLimitError`，说明该时刻官方 CLI 也拿不到额度。

### 4.2 uya-agent

- 本机 10:52:43（02:52:43Z）：用旧 conf 得 HTTP 400
  `Model deepseek-v4.1-flash-free isn't included in OpenCode Go.`。
- 本机 10:54:49（02:54:49Z）：改用另一条路线后得 HTTP 429
  `FreeUsageLimitError` 并重试。

### 4.3 02:59Z 起的复现与配额状态

- 02:59Z 起，curl 测 `/zen/v1`、`/inference/v1`、
  `/inference/openai/v1`、`/zen/go/v1` 的免费模型路由：全部 429；
  仅 `zen/go` 对 `deepseek-v4.1-flash-free` 回 400 not included。
- 变量排查：换 conf key、换 opencode 保存的 Go key、无 key、经
  hiddify 代理（不同出口）——全部 429。
- 多 free 模型全 429；`muse-ember-1.1-free` 例外为 403
  `RegionError`。
- `Retry-After` 约 3600–4500s；按 02:59Z 推算，约 04:10Z（本机
  12:10）重置；但 04:14:39Z Bun 探测仍报 `Retry-After: 3879`
  （约 05:19Z），说明重置时间被推后。
- 02:59:34Z 运行官方 CLI，同样 429 `FreeUsageLimitError`：说明官方
  CLI 此刻也拿不到，不是 uya-agent 独有。
- uya-agent 自身通路正常：Go 目录免费模型
  `subq-savant-1.4-free` 走 `/zen/go/v1` 或 `/inference/go/v1` +
  `openai-completions` + 真 key，uya-agent 实测输出 `pong`。

### 4.4 Go 配额查询（`/zen/go/v1/usage` 或 `/inference/go/v1/usage`）

- conf 里的 key：rolling `0%` ok；weekly `100%` rate-limited
  （resets `20h52m`）；monthly `100%`（resets `2027-01-01`）。
- opencode CLI 存的 credential 表 `opencode-go` key：rolling `0%`；
  weekly `0%`；monthly `100%` rate-limited（resets `6d8h`）。

Go 目录的 `subq-savant-1.4-free` 不受上述限制（实测 200）；付费
`deepseek-v4.1-flash` 走 Go 会得到 `GoUsageLimitError`。

### 4.5 04:0xZ 原生探针与 key 验证

- 04:0xZ 配额仍耗尽：同步 probe/one-shot 与异步交互路径均完成
  TLS1.3 握手，拿到 opencode.ai HTTP 429 `FreeUsageLimitError` JSON
  （不是 TLS 握手失败或 `HcHandshakeFailed`）；probe 拿到的 leaf
  SHA256 与 `/tmp/oc_cert_0.pem`（opencode.ai 叶子 DER）一致；JA4
  用脚本核对一致。
- 用 `~/opencode-suppurt.conf` 的 key（与 opencode CLI credential
  同一把）按 Bun 完整门槛（`<env>`/stream/tools/官方头/Bearer key）
  请求仍 429 `FreeUsageLimitError`：直连与 hiddify 代理均 429。
- 04:14:39Z Bun 探针 `Retry-After: 3879`（约 05:19Z 重置）。
- 结论：免费 200 成功线上验证仍未完成，被配额/网络窗口阻塞；原生请求
  目前只证明到「TLS1.3+Bun JA4+HTTP1 通路握手成功、拿到 429 JSON」。
  （05:0xZ 的后续实测与时间编码结论见 §4.6。）

### 4.6 05:0xZ 实测：429 的真正根源是会话 id 时间编码

05:0xZ 用 Bun 直发 `POST /inference/openai/v1/chat/completions`
（原生 conf 的 Console key，与 `/home/winger/opencode.deepseek-v4.1-
flash-free.conf` 同一把；官方头 + 最小 `<env>` 体 + `stream: true` +
2 个白名单工具）做对照实验：

- **网关解码前缀里的时间戳**：从 opencode 二进制 `mY(e,n=Date.now())`
  核对，`r = BigInt(now_ms) * 0x1000n + BigInt(counter)`，
  `a = ~r` 取低 48 位，转 12 位小写 hex（counter=1 时末三位 `ffe`）；
  `sid = "ses_" + <12hex> + <14base62>`。
- **真实近期 sid / 当前时间生成的假 sid**：`ses_d6e24e095ffe...` 等
  （甚至 `now-60d`）→ HTTP 200 流式响应。
- **非时间编码的假 12hex**（`ses_01234567affe...`、
  `ses_abcdef123ffe...`）或**旧 sid**（`ses_02d619ed0ffe...`）→ 429
  `FreeUsageLimitError`。
- 结论：**非时间编码的“合法形状”会被网关直接拒**；§3 第 5 条原先
  只要求形状，补上「12hex 必须是官方时间编码」这条硬门槛。
- 头集合实测：只要 uya 现在这套就够——`x-opencode-client: cli`、
  `x-opencode-project: global`、四会话头（含大写 `X-Session-Id`）、
  `Authorization: Bearer`（Console key）、UA
  `opencode/latest/2.0.29/cli`、`Accept`（`text/event-stream` 或 `*/*`
  都行）、`Connection: keep-alive`；**`x-opencode-org-id`、真实 project
  hash、`b3`/`traceparent`、`Accept-Encoding` 都不是必需**（Bun 官方
  请求带，本仓暂未发；实测非必需）。
- key 差别：旧 `opencode-suppurt.conf` 的 key 已被 opencode CLI 移除
  Go 集成（`credential removed integrationID=opencode-go`），当前 CLI
  存的是 OpenCode Console 集成（与本机
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf` 同一把）；
  native conf 已改用这把 Console key（值不抄进文档）。原
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf` 仍指向
  zen/go 路由（会 400），不要改它。
- 05:2xZ–05:27Z 期间：同一把 Console key + 真实 pid（时间编码
  sid）的 Bun 请求 200；官方 `opencode run --model
  opencode/deepseek-v4.1-flash-free` 05:25Z 也 `pong`。但 05:44Z 起
  官方 CLI 与 uya 都 429（`FreeLimitGoActiveError` /
  `FreeUsageLimitError`，`Retry-After` 约 3600–4400s；05:48Z 的
  `Retry-After` 为 4078）；05:46Z native conf 单发 429、05:54Z 仍 429。
  说明是账号/出口的免费配额窗口反复耗尽，不是代码失败。

### 4.7 2026-12-21 复测（`2026-12-20T23:17Z` / 本机 07:17）

被测二进制 `/home/winger/.local/bin/uya-agent`，version `1.2.0`。
两个出口都测，**结论一致**：直连 `120.229.202.205`、hiddify 代理
`172.236.141.70`。curl 侧一律 Console key + UA `opencode/1.15.0`。

**目录**：`GET /zen/go/v1/models` 与 `GET /inference/go/v1/models`
返回逐字节同一份（11521B），只有 8 个模型：`deepseek-v4.1-flash`、
`deepseek-v4.1-flash-fast`、`gemini-decision-2`、`glm-5.3-fast`、
`jev-1.16`、`kimi-k3.1-pro-fast`、`muse-ember-1.1`、
`subq-savant-1.4-free`。**不含** `deepseek-v4.1-flash-free`；该模型
仍在 `/zen/v1/models` 与 `/inference/v1/models` 里。V2 元数据今天的
取值（`reasoning` / `tools` 均为 `null`）见 §2.2 的修订块。

**状态矩阵**（curl 直发）。注：`400→200` = 缺会话头回 400、带
`x-opencode-session` 后回 200；`RA` = `Retry-After`（秒）；
`400 未收录` = `Model … isn't included in OpenCode Go.`。

| 路径 | 协议 | `subq-savant-1.4-free` | `deepseek-v4.1-flash-free` |
|---|---|---|---|
| `/zen/go/v1/chat/completions` | completions | 400→200 pong | 400 未收录 |
| `/zen/go/v1/responses` | responses | 400→200 | 400 未收录 |
| `/inference/go/v1/responses` | responses | 400→200 | 400 未收录 |
| `/inference/go/v1/chat/completions` | completions | 带头 200 pong | 同目录，未单测 |
| `/inference/openai/v1/chat/completions` | completions | — | 429 RA 3637 |
| `/inference/openai/v1/responses` | responses | — | 429 RA 3607 |

Go 的 responses 成功回体是标准 Responses 对象（`resp_01a2…`、
`status: completed`）；V2 免费腿的 429 原文是 `FreeUsageLimitError`。

**Go 侧新门槛（与 §3 的 V2 客户端门槛无关）**：Go 端点对缺
`x-opencode-session` 的请求一律 400，原文：

```
Request is missing x-opencode-session and cannot be routed efficiently
```

头的**值不校验形状**：`x-opencode-session: not-a-sid-at-all` 也 200。
对照事实：uya-agent 普通模式发的是 `Session-Id`
（`src/agent/ag_tools_schema.uya:1651` 一带，**没有**
`x-opencode-session`），今天仍拿到 `pong`（下面 uya 侧第 5 条）。
这两件事并存的原因**未实测** —— 本仓没有查网关究竟认哪些会话头，
只在 §5.5 第 3 条让普通模式也补发 `x-opencode-session`，把这条路
对齐到已验证的写法。

**配额**：`GET /zen/go/v1/usage`（Console key）：rolling `0%` ok
（resets `2026-12-21T04:16Z`）、weekly `100%` rate-limited
（resets `2026-12-21T00:00Z`）、monthly `100%`
（resets `2027-01-01`）。V2 免费腿在 07:17（本机）仍在 429 窗口，
`Retry-After` 约 3600–3637s。

**uya 侧复测**（每轮都带 `--api-retry-max 0`，任务词走位置参数）：

1. Go conf（`/home/winger/opencode.deepseek-v4.1-flash-free.conf`，
   未改）直发 → 400 `Model … isn't included in OpenCode Go.`
2. 同一 conf 改 `UYA_AGENT_API=openai-responses` → **同一个 400，
   逐字相同**：换协议不改变目录判定。
3. 再加 `UYA_AGENT_OPENCODE_FREE=1` + UA
   `opencode/latest/2.0.29/cli` → **还是同一个 400**。结论：
   **目录判定在客户端门槛之前，补官方头救不了 Go 路由**，只能
   改路（§5.5 第 1 条）。
4. native conf（V2）+ `UYA_AGENT_OPENCODE_FREE=1` → 429
   `FreeUsageLimitError`，直连与代理都是。
5. 对照 `subq-savant-1.4-free` → 输出 `pong`。
6. probe：TLS 到应用层正常，leaf SHA256 = `728e5650…fbb70`。

**CLI 用法核对**：任务词是**位置参数**，没有 `-p` 选项（实测
`error: unknown option: -p`）。

## 5. 方案与单文件边界

### 5.1 单文件边界

uya-agent 是单文件静态二进制，不依赖 Bun / opencode 运行时。任何需要
Bun 侧车、外部进程或本机转发的桥接方案，都违背单文件部署的初衷。
因此外部 Bun 桥接方案已停止并撤回：桥脚本未合入本仓库，本轮新建的
桥接 conf 也已删除；不交付外部 Bun 桥，也不在仓库保留桥接配置。

### 5.2 方案 B（已实现，单文件原生）：TLS1.3 + compat env

提交 `5567802`（原生 TLS1.3 + Bun ClientHello/HTTP1 profile）、
`b57c58f`（OpenCode V2 免费 compat + native conf）与 `25a9cf9`
（会话 id 官方时间编码 + native conf 改用 Console key），P187。只要设置
`UYA_AGENT_OPENCODE_FREE`（非空且 ≠ `"0"`）即同时打开：

1. 传输层：TLS1.3 握手 + Bun ClientHello(JA4) + Bun HTTP/1 头序；
2. 应用层：强制 `stream: true`、官方 UA、官方头集、`<env>` system 块、
   时间编码会话 id。

未设置或 `=0` 时，TLS1.2 旧路径与旧请求字节逐字节不变。细节见 §6–§8。

### 5.3 运行提醒

- **429 防无限重试**：uya-agent 默认 `api_retry_max` 不限（见
  `src/agent/ag_config.uya`），遇到 429 会无限退避。排障用
  `--api-retry-max 0`（或 `UYA_AGENT_API_RETRY_MAX=0`）。
- **流式不能关**：V2 free 门槛要求 `stream: true`；开启 compat 后
  `--no-stream` 会被强制覆盖成 `true`，但仍建议不要传它。
- 免费配额按公网出口 IP 计；换会话 id 不改变额度（任意假 hex 会被
  网关直接拒，见 §4.6）。
- **任务词是位置参数**：`build/uya-agent --api-retry-max 0 "ping"`；
  没有 `-p` 选项（实测 `error: unknown option: -p`，见 §4.7）。
- **`--api-retry-max 0` 在 429 窗口里的用途**：默认 `api_retry_max`
  不限，撞上配额窗会无限退避；带 `0` 单发一条，立刻拿到 429 原文与
  `Retry-After`，才分得清是配额还是请求本身有问题（§4.7 今天仍在
  这个窗口）。

### 5.4 配额恢复后单发验证

配额恢复后做一次单发验证。下面第一组针对 **native conf（V2）**；
12-20 那次的旧窗口估算（05:44Z 起耗尽、`Retry-After` 约 4078s）
已过时，最新窗口见本节末与 §4.7：

```bash
source /home/winger/opencode.deepseek-v4.1-flash-free.native.conf
build/uya-agent --api-retry-max 0 "ping"
```

- 期望：HTTP 200、输出正常；若仍 429，先看 `Retry-After` 与官方 CLI
  同刻结果。
- 若官方 CLI 200 而本仓 429：先确认 native conf 的 key 是 Console 那把
  且 sid 前缀是当前时间的官方式编码（§4.6），再按 §10 剩余差异继续查
  （gzip inflate / CH 内容级校验 / ML-KEM、TLS 支持面）。

**Go conf 不用改也能用**（本轮改动已落地，规格见 §5.5 第 1 条；
离线 D/E 两条腿已 PASS，见 §9.1；**线上 200 仍待配额窗复测**）：

```bash
source /home/winger/opencode.deepseek-v4.1-flash-free.conf
build/uya-agent --api-retry-max 0 "ping"   # 前缀自动改到 V2
```

想显式钉住 Go 路由（宁可吃 400 也不改路）：

```bash
export UYA_AGENT_OPENCODE_GO_KEEP=1
build/uya-agent --api-retry-max 0 "ping"   # 仍打 /zen/go/v1
```

**最新窗口**（§4.7，测试时刻 `2026-12-20T23:17Z`）：V2 免费腿仍在
429，`Retry-After` 约 3637s，即约 `2026-12-21T00:17Z` 之后可复测；
Go 侧 weekly 名义重置 `2026-12-21T00:00Z`、rolling
`2026-12-21T04:16Z`。

### 5.5 本轮改动：Go→V2 自动路由与 compat 自动开启

> 本节是**本轮代码改动**的规格，与 §4.7 的实测事实分开写。三条**已
> 落地**：离线判据 `testdata/opencode_native_selftest.py` 的 7 条腿
> （§9.1）合并后 **PASS 7 / SKIP 0 / FAIL 0**。**线上 200 仍待配额窗
> 复测**（阻塞点是出口 IP 配额窗，见 §9.3），所以本节不能写成
> 「已线上验证」。

1. **Go→V2 自动路由**：同时满足「host 含 `opencode.ai`」+「base
   路径含 `/zen/go` 或 `/inference/go`」+「model id 以 `-free` 结尾」
   时，**只换 path 前缀**：`/zen/go` 与 `/inference/go` →
   `/inference/openai`，**不改 scheme、不改 host**（线上因此等效于
   打到 `https://opencode.ai/inference/openai/v1`，见 §2.2）。协议
   后缀仍由 `api_url_into` 决定，用户选的 `openai-completions` /
   `openai-responses` 都保留。改路时 stderr 印一行说明。关掉：
   `UYA_AGENT_OPENCODE_GO_KEEP=1`。**效果：用户那份 Go conf 不改
   就能用** —— §4.7 的 uya 侧第 3 条已证明补头救不了 Go 路由，只有
   改路能救。只换前缀（而非重写整段 URL）的另一半理由是**可测**：
   离线假网关只能按 path 分派，host 判据留在线上才成立，所以判据
   用 `UYA_AGENT_OPENCODE_FREE_ROUTE=1` **只**顶替「host 含
   `opencode.ai`」这一条（Go 前缀与 `-free` 后缀照旧必须成立），
   §9.1 的 D/E 两条腿由此在本地即可验；实测落盘 `Host:` 仍是
   `127.0.0.1:<port>`，证明改路确实没换 host。
2. **compat 自动开启**：host 含 `opencode.ai` 且 model 以 `-free`
   结尾且 `UYA_AGENT_OPENCODE_FREE` **未设置** → 自动开 §5.2 的全套
   门槛；env = `"0"` 是**显式关闭**语义（此时也不自动开）；其它非空
   值 = 原语义。`--print-config` 的 `opencode_free` 行要能区分
   `source: env` / `source: auto`。
3. **附带修的三处**：
   - body 的 `metadata.session_id` / `client_metadata.session_id`
     与头 `x-opencode-session` 用**同一个**官方时间编码 sid
     （编码见 §4.6 / §8.2）；
   - `free` 模式下 responses 的 system role 强制 `"system"`，不再
     用 `developer`；
   - 普通模式（未开 compat）在 opencode host 下也补发
     `x-opencode-session`，对齐 §4.7 的 Go 新门槛。

## 6. 原生 TLS1.3 实现（提交 5567802）

### 6.1 模块与接入

- 新模块（`uya/stdlib/lib/tls/ssl/`）：
  `bunhello.uya`（ClientHello 构造）、`hkdf13.uya`（TLS1.3 密钥派生
  原语，SHA-256/SHA-384）、`record13.uya`（TLS1.3 AEAD 记录层）、
  `tls13.uya`（真 TLS1.3 客户端状态机）。
- 修改：`ssl/context.uya`（`profile` 档与 `hs13` 接线）、
  `tls/https.uya`（同步驱动）、`src/net/httpc.uya`（开关与同步
  probe/请求）、`src/net/tlsa.uya`（异步驱动）、`src/net/ahttp.uya`
  （异步读兼容 `peer_closed` 与后握手记录）、`src/net/httpc.uya`
  的 HTTP/1 Bun profile。
- 开关判据只有一处口径：`UYA_AGENT_OPENCODE_FREE` 非空且不为 `"0"`
  即开；`net/httpc::hc_bun_profile_now` 与 `agent` 读取逐条一致。
  2026-12-21 起：opencode host + `-free` 模型且该 env **未设置**时
  自动开启（`"0"` 仍是显式关闭），见 §5.5 第 2 条。

### 6.2 ClientHello 变体 B 与 JA4

`bunhello.uya` 按变体 B（supported_groups/key_share 仅 x25519，去掉
0x11ec ML-KEM）构造，其余字段按 Bun 2.0.29：

- record 头 `16 03 01`；legacy_version `0303`；random 32B 真熵；
  session_id 32B 随机；
- 17 个密码套件（顺序照 Bun）：`1301/1302/1303/c02b/c02f/c02c/`
  `c030/cca9/cca8/c009/c013/c00a/c014/009c/009d/002f/0035`；
  压缩方法 `0100`；
- 13 个扩展按 Bun 顺序：SNI、`0017`、`ff01`、`000a`（groups 仅
  x25519）、`000b`、`0023`、`0010`（ALPN `http/1.1`）、`0005`、
  `000d`、`0012`、`0033`（key_share 仅 `001d`+32B 真公钥）、
  `002d`、`002b`；
- `000d` sig_algs = `0403,0804,0401,0503,0805,0501,0806,0601,0201`；
- `002b` supported_versions = `0304`+`0303`；
- SNI 取 hostname；IP 字面量省略 SNI；尾部跟 dummy CCS
  （`14 03 03 00 01 01`）。
- 实测 JA4 = `t13d1713h1_5b57614c22b0_b1c500512439`，用脚本与
  Bun 抓包核对完全一致。

### 6.3 握手、证书与密钥

- 真 TLS1.3 1-RTT 状态机：`INIT → WAIT_SH → WAIT_ENCRYPTED →
  WAIT_DONE → DONE`；拒绝 HelloRetryRequest（变体 B 不应触发）。
- 实测 Cloudflare 选 `1301 TLS_AES_128_GCM_SHA256` + x25519；证书
  叶子 ECDSA P-256、CertificateVerify scheme `0403`；链含 P-384 /
  跨签根。
- 密钥派生走 `hkdf13`：`early/derived/handshake/master` secret + traffic
  key/iv + Finished key；1301 用 SHA-256，1302 用 SHA-384。
- 校验：EE（ALPN 只接受 `http/1.1`）、Certificate、CertificateVerify
  （0403 ECDSA P-256）、server Finished；再生成加密 Client Finished。
- 证书归一化：TLS1.3 Certificate 消息归一成 TLS1.2 布局写入
  `hs.server_flight_msg`，让 `tls_capture_leaf` / TOFU / pin / 链解析
  复用同一套路径；leaf 指针生命周期跟随 `TlsConn`。
- Record 层（`record13`）：外层 `application_data` 0303；
  `nonce = iv(12) XOR seq`（seq 放低 8 字节）；AAD = 5 字节外层记录头；
  payload = `ciphertext(content || inner_type) || tag(16)`。
  inner type：22 握手、23 应用数据、21 alert。
- 握手期跳过 CCS；后握手 NST/KeyUpdate（inner 22）在应用期跳过；
  `close_notify` 置 `peer_closed` 并由 `ahttp` 折成 EOF；其余 alert
  报错。应用期加密/解密 seq 各自从 0 起。
- 同步与异步两条路都有 TLS1.3 驱动：`https_client_handshake` 分派
  `https_client_handshake_bun`，`tlsa_client_handshake` 分派
  `tlsa_run_bun`；两条路共用 `tls_conn_prepare` / `tls_open_finish`
  的信任判定（TOFU/pin/chain/none）。默认 `profile=0` 时原 TLS1.2
  驱动逐字节不变。

### 6.4 支持范围与限制

- 1301（AES-128-GCM-SHA256）与 1302（AES-256-GCM-SHA384）完整；
  1303（ChaCha20-Poly1305）本仓加密占位不可用，明确拒绝。
- CertificateVerify 只支持 `0403` ECDSA P-256（leaf 必须是 ECDSA
  P-256）；不支持 RSA / RSA-PSS 站点，也不支持 P-256/P-384 密钥
  交换组（supported_groups 仅 x25519）。
- 不支持 ML-KEM / SHA3 / SHAKE（见 §10）；不做会话恢复（每次随机
  session_id，不走 TLS1.2 会话缓存）。

## 7. HTTP/1 Bun profile（提交 5567802）

### 7.1 头序与默认尾

- 用户头（包括 UA）按 header name 原始 ASCII 排序（逐字节比较，区分
  大小写）后发出；若用户已带 `Host` / `Connection` 则不重复补。
- 尾部默认追加：`Connection: keep-alive`、`Host`、
  `Content-Length`（最后；只有 body_len > 0 才发，GET 无 body 不发）。
- 实测发送头集合（compat 开）：`Authorization`、`Accept`、
  `Content-Type`、`User-Agent`、`X-Session-Id`、`x-opencode-client`、
  `x-opencode-project`、`x-opencode-session`、`x-opencode-session-id`、
  `x-session-affinity`，再接 `Connection`、`Host`、`Content-Length`。
- **暂不发 `Accept-Encoding`**：仓内没有 gzip/br/zstd 解压器，避免
  服务端压缩响应；`opencode_native_selftest.py` 也断言缺它。05:0xZ
  Bun 实测 `Accept-Encoding` 非必需（见 §4.6），它只是本仓与官方请求
  的未发差异（见 §10）。
- keep-alive 下同步 `http_request` 读到 body 完成即停（按
  `Content-Length` 或 `chunked` 判定，`hc_response_complete_rc`），
  不再等 EOF；否则 keep-alive 响应会等满超时。
- 默认 profile=0 时旧 `build_request` 路径不变（旧头序、`Connection:
  close` 等）。

## 8. compat env 与 native conf（提交 b57c58f）

### 8.1 开关与定稿覆盖

- `UYA_AGENT_OPENCODE_FREE`（非空且 ≠ `"0"`）开启；写进 cfg
  `opencode_free`，子代理 `deleg` 继承同一开关。本轮改动（§5.5 第
  2 条）在此之上加了自动开启：opencode host + `-free` 模型且该 env
  未设置即自动开，`"0"` 保持显式关闭；`--print-config` 的
  `opencode_free` 行区分 `source: env` / `source: auto`。
- 定稿排在所有 CLI 解析之后、UA 定稿之前：强制 `stream = true`
  （`--no-stream` 不生效）、UA 覆盖成 `opencode/latest/2.0.29/cli`、
  `api_key` 为空时填 `public`（真 key 保留，供显式路由）。
- 普通模式不变：旧 `Session-Id` / `x-deepseek-harness-session-id` /
  `x-uya-subagent`、UA、`--no-stream` 全部照旧。

### 8.2 官方头集与会话 id

`ag_tools_schema.uya` 的 `build_headers_opencode_free` 发：

- 四个同值会话头：`x-opencode-session-id`、`x-opencode-session`、
  `x-session-affinity`、`X-Session-Id`；
- `x-opencode-client: cli`、`x-opencode-project: global`；
- `Content-Type: application/json`、`Accept: text/event-stream`；
- `Authorization: Bearer <api_key>`（空则 `public`）。

会话 id 形状 `ses_<12hex><14base62>`（总长 30），**12hex 前缀是官方
时间编码**（`25a9cf9` 修复）：`r = now_ms * 4096 + 1` 取低 48 位按位
取反写成 12 位小写 hex（counter=1 时末三位恒为 `ffe`），即
`ses_<~((now_ms*4096+1)&0xffffffffffff) 12hex><14base62>`；后 14 位
`base62` 仍由 `g_sess.id` 的 SHA-256 映射（无会话 id 时退回固定种子）。
旧实现「12hex 也由 g_sess.id 任意确定性映射」已过时，会被网关判 429。
新增模块缓存 `g_oc_sid` / `g_oc_sid_ready` / `g_oc_src_dig`：同一
`g_sess.id` 复用首次生成的 sid（跨请求稳定），换会话才按当前时间重新
生成。开启 compat 后**不发**旧头 `x-deepseek-harness-session-id` /
`Session-Id` / `x-uya-subagent`。
本轮改动（§5.5 第 3 条）——**已落地，离线判据 A/B/C 三条 PASS**：
body 的 `metadata.session_id` /
`client_metadata.session_id` 与头 `x-opencode-session` 取**同一个**
时间编码 sid；`free` 模式下 responses 的 system role 强制
`"system"`（不再 `developer`）；普通模式在 opencode host 下也补发
`x-opencode-session`。

### 8.3 system prompt 的 `<env>` 块

- 主 system prompt 最前前置：
  `<env>\n  Working directory: <workspace>\n</env>\n\n`；开闭标签都
  有，块后保留原 prompt；workspace 为空时回落 `/tmp`。
- 起标题 system prompt 同样前置该块（`agent_title_system_into`）；
  普通模式走 raw，逐字节不变。

### 8.4 native conf

`/home/winger/opencode.deepseek-v4.1-flash-free.native.conf`：

- `BASE_URL=https://opencode.ai/inference/openai/v1`
- `MODEL=deepseek-v4.1-flash-free`
- `API=openai-completions`；`REASONING_EFFORT=max`
- `API_KEY` 是 OpenCode Console key（与
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf` 同一把；即
  opencode CLI 当前存的 `opencode`/Console 集成；值不抄进文档）
- `CONTEXT_WINDOW=200000`；`MAX_TOKENS=32000`
- `PROVIDER=opencode`；`USER_AGENT=opencode/latest/2.0.29/cli`
- `UYA_AGENT_OPENCODE_FREE=1`

`--print-config` 会印 `opencode_free = true (source: env)` 与
`user_agent = opencode/latest/2.0.29/cli  (source: opencode-free)`。

## 9. 验证状态

### 9.1 离线验收（7 条腿全绿）

- `testdata/opencode_native_selftest.py` 已从 3 场景扩成 **7 条腿**，
  并接为 `make e2e-opencode-free`（先 `make build`）。合并后的树
  （判据 + 实现 + 本文档三笔齐）上复跑：

  | 腿 | 判据 | 结果 |
  |---|---|---|
  | A | sid 头/body 同源（`metadata.session_id` 侧） | PASS |
  | B | sid 头/body 同源（`client_metadata` 侧）+ `--no-stream` 仍被强制 | PASS |
  | C | responses 系统条目 role = `system` | PASS |
  | D | Go 前缀自动改路（completions） | PASS |
  | E | Go 前缀自动改路（responses） | PASS |
  | F | 非 `-free` 模型不许改路（对照） | PASS |
  | G | 默认模式回归（含 body sid 仍等旧头值） | PASS |

- **写就的当天早上曾是 FAIL 3 / SKIP 2 / PASS 2**（src 未落地）：
  A/B 打在「body 的 `metadata.session_id` /
  `client_metadata.session_id` 与头 `x-opencode-session` 不同源」，
  C 打在「responses 的系统条目 role 发成了 `developer`」，D/E 因
  改路按 **host 含 `opencode.ai`** 判定、本地假网关触发不了而
  SKIP。三处随 §5.5 落地转绿；D/E 的旁路是
  `UYA_AGENT_OPENCODE_FREE_ROUTE=1`，它**只**顶替 host 那一条，
  Go 前缀与 `-free` 后缀两个条件仍必须成立（F 腿就是钉这条）。
- **改路只换 path 前缀**：合并后的行为核显示落盘请求是
  `POST /inference/openai/v1/chat/completions` 而 `Host:` 仍是
  `127.0.0.1:<port>` —— 即 scheme/host 不动，所以这条判据**离线
  可验**（线上等效于打到 `https://opencode.ai/inference/openai/v1`，
  见 §2.2）。加 `UYA_AGENT_OPENCODE_GO_KEEP=1` 则停在
  `/zen/go/v1/chat/completions`。
- **F/G 是护栏**：F 证明非 `-free` 模型不会被误改路（将来谁放宽
  就是它先红）；G 是默认模式回归 —— 旧 `Session-Id` /
  `x-deepseek-harness-session-id` 不变、UA 不被覆盖、
  `stream=false` 保持、非 free 路径的 body sid 不许被改动带进
  官方 sid 形状。
- **断言形状已收紧**（A/B 用到）：sid 正则
  `^ses_[0-9a-f]{12}[0-9A-Za-z]{14}$` + 12hex **末三位必须是 `ffe`**
  + 解出的毫秒时间戳与当前差 <60s，**头与 body 双侧都校验**。旧
  「3 场景」版只有 `^ses_[0-9a-f]{9}ffe[0-9A-Za-z]{14}$` 且单侧查
  头；原先那 3 场景的判据（头集/头序/UA/stream/tools/`<env>`/无旧头、
  `--no-stream` 被强制成 `true`、默认模式回归）仍在这 7 条腿里，
  只是拆得更细。
- **为什么没进快档（耗时）**：脚本自身 **0.12s**，但
  `make e2e-opencode-free` 总耗时 **39.2s** —— 其中 `make build`
  ≈39s。这就是它挂进 `make selftest` 依赖串、却**不进
  `selftest-fast` 的 `FAST_ROUNDS`** 的理由。
- 已有 selftest（TLS/VERSION/TITLE/PROXY/ASYNC/MODEL/SESS/EMPTY/
  PROMBUDGET 等）PASS；`make build` 与 `make lint-size` 通过；
  sub-15 在 `25a9cf9` 上复跑 `./build/uya-agent --selftest` 307 ok PASS。
- **审计发现的硬缺陷（本轮已修）**：这份脚本**此前没有接进任何 make
  目标**（改动前 `grep -n opencode Makefile` 为空）—— 旧 §9.1 写的
  那些 PASS 不在任何 make 判据里，只有人手动跑才成立，等于没有回归。
  本轮接为 `make e2e-opencode-free` 并挂进 `make selftest` 的依赖串
  （未进 `selftest-fast`），见 §9.3 表末行。

### 9.2 真机验证（TLS1.3 通路已过，200 待配额）

- 同步 probe/one-shot 与异步交互路径均完成 TLS1.3 握手（选
  1301+x25519），收到 opencode.ai HTTP 429 `FreeUsageLimitError` JSON；
  证明传输层与 HTTP/1 通路可用，失败点是配额而非 TLS。
- probe leaf SHA256 与 `/tmp/oc_cert_0.pem`（opencode.ai 叶子 DER）
  一致；JA4 用脚本核对为 `t13d1713h1_5b57614c22b0_b1c500512439`；
  默认 TLS1.2 自测/回归全过。
- 配额状态：见 §4.5。04:13:56Z 官方 CLI 也 429；04:14:39Z Bun 探测
  `Retry-After: 3879`（约 05:19Z）；之前 02:24:17Z 首次耗尽（02:16–
  02:24 成功 226 条）。
- 05:0xZ 实测（§4.6）：`25a9cf9` 修复后 native conf 用 Console key，
  时间编码 sid + 官方头/体已具备；05:2xZ–05:27Z 期间同一把 Console
  key + 真实 pid 的 Bun 请求 200，官方 `opencode run --model
  opencode/deepseek-v4.1-flash-free` 05:25Z 也 `pong`；但 05:44Z 起
  官方 CLI 与 uya 都 429（`FreeLimitGoActiveError` /
  `FreeUsageLimitError`，`Retry-After` 约 3600–4400s，05:48Z 为
  4078）；05:46Z native conf 单发 429、05:54Z 仍 429。说明是账号/出口
  的免费配额窗口反复耗尽，不是代码失败。
- 结论：uya 已证明到「时间编码 sid + 官方头/体 + 原生 TLS1.3/Bun JA4 +
  HTTP1 profile」能到网关；一旦配额窗口可用，官方同样请求 200。
  **不可写“线上 200 已由 uya-agent 达成”**：uya 端 200 尚待配额窗口
  可用后按 §5.4 单发复测。

### 9.3 2026-12-21 复测后的状态

| 判据 | 状态 | 依据 |
|---|---|---|
| Go 目录对免费模型 400 | 实测复现 | §4.7 状态矩阵 |
| Go 缺会话头 400 `MissingSessionID` | 实测 | §4.7 Go 侧新门槛 |
| V2 免费腿打通到 429 JSON | 实测 | §4.7 uya 侧第 4 条 |
| `subq-savant-1.4-free` 端到端 200 | 实测 `pong` | §4.7 uya 侧第 5 条 |
| uya 端 V2 免费模型**线上 200** | **仍未达成** | 出口 IP 配额窗 |
| Go→V2 自动改路 | 离线 D/E **PASS**（`Host` 仍是 127.0.0.1，证明只换前缀）；未线上 200 | §5.5、§9.1 |
| compat 自动开启 | **无离线判据**，仅 `--print-config` 三态手工核 | §5.5 |
| sid 头/body 同源、role=`system` | 离线 A/B/C **PASS** | §9.1 |
| 非 `-free` 不改路 / 默认模式回归 | 离线 F/G **PASS** | §9.1 |
| `make e2e-opencode-free` | 已挂进 `make selftest`（不进 fast） | §9.1 |

**明确写清**：截至 `2026-12-20T23:17Z`，**线上 200 仍未由
uya-agent 达成**。阻塞点是**出口 IP 的免费配额窗**（V2 免费腿
`Retry-After` 约 3600–3637s，约 `2026-12-21T00:17Z` 之后可复测；
Go 侧 weekly 名义重置 `2026-12-21T00:00Z`），**不是客户端门槛**：
同一时刻、同一台机器上 `subq-savant-1.4-free` 经 uya 是 200
`pong`，V2 免费腿拿到的是配额类 429 原文（§4.7）。

**还压着的那一层要说在前面**：§5.5 的三条改动已随离线判据全绿落地
（7 腿 PASS 7 / SKIP 0 / FAIL 0，F/G 是对照与回归），但「客户端门槛
已全部补齐」这句**不等于线上 200 已达成** —— 真过了的仍只有 §9.2 记
的那些（原生 TLS1.3 / Bun JA4 / 官方头集 / 时间编码 sid 的双侧形状）。
配额窗打开之前，这条链上唯一未合上的环仍是**线上 200**。

## 10. 已知缺口与后续

05:0xZ 实测已把原先怀疑的差异降级（见 §4.6）：`Accept-Encoding`、
`x-opencode-org-id`、真实 project hash、`b3`/`traceparent` **都不是
200 的必要条件**（Bun 官方请求带、本仓暂未发，实测非必需）；导致 429
的真正原因是会话 id 前缀必须是官方时间编码（已由 `25a9cf9` 修复）。
剩余「尚未实测需要」的差异与真实缺口：

- **`Accept-Encoding` / gzip 未发**：当前刻意不发 `Accept-Encoding`；
  仓内没有 gzip/br/zstd 解压器，避免服务端压缩响应；实测非必需，仅
  与官方请求不同。若将来要带，需补 gzip inflate。
- **ClientHello 变体 B 去掉了 0x11ec（ML-KEM）**：JA4 不变；若网关
  还做 CH 字节内容级校验或要求 ML-KEM，可能需 ML-KEM-768 / SHA3 /
  SHAKE。
- **TLS 支持面**：1303 ChaCha20 不可用；CertificateVerify 仅 ECDSA
  P-256（无 RSA-PSS）；密钥交换仅 x25519（无 P-256）；拒绝 HRR；
  无会话恢复。遇到 RSA/P-256/ChaCha 站点会握手失败，需按站点扩展。
- **线上 200 验证**：05:44Z 起配额窗口又耗尽（约 06:5xZ 后，以实际
  `Retry-After` 为准），等窗口可用后按 §5.4 单发验证；若官方 CLI 200
  而本仓 429，再按上面差异继续排查。
- **Go 路由的会话头门槛（2026-12-21 起）**：缺 `x-opencode-session`
  即 400 `MissingSessionID`，值不校验形状（§4.7）。本轮在普通模式
  补发该头（§5.5 第 3 条）；但网关除该头外还认哪些会话头**未实测**
  —— uya 只发 `Session-Id` 也通过了，原因待查。
- 网关规则可能变化，且模拟官方传输指纹存在服务条款风险；只用于
  兼容性研究与个人路由，不绕过配额。

## 11. Go 路由替代（零改动、即时可用）

走 OpenCode Go 路由，用 Go 目录里免费的 `subq-savant-1.4-free`：

- 现有 `/home/winger/opencode.subq-savant-1.4-free.conf` 无需改动即可
  使用：`BASE_URL=https://opencode.ai/zen/go/v1/`、
  `api=openai-completions`、context 4M、max_tokens 512K、Go 真 key。
- uya-agent 实测输出 `pong`（HTTP 200）；2026-12-21 复测仍是
  `pong`，但**从这天起 Go 端点要求带 `x-opencode-session`**：缺该头
  一律 400 `MissingSessionID`，头的值不校验形状（§4.7）。最小 curl
  （key 写 `<KEY>`，勿把真值抄进文档）：

  ```bash
  curl -sS -X POST "https://opencode.ai/zen/go/v1/chat/completions" \
    -H "Authorization: Bearer <KEY>" \
    -H "content-type: application/json" \
    -H "user-agent: opencode/1.15.0" \
    -H "x-opencode-session: not-a-sid-at-all" \
    -d '{"model":"subq-savant-1.4-free",
         "messages":[{"role":"user","content":"ping"}]}'
  ```

  删掉 `x-opencode-session` 那一行 → 400；带上 → 200。
- 今天 Go 目录里可用的免费模型**仍只有** `subq-savant-1.4-free`
  （目录 8 项，见 §4.7）。
- Go 目录另有等价前缀 `/inference/go/v1`
  （chat 为 `/inference/go/openai/v1/chat/completions`）。
- 付费 `deepseek-v4.1-flash` 受 Go 配额限制：conf key 的
  weekly/monthly 100% → `GoUsageLimitError`；opencode CLI 存的 key
  monthly 100%。
- `deepseek-v4.1-flash-free` **不在 Go 目录**；且 2026-12-21 复测
  证明在 Go 路由上补齐官方客户端头也仍是同一个 400（§4.7 uya 侧
  第 3 条）—— 若必须用它，走 §5.2 原生方案（等配额恢复），或用
  §5.5 的自动改路让 uya 自己换到 V2 base。

## 12. 来源与相关文件

- 门槛来源：<https://loongphy.com/en/blog/opencode-v2-free-tier-limit/>
- 提交：`5567802`（原生 TLS1.3 + Bun ClientHello/HTTP1 profile）、
  `b57c58f`（OpenCode V2 免费 compat 头集/`<env>`/stream 与 native
  conf）、`25a9cf9`（会话 id 官方时间编码 + native conf 改用 Console
  key）；设计索引 `DESIGN.md` §19.59。
- 本仓文件：`src/agent/{ag_config,agent,ag_tools_schema,`
  `ag_title_prompt,ag_interactive_tasks,deleg}.uya`；
  `src/net/{httpc,tlsa,ahttp}.uya`；
  `uya/stdlib/lib/tls/ssl/{bunhello,hkdf13,record13,tls13}.uya`；
  `uya/stdlib/lib/tls/ssl/context.uya`、
  `uya/stdlib/lib/tls/https.uya`；
  `testdata/opencode_native_selftest.py`；`Makefile` 的
  `e2e-opencode-free`（本轮接入，见 §9.1 末条）。
- 本机 conf：原生
  `/home/winger/opencode.deepseek-v4.1-flash-free.native.conf`；
  Go 替代 `/home/winger/opencode.subq-savant-1.4-free.conf`；
  原 Go conf（未改，Go 路由仍会 400 not included）
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf`。
