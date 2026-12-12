# 诊断：`openrouter.meta.muse-ember-1.1:free` 配置下 agent / 工人「莫名其妙停下来」

## 用户报的现场

配置 `~/openrouter.meta.muse-ember-1.1:free.conf`：

```
UYA_AGENT_BASE_URL=https://openrouter.ai/api/v1
UYA_AGENT_MODEL=meta/muse-ember-1.1:free
UYA_AGENT_API=openai-responses
UYA_AGENT_REASONING_EFFORT=max
UYA_AGENT_CONTEXT_WINDOW=1000000
UYA_AGENT_PROXY=http://localhost:2334
UYA_AGENT_PROVIDER=openrouter
```

症状两句话：**① agent 经常莫名其妙停下来；② 工人（子代理）也经常中途退出。**

复盘会话：`~/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os--/
session-ca97c927-ef9f-427c-8a0b-d53de0a76ab2/session.jsonl`（8.1 MB / 8671 事件）。

## 已掌握的证据（从会话日志直接数出来的）

事件总量：`turn/start` 125、`turn/end` 125（completed 114 / error 7 /
aborted 4）、`subagent/start` 85、`subagent/end` 85（status=1 83 / status=3 2）、
`turn/retry` 7、`llm/degenerate` 1、`llm/retry` 1、`diag/dump` 7。

### 症状 A：回合以「纯文本承诺」收尾，然后就没有然后了

- 125 个回合里 **114 个以 `completed` 收尾，最后一条 `assistant/message` 一个
  工具调用都没有**；其中 94 个当时 todo 仍有 in_progress/pending。
- 再收紧口径（回合收尾时**既没有在途 worker、todo 又没做完**）：**40 个回合**。
  典型结尾（原文）：
  - `end@7504 steps=6`：「…现在把精确编辑规格再次确认并续派 worker 立即实现。」
  - `end@7511 steps=1`：「…我再亲自读 §5/§6 断言段，再把精确规格续派给原 worker
    一次改完。」
  - `end@8025 steps=1`：「worker 仍未落盘——我先核工作树与输出，再续派完成插桩、
    修复与全量验证。 -ulid」
  - `end@8659 steps=4`：「hostname 套件在主检出亲验 ok。现推送并启动 CI 盯梢。」
  这些都是「说要干 / 正在干」，**没有任何工具调用**，回合就 `completed` 了。
- 现有机制 `ag_turn_nudge.uya`（回合 AGENT_OK + todo 未完 ⇒ 自动续一回合，
  额度默认 2）在这 125 个回合里**一次都没有生效的证据**（日志里没有任何续跑
  痕迹）。判据 `tn_decide` 的闸门：`!g_nudge_set && !g_interactive`、
  `tn_wait_source()`、`agent_bg_input_pending()/bgn_ui_busy()`、`g_steer`、
  abort 态、指纹额度。**必须逐条取证**是哪一个闸把 40 个回合全挡住了
  （`tn_wait_source()` 里的 `!d.reaped && deleg_claimed_alive(d)` 是重点嫌疑：
  `deleg_claimed_alive` 在 `start_ticks==0` / `/proc` 读不到时**保守返回 true**，
  见 `docs/MONITOR_WAKE_FIX.md` 第二条）。

### 症状 B：协议错把整轮打死（`input/7/output` 400）

7 个 `turn/end reason=error` 全部同一个上游校验错（逐字节取自 `diag/dump`）：

```
{"error":{"message":"Upstream request failed: [validation_error] Validation failed:
 input/7/output: must be string; input/7/output: must be array;
 input/7/output: must match a schema in anyOf","type":"server_error",...}}
```

- 时序：`turn/start` → `step/start` → 立刻 400 → `turn/retry`（attempt 1..5，
  `maxRetries:-1`）→ 第 5 次后 `turn/end reason=error`，回合彻底停下；
  67 秒后 goal 轮驱动又起一轮（turn 号归 1），同样 5 次 400 再停；
  用户 esc 一次之后（`hist_trim_incomplete_tail` / `hist_repair_pairing` 的
  「丢弃半组」修复生效）下一轮就正常 `completed` 了。
