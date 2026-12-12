# 脚注的输入/输出 = 整个会话树的总和（P162）

## 需求

用户原话：「main 标签脚注显示的输入输出token要是所有会话的总和」。

现状（`agent_stats_sync`）：

* 脚注「输入 … tok · 输出 … tok」只含**父会话**的 `g_stats`；
* 子代理（worker）的用量另起一段 `子代理 N 个 · 输入 … tok · 输出 … tok`。

于是主标签上看不到整棵树的总消耗，用户得自己做加法；同一行里还出现两个「输入」，
小的那个是大的子集，容易被读成重复或漏算。

## 口径

1. 脚注「输入/输出」= 本进程会话 billed input/out **+** 它整棵子树的
   billed input/out（**递归到所有后代**：工人派出的工人也算）。子代理合计来自
   `deleg_tokens`（`dtok_*`）：按**日志路径**去重、增量读、已结束 worker 的累计保留、
   表满折进 `archived_*`，所以这就是「整个会话树」的累计，不是某一帧的快照。
   递归的发现点是**日志本身**：读任意一份会话日志时，顺带解析它的
   `subagent/start`（sid → `sess_find` → 登记子日志），因此每个 agent 进程的脚注
   都是「它自己 + 它整棵子树」，工人进程里同样成立（不是全局数，也不串父进程的数）。
2. 「子代理」段在脚注里只报**会话数**（`子代理 N 个`）：token 已经进了上一段的合计，
   再报一份会让同一行出现两个「输入」，其中一个是子集。明细（子代理输入/输出 +
   缓存读/写）仍在 `/status`（`dtok_fmt_detail`）。
3. `/status` 增一行 `整树合计      输入 X tok · 输出 Y tok`，与脚注**同口径**：
   两处能相互对上（子代理明细就在它上面两行）。没有子代理时不输出这一行
   （父会话自己就是整棵树，`st_stats_detail` 里已经有）。
4. 以下仍是**父会话**口径（不变）：`ctx N%`、缓存命中率、tok/s、首 token、
   轮/步、LLM/工具时长。它们没有跨会话可加的定义：
   * 步数/时长是时钟量，相加没有意义；
   * 命中率的分母只收「上游给了缓存明细」的步（P72 踩坑 123），而 worker 日志里
     没有 `cacheSplitKnown` 的解析，并进来会凭空拉低命中率；
   * 子代理 token 依旧**不并进** `st_pressure`（`ae85e88` 的死法，见
     [ctx-statusbar-consistency-design.md](ctx-statusbar-consistency-design.md)）；
   * tok/s 的**速度**取最近一次调用（P187，见 DESIGN.md §4.6.2）：「父会话」这条
     不变 —— 最近一次调用也是本会话自己的调用；子代理的速度不并进来（时钟量不能
     跨会话相加）。
5. 已知限制：
   * 递归发现按 1 Hz 拍逐层展开（新子日志从偏移 0 起、单拍每份最多读 64 KB），
     深树要几拍才齐；
   * **嵌套 ralph 轮**不计：ralph 的 `subagent/start` 只有 `watch_base`、没有 sid，
     递归发现不到（直接工人的 ralph 轮仍由槽位发现按当前轮路径覆盖，换轮前的
     旧轮条目保留）；
   * 表上限 `DTOK_MAX`（256 份日志）：满了把最老条目折进 `archived_*`（总量不降），
     被折掉的路径若再次登记会从 0 重读 —— 这是既有策略，极端规模下才可能碰到；
   * 日志不可达 / `--no-save` 时已计量值保留、不再增长。

## 实现

* `src/session/stats.uya`：`st_line` 的实体改成
  `st_line_tree(out, extra_in, extra_out)` —— 多两个「别的会话已用」的参数，
  用 `+%` 合并进「输入/输出」两项；`st_line(out)` = `st_line_tree(out, 0, 0)`，
  无子代理时**逐字节不变**（`--tui-demo` 快照因此不动）。
* `src/agent/deleg_tokens.uya`：
  * 导出 `dtok_billed_in`（显示口径的「输入」）；`dtok_fmt_group` 只输出
    `子代理 N 个`；新增 `dtok_fmt_total`（/status 整树合计行）；
  * **递归发现**：`dtok_consume` 逐行时用 `dtok_line_child` 抓
    `subagent/start` 的 sid（ralph 形 / 子会话自身形不抓）；`dtok_read` 把
    sid 攒进调用方的 `kids`，`dtok_read_due` / `dtok_ingest` 在**读完/消费完**
    之后调 `dtok_kids_register`，用 `sess_find` 定位子日志并 `dtok_ensure`。
    登记放在读取之后，是因为 `dtok_ensure` 可能折/复用条目 —— 不能还持有某个
    entry 时动表。`DTOK_MAX` 64 → 256（表里现在是整棵子树的日志）。
* `src/agent/ag_title_prompt.uya` 的 `agent_stats_sync`：
  `st_line_tree(..., dtok_billed_in(&g_dtok), dtok_out(&g_dtok))`，
  再追加子代理数量段。
* `src/agent/ag_worktree.uya` 的 `agent_status_stats_block`：
  在 `dtok_fmt_detail` 之后追加 `dtok_fmt_total`。

## 验收

1. `make build`、`make lint-size`、`make doc-cover` 通过（新增行满足三条硬指标）。
2. `./build/uya-agent --selftest` 里 `subagent-usage`、`stats-line`、`stats-format`、
   `stats-fold`、`stats-context` 全绿；其余既有失败逐条记录（不追）。
3. 新增断言（`src/selftest/st_deleg_usage.uya`）：
   * 无子代理：`st_line_tree(0, 0)` 与 `st_line` 逐字节相同；
   * 有子代理：父 125/30 + 子 150/34 ⇒ 脚注 `输入 275 tok · 输出 64 tok`
     （缓存命中仍是父口径 20/125 = 16%）；
   * 脚注子代理段 = `子代理 2 个`（不再带 token）；
   * `/status` 的整树合计行与脚注同数字，空状态不输出；
   * **三层递归**：夹具日志 worker → grand → great，三拍 `dtok_read_due` 之后
     `子代理 3 个`、输入 = 10+100+1000、输出 = 5+50+500；ralph 形事件与子会话
     自身事件都不产生新条目；
   * 反例保留：喂 worker token 后 `st_pressure()` 不变。
4. `--tui-demo` 的纯文本快照不变（无子代理时脚注一个字节都不动）。

## 风险

* 其它 `st_line` 调用点（`--tui-demo` fixture）必须逐字节不变 —— 用 wrapper 保证，
  自测钉这一条。
* 子代理合计是 1 Hz 增量刷新，脚注可能滞后最多 1 秒（既有节奏，不改）；递归发现
  也按拍展开，深树要几拍才齐。
* 缓存命中率仍是父口径：与「合计输入」并排时，靠 `/status` 的父行/子代理行/合计行
  三层拆分避免误读；本文与 `subagent-usage-stats-design.md` 都写清这条边界。
* 递归登记落在 1 Hz 读路径上：登记点在**读取循环之后**（不在持有 entry 时改表），
  且 `kids` 为空时零分配、零 IO。
* 不改 web 客户端（web 后端不走 `st_line`）。