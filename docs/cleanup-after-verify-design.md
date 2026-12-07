# 完工清扫：工人完成后 / 验证完后及时清理工作区与临时文件

状态：设计定稿，实施中（监工派 worker 实现，监工验收并提交）。

用户原话（连续两次）：

> 工人完成后验证完后要及时清理相关的工作区和临时文件。

## 1. 目标

会话里「工人（子代理）都跑完 + 验收通过」之后，**立刻**做一次保守清扫：

1. **工作区（worktree）**：把这个仓库里「确定是垃圾」的 dsh worktree
   回收掉（判据沿用 P49：干净 + 零提交 + 没人在用，只碰 `dsh/` 前缀），
   连带删零提交的孤儿分支。
2. **临时文件**：删本程序自己留下的临时目录/文件：
   - `$TMPDIR/uya-wf-<ms>/`（`workflow` 工具每跑一次建一个，**现在从不删**；
     真机实测 2025-12-07 积了 26 个）；
   - `$TMPDIR/uya_out_<pid>`（构建器留下的孤儿可执行文件；pid 已死且够旧才删；
     真机实测积了 16 个、约 5 MiB）。

口径：**清扫是尽力而为（best-effort）**，任何一步失败都不影响调用方 ——
`goal complete` 成功就是成功，清扫结果只是附注。**仍不自动 finish**
（没验完的活不合并，P37/P49 的老口径不变）。

## 2. 现状（已核实）

| 现状 | 事实 |
|---|---|
| worktree 回收 | 只有两处：会话**优雅退出**（`wt_reclaim_own`，只清自己那一个）与显式 `worktree action=reclaim`。进程被杀 / 终端关掉就什么都不跑 ⇒ 真机积了 **30 个**残留工作区（1.2 GiB），其中 16 个「干净 + 零提交 + 无人用」= 现在就该清 |
| 验收信号 | monitor 的 `goal_tool_update action=complete` **已硬性要求 evidence**，且硬拒「worker 还在跑」（`src/agent/goal.uya`），这就是本项目里「工人完成 + 验证完」唯一可编程的时刻 |
| 临时文件 | `src/agent/workflow.uya:750` 建 `/tmp/uya-wf-<ms>`，全函数**没有一处删它**；构建器留下 `/tmp/uya_out_<pid>` |
| mp4 临时目录 | `$TMPDIR/uya-mp4/` 自己每轮清 SVG，本次不动 |

## 3. 契约（先冻结，两个 worker 并行按它对表）

```uya
// src/vcs/tmpsweep.uya（新文件，foundation/vcs 层，不认识 agent）
// 扫 $TMPDIR（空则 /tmp）：删 uya-wf-<digits>/ 目录、uya_out_<pid> 文件。
// 返回删掉的条目数；out 收逐条报告（没删就是空）。永不失败。
export fn tmp_sweep_run(out: &Buf) i32
// 测试缝：base 与 now_ms 由调用方给（自测用合成时间造「够旧」，不依赖 sleep）。
export fn tmp_sweep_scan(base: &const byte, n: usize, now_ms: u64, out: &Buf) i32
// 递归删目录（不跟随符号链接；路径不存在 = true，幂等）。workflow 收尾也用它。
export fn tmp_rm_rf(path: &const byte, n: usize) bool

export const TMP_SWEEP_WF_GRACE_MS: u64 = 3600000   // 1 h
export const TMP_SWEEP_OUT_GRACE_MS: u64 = 600000   // 10 min
```

判据（缺一不删）：

| 条目 | 删的条件 |
|---|---|
| `uya-wf-<digits>/`（目录） | 名字里的 `<digits>` 就是 `ua_now_ms()`，解析成 `stamp_ms` 后 `stamp_ms` 早于 `now - 1h`；解析不出 / 位数为 0 / 超过 19 位 / 在未来一天以上 ⇒ 不删 |
| `uya_out_<pid>`（文件） | pid 已不在 **且**（mtime 不可信，或 mtime 早于 `now - 10min`） |
| 其它任何名字 | 不碰 |
| 符号链接 | 只 `unlink` 链接本身，绝不跟进 |

