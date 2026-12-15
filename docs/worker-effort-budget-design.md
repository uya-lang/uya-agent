# 工人推理强度继承 + 空正文截断自动降档

状态：已实现并验收（worker 提交 `6a4f2de`，合并提交 `97b094e`）。

## 背景

`af1c95b` 给工人加了推理强度上限 `DELEG_WORKER_EFFORT_CAP = "high"`：
工人克隆父配置后若强度高于 `high` 就压到 `high`。现场数据（2026-12-15，
`freeshare/deepseek-v4.1-flash` 的多个 depth=1 会话）显示：

* 工人被压到 `high` 后仍出现 `outputTokens == reasoningTokens == 32000`
  （或 `32768`）、正文为空、工具调用整块丢弃的回合，`turn/end` 为
  `max-tokens`；
* P59 的空正文截断不触发 `turn/retry`；交付 nudge 虽放行
  `AGENT_MAX_TOKENS`，但 `TN_WORKER_ONCE` / `TN_WORKER_MAX` 很快花光，
  工人仍会空手退出；
* 根因不是 `high` 与 `max` 的差别，而是推理本身可以把输出预算全部吃光，
  而端点/模型的实际上限可能远小于请求里的 `max_tokens`（默认 256000）。

同时用户要求：工人的思考强度默认应与监工一致，**除非监工显式要求
给一个思考强度**（现有 `profile` 的 `effort` 字段就是显式通道）。

## 目标

1. 工人默认逐字继承监工的 `reasoning_effort`，不再封顶。
2. 监工显式通过 worker profile 指定的 `effort` 仍优先覆盖继承值。
3. 工人回合因推理耗尽输出预算而**空正文截断**时，自动降低一档推理
   强度并重跑本回合，避免空手退出。
4. 不改变监工自身的截断/重试/提示行为；不改变有正文截断的既有语义。

## 设计

### 1. 去掉工人强度封顶

`src/agent/deleg.uya`：

* 删除 `DELEG_WORKER_EFFORT_CAP` 和 `deleg_clone_cfg` 里的 `worker-cap`
  封顶块；工人照旧继承 `reasoning_effort` / `effort_set` / `src_effort`。
* `deleg_profile_cfg` 的 `worker-profile` 显式 `effort` 在克隆后应用，保持
  最高优先级；这是“监工要求给思考强度”的既有通道。
* 监工运行时上下文里 profile 列表带上 `(effort: X)`（仅当配置了 effort），
  并把结尾那句改成“omitting profile inherits the monitor's own model and
  reasoning effort”，让监工知道默认继承与显式覆盖。

### 2. 空正文截断的自动降档

判据只在**工人**回合收尾层触发，不改 P59 的丢弃语义，也不改监工路径：

1. `src/agent/ag_request_stream.uya::agent_finish_step` 的 max-tokens
   分支里，`keep_cut == 0` 且不是 P134 的极小输出上限（`g_clamp_sent_tokens
   <= CLAMP_TINY_OUTPUT`）时，记录 `TR_HINT_EMPTY_CUT` 提示位。
   * 极小上限不是推理的锅，不降档；
   * 有正文的截断仍走 `TR_HINT_TRUNCATED`，保留正文、由既有 nudge/retry
     继续，不降档。
2. `src/agent/ag_turn_retry.uya` 新增 `TR_HINT_EMPTY_CUT` 与
   `turn_retry_note_empty_cut()` / `turn_retry_empty_cut()`；`tr_should`
   对 max-tokens 仍只放行 `TR_HINT_TRUNCATED`，监工行为不变。
3. `src/agent/ag_turn_nudge.uya::turn_nudge_go` 在常规交付 nudge 判决之前
   先尝试工人预算恢复：
   * 条件：`rc == AGENT_MAX_TOKENS`、`cfg.is_subagent`、空正文截断提示位、
     nudge 未被显式关掉（`g_nudge_set && g_nudge_max <= 0` 时不做）、未交付、
     无在跑 job、未被中断；
   * 调 `agent_effort_step_down(cfg, "worker-budget")`；成功则
     `todo_keep_next_turn()`（保住本轮清单）、打一行 `[worker-budget]`
     说明并返回 true，让 `agent_turn_loop` 用**同一份历史**再开一回合；
   * 这一步不注入提醒、不占 `turn/nudge` 额度；
   * 降不动（已在最低档/非推理模型）时返回 false，落回既有交付 nudge
     判决，额度逻辑不变。
