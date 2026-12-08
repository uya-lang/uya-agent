# 监工的资源自适应并行设计

状态：设计草案；实施拆解见 §9。上游：[monitor-default-tab20-design.md](monitor-default-tab20-design.md)（20 并行槽位）、[monitor-token-cost-design.md](monitor-token-cost-design.md)（提示词字节预算）。

## 1. 目标

监工按本机**实时**资源决定同时跑几个 worker，在不压垮机器的前提下尽量多并行。
固定的「最多 20 个」换成「当前上限 cap」，cap 随 CPU、负载、内存、cgroup 限额变化。

非目标：不杀已在运行的 worker；不改 worker 的 fork 模型、报告契约与完成通知总线；不新增模型工具（工具 schema 约 22 KB，是 prompt cache 主干，不动）。

## 2. 现状（调研结论）

* `DELEG_MAX = 20`（`agent/deleg.uya:47`）是**编译期**槽数，槽表 `items: [Deleg: DELEG_MAX]` 是静态数组；`deleg_persist.uya`、`deleg.uya`、`term/*` 里一批循环都用它。
* 满槽时 `deleg_slot` 返回 -1，派发报 `too many running`；先 `deleg_reclaim` 回收终态槽位再试。
* 提示词两处写死 20：`SEC_MONITOR`（`prompt.uya:105`）与快照 monitor 段（`prompt.uya:875`）。
* 代码里没有 CPU/内存/负载探测。`session/procx.uya` 只读 `/proc/<pid>` 做进程统计，`PROCX_HZ=100` 是常数。
* 本机样本：44 核，loadavg 约 3.2，MemAvailable 约 24 GB，cgroup 文件未读到限额。固定 20 在这台机器上明显偏保守。

## 3. 关键判断：瓶颈不只是本机

worker 大部分时间在等模型 API，CPU 占用主要来自它们执行的 build / 测试命令。所以：

1. 公式看**实测负载**，不用「每个 worker 固定占几核」去乘。
2. 模型 API 限流（429）是另一个真实上限，本设计 v1 只记为风险（§10），不做自动退避。
3. 多个 worker 共用 `build/` 的冲突是**任务拆分**问题，资源上限解决不了：监工仍要保证并行任务文件互不重叠。

## 4. 探测源（新模块 `session/resprobe.uya`）

所有读取走**可注入根目录**（默认 `/`），自测用 fixture 目录，不依赖宿主。

| 量 | 来源 | 说明 |
|---|---|---|
| `ncpu_eff` | cgroup v2 `cpu.max`（`quota/period`）与 `/proc/self/status` 的 `Cpus_allowed_list` 取小；读不到退回 `/proc/cpuinfo` 的 processor 数 | 容器里不能用宿主核数 |
| `load1` | `/proc/loadavg` 第 1 项，按 ×100 整数 | 含我们自己的 worker，见 §5 |
| `mem_avail` | cgroup v2 `memory.max - memory.current`（有限额时）与 `/proc/meminfo` 的 `MemAvailable` 取小 | KiB |
| `pids_room` | cgroup `pids.max - pids.current`；无限额则不限 | worker 会各起子进程 |

任一项读不到：该项记为「未知」，公式里对应的约束**放开**，但整体仍受 `HARD_MAX` 与保底约束；全部未知则退回 `DEFAULT_CAP`（沿用 20，等同今天的行为）。

采样结果缓存，最短间隔 2 s，派发路径上不做每次读盘。

## 5. 上限公式（纯函数 `agent/par_cap.uya`）

```
par_cap(in: ParIn, st: &ParState) -> ParOut
  in  = { ncpu_eff, load1_x100, mem_avail_kib, pids_room, running, hard_max, override }
  out = { cap, reason }          // reason ∈ cpu | mem | pids | override | default | hard
```

步骤：

1. `override > 0` 直接取 `min(override, hard_max)`，reason=override（用户钉死）。
2. 本进程自己的 worker 已经计入 load1，所以用「别人的负载」：`other = max(0, load1 - running * W_LOAD)`，`W_LOAD` 取 0.5（worker 多数在等 API，平均占半核；常量，自测钉死）。
3. `cpu_cap = running + floor((ncpu_eff * 0.85 - other - running * W_LOAD) / C_PER)`，`C_PER` 取 1.0（新增一个 worker 预估占一核）。
4. `mem_cap = running + floor((mem_avail - MEM_RESERVE) / MEM_PER)`。`MEM_RESERVE` 取 2 GiB，`MEM_PER` 取 1 GiB 作初值；**W1 要先实测一个 worker 的 RSS 峰值再定**，不得凭感觉。
5. `pids_cap = running + floor(pids_room / PIDS_PER)`，`PIDS_PER` 取 64。
6. `raw = min(cpu_cap, mem_cap, pids_cap)`，`reason` 取其中最小的那个。
7. 夹取：`cap = clamp(raw, MIN_CAP, hard_max)`，`MIN_CAP = 2`。

滞回（`ParState` 里存上一次 cap 与「连续高于」计数）：

* **降得快**：raw 低于当前 cap，立即降到 raw（只影响新派发，不杀运行中的）。
* **升得慢**：raw 高于当前 cap，需连续 2 次采样（≥4 s）都更高才升，每次最多升 `max(2, cap/4)`，避免负载抖动造成振荡。

`HARD_MAX` 见 §8，是 `DELEG_MAX` 的上界，不是目标。

