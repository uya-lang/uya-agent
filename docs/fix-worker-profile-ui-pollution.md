# 修复：供应商显示中途会变（worker profile 污染父进程界面/会话）

## 症状

TUI 信息行的「模型 · 提供方（· 强度）」段（`src/term/tui/screen.uya`
`tui_draw_info_row`，状态存 `src/term/tui/status.uya` 的 `g_tui_model` /
`g_tui_provider` / `g_tui_effort`）在会话**中途**自己变了，用户没有敲过
`/model`、`/effort`，而且变完不再回来。

## 根因

派发带 `profile=` 的子代理时，worker 配置是在**父进程内**准备的：

- `deleg_tool_subagent` / ralph 那条路（`src/agent/deleg.uya` 行 1643、2111）
  调 `deleg_profile_cfg()`（行 1581）；
- `deleg_profile_cfg` 先 `deleg_clone_cfg(src, dst, …)`，然后对 **dst** 调
  `agent_model_apply(dst, w.provider, …, "worker-profile", false)`（行 1595）
  与 `agent_effort_apply(dst, w.effort, …)`（行 1606）。

而这两个 apply 收口（`src/agent/ag_workspace_model.uya` 行 1271 / 1350）
**无条件**调用 `agent_model_refresh_ui(cfg)`（行 1542），后者直接写
`tui_set_model` / `tui_set_effort` 的**全局**状态。于是父进程信息行被换成
worker 那家 profile 的模型/提供方/强度。

同一类污染还有第二处：`agent_model_apply` / `agent_effort_apply` 都会调
`agent_model_log(cfg, src)`（行 1267 / 1335），它往**父进程**的 `g_sess`
追加 `session/model` 事件，并把索引里的 `g_sess.model` 改写成 worker 的
模型（行 1506-1536）——`/sessions` 也会跟着显示错的模型。

## 修复设计

最小收口，给「克隆出来的 worker cfg」打标：

1. `Config`（`src/agent/ag_config.uya` 行 ~118）加字段
   `worker_cfg: bool`，`cfg_default()` 初始化为 false。
2. `deleg_clone_cfg()`（`src/agent/deleg.uya` 行 805）设
   `dst.worker_cfg = true` —— 这是所有父进程内 worker cfg 副本的唯一漏斗；
   apply 发生在克隆**之后**，标记已就位。
3. `agent_model_refresh_ui(cfg)`：`cfg.worker_cfg` 为真时整个跳过
   （不碰 `tui_set_model` / `tui_set_effort` / `tui_mark_dirty`）。
4. `agent_model_log(cfg, src)`：同样在入口判 `cfg.worker_cfg` 直接 return
   （会话记录属于父会话，worker 路线不是人的路线）。
5. 子进程不受影响：worker 子进程是独立进程、由 env/argv 重建自己的 cfg，
   `worker_cfg` 不会（也不该）跨进程传播；子进程自己的信息行照常刷新。

不改的部分：`agent_route_apply` / `agent_ctxwin_settle` /
`agent_maxtokens_settle` / `agent_vision_settle` 仍作用在 dst 上 —— worker
拿到的路线本来就该来自 profile，这是对的；坏的只是「写父进程的全局显示与
会话日志」。

## 回归判据（加进 `make selftest`）

1. `src/term/tui/status.uya` 加只读 getter（仿 `tui_bg_text` 的模式，
   带函数头注释，doc-cover 会查）：`tui_state_model()` /
   `tui_state_provider()` / `tui_state_effort()` 返回 `&const Buf`。
2. 扩展 `src/selftest/st_tasks_ws.uya` 已有的 `deleg_profile_cfg` 一节
   （行 ~2843 附近）：
   - 先 `tui_state_init("父模型", "父提供方", …)` + `tui_set_effort(父档)`；
   - 调 `deleg_profile_cfg` 选一个提供方/模型/档位都不同的 profile；
   - 断言：dst 的 provider/model/effort **变了**（apply 仍生效）；
   - 断言：三个 getter **没变**（父信息行不再被污染）。
3. 会话日志半边：若测试现场开了 `g_sess.save`，再断 profile apply 之后
   `g_sess.model` 仍是父模型（若 harness 不便开 save，至少覆盖信息行那条，
   并把 save 场景记进注释）。

## 验收命令（CODING.md §5）

```bash
rm -rf build && make build
make check
make lint-size
make selftest          # 至少跑 model-selftest + tasks 域，最终要整轮 selftest
```

## 涉及文件

- `src/agent/ag_config.uya`（Config 字段 + cfg_default）
- `src/agent/deleg.uya`（deleg_clone_cfg 打标）
- `src/agent/ag_workspace_model.uya`（refresh_ui / model_log 两处守卫）
- `src/term/tui/status.uya`（测试用 getter）
- `src/selftest/st_tasks_ws.uya`（回归断言）
- 如需：DESIGN.md 踩坑条目一条（全局显示状态被 worker cfg 副本改写）
