# 默认 Monitor + tab 新序 + 20 并行 worker 设计

状态：设计定稿；执行按 [monitor-default-tab20-todo.md](monitor-default-tab20-todo.md)。

## 1. 目标

1. 新会话默认模式从 chat 改为 **monitor**：`plan_init` / `g_mode` /
   `g_plan` 静态初值 / `g_tui_mode` / `tuis_reset` 同源。显式
   `--plan` / `--chat` / `--build` 仍可覆盖；`--monitor` 保留为显式入口。
2. tab 轮转改为 **monitor → chat → build → plan → monitor**（顺序只在
   `tui_mode_next` 定义一次）。从默认 monitor 起：第 1 下 tab 进 chat、
   第 2 下 build、第 3 下 plan、第 4 下回到 monitor。
3. 子代理并发上限 `DELEG_MAX` 从 4 提到 **20**；`SEC_MONITOR` 明确要求
   监工「尽量并行派发独立任务，最多 20 个 worker」。

非目标：不改 `MODE_*` 的数值（会话日志兼容）；不改 worker 的 fork 模型、
报告契约与完成通知总线；不改 UI 面板只显示最后 4 个 worker 窗口的口径
（`VIEW_AG_MAX=4` 是展示上限，不是并发上限）。

## 2. 拆解与文件归属（并行不撞文件）

| 任务 | 拥有文件 | 内容 |
|---|---|---|
| A 默认模式 | `agent/plan.uya`、`agent/ag_title_prompt.uya`、`agent/agent.uya`、`agent/ag_config.uya`、`agent/ag_worktree.uya`、`ui/be_tui.uya`、`ui/ui_port.uya`、`selftest/st_responses.uya`、`selftest/st_mode_resume.uya`、`selftest/st_round_driver.uya`、`selftest/st_tasks_ws.uya` 及其余非 TUI 的「默认 chat」断言 | 默认 monitor；启动旗标与帮助文本；UI_ST_PLAN 载荷 "3" → monitor |
| B tab 与 TUI | `term/tui/status.uya`（含 `g_tui_mode` 初值）、`term/tui/hook.uya`、`selftest/tuis_core.uya`、`selftest/tuis_title_ask.uya`、`selftest/tuis_ui_port.uya`、`selftest/tuis_title_pty.uya`、`selftest/tuis_exit_cmd.uya` | `tui_mode_next` 新序 + 全部 TUI 自测/帮助串；TUI 侧默认 monitor |
| C 20 槽与提示词 | `agent/deleg.uya`、`agent/prompt.uya`、所有 `DELEG_MAX` 循环所在文件（`term/tasks.uya`、`term/view.uya`、`agent/workflow.uya`、`agent/ag_bg_notes.uya`、`agent/ag_tui_sessions.uya`、`agent/goal.uya`、`agent/deleg_persist.uya`、`agent/deleg_tokens.uya`）及 worker 相关 selftest | `DELEG_MAX=20`；`SEC_MONITOR` 并行要求；槽位文案/断言同步 |
| D 文档 | `README.md`、`README.en.md`、`DESIGN.md`、`docs/monitor-design.md`、`docs/monitor-todo.md`、`docs/oschina-promo.md` | 模式表、默认起点、tab 顺序、20 并发与验收记录 |

## 3. 验收判据

1. `make build`（含 link-audit）通过；`make lint-size` 通过。
2. 清掉宿主 `UYA_AGENT_*` 后 `./build/uya-agent --selftest` 全量 PASS、
   0 FAIL；重点看 `mode-truth`、`tui-keys`/`tui-plan`、`monitor-gate`、
   worker 通知相关轮次。
3. `make e2e-mode-restore`、`make e2e-config-flags`、`make doc-audit` 通过。
4. 行为判据：无旗标起在 monitor（`plan/mode` 记 monitor）；tab 一圈的四
   个落点依次 monitor/chat/build/plan/monitor；`--chat`/`--build`/
   `--plan` 仍覆盖；第 5 个并行 worker 能注册（不再报「槽位已满」）。

## 4. 风险

* 大量 e2e/自测写死「默认 chat」：默认一改会红；只在确有该前提的轮次
  显式 `agent_mode_force(MODE_BUILD)` 或改旗标，不改被测行为。
* 并行 worker 共用 `build/`：**worker 只改文件 + 跑 `make lint-size`，
  不跑 `make build`**；编译、全量验收、串行整合与提交由监工统一做。
* `DELEG_MAX=20` 放大槽表：`term/view.uya` 的 `VIEW_AG_MAX=4` 只限制
  面板展示，不跟着改，避免把一次常量调整变成 UI 版面重构。
* UI 端口 `UI_ST_PLAN` 的 fail-closed 仍是 build；新增 "3" → monitor，
  保持未知载荷不改动镜像的纪律。
* 一个任务一个 commit；整合一次一个来源；没有验收证据不报完成。
