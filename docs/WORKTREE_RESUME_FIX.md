# worktree `finish` 经常无效 —— 恢复会话后 `WtState` 丢失（P147）

> 用户报的：「修复 worktree finish 经常无效的问题」。本文是这次修复的**设计 + 验收清单**。
> 代码改动全部落在 `src/vcs/worktreex.uya` + 两个接入点；本文只描述口径，不重复源码。

## 1. 现象（真机日志 + 可复现）

1. **恢复过的会话里 `finish` 直接报错**：`error: no worktree is provisioned for this session`。
   扫描 `~/.uya-agent/sessions` 最近的日志：这条回执出现 **32 次、横跨 29 个会话**
   （扫描窗口内最早 11-13；包含 root 会话在 `--resume` / 重启后立刻 finish 的场景，
   例如 11-29 14:35 的 `fix: 切会话模式后 system prompt 的模式段不重建（P145）`）。
2. **紧接着 `start` 也救不回来**：`error: no worktree could be provisioned: git worktree add failed`
   —— 路径已被那个「还活着但没人认得」的 worktree 占着，`git worktree add` 只会拒绝。
3. **写闸门同时失效**：恢复后工作区按会话日志回到了 worktree（P34 行为是对的），但
   `g_wt.repo_root` 是空的 ⇒ `wt_guard_path_crosses` / `wt_guard_bash_crosses` 不拦，
   共享 checkout 的「只读」纪律在恢复后的会话里**静默消失**。
4. **会话自己显示的位置是对的**：启动行仍是
   `[session] 工作区跟随会话：<repo>/.git/dsh-worktrees/session-…` —— 所以用户看到的是
   「明明在里面，却说什么都没有」。

### 真进程复现（/tmp/wt_repro.sh，用 build 出来的二进制）

```
round1: 会话启动 → 自动 provision → 往 worktree 写 added.txt → 退出（文件未提交，残留保留）
round2: --resume <sid> → 工作区跟随到同一个 worktree
        /worktree status → no worktree:
        /worktree start  → error: no worktree could be provisioned: git worktree add failed
        /worktree finish → error: no worktree is provisioned for this session
结果：主检出没有 added.txt，worktree 目录与 dsh/* 分支原样留着。
```

## 2. 根因

`WtState` 是**进程级全局**（`g_wt` / `g_wt_on`），**从不落盘**；而
`agent_worktree_begin` 对 `resume_id` / `fork_from` / `force_session_id` 一律 early-return
（原意：恢复/派生时不要**再建**一个）。两件事叠在一起：

- 恢复路径只把**工作区**搬回 worktree（`agent_session_workspace_pick`），
- 却没有任何一步把 `phase / repo_root / worktree_path / branch / base` 填回来。

于是 `wt_finish` 第一步的 `phase != WT_PHASE_READY` 就成了「经常无效」；
`start` 走 `wt_provision`，路径已存在 ⇒ `worktree add` 失败；
`wt_section_into` 的提示词段按 NONE 给文案，模型被引导去 `start`，再撞一次墙。

**这是「状态没跟着会话回来」，不是 git 不会合并** —— 所以修法不是把状态写进日志，
而是**认领**（adopt）：工作区已经在那个 worktree 里，就按磁盘上的事实把它认回来。

## 3. 修法：`wt_adopt`（认领，不重建、不落盘）

新增 `export fn wt_adopt(cfg, sid, sidn) bool`：

1. `git -C <cfg.workspace> worktree list --porcelain`；
2. 第一条 `worktree <p>` = **主工作树**（共享 checkout）；找到 `p == cfg.workspace`
   的那条 stanza，取它的 `branch refs/heads/<b>`；
3. **严格校验（缺一不认，宁可 false）**：
   - `ws` 在主工作树 `<main>/.git/dsh-worktrees/` 之下（前缀 + `/` 边界）；
   - 分支带 `dsh/` 前缀，且**分支名去掉前缀 == 目录名**；
   - 给了 `sid` 时，目录名还必须 `== wt_slug(sid)`（**别的会话的 worktree 绝不认领**）；
   - 分支 != 基分支；`cfg.is_subagent || cfg.deleg_depth > 0` ⇒ false；
