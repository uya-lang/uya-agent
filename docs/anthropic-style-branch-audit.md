# docs/anthropic-style-branch-audit.md — 线协议三元化的分支点与测试面

本文件：`LLM_STYLE_ANTHROPIC=2` 落地前必须逐个过的分支点（45 条）、不许动
的分支（10 条）与测试面预测（16 条）。口径见
[支持设计](anthropic-messages-support-design.md) §1/§2 与
[协议备忘](anthropic-messages-spec.md) §12。只审计，不改 `src/`。

**位置写法**：表内一律省略 `src/` 前缀（`llm.uya` = `src/net/llm.uya`）；
`DESIGN.md` / `Makefile` / `README.md` 在仓根。「行为」栏括号里的注①之类，
展开写在该表下方。

## 0. 判据与分级

危险形状：大量分支写成 `if style == LLM_STYLE_RESPONSES {…} else {…chat}`
—— anthropic 落进 else 就等于被当成 chat。每条给一个结论：

| 标 | 含义 |
|---|---|
| 静默走 chat | 不报错、不告警，按 chat 的端点 / 形状 / 解析走 |
| 会发错形状 | 请求体或 URL 直接错，端点只回 400 / 404 / 422 |
| 只影响诊断 | 打印、`--print-config`、日志、子进程 env 里的字符串 |
| 无害 | 不必动（理由写在改法栏） |

阶段：**P1** net 解析 · **P2** 请求构建与头 · **P3** 配置与文档 · **P4**
端到端与重试（与设计 §2 的工人划分一致）。

总则：**名字认得、分派不写 else、协商只走显式**。这三条立住，多数分支自动
归位；反则绝大多数站点静默降级成 chat。

## 1. P1 — net 解析层

| 位置 | 行为 | 阶段 | 最小改法 |
|---|---|---|---|
| `llm.uya:63` 常量只有 0/1 | 无害 | P1 | 加 `LLM_STYLE_ANTHROPIC=2`；同步 :23-24 图例 |
| `llm.uya:68` `llm_style_from_name` | 静默走 chat（注①） | P1 | 四个 anthropic 别名 → 2；认不出才 -1 |
| `llm.uya:84` `llm_style_name` | 只影响诊断，但漏到 env（:527）⇒ 静默 | P1 | else 前加一条返回 `anthropic-messages` |
| `llm.uya:92` `llm_endpoint_path` | 会发错形状：else ⇒ `chat/completions` | P1 | 加一条返回 `messages` |
| `llm.uya:1549` 同步流式分派 | 静默走 chat（注②） | P1 | 三分派到 `llm_anth.uya` 的 handler |
| `allm.uya:146` 异步流式分派 | 静默走 chat（同注②） | P1 | 调**同一个** handler，不许写第二份 |
| `llm.uya:413`/`:696` `llm_split_scan` 实参 | 只影响诊断 | P1 | anthropic 传 2（style 不索引数组，不会越界） |
| `llm.uya:1136-1142` resp handler 的 `choices` 兜底 | 无害 | P1 | 新 handler **别**照抄「按 chat 回就交给 chat」 |
| `llm.uya:580`/`:1294` `*_out_from_nonstream` | 无害 | P1 | 新增 `anthropic_out_from_nonstream`，语义对齐 chat 那份 |
| `llm.uya:1616` `llm_stream_chat`、`allm.uya:293` | 无害（写死 CHAT 的专用入口） | — | 不动签名；调用方走通用版 |
| `retryx.uya:169` `rtx_retryable_status` | 静默不重试：集合缺 **409** | P4 | 补 409；`x-should-retry` 优先于状态码 |
| `retryx.uya:193` `rtx_retryable_body_code` | 静默不重试：缺 `rate_limit_error` | P4 | 加它；`invalid_request_error` / 422 仍不重试 |
| `httpc.uya:2929` 只读 `retry-after` | 无害 | P4 | 加 `x-should-retry` 提取（重试第一优先级） |

> 注①：返回 -1 ⇒ 三条入口腿（env / 提供方目录 / DSH 设置）全按「未声明」
> 处理：先打 `/responses`，404 再回退 chat。claude 端点上这两条都错。
> 注②：anthropic 帧没有 `choices`，chat 解析器一帧都不产，最后缺 `[DONE]`
> ⇒ `LlmStreamClosed`，症状看着像网络掐断，看不出是协议选错。

## 2. P2 — 请求构建与头（`ag_tools_schema.uya`）

