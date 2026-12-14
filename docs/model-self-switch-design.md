# 模型自己切模型/提供方（`switch_model` 工具）

状态：设计定稿。实施分两腿：① 执行核与工具面；② 自测 + e2e + 文档。
编号：P188（版本串 `p188-model-tool`）。

## 1. 为什么

`/model`、`/effort` 只有**人**的入口（滚动模式文本、TUI 浮层、`--model` / `--provider`），
模型自己没有任何办法换模型 —— README §7 还写着「子代理继承父的 provider/model/强度，
但**不能自己切**」。真机上这笔账很具体：

* 长任务里模型知道「这一步该换个更强/更便宜的模型」（例如写完计划后切到执行档），
  但它只能停下来求人，或者干脆用错的模型硬跑；
* 同名模型跨提供方（P62：`aigw-local` 与 `autodl-api` 都发布
  `DeepSeek-V4.1-Flash`）时，模型连「自己现在跑在哪一家」都看不到，
  更没法在两家之间做选择。

所以补一个**模型可调用**的 `switch_model` 工具。它不是「再开一个人口」：语义与
`/model` 共用同一个收口（`agent_model_apply`），差别只在触发者与持久化。

## 2. 语义（与 `/model` 的差异写死在这里）

| 项 | 人的 `/model` | 模型的 `switch_model` |
|---|---|---|
| 生效时机 | 泵点当场生效，下一个 step 的请求就是新模型 | 同左（工具派发在泵点里，`cfg` 当场改） |
| 会话日志 | 落 `session/model`，`source` = `human` | 落 `session/model`，`source` = `model` |
| `--resume` | 跟着最后一条 `session/model` 走 | 同左（来源不影响恢复口径） |
| `settings.yaml` 写回 | 写（P71；`--no-dsh-writeback` 关） | **不写**（不同步人的默认选择） |
| 目录外的名字 | 允许（只换名字 + 告警） | **拒绝**（并回一份目录清单，教它怎么选） |
| 审批 | 人敲的即批准 | **无审批**（切换不越沙箱边界；人能看到 notice 与会话日志） |
| 子代理 | 同左 | 同左（各进程自有 `cfg`；工人换模型只影响它自己） |

不写回 `settings.yaml` 是刻意的：写回是「人的偏好」，模型替人改下次启动的默认
（还可能改到更贵的模型）是越权。会话内切换已经落 `session/model`，`--resume` 不丢。

## 3. 接口

### 3.1 schema（追加在 `workflow` 之后、MCP 之前；顺序见 §5）

```json
{"type":"function","function":{"name":"switch_model","description":"Switch this session's model/provider; the next request uses it. Omit model to report current + catalog. Never writes settings.yaml.","parameters":{"type":"object","properties":{"model":{"type":"string","description":"Catalog model id."},"provider":{"type":"string","description":"Optional provider key for same-name models."}}}}}
```

（常量 `TOOL_SWITCH_MODEL`，规则同其它工具：必须是 `{"type":"function","function":{`
开头的单条 JSON 字面量，Responses 形状靠 `TOOL_FLAT_STRIP` 文本变换，不另抄一份。
行宽超 80 按 AGENTS.md 在常量上方写 `// 行宽豁免：…`。）

### 3.2 参数

* `model`（可选）：目录里的模型 id。**不接受空串**以外的缺省 —— 缺省/空串 =
  报告模式。
* `provider`（可选）：提供方键（`settings.yaml` 的 `providers.<key>`）。
  同名模型跨提供方时必须给；给了就当**钉子**（不回退到别家，与 `--provider` 同口径）。
* **不**支持 `model: "provider/model"` 的 P62 斜杠写法：模型名里本来就可能有 `/`
  （`Qwen/Qwen3-32B`），工具用两个字段表达二元组，拆错的代价比少一种写法大。
  解析不了时错误文案要教它「用 provider/model 两个字段」。

### 3.3 结果（工具结果文本，统一用 `error: ` 前缀表示失败）

* 成功：
  `switched: <provider>/<model> · effort <level|(unset)> · ctx <N|unknown> (session-only; settings.yaml unchanged)`
* 幂等（本来就是这一对）：
  `already: <provider>/<model> (nothing changed)`
* 报告模式（无 `model`）：
  `agent_model_report_into(cfg, out)` 的原文（= 裸 `/model` 的那份报告，含
  `可选模型：` 分组清单）—— 复用，不新写一份格式。
* 模型不在目录：
  `error: model <name> is not in the catalog (call switch_model without model to list it, then pass provider and model separately)`
