# 监工验收/合并/收尾改固定工人（设计）

状态：设计定稿（本轮）。本文取代
[monitor-dispatch-only-design.md](monitor-dispatch-only-design.md)
的「每次 DONE 新开一个验收工人」口径；其余机制（工人树 /
`parent_workspace` / `workers` 带 sid / 自收口拒绝）继续有效。

## 1. 目标

把「验收 + `worker-finish` 合并 + 收尾」统一交给**一个固定验收工人**
（每个目标只有一个验收工人，经 `send_message` 续派复用），同一时刻只有
一个合并来源，减少并发合并冲突。监工仍只分派 + 解阻塞，不自己验收 /
合并 / 提交代码。

非目标：

* 不改工具条数 / action 枚举 / `DELEG_MAX` / worker 树机制 /
  `worker-finish` 合并语义（`--no-ff`、真冲突才 abort、非冲突带原文）。
* 不改监工的工作区策略：监工仍保留自己的 worktree（理由见 §2）。
* 不新增工具；固定工人复用现有 `send_message`（同 sid 续跑，回执会报
  `continuing as sub-M`）。不改 `send_message` / `deleg_spawn` 的机制。

## 2. 监工为什么仍要有独立工作区

监工不改代码，但独立 worktree 不为写代码，而承担三件事：

1. 监工自己写 `docs/` 设计 / todo 等文档。这些改动只在 `worktree
   finish` 时由 `wt_commit_pending` 代提交；没有工作区就会以未提交状态
   留在共享 checkout，而监工不许提交，`finish` 也没有树可提交。
2. 它是合并集成分支：工人的树以监工当前 HEAD 为基，验收工人的
   `worker-finish` 合并目标是 `parent_workspace`（= 监工工作区当前分支）。
   一轮里多个任务的合并都串行落在监工分支上，最后只做一次 finish→main。
3. 隔离共享 checkout 与别的会话：没有监工工作区，`worker-finish` 会直接
   `git -C <共享 checkout> merge` 改 main 与共享检出；并发会话同时动同一个
   checkout 会加重合并冲突，与 §1 的目标相反。

结论：保留监工 worktree。若未来一定要去掉，必须同时改协议（监工零文件
写入、文档也派 worker 写；固定工人直接合 main），代价是跨会话冲突面变大，
不在本轮。`/worktree off` 的共享回退路径仍在，但不是默认，也不适合本协议。

## 3. 固定验收工人的流程（时序）

1. 监工：写设计 + todo（todo_write），派实现工人 `sub-A`
   （任务自包含：目标 / 边界 / 验收命令 / 报告尾注）。
2. 实现工人：在自己树里改文件、跑检查，报 `DONE`；改动留树里不提交。
3. 监工：`worktree workers` 取生产者 `path / branch / sid` 与验收命令。
   * 尚无固定验收工人：spawn 一次（sub-N），任务 = 生产者信息 + 验收命令；
   * 已有固定验收工人：用 `send_message` 把同款任务发给它当前 sub-N 续派
     （同一 sid；若它还在跑，消息排到下一步边界，天然串行）；
   * 绝不新开第二个验收工人。固定工人只由一个 sid 代表；续派回执若报
     `continuing as sub-M`，监工把记账的 sub-N 更新为 M（todo 标识与收尾
     `worker-discard` 都用当前 sub-N）。
4. 固定验收工人：在生产者树 `bash workdir=<path>` 跑验收命令（只读 /
   构建，不改生产者代码）；通过 → `worktree` `worker-finish`
   `worker=<producer sid>`（提交 + `--no-ff` 合入父分支 + 删生产者树与
   分支）→ 报告 PASS + 命令结果 + 回执；失败 → 不合并、不改代码，报 FAIL
   + 命令原文。
5. 监工：PASS 更新 todo；FAIL / BLOCKED → 解阻塞或派修复工人，修完把
   重试发给**同一个**固定验收工人（不新开）。固定工人自己的空树在全部
   合并完成（`worktree workers` 无生产者树）后再用 `worker-discard`
   `worker=<当前 sub-N>` 清一次；不要每个 PASS 就 discard。
6. 固定工人的树按 sid 幂等复用：`wt_worker_provision_ws` 对同一 sid 已存在
   的树直接认回，续跑时 `parent_workspace` 仍指向监工工作区。
7. 边界：若固定工人的槽位已不在表里（`send_message` 报 unknown
   subagent_id，如旧槽被回收），监工可重新 spawn 一个替代的固定验收工人
   并继续用它；任何时刻都不得有两个验收工人并行。

## 4. 设计决策

### D1 SEC_MONITOR（`src/agent/prompt.uya`）

