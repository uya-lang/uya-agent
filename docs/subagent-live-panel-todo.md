# 子代理面板实时输出 todo

设计：`docs/subagent-live-panel-design.md`。
规则：开工读本文件；一项一验收；验收后才提交（worker 不碰 git）。

## 任务

- [ ] 1. 每槽位实时输出的取数：从子代理会话日志尾部读事件，经
      `watch_render_event` 取最后一条可显示行，写入 `DelegTable`
      的预览字段；节流 1 Hz、有界 32 KB、ralph 按轮定位。
- [ ] 2. 面板渲染：`view_agents_text` 改用实时文本作预览（贴尾 +
      前置 `…` 不动锚）；无输出退回提示词；终态清空。
- [ ] 3. 自测：`st_view_watch` 的 `PANEL_ONLY` 轮加四条断言
      （来源切换 / 贴尾裁剪 + 边框对齐 / 回退 / 终态）。
- [ ] 4. 验收与提交：`make build`、`make lint-size`、
      `make panel-selftest`（必要时 `make tui-selftest`）通过后，
      监工审阅 `git status` 只暂存本任务路径，一次提交。

## 验收证据（做完填）

- build / lint-size：
- panel-selftest：
- 提交 hash：

## 记录

- 本轮：设计定稿，按「主代理思考行同款贴尾滚动」口径派 worker 实现。
- 第二个需求（空输入框默认显示标题）另见
  `docs/tui-empty-input-title-design.md`；第三个需求（TUI `/status` 浮层补
  session id）另见 `docs/tui-status-session-id-design.md`；第四个需求
  （底部状态栏 token 统计含子代理）另见
  `docs/status-token-include-subagents-design.md`。四项**串行**派发：
  第一批面板/取数、第二批两项 TUI 改动、第三批 token 聚合**并行写代码**
  （文件所有权互不重叠），但**验收与提交串行**（worker 不跑 `make build`
  / selftest，共享 build/uyacache 会撞车；监工逐个复核后提交）。第四批
  `/watch` 浮层同款渲染排在第一批之后（`src/term/watch.uya` 有重叠）。
  用户已确认「和主代理一样」指的是 `/watch` 弹窗的同款渲染，且**非 TUI
  的 CLI/滚动模式输出也要统一**（同一份渲染实现，不搞两套）。