| 位置 | 行为 | 阶段 | 最小改法 |
|---|---|---|---|
| `:1679` `build_model_request` | 静默走 chat + 会发错形状（注③） | P2 | style==ANTHROPIC ⇒ `build_anthropic_request` |
| `:1688` `build_headers` | 会发错形状：缺 `anthropic-version`（spec §1 必发） | P2 | 非 free 腿按 style 补 version + 鉴权二选一 |
| `:1781` `api_url_into` | 会发错形状：base 已带 `/messages` 时拼成双份 | P2 | 拼 path 前做一次尾缀防呆 |
| `:270` `tools_budget_bytes_for` | 静默：manifest 档判据是 CHAT，落不到 anthropic | P2 | 给 anthropic 一档容量（`input_schema` 字节数不同） |
| `:621` `request_bytes_needed` | 静默：低估 ⇒ 构请求失败且不说明原因（P203 现场） | P2 | 与上一条同批改，取三协议较大者 |
| 新 `agent/ag_anth_req.uya` | —— | P2 | `system` 块数组；连续 ROLE_TOOL 合并成一条 user 且 `tool_result` 排最前；thinking 默认整条不回传；不发 sampling |
| `:1424` responses 的 `input` 装配 | 无害 | P2 | 只搬移不复用：两协议 message 结构不同，历史内部格式不动 |

> 注③：else 落到 `build_chat_request`，`messages` / `stream_options` 整副
> chat 骨架打到 `/messages` ⇒ 端点只会回 400。这是最要害的一处。

## 3. P3 — 配置入口与文档

| 位置 | 行为 | 阶段 | 最小改法 |
|---|---|---|---|
| `agent.uya:452` `UYA_AGENT_API` | 静默走 chat：-1 ⇒ 警告一句后按未声明 | P1+P3 | 认名即自愈；警告串补 anthropic |
| `agent.uya:1183` `--api=` | 无害（今天就报错退出，不静默） | P3 | 期望值列表加四个别名 |
| `ag_config.uya:1099` 提供方 `api:` | 静默走 chat：不认 ⇒ :1107 那句「先试 /responses」+ `src_api` 退回 0 | P1+P3 | 认名自愈；顺手改文案 |
| `ag_interactive_tasks.uya:1823` DSH `api:` | 静默走 chat：三条入口腿里最容易漏的一条 | P1+P3 | 同上 |
| `dwhschema.uya:152` schema **已有** `anthropic-messages` | 静默走 chat：设置页能选、后端不认 ⇒ 选了等于没选 | P1 | 只改 `llm_style_from_name`；schema 一个字不动 |
| `websrv.uya:527` 子进程 env 注入 | 静默走 chat：值取自 `llm_style_name` ⇒ 子代理换协议 | P1 | 修 `llm_style_name` 自愈；补一条断言钉住 |
| `deleg.uya:849` `dst.api_style = src.api_style` | 无害（u8 直传） | — | 不动 |
| `agent.uya:203` + `ag_config.uya:953` 凭据三选一 | 缺两个 anthropic 变量 ⇒ 选了协议也没 key | P3 | 链上补 `ANTHROPIC_API_KEY` → `ANTHROPIC_AUTH_TOKEN` |
| `agent.uya:192` 默认 base_url 是 deepseek | 会发错形状：未给 base 就打去 DeepSeek 的 OpenAI 腿 | P3 | 没显式给 base 且 style=2 时才兜 `api.anthropic.com/v1` |
| `ag_completion.uya:347` `apis` 补全表 | 无害（补不出，不影响行为） | P3 | 加四个取值；形态列仍是 `e`（只认 `--api=值`） |
| `ag_worktree.uya:947`/`:1102` 帮助文本 | 只影响诊断 | P3 | 两行枚举补 anthropic |
| `ag_config.uya:155` 字段注释 | 只影响诊断（只列了两个常量） | P3 | 注释补第三个 |
| `dshcfg.uya:63` `api_style: Buf` | 无害（原样存，不校验取值） | — | 不动；注释已提到 anthropic |
| `ag_interactive_tasks.uya:2151` `sent as …` | 无害：else 印 `max_tokens`，Anthropic 的键名恰好就叫这个 | P3 | 复核即可，**别**顺手改成三分支 |
| `/status`、dry-run、probe 的 api 名 / endpoint 行（注⑥） | 只影响诊断 | P1 | 修完 name + endpoint_path 自动正确 |
| `DESIGN.md:712` §4.8 三态表、`README.md:254` | 只影响文档 | P3 | 表加一行 `anthropic-messages`（显式、**永不协商**）；README.en.md 同步 |

> 注⑥：`ag_interactive_tasks.uya:2241`/`:2249`、`ag_worktree.uya:2179`、
> `ag_request_stream.uya:3512`、`st_core.uya:97` —— 这一族都只是打印取值。

## 4. P4 — 端到端、重试、复用同一批构造器的侧路

