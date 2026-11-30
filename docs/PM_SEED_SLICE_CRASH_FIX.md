# 修复 pm_seed 的「起点 + 起点」切片崩溃

## 目标

修复会话启动/恢复时 `pm_seed_same_fp` 读取 `obs/seed.jsonl` 的越界读：
`src/pm/pm_seed.uya:483` 写成 `t.ptr[at: at + ln]`。本仓 uya 切片第二参是
**长度**（`p[a:b]` = 从 a 起 b 字节，DESIGN §19 踩坑 51/54/161），所以窗口
实际是「从 at 起 at+ln 字节」。当 `ws:FP` 出现在.seed 的最后一行（真机
`~/.uya-agent/memory/*/obs/seed.jsonl` 62 行、15,973 B，最后一行才是 ws:FP），
循环会拿约 2× 文件长度去读，越过 `fs_read_file_all` 分配的缓冲尾 ⇒ SIGSEGV。
这与 DESIGN §19 第 161 条（恢复 session-c7f98113 崩溃）是同一个已知崩溃点。

## 分解

1. Worker A：`src/pm/pm_seed.uya` 把该切片改成 `t.ptr[at: ln]`；在
   `src/selftest/st_pm2.uya` 增加回归——造一个多行 seed.jsonl，`ws:FP` 在末行，
   断言 `pm_seed_run` 不崩且命中指纹（第二次调用返回 0/不重复写）。必要时只改
   `Makefile` 把新回归挂进 `pm-selftest`（不得改其它目标）。
2. Worker B（并行、文件不重叠）：同族审计 `src/foundation/yamlcfg.uya:621`
   `s.ptr[1: s.len - 2 + 1]`（第二参变成 `s.len - 1` ⇒ 越读一字节），改成
   `s.ptr[1: s.len - 2]`；不得改 `Makefile`，不得改 A 的文件。

## 验收

- `make build` 成功（无编译/codegen 错）。
- `make pm-selftest` 全绿，且新增回归腿真能区分修前/修后（把切片改回
  `at + ln` 时该腿必须红）。
- `make lint-size` 退出 0；改动文件/函数/行宽符合 AGENTS.md 硬指标。
- 真机证据：用真实 `~/.uya-agent/memory/4e97414d5b28cbb7a5afd43cacbb0341`
  的 15,973 B seed.jsonl 跑一次会话启动路径不崩（若 selftest 已覆盖等价形状
  即可，不要求每次都碰用户真机目录）。

## 风险

- uya `p[a:b]` 语义与 C 不同，改动只能按「偏移 + 长度」，不能按终点。
- `inner` 在 yamlcfg 里目前是未使用变量（`_ = inner;`），改动仅为消除同类
  越界形状，不改变解析结果；不得顺手重构解转义逻辑。
- 两名 worker 同时改 Makefile 会冲突：只有 Worker A 有 Makefile 权限。
- 工作树会话隔离：所有改动只落在本 worktree，由 monitor 顺序集成、逐个提交。
