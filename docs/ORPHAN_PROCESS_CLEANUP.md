# 会话残留进程清理 — 设计与验收

## Goal

修复「sessions 又变慢」：会话/worktree 结束后，后台进程没有随之退出，
以 `(deleted)` cwd 的形式永久空转吃 CPU/内存，逐日累积把整机拖慢。

## 现场证据（2024-11-30 实测）

- load average 16.4（44 核），28 GiB swap 已用，空闲内存 4.4 GiB。
- 6 个 `sim` 进程各占 ~100% 单核，已跑 9~14 小时，父进程都是
  `systemd --user`（pid 1235），cwd 为
  `…/x64simc6/.git/dsh-worktrees/session-<id> (deleted)` —— 即工作树早已删除。
- 手动 TERM 这 6 个后 load 降到 4.7；中途又有新 `sim` 被会话里的
  `./build.sh test` 拉起（用户已停掉那个会话）。
- ComfyUI (`python main.py --port 8188`) 常驻 37 GiB RSS + 100% CPU，
  是另一大内存压力源，但属于正常服务，不在本次修复范围。

## Root cause chain

1. `bash(run_in_background=true)` 的子进程经 `sh_child_detach_stdio()`
   调用 `setsid()` 脱离会话 → 会话退出时收不到 SIGHUP，被 reparent 到 systemd。
2. `wt_reclaimable()` 的第 4 条判据用 `wt_any_cwd_under()` 检查
   「还有没有人在这个 worktree 里」，有则**保留** worktree —— 这是对的。
3. 但 `wt_any_cwd_under()` 只认 `cw[pn] == '/'` 这种子树边界。目录被删后
   `readlink(/proc/<pid>/cwd)` 返回 `"<path> (deleted)"`，`cw[pn] == ' '`，
   于是判据 4 误判成「没人」→ 回收继续 → worktree/分支被删，进程却永远留着。
4. `wt_remove()`（finish/discard）用 `git worktree remove --force`，
   完全不检查里面还有没有后台进程 → 同样制造孤儿。
5. 这些孤儿不会被任何后续会话回收（cwd 已 `(deleted)`，git 也看不到它们），
   于是越积越多 —— 这就是「又变慢了」的机制。

## Decomposition

1. **识别**：改 `wt_any_cwd_under()`，把恰好以 `" (deleted)"` 结尾的 cwd
   识别为「仍在这个 path 里」；同时提供可枚举 PID 的底层 helper。
2. **清理**：新增按 cwd 前缀杀**进程组**的 helper（先 SIGCONT+SIGTERM，
   短暂宽限，仍活着再 SIGKILL），跳过指定 pid（调用者自己）。
3. **接线**：`wt_remove()`（finish/discard）与 `wt_reclaim_one()`（残留回收）
   在删 worktree **之前**调用清理 helper。
   回收路径只在 `wt_reclaimable()` 已通过后执行，因此不会误杀其它
   活会话的进程；`wt_remove()` 必须跳过 self pid。
4. **回归**：在 `src/selftest/st_goal_worktree.uya` 增加一轮：
   fork 一个子进程把 cwd 设为临时 worktree，父进程删掉该目录制造
   `(deleted)` cwd，断言 (a) 识别为「有人」，(b) 清理 helper 真的把它杀掉。

## 对外 API 契约（给 selftest 与调用方）

```
wt_cwd_pid_count(path, skip_pid) i32      // 含 (deleted) 后缀的匹配数
wt_kill_cwd_under(path, skip_pid, &killed) void  // 杀进程组，killed 收数量
wt_any_cwd_under(...)  // 原有签名不变，语义扩展：认 (deleted)
```

## Acceptance criteria

- `make build` 通过。
- `make lint-size` 通过（新行 ≤80 列、新函数 ≤100 行、文件 ≤2000 行；
  `worktreex.uya` 现 1906 行，新增逻辑优先放新文件 `src/vcs/wtproc.uya`
  并在 `Makefile` 的 `SRC` 里登记）。
- `UYA_SELFTEST_GOAL_ONLY=1 UYA_BIN=./uya/bin/uya ./build/uya-agent --selftest`
  通过（worktree 轮在 GOAL 轮里）。
- `make e2e-worktree` 通过（退出回收 / reclaim 不误删别人的活）。
- 新增 selftest 在「cwd 已 deleted」场景断言识别与清理都成立。

## Risks

- **误杀**：只在「删自己 worktree」和「已判定为垃圾的残留」两条路径杀；
  必须跳过 self pid；匹配要求精确前缀 + `/` 边界或精确 `" (deleted)"` 后缀。
- **函数/文件体积**：新增代码放新文件，避免把 1906 行的 worktreex 推过 2000。
- **宽限期**：SIGTERM 后短等（~200ms）再 SIGKILL，不能长时间阻塞退出路径。
- **竞态**：进程在扫描后 fork 出新子进程 —— 进程组杀可覆盖已存在的子孙。
- 已存在的孤儿进程本次不自动清理；修复的是「不再产生新的」。
