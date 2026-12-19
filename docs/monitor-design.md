# Monitor 模式设计（监工）

状态：设计定稿；实现按 [docs/monitor-todo.md](monitor-todo.md) 分期。
本文件回答「为什么长这样」；todo 文件回答「先做什么、做到哪」。

## 1. 背景与目标

现在的三种模式是 chat / plan / build，区分的是「谁在动手」。
Monitor 是第四种：**主 agent 自己不写代码，像人类工程师一样
监督 worker 把目标做对**。它要同时解决四件事：

1. **长目标**：目标可能跨几十轮，监工要记得「上一轮改了什么、
   验过没有、下一步是什么」，不能每轮从零猜。
2. **上下文**：监工只留目标、台账、证据和一行 worker 状态；
   执行细节留在 worker 的会话里，不回灌监工的上下文。
3. **异构 worker**：worker 可以是同一个二进制的另一个模型，
   也可以是别的厂商的 CLI；优先本 agent，外部是例外。
4. **人机协作**：人能看到 worker、能给它发话、能叫停；
   主 agent 退出再回来，worker 还能被认领、接着干。

非目标（v1）：不自动切模型；不实现外部 CLI（只出设计与 v2
计划）。「监工不写代码」**是闸门**（`write` / `edit` 拒非文档
路径，见 §4.1 / §5.3），不是提示词建议 —— 唯一理由是让监工
的上下文留给目标、台账、证据与协调（§5.3 有展开）。

## 2. 决策摘要

| 项 | 定稿 |
|---|---|
| 名称 | 显示 `Monitor`，机器名 / 命令 / 配置一律 `monitor` |
| 模式值 | `MODE_MONITOR = 3` |
| tab | 现序 monitor → chat → build → plan → monitor；
  v1 原口径 chat → plan → build → **monitor** → chat |
| 权限 | 同 build，但**代码文件不可写**（文档 / 设计 / todo 放行）；access / sandbox 不变 |
| 入口 | 现默认从 monitor 起步；`--monitor` 保留；
  v1 原口径默认 chat，`--monitor` / `/monitor` 是入口 |
| 提示 | 建 goal 时提示一句「长目标可用 monitor」 |
| 标题 | 监工拥有标题；**还没有标题**时自动起一次兜底（否则新会话不进 `/sessions`） |
| worker | v1 同二进制 model profile；外部 CLI v2 |
| 通知 | 复用 `bg_notes` 事件；监工不轮询 |
| 长目标 | 会话事件投影台账 + 完成闸门 |
| 交互 | `/watch` `/stop` `/msg`；worker 提问 v2 |
| 持久 | 只做「优雅退出 detach + 回来认领」 |

## 3. 名词

* **监工**：monitor 模式下的主 agent，强模型，负责目标、拆解、
  派发、验收、汇报。
* **worker**：被 `subagent` / `ralph` 派发的子代理。v1 是同一
  二进制的另一个模型；v2 可以是外部 CLI。
* **台账**：从会话事件投影出来的「每轮做了什么、验过没有」，
  不是第二份 JSONL。
* **事件**：`bg_notes` 队列里的完成/失败通知，投递为一条
  `<bg_agents>` 用户消息。
* **认领**：主 agent 重启后从会话日志重建 worker 注册表，
  把还能继续的 worker 接回来。

## 4. 模式与 UI

### 4.1 常量与闸门

* `MODE_MONITOR = 3`；`mode_known()` 认 0..3。
* `mode_label()` 返回 `Monitor`；`mode_name()` 返回 `monitor`。
* `mode_blocks_write()` 只在 plan / chat 返回 true（全拒）。
* monitor 是**路径级**闸门：`monitor_on()` 为真时 `write` /
  `edit` 只放行「书签类」路径（`docs/` 下的一切，
  `.md/.markdown/.txt/.rst/.adoc` 后缀，ASCII 大小写不敏感），
  其余一律拒并指向派 worker。判定在 fsx 的 `fs_doc_path()`：
  只看路径、不碰文件系统；`bash` 不拦，靠提示词禁止绕行。
* `plan_init` 默认已是 monitor（v1 原口径是 chat）；`--plan` / `--chat` /
  `--monitor` / `--build` 的优先级不变：plan > chat > monitor > build。
* `plan_init` / `mode_set` 仍是唯一写 `s.mode` 的地方；同步
  `g_mode` 与 TUI chip。

### 4.2 tab 与 chip

`tui_mode_next()` 现为 monitor → chat → build → plan → monitor（v1 原序是
chat → plan → build → monitor → chat）。从默认 monitor 起：第 1 下 tab 进
chat、第 2 下 build、第 3 下 plan、第 4 下回到 monitor。chip 放在 build 后面，
文案 `Monitor`。状态行宽度是动态算的，不需要改布局；测试 tab 次数相应变了：
`tuis_core`、`tuis_title_ask`、`tuis_exit_cmd`（帮助串里的模式列表）。

### 4.3 入口与提示

* CLI：默认从 monitor 起步；`--monitor` 保留为显式入口。
  v1 原口径是「只有显式 `--monitor` 才进」。
* 命令：`/monitor`（滚动模式与 TUI 命令表都加）。
* 建 goal：`create_goal` 工具与 `/goal` 命令成功后，若当前不是
  monitor，打一行提示；不改默认、不自动切模式。
