# 工人 worktree 的一生：六条不变量、排障手册、监工纪律

状态：设计说明（事后补写，不是待实施方案）。本文把散在四个文件里的
worktree 生命周期不变量集中写一次，并为「工人树不见了」这类事故给出
可执行的排障顺序。代码事实以仓库现状为准；行号一律不引（本仓纪律：
引用只用函数名 / 目标名 / 段落名，理由见 `src/agent/agent.uya` 头部）。

相关的既有文档：[worker-worktree-design.md](worker-worktree-design.md)
（为什么每个工人一棵树）、
[monitor-dispatch-only-design.md](monitor-dispatch-only-design.md)
（监工只分派，D1–D7）、
[monitor-fixed-worker-design.md](monitor-fixed-worker-design.md)
（固定验收工人）、
[cleanup-after-verify-design.md](cleanup-after-verify-design.md)
（完工清扫）、[WORKTREE_RESUME_FIX.md](WORKTREE_RESUME_FIX.md)
（P147 认领）。系统级叙述在 [../DESIGN.md](../DESIGN.md) §10。

## 0. 为什么需要这一份

一个监工会话里连续丢了四棵工人树，每次定位都要靠目录 mtime、`git
reflog` 还剩几条、甚至现造诱饵树做实验。根因不是某一处逻辑写错，而是
这棵树的生命周期由**五个不同文件里的五处约定**共同维持，任何一处都
没有写过「另外四处是什么」：

| 提交 | 补的是哪一条 | 落点 |
|---|---|---|
| `c15aa0c` | 工人进程必须 chdir 进自己的树 | `src/agent/deleg_tui.uya` |
| `db5ed75` | 空工作区绝不猜仓库 | `src/agent/ag_sweep.uya` |
| `e62838f` | 静默清扫必须留痕 | `src/agent/ag_sweep.uya` |
| `c8e40f8` | 收口前的两道闸门 | `src/vcs/wtworker.uya` |
| `8c418ab`/`3c6dc38`/`3d16ed2` | 夹具根必须在 git 仓之外 | 自测与 `Makefile` |
| 本轮（待落提交） | 工作区被重建过必须让工人知道 | `src/vcs/wtworker.uya` 等 |

下面 §2 把这六条写成不变量，§3 是丢树之后的排查顺序，§4 是给监工的
三条纪律。

## 1. 一棵工人树的一生

### 1.1 谁建

**顶层会话**那棵：`agent_worktree_begin`（`src/agent/ag_workspace_model.uya`）
在建 system prompt **之前**调 `wt_provision`（`src/vcs/worktreex.uya`）。
`resume_id` / `fork_from` / `force_session_id` 任一非空就早退，交给认领
（§1.3）。建成之后 `agent_workspace_apply` 把工作区切过去；**切不过去
就回滚**（`wt_reset` + `wt_set_on(false)`），退回原工作区继续干活。

**工人**那棵：由**子进程自己**建 —— `deleg_worker_ws_provision`
（`src/agent/deleg_tui.uya`，headless 与 TUI 两条跑法都调它）。父侧拿
到的是一份 `&const Config`，改签名要牵动多个调用点，而子进程里配置本
来可变、sid 也在手上。三条判据缺一不可（`deleg_worker_wt_want`）：

* ralph 例外 —— 同一任务跨轮迭代要留住未提交改动，逐轮换树会丢；
* 必须是真子代理，且父进程已预生成会话 id；
* 进程级 worktree 模式开着（`/worktree off` 之后不再往盘上建东西）。

真正落盘的是 `wt_worker_provision_ws`（`src/vcs/worktreex.uya`）：

* 幂等 —— `wt_worker_find_ws` 说「分支在且已注册」就直接返回；
* 基 = **调用方工作区当前 HEAD 的提交**，不是 `main`（监工已经提交的
  东西必须在工人的起步树里）；
* 分支已存在但没有注册（上一次 `worktree add` 半途失败，或**整棵树被回收
  之后又续派**）⇒ 不带 `-b`，把树挂到那条分支上；后一种必须留回执，
  见 §1.7；
* **失败软退**：非 git 仓 / git 不可用 / `add` 失败 ⇒ 一字节不改，工人
  继续用父的 workspace（`worktree workers` 于是显示「从没建过」）。

换租的顺序要紧：**先**把原 `c.workspace` 抄进 `c.parent_workspace`（验收
工人靠它知道往哪儿合），**再**把 `c.workspace` 换成自己的树。孙代理自动
成立：父是工人时它的 `parent_workspace` 就是工人树，合并方向逐级向上。