| 位置 | 行为 | 阶段 | 最小改法 |
|---|---|---|---|
| `ag_request_stream.uya:2318` `agent_parse_nonstream` | 静默走 chat（注④） | P4 | 加第三分支 ⇒ `anthropic_out_from_nonstream` |
| `ag_request_stream.uya:1286` `h.style == 0 ? '0' : '1'` | 只影响诊断（anthropic 印成 `1`＝responses） | P4 | 三分取值，或直接印 style 的十进制 |
| `ag_request_stream.uya:2708-2761` step 循环 | 静默走 chat | P4 | 不改结构：P1+P2 到位后整串跟随；跑 `e2e-anthropic` |
| `ag_worktree.uya:713-750` 压缩 / 摘要腿 | 静默走 chat（同一批构造器） | P4 | 不必改码但**必须**跑通：压缩炸＝claude 路线不可用 |
| `ag_title_prompt.uya:190-223` 标题侧路 | 静默走 chat | P4 | 同上；`api_negotiate` 那句在显式声明下不触发 |
| `ag_request_stream.uya:1443-1472`/`:2427` 协商判据 | 无害（`src_api != DEFAULT ⇒ false`） | — | 见 §5 |
| `st_mock_server.uya:220-236` `/messages` 整段判成 web_search | 会误判（注⑤） | P4 | 按**请求体**分流：含 `web_search_20250305` 才走搜索腿 |
| `net/webx.uya:34`/`:457` 搜索腿自己发 `/messages` | 无害 | — | 见 §5：这条腿与 LLM 层正交 |
| 新 `st_anthropic.uya`（`anth_round()`）+ `selftest.uya` 接一行 + Makefile SRC | —— | P1/P4 | 纯解析用例与端到端接线放同一文件，别拆两处 |

> 注④：`--no-stream` 下 anthropic 的罐头 JSON 没有 `choices` ⇒ `finish=
> ERROR`，一次**成功**的回复被判成协议错（:2464 → `AGENT_PROTO`）。
> 注⑤：现在该分支要求体里出现 `web_search_20250305`，否则 verdict=93；
> 且 provider 的 `/messages` **不占** chat 轮次 ⇒ 轮号断言整批错位。

## 5. 不许动 —— anthropic 必须绕过的分支

判据只有一条：这些分支的开关是 **`cfg.opencode_free`**（opencode 免费门户
专用）或 **`src_api == API_SRC_DEFAULT`**（DSH 一次性协商专用），与线协议
style 正交。往里掺 style 判断，等于让 claude 沾上 opencode 的补丁。

| 位置 | 为什么不许动 |
|---|---|
| `ag_config.uya:553` `api_may_negotiate` 的 `style != RESPONSES ⇒ false` | 这条**已经**保证 anthropic 永不协商；别为「让 claude 也回退」放宽它 |
| `ag_config.uya:564`/`:573` `api_lock`+`api_negotiate`、`:578` 写死回退 CHAT、`:538` `g_api_resolved` | 协商状态机整族只服务「未声明」；anthropic 进这条族就是配置错 |
| `ag_request_stream.uya:2758`/`:2761` 那对调用点 | 位置与判据都对；加 anthropic 分支会造出「换协议再试」的第二条腿 |
| `ag_tools_schema.uya:925` `max_completion_tokens` 键名 | 判据是 `opencode_free`（官方抓包只有这个键名）；Anthropic 的键就叫 `max_tokens` |
| `ag_tools_schema.uya:885`/`:118-127` `strict:false` | 那是 chat 的 `function` 形状专用；anthropic 用 `input_schema`，DeepSeek 还禁 `tools[].type`（422） |
| `ag_tools_schema.uya:270` manifest 那一档 | 官方 12 项清单是 chat 抓包原文，anthropic 用不了；保持「只有 chat 进这档」 |
| `ag_oc_route.uya:770` `oc_down_should_retry`：`style != CHAT ⇒ false` | 429 降级只对 chat 成立（responses 无官方样本）；改成 `!= RESPONSES` 会静默给 claude 换清单 |
| `ag_oc_route.uya:311` 全族 + `oc_free_apply`（`x-opencode-*` / Bun 指纹 / 强制 stream / UA） | 兼容层与 style 正交；`e2e-opencode-free` 比逐字节形状，掺进来必崩 |
| `ag_oc_route.uya:420-470` Go→V2 反应式改路（判据是 host / path / 错误体特征） | 只对 opencode 端点有意义。P4 要**验证**改路后 `/messages` 后缀仍正确，但不改判据 |
| `net/webx.uya` 搜索腿（自带 `anthropic-version: 2023-06-01` + `x-api-key`） | 它是 provider 侧搜索，不是 LLM 腿；与 `llm_anth.uya` 只共用 HTTP 客户端，别合流 |

## 6. 测试面 —— 加 anthropic 后会不会变红