- 也就是说：**历史里有一个我们发出去的 item 形状非法**（`output` 既不是
  string 也不是 content 数组），而且**重试不会自愈**——重试只是把同一个坏请求
  再发 5 次；第 5 次后为什么不继续（`tr_should` 出厂不限次）也需要取证。
- `input/7` 是 input 数组第 8 个 item，说明它在**压缩后的短历史**里靠前，
  不是长历史尾部的偶发形状。

### 症状 C：退化响应（只有 reasoning，没有正文/工具调用）

1 次 `llm/degenerate`：`reason=empty-response`，`contentBytes=0`、
`reasoningBytes=3321`、`calls=0`、`promptTokens=152926`、`sawDone=true`，
`retrying=true`（额度 1 次）→ 下一次重发撞 HTTP 500 → 又 `llm/retry` →
第三次才拿到正文。这一条**没有把回合打死**，但额度只有 1 次，值得一并看。

### 症状 D：工人「中途退出」

`subagent/end` 83 次 `status=1`（idle）。日志里主控自己反复写：
「sub-36 未交付（零改动、停在调查中间）」「sub-41 口头结束了」「sub-44 以进度句
结束」「sub-51 又停在中途」，`subagent/start` 的 label 上挂着一长串
`(continued) (continued) …`（`deleg_persist` 的续接谱系）。
`tn_decide` 对 `cfg.is_subagent` **一律 TN_NO**，所以工人回合以纯文本收尾 =
进程 idle 退出 = 主控看到「工人中途退出」。这一条与症状 A 是**同一个根**，
只是发生在工人侧。

## 目标（可验收）

1. 这套配置（openrouter + `openai-responses`）下，**我们发出去的请求不再有非法
   item**：抓出 `input[7]` 真身 → 修 builder（或修历史形状）→ 有回归门禁。
2. 回合以纯文本收尾但 todo 未完、且没有任何在途唤醒源时，**必须自动续跑**
   （主控侧）；额度用尽才停，并明说「已停，等你说话」。
3. 工人侧同一症状：工人回合**没有以交付契约收尾**（见下）时**也要续跑**
   （独立额度），不再变成「中途退出」。
4. 协议错不再「重试 5 次就整轮打死」：要么请求被修好，要么按既有
   `tr_should` 口径继续/明确报错，不许静默停。
5. `make build` exit 0；`make lint-size` exit 0；相关 selftest 绿 + 红对照。
6. （追加）tok/s **一律按体感速度**报：端到端有效吞吐 = 输出 token ÷ 端到端
   墙钟（含首 token 等待与预填），流式与非流式**同一个公式、同一个标签**；
   没有 usage 时用本地估算并带 `~`。不再并列显示「decode tok/s」。
   **后续（P187）：聚合窗口从整会话改成最近一次调用。** 读数 = 最近一次**可测量**
   调用的输出 token ÷ **那一次调用**的端到端墙钟（步起点 → 消息组装，含首 token
   等待与预填）；流式与非流式仍是同一个公式，变的只是分子分母取哪一步。步墙钟 <
   `ST_DECODE_MIN_MS`（100 ms）的那次调用**不产生读数**（读数保留上一次可测量那
   一笔）—— 分母塌了会算出天文数字，见 DESIGN.md §4.6.1 与踩坑 159。标签随之改
   为脚注 `最近 X tok/s`、`/status` 的 `最近一次` + `会话平均` 两行（整会话累计
   没消失，退到底账）；上面这条说的「体感口径 / 同一个公式 / `~` 标估算」一个字
   不变。详见 DESIGN.md §4.6.2。
7. （追加）工人跑完（标签显示 `✓`）后**标签自动关闭**，不留死标签。
8. （追加）监工（monitor）**不许无缘无故停在 idle 等人敲「继续」**：目标还
   active 时进程重启/`--resume` 后要自己恢复续跑；确实不续时必须留下原因。