### 1.2 名字怎么来

`wt_slug(sid)`：会话 id 里 `[A-Za-z0-9]` 保留、其余一律变 `-`、**截到 40
字节**，全空则 `"session"`。路径
`<主工作树>/.git/dsh-worktrees/<slug>`（`WT_ROOT`），分支
`dsh/<slug>`（`WT_BRANCH_PREFIX`）。放 `.git` 下的理由是 glob/grep 会剪掉
`.git` 子树，每个文件不会被搜出两遍。

命名是**确定性**的，于是谁都不必记盘：`worktree workers`、状态行、收尾
入口全都按 sid 现算。代价是 40 字节之后的差异会被抹平 —— 两个 sid 若
slug 相同就是同一棵树，自测里挑「错的 sid」时要保证截断之后仍然不同。

### 1.3 谁认领

`wt_adopt`（`src/vcs/worktreex.uya`，P147）：进程重启 / `--resume` 之后
`WtState` 是空的，但工作区已经跟着会话回到那棵树里，按**磁盘事实**认回
来，不重建、不落盘。**四条**校验缺一不认（宁可返回 false —— 行为退回
「什么都没有」，不会更糟）：

1. `ws` 在主工作树 `<main>/.git/dsh-worktrees/` 之下，且 `main != ws`；
2. 分支带 `dsh/` 前缀，去掉前缀后**逐字节等于** `ws` 的目录名；
3. 给了 sid 时目录名还必须等于 `wt_slug(sid)` —— 别的会话的树绝不认领；
4. 分支 != 基分支（基分支按 `wt_detect_base(主工作树)` 现探，不猜历史值）。

另有一条前置：`phase == READY` 时只认「磁盘路径 == 当前工作区」那一份
—— fork 继承来的父 READY 不许冒充成工人自己的状态。调用点四处：
`wt_provision` 的第一次尝试、`wt_tool_worktree` 的每个动作之前（老会话
第一次调用即自愈）、`agent_worktree_begin` 对子代理那一支，以及
**恢复会话**那一路（`ag_title_prompt.uya` 里读回 meta 之后的
`wt_adopt(cfg, meta.id, …)`）—— 工作区已经回到 worktree，状态必须在
**第一句 prompt 之前**认回来：system prompt 的 worktree 段、写闸门、
finish 都按它求值，晚一步就是「工作区在树里、worktree 段说没有」。
`wt_foreign_worktree` 是同一套解析少了第 3 条（回答「这是不是**某个**
会话的树」），P147 的嵌套守卫用的就是它（§2.5）。

### 1.4 进程也要搬进去

子进程是 fork 出来的、不 exec，不 chdir 就一直站在父的 cwd 上。而「还有
没有人在这棵树里」这条判据读的是 `/proc/<pid>/cwd`。这条不是收尾的礼貌
问题，而是回收判据能不能看见在册工人 —— 见不变量 INV-1（§2.1）。

### 1.5 谁提交 / 合并 / 删除

`worktree` 工具的三条工人动作在 `src/agent/ag_wt_worker.uya`
（`wt_worker_tool`），两条路最后都进
`wt_worker_settle_ws`（`src/vcs/wtworker.uya`）：

| 路 | 谁 | `worker` 参数 | 合并目标工作区 |
|---|---|---|---|
| A | 根会话（监工） | `sub-N` 或裸 `N`（`deleg_id_parse`） | `cfg.workspace` |
| B | 固定验收工人 | 生产者的 **sid 字符串** | `cfg.parent_workspace` |

入口侧的闸门（路 A）：槽位还在 `DELEG_RUNNING` 就拒（`git worktree
remove` 会把它正在用的工作目录一起删掉）。入口侧的闸门（路 B，
`wt_worker_accept_settle`）：没点名、点名自己（`cfg.force_session_id`）、
没有父工作区（ralph / 非 git / `/worktree off` 的回退）三种一律硬拒 ——
自收口等于让没验过的改动直接进监工分支。

`wt_worker_settle_ws` 的**实际顺序**（顺序本身就是判据，别调）：

