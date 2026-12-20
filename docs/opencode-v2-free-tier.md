# OpenCode V2 免费模型：CLI 能用而 uya-agent 不能用

> 记录日期：2026-12-20（UTC；本机时区 +0800）。
> 范围：根因、证据、可用方案与桥接配置；不改 uya-agent 源码，不改已有 conf。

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
   TLS ClientHello(JA4)+HTTP/1 栈指纹，以及官方请求头。普通 API key
   加 curl / uya-agent 直连都不行；官方 CLI 跑在 Bun 上所以正常。

| 路线 | 端点 | 结果（2026-12-20 实测/核对） |
|---|---|---|
| Go 目录 + conf key | `/zen/go/v1` + chat | 免费模型 400；`subq-savant-1.4-free` 200 |
| V2 直连 + API key | `/inference/openai/v1` | 免费模型 429；还需客户端门槛 |
| 官方 CLI（Bun） | V2 主目录 | 平时 200；02:59:34Z 配额耗尽时同样 429 |
| 本地 Bun 桥 | `127.0.0.1:18080` | 门槛方案；离线自测由工人 A 报告，线上成功待验证 |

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
   - 会话 id 形状：`ses_<12hex><14base62>`；本机 DB 实例
     `ses_d6e9c1038ffe9tNDaGnBrLl7Ug`；二进制选值逻辑
     `YO(h)=parentID??fork.sessionID??id`。
   - 匿名可用 `Authorization: Bearer public`；有真 API key 也可替。
6. **所有失败统一回同一个 429**：缺 env、工具不足、指纹不对、真配额
   耗尽，都返回 `429 FreeUsageLimitError` + `Retry-After`，看起来都像
   「配额没了」。
7. **配额按公网出口 IP 计**：不是 per session；换 SID 无效。

因此：uya-agent 直接带着 key / `Bearer public` 打 V2 端点仍会被挡；
官方 CLI 之所以能用，是因为它同时具备以上全部条件。另一方面，门槛
通过也不等于有额度：出口 IP 配额耗尽时，官方 CLI 一样 429（见 §4）。

## 4. 本机时间线证据（2026-12-20）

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

### 4.2 uya-agent

- 本机 10:52:43（02:52:43Z）：用新 conf 得 HTTP 400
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
  12:10）重置。
- 02:59:34Z 运行官方 CLI，同样 429 `FreeUsageLimitError`：说明官方
  CLI 此刻也拿不到，不是 uya-agent 独有。

  ```bash
  opencode run --standalone \
    --model opencode/deepseek-v4.1-flash-free
  ```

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

## 5. 可用方案

### 5.1 方案 A：本地 Bun 桥接（目标：免费 `deepseek-v4.1-flash-free`）

原理：uya-agent 不改代码，只把 `BASE_URL` 指到本机桥；桥用 Bun 出站，
补齐 §3 的门槛，再由上游按 `public` / 真 key 与出口配额放行。

相关文件（桥实现与离线自测由并行工人 A 落地；验证以 worker A 报告为准）：

- `scripts/opencode_free_bridge.mjs`：Bun 上的本地转发服务，监听
  `127.0.0.1:18080`，把 uya-agent 的 OpenAI-compatible 请求转发到
  `https://opencode.ai/inference/...`。
- `scripts/opencode_free_bridge.sh`：后台起桥；`GET /healthz` 探就绪。
- `testdata/opencode_free_bridge/selftest.py`：离线自测脚本。
- Bun 运行时：launcher 优先用 `PATH` 里的独立 `bun`；本机没有独立
  `bun` 时才回退复用已安装的 opencode 二进制当 Bun 运行时：
  `BUN_BE_BUN=1 /home/winger/.opencode/bin/opencode`。

**桥不等于 opencode CLI**：桥只是本地转发服务，不是调用 opencode CLI，
也不需要启动 opencode 进程或服务；它只需要一个 Bun 运行时来产生 Bun 的
TLS/HTTP 指纹。`scripts/opencode_free_bridge.sh` 优先用 `PATH` 里的独立
`bun`；本机没有独立 `bun` 时才回退复用已安装的 opencode 二进制当 Bun
运行时（`BUN_BE_BUN=1`）。因此本机不需要额外安装 opencode CLI（已经在
了），也不必启动它；装了独立 `bun` 后桥可以完全脱离 opencode。免费配额
按公网出口 IP 计，装不装 opencode 不改变配额。

桥对免费模型做的补齐：

- 官方 headers：UA `opencode/latest/2.0.29/cli`、`x-opencode-client:
  cli`、`x-opencode-project: global`、会话头（`x-opencode-session-id`
  / `x-opencode-session` / `x-session-affinity` / `X-Session-Id`）；
  `Authorization` 为空时补 `Bearer public`。
