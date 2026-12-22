# OpenCode V2 免费模型：门槛、原生单文件兼容与验证状态

> 记录日期：2026-12-20（UTC；本机时区 +0800）；2026-12-21 复测见
> §4.7，本轮行为变更见 §5.5，最新验证状态见 §9.3。
> **2026-12-21 翻案**：同分钟同 key 对照（§4.8）与官方 CLI 逐字节
> 抓包（§4.9）推翻了本文「剩下的 429 是出口 IP 配额窗、不是代码
> 问题」的口径。受影响并已就地改写的：§1、§3 第 4/5/6/7 条、
> §4.5/§4.6/§4.7、§5.2/§5.3/§5.4/§5.5、§6.2、§7.1、§8.2、
> §9.1/§9.2/§9.3、§10、§11。12-20 的实测数据一律保留为历史现场。
> **2026-12-21 第二轮跟修**：P189（`e5f3921` / `a3c6d12`，已落 main）
> 与 P205（`1c17247` / `3527085`）落地后，本文把「预先按 `-free`
> 后缀改路」「compat 按 host + 后缀自动开」这类**已被砍掉的旧判据**
> 描述一律改成**反应式**口径（§5.5 / §6.1 / §8.1 / §9.1 / §11）；
> 离线判据从 7 条腿跟到那一轮的 **20 腿（A–T）**；P209 之后现状是
> **27 条腿（A–Z + AA）**（§9.1）。同日
> 11:14–11:58Z 两组实验（CH 的 `0x11ec` 变体探针 + node 零代码
> 判据）记在新增的 **§4.10**，§10 的成本排序据此重排。
> **2026-12-21 第三轮（下午定界）**：14:42:49Z–15:17:45Z 固定 TLS、
> 只改 `body.tools` 的四组共 **11 发**记在新增的 **§4.11**，官方 17 行
> 请求头的逐行对齐度记在 **§4.12**；换桶项已找到 = tools 内容原文。
> **2026-12-21 第四轮（15:22Z 决定性一发）**：uya **自研栈** + 官方 12
> 项 tools 原文（临时 env 开关，另一棵 worker 树、未提交）= **HTTP 200
> `pong`**，记在新增的 **§4.13**。它推翻了第三轮里「还差 TLS 栈差分」
> 那一半：换桶项与**放行项是同一个东西**，TLS 层与 ML-KEM 不必做。
> §4.11 结论三、§4.12 末、§9.2 / §9.3 / §10 据此补正；线上 200 的口径
> 改成「诊断通路已实证、未进 main、缺同分钟对照」。
> **2026-12-21 第五轮（15:45Z 最后一发，sub-63）**：A′（官方 12 逐字
> 在前 + 追加 uya 非同名 25 项 = 37 项）在 uya 栈上 **429 free 桶**
> （新增 **§4.14**）⇒ **能力保全校不存在**，门槛收敛成**一层**：
> `body.tools` 必须**整份**等于官方那 12 项清单。§10 第一顺位改为
> P208（正式实现，进行中），「TLS 逐字节差分 / `0x11ec` ML-KEM」整条
> 降级为**不必做**。本轮仍**只改文档**：不动任何 `.uya`、不打线上、
> 不 commit。
> **2026-12-21 第六轮（23:42Z 线上确认，本轮翻案）**：main（含 P209，
> `f92c857`）的 `./build/uya-agent` 走**默认档** —— 不设任何
> `UYA_AGENT_OPENCODE_MANIFEST`、照发 uya 自己那 32 项表 —— 在真网关
> 拿到一发 **200 `pong`**（新增 **§4.15**，`/tmp/p209live/`）。⇒
> 第五轮那句「`body.tools` 必须**整份**等于官方那 12 项清单」**作为
> 放行门被证伪**：清单对齐既不是充分条件、也不是必要条件 ——
> **tools 决定请求归到哪个配额桶，该桶当时有没有额度决定 200 还是
> 429**。受影响就地补正：§1、§3 第 3 条、§4.10C、§4.11 结论二/三/四、
> §4.13、§4.14、§5.4、§5.5、§9.2、§9.3、§10。「TLS 逐字节差分 /
> `0x11ec` ML-KEM 不必做」这条不变（仍成立）。P209 的「默认保住 32
> 项 + 真遇 `FreeUsageLimitError` 才反应式换官方清单」正是这个认识下
> 的最小代价形态：23:42Z 这发一发都没多花。本轮只改文档，外加两处
> 注释里的数字（「22 项」→「25 项」）；不打线上、不 commit。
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
   **2026-12-21 订正**：本条里「Bun 的 ClientHello(JA4) 栈指纹」已
   降级 —— JA4 相等不等于 CH 一致（§4.9），且非 Bun 的 OpenSSL 腿也能
   穿透到配额业务层（§3 第 4 条）；「门槛」这个框架本身仍成立，但
   uya 当前 429 的主嫌是**请求构造**而不是配额（§4.8）。

原生单文件方案已实现（方案 B，P187 + sub-15 `25a9cf9`）：uya-agent 自带
TLS1.3 与 Bun ClientHello/HTTP1 profile，并内置 compat 头集/`<env>`/
强制流式/时间编码会话 id。
**2026-12-21 翻案**：本段原先写的「当前剩余阻塞是出口 IP 免费配额窗
口反复耗尽，不是客户端门槛或代码失败」**已知不成立** —— 同一分钟、
同一出口 IP、同一把 key 下 CLI 200 而 uya 429（§4.8）。阻塞点改判为
**请求构造差异**，并定案在 `body.tools` 的**内容**：内容决定请求归到
哪个配额桶（§4.11）。**（23:42Z 再补正，§4.15）**main（含 P209，
`f92c857`）的**默认档** —— 完整 32 项工具表、不发官方清单 —— 在真
网关拿到一发 **200 `pong`**，而此前同日 14:4x–15:1xZ 同一张表是
429 ⇒ 「必须换成官方 12 项才放行」**不成立**：**tools 决定归桶、
额度决定放行**。别写成「已可用 / 已解决」—— 配额耗尽时照样 429。

| 路线 | 端点 | 结果（2026-12-20 实测/核对） |
|---|---|---|
| Go 目录 + conf key | `/zen/go/v1` + chat | 免费模型 400；`subq-savant-1.4-free` 200 |
| V2 直连 + API key | `/inference/openai/v1` | 免费模型 429；仍需客户端门槛 |
| 原生 uya-agent 直连 V2 | `/inference/openai/v1` | TLS1.3 通，429 JSON（改判 §4.8） |
| 官方 CLI（Bun） | V2 主目录 | 12-20 曾 429；12-21 同刻同 IP 200 `pong` |

**2026-12-21 复测补充**（完整数据见 §4.7）：Go 端点今天起对缺
`x-opencode-session` 的请求一律 400 `MissingSessionID`，补上该头后
`subq-savant-1.4-free` 仍是 200；而 `deepseek-v4.1-flash-free` 在
Go 路由上**补不补官方客户端头都是同一个 400** —— 目录判定发生在
客户端门槛之前，补头救不了 Go 路由。本轮据此加了 Go→V2 自动改路
（§5.5；P189 起为**反应式** —— 网关真回那条 400 才换 path）。

**2026-12-21 同分钟对照（§4.8）**接着推翻了 §1 结论段与 §4.5/§4.7
留下的「配额窗」读法：同一出口 IP、同一把 key，CLI 两发 200 `pong`，
uya 同刻 429
`FreeUsageLimitError`。本文各处「是出口 IP 配额窗、不是代码问题」的
句子一律按 §4.8 改判；12-20 那批「CLI 也 429」的数据保留，但**不再**
能当 uya 侧 429 的免罪解释。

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
3. **`tools` 数组的内容决定请求归到哪个配额桶**（2026-12-21 §4.11
   实测定案）：起作用的既不是条数、也不是名字集合或 schema 形状，
   而是每一项的**内容原文**（描述文本 + parameters）。本条旧的
   「至少含 2 个白名单名、uya 自带 `read`/`glob`/`grep`/`bash` 数量上
   满足」**作废**。**（23:42Z 订正，§4.15）**本节原先把它写成
   「必须含官方 12 项逐字原文」这道**放行门**，同样不成立：默认档那
   32 项表（不含官方原文）在真网关拿到 200，而官方 12 项原文在 node
   栈仍是 429（§4.11）⇒ **归桶看 tools，放行看该桶当时的额度**。
4. **传输层需要 Bun 的 TLS ClientHello+HTTP/1 栈指纹**（2026-12-21
   降级，见 §4.9）：原记「同一份官方请求逐字节重放在 curl /
   Node(undici) / Python(OpenSSL) 全部 429，官方 CLI 跑 Bun 所以
   200」。今天同一条官方请求（头/body 逐字节照抄）经**非 Bun** 的
   OpenSSL 腿也**穿透到了配额业务层**（拿到
   `429 FreeLimitGoActiveError`，不是被 CF 挡在门外），但错误桶变了
   ⇒ 「必须 Bun」至多说明**换传输层会换判定**，并未被干净证明；
   来源论文的「全部 429」也从未按 `error.type` 分桶复核（**未证**）。
   **2026-12-21 15:22Z 终判**：本条作为**门槛**已被证伪 —— uya 自研
   TLS 栈（非 Bun、CH 无 `0x11ec`）+ 官方 tools 原文 = **200**
   （§4.13）。传输栈只解释了 node 那条腿自己的 `go_active`。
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
     `b3`/`traceparent`、`Accept-Encoding`。05:0xZ 的「实测非必需」
     （§4.6）**仅在官方 Bun 栈内验证过，不可外推到「非 Bun 客户端 +
     缺这些头」的组合**（2026-12-21 改，见 §4.9）；今天抓包也确认
     官方确实全部照发，`Accept-Encoding` 本仓仍未发。
6. **「所有失败统一回同一个 429」过粗（2026-12-21 修订）**：网关错误
   实测**可分桶** —— `429 FreeUsageLimitError`、
   `429 FreeLimitGoActiveError`（`reason:"go_active"`）与
   `402 Payment Required` 各自出现过（§4.9）。今后判据是**比
   `error.type`**，不是只看状态码。保留：缺 env / 工具不足 / 会话 id
   非时间编码仍统一回 `FreeUsageLimitError`（§4.6 实测）。
7. **「配额按公网出口 IP 计」已被证伪（§4.8）**：同一出口 IP、同一
   分钟、同一把 key，CLI 200 而 uya 429。真实计数维度（账号 / org /
   session / 客户端）**未证**。仍成立的两条：换会话 id 不改变额度、
   任意非时间编码假 hex 会被直接拒（§4.6）。

因此：uya-agent 直接带着 key / `Bearer public` 打 V2 端点仍会被挡；
官方 CLI 之所以能用，是因为它同时具备以上全部条件。本轮原生方案已
在代码上补齐 1–5（见 §6–§8），离线验收通过。
**2026-12-21 修订末句**：原先写的「但 6–7 的配额仍按出口 IP 计，耗尽
时官方 CLI 一样 429」里，「按 IP 计」已被 §4.8 证伪；「官方 CLI 也会
429」在 12-20 确实发生（§4.1/§4.6），但 12-21 同刻它是 200，所以那句
**不能**再当作 uya 侧 429 与请求构造无关的证据。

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
- 结论（当日）：免费 200 成功线上验证仍未完成，被配额/网络窗口阻塞；
  原生请求目前只证明到「TLS1.3+Bun JA4+HTTP1 通路握手成功、拿到 429
  JSON」。（05:0xZ 的后续实测与时间编码结论见 §4.6。）
- **2026-12-21 翻案**：上条的「被配额/网络窗口阻塞」改判为「被请求
  构造差异阻塞」—— 同 IP 同分钟 CLI 是 200（§4.8）。且「拿到 429
  JSON」只证明**穿透到了业务层**，不证明传输层无关：换传输层会换到
  另一个错误桶（§4.9 的 MITM 腿）。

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
  请求带，本仓暂未发）。
  **2026-12-21 限定**：这组「实测」是在 **Bun 内部**改字段做的，
  从未验过「非 Bun 客户端 + 缺这些」的组合，**不可外推**；今天抓包
  确认官方全部照发（§4.9），本仓这条从「已知无关」降级为缺口。
- key 差别：旧 `opencode-suppurt.conf` 的 key 已被 opencode CLI 移除
  Go 集成（`credential removed integrationID=opencode-go`），当前 CLI
  存的是 OpenCode Console 集成（与本机
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf` 同一把）；
  native conf 已改用这把 Console key（值不抄进文档）。原
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf` 仍指向
  zen/go 路由（会 400），不要改它。
  **2026-12-21 补正**：credential 表里 2026-12-20T09:14:07Z 之后
  `active=1` 的是**另一把**（`OpenCode Console 2`，sha256 前缀
  `9231ef13`）；上面提到的那把 Console key（前缀 `053d3291`）当天就
  被置 `active=0`，而 native conf 与旧 conf 钉的都是**已停用**那把
  —— 见 §4.8。
- 05:2xZ–05:27Z 期间：同一把 Console key + 真实 pid（时间编码
  sid）的 Bun 请求 200；官方 `opencode run --model
  opencode/deepseek-v4.1-flash-free` 05:25Z 也 `pong`。但 05:44Z 起
  官方 CLI 与 uya 都 429（`FreeLimitGoActiveError` /
  `FreeUsageLimitError`，`Retry-After` 约 3600–4400s；05:48Z 的
  `Retry-After` 为 4078）；05:46Z native conf 单发 429、05:54Z 仍 429。
  说明（当日判读）是账号/出口的免费配额窗口反复耗尽，不是代码失败。
  **2026-12-21 翻案**：这句判读已被 §4.8 推翻 —— 12-21 同分钟、同
  IP、同 key 下 CLI 200、uya 429。12-20 的「CLI 也 429」只是当时的
  共同时刻现象，不能外推成「uya 的 429 与请求构造无关」。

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

**2026-12-21 稍后的翻案（本节数据保留）**：本节写于 12-20 的 23:17Z
那轮，当时把 V2 的 429 读成配额窗；同日 09:2xZ 的同分钟对照显示
CLI 200 / uya 429（§4.8），该读法作废。本节 native conf 用的 key
（sha256 前缀 `053d3291`）当天 09:14:07Z 起已是 `active=0`；换
active 那把（`9231ef13`）后仍 429 ⇒ key 因素已排除。

### 4.8 2026-12-21 同分钟同 key 对照（「按出口 IP 计」被证伪）

被测与网络（产物目录 `/tmp/ab132/`）：

- 被测二进制 `/home/winger/uya-agent/build/uya-agent`，version
  `1.3.0`；官方 CLI `/home/winger/.opencode/bin/opencode`，version
  `2.0.29`（`serve --stdio --port 0`，cwd 隔离在 `/tmp/ab132`）。
- **两腿都直连**，出口 IP `120.229.202.205`；conf 内
  `unset UYA_AGENT_PROXY`；本机**无 IPv6 路由** ⇒ 不存在「Bun 换了
  另一个出口」这个混淆变量。
- 两腿用**同一把 key**（sha256 前缀 `9231ef13`，即 credential 表里
  `active=1` 那把；明文一律不抄进本文）。

| 时刻（UTC） | 腿 | 结果 |
|---|---|---|
| 09:22:28–09:22:33 | CLI 直连真服务器 | 200，输出 `pong` |
| 09:22:43–09:22:45 | uya native conf | 429 `RA 3950` |
| 09:23:00–09:23:02 | uya Go conf（自动改路） | 429 `RA 4396` |
| 09:23:19–09:23:21 | uya active key、`--api-retry-max 0` | 429 `RA 4016` |
| 09:23:38–09:23:43 | CLI 第二发 | 200，输出 `pong` |
| 09:25:20 | uya 再一发（响应头落盘） | 429 `RA 4329` |

观察（事实）：

- **本表那几发跑在 P188 语义的产物上**（按 `-free` 后缀**预判**改路
  / 开 compat）。P189 已把这两条改成**反应式**（§5.5），所以表里
  「自动改路」那一行记录的是**当时**的行为，不是现状判据。
- CLI 两发的 stderr 里 `429` / `FreeUsageLimit` / `QuotaExceeded`
  计数为 **0**（`grep -c` 实测），stdout 是 `pong`。
- uya 的 429 响应头（`/tmp/ab132/uya_dbg.txt`）：`HTTP/1.1 429 Too
  Many Requests`、`Server: cloudflare`、`Cf-Placement: remote-IAD`、
  `x-opencode-log-id: 01a297eb-…`、`CF-RAY: a6d5d6bfc92668f2-SEA`、
  `Retry-After: 4329`。
- ⇒ **「免费配额按公网出口 IP 计」被直接证伪**：若真按 IP 计，同 IP
  同分钟的另一条腿必然一起 429。§1 / §3 第 7 条 / §4.5 / §4.6 /
  §4.7 / §5.3 / §9.2 / §9.3 里「不是 uya 的构造问题」那句现在必须
  读作**已知不成立、待修**；剩下唯一的解释变量是**请求指纹**。