1. 定位：`wt_worker_find_ws` + `wt_main_worktree`（都要现算）；
2. **闸门① `wts_live_guard`** —— 排在一切改状态的动作之前；
3. `merge=true` 才做：`wts_commit_worker`（status → `add -A` → commit，
   干净就跳过）→ `wts_merge_worker`（目标工作区已有 `MERGE_HEAD` 先拒，
   那是别人的活；`merge --no-ff --no-edit`；**只有真冲突才 abort，且
   abort 之后复核 `MERGE_HEAD` 真的没了**才敢说「已 abort」）；
4. **闸门② `wts_remove_guard`** —— 排在删树与删分支之前；
5. `wts_remove_tree`（`worktree remove --force`，失败退 `worktree
   prune`）→ `wts_delete_branch`（`branch -D`）→ 回执。

`worker-discard` 就是 `merge=false`：跳过第 3 步，但**两道闸门照过**
—— 树里有活进程整单拒，commit 没抓到的真活照样拒删。全程
`g_wt` / `g_wt_on` 一个字节不动（那是调用方自己的状态）。删不掉的麻烦
只写 note、不改成功语义（合并已经发生，回滚不了）。

### 1.6 什么时候被静默清扫

三个会动到工人树的清扫入口，判据同一套（P49 四条）：

* `ag_sweep_after_verify` —— `goal complete` 落盘成功之后调，仓库参数取
  `cfg.workspace`，不节流；
* `ag_sweep_on_worker_settle` —— `deleg_settled` 末尾调，仓库参数取
  `g_sess.cwd`，5 min 节流（`AG_SWEEP_MIN_MS`）；
* `worktree action=reclaim` —— 用户 / 监工显式，仓库参数取
  `wt_state().repo_root`，空则退到 `wt_repo_of`；**子代理直接拒**。

前两个静默入口都在 `src/agent/ag_sweep.uya`，**子代理一律不扫**
（`is_subagent` / `deleg_depth > 0` 直接返回 —— 子代理共享父的现场）。
内核 `ag_sweep_core`：`ag_sweep_repo` 定位仓库 → `wt_reclaim_scan` +
`tmp_sweep_run` → 真清了东西才落一条 `session/sweep` 事件并往 `out` 追加
**恰好一行**摘要（明细不进 `out`；工人结算那条路连摘要都丢掉，所以
留痕只能靠事件）。

回收判据（`wt_reclaimable`，`src/vcs/wtreclaim.uya`）**四条全中才动**，
求值顺序也刻意排过：先判 ④（最便宜、最能挡住「邻居正在用」），再 ②，
再 ③：

① 范围：本会话自己那个 READY 树，或 `reclaim` / 静默扫描发现的 `dsh/*`
残留；② `git status --porcelain`（**不带 `--ignored`**）全空；③
`rev-list --count base..branch == 0`；④ 没有任何活进程把它或它的子树当
cwd（`wt_any_cwd_under`）。判定之外还有一道 `locked`：
`wt_reclaim_consider` 见到 `locked` 明确保留，`dsh/` 前缀之外的树（含
主 checkout）一根汗毛不动。

**删除交给 git**：`worktree remove`（不带 `--force`）与 `branch -d`
（不是 `-D`）—— 这两道比我们的判据更硬，判据判错了也删不掉有内容的
东西。目录那条路扫完再扫孤儿分支（`wt_reclaim_branches_scan`），顺序有
意：否则同一分支被看两遍。

会话退出另有兜底 `wt_reclaim_own`（只清本会话那个，`skip_pid` 传自己
以免自锁），必须排在 `sess_close` **之前** —— 结果要落一条
`session/worktree`（`action=reclaim`），日志句柄一关就写不进去。

`session/sweep` 事件的字段（走 `sess_begin` / `sess_end`，形状
`{"type":"session/sweep","seq":…,"data":{…}}`）：

| 字段 | 含义 |
|---|---|
| `entry` | 哪个入口：`after_verify` / `worker_settle` |
| `n_worktree` / `n_temp` | 真清掉的 worktree/分支数与临时条目数 |
| `truncated` | `details` 是否被上限截断 |
| `details` | 被清对象的标识：worktree 是「`<分支> at <路径>`」，tmp 是路径 |

明细由 `ag_sweep_log_take` 从两份现成 Buf 里搬（前缀 `  reclaimed ` 与
`removed `），上限 8 条 / 600 字节，超出置 `truncated`。`--no-save` 的
会话没有这条事件 —— 那不是 bug，是「没开日志」。

### 1.7 回收之后又被续派：幂等重建必须留回执

