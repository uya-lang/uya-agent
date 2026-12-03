# 诊断：会话「c6os WiFi 架构评审」卡死

## 目标

查清用户会话 **session-37300339-1d56-4345-a175-87bde276cf41**
（标题 `c6os WiFi 架构评审`，cwd `/home/winger/rtos-c6/.git/dsh-worktrees/wifi-37300339-wt`）
为什么看起来卡死，给出**根因 + 不伤现场的解法**；若确认是 uya-agent 的 bug，
再派 worker 做最小修复（本 worktree 内，不碰在线会话）。

## 已掌握的证据（2026-12-03 08:14 起）

- 会话日志 `~/.uya-agent/sessions/---home-winger-rtos-c6--/session-37300339-.../session.jsonl`
  共 74136 行 / 52 MB，最后事件时间 08:14:38，之后无任何写入。
- 最后事件序列（turn 28 / step 6）：
  - `assistant/message`：同一条消息里两个 tool_call —— `subagent`（后台，label
    「IDF当独立接收方判ch13」） + `ask_user_question`（questions[0].id=`phone_check`）；
  - `tool/result`：subagent → `started background subagent sub-173`；
  - `tool/call`：ask_user_question（call_ec0489ec0e85447aa094881b）——**之后没有
    tool/result**，回合到此为止。
- 在线进程：`2618129` = 该会话的 uya-agent TUI（23h，fd0/1/2 → /dev/pts/1，
  wchan=do_poll）；子进程 `181571` = sub-173（08:14:38 起，08:30 左右已消失）；
  `workers/sub-173/` 目录**空**（无 session.jsonl）。
- `/proc/2618129/exe -> /home/winger/.local/bin/uya-agent (deleted)`：运行中的二进制
  已被替换（build/uya-agent mtime 12-03 00:11），进程跑的是旧映像。
- 代码疑点：
  - `src/tools/askuser.uya:106-153`：TUI 模式下 `ask_tui_line` 把提问落成 notice，
    答案取输入行下一次回车；`while guard < 6000`（每轮 `tui_poll_keys(50)`）
    名义上最多约 5 分钟。**但现场已等 14+ 分钟且无 tool/result** —— 要么
    `tui_poll_keys` 不守时/永久阻塞，要么主循环卡在别处（如等后台 subagent、
    等 pty/pipe、等网络），要么提问根本没被渲染出来让用户回答。
  - `src/tools/askuser.uya:109-111` 注释「模型一问 ask_user_question 就像卡死」
    是同一症状的历史现场，说明这类"看不见问题、只能干等"以前出现过。
  - 需要查：`ask_user_question` 在 TUI 侧的分发（ag_tui_sessions.uya / ask.uya /
    queue.uya / overlay.uya / screen.uya），同一 step 里「后台 subagent + ask」的
    事件顺序是否会破坏提问弹窗/输入行路由；以及 sub-173 为何空目录 + 14 分钟后退出。

## 分解

1. **W1 代码路径**（只读）：ask_user_question 在 TUI 的完整链路；提问如何显示、
   答案如何回传、哪些条件会看不见/答不上；`tui_poll_keys` 的超时语义；同一
   assistant 消息里 subagent+ask 的组合是否是已知坑；当前卡住状态下用户该按什么键。
2. **W2 现场取证**（只读）：pid 2618129/181571 的 fd、children、futex/poll 等待对象、
   socket、pty 状态；日志 08:14:38 后是否真没新事件；sub-173 目录为何为空、进程
   为何退出（是否被 reap/OOM）；answer 是否可能进了队列但没被取走。
3. **W3 版本/回归**（只读）：运行中二进制对应的源码版本（版本串/构建时间）与 HEAD
   的差异；git log 里 ask/watch/后台 subagent 相关修复；是否 HEAD 已修而旧二进制
   没吃到；是否有 selftest 覆盖 ask+后台 subagent 并发。
4. 汇总根因 → 给用户**可立即执行的解法**（按键 / 重启恢复会话），并判断是否需要在
   本 worktree 修 bug（修则再派 worker + make lint-size + 相关 selftest + 一次提交）。

## 验收标准

- 能指着**具体事件 seq、具体代码 file:line、具体进程等待点**说明为什么停住；
- 给出不破坏会话（不 kill、不丢 28 轮上下文）的解脱步骤；
- 若判定为 bug：有最小复现/机理说明，修复后 `make lint-size` 与相关 selftest 通过。

## 结论（已定性）

- **不是死锁/崩溃/网络卡**：turn 28 / step 6 停在 `ask_user_question` 的 TUI 弹窗
  等待 —— `tui_ask_wait`(src/term/tui/ask.uya:173) → `tui_decide_wait`
  (src/term/tui/diff.uya:1503) 的 `while true`，**无超时**，只认三种出口：
  浮层提交 / esc 取消 / ctrl+c 中断。
- 证据：seq 74134 的 `tool/call ask_user_question` 之后**没有 tool/result**；
  进程 2618129 单线程 `do_poll`，只持有 pts/1 + 日志 + ptmx，**零 socket、零子进程**；
  其间唯一新事件是 08:28:52 的 `subagent/end(status=1)`（由这个等待循环里的
  `tui_tick` 泵出），sub-173 的 `result` 5752 B 正常 `STATUS: DONE`。