- system prompt 补 `<env>` 块（`Working directory:` 可填任意路径）。
- 确保 `stream: true`；`tools` 不足 2 个官方白名单名时补 stub。
- 出站在 Bun 内完成，因此带 Bun 的 TLS ClientHello/HTTP1 指纹。

启动与探活（仓库根）：

```bash
bash scripts/opencode_free_bridge.sh
curl -fsS http://127.0.0.1:18080/healthz
```

离线自测入口（具体参数以 worker A 脚本为准）：

```bash
python3 testdata/opencode_free_bridge/selftest.py
```

新建配置 `/home/winger/opencode.deepseek-v4.1-flash-free.bridge.conf`
（权限 644）。内容：

```bash
unset UYA_AGENT_PROXY
export UYA_AGENT_BASE_URL="http://127.0.0.1:18080/inference/openai/v1"
export UYA_AGENT_MODEL="deepseek-v4.1-flash-free"
export UYA_AGENT_API="openai-completions"
export UYA_AGENT_REASONING_EFFORT="max"
export UYA_AGENT_API_KEY="public"
export UYA_AGENT_CONTEXT_WINDOW="200000"
export UYA_AGENT_MAX_TOKENS="32000"
export UYA_AGENT_PROVIDER="opencode"
export UYA_AGENT_USER_AGENT="opencode/latest/2.0.29/cli"
```

核对：uya-agent **认** `UYA_AGENT_MAX_TOKENS`（`src/agent/agent.uya`
的 env 解析 + `Makefile` 的 `e2e-maxtokens`），写 `32000` 合法；
`--print-config` 会显示 `max_tokens = 32000  (source: env)`。

使用：

```bash
. /home/winger/opencode.deepseek-v4.1-flash-free.bridge.conf
build/uya-agent --api-retry-max 0 --print-config
build/uya-agent --api-retry-max 0 "只回复 pong"
```

两条运行注意：

- **流式不能关**：门槛要求 `stream: true`，不要加 `--no-stream`。
- **429 防无限重试**：uya-agent 默认 `api_retry_max` 不限（见
  `src/agent/ag_config.uya`），免费配额 429 会无限退避重发。排障时
  用 `--api-retry-max 0`（或 `UYA_AGENT_API_RETRY_MAX=0`）让失败立停。

### 5.2 当前限制与验证状态

- **离线自测 + Go 通路**：由并行工人 A 实现并验证，以 worker A 报告
  为准；复跑入口见 §5.1。
- **免费模型线上成功**：**本轮未做，不能宣称已成功**。02:59Z 时免费
  配额耗尽，预计约 04:10Z（本机 12:10）重置；届时或换公网出口后可
  再测。官方 CLI 在 02:59:34Z 同样 429。
- 免费配额按公网出口 IP 计；桥不绕过配额，换 SID 无效。

### 5.3 替代方案（目前可用）

1. **Go 免费模型 `subq-savant-1.4-free`**：免费、当前可用；
   `/zen/go/v1` 或 `/inference/go/v1` + `openai-completions` +
   Go 真 key。uya-agent 实测输出 `pong`（200）。可用现有 Go conf
   的 key、只覆盖模型名复测（不改已有 conf）：

   ```bash
   . /home/winger/opencode.deepseek-v4.1-flash-free.conf
   UYA_AGENT_MODEL=subq-savant-1.4-free \
   UYA_AGENT_API=openai-completions \
   build/uya-agent --api-retry-max 0 "只回复 pong"
   ```

2. **`deepseek-v4.1-flash` 付费模型走 Go**：受 Go 配额限制。
   conf key 的 weekly/monthly 为 100%；opencode CLI 存 key 的
   monthly 为 100%（resets 6d8h）；付费请求会得 `GoUsageLimitError`。
3. **官方 opencode CLI**：同样要等配额；`subq-savant-1.4-free` 在
   `opencode-go` 上继续成功。

## 6. 风险与边界

- 桥是在**模拟 OpenCode 官方客户端**（UA、会话头、`<env>`、工具 stub、
  Bun 传输指纹），不是官方 API。免费权益仅限 OpenCode 客户端；网关
  可能随时更新或改变校验，并存在服务条款风险。
- 仅用于兼容性研究与个人路由；不绕过配额：出口 IP 配额耗尽仍 429，
  换 SID 无用。
- 本仓不改 uya-agent 源码；现有 conf 一律不动；新 conf 只用 `public`。
- 建议在配额重置后再补一次免费模型线上成功验证，并更新 §5.2。

## 7. 相关文件

- 新建桥接 conf：
  `/home/winger/opencode.deepseek-v4.1-flash-free.bridge.conf`
- 原 Go conf（未改）：
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf`
- 桥脚本/自测（工人 A）：
  `scripts/opencode_free_bridge.mjs`、
  `scripts/opencode_free_bridge.sh`、
  `testdata/opencode_free_bridge/selftest.py`
- 设计索引：`DESIGN.md` §19.59
