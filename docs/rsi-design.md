# RSI 自改进模式设计（递归自改进）

状态：设计定稿；文件归属见 §9，验收命令见 §10。

RSI（Recursive Self-Improvement，递归自改进）把 uya-agent 变成一个**有评估
闸门的自改进循环**：模型改本仓 → 跑闸门 → 通过则提交、失败则 stash 并记账
→ 带着上一轮失败信息进入下一轮，直到用完轮数预算。

## 1. 背景与目标

1. **让 agent 改自己**：每轮只做一个小的、可验证的改进（lint、自测、
   文档、TODO 等），而不是一次大改。
2. **评估闸门**：改动是否值得保留由命令判定，不靠模型自说自话。
   只有闸门通过、且分数没有回退的候选才会被提交。
3. **不丢工作**：失败候选进 git stash，而不是 `reset --hard`；台账逐轮
   记录判定、原因与得分，可复盘。
4. **交互与 headless 都能跑**：交互形态（TUI / 滚动 REPL 的空闲驱动器）
   与 headless（`uya-agent --rsi ... "task"` / `make rsi`）共用同一套状态
   与轮次协议。

## 2. 非目标

* 不做跨进程锁：同一仓库同一时刻只应有一个 RSI 循环（见 §8）。
* 不实现闸门之外的评分来源；闸门命令本身被视为可信配置。
* 不推远端（无 `git push`），也不自动合并到主分支。
* 子代理不继承 RSI；RSI 只在 build 模式下驱动。
* 不做跨进程自动续跑：`/new`、`--resume` 之后状态仍在盘上，但不自动武装。

## 3. 模式、CLI 与命令

### 3.1 CLI 与环境变量

| 入口 | 行为 |
|---|---|
| `--rsi` | 开 RSI，起点为 build（可写）模式并盖过默认 monitor；仍需模型凭据；带任务时跑 headless 循环 |
| `--rsi-max N` | 最大轮数，默认 20，上限 500 |
| `--rsi-gate CMD` | 评估闸门，默认 `make lint-size && make selftest-fast` |
| `UYA_AGENT_RSI` | 值非空且不是 `0` 时启用 RSI |

* `--rsi-max` 同口径 env 为 `UYA_AGENT_RSI_MAX`；`--rsi-gate` 同口径 env
  为 `UYA_AGENT_RSI_GATE`。
* `--print-config` 打印 `rsi = on|off  (source: ...)`、
  `rsi_max = N  (source: ...)`、`rsi_gate = <值或 (default)>`。
* `make rsi` 启动 headless RSI，变量：`RSI_MAX`（默认 20）、`RSI_GATE`
  （可选，不给用默认闸门）、`RSI_TASK`（默认改进任务）。
* `make rsi-selftest` 与 `make e2e-rsi` 是专项检查入口。

### 3.2 斜杠命令与键盘

* `/rsi` 或 `/rsi status`：显示当前状态。
* `/rsi on` / `/rsi resume` / `/rsi run`：武装（arm）并切到 build 模式。
* `/rsi off` / `/rsi pause`：解除武装并暂停。
* 未知参数：打印用法。
* `/rsi` 行同时进入 `/help` 与 TUI 命令面板。
* RSI 回合中按 ESC：暂停（解除武装），同 goal 自动续跑；下一次 `--rsi`
  或 `/rsi on` 恢复。
* `/new` / `--resume`：不自动恢复运行，状态保留在盘上。

## 4. 状态文件与目录布局

状态根按主 worktree 根解析：链式 worktree 时落在主仓根部，否则落在当前
workspace；目录为 `<root>/.uya-agent/rsi/`：

* `state.json`：`active`、`armed`、`pending`、`phase`
  （`active` / `paused` / `complete` / `blocked`）、`round`、`maxRounds`、
  `kept`、`rejected`、`bestScore`、`lastVerdict`、`lastNote`、`gate`、
  `hypothesis`。
* `ledger.jsonl`：只追加；每个已被评估的轮次一行 JSON：`round`、
  `verdict`（`kept` / `rejected`）、`reason`（`pass` / `gate-fail` /
  `score-regressed` / `no-change` / `commit-fail` / `stash-fail`）、
  `score`、`commit`、`hypothesis`、`gate`。
* `backlog.md`：自改进待办；初始种子含 lint / selftest / TODO /
  self-test / README 项；模型每轮更新它，并追加自评发现。
* `hypothesis.txt`：模型在编辑前写一行假设；驱动器读它生成 commit
  message 与台账里的 `hypothesis`。
* `last_failure.txt`：失败闸门输出的尾部；被注入下一轮提示词。

## 5. 单轮流程