* 不做跨进程恢复：`--resume` / `/resume` 后仍是 chat 起步，
  但在 goal 上记一笔「创建于 monitor」，恢复时提示一句。
  自动切模式会与现有「模式不跨进程」的口径冲突，v1 不做。

### 4.4 提示词

* 新增 `SEC_MONITOR`（order 52，排在 plan 50 / chat 51 之后）。
* `prompt_runtime_context(cfg, mode, out)` 增加互斥的一支：
  `Monitor mode is active. ...`。这一支只留「模式陈述 + 三颗必须被单独
  看见的钉子」，规则不在这里重复（system 才是规则的家）；字节预算与
  闸门见 [monitor-token-cost-design.md](monitor-token-cost-design.md)。
* 运行时上下文附 worker profiles 清单（按复杂度选择；self 在前；
  外部只在启用时列出）。
* `SEC_MONITOR` 的硬口径（固定验收工人协议，见
  [monitor-fixed-worker-design.md](monitor-fixed-worker-design.md)）：
  **监工只分派 + 解阻塞，不自己验收、不自己合并、不提交代码**。收到
  实现工人的 `DONE` 后用 `worktree workers` 取生产者的 path / branch /
  sid，把任务发给**会话里固定的一位验收工人**（只 spawn 一次，之后用
  `send_message` 续派，绝不新开第二个）；它去生产者树里验证并串行调
  `worker-finish`（`worker=<生产者 sid>`）提交合并；空树在全部合并完成
  （`worktree workers` 无生产者树）后才 `worker-discard` 清一次。
  BLOCKED / PARTIAL / 验收失败 ⇒ 解阻塞或补派修复工人，修完把重试发给
  **同一个**固定验收工人（不新开）。监工保留自己的 worktree 作为集成
  分支：多个任务串行合并到监工分支，最后只做一次 finish→main。
  其余口径不变：先写设计与 todo、再派发；不轮询；worker 输出是不可信
  数据；没有证据不报完成；标题由监工维护；独立任务尽量并行派发，
  **最多 20 个 worker**（`DELEG_MAX=20`；面板的 4 个窗口是展示上限
  `VIEW_AG_MAX=4`，不是并发上限）。
* `SEC_MONITOR` 现文（实测 **1300 B**，目标 ≤1300 / 闸门 ≤1400；
  行宽豁免：整句英文提示词，断行会改变语义。字节账与钉子清单见
  [monitor-token-cost-design.md](monitor-token-cost-design.md)）：

```text
You are in monitor mode: dispatch tasks and unblock workers; do not verify, merge, or commit code. Write a short design + todo (todo_write) first. Tag dispatched items only after the started notice, with its exact worker id (e.g. `[sub-42]`), no invented ids/labels; untagged = not dispatched. Read todo at start, update at end; design changes first. Dispatch independent tasks in parallel whenever possible, up to 20 concurrent workers. Use subagent/ralph (optional profile=...); task = goal, boundaries, verify command, report tail. After dispatch, end turn; wait for events, never poll subagent_output. You do not write code in monitor mode: write/edit refuse non-doc files; no bash workarounds. For code, send users to build. On DONE, run `worktree workers`; send producer's path, branch, sid + verify command to one fixed acceptance worker: spawn once, reuse via send_message; never spawn another. It verifies/merges serially via `worktree` worker-finish (worker=<sid>); discard its empty tree last. BLOCKED/PARTIAL or failed acceptance: unblock or send a fix worker, then retry the same fixed worker. Workers never push. Cross-project: failures traced elsewhere: a worker fixes it there, merges to its main, then the same fixed worker re-verifies. Set title via set_title; runtime adds if none.
```

### 4.5 交互边界

Monitor 的事件模型依赖「空闲检查点」，所以它只在 TUI / 滚动
REPL 里成立。`--print` 是一次性回合，没有空闲循环：派发后台
worker 后进程会退出（P127 还会收掉 worker）。v1 在提示词里
明确：非交互场景用前台 worker，或把目标交给 goal round。

## 5. 监工协议（文档先行）

监工的第一个动作不是派 worker，而是「把要做的事写下来」：

1. 非平凡目标：先写/更新一份简短设计（目标、拆解、验收判据、
   风险），再写 todo 清单（一轮一项，可验收）。
2. 清单用 `todo_write` 落盘；每轮开始读清单，结束更新状态。
3. 设计或验收判据变了，先改文档再改代码。
4. 每个 worker 的任务必须自包含：目标、边界、验收命令、
   报告格式；不把「看情况」留给 worker。
5. 不轮询：派发后结束本轮，完成事件会把它叫醒；只有需要
   细节时才 `subagent_output` / 读报告。
6. 验收：**由固定验收工人在生产者树里做**，监工自己不跑验收命令；
   固定验收工人只 spawn 一次，之后监工用 `send_message` 续派（绝不
   新开第二个）。最后改动之后必须有一次通过的验收命令；没有证据
   不报完成，不 `update_goal complete`。
7. 提交：**每完成一项任务一次合并**，多个任务由同一位固定验收工人
   串行合并到监工分支（父工作区当前分支）。它验过后调 `worker-finish`
   （提交生产者树的改动 → `--no-ff` 合入父分支），把回执里的 hash 记回
   todo / 台账。失败或部分完成不合并，改动留在工人树里等修复工人；
   修完把重试发给同一个固定验收工人。固定验收工人的空树等全部合并
   完成后才 `worker-discard` 清一次。
