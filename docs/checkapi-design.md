# /checkapi — 网关协议契约体检（设计 + 冻结契约）

参考物：客户侧复测用的 Python 脚本 `retest_kimi_k3.1_pro.py`（669 行、18 个
`case_NN_*`、只用标准库）。本文把它移植成 TUI/REPL 命令 `/checkapi`，并按
本仓纪律重写（不照搬 Python 的形状）。

## 1. 命令面

```
/checkapi                       等价 /checkapi all（默认全测）
/checkapi chat                  只测 OpenAI Chat Completions 一族
/checkapi responses             只测 OpenAI Responses 一族
/checkapi messages              只测 Anthropic Messages 一族
/checkapi <scope> --out <path>  额外把证据写成 JSON
```

* 别名：`completions` / `openai-completions` → chat；`response` /
  `openai-responses` → responses；`anthropic` → messages；`all`/空 → 三族。
* 目标端点取**当前会话的 cfg**（`base_url` / `api_key` / `model` /
  `verify` / `pin` / `timeout_ms`）——测的就是你正在用的那个网关。
  与 `cfg.api_style` 无关：三种协议都照各自路径发请求。
* 未知参数只回用法行（与 `/proxy` 同口径）；**不做** `/checkapi <url>`。
* `api_key` 一个字节都不许进报告、证据文件与日志。

## 2. 判定分四档（与原脚本最大的不同）

原脚本把 18 项平铺成 PASS/FAIL，于是「网关比官方宽松」被算成「不通过」
（报告自己的结论就是：7 项未通过**不是接口不可用**）。本仓分三档：

| 码 | 名 | 含义 |
|---|---|---|
| 0 | `PASS` | 与官方基线一致 |
| 1 | `DIFF` | 契约偏差：基线要求 400 却给了 200，或 400 的文案不含基线短语 |
| 2 | `FAIL` | 不可用：连不上 / 超时 / 5xx / 解析不出 / 200 但能力条件不满足 |
| 3 | `N/A` | 不适用：该端点不提供这个协议面（首条 404/405 ⇒ 整族跳过），或该模型族没这能力（见 §7） |

汇总行印四档计数 + `共 N`（**N 只数本次 scope 真跑/该跑的条数**：
`/checkapi chat` 的 `共` 是 5 不是 18），不印百分比。`N/A` 是后加的第四档，
理由见 §7 末（拿它打 api.anthropic.com 这种「只有一个协议面」的端点时，
把「协议面不同」算成 FAIL 是谎报）。

## 3. 检查表（5 + 4 + 9 = 18 条）

路径 = `base_url` 补斜杠后接 `chat/completions` / `responses` / `messages`；
`messages` 一族额外带 `anthropic-version: 2023-06-01`。夹具沿用原脚本的
字面量（`zqx_lookup_receipt` / `LCM-42` / `协议兼容测试通过` / ~2700 token
的稳定前缀），否则跨报告无法比对。

### chat（id `C1..C5`）

| id | 名称 | 基线（应当） | 档位 |
|---|---|---|---|
| C1 | Chat 正文 | 200 且 `choices[0].message.content` 非空 | 能力 |
| C2 | Chat 强制 tool_choice | 400 且文案含 `incompatible` 或 `thinking` | 契约 |
| C3 | Chat 缓存（流式） | `stream:true`+`stream_options.include_usage`；第 1 次 `prompt_tokens_details.cache_write_tokens>0`，第 2 次 `cached_tokens>0` | 能力 |
| C4 | Chat 缓存参数校验 | 400 且文案含（`mode`/`implicit`）与（`ttl`/`5m`） | 契约 |
| C5 | Chat JSON 模式 | 200 且 `response_format:{"type":"json_object"}` 的正文能 parse 且 `author` 非空白 | 能力 |

### responses（id `R1..R4`）

| id | 名称 | 基线 | 档位 |
|---|---|---|---|
| R1 | Responses 正文 | 200 且 output 文本非空 | 能力 |
| R2 | Responses tool_choice | `required`/`none`/对象三种形态都 400 且文案含 `unsupported tool_choice` + `incompatible` | 契约 |
| R3 | Responses reasoning.effort=none | 400 且含 `"none" is not supported` + `is not a Responses wire value` | 契约 |
| R4 | Responses 缓存 | 两次同请求：`input_tokens_details.cache_write_tokens>0`、`cached_tokens>0`、命中率 ≥90% | 能力 |

### messages（id `M1..M9`）