4. 成功：`wt_reset` 后填 `repo_root / worktree_path / branch / base`（每个都补尾 NUL，
   与 provision 同口径）、`phase = READY`、清 note，返回 true。

`base` 用 `wt_detect_base(主工作树)` **重新探测**（不猜历史值）：共享 checkout 切过分支时，
以现在的事实为准 —— 与 `wt_finish` 的 `git checkout <base>` 口径一致。

### 三个接入点

| # | 位置 | 为什么 |
|---|---|---|
| 1 | `wt_provision` 开头（子代理判定之后） | 新进程**第一次** provision（含工具 `start`、自动 provision）就先认领；不认领才走 `worktree add` |
| 2 | `wt_tool_worktree` 入口（动作解析后、分发前） | **老会话也能自愈**：修复前创建的 worktree、任何动作（status/finish/discard/start/reclaim）第一次调用就认回来 |
| 3 | `agent_session_open` 恢复分支（workspace_pick 之后、`agent_hist_from_log` 之前） | system prompt 的 worktree 段、写闸门、finish 在**第一句 prompt 之前**就是对的（顺序同 P146 的模式恢复） |

### 附带硬化（同一个用户可见面）

- `wt_provision`：工作区**本身已经是一个 dsh worktree** 却认不回来（sid 对不上）时，
  `FAILED` 的 note 说人话（「这个工作区已经在某个会话的 worktree 里；在共享 checkout 里
  start，或直接在当前目录 finish」），不再只剩 `git worktree add failed`。
  判据是**精确探针** `wt_foreign_worktree`（与认领共用 `git worktree list --porcelain`
  的解析，只跳过「目录名 == slug」那条）—— **不是**路径子串（第一版用子串，误报
  「在 worktree 的 `build/` 下跑的普通仓库」，见 §7 返工记录）。
- `wt_status_into`：`NONE` 且 note 为空时给可操作文案（`worktree start`），
  不再输出空尾巴的 `no worktree: `。

## 4. 验收（按顺序，一次跑完）

| # | 命令 | 断言 |
|---|---|---|
| 1 | `make build` + `make lint-size` | 静态链接 + link-audit；三铁律（文件 ≤2000 行 / 函数 ≤100 行 / 行宽 ≤80 码点） |
| 2 | `bash /tmp/wt_repro.sh`（真二进制、真 `--resume`） | 恢复后 `status` 报出 worktree；`finish` 成功；`added.txt` 进主检出；目录/分支消失 |
| 3 | 新自测轮 `worktree-adopt`（真 git fixture，进 MODEL 快档） | ① 正确 sid 认回（repo_root/branch/base 逐项断言）→ finish 成功；② 错误 sid 不认；③ 子代理不认；④ 认不回来时 `start` 的 note 是人话 |
| 4 | `make e2e-worktree`（新增 resume leg） | 真进程两段式：建会话→写文件→退出→`--resume`→`/worktree finish` ⇒ 合并 + 删除 |
| 5 | `make check` + `make selftest` | 仓的验收纪律（§5），全量 |

## 5. 风险与非目标

- **误认领**：四条校验 + 分支/目录/slug 三重一致；只认 `dsh/` 前缀；认不出就 false
  （行为退回今天的样子，不会更糟）。
- **不落盘**：日志格式不动。落盘会引出「日志说 A、磁盘说 B」的新问题，而且**旧会话**
  永远修不好；认领法对修复前创建的 worktree 同样生效。
- **不自动解冲突**：冲突仍然要人/模型解（P114 的结论不变）。冲突回执可执行化单独提交。
- **非目标**：DSH preset 的 per-session `Map` 语义；同一 worktree 被两个进程同时 finish 的锁；
  `--fork` 的子代理（共享父 worktree，本来就不许 finish）。

## 6. 后续（同一句「经常无效」的另一半，本轮**未做**）

这两项都不在本次提交里，留作后续（各自单独提交、各自带自测）：

- **P2 冲突回执可执行化**：`wt_merge_conflict_receipt` 在 abort **之前**抓
  `diff --name-only --diff-filter=U`，回执里列出冲突路径 + 给出精确命令
  （`git -C <worktree> merge <base>` → 解 → 再 `finish`）。现状只有一句泛泛的指引，
  实测同一句回执会连续出现 4 次（11-29 20:59/21:01/21:03）。