- 附带现象（**未证**，只记不判）：同一分钟四发 uya 的 `Retry-After`
  落在 3950–4396 之间不等；单一出口窗一般给同值，真实计数维度
  （账号 / org / session / 客户端）**未查**。

key 这一支已排除（credential 表，只读查）：

- `~/.local/share/opencode/opencode.db` 的 `credential` 表里
  `integration_id=opencode` 有**两把** Console key：
  - `OpenCode Console`：`active=0`，`time_updated` =
    `2026-12-20T09:14:07Z`，sha256(key) 前缀 `053d3291`，长 51；
  - `OpenCode Console 2`：`active=1`，`time_created` 同刻
    `2026-12-20T09:14:07Z`，前缀 `9231ef13`，长 51。
  即 12-20 09:14:07Z 那一次是**换 key**（停用旧 + 新建 active），
  此前没人记过这件事。
- 各 conf 钉的是哪把（只记前缀，不记明文）：
  `opencode.deepseek-v4.1-flash-free.conf`、`….native.conf`、
  `opencode-ds-v4.1-flash-free.conf`、
  `opencode.subq-savant-1.4-free.conf` = `053d3291`（**已停用**）；
  `opencode-suppurt.ds4.1flashfree.conf` 与今天新增的
  `opencode.deepseek-v4.1-flash-free.active2.conf`（权限 600）
  = `9231ef13`（active）。
- ⇒ §4.6 / §8.4 的「native conf 已改用当前 Console key」**不成立**，
  它钉的是停用那把。但换成 active 那把后**仍 429**（09:23:19Z
  `RA 4016`；`….active2.conf` 单发 `RA 3786`）⇒ key 因素排除，
  与上面那张对照表合起来，剩下的解释只剩**请求指纹**这一支。

**P206 之后的同分钟复照（14:33Z / 14:34Z，`/tmp/p207/`）**：三腿都跑
在含 P206 的产物上 —— U1 = 配了抓包里那对真 org-id / project 身份
env，U2 = 同一产物**不配**身份 env，C = 官方 CLI v2.0.29。身份值只
从 `/tmp/cap133` 读进 shell 变量，不落盘、不进仓（timeline 里只留
`org_len=30`、`proj_len=40` 两个长度）。

| 时刻（UTC） | 腿 | 结果 |
|---|---|---|
| 14:33:23–14:33:25 | U1（P206 + 身份头） | 429 `FreeUsageLimitError` |
| 14:33:25–14:33:27 | U2（P206 无身份 env） | 429 `FreeUsageLimitError`，`RA 3960` |
| 14:33:27–14:33:33 | C 官方 CLI | **200** `pong`，rc=0 |
| 14:34:49–14:34:51 | U1 第二发 | 429 `FreeUsageLimitError`，`RA 4167` |
| 14:34:51–14:34:54 | C 第二发 | **200** `pong`，rc=0 |

⇒ 与上面 09:2xZ 那张表是同一个分桶事实，但**变量已经换过一轮**：
P206 的逐字节头序、小写 `x-session-id`、`Accept: */*`、
`b3` + `traceparent`、真 org-id 与真 project hash **都没有换桶**——
配身份头的 U1 与不配的 U2 落**同一个** `FreeUsageLimitError`，同分钟
的 CLI 仍是 200（U1/U2 两发的 stdout 全空、rc=3）。所以「HTTP 层
的身份与报文形状」这一支到此**试过并排除**：§4.10 末句与 §10 原第
2 条那个「下一轮做身份对齐」的方向已作废（见 §10）。

### 4.9 2026-12-21 官方 CLI 真身逐字节抓包

方法（产物 `/tmp/cap133/`，仓内零改动）：只读 CONNECT 中继
`relay.py` 三模式（`passthrough` / `chonly` / `mitm`）+ 自签 CA 做
MITM。Bun **实测信任** `NODE_EXTRA_CA_CERTS` / `SSL_CERT_FILE`，
所以 MITM 腿能解出明文；CLI 跑在隔离 env（`XDG_*` →
`/tmp/cap133`、`--standalone`，不碰用户常驻 serve），
`~/.local/share/opencode` 全程只读。

**TLS ClientHello**（uya 变体 B vs CLI 两发）——逐项全同：17 个
cipher suites（含顺序）、13 个 extension（含顺序）、compression
`[00]`、legacy_version `0303`、supported_versions `0304,0303`、
ALPN 仅 `http/1.1`、`psk_kex_modes=[01]`、`signature_algorithms`、
`ec_point_formats=[00]`、session_id 32B、CH 后紧跟 dummy CCS。

- **双方都不带 GREASE**；**CLI 第二发也不带 `pre_shared_key`**
  ⇒ Bun 自己不做 PSK 会话恢复，本仓「无会话恢复」不算差异项。
- 只有两处差异：

| 项 | CLI（Bun 真发） | uya（变体 B） |
|---|---|---|
| `supported_groups` | `0x11ec,0x001d,0x0017,0x0018` | 仅 `0x001d` |
| `key_share` | `0x11ec` kexlen=1216 + `0x001d` 32B | 仅 `0x001d` 32B |
| CH 消息长 | 1489 B | 263 B |

- `0x11ec` = X25519MLKEM768；那 1216B 是 ML-KEM-768 的 1184B 封装值
  加 32B x25519 混合公钥。
- JA4 两侧字符串**相等**（本工具口径
  `t13d1713h1_5b57614c22b0_1d063907b16b`）。
- ⚠ 顺带发现：§6.2 记的第三段 `b1c500512439` 用 70+ 种标准/变体口径
  **都复现不出来**（ciphers 段 `5b57614c22b0` 完全复现）—— 疑为当时
  私有脚本口径；此处如实标注，**不假装对得上**。
- **关键推论**：JA4 **不编码扩展的取值**（groups 列表、key_share
  长度、任何扩展值都进不了哈希）。所以「JA4 一致」从今往后**不能**
  当「CH 一致」的证据 —— §3 第 4 条与 §6.2 据此下过的「指纹一致」
  类结论一律降级为「JA4 相等，CH 内容级另有两处已知差」。

**HTTP**（MITM 抓到主 POST 全量明文 23041B = 头 805 + CRLFCRLF 4 + body 22232B）：

- 官方 body 顶层键：`model`、`messages`、`tools`、`stream`、
  `stream_options{include_usage:true}`、**`max_completion_tokens`
  = 32000**；**没有** `reasoning_effort`、**没有** `metadata` /
  `client_metadata`（sid 只走头）、没有 `temperature` / `store`。
- 官方 `tools[]` 每项 function 下带 **`strict:false`**（12 个：
  read/write/edit/glob/grep/shell/question/skill/subagent/webfetch/
  websearch/execute）。
- 本仓同腿实测（mock 网关落盘
  `/tmp/cap133/uya_http_summary.txt`）：发 `max_tokens`（落点
  `src/agent/ag_tools_schema.uya:740`）+ `reasoning_effort:"max"` +
  `metadata{session_id}`，32 个 tool **无 `strict`**。
- 官方头序（实测，**不是 ASCII 排序**）：`Authorization` 最前 →
  `Content-Type` → `User-Agent` → `b3` → `traceparent` →
  `x-opencode-client` → `x-opencode-org-id` → `x-opencode-project`
  （40hex 真 hash）→ `x-opencode-session` →
  `x-opencode-session-id` → `x-session-affinity` → 小写
  `x-session-id` → `Connection` → `Accept: */*` → `Host` →
  `Accept-Encoding: gzip,deflate,br,zstd` → `Content-Length`。
- 本仓实测序是 ASCII 排序（`Accept` 开头）、
  `Accept: text/event-stream`、大写 `X-Session-Id`，且**不发**
  org-id / 真 project hash / `b3` / `traceparent` / 小写
  `x-session-id` / `Accept-Encoding`
  ⇒ §7.1「Bun 的 HTTP/1 头序是 ASCII 排序」**与实测不符**，
  §8.2/§10 的「实测非必需」证据来源不足（见下）。
- sid 形状两侧同族（官方 `ses_d67eb7bebffe…`、本仓
  `ses_d6806e625ffe…`，都带 `ffe` 时间编码）⇒ 会话 id 这一关
  **已不是**本轮的差异项。

**最重要的旁证**（把「配额 / 门槛」二元论拆成三元）：

- 同一发官方请求（头/body 逐字节照抄）经 **MITM 腿**（上游 TLS 换成
  python/OpenSSL，**非 Bun CH**）时，CLI 自己拿到 `429
  FreeLimitGoActiveError`（`reason:"go_active"`，`Retry-After`
  4276/4442）；经 **passthrough 腿**（Bun 原生 TLS）是 **200**
  `pong`（`/tmp/cap133/cli_run1.out`，rc=0）。
- ⇒ ① 非 Bun 的 OpenSSL CH **能穿透到配额业务层**，不是被 CF 挡在
  门外；② 但换掉传输层会换到**另一个错误桶**，所以「拿得到 429
  JSON」**不等于**「传输层无关」。
- 同刻对照：`gpt-6-luna` 走 `/responses` → `402 Payment Required`
  （余额）⇒ 错误码确实可分桶（§3 第 6 条据此修订）。
- **下一轮判据由此明确**：比对 `error.type`
  （`FreeUsageLimitError` vs `FreeLimitGoActiveError(go_active)` vs
  `402`），而不是只看是不是 429；只看状态码会把「构造问题」误读成
  「配额没了」。

### 4.10 2026-12-21 11:14–11:58Z：`0x11ec`（X25519MLKEM768）是本网关的强制项

两组实验。证据目录：CH 变体探针
`/tmp/cap133/caps/p2905494-00*/`（`chonly` 中继，只留本机 CH）与
`/tmp/cap133/caps/p2905496-00*/`（`passthrough` 中继，同时留网关
首段）、node 零代码判据 `/tmp/mlkemprobe/`；解析脚本
`/tmp/cap133/ch_parse.py`。**CH 变体是 uya 侧的临时改动，未合入
本仓**（合不合入不在本文范围，本文只记判据）。下面 record 长一律
指 **CH 记录载荷长**（不含 5 字节记录头）。

**A. CH 变体探针：网关不但看 `0x11ec`，还校验键内容**

| 变体 | CH record | 网关反应 |
|---|---|---|
| 基线（无 `11ec`） | 267 | 到业务层 |
| 只列 `11ec`、不给键 | 273 | **HRR 硬要 `11ec`** |
| `11ec` 放偏好表**末尾** | 273 | 同上：**照样只要 `11ec`** |
| 假键：随机 1216B | 1493 | **fatal `decode_error(50)`** |
| 假键：canonical 全零 K | 1493 | 同上：仍 `decode_error(50)` |
| **真** ek（node 生成） | 1493 | **SH 立刻选 `11ec`** |

逐现场的字节级细节（都到 `/tmp/cap133/caps/` 里核对）：

- 基线：record **267**、groups 仅 `001d`、key_share 仅 `001d`/32
  （chonly 现场 `p2905494-001`/`-005`）。同一形状的**直连**那一发
  穿透到了业务层 —— 429 `FreeUsageLimitError`（该发的
  `Retry-After` 未落盘，本文不记数字；同构造的 11:58Z 现场见下面
  B 表）。其余五发（passthrough 腿 `p2905496-001…005`）全死在 TLS
  层：两发 HRR、两发 fatal alert、真键那发拿到 SH 却被**本仓**拒收
  ——**一次都没到业务层**。
- 只列不给键：record **273**、groups
  `11ec,001d,0017,0018`、key_share **仍只有** `001d`/32
  （`p2905494-002`/`-006`）。
- `11ec` 放末尾：record **273**、groups 改成
  `001d,0017,0018,11ec`（`p2905494-004`/`-008`）。
- 假键两发：record **1493 = 官方同长**（`p2905496-002`/`-004`）。
- 真键：record **1493**，把 random / sid / SNI / key_share 的**取值**
  抹掉后与官方 `caps/003_*` **逐字节差异 0**（`p2905496-005`）。
  那把 ek 出自本机 node `v24.13.1`（内嵌 OpenSSL `3.5.5`，本机
  `node -p process.versions.openssl` 现测）的 `ml-kem-768` 密钥对。
- 六个变体（chonly 中继留了 10 份 CH 现场）的 JA4 **全等于**
  `t13d1713h1_5b57614c22b0_1d063907b16b`（与官方 CLI 也相等）——
  **关键推论：JA4 看不见扩展的取值**。所以「JA4 一致」从今往后
  **不能**当「CH 一致」的证据；§3 第 4 条与 §6.2 据此下过的
  「指纹一致」类结论一律按 §4.9 降级。
- HRR 现场（`caps/p2905496-001`，服务端首段 99B；`-003` 同形）：
  消息类型 `02`、suite `1301`、ext `002b`=`0304`、ext `0033`
  **长度只有 2B**（仅组号 `11ec`、无 key_exchange）、**无 cookie**
  扩展、`session_id` **原样回显**、legacy_random
  `cf21ad74e59a6111…`。⇒ 偏好顺序不决定选组：**`11ec` 出现即
  强制**，网关只要这一个组。
- 假键现场（`caps/p2905496-002`/`-004`，服务端首段 7B）：
  `15 03 03 00 02 02 32` = fatal / `decode_error(50)`，**连
  ServerHello 都没有**；`-004` 那把是 FIPS 203 口径下 canonical
  的全零 K（1216B 里 1152 个零字节）也照样被拒 ⇒ 网关**真在解析
  校验 ML-KEM 封装键**，**没有「塞假字节冒充形状」这条路**。
- 真键现场（`caps/p2905496-005`，服务端首段 3934B）：SH record
  **1210**、suite `1301`、ext `0033` 的 `ke_len=1120`（按 RFC 9469
  的定长构成 = 1088B 封装值 ‖ 32B x25519）、**无 cookie**。与四条
  历史 CLI 真发腿（`caps/p2642453-001`、`p2651389-001`、
  `p2665869-001`、`p2704632-001`，都是 `models.opencode.ai` 那条）
  同形：四次的 SH 全是 `rec=1210 / suite=1301 / grp=11ec /
  ke=1120` ⇒ 「网关选中混合键」是这台网关的常态，不是本轮探针
  造成的偶发。

**B. node 零代码判据（11:57Z 与 11:58Z 两发，相隔 60 s）**

| 时刻（Z） | 腿 | 结果 |
|---|---|---|
| 11:57 | node，CH 含**真** `11ec` | 429 `FreeLimitGoActiveError` |
| 11:58 | uya 基线（本仓 CH + 本仓报文） | 429 `FreeUsageLimitError` |

两发的时刻由落盘时间佐证（本机 +0800）：node 那发的 CH 落在
`caps/p2997719-001/01_client_flight.bin` = 19:57:34（= 11:57:34Z；
它的输入 `req.bin` 早 23 s 写在 19:57:11），uya 那发落在
19:58:34 → 19:58:36（= 11:58:34Z 起；`uya_out.txt` 19:58:34、
`uya_err.txt` 19:58:36）。⇒ **两发相隔 60 秒、跨了一分钟**，这组
不是 §4.8 那种严格同分钟对照：它只支撑「两者落进不同的
`error.type` 桶」，不支撑分钟级配额的排除。

两发的现场细节：

- node 腿（`/tmp/mlkemprobe/probe.mjs`）：429
  `FreeLimitGoActiveError`（`reason:"go_active"`）。CH 现场
  `caps/p2997719-001` —— record 1481、groups 首项 `11ec`、
  key_share `11ec`/1216 + `001d`/32，**JA4 与官方不等**
  （3 ciphers / 11 扩展：`t13d0311h1_55b375c5d22e_4385a920e12e`）。
  头/body 逐字节照抄官方模板
  `caps/p2704632-003/10_plain_req.bin`，落盘
  `/tmp/mlkemprobe/req.bin`（22955B = 头 719 + CRLFCRLF 4 +
  body 22232），只重签官方时间编码 sid、并**删掉
  `Accept-Encoding`**（声明的偏离）。头块 719 对官方 805 的 86B
  差额可逐项对上：删掉那一行 42B + `Authorization` 写成占位符
  `__KEY__`（发送时才注入，见 §12）省 44B；body 与官方同长。
  两处「头 + body」都不含分隔头与 body 的那个 CRLFCRLF。
  该腿 stdout 未落盘，所以本文**不记**它的 `Retry-After`。
- uya 腿（11:58:34Z 起，盘据见上）：`/tmp/mlkemprobe/uya_err.txt`
  —— `网关 error.type=FreeUsageLimitError`、`Retry-After=4167`。
  这一发的产物**已含 P189 + P205**：同一份 stderr 里先印了 P189
  的自动开行「免费模型 … **在 V2 端点**：已自动开启 OpenCode 兼容」
  ，又用了 P205 重写后的 429 文案（两种可能并列 + 点名
  `error.type`）⇒ **body 键集已对齐、compat 已自动开，uya 仍独吃
  `FreeUsageLimitError`**。
- 对照上面 A 组那条基线腿（11:14Z；`caps/p2905494-00*` 的落盘时间是
  本机 19:13–19:14，可佐证到分钟）：它跑在 P205 落 main（本机
  19:35）之前，所以 A/B 两处的基线**不是同一个产物**；B 表这条才是
  「body 已对齐之后」的现场。