| id | 名称 | 基线 | 档位 |
|---|---|---|---|
| M1 | Messages 协议兼容 | 200 且正文含「协议兼容测试通过」 | 能力 |
| M2 | Messages 思考开关 | `thinking:{"type":"disabled"}` → 200 且正文非空 | 能力 |
| M3 | Messages 思考强度 | `thinking:{"type":"enabled","budget_tokens":1024}` → 200 且有 thinking 块 + 正文 | 能力 |
| M4 | Messages effort 对齐 | `output_config:{"effort":"high"}` → 200 且有 thinking 块 | 能力 |
| M5 | Messages 工具闭环 | `tool_use`（name/input 对）→ 回传 `tool_result` → 200 `end_turn` 且正文非空 | 能力 |
| M6 | Messages 强制 tool_choice | 400 且文案含 `tool_choice` + `incompatible` | 契约 |
| M7 | Messages 缓存 TTL 写入 | `cache_control:{"type":"ephemeral","ttl":"5m"}` 两次：`cache_creation_input_tokens>0`、`cache_read_input_tokens>0` | 能力 |
| M8 | Messages 缓存参数校验 | 合法 → 200 且 write>0；`ttl:"3m"` → 400 含（`cache_control`/`ephemeral`）+（`ttl`/`5m`）；`type:"persistent"` → 400 | 能力+契约 |
| M9 | Messages 缓存命中率 | write>0、read>0、≥90%（input 口径两种都兼容） | 能力 |

约定：能力档只出 PASS/FAIL；契约档出 PASS/DIFF/FAIL（传输层死了仍算
FAIL）。M8 里 `ttl:"3m"` 只判 400 而不判文案时按 DIFF（文案缺但确实拒了）。

## 4. API 契约（两个 worker 共用，不许各写一份）

新文件 `src/agent/ag_checkapi.uya`，前缀 `ckapi_`：

```uya
export const CKAPI_SCOPE_CHAT: i32 = 1;
export const CKAPI_SCOPE_RESPONSES: i32 = 2;
export const CKAPI_SCOPE_MESSAGES: i32 = 4;
export const CKAPI_SCOPE_ALL: i32 = 7;

export const CKAPI_V_PASS: i32 = 0;
export const CKAPI_V_DIFF: i32 = 1;
export const CKAPI_V_FAIL: i32 = 2;

// 参数 → 位掩码；空串=ALL；认不出=-1
export fn ckapi_scope_from_arg(p: &const byte, n: usize) i32

// 全流程：解析参数→逐条检查→把报告文本追加进 out；返回 0=跑了，1=没跑
// （用法错/参数不认识/无 key）。**不打印**，打印是调用方的事。
export fn agent_checkapi_cmd_apply(cfg: &const Config, line: &const Buf,
    out: &Buf) i32

// 派发点唯一入口：先打一行「开始」回执，跑 apply，把 out 原样落屏
// （TUI 走 tui_add_notice，滚动模式 tty_write(&tty_ui, 2, …)）。
export fn agent_checkapi_cmd(cfg: &const Config, line: &const Buf) void
```

内部必备（自测只认上面三个对外名）：

* `ckapi_url_into(cfg, path_word, &u)` —— 自己拼 URL，**不复用**
  `api_url_into`（那条带 opencode 改路状态机，体检不该受它影响）。
* `ckapi_req(cfg, path, body, &status, &raw) bool` —— 走
  `http_request(url,"POST",hdrs,...,cfg.verify,cfg.pin,&resp,&tc)`，
  单条超时 `min(cfg.timeout_ms, 240000)`，失败=FAIL 且把**原因**写进 detail。
* `ckapi_prefix_into(tag, &out)` —— ~2700 token 稳定前缀 + 每次运行的
  nonce（秒数 `& 0xFFFF` 的 4 位十六进制），沿用原脚本 `make_prefix`：
  前缀太短会被块对齐抹平，命中率会掉到 89% 造成误判。
* `ckapi_sse_usage(raw, &out)` —— 从 SSE 文本里取**最后一个**带 `usage`
  的 `data:` 帧（C3/M7 流式用）。

报告行格式（自测按稳定子串断言，别改口径）：

```
[checkapi] 开始 all 目标 https://gw/v1 模型 kimi-k3.1-pro · 预计 8–30 请求、约 1–2 分钟 · esc 中止
[checkapi] 基线 kimi-k3.1-pro 官方行为（2026-11-28）· 换模型族时 DIFF 多为基线不匹配，不是网关故障
[checkapi] messages 这一族本 agent 不使用，纯网关兼容性体检
[checkapi] C1 Chat 正文 PASS HTTP 200 正文 2 字
[checkapi] C2 Chat 强制 tool_choice DIFF HTTP 200 基线要 400+incompatible
[checkapi] 汇总 PASS 11 DIFF 5 FAIL 2 共 18
```

