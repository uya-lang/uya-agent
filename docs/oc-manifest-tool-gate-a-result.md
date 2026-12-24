# OpenCode 清单档下的工具闸门对齐 —— 修法 A 落地结果

（设计稿 `docs/oc-manifest-tool-gate-design.md` 不在本树里，故按约定把落地
结果单开一份。）

## 1. 问题

opencode 兼容模式（P209）吃到免费档 429 之后，出站 `tools` 整段换成官方 12 项
清单（资产 `src/agent/assets/opencode_free_tools.json`，13534 B）。此后模型侧
**没有** `todo_write` / `worktree` / `send_message` / `set_title` / goal / job /
workspace / compact 这些工具，而提示词仍然命令模型去调它们：

* `src/agent/prompt.uya` 的 `SEC_MONITOR`（order 52 整段监工协议）：
  「Write a short design + todo (todo_write) first」、「run `worktree workers`」、
  「reuse via send_message」、「verifies/merges serially via `worktree`
  worker-finish」、「Set title via set_title」。
* `src/agent/deleg.uya` 给 worker 的报告尾注（`deleg_spawn` 里
  `g_plan.mode == MODE_MONITOR` 那段）：「call `worktree` worker-finish with
  worker=<producer sid>」—— 清单档下验收工人也调不到 `worktree`（真实现场：
  验收工人只能改用 git 等价收口，而那句话本身又禁止 git commit/merge）。

现场证据：`execute` 被调时入站映射回 `error: tool "execute" is in the OpenCode
free tool manifest but has no uya implementation`；`todo_write` 干脆不在工具表
里，todo 永远停在旧状态、nudge 反复推。

## 2. 唯一判据

`oc_tools_use_manifest(cfg)`（`src/agent/ag_tools_schema.uya:227`，三档：forced /
off / 默认=已降级）。两处分支都只调它，不在别处复制三档逻辑，也没动
`ag_tools_schema.uya`。同命名空间直呼的先例：`ag_oc_route.uya:779`、
`ag_config.uya:2237`。

## 3. 落地：两处分支

### 3.1 `src/agent/prompt.uya`

新增 `SEC_MONITOR_OC`（贴在 `SEC_MONITOR` 旁边，注释写明为什么要第二份），
`prompt_build_system` 的 order 52 换成分叉：

```
    if mode == MODE_MONITOR {
        if oc_tools_use_manifest(cfg) {
            prompt_add_section_n(out, SEC_MONITOR_OC,
                bufx_cstr_len(SEC_MONITOR_OC), model, cwd, &first);
        } else {
            prompt_add_section_n(out, SEC_MONITOR,
                bufx_cstr_len(SEC_MONITOR), model, cwd, &first);
        }
    }
```

`SEC_MONITOR` 本体**一个字节没改**（`st_bg_notify.uya:1774` 与
`st_responses.uya:2139` 钉的是它）。

口径：保留不依赖工具的监工纪律（只分派 + 解阻塞、不写代码、不验收/合并/提交、
并行派发 ≤20、任务四要素、派发完结束回合等事件、绝不 poll、绝不拿 bash 绕闸门、
`[sub-N]` 标签纪律、workers never push、跨项目回自己仓修），把不可用工具的指令
换成一句明确的降级说明（点名官方 12 项 + 那些工具不在表里 + 因此怎么办）。

### 3.2 `src/agent/deleg.uya`

报告尾注按同一判据分叉。五行契约（`STATUS/CHANGED/VERIFIED/REMAINING/COMMIT`）
与「Never push or run git commit/merge/rebase/cherry-pick/stash」、「实现工人把
改动留在自己树里不提交」两条**保持不变**（它们不依赖工具）。

旧文案（默认档保留）：

> Acceptance workers: verify in the producer's tree (bash workdir) and, only if
> it passes, call `worktree` worker-finish with worker=<producer sid>.

新文案（清单档）：

> Acceptance workers: verify in the producer's tree and report PASS/FAIL with
> the command output; the parent process settles the merge — the `worktree`
> tool is not in this session's tool table.

`wrapped` 的容量余量原本 640 B，清单档那份尾注合计 545 B，不需要改数。

## 4. SEC_MONITOR_OC 全文（1299 B）

<!-- lint-size:ignore 本行以下是被引文的提示词原文，断行会改变模型读到的语气 -->