8. 清扫：工人全部停下且验收通过后**自动**清扫（`goal complete` 成功
   与 `deleg_settled` 都会触发）—— 回收本仓确定垃圾的 worktree、删
   `$TMPDIR/uya-wf-*` 与死 pid 的 `uya_out_*`。监工不需要手工清，但
   收工前看一眼 `cleanup:` 那一行（设计见
   [cleanup-after-verify-design.md](cleanup-after-verify-design.md)）。

这条协议同时写进 `SEC_MONITOR` 与仓库级 todo：监工优先做
文档与清单。

### 5.1 提交节奏

* 一个任务一个 commit：任务 = todo 里的一行，且验收通过。
  不把几个任务捆成一个提交，也不为同一个任务补多个提交。
* **监工不验收、不合并、不提交代码**：代码进仓只发生在固定验收工人
  的 `worker-finish` 里（它先代提交生产者树的改动，再 `--no-ff`
  合入父工作区当前分支）。实现 worker 在报告里仍给一条
  `COMMIT: <message>` 建议，**不碰 git**（不 commit / merge /
  rebase / cherry-pick / stash）—— 避免两个进程同时写 index
  或同时挪分支，也避免提交信息各写一套。
* 提交前先审阅：`git status` 里只暂存本任务的路径；不
  `git add -A` 把别人的改动混进本任务的提交。
* 有别人的改动：**先自动整合，不先问人**。同一工作区里
  未提交的改动先 `git stash`（含未跟踪）或由监工单独提交；
  本地分支 / worker 分支用 merge（或 rebase）整合；远端有
  更新就 fetch 后再合并。整合后**重跑验收**。
* 只有阻塞才问人：合并冲突、整合后验收失败、权限 / 认证、
  或需要破坏性操作（force、丢弃别人的改动）。别的情况
  自己往下走。
* 失败 / 部分完成：不提交；改动留在工作区并写清状态，
  由监工决定继续、回退还是交给下一轮。
* 提交失败（hook / 冲突 / 索引锁）算任务未完成：停下报告，
  不进入下一项。
* `--resume` 之后，最后一个 commit 就是检查点：台账里记
  hash，恢复时先看它，不靠记忆。
* 提交信息带三样：任务、验收证据、目标 / 轮次（有 goal 时）。
  示例：`monitor: 修标题泄漏` + `Verified: make ...`。
* 每个阶段（P0、P1、…）结束时至少有一个提交；跨阶段不混。

### 5.2 整合与合并

* 整合是提交前的常规步骤，不是异常：任务开始前看一次
  base 分支 / 别人的提交，任务验收前后各整合一次。
* 工作区里别人的未提交改动：先 stash（含未跟踪）；本任务
  提交后 pop。pop 冲突就是阻塞，问人，不硬塞。
* 分支：worktree 会话把 base 分支 merge 进来；**每个工人
  有自己的 worktree + 分支**（基 = 监工当前 HEAD）。实现 worker
  不提交、不 merge、**不自收口**；监工把生产者交给**会话里固定
  的一位验收工人**（只 spawn 一次，之后用 `send_message` 续派，
  绝不新开第二个），由它在**验收通过之后**用 `worktree` 的
  `worker-finish`（`worker=<生产者 sid>`）把生产者分支合进父工作区
  当前分支（= 监工保留的分支，工具里做的也是 `merge`，`--no-ff`），
  验不过就报 FAIL、不合。多个生产者的合并由同一位固定验收工人
  串行完成；最后只做一次 finish→main。优先 merge，不为了好看强行
  rebase 别人的提交。
* **验收在生产者那棵树里由固定验收工人做**：监工用 `worktree workers`
  拿到每行的 `path / branch / sid` 写进固定验收工人的任务；固定验收
  工人用 bash 的 `workdir=<path>` 指过去跑验收命令（只读 / 构建，
  不改生产者的代码）。验收命令写进实现工人的任务里，worker 的
  自测不作数。收工前 `worktree workers` 必须是空的（没有一棵
  工人树留在盘上；固定验收工人自己那棵空树等全部合并完后才由监工
  `worker-discard` 清一次）。监工保留自己的 worktree（作为集成
  分支与写文档的地方）。
* 远端：有 remote 就 fetch；fetch 失败（离线 / 认证）不
  算阻塞，本地继续，但在报告里记一笔。
* **合并串行，而且一次只整合一个来源**：监工不 merge；同一时刻
  只由**一位固定验收工人**串行合一条分支（绝不新开第二个验收
  工人）；并行的实现 worker 只各自报 `COMMIT:` 建议，谁也不
  merge —— 冲突面小，验收才可复现。
  监工自己工作区的 stash / pop 仍然串行处理。
* 整合后必须重跑本任务的验收命令（还是同一位固定验收工人跑）：
  合并改动了树，上一次验收不再代表当前树。
* 冲突只做机械的、能解释的解决（生成文件、互不相交的
  相邻行）；语义冲突不猜，标 blocked 问人。

### 5.3 监工不写代码（文档放行）

监工的手只碰「书签」：设计、todo、笔记、文档；代码一律
派 worker。这不是提示词建议，是运行期闸门：

* `monitor_on()` 下 `write` / `edit` 只放行 `docs/` 与
  `.md/.markdown/.txt/.rst/.adoc`；其它路径返回拒绝串，并
  写明「dispatch a self-contained task to a worker」。