- 同日 10:10Z（本机 18:10）那条 **MITM 腿**（python/OpenSSL TLS +
  官方头/body，**无** `11ec`）拿到的也是 `go_active`
  （`/tmp/cap133/caps/p2704632-002`/`-003` 的 `Retry-After`
  **4276 / 4442**）——与今天 node 腿同桶。
- ⇒ **`0x11ec` 不是充分项**：它决定的是「能不能握手、会不会被
  选中」，**决定不了** uya 落的错误桶。三种客户端落三种
  `error.type`（`FreeUsageLimitError` / `FreeLimitGoActiveError`
  (`go_active`) / CLI 的 200）⇒ **网关按更细的身份分桶**，而带真
  `11ec` 的 node 腿与不带 `11ec` 的 MITM 腿落**同一个**桶 ⇒
  下一轮的差距在 **HTTP 层的身份与报文形状**：头序非 ASCII、
  `Authorization` 最前、`Accept: */*`、小写 `x-session-id`、
  `b3`/`traceparent`、`x-opencode-org-id`、真实 project hash
  （逐项现场见 §4.9）——**不是**先补 ML-KEM。
  **（14:33Z / 14:34Z 订正）**这一支 P206 已照做完：头序与大小写
  逐字节对齐、身份头取本机真值——**桶没换**，uya 仍独吃
  `FreeUsageLimitError`（§4.8 末）。故这句作为**当时的推论**成立，
  作为**后续方向**已出局；分桶项随后由 §4.11 钉在 `body.tools`；
  §4.13 一度把**放行项**也钉在同一处 —— **（23:42Z 订正，§4.15）放行
  看该桶当时的额度**，不是看清单。**TLS 栈那一层不构成门槛**不变。
- 这条腿**同时**排除两个假设：既不是「有 `11ec` 就能换桶」（它与
  无 `11ec` 的 MITM 腿同桶），也不是「JA4 不等才是因」（它 JA4 就
  与官方不等，却仍不进 `FreeUsageLimitError` 那一桶）。

**C. 本仓的一处真实脆弱点（代码缺陷，本轮不改，只记）**

- 本仓**不处理 HRR**：`uya/stdlib/lib/tls/ssl/tls13.uya:295-297`
  认出哨兵后直接 `return false`（注释即「变体 B 不应出现，直接
  失败」），既没有 cookie 通路也没有第二条 CH。
- 本仓**只接受 x25519 的 ServerHello**：同文件 `:250-262` 要求
  `key_share` 组必须是 `001d`、`ke_len` 必须是 32 ⇒ 真键腿那种
  `grp=11ec / ke_len=1120` 的 SH 也会被同一处拒掉（本仓没有
  decapsulate，本来也接不下去）。
- 于是「列进 `supported_groups` 但不带合法键」这个半吊子改法
  **会直接把通路打死**（网关必发 HRR，见 A），不是降级。要补
  `0x11ec` 就必须连 ML-KEM-768 keygen/decaps、混合密钥调度、
  HRR 重试**一起**补（成本与「与 200 无关」的改判见 §10 第 2 档）。
- **订正一条流传的说法**：`T13_HRR_RANDOM`（`tls13.uya:47-53`）
  钉的**就是** RFC 8446 的 32 字节哨兵 —— 本机把代码常量与现场
  HRR 的 legacy_random 逐字节比过：两边都是
  `cf21ad74e59a6111be1d8c021e65b891c2a211167abb8c5e079e09e2c8a8339c`
  ，**不是**「只有前 4 字节像」的非 RFC 值 ⇒ HRR 的**识别**不是
  「按这台网关钉死」、换 CDN 也不会因此失效；真正的风险是上面
  两条写明的「**识别得出来但不会重试**」。本轮不改代码。

### 4.11 2026-12-21 15:0x–15:1xZ 五发：桶由 `body.tools` 决定（node 栈）

**范围提醒**：本节 11 发**全部跑在 node / OpenSSL 栈上**，「两桶皆
429」只在这个栈上成立。uya 自研栈上「整份换成官方 12 项」是 **200
`pong`**（§4.13），而「官方 12 逐字 + 追加 25 项（37 项）」在两种栈
上都是 429（本节 15:06:19 与 §4.14）⇒ 换桶项 = `body.tools` 的内容
原文。**（23:42Z 订正，见 §4.15）**「清单是放行门」不再成立：默认档
32 项表同栈同 conf 直接 200 —— 正确口径是 **tools 决定归到哪个配额
桶、该桶当时有没有额度决定 200 还是 429**，清单对齐既不充分也不必
要；旧那句「通往 200 还差 TLS 栈」依旧作废。

四组定界实验、共 **11 发线上**（14:42:49Z–15:17:45Z，时刻均 UTC），
台账：`/tmp/bisect133/online.json` 3 发、`/tmp/toolsbisect/online.json`
3 发、`/tmp/fingerprint/online.json` 3 发、`/tmp/bound133/online.json`
2 发 —— 四个 `send.js` 各自带预算闸门，没打过。**其中 15:0x–15:1xZ
那五发**（fingerprint 3 + bound133 2）就是本节标题所指的「五发」。

固定量（四组同一个 TLS 栈、同一份基线报文、同一账号；身份值只在内存
回填，本文一律不记）：

- TLS = node `v24.13.1` / OpenSSL `3.5.5` 裸 `tls`，CH 含**真**
  `0x11ec`（即 §4.10B 那条 node 腿的栈）、ALPN `http/1.1`、peer
  `104.18.10.66` / `104.18.11.66`。
- HTTP 层 = uya 现成二进制打到**离线假网关**落盘的真实报文
  （`/tmp/toolsbisect/uya_req.redacted.bin`：头 671 + CRLFCRLF 4 +
  body 21370 B；顶层键序 `[model, messages, stream, stream_options,
  tools, max_completion_tokens]`、tools 32 项、messages 3 条）。
  秘密在盘上是 `__APIKEY__` / `__ORG__` / `__PROJ__`，发送时回填。
- 每发只换 4 处会话字段（重签官方时间编码 sid）、`Host: opencode.ai`、
  `Content-Length`。bisect133 那份同结构落盘 body 是 21362 B。
- **唯一变量 = `body.tools` 的组成。**

| 时刻(Z) | `tools` 组成 | 项 | body B | `error.type` | RA |
|---|---|---|---|---|---|
| 14:42:49 | uya 32 项原样（基线） | 32 | 21370 | `free` | 3743 |
| 14:44:37 | 同上，另插一行 `Accept-Encoding` | 32 | 同 | `free` | 3616 |
| 14:44:44 | 换成官方 12 项**逐字原文** | 12 | 20435† | `go` | 3675 |
| 14:50:10 | uya 截断到前 12（名字/形状仍 uya） | 12 | 12296 | `free` | 3819 |
| 14:50:49 | uya 前 12 **改名**成官方 12 个名 | 12 | 12290 | `free` | 3800 |
| 14:51:26 | 官方 12 − `additionalProperties` | 12 | 20109 | `go` | 3914 |
| 15:06:19 | 官方 12 逐字为前缀 + 其余 25 项 | 37 | 31917† | `free` | 3727 |
| 15:06:53 | 官方 12 + 追加 `bash` | 13 | 21090† | `go` | 4270 |
| 15:07:18 | 官方 12 + 3 项 uya（明细见下） | 15 | 22679† | `go` | 4279 |
| 15:16:50 | 官方 12 + 相似度榜前 12 项 | 24 | 25579 | `free` | 3912 |
| 15:17:45 | 官方 12 + 该榜前 12 里最大的 7 项 | 19 | 24061 | `free` | 3982 |

表例：`free` = `FreeUsageLimitError`；`go` = `FreeLimitGoActiveError`
且 `metadata.reason=go_active`；`RA` = `Retry-After`（秒）；† = 阶梯
口径（`/tmp/bound133/byte_ladder.tsv`，同一基线离线算，非 tools 开销
6901 B），未标 † 的是发送端记录的实发字节（`/tmp/bound133/online.json`
`body_bytes`、`/tmp/toolsbisect/SUMMARY.md`）——两种口径差 20–40 B，
**只在同口径内**比大小。14:44:44 那发是「uya 基线换 tools」，所以它
的 body 不是官方 CLI 自己那发的 22232 B（后者是抓包 body 长，§4.9）。

追加集明细（`/tmp/bound133/SUMMARY.md`、`closest_order.json`）：13 项
那发 = `bash`；15 项那发 = `bash` / `todo_write` / `worktree`；19 项
那发 = 该榜前 12 里体积最大的 7 项（`ask_user_question subagent_fork
ralph send_message set_title switch_model subagent_output`）；24 项那发
= 该榜前 12（再加 `workspace web_search job_kill interrupt_agent
exit_plan_mode`）。榜本身是静态可疑度打分（`/tmp/bound133/rank.js` →
`rank_table.tsv`），**不是**白名单：打分最高的 `ask_user_question`
（0.746）与打分偏低的 `switch_model`（0.411）在同一发里，一起失败。

**结论一：挪桶条件 = 含官方 12 项逐字原文 + 有界容忍。**

- **不是「条数对上就行」**：14:50:10（32→12，内容仍 uya）没挪。
- **不是「名字集合对上就行」**：14:50:49 把前 12 项的名字**按官方顺序
  改成官方那 12 个名**（`edit glob grep question read shell skill
  subagent webfetch websearch write execute`），描述与 parameters 仍
  uya，桶不动。⇒ 起作用的是每一项的**内容原文**（描述文本 + schema
  本身）。
- **也不是 `additionalProperties` 这个键**：14:51:26 从官方项上删掉
  它，仍是 `go`。两侧本来就同形的维度（外层键序 `type,function`、
  function 内 `name,description,parameters,strict`、`strict:false`、
  `parameters.type:object`）不是变量。
- **不是「前缀对齐就行」**：15:06:19 前缀是官方数组 13534 B 的**原始
  字节前缀**（bound133 的离线闸门按字节核过：13533 B + 下一字节 `,`），
  后面挂 uya 其余 25 项 → 退回 `free`。
- **尾巴的容忍度只在「挪桶」这一维成立**：13 项（15:06:53）与 15 项
  （15:07:18）照样挪到 `go`，但 `go` 仍是 429；而 37 项尾巴在 uya 栈
  上是 429 `free` 桶（§4.14）。**当时**据此写过「放行维度上至今没有
  任何带尾巴的构造拿到过 200，恰好 12 项整份是唯一实证过的形状」——
  **（23:42Z 订正，§4.15）这句作废**：默认档完整 32 项表（既不是
  12 项、也没有官方前缀）同栈直接 200 ⇒ 形状只决定**归桶**。

**结论二：界已被夹窄，但未定案 —— 这一条必须写成「未证」。**
同一基线的阶梯把三个界同时夹住（`/tmp/bound133/byte_ladder.tsv`）：

| 解释 | 本轮后的界区间 | 状态 |
|---|---|---|
| 按 extras 字节 | 容忍预算 ∈ (2244, 3602] B；整 body ∈ (22679, 24037] | 未证伪 |
| 按条数 | 项数界 ∈ (15, 19]（即 16–18 之间） | 未证伪 |
| 按具体项（H_comp） | 单毒项假设下毒项 ⊆ 15:17 那 7 项 | 未证伪 |

H_size 与 H_comp **用掉 2 发预算也没分开**：19 项那发既比 15 项锚点多
4 项、又多 1358 B，两个变量同向。判据还差一发 `n19tiny`（官方 12 逐字
+ 7 个未试过的最小项，extras 1541 B → 19 项 / tools 15075 B / body
21976 B，比**已通过**的 22679 还**低 703 B**）：拿 `go` ⇒ 条数界与字节
界同时被证伪、H_comp 成立、白名单可 +7；仍 `free` ⇒ 条数界 ∈ (15,18]
或「看着最无害的小项」里也有毒。**`n19tiny` 本轮没打**，界的位置至今
**未证**。15:16 独有的 5 项（`workspace web_search job_kill
interrupt_agent exit_plan_mode`）在 H_comp 下**未被指认为毒**；
`off_uyaorder`（官方 12 不放在前缀）这条 variant 在 `send.js` 里有、
**从未打过**，所以「必须占前缀」也没证。
**（15:45Z 补，见 §4.14）**上面这三行的界只描述**挪桶**。放行那一维
当时的界看着像收到 **0** —— 带任何 uya 尾巴的构造**在那批时段**都没
拿到过 200 ⇒ H_size 与 H_comp 谁对**不再是 P208 的前置问题**（它只
决定「将来若要捎带几项能力，界在哪」），`n19tiny` 因此不必再花线上
预算。**（23:42Z 订正，§4.15）**「放行界 = 0」是把「没额度」读成了
「形状有毒」：默认档整份 32 项（连官方前缀都没有）同栈同 conf 直接
200 ⇒ 放行不按形状计，这三行只约束**归桶**那一维。

**结论三（写作时的口径，先被 §4.13 推翻一半、再被 §4.15 推翻另一半）：
在 node 栈上挪桶 ≠ 放行。** 这 11 发**全是 429**，两桶
`Retry-After` 同量级（`free`
3616/3727/3743/3800/3819/3912/3982，`go` 3675/3914/4270/4279），这一
组里没有一发拿到 200。**当时**据此推断「tools 对齐只把 uya 从像陌生
客户端挪成像有 Go 订阅但被限，通往 200 的那一层在 TLS 栈」——这个
推论**错了**：§4.13 用 uya 自研栈（非 Bun、CH 无 `0x11ec`）发同一份
官方 12 项原文拿到 **200 `pong`**。**（23:42Z 再订正，§4.15）**紧接
着那半句「于是放行项 = 官方 12 项清单」**也错了**：默认档 32 项表同
栈同 conf 直接 200。成立的部分只剩「换桶条件是 `body.tools` 内容」
与「node 栈上两桶皆 429」；被推翻的是「200 还差 TLS 差分」与「200
差一份官方清单」—— 前者因为 node 的 `go_active` 是 node 自己的栈指
纹（§4.12 末），后者因为这 11 发全 429 首先反映的是**当时两个桶都没
额度**，不是形状不行。

**结论四（方法论；钉的是「归桶」那颗钉子，不是「额度」那颗）**：
15:06:19 拿 `free`、34 s 后的 15:06:53 拿 `go`（**同一分钟内**的两
发）；15:07:18 拿 `go`、9 分半后的 15:16:50 拿回 `free` —— **同账
号、同基线报文、同 TLS 栈**，只差 `tools` 尾巴。⇒ **归桶是请求态**，
不随时间漂。§4.8 已证伪「按出口 IP 计」、§4.7 末已证伪「换 key」。
**（23:42Z 订正，§4.15）**本条原先据此写的「『等配额窗』这个解释已被
彻底关死、以后任何『再等一会儿就有了』都不许写」**过头了**：被关死
的只是「同分钟内 429 与 200 之差能用配额窗解释」—— 那一维确实是归
桶差；**跨分钟同一份报文可以从 429 变 200**（同一份 32 项基线
body：14:42:49Z 是 `free` 429，23:42Z 是 200 `pong`，§4.15）⇒ 额度
窗是**放行**这一维的变量，撞 429 时 `Retry-After` 仍然要读。

**顺带**：14:44:37 那发（同栈、同 body，只在 `Host` 之后插
`Accept-Encoding: gzip, deflate, br, zstd` 一行）与 14:42:49 落**同一
个** `free` 桶 ⇒ **Accept-Encoding 与分桶无关**（§10 第 5 条据此改判；
它剩下的理由只有「本仓没有解压器」，不再可能换来 200）。网关的 `go`
桶响应体**自己回显真实 org id**（message 里的 console URL +
`metadata.workspace`），任何落盘与贴报告都必须打码。

### 4.12 官方主 POST 的 17 行请求头现场 vs uya 现状（逐行）

来源：`/tmp/cap133/caps/p2704632-003_opencode.ai_443/10_plain_req.bin`
= 23041 B（头块 805 + CRLFCRLF 4 + body 22232），是官方 CLI
v2.0.29 经 MITM 腿解出的**明文主 POST** 原文。请求行是
`POST /inference/openai/v1/chat/completions HTTP/1.1`（**不是** Go 路由
前缀）。body：model `deepseek-v4.1-flash-free`、tools 12 项、
messages 2 条、`stream` + `stream_options{include_usage:true}`、
`max_completion_tokens` 32000。

**秘密一律占位**：key 实长 51、org id 实长 30、project hash 实长 40、
sid 实长 30（`ses_` + 12hex（末三位 `ffe`）+ 14 base62），b3 四段长
32-16-1-16。

