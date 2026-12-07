# 监工的任务清单中途丢失：一轮一击的清空

状态：设计定稿（实现见 §6 的进度）。相关问题见
[docs/monitor-design.md](monitor-design.md) §5（监工协议）与
DESIGN.md §9.2（todo 的设计点）与踩坑 155。

## 1. 现象与根因

现场（用户报的）：monitor 会话里先用 `todo_write` 写下一份清单（监工协议
要求「先设计 + todo，再派 worker」），一轮结束 / 人中途敲一句话 / goal 自动
续跑下一轮之后，清单在常驻任务块与 `/tasks` 里就**空了**；模型下一轮也拿不
到它（`todo_remind_step` 只说计数，不抄正文）。

根因：`agent_log_turn_start`（`src/agent/ag_title_prompt.uya`）**无条件**
`todo_clear(&g_todos)`。这一行是 DSH 投影口径（`apply: turn/start → null`，
踩坑 155 补上的），对 build / plan / chat 成立 —— 那一回合的执行清单就该跟
着回合走。

但 **monitor 的清单不是回合级的**：`docs/monitor-design.md` §5 第 2 条明确
写着「清单用 `todo_write` 落盘；每轮开始读清单，结束更新状态」，而 monitor
的「一轮」= 一次 `agent_turn_loop`（`agent_goal_drive` 调它，
`src/agent/ag_worktree.uya` 1514 行）= 一次 `turn/start`。于是协议要求跨轮
那件东西，被每轮开头那一行清掉 —— 写得越勤，丢得越快。

折叠侧同源：`agent_hist_from_log` 认 `turn/start` 也 `todo_clear`
（同文件 1202-1205 行），所以 `--resume` 恢复一条 monitor 会话同样把清单清
空，屏幕上看起来像「恢复会话后清单又没了」（踩坑 154 修过一次的那个症状的
另一条路）。

连带影响：goal 完成闸门里「todo 还有 in_progress」那一条
（`src/agent/goal.uya` 626-633 行）在 monitor 会话里从来没生效过 —— 每轮开
头清单已经空了，闸门永远看不到条目。

## 2. 修法（定稿）

一条不变量：**清单的生命周期跟着会话模式，不跟回合。**

* build / plan / chat：回合开始清空（**不变**，踩坑 155 的语义保留）。
* monitor：回合开始**不清**。它只在两处消失：
  * 换会话（`agent_session_scoped_reset`，`/new` / `/resume` / fork / 启动）；
  * 模型自己提交空清单（`todo_write` 的 `todos: []` 是合法整表替换）。

实现点**两处，必须同源**（live 与 resume 各一份判断，不一致就会「当时在，
恢复后没了」）：

1. `src/agent/todo.uya` 新增 `todo_turn_begin(s)`：提醒计时清零；非 monitor
   才 `todo_free(s)`。`agent_log_turn_start` 改调它（`todo_clear` 留给换会话
   那一处，语义不变）。
2. `agent_hist_from_log` 的 `turn/start` 支：`if !monitor_on()` 才
   `todo_clear(&g_todos)`。

面板：状态没被清，`tasks_panel_sync` 的内容不变，屏幕不会闪 —— 不需要额外
推一次。

模型侧：清单正文仍在上一次 `todo_write` 的 `tool_calls` 里（不变量 ④ 不变：
清单不是第二条模型消息）。本轮**不**新增注入，理由见 §3。

## 3. 明确的非目标

* **不做「每轮把清单正文注入回上下文」**。那会拆掉不变量 ④，并把 monitor
  的每轮成本再抬一档（`monitor-token-cost-design.md` §2 里轮次成本已含清单
  回显）。压缩把 `tool_calls` 折进 checkpoint 之后模型读不到正文 —— 那是压
  缩的通用损失，记在 §5 风险里，不顺手改。
* **不改非 monitor 模式的语义**：踩坑 155 是修过的 bug，不能回退。
* 不新增 `todo_read` 一类的工具（工具 schema 是 prompt cache 的主干，见
  `monitor-token-cost-design.md` §2）。

## 4. 验收

* `make build` exit 0。
* `UYA_SELFTEST_GOAL_ONLY=1 ./build/uya-agent --selftest` exit 0。
  todo-resume 轮新增两对正/反对照腿：
  * E1 build 模式回合开始清空（既有语义）/ E2 monitor 模式回合开始保留；
  * C1 build 折日志折出空 / C2 monitor 折日志保留最后一次。
* **对照实验**：把 monitor 那两处判断去掉重编 → E2 / C2 当场红（否则是假绿）。
* `make lint-size` exit 0（新增行 ≤80 列、函数 ≤100 行、文件 ≤2000 行）。
* `make doc-audit` exit 0。

## 5. 风险

* 长时间 monitor 会话里清单会一直挂着，直到模型整表替换或提交空表。监工协
  议本来就是这个意思（收工时要收口清单），但行为变化要写进 DESIGN。
* goal 完成闸门的「in_progress」从此在 monitor 里**真的**会开火：遗留一条
  in_progress 会被提醒两次，第 3 次带 warning 放行（`goal.uya` 的既有口径）。
* 恢复一条**非** monitor 会话、而日志里又没有 `plan/mode` 记录时，fold 那
  一刻的模式是起点 flag 决定的（默认 monitor）。起点 flag 与按会话恢复都在
  `agent_hist_from_log` 之前落定（`agent_session_open` 的
  `agent_texts_ensure` + `agent_session_mode_pick`），已核对；万一顺序被改
  坏，表现是「恢复后清单多留一下，第一个回合开始才清」，可接受。
* monitor 里清单不再自愈 ⇒ 只要还留着 `in_progress`，每 3 个 step 边界就会
  补一条 `todo_remind_step` 的计数提醒（约 250 B，P131 的既有机制）。这是协
  议本意（做完就标），但成本口径要从「回合级」改按「会话级」看：
  `monitor-token-cost-design.md` §2 那句「轮次成本已含清单回显」仍然成立，
  只是回显条数按会话累计。
* 清单停在「全完成」时，常驻块会一直挂 `✓ 任务 N/N 100%`，读起来像还在干
  —— 收工前应由模型提交空表或换会话（监工协议第 8 条「收工前看一眼」）。
* 审计结论（W2，只读）：产品侧**没有第三条**中途清空的路（清空只剩
  `todo_turn_begin` 与换会话的 `todo_clear` 两处）；web 侧把 `"todos"` 写
  死为 `null`（`src/web/whost.uya`），本轮不影响它，它也不会显示这份清单。
  被本轮改动打红的既有自测只有 `src/selftest/st_read_window.uya` 的
  `prompt_round`（真工具入口写了 4 条夹具却不收），已补上收尾清理。

## 6. 进度

- [x] 设计（本文件）
- [x] W1：实现 + 回归（`todo_turn_begin` / 折叠侧同源 / 自测两对腿）
- [x] W3：`st_read_window` 的 `prompt_round` 补齐夹具清单清理（审计发现的
  唯一会被本轮改动打红的既有自测）
- [x] 验收 + 提交：`make build`、`GOAL_ONLY`（todo-resume 绿 + 红绿对照）、全量
  `--selftest`、`make lint-size` / `doc-audit` / `doc-cover` / `codegen-audit` /
  `ui-audit` 全绿