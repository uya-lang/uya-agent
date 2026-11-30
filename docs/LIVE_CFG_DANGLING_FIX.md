# 修复：monitor 会话在 `send_message` 续跑子代理后静默崩溃

目标：修掉 `session-c997d27e-…` 反复崩溃的根因，并补一条能钉住它的回归自测。

## 现象

会话日志（`~/.uya-agent/sessions/---home-winger-rtos-c6--/…/session.jsonl`）
最后一条永远停在 `step/start`：没有 `turn/end`、没有 `diag/dump`、没有
`llm/retry`。进程直接消失（不是 SIGTERM/SIGINT —— 那两条会先写一行终端
提示；也不是修过之后的 SIGPIPE）。同一个会话出现过两次：

| 时刻 | 崩溃前最后一条工具结果 | 停在 |
|---|---|---|
| 11-30 09:53:53 | `delivered message to sub-23; continuing as sub-24` | step/start（step 11） |
| 11-30 19:18:17 | `delivered message to sub-25; continuing as sub-26` | step/start（step 38） |

两次都是**`send_message` 续跑子代理成功之后的下一个 step**，其余 26 次
派发（走主 `Config`）都没崩。

## 根因：`g_live_cfg` 缓存了一根指向栈上临时 `Config` 的指针

* `src/agent/deleg.uya` `deleg_spawn()` 第一行调用
  `deleg_live_hold_cfg(src)`，把 `src` 的**指针**存进
  `src/term/view.uya` 的 `g_live_cfg`。
* `send_message`（`deleg_tool_send`，deleg.uya:1692-1696）为了续跑，clone 出
  一份**栈上局部** `sub_cfg`，spawn 之后立刻 `cfg_free(&sub_cfg)`，随函数返回
  整块栈帧也失效。`/msg` 续跑（deleg.uya:640-645）、带 `profile` 的
  `subagent`（deleg.uya:1437-1460）、`ralph`（deleg.uya:1883-1906）同形。
* `view.uya` 的注释写死了错误前提：「main 的 cfg 活到进程退出，指针不会悬垂」。
* 1 Hz 心跳 / step 边界的 `deleg_live_refresh()` 对每个 **RUNNING** 槽位走
  `deleg_watch_path(g_live_cfg, …)` → `agent_default_home(cfg,&home)` 读
  `cfg.agent_home.len/ptr`。此时那块栈早已被下一步的调用复写：`len` 是垃圾值，
  `buf_append(out, ptr, len)` 直接越界读 → SIGSEGV。**新续跑的槽位恰好是
  RUNNING**，所以崩在 `send_message` 之后的下一个 step 边界。

## 修法（不再缓存指针）

1. `src/term/view.uya`：删掉 `g_live_cfg` 指针，换成
   `g_live_home: Buf` / `g_live_ws: Buf` + `g_live_have: bool`；
   `deleg_live_hold_cfg()` 只**拷内容**（home 经 `agent_default_home` 解析，
   env 回退在登记时落定），`deleg_live_refresh()` 用副本定位日志。
   任何调用方传栈上临时 `Config` 都不可能再留下悬垂。
2. `src/agent/deleg.uya`：把 `deleg_watch_path` 的路径装配拆成
   `deleg_watch_path_parts(home, ws, t, idx, out)`；原
   `deleg_watch_path(cfg, …)` 解析 home 后转调它（`/watch` 的调用方不变）。
3. 回归自测：新增 `src/selftest/st_live_cfg.uya`（新文件，头注释四字段齐），
   入口 `live_cfg_round()`：
   * 在 `build/` 下造 `<home>/sessions/x/session-<sid>/session.jsonl`；
   * 栈上 `Config` 填 home/ws → `deleg_live_hold_cfg(&cfg)`；
   * **释放并清零该 `Config`**（模拟源头已死），必要时再用大块栈缓冲涂改，
   * 起一个 RUNNING 槽位，`deleg_live_refresh(&t)`，断言 `d.live` 仍取到
     夹具里的标记（老代码：home 丢 → 定位失败 → 断言红）。
   * 接进 `selftest.uya` 的 PANEL 轮与总轮，并把新文件加进 Makefile 的 `SRC`。

