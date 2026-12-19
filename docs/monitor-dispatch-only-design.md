# 监工只分派、新开工人验收（设计·旧口径）

> **历史设计记录（验收口径已被取代）**：本文的「每次 `DONE` 新开一个
> 验收工人」口径已被
> [monitor-fixed-worker-design.md](monitor-fixed-worker-design.md)
> 取代：现行是**会话里固定的一位验收工人**（只 spawn 一次，之后用
> `send_message` 续派、串行合并；空树只在全部合并后 discard 一次）。
> §1 / §2 的现行流程已按固定验收工人改写；D1–D9 及其里的旧字面量
> （含 `fresh acceptance worker`）原样保留为当时记录，不是现状。

状态：历史设计定稿（已被
[monitor-fixed-worker-design.md](monitor-fixed-worker-design.md) 取代）。
当时替代早先「监工自收口」草案；该草案的两个 worker 已中断并丢弃。
§1 / §2 现行流程已按固定验收工人改写，D1–D9 保留为当时记录。

## 1. 目标

把 monitor 模式改成「监工只分工、工人互相验收」：

1. **监工**：写设计 + todo、拆解并派发 worker、解决 worker 报上来的阻塞
   （BLOCKED / PARTIAL / 验收失败）。**不自己验收、不自己合并、不自己提交
   代码**。收到实现工人的 `DONE` 后，把生产者交给**会话里固定的一位验收
   工人**（只 spawn 一次，之后用 `send_message` 续派，绝不新开第二个）去做
   验证 + 串行合并；见 `docs/monitor-fixed-worker-design.md`。
2. **实现工人**：照旧在自己的 worktree 里干活、跑自己的检查、报告；不跑 git
   提交/合并；不得自收口（`worker-finish` / `worker-discard` 不带目标 sid 或
   拿自己的 sid 都硬拒）。它的改动留在树里，等固定验收工人来验、来合。
3. **验收工人**：会话里固定的一位 subagent，任务里拿到**生产者**的
   `path / branch / sid`（来自 `worktree workers` 输出）与验收命令：
   * 用 `bash` 的 `workdir=<生产者树>` 在生产者树里跑验收命令（只读/构建，
     不改生产者代码）；
   * 通过 → 调 `worktree` action `worker-finish`、`worker: "<生产者 sid>"`
     （可选 `message`）：提交生产者树里的未提交改动 → 把生产者分支合入父
     工作区（监工当前分支）→ 删生产者树与分支；报告 PASS；
   * 失败 → 不合并、不改代码，带着命令原文与证据报告 FAIL。
4. 监工拿到验收报告后：PASS 则更新 todo；固定验收工人的空树等全部合并
   完成后再用 `worker-discard`（`worker: <当前 sub-N>`）清一次（不要每个
   PASS 就清）。FAIL 则解阻塞或补派修复工人，修完把重试发给**同一个**固定
   验收工人（不新开）。

非目标：

* 不改顶层会话自己的 `finish` / `discard`（仍只根会话能调）；不改
  `worker-finish` / `worker-discard` 的合并语义（`--no-ff`、真冲突才 abort、
  非冲突保留 git 原文）。
* 不改 `DELEG_MAX` / 面板 / profile / 通知契约 / goal 工具。
* 不新增 action 名；`action` enum 保持 9 个。

## 2. 流程（时序）

1. 监工：`todo_write` → 派实现工人 `sub-A`（任务 = 目标、边界、验收命令、
   报告尾注）。
2. 实现工人：在自己树里改文件、跑检查，报告 `DONE`（改动留树里，未提交）。
3. 监工：调 `worktree workers` 看到
   `sub-A  <path>  dsh/<slug>  dirty  ahead 0  sid <sidA>`；把生产者信息
   与验收命令发给**会话里固定的一位验收工人** `sub-B`（尚无则 spawn 一次；
   已有则用 `send_message` 发给它当前 `sub-N` 续派；绝不新开第二个）。
4. 固定验收工人 `sub-B`（或续派后的当前 `sub-M`）：在 `<path>` 用
   `bash workdir=<path>` 跑验收命令；
   * 通过：`worktree` `worker-finish` `worker=<sidA>` `message=...` → 回执
     含 `merged dsh/<slug> into <监工分支>` 与 `removed worktree ...`；报告
     PASS + 命令结果 + 回执。
   * 失败：不调 `worker-finish`，报告 FAIL + 命令原文。