**为什么不看 `uya-wf-*` 的 mtime**（2025-12-07 真机踩到，改判据的直接原因）：
这个仓的 `fs_stat()` 在 Darwin 上返回的 **mtime 是垃圾值** —— `uya_macos_stat`
把原生 `struct stat` 翻译进 Linux 布局的 `Stat` 时没填对 `st_mtimespec`
（这是 stdlib/生成器侧的既有缺陷，不在本设计范围内）。后果有两个：
① 判据在 macOS 上基本随机（`(mtime as u64) * 1000` 溢出后谁被删取决于垃圾值）；
② 更危险的是它可能**误删正在跑的 workflow 的 `uya-wf-<ms>/`**。
`uya-wf-<ms>` 这个名字本来就自带创建时刻，用它判旧既准确又不需要 `stat`。
`uya_out_<pid>` 名字里没有时间，只能看 mtime，于是对不可信值降级为
「只看 pid 已死」——pid 死了就等于写它的进程没了，宽限只是给「刚退出」留的
安全带，丢了也不至于误删别人的活文件（活进程的 pid 判据挡在前面）。

```uya
// src/agent/ag_sweep.uya（新文件，agent 层）
// 验证通过后的清扫：worktree 回收（wt_reclaim_scan）+ 临时文件清扫。
// 根会话专用：cfg.is_subagent / deleg_depth > 0 直接返回。
// 只有真清了东西才往 out 追加**一行**摘要；失败不报错、不改任何状态。
export fn ag_sweep_after_verify(cfg: &const Config, out: &Buf) void
// worker 全部停下 + 台账说「最后一次改动之后跑过命令」时，节流（5 min）静默清扫。
// 由 deleg_settled 末尾调用；拿不到 cfg，用 g_sess / g_deleg / g_plan / wt_state。
export fn ag_sweep_on_worker_settle() void
```

`ag_sweep_after_verify` 的仓库来源：`wt_state().repo_root`（READY）否则
`wt_repo_of(cfg.workspace)`；都没有 ⇒ 跳过 worktree 那半，只做临时文件。
摘要一行：

```
cleanup: reclaimed <N> worktree(s)/branch(es), removed <K> temp item(s)
```

## 4. 分解与接线

| # | 位置 | 动作 |
|---|---|---|
| 1 | `src/vcs/tmpsweep.uya`（新） | 清扫核心 + `tmp_rm_rf`；`Makefile` 的 `SRC` 登记（vcs 那一行） |
| 2 | `src/agent/workflow.uya` | 泄漏从源头堵掉：`mkdir` 成功之后 `defer { _ = tmp_rm_rf(...); }`（子进程已 `waitpid`，不会删到正在用的目录） |
| 3 | `src/agent/ag_sweep.uya`（新） | 两个入口（上面契约）；`Makefile` `SRC` 登记（agent 那一行） |
| 4 | `src/agent/goal.uya` | `complete` 分支：`goal_save` 成功之后、返回成功串之前调 `ag_sweep_after_verify(cfg, out)`（monitor 与 build 都行；子代理由函数自己挡） |
| 5 | `src/agent/deleg.uya` | `deleg_settled()` 末尾调 `ag_sweep_on_worker_settle()` |
| 6 | `src/agent/ag_title_prompt.uya` | `agent_session_close()`：`agent_worktree_reclaim_on_exit()` 之后调一次 `tmp_sweep_run`（交互式才打印） |
| 7 | `src/agent/ag_workspace_model.uya` | `worktree action=reclaim`：`wt_reclaim_scan` 之后调 `tmp_sweep_run`，把临时文件那几行接在同一份 out 里 |
| 8 | `src/selftest/st_sweep.uya`（新） | 见 §5；`Makefile` `SRC` + `selftest.uya` 的 `UYA_SELFTEST_SWEEP_ONLY` 与 GOAL 轮登记 |
| 9 | 文档 | 本文件 + `DESIGN.md` §10 补一节 + `docs/monitor-design.md` 监工协议补一条 |

