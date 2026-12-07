# 完工清扫 实现 todo

设计口径见 [cleanup-after-verify-design.md](cleanup-after-verify-design.md)。

规则：开工前读本文件；每完成一项勾掉；**验收后提交**（监工唯一提交者）；
收工前更新状态。

## T1 临时文件清扫核心 + workflow 泄漏从源头堵（提交 1ef0084）

文件：`src/vcs/tmpsweep.uya`（新）、`src/agent/workflow.uya`、`Makefile`

- [x] `tmp_rm_rf` / `tmp_sweep_scan` / `tmp_sweep_run` 按契约实现
- [x] 判据：`uya-wf-<digits>/` 1 h、`uya_out_<pid>` 死 pid + 10 min、别的名字不碰
- [x] `workflow` 跑完（含早期失败路径）删掉 `/tmp/uya-wf-<ms>`
- [x] `Makefile` `SRC` 登记 `src/vcs/tmpsweep.uya`
- [x] 文件头四行 + 每个 `fn` 上方一行注释（`make doc-cover`）
- [x] `make build`、`make lint-size`、`make doc-cover`

验收：`/tmp` 上手工造 4 类夹具跑真实二进制？—— 本轮用 T3 的自测覆盖；
T1 只要求编译通过 + 判据代码可读。

## T2 agent 层清扫入口 + goal/deleg 接线（提交 f38d40b）

文件：`src/agent/ag_sweep.uya`（新）、`src/agent/goal.uya`、
`src/agent/deleg.uya`、`Makefile`

- [x] `ag_sweep_after_verify(cfg, out)`：子代理直接返回；仓库来自
      `wt_state()` 否则 `wt_repo_of(cfg.workspace)`；`wt_reclaim_scan` +
      `tmp_sweep_run`；真的清了才追加**一行** `cleanup: ...`
- [x] `ag_sweep_on_worker_settle()`：根会话 + 无 RUNNING worker +
      台账 `last_bash_seq > last_write_seq` + 5 min 节流 → 静默清扫
- [x] `goal.uya` complete 分支 `goal_save` 成功后调 `ag_sweep_after_verify`
- [x] `deleg.uya` `deleg_settled` 末尾调 `ag_sweep_on_worker_settle`
- [x] `Makefile` `SRC` 登记 `src/agent/ag_sweep.uya`
- [x] `make build`、`make lint-size`、`make doc-cover`

## T3 自测轮 st_sweep（提交 c0d038b）

文件：`src/selftest/st_sweep.uya`（新）、`src/selftest/selftest.uya`、`Makefile`

- [x] `sweep_round(tag)`：`tmp_sweep_scan` 判据矩阵（删 3 / 留 4，另加「新鲜
      目录在宽限期内不动」一遍）
- [x] `tmp_rm_rf` 幂等 + 嵌套删除
- [x] `ag_sweep_after_verify`：子代理不动；根会话清夹具并追加恰好一行
- [x] `UYA_SELFTEST_SWEEP_ONLY=1` 调试入口 + GOAL 轮一并跑到（带 `win_skip`）
- [x] `Makefile` `SRC` 登记
- [x] `UYA_SELFTEST_SWEEP_ONLY=1` 连跑两次 PASS

符号链接那条腿没做：本仓 libc 层没有 `sys_symlink`，造不出链接（`tmp_rm_rf`
对「非目录一律 unlink」的处理已由 `uya-wf-<digits>` 普通文件那条腿覆盖）。

## T4 会话退出 / reclaim 动作接临时清扫（提交 04538ef）

文件：`src/agent/ag_title_prompt.uya`、`src/agent/ag_workspace_model.uya`

- [x] `agent_session_close`：`agent_worktree_reclaim_on_exit()` 之后清一次临时文件
      （交互式才打印）
- [x] `worktree action=reclaim`：`wt_reclaim_scan` 之后清临时文件，报告接在同一份 out
- [x] `make build`、`make lint-size`

## T5 文档与总验收（提交 d923db2）

- [x] `DESIGN.md` §10 补「完工清扫」小节（§10.7）
- [x] `docs/monitor-design.md` 监工协议补一条（第 8 条「清扫」）
- [x] `README.md` 「残留回收的边界」改写：三处触发 + 临时文件判据
- [x] `make build`、`make lint-size`、`make codegen-audit`、`make doc-audit`、
      `make doc-cover`（全 rc=0）
- [x] `UYA_SELFTEST_SWEEP_ONLY=1` 连跑两次 PASS、`GOAL_ONLY=1` PASS、
      `NOTIFY_ONLY=1` PASS
- [x] `make e2e-worktree` 通过（默认开 / 退出回收 / reclaim 只清垃圾 /
      非仓库 fail soft / `--no-worktree` / resume 后 finish）
- [x] 每项单独提交（T1 / T2 / T3 / T4 / T5），hash 记回本文件

## 真机取证（不是我造的、也不是自测造的）

`/tmp` 上原本积着 26 个 `uya-wf-*` 与 16 个 `uya_out_*`。跑过一轮自测
（其中 `goal complete` 走真清扫）之后两者都归 0。再做一组对照探针：

| 探针 | 结果 |
|---|---|
| `uya-wf-1799000000001/`（mtime 推到 3 h 前） | 被删（整目录） |
| `uya_out_2000000`（pid 不存在 + mtime 3 h 前） | 被删 |
| `uya-wf-1799000000002/`（刚建） | 留着 |
| `uya_out_<活 pid>`（刚建） | 留着 |

即判据在**真实 `$TMPDIR`** 上生效，而不只是在自测夹具里。

## 本轮记录

* 设计落地：`docs/cleanup-after-verify-design.md`（契约 §3 冻结，两 worker 并行按它对表）。
* 现场：30 个残留 dsh worktree（1.2 GiB，16 个已可清）、26 个 `/tmp/uya-wf-*`、
  16 个 `/tmp/uya_out_*`。
* 基线：`make build` 通过（29 s，rc=0）。
## 收工清扫（按用户的「验完就清」要求，本轮自己也照做了一遍）

* worktree：`reclaim` 清掉 16 个（干净 + 零提交 + 没人用），另清 440 个「worktree
  已没了、分支还在」的残留分支；15 个「有未提交改动 / 有未合并提交」的一个没动。
* 临时文件：本次的构建日志、对照探针、`/tmp/selftest_*` 夹具全部删掉。
* 已知遗留（**不在本次范围**，与 P164 同族但属于自测轮自己的卫生）：NOTIFY 轮的
  `selftest_claimstale_<ms>-<n>` 与 `selftest_p5/p6*` 夹具每次跑完不解自删，
  长期积在 `/tmp`；要治的话照 `tmp_rm_rf` 在对应轮次收尾加一行即可。