* 拒绝串要求「不许用 bash 绕」：闸门管不到 `bash`，只能靠
  提示词；真要自己改，出路是让人切到 build（或按 tab）。
* 为什么这么硬：监工的上下文要留给目标、拆解、验收判据、
  台账和 worker 状态。代码细节（文件、diff、报错）一旦灌
  进来，下一轮的判断就不再清醒 —— 这就是「让监工有一个
  清醒的头脑来监督协调」从口号变成闸门的地方（§1 第 2 条）。
* 例外只有「文档」：写设计、改 todo、记笔记是监工自己的
  工作，不是把活派出去；`todo_write` 本来就不走 fsx。

### 5.4 跨项目目标：哪个项目出问题就修哪个

目标需要多个项目配合才能完成时（例如编译器、运行时、镜像、
 agent 本身），主目标卡在任一项目上，都不绕开，也不只在 todo
里记一笔就走：

* **触发**：验收或 worker 报告里出现的失败，经取证（不是只信
  worker 自述）确认根因在某个项目内，而不在主目标自己的改动里。
  根因不明时先派只读取证任务，不盲修。
* **修复位置**：在出问题项目自己的 worktree 或副本里修，
  不在别的项目里打补丁掩盖；代码仍由 worker 写，监工只写
  设计、todo 与文档（§5.3）。
* **验收**：由**同一位固定验收工人**去复跑该项目的验收命令
  （含新增的复现测试），监工自己不跑；一次只整合一个来源
  （§5.2）；整合后重跑。没有验收证据不报完成。
* **合并**：由那边修问题的工人把修复合入**该项目**的主分支，
  再由同一位固定验收工人复验；复验不通过带命令原文报 FAIL，
  不继续改代码；监工据此解阻塞或补派修复工人，并向人说明原因
  与现状。语义冲突不猜，标 blocked 问人（§5.2）。
* **回到主线**：合并后回到主目标继续。todo 里把插入的修复项
  单列、标 `completed`，主目标项保持原状态，不因插入而丢失。
* **边界**：不擅自 push，除非人明确要求；不扩大修复范围——
  只修挡住主目标的那个问题，顺带发现的别的问题记入 todo，
  由人决定是否另立。基线上已有、与主目标无关的失败，只记一行，
  不追。

### 5.5 todo 项带工人标识

todo 清单是监工的台账，也是人看「谁在干什么」的入口。已派发的项必须
能从清单直接对上 /tasks 面板里的子代理：

* **已派发的项必须带 worker 标识**，写在条目开头的方括号里，且必须是
  派发回执原样返回的 worker id（如 `[sub-42]`）：回执写的是
  `started background subagent sub-N`，就写 `[sub-N]`，不补零、不改写、
  不编批次或名字标签（反例：真实 id 是 `sub-42`，却写成
  `[sub-014-selfhost]` 或 `[sub-009]`）。一个 worker 对应多项，每项
  都带；一项由多个 worker 完成，写全部标识。
* **未派发的项不带标识**：没有标识 = 还没派发。固定验收工人也是
  派出去的 worker，只 spawn 一次，拿到真实 `sub-N` 就补上；
  `send_message` 续派回执若报 `continuing as sub-M`，todo 标识与
  收尾（`worker-discard`）都用当前 `sub-M`；监工自己只写设计与
  清单，不亲自验收 / 合并。
* **拿到回执之后才写标识**：只能在派发结果返回之后写——拿到
  `started background subagent sub-N` 后的下一次 `todo_write` 补上；
  绝不能在派发的同一轮里抢在结果之前预写占位或猜 id。
* **标识保留到项 completed**：worker 回报后，监工只更新状态，不删
  标识；worker 被取消或改派，换成新的实际 `sub-N`（或去掉标识并
  写明原因），不让清单里留着已经失效的标识。
* 同一规则写进 `SEC_MONITOR`（一句话，不调大字节预算，见
  monitor-token-cost-design.md）。

## 6. Worker 层

### 6.1 同一二进制的 model profile（v1）

* `subagent` / `ralph` 增加可选参数 `profile`；不新增工具，
  工具目录仍是 31 条（prompt cache 稳定）。
* profile 来自 `uya-agent.workers.<name>`：
  `kind: model`、`provider`、`model`、`effort`（可选）。
* 解析走现有模型/供应商解析（base_url、key、api_style 必须
  同源），不手写一份「借父进程的 key 配别的 url」。
* 子进程仍是 `fork` + `agent_run`：`deleg_clone_cfg` 后按
  profile 覆盖模型字段；同二进制、同工具、同权限。
* 监工按任务复杂度选：机械改动用便宜模型；难的设计/验收
  用强模型；默认先用 self。
* 外部 profile 默认关闭；`--allow-external-workers` 或配置
  `enabled: true` 才列出。没有可用 profile 时问用户，不猜。

### 6.2 外部 CLI（v2，本期只设计）

* `kind: exec`：`cmd`、`prompt`（stdin / 文件）、`output`
  （text / json）、`field`、`timeout_ms`。
* v2 只做一个适配器（先 `claude -p --output-format json`），
  不做「任意 CLI」矩阵；每个 CLI 的 stdout 形状与退出码要
  有 fixture 测试。
* 父进程写 prompt（stdin 或文件），stdout 落 worker 的 `out`
  文件，退出后解析；非零退出算失败，不算完成。
* **安全边界**：外部 CLI 不受本仓的 access / sandbox 闸门
  约束。`read-only` 下必须禁用；启用即视为用户信任该 CLI。
