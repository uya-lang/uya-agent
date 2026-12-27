# 转录区图片标记（`[img <8hex>]`）设计

需求（用户原话）：「2.转录区的图片显示也是用[img hex]的标记显示在文本的插入位置」。

## 1. 现状

* 全屏 TUI 挂图（`/image` / `ctrl+v` / `/paste`）成功后，输入行光标处插一颗
  `[img <8hex> x]` chip（`src/term/tui/chip.uya`，见
  `docs/tui-image-chip-design.md`）。
* 回车提交时 `tui_submit_push` 把 chip token **剥掉**再入队；纯图提交由
  `agent_submit_skip` 就地填 `AGENT_USER_IMG_PLACEHOLDER`（「（图片）」）。
* 转录区 `▎ 你` 只拿到剥完的正文；图片信息靠用户条目后面单起的一条 NOTICE
  （`⎿ 图片 image/png ...`）表达，**看不到图片在正文里的插入位置**。

## 2. 目标行为

转录区里用户消息的图片显示成 `[img <8hex>]`（**不带 `x`**，转录区不可点删），
精确落在输入行里 chip 所在的字符位置：

```
输入行：  看这个 [img a1b2c3d4 x] 怎么样
转录区：  ▎ 你 看这个 [img a1b2c3d4] 怎么样
```

* 多张图各自按插入位置替换；纯图提交（输入行只有 chip）转录区画出
  `[img <8hex>]`（而不是 `（图片）`）。
* **模型/历史/日志的 `text` 保持干净**：chip 照旧剥离，纯图占位照旧是
  `（图片）`；`[img <8hex>]` 只进显示层与日志的可选 `display` 字段，不进模型请求、
  不改请求形状、不进 `History` 正文。
* `agent_echo_imgs` 的详情 NOTICE 行保留（宽高/大小/文件名仍在那一行）。
* 会话日志 `user/message` 增加可选字段 `"display"`（仅当 display 与 text 不同时
  写）；`ag_tui_replay` 的 `tr_user` 优先用它回放，老日志没有该字段时照旧走
  `text` / 占位兜底。
* 明确不做：滚动模式（没有转录区）、web 页面、模型请求正文里加标记、
  运行中 steer 路径的附件语义调整。

## 3. 落点

| 文件 | 改动 |
|---|---|
| `src/term/tui/chip.uya` | 新增 `tui_chip_mark(p, n, out)`：非 token 字节原样拷，合法 token 写成 `[img <8hex>]`，返回替换颗数；不认 `imgx`/agent |
| `src/term/tui/queue.uya` | `TuiSubmit` 增加并行 `disps` 槽位；`tui_submit_push` 同时存 clean（`tui_chip_strip`）与 marked（`tui_chip_mark`）；新增 `tui_take_submit_marked(clean, disp)`（原 `tui_take_submit` 保持返回 clean 不变）；`tui_take_submit_last` / `tui_queue_reset` 同步释放；待发块 `tq_item_line` 用 marked 显示提交槽（无 token 时与 clean 逐字节相同） |
| `src/agent/ag_plan_pump.uya` | 空闲主循环取提交时用 `tui_take_submit_marked`；`agent_submit_skip` 之后 display 为空则退回 `line`（占位）；写日志传 display、`tui_add_user` 传 display |
| `src/agent/ag_title_prompt.uya` | 新增 `agent_log_user_att_disp`（旧 `agent_log_user_att` 保持签名不变，转发空的 display）；有 display 时在 `user/message` 写 `,"display":<json>`（缓冲大小把 display 算进去） |
| `src/agent/ag_tui_replay.uya` | `tr_user` 读 `"display"`，有就用于 `tui_add_user` / `tui_add_steer`；注入判据仍用 `text`；老日志无 display 走原逻辑 |
| `src/selftest/tuis_imgchip.uya` | 补 `tui_chip_mark`、`tui_take_submit_marked`、转录区帧里标记位置、日志 `display` 字段与回放、纯图回放标记；现有纯图/请求/历史判据保持绿 |
| `docs/tui-image-chip-design.md` / `DESIGN.md` §19.63 / `README.md` | 同步说明转录区标记 |

## 4. 不变量与边界

1. `tui_take_submit` 的既有契约不变：返回剥完 token 的 clean 文本；新增的
   `disp` 不含 `\x01`/`\x02`，只有 `[img <8hex>]` 明文。
2. 模型请求与 `History` 正文不出现 `[img `；纯图提交的请求仍是占位 `（图片）` +
   图项。
3. 旧日志、旧自测夹具没有 `"display"` 时输出逐字节不变（占位兜底仍有效）。
4. 标记替换只认合法 chip token（`tui_chip_at`），非法/半截 token 原样走普通文本。
5. 转录区显示直接用现有 `tui_add_user` 条目文本，不改 mdview / 列宽数学；
   `[img <8hex>]` 是纯 ASCII，mdview 当普通文本画（后面没有 `(`，不当链接）。

## 5. 验收

* `make build`、`make lint-size`、`make tui-selftest`；
* `make doc-audit`、`make doc-cover`（若文档有引用/覆盖要求）；
* `selftest[tui-imgchip]` 新增断言：输入 `hi <chip>` 提交后 clean 仍是 `hi `，
  marked/转录帧是 `hi [img <8hex>]`；日志有 `"display"` 且回放同帧；纯图转录
  显示 `[img <8hex>]` 而请求/历史仍是 `（图片）`。
