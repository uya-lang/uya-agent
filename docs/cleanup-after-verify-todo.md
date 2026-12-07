# 完工清扫 实现 todo

设计口径见 [cleanup-after-verify-design.md](cleanup-after-verify-design.md)。

规则：开工前读本文件；每完成一项勾掉；**验收后提交**（监工唯一提交者）；
收工前更新状态。

## T1 临时文件清扫核心 + workflow 泄漏从源头堵

文件：`src/vcs/tmpsweep.uya`（新）、`src/agent/workflow.uya`、`Makefile`

- [ ] `tmp_rm_rf` / `tmp_sweep_scan` / `tmp_sweep_run` 按契约实现
- [ ] 判据：`uya-wf-<digits>/` 1 h、`uya_out_<pid>` 死 pid + 10 min、别的名字不碰
- [ ] `workflow` 跑完（含早期失败路径）删掉 `/tmp/uya-wf-<ms>`
- [ ] `Makefile` `SRC` 登记 `src/vcs/tmpsweep.uya`
- [ ] 文件头四行 + 每个 `fn` 上方一行注释（`make doc-cover`）
- [ ] `make build`、`make lint-size`、`make doc-cover`

验收：`/tmp` 上手工造 4 类夹具跑真实二进制？—— 本轮用 T3 的自测覆盖；
T1 只要求编译通过 + 判据代码可读。

## T2 agent 层清扫入口 + goal/deleg 接线

文件：`src/agent/ag_sweep.uya`（新）、`src/agent/goal.uya`、
`src/agent/deleg.uya`、`Makefile`

- [ ] `ag_sweep_after_verify(cfg, out)`：子代理直接返回；仓库来自
      `wt_state()` 否则 `wt_repo_of(cfg.workspace)`；`wt_reclaim_scan` +
      `tmp_sweep_run`；真的清了才追加**一行** `cleanup: ...`
- [ ] `ag_sweep_on_worker_settle()`：根会话 + 无 RUNNING worker +
      台账 `last_bash_seq > last_write_seq` + 5 min 节流 → 静默清扫
- [ ] `goal.uya` complete 分支 `goal_save` 成功后调 `ag_sweep_after_verify`
- [ ] `deleg.uya` `deleg_settled` 末尾调 `ag_sweep_on_worker_settle`
- [ ] `Makefile` `SRC` 登记 `src/agent/ag_sweep.uya`
- [ ] `make build`、`make lint-size`、`make doc-cover`

## T3 自测轮 st_sweep

文件：`src/selftest/st_sweep.uya`（新）、`src/selftest/selftest.uya`、`Makefile`

- [ ] `sweep_round(tag)`：`tmp_sweep_scan` 五类判据矩阵（删除 2 / 保留 4）
- [ ] `tmp_rm_rf` 幂等 + 嵌套删除
- [ ] `ag_sweep_after_verify`：子代理不动；根会话清夹具并追加恰好一行
- [ ] `UYA_SELFTEST_SWEEP_ONLY=1` 调试入口 + GOAL 轮一并跑到
- [ ] `Makefile` `SRC` 登记
- [ ] `UYA_SELFTEST_SWEEP_ONLY=1` 连跑两次 PASS

## T4 会话退出 / reclaim 动作接临时清扫

文件：`src/agent/ag_title_prompt.uya`、`src/agent/ag_workspace_model.uya`

- [ ] `agent_session_close`：`agent_worktree_reclaim_on_exit()` 之后清一次临时文件
      （交互式才打印）
- [ ] `worktree action=reclaim`：`wt_reclaim_scan` 之后清临时文件，报告接在同一份 out
- [ ] `make build`、`make lint-size`

## T5 文档与总验收

- [ ] `DESIGN.md` §10 补「完工清扫」小节
- [ ] `docs/monitor-design.md` 监工协议补一条
- [ ] `make build`、`make lint-size`、`make codegen-audit`、`make doc-audit`、
      `make doc-cover`
- [ ] `UYA_SELFTEST_SWEEP_ONLY=1` / `GOAL_ONLY=1` / `NOTIFY_ONLY=1` 各连跑两次
- [ ] `make e2e-worktree`
- [ ] 每项单独提交（T1 / T2 / T3 / T4 / T5），hash 记回本文件

## 本轮记录

* 设计落地：`docs/cleanup-after-verify-design.md`（契约 §3 冻结，两 worker 并行按它对表）。
* 现场：30 个残留 dsh worktree（1.2 GiB，16 个已可清）、26 个 `/tmp/uya-wf-*`、
  16 个 `/tmp/uya_out_*`。
* 基线：`make build` 通过（29 s，rc=0）。