* 失败关闭：命令不存在、超时、输出解析失败都返回明确错误，
  不退化成「让监工自己上」。

### 6.3 选择策略与报告契约

* 优先级：self model profile > 外部 CLI（仅用户点名或任务
  确实需要）> 问用户。
* 监工在 tool 参数里选 profile；运行时不替它做复杂度分类
  （分类不可靠，且会多一层黑箱）。
* worker 的最后一条消息按固定尾注收口：
  `STATUS: DONE|PARTIAL|BLOCKED`、`CHANGED:`、`VERIFIED:`、
  `REMAINING:`、`COMMIT: <建议的提交信息>`。父进程原样收进
  报告；实现 worker **不碰 git**（commit / merge / rebase /
  cherry-pick / stash 都不许），整合与提交由固定验收工人在
  `worker-finish` 里做（串行，一次一个来源）；报告尾注写
  `for the fixed acceptance worker to verify and merge`。
* 报告上限沿用 `bg_notes` 的口径（单条 6 KB、尾部 2 KB、
  批量 16 KB）；全文在 worker 会话日志里，监工需要时再读。
* 监工不整段读 worker 的转录；只读报告、diff、验收输出。

## 7. 事件通知

### 7.1 现状（已经能用）

* `deleg_settled()` 在终态调用 `bg_notes_push_agent()`，带
  状态、耗时、标签与输出尾部。
* 回合内：step 边界 `bg_notes_collect()` + `bg_notes_deliver()`
  把通知拼成一条用户消息，下一 step 就能看见。
* 空闲：`bg_notes_drive()` 在同一个空闲检查点投递并**再开
  一回合**，所以监工不需要轮询。
* `subagent_output` 的提示也写着「仍在运行；完成时会自动通知，
  不必反复轮询」。

### 7.2 缺口

1. `agent_goal_drive()` 排在 `bg_notes_drive()` 前面。monitor
   下若 goal 已 arm 而 worker 还在跑，驱动器可能先开一轮，
   把这一轮烧在「等 worker」上。加一条让路：
   monitor 且有 worker 在跑时，goal 驱动器返回 false。
2. 外部 CLI / 新 worker kind 必须走同一条 `deleg_settled()`，
   不许自己写通知，否则事件总线会出现第二条真相。
3. 重启后要「补发」：`--resume` 重放注册表时，对已完成的
   worker 入队一条 `bg/notify`；对仍在跑的入队一条「已认领，
   仍在运行」。否则监工回来第一眼看不见它们，只能去查。
4. 不做进度刷屏：只发完成、失败、需要人介入三类；心跳和
   每步进度留在面板，不进上下文。

### 7.3 非交互边界

`--print` 没有空闲检查点，事件不会开回合。见 §4.5。

## 8. 长目标监督

### 8.1 为什么不能直接用 g_exec

`g_exec.accept_step` / `mod_seq` 是**回合内**的锚点：每回合
开头清零（`ag_request_stream.uya` 的 turn 初始化）。拿它做
跨轮完成闸门，下一轮一开始 `accept_step` 就是 0，闸门永远
看不见「上一轮验过没有」。这是设计里必须避开的洞。

### 8.2 台账

* 台账是**会话事件的投影**，不是第二份 JSONL：读当前会话
  日志里的 `user/message`、`assistant/message`、`tool/result`、
  `todo/write`、`bg/notify`、`subagent/*`，折出每轮的：
  round、目标 revision、改动的文件、最后一次通过验收的
  命令与时间、worker 结果、todo 状态。
* 每轮开轮时把**最近 5 轮**折成一小段注入 `<goal_round>`
  或作为运行时上下文附上；不整段回放历史。
* 写入点：worker 终态、验收通过、todo 变化、轮次开始/结束。
  投影在内存里，日志是唯一真相；重启后重放同一份日志。

### 8.3 完成闸门（monitor 下、回合收口）

按顺序检查，最多提醒 2 次，之后放行并记一条 warning：

1. 还有 worker 在跑 → 提醒等事件，不报完成。
2. 最后一次通过验收之后又有改动 → 提醒重跑验收。
3. todo 还有 `in_progress` → 提醒收口。
4. `update_goal complete` 没带 `evidence`（monitor 下必填）
   → 拒绝，要求给出验收命令与结果摘要。
5. 有 goal 但本轮没有任何进展、也没有 blocked 证据 → 交给
   下一轮的停滞检查，不在本轮硬拦。
6. 任务已完成但还没提交 → 提醒先按 §5.1 提交，再报完成。

实现口径（P4）：证据与「worker 还在跑」是**硬拒**；后三条（验收 / todo /
未提交）同一回合最多提醒 2 次，第 3 次带 warning 放行。宁可挡住，也不让
「没有证据 + 还有 worker 在跑」的目标被误标完成。

### 8.4 停滞与刹车

* 连续 3 轮「零改动 + 零验收进展 + 零 worker 结果」→ 下一轮
  的提示里加一段停滞摘要：重拆、换 profile、或带证据 blocked。
* 与 P122 的「连续零产出」刹车分开：P122 看的是这一轮有没有
  任何产出（正文/工具调用/工具结果），monitor 看的是跨轮
  进展；两者都保留，不要叠加成双停。
* 驱动器等 worker：见 §7.2 的让路。worker 完成事件会叫醒
  监工，监工再决定开不开下一轮。

