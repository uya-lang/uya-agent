# 工人在独立 worktree 里工作（设计）

状态：设计定稿；执行按本文 §5 与 todo 清单（监工维护）。
D5 / D8 的**收尾口径**先后被
[monitor-dispatch-only-design.md](monitor-dispatch-only-design.md) 与
[monitor-fixed-worker-design.md](monitor-fixed-worker-design.md) 取代：
现行由**会话里固定的一位验收工人**（只 spawn 一次，`send_message` 续派、
串行合并；空树全部合并后才 discard）点名生产者 sid 去做 —— 本文件
D5 / D6 / D8 已按落地口径改写，并补 D10 / D11 两条机制。

## 1. 目标

1. **每个 worker（`subagent` / `subagent_fork`）在自己的 git worktree + 自己的分支
   上干活** —— 不再和监工挤同一棵树，并行的工人互相不覆盖。
2. **监工收到 DONE 后交给固定验收工人验证并收尾**：新增 `worktree` 工具动作
   - `workers`：列出工人 worktree（路径 / 分支 / 干净与否 / 领先提交数 /
     生产者 sid / 是否还在跑）；
   - `worker-finish`：提交工人树里待提交的改动 → 把工人分支合入**父工作区
     当前分支** → 删 worktree 与分支；
   - `worker-discard`：不合并，直接删 worktree 与分支。
3. **实现工人不碰 git、不自收口**：它的改动留在自己树里不提交，由**固定
   验收工人**点名它的 sid 来验证并合并（省略 `worker` 或点名自己都在入口
   硬拒，见 D5）。固定验收工人只此一位（`send_message` 续派，绝不新开
   第二个）；根会话保留 `worker=sub-N` 那条路，用来清遗留树 / 固定验收
   工人那棵空树（全部合并完成后清一次）。
4. 失败软化：非 git 仓库 / git 不可用 / worktree 建不出来 ⇒ 退回今天的形状
   （共享父的 worktree），行为不残，报告里说清楚。

非目标：

* **ralph 多轮仍共享父 worktree**。ralph 是「同一个任务跨轮迭代」，逐轮另开
  worktree 会让上一轮的未提交改动丢掉；它按老形状跑。
* 不改 `DELEG_MAX` / 面板窗口数 / 工人的权限与报告契约骨架。
* 实现工人不给 `finish` / `discard` 的能力（哪怕是自己的树）；固定验收
  工人只被允许点名**生产者**的 sid。合并不改成 squash、不自动解决语义冲突。

## 2. 今天的形状（改造前）

* `vcs/worktreex.uya` 文件头写着「子代理**共享父的** worktree（不另建），也不许
  自己 finish/discard」，`wt_provision` / `wt_adopt` 里有硬拒绝
  （`WT_SKIP_SUBAGENT`）。
* `agent/deleg_tui.uya` 的 `deleg_headless_child` / `deleg_tui_child` 在子进程里
  **克隆一份可变 Config `c`**（`deleg_clone_cfg`），`c.workspace` 就是父的
  worktree 路径；子进程直接拿它开自己的会话。
* `/watch` 与面板按「父进程的 workspace + 工人 sid」去会话索引里找工人的会话
  日志（`deleg_watch_path_parts`）—— 工人工作区一换，这个 cwd 就找不到了。

## 3. 设计决策

**D1 谁建：子进程自己建。** `deleg_spawn` 收到的是 `&const Config`，父侧要改
`c.workspace` 就得改签名、牵动 `deleg.uya` / `deleg_persist.uya` /
`workflow.uya` 三处 5 个调用点；而子进程里 `c` 本来就可变，且它手里已经有
自己的 sid（`forced_sid`）。所以在 `deleg_headless_child` / `deleg_tui_child`
里、开跑之前建 —— 一只改动点，父侧零改动。

**D2 路径与分支是确定性的**：`<主工作树>/.git/dsh-worktrees/<slug(sid)>`、
分支 `dsh/<slug(sid)>`（与顶层会话同一口径，见 `wt_slug`）。于是**谁都不必记
盘**：父进程（/watch、面板、`workers` 列表）按 sid 现算即可（`wt_worker_find_ws`）。

**D3 基 = 父进程当前 HEAD 的提交**（不是 main）。监工已经提交的东西必须已经在
工人的起步树里；合并方向也是「工人分支 → 父工作区当前分支」。

**D4 认领（adopt）而不是再 provision**：子进程 `cfg.workspace` 已经是自己的
worktree 路径，`agent_worktree_begin` 用 `wt_adopt` 按磁盘事实填回 `WtState`。
于是文件写闸门 / bash 闸门天然只放行**它自己的** worktree：写父 worktree 或共享
checkout 一样被拒。