即：每行以 `[checkapi] ` 开头，检查行含 id（`C1`…`M9`）与 `PASS`/`DIFF`/
`FAIL` 之一，汇总行含 `汇总`。中止时末行含 `已中止`。

证据 JSON（`--out`）形状对齐原脚本的 `retest_result_*.json`：

```json
{"target":…,"model":…,"time":…,
 "baseline":"kimi-k3.1-pro-official-2026-11-28",
 "summary":{"total":18,"pass":11,"diff":5,"fail":2},
 "items":[{"id":"C1","name":"…","verdict":0,"detail":"…","evidence":{…}}]}
```

`evidence` 只放状态码与响应节选（≤800 字节），**不含** Authorization。
`baseline` 与 `target`/`model` 并列在顶层：这 18 项的「应当」是按
kimi-k3.1-pro 官方行为定的，换模型族（如 claude-haiku-5-5）时契约族与
思考族的 DIFF 多是基线不匹配而非网关故障 —— 报告首行之后那行 `基线 …`
与这个字段就是干这个的，跨报告比对必须先看它。

## 5. 接线点（改动位置按锚文本找，别按行号）

| 文件 | 锚 | 动作 |
|---|---|---|
| `src/agent/ag_plan_pump.uya` | TUI 链里 `/proxy` 那一段（`agent_proxy_cmd(cfg, line); return false;`）之后 | 加 `/checkapi` 分支 |
| 同上 `agent_tui_cmd_safe` | **不加**（阻塞 1–2 分钟 + 要网络，与 `/mp4` 同一理由） | 回合中敲进去自然落「已收到 /checkapi：本回合结束后执行」 |
| `src/agent/ag_interactive_tasks.uya` | 滚动 REPL 链 `/proxy` 段之后 | 加同一分支 |
| `src/agent/ag_tui_sessions.uya` | `agent_tui_commands` 里 `/proxy …` 那两行之后 | 加一行清单 |
| `src/term/tui/hook.uya` | `tui_open_help` 的 help 串里 `/mouse` 那句附近 | 加一句 |
| `README.md` | 命令清单（``/proxy [on|off]`` 那段）与 §命令表 | 加一条 |
| `Makefile` | `SRC :=` 主清单里 `src/agent/ag_proxy_cmd.uya` 旁边 | 加新文件（**W1 改这里**） |
| `Makefile` | 尾部 `SRC += src/selftest/st_maxtokens.uya` 之后 + `FAST_ROUNDS` | 加自测片与 `CHECKAPI`（**W2 改这里**，与 W1 不同处，避免冲突） |

## 6. 自测（新片 `src/selftest/st_checkapi.uya`，前缀 `cka_`）

全程离线：只打 `127.0.0.1`，不需要真 key、不联网；三条注册腿都在
`selftest.uya` 主序列 `m10b`（proxy 轮）之后加一个 `m10c`，并加
`UYA_SELFTEST_CHECKAPI_ONLY` 单跑入口。

| 腿 | 判据 |
|---|---|
| A 参数解析 | `ckapi_scope_from_arg` 七个取值 + 空 → ALL + 垃圾 → -1；`/checkapi bogus` 的 out 含 `用法` 且 rc==1 |
| A2 基线归因 | 四种 scope（含默认 all）跑出来的 out 里，**首行之后那一行**含 `基线`；`--out` 的 JSON 顶层含 `baseline`（与 `target`/`model` 并列） |
| B 死端点 | cfg.base_url=`http://127.0.0.1:1`、timeout 500ms → 每行 FAIL、含 `汇总`、不挂住 |
| C 现地假网关 | fork 一个 127.0.0.1:0 的脚本化网关：断言三种协议的请求行字节（`POST /v1/chat/completions`、`POST /v1/responses`、`POST /v1/messages` + `anthropic-version: 2023-06-01` + `Authorization: Bearer <测试key>`）；并且「该 400 却回 200」必须判 **DIFF** 不是 FAIL，「400 文案全中」必须判 **PASS** |
| D 证据 | `--out build/checkapi.json` 落盘可 `js_parse`，含 `summary`，且整份字节里**找不到** key |

## 7. Claude 基线族（W3）

第一版的 18 项「应当」是 **kimi-k3.1-pro 官方行为**口径（`official-baseline-
2026-11-28` + 客户报告），拿它测 `claude-*` 会有四处系统性误判。第四档
`N/A` 与「首条 404/405 ⇒ 整族跳过」已进第一版（W1 实做）；**W3 补的是
下面这张 Claude 判据表本身**。