同一个 sid 第二次派下来时，`deleg_worker_ws_provision` 照旧调
`wt_worker_provision_ws`，而它是幂等的。盘上于是有三种形状，行为**必须**不同；
判据只用磁盘事实（不新增全局、不读 env、不看进程表），由
`wt_worker_reclaimed_ws`（`src/vcs/wtworker.uya`）回答：

| 形状 | 含义 | 行为 |
|---|---|---|
| 分支不在 | 这个 sid 从没建过独立工作区（连分支一起删的那类由 `session/sweep` 留痕） | 正常新起，**不多话** |
| 分支在 + 目录在 | 上一轮那棵树还在原处 | 正常续派，不多话 |
| **分支在 + 目录不在** | 那棵树已被回收（discard / 清扫 / 收口） | 原地新建挂回该分支，**必须给回执** |

第③种为什么危险：新树挂回的是**原分支**，已提交的东西还在，未提交的没了，
而工人自己以为两样都在 —— 它会按记忆报告路径、行号与「我改过 X」。真机两起
见 INV-6（§2.6）。

判据必须取在 `wt_worker_provision_ws` **之前**：树一建回来，这个形状在盘上
就再也读不出来。结果记进 `cfg.wt_reclaimed`（`Config` 的新字段，与
`parent_workspace` 同一口径：子在建树前记下、不往孙子传）。两处出口：

* **工人的 system 段** —— `wt_section_worker_into(out, manifest, reclaimed)`
  在 READY 档的标题与 `Worktree:` 行之间插一段事实陈述（`wts_reclaim_into`），
  说全三件事：上一轮那棵工作树已经没了 / 分支还在、丢的是工作树 / 未提交的
  改动不在；再给可执行出口：按**原路径原分支**
  `git -C <parent workspace> worktree add <path> <branch>` 把树重建再继续，
  别在别的目录上干活。不是警告腔，也不替工人决定「那你别干了」。
  `reclaimed=false` 时一个字节都不多（默认档的字节形状有基线钉子）；
* **会话事件** —— `agent_wt_reclaim_log`（`src/agent/ag_wt_worker.uya`）往
  工人**自己**的会话日志落一条 `session/worktree`，字段
  `action=worker_rebuilt` / `sid` / `branch` / `worktree_path` /
  `reclaimed=true`。事件名复用既有的那一族（finish / discard / reclaim 都在
  它里面），只加字段、不新开近似名。路径与分支按 sid 现算
  （`wt_worker_names_ws`），**不读 `g_wt`**：续派那条路上工人未必已经把 fork
  继承来的父状态换成自己的树（认领点在 `agent_worktree_begin` 与 `--resume`
  两处）。调用点是 `agent_history_begin` 的 `defer`：那时会话刚开着、system
  prompt 也已经求过值（段里那句比事件先落），落完清标记 ⇒ 每进程恰好一条。

## 2. 六条不变量

每条写四件：**是什么 / 谁守 / 破了会怎样 / 怎么被测住**。

### 2.1 INV-1：工人进程站在自己的树里

* **是什么**：子进程建完自己的树之后必须 `chdir` 进去，配置与进程 cwd
  两边都对得上。
* **谁守**：`deleg_worker_ws_provision` 里那段 `sys_chdir`
  （`src/agent/deleg_tui.uya`，best-effort：目录没建出来就退回改之前的
  行为）。**读它的人**是 `wt_any_cwd_under`（`src/vcs/worktreex.uya`），
  两处用它：`wt_reclaimable` 的判据④ 与 `wts_live_guard`。
* **破了会怎样**：不 chdir 时工人在两次 bash 之间（流式思考、
  read/write/edit 都不动 cwd）在判据④ 里**根本不存在**，于是「干净 +
  零提交 + 没锁」的在册工人树会被别的会话、或本会话的静默清扫当垃圾连
  树带分支删掉。真机两起：一起删掉正在改码的工人，一起删掉刚建好的空
  树（`c15aa0c`）。
* **怎么被测住**：`st_wt_worker` 轮腿⑪ —— 把进程 cwd 真切进夹具树，再
  跑 `wt_reclaim_scan`，断言在册工人没被回收。这条腿**必须**用
  `<夹具>_cwd` 那棵独立仓：`wt_reclaim_scan` 会清掉该仓里所有能清的树，
  跑在主夹具上会替前面几条腿拆现场。

### 2.2 INV-2：空工作区绝不猜仓库

* **是什么**：仓库定位拿不到就返回 false，宁可少清，不可误删。
* **谁守**：`ag_sweep_repo` 的 `wsn == 0 ⇒ return false`
  （`src/agent/ag_sweep.uya`）。