## 独立审计（只读，另一条线交叉验证）

* **可达性**：两条路都指向同一行
  `deleg_watch_path(g_live_cfg, …)`。路 A = step 边界 tick：
  `agent_bound_step_start` 落盘 `step/start` → 紧接
  `agent_agents_tick()`（`ag_request_stream.uya:2113-2115`）→
  `deleg_live_refresh`；落盘与请求组装之间**只有这一处 tick**，所以日志
  停在 `step/start`。路 B = 请求进行中的 1 Hz 心跳（`agent_pump_light`
  → `tui_tick` → `tasks_tick` → `deleg_live_refresh`），签名相同。
* **生命周期表**：`deleg_spawn` 的 5 个调用方里，`send_message`、
  `/msg` 续跑、带 `profile` 的 `subagent`/`ralph` 传的都是栈上临时
  `Config`；24 次普通 `subagent` 的 `arguments` 里 `profile` 出现 0 次，
  所以全走主 cfg → 不崩。本会话 3 次 `send_message` 里第 1 次在「still
  working」早退（没建 `sub_cfg`），剩下 2 次续跑 = 2 次污染 = 2 次崩。
* **概率事实**（修正「一续跑必崩」的误读）：全机 3212 个会话、
  31.1 万条 `step/start` 扫描：崩型步在「续跑之后」占 5/96 = 5.2%，
  其余只有 124/311524 = 0.040%，**富集约 130 倍**。少崩的分支来自
  `cfg_free` 清零后碰巧回退到 `$HOME/.uya-agent`（路径恰好对）、以及
  垃圾 `len` 很大时 `buf_reserve` 直接失败一个字节都不读；只有「小
  `len` + 无效 `ptr`」才真的踩到未映射页。
* **排他**：SIGPIPE 结构性排除（启动即忽略，`sigx_disarm` 也保留忽略）；
  OOM 走优雅错误路径（日志会有 `step/end` + 报错，实际没有）；网关断连
  会留 `llm/retry`；崩溃 #1 的上下文只有 51 KiB。无 core（`ulimit -c`=0）。

## 验收

* `make build` 过；`make lint-size` 过（新行 ≤80 列、新函数 ≤100 行、
  新文件 ≤2000 行、新 `fn` 上方有注释）。
* `UYA_SELFTEST_PANEL_ONLY=1 ./build/uya-agent --selftest` → PASS（含新腿）。
* 老代码对照：把新自测（不含修复）放进 HEAD 版本构建，必须红/崩 —— 证明这条腿
  真的钉得住。**已做**：`/tmp/lc-repro`（HEAD 的 `view.uya`/`deleg.uya` + 新自测）
  → `selftest[live-cfg]` 的 A / B 两支均 FAIL、`SELFTEST PANEL FAIL`、rc=3。
  其中 B 支调试输出读到 `home.len=0x4141414141414141`（越界读的现场），A 支读到
  `home.len=0`（回退真实 home → 找不到编造 sid）。修后同一轮 PASS（rc=0），
  C 支（`deleg_watch_path` 与 `deleg_watch_path_parts` 路径逐字节一致）也绿。
* `make install` 后重新 `--resume` 真会话，能越过原来的 step 边界（人工确认）。

## 风险 / 不做的

* `g_watch_cfg`（`/watch` 的同类指针缓存）本次不动：它的登记点是主
  `Config`，没有已知的临时 cfg 调用方；发现同形调用再按本修法处理。
  审计列出的同形候选（以后收紧时参考）：`g_watch_cfg`
  （`ag_worktree.uya`）、`g_title_auto_cfg`/`g_title_auto_hist`
  （`ag_interactive_tasks.uya`，登记的是一个栈上 `History`，靠同帧消费
  活着）、`g_gd_textp`、`g_tui_diff_lp/rp`。`g_pump_cfg` 是唯一带撤销
  的范式（`agent_pump_ctx_end` + 身份比对），其余几处应抄它。
* 崩溃本身没有 core / stderr 证据，结论来自「两次崩溃点 + 调用链 + 代码前提
  被违反」的交叉验证；回归自测是可复现的判据。