4. `src/agent/ag_workspace_model.uya` 新增
   `agent_effort_step_down(cfg, src) bool`：
   * 目录里该模型公布了档位且是推理模型：取严格低于当前档位的**已公布**
     档位（含 `off`），调用 `agent_effort_apply`；
   * 目录缺席或未声明档位：按通用安全阶梯降档
     `max/xhigh -> high`、`high/medium -> low`、空/未知 -> `low`；
     不降到 `minimal/off`（避免未知网关拒收）；
   * 明确声明非推理模型或没有更低档时返回 false；
   * 通过 `agent_effort_apply` 落地，因此会写 `session/model`（source
     `worker-budget`），重启/resume 能看到降档后的强度。

### 3. 边界与终止性

* 降档严格递减且档位有限，最多 5–6 次；不需要额外计数预算。
* 预算恢复不消耗 nudge 额度；降到底后仍空正文时，既有 `TN_WORKER_ONCE`
  / `TN_WORKER_MAX` 交付 nudge 照常兜底。
* 监工空正文截断：提示位为 `TR_HINT_EMPTY_CUT`，`tr_should` 仍返回 false，
  `turn_nudge_go` 因 `!cfg.is_subagent` 不降档，屏幕提示与退出码不变。
* 显式关掉 nudge（`--turn-nudge 0`）的工人不做自动恢复。

## 验收

* 单测：
  * `deleg_clone_cfg` 父强度 `max` → 工人仍为 `max`（旧实现会变 `high`）；
  * `deleg_profile_cfg` 的 profile `effort` 仍覆盖继承值；
  * `agent_effort_step_down`：目录缺席时 `max -> high -> low -> false`；
    目录公布档位时只走已公布档位；空/未知档位降到 `low`；声明非推理
    模型返回 false；
  * `turn_nudge_go` 工人空正文截断：`max -> high` 且历史不变、额度不扣；
    再降到 `low`；降到底后仍能走正常交付 nudge；非工人/已交付/中断/
    job 在跑/nudge 显式关掉时不降档；
  * `agent_finish_step` 空正文截断设置提示位；极小上限与有正文截断不设。
* 命令：
  * `make build`
  * `make lint-size`
  * `make model-selftest`
  * `make notify-selftest`
  * `UYA_SELFTEST_RETRY_ONLY=1 build/uya-agent --selftest`
  * 测试时清掉 `UYA_AGENT_*` 环境变量，避免环境覆盖测试夹具。

## 涉及文件

* `src/agent/deleg.uya`
* `src/agent/ag_request_stream.uya`
* `src/agent/ag_turn_retry.uya`
* `src/agent/ag_turn_nudge.uya`
* `src/agent/ag_workspace_model.uya`
* `src/agent/prompt.uya`
* `src/selftest/st_tasks_ws.uya`
* `src/selftest/st_turn_nudge.uya`
* `src/selftest/st_responses.uya`（profile 提示词可选断言）

## 验收记录

* `make build` PASS（静态链接）
* `make lint-size` PASS（10 个改动文件满足三条硬指标）
* `UYA_SELFTEST_MODEL_ONLY=1 ./build/uya-agent --selftest` PASS（含新增
  `worker-effort` 轮：继承 max / profile 覆盖 / 自动降档）
* `UYA_SELFTEST_NOTIFY_ONLY=1 ./build/uya-agent --selftest` PASS（含
  `worker-budget` 正负路径与 `agent_finish_step` 空截断提示位）
* `UYA_SELFTEST_RETRY_ONLY=1 ./build/uya-agent --selftest` PASS
* `UYA_SELFTEST_PROMBUDGET_ONLY=1 ./build/uya-agent --selftest` PASS
  （工具 schema 13895 B ≤ 14000 B，monitor 固定前缀 1503 B ≤ 1600 B）