* **破了会怎样**：`wt_repo_of` 把 `ws` 原样喂给 `git -C <ws>`，而空串在
  git 里等于「不切目录」—— 实测 `git -C '' rev-parse --show-toplevel`
  返回的是**进程 cwd 所在的仓库根**，也就是「碰巧站在哪个仓」。两个入口
  都可能带空 `ws`（`cfg_default()` 的 workspace 就是空串；恢复 / 异常路
  径的 `g_sess.cwd` 不保证非空）。定位一错，`wt_reclaim_scan` 就把别人
  的现场当自己的垃圾扫 —— 那四条判据只看被扫的那棵树自己干不干净，完全
  不认识「这不是本会话的工作区」。现场：`--selftest` 跑到 tui-turn 那一
  轮时，一个 /tmp 克隆里两棵诱饵会话树连同 `dsh/decoy-clean` 一起消失；
  本会话四起丢树里有一起的触发点是 `subagent/end` →
  `ag_sweep_on_worker_settle` → 全仓 `wt_reclaim_scan`（`db5ed75`）。
* **怎么被测住**：`st_sweep` 腿 4 —— 隔离仓 + 一棵干净零提交未 lock 的
  诱饵树：空 `ws` 不删，非空 `ws` 照删。

### 2.3 INV-3：静默清扫真清了东西必须留痕

* **是什么**：`ag_sweep_core` 清掉东西（`n_worktree + n_temp > 0`）时
  必须往会话日志落一条 `session/sweep`。
* **谁守**：`ag_sweep_log`（`src/agent/ag_sweep.uya`）。手法照
  `agent_worktree_log_cstr` / `tn_log` 两处先例：字符串一律
  `jw_str_into`，任何一步失败就静默放弃这条记录（不改全局、不碰 `out`）。
* **破了会怎样**：零留痕是修掉的缺陷本体 —— 用户屏幕上静默、日志里也
  什么都没有，丢树之后只能靠目录 mtime、`git reflog` 剩几条、甚至放诱饵
  树做实验来反推「谁删的」（§3）。
* **怎么被测住**：`st_sweep` 腿 5 正反例：真清了两半 ⇒ 事件多一条且
  `out` 仍恰好一行不含明细；已经没东西可清 ⇒ 日志一条都不许多。

### 2.4 INV-4：收口前两道闸门

* **是什么**：① 动手**之前**目标树里有活进程 ⇒ **整单拒**（此时一个字节
  都没改：没 commit、没 merge、没删）；② commit **之后**树里若还有没进
  任何提交的真活 ⇒ **拒删树、也拒删分支**。`--force` 只为可再生残留
  （`build/` 这类 gitignored 产物）开门。
* **谁守**：`wts_live_guard` 与 `wts_remove_guard`，都在
  `wt_worker_settle_ws` 里（`src/vcs/wtworker.uya`），路 A 与路 B 同过。
  闸门① 的判据是 `/proc/<pid>/cwd`，**不用 `g_deleg` 判 running** —— 那
  张槽位表是本进程的内存，验收工人自己也是子代理，它那张表里根本没有生
  产者那条槽位，跨进程修不掉（`deleg_status_at` 那道只护得住路 A）。
  `skip_pid` 传 0：连调用方自己站在那棵树里也算「有人在用」。扫不了
  `/proc`（非 Linux / 受限）⇒ 放行，宁可退回旧行为，也不把收口钉成永不
  回收的泄漏。闸门② 与 `wt_reclaimable` 判据② **同一口径**（不带
  `--ignored` 的 `status --porcelain`）；git status 自己失败 = 判不了
  （树多半已被人手工删掉）：留一句 note 放行，交给 remove/prune 收。
* **破了会怎样**：生产者还在写就被验收工人连树带分支删掉。删干净时
  **没有任何兜底**：`git branch -D` 把分支和它的 reflog 一起删（实测
  `.git/logs/refs/heads/<name>` 整条消失），没进提交的改动永久丢失；
  反过来若两道闸门做成永不回收，就退化成泄漏（真机一个月攒下 17 个残留
  / 129 MiB 加 25 条孤儿分支）。`c8e40f8`。
* **怎么被测住**：`st_wt_worker` 腿⑫（树里有活进程 ⇒ 整单拒、树与分支
  都还在；搬出来之后同一棵树照旧收口）、腿⑬（没进提交的真活 ⇒ 拒删树
  也拒删分支，回执逐条列出 porcelain；只剩 gitignored ⇒ 照样收干净）、
  腿⑭（正常路径照旧完整收口，专门防闸门做成永不回收）。