| # | 官方现场（值占位，原顺序） | uya 现状 |
|---|---|---|
| 1 | `Authorization: Bearer <redacted:key:51>` | 同位、同格式（P206） |
| 2 | `Content-Type: application/json` | 同 |
| 3 | `User-Agent: opencode/latest/2.0.29/cli` | 同（compat 钉死） |
| 4 | `b3: <32hex:TRACE>-<16hex:SPAN>-1-<16hex:…>` | 同位同形，会话级 TRACE |
| 5 | `traceparent: 00-<TRACE>-<SPAN>-01` | 同（SPAN 每发新，与 `b3` 同发共用） |
| 6 | `x-opencode-client: cli` | 同 |
| 7 | `x-opencode-org-id: <redacted:org30>` | **仅配 env 才发**；配真值那发也没换桶 |
| 8 | `x-opencode-project: <redacted:proj40>` | 配 env 用真 hash，否则发 `global` |
| 9 | `x-opencode-session: ses_…` | 同 |
| 10 | `x-opencode-session-id: ses_…` | 同 |
| 11 | `x-session-affinity: ses_…` | 同 |
| 12 | `x-session-id: ses_…`（全小写） | 同（旧的 `X-Session-Id` 已删） |
| 13 | `Connection: keep-alive` | 同 |
| 14 | `Accept: */*` | 同（落运行时尾段，不是 `text/event-stream`） |
| 15 | `Host: opencode.ai` | 同 |
| 16 | `Accept-Encoding: gzip, deflate, br, zstd` | **不发**：本仓无解压器 |
| 17 | `Content-Length: 22232` | 同位，值随 body |

即 **14 行已逐字同形**、2 行（第 7、8 行）取决于身份 env、只有第 16
行确定不发。离线假网关落盘的 uya 头块共 16 行（源文件
`/tmp/bisect133/uya_req.redacted.bin`），恰好等于上表**去掉第 16 行**
—— 身份 env 配了才有的那份。⇒ 头这一层 uya 与官方只剩这两处差，而
§4.11 与 §4.8 末已实测：**它们都不是换桶项**，换桶项是 `body.tools`
的内容原文。

**边界说明（别把 node 腿外推）**：§4.11 那 11 发与 §4.10B 的 node 腿
落 `go_active`，**不能**读成「网关对所有非 Bun 栈的统一判词」——
uya 是另一种非 Bun 栈，带同一份官方 12 项 tools 原文拿到的是 **200**
（§4.13）。栈指纹是**逐客户端**的，不是「Bun / 非 Bun」二分。

### 4.13 2026-12-21 15:22Z：uya 自研栈 + 官方 12 项 tools 原文 = HTTP 200

**决定性一发（sub-61）**：15:22:33.579Z → 15:22:38.985Z，被测是
**uya 自研 TLS1.3 栈**（无 Bun；本仓 CH 的 `supported_groups` 只有
`0x001d`、**不含** `0x11ec`，§4.9 实测），HTTP 层是本仓 free 报文，
唯一改动 = 临时 env 开关 `UYA_AGENT_OC_TOOLS_OFFICIAL=1`，它把
`body.tools` 换成官方 12 项**抓包原文**（`@embed` 内嵌资产）。结果
**HTTP 200、stdout 逐字 `pong`（4 B）、rc=0**（`/tmp/ot2/online/`）。

线上发数 **1/2**：`/tmp/ot2/online.sh` 的守卫是「实验发只要不是 429
就立刻停」，所以**同分钟的 gate-off 对照发没有打**（见下「残留」）。
命令与本仓其它单发同参（`--api-retry-max 0 --max-steps 1 --no-save
--no-tui --no-dsh-config`，任务词 `reply with exactly: pong`），conf
= `/home/winger/opencode.deepseek-v4.1-flash-free.active2.conf`，两发
只差那个 env。**注意这发用的是 V2 直连 conf**（
`UYA_AGENT_BASE_URL=https://opencode.ai/inference/openai/v1`）⇒ 它
**没有**经过 Go→V2 反应式**改路**那条腿（§5.5 第 1 项、判据 H/M），
但**线上首次实证**了同一轮的 compat 自动开启：stderr 第一行就是
「免费模型 … 在 V2 端点：已自动开启 OpenCode 兼容」（判据 K 的线上版）。
**`--max-steps 1` 不是随手加的**：官方 12 个名字里
`execute` 本仓无实现，模型若回 tool_call 会**再发一发**、击穿「每轮
≤1 发线上」的预算 ⇒ 用它把一进程钉成一发（`--no-save` /
`--no-worktree` 是配套的隔离：不落会话、不动 worktree）。**通路状态**：开关与资产只存在于另一棵 worker 树
（`session-8afd8cff-146f-47de-aaf8-d40032bd`，**未提交**）；本树与
main **都没有**（本树 `grep -rn OC_TOOLS_OFFICIAL src/` 为空）⇒ 这是
**诊断通路**，不是当时的可用功能。正式实现**当时记为 P208 进行中**
（另一棵 worker
树 `session-0d1a1ded-4a94-4abf-8d1e-5ebae043`，同一 base `844843a`，
未提交）：`@embed("assets/opencode_free_tools.json")` +
`OC_FREE_TOOLS_BYTES = 13534` 常量钉漂移 + 逃生门
`UYA_AGENT_OPENCODE_MANIFEST=0`（空/`0` = 退回本仓 32 项表；其它非空
值强制开；未设 = 默认开）。**（23:42Z 更新）**这条通路最终以 **P209**
形态落 main（`f92c857`）：默认**不**换清单（保住 32 项），真吃到
`FreeUsageLimitError` 才反应式整段换官方 12 项**重试同一发**；本节
上句「未进 main」只描述 15:22Z 那发的当时状态。
线上那发用的原二进制已封存（`/tmp/ot2/uya-agent.online-shot`，sha
`7363b38f`）：拿它在假网关重放 gate-on ⇒ body `d2ac692c`、tools
`3d58a37a` 与下表一致 ⇒ **线上那发确实带着官方 12 项原文**（行为级
证明，不是推断）。

**离线逐字节判据**（打线上之前全过，`/tmp/ot2/verify.py` +
`cap2.py` 假网关；sha 一律只记 sha256 的**前 8 位**）：

| 项 | gate-off | gate-on | 判据 |
|---|---|---|---|
| body B | 21332 `f7e1ac04` | 20419 `d2ac692c` | 差 913 = 14447−13534 |
| tools 区 | 14447（本仓 32 项） | 13534 `3d58a37a` | == 抓包切出的官方数组**原文** |
| tools 之外的 body | 前段/后段逐字节相同 | 同 | 只动了 tools 一维 |
| 顶层键序 | 六键同 §4.11 基线 | 同 | `strict:false` 每项 |
| 头块 | 16 行 | 16 行同形 | 只差每发必变的 sid/`b3`/span/CL |

本轮我独立复算过两条：`/tmp/ot2/on.tools.bin`、`official_tools_array.bin`、
`shot_gate.tools.bin` 与**直接从** `/tmp/cap133/…/10_plain_req.bin`
切出的 tools 数组**逐字节相等**（13534 B，sha `3d58a37a`，SUMMARY.md
里记的 16 位前缀 `3d58a37a5d172be2` 一致）；gate-off body 与两份
main 产物（`m1/m2`）同 sha `f7e1ac04`。另注：本发的非 tools 开销是
6885 B，与 §4.11 基线那份（21370−14447=6923）差 38 B —— 两次离线
捕获的运行上下文不同，差异项**未核对**，本文不猜原因；两侧各自的
tools 都是 14447 B，比较只在**同一次捕获内**有效。

**为什么这发 200 不能读成「配额窗自己开了」**（网关自报窗口反证）：
把 §4.11 之前所有 429 的「时刻 + `Retry-After`」列出来，最早结束的
窗口是 **15:53:49Z**（toolsbisect #1：14:50:10.116 + 3819 s），15:06
那两桶的窗口更晚（16:08:26 / 16:18:03 / 16:18:37）。而 200 落在
**15:22:38Z**，比最早窗口**早 31 分钟**、比 15:06 那批早 46–56 分钟
⇒ 若这一发仍被判进 free 或 go_active 桶，按网关自己的话它必然还是
429。分类确实变了，而唯一被改的维度是 `body.tools`。

**改判（覆盖 §4.11 结论三那半张图；第 1 条自身又被 §4.15 改掉一半）**：

1. 对 uya 自研栈而言，这发 200 的**完整条件**是「换桶 + 该桶当时有
   额度」：官方 12 项逐字原文把请求从 `free` 挪进 `go_active` 桶
   （§4.11 的归桶判据），而那个桶在 15:22Z 有额度。**（23:42Z 订正，
   §4.15）**本节当时写的「`body.tools` 就是最后一道门 / 换桶项与放行
   项是同一个东西」**作为放行门已被证伪**：默认档不发官方清单（完整
   32 项表）同栈同 conf 直接 200。正确口径：**tools 决定归桶、额度
   决定放行** —— 清单对齐既不是充分条件，也不是必要条件。
2. **TLS 栈不构成门槛**：旧的「Bun → 200 / 非 Bun → 429」两层图**作废**。
   node 那条 `go_active`（§4.10B、§4.11）是 **node 自己的栈指纹**，
   不是网关对「非 Bun」的统一判词 —— uya 是另一种非 Bun 栈，同一份
   tools 原文它是 200；23:42Z 默认档同样在本仓栈 200（§4.15），这条
   被再证一遍。
3. 于是 `0x11ec` / ML-KEM 也**不是**通往 200 的必经项：本发用的正是
   **不含** `0x11ec` 的本仓 CH（§4.9）。§4.10 记的「`11ec` 在这台网关
   上是强制项」仍然成立，但它只关乎**握手能不能成**，与放行无关；
   §4.10C 那两条脆弱点（HRR 不重试、只认 x25519 的 SH）降级为普通
   站点兼容性缺口（§6.4）。

**残留不确定（照实写，不许省）**：

- **缺同分钟 gate-off 对照**（预算 1/2 用尽）⇒ 严格说这轮是「强推断 +
  网关自报窗口反证」，**不是闭环 A/B**。第 2 发随时可补：同命令去掉
  那个 env。**（23:42Z 补记）同分钟 gate-off 对照至今未成立** ——
  23:42Z 默认档直接 200、没有触发降级（§4.15），**没有出现可对照的
  429 事件**；要证这条，得在**正在回 429 的时段**同分钟打
  `UYA_AGENT_OPENCODE_MANIFEST=1` 与 `=0` 两档。
- ~~A′ 在 uya 栈上是否仍 200~~ —— **已测：15:45:01Z 那一发 429
  `FreeUsageLimitError`**（§4.14）。**（23:42Z 重读，§4.15）**这句
  当时推出来的「既过门槛又保住那 25 个工具的折中**不存在**」**按新
  口径要收窄**：A′ 的 `error.type` 说明它落回 `free` 桶，而那发 429
  是**该桶当时没额度** —— 同一份默认 32 项表（也落 `free` 桶）在
  23:42Z 直接 200，所以这发只证「尾巴把请求挪回了 `free` 桶」，不证
  「带尾巴必 429」。A′ 在有额度时是否 200 **未单独实测**；P209 因此
  不把整段换表当默认，而是默认保 32 项、真遇 429 才反应式换表。（顺带对齐旧口径：
  `/tmp/toolsbisect/SUMMARY.md` 把 A′ 写成「32 项」不对 —— 按名字并集
  它是 **37 项**（交集 7 + 官方独有 5 + uya 独有 25）；node 栈那发的
  tools 阶梯是 25016 B / body 31917 B（`/tmp/bound133/byte_ladder.tsv`
  的 `A_prefix` 行），uya 栈这发的资产是 25028 B，两处差 12 B 来自
  各自的序列化，不是构造不同。）
- 线上那发的**响应头未取**（本仓 200 通路不打印响应头）⇒ 没有
  log-id / 日期头可比对，时刻取自本机 `timeline.txt` 的起止戳。
- 本发**没有验证过多步工具闭环**（靠 `--max-steps 1` 硬闸止住）：
  官方那 12 个名字回来时，本仓既有的分派链接不住。入站映射是 P208 的
  活，口径按那棵树的实现记（**订正** `/tmp/toolsbisect/SUMMARY.md`
  「`webfetch` 无实现」那句）：只碰 12 个官方名，其余（uya 原生名、
  `mcp__…`）原样透传；7 个与 uya 重名的不改名、只在官方键在场时重建
  参数；换名的 5 个是 `shell`→`bash`、`question`→`ask_user_question`、
  `websearch`/`webfetch`→`web_search`（`webfetch.url` 塞进
  `queries`，是**有意的降级**）；只有 `execute` 本仓无对应实现 ⇒ 回
  一句可读 error，不崩、不静默。参数名口径 `path`↔`file_path`、
  `oldString`↔`old_string`、`cwd`↔`workdir`。

### 4.14 2026-12-21 15:45Z：A′（37 项）在 uya 栈上 429 —— 归 `free` 桶、当时没额度

**P208 的最后一发线上预算（sub-63，1/1 用尽）**：15:45:01.457Z →
15:45:03.018Z，`rc=3`，**stdout 全空**，stderr 三行要点 ——
`model endpoint returned HTTP 429`、`网关 error.type=FreeUsageLimitError`、
`Retry-After=3996 s，约 UTC 16:51 后可重试`（`/tmp/ot3/log/`）。

构造 = **A′**：官方 12 项**逐字原文在前** + 追加 uya 非同名 25 项 ⇒
**37 项、tools 资产 25028 B**（P208 原型树的
`assets/opencode_free_tools_aplus.json`）。我本轮核过：该资产**首
13533 字节 == 官方数组原文**（官方那份的收尾 `]` 在这里是 `,`），
共 37 项，前 12 项的名字与顺序 == 官方
（`edit glob grep question read shell skill subagent webfetch
websearch write execute`），第 13 项起是 uya 自己的（`bash job_list …`）。
其余一切与 §4.13 那发**完全相同**：同一棵原型树、同一个
`UYA_AGENT_OC_TOOLS_OFFICIAL=1`、同一份 `….active2.conf`、同一套
argv、同一台机器同一出口。**唯一变量 = 数组尾巴。**
发送前 `shot.sh` 还做了一道静态预检：把资产 offset 13533 前后各 48 B
的「接缝」拿去查**将要发出去的那个产物**，命中才开打 ⇒ 证明内嵌的
确实是 A′ 那份，而不是默认 12 项。

**这一发把结论收紧成这样**：

1. **能力保全校（A′）当时没过，但按新口径重读（23:42Z，§4.15）**：
   A′ 归 `free` 桶（`error.type` 可证）而该桶当时没额度 ⇒ 429。
   「带尾巴 ⇒ 必 429」**作废** —— 同样落 `free` 桶的默认 32 项表在
   23:42Z 直接 200；A′ 在有额度时是否 200 **未单独实测**。⇒ P209
   不把整段换表当默认：默认保 32 项、真遇 `FreeUsageLimitError` 才
   反应式换官方 12 项重试同一发（§10 第 1 档），换表 = 换桶。
2. **两种栈在这件事上判词一致**：node 栈同构造（§4.11 15:06:19，37 项）
   是 `FreeUsageLimitError`，uya 栈同构造（本发）也是
   `FreeUsageLimitError` ⇒ 网关看的是**整份数组的内容指纹**，不是
   「前缀里有没有官方那 12 项」。
3. **（23:42Z 订正，§4.15）上句「门槛由此只剩一层」作废**：对 uya
   自研栈而言，V2 免费门户并没有这样一层「整份等于官方 12 项」的
   放行门 —— 默认 32 项表同栈同 conf 直接 200。**仍成立的是归桶
   那一维**：`body.tools` 的内容指纹决定落 `free` 还是 `go_active`；
   **放行与否由该桶当时的额度决定**。不是门槛的东西（各有实证）：
   TLS 栈 Bun vs 非 Bun（§4.13）、`0x11ec`/ML-KEM（§4.13 用的就是
   无 `11ec` 的本仓 CH）、头序与身份头（§4.8 末）、`Accept-Encoding`
   （§4.11 顺带条）、body 其余键集（§4.11 结论一）。
4. **又是请求态的一枚旁证**：与 15:22Z 那发相隔 22 分 28 秒、同栈同
   账号，只换数组尾巴就从 200 变回 429；本发网关给的窗口（16:51Z）
   比 §4.13 归因用的最早窗口（15:53:49Z）**更晚**，而 200 恰恰发生在
   这两个窗口之前 —— 「配额窗自己开了」在这里没有立足点。
   **（23:42Z 补一句，§4.15）**「只换尾巴 ⇒ 200→429」按新口径其实是
   「换尾巴 ⇒ 换回 `free` 桶，而 `free` 桶当时没额度」：归桶与额度
   两个变量在这里同向。额度那一维已在 23:42Z 实测在场（同一份 32 项
   body 14:42:49Z 是 429、23:42Z 是 200）—— 所以本发不再能当
   「尾巴有毒」的证明。

**未测的两处（如实标注）**：13 项 / 15 项这类**小尾巴**在 uya 栈上
没打过（node 栈上它们能挪到 `go`，§4.11），当时不为它花线上预算。
**（23:42Z 后改写）**「已定的形状是恰好 12 项」不再成立 —— P209 的
默认就是本仓 32 项表，换表只在真遇 429 时发生（§4.15）。同分钟
gate-off 对照仍欠（§4.13 残留条）：要证得在**正在回 429 的时段**同
分钟打 `UYA_AGENT_OPENCODE_MANIFEST=1` 与 `=0` 两档。A′ / 小尾巴在
**有额度时**能否 200，仍未单独实测。

