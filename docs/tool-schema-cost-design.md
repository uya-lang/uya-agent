# 工具 schema 的体积预算（固定前缀第二期）

状态：设计定稿，实施与验收见 §5。
第一期（监工 system / 快照段）见
[monitor-token-cost-design.md](monitor-token-cost-design.md)。
本文件管的是**跨模式共有**的那一块：`tools` 数组。

## 1. 为什么要动它

`tools` 数组与 system prompt 一样，**每个请求都发一遍**，命中 prompt cache
后仍按缓存价计费，且它是前缀里最大的一块：

| 项 | 字节 |
|---|---|
| 31 条工具 schema 合计（`allow_shell=true`、chat 形状） | **22506** |
| 其中纯 `description` 文本（含参数描述） | ≈ 22884 里绝大部分 |
| 对比：全部 `SEC_*` system 段合计 | 4839 |
| 改之后（实测，`tools_json(&buf, true, false)` 全量） | **13863** |

口径备注：上表「改前 22506」是 31 条常量**字面量之和**；`tools_json` 的
产物还要加方括号与 30 个逗号（+32 B），所以改前全量是 22538，改后 13863
是同一根函数量出来的全量（= 改后字面量和 13831 + 32）。

也就是说：工具描述的体积是**所有模式段加起来的 4.6 倍**。监工前缀那 40%
在第一期已经压完（-1058 B），继续压 system 段边际收益很小；这里才是大头。

工具条数与顺序是**不变量**（`docs/monitor-design.md` §12.7：目录稳定，
prompt cache 才稳定）。本期的口径因此是：

> **只改 `description` 字符串，不动 schema 的结构**。

## 2. 现状：长在哪儿

按常量大小排序（前 8 条占约 47%）：

| 工具 | 字节 | 主要问题 |
|---|---|---|
| `worktree` | 2143 | 把整套 git worktree 生命周期写成散文 |
| `workflow` | 1671 | 用法示例 + 何时用 + 反面清单，三段都长 |
| `update_goal` | 1598 | 把 goal 状态机的分支全抄进了参数描述 |
| `todo` | 1325 | 用法举例与「别做的事」重复 |
| `bash` | 1183 | 参数描述把 system 段（`SEC_BASH` / `SEC_JOBS`）的话再说一遍 |
| `subagent_fork` | 1048 | 与 `subagent` 逐句对照着写 |
| `set_title` | 1018 | 排版规则写进了参数描述 |
| `subagent` | 988 | 与 `subagent_fork` 重复「不继承上下文」的解释 |

共同模式：**同一个约束在 system 段、工具描述、参数描述里各写一遍**。
与第一期是同一种浪费，只是这次跨了三个层面。

## 3. 优化目标

| 项 | 改前 | 目标 | 闸门 |
|---|---|---|---|
| `tools_json`（`allow_shell=true`，chat 形状） | 22506 B | **≤ 14000 B** | ≤ 15000 B |
| 折算 token（4 B/token 粗估） | ≈ 5600 | ≈ 3500 | ≈ 3750 |
| 改之后（实测） | 13863 B | 已满足（余 137 B） | 已满足（余 1137 B） |

降幅 ≥ 33%；加上第一期的 1058 B，固定前缀合计约省 **8.5 KB ≈ 2.1k token /
每请求**。闸门留 1000 B 余量给措辞微调，但**涨上去先压文字**。
实测（本轮）：22506 → **13863 B**，降幅 **38.4%**（`st_prompt_budget` 每轮
把 `tools=NNNNN B` 打印出来，涨了就在那里红）。

### 3.1 P188：第 32 条（`switch_model`）之后

`switch_model`（P188，模型自己切模型/提供方，见
[model-self-switch-design.md](model-self-switch-design.md)）按本文件 §4 的口径上线：
新增 **397 B** 的 schema，同时压掉 17 处重复/教程式 `description` 文字（−397 B），
于是 `tools_json` 全量仍是 **13895 B**（32 条；目标 14000 / 闸门 15000 **没动**）。
条数不变量从 31 变成 32；`st_prompt_budget` 的 `PBM_TOOLS_COUNT` /
`PBM_TOOL_NAMES` 同步 +1，两个预算数字一个都没改。

### 3.2 派工验收轮：`worktree` 换新分工的措辞

