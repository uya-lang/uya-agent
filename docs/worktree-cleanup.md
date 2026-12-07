# 工作区整理（2026-12-07）

## 目标

把 `uya-agent` 仓的工作区收干净：

1. **该合并的合并**：15 个 `dsh/session-*` worktree 里仍有未进 main 的
   有效改动（5 个），逐个验证后移植进 main，一个来源一个提交。
2. **该删除的删除**：已合入 main 的 worktree / 分支、只剩空垃圾文件
   （`nudge_changed.txt`）的 worktree、过期 stash。
3. **没有完成的列出来**：验证不过 / 半成品的改动，保留来源并写清欠什么。

## 分解

| # | 任务 | 谁 |
|---|---|---|
| T1 | 盘点：15 worktree + 17 分支 + 2 stash 分类（已合入 / 有效未合并 / 垃圾） | 监工 |
| T2 | 移植 P123（回合级「继续」不再进会话日志）→ 验收 → 提交 | worker + 监工提交 |
| T3 | 移植 P145（轮询在跑的任务不再吃掉完成通知）→ 验收 → 提交 | worker + 监工提交 |
| T4 | 落盘 openbench monitor 适配器（`testdata/`，干净可打） | worker + 监工提交 |
| T5 | 核对 d86d 残留（`\uFFFD` 转义 / `scr2` 重命名）→ 只移植缺的 | worker + 监工提交 |
| T6 | 验证 d096 的 P143（TLS/DNS）+ TLS 会话复用 WIP：完成度、能否移植 | worker |
| T7 | 两个旧 stash（10-17 / 10-20）判是否已被 main 取代 | worker |
| T8 | 删除已合入 / 垃圾的 worktree + 分支（含 2 个无 worktree 的旧分支） | 监工 |
| T9 | 汇总：未完成项清单 + 最终 `make build` / `make lint-size` | 监工 |

## 验收

- `make build`、`make lint-size` 在 main 上通过。
- 每个被接收的来源各有自己的 `UYA_SELFTEST_*_ONLY` 轮次 PASS：
  - P123 → `UYA_SELFTEST_RETRY_ONLY=1`
  - P145 → `UYA_SELFTEST_NOTIFY_ONLY=1`
  - d86d 残留 → `UYA_SELFTEST_TUI_ONLY=1`
- 每个来源一个 commit（只暂存该来源的路径），提交信息带验收证据。
- 最终 `git worktree list` 只剩 main + 本会话 worktree；未完成的分支与
  原因写进报告。

## 风险

1. 老分支落后 main 200+ 提交：补丁直接打会冲突，必须按 main 现状重写
   意图，不能机械 `patch`。
2. TLS 那一路（P143 + 会话复用）改动面 1700 行，且未提交部分在
   `uya/stdlib` 里：可能半成品。验证不过就**不合并**，原样保留并列欠账。
3. 并发 worker 改同一文件（`DESIGN.md` 被两个来源追加）会打架：
   worker 只在各自的 `/tmp` 副本里改代码，文档由监工串行改。
4. 删除 worktree 前必须确认分支已合入（`git rev-list --count main..branch`
   为 0），否则丢工作。

## 结果（2026-12-07 收工）

**合并进 main（4 个提交）**

| 提交 | 内容 | 来源 worktree |
|---|---|---|
| `c7520a2` | P123：回合级「继续」只进历史、不进会话日志（+DESIGN §19.55 / README） | session-380a1920 |
| `a1f6782` | openbench monitor 对照臂（`testdata/` 两个 py） | session-06e4a714 |
| `5ac6df3` | `tuis_bad_bytes.uya` 43 处字面 U+FFFD → `\uFFFD` 转义 | session-d86d6f44 |
| `2a33670` | P143：指纹库整库满轮换 + DNS 进事件循环 + ec_p256 死代码（+DESIGN §19.56） | session-d096f7b5 |

**判为已被 main 取代、不合并**

- P145「轮询在跑的任务不再吃掉完成通知」（session-23927a2b）：main 已有
  `7f7bae9`（job 侧 `noted` 存取回 + 自测腿 `subagent-peek-notify`）与
  `deleg_tool_output` 的「入口已终态才销号」；旧 WIP 写法更粗，不重复合。
- `rt_join2` 的 `@async_fn`（session-d86d6f44）：main 早已是
  `export @async_fn`。
- 会话索引 / monitor P0-P3（session-04d0981d）：`sessidx.uya` 与 main 逐字节
  相同，其余经 `62433f4` 合入。

**删除**

- 13 个已合入或垃圾分支 + 对应 worktree（8 个 ahead=0 的、session-04d0981d、
  以及合并完的 380a1920 / 06e4a714 / 23927a2b）；`dsh/session-f9443a9d` 是
  自测造出来的残留分支（无 worktree），一并删。
- 2 个无 worktree 的旧分支：`codex/freeshare-resume-model`、
  `session-bb3106d2-a3ba-4637-a828-cdce8c11`。
- 8 个只剩空 `nudge_changed.txt` 的 worktree。
- 2 个 10 月旧 stash（`8df5eaf P107` / `P88 settings line`）：逐符号核对
  全部已在 main，drop；补丁存档在 `/tmp/cleanup/stash/`。

**未完成（保留来源）**

- **TLS 会话复用**——分支 `dsh/session-d096f7b5`，tip `90acf35`（WIP 提交）。
  自测全绿但工程面未收口：① `https_server_handshake` 成功后没有
  `tls_session_cache_store`（生产进程里服务端缓存恒空，服务端复用只有
  「客户端/服务器同进程」的夹具能跑）；② `handshake.uya` 新增 33 处行宽
  >80 码点（`uya/` 不在 `make lint-size` 扫描范围内，要自己量）；③ 没有
  DESIGN 章节。
- **P7 外部 CLI（v2）**——`docs/monitor-todo.md` 里只到设计：适配器选择、
  `--allow-external-workers` + read-only 禁用、prompt/out/JSON 解析/超时/
  非零退出、fake CLI fixture、安全边界文档，6 项未做。

**未动**

- `session-f5d2144f`：另一个在跑的会话（「排查 max_tokens 报错」），在 main
  上、工作区干净，与本次改动的路径无重叠。