### 8.5 目标工具

* `update_goal` 增加可选 `evidence` 字段；monitor 下 complete
  必填。`blocked` 的判据不变（连续 3 轮同一条件）。
* `create_goal` 成功后的 monitor 提示见 §4.3。

## 9. 人机通道

### 9.1 已有

* `/watch sub-N`：只读跟随 worker 的会话日志。
* `/stop sub-N`：按进程组收树；模型侧的 `interrupt_agent` 共用
  同一份状态机。
* 模型侧 `send_message`：worker 空闲（DONE / FAILED）时用同一个 `sid`
  续跑；**RUNNING 时排队**——正文追加到 `<worker dir>/inbox`，与 `/msg`
  是**同一条 inbox 路**（老实现直接报 `still working; wait…`，监工的
  构建提醒因此一条也送不到），回执是
  `queued for sub-N (still working); delivered at its next step boundary`。
  worker 只在**它自己的 step 边界**领取，所以它正卡在一个长 bash 步骤里时
  这条提醒**不会立刻被看见**（回执里必须说清楚，别让人以为它已读）。

### 9.2 `/msg`（v1）

* 语法：`/msg sub-N <text>`；裸 `/msg` 打印 worker 清单与用法
  （TUI 不开新浮层，避免再借 overlay kind 的坑）。
* RUNNING：把文本追加到 `workers/sub-N/inbox`；子进程在
  **step 边界**领取，作为一条 user 消息进入它的历史与日志。
  回执要写「已排队，下一步边界送达」——长 bash 期间不会立刻
  生效，不能让人以为它已读。
* DONE / FAILED：用同一个 `sid` 续跑（复用 `send_message`
  的 spawn 路径），回执说明新槽位；尽量保持显示编号稳定。
* 人工消息落 worker 会话日志（`source.kind=user`），监工
  需要时能在日志里看见；监工上下文不自动注入全文。
* 滚动模式与 TUI 两条命令表都加；`/msg` 不碰当前 History，
  归 safe 命令。

### 9.3 worker → 人（v2）

* worker 的 `ask_user_question` / 权限审批现在在 `is_subagent`
  下直接失败。v2 用 `ask` / `answer` 文件把问题转给父进程，
  由 TUI 弹窗或滚动模式打印；答案回写。
* 复杂度：TUI 浮层是独占的，监工自己也可能在问人；需要
  队列与优先级，v1 不做。
* 在 v1 里 worker 遇到需要人决定的事，按 `BLOCKED` 收口，
  由监工转述给人。

## 10. 持久 worker（只做优雅退出 + 回来认领）

### 10.1 现状与冲突

`agent_session_close()` 调 `deleg_free()`，后者对没回收的
子进程 `SIGKILL + waitpid`（P127 刻意为之：退出后不留孤儿
烧 CPU / 烧配额 / 写旧日志）。所以今天「主 agent 退出」等于
「worker 被杀」，回来也认不回来。

本期的口径（用户已定）：**只做优雅退出 detach + 回来认领**。
崩溃（SIGKILL / 断电）留下的孤儿不在承诺内；同一套注册表
与探活机制以后可以覆盖，但 v1 不额外做崩溃守护。

### 10.2 detach

* 只在**进程退出**路径 detach：`/new`、`/resume` 仍按今天
  的行为收掉（它们换的是会话，worker 属于旧会话）。
  进程内切换若要保留，再加 reaper 与开关，v1 不做。
* detach 做三件事：关闭父侧读端、写一条 `subagent/detach`
  会话事件、槽位复位；**不发信号**，子进程继续跑自己的回合。
* 子进程的终答管道可能在父进程退出后 EPIPE；子进程已忽略
  SIGPIPE，另外把终答原子写进 `result` 文件，不依赖管道。
* 可发现性：退出时打印一行「N 个 worker 已 detach，下次
  --resume 可认领」；不静默留孤儿。
* **没有会话日志（`--no-save` / `save=false`）时不 detach**：没有
  地方写 `subagent/detach`，留着 worker 就是「说了能认领、其实
  没有记录」的活孤儿。这时回到 P127 的口径直接收树，并打印
  「session is not saved; running worker(s) stopped」。

### 10.3 注册表

