# TUI 输入行图片 chip 设计（`[img <8hex> x]` 标签）

需求（用户原话）：「插入图片后在输入框的光标处插入一个像"标签"的文本，可以点击"x"关闭，有一定反差的背景」。

## 1. 需求与交互

全屏 TUI 里挂图片附件（`ctrl+v` / `/paste` / `/image <路径>`）成功后，除了现有的
notice，还要在**输入行光标处**插入一颗标签（chip），带反差底色，形如
`[img a1b2c3d4 x]`；鼠标点那个 `x` 就把这张待发图撤掉（chip 同时消失）。
提交后转录区 `▎ 你` 按原插入位置显示 `[img <8hex>]`（不带 `x`、不可点删），
例如输入 `hi [img a1b2c3d4 x] 尾` 转录成 `hi [img a1b2c3d4] 尾`；纯图提交转录只画
`[img <8hex>]`。标记只用于屏幕与会话日志的可选 `display` 字段，不进历史 / 模型正文 /
请求，纯图提交的占位「（图片）」与 `⎿ 图片 ...` NOTICE 不变。

边界（明确不做）：
* 滚动模式（非 TUI 的 `src/term/tty.uya` 编辑器）**不加 chip** —— 它保持「只有 notice」
  （终端里没有可点击的标签，也没有输入行折行/列数学那一套）。
* 不动 `web/` 页面 —— webui 从帧的 SGR 段表渲染，chip 底色会自动带上。
* 不引入鼠标 hover；不做「点 chip 正文把光标挪过去」。
* 不改 `imgx_list_json` 的 JSON 形状（token 不进 JSON，chip 不进历史）。

## 2. token 语法（唯一权威定义）

字节序列（**恰好 16 字节**）：

```
\x01  i  m  g  <sp>  h h h h h h h h  <sp>  x  \x02
```

即 `SOH + "img " + 8 位小写十六进制 + " x" + STX`。画出来是 `[img a1b2c3d4 x]`
（16 显示列）。8 hex 取附件 id（`imgx_id_of` 的 sha256 hex 前 8 位）—— 它已经是
内容寻址，且 `imgx_store` 在挂图时就把它写进了 `id`。

**核心不变量（整个方案的安全性来源）：chip 的字节数 == 显示列数。**
* payload 全 ASCII（1 字节 = 1 列）；
* 分隔符 `\x01`/`\x02` 各 1 字节，在任何「未走 chip 绘制」的老路径上会被
  `tui_clean_into` 清洗成 `·`（也恰好 1 列）；
* 于是 `tui_input_rows` / 光标 row,col / `tty_clip_bytes` / 折行映射 **一处都不必改**。

选 `\x01`/`\x02` 而不是可打字符的理由：键盘打不出来（ctrl+a/b 是编辑键，不产生
字符事件）；粘贴带控制字节也只会多一个 `·`，且解析要求 payload 严格合法，**非法就当
普通文本**，绝不崩。

## 3. 分层

| 层 | 文件 | 职责 |
|---|---|---|
| TUI 字节层 | `src/term/tui/chip.uya` | **只认字节，不认识 imgx/agent**（沿用 `keys.uya` 的分工纪律：TUI 层不 include 媒体层）。编解码 / 识别 / 插入 / 剥离 / 转录区标记 `tui_chip_mark` / 编辑原子化 / 帧内命中表 / 待撤图 FIFO |
| TUI 样式与绘制 | `style.uya` / `screen.uya` | 表尾追加 `TUI_ST_CHIP` / `TUI_ST_CHIP_X`；`tui_draw_input_text_runs` 按 token 切 run 分段绘制，`x` 那格登记命中 |
| 键层 | `keys.uya` / `hook.uya` | 退格/Del/←→/ctrl+w 按整颗原子化（ctrl+w 与 token 相交时扩到 token 头）；`tui_in_erase` 内部先登记被完整覆盖的 token；鼠标点击 `tui_chip_click`；提交进历史前先 strip token |
| 提交与附件 | `queue.uya` / `ag_plan_pump.uya` / `llm.uya` / `ag_tools_schema.uya` / `ag_interactive_tasks.uya` / `imgx.uya` | 入队同时存 clean（剥完 token）与 marked（`[img <8hex>]`）；空闲主循环取 clean+marked，干净文本进历史/模型，marked 给转录与日志可选 `display`（`ag_tui_replay` 优先用它回放）；纯图提交口径（空闲：`agent_submit_skip` 就地填占位 `AGENT_USER_IMG_PLACEHOLDER`「（图片）」再走普通带图路径；运行中：`llm.uya` 明确拒绝并提示）；回放兜底（`ag_tui_replay` / `ag_tui_seed_history` 对旧空 text + 附件按占位回放）；挂图去重 + 插 chip；点 × 的待撤 FIFO 由 agent 侧消费撤附件；`/image clear` 同步清输入行 token 并按相对位置前移光标 |
| 泵点 | `ag_plan_pump.uya` | 回合运行中与空闲主循环两头消费 `tui_take_chip_detach` |