### 2.5 INV-5：夹具根在任何 git 仓之外

* **是什么**：自测 / e2e 造的仓库与家目录，根必须落在**任何 git 仓之外**
  （`/tmp` 下唯一目录，收尾必删），且宿主 env 隔掉。
* **谁守**：这是约定而不是代码断言 —— `wti_root` / `wti_make` /
  `wti_drop`（`src/selftest/st_wt_worker.uya` 文件末尾那一节，根形如
  `/tmp/uya-selftest-wt-<tag>-<pid>-<ms>`，**已存在就判红**而不是静默
  复用）；`Makefile` 的 `e2e-sessions` / `e2e-inputimage` 走
  `mktemp -d /tmp/…` + `trap` 删 + `env -i`。
* **破了会怎样**：两种不同的红。
  * （a）**位置依赖** —— `wt_provision` 的 P147 嵌套守卫读的是
    `cfg.workspace`，过去这些轮子拿「进程当前所在的工作区」当仓库根跑，
    而监工 / CI 那个工作区本身就是一棵 session worktree（或共享 checkout
    根），守卫按设计拒绝再建（note 说 already inside a session worktree），
    轮子当场红；换个目录跑又绿 —— 红绿取决于**在哪儿跑**，而不是被测行为
    （`8c418ab`）。
  * （b）**键对不上** —— 夹具建在仓里时每次 run 都会给会话另建一条
    `<仓根>/.git/dsh-worktrees/session-<新 id>` 并搬进去，P144 的工作区
    归类于是把会话折回**主仓根**，与记录侧 `ws-a` / `ws-b` 的键再也对不
    上，默认口径只剩空态（与二进制版本无关，实测老二进制同红）
    （`3c6dc38` / `3d16ed2`）。
* **怎么被测住**：`wt_iso_nested_leg`（定义在 `st_wt_worker.uya`，由
  `tuis_tail.uya` 的 `tui_worktree_round` 调用；单跑入口
  `UYA_SELFTEST_TUI_ONLY=1`）。形状：在产品代码建出的会话树里模拟「新进
  程站进来但 sid 对不上」⇒ `wt_provision` 必须拒（FAILED + 那句 note），
  而拿**正确** sid 仍要认得回来并 discard —— 守卫是「认不回来才拒」，不
  是一律不建。改成隔离仓之后这条不再被「进程恰好站在一棵真树里」顺带
  命中，所以要显式一条腿钉住。

### 2.6 INV-6：工作区被重建过这件事必须让工人知道

* **是什么**：工人被续派时，如果它上一轮那棵工作树已经不在了（分支在、
  目录不在），它**一定**能在 system 段读到那句事实陈述，它自己的会话日志里
  也一定有一条 `session/worktree`（`action=worker_rebuilt`）；而分支也不在
  （正常新起）或树还在（正常续派）时，这两样都**不许**出现。
* **谁守**：判据 `wt_worker_reclaimed_ws`（`src/vcs/wtworker.uya`，只看磁盘
  事实）；置位 `deleg_worker_ws_provision`（`src/agent/deleg_tui.uya`，必须
  排在 `wt_worker_provision_ws` **之前**，且只在树真建回来之后才置位）；两处
  出口 `wts_reclaim_into`（`src/vcs/wtworker.uya`）与 `agent_wt_reclaim_log`
  （`src/agent/ag_wt_worker.uya`，由 `agent_history_begin` 的 defer 驱动）。
* **破了会怎样**：工人站在一棵刚建出来的空树上，按上一轮的记忆报告路径、
  行号与「这块我已经改过」，而监工收到的是一份**看起来完整**的交付 —— 比
  直接崩掉更坏，因为没人知道它在讲旧事。真机两起同一形状：监工过早对验收
  工人链调了 `worker-discard`（那棵树整条链共用），之后续派同一位工人，它
  跑到一半才发现脚下没树，只能自己 `git worktree add` 重建，上一轮的取证
  中间产物全没；另一名单干人自报「树被外部回收，我重建后继续，交付不受
  影响」—— 那次恰好还没写东西，不能当常态。根会话那条路早就有等价回执
  （`wt_section_into` 的「the worktree is gone … call action "start"」），
  缺的一直是工人这一侧。