**D5 收尾不由生产者自己做：监工把生产者交给固定验收工人点名 sid。**
实现工人的改动留在自己树里（不提交、不跑 git）；监工收到 `DONE` 后用
`worktree workers` 拿到生产者的 `path / branch / sid`（见 D11），交给
**会话里固定的一位验收工人**（只 spawn 一次；已有则 `send_message` 续派，
绝不新开第二个；续派回执报 `continuing as sub-M` 时 todo 标识与收尾都用
当前 `sub-M`）去生产者树里验证。通过则由固定验收工人调 `worker-finish`
（`worker=<生产者 sid>`）提交并合入父工作区当前分支、删树删分支；多个
生产者的合并串行。失败则只报 FAIL，不合并、不改代码；修复后重试发给
**同一个**固定验收工人。入口三道硬拒（`agent/ag_wt_worker.uya` 的
`wt_worker_accept_settle`）：省略 `worker`、点名自己（`cfg.force_session_id`）
⇒ 错误串含 `must not settle its own worktree`；`parent_workspace` 为空 ⇒ 回
`no parent workspace`（共享工作区回退，见 D10）。根会话仍可带 `worker=sub-N`
清理遗留树与固定验收工人自己那棵空树（全部合并完成后清一次；那条路保留
D7 的 running 检查）。

**D6 合并语义照抄 `wt_merge_into_base`**（真冲突看 `MERGE_HEAD` 才 abort、非
冲突不 abort、git 原文 + 可执行提示），但 `git -C` 的目标是**父工作区**
（不是共享 checkout 的 base 分支）：`git -C <ws> merge --no-ff --no-edit -m
<msg> <工人分支>`。`<ws>` = 收尾调方的 `cfg.parent_workspace`（固定验收
工人看到的是它 spawn 时刻的父工作区，见 D10）；根会话清遗留时就是它自己
的工作区。

**D7 收尾前要求工人已经停下**：槽位还在 `DELEG_RUNNING` 就拒绝 —— 否则
`git worktree remove` 会连正在跑的进程工作目录一起删掉。要停先 `interrupt`。
（这条只约束根会话那条 `sub-N` 路；固定验收工人点名的 sid 由
`wt_worker_settle_ws` 按磁盘事实收尾。）

**D8 验收位置 = 生产者 worktree，验收人是固定验收工人。** 固定验收工人把
bash 的 `workdir` 指到生产者树里（只读 / 构建命令不触发 bash 闸门，**不改
生产者的代码**），**验收通过之后**才 `worker-finish`。这样「合并的行都来自
验过的树」这条不变量仍然成立；验收失败 ⇒ 不合并，带命令原文与证据报
FAIL。监工自己**不**验收、**不**合并（`SEC_MONITOR` 的口径）。

**D9 遗留回收**：没被收尾的工人树，`reclaim` 只清「干净 + 零提交 + 没人用」的
（已有的判据，不放松）；有改动的留给监工，`workers` / 报告里点名。

**D10 父工作区记录（`Config.parent_workspace`）。** 固定验收工人要知道
「合到哪」：`deleg_tui.uya` 的 `deleg_worker_ws_provision` 在建出 / 认到
工人树之后、把 `c.workspace` 换成 `wpath` **之前**，把原工作区抄进
`c.parent_workspace`（新 spawn、`send_message` / `/msg` 续跑、auto-resume
都走这条函数；空 = 回退路径）。建树失败 / ralph / `/worktree off` ⇒ 保持
空：固定验收工人没有「别人的树」可合，`worker-finish` 会回
`no parent workspace`，只能就地验证并报告。孙代理自动成立：父是工人时
`c.workspace` 就是工人树，孙子的 `parent_workspace` = 工人树，合并方向
逐级向上。

**D11 `worktree workers` 的行带 sid。** 每行是
`sub-N  <path>  <branch>  clean|dirty  ahead K  sid <sid>[  (running)]`。
监工给固定验收工人派任务时要把生产者的 `path / branch / sid` 原样写进
任务里，它不该为此去跑 git 或读内部状态 —— sid 印在行里，`workers`
一次拿全。

## 4. worktreex 新接口（任务 A 交付）

