# 子代理面板实时输出 todo

设计：`docs/subagent-live-panel-design.md`、
`docs/tui-empty-input-title-design.md`、
`docs/tui-status-session-id-design.md`、
`docs/status-token-include-subagents-design.md`、
`docs/watch-overlay-main-agent-render-design.md`。
规则：开工读本文件；一项一验收；验收后才提交（worker 不碰 git）。

## 任务

- [x] 1. 每槽位实时输出的取数：从子代理会话日志尾部读事件，经
      `watch_render_event` 取最后一条可显示行，写入 `DelegTable`
      的预览字段；节流 1 Hz、有界 32 KB、ralph 按轮定位。
- [x] 2. 面板渲染：`view_ag_draw_window` 用实时文本作预览（贴尾 +
      前置 `…` 不动锚）；无输出退回提示词；终态清空。
- [x] 3. 自测：`st_view_watch` 的 `PANEL_ONLY` 轮含来源切换 / 贴尾裁剪 +
      边框对齐 / 回退 / 终态 / 零偏移哨兵 / 超窗口增量断言。
- [x] 4. 空输入框显示会话标题；TUI `/status` 浮层补 session id。
- [x] 5. 底部 `ctx N%` 计入子代理 token（`dtok_*` 增量读 worker 日志），
      `/status` 与压缩门控仍走原 `agent_ctx_used()`。
- [x] 6. `/watch` 浮层和非 TUI CLI 共用 `watch_render_event_w`：思考按
      主代理 ✻ 贴尾行、正文走 mdview 排版、工具走主代理卡片；原有
      跟随 / 上滚 / 增量 / 终态断言继续通过。
- [x] 7. `deleg.uya` 超限的实时取数块迁到 `view.uya`，两文件均 <2000 行，
      导出接口不变。
- [x] 8. 验收与提交：每项验收后由监工审阅 `git status`、只暂存该批路径、
      一次提交。

## 验收证据

- 批 1（面板实时输出）：`c913ef8`。worker 四条测试全 PASS；监工复核
  修掉「零偏移哨兵」边角后 sub-4 复跑 `make build` / `make lint-size` /
  `make panel-selftest` / `make tui-selftest` 全 PASS。
- 批 2（空输入标题 + `/status` session id）：`44a4462`。worker
  `make lint-size` / `make check` PASS；监工复核 diff。
- 批 3（底部 token 含子代理）：`ae85e88`。worker `make lint-size` /
  全量 `uya check` PASS；监工复核 diff。集成时暴露半行夹具切片长度
  误写（`ptr[a:b]` 第二参是长度），`75eb5f1` 修正后 stats-context
  恢复全绿，期望值未放宽。
- 批 4（`/watch` 同款渲染）：`840045c`，PTY 驱动文案对齐 `c558002`。
  worker `make check` / `make lint-size` PASS；监工复核 diff 与
  TUI/CLI 共用渲染入口；`watch-render` / `watch-poll` selftest PASS。
- 批 5（模块拆分）：`6a53c3a`。`deleg.uya` 1898 行、`view.uya`
  1942 行，`make check` / `make lint-size` PASS。
- 最终串行验收（全部改动落地后）：`make build` PASS；
  `make lint-size` PASS；`make tui-selftest` → `SELFTEST TUI PASS`；
  `make panel-selftest` → `SELFTEST PANEL PASS`；
  全量 `env -u UYA_AGENT_API -u UYA_AGENT_BASE_URL ./build/uya-agent
  --selftest` 中 `stats-context` / `watch-render` / `watch-poll` 均 ok，
  唯一 FAIL 是既有且与本改动无关的 `web-childcfg`（汇总项 q7）。
  `python3 -m py_compile testdata/pty_drive_watch.py` PASS。

## 记录

- 五项需求按「设计定稿 → worker 写码 → 监工串行验收提交」推进；
  worker 只在文件所有权不重叠时并行，且一律不跑 git。
- 用户确认「和主代理一样」指 `/watch` 弹窗的同款渲染，并且**非 TUI
  的 CLI/滚动模式输出也要统一**：同一份 `watch_render_event_w`，
  TUI 浮层与 CLI 打印共用，不搞两套。
