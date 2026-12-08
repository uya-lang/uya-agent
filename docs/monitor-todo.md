# Monitor 实现 todo

状态：P0-a 文档已提交；P0-b 已提交（f54f028）；
P1 已提交（889780a）；P2 已提交（662971a）；P3 已提交（8d870d1）；
P4 已提交（4885b23）；P5 已提交（485556e）；P6 已提交（a5468ac）；
P7 设计完成（v2 实现留后）；横切收口（22aaa79 修闸门崩溃 +
726c21c 接线）；全量 selftest PASS；P8 评审修复已提交（62d7676）；
P9（监工不写代码 / 合并串行）已实现并验收（本轮提交）。
规则：开工前读本文件；每完成一项就勾掉；**验收后提交**；
收工前更新状态。
设计口径见 [monitor-design.md](monitor-design.md)。

* **默认 monitor + 新 tab 序 + 20 槽**（本次变更）：新会话默认 monitor（显式
  `--plan` / `--chat` / `--build` 仍覆盖，`--monitor` 保留）；tab 轮转
  monitor → chat → build → plan → monitor；`DELEG_MAX=20`，monitor 提示词
  要求独立任务尽量并行、最多 20 个 worker。设计见
  [monitor-default-tab20-design.md](monitor-default-tab20-design.md)。
  §0 以下与 P0–P9 的条目都是当时的历史验收记录，按原样保留。

## 0. 已定决策

- [x] 名字：monitor（显示 Monitor）
- [x] 权限：同 build，但**代码文件不可写**（文档 / 设计 / todo 放行）
- [x] P139：monitor 写闸门 —— `write` / `edit` 拒非文档路径，代码
  一律派 worker；`bash` 不拦，提示词禁止绕行
- [x] 合并只由监工做，而且**串行**（一次一个来源）；worker 不碰
  git（commit / merge / rebase / cherry-pick / stash 都不许）
- [x] tab：build 后面加一档
- [x] 入口：显式 --monitor / /monitor；默认仍 chat
- [x] 建 goal 时提示一句
- [x] 持久 worker：只做「优雅退出 detach + 回来认领」
- [x] 外部 CLI：本期只出设计与计划，v2 实现
- [x] 先做 P0（标题 bug + 文档）
- [x] 监工协议：设计 / todo 文档先行
- [x] 每完成一项任务提交一次（验收后、监工唯一提交者）

## 提交协议

- [ ] 任务 = todo 一行，验收通过才提交
- [ ] 一个任务一个 commit；不捆、不补
- [ ] 提交前 `git status` 审阅，只暂存本任务路径
- [ ] 提交信息：任务 + 验收证据 + goal/轮次
- [ ] hash 记回 todo / 台账
- [ ] 失败 / 部分完成不提交
- [ ] worker 只在报告里给 `COMMIT:` 建议，不碰 git
- [ ] 提交失败（hook / 冲突 / 索引锁）算任务未完成
- [ ] 别人的改动自动整合（stash / merge / rebase / fetch）
- [ ] 整合后重跑验收
- [ ] 只有冲突 / 验收失败 / 权限 / 破坏性操作才问人

## P0-a 文档与评审

- [x] `docs/monitor-design.md`
- [x] `docs/monitor-todo.md`（本文件）
- [x] 按用户评审意见修订
- [x] `make lint-size` 通过
- [x] P0-a 文档提交（只暂存 `docs/`）

## P0-b 标题 bug（已实现）

文件：`src/term/tty.uya`、`src/agent/ag_config.uya`、
`src/agent/deleg.uya`、相关 selftest。