### 4.15 2026-12-21 23:42Z：默认档（uya 32 项表）真网关 200 —— 清单不是放行门

**一发线上（main 含 P209，`./build/uya-agent`）**：23:42:03.397Z →
23:42:05.242Z，conf =
`/home/winger/opencode.deepseek-v4.1-flash-free.active2.conf`（V2 端点、
active key），**默认档**：不设任何 `UYA_AGENT_OPENCODE_MANIFEST`。
argv = `--api-retry-max 0 --max-steps 1 --no-save --no-worktree
'reply with exactly: pong'`。结果：**恰好 1 发请求 → `HTTP/1.1 200
OK`、stdout 逐字 `pong`（4 B）、rc=0**。取证目录 `/tmp/p209live/`：
`meta.json`（起止戳 + `rc: 0`）、`stdout.txt`、`stderr.scrubbed.txt`
（头块 `HTTP/1.1 200 OK`、`Content-Type: text/event-stream`；响应里
的 `X-Oneapi-Request-Id` 是真实 trace 值，本文**不抄**）。

**这发里没有的东西**：没有 429、没有触发 P209 的反应式降级、stderr
无「免费档 / 清单」字样 —— `grep -c 免费`、`grep -c 清单`、
`grep -c 429` 三个都是 **0**（对 `stderr.scrubbed.txt` 实跑）。

**为什么能判「默认档 = 32 项、状态机全程未 arm」**（三条独立对上）：

1. **代码口径**：未设 env ⇒ `OCM_DEFAULT`（`ag_tools_schema.uya:187`
   注释即「未设置：32 项首试，429 才降级重试」），发的是本仓那张表；
   本仓默认 free 正文的「条数 32 + 32 个工具名」由
   `src/selftest/st_prompt_budget.uya:8` 那条断言钉着。
2. **arm 的必要条件是吃到 429**：`ag_oc_route.uya:769-770`
   （`oc_down_should_retry` 第一条 `status != 429` 直接 return false），
   降级一旦发生 `oc_down_note`（`:798`）必往 stderr 印「免费档判定
   …」「已改用官方 12 项工具清单…」两行 —— 本发这些字样一条都没有。
3. **发数**：`meta.json` 窗口 1.845 s、rc=0、stdout 4 B；stderr 里
   `ClientHello sent` 与 `Handshake complete` **各 1 次**（同一个
   连接；`[hc] head:` 出现两次是同一次响应的头块被重复打印）⇒ 只有
   一发请求，**没有**「先吃 429 再换表重发」的第二发。

⇒ 这一发带的是 uya 自己那 **32 项**表（与 §4.11 基线同一份内容：
tools 区 14447 B，§4.13 gate-off 那栏）。

**同一事实在离线侧的判据**（现状 27 条腿，§9.1）：**N** 腿钉「默认档
不切表」（free chat 的 tools 段仍是 uya 那 32 项，名字与顺序 ==
`PBM_TOOL_NAMES`），**U/X/Y/Z/AA** 五条钉降级族本身；X 腿离线落盘的
tools 区也是 32 项 / **14447 B**（重试后 12 项 / 13534 B），与本节
那栏同一份内容。**但离线判据不代替线上**：这发的 200 只说明那一刻
`free` 桶有额度。

**这发证伪什么、证成什么**：

- **证伪**：「`body.tools` 必须是官方 12 项清单」作为**放行门**不成立。
  官方清单**不是必要条件**（本发 32 项 → 200）；也**不是充分条件**
  （§4.11 里官方 12 项逐字原文在 node 栈 429 `go_active`，§4.14 的
  A′ 含官方 12 项原文也 429）。⇒ 清单对齐既非必要也非充分。
- **证成**：**tools 的内容决定请求被归到哪个配额桶，而该桶当时有没有
  额度决定 200 还是 429**。同一张 32 项表（§4.11 基线那发）：14:42:49Z 落
  `FreeUsageLimitError`（`Retry-After=3743`），23:42Z 落 200 —— 变的
  不是形状，是额度。
- **对照当天早些时候**（同一把 key、同一出口、同一 TLS 栈，§4.11）：
  14:4x–15:1xZ 期间 32 / 37 / 24 / 19 项全是 `FreeUsageLimitError`，
  13 / 15 项进 `go_active`；换到 23:42Z，32 项直接 200。归桶随内容
  变、放行随额度变，与两发 200（15:22Z 官方 12 项、23:42Z 默认 32
  项）都不矛盾。
- **P209 的形态是这个认识下的最小代价**：默认保住 32 项（23:42Z 这发
  一发都没多花），只有真遇 `FreeUsageLimitError` 才反应式整段换官方
  12 项重试同一发 —— **换表 = 换桶，能不能过仍看额度**。

**泄漏自查**：`grep -rlE
'sk-|org_[0-9A-Za-z]{16,}|oc_sk_|Bearer [A-Za-z0-9._-]{16,}'
/tmp/p209live` 结果为空（rc=1，无命中）。

**没发生的别写成发生**：这一轮**只有一发**、没有同分钟对照、没有 429
事件 ⇒ 同分钟 gate-off 对照**至今未成立**（§4.13 残留条）；也**不许**
据此写「free 档已可用 / 已解决」—— 默认档不是每次都有额度，配额回来
时它照样回 429（14:4xZ 就是同一份报文的现场）。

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

1. 传输层：TLS1.3 握手 + Bun ClientHello(JA4) + Bun HTTP/1 头序
   （两处「Bun」都只在 **JA4 相等 / 仓内自称的 profile** 这个意义上
   成立：与官方真发的 CH 有 `0x11ec` 两处内容差、头序也不符，
   见 §4.9 / §6.2 / §7.1）；
2. 应用层：强制 `stream: true`、官方 UA、官方头集、`<env>` system 块、
   时间编码会话 id。

未设置或 `=0` 时，TLS1.2 旧路径与旧请求字节逐字节不变。细节见 §6–§8。

### 5.3 运行提醒

- **429 防无限重试**：uya-agent 默认 `api_retry_max` 不限（见
  `src/agent/ag_config.uya`），遇到 429 会无限退避。排障用
  `--api-retry-max 0`（或 `UYA_AGENT_API_RETRY_MAX=0`）。
- **流式不能关**：V2 free 门槛要求 `stream: true`；开启 compat 后
  `--no-stream` 会被强制覆盖成 `true`，但仍建议不要传它。
- ~~免费配额按公网出口 IP 计~~ **2026-12-21 已证伪**（§4.8：同 IP
  同分钟 CLI 200、uya 429）。仍成立的：换会话 id 不改变额度、任意
  非时间编码假 hex 会被网关直接拒（§4.6）；真实计数维度**未证**。
- **任务词是位置参数**：`build/uya-agent --api-retry-max 0 "ping"`；
  没有 `-p` 选项（实测 `error: unknown option: -p`，见 §4.7）。
- **`--api-retry-max 0` 在 429 现场的用途**：默认 `api_retry_max`
  不限，撞上 429 会无限退避；带 `0` 单发一条，立刻拿到 429 原文、
  `error.type` 与 `Retry-After`，才分得清是配额还是请求本身有问题。
  **注意 §4.8 之后这条判据必须成对做**：单看 uya 一发不足以定因，
  要留同分钟的官方 CLI 对照并比 `error.type`（§10）。

### 5.4 单发验证（判据是 `error.type`，不再「等配额窗」）

做一次单发验证。下面第一组针对 **native conf（V2）**；
12-20 那次的旧窗口估算（05:44Z 起耗尽、`Retry-After` 约 4078s）
已过时，且「等窗口」这个读法本身已被 §4.8 证伪 —— 同 IP 同分钟
CLI 200、uya 429，所以窗口不是 uya 的解释变量；本节只是操作步骤：

```bash
source /home/winger/opencode.deepseek-v4.1-flash-free.native.conf
build/uya-agent --api-retry-max 0 "ping"
```

- 期望：HTTP 200、输出正常；若仍 429，先看 `Retry-After`，再看
  **`error.type`**（`FreeUsageLimitError` = 门槛/构造；
  `FreeLimitGoActiveError` + `go_active` = 配额·Go 态；`402` =
  余额），并留一发**同分钟**的官方 CLI 对照（§4.8 的流程）。
- 12-21 走的就是这一支：CLI 同刻 200、uya 429 `FreeUsageLimitError`
  ⇒ 按 §10 的排序查**请求构造**（P205 已把 body 键集对齐官方抓包
  ⇒ 第一梯队定案在 `body.tools` 的**内容**：内容决定归桶，§4.11）。
  头序 / 头集 / `Accept-Encoding` / CH 的 `0x11ec` 全部被实测排除，
  见 §4.11 顺带条与 §10 第 2–5 档。**（23:42Z 补正，§4.15）**但
  「不要再写等配额窗」这句**要收窄**：同分钟内的 200/429 差确实只能
  归到归桶（§4.8），而跨分钟同一张表能从 429 变 200（14:4xZ 429 →
  23:42Z 200）⇒ **放行看额度**，撞 429 先读 `Retry-After`。
  key 已排除（active 那把 `9231ef13` 也 429，§4.8）；sid 时间编码
  已排除（§4.9 双侧同族）。

**Go conf 不用改也能用**（本轮改动已落地，规格见 §5.5 第 1 条：
P189 起改路是**反应式**的 —— 网关真回 400 `isn't included in
OpenCode Go` 才换 path 前缀；离线判据 H/M 钉反应式本体、D/E 只钉
换前缀的形状，见 §9.1；**线上 200 已有两发实证**（§4.13，15:22Z，
uya 自研栈 + 官方 tools 原文，诊断通路未进 main；**§4.15，23:42Z，
main 默认档完整 32 项表**）：归桶项定案在 `body.tools` 的内容而非
出口 IP 配额窗（§4.8/§4.11），**放行与否看该桶当时的额度**（§4.15）：

```bash
source /home/winger/opencode.deepseek-v4.1-flash-free.conf
build/uya-agent --api-retry-max 0 "ping"   # 那条 400 之后自动改到 V2
```

想显式钉住 Go 路由（宁可把那条 400 原样交给用户也不改路）：

```bash
export UYA_AGENT_OPENCODE_GO_KEEP=1
build/uya-agent --api-retry-max 0 "ping"   # 仍打 /zen/go/v1
```

**最新窗口**（§4.7，测试时刻 `2026-12-20T23:17Z`）：V2 免费腿仍在
429，`Retry-After` 约 3637s，即约 `2026-12-21T00:17Z` 之后可复测；
Go 侧 weekly 名义重置 `2026-12-21T00:00Z`、rolling
`2026-12-21T04:16Z`。
**2026-12-21 翻案**：上面这套「等窗」读法作废 —— 09:2xZ 那轮里同
IP 同分钟 CLI 是 200、uya 仍 429（§4.8）。所以「到点再单发」**不是**
下一步；按 §10 的缺口排序改构造才是。

### 5.5 本轮改动：Go→V2 反应式改路与 compat 自动开启

> 本节是**本轮代码改动**的规格，与 §4.7 的实测事实分开写。三条**已
> 落地**（P187/P188 → P189 `e5f3921`/`a3c6d12` 起改为反应式判据）；
> 离线判据现为 **27 条腿（A–Z + AA）**（`testdata/oc_selftest_legs.py`
> 的 27 个 `run_*_leg`，入口文件见 §12）；本树实跑
> `make e2e-opencode-free` rc=0、**PASS 27 / SKIP 0 / FAIL 0**（脚本
> 0.53 s，§9.1）。**线上 200 两发**：15:22Z
> 诊断通路（官方 12 项 tools 原文，未进 main，§4.13）；**23:42Z main
> 默认档（完整 32 项表，P209 已落 main，§4.15）**。归桶项定案在
> `body.tools` 的内容、**不是**出口 IP 配额窗（§4.8/§4.11），但
> **放行与否看该桶当时的额度**（§4.15）。所以本节既不能写成「已发布
> 可用」，也不能写成「换完官方清单就一定过」。

1. **Go→V2 自动路由（反应式，P189 现行口径；落点
   `src/agent/ag_oc_route.uya`）**：默认**不动**用户的 base；只有
   请求在 Go 前缀上**真的收到网关那条 400**（状态 400 且错误体含
   `isn't included in OpenCode Go`，`ag_oc_route.uya:251` 的
   `OC_GO_MISS`）时，才把 path 前缀换掉**重发一次**：`/zen/go` 与
   `/inference/go` → `/inference/openai`，**不改 scheme、不改
   host、不改端口与尾斜杠**（线上等效于打到
   `https://opencode.ai/inference/openai/v1`，见 §2.2）。协议
   后缀仍由 `api_url_into` 决定，用户选的 `openai-completions` /
   `openai-responses` 都保留。改路时 stderr 印一行说明。关掉：
   `UYA_AGENT_OPENCODE_GO_KEEP=1`。**效果：用户那份 Go conf 不改
   就能用** —— §4.7 的 uya 侧第 3 条已证明补头救不了 Go 路由，只有
   改路能救。判据刻意**不含 host**（`ag_oc_route.uya:355-359`：
   真实现场的证据就是网关自己的那句话，host 判定只会让本地假网关
   验不了），其余前置只有两条：`GO_KEEP` 未设 + base path 含 Go
   前缀。**每进程每个 `(base, model)` 只改一次**（单槽账本
   `oc_rr_armed` / `oc_rr_mark`），防「V2 也回同一句 400」时原地
   抖动；这次重发**不占 `--api-retry-max` 的失败预算**
   （`ag_request_stream.uya:2427-2437` 把计数退回去）。离线判据的
   旁路 `UYA_AGENT_OPENCODE_FREE_ROUTE=1` 的语义（P189 起，照
   `oc_rr_force_once` 写）：**在没有 400 现场时预置一次反应式
   改路** —— 它只顶替「网关回了那条 400」这一件事实，Go 前缀 +
   `-free` 后缀 + `GO_KEEP` 未设三条照旧必须成立（`-free` 后缀
   **只**进旁路与 compat 自动开启的判据，**不**进真改路判据），
   生产路径（无这个 env）永远不走这里；提示行会如实印「旁路 …
   非网关现场」。§9.1 的 D/E 两条腿由此在本地即可验；H 腿则完全
   无旁路、用假网关真回那条 400。实测落盘 `Host:` 仍是
   `127.0.0.1:<port>`，证明改路确实没换 host。
2. **compat 自动开启（P189 收窄后的判据，`oc_free_auto_wanted`）**：
   `UYA_AGENT_OPENCODE_FREE` **没说过话**（未设置）+ model 以
   `-free` 结尾 + **这一发实际会打到的端点已是 V2**（base 路径含
   `/inference/openai`，或反应式改路 / 旁路预置已生效）三者同时
   成立才自动开 §5.2 的全套门槛；留在 Go 前缀的请求**不**自动开
   （那条通路普通模式就 200，见 §11）。env = `"0"` 是**显式关闭**
   语义（此时也不自动开）；其它非空值 = 原语义。
   `--print-config` 的 `opencode_free` 行区分 `source: env` 与
   `source: auto: 已在 V2 端点 + *-free；关掉：UYA_AGENT_OPENCODE_FREE=0`
   （`ag_config.uya:2066-2086`）。
3. **附带修的三处**（写出时的规格；第 1 小条的 chat 半边已被 P205
   按官方抓包反过来改判，见下）：
   - body 的 `metadata.session_id` / `client_metadata.session_id`
     与头 `x-opencode-session` 用**同一个**官方时间编码 sid
     （编码见 §4.6 / §8.2）。**P205 跟进**：官方主 body 实测**没有**
     `metadata`，于是 chat 侧改成「body **不许含** `metadata`」
     （N 腿），同源要求只保留在**头侧**（四个同值会话头 +
     `ses_` 形状）；responses 侧无抓包，继续钉**现状**不回归。
   - `free` 模式下 responses 的 system role 强制 `"system"`，不再
     用 `developer`；
   - 普通模式（未开 compat）在 opencode host 下也补发
     `x-opencode-session`，对齐 §4.7 的 Go 新门槛。
