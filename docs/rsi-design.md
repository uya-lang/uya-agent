# RSI 自改进模式设计（递归自改进）

状态：设计定稿；文件归属见 §9，验收命令见 §10。

RSI（Recursive Self-Improvement，递归自改进）把 uya-agent 变成一个**有评估
闸门的自改进循环**：模型改本仓 → 跑闸门 → 通过则提交、失败则 stash 并记账
→ 带着上一轮失败信息进入下一轮，直到用完轮数预算。

**RSI 默认开启**（`cfg.rsi` 默认 `on`）；关掉用 `--no-rsi` 或
`UYA_AGENT_RSI=0`。RSI 开着且没显式给模式 flag 时，新会话仍从 **monitor**
模式起步：监工自己只写文档，空闲驱动器自动派共享工作区工人跑 RSI 轮；
显式 `--rsi` 仍以 build 模式起步（压过模式 flag）。

## 1. 背景与目标

1. **让 agent 改自己**：每轮只做一个小的、可验证的改进（lint、自测、
   文档、TODO 等），而不是一次大改。
2. **评估闸门**：改动是否值得保留由命令判定，不靠模型自说自话。
   只有闸门通过、且分数没有回退的候选才会被提交。
3. **不丢工作**：失败候选进 git stash，而不是 `reset --hard`；台账逐轮
   记录判定、原因与得分，可复盘。
4. **交互与 headless 都能跑**：交互形态（TUI / 滚动 REPL 的空闲驱动器）
   与 headless（`uya-agent --rsi ... "task"` / `make rsi` / 默认开启的
   一次性任务）共用同一套状态与轮次协议。

## 2. 非目标

* 不做跨进程锁：同一仓库同一时刻只应有一个 RSI 循环（见 §8）。
* 不实现闸门之外的评分来源；闸门命令本身被视为可信配置。
* 不推远端（无 `git push`），也不自动合并到主分支。
* 子代理不继承 RSI；RSI 只在 build 与 monitor 模式下驱动。
* 不做跨进程自动续跑：`/new`、`--resume` 不自动续跑上一段暂停状态，状态
  仍在盘上；默认开启时新的启动路径按默认武装。

## 3. 模式、CLI 与命令

### 3.1 CLI 与环境变量

| 入口 | 行为 |
|---|---|
| `--rsi` | 显式开启 RSI（默认已开），显式旗标强制 build 模式 |
| `--no-rsi` | 关闭 RSI（opt-out）；默认模式仍是 monitor |
| `--rsi-max N` | 最大轮数，默认 20，上限 500 |
| `--rsi-gate CMD` | 评估闸门，默认见下条 |
| `UYA_AGENT_RSI` | `0` = 关；其它非空值 = 开；CLI 优先 |

* `--rsi` 仍需模型凭据；带任务时跑 headless 循环；并盖过模式 flag。
  `--no-rsi` / `UYA_AGENT_RSI=0` 关掉后，默认起点仍是 monitor。
* `--rsi-max` 同口径 env 为 `UYA_AGENT_RSI_MAX`；`--rsi-gate` 同口径 env
  为 `UYA_AGENT_RSI_GATE`。默认闸门
  `make lint-size && make selftest-fast`，默认轮数 20（上限 500）。
* **默认开启**：未给任何开关时 `cfg.rsi = on`、`rsi_max = 20`、
  `rsi_gate` 取默认值。未显式指定模式时新会话默认 **monitor**（RSI
  开着也一样；monitor 档的空闲驱动器自动派共享工作区工人跑 RSI 轮）；
  显式 `--plan` / `--chat` / `--monitor` / `--build` 仍被遵守；显式
  `--rsi` 仍强制 build 并盖过模式 flag。
* `--print-config` 默认打印 `rsi = on  (source: default)`、
  `rsi_max = 20  (source: default)`、`rsi_gate = (default)`。
* `make rsi` 启动 headless RSI，**显式传 `--rsi`**（CLI 压过 recipe 导出
  的 `UYA_AGENT_RSI=0`），变量：`RSI_MAX`（默认 20）、`RSI_GATE`（可选，
  不给用默认闸门）、`RSI_TASK`（默认改进任务）。
* **测试隔离**：`make` 的测试 / 快照 recipe 导出 `UYA_AGENT_RSI=0`，让
  离线自测与快照保持确定；`make e2e-rsi` 用 `env -u UYA_AGENT_RSI` 验
  真实的默认开启行为。要手工验证默认行为，在 make 之外运行，或先
  `env -u UYA_AGENT_RSI`。
* `make rsi-selftest` 与 `make e2e-rsi` 是专项检查入口。

### 3.2 斜杠命令与键盘

* `/rsi` 或 `/rsi status`：显示当前状态。
* `/rsi on` / `/rsi resume` / `/rsi run`：武装（arm）；在 plan / chat 档顺手切到
  build 模式，在 monitor 档保持 monitor（由驱动器派工人跑轮）。