**实现位置**：建/查那几个（`wt_main_worktree` / `wt_worker_names` /
`wt_worker_find_ws` / `wt_worker_provision_ws` + `wt_adopt` 的两处改动）留在
`vcs/worktreex.uya`（它 1881 行，还有余量）；收尾/状态/提示词段那三个放进
**新文件 `vcs/wtworker.uya`** —— 再往 worktreex 里塞 ~150 行就越过 2000 行
硬线了（本轮已经因为同一个理由把工具动作搬出 `ag_workspace_model.uya`）。
合并命名空间下没有本地 `use`，新文件直接调 worktreex 的私有辅助。
（落地后三条工具动作又搬进了 `agent/ag_wt_worker.uya`，`vcs/wtworker.uya`
只留 settle / 状态行 / 提示词段。）

```uya
// 主工作树（共享 checkout）路径：从 ws 问 `git worktree list --porcelain`
// 第一块；ws 本身已是 linked worktree 时也答得出来。私有辅助。
fn wt_main_worktree(ws: &const byte, wsn: usize, out: &Buf) i32

// 工人 worktree 的确定性路径/分支（不碰磁盘、不碰 g_wt）。
fn wt_worker_names(ws: &const byte, wsn: usize, sid: &const byte, sidn: usize,
    out_path: &Buf, out_branch: &Buf) bool

// 已注册的工人 worktree：true = 磁盘上有；out_path / out_branch 填好（不带尾 NUL）。
export fn wt_worker_find_ws(ws: &const byte, wsn: usize, sid: &const byte,
    sidn: usize, out_path: &Buf, out_branch: &Buf) bool

// 建工人 worktree（幂等：已注册就直接填 out 返回 0）。基 = ws 当前 HEAD。
// 成功 0、填 out_path / out_branch；失败 WT_E_*，out 空、note 一句话。不碰 g_wt。
export fn wt_worker_provision_ws(ws: &const byte, wsn: usize, sid: &const byte,
    sidn: usize, out_path: &Buf, out_branch: &Buf, note: &Buf) i32

// 收尾（固定验收工人点名生产者 sid 调，或根会话按 sub-N 清遗留；
// 不碰 g_wt）：
//   merge=true  ⇒ 提交工人树里待提交的改动 → 合入 ws 当前分支 → 删 worktree 与分支；
//   merge=false ⇒ 不合并，删 worktree 与分支（branch -D）。
// 成功 0；失败 1，回执写进 out（冲突/身份缺失的文案照抄 finish 那几条）。
export fn wt_worker_settle_ws(ws: &const byte, wsn: usize, sid: &const byte,
    sidn: usize, msg: &const byte, merge: bool, out: &Buf) i32

// 一行状态（`worktree workers` 用；行尾的 `sid <sid>` 由 ag_wt_worker 追加，
// 见 D11）：`<path>  <branch>  <clean|dirty>  ahead <n>`。
export fn wt_worker_line_ws(ws: &const byte, wsn: usize, sid: &const byte,
    sidn: usize, out: &Buf) void

// 工人侧的 worktree 提示词段（落地口径分两段）：Implementation work —— 只在
// 自己的树里改、绝不 git、不自收口；Acceptance work —— 可点名**别人的**树，
// 验过了才调 worker-finish。`wt_section_into` 保持根会话口径。
export fn wt_section_worker_into(out: &Buf) void
```

`wt_adopt` 的两处改动：

1. 去掉 `if cfg.is_subagent || cfg.deleg_depth > 0 { return false; }` —— 工人的
   树也要能认回来（校验④条本来就会核对「目录名 == 本会话 slug」，认不到别人）。
2. `phase == READY` 时先核对 `g_wt.worktree_path` 与 `cfg.workspace` **逐字节
   相同**才直接返回 true；不同则按磁盘事实重新解析（否则 fork 继承来的父状态
   会冒充成工人的状态）。

## 5. 各文件归属（并行不撞文件）

| 任务 | 文件 | 内容 |
|---|---|---|
| A | `src/vcs/worktreex.uya` | §4 的接口 + `wt_adopt` 两处改动 + 工人提示词段 |
| B | `src/agent/deleg_tui.uya`、`src/agent/deleg.uya` | 子进程建/认自己的树（`kind != RALPH`）、任务正文补一句「你的工作区」、`deleg_watch_path_parts` 按 sid 现算工人 cwd |
| C | `src/agent/ag_workspace_model.uya`、`src/agent/ag_tools_schema.uya` | `agent_worktree_begin` 子代理分支改 adopt；`worktree` 工具 `workers` / `worker-finish` / `worker-discard`；schema 同步 |
| D | `src/selftest/st_wt_worker.uya`（新）、`Makefile` 的 SRC、`src/selftest/selftest.uya` | 新轮次 `wt-worker` + `UYA_SELFTEST_WTW_ONLY` |
| E | `src/agent/prompt.uya`、`src/agent/ag_title_prompt.uya` | `SEC_MONITOR` 补「工人有独立 worktree；验收后 worker-finish/discard」；提示词装配处按 `cfg.is_subagent` 选 `wt_section_worker_into` |
| 监工 | `docs/*`、`DESIGN.md`、`README.md`、`docs/monitor-design.md` | 设计、README 行为说明、DESIGN 踩坑、监工协议更新 |