4. **P189 已落 main（`e5f3921` / `a3c6d12`）——上面第 1/2 项写的就是
   落地后的判据，这里只留改判的理由**：
   - P188 那版按 model 的 `-free` 后缀**预判**改路，把本就在 Go
     目录里的 `subq-savant-1.4-free` 也一起改路到 V2，结果反而吃
     429（`Retry-After: 4063`，`/tmp/ab132/uya_ctrl.txt`）—— 改路
     救了一条、误伤了一条。故改成**反应式**：默认留在 Go 路由，
     **直到网关在现场回那条 400** 才换 path（见 §11）。
   - compat 的自动开启随之**收窄**：不再按 host + 后缀推，改为
     「这一发实际打到的端点已在 V2」+ `-free` 后缀（第 2 项）。
   - 离线判据随之从 7 条腿扩到 13 条，P205（`1c17247`/`3527085`）
     与发版那轮（`3432892`）再加 N/O/P/Q/R 五条成 18 腿（到 R），
     P206（`a31e6fc`/`3d2eb77`）加 S/T 成 20 腿（到 T），P209
     （`1c405db`/`f92c857`，含 P208 入站映射）再加 U/V/W/X/Y/Z/AA
     ⇒ **现状 27 条腿（A–Z + AA）**；本树（tip `05693ae`）实跑
     rc=0、PASS 27 / SKIP 0 / FAIL 0（0.53 s，§9.1）。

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
  自动开启（P189 起，`oc_free_auto_wanted`）的判据是「该 env 没说
  话 + model 以 `-free` 结尾 + **这一发实际打到的端点已在 V2**
  （base 含 `/inference/openai`，或反应式改路/旁路已生效）」——
  **不再**按「host 含 `opencode.ai` + 后缀」预判；`"0"` 仍是显式
  关闭。见 §5.5 第 2 条。

### 6.2 ClientHello 变体 B 与 JA4

`bunhello.uya` 按变体 B（supported_groups/key_share 仅 x25519，去掉
0x11ec ML-KEM）构造，其余字段按 Bun 2.0.29。
**2026-12-21 抓包订正**（§4.9）：官方 CLI 真发的 CH **含** `0x11ec`
（X25519MLKEM768，key_share kexlen=1216）与 `0x0017`/`0x0018` ——
变体 B 是**主动偏离官方**，不是「按 Bun 2.0.29」；其余逐项全同。
下面的字段清单仍照变体 B 写（那是本仓实际发的）：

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
  **2026-12-21 两条修订**（§4.9）：① 第三段 `b1c500512439` 用 70+
  种标准/变体口径**都复现不出来**（同工具的 ciphers 段
  `5b57614c22b0` 完全复现），疑为当时私有脚本口径 —— 本行**存疑，
  不再当作已核对**；② 两侧 JA4 相等也**不能**当「CH 一致」的证据：
  JA4 不编码扩展的**取值**（groups 列表、key_share 长度都进不了
  哈希），而实测 CH 有 `supported_groups` / `key_share` 两处内容差。

### 6.3 握手、证书与密钥

- 真 TLS1.3 1-RTT 状态机：`INIT → WAIT_SH → WAIT_ENCRYPTED →
  WAIT_DONE → DONE`；**认出** HelloRetryRequest 但不重试 ——
  `tls13.uya:295-297` 比完全 32B 哨兵后直接 `return false`。
  **已知风险（§4.10C）**：本网关只要看到 `supported_groups` 里有
  `11ec` 而没有合法键就**必发 HRR**（§4.10A 实测），所以「列组不
  带键」这种半吊子改法会让握手**直接失败**，不是降级路径。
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
- 不支持 ML-KEM / SHA3 / SHAKE（见 §10 第 2 档与 §4.10A：本机实测这台
  网关**确实**在解析校验 ML-KEM 封装键）；**不做 HRR 重试**
  （§4.10C）；不做会话恢复（每次随机 session_id，不走 TLS1.2 会话
  缓存）。

## 7. HTTP/1 Bun profile（提交 5567802）

### 7.1 头序与默认尾

- 本仓实现：用户头（包括 UA）按 header name 原始 ASCII 排序（逐字节
  比较，区分大小写）后发出；若用户已带 `Host` / `Connection` 则不
  重复补。
  **2026-12-21 订正**：本条原先声称「这就是 Bun 的头序」。今天
  MITM 抓到官方 CLI v2.0.29 的真发头序**不是 ASCII 排序** ——
  `Authorization` 在最前、`Accept` 靠后（完整序见 §4.9）。所以本
  profile 只是**自称** Bun 序，与官方真发**已知不符**；差异是否
  致命**未证**。
- 尾部默认追加：`Connection: keep-alive`、`Host`、
  `Content-Length`（最后；只有 body_len > 0 才发，GET 无 body 不发）。
- 实测发送头集合（compat 开）：`Authorization`、`Accept`、
  `Content-Type`、`User-Agent`、`X-Session-Id`、`x-opencode-client`、
  `x-opencode-project`、`x-opencode-session`、`x-opencode-session-id`、
  `x-session-affinity`，再接 `Connection`、`Host`、`Content-Length`。
- **暂不发 `Accept-Encoding`**：仓内没有 gzip/br/zstd 解压器，避免
  服务端压缩响应；`opencode_native_selftest.py` 也断言缺它。今天
  抓包确认官方发 `Accept-Encoding: gzip,deflate,br,zstd`（§4.9）。
  原记「05:0xZ 实测非必需」（§4.6）**仅在官方 Bun 栈内验证过，
  不可外推**，故本条从「已知无关」降级为**未证的真实缺口**（§10
  第 3 项：要发就得先补 inflate/br/zstd，数百行）。
- keep-alive 下同步 `http_request` 读到 body 完成即停（按
  `Content-Length` 或 `chunked` 判定，`hc_response_complete_rc`），
  不再等 EOF；否则 keep-alive 响应会等满超时。
- 默认 profile=0 时旧 `build_request` 路径不变（旧头序、`Connection:
  close` 等）。

## 8. compat env 与 native conf（提交 b57c58f）

### 8.1 开关与定稿覆盖

- `UYA_AGENT_OPENCODE_FREE`（非空且 ≠ `"0"`）开启；写进 cfg
  `opencode_free`，子代理 `deleg` 继承同一开关。本轮改动（§5.5 第
  2 条）在此之上加了自动开启，判据是 P189 收窄后的那三条（env 没
  说过话 + model 以 `-free` 结尾 + **这一发实际打到的端点已在
  V2**），**不再是**「opencode host + `-free` 后缀」；`"0"` 保持
  显式关闭。`--print-config` 的 `opencode_free` 行区分
  `source: env` 与 `source: auto: 已在 V2 端点 + *-free；关掉：…`。
- 定稿排在所有 CLI 解析之后、UA 定稿之前：强制 `stream = true`
  （`--no-stream` 不生效）、UA 覆盖成 `opencode/latest/2.0.29/cli`、
  `api_key` 为空时填 `public`（真 key 保留，供显式路由）。
- 普通模式不变：旧 `Session-Id` / `x-deepseek-harness-session-id` /
  `x-uya-subagent`、UA、`--no-stream` 全部照旧。

### 8.2 官方头集与会话 id

`build_headers_opencode_free` 发（P189 起该函数在
`src/agent/ag_oc_route.uya:137-178`，原先在 `ag_tools_schema.uya`）：

- 四个同值会话头：`x-opencode-session-id`、`x-opencode-session`、
  `x-session-affinity`、`X-Session-Id`；
- `x-opencode-client: cli`、`x-opencode-project: global`；
- `Content-Type: application/json`、`Accept: text/event-stream`
  （官方真发是 `Accept: */*`，§4.9）；
- `Authorization: Bearer <api_key>`（空则 `public`）。
- 官方真发另有**小写** `x-session-id`、`x-opencode-org-id`、真实
  project hash（40hex）、`b3`、`traceparent`、`Accept-Encoding`；
  本仓**都不发**（§4.9）。原「实测非必需」的说法已限定为
  「仅在 Bun 栈内验过，不可外推」。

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
**2026-12-21 订正**（§4.9）：官方主 body 实测**没有** `metadata` /
`client_metadata`（sid 只走头），也**没有** `reasoning_effort`，
并用 `max_completion_tokens` 而非本仓的 `max_tokens`；`tools[]`
每项还带 `strict:false`。当时记为「本仓这四处**已知不符**」。
**P205（`1c17247` / `3527085`，已落 main）已把这四处对齐**：free
chat 的顶层键集逐键等于抓包（六键），chat 侧**不再**发
`metadata`，`tools[].function` 补 `strict:false`，`max_tokens` 在
free 分支改名为 `max_completion_tokens`（值不变）——离线由 **N 腿**
钉。于是上面「sid 头/body 同源」在 **chat 侧已作废**（官方 body
根本没这个字段），同源要求只剩**头侧**那四个同值会话头 + `ses_`
形状；responses 侧没有抓包，仍按**现状**钉（不是「官方这么发」的
证据）。**但线上 uya 仍 429 `FreeUsageLimitError`**（§4.10B），
所以这四处对齐**没有**把 uya 送出那个桶 —— 是否致命仍**未证**。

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
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf` 同一把；值不
  抄进文档）
  **2026-12-21 订正**：原句「即 opencode CLI **当前存的**」不成立 ——
  这把（sha256 前缀 `053d3291`）在 2026-12-20T09:14:07Z 起已是
  `active=0`，CLI 当前 active 的是 `9231ef13`。本仓钉 active 那把的
  副本是 `….active2.conf`；用它单发**仍 429**（§4.8）。
- `CONTEXT_WINDOW=200000`；`MAX_TOKENS=32000`
- `PROVIDER=opencode`；`USER_AGENT=opencode/latest/2.0.29/cli`
- `UYA_AGENT_OPENCODE_FREE=1`

`--print-config` 会印 `opencode_free = true (source: env)` 与
`user_agent = opencode/latest/2.0.29/cli  (source: opencode-free)`。

## 9. 验证状态

### 9.1 离线验收（现状：27 条腿 A–Z + AA 全绿）

- `testdata/opencode_native_selftest.py` 从「3 场景」→ 7 条腿（P187
  / P188 那轮）→ 13 条腿（P189 反应式）→ 18 腿（P205 加 N/O，发版
  那轮加 P、Q、R）→ 20 腿（P206 加 S、T）→ **现状 27 条腿
  （A–Z + AA）**：P209（`1c405db`/`f92c857`）加 U、V、W、X、Y、Z、
  AA 七条（V/W 钉 P208 的入站映射与兜底，随 P209 一起进 main）。接为
  `make e2e-opencode-free`（依赖 `build`）。P209 后原脚本 2315 行
  越线，`aba70f0` 按「只搬移」拆成三份（调用方式与 `Makefile` 未变）：
  入口 459 行；`testdata/oc_selftest_harness.py` 980 行（假网关、
  报文组装、通用 `assert_*`）；`testdata/oc_selftest_legs.py` 964 行
  （27 个 `run_*_leg()` 与单族断言）。
  **本树（tip `05693ae`，含 P209 `f92c857`）实跑**：`make
  e2e-opencode-free` rc=0，合计 27 条 **PASS 27 / SKIP 0 / FAIL 0**，
  脚本自身耗时 **0.53 s**（2026-12-22 本轮测得；整条 target 连
  `make build` 实测 40.1 s）。

  | 腿 | 判据 | 结果 |
  |---|---|---|
  | A | free chat：官方头集 + sid 形状 + `<env>` + stream + 白名单工具 | PASS |
  | B | free chat 带 `--no-stream` 仍被强制成 `stream: true` | PASS |
  | C | free responses 形状（系统条目 role = `system`） | PASS |
  | D | Go 前缀改路的**形状**（completions；旁路预置，见下） | PASS |
  | E | 同 D，responses 腿 | PASS |
  | F | Go 前缀 + 非 `-free` 模型不许走旁路（对照组） | PASS |
  | G | 默认模式回归（旧 `Session-Id` 在、UA 不被覆盖、无 opencode 头） | PASS |
  | H | **反应式改路本体**：假网关真回 400 ⇒ 第一发留 Go、第二发改路 + 开兼容，无旁路 | PASS |
  | I | 回归钉子（P188 误伤现场）：目录内的 `-free` 必须**留在 Go**，不发提示、不带兼容头 | PASS |
  | J | `UYA_AGENT_OPENCODE_GO_KEEP=1`：连反应式改路都不许发生 | PASS |
  | K | compat 自动开启**正腿**：base 已在 `/inference/openai` + `-free` | PASS |
  | L | 改路**每进程每 `(base, model)` 一次**：Go 与 V2 都回 400 时只许两发 | PASS |
  | M | 同 H 但从 `--no-stream` 起路（钉非流式那个 arm 点） | PASS |
  | N | 顶层键集逐键等于官方抓包（六键、无 `metadata`、`strict=false`）；默认档不切表 | PASS |
  | O | 429 文案：点名网关 `error.type`、两种可能并列、不下排除性断言 | PASS |
  | P | 429 第四态：抠不出类型 ⇒ 不编名字，只报 `Retry-After` 窗口 | PASS |
  | Q | 提示族门**内**但 free 为假（host=`opencode.ai`）：报窗口但不提「免费档」 | PASS |
  | R | 提示族门**外**（非 free + 非 opencode host）：429 一个字都不多印 | PASS |
  | S | P206 门**内**：400 只有 message 原文 ⇒ 点名 `x-opencode-session` | PASS |
  | T | P206 门**外**：同一发 400 落在非 free 非 opencode host ⇒ 沉默 | PASS |
  | U | off 档 `MANIFEST=0`：429 ⇒ 不降级，只 1 发、仍 32 项表、429 文案照旧、不印提示行 | PASS |
  | V | 入站映射：官方 websearch/shell/read{path} → uya web_search/bash/read | PASS |
  | W | 兜底：`question` → 「无回答渠道」可读文案；`execute` → 点名无实现的 error，不执行、不崩 | PASS |
  | X | 降级主链：32 项首试 429 ⇒ 换官方 12 项重试（恰 2 发、只动 tools 段、不占失败预算） | PASS |
  | Y | 每进程一次：降级后第 3 发直接官方清单，429 只吃一发、提示只印一次 | PASS |
  | Z | forced 档 `MANIFEST=1`：只 1 发、tools 直接官方 12 项原文（跳过 429 首试） | PASS |
  | AA | 门控：非 free + 非 opencode host 的 429 ⇒ 绝不降级（只 1 发、仍 32 项表） | PASS |

- **写就的当天早上曾是 FAIL 3 / SKIP 2 / PASS 2**（src 未落地）：
  A/B 打在「body 的 `metadata.session_id` /
  `client_metadata.session_id` 与头 `x-opencode-session` 不同源」，
  C 打在「responses 的系统条目 role 发成了 `developer`」，D/E 因
  当时改路按 **host 含 `opencode.ai`** 判定、本地假网关触发不了而
  SKIP。三处随 §5.5 落地转绿。**这两处口径后来都变了**：host 判定
  被 P189 整条**删掉**（改路由网关的 400 说话，见 §5.5 第 1 项），
  而「body 侧同源」被 P205 按官方抓包**反过来**钉（chat 侧改判
  「body 不许含 `metadata`」＝ N 腿；`ses_` 形状与四个会话头同值
  的要求原样留在头侧）。
- **`UYA_AGENT_OPENCODE_FREE_ROUTE=1` 的现状语义**（P189 起，与
  P188 的旧说法不同）：它**不再**是「顶替 host 判定」（host 判定
  已经不在判据里），而是**在没有 400 现场时预置一次反应式改路**，
  让 D/E 能在本地假网关上钉「换前缀」这个**形状**；Go 前缀、
  `-free` 后缀、`GO_KEEP` 未设三条照旧必须成立（F 腿钉的就是这条
  收窄），提示行也如实印「旁路 … 非网关现场」。H/M 两条腿才是
  反应式改路的**本体判据**，它们不需要任何旁路。
- **改路只换 path 前缀**：行为核显示落盘请求是
  `POST /inference/openai/v1/chat/completions` 而 `Host:` 仍是
  `127.0.0.1:<port>` —— 即 scheme/host 不动，所以这条判据**离线
  可验**（线上等效于打到 `https://opencode.ai/inference/openai/v1`，
  见 §2.2）。加 `UYA_AGENT_OPENCODE_GO_KEEP=1` 则停在
  `/zen/go/v1/chat/completions`。
- **护栏是 I/J/L/F/G**：I 钉「目录内的 `-free` 不许被搬走」（P188
  的误伤现场，改前红、改后绿）；J 钉 `GO_KEEP` 的否决权；L 钉
  「每进程每 `(base, model)` 只改一次」，防「V2 也回同一句 400」
  时原地抖动；F 钉非 `-free` 不许被旁路搬走；G 是默认模式回归 ——
  旧 `Session-Id` / `x-deepseek-harness-session-id` 不变、UA 不被
  覆盖、`stream=false` 保持、非 free 路径的 body sid 不许被改动
  带进官方 sid 形状。
- **断言形状已收紧**（A/B 用到）：sid 正则
  `^ses_[0-9a-f]{12}[0-9A-Za-z]{14}$` + 12hex **末三位必须是 `ffe`**
  + 解出的毫秒时间戳与当前差 <60s，**头侧逐个会话头都校验**。旧
  「3 场景」版只有 `^ses_[0-9a-f]{9}ffe[0-9A-Za-z]{14}$` 且单侧查
  头；原先那 3 场景的判据（头集/头序/UA/stream/tools/`<env>`/无旧头、
  `--no-stream` 被强制成 `true`、默认模式回归）仍在这 27 条腿里，
  只是拆得更细。
