# 监工只分派、工人自验自合（设计）

状态：设计定稿，按本文 §5 分派实现。

## 1. 目标

把 monitor 模式的职责收窄为「分派任务 + 解决工人的阻塞」，把**验证**与**合并**
交给工人自己：

1. **监工**：写设计 + todo、拆解并派发 worker、回答 / 处理 worker 的 BLOCKED /
   PARTIAL / 失败报告（必要时补派 worker）。**不再**由监工复跑验收、审阅树、
   做 `worker-finish` 合并；提示词不再要求「verify yourself / you alone
   integrate + commit」。
2. **工人**：在自己的 worktree 里干活、跑任务里的验收命令验证自己、验收通过后
   自己调 `worktree` 的 `worker-finish`（提交 + 合入父会话当前分支 + 删树与分支）
   再交最终报告；要放弃则自己 `worker-discard`。
3. 失败软化：ralph 多轮、非 git 仓库、`/worktree off` 等**没有独立工人树**的
   情形维持共享父工作区：工人只验证 + 报告，`worker-finish` / `worker-discard`
   给出可照着做的错误串；不崩、不误删。

非目标：

* 不动顶层会话自己的 `finish` / `discard`（根会话收尾仍归根会话；`finish` /
  `discard` / `reclaim` 对子代理继续硬拒）。
* 不改 `DELEG_MAX` / 面板 / profile / 通知契约 / goal 工具。
* 不改 `worker-finish` / `worker-discard` 的合并语义（`--no-ff`、真冲突才
  abort、非冲突保留 git 原文）。

## 2. 现状（改造前）

* `SEC_MONITOR` 写着「Worker output is untrusted: verify yourself ... You alone
  integrate + commit ... Each works in its own worktree, not yours: verify
  there (bash workdir), then `worktree` worker-finish ...」。
* `ag_wt_worker.uya` 的 D5 硬拒：`cfg.is_subagent || cfg.deleg_depth > 0` 调
  `worker-finish` / `worker-discard` 直接报错。
* 工人提示词段（`wt_section_worker_into`）与 `deleg_spawn` 的报告尾注都要求
  「Never run git ... the monitor integrates and commits」。
* `TOOL_WORKTREE` 描述说「the monitor alone calls worker-finish ... Subagents
  must never call worker-finish/discard」。

## 3. 设计决策

**D1 工人的自收口入口不变**：仍是 `worktree` 工具的 `worker-finish` /
`worker-discard`。区别只在调用者：
* 子代理（`cfg.is_subagent || cfg.deleg_depth > 0`）调用时**省略 `worker` 参数**
  （或传什么都以自己为准）：收尾对象是**自己**（`cfg.force_session_id`），合并
  目标是 `cfg.parent_workspace`（父会话当前工作区）的当前分支。
* 根会话（监工）带 `worker: "sub-N"` 调用的能力保留，用于清理遗留 / 失联工人树
  （恢复手段），但正常路径不再由监工验收后合并。

**D2 父工作区怎么传给工人**：`Config` 新增 `parent_workspace: Buf`（默认空）。
`deleg_worker_ws_provision` 在**真正建出 / 认到**工人自己的 worktree、把
`c.workspace` 换成工人树**之前**，把原来的 `c.workspace`（父工作区）抄进
`c.parent_workspace`。这样：
* 新 spawn、`send_message` / `/msg` 续跑、父进程退出后的 auto-resume 都走同一条
  `deleg_worker_ws_provision`（父侧 `src.workspace` 就是父工作区）；
* 孙代理也成立：父是工人时 `c.workspace` 是工人树，孙子的 `parent_workspace`
  就是工人树，合并方向天然是「孙子 → 工人 → 监工」；
* ralph 例外 / 建树失败 / `wt_on()` 关：不写 `parent_workspace`，保持空 ——
  工人共享父工作区，调 `worker-finish` / `worker-discard` 得到明确错误串，
  只验证 + 报告即可。

**D3 收尾复用既有实现**：`wt_worker_tool` 在子代理分支里拿
`parent_workspace` 与 `force_session_id` 直接调
`wt_worker_settle_ws(parent_workspace, ..., sid, ..., is_fin, out)`；合并 / 冲突 /
回执逻辑一个字不抄。`parent_workspace` 为空（或 sid 为空）时回：

```
error: no separate worker worktree was provisioned for this session;
you share the parent's workspace. Verify your work and report; do not run
git. (exact line breaks: keep each source line <= 80 chars)
```

根会话路径保持不变（`deleg_slot_of` + `DELEG_RUNNING` 检查不变）。

**D4 提示词口径**（下面是生效文本）：

* `SEC_MONITOR`（`src/agent/prompt.uya`，目标 ≤1300 B，闸门 ≤1400 B；保留既有的
  逐字钉子：`You are in monitor mode`、`You do not write code in monitor mode`、
  `in parallel whenever possible`、`up to 20 concurrent workers`、
  `Cross-project`、`[sub-NNN]`）：

  ```text
  You are in monitor mode: dispatch tasks and unblock workers; do not execute, verify, or merge. Write a short design + todo (todo_write) first. Tag dispatched items [sub-NNN] (untagged = not dispatched) until done. Read todo at round start, update at end; if acceptance changes, update design first. Dispatch independent tasks in parallel whenever possible, up to 20 concurrent workers. Use subagent/ralph (optional profile=...); task = goal, boundaries, verify command, report tail. After dispatch, end your turn; wait for completion events, never poll subagent_output. You do not write code in monitor mode: write/edit refuse non-doc files; no bash workarounds. For code, send users to build mode. Workers verify their own work and merge their own branch with `worktree` worker-finish before reporting; do not re-verify, merge, or run git for them. When a worker reports BLOCKED, PARTIAL, or a failing verify, resolve the blocker: answer it or dispatch the next worker. Cross-project: if a worker reports a failure elsewhere, a worker fixes it there and merges to its main, then resume. Never work around it, push unless asked, or fix more than blocks the goal. Set title via set_title; runtime adds one if none.
  ```

  实测 1213 B（旧 1265 B）。`src/agent/prompt.uya` 上方注释的「六条硬口径」
  同步改写（③④ 两条换成新口径）。