### 7.1 选哪张表

* `--baseline kimi|claude` 显式指定；**默认按模型名自动**：`cfg.model`
  含 `claude`（不分大小写）→ claude，否则 kimi。
* 报告第二行与 `--out` 的 `baseline` 字段跟着变：
  * kimi：`kimi-k3.1-pro 官方行为（2026-11-28）` /
    `kimi-k3.1-pro-official-2026-11-28`
  * claude：`claude 官方行为（Anthropic Messages 语义）` /
    `claude-official-anthropic`
* kimi 表**一个字不改**（现有自测断言是它的回归钉）。

### 7.2 Claude 表（与 kimi 表的差）

| id | Claude 口径 |
|---|---|
| C1 | 同 kimi（200 且正文非空） |
| C2 | **200 且 `tool_calls` 里 name == `zqx_lookup_receipt` → PASS**；200 但没调工具 → FAIL；400 → DIFF（官方支持强制）；其他 → FAIL |
| C3 | `N/A`（Anthropic 无 OpenAI 式自动缓存字段） |
| C4 | `N/A`（`prompt_cache_options` 非 Anthropic 字段） |
| C5 | 同 kimi（JSON 模式） |
| R1 | 同 kimi（Responses 正文） |
| R2 | `N/A`（Responses 是 OpenAI 协议面，Anthropic 无对应基线） |
| R3 | `N/A`（同上） |
| R4 | `N/A`（同上；OpenAI 式自动缓存对 Anthropic 不成立） |
| M1 | 同 kimi（协议兼容正文） |
| M2 | 同 kimi（thinking disabled → 200 且正文非空） |
| M3 | 模型名含 `haiku` → `N/A`（无扩展思考）；否则 200 + thinking 块 + 正文 → PASS；400 且文案提 thinking 不支持 → `N/A`；其他 → FAIL |
| M4 | `N/A`（`output_config.effort` 是 Opus 4.5+ 的字段，不是通用基线） |
| M5 | 同 kimi（tool_use → tool_result → end_turn 正文） |
| M6 | **200 且 `tool_use` 块 name == `zqx_lookup_receipt` → PASS**；200 但没调工具 → FAIL；400 → DIFF；其他 → FAIL |
| M7 | 夹具改 **content block**：`messages[0].content` 是数组，块上挂 `cache_control:{"type":"ephemeral","ttl":"5m"}`；200 且第 1 次 `cache_creation_input_tokens>0`、第 2 次 `cache_read_input_tokens>0` → PASS；否则 FAIL |
| M8 | 合法腿用 content-block 夹具（200 且 write>0）；`ttl:"3m"` / `type:"persistent"` 两条非法腿也挂在 content block 上（400 且文案含 `cache_control`/`ephemeral` 与 `ttl`/`5m`）→ PASS/DIFF/FAIL 同 kimi 口径 |
| M9 | content-block 夹具；write>0、read>0、≥90% → PASS |

**M 族请求头（两张表都生效）**：**总是**同时发 `Authorization: Bearer
<key>` 与 `x-api-key: <key>` —— Anthropic 官方要后者，中转侧两个都认，
多带一个头对 kimi 网关无害。

**不做**：真伪（是不是真官方）是另一个维度（`/v1/models` 的 `owned_by`
与声明协议、上游报错指纹如 `InvokeModel: operation error Bedrock Runtime`、
reasoning/signature 形状、计费字段存在性），不并进 `/checkapi`，要做得单开
一棒。

### 7.3 W3 要补的自测腿（在 `st_checkapi.uya` / `st_checkapi_gw.uya`）

* claude 基线下：M6 假网关回 200 + `tool_use` → **PASS**（不是 DIFF）；回
  400 → DIFF；C2 回 200 + `tool_calls` → PASS。
* 线上字节：M 族请求带 `x-api-key: <测试key>`；M7 的请求体里
  `cache_control` 在 content 数组元素内（不是根层）。
* `claude-haiku-5-5` 自动选 claude 表且 M3/M4 记 `N/A`；`--baseline kimi`
  能覆盖自动选择；报告第二行含 `claude 官方行为`；证据 `baseline` 字段为
  `claude-official-anthropic`。
* kimi 表回归：现有断言全绿（默认模型名不含 claude → kimi）。

## 8. 验收（一个 worker 一条链，跑一次）

```bash
rm -rf build && make build          # 静态链接 + link-audit
make check                          # 类型检查
make doc-cover                      # 文件头四行 + 每个 fn 的前置注释
make lint-size                      # ≤2000 行 / ≤100 行 / ≤80 码点
env UYA_SELFTEST_CHECKAPI_ONLY=1 ./build/uya-agent --selftest   # W2
make selftest-fast                  # 全量快档（W2 之后）
```