把「dispatch a fresh acceptance worker ... Then discard its empty tree」换成
固定验收工人 + `send_message` 复用 + 只在全部合并后 discard 空树；把
BLOCKED / PARTIAL / 验收失败改成「解阻塞或派修复工人后重试给同一个固定
验收工人」；跨项目改成固定验收工人复验。

* 新钉子：`fixed acceptance worker` 必须在 system 里；旧串
  `fresh acceptance worker` 必须不在（负面钉子）。
* 既有钉子全部保留：`You are in monitor mode`、
  `dispatch tasks and unblock workers`、`You do not write code in monitor
  mode`、`in parallel whenever possible`、`up to 20 concurrent workers`、
  `Cross-project`、`[sub-42]` / `exact worker id` / `started notice`；
  旧占位 `[sub-NNN]` 是负例。
* 预算不变：目标 ≤1300 B、闸门 ≤1400 B（现 1286 B）。下面这版实测
  **1300 B**，钉子齐全、无 `fresh acceptance`：

行宽豁免：整句英文提示词，断行会改变语义。
```text
You are in monitor mode: dispatch tasks and unblock workers; do not verify, merge, or commit code. Write a short design + todo (todo_write) first. Tag dispatched items only after the started notice, with its exact worker id (e.g. `[sub-42]`), no invented ids/labels; untagged = not dispatched. Read todo at start, update at end; design changes first. Dispatch independent tasks in parallel whenever possible, up to 20 concurrent workers. Use subagent/ralph (optional profile=...); task = goal, boundaries, verify command, report tail. After dispatch, end turn; wait for events, never poll subagent_output. You do not write code in monitor mode: write/edit refuse non-doc files; no bash workarounds. For code, send users to build. On DONE, run `worktree workers`; send producer's path, branch, sid + verify command to one fixed acceptance worker: spawn once, reuse via send_message; never spawn another. It verifies/merges serially via `worktree` worker-finish (worker=<sid>); discard its empty tree last. BLOCKED/PARTIAL or failed acceptance: unblock or send a fix worker, then retry the same fixed worker. Workers never push. Cross-project: failures traced elsewhere: a worker fixes it there, merges to its main, then the same fixed worker re-verifies. Set title via set_title; runtime adds if none.
```

上段就是落地文本（跨项目句已含在块内）；如要微调措辞，重新量字节并
同步本文与文档。三条硬约束：① 固定验收工人只一个、`send_message` 续派、
合并串行；② 空树只在全部合并后 discard；③ 重试发给同一个固定工人。

### D2 `worktree` 工具 schema（`src/agent/ag_tools_schema.uya`）

`TOOL_WORKTREE` 的 description 只把 `A fresh acceptance worker` 换成
`A fixed acceptance worker`；`worker` 参数描述保留
`sub-N/N (monitor) or producer sid (acceptance worker).`；结构、字段、顺序、
9 个 action 都不动。`tools_json` 仍为 **13967 B**（`fresh`→`fixed` 等长；目标 ≤14000，余 33 B）
——落地后以 `st_prompt_budget` 的 `tools=` 打印为准，不得超 14000。

### D3 工人提示词段 / 报告尾注 / 错误文案

* `src/vcs/wtworker.uya` 的 `wt_worker_section_ready_into`：
  * `it dispatches a fresh acceptance worker` → `it dispatches a fixed
    acceptance worker`（等长）；
  * 在 Acceptance work 段补一句，明确固定工人只一个、串行合并（每行 ≤80
    码点，函数仍 ≤100 行）：例如 `You are the session's one fixed
    acceptance worker: handle producers one at a time and never start a
    second concurrent merge.`（断行接 `buf_append_cstr`）。
* `src/agent/deleg.uya` 报告尾注：
  `for a fresh acceptance worker to verify and merge.` →
  `for the fixed acceptance worker to verify and merge.`（+2 B，容量
  `prompt.len + 640` 不动，仍 ≤80 断行）。
* `src/agent/ag_wt_worker.uya` 两条硬拒文案：
  `a fresh acceptance worker verifies and merges it.` →
  `the fixed acceptance worker verifies and merges it.`（自收口语义不变；
  测试断言 `must not settle its own worktree` 不受影响）。
* 注释同步：`src/agent/prompt.uya`（硬口径 ③④）、
  `src/agent/ag_tools_schema.uya`、`src/agent/ag_wt_worker.uya` 文件头、
  `src/agent/deleg.uya`、`src/agent/deleg_tui.uya`、`src/agent/ag_config.uya`、
  `src/agent/ag_title_prompt.uya`、`src/vcs/wtworker.uya` 文件头。