- **P206 的逐字节头序没有单独一条腿**：它加在既有 free 腿
  （A–E）的断言里 —— 全头序逐条等于 `OFFICIAL_HDR_ORDER`、小写
  `x-session-id`、`Accept: */*` 落运行时尾段、`b3` + `traceparent`
  （同发共用 trace 与 span、trace 会话级复用、值不许是常量）、两
  个身份 env 配了才发。S/T 两条钉的是同期放宽的 `MissingSessionID`
  触发面（认 message 原文）：门内必须点名、门外必须沉默。
- **为什么没进快档（耗时）**：脚本自身 **0.53 s**（27 条腿），但
  `make e2e-opencode-free` 总耗时里 `make build` 占 ≈40 s（2026-12-22
  本轮实测合计 40.1 s，rc=0）。这就是它挂进 `make selftest` 依赖串、
  却**不进 `selftest-fast` 的 `FAST_ROUNDS`** 的理由。
- 已有 selftest（TLS/VERSION/TITLE/PROXY/ASYNC/MODEL/SESS/EMPTY/
  PROMBUDGET 等）PASS；`make build` 与 `make lint-size` 通过；
  sub-15 在 `25a9cf9` 上复跑 `./build/uya-agent --selftest` 307 ok PASS。
- **审计发现的硬缺陷（本轮已修）**：这份脚本**此前没有接进任何 make
  目标**（改动前 `grep -n opencode Makefile` 为空）—— 旧 §9.1 写的
  那些 PASS 不在任何 make 判据里，只有人手动跑才成立，等于没有回归。
  本轮接为 `make e2e-opencode-free` 并挂进 `make selftest` 的依赖串
  （未进 `selftest-fast`），见 §9.3 表末行。

### 9.2 真机验证（TLS1.3 通路已过；线上 200 两发：诊断通路 + main 默认档）

- 同步 probe/one-shot 与异步交互路径均完成 TLS1.3 握手（选
  1301+x25519），收到 opencode.ai HTTP 429 `FreeUsageLimitError`
  JSON；证明传输层与 HTTP/1 通路可用、失败发生在**业务层**。
  **订正**：本条原先写的「失败点是配额而非 TLS」按 §4.8 作废 ——
  只能证明「不是 TLS 拦的」，不能证明「是配额」；同分钟 CLI 200
  而 uya 429，剩下的变量是请求指纹。
- probe leaf SHA256 与 `/tmp/oc_cert_0.pem`（opencode.ai 叶子 DER）
  一致；JA4 用脚本核对为 `t13d1713h1_5b57614c22b0_b1c500512439`
  ——**该值第二段之后存疑**（第三段 `b1c500512439` 用 70+ 种口径复现
  不出来，且两侧 JA4 相等也证明不了 CH 相等，见 §4.9 / §6.2）；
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
  4078）；05:46Z native conf 单发 429、05:54Z 仍 429。当时的判读
  「配额窗口反复耗尽，不是代码失败」**已被 §4.8 推翻**（数据保留为
  12-20 的现场）。
- 结论（2026-12-21 改写）：uya 已证明「时间编码 sid + 本仓这套头/体
  + 原生 TLS1.3 + JA4 相等的 HTTP1 profile」能打到网关业务层。但
  原句里的「官方头/体」**过头了**：抓包显示本仓与官方在 body 字段名、
  头集、头序、CH 的 `0x11ec` 上都有实测差（§4.9）。
- **2026-12-21 15:0x–15:1xZ 分桶定界五发（§4.11，node 栈）**：桶由
  `body.tools` 的**内容原文**决定 —— 发官方 12 项逐字原文（或它作
  前缀 + ≤3 项 uya 尾巴）能从 `FreeUsageLimitError` 挪进
  `FreeLimitGoActiveError`（`go_active`），只裁条数、只改名字、删
  `additionalProperties` 都挪不动；**在 node/OpenSSL 栈上两桶皆 429**
  （`Retry-After` 同量级：free 3616–3982、go 3675–4279）。又因
  15:06:19 与 15:06:53 是同账号、同基线、同栈的两发，**分桶是请求态**，
  不是时间态/配额态。**换到 uya 自研栈上的两句修正**：整份换成官方
  12 项 = **200**（§4.13），官方 12 逐字 + 25 项尾巴 = **429 free**
  （§4.14）⇒ 「两桶皆 429」是 node 栈的性质，不是网关的通则。
- **线上 200 的准确口径（照这句写，别自行加工）**：**2026-12-21
  23:42Z，uya-agent 默认档（完整 32 项工具表，main 含 P209）在真网关
  拿到一发 200 `pong`；此前同日 14:4x–15:1xZ 同一张表是 429**
  （§4.15，`/tmp/p209live/`）。这是**线上实测**，但**不是每次都有
  额度** —— 配额耗尽时照样回 429，**不许**写成「已可用 / 已解决」。
  更早的一发：15:22:38Z 诊断通路（未合入 main）发官方 12 项 tools
  原文拿到 200 `pong`（§4.13）。两发合起来把「官方清单 = 放行门」
  证伪：**tools 决定归桶、额度决定放行**（§4.15）。展开：
  - 「线上 200 至今未由 uya-agent 达成」**已不真，不许再写**；15:22Z
    那发当时「开关与资产只在原型树」的说法也已过时 —— P209 已落
    main（`f92c857`），23:42Z 用的就是 main 的默认档（无开关可谈）。
    但仍**不许**写「已发布 / 已可用 / 已解决」：默认档照样会被配额挡。
  - **同分钟 gate-off 对照至今未成立**：23:42Z 默认档直接 200，没有
    出现可对照的 429 事件（§4.13 残留条、§4.15）；要证这条，得在
    **正在回 429 的时段**同分钟打 `UYA_AGENT_OPENCODE_MANIFEST=1`
    与 `=0` 两档。
  - 15:45:01Z 那发（「官方 12 逐字 + 25 项尾巴」→ 429 `free` 桶，
    `Retry-After=3996`，§4.14）要按新口径读：同时变了两样 —— 归桶
    回到 `free`，而 `free` 桶当时没额度 ⇒ 它不能再引作「只有整份
    12 项才放行」的证明。
- 构造对齐的账已清：body 键集（P205）与 HTTP 身份/头序（P206）都做完
  且没换桶；§4.11 把换桶项钉在 `body.tools` 内容。**（23:42Z 订正，
  §4.15）**§4.13 曾把**放行项**也钉在同一处、§4.14 又把形状收到「整份
  12 项、不许带尾巴」—— 这个读法作废：默认 32 项表不换清单也拿到 200
  ⇒ **tools 决定归桶、额度决定放行**。旧图里「还差 TLS 栈差分 /
  ML-KEM」那一层**不存在、不必做**，这条不变（§10 第 2 档）。

### 9.3 2026-12-21 复测后的状态

| 判据 | 状态 | 依据 |
|---|---|---|
| Go 目录对免费模型 400 | 实测复现 | §4.7 状态矩阵 |
| Go 缺会话头 400 `MissingSessionID` | 实测 | §4.7 Go 侧新门槛 |
| V2 免费腿打通到 429 JSON | 实测 | §4.7 uya 侧第 4 条 |
| `subq-savant-1.4-free` 端到端 200 | 实测 `pong` | §4.7 uya 侧第 5 条 |
| uya V2 免费模型**线上 200** | **两发**：15:22Z 官方 12 项、23:42Z 默认档 32 项 | §4.13/§4.15 |
| 同上，合入 main 之后的确认发 | **已打**：23:42Z 默认档 200 `pong`（`/tmp/p209live/`） | §4.15 |
| 同分钟 gate-off 对照 | **至今未成立**：23:42Z 直接 200，无对照 429；需正回 429 时打两档 | §4.13/§4.15 |
| 「配额按出口 IP 计」 | **已证伪** | §4.8 同分钟同 IP 对照 |
| 分桶项 = `body.tools` 内容原文 | **实测**（内容决定归桶；200 还要看该桶额度） | §4.11、§4.13、§4.15 |
| 「再等一会儿就有 200」 | **同分钟内已证伪**（归桶差）；跨分钟额度窗在场 | §4.11、§4.15 |
| TLS 栈（Bun vs 非 Bun）是 200 的门槛 | **已证伪**（自研栈两发 200） | §4.13、§4.15 |
| `0x11ec`/ML-KEM 是 200 的必经项 | **已证伪**（本仓 CH 无 `11ec`） | §4.9、§4.13、§4.15 |
| `Accept-Encoding` 是换桶项 | **已证伪**（同 body 加头同桶） | §4.11 顺带 |
| A′（官方 12 逐字 + 25 项尾巴）保能力过门槛 | **未证**（429 = 归 free 桶 + 没额度） | §4.14、§4.15 |
| 「门槛 = `body.tools` 整份 12 项」当放行门 | **已证伪**（默认 32 项表同栈 200） | §4.15 |
| 本仓 CH == 官方 CH | **不成立**（`0x11ec` 两处差） | §4.9/§6.2 |
| 本仓头序 = Bun 真发序 | **不符**（官方非 ASCII 序） | §4.9/§7.1 |
| Go→V2 改路 | **反应式**（网关 400 现场才换 path）：离线 H/M **PASS**；未线上 200 | §5.5、§9.1 |
| compat 自动开启 | 离线一正一反 K / I **PASS**（判据 = V2 端点 + `-free`） | §5.5、§9.1 |
| sid 头侧同源、role=`system`、chat 正文无 `metadata` | 离线 A/B/C/N **PASS** | §9.1 |
| 非 `-free` 不改路 / `GO_KEEP` / 每进程一次 / 默认模式回归 | 离线 F/J/L/G **PASS** | §9.1 |
| 429 文案（不排除请求指纹、抠不出类型不编名字） | 离线 O/P **PASS**；门外/门内 R/Q **PASS** | §9.1 |
| P209 清单降级族（U/X/Y/Z/AA）+ P208 入站映射（V/W） | 离线 7 条全 **PASS** | §9.1 |
| `make e2e-opencode-free` | 本树 rc=0、PASS 27 / FAIL 0（0.53 s） | §9.1 |

**明确写清（12-20 23:17Z 当时的读法，数据保留）**：线上 200 未由
uya-agent 达成；当时记的 `Retry-After` 约 3600–3637s、Go 侧 weekly
名义重置 `2026-12-21T00:00Z`、同机 `subq-savant-1.4-free` 经 uya 是
200 `pong`，这些都是真实现象。

**但「阻塞点是出口 IP 的免费配额窗、不是客户端门槛」这句在
2026-12-21 被推翻**（§4.8）：同 IP、同分钟、同一把 key，CLI 200 而
uya 429 `FreeUsageLimitError`。同一分钟里换 active key 也仍是 429
（§4.8），key 与配额窗两种解释一起出局。另外「`subq-savant-1.4-free`
经 uya 200」也**不能**当旁证 —— 那是 Go 目录另一条路由，与 V2 免费
门户的判定不是同一件事（§4.7/§11）。

**还压着的那一层（23:42Z 之后改写）**：§5.5、P206 与 P209 的改动已随
离线判据全绿落地（本树 27 腿 PASS 27 / SKIP 0 / FAIL 0，0.53 s，见
§9.1）。
本段原先写的「线上 200 **至今仍未由 uya-agent 达成**」**已不真**，
而现在共有**两发**：15:22Z 诊断通路（官方 12 项）与 **23:42Z main
默认档（完整 32 项表）**（§4.15）。⇒ 判据收敛为 **tools 决定归桶、
额度决定放行**，「清单 = 放行门」作废；上面列的那些实测差（头序、
头集、`Accept-Encoding`、CH 的 `0x11ec`）**都不是**门槛，这条不变。
P209 已落 main（`f92c857`：默认保住 32 项，真遇 `FreeUsageLimitError`
才反应式换官方清单重试同一发），「合入 main 之后那一发线上确认」**已
打**。现在还欠的只有两样：**同分钟 gate-off 对照**（需在正在回 429
的时段同分钟打 `UYA_AGENT_OPENCODE_MANIFEST=1` 与 `=0` 两档），以及
「`free` 桶有额度时 A′ / 小尾巴是否也 200」这类**未单独实测**项。

## 10. 已知缺口与后续

05:0xZ 那批「实测非必需」（§4.6）**只在官方 Bun 栈内成立，不可外推**；
2026-12-21 的逐字节抓包（§4.9）把本文原先判为「非必需 / 已一致」的几处
全部降级：头序不是 Bun 真序、`Accept-Encoding` 与 org-id /
`b3`/`traceparent` 官方都发、CH 少一个 `0x11ec`。
2026-12-21 下午：§4.11（node 栈 11 发）钉死**换桶项 = `body.tools`
的内容原文**；§4.13（uya 自研栈 + 官方 12 项那发 **200**）证明换表
能换桶。**（23:42Z 订正，§4.15）**当天写的「放行项也是它」「形状必须
整份恰好 12 项」（§4.13 / §4.14）**作废** —— main 的默认档（完整 32
项表）同栈同 conf 直接 200 ⇒ **换表 = 换桶，能不能过仍看该桶当时的
额度**。TLS 栈差分与 ML-KEM 那一层**不存在、不必做**，这条不变。下面
按**离 200 的距离**重排（不是结论），每条标「实测状态 + 行数量级」：

1. **P209（已落 main，`f92c857`）：free 模式默认保住 uya 32 项表，
   真吃到 `FreeUsageLimitError` 才反应式整段换官方 12 项、重试同一
   发** —— 23:42Z main 默认档在真网关拿到一发 200 `pong`（§4.15，
   `/tmp/p209live/`）。**换表 = 换桶，能不能过仍看该桶当时的额度**：
   官方清单既非必要（默认 32 项也 200）也非充分（§4.11 官方 12 项在
   node 栈 429、§4.14 的 A′ 含官方 12 项原文也 429）。原 P208 那条
   「整段发官方 12 项 = 唯一剩下的工作 / 唯一可行形状」的因果读法
   **作废**；A′ 在 15:45Z 的 429 只说明它归 `free` 桶、当时该桶没
   额度，不能再引作「尾巴有毒」。**落点**（P208 原型树 → P209 落地，
   记录保留）：
   资产 `src/agent/assets/opencode_free_tools.json`（13534 B，走
   `@embed`，照 `src/agent/prompt.uya:66`，别塞单行字面量）+ 常量
   `OC_FREE_TOOLS_BYTES = 13534` 钉静默漂移；`ag_tools_schema.uya:149`
   一带的 `tools_json()` 分叉与 `:747` 旁那个一进一出的开关（照
   P205）；`tools_budget_bytes()` 跟着分叉（低估 = 构请求静默失败，
   P203 的现场）；入站映射 `ag_request_stream.uya:278` 起的分派链
   前加一层（`shell`→`bash`、`question`→`ask_user_question`、
   `websearch`/`webfetch`→`web_search`、7 个同名只翻参数、
   `execute` 回可读 error、原生名与 `mcp__…` 原样透传）；逃生门
   **`UYA_AGENT_OPENCODE_MANIFEST=0`** 退回本仓 32 项表（非空其它值
   强制开、未设默认开）。**回归代价**：`tools_json_max_bytes`
   （`:508`）与 `src/selftest/st_prompt_budget.uya:8` 那条「条数 32 +
   32 个工具名」断言必须分叉，否则自测红；计划中的两条新腿（原生入站
   字节不变、`execute` 的 error 文案在场）**尚未写进 selftest**。
   **量级**：bound133 当初估 A+B+D+F ≈**56–125 行**，P208 树实际已到
   **+470 行**（非注释 337 / 注释 105 / 空 28）+ 13534 B 资产 ——
   估算没算入站映射的参数重建与容量分叉。**能力代价（必须写进用户
   可见提示；P209 下只在**降级后的那一发**出现，默认档不砍）**：free
   档模型看不见 25 个 uya 工具 —— `job_*`
   后台任务、`worktree` / `list_agents` / `subagent_*` /
   `send_message` / `interrupt_agent` 编排、`create_goal` /
   `get_goal` / `update_goal`、`todo_write` / `compact` /
   `exit_plan_mode` / `exit_chat_mode`、`workflow` / `switch_model` /
   `set_title` / `uya_notes` / `web_search`（`web_search` 只在模型
   主动调 `websearch`/`webfetch` 时才被触达）；内部仍可执行，只是
   不在清单里。判据仍是「无 `error.type` + stdout 有正文」：合入 main
   后那发线上确认**已打**（23:42Z 默认档 200 `pong`，§4.15），但仍
   **不许**写「free 档可用」—— 配额耗尽时同一张表照样回 429
   （14:4xZ 现场），同分钟 gate-off 对照至今未成立（§4.13 残留条、
   §4.15）。