- **P3 删除失败不再谎报成功**：`wt_remove` 现在失败也返回 void，`finish` 仍打
  「removed worktree / deleted branch」并置 `FINISHED`。改成：失败 ⇒ 保留 `READY`、
  返回非零、回执给重试命令（可测：`git worktree lock` 后 finish 必须失败，
  unlock 后重试必须成功）。

## 7. 验收记录（2026-11-30，本 worktree）

| # | 命令 / 场景 | 结果 |
|---|---|---|
| 1 | `make build`（含 link-audit） | 通过（真静态，无 PT_INTERP / NEEDED） |
| 2 | `make check` | 通过 |
| 3 | `make lint-size` | 通过（`worktreex.uya` 1669 行 / `wtreclaim.uya` 552 行） |
| 4 | 真进程复现 `/tmp/wt_repro.sh`（建会话 → 写文件 → 退出 → `--resume` → finish） | 修复前：`no worktree is provisioned` + 未合并 + 目录还在；修复后：`worktree: …` + `merged …` + `removed worktree …` + `MERGED_OK` + `WT_GONE` |
| 5 | `selftest[worktree-adopt]`（MODEL 快档） | ok（错误 sid / 子代理不认 + 认回后 finish 成功 + 硬化文案） |
| 6 | `make e2e-worktree` | 通过（含新增 ⑤ resume leg：两段式真进程） |
| 7 | 误报回归（普通仓库的绝对路径含 `/.git/dsh-worktrees/`：`build/rt_probe`） | 修复前 `no worktree: … already inside a session worktree`；修复后正常 provision 出 worktree |
| 8 | `make doc-cover` | **既有欠账 4 处**（`src/term/watch.uya` 2、`src/selftest/st_goal_worktree.uya` 2）；base commit `5c3a0a8` 上同样 4 处，与本轮无关；新文件 `wtreclaim.uya` 无缺口 |
| 9 | 全量 `./build/uya-agent --selftest`（干净重编后，259 轮） | 只有 **`workflow`（u0）** 一轮红：`真 uya run` 的 `hooks.uya` 末尾多一个 NUL（`uya run` 报 `无法识别的字符 '\0'`）。**既有失败** —— 同一台机器上用改动前的已安装二进制（main 5c3a0a8 构建）跑同一轮，三行 FAIL 与 `false: u0` 逐字相同；与本轮改动无关 |
| 10 | `make e2e-worktree` 之外的环境敏感 e2e（`e2e-api` / `e2e-model` / `e2e-model-route` / `e2e-proxy` / `e2e-dns` / `p30-check`） | 用 `env -u UYA_AGENT_API -u UYA_AGENT_BASE_URL -u UYA_AGENT_MODEL -u UYA_AGENT_PROVIDER -u UYA_AGENT_PROXY -u UYA_AGENT_CONTEXT_WINDOW` 清掉**调用方 agent 自己的**环境变量后逐个通过；不清的话假网关会被 `UYA_AGENT_PROXY` 带跑偏（这是 e2e 对调用环境的既有敏感性，不是本轮改动） |

**跑 e2e 的姿势**：这些目标默认继承当前 shell 的 `UYA_AGENT_*`；在被 agent 自己启动的
shell 里跑 `make selftest` 时务必先 `env -u` 掉那一组（否则 `e2e-model` / `e2e-model-route`
等会红，且与代码无关）。`make -k selftest` 还会依次跑全部 e2e 目标 + 全量 `--selftest`。

**返工记录**：① 硬化第一版是路径子串判定，把「在 worktree 的 `build/` 下跑的普通仓库」
误判（`make e2e-worktree` 在 worktree 里跑当场红；共享 checkout 里跑看不见）⇒ 改成精确
探针 `wt_foreign_worktree`；② `worktreex.uya` 涨到 2175 行（>2000）⇒ P49 回收整段
**纯搬移**到 `src/vcs/wtreclaim.uya`（`worktreex.uya` 回到 1669 行）。