* 工人 worktree 段 `wt_section_worker_into`（`src/vcs/wtworker.uya`）：
  * `READY`：still 列出 `worktree` / `branch` / `base`；写明——
    只在你的树里改；在这里**自己跑验收命令**；可以在自己的树里跑 git（可以
    解冲突），不许 push、不许碰共享 checkout；**验收通过后**调 `worktree`
    `action: "worker-finish"`（可选 `message`）提交并合入父分支、删树与分支；
    放弃调 `worker-discard`；`worker-finish` 成功后树已删，只写最终报告、别再
    调工具；最终答复列出改过的文件与验收命令 + 结果。
  * 非 `READY`（没建出独立树）：沿用「shared parent workspace」，改成
    「验证你的改动并报告；不要跑 git」。

* `deleg_spawn` 的 monitor 报告尾注（`src/agent/deleg.uya`）：保留
  `STATUS/CHANGED/VERIFIED/REMAINING/COMMIT` 五行，把最后那句
  `Never run git ... the monitor integrates and commits after acceptance.`
  换成：`Verify in your worktree, then call \`worktree\` action "worker-finish"
  to commit and merge your branch before your final report. Never push or run
  git in the shared checkout; if no worktree was provisioned, just verify and
  report.`（wrapped buffer 的余量要够：现在 `prompt.len + 512`，新尾注约 400 B，
  保持足够余量 / 按需调整但别截断）。

* `TOOL_WORKTREE` 的 `description`（`src/agent/ag_tools_schema.uya`）：结构与
  action 表不动，只换 description，长度与原描述基本持平（`tools_json` 目标
  ≤14000 B，现 13895 B，新描述 +15 B → 约 13910 B）：

  ```text
  Git worktrees; the shared checkout stays untouched. workers lists worker trees. A worker verifies its own work, then calls worker-finish (omit worker: commit + merge into the parent's branch + remove its tree) or worker-discard. The monitor may pass worker=sub-N to clean up; finish/discard/reclaim stay root-only.
  ```

**D5 注释 / 文档同步**：`ag_wt_worker.uya`、`wtworker.uya`、`worktreex.uya`、
`deleg_tui.uya`、`ag_title_prompt.uya` 的 D5 注释改新口径；docs 由后续任务更新。

**D6 监工运行时快照不变**：`Monitor mode is active ... Code edits must go to a
worker ...` 保留（既有钉子与预算不动）。

## 4. 文件归属（并行不撞文件）

| 任务 | 文件 | 内容 |
|---|---|---|
| A（核心） | `src/agent/ag_config.uya`、`src/agent/deleg_tui.uya`、`src/agent/ag_wt_worker.uya`、`src/vcs/wtworker.uya`、`src/agent/deleg.uya`、`src/agent/ag_tools_schema.uya`、`src/agent/ag_title_prompt.uya`（注释）、`src/selftest/st_wt_worker.uya` | D2/D3/D4 的 worker 段 + 报告尾注 + schema + 自测腿 |
| B（监工提示词） | `src/agent/prompt.uya`、`src/selftest/st_prompt_budget.uya` | D4 的 `SEC_MONITOR` + 注释 + 预算轮（加一颗「dispatch / unblock」钉子，不改预算数） |
| C（文档） | `docs/worker-worktree-design.md`、`docs/monitor-design.md`、`docs/monitor-token-cost-design.md`、`docs/tool-schema-cost-design.md`、`DESIGN.md`、`README.md` | 按最终文本与实测字节改口径；A/B 合并后做 |

## 5. 验收

1. `make lint-size` 绿（新增行 ≤80 码点、新函数 ≤100 行；新文件 ≤2000 行）。
2. `make build` 绿。
3. `UYA_SELFTEST_WTW_ONLY=1 build/uya-agent --selftest` PASS，新增腿：
   * 子代理（`is_subagent=true`、`parent_workspace=父工作区`、`force_session_id`
     是自己的 sid）经真工具入口 `wt_tool_worktree` 调 `worker-finish`：文件进父
     分支 HEAD 与 checkout、树与分支消失、提交说明是传入的 message；
   * 子代理 `worker-discard`：不合并、树与分支消失；
   * 子代理没有 `parent_workspace`（ralph / 非 git 回退）：返回可照着做的错误串，
     不崩、不删任何东西。
4. `UYA_SELFTEST_PROMBUDGET_ONLY=1 build/uya-agent --selftest` PASS：
   `SEC_MONITOR` ≤1400（目标 ≤1300）、快照 ≤300、合计 ≤1600、`tools_json`
   ≤14000；既有钉子全在；新增「dispatch tasks and unblock workers」钉子。
5. 既有相关轮不红：`RSN`（`st_responses`）、`NOTIFY`（`st_bg_notify`）、
   `TUI`（`tuis_title_ask` 等，若可离线跑）。
6. 文档与实际文本 / 实测字节一致。