`docs/monitor-dispatch-only-design.md` D6 只换 `TOOL_WORKTREE` 的两段
文字：结构、字段、顺序、枚举（9 个 action）、条数都不动。现行固定
验收工人口径见
[monitor-fixed-worker-design.md](monitor-fixed-worker-design.md) D2：
同样只把 `A fresh` 换成 `A fixed`（等长），`tools_json` 不变。

* description 现文本（源码里是一行，这里为排版折行）：
  `Git worktrees; the shared checkout stays untouched. workers lists
  worker trees with sid.` 之后是「`A fixed acceptance worker` 验
  生产者树、验过才用 `worker-finish`（`worker=<producer sid>`）提交
  + 合入父分支 + 删树，或用 `worker-discard`」，以及「监工只在清遗留
  时传 `sub-N`；`finish` / `discard` / `reclaim` 仍只根会话」。
* `worker` 参数描述：`sub-N/N (monitor) or producer sid
  (acceptance worker).`

`tools_json` 因此从 13895 B 涨到 **13967 B**（+72 B；固定验收工人
轮等长改写，实测仍是 13967 B）：目标 ≤14000 余 33 B、闸门 ≤15000
余 1033 B —— **两个预算数字都没改**。余量已经很薄，这条再长就得先
压别的工具的描述。

## 4. 改写口径（谁的约束留在哪儿）

单一真相的分工，本期写死：

* **system 段管「纪律」**：别轮询、验收过了别再跑、结论要证据、
  一次一个 commit —— 这些已经在 `SEC_*` 里，工具描述不再复述。
* **工具描述管「什么时候用它、它返回什么、非它不可的坑」**：
  - `write`：覆盖写之前必须先 read（工具会拒）；
  - `edit`：`old_string` 必须精确且唯一；
  - `bash`：看 `[exit code: N]`；
  - `subagent` / `subagent_fork`：worker 看不到这段对话（只有 `*_fork` 例外），
    返回的是结果不是过程；`profile` 见运行时上下文；
  - `ralph`：只在人明确点名时用；
  - `workflow`：一次派发很多独立件时才用（编排写成脚本）；
  - `update_goal`：monitor 下 `complete` 必须带 `evidence`（闸门会拒）；
  - `worktree`：固定验收工人验过生产者的树才 `worker-finish`
    （点名生产者的 sid）；监工只传 `sub-N` 清遗留树与自己的树。
  - `todo` / `set_title`：什么时候该调、调完有什么效果。
* **参数描述**：只写「这个字段是什么单位 / 什么形状」，不写教程；
  默认值在顶层描述里说一次就够。

**不许动的结构**：每条常量必须以 `{"type":"function","function":{`
（31 字节，`TOOL_FLAT_STRIP`）开头 —— Responses 形状靠这个前缀做文本变换，
改前缀等于把两条 API 的 schema 拆成两份真值。工具名、参数名、类型、
`required`、枚举值、工具顺序与条数一律不变（本期 31 条；P188 之后 32 条，见 §3.1）。

## 5. 验收

1. `st_prompt_budget`（第一期那轮）扩一段：调 `tools_json(&buf, true, false)`
   打印字节数，断言目标与闸门；再断言工具条数与名字顺序（P188 起 = 32，
   按固定名字逐个比对）。
2. `make build`、`make wire-schema`（DSH zod schema 仍认这份形状）。
3. 相关轮全绿：`RSN`（Responses 形状变换在 `st_responses`）、`TUI`、
   `NOTIFY`、`SESS`，最后 `make selftest`（宿主 `UYA_AGENT_*` 先摘掉，
   否则 `e2e-config-flags` 会假红）。
4. `make lint-size`：工具常量是**单条不可断的 JSON 字面量**，行宽豁免按
   AGENTS.md 写在常量上方；新增行仍受 ≤2000 行 / ≤100 行函数约束。

## 6. 不做的事

* 不删工具、不做「按模式裁剪工具目录」：目录稳定是缓存与自测的地基
  （monitor-design §12.7）。
* 不改参数 schema 的形状（只改描述文本）：`wire-schema` 与插件装配都依赖它。
* 不动 `TOOL_RUN_SHELL`（历史遗留、当前不发给模型的死常量）：删它是
  另一件事，先记在报告里，不混进本次提交。
* 不为压字数牺牲「非它不可的坑」：少一句纪律，模型多一轮往返，
  省下的 token 一次就赔回去。