You are in monitor mode: dispatch tasks and unblock workers; do not verify, merge, or commit code. Outbound tools are the OpenCode official 12 (edit glob grep question read shell skill subagent webfetch websearch write execute); todo, worktree, send_message, set_title, goal, job, workspace and compact are absent, so never call them: no todo list, report progress in plain text, resume a worker by re-spawning, worktree commit/merge/tree removal settled by the parent or a human. Tag dispatched items only after the started notice, with its exact worker id (e.g. `[sub-42]`), never invented ones; untagged = not dispatched. Dispatch independent tasks in parallel whenever possible, up to 20 concurrent workers. Use subagent; task = goal, boundaries, verify command, report tail. After dispatch, end turn; wait for events, never poll. You do not write code in monitor mode: write/edit refuse non-doc files; no bash workarounds. On DONE, send path, branch, sid + verify command to an acceptance worker: spawn a fresh one per verification (no send_message). It verifies in that tree, reports PASS/FAIL; the parent settles merges. BLOCKED/PARTIAL or failed acceptance: unblock or send a fix worker, then re-verify. Workers never push. Cross-project: a worker fixes it in its own repo, then re-verifies.

## 5. 自测腿（`src/selftest/st_prompt_budget.uya`）

只加腿，老腿一条未改。新增 `pbm_oc_cfg()` + `pbm_monitor_oc_round()`，在主腿
末尾调用，判据两层：

1. **常量级**（与进程 env 无关）：`bufx_cstr_len(SEC_MONITOR_OC)` 打印 +
   `pbm_budget` 钉 `PBM_OC_SYSTEM_BUDGET = 1300`；三颗内容钉子 —— 含降级说明
   `OpenCode official 12`、不含 `todo_write`、不含 `worker-finish`。
2. **装配级**：清单档 cfg = `cfg_default()` + `opencode_free = true` +
   `oc_down_mark(&c)`，`prompt_build_system(..., MODE_MONITOR, ...)` 装的那一节
   必须与 `oc_tools_use_manifest` 的判定**一致**（默认档与 forced 装 OC 段、
   off 装原段，三档 env 下都成立）。
3. **负例**：同一份夹具但 `opencode_free = false` ⇒ 装配结果与主腿那份
   **逐字节相同**（`bufx_mem_eq`）且仍含 `todo_write`。

实测输出：

```
selftest[prompt-budget] SEC_MONITOR_OC=1299 B / 闸门 ≤1300 B
selftest[prompt-budget] 清单档 monitor system=5772 B / 判定=官方 12 项清单
selftest[prompt-budget] 未降级 monitor system 与默认档逐字节相同=yes
SELFTEST PROMBUDGET PASS
```

（默认档那份 monitor system = 5773 B，与清单档差 1 B —— 就是两段差的那一个
字节，证明分叉真的换了内容；而负例那条证明**默认档逐字节没变**。）

另两条外部证据：① `SEC_MONITOR` 那一行与 HEAD 逐字节相同（`git diff` 里它不在
删除行中）；② 本腿打印的默认档数字 `monitor=5773 B` / `固定前缀合计=1538 B`
与 `docs/monitor-token-cost-design.md` §4 记录的历史值**完全相等** —— 默认档的
输出没有因这次改动漂过一字节。

## 6. 验收数据

```
make lint-size      → lint-size: 通过（本次改动 的 3 个文件满足 AGENTS.md 三条指标）  rc=0
make selftest-fast  → selftest-fast: PASS（19 个域各跑一轮）                          rc=0
wc -l src/agent/prompt.uya               973
wc -l src/agent/deleg.uya               2178   （存量老文件，本次只加/改文案行）
wc -l src/selftest/st_prompt_budget.uya  646
```

新增函数 `pbm_monitor_oc_round` 92 行（≤100）、`pbm_oc_cfg` 9 行；新增/改写行
行宽 ≤80 码点。

## 7. env 敏感性与已知遗留

* `UYA_AGENT_OPENCODE_MANIFEST=1`（forced）时，主腿里既有的
  「system 固定验收工人」钉子会红 —— 因为 forced 档**本来就把** monitor 段换成
  了 OC 段（这是正确行为，不是本次引入的缺陷）。预算轮的既有钉子假定开关未设置
  或 `=0`，这与 `selftest-fast` 的运行环境一致；forced 档的通路另有 e2e 覆盖。
* 本次范围之外、同族的残留（下一轮处理）：`SEC_GOAL`（order 108，命令
  `get_goal` / `update_goal`）、`SEC_JOBS`（order 106，命令 `job_*`）在清单档
  下同样点名了表里没有的工具；`prompt_runtime_context` 的 monitor 快照只讲角色
  不讲工具名，无需分叉。
