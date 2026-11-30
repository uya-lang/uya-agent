# monitor 会话不进 /sessions 列表（诊断与修法）

用户拍板：**选 A —— 只修自动起标题**（monitor 下标题仍归监工，但「还没有标题」时
自动起标题照跑一次作兜底）。B（/sessions 列无标题会话）不做。

## 现象

新建会话默认 monitor 模式；`/sessions`（浮层、`--list-sessions`、滚动模式
`/sessions`）只列**有标题**的索引行。monitor 模式里自动起标题被关掉
（「标题归监工」，只靠 `set_title` 显式写）。监工没写标题的会话就永远不出现在
列表里，没法从列表恢复。

实测（本机 `~/.uya-agent/index.jsonl`，最近 5000 行）：

- 顶层会话（`delegationDepth=0`）44 条：有标题 12、无标题 32；
- 21:00 之后活跃的顶层会话 37 条，无标题 25 条；其中 `turns≥1` 的 4 条
  （真在用，不是启动残留）；
- fixture home 复现：`--list-sessions` 与 `--list-sessions-all` 都把无标题行
  整条跳过（有标题的两条照常打印）；
- 本会话 `session-b9d05246…` 无标题 ⇒ 在 `/sessions` 里不可见（已用
  `set_title` 补上）。

## 根因

两处既有设计叠加，被「默认 monitor」（7dad3c0）放到默认路径上：

1. `agent_title_auto_on`（`src/agent/ag_title_prompt.uya`）在 `MODE_MONITOR`
   下直接返回 false —— 自动起标题不发；
2. `sess_rows_render`（`src/agent/ag_tui_sessions.uya`）只画有标题的行
   （`sess_cell_has_title` / `SESS_TITLE_KEY`）—— 无标题整条不画。

缺标题的会话不是丢了，数据层（`sessidx_list_rows`）照旧交出记录，
`--resume <id>` 也仍能直达；只是**列表层看不见**。

**可复现的回归**：`make e2e-title-auto` 在 HEAD 上就红 ——
`FAIL: 日志里没有 kind=provider 的 session/title`（该 e2e 不带模式开关，默认
monitor ⇒ 老闸门一律不发标题）。

## 修法（已实施）

`agent_title_auto_on` 的 monitor 闸门从「一律不跑」改成「**已经有标题就不跑**」：

- monitor + 无标题 ⇒ 与其它模式同一条自动起标题路径（首回合第一个 step 边界，
  或空闲兜底），拿到 provider 标题后写索引 ⇒ `/sessions` 里可见；
- monitor + 已有标题（监工 `set_title`、人手 `/title`、恢复回来的标题）⇒ 不跑，
  一个字节都不改；`/title clear` 清空后自动起标题重新生效（与 `set_title` 空串
  的既有语义一致）；
- `g_title_pinned` / `g_title_auto_done` / revision / 交互 / 子代理几道闩一个不动。

落地改动：

| 文件 | 改动 |
|---|---|
| `src/agent/ag_title_prompt.uya` | 闸门改 `g_plan.mode == MODE_MONITOR && g_sess.title.len > 0`；函数注释写明 `/sessions` 只列有标题的会话这条因由 |
| `src/agent/prompt.uya` | `SEC_MONITOR` 末句与注释 ⑤ 改成新口径（监工拥有标题；无标题时运行时自动起一次） |
| `src/selftest/st_title.uya` | `title_cmd_round` 加 C8 三条腿：monitor 无标题 ⇒ 起、有标题 ⇒ 不起、`/title clear` 后 ⇒ 重新起；结束恢复模式与标题状态 |
| `DESIGN.md` | §11.7「monitor 模式下自动标题一律不发」整段改写 + 新边界 |
| `README.md` / `README.en.md` | 终端标题段补 monitor 兜底一句 |
| `docs/monitor-design.md` | §2 决策摘要「标题」行、§11.1 归属 |
| `docs/monitor-todo.md` | 对应勾选项按新口径改写 |
| `CODING.md` | §1.3 的 >2000 行清单补第三项（`ag_title_prompt.uya`，存量欠账） |

## 验收记录（本机实测）

| 命令 | 结果 |
|---|---|
| `make e2e-title-auto`（HEAD 基线，修前） | **FAIL**：`FAIL: 日志里没有 kind=provider 的 session/title` |
| `make e2e-title-auto`（修后，清洁重编后复跑） | PASS：`e2e-title-auto: 通过（回合里首发+落 provider；中断的回合也有标题；--no-title-auto 两样都没有；三来源与 CLI 优先）` |
| `make e2e-title` | PASS：`e2e-title: 通过（默认开；--no-title / UYA_AGENT_TITLE 同口径；CLI 优先）` |
| `make e2e-title-cmd` | PASS：`e2e-title-cmd: 通过（用法/改名回执/status 行/clear/空标题报错/命令表/索引与日志落盘）` |
| `rm -rf build && make build` + `make check` | PASS（静态链接 + link-audit 通过；rc=0） |
| `UYA_SELFTEST_TITLE_ONLY=1 ./build/uya-agent --selftest` | PASS：`SELFTEST TITLE PASS`（title-format / title-cmd，含新增 C8） |
| `make lint-size` | PASS：本次改动的 3 个 .uya 文件满足三条硬指标 |
| `make doc-audit` | PASS：无冲突标记 |
| `make doc-cover` | **存量红**：`src/term/watch.uya`、`src/selftest/st_goal_worktree.uya` 两处函数缺前置注释（本轮未触碰，按验收纪律不追） |

## 风险与边界

- 自动起标题是同步侧路请求：monitor 首回合 step 边界多一次往返（~1 s），
  标题不一定贴目标 —— 监工随时 `set_title` 覆盖（钉住后不再自动改）。
- **已有的无标题老会话**仍不出现在列表里，直到它再跑一个回合（自动起标题兜底）
  或被 `/title <名字>` 命名；`--resume <id>` 一直可用。按用户选择 A 接受这条。
- 自动起标题只在「首条人类消息之后」发：空会话（turns=0）不进列表与修法无关。
- `src/agent/ag_title_prompt.uya` 2095 行（改前 2089 已 >2000，存量欠账，已补进
  CODING.md §1.3 清单，留给后续拆分轮）。