5. 监工：PASS → 更新 todo；固定验收工人的空树不每个 PASS 清，等全部合并
   完成（`worktree workers` 无生产者树）后再 `worker-discard`
   `worker=<当前 sub-N>` 清一次。FAIL → 解阻塞或派修复工人 `sub-C`；修复后
   把重试发给**同一个**固定验收工人（不新开；续派回执若报
   `continuing as sub-M`，todo 标识与收尾都用当前 `sub-M`）。
6. 合并目标始终是**父会话当前分支**（`cfg.parent_workspace` 的当前分支，
   即监工自己保留的工作区分支；多个生产者的合并串行落在该分支上）。

## 3. 设计决策

### D1 监工提示词 SEC_MONITOR（旧口径，保留为当时记录）

`src/agent/prompt.uya` 的 `SEC_MONITOR` 逐字换成下面文本（实测 **1286 B**，
目标 ≤1300 B、闸门 ≤1400 B；既有逐字钉子全保留）：

```text
You are in monitor mode: dispatch tasks and unblock workers; do not verify, merge, or commit code. Write a short design + todo (todo_write) first. Tag dispatched items [sub-NNN] (untagged = not dispatched) until done. Read todo at round start, update at end; if acceptance changes, update design first. Dispatch independent tasks in parallel whenever possible, up to 20 concurrent workers. Use subagent/ralph (optional profile=...); task = goal, boundaries, verify command, report tail. After dispatch, end your turn; wait for completion events, never poll subagent_output. You do not write code in monitor mode: write/edit refuse non-doc files; no bash workarounds. For code, send users to build mode. When a worker reports DONE, run `worktree workers` and dispatch a fresh acceptance worker with the producer's path, branch, sid and verify command; it verifies there and merges via `worktree` worker-finish (worker=<sid>). Then discard its empty tree. When a worker reports BLOCKED, PARTIAL, or acceptance fails, resolve it or dispatch a fix worker. Never verify or merge yourself; workers never push. Cross-project: if a report traces a failure elsewhere, a worker fixes it there, merges to its main, and a fresh worker re-verifies. Set title via set_title; runtime adds one if none.
```

上面的注入说明（`prompt.uya` 约 89–110 行注释「六条硬口径」等）同步改新口径：
监工不验收/不合并/不提交、DONE 后新开验收工人、FAIL/BLOCKED 解阻塞或补派。
`prompt_runtime_context` 的 monitor 快照（`Monitor mode is active ... Code
edits must go to a worker ...`）原样不动。`st_prompt_budget.uya` 新增一颗
逐字钉子 `PBM_PIN_DISPATCH = "dispatch tasks and unblock workers"`（其余预算
常量与既有钉子不动；钉子数量注释 9 → 10）。

### D2 父工作区记录（机制基础）

* `Config` 新增 `parent_workspace: Buf`（放在 `parent_session` 附近）：
  `cfg_default()` 里 `buf_empty()`，`cfg_free()` 里 `buf_free`。
* `src/agent/deleg_tui.uya` 的 `deleg_worker_ws_provision`：在成功建出/认到
  工人树之后、把 `c.workspace` 换成 `wpath` **之前**，把原 `c.workspace`
  （父工作区）用 `deleg_cfg_set` 抄进 `c.parent_workspace`；再换
  `c.workspace`。建树失败 / ralph / `/worktree off` 时不写，保持空（回退
  路径）。新 spawn、`send_message` / `/msg` 续跑、auto-resume 都走这条函数。
* 孙代理成立：父是工人时 `c.workspace` 是工人树，孙子的 `parent_workspace`
  就是工人树，合并方向逐级向上。

### D3 收尾入口：子代理必须显式点名**别人的** sid（旧错误串见下）

`src/agent/ag_wt_worker.uya` 的 `wt_worker_tool`：

* 根会话（`!(cfg.is_subagent || cfg.deleg_depth > 0)`）路径**保持原样**：
  `worker` 认 `sub-N` / `N`（`deleg_id_parse` + `deleg_slot_of`），`D7`
  `DELEG_RUNNING` 检查不变；用于清理遗留/空树。
* 子代理路径（`cfg.is_subagent || cfg.deleg_depth > 0`）：
  * 把 `worker` 参数当**目标工人 sid 字符串**读（不补 NUL 给 sid：按
    `ptr/len` 传）；
  * 缺 `worker` 或为空 → 回
    `error: a worker must not settle its own worktree; pass the target worker's sid (a fresh acceptance worker verifies and merges it).`
    （按 ≤80 码点拆成多条 `buf_append_cstr`）；
  * `worker == cfg.force_session_id` → 回
    `error: a worker must not settle its own worktree; a fresh acceptance worker verifies and merges it.`
    （硬拒自收口）；
  * `cfg.parent_workspace.len == 0`（ralph / 非 git / 无独立树）→ 回
    `error: no parent workspace is available (shared workspace fallback); verify in place and report; do not merge or run git.`
  * 否则：`wt_worker_settle_ws(cfg.parent_workspace.ptr, len, sid.ptr, sid.len, msg, is_fin, out)`；
    `msg` 仍按既有约定补尾 NUL（discard 为空 C 串）；不碰 `g_wt`。
   未知 sid 由 `wt_worker_settle_ws` 现有「no worktree is registered for that
   worker」回执兜底。
