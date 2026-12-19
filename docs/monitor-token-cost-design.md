# 监工模式的固定提示词开销：实测与瘦身

状态：设计定稿，实施见本文件 §6 的验收判据。
上游背景见 [docs/monitor-design.md](monitor-design.md)（§4.4 提示词、
§6.3 报告上限、§12 不变量）。

## 1. 问题

「监工模式是不是更贵？」先要知道**贵在哪一块**。监工的增量开销只有两处
写进请求，其它都是行为（派 worker、读设计、收报告）：

1. **system prompt 的模式段** `SEC_MONITOR`（`src/agent/prompt.uya`）：
   每一轮请求都在 system 前缀里，命中 prompt cache 后仍按缓存价计费；
2. **运行时上下文快照的 monitor 段**（`prompt_runtime_context`）：
   每次快照变化（开会话、切模式、切工作区）推一次。

第二轮起，真正把会话烧长的是**轮次**：设计 / todo 的重读、
`todo_write` 的清单回显、每条 worker 报告的尾部（`BGN_TAIL_MONITOR`）。
所以本文件只优化第 1、2 项的**固定前缀**，并加一道预算闸门防止回涨；
不去动轮次与 worker 报告的口径（那些是监工协议本身）。

## 2. 实测（改之前）

用 `wc`-等价的字节数（UTF-8）量的，全部来自源码里的字面量：

| 项 | 字节 | 说明 |
|---|---|---|
| `SEC_MONITOR` | **1978** | 每轮 system 前缀，monitor 独有 |
| monitor 运行时上下文段 | **615** | 快照里那句 `Monitor mode is active: …` |
| monitor 增量合计 | **2593** | ≈ 650 token（按 4 B/token 粗估） |
| 其余 `SEC_*` 合计 | 4839 | 跨模式恒定（含 `SEC_PARALLEL` 601 / `SEC_FINISH` 1212 / `SEC_GOAL` 1094） |
| 工具 schema 合计 | 22884 | 跨模式恒定，prompt cache 的主干，**本期不动** |
| `BGN_TAIL_MONITOR` | 1024 | 每条完成通知的输出尾部，已从 2 KB 收过一档 |

结论：监工**确实更贵，但只贵约 2.6 KB 的固定前缀**（≈650 token，且大头可缓存）；
它不是长会话变贵的根因。真正随轮次增长的是清单回显与 worker 报告的
尾部 —— 那是协议本身，不在本次优化范围（见 §7）。

改之后（实测，`st_prompt_budget` 每轮把这三个数打印出来）：
瘦身轮把 `SEC_MONITOR` 压到 **1297** B（改前 1978）、monitor 运行时段
**238** B（改前 615）、合计 **1535** B。派工验收轮换成旧口径
（`SEC_MONITOR` 1286 B、合计 1524 B，保持当时记录）；现行固定验收
工人轮 + worker id 口径（见
[monitor-fixed-worker-design.md](monitor-fixed-worker-design.md)）实测
`SEC_MONITOR` = **1300 B**、monitor 运行时段 = **238 B**、两者合计 =
**1538 B**；monitor 态 system 全量 **5773 B**（对照 chat 5066 /
build 4471 / plan 4515）。§4 的三条预算（≤1300 / ≤300 / ≤1600）
全部满足，**预算常量一个都没改**。上面「结论」那段说的 2.6 KB 是
**改之前**的量。

## 3. 浪费在哪：两处说法重复

`SEC_MONITOR`（system）与 monitor 运行时段（快照）说的是**同一套规则**，
现在两边各写一遍：

* 并行派发 / 最多 20 个 worker；
* 代码改动派 worker、`write`/`edit` 只放行文档、不许用 bash 绕；
* 只分派 + 解阻塞（验收 / 合并交给**固定的一位验收工人**，串行合并）、
  没有证据不报完成。

**system 才是规则的家**（它每轮都在）；快照的职责只有一个：告诉模型
「现在是什么模式、工作区在哪、有哪些 worker profile」。
所以快照里那段压到「模式陈述 + 三条必须被看到的钉子」，
其余一律回 system 段 —— 单一真相，也顺手省下约 380 B。

## 4. 优化目标（硬指标）

| 项 | 改前 | 目标 | 降幅 |
|---|---|---|---|
| `SEC_MONITOR` | 1978 B | **≤ 1300 B** | ≥ 34% |
| monitor 运行时段 | 615 B | **≤ 300 B** | ≥ 51% |
| 两者合计 | 2593 B | **≤ 1600 B** | ≥ 38% |

闸门（`st_prompt_budget` 的 `PBM_*_BUDGET`）与目标同值，只给第一条留
100 B 措辞余量：`SEC_MONITOR` 闸门 ≤ 1400 B、合计闸门 ≤ 1600 B。
**超了先压文字**，改闸门数等于把这条防线拆掉。