**为什么不把 chip 当普通文本画**：普通文本走 `tui_in_display`（`tui_clean_into`），
`\x01`/`\x02` 会被洗成 `·`（`·img a1b2c3d4 x·`），既没有反差底色也看不出「点 × 可撤」。
`tui_draw_input_text_runs` 只在绘制层识别合法 token：`[` 与 payload 用 `TUI_ST_CHIP`、
末尾 `x` 那格用 `TUI_ST_CHIP_X`、`]` 用 `TUI_ST_CHIP`；分隔符字节不进帧（被 `[`/`]`
顶替，所以列数守恒）。

**列预算**：`budget_cols = w`（`tui_input_wrap_width()`）。尾部装不下时保持
`tui_put_clipped` 的老语义（补一个 `…` 且总列数不越界）。裁到 chip 中间是允许的
（chip 可以骑折行/被裁）—— 命中表此时按「实际画出 `x` 那格」登记，没画出来就不登记
（点不到 = 诚实）。

## 4. 不变量清单

1. `chip ⊆ 待发图`（正向不成立）：只有**整颗删掉 chip**（点 × / 退格 / Del / ctrl+w /
   ctrl+k）才撤对应那张图；`tui_input_clear`（ctrl+u、发送后清行、`/title` 采纳）
   **不动附件**。
2. 光标绝不落在 token 内部：`tui_in_home/end/up/down` 与 `tui_input_rowcol_off`
   得出的新光标统一过 `tui_chip_clamp` 吸附到该 token 的 `start`。
   `tui_input_set` / history 回填是整行替换，token 不会残缺，无需 clamp。
3. 命中表**不跨帧信任**（仿 `g_tui_in_vis_*`）：每帧开头 `tui_chip_hits_reset()`，
   没画出来的 `x` 格不登记。
4. 入队与进历史的都是剥完的文本（`tui_submit_push` 与 `tui_do_submit` 的
   `tui_hist_push` 前都先 `tui_chip_strip`）—— 历史 / 发给模型的字节里永远不出现
   `\x01\x02`，↑ 回填不会出现「幽灵 chip」；提交槽另存一份 marked 副本（`tui_chip_mark`）
   供待发块与转录显示，clean 契约不变。
5. 老样式编码一个字节都不能变：新样式 `TUI_ST_CHIP = 24` / `TUI_ST_CHIP_X = 25`
   排在表尾，`TUI_ST_COUNT = 26`，表长 208。
6. 鼠标坐标在 `tui_handle_one` 入口统一消费一次，分支里绝不再调 `tui_mouse_xy`；
   `tui_chip_click` 排在 `tabsbar_hit` 之后、`tabsbar_pane_active()` 早退之后、
   `tui_tasks_block_hit` 与 `tui_sel_begin` 之前（命中不起选区）。
7. `agent_image_attach_bytes` 按 id 去重：同图已在待发表 → notice + 返回 false，
   **不插 chip**。
8. `/image clear` 清表成功后（TUI 下）同时 `tui_chip_strip_input_all()`，chip 与
   pending 同时归零（光标按被删 token 中落在其前的字节数前移）。
9. 纯图提交（输入行只有 chip、剥完为空串）—— **路 B**：空闲主循环的闸门
   `agent_submit_skip`（`src/agent/ag_plan_pump.uya`）在 `line.len == 0 &&
   g_pending_imgs.len > 0` 时放行并**就地填占位文本** `AGENT_USER_IMG_PLACEHOLDER`
   （「（图片）」，定义在 `src/agent/ag_tools_schema.uya`）—— 之后历史 / 会话日志 /
   请求体（completions 的 `content:[{type:text,text:"（图片）"},{type:image_url,…}]`、
   responses 的 `input_text:"（图片）"` + `input_image`）/ 回放 / 屏显 `▎ 你` 全走
   正常带文字消息那条路；全仓**不出现「空 text + 附件」的消息形状**（此前没有网关
   接受空 text 块的依据）。`line.len == 0 && 无待发图` 照旧丢弃。运行中（steer
   路径，`llm.uya`）**明确拒绝并提示**「运行中不能单独发图：带上文字，或等本轮结束
   再回车发图」，不把空串塞进 steer 收件箱（`agent_claim_steer` 只 `hist_push` 不挂
   附件，空消息会丢图）。
   回放兜底：占位进 text 之前的旧日志只有空 text + `attachments` → `ag_tui_replay`
   的 `tr_user` 与 `agent_tui_seed_history` 对有附件的事件按同一份占位回放，不让那
   一轮的 `▎ 你` 静默消失。
10. `tui_chip_insert` 预检 `g_tui_in.len + 16 <= TUI_IN_MAX`：装不下整颗就不插、返回
    false（否则 `tui_in_insert` 截成半截非法 token）。
11. 转录区 `▎ 你` 的显示由 `tui_chip_mark` 按原插入位置把合法 token 换成
    `[img <8hex>]`（不带 `x`、不可点删）；会话日志 `user/message` 只在 marked 与
    clean 不同时写可选 `"display"`，`ag_tui_replay` 优先用它回放，老日志无 `display`
    仍走原 text / 占位兜底；标记不进历史 / 模型正文 / 请求，纯图占位「（图片）」不变。

