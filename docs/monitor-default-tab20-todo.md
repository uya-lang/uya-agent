# 默认 Monitor + tab 新序 + 20 并行 worker todo

设计口径：[monitor-default-tab20-design.md](monitor-default-tab20-design.md)。
规则：开工前读本文件；每轮开始读、结束更新；**验收后一个任务一个提交**。

## 0. 决策

- [x] 默认模式 monitor；显式 `--plan/--chat/--build` 覆盖
- [x] tab：monitor → chat → build → plan → monitor
- [x] `DELEG_MAX=20`；`SEC_MONITOR` 要求尽量并行、最多 20
- [x] `MODE_*` 数值不变；`VIEW_AG_MAX=4` 不变
- [x] worker 不碰 build/ 与 git；监工串行编译、验收、整合、提交

## 1. 任务与状态

- [x] A：默认模式（agent 侧 + UI 端口 + 非 TUI 自测 + e2e 夹具）→ `7dad3c0`
- [x] B：tab 新序 + TUI 自测/帮助串 + TUI 侧默认 → `930bf26`
- [x] C：`DELEG_MAX=20` + `SEC_MONITOR` 并行要求 + worker 自测 → `fe13cbb`
- [x] 串行整合 A/B/C（一次一个来源）后重跑全量验收
- [x] D：文档同步（README / README.en / DESIGN / monitor docs / promo）→ `28a0204`
- [x] E：残留旧模式文案清理（并入相关任务提交）
- [x] F：`e2e-mode-restore` 夹具改记录 chat（并入 A 的提交）
- [x] 逐任务提交（监工唯一提交者，hash 记回本文件）
- [x] 收口：todo 全部 completed、无 in_progress，汇报证据

## 2. 验收记录

- 并行派发 6 个自包含任务（A/B/C/D 首轮，E 文案收口，F e2e 夹具修复）；
  文件归属互不重叠，worker 只跑 `make lint-size` 且不碰 git / build 目录。
- `make build`：通过（含 `link-audit`：无 PT_INTERP、无 NEEDED，真静态）。
- `make lint-size`：通过（本次改动的 23 个文件满足 AGENTS.md 三条指标）。
- `./build/uya-agent --selftest`（清宿主 `UYA_AGENT_*`）：`SELFTEST PASS`，
  0 FAIL；含 `mode-truth`、`tui-*` 四态轮、`monitor-gate`、`bg-notify-cap`。
- `make e2e-mode-restore`：通过（恢复 chat 记录→跟随；旧日志补写 monitor）。
  首次失败是夹具记录 monitor 与默认同值导致「无需切换」；F 改为记录 chat
  后通过，行为判据更强。
- `make e2e-config-flags`：通过（清宿主 `UYA_AGENT_*` 后）。未清环境时
  会红在既有的 `--no-dsh-config` 断言（宿主 env 优先），与本改动无关。
- `make doc-audit`：通过（无冲突标记）。
- 提交按任务串行：A `7dad3c0`、B `930bf26`、C `fe13cbb`、文档见下一条提交；
  每个提交只暂存该任务路径，提交前逐条审阅 `git status`。文档提交 `28a0204`。

## 3. 风险 / 阻塞

1. 默认 monitor 可能让依赖默认 chat 的既有轮次转红：逐条定位，只改前提。
   实际只碰到 `e2e-mode-restore` 的夹具，已按上面的口径修复。
2. 并行 worker 共用 build/：worker 不编译、不碰 git；监工串行验收。
3. DELEG_MAX 放大后自测无 4 槽硬编码假设；`VIEW_AG_MAX=4` 保持展示口径。
4. 本机 `/tmp` 为 32G tmpfs 且写满，编译偶发失败；用 `TMPDIR=$PWD/build/tmp`
   重跑即过，与代码改动无关。