* **怎么被测住**：`st_wt_worker` 轮腿⑮⑯⑰，三个方向齐：⑮ 造「分支在 + 目录
  不在」的形状 ⇒ 判据响、真入口置位、段里三件事与出口那句齐全、事件恰好一条
  且字段逐项对得上，并钉住「`reclaimed=false` 档从 `Worktree:` 行往后与带回执
  那一档逐字节相同」（默认档不许被污染）；⑯ 全新 sid（分支也没有）⇒ 不响；
  ⑰ 分支与树都在 ⇒ 不响、真入口不置位，且共享工作区档（没分到树）绝不插话。
  负例自证：把 `wt_worker_reclaimed_ws` 临时摆成恒假 ⇒ 腿⑮ 当场红。

## 3. 排障手册：树不见了怎么查

按这个顺序查，前三步都是只读。

**第一步：会话日志里找 `session/sweep`。** 日志在
`<home>/sessions/--<归一化 cwd>--/<session-id>/session.jsonl`（一行一个事
件）。有 ⇒ 清扫干的，`entry` 说是哪个入口、`details` 直接给出被清对象的
「分支 at 路径」；`truncated` 为真时后面还有没记全的。没有 ⇒ 三种可能：
`--no-save` 的会话（日志本来就关着）、不是清扫干的、或清的是别的仓的
树（事件落在**那个**仓的会话日志里）。

**第一步之二：被回收的那棵树，有没有又被续派过？** 工人这一侧现在自带答案：
它的 system 段里若出现「Your previous working tree for this session is gone」
那句，或它的会话日志里有一条 `session/worktree`（`action=worker_rebuilt`，
字段 `sid` / `branch` / `worktree_path` / `reclaimed=true`），就说明幂等重建
**已经发生过** —— 未提交的改动在重建那一刻就不在了。不用再靠目录 mtime 与
reflog 反推（INV-6，§2.6）。

**第二步：`git worktree list --porcelain`。** 块结构是
`worktree <path>` / `HEAD <sha>` / `branch refs/heads/<name>` / 可选
`locked`，主 checkout 排第一。目录被手工 `rm` 掉但注册还在 ⇒ 这一条照旧
列出，那是 `git worktree prune` 该摘的东西（`wt_reclaim_one` 与
`wts_remove_tree` 失败时都退到这条）。注册本身在
`<repo>/.git/worktrees/<目录名>`，里面留着 `gitdir` 与 `HEAD`：目录和分支
都没了这里也可能还留着，是「曾经有过」的独立证据。

**第三步：`git reflog`，并读懂它为什么可能只剩一条。** 一棵建好之后从
没 commit 的工人树，分支 reflog 只有建行那一条 `branch: Created from
HEAD`。而 `branch -D`（`wts_delete_branch` 用的就是它）会把 ref 与它的
reflog 一起删掉 —— 实测 `.git/logs/refs/heads/<name>` 整个消失。所以：

* **一条都不剩** ⇒ 连分支一起被删了（worker-discard、
  验收工人 worker-finish、或 reclaim 之后补的分支删除）；
* **只剩 `branch: Created from …`** ⇒ 分支还留着，但那棵树从没干活；
* **目录没了分支也没了** 而 `session/sweep` 里没有它 ⇒ 不是本会话的清扫
  干的，去看是谁手工 `prune` + `branch -D`。

**第四步：`/proc/<pid>/cwd` 确认「还有人在用」。** 逐 pid
`readlink /proc/<pid>/cwd` 比前缀。产品的匹配口径（`wt_any_cwd_under`）
比子串测试严：路径**相等**、或「前缀 + `/`」（子树）、或目录已删之后的
`"<path> (deleted)"` **恰好**接在后面。别用「绝对路径里含
`/.git/dsh-worktrees/`」这种子串判断 —— 那是 P147 明确否掉的口径，
`build/` 下的夹具同样含这个子串，会误报。

**第五步：分清是哪条路删的。** 会删工人树的只有四条，各自的留痕与
护住它的判据都不同：

* 验收工人 `worker-finish` / `worker-discard` —— 留工具回执（`merged` /
  `removed worktree`，或两道闸门的 error 原文）；由 INV-4 护住。
* 根会话 `worktree reclaim`（子代理被拒）—— 留动作回执里的逐条
  `reclaimed` / `kept`；由 P49 四条加 `locked` 护住。
* 静默清扫（两个入口）—— 留 `session/sweep` 事件（INV-3）；由 P49 四条
  加 INV-2 护住。