## 5. 踩坑

* **可打的定界符会误伤**：如果用 `[...]` 之类的可打字符做 token 边界，用户真打一段
  `[img ...]` 文本会被误认成 chip 并被剥离。选 `\x01`/`\x02` 是因为键盘打不出来、
  ctrl+a/b 不产生字符事件。
* **宽字符 chip 会崩列数学**：chip 必须全 ASCII（1 字节 = 1 列）；一旦 payload 混入
  宽字符，`tui_in_step` / `tty_clip_bytes` 的列换算就对不上，折行与光标全错位。
* **pane 活动时不响应点击**：pane 是另一台终端，父层输入行不可见；点击必须在
  `tabsbar_pane_active()` 早退之后才判。
* **命中表不跨帧信任**：上一帧画过的 `x` 这一帧可能被裁掉或换行挪走；用跨帧标志
  记账会让「点不到的位置」看起来可点。
* **`tui_in_erase` 里先登记再挪字节**：放在挪字节之后的话，被删区间内的 token 已经
  不在缓冲里，扫不到（覆盖不完整）。
* **入队剥离不能改原缓冲的 `g_tui_in`**：`tui_submit_push` 拿的是指针，剥离写进
  临时 Buf；输入行里的 chip 要留给用户看见（且失败时文本要留在输入行）。
* **空 text + 附件没有任何网关依据**：completions / responses 的 text 块固定写空串，
  全仓也没有空文本 + 附件消息的先例 ⇒ 纯图提交必须在**调用侧**先填占位「（图片）」
  （`agent_submit_skip` 就地把 `line` 填满），再走 `agent_push_user_with_imgs` /
  `agent_log_user_att` / `tui_add_user` —— 这几处一行都不用改。
  运行中不能把空串塞进 steer 收件箱（`agent_claim_steer` 只 `hist_push`），所以走
  「拒绝并提示」。
* **旧日志的空 text + 附件事件**：占位进 text 之前写下的日志 `"text":""`，`tr_user`
  若只认 `text.len > 0` 会把那一轮重放成只有 assistant —— 按 `attachments` 兜底
  成占位。
* **ctrl+w 按字节回溯会撞上 token 内部的空格**：必须检查 `[i, cursor)` 与合法 token
  是否相交，相交就把起点扩到 token 头，否则会删出半截非法 token。
* **历史里存原始 token 会造出幽灵 chip**：提交时 `tui_hist_push` 必须用剥完的文本。

## 6. 自测

`src/selftest/tuis_imgchip.uya`（轮次 `tui-imgchip`，注册在 `tuiselftest.uya`）：

1. 挂图（喂最小合法 PNG 给 `agent_image_attach_bytes`）后输入行帧里出现
   `[img <8hex> x]`，chip 段带底色 SGR、`x` 那格是 `TUI_ST_CHIP_X`；
2. 列守恒（80 列下 `abc<chip>de` 的光标坐标；40 列下折行与面板行数）；
3. 真 `tui_key_feed` 注入 SGR 鼠标按下序列（`ESC[<0;col;rowM`）+ `tui_handle_keys()`
   点 `x` → 泵点后 pending 减 1、token 消失；
4. 键盘：退格整颗删 / ←→ 一次跨整颗 / Del / ctrl+w（`abc<chip>def` 与
   `abc <chip> ` 两种形态）/ ctrl+k；
5. `tui_submit_push` 之后队列入队文本不含 `\x01`/`\x02`；
6. 提交带 chip 的输入 → 按 ↑ 回填 → 输入行文本不含 `\x01`/`\x02`、帧里不出
   `[img `，退格不误撤真正待发的那张；
7. 纯图提交：空闲路 `agent_submit_skip` 把空行填成占位「（图片）」→ 历史消息 text
   就是占位（`extra` 含附件、pending 清空）→ `build_model_request` 的 chat 与
   responses 请求都带占位 text + 图项、**没有**空 text 块；写日志重放（新事件 + 旧
   「空 text + 附件」事件）与 `agent_tui_seed_history` 都画出 `▎ 你 （图片）`；
   运行中 steer 路拒绝并提示、pending 保留；
8. `/image clear` 之后 chip 与 pending 同时归零；
9. 同图重复挂 → pending 仍 1、只有 1 颗 chip；
10. 非法 token（`\x01zzzzzzzzzzzz\x02`、截断 `\x01img 1234`）当普通文本、不剥、不崩；
11. 无 chip 的普通文本行里没有 chip 的背景码；
12. `tui_chip_mark` 按位置替换 `[img <8hex>]` / 多颗 / 非法截断原样保留；提交槽
    clean 与 marked 两条取用口；纯图 marked 为 `[img <8hex>]`；
13. 转录 live 与日志 `display` 回放：`hi <chip> 尾` 变 `hi [img <8hex>] 尾`，历史 /
    chat+responses 请求里没有 `[img `，日志带 `display` 且回放同标记，老日志占位兜底仍绿。

断言只读**帧文本 + 公开口径 + `g_pending_imgs`**，不读本轮新加的记账变量。