```text
空闲（无脏候选）
  → 清空 hypothesis，round++，向同一会话注入 <rsi_round> 用户消息
  → 模型做一处小的可验证改进，结束回合
  → 下一空闲：驱动器在工作区同步跑闸门命令
      通过 → git add -A + commit → 记账 kept
      失败 → 存失败尾 → git stash push -u → 记账 rejected
  → 回到空闲（干净树）或 round >= maxRounds 收尾 complete
```

`<rsi_round>` 携带：轮次 N/M、闸门命令、`backlog.md` 与
`hypothesis.txt` 路径、当前状态、上一轮失败内容，以及规则。模型必须：

* 遵守 AGENTS.md / CODING.md（文件/函数/行宽三条硬指标）；
* 不执行 `git commit` / `git stash` / `git reset` / `git merge` /
  `git push`（git 结算只由驱动器做）；
* 不编辑 `state.json` / `ledger.jsonl` 等驱动器状态文件；
* 不削弱测试或 lint 检查来让闸门变绿。

## 6. 闸门、评分与 git 结算规则

* 闸门只在模型结束回合之后跑；驱动器在工作区**同步**执行闸门命令。
* 闸门 stdout 可打印 `RSI_SCORE=<整数>`；分数越高越好。只有闸门确实
  打印了分数时才做分差比较：闸门通过但分数低于 `bestScore` ⇒ 拒绝，
  `reason=score-regressed`。
* **通过**：`git add -A`，提交信息 `rsi: round N - <hypothesis>`（驱动器
  身份缺失时回退 `uya-agent <uya-agent@localhost>`）；台账记 `kept`，
  更新 `kept` 与 `bestScore`。
* **失败**：把失败输出尾部写入 `last_failure.txt`；用
  `git stash push -u -m "rsi-failed-round-N"` 收走候选；台账记
  `rejected`。下一轮从干净树开始并看见失败原因。
* **无改动**：回合结束时工作区是干净的，记 `no-change`（`rejected`），
  不提交、不 stash。
* 提交失败记 `commit-fail`，stash 失败记 `stash-fail`；均按 rejected
  记账。
* `round >= maxRounds` 时 `phase=complete`，驱动器停止。

## 7. 驱动器 / 空闲 / 会话语义

* 交互形态由 TUI / 滚动 REPL 的空闲驱动器推进；headless 形态由
  `--rsi` 带任务或 `make rsi` 的循环推进。两者都在空闲且无脏候选时
  启动下一轮。
* 每轮注入的是**同一条会话**的 `<rsi_round>` 用户消息，不 fork、不新开
  agent。
* 会话切换：`/new` 与 `--resume` 不自动续跑（状态仍在盘上）；回合被
  中断或出错时暂停/阻塞并解除武装；RSI 需要 build 模式，用户 tab 到
  monitor / plan / chat 时驱动器让行。
* 会话里有 worker 在跑时，RSI 让行（不抢轮次）。
* 子代理永不继承 RSI。

## 8. 安全、风险与已知限制

安全与设计约束：

* worktree 模式开启时，候选改动隔离在会话自己的 worktree 里；状态目录
  以主 worktree 根定位。
* 只有闸门通过的候选才会被驱动器提交；失败的候选进 stash（不是硬
  reset），不丢工作。
* 闸门只在模型结束回合后运行；模型不直接跑 git 结算。
* RSI 要求 build 模式；切到其他模式时驱动器让行。
* 子代理不继承 RSI；不 push。

风险与 MVP 已知限制：

* **单循环假设**：同一仓库同一时刻只允许一个活动 RSI 循环，没有跨进程锁。
* **闸门可信**：闸门命令由使用者配置，其判定结果被直接采信。
* **分数可选**：仅当闸门输出 `RSI_SCORE=` 时才做分数回退比较；否则只有
  退出码通过/失败。
* **凭据依赖**：`make rsi` 仍需要已配置的模型 API 凭据。
* **历史增长**：轮次消息注入同一会话，历史会增长，依赖既有压缩机制。
* **stash 堆积**：失败轮次会留下 `rsi-failed-round-N` 的 stash，需要时由
  人清理。

## 9. 文件地图

| 文件 | 职责 |
|---|---|
| `src/agent/rsi.uya` | 新增：RSI 状态、台账、轮次协议、闸门与 git 结算、驱动器 |
| `src/selftest/st_rsi.uya` | 新增：RSI 自测（`make rsi-selftest`，见 §10） |
| 接线文件 | CLI / 配置与 env、`--print-config`、斜杠命令与 `/help`、空闲驱动器、Makefile 目标 |

## 10. 验收命令

```bash
make build
make lint-size
make rsi-selftest   # 或 UYA_SELFTEST_RSI_ONLY=1 ./build/uya-agent --selftest
make e2e-rsi
make selftest-fast
```
