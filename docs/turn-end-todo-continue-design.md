# 回合正常收尾但 todo 未完：自动续跑

## 现场（来自 sonnet 会话日志）

* 第 4–12 回合：模型写「等工人」后收尾；工人一结束，`bg/notify` 在 12–424 秒内
  自动开下一回合，**无需人工**。这是正常路径，不在本设计范围。
* 第 13–15 回合：回合以 `completed` 收尾，没有 `turn/retry`、没有错误、没有
  截断。此时 todo 里仍有 `in_progress` / `pending` 项，后台作业仍在跑，模型
  给了纯文字结尾（第 14 回合推理：「nothing more to act on right now」）。
  之后没有任何事件唤醒它，用户连打三次「继续」。

## 根因

`tr_should`（`ag_request_stream.uya` 约 1731–1750 行调用）只看退出码，
`AGENT_OK` 一律不续。`max_tokens` 截断、退化空响应、网关体内错误都有各自的
续跑路径；**「正常结束 + todo 未完」没有任何路径**。

## 目标

回合以 `AGENT_OK` 收尾、且 todo 仍有未完成项时，系统自动续一轮，**不需要人输入
「继续」**；同时不制造死循环、不抢用户键盘、不在该等工人时空转。

## 方案

新增一个「收尾检查点」判定 `turn_end_should_nudge`，只在 `AGENT_OK` 且非子代理
时评估。全部满足才续：

1. todo 存在 `in_progress` 或 `pending` 项（读 `g_todos`，接口见 `todo.uya`）。
2. **没有在途的等待源**：无运行中后台 job、无存活 worker（`deleg_claimed_alive`
   与现有 job/deleg 计数接口），且 `bg_notes_has_pending()` 为假。有等待源时，
   由既有的 `bg/notify` 唤醒负责，本机制不介入，避免与它重复开轮。
3. 用户没在说话：`agent_bg_input_pending()` 与 `bgn_ui_busy()` 均为假。
4. 未被中断：回合不是 `aborted`，`AGENT_INTERRUPTED` 未置位。
5. 预算：同一份 todo 状态下**最多连续续 N 次**（默认 2）。todo 状态指纹
   （各项 status 的哈希）一变就清零；指纹不变且已用满额度 → 停下并向用户提示
   一行「todo 仍有未完成项，已停」，等人。

续跑方式：往历史里注入一条 system 来源的短提醒（列出未完成 todo 项），然后正常
开下一回合。复用既有 step 边界的投递通道，不改 system prompt（前缀缓存不受影响，
同 §5.1/§5.2 纪律）。

## 分解

* W1（改代码）：判定函数 + 续跑注入 + 额度/指纹；挂到 `tr_should` 调用点旁。
  新文件优先，避免撑大 `ag_request_stream.uya`；遵守 AGENTS.md 三条硬指标
  （文件长度 / 函数 ≤100 行 / 行宽 ≤80）。
* W2（selftest）：绿 + 红对照（见验收）。
* 监工：验收、逐任务提交、`DESIGN.md` 记踩坑。

## 验收

* `make build` exit 0。
* `make lint-size` exit 0。
* 新 selftest（绿）：`AGENT_OK` 收尾 + todo 有 pending + 无在途等待源 ⇒ 自动
  再开一轮。
* 红对照（各自不得续）：
  * todo 全部 completed；
  * 有运行中 job / worker；
  * 键盘有待读字节；
  * 回合被中断；
  * 子代理；
  * 指纹不变且已用满额度（只续 N 次，不无限循环）。
* 相关既有 selftest（`notify-selftest` 等）不回退。

## 风险

* 与 `bg/notify` 双开轮：靠条件 2 互斥；W2 须有「worker 刚结束、通知在队」用例。
* 模型确实无事可做却被反复推：靠额度 + 指纹，用满即停并提示。
* todo 与现实不同步（模型忘了标 completed）：续一轮后由模型自行修正；用满额度
  后交给用户。
* 未核实项：todo 读取接口与 job/deleg 计数接口的确切名字，W1 先查再用，不要
  自造。