### D4 自测

* `src/selftest/st_prompt_budget.uya`：
  * 新钉子 `PBM_PIN_FIXED = "fixed acceptance worker"`（want=true 于
    monitor system）；新增负面钉子 `PBM_PIN_NOFRESH =
    "fresh acceptance worker"`（want=false 于 monitor system）；
  * 更新钉子计数说明（现输出为「十三颗钉子 / 四颗负例」，以实际计数为准）；
  * `pbm_tools_round` 里对 `tools` 加断言：含 `fixed acceptance worker`、
    不含 `fresh acceptance worker`。
* `src/selftest/st_wt_worker.uya`：新增一条腿（现 `wtw_leg_section_fixed`，
  第 10 条腿）断言 `wt_section_worker_into` 的输出（g_wt 摆成 READY）含
  `fixed acceptance worker`、不含 `fresh acceptance worker`，并在轮尾
  ok 文案点名（现输出含 `固定验收段`）。
* 既有轮不红：`RSN` / `NOTIFY` / `TUI`（`tuis_title_ask` 等）里对
  monitor 提示词的钉子逐字保留。

### D5 文档同步（代码合并后按实测改）

* 本文件为口径之家；`docs/monitor-dispatch-only-design.md` 顶部加
  「验收工人口径已被 [monitor-fixed-worker-design.md] 取代」横幅。
* `docs/monitor-design.md`：§4.4 硬口径、§5 第 6/7 条、§5.2 合并串行、
  §5.3(todo 标识续派更新)、§5.4 跨项目、§6.3 报告契约、§12 不变量 9/11。
* `docs/worker-worktree-design.md`：顶部指针 + §1 第 2/3 条 + D5/D8 +
  §5 手工腿/测试说明。
* `docs/monitor-token-cost-design.md`：§2 实测数、§3、§4 预算表述、§5 钉子
  清单（新增 fixed / 负面 fresh）、§6 验收钉子数。
* `docs/tool-schema-cost-design.md`：§3.2 描述文字与实测 13967→新数。
* `docs/monitor-wait-indicator-design.md` 第 69 行的指针。
* `DESIGN.md`：`新开一个验收工人` 的段落（约 2443、2565、2734、2744）。
* `README.md`：约 1410–1413 的验收工人段。
* `docs/monitor-todo.md` 等其余出现「新开验收工人」的文档一并扫一遍。

## 5. 文件归属与并行

* **A（代码 + 提示词 + 自测）**：
  * `src/agent/prompt.uya`、`src/agent/ag_tools_schema.uya`、
    `src/agent/ag_wt_worker.uya`、`src/agent/deleg.uya`、
    `src/vcs/wtworker.uya`；
  * 注释同步的 agent 文件；
  * `src/selftest/st_prompt_budget.uya`、`src/selftest/st_wt_worker.uya`。
* **B（文档，A 合并后）**：本文件 D5 列出的 docs / `DESIGN.md` /
  `README.md`。

## 6. 验收

1. `make lint-size` 绿（新增行 ≤80 码点、函数 ≤100 行、文件 ≤2000 行）。
2. `make build` 绿。
3. `UYA_SELFTEST_PROMBUDGET_ONLY=1 ./build/uya-agent --selftest` PASS：
   `SEC_MONITOR` ≤1300（闸门 ≤1400）、快照 ≤300、合计 ≤1600、`tools` ≤14000，
   新钉子 / 负面钉子全过，旧钉子全在。
4. `UYA_SELFTEST_WTW_ONLY=1 ./build/uya-agent --selftest` PASS（含新腿）。
5. 相关轮不红：`UYA_SELFTEST_RSN_ONLY=1`、`UYA_SELFTEST_NOTIFY_ONLY=1`、
   `UYA_SELFTEST_TUI_ONLY=1`（或 `make tui-selftest`）与 `make doc-audit`。
6. 文档与实测字节一致；`make lint-size` 复查文档新增行。
7. 验收由固定验收工人串行做：A 过了合并，再派 B（同一个固定验收工人
   `send_message` 续派），全过后收尾 `worker-discard` 固定工人的空树。

## 7. 不做的事 / 已知边界

* 不加「验收工人锁」或新工具：串行靠同一工人 + `send_message` 队列保证。
* 不改 `send_message` 的槽位回收：极端长会话里固定工人旧槽可能被回收，
  按 §3 第 7 条的替代路径处理（文档记限制，不新增机制）。
* 不改监工 worktree 的自动 provisioning（§2）。
* 不改 `worker-finish` 冲突语义、`DELEG_MAX = 20`、工具条数 32。