* 函数长度 ≤100 行：`wt_worker_tool` 现在已约 99 行，新增逻辑前先拆 helper
  （例如把「解析 worker 参数 + 子代理分支」提成新函数），不靠豁免。
* 文件头不变量 / D5 注释改成新口径：收尾可由**另一个工人**（验收工人）对
  生产者树做；根会话仍可带 `worker=sub-N` 清理；自收口硬拒。
* 验收工人自己的空树由监工用根会话路径 `worker-discard`（`worker=sub-N`）
  清理。

### D4 `worktree workers` 输出带 sid

`ag_wt_worker.uya` 的 `is_list` 分支：每行在现有
`sub-N  <path>  <branch>  clean|dirty  ahead K` 之后追加 `  sid <sid>`
（`(running)` 仍在最后）。监工无需跑 git、无需读内部状态就能把生产者
`path/branch/sid` 写进验收工人的任务里。`st_wt_worker.uya` 若断言行格式需同步；
测试里至少覆盖行含 sid（可测 `wt_worker_line_ws` 之外的拼接逻辑，或直接测
`wt_worker_tool` 的 workers 分支并填 `g_deleg`，可行即可）。

### D5 工人系统段与报告尾注（旧口径，保留为当时记录）

`src/vcs/wtworker.uya` 的 `wt_section_worker_into` 改成（每行源码 ≤80 码点，
英文句子拆多条 `buf_append_cstr`；函数 ≤100 行）：

READY：

```text
# Git worktree discipline

Worktree: <path> (branch <branch>, base <base>)
The parent session shares the repository. Edit only inside your worktree: writes into the shared checkout or another session's worktree are refused. Bash runs with your worktree as its working directory; read / write / edit / glob / grep resolve against it.

Implementation work: edit in your worktree and run your checks, then report. Never run git commit/merge/rebase/cherry-pick/stash and never push. The monitor never verifies or merges; it dispatches a fresh acceptance worker to verify your worktree and merge your branch. Do not call `worktree` worker-finish or worker-discard on your own tree.

Acceptance work: when the task gives another worker's worktree path and sid, inspect and verify in that tree with bash workdir=<path> (do not edit it). If verification passes, call `worktree` action "worker-finish" with worker=<producer sid> (optional message): it commits pending changes, merges that branch into your parent's branch, and removes that worktree and branch. If verification fails, do not merge; report what failed with the exact command output. Never merge with bash git, and never settle your own sid.

Finish with the changed paths, verify command + result, and PASS or FAIL when you were the acceptance worker.
```

（`<path>/<branch>/<base>` 仍是运行时拼接的三行头，与现有实现一致。）

非 READY 回退：

```text
# Git worktree discipline

No separate worktree was provisioned; you work in the parent's workspace. Verify your work there and report; do not run git or merge.
```

`src/agent/deleg.uya` `deleg_spawn` 的 monitor 模式报告尾注（保留
`STATUS/CHANGED/VERIFIED/REMAINING/COMMIT` 五行；wrapped 缓冲容量从
`prompt.len + 512` 调到 `prompt.len + 640` 留余量，按 ≤80 码点折行）：

```text
Never push or run git commit/merge/rebase/cherry-pick/stash. Implementation workers: leave changes uncommitted in your worktree for a fresh acceptance worker to verify and merge. Acceptance workers: verify in the producer's tree (bash workdir) and, only if it passes, call `worktree` worker-finish with worker=<producer sid>.
```

### D6 工具 schema（`src/agent/ag_tools_schema.uya`）（旧口径，保留为当时记录）

`TOOL_WORKTREE` 只换 `description` 与 `worker` 参数描述，其余字段/顺序不变；
`tools_json` 目标 ≤14000 B（旧 13895 B，新约 13967 B）：

* description：
  `Git worktrees; the shared checkout stays untouched. workers lists worker trees with sid. A fresh acceptance worker verifies the producer's tree, then calls worker-finish with worker=<producer sid> (commit + merge into parent's branch + remove) or worker-discard. Monitor passes sub-N for leftover cleanup; finish/discard/reclaim root-only.`
