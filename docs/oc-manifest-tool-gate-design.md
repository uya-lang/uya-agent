# 兼容清单模式下的「幽灵工具指令」—— 判据与修法

## 现场（本会话实录）

会话中途吃到免费档 429 ⇒ P209 把出站 `tools` 整段换成官方 12 项清单
（`src/agent/assets/opencode_free_tools.json`：`edit glob grep question read shell
skill subagent webfetch websearch write execute`）。此后：

* 模型侧**没有** `todo_write` / `worktree` / `send_message` / `goal_*` / `job_*` /
  `workspace` / `compact` / `set_title`（`oc_manifest_note()` 早就把这件事告诉了
  **人**，`ag_tools_schema.uya:251`）；
* 但运行时与提示词仍按 32 项原生表在指挥**模型**：
  1. `todo.uya:464 todo_remind_step`（调用点 `ag_request_stream.uya:2819`）每个
     step 边界注入 `Todo check: … call todo_write now with the COMPLETE list`；
  2. `ag_turn_nudge.uya:209 tn_decide_main` + 消息构造 `:416–445` 在回合收尾注入
     `Todo nudge: … call todo_write with the COMPLETE list` 并**自动续跑一回合**
     —— 清单模式下这一回合只能重复同一条死指令，白烧 token；
  3. `prompt.uya:116 SEC_MONITOR`（装配点 `prompt.uya:582–586`）整段要求
     `todo_write` / `worktree workers` / `worker-finish` / `send_message` /
     `set_title`；
  4. `deleg.uya:1010–1040` 给 worker 的报告尾注写着「Acceptance workers: …
     call `worktree` worker-finish with worker=<producer sid>」—— 清单模式下验收
     工人也调不到 `worktree`（现场：验收工人回报「worktree 工具不可见」，只能用
     git 等价收口）。

后果：todo 永远停在旧状态、nudge 反复推、模型反复尝试不存在的工具（本会话里
`execute` 直接被入站映射回一句 `has no uya implementation` 就是同一条路的证据）。

## 唯一判据

`oc_tools_use_manifest(cfg)`（`ag_tools_schema.uya:227`）—— 出站拼接与容量估算
已经共用它（本仓纪律：这条判定**不许**在别处再写一份，见 `ag_tools_schema.uya:288`
注释）。它是非 export 的 `fn`，跨文件直呼在本仓已成立（`ag_oc_route.uya:779`、
`ag_config.uya:2237` 都在调），所以**不需要改 `ag_tools_schema.uya`**。

## 修法（四处降级，默认档逐字节不变）

### A. 提示词侧（`prompt.uya` + `deleg.uya`）

* `prompt_build_system` 已经收 `cfg`。order 52 那一段改分叉：
  `oc_tools_use_manifest(cfg)` 为真时装一份新的 `SEC_MONITOR_OC`，为假时**原样**
  装 `SEC_MONITOR`（默认档逐字节不变 —— `st_prompt_budget` 钉的 monitor 字节数与
  若干 pin 子串必须继续成立）。
* `SEC_MONITOR_OC` 内容口径：保留「监工只分派 + 解阻塞，不写代码、不验收、不合并」
  与「并行派发、worker 上限、started 通知后才能打 `[sub-N]` 标签」这些**不依赖
  工具**的纪律；把 `todo_write` / `worktree` / `send_message` / `set_title` 的
  要求换成一句说明：当前出站工具表是 OpenCode 官方 12 项，这些工具模型不可见，
  进度用文字报告，收口交给用户/会话结束时的 `worktree finish`。
* `deleg.uya` 的报告尾注同样分叉：清单档把「call `worktree` worker-finish」那两句
  换成「verify in the producer's tree, report PASS/FAIL; the parent settles the
  merge」。`deleg.uya` 已 2162 行（历史欠账，CODING.md §1.3 记着），**新增行**仍受
  三条硬指标约束 —— 尽量改文案长度而不是加行，改完以 `make lint-size` 实测为准。

### B. 运行时提醒侧（`todo.uya` + `ag_turn_nudge.uya` + 调用点）

* `ag_turn_nudge.uya`：`tn_decide_main` 在 `no-todo` 之前加一道门
  `if oc_tools_use_manifest(cfg) { return tn_verdict(TN_NO, "manifest"); }`
  （判据只读，符合本文件不变量①；`turn/nudge` 事件的 `gate` 里能看到 `manifest`）。
  **工人路径 `tn_decide_worker` 不动** —— 它的交付态判据（`STATUS: DONE|…`）是
  纯文本，不依赖任何工具。
* `todo.uya`：`todo_remind_step` 的签名不收 cfg（本文件不碰 Config），所以门放在
  调用点 `ag_request_stream.uya:2819`：清单档不调用它，改调新增的
  `export fn todo_remind_suppress(h: &History) void` —— 只**撤掉**历史里上一条
  `Todo check`（`TODO_REMIND_TAG` 是本文件私有常量，别处拿不到），因为那条提醒
  描述的动作模型已经执行不了。默认档行为一字不变。
* 可选（同一批里顺手做）：`oc_manifest_note()` 的人话里补一句「同时关掉 todo
  提醒 / todo nudge」，让**人**也知道运行时跟着降级了。措辞红线：不许碰 429
  提示族那几个词（`ag_tools_schema.uya:249` 注释）。

## 判据（新增自测腿，老腿一条不许改）

* `st_prompt_budget.uya`：清单档 monitor system **不含** `todo_write` /
  `worktree` 字样、含降级说明子串；默认档 monitor 字节数与既有 pin 不变。
* `st_turn_nudge.uya`：`cfg.opencode_free = true` + 已降级 ⇒
  `turn_end_should_nudge(cfg, AGENT_OK)` 为 false；同一条在工人 cfg 上仍按交付态
  判（不受影响）。
* `st_todo_resume.uya`：清单档下 step 边界**不注入** `Todo check`，且旧的会被撤掉；
  默认档既有 8 条节流判据不变。

## 边界

* 默认档（32 项表）必须逐字节不变：`make selftest-fast` 全绿 + `st_prompt_budget`
  的三条预算继续成立。
* 三条硬指标（AGENTS.md）：新增行 ≤80 码点、新函数 ≤100 行；`deleg.uya` 是
  存量 >2000 行的老文件，改动以 `make lint-size` 实测为准。
* uya 语言坑：`if` 条件里不许写 `as`；没有相邻字符串字面量拼接（长文案一行一条
  `buf_append_cstr`）；4 空格缩进。

## 验收命令

```bash
make lint-size      # rc=0
make selftest-fast  # rc=0
```