## 9. 验收踩坑（W2 的自测腿必须钉住这两条）

功能冒烟抓到两处「编译全绿、行为是错的」——`make build`/`check`/
`lint-size`/`doc-cover` 四条对它们**零信息量**（与踩坑 94 同族：全绿只覆盖
被断言过的东西），所以只能靠自测腿钉：

1. **「开始」行被去重逻辑吃掉**：cmd 先把 head 写进局部 Buf，跑完 apply
   又按 `head.len` 把 out 开头裁掉再落屏 —— 结果是 head **一处都没打**，
   屏幕上第一行直接是「基线 …」。正确口径：head 只由一处写、落屏也只有一处。
   → 腿要断言 `开始` 在整份输出里**出现且只出现一次**，且**行号在 `基线` 之前**。
2. **scope 只解析不门控**：`ckapi_run` 无条件跑三族，`r.scope` 存了没人读 ——
   `/checkapi chat` 照样 18 条、汇总也报 18。
   → 腿要断言 `/checkapi chat` 只有 `C1`–`C5` 五行、汇总 `共 5`；
   `/checkapi messages` 只有 `M1`–`M9`、`共 9`；`/checkapi responses` `共 4`。
   证据 `summary.total` 同口径（scope 排除的族**不出现**，连 N/A 占位都不写 ——
   与「404 整族跳过」是两件事：后者仍计入 `verdict:3`）。

## 10. 拆线（W1b，合并之后）

`src/agent/ag_checkapi.uya` 现在 1941 行、`src/selftest/st_checkapi.uya` 898
行：硬指标（≤2000）都过，但 CODING.md §1.3 的软线是 **>800 行该拆**。切点
走文件里**已有的段落 banner**，按「一文件一职责」**只搬移、不重写**（判据：
声明数不变 + 逐声明代码逐行相同 + 全仓行数的多重集合与拆分前一致 + 四条
验收仍绿 + `CHECKAPI_ONLY` 仍 PASS）。**别腰斩任何函数。**

`ag_checkapi.uya` 切成 5 片（按原文件位置连续切，SRC 里也按这个顺序排，
避免「编排在被用之前先被解析」这类顺序问题）：

| 片 | 原文件行段 | 装什么 |
|---|---|---|
| `ag_checkapi.uya` | 1–618 | 参数解析、URL/请求头、状态与落账（报告行/证据） |
| `ag_checkapi_wire.uya` | 619–997 | JSON/SSE 导航与夹具（前缀、nonce、比例算法） |
| `ag_checkapi_openai.uya` | 998–1347 | chat 一族 C1–C5 + responses 一族 R1–R4 |
| `ag_checkapi_anthropic.uya` | 1348–1731 | messages 一族 M1–M9 |
| `ag_checkapi_run.uya` | 1732–1941 | 一次体检的编排 + 两个对外入口 |

`st_checkapi.uya` 切成 2 片：主片留四腿的 `cka_*_round`，另起
`st_checkapi_gw.uya` 装假网关骨架与脚本化应答。

命名沿用**原文件前缀**（`ckapi_` / `ck_` / `cka_`），并按本仓拆分片的既有
写法在文件头「命名」那一行写明「沿用原文件前缀（本片是同一模块的内部拆分，
对外是一个整体）」——与 `diff/` 共用 `gd_`、`st_mock_server.uya` 那批拆分片
同一个例外口径。`Makefile` 的 `SRC` 必须按依赖序把新片插在原片**之后**。

## 11. 本仓硬约束（worker 必读）

* 新文件 ≤2000 行、单函数 ≤100 行、**新增行 ≤80 个 Unicode 码点**
  （中文按 1）；量法只有 `make lint-size`，别用 `awk`（mawk 按字节数）。
  不可断的长字面量在**上方 5 行内**写 `// 行宽豁免：<理由>`。
* 4 空格缩进，不用制表符。
* 文件头顺序固定的四行（本文件 / 不变量 / 依赖 / 命名），第 1 行是真实路径；
  每个 `fn` / `export fn` 紧邻上方 1–3 句 `//` 注释。
* 合并命名空间：跨目录**不写** `use <本地域>.x;`；前缀就是命名空间。
* `buf_append_cstr` **不补 `\0`**，当路径/argv 用要 `buf_append_cstr_z`。
* 出参 Buf 一律 `buf_empty()` 接（`buf_new(N)` 接会漏 N 字节）。
* 外来字节（上游响应体）不许原样进转录：走 `out_diag` 那套转义 + 限长。