* `worker` 参数 description：
  `sub-N/N (monitor) or producer sid (acceptance worker).`

### D7 回退路径（ralph / 非 git / `/worktree off`）

这些情形没有独立工人树：实现工人共享父工作区，照常验证并报告；验收工人
没有生产者 sid/树可点名，验收命令可在父工作区跑，但合并/提交回退到根会话
自己的 `worktree finish`（或交给 build 模式），不新增自动逻辑。文档记录限制。

### D8 保持不变

`finish`/`discard`/`reclaim` 仍只根会话；`D7` running 检查；`--no-ff` 与
冲突处理；ralph 共享父树；不自动 finish；`SEC_MONITOR` 既有钉子与运行时
快照；`DELEG_MAX = 20`。

### D9 并行 spawn 的建树撞车（本轮实测到的坑）

同一步里 spawn 两个工人时，两个 `git worktree add` 会在 `.git/worktrees`
上撞车；`deleg_worker_ws_provision` 是**软失败**——建不出树就让孩子沿用父
工作区（旧二进制里 sub-3 就这样跑进了监工的树，`parent_workspace` 为空、
没有自己的树；主树当时还没被改，已中断并确认 `git status` 干净）。后果与
口径：

* 监工侧：派完工人先确认 `worktree workers` 里确有该工人那棵树（带 sid）
  再派验收工人；树不在 ⇒ 这个工人的产出按共享工作区回退处理（D7）。
* 验收工人侧：拿不到 `parent_workspace` 时 `worker-finish` 会回
  `no parent workspace`，只能报告，不能替别人合并。
* 本轮实现不动 spawn 逻辑（不在边界内），只在文档记这条；若后续要根治，
  方向是 spawn 串行化或在 provision 失败时重试一次。

## 4. 文件归属（并行不撞文件）

| 任务 | 文件 | 内容 |
|---|---|---|
| A（核心） | `src/agent/ag_config.uya`、`src/agent/deleg_tui.uya`、`src/agent/ag_wt_worker.uya`、`src/vcs/wtworker.uya`、`src/agent/deleg.uya`、`src/agent/ag_tools_schema.uya`、`src/agent/ag_title_prompt.uya`（注释）、`src/selftest/st_wt_worker.uya` | D2–D6 的机制、worker 段、报告尾注、schema、workers 列 sid、自测腿 |
| B（监工提示词） | `src/agent/prompt.uya`、`src/selftest/st_prompt_budget.uya` | D1 的 `SEC_MONITOR` + 注释 + 新钉子 |
| C（文档） | `docs/worker-worktree-design.md`、`docs/monitor-design.md`、`docs/monitor-token-cost-design.md`、`docs/tool-schema-cost-design.md`、`DESIGN.md`、`README.md` | A/B 合并后按最终文本与实测字节改口径 |

## 5. 验收

1. `make lint-size` 绿（新增行 ≤80 码点；函数 ≤100 行；文件 ≤2000 行）。
2. `make build` 绿。
3. `UYA_SELFTEST_WTW_ONLY=1 build/uya-agent --selftest` PASS，新增腿：
   * 验收工人（`is_subagent=true`, `deleg_depth=1`, `parent_workspace=ws`,
     `force_session_id=<自己的 sid>`）经真入口调 `worker-finish`、
     `worker=<生产者 sid>`：生产者树里的文件进父分支 HEAD 与 checkout、树与
     分支消失、合并提交 subject = 传入的 message、回执含 `merged` 与
     `removed worktree`；
   * 验收工人 `worker-discard`、`worker=<生产者 sid>`：不合并，树与分支消失，
     回执含 `discarded worktree`；
   * 自收口硬拒：同一验收工人拿 `worker=<自己的 sid>` 或省略 `worker` 调
     `worker-finish` → 错误串含 `must not settle its own worktree`，树仍在；
   * 无 `parent_workspace`（回退）：回执含 `no parent workspace`，不删任何树；
   * 既有腿（建/认领/闸门/直接 settle 回执）全绿。
4. `UYA_SELFTEST_PROMBUDGET_ONLY=1 build/uya-agent --selftest` PASS：
   `SEC_MONITOR` ≤1400（目标 ≤1300）、快照 ≤300、合计 ≤1600、`tools_json`
   ≤14000；既有钉子全在 + 新钉子 `dispatch tasks and unblock workers`。
5. 既有相关轮不红：`RSN`（`st_responses`）、`NOTIFY`（`st_bg_notify`）、
   `TUI`（`tuis_title_ask` 等，若可离线跑）。
6. 文档与实际文本 / 实测字节一致。
