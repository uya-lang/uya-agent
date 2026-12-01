# 已结束标签自动关闭（P157）

状态：设计定稿，实施中。
用户原话：

> 已经结束的标签自动关闭

## 1. 目标

子代理**进终态之后，它的标签自己消失**，不再等用户去点 `×` 或敲
`/tab close done`。想回看已结束子代理的过程，继续走 `/watch sub-N`
（数据源是会话日志，与标签是否还在无关）。

这是 v2 设计 §1「结束即收」的落地。v2 当时只实现了 AGENT pane 标签的
**EOF 收口**；日志级标签（headless / 孙代理 / 认领来的 worker）一直留驻，
而且 EOF 收口删掉的 AGENT 标签会被下一拍对账**重建**（槽位还在、id 没进
closed 表），所以「跑完自动关」事实上没有兑现。

## 2. 现状（已核实）

* `Atab.kind` 三态：`ATAB_K_LOG`（日志正文）/ `ATAB_K_AGENT`（子代理 PTY）/
  `ATAB_K_USER`（用户 `/tty` 的 shell）。
* 有 pane 的标签：AGENT 由 `atabs_drain_pty` 读到 EOF 后 `atabs_remove`
  （**不记 closed**）；USER 由 `agent/ag_user.uya` 在 shell 退出时收口。
* 无 pane 的 LOG 标签：`atabs_sync_table` 只把「槽位消失」标成 `ended`，
  **不删除**；`/tab close done` 只关 `ended` 的（终态但槽位还在的不算）。
* `atabs_pump_active` 对活动 LOG 标签补一行 `[已结束 · <name> Ns]`；
  这是 v1「标签留驻到 close」的文案，在自动收口之后只活一个对账拍。
* 1 Hz 对账入口有两条：`atabs_tick`（`tasks_tick` / agent 泵点）与
  `atabs_reconcile`（`/tab` 命令、自测直接调用）。

## 3. 口径（本轮定稿）

| 标签 | 行为 |
|---|---|
| LOG（无 pane） | 进终态（`status != DELEG_RUNNING`）或槽位被回收后，**再留一个对账拍**，下一拍自动关 |
| AGENT（有 pane） | 不变：读到 PTY EOF 才关（最后一屏必须画完）；本轮补记 closed，防对账重建 |
| USER（`tty-N`） | 不变：shell 退出 / EOF 时由 `ag_user` 自动关 |

「再留一个对账拍」用 `Atab.done_seen` 布尔量实现，不用墙钟：

1. 第一次对账看到 `atabs_done(a)`：置 `done_seen = true`，**保留**标签
   （状态字形 ✓/✗/■ 与活动标签的结束行上屏一拍）；
2. 下一次对账仍然 `atabs_done(a)`：收口 —— 显示层先放手
   （`atabs_push_tui`）→ 释放 agent 侧（`atabs_free_slot`）→
   `atabs_closed_add(id)` → `g_atabs_changed = true`；
3. 活动标签被自动关 ⇒ 走现有 `tabsbar_sync_end` 语义回 main；
4. `done_seen` 在重建记录时归零；对账若又看到 RUNNING（防御）则清零。

判据只作用于 `kind == ATAB_K_LOG && pane == null` 的记录。**关的是视图，
不是 worker**：槽位、进程、日志一个字节都不动。

「一个对账拍」的准确含义：任何一次 `atabs_reconcile` / `atabs_tick` 内部的
`atabs_sync_table` 都算一拍；因为 1 Hz 节流，生产环境里标签在终态上最多再
活约 1–2 秒。`/tab close done` 可以跳过这一拍立刻关。

### 3.1 `/tab close done`

判据从「`ended`（槽位消失）」改成 `atabs_done(a)`（终态或槽位回收，
仍是 LOG 标签）—— 与自动收口同一判据，于是它成了「立刻关掉还在宽限拍里的
结束标签」的入口。自动收口之后通常是空操作。

### 3.2 结束行

