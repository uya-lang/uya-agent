# 修复 GoalUpdate 反复报 "monitor complete requires evidence"

## 目标

用户报「GoalUpdate 最近老报错」。在所有 session.jsonl 的 `✗ GoalUpdate` 工具
结果里，最高频（138 次）是 `Error: monitor complete requires evidence (the
acceptance command and its result summary)`；其余为 `worktree has uncommitted
changes`(5)、`todo has an in_progress item`(4)、`stale revision`(少量)。

根因：`src/agent/goal.uya:600-608` 在 monitor 模式下要求 `evidence` 非空，
但发给模型的工具 schema（`src/agent/ag_tools_schema.uya:86` TOOL_UPDATE_GOAL）
的 `properties` 里**没有 `evidence`**，`description` 也没提它。系统提示词
（`src/agent/prompt.uya:102`）却说 `update_goal action=complete always carries
evidence`。模型按 schema 生成调用 ⇒ 永远缺字段 ⇒ 同一个错误反复出现。

## 分解

1. Worker C：在 TOOL_UPDATE_GOAL 的 `properties` 增加 `evidence`（string，
   "Acceptance evidence: command(s) and result summary; required with action
   complete in monitor mode"），并在 description 里点明 complete 要带它。
2. Worker C：在 `src/selftest/st_ctxfit.uya`（已有 `tools_json` 判据）加回归：
   从 tools_json 输出里定位 `"name":"update_goal"` 的对象，断言其 properties
   中含 `"evidence"`；做防假绿对照（删掉新属性时应红）。不新增目标、不改 Makefile。

## 验收

- `make build` exit 0（schema 是单行 JSON 字面量，必须仍合法）。
- `make selftest` 全绿（或至少 st_ctxfit 相关轮全绿），新增腿能区分修前/修后。
- `make lint-size` exit 0；行宽豁免仅限 schema 那一行（已有注释说明）。
- 不改 goal.uya 的 CAS / 闸门语义，不删掉「证据」要求本身。

## 风险

- 旧模型可能仍不带 evidence：schema 修好只保证「能传」，不保证一定传；
  这次只修可观测的契约缺口，不把硬闸门降级为 warning。
- `evidence` 只在 complete 有意义，不能加进 required 列表，否则 pause/resume
  会被 schema 层挡住。
- 并行 worker 正在改 `src/pm/pm_seed.uya`、`src/selftest/st_pm2.uya`、`Makefile`；
  Worker C 不得碰这三个文件，避免集成冲突。