* 显式提供的 provider 没发布这个名字（且仍在别家有）：
  `error: provider <p> does not publish model <m> (call switch_model without model to list the catalog)`
* 目录为空（没有 settings.yaml / `--no-dsh-config`）：
  `error: no model catalog is available (settings.yaml could not be read)`
* 空模型名 + 给了 provider：报告模式（忽略 provider）。

### 3.4 结果里的 `effort` / `ctx`：读切换后的 `cfg`（`reasoning_effort` /
`context_window`），不自己算。切到不公布档位的模型时，`agent_model_apply` 已经回落，
工具结果只反映回落后的值。

## 4. 实现点

1. `src/agent/ag_tools_schema.uya`：加 `TOOL_SWITCH_MODEL` 常量；`tools_json` 在
   `TOOL_WORKFLOW` 之后、MCP 之前 `tools_put` 它（**总是出现**，与 workspace 同一条
   「目录跨模式稳定」口径；`allow_shell=false` 时也出现）。
2. `src/agent/ag_workspace_model.uya`：新增
   `export fn agent_model_tool_switch(cfg: &Config, args: &const JsonValue, out: &Buf) void`
   （≤100 行）。流程：
   * 取 `model` / `provider`（`js_obj_get_str_unescaped`，缺省即空）；
   * 幂等短路（**不依赖目录**，所以放在 ensure 之前）：`model` 等于 `cfg.model`
     且（`provider` 空或等于 `cfg.provider`）⇒ `already:`；
   * `agent_models_ensure(cfg)`；
   * 查目录：`mx_find(&g_mc, prov, pn, model, mn)`；`prov` 空时它本身就是跨提供方查。
     查不到时按 `pn > 0` 分成两条错误文案（显式 provider 不回退）；
   * 命中 ⇒ `agent_model_apply(cfg, e.provider…, e.model…, "model", true)`
     （`announce = true`：人能在 notice 区看见模型切了自己；日志 `source=model`）；
   * 成功/幂等/报告三种结果写进 `out`（**只追加**，与仓里其它工具同一形状）。
3. `src/agent/ag_request_stream.uya` 的 `dispatch_tool_body`：加一条
   `else if sv_eq_cstr(name, "switch_model")` 分支（派发点只有这一处，流式/非流式
   都必经它）。
4. **不要**改 `agent_model_apply` 的签名与既有权重行为；**不要**调
   `agent_model_save_default`；**不要**在工具里写 `settings.yaml`。

## 5. 工具 schema 预算（`docs/tool-schema-cost-design.md`）

实测基线：`tools=13894 B`（`UYA_SELFTEST_PROMBUDGET_ONLY=1`，31 条）。
新增一条 397 B ⇒ 必须**先压文字**（该文档 §4 的口径），把总量拉回
`PBM_TOOLS_TARGET = 14000` 以内，闸门 15000 不动。**结果**：压掉 17 处
description 文字（−397 B）后 `tools=13895 B`（32 条），两个预算数字未动。
允许的压缩范围：

* 只改 `description`（工具级/参数级）**文字**，不许动工具名、参数名、类型、
  `required`、枚举、工具顺序；
* 只删「与 system 段重复的纪律」「重复举例」「排版/教程式长句」，不许删
  「非它不可的坑」（write 先 read、edit 唯一匹配、bash 看退出码、ralph 只在人点名时、
  worktree 只在验收通过后 finish、monitor complete 带 evidence 等）；
* `st_prompt_budget` 的条数改成 32、名字表尾部加 `switch_model`（顺序与
  `tools_json` 一致）；目标/闸门两个数字**不动**。

## 6. 测试计划

### 6.1 自测轮（新文件 `src/selftest/st_model_switch.uya`，挂进 `MODEL_ONLY` 与全量）

全部走 `dispatch_tool_body`（不是直接调实现）—— 顺带钉住「名字对得上」：