| 位置 | 变红？ | 为什么 |
|---|---|---|
| `st_responses.uya:1344` `api: anthropic` 那条 | **会红（唯一必然红）** | 现断言「不认 ⇒ `src_api==DEFAULT`+style==RESPONSES」；认名后变 `src_api=1`+style=2。改期望已派给 W3 |
| `st_responses.uya:1246-1285` `api_negotiate_round` | 不红 | 只喂 CHAT / RESPONSES，§5 的协商门没动 |
| `st_responses.uya:1139`/`:1144` `api_url_into` | 不红，但覆盖不到新腿 | 加 `ANTHROPIC ⇒ …/v1/messages`，外加 base 已带 `/messages` 的防呆断言 |
| `st_responses.uya:914-1091` `build_model_request` 全族 | 不红 | style 显式传，新分支是纯加法 |
| `st_responses.uya:695-718` `split_hits[].style`（0/1） | 不红 | 前提是新常量取 2，不改 0/1 的取值 |
| `selftest.uya:899` default-api 腿 | **不许动；动了才红** | 钉「默认 responses + `src_api=0`」，存量不动（设计 §0） |
| `selftest.uya:939/941/970-976` + `st_read_window.uya:936` `round_run_api` | 不红 | style 已是形参；P4 新增 anthropic 腿传 2，不改旧的 |
| 30+ 处 `cfg_pin_api(&c, LLM_STYLE_CHAT)`（`st_read_window` / `tuis_core` / `st_ctxfit` / `st_clip`…） | 不红 | 显式钉 chat（`src_api=3`），与三元化无关 |
| `st_sessions.uya:1147` | 不红 | 断言 dshcfg 把 `api` 解析成 Buf；dshcfg 不校验取值 |
| `st_tasks_ws.uya:2182`/`:2194` | 不红 | fixture 两方都是 openai-*；不往 fixture 塞 anthropic 就不相关 |
| `st_core.uya:21` `probe_payload`、`make probe` | 不红 | else 会打 chat 形状的探针体；P2 后补一条 anthropic 形状属增强不属回归 |
| `Makefile:2381` `e2e-api` | **条件性红** | grep 是精确串（含 `negotiable→chat/completions`），改 `--print-config` 措辞就红。**只新增 `--api=anthropic` 那条，别改旧串**；`--api=bogus` 须仍报错 |
| `Makefile:1022` `e2e-provider`（:1039 `^api = openai-completions`） | 不红 | 目录 fixture 只有 openai-*；要验 anthropic 提供方就再加一条腿，别动这条 grep |
| `Makefile` `e2e-opencode-free` | 不红 —— **前提是 §5 的判据守住** | 它比的是 free 模式的请求字节；anthropic 一旦读了 `opencode_free` 的位就崩 |
| `Makefile:571` `selftest` 目标 | —— | P4 收尾时加 `e2e-anthropic` 并挂进去（设计 §2 P3 行） |
| `make check build selftest-fast lint-size doc-cover` | 会拦新文件 | 三个新文件必须头四段 + ≤2000 行 + 函数 ≤100 行 + 行宽 ≤80 码点 |

## 7. 落地顺序（红点最少）

1. **P1 三张表**：`llm_style_from_name` / `llm_style_name` /
   `llm_endpoint_path`。做完 `--api=anthropic` 不再静默降级，`/status`、
   `--print-config`、子进程 env 同时归位 —— 代价是 `st_responses.uya:1344`
   当场变红（**预期内**，见 §6）。
2. **P1 分派**：`llm.uya:1549` + `allm.uya:146` 走同一个新 handler。
3. **P2**：`build_model_request` / `build_headers` / `api_url_into` 三处，
   外加容量估算那两处（`:270` + `:621`）。
4. **P4**：`agent_parse_nonstream` + mock 按体分流 + 重试集合，再加
   `e2e-anthropic` 并挂进 `selftest`。
5. 每阶段跑 `make check build selftest-fast lint-size doc-cover`；
   P4 之后跑全量 `make selftest`。

**审计计数**：45 条分支点（§1 13 · §2 7 · §3 16 · §4 9），判为「静默走
chat」的 13 条，逐条落在：`llm.uya:68`（根因，返回 -1）、三条入口腿
`agent.uya:452` / `ag_config.uya:1099` / `ag_interactive_tasks.uya:1823`
（`--api=` 今天显式报错，不算静默）、两张流式分派表 `llm.uya:1549` +
`allm.uya:146`、两个请求构造器 `:1679` + `agent_parse_nonstream:2318`、
step 循环 `:2708-2761` 与压缩 `ag_worktree.uya:713` / 标题
`ag_title_prompt.uya:190` 两条侧路、子代理 env `websrv.uya:527`、以及
`dwhschema.uya:152` 的「前端能选、后端不认」。`llm_style_name`（:84）
单看只是诊断行，但它喂给 `websrv.uya:527`，所以与上面合并计一次。