* 父会话日志新增事件（additive，不改旧格式）：
  `subagent/start|end|detach`（id、kind、pid、started_ms、
  start_ticks、round_hint、sid、dir、label、watch_base、status）。
  字符串字段一律走 `jw_str_into` 转义：路径里可能有 `"` 或 `\`
  （Windows 的 `C:\…`），拼原串会把整行 JSON 弄坏。
* 自动续跑的换槽事件 `subagent/handoff`（additive，字段同样走
  `jw_str_into`）：`{id, from, to, sid}`，`id`/`to` 是新槽位，`from`
  是旧 id。`deleg_resume_scan` 第一遍把它当成「已有 end」收集进
  `handed`，第二遍直接跳过；续跑成功时还给老 id 补一条
  `subagent/end` —— 两条腿都写，下一次 resume 不会重复续同一条链。
* `--resume` / `/resume` 重放这些事件，重建 detached 注册表；
  `next_id = max(id)+1` **按所有事件**取最大（只看 detach 会倒退，
  可能复用旧 `workers/sub-N` 目录）。
* **已经有 `subagent/end` 的 id 不再因旧 detach 重放**：否则每次
  `--resume` 都会重复登记历史 worker、补发旧完成通知，日志也越写越长。
* worker 目录：`<session dir>/workers/sub-N/`，只放
  `result`（子进程原子写）与 `inbox`（人/父写）。不另写
  `meta.json`：会话日志是注册表的唯一真相。
* 同一 `sid` 只允许一个活写者：认领前先探活；活着就只允许
  `inbox`，不允许 respawn。

### 10.4 探活与继续

* 探活：`pid` + `/proc/<pid>/stat` 的 starttime（记在
  `subagent/detach` 里），防 pid 复用；读不到就保守当「可能
  活着」，不 respawn。仓库没有 flock 原语，v1 用这个口径。
  `/stop` / `deleg_free` / abort 在发信号**之前**必须再验一次
  starttime：认领来的 pid 可能已经被系统复用，直接 `kill(-pid)`
  会杀掉无关进程树。
* 认领的 worker **不是本进程的子进程**：`waitpid` 只会返回
  ECHILD。`deleg_check` 对 `fd < 0` 的 RUNNING 槽走「pid +
  starttime」探活；探到已退出就结算成 DONE、读 `result`、补一条
  完成通知（否则槽位永远 RUNNING：通知不发、`/msg` 排进死人的
  inbox、monitor 的 goal 驱动器一直让路）。
* 活着：状态 `detached-running`；`/watch` 跟它的日志（ralph 用
  detach 事件里的 `round_hint` 定位当前轮）；`/msg` 写 inbox。
* 已退出：读 `result`（缺失时回退到它会话日志的最后一条
  assistant 正文），状态 `detached-done`；`/msg` 用同一 sid 续跑；
  入队一条补发通知（见 §7.2）。
* 恢复时自动续跑（F2）：会话起始模式是 monitor、顶层扫描、kind 不是
  ralph、sid 非空、没有 `subagent/end`、同 sid 没有 RUNNING 槽、还有
  额度，且 `result` 缺失 / 空 / 没有 `STATUS: DONE` ⇒ 同 sid + 固定
  提示词 `deleg_resume_prompt` + 新槽位自动续跑（判定函数
  `deleg_resume_verdict`，真值表见设计文档 §7.2）。老槽立刻收口
  （`notify_bg=false`、`ended_noted=true`），**不发完成通知**，只发
  「sub-N 已自动续跑为 sub-M」。额度 `DELEG_RESUME_AUTO_MAX=3`，每次
  按「至少留 1 个空槽」现算；ralph / sid 空 / 同 sid 还活着 / 额度不足
  一律不续（活着走认领）。
* 槽位：现为 `DELEG_MAX = 20` 个活槽位（v1 原口径是 4，不另开注册表；
  见 todo 的历史偏差记录）；done 的最旧条目可被新 spawn 顶掉，
  结果仍在盘上。面板只显示最后 4 个窗口（`VIEW_AG_MAX=4`，展示上限）。

### 10.5 测试

* 离线：mock server + 一个会 sleep 的 worker；主进程优雅退出，
  断言 worker 没被杀、`result` 在；再用 `--resume` 认领，
  断言 `/watch`、`/msg`、补发通知都在。
* 评审补的四条腿（`st_bg_notify`）：① 认领时还活着、之后才退出
  → `deleg_check` 探活结算 + 补完成通知；② 已 `end` 的 id 不因
  旧 detach 重放；③ `next_id` 按所有事件取最大；④ starttime
  对不上时 `/stop` / `deleg_free` 不误杀复用 pid；⑤ `--no-save`
  的 detach 直接收树、不留不可认领的孤儿。
* 真 PTY：标题不被子进程改写（见 §11）；detach 后终端恢复。
* 失败路径：worker 在 detach 后失败 / 被外部杀掉；result
  缺失时读日志；同一 sid 二次 spawn 必须被拒。

## 11. 标题

### 11.1 归属

* monitor 下标题归监工：`set_title` 维护（短、当前、可读），人敲 `/title`
  仍然钉住、优先级最高。**已有标题时**自动起标题不跑，侧路请求改不动它。
* 但新会话默认就是 monitor，而 `/sessions` 只列**有标题**的会话 —— 所以
  **还没有标题**时自动起标题仍跑一次兜底（`agent_title_auto_on` 只在
  `g_sess.title.len > 0` 时拦），否则默认路径上的会话永远不可见、不可恢复。
  `/title clear` 清空后重新生效（与 `set_title ""` 同语义）。
* 其它模式保持现状。

### 11.2 子代理泄漏（P0 bug）

现象：起了子代理之后，终端标题变成
`uya-agent · session-<id>`（worktree 目录名）。

链路：

1. 子代理是 `fork`，继承 `g_title_on = true` 与父进程的
   `g_title_fd`。
2. 子进程 `agent_run()` 对新会话调 `agent_log_user(task)`。
3. 它走到 `agent_title_apply()`；子进程标题为空，用基标题。
4. `tty_title_set()` 只看通道开没开，不看「是不是打开它的
   那个进程」，于是把 `uya-agent · session-<id>` 写到父进程
   的标签页上。

修法（P0）：

* `tty_title_begin()` 记 `g_title_owner_pid`；
  `tty_title_set()` / `tty_title_end()` 先比 pid，不是 owner
  直接返回（纵深防御，未来别的 fork 路径也挡住）。
* 新增 `tty_title_detach()`：只清本进程状态，**不写**
  `ESC[23t`（弹栈是父进程的通道，子进程一写就把父标题弄乱）。
* `deleg_child_main()` 在 `tui_child_detach()` 之后立刻调用。
* 基标题折叠：workspace 的 basename 是 `session-*` 时，用
  `pm_main_worktree_into()` 折回主仓再取目录名；折完仍是
  `session-*` 就只留 `uya-agent`。普通目录名的行为不变
  （既有测试按 `uya-agent · <目录>` 钉着）。

测试：

* 单测 `tty_title_detach` 后 `tty_title_active()` 为 false、
  `tty_title_set` 不写。
* PTY：子进程调 `agent_log_user` 后，捕获里不许多出
  `session-<id>` 的 OSC。
* 基线单测：`session-xxx` 折叠成主仓名 / `uya-agent`。

## 12. 不变量与风险

1. **代码不可写，文档放行**：`monitor_on()` 下 `write` / `edit`
   拒非文档路径（`fs_doc_path()` 白名单），这是闸门不是提示词；
   `bash` 不在闸门内，靠拒绝串 + `SEC_MONITOR` 禁止绕行。目的
   是让监工的上下文留给监督与协调（§5.3）；不要向用户承诺
   上下文一定降。
2. **外部 CLI 绕过闸门**：access / sandbox 管不到它；v2 默认
   关闭，read-only 下禁用，启用即信任。
3. **事件只在交互模式**：`--print` 没有空闲循环，后台 worker
   的完成事件开不了回合。
4. **g_exec 不持久**：跨轮闸门必须用会话事件投影，不能用
   回合内的 accept_step。
5. **同 sid 单写者**：认领 / 续跑前必须探活；没有 flock，
   用 pid+starttime + 保守策略。
6. **P127**：detach 与「退出即收」相反；只按用户口径做优雅
   退出，崩溃孤儿不承诺，且必须可发现（退出提示 + resume
   重放）。
7. **工具目录稳定**：`profile` 是既有工具的可选参数，工具
   条数仍是 31；新增工具只加在固定顺序末尾。
8. **会话日志 schema**：新事件 additive；重放、ctx 统计、
   web 适配都要能忽略未知类型。
9. **一个任务一次合并**：合并前必须验收；监工只分派 + 解阻塞，
   **不自己验收 / 合并 / 提交**；验收与合并由**会话里固定的一位
   验收工人**做（`send_message` 续派、串行合并、点名生产者 sid 调
   `worker-finish`）；实现工人不碰 git；合并失败算任务未完成，
   不许进入下一项；固定验收工人的空树在全部合并完成后才 discard。
10. **整合优先且串行**：别人的改动自动 stash / merge / rebase，
    但同一时刻只做一个来源（同一位固定验收工人串行合并）；只有
    冲突、整合后验收失败、权限或破坏性操作才问人。
11. **收口的是固定验收工人，不是生产者**：子代理调 `worker-finish` /
    `worker-discard` 必须点名**别人的** sid —— 省略、或点名自己
    （`cfg.force_session_id`）都在入口硬拒；`parent_workspace`
    为空（ralph / 非 git / `/worktree off` / 建树撞车）⇒ 回
    `no parent workspace`，只能报告。`finish` / `discard` /
    `reclaim` 仍只根会话；监工保留自己的 worktree，给固定验收工人
    派任务前先确认 `worktree workers` 里确有那棵树（带 sid）。

## 13. 分期与验收

| 期 | 范围 | 验收 |
|---|---|---|
| P0 | 设计 + todo 文档；标题 bug 修复 | 文档落地；P0 单测/PTY |
| P1 | Monitor 模式壳（常量/tab/prompt/入口/提示） | 模式与 tab 测试 |
| P2 | 事件通知加固（让路、补发、no-poll） | mock worker 事件测试 |
| P3 | 同二进制 model profile | profile 解析 + 报告测试 |
| P4 | 长目标监督（台账/闸门/停滞） | goal 测试 |
| P5 | worker 目录 + `/msg` | 交互测试 |
| P6 | 持久 worker（detach/认领） | detach/resume e2e |
| P7 | 外部 CLI v2（先设计，后实现） | 设计评审 + fake CLI |
| P9 | 监工不写代码（代码写闸门 / 文档放行 / 合并串行） | `monitor-gate` 自测 + 上下文断言 |
| P10（本次） | 默认 monitor + tab 新序 + 20 槽 | 见 monitor-default-tab20-todo.md 的验收记录 |

P0–P9 是 v1 原口径的历史分期；P10 按
[monitor-default-tab20-design.md](monitor-default-tab20-design.md) 执行。
P0 的代码部分与 P1 可并行；P5 依赖 worker 目录，P6 依赖
P5 的目录与 P2 的补发。

每一期结束时至少一个提交：P0-a 文档、P0-b 标题修复各自
单独提交；提交信息带任务与验收证据。P10 是本次变更，不是 v1 分期。

## 14. 未决问题（v2）

* `send_message` / `/msg` 续跑时显示编号是否保持稳定（现在是
  新槽位新编号）；稳定编号需要复用槽位或另建映射。
* `/new` / `/resume` 时旧 worker 是否也 detach（v1 收掉）。
* worker 提问/审批的浮层队列与优先级。
* 外部 CLI 适配器的默认命令与 JSON 字段（实现时按 CLI 版本
  验证）。
* monitor 进入时是否自动切强模型（v1 不切，只写推荐）。