## 第一轮取证结论（已完成，三个只读工人）

### W1 → `input[7]` 不是我们写坏的

代码里 `function_call_output.output` **只可能是字符串**（`jw_str` 永不输出
`null`，`ag_tools_schema.uya:1118-1134`）。真抓包 + 对真上游跑的 15 组矩阵证明
非法值只能是「字段缺失 / null」，而现场那三连报错是 **Google JSON-Schema
`anyOf`** 的措辞（OpenRouter 自己的 zod 报的是 `invalid_prompt`）。三个真实
body 直打上游全部 HTTP 200。`--resume` 折叠（`ag_title_prompt.uya:1113`）会丢
压缩保留段（`compact.uya:1006 cmp_shadow_count` 保 252 / 留 ~38），所以这条
历史**在本地复现不出来**。结论：不是「builder 写出了非法 item」，而是
**坏请求被原样重发**（见 W3）+ 历史修复只在收尾跑。落点改为：发请求前就修
历史形状 + 同一签名不许无限重发。

### W2 → nudge 其实一直在续，只是没人看得见

现场 40 个「completed + 无 tool_calls + todo 未完 + 无在途 worker」的回合里，
`turn_nudge_go` **续了 32 次**（额度 2 + 指纹清零，0 次违反闸门），但**一条
会话事件都不写**，事后翻日志只能看到「一次都没触发」的假象。真正让主控停在
原地的是 `tn_wait_source()`：63 次 `DELEG_RUNNING`、61 次 `bg_notes` 待投递
（合法让路），外加 **`deleg_claimed_alive` 对「已结算未收尸」槽位保守返回
true**（`start_ticks == 0` 时），把 nudge 永久钉成不续 —— 这条是真 bug，已用
selftest 三格钉住。

### W3 → 「重试 5 次」没有任何代码在数，是人在按停

`--turn-retry-max 8` 实测续 8 次、`3` 续 3 次、默认非交互 1 次；`turn/retry`
只记 attempt，不记**结局**，`RTX_GO_INTERRUPTED` 一个字节都不写。所以「5 次
就停」是人按了 esc：重试只是把同一个坏请求再发一遍，而历史修复要等收尾才跑。

### W4 → 工人中途退出 = 交付契约没人执行

85 次 spawn / 46 个 sid，**34 个只跑 1 回合**；87 个 `subagent/end` 里
**55 个终答没有 `STATUS: DONE`**，而这 55 个里**未完成 todo 项 > 0 的 = 0 个**
（要么没有清单，要么清单已全绿）。所以「工人续跑」的判据必须挂在**交付契约**
上，不能挂在 todo 清单上 —— 否则真实现场一个都救不回来。旧代码 `tn_decide`
对 `is_subagent` 一律 `TN_NO` ⇒ 工人纯文本收尾 ⇒ `sys_exit(0)` ⇒
`subagent/end status=1`（显示名就是 idle）；两条续接路只会「再喂一句话」，
于是又一句进度句、又 idle（sub-54..84 同一 sid 31 次 spawn）。

## 分解（编号 = 工人 id，与 todo 表一致）

* **sub-1 / sub-2 / sub-3**（只读取证，已完成）W1 / W2 / W3。
* **sub-4**（改代码）发请求前跑 `hist_trim_incomplete_tail` /
  `hist_repair_pairing`（幂等、不刷屏）；`turn/retry` 补
  `outcome: interrupted|giveup|retry`；协议错**同签名连续 3 次** ⇒ 停 + 可
  执行诊断 + `outcome: no-self-heal`（网络错 / 空响应 / 截断不受影响）。
* **sub-9**（改代码，接 sub-5）`turn/nudge` 会话事件（decision / gate / cnt /
  max / unfinished）；`tn_wait_source` 只对 `DELEG_RUNNING` 让路；
  `deleg_abort_slot` 结算后补收尸；工人按**交付契约**续跑（认
  `STATUS: DONE|PARTIAL|BLOCKED` / `REMAINING:`，有未完成项 3 次、无则 1 次）；
  `--turn-nudge` / `UYA_AGENT_TURN_NUDGE_MAX`。