## 6. 派发语义

`deleg_spawn` 前加闸门：`running >= cap` 时**拒绝**，返回：

`Error: worker cap reached (cap=N running=M reason=cpu). Wait for a completion event, then dispatch again; do not poll.`

选拒绝而不是内部排队：队列要持久化进 `deleg_persist` 并处理恢复、取消、优先级，v1 不做（记入 §10）。监工本来就靠完成事件醒来，被拒后把剩余任务留在 todo 里，下一次完成事件再派即可。

`running` 只数非终态槽位；闸门前先 `deleg_reclaim`。

## 7. 监工怎么知道当前上限

不加工具。三处信息，全部走已有通道：

1. **提示词**：`SEC_MONITOR` 与快照里的「最多 20 个」改成「不超过运行时报告的 worker cap」。字节只减不增，`st_prompt_budget` 的三条预算（≤1300 / ≤300 / ≤1600 B）仍要满足。
2. **派发结果**：每次 spawn 成功多回一行 `cap=N running=M reason=...`，被拒时见 §6。
3. **完成通知**：每条完成通知末尾附同样一行，监工每次醒来就看到最新上限，据此决定一次派几个。

人这边：`/status` 里加一行 `workers N/cap (reason)`（W3 顺带做，改动小）。

## 8. 硬上限与配置

* `DELEG_MAX` 现为 20。想要「尽可能多并行」，上限得抬高；抬多少取决于 `Deleg` 结构体大小与 `term/view.uya` 等循环的开销，**由 W1 实测槽表占用后给建议值**（候选 32 / 64）。这是需要你拍板的点，见 §11。
* `UYA_AGENT_MAX_WORKERS=N` 环境变量与 `--max-workers N` 旗标：钉死 cap（§5 第 1 步）。0 或缺省 = 自适应。
* `VIEW_AG_MAX=4` 只管面板展示，不动。

## 9. 拆解与文件归属（并行不撞文件）

接口先钉死，后面的任务才能并行：`ParIn` / `ParOut` / `ParState` 与 `resprobe` 的输出结构 `ResSnap {ncpu_eff, load1_x100, mem_avail_kib, pids_room, known_mask}` 由 W1、W2 共同按 §4、§5 实现，字段名以本文为准。

| 任务 | 拥有文件 | 内容 | 依赖 |
|---|---|---|---|
| W1 探测 | `session/resprobe.uya`（新）、`selftest/st_resprobe.uya`（新） | §4 全部；fixture 表驱动自测（cgroup 有/无限额、读不到、容器核数）；实测 worker RSS 与槽表大小并写进报告 | 无 |
| W2 上限 | `agent/par_cap.uya`（新）、`selftest/st_par_cap.uya`（新） | §5 纯函数 + 滞回；表驱动：空闲机、满载机、内存吃紧、pids 吃紧、override、全未知、升降滞回 | 无 |
| W3 闸门 | `agent/deleg.uya`、`agent/ag_bg_notes.uya`、`agent/ag_config.uya`（旗标/环境变量）、`term/status` 一行 | §6、§7 第 2、3 点、§8 配置；满槽、被 cap 拦、override 三条自测 | W1、W2 合入后 |
| W4 提示词 | `agent/prompt.uya`、`selftest/st_prompt_budget.uya`、`selftest/st_responses.uya` | §7 第 1 点；改掉写死的 20 与对应断言 | W3 的文案定稿 |
| W5 文档 | `docs/monitor-design.md`、`README*.md`、本文件验收记录 | 模式表与并发口径 | 全部 |

W1 与 W2 可立刻并行；W3、W4 串行跟在后面。`DELEG_MAX` 若要抬高，只在 W3 里一次改完所有循环点，别拆给多人。

## 10. 风险与不做

* **反馈振荡**：负载里含自己的 worker，已用 `W_LOAD` 扣除并加滞回；自测要有「cap 升后负载上升、不应来回抖」的序列用例。
* **API 限流**：429 多了并行再大也没用。v1 不做自动退避，只在报告里提示；后续可把 429 比例作为第 4 个约束。
* **共用 `build/`**：沿用既有纪律——worker 只改文件、跑 `make lint-size`，不跑 `make build`；编译与整合由监工统一做。cap 变大后这条更要紧。
* **容器里 cgroup v1 或无权限读**：按「未知」处理，不报错。
* **不做**：内部排队、跨进程共享 cap（多个 uya-agent 同机时各算各的，会合计超量）、按任务类型加权。

## 11. 需要你拍板

1. 硬上限：保持 20，还是抬到 32 / 64？（W1 会给槽表占用的实测数据，我据此建议。）
2. 保底 `MIN_CAP=2` 与利用率目标 0.85 是否接受？

## 12. 验收判据

1. `make build`（含 link-audit）与 `make lint-size` 通过。
2. 清掉宿主 `UYA_AGENT_*` 后 `./build/uya-agent --selftest` 全量 PASS、0 FAIL，新增 `st_resprobe`、`st_par_cap` 在内。
3. `st_prompt_budget` 三条预算仍满足，且提示词与快照里不再有写死的 20。
4. 行为：fixture 模拟满载时被拒文案带 cap/reason；模拟空闲时能一次派到 cap；`--max-workers` 钉死后不随负载变。
5. 一个任务一个 commit；整合一次一个来源；没有验收证据不报完成。