落地口径注：E 行 `SEC_MONITOR` 的现行文本是「监工只分派 + 解阻塞，DONE
后交会话里固定的一位验收工人（`send_message` 续派）去验并
`worker-finish`」—— 监工**不**自己验收 / 合并 / 提交（文本与实测字节见
monitor-fixed-worker-design.md §4 D1）。收尾入口的三道硬拒见本文 D5，
`parent_workspace` 见 D10，`workers` 带 sid 见 D11。

## 6. 验收判据

1. `make build` 通过；`make lint-size` 通过（新增行 ≤80 码点、新函数 ≤100 行、
   新文件 ≤2000 行）。
2. 新轮次 `UYA_SELFTEST_WTW_ONLY=1 build/uya-agent --selftest` PASS，腿：
   ① 建（路径/分支/基 = 父 HEAD，幂等）；② 认领（`wt_adopt` 认到自己的树、
   闸门只放行自己的树）；③ 监工 `worker-finish`（改动进监工分支、worktree
   与分支消失）；④ `worker-discard`（不合并、照样清干净）；⑤ 没有树时的
   回执说人话；⑥ 固定验收工人 `worker-finish`、`worker=<生产者 sid>`：文件
   进父分支与 checkout、树与分支消失、回执含 `merged` 与 `removed
   worktree`；⑦ 自收口硬拒：固定验收工人省略 `worker` 或拿自己的 sid
   ⇒ 错误串含 `must not settle its own worktree`，树仍在；⑧ 无
   `parent_workspace`（共享工作区回退）⇒ 回执含 `no parent workspace`，
   不删任何树（随后由固定验收工人 `worker-discard` 清树）；⑨ `workers`
   行带 `sid <sid>`；⑩ `wtw_leg_section_fixed`（固定验收段）：工人纪律段
   含 `fixed acceptance worker`、不含 `fresh acceptance worker`（临时摆
   READY 后复位）。
3. `make e2e-worktree` PASS；`make selftest` 全量 PASS。
4. 手工腿（真 TUI，**需要真模型**）：派一个实现工人 → 监工 `worktree workers`
   拿到它的 path / branch / sid → 交给固定验收工人验证（同一 sid 经
   `send_message` 续派；空树最后才 discard）→ `worker-finish` 后文件进监工
   分支、树与分支消失。离线环境跑不了这条（要 API key），监工只能验
   1–3；第 4 条留给有 key 的会话或人。

## 7. 风险

* 并行 worker 共用 `build/`：**worker 只改文件 + 跑 `make lint-size`，不跑
  `make build`**（沿用 `monitor-default-tab20-design.md` §4）。
* `/watch`、面板、`/sessions` 都按 cwd 找工人会话：B 必须把 `deleg_watch_path_parts`
  里的 cwd 换成「按 sid 现算的工人树（找不到再退回父 ws）」，否则 `/watch` 在
  工人树模式下静默失联。
* ralph 例外必须写进文档与提示词，别让监工以为 ralph 也有独立树。
* 收尾删树前先确认工人已停（D7）；`interrupt` 之后槽位进终态才允许清。
* **同步 spawn 两个工人会撞建树**（dispatch-only D9，本轮实测）：同一步里
  spawn 两个工人，两个 `git worktree add` 会在 `.git/worktrees` 上撞车；
  `deleg_worker_ws_provision` 是**软失败** —— 建不出树就让孩子沿用父工作区，
  于是它既没有独立树、`parent_workspace` 也是空的。此时固定验收工人调
  `worker-finish` 会回 `no parent workspace`，只能报告，替不了任何人合并。
  监工给固定验收工人派任务前先确认 `worktree workers` 里确有那棵树
  （带 sid）再派。
  根治方向是 spawn 串行化、或 provision 失败时重试一次；本轮不动 spawn。
* **没落改动的工人树会被清扫收掉**：D9 的判据（干净 + 零提交 + 没人用）不因
  派工验收而放松，工人只读文档、跑检查的间隙树也可能被 `reclaim` 收走。
  改动一旦落到树上就安全了；派固定验收工人前同样先看 `workers`。