* `/rsi off` / `/rsi pause`：解除武装并暂停。
* 未知参数：打印用法。
* `/rsi` 行同时进入 `/help` 与 TUI 命令面板。
* **默认开启时的武装时机**：交互 TUI / 滚动会话在启动时自动武装；之后
  每个空闲（已武装且处于 build 或 monitor 模式、无脏候选）由驱动器推进
  一轮闸门回合；`/rsi status` 可看当下是 armed / paused 哪一态。
* RSI 回合中按 ESC：暂停（解除武装），下一次 `--rsi` 或 `/rsi on` 恢复。
* `/new` / `--resume`：不自动续跑旧的暂停状态，状态保留在盘上。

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

* 交互形态由 TUI / 滚动 REPL 的空闲驱动器推进：默认开启时**启动即自动
  武装**，之后在空闲、已武装、处于 build 或 monitor 模式且无脏候选时每个
  空闲推进一轮（plan / chat 让行）。新会话默认 monitor，所以默认路径
  由监工自动派共享工作区工人跑轮。
* **build 档**：轮次提示注入同一会话，内联跑一整轮（形状与以前相同）。
* **monitor 档**：空闲驱动器把轮次提示派给一个**共享工作区**的工人
  （`DELEG_KIND_RSI`，不建自己的 git worktree），工人跑的时候驱动器让行；
  工人退出后，驱动器在现有 `pending` / `rsi_dirty` 结算路径上对工作区里
  未提交的改动跑闸门并提交或 stash —— 与 build 档同一套规则。监工自己的
  历史里不压轮次提示。
* headless 形态由 `--rsi` 带任务、`make rsi`、或默认开启的一次性任务
  推进：先跑完初始任务，再在同一会话里进入 RSI 回合循环。两者都在空闲
  且无脏候选时启动下一轮。
* build 档每轮注入的是**同一条会话**的 `<rsi_round>` 用户消息，不 fork、
  不新开 agent；monitor 档则派共享工作区工人（见上）。
* 会话切换：`/new` 与 `--resume` 不自动续跑旧的暂停状态（状态仍在盘上）；
  回合被中断或出错时暂停/阻塞并解除武装；RSI 需要 build 或 monitor 模式，
  用户 tab 到 plan / chat 时驱动器让行。
* 会话里有 worker 在跑时，RSI 让行（不抢轮次）；worker 自己在跑 RSI 时
  同样让行。
* 子代理永不继承 RSI；不 push。

## 8. 安全、风险与已知限制

安全与设计约束：

* worktree 模式开启时，候选改动隔离在会话自己的 worktree 里；状态目录
  以主 worktree 根定位。
* 只有闸门通过的候选才会被驱动器提交；失败的候选进 stash（不是硬
  reset），不丢工作。
* 闸门只在模型结束回合后运行；模型不直接跑 git 结算。
* RSI 要求 build 或 monitor 模式；切到 plan / chat 时驱动器让行。
* 子代理不继承 RSI；不 push；worker 在跑时让行。
* 测试隔离：`make` 的测试 / 快照 recipe 固定导出 `UYA_AGENT_RSI=0`，
  默认开启的 RSI 不会在离线自测与快照里产生副作用。

风险与 MVP 已知限制：

* **默认开启 + monitor 自动派工**：新会话默认 monitor，空闲时驱动器自动派
  共享工作区工人改仓并跑闸门（工人本来就可写）。不想让它自动改进就用
  `--no-rsi` / `UYA_AGENT_RSI=0`，或在会话里 `/rsi off` / `/rsi pause`。
* **单循环假设**：同一仓库同一时刻只允许一个活动 RSI 循环，没有跨进程锁。
* **闸门可信**：闸门命令由使用者配置，其判定结果被直接采信。
* **分数可选**：仅当闸门输出 `RSI_SCORE=` 时才做分数回退比较；否则只有
  退出码通过/失败。
* **凭据依赖**：`make rsi` 与默认开启的 headless RSI 都需要已配置的
  模型 API 凭据；没配凭据时循环跑不起来。
* **历史增长**：轮次消息注入同一会话，历史会增长，依赖既有压缩机制。
* **stash 堆积**：失败轮次会留下 `rsi-failed-round-N` 的 stash，需要时由
  人清理。

## 9. 文件地图

| 文件 | 职责 |
|---|---|
| `src/agent/rsi.uya` | 新增：RSI 状态、台账、轮次协议、闸门与 git 结算、驱动器（monitor 档派共享工作区工人） |
| `src/selftest/st_rsi.uya` | 新增：RSI 自测（`make rsi-selftest`，见 §10） |
| 接线文件 | CLI / 配置与 env、`--print-config`、斜杠命令与 `/help`、空闲驱动器、Makefile 目标 |

## 10. 验收命令

```bash
make build
make lint-size
make rsi-selftest   # 或 UYA_SELFTEST_RSI_ONLY=1 ./build/uya-agent --selftest
make e2e-rsi        # 内部用 env -u UYA_AGENT_RSI 验真实默认开启
make selftest-fast
```