* 会话退出 `wt_reclaim_own` —— 留 `session/worktree`
  （`action=reclaim`）；由 P49 四条护住，`skip_pid` 传自己。

**防丢**：给自己的树立刻 `git worktree lock <path>`。`locked` 的树在
`wt_reclaim_consider` 里明确保留（note 是「locked on purpose」），一条
都不会被清扫碰。实测补一刀：`git worktree remove --force` 对 locked 的
树**一次 --force 不够**（git 要 `-f -f`），所以 lock 也挡得住产品代码里
那条单次 `--force`（`wts_remove_tree`）—— 但别拿这条当免死金牌：锁是
给回收判据看的，不是给自己收口用的，收尾前记得 `unlock`。

## 4. 给监工的三条纪律

1. **固定验收工人那棵树，在会话结束前不要 discard。** 它按 sid 幂等复用
   （同一 sid 第二次 spawn 直接认回原树），提前删掉等于把「已经合进去多
   少」的现场拆了。正确时机：全部生产者合并完（`worktree workers` 不再
   列出生产者树）之后，清它那棵空树**一次**。
2. **所有自测 / e2e 只在已 lock 的自己树里跑。** `make` 的 `workdir` 始
   终指着自己的 worktree，不在共享 checkout 根跑内置自测 —— 静默清扫的
   仓库参数来自进程站的位置（INV-2 治的就是这个），在共享根上跑一次
   `--selftest`，同仓**邻居会话**的树就是代价。
3. **破坏性取证必须当场恢复并自检。** 为了验「闸门真会挡」而制造的形状
   （活进程站在树里、留一堆没进提交的真活）必须在同一轮里搬干净，并跑一
   条**正常收口**的腿（腿⑭ 那个形状）确认闸门没被自己的取证做成永不回
   收的泄漏；夹具仓本身按 INV-5 的三条纪律走（唯一根 + `defer` 必删）。

## 5. 复核过的代码位置

* **回收判据与删除兜底** —— `src/vcs/wtreclaim.uya`：
  `wt_reclaimable`、`wt_reclaim_one`、`wt_reclaim_consider`、
  `wt_reclaim_branches_scan`、`wt_reclaim_own`。
* **工人树收尾与两道闸门** —— `src/vcs/wtworker.uya`：
  `wt_worker_settle_ws`、`wts_live_guard`、`wts_remove_guard`、
  `wts_remove_tree`、`wts_merge_worker`。
* **续派回执的判据与文案** —— `src/vcs/wtworker.uya`：
  `wt_worker_reclaimed_ws`、`wt_worker_names_ws`、`wts_reclaim_into`、
  `wt_section_worker_into`；`src/agent/ag_wt_worker.uya`：
  `agent_wt_reclaim_log`、`wt_reclaim_field`。
* **静默清扫与留痕** —— `src/agent/ag_sweep.uya`：
  `ag_sweep_after_verify`、`ag_sweep_on_worker_settle`、`ag_sweep_repo`、
  `ag_sweep_core`、`ag_sweep_log`、`ag_sweep_log_take`、
  `AG_SWEEP_MIN_MS`。
* **工人建树与 chdir** —— `src/agent/deleg_tui.uya`：
  `deleg_worker_ws_provision`、`deleg_worker_wt_want`。
* **建树 / 命名 / 认领 / 还有人在用吗** —— `src/vcs/worktreex.uya`：
  `wt_provision`、`wt_worker_provision_ws`、`wt_worker_find_ws`、
  `wt_slug`、`wt_adopt`、`wt_adopt_validate`、`wt_foreign_worktree`、
  `wt_any_cwd_under`、`wt_main_worktree`。
* **工具入口** —— `src/agent/ag_wt_worker.uya`：`wt_worker_tool`、
  `wt_worker_accept_settle`、`wt_worker_list_into`。
* **顶层接建与 `reclaim` 动作** —— `src/agent/ag_workspace_model.uya`：
  `agent_worktree_begin`、`wt_tool_worktree`。
* **会话退出兜底** —— `src/agent/ag_title_prompt.uya`：
  `agent_session_close`、`agent_worktree_reclaim_on_exit`。
* **临时文件清扫** —— `src/vcs/tmpsweep.uya`：`tmp_sweep_run`、
  `TMP_SWEEP_*`。
* **按 cwd 收口进程** —— `src/vcs/wtproc.uya`：`wt_kill_cwd_under`。