2. **TLS 逐字节差分 / ML-KEM —— 已降级为「不必做」**（原第一档，被
   sub-61 那发证伪，§4.13；23:42Z 默认档那发再证一遍，§4.15）：uya
   自研 TLS1.3 栈（非 Bun，CH 的 groups 仅
   `0x001d`、无 `0x11ec`，§4.9）带官方 12 项 tools 原文拿到 **200**
   ⇒ TLS 栈**不构成门槛**；node 的 `go_active` 只是 node 自己的栈
   指纹（§4.12 末的边界说明），不是「非 Bun 统一判词」。⇒ ML-KEM-768
   keygen/decaps + SHA3/SHAKE 全套 + 混合密钥调度 + HRR 重试那几千行
   **不立项**；旧图「Bun 200 / 非 Bun 429」的两层分解**作废**。
   仍然成立的两条事实（别顺手删）：`0x11ec` 在这台网关上是**强制项**
   （列组不带合法键必发 HRR、假键 `decode_error(50)`，§4.10A），而本仓
   **识别 HRR 却不重试**（`tls13.uya:295-297`）、**只接受 x25519 的
   ServerHello**（`:250-262`）⇒ 它们是**站点兼容性**缺口（遇到真发
   HRR/混合键 SH 的站点会握手失败，§6.4），与「通往 200」无关。
3. **body 字段集（P205：已落地，且已排除）**：P205（`1c17247` /
   `3527085`）把 free chat 顶层键集**逐键对齐**官方抓包 ——
   `max_completion_tokens`（不再是 `max_tokens`）、**不发**
   `reasoning_effort`、**不发** `metadata`（官方 sid 只走头）、
   `tools[].function` 补 `strict:false`，离线由 **N 腿**钉。**但线上
   uya 仍 429 `FreeUsageLimitError`**（11:58Z，`/tmp/mlkemprobe/`
   `uya_err.txt`，`Retry-After=4167`），而 §4.11/§4.13 进一步显示：键集
   对齐之后真正决定**归桶**的是 tools 的**内容原文**，不是键集；
   放行另看该桶当时的额度（§4.15）。
   ⇒ 已排除的一条。
4. **HTTP 层的身份与报文形状（P206：已落地，且已排除）**：P206
   （`a31e6fc` / `3d2eb77`）按 §4.9 的实测序逐字节对齐 —— 插入序
   （`Authorization` 最前、`Accept` 落在 `Connection` 之后、
   `Content-Length` 收尾）、小写 `x-session-id`、`Accept: */*`、
   `b3` + `traceparent`、身份头只走 `UYA_AGENT_OPENCODE_ORG_ID` /
   `UYA_AGENT_OPENCODE_PROJECT`（取本机值，**不抄进文档**）。逐行对齐
   度见 §4.12：17 行里 14 行已同形、2 行看 env、1 行确定不发。**但
   14:33Z / 14:34Z 同分钟对照：配真 org-id 与真 project hash 的 uya
   仍 `FreeUsageLimitError`，不配的同一发同桶，同分钟 CLI 仍 200**
   （§4.8 末，`/tmp/p207/`）⇒ 头序与身份头**没换桶**，这一档出局。
5. **`Accept-Encoding` + 解压器（数百行）—— 本轮实测「不是换桶项」**：
   14:44:37Z 与 14:42:49Z 同栈同 body，只在前者多插这一行头，两发落
   **同一个** `free` 桶（§4.11 顺带条）⇒ 它不换桶，也就谈不上放行；
   §4.13 那发 200 同样**没有**发这个头，所以它也不是放行的前置。
   剩下的理由只有「本仓没有 gzip/br/zstd inflate，发了拿不回明文」；
   它是 uya 与官方头现场**唯一确定不发**的一行（§4.12 第 16 行），
   作为指纹补齐项仍值得做，但**不许**再写成「可能换来 200」。

其余既有缺口（与 200 无关但要知道）：

- **JA4 基准本身**：§6.2 记的 `b1c500512439` 段无法复现（70+ 种口径
  均试空），本文不再有可核对的旧基准；改用 §4.9 的同工具双侧口径
  `t13d1713h1_5b57614c22b0_1d063907b16b`。**并且**：JA4 不编码扩展
  取值（§4.10A 六个变体 JA4 全等、网关反应三种），这条判据以后
  **不许**再当「CH 一致」的证据。
- **TLS 支持面**：1303 ChaCha20 不可用；CertificateVerify 仅 ECDSA
  P-256（无 RSA-PSS）；密钥交换仅 x25519（无 P-256）；**识别 HRR
  但不重试**（`tls13.uya:295-297` 直接 `return false`）—— 这条在
  本网关上是**已知会被触发**的（§4.10A/B、§4.10C），不是理论缺口；
  无会话恢复。遇到 RSA/P-256/ChaCha 站点会握手失败，需按站点扩展。
- **线上 200 验证**：判据是 `error.type` + stdout 正文。**归桶**归因
  按 §4.8 的同分钟对照流程；**放行**则看该桶当时的额度 —— 跨分钟同
  一张表可以从 429 变 200（§4.11 结论四订正、§4.15），所以「撞 429
  先读 `Retry-After`」重新成立。uya 端线上 200 已有**两发**：15:22Z
  诊断通路（§4.13）与 **23:42Z main 默认档（完整 32 项表）**
  （§4.15）。**闭环 A/B 仍缺**：同分钟 gate-off 对照至今未成立 ——
  23:42Z 直接 200，没有出现可对照的 429 事件；要证得在**正在回 429
  的时段**同分钟打 `UYA_AGENT_OPENCODE_MANIFEST=1` 与 `=0` 两档。
  别把它写成已发布可用。
- **`-free` 后缀预判的误伤**：见 §11 与 §5.5 第 1/4 项（P189 已落
  main，改路是**反应式**：网关真回 `400 … isn't included in
  OpenCode Go` 才换 path 前缀，每进程每 `(base, model)` 一次，
  重发不占 `--api-retry-max` 预算）。
- **Go 路由的会话头门槛（2026-12-21 起）**：缺 `x-opencode-session`
  即 400，值不校验形状（§4.7）。普通模式已补发该头（§5.5 第 3 条）；
  但网关除该头外还认哪些会话头**未实测** —— uya 只发 `Session-Id`
  也曾通过，原因待查。
- ~~**用户可见文案仍在说错话**~~ **两轮分头改完**：429 提示现在
  落在 `src/agent/ag_oc_route.uya` 的 `oc_429_note`（`:868-880`
  一带）。**P205（`1c17247` / `3527085`）改的是前三态的措辞**：
  「两种可能并列 + 唯一判据是同分钟 CLI 对照 + 照抄网关的
  `error.type`」，离线由 **N/O** 两条腿钉（N 是同一轮的 body
  键集）。**「抠不出类型时只报窗口」（`:860-866`）与「门外
  （非 free 且 host 不是 opencode.ai）一个字都不多印」不是
  P205**：那是发版那轮的提示族总门（`165c081` / `3432892`）——
  该轮把 `oc_429_note` 的签名从 `(p, n)` 改成 `(free, p, n)`
  才立起这道门，并新增 **P/Q/R** 三条腿（与 §9.1「P205 加
  N/O，发版那轮加 P、Q、R」同口径）。脚本里
  `FORBIDDEN_429_PHRASE = "不是 uya 的请求构造问题"` 是硬禁词。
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
- **`subq-savant-1.4-free` 必须留在 Go 路由（2026-12-21）**：它本来
  就在 Go 目录里，改路到 V2 反而 429。v1.3.0 按 `-free` 后缀预判把
  它一起改了路（`/tmp/ab132/uya_ctrl.txt`：自动开 compat +
  `zen/go/v1` → `inference/openai/v1` + `Retry-After: 4063`），是
  **误伤**；P189 已落 main（`e5f3921` / `a3c6d12`），改成「网关真回
  那条 400 才换 path」（§5.5 第 1/4 项）⇒ 它留在 Go 的这条 200 由
  离线 **I 腿**钉住（回归钉子，改前红）。想显式拒绝任何改路仍可
  `export UYA_AGENT_OPENCODE_GO_KEEP=1`（§5.4，由 J 腿钉）。
- Go 目录另有等价前缀 `/inference/go/v1`
  （chat 为 `/inference/go/openai/v1/chat/completions`）。
- 付费 `deepseek-v4.1-flash` 受 Go 配额限制：conf key 的
  weekly/monthly 100% → `GoUsageLimitError`；opencode CLI 存的 key
  monthly 100%。
- `deepseek-v4.1-flash-free` **不在 Go 目录**；且 2026-12-21 复测
  证明在 Go 路由上补齐官方客户端头也仍是同一个 400（§4.7 uya 侧
  第 3 条）—— 若必须用它，只能走 §5.2 原生方案；但 12-21 的同分钟
  对照显示 uya 端 V2 仍 429，且原因**不是**配额（§4.8），缺口与
  开工顺序见 §10。改路（§5.5，反应式）负责在网关说「不在 Go 目录」
  时把这条请求换到 V2 base。

## 12. 来源与相关文件

- 门槛来源：<https://loongphy.com/en/blog/opencode-v2-free-tier-limit/>
- 提交：`5567802`（原生 TLS1.3 + Bun ClientHello/HTTP1 profile）、
  `b57c58f`（OpenCode V2 免费 compat 头集/`<env>`/stream 与 native
  conf）、`25a9cf9`（会话 id 官方时间编码 + native conf 改用 Console
  key，P187）；`e5f3921` / `a3c6d12`（**P189**：改路与 compat 自动
  开启改成网关 400 现场触发的**反应式**判据，砍掉 `-free` 后缀
  预判）；`1c17247` / `3527085`（**P205**：free chat 正文对齐官方
  字段集 + 429 文案重写）；`a31e6fc` / `3d2eb77`（**P206**：free 报文
  头序与大小写逐字节对齐官方抓包、`MissingSessionID` 改认 message
  原文，离线判据随之加 S/T 两腿）；`1c405db` / `f92c857`（**P209**：
  默认保住 uya 32 项表、429 时反应式降级换官方 12 项清单重试同一发，
  离线判据随之加 U/V/W/X/Y/Z/AA 七条）；设计索引 `DESIGN.md` §19.59。
- 本仓文件：`src/agent/{ag_config,agent,ag_tools_schema,`
  `ag_title_prompt,ag_interactive_tasks,deleg}.uya`；
  **P189 起改路 / 自动开启 / 429 文案 / 官方头集这几段搬到了**
  `src/agent/ag_oc_route.uya`；
  `src/net/{httpc,tlsa,ahttp}.uya`；
  `uya/stdlib/lib/tls/ssl/{bunhello,hkdf13,record13,tls13}.uya`；
  `uya/stdlib/lib/tls/ssl/context.uya`、
  `uya/stdlib/lib/tls/https.uya`；
  `testdata/opencode_native_selftest.py`（入口 459 行）+ 判据本体
  `oc_selftest_harness.py`（980 行）与 `oc_selftest_legs.py`（964 行，
  **现状 27 条腿 A–Z + AA**；`aba70f0` 只搬移拆三份）；
  `Makefile` 的 `e2e-opencode-free`（§9.1 末条）。
- 本机 conf：原生
  `/home/winger/opencode.deepseek-v4.1-flash-free.native.conf`；
  Go 替代 `/home/winger/opencode.subq-savant-1.4-free.conf`；
  原 Go conf（未改，Go 路由仍会 400 not included）
  `/home/winger/opencode.deepseek-v4.1-flash-free.conf`。
- 2026-12-21 新增 conf：
  `/home/winger/opencode.deepseek-v4.1-flash-free.active2.conf`
  （权限 600，钉 credential 表里 `active=1` 那把 Console key；本文
  只记 sha256 前缀，**不抄明文**）。
- 2026-12-21 证据目录（本机临时目录，非仓库产物）：
  - `/tmp/ab132/`：同分钟同 key 对照，含 `cli.txt` / `cli2.txt`
    （CLI 200 `pong`）与 `uya_native.txt` / `uya_c2.txt` /
    `uya_go.txt` / `uya_ctrl.txt` / `uya_dbg.txt`（§4.8）。
  - `/tmp/cap133/`：只读 CONNECT 中继 + 自签 CA MITM 的逐字节抓包
    （`relay.py`、`caps/*`、`ch_diff.txt`、`cli_http_parsed.txt`、
    `uya_http_summary.txt`、汇总表 `comparison_table.md`、解析器
    `ch_parse.py`），见 §4.9；§4.10 的 CH 变体现场在同目录的
    `caps/p2905494-00*/`（chonly，只留本机 CH）与
    `caps/p2905496-00*/`（passthrough，留网关首段）、
    `caps/p2997719-001_*`（node 自己的 CH）。
  - `/tmp/mlkemprobe/`：§4.10B 的 node 零代码判据 ——
    `build_req.py`（照抄官方模板、只重签 sid 与 key、删
    `Accept-Encoding`）、`req.bin`（22955B = 头 719 + CRLFCRLF 4 +
    body 22232，与官方头块 805 的差额见 §4.10B）、
    `probe.mjs`、`relay.out`、同分钟 uya 基线腿的
    `uya_err.txt` / `uya_out.txt`。**该目录里没有任何明文 key**
    （`req.bin` 只写占位符 `__KEY__`，发送时才注入）。
  - `/tmp/bisect133/`：§4.11 前三发（uya 基线 / 加 `Accept-Encoding` /
    换官方 12 项）—— `cap_uya.py` 离线假网关、
    `uya_req.redacted.bin`（头 671 + CRLFCRLF 4 + body 21362）、
    `send.js`（`online.json` 台账限 6 发，实打 3）、`resp_uya*.txt`、
    `official_body.json`（22232B，官方主 POST body 副本）。
  - `/tmp/toolsbisect/`：§4.11 中间三发（截断到 12 / 改名成官方 12 名 /
    删 `additionalProperties`）+ 本轮基线 `uya_req.redacted.bin`
    （body 21370）、`uya_tools_only.json`（32 项）、
    `official_tools_only.json`（官方 12 项原样数组，13534B）、
    `official_tools.json`、`send.js`、`SUMMARY.md`（形状对照表与
    「换桶维 = 内容原文」的定案）。
  - `/tmp/fingerprint/`：§4.11 那三发「官方 12 逐字为前缀 + 追加」
    （37 / 13 / 15 项）：`send.js`（还定义了 `off_uyaorder`、
    `C_mutate`、`n13`、`ref_official` 四条**从未打过**的 variant）、
    `online.json`、`resp_A_prefix.txt` / `resp_D_one.txt` /
    `resp_E_three.txt`。
  - `/tmp/bound133/`：§4.11 最后两发（24 / 19 项）——
    `byte_ladder.tsv`（字节阶梯与非 tools 开销 6901B）、`measure.js`、
    `rank.js` / `rank_table.tsv` / `closest_order.json`（相似度榜，
    **不是**白名单）、`req_n24.redacted.bin` / `req_n19.redacted.bin`、
    `resp_n24.txt` / `resp_n19.txt`、`check_leak.js`、`SUMMARY.md`
    （含 P208 的 A–F 落点与 56–125 / 91–195 行量级、`n19tiny` 方案）。
  - `/tmp/ot2/`：§4.13 的决定性一发 —— `online/timeline.txt`（1 发，
    15:22:33.579Z→15:22:38.985Z，`rc=0`）与 `online/exp.out.txt`
    （4 B，逐字 `pong`）、`online.sh`（预算 2 发 + 「非 429 即停」
    守卫、BIN 指向另一棵 worker 树）、`cap2.py` / `verify.py`（离线
    逐字节判据：gate-off body == main、gate-on tools 区 == 抓包原文
    13534 B）、`{off,on}*.body.bin` / `.tools.bin`、
    `uya-agent.online-shot`（那发原二进制封存）、`e2e_free.log`
    （PASS 20 / FAIL 0）、`SUMMARY.md`（含窗口反证表与事故记录）。
  - `/tmp/ot3/`：§4.14 的 A′ 一发（P208 的最后一发预算，1/1）——
    `shot.sh`（**先做静态预检**：把资产 offset 13533 前后各 48 B 的
    「接缝」在将要发出去的产物里查一次，命中才开打）、
    `scrub_aplus.py`、`log/timeline.txt`（`rc=3`
    15:45:01.457Z→15:45:03.018Z）、`log/shot.out.txt`（**空**）、
    `log/shot.err.txt`（429 / `FreeUsageLimitError` /
    `Retry-After=3996`）、`home/tls_pins`（叶子证书 SHA256 前缀
    `728e5650…`，与 §4.7 同值）；A′ 资产本身在 P208 原型树
    `…/assets/opencode_free_tools_aplus.json`（25028 B、37 项，首
    13533 字节 == 官方数组）。
  - `/tmp/p209live/`：§4.15 的默认档一发（main 含 P209，`f92c857`）
    —— `meta.json`（`start` = 2026-12-21T23:42:03.397Z、`end` =
    23:42:05.242Z、`rc` = 0）、`stdout.txt`（4 B，逐字 `pong`）、
    `stderr.scrubbed.txt`（头块 `HTTP/1.1 200 OK`、
    `Content-Type: text/event-stream`；无 429、无「免费档 / 清单」
    字样，三条 grep 计数都是 **0**）、`home/tls_pins`。响应头里的
    `X-Oneapi-Request-Id` 是真实 trace 值，**不抄进本文**。
  以上证据里所有 key 一律以 `<KEY>` / `__KEY__` / `__APIKEY__` 占位符
  或 sha256 前 8 位出现，含明文的原始产物权限 600，均未进仓库；org id
  与 project hash 同理**只记字段名与长度、不记取值**。