* **sub-6**（改代码）`st_assistant_est` 本地估 token + 端到端有效吞吐
  （`eff_ms` / `eff_tokens`，不要求首 token、无 100ms 下限），屏幕上只出现
  一个 tok/s 数（体感口径），`~` 标估算。
  **后续（P187）：聚合窗口从整会话改成最近一次调用。** 上面「无 100ms 下限」这
  句已被收紧：步墙钟 < `ST_DECODE_MIN_MS` 的那次调用**不产生读数**（读数保留上一
  次可测量那一笔），理由与 decode 的下限同源（DESIGN.md §4.6.1 / 踩坑 159）。
  `eff_ms` / `eff_tokens` 仍在，只是退到 `/status` 的 `会话平均` 行；屏幕上那个
  数是 `最近一次`（脚注标签 `最近 X tok/s`）。详见 DESIGN.md §4.6.2。
* **sub-7**（改代码）pane 标签的收口：`atabs_auto_close` 只管无 pane 的日志
  标签，有 pane 的靠「`p.eof` / `deleg_pty_fd < 0`」，而 `deleg_check` 收尸
  后**故意不关** master（`deleg.uya:1271-1280`）⇒ 读不到 EOF 就永远不关。
* **sub-8**（改代码）监工不停：`g_goal_armed` 不跨进程（`goal.uya:68-77`），
  `--resume` / 重启后驱动器静默 `return false`；补「monitor + 盘上
  active+armed ⇒ 会话打开时自动恢复授权」（带同会话/无第二个进程/esc 之后
  不恢复的守卫）+ `goal/idle` 原因事件。
* **未派**（改代码，等 sub-4 腾出 `ag_request_stream.uya`）validation_error
  定向修复：`input/N` 报错时按 N 修那一项再重试，而不是原样重发。

## 验收标准

- 能指着**具体事件 seq、具体 item、具体代码 file:line** 说明四个症状的根因。
- 修复后：
  * 发请求前历史形状已修（有断言），同一签名协议错不再无限重发（有断言 +
    `turn/retry` 里能看到 `outcome`）；
  * 工人**没以交付契约收尾** ⇒ 断言自动续跑（绿腿：无 todo 清单 / 清单全绿 /
    清单未完三种；红腿：`STATUS: PARTIAL` / `BLOCKED` / `REMAINING:` 不续）；
  * 已结算未收尸的槽位不再把 nudge 钉成不续（红对照）；
  * 统计行里只有**一个** tok/s 数（体感口径），非流式也有数、带 `~`；
  * 工人完成 ⇒ 标签在宽限一拍内消失、PTY fd 真关、下一拍不重建（红对照：
    去掉新判据就红）；
  * monitor + active 目标 + `--resume` ⇒ 不等人自己开轮（红对照：esc 之后
    不恢复）；
  * `make build`、`make lint-size` 全绿；相关 selftest 套件全绿。

## 风险与边界

- **不扰动现场**：不写 `~/.uya-agent/sessions/...` 里的在线会话；复现一律复制
  到 `/tmp`。
- 续跑机制不能与 `bg/notify` 双开轮（既有条件 2 的互斥必须保留）。
- 工人续跑不能把「工人真交付」变成「无限续命」：额度 + 指纹 + 交付态判据，
  且**无未完成项时只续 1 次**（一次性工人最多多花一回合）。
- 提示词层不做「让模型别只说不做」的硬改（那会改所有模型的行为）；本轮只修
  harness 的可恢复性。
- 标签自动关不许误伤：在跑的工人、USER 终端标签一律不动；关的顺序仍是
  「先 `deleg_pty_close_id` 再 `atabs_remove`」并记 `atabs_closed_*`。
- 监工自动恢复授权只在**会话打开那一刻**生效，不进每个 idle 拍；esc 叫停之后
  必须等真人再开口。
