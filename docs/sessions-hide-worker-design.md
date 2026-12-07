# `/sessions` 不显示工人（子代理）会话

用户报告：`/sessions` 列表里混进一堆工人会话（标题像是把首条提示词截了一段），
挑会话时被噪音挤下去。目标：列表只留人自己的会话。

## 现象

- 列表（TUI 浮层 / 滚动模式 `/sessions` / `--list-sessions[-all]`）只按
  「有标题」过滤，不区分顶层会话与子代理（工人）会话；
- 工人会话在索引里 `delegationDepth >= 1`，且有标题的并不少；
- 本机实测（`~/.uya-agent/index.jsonl`，同 id 取最后一条、cwd 按
  `sess_ws_key` 折回主仓后）：当前项目 `/home/winger/uya-agent` 下 408 条
  有标题记录里有 **66 条是工人**，标题形如 `You are analyzing a
  Uya-language project`、`Self-contained background test task (job`；
- 全库：10835 条会话里 `delegationDepth>0` 1848 条，其中有标题 167 条。

## 根因

`src/agent/ag_tui_sessions.uya` 的渲染层 `sess_rows_render` 两趟只套
`sess_cell_has_title`；而 `--continue` 那条数据路径（`sess_find_last`，
`src/session/sessidx.uya`）早已把 `delegationDepth > 0` 排除在外 —— 两条口径
不一致，列表侧漏了这个判据。

## 修法

同一条分工继续放在**渲染层**（与「只列有标题的会话」一致）：

| 层 | 行为 |
|---|---|
| 数据层（`sessidx_list_rows` / `sess_index_rows_sorted` / `sess_find`） | 一个字节都不改：工人会话照旧交出 ⇒ `--resume <id>` 仍可直达 |
| 渲染层（`sess_rows_render`） | 新增 `sess_cell_is_subagent(line)`（判 `delegationDepth > 0`），两趟都套 |

- 三个入口（TUI 浮层、滚动模式 `/sessions`、`--list-sessions[-all]`）共用这一份；
- `/sessions all` 同样不显示工人会话（它们不是「另一个工作区」的问题）；
- `--continue` / `sess_find_last` 本来就不选工人会话，两处口径现在一致；
- 空态话术不变：当前项目只剩工人会话时，与「没有已命名会话」同一句。

## 判据（这次怎么算修好）

1. 纯函数轮（`make sess-selftest` 的 `sess-list`）：
   - 数据层仍含工人行的 id（`--resume <id>` 的证明）；
   - 渲染结果不含工人行的 id / 标题，行数不变；
   - 展示序与宽度阶梯断言一条不红。
2. TUI 轮（同 target 的 `tui-sessions`）：浮层里看不到工人标题，默认游标仍在
   最新可见会话上；`/sessions all` 也看不到。
3. e2e（`make e2e-sessions`，真二进制）：默认口径、`all`、
   `--list-sessions`、`--list-sessions-all` 四条入口都不含工人行；既有断言
   （行数 / 顺序 / 归类）一条不红。
4. 真数据：`--list-sessions` 在 `~/.uya-agent` 上跑，当前项目行数与
   「有标题且 delegationDepth=0」的统计一致，工人标题一条不出现。

## 风险与边界

- 老索引里 `delegationDepth` 被写成 0 的工人会话（早期 header 的已知 bug）仍会
  显示：盘上数据无法事后区分，不追；新会话一律正确。
- 数据层不过滤是**故意的**：`--resume <id>`、`sess_find`、`/watch` 的日志定位
  都还要能到工人会话。
- 工人 pane / `/tasks` / `/watch` 另有一套入口，与 `/sessions` 无关。

## 验收记录

| 命令 | 结果 |
|---|---|
| `make sess-selftest` | PASS：`SELFTEST SESS PASS`（`sess-list`：数据层仍含工人行、渲染层整条不见；`tui-sessions`：浮层里工人标题与 id 都不出现，游标 / 回车仍是可见的最新那条） |
| `make e2e-sessions` | PASS：`e2e-sessions: 通过（… 只列有标题的 / 工人（子代理）会话不进列表 / …）` |
| `make lint-size` | PASS：本次改动的 3 个 .uya 文件满足三条硬指标 |
| `make doc-audit` | PASS：无冲突标记 |
| 真数据：`~/.uya-agent/index.jsonl` 副本（204401 行）上跑 `--list-sessions --workspace /home/winger/uya-agent` | 342 行，与「当前项目里有标题且 delegationDepth=0」的集合**逐 id 相等**（缺 0 / 多 0）；66 条有标题的工人会话一条都不出现 |

改动只在**渲染层** + 自测 + Makefile + 文档；`src/session/` 一个字节都没动
（`git diff` 可证），所以 `--resume <id>` / `sess_find` / `--continue` 的数据路径
保持原样。