- [x] `g_title_owner_pid` 变量（tty.uya 已加）
- [x] `tty_title_begin` 记 owner pid
- [x] `tty_title_set` / `tty_title_end` 加 pid 守卫
- [x] `tty_title_detach()`（只清状态，不写 ESC[23t）
- [x] `deleg_child_main()` 在 `tui_child_detach()` 后调用
- [x] 基标题折叠 `session-*` worktree（`pm_main_worktree_into`）
- [x] 单测 `tty_title_detach` + owner 守卫（fork 子进程）
- [x] PTY：子进程不准写父标题（`tui-selftest` 通过）
- [x] `make build`、`make lint-size`
- [x] `e2e-title`、`e2e-title-auto`、`tui-selftest`
- [x] P0-b 标题修复提交（`f54f028`）

验收：起子代理后标题不变；普通目录基标题不变；`--resume`
后人的标题仍钉住。

## P1 Monitor 模式壳

文件：`src/agent/plan.uya`、`src/term/tui/status.uya`、
`src/agent/prompt.uya`、`src/agent/ag_title_prompt.uya`、
`src/agent/ag_interactive_tasks.uya`、goal 提示。

- [x] `MODE_MONITOR = 3`；known / label / name
- [x] `mode_blocks_write` 只挡 plan / chat
- [x] `--monitor` / `/monitor`；优先级 plan > chat > monitor > build
- [x] `tui_mode_next` 加 monitor（build 后）
- [x] `SEC_MONITOR` + runtime context 互斥分支
- [x] monitor 下自动起标题：**已有标题**时关闭（标题归监工）；**没有标题**时
      仍跑一次兜底 —— 否则默认 monitor 的新会话不进 `/sessions`
- [x] `create_goal` / `/goal` 成功后的提示
- [x] 帮助文本 / 模式表格
- [x] 测试：`st_responses` 模式状态机、`tuis_core` tab、
      `tuis_title_ask` tab 一圈、`tuis_exit_cmd` 帮助串、`st_goal_*` 提示

验收：tab 四档循环；monitor 可写；prompt 只出现一段模式句。
已过：`make build`、`make lint-size`、`make tui-selftest`、
`UYA_SELFTEST_RSN_ONLY=1`、`UYA_SELFTEST_GOAL_ONLY=1`。

## P2 事件通知加固

文件：`src/agent/ag_worktree.uya`（goal 驱动）、
`src/agent/deleg.uya`、`src/agent/prompt.uya`。

- [x] `agent_goal_drive` 在 monitor + worker 在跑时让路
- [x] 新 worker kind 一律走 `deleg_settled`（审计 + 不变量注释）
- ↪ resume 补发挪到 P6（依赖 detached 注册表；P6「补发通知」一条）
- [x] 提示词与工具描述写明「不轮询」
- [x] monitor 下报告尾部上限（1024 B；job 仍 2048 B）
- [x] 测试：mock worker 完成事件、空闲唤醒、goal 让路（K13）

验收：派发后监工结束回合；worker 完成后自动开一轮，
监工不需要 `subagent_output` 轮询。
已过：`make build`、`make lint-size`、`UYA_SELFTEST_TASKS_ONLY=1`、
`UYA_SELFTEST_NOTIFY_ONLY=1`。

## P3 同二进制 model profile

文件：`src/agent/deleg.uya`、`src/agent/ag_tools_schema.uya`、
`src/session/dshcfg.uya` / `modelx.uya`、`prompt.uya`。

- [x] `uya-agent.workers.<name>` 配置段
- [x] `subagent` / `ralph` 的 `profile` 可选参数
- [x] 用现有模型 / 供应商解析覆盖 clone 后的 cfg
- [x] base_url / key / api_style 同源（踩坑 96；目录外 profile 拒绝）
- [x] runtime context 列出 self profile（外部默认不列）
- [x] 报告尾注契约（STATUS/CHANGED/VERIFIED/REMAINING）
- [x] 测试：profile 解析、模型路线、报告上限

验收：同一二进制按 profile 换模型；外部 CLI 默认关。
已过：`make build`、`make lint-size`、`UYA_SELFTEST_SESS_ONLY=1`、
`UYA_SELFTEST_RSN_ONLY=1`、`UYA_SELFTEST_NOTIFY_ONLY=1`。
- [ ] 工具条数仍是 31

验收：同一个 `subagent` 能指定另一个模型并正常返回；
未知 profile 报错并列出可用项。

## P4 长目标监督

文件：`src/agent/goal.uya`、`src/agent/ag_request_stream.uya`、
`src/agent/ag_bg_notes.uya`、新 ledger 投影。

- [x] 会话事件投影台账（v1：聚合计数 + 末次改动/命令序号；
      逐轮 5 轮摘要留 v2）
- [x] 完成闸门：worker / 验收 / todo / evidence
- [x] 每回合最多 2 次提醒（证据与在跑 worker 仍硬拒）
- [x] 停滞 3 轮的摘要（与 P122 分开）
- [x] `update_goal` 的 `evidence`（monitor 下必填）
- [x] 测试：跨轮锚点、闸门四条、停滞

验收：重启后仍能判「最后改动之后验过没有」；
`g_exec` 每回合清零不再影响闸门。
已过：`make build`、`make lint-size`、`UYA_SELFTEST_TASKS_ONLY=1`。

## P5 worker 目录 + /msg

文件：`src/agent/deleg.uya`、`src/agent/ag_worktree.uya`、
`src/agent/ag_interactive_tasks.uya`、TUI 命令表。

- [x] `<session dir>/workers/sub-N/{inbox,result}`
- [x] 子进程 step 边界领取 inbox
- [x] `/msg sub-N text`：运行中排队 / 空闲续跑
- [x] 回执写明「排队到下一步边界」
- [x] 裸 `/msg` 打印清单（不开新浮层）
- [x] 人工消息进 worker 日志
- [x] 测试：运行中投递、边界领取（空闲续跑与长 bash 延迟
      共用同一条代码路径，自测不 fork 真 worker）

验收：不打断 worker 也能给它补一句话；空闲后能续跑。
已过：`make build`、`make lint-size`、`UYA_SELFTEST_NOTIFY_ONLY=1`。

## P6 持久 worker（detach + 认领）

文件：`src/agent/deleg.uya`、`src/agent/ag_title_prompt.uya`、
`src/agent/ag_worktree.uya`、`src/session/*`。

- [x] 只在进程退出路径 detach（`/new` / `/resume` 仍收）
- [x] 父会话日志 `subagent/start|end|detach`
- [x] `--resume` 重放注册表，`next_id` 续号
- [x] `result` 原子写；EPIPE 不致命
- [x] 探活：pid + starttime；同 sid 单写者
- [x] 补发通知（完成 / 仍在跑）
- [x] 退出提示「N 个 worker 已 detach」
- [x] 测试：优雅退出 / resume 认领 / 结果补发（失败路径与
      二次 spawn 走同一条扫描路径）

验收：主 agent 退出后 worker 不被杀；`--resume` 能看到、
能 `/msg`、能 `/stop`，且不会写坏同一个 sid 的日志。
已过：`make build`、`make lint-size`、`UYA_SELFTEST_NOTIFY_ONLY=1`、
`UYA_SELFTEST_SESS_ONLY=1`。
实现口径：detach 的 worker 直接占用 4 个活槽位（spawn 上限就是
4，退出时最多 4 个，不需要另开 16 条注册表）；`result` 缺失时
补发通知按「没有输出」处理（不额外折 worker 日志）。

## P7 外部 CLI（v2，本期只设计）

- [x] 设计文档 §6.2

以下留 v2（本期范围只到设计；`--allow-external-workers`
默认关、read-only 禁用的口径已写在设计 §6.2）：
- [ ] 选一个 CLI 做适配器（默认关）
- [ ] `--allow-external-workers` + read-only 禁用
- [ ] prompt / out / JSON 解析 / 超时 / 非零退出
- [ ] fake CLI fixture 测试
- [ ] 文档：安全边界与默认关闭

## P8 评审修复（监工模式）

- [x] **子代理进程强制 build 模式**：fork 会复制 `g_plan.mode`，原来 worker
  会拿到 SEC_MONITOR（「别自己改文件、你才是唯一提交者」），与任务冲突；
  `deleg_child_main` 显式 `mode_set(MODE_BUILD)`，`deleg_clone_cfg` 清
  `monitor` 并深拷 `workers`（孙代理的 `profile=` 才能用）。
- [x] **认领 worker 的退出结算**：它不是本进程的子进程，`waitpid` 只回
  ECHILD，旧实现永远停在 RUNNING（通知不发、`/msg` 排进死人的 inbox、
  monitor 的 goal 驱动器一直让路）。`deleg_check` 对 `fd < 0` 的 RUNNING
  槽按 pid + starttime 探活，退出后读 result 并 `deleg_settled`。
- [x] **重放去重 / next_id**：已有 `subagent/end` 的 id 不再因旧 detach
  重放（否则每次 `--resume` 补发一条旧完成通知）；`next_id` 按
  `start|end|detach` 所有事件取最大（只看 detach 会倒退、复用旧
  `workers/sub-N` 目录）。
- [x] **杀进程前验 starttime**：`/stop`、`deleg_free`、abort 对认领来的
  pid 先确认还是同一个进程，防 pid 复用误杀无关进程树。
- [x] **`--no-save` 的 detach**：没有会话日志就写不了 detach 事件，改为
  直接收树并打印「session is not saved」，不再假承诺 `--resume` 可认领。
- [x] **result 缺失回退**：读 worker 自己会话日志的最后一条 assistant
  正文（设计 §10.4 的兜底），不再一律按「没有输出」。
- [x] **事件字段**：`sid/dir/label/watch_base` 走 `jw_str_into` 转义
  （Windows 路径反斜杠）；事件补 `kind/label/watch_base/round_hint`，
  ralph 认领不再被当成普通 sub、`/watch` 能定位当前轮。
- [x] **拆文件**：持久化（事件 / 探活 / detach / 认领）搬到
  `src/agent/deleg_persist.uya`；`deleg.uya` 1862 行回到 2000 以内。
- [x] **自测**：`worker-claim-settle`（认领后退出）、
  `worker-resume-dedup`（end 去重 + next_id）、`worker-kill-guard`
  （starttime 不误杀）、`worker-nosave`（no-save 收树）。
- [x] 文档 + 全量验收 + 提交：DESIGN §9.1、monitor-design §10.2–10.5
  已同步；`make build`、`make lint-size`、
  `UYA_SELFTEST_NOTIFY_ONLY=1`、全量 `--selftest`（清掉宿主
  `UYA_AGENT_*`）SELFTEST PASS、0 FAIL；代码提交 62d7676。

## P9 监工不写代码（P139）

- [x] `plan.uya`：`monitor_on()`；`mode_blocks_write()` 的语义注释
  改成「plan / chat 全拒；monitor 是路径级闸门」。
- [x] `fsx.uya`：`fs_doc_path()` 白名单（`docs/` + `.md` /
  `.markdown` / `.txt` / `.rst` / `.adoc`，ASCII 大小写不敏感）；
  `write` / `edit` 在 monitor 下拒非文档路径，拒绝串指向派 worker，
  并写明不许用 bash 绕行。
- [x] `prompt.uya`：`SEC_MONITOR` 写死「monitor 不写代码」；运行时
  上下文同一句；硬口径注释补到六条。
- [x] `deleg.uya`：monitor 下 worker 报告尾注补「不碰 git（commit /
  merge / rebase / cherry-pick / stash）」。
- [x] 合并纪律：整合与提交只由监工做，**串行**、一次一个来源；
  并行 worker 只报 `COMMIT:` 建议。
- [x] 自测：`monitor-gate`（build 能写 / monitor 拒代码 / 文档放行 /
  edit 同口径）+ 真值表、运行时上下文与 `SEC_MONITOR` 断言。
- [x] 文档：monitor-design §1/§2/§4.1/§5.1–5.3/§6.3/§12、DESIGN
  §7.4/§9.1、README、本文件。
- [x] 验收：`make build`、`make lint-size` 通过；
  `UYA_SELFTEST_PERM_ONLY=1 UYA_BIN=./uya/bin/uya ./build/uya-agent
  --selftest` → `SELFTEST PERM PASS`（含 `selftest[monitor-gate]`），
  连跑两次都 PASS。

## 横切

- [x] `DESIGN.md`：§9.1 / §9.3 / §11.7 / §15.2
- [x] `README.md`：模式表、`--monitor`、`/msg`
- [x] 帮助文本与 `--print-config`
- [x] 每个改动跑 `make lint-size`
- [x] 合并前 `make selftest`（或按阶段跑对应 e2e）——
  全量 `./build/uya-agent --selftest` PASS；宿主里带着
  `UYA_AGENT_API=openai-completions` 等环境变量时，`api-negotiate` /
  `web-childcfg` 两个既有轮次会因 env 优先而红，清掉这些变量即 PASS
  （与本功能无关，不是本次引入的）。
- [x] 不新增工具（`profile` 是参数）；工具序列表不动
- [x] 每个阶段结束至少一个提交；跨阶段不混

## 监工协议（写进 SEC_MONITOR）

- [x] 非平凡目标先写设计 + todo，再派发
- [x] 每轮开始读 todo，结束更新
- [x] 验收判据变化先改文档
- [x] worker 任务自包含（目标/边界/验收/报告）
- [x] 不轮询；等 `bg_notes` 事件
- [x] 没有证据不报完成；`complete` 带 evidence
- [x] 监工不写代码（write/edit 拒非文档路径），只写文档与清单
- [x] 合并与提交只由监工做且串行；worker 不碰 git

## 风险 / 阻塞

1. P127 的「退出即收」与 detach 相反：只做优雅退出，
   崩溃孤儿不承诺；退出必须提示，resume 必须重放。
2. `g_exec.accept_step` 每回合清零：跨轮闸门不能用它。
3. 没有 flock：pid + starttime 是保守近似；活着就不 respawn。
4. 外部 CLI 绕过 access / sandbox：v2 默认关，read-only 禁。
5. `--print` 没有空闲检查点：Monitor 只在 TUI / REPL 成立。
6. 同 sid 并发写会坏日志：认领 / 续跑前必须探活。

## 本轮记录

- 设计文档与 todo 文档落地。
- 新增口径：每完成一项任务提交一次（设计 §5.1 / 提交协议）。
- 新增口径：别人的改动自动整合，阻塞才问人（设计 §5.2）。
- P0-b 代码完成：owner pid 守卫 + `tty_title_detach()` + 子代理调用 +
  `session-*` 基标题折叠；`make build` / `make lint-size` /
  `title-format` 轮通过。
- P0-b 提交 `f54f028`；验收补齐：`title-cmd`、`e2e-title`、
  `e2e-title-auto`、`tui-selftest`（含 `tty-title-pty`）全过。
- P1 代码完成：`MODE_MONITOR` / 四档 tab / `--monitor` / `/monitor` /
  `SEC_MONITOR` + runtime context 互斥 / monitor 下关自动标题 /
  `create_goal` 与 `/goal` 提示；测试补齐。
- P1 验收：`make build`、`make lint-size`、`make tui-selftest`
  （`tui-plan` 的 tab 一圈改四下）、`UYA_SELFTEST_RSN_ONLY=1`、
  `UYA_SELFTEST_GOAL_ONLY=1` 全过。
- P1 提交 `889780a`（17 文件）。
- P2 代码完成：monitor + worker 在跑时 goal 驱动器让路；完成通知仍只由
  `deleg_settled` 产生；`subagent_output` 描述写明不轮询；monitor 下通知
  尾部收到 1024 B（job 保持 2048 B）；K13 让路测试。
- P2 验收：`make build`、`make lint-size`、`UYA_SELFTEST_TASKS_ONLY=1`、
  `UYA_SELFTEST_NOTIFY_ONLY=1` 全过；resume 补发在 P6 做。
- P2 提交 `662971a`（6 文件）。
- P3 代码完成：`uya-agent.workers.<name>` 解析（kind=model / exec 默认关）；
  `subagent`、`subagent_fork`、`ralph` 的 `profile` 参数；用模型目录
  覆盖 provider/model/effort（目录外拒绝，避免端点/密钥错配）；monitor
  runtime context 列 profile；monitor 下 worker prompt 自动附报告尾注。
- P3 验收：`make build`、`make lint-size`、`SESS` / `RSN` / `NOTIFY`
  三轮全过（含 workers 解析、runtime context、unknown/exec 拒绝）。
- P3 提交 `8d870d1`（10 文件）。
- P4 代码完成：`goal.uya` 台账投影（writes/bash/bg/todo + 末次序号）、
  停滞 3 轮摘要、monitor 完成闸门（证据必填硬拒；worker 在跑硬拒；
  验收 / todo / 未提交 2 次提醒后 warning 放行）。
- P4 验收：`make build`、`make lint-size`、`UYA_SELFTEST_TASKS_ONLY=1`
  （K14 / K14e / K15）。
- P4 提交 `4885b23`（4 文件）。
- P5 代码完成：worker 目录 `<父会话目录>/workers/sub-N`（inbox/result）；
  子进程 step 边界 rename 领取 inbox 并进历史/日志；`/msg` 运行中排队、
  空闲同 sid 续跑、裸命令清单；TUI 与滚动两条命令面。
- P5 验收：`make build`、`make lint-size`、`UYA_SELFTEST_NOTIFY_ONLY=1`
  （worker-msg）。
- P5 提交 `485556e`（7 文件）。
- P6 代码完成：进程退出路径 `deleg_detach`（不杀 worker，写
  `subagent/detach`）；`deleg_resume_scan` 重放 start/end/detach、
  pid + starttime 探活、`next_id` 续号；已完成的读 result 走
  `deleg_settled` 补发通知，仍在跑的补一条「已认领」。
- P6 验收：`make build`、`make lint-size`、`UYA_SELFTEST_NOTIFY_ONLY=1`
  （worker-detach）、`UYA_SELFTEST_SESS_ONLY=1`。
- P6 提交 `a5468ac`（8 文件）。
- P9 口径定稿：监工**不写代码** —— `monitor_on()` 下 `write` /
  `edit` 只放行 `docs/` 与 `.md/.markdown/.txt/.rst/.adoc`
  （`fsx.fs_doc_path()`），其余拒并指向派 worker；`bash` 不拦，
  提示词禁止绕行。理由：让监工有一个清醒的头脑来监督协调 ——
  代码细节留在 worker 的会话里，别灌进监工的上下文。
- P9 合并纪律：整合与提交只由监工做，**串行**、一次一个来源；
  worker 只报 `COMMIT:` 建议，不碰 git（含 merge / rebase /
  cherry-pick / stash），减少冲突与并发合并。
- P9 验收：`make build`、`make lint-size` 通过；
  `UYA_SELFTEST_PERM_ONLY=1` 的 `SELFTEST PERM PASS`（含
  `monitor-gate`）连跑两次 PASS；`make doc-audit` 通过。代码由
  worker 写，监工复核 diff 后串行提交（一个任务一个 commit，
  worker 全程没碰 git）。
- F2 代码完成：`deleg_resume_scan` 的已死分支加 `deleg_resume_verdict`
  判定（monitor / 顶层 / 非 ralph / sid 非空 / 无 end / 同 sid 无
  RUNNING / 有额度 / result 缺失或没有 `STATUS: DONE`）；满足则同 sid
  自动续跑，先写 `subagent/handoff` 再补老 id `subagent/end` 做两层
  去重；老槽不发完成通知，只发「已自动续跑为」；额度
  `DELEG_RESUME_AUTO_MAX=3` 且每次至少留 1 个空槽。
- F2 验收：`make build`、`make lint-size`、`make notify-selftest`、
  `make tui-selftest`、`make e2e-sub-detach`（A/B 双 PASS）、
  `make e2e-sub-esc`、`make doc-audit`、`make doc-cover`；红对照两轮
  （判定改回一律不续 → B 红；去 handoff/end 去重 → 第二次 resume 又续
  一个）恢复后皆绿。