`atabs_pump_active` 的 `[已结束 · <name> Ns]` 逻辑**保留**：它正好在
宽限拍里给活动标签补最后一行。槽位先消失、终态从未被观察到的竞态里，
`a.status` 还是 RUNNING，结束行文案是 `[已结束 · running Ns]`，秒数仍从
`Atab.started_ms` 算 —— 这是既有的「槽位回收后秒数不丢」路径，不改。

## 4. 改动文件

| 文件 | 改动 |
|---|---|
| `src/agent/ag_tabs.uya` | `Atab.done_seen`（结构体 + `atabs_empty` + `ATAB_BLANK` 三处）；`atabs_sync_table` 末尾新增自动收口拍；`atabs_update` 见到 RUNNING 时清 `done_seen`；`atabs_drain_pty` 的 EOF 收口补 `atabs_closed_add`；`atabs_close_done` 判据改成 `atabs_done`；文件头不变量补一条 |
| `src/selftest/tuis_tabs.uya` | 新增自动收口段（宽限一拍 → 关 → 不重建 → closed 清理 → 新 id 正常；FAILED/KILLED；非活动并不误伤；`/tab close done` 提前关）；F3 第二拍改断言「已自动关」；F3b 改成「槽位先消失、终态未观察」的竞态；轮入口注释 |
| `src/selftest/tuis_ptytab.uya` | D 段补一条：AGENT EOF 自动关之后 `atabs_reconcile()` **不再重建** LOG 标签（本轮修的回归） |
| `docs/tab-auto-close-design.md` | 本文档 |
| `DESIGN.md` | §11.10：生命周期、`/tab` 清单口径、`/tab close done`、自测清单 |
| `README.md` / `README.en.md` | 标签一节补「结束即收」一句 |
| `docs/tui-agent-tabs-v3-design.md` | 生命周期处注明日志级标签也已自动收口（P157） |

## 5. 自测（`tui-tabs` / `tui-ptytab`）

必须钉住：

1. RUNNING → 终态的第一拍：标签**还在**（宽限），字形是 ✓/✗/■；
2. 第二拍：标签消失、活动回 main、`atabs_live_bytes() == 0`、不再读盘；
3. 第三拍：槽位还在也**不重建**（closed 表生效）；
4. 槽位释放后再开一个**新 id** 的子代理：标签正常建（closed 不误伤新 id）；
5. FAILED / KILLED 同 DONE；非活动标签同样自动关，且不误伤仍 RUNNING 的；
6. `/tab close done` 能立刻关掉宽限拍里的标签；
7. AGENT PTY EOF 自动关之后，`atabs_reconcile()` 不再把它当 LOG 标签重建；
8. 零标签仍零影响：`--tui-demo` 逐字节不变。

## 6. 验收

```bash
make check
make build
make lint-size
make doc-cover
make doc-audit
make tui-selftest
./build/uya-agent --no-dsh-config --tui-demo > /tmp/after.txt
cmp /tmp/tui-demo-baseline.txt /tmp/after.txt
```

## 7. 风险

* **重入 / 顺序**：自动收口发生在 `atabs_sync_table` 末尾，必须先把整张表
  扫完再动 `used`；释放顺序仍是「显示层先放手（`atabs_push_tui`），agent 层
  后释放（`atabs_free_slot`）」，反过来就是绘制期读已释放的缓冲。
* **不重建**：只删标签不记 closed 会被下一拍立刻建回来（AGENT EOF 的老
  问题就是这个）；但 closed 也不能误伤**新** id —— id 单调不复用，槽位消失
  时由 `atabs_closed_prune` 清掉。
* **AGENT 最后一屏**：自动收口必须排除有 pane 的标签，否则会在 EOF 前把
  最后一块屏幕和 PTY fd 一起收掉。
* **别杀掉 worker**：`atabs_free_slot` 对 USER 才 `atabs_user_kill`；LOG /
  AGENT 路径不碰进程。
* **宽限拍的口径**：用「对账次数」而不是墙钟，保证自测确定性；不要在同一次
  `atabs_sync_table` 里既观察又收口（那样 ✓ 永远上不了屏，F3 一类断言会失去
  观察点）。