`SEC_MONITOR` 的六条硬口径一条都不许丢（见 monitor-design §4.4 与
`SEC_MONITOR` 上方注释）：① 先设计 + todo 再派发；② 任务自包含 + 报告尾注
+ 不轮询；③ worker 输出不可信 —— 由**固定验收工人**在生产者树里复跑
验收命令、验过才 `worker-finish`（同一 sid 经 `send_message` 续派、串行
合并；监工自己不验收 / 不合并 / 不提交；BLOCKED / PARTIAL / 验收失败
则解阻塞或补派修复工人，修完重试给同一个固定验收工人）；④ 没有证据
不报完成；⑤ 标题归监工；⑥ 不写代码、只写文档与清单。
压的是**重复表述**（与本文件 §3 同一件事），不是规则。

## 5. 不得破坏的钉子（既有自测逐字断言）

改了这些串，对应自测会红 —— 它们是契约，不是巧合：

* system：`You are in monitor mode`（`tuis_title_ask` P145）、
  `You do not write code in monitor mode`（`st_responses` P139）、
  `in parallel whenever possible` + `up to 20 concurrent workers`
  （`st_bg_notify` 20 槽轮）、`Cross-project`（跨项目规则）、
  `[sub-42]` / `exact worker id` / `started notice`（todo 工人标识，
  `PBM_PIN_TODOTAG*`）、
  `dispatch tasks and unblock workers`（`PBM_PIN_DISPATCH`）、
  `fixed acceptance worker`（`PBM_PIN_FIXED`，固定验收工人轮新增）；
* system 负例：`fresh acceptance worker` 与旧占位 `[sub-NNN]` 都必须
  **不在** monitor system（`PBM_PIN_FRESH` / `PBM_PIN_TODOTAG_OLD`，
  want=false）；
* 运行时快照：`Monitor mode is active`（`tuis_title_ask` P145）、
  `Code edits must go to a worker`（`st_responses` P139）、
  `up to 20 concurrent workers`（`st_bg_notify`）、
  worker profile 行 `… fast=prov/fast-model …`（`st_responses`）；
* tools：含 `fixed acceptance worker`、不含 `fresh acceptance worker`
  （`pbm_tools_round` 的固定 / 负例钉子）。

「20 个 worker」在两个通道各留一份是有意的：快照会被单独重推，
模型可能在只看到快照的那一轮里派发。别为了省字节把它删成一处。

## 6. 验收

1. 新增自测轮 `st_prompt_budget.uya`（`UYA_SELFTEST_PROMBUDGET_ONLY=1`）：
   打印 chat / build / plan / monitor 四态的 system 字节数与 monitor
   运行时段字节数，并断言 §4 的三条预算与 §5 的钉子全部在场。
   预算写成 `const` 常量，抬头指回本文件 —— 涨了就在这里改数，不许静默。
   固定验收工人轮 + worker id 轮之后是**十五颗钉子 / 五颗负例**：
   正例 = monitor system 十颗（监工段 / 禁写代码 / 并行派发 / 20 槽 /
   派发+解阻塞 / `fixed acceptance worker` / 跨项目 / `[sub-42]` /
   `exact worker id` / `started notice`）+ build 态 `cut -c` 一颗 + 快照
   三颗（`Monitor mode is active` / `Code edits must go to a worker` /
   20 槽）+ tools 的 `fixed acceptance worker` 一颗；负例 = build 态两处
   反钉（system / 快照都不许出现监工那句）+ system 与 tools 都不许出现
   `fresh acceptance worker` + system 不许残留 `[sub-NNN]`。
2. `make build` 通过（编译器 + 链接）。
3. 相关轮全绿：`RSN`（`st_responses`）、`TUI`（`tuis_title_ask` / `tuis_core`）、
   `NOTIFY`（`st_bg_notify`）、`SESS`（`st_mode_resume`），最后 `make selftest`。
4. `make lint-size` 绿（新文件 / 新增行受 AGENTS.md 三条硬指标约束）。

## 7. 不做的事（以及为什么不）

* **不动工具 schema**：22884 B 是跨模式共用的主干，改它要重估缓存前缀，
  收益与风险都不属于「监工模式」这一件事（另开一期；第二期见
  [tool-schema-cost-design.md](tool-schema-cost-design.md)）。
* **不动 `BGN_TAIL_MONITOR`**：1 KB 是「够判断结果对不对、又不挤占台账」
  的折中（见 `src/agent/ag_bg_notes.uya` 顶部注释）；再收会把
  「失败原因看不出来」变成新问题。
* **不承诺上下文一定变小**：见 monitor-design §12.1 —— 监工省的是执行细节，
  长目标本身仍然占上下文；本文件只承诺**固定前缀**的字节数。
* **不删规则**：压缩只针对重复表述；六条口径逐条保留，钉子在 §5。