- **「看起来卡死」的最可能机制（HEAD 仍在）**：活动标签是子代理 pane 时，
  `tui_build()` 在 `src/term/tui/screen.uya:1385` `paneblit_build(); return;`，
  走不到约 1400 行的 `tui_draw_overlay()` ⇒ 弹窗状态机是开的、但**一帧都不画**；
  同时 `panein_feed`(src/term/tui/panein.uya:267-278) 浮层优先，把按键全部喂给
  这个看不见的弹窗 ⇒ 界面像死了一样。窗口列表浮层已有先例：开窗前先
  `tabsbar_show_main()`（src/term/tui/tabs.uya:416-421 的注释）。
  日志（切标签不落盘）证明不了当时活动标签是不是 pane，只能说是最吻合的解释。
- 在线二进制 ≈ P157(a33835e) 树，落后 HEAD 17 个提交；但 ask/queue/overlay/diff
  相关文件在 `a33835e..HEAD` 的 diff 为空 ⇒ 换新二进制本身不解决这个问题。
- **解脱**：在那个终端（/dev/pts/1，deepin-terminal 标签，TUI 进程 2618129）里
  按 `1`–`4` 选答案再 Enter（Enter 直接提交空/默认），或 `Esc` 取消这一问；
  不可见弹窗也会接住按键，回合随即继续，sub-173 的结果立刻被消费。
- **修复候选（未实施，待用户点头）**：`tui_ask_wait` 开窗前若
  `tabsbar_pane_active()` 则先 `tabsbar_show_main()`；补 selftest 腿
  （pane 激活 + ask → 断言弹窗可见/已切回 main 且能作答）；可选把
  `tui_has_submit` 纳入等待循环。

## 事后验证（08:43–08:44，现场已自己恢复）

- **08:43:37 seq 74136**：`tool/result` 出现，内容
  `{"answers":[{"id":"phone_check","selected":[],"custom":"rrr1"}]}` ——
  用户在「看起来没反应」时敲的 `rrr1` + 回车，被那个**看不见的弹窗**当作
  自定义答案提交了；回合随即继续（step 7…13 正常跑到 08:44+）。
- 这直接证明：**键盘一直是通的，只是按键被不可见浮层吃掉**；鼠标事件浮层不处理，
  所以也「没反应」。与结论中的 pane 早退机制完全吻合（用户当时切到子代理 pane
  看 IDF 烧录，最合理）。
- 恢复后模型立刻消费了 sub-173 的结果：08:43:41 读到 `STATUS: DONE`，
  08:43:56 输出「决定性结论出来了……IDF: connected with weforpay.com, channel 13,
  40D, bssid dc:d8:7c:5a:7a:46, rssi -53」并继续查 `s3_chan_set(2472)` 之后的
  PHY/带边配置。
- 副作用：手机那个问题模型收到的是垃圾答案 `rrr1`（它已从 IDF 证据拿到结论，
  实际跳过了这一问）。

## 修复方案（已派工）

**P0 主修**：`tui_ask_wait`（src/term/tui/ask.uya:173-181）开浮层前，若活动标签是
pane（`tabsbar_pane_active()`）先 `tabsbar_show_main()` 切回主界面，再
`tui_overlay_ask_open` —— 与窗口列表浮层同一手（ag_tabs.uya:1528、
tabs.uya:416-421 的注释）。不这么做的后果：pane 的 `paneblit_build()` 在
screen.uya:1385 提前 return，`tui_draw_overlay()` 永远走不到，而 `panein_feed`
又浮层优先，等于「看不见的模态吞掉全部按键/鼠标」。

**P1 加固**：`tui_decide_wait`（src/term/tui/diff.uya:1503-1527）目前只在 headless
分支看 `g_tui_quit`；非 headless 下 HUP/EOF 会让 `tui_poll_keys` 置
`g_tui_quit`、poll 立即返回 ⇒ 100% CPU 无限空转（同一条等待路径的另一种卡死）。
加一条「quit 意愿 → 关浮层返回 0」，与 headless 分支同语义。

**测试**：在 `tui_ask_round`（src/selftest/tuis_diff_scroll.uya:2201）加一条腿：
造一个假 pane 标签并设为活动 → 断言 `tabsbar_pane_active()` 为真 → 注入 `2\r`
调 `tui_ask_wait` → 断言 rc==1、选中下标 1、且调用后 `tabsbar_pane_active()`
为假（已切回 main，浮层因此可画）。不新增顶层函数（`FUNCTION_TABLE_SIZE` 是
硬上限），腿内联进现有入口。

**验收**：`make lint-size` 退出 0；`make build` 成功；`make tui-selftest` 打印
`SELFTEST TUI PASS`。修完由主控评审 diff 后单次提交。

## 风险与边界

- **绝不扰动现场**：不向 2618129/其子进程发信号、不写会话目录、不 attach 调试器、
  不直接 read /dev/pts/1（会抢用户键盘）、不重启在线 TUI。
- 52 MB 日志只做定向 python/grep，不要整读。
- 运行中二进制是 deleted 旧映像，源码比对要以二进制版本为准，不能想当然按 HEAD 解释。
- 修复只在本 worktree 进行；在线会话要重启才会用上新二进制。