| 用例 | 断言 |
|---|---|
| 工具表两种形状 | `tools_json(..., false)` 与 `(..., true)` 里都有 `"name":"switch_model"` |
| 报告模式 | 空 args ⇒ 输出含 `model`、`可选模型`，`cfg` 一个字节不变 |
| 同提供方切 | `{"model":"a-two"}` ⇒ provider=alpha、ctx=222000、输出 `switched:` |
| 跨提供方切 | `{"model":"a-two","provider":"delta"}` ⇒ provider=delta、ctx=333000 |
| 端点跟随 | e2e 断言第 2 条请求打到 B 的端口（自测轮不重复断 `base_url`） |
| 同名省略 provider | `{"model":"a-two"}` ⇒ 落在目录第一条（alpha/a-two） |
| 日志来源 | 会话日志的 `session/model` 事件 `"source":"model"`、模型是切换后的那一对 |
| 幂等 | 再切同一对 ⇒ `already:`，cfg 不变 |
| 目录外 | `{"model":"nope"}` ⇒ `error:`，cfg 不变 |
| 显式 provider 钉住 | `{"model":"b-plain","provider":"alpha"}` ⇒ `error:`，cfg 不变（不回退） |
| 空目录 | 复位目录后调用 ⇒ `error: no model catalog`（不崩） |
| 不写设置 | fixture `settings.yaml` 前后逐字节相同（工具不碰写回） |

夹具自建（`build/selftest_p188_home`，六条目录、含 alpha/delta 同名条目）——
不复用 P37 的 `MX_HOME`：那条 fixture 会随别的轮次长，断言基准必须独立。

### 6.2 e2e（新目标 `make e2e-model-switch`，真二进制 + 两个假网关）

`testdata/mock_gateway_switch.py --log FILE [--port-a N] [--port-b N]`：一个进程
起两个假网关（端口 0 = 内核挑，首行打印 `PORT-A` / `PORT-B`），请求日志每行
`GW-<NAME> #N model=… auth=… path=…`。N 是**全局**序号，正常流程里第 1 条在 A、
第 2 条必须在 B。`settings.yaml` 由 **Makefile** 写（先拿端口再落两提供方：
alpha=A、beta=B，各自 `apiKeyEnv`；alpha 发布 `alpha-1`、beta 发布 `beta-1`）。

* A 的第 1 条请求 ⇒ 回一条 `switch_model` 的 `tool_calls`
  （`{"provider":"beta","model":"beta-1"}`）；之后（切换没生效才会来的那些）
  回 `A-ANSWER`；
* B 的请求 ⇒ 回普通文本 `B-ANSWER`。

Makefile 目标断言（离线；`env -i` 清掉宿主导出的 `UYA_AGENT_*`）：

1. 会话日志里有工具回执 `switched: beta/beta-1`（工具真的被派发并生效）；
2. 第 2 条请求打到 B：`model=beta-1`、`auth=Bearer key-of-prov-b`、path 是
   那个端点，且**没有** prov-a 的 key；
3. A 恰好 1 条、没有 `GW-A #2`（切换没生效的话第二条会回到 A）；
4. 最终输出是 `B-ANSWER`（这一轮确实是 B 答的）；
5. `settings.yaml` 前后 `cmp` 逐字节相同（session-only，不写回）；
6. 会话日志的 `session/model` 事件里 `"source":"model"`、`"model":"beta-1"`；
7. 加入 `.PHONY` 与 `selftest:` 聚合清单（`selftest` 目标那一行）。

## 7. 非目标

* 不切推理强度（`/effort` 仍是人的入口；模型只切模型/提供方）。
* 不远程拉目录、不读 `modelOverrides`（与 `/model` 同一条只读本地口径）。
* 不加审批闸门（不越沙箱边界；可见性靠 notice + 会话日志）。
* 不改 web 侧的 `session/selectModel`（它本来就是人的入口）。

## 8. 文档更新

* `README.md`：工具分组表加一行；§7「模型、工作区与 worktree」补「模型也能自己切」
  的三条口径（会话内 / 不写回 / 目录外拒绝），并把「子代理…不能自己切」改成新事实。
* `DESIGN.md`：§6.1 工具目录（31 → 32 的**实际**条数、加一条；工具表说明里的
  「本仓自有」清单加 `switch_model`）、§6.2 契约表加一行、§8.8.1 的「不触发写回」
  清单加「模型的 `switch_model`」。
* `docs/tool-schema-cost-design.md`：条数 31 → 32、实测字节数更新
  （`tools=13895 B`）、
  一句话说明「新增一条、按 §4 压回了目标线」。
* 本文档即设计记录。

## 9. 风险与回滚

* 最坏故障是「切到一条打不通的路线」：目录来自人配置的 settings，切过去的端点/凭据
  与 `/model` 完全同一条路（P37 已验证）；失败时模型看得到 HTTP 错误，可以切回来。
* 目录外名字被拒绝，避免「名字换了、能力没跟上」的静默降级。
* 回滚 = 删工具常量 + dispatch 分支 + 自测/e2e/文档，`settings.yaml` 与历史都不受影响。