顺序有意为之：清扫**只回收确定垃圾**，`wt_reclaim_scan` 的判据一个字不改；
worktree 那条路不新增任何「更激进」的判据。

## 5. 验收

代码：

* `make build` 通过。
* `make lint-size` 无新增违规（新文件 ≤2000 行、新函数 ≤100 行、新行 ≤80 字符；
  新文件都要 CODING.md 的文件头四行 + 每个 `fn` 上方一行注释，否则 `doc-cover` 红）。
* `make codegen-audit`、`make doc-audit`、`make doc-cover` 通过。

自测（`src/selftest/st_sweep.uya`，`sweep_round(tag)`）：

1. `tmp_sweep_scan` 矩阵（夹具目录放 `build/`，`TMPDIR` 不真删）：
   - 够旧的 `uya-wf-1000/`（里面有文件）⇒ 删掉；
   - 刚建的 `uya-wf-2000/` ⇒ 留着；
   - 够旧的 `uya_out_<死 pid>` ⇒ 删掉；
   - 够旧的 `uya_out_<自己的 pid>` ⇒ 留着（活进程的产物不碰）；
   - 不认识的 `keepme/`、`other.txt` ⇒ 一个字节不动；
   - 符号链接指向目录 ⇒ 只删链接、目标还在。
2. `tmp_rm_rf`：嵌套目录删干净；删不存在的路径返回 true（幂等）。
3. `ag_sweep_after_verify`：`is_subagent=true` 什么都不做；根会话在夹具 TMPDIR 上
   把够旧的垃圾清掉并追加**恰好一行** `cleanup: ...`。

跑法（两条都必须 PASS，各连跑两次）：

```
UYA_SELFTEST_SWEEP_ONLY=1 UYA_BIN=./uya/bin/uya ./build/uya-agent --selftest
UYA_SELFTEST_GOAL_ONLY=1  UYA_BIN=./uya/bin/uya ./build/uya-agent --selftest
UYA_SELFTEST_NOTIFY_ONLY=1 UYA_BIN=./uya/bin/uya ./build/uya-agent --selftest
```

回归：`make e2e-worktree`（reclaim 不误删别人的活）。

## 6. 风险

1. **误删活的东西**：`uya-wf-*` 1 h 宽限、`uya_out_<pid>` pid 活就不删；
   `wt_reclaim_scan` 四条判据原样（含「有活进程在 cwd 里就不动」）。
   自测必须覆盖「活 pid / 新鲜 / 不认识的名字」三条保留腿。
2. **把调用方拖慢**：`goal complete` / `settled` 里同步跑 git 扫描。
   有节流（5 min）+ 只在「全部 worker 停 + 验收过」时跑；`goal complete`
   本来就在回合末尾，可接受。失败一律吞掉。
3. **并发会话互相影响**：清扫只碰 `dsh/` 前缀 + `wt_reclaimable` 四判据，
   别人的活（有改动/有提交/有进程）git 也拒删。
4. **重复清扫**：节流 + 判据幂等，重复调用是空操作。
5. **文件/函数体积**：全部放新文件（`tmpsweep.uya` / `ag_sweep.uya` /
   `st_sweep.uya`），老文件只加几行调用；`st_goal_worktree.uya` 已 1926 行，
   **不许往里加**。

## 7. 不做（有意）

* 不自动 `finish`（不自动合并没验完的活）。
* 不删工人会话日志 / `workers/sub-N/`（`/msg` 续跑、`/watch` 回放、`--resume`
  都要用）。
* 不新增会话事件（`session/cleanup`）—— 本轮的可见性走工具回执与 TUI 提示，
  加事件要动事件表与历史读侧，留后。
* 不碰 `$TMPDIR/uya-mp4/`（它自己每轮清 SVG）。