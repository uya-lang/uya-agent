# /watch 跟随浮层的鼠标滚轮滚屏（P164）

状态：设计已定，等待实现与验收（验收记录见 §6）

用户口径（原话）：「修复watch窗口不能鼠标滚屏问题」。

## 1. 现状与根因

`/watch sub-N` 打开的是 **reader 型浮层**（`src/term/tui/watch.uya` 的
`tui_overlay_watch_open` → `overlay.uya` 的 `tui_overlay_reader`），
它与 plan 审阅浮层共用同一套按键处理 `tui_ov_key_reader`（在 `watch.uya`）。

浮层开着时，`hook.uya` 的 `tui_handle_one` 把**所有**按键事件整交给
`diff.uya` 的 `tui_ov_key`；后者对 reader 型分派到 `tui_ov_key_reader`。
那个函数认 `↑/↓`、`pgup/pgdn`、`home/end`，**不认**
`TUI_K_WHEEL_UP/DOWN` —— 两个滚轮事件落到函数末尾那句
「reader 模式不做过滤：其余按键一律忽略」被静默丢掉。
转录区那条滚轮分支（`hook.uya` 的 `TUI_K_WHEEL_UP/DOWN` → `tui_scroll_up/down`）
在浮层开着时根本轮不到。

于是用户看到：**/watch 浮层里滚轮一点反应都没有**，只能靠 `↑/↓`
或 `pgup/pgdn`。`/diff` 浮层当年踩过同一个坑并已修（见 `diff.uya` 的
`tui_ov_key_diff` 里 `TUI_K_WHEEL_*` 分支的注释），reader 型这条腿漏了。

## 2. 口径（这次定死）

| 场景 | 行为 |
|---|---|
| `/watch` 浮层里滚轮上 | 正文**按行上滚 3 行**（`TUI_OV_WHEEL_STEP`），并**停跟随**（与 `↑`/`pgup` 同一条口径） |
| `/watch` 浮层里滚轮下 | 正文下滚 3 行并夹到上界；**滚回底部即恢复跟随**（与 `↓`/`pgdn`/`End` 一致） |
| 跟随态下滚轮上，但正文本来就装得下（无可滚） | 与 `↑` 一致：照样停跟随（P42 的既有口径，不新开口子） |
| plan 审阅浮层（同一个 `tui_ov_key_reader`）里滚轮 | 同样滚正文 3 行（共享处理函数的自然收益；不滚动作选中项） |
| `/diff` 浮层 | **一个字节不变**（它有自己的 `tui_ov_key_diff`） |
| 无浮层时滚轮 | 一个字节不变（`hook.uya` 的转录区滚动） |

步长取 3 而不是转录区的 5：浮层正文区比转录视口矮，5 行一格的观感是
「跳一屏」；与 `/diff` 浮层的 `TUI_DIFF_WHEEL_STEP = 3` 取同一个手感。

顺手把浮窗底部那行按键提示补上「滚轮」：跟随态
`… · 滚轮/↑↓ 往回看 · f 重新贴尾 · esc/q 关闭`，暂停态
`… · 滚轮/↑↓/pgup/pgdn 翻看 · …`。提示走 marquee，超宽自己滚，不要求
逐字节钉死整句（断言只钉「跟随中」/「已暂停跟随」这两个前缀）。

## 3. 落点

* `src/term/tui/watch.uya`
  * 新增 `const TUI_OV_WHEEL_STEP: usize = 3;`（文件内私有，命名按本目录
    `TUI_` 前缀，本仓模块级名字全局合并，别撞名）。
  * `tui_ov_key_reader` 在 `TUI_K_CHAR` 分支**之前**加两条：
    `TUI_K_WHEEL_UP` → `tui_ov_reader_up(TUI_OV_WHEEL_STEP)`；
    `TUI_K_WHEEL_DOWN` → `tui_ov_reader_down(TUI_OV_WHEEL_STEP)`。
    **不要**折成 `↑/↓` 走通用分支：`↑/↓` 在 reader 里也是滚正文，但
    折来折去会让「滚轮 = 一个事件」的判据在自测里量不到，且以后
    reader 的 `↑/↓` 若换语义会把滚轮一起带坏。
  * 两句 gloss 文案补「滚轮」（见 §2）。
* `src/selftest/tuis_overlay_wheel.uya`（新文件，<2000 行）
  * 新轮 `tui_overlay_wheel_round`：headless 100×30，用长正文开
    `tui_overlay_watch_open`，`tui_build()` 后注入真 SGR 滚轮字节
    （`ESC[<64;10;10M` / `ESC[<65;10;10M`），量
    `g_tui_ov_body_top` 与 `g_tui_ov_watch_follow`：
    上滚 ⇒ 位置变小 + 停跟随 + 屏幕出现「已暂停跟随」；
    下滚回底 ⇒ 位置回到原值 + 恢复跟随 + 屏幕出现「跟随中」。
    同轮再开一张 plan reader 浮层，钉「滚轮只滚正文、不动选中项」，
    防止这条共享修复把动作选中项带坏。
* `src/selftest/tuiselftest.uya`：注册 `tui_overlay_wheel_round`，
  头部的轮次清单补一行。
* `Makefile`：`SRC` 的 selftest 组里加新文件（放在
  `tuis_diff_scroll.uya` 之后即可；本组是函数不是常量，顺序无依赖）。
* 文档：本文件 + `DESIGN.md` §16 踩坑 177 + `README.md` 的 `/watch`
  说明补一句「浮层里滚轮/↑↓/pgup/pgdn 翻看」。

## 4. 判据（自测钉什么）

1. 修复前**必红**：滚轮注入后 `g_tui_ov_body_top` 一个字节都不动、
   `g_tui_ov_watch_follow` 仍为 true。
2. 修复后：上滚位移 > 0 且 < 一页（防「滚轮当 pgdn」）；停跟随；
   下滚回底恢复跟随。
3. 共享函数不越界：plan reader 浮层滚轮后 `g_tui_ov_sel` 不变。
4. 既有行为不回归：`tui-keys` 的键码表、`tui-diff` 的滚轮段、
   `tui-scroll` 的转录区滚轮全部照旧绿。

## 5. 边界与风险

* 首帧之前（`g_tui_ov_body_h == 0`、`g_tui_ov_rows_n == 0`）滚轮是空操作
  （`tui_ov_reader_top_max` 返回 0）—— 与既有的 `↑/↓` 完全一样，不单修。
* `tui_overlay_watch_update` 每次重推正文会清行表但保留 `body_top`；
  停跟随之后滚轮位置仍然保得住（既有口径，不加新状态）。
* 滚轮事件不携带坐标（`keys.uya` 只对 PRESS/DRAG/RELEASE 入坐标队列），
  所以不需要动 `tui_handle_one` 的坐标消费契约。
* 不把滚轮做成「点击浮层定位」「拖拽滚动条」—— 本仓鼠标交互只有
  滚轮 + 拖选两种，别顺手扩。

## 6. 验收记录（P164）

* 实现落点：`src/term/tui/watch.uya`（`TUI_OV_WHEEL_STEP = 3` +
  `tui_ov_key_reader` 两条滚轮分支 + 两句 gloss 补「滚轮」）、
  `src/selftest/tuis_overlay_wheel.uya`（新轮 `tui-overlay-wheel`）、
  `tuiselftest.uya`（注册 + 单轮调试入口 `UYA_SELFTEST_TUIWHEEL_ONLY`）、
  `Makefile`（SRC）。
* **修复前红灯**（先写测试、`watch.uya` 还没加分支时）：
  `UYA_SELFTEST_TUI_ONLY=1 UYA_SELFTEST_TUIWHEEL_ONLY=1 ./build/uya-agent --selftest`
  → rc=3，4 条 FAIL：`滚轮上没有任何反应（浮层把 TUI_K_WHEEL_UP 丢了）` /
  `往回看之后还在跟随` / `停跟随之后屏幕上没有「已暂停跟随」` /
  `plan 浮层里滚轮上没有滚正文`。修复后同一条命令 rc=0，
  `selftest[tui-overlay-wheel] ok`。
* `make check` rc=0；`make build` rc=0（`link-audit: 通过`，真静态）；
  `make lint-size` rc=0（本次改动满足三条指标）；`make doc-cover` rc=0
  （224 文件 / 5240 声明，缺注释 0）；`make doc-audit` / `make codegen-audit` /
  `make ui-audit` rc=0。
* 全量 `./build/uya-agent --selftest` rc=0：`SELFTEST PASS`，含
  `selftest[tui-overlay-wheel] ok（watch 滚轮上滚停跟随、回底恢复跟随；
  plan 滚轮只滚正文不动选中项）` 与既有的 `tui-scroll` / `tui-diff` /
  `tui-watch-pick` 全绿。
* 已知的**环境相关**红（不是本次改动）：`make selftest` 的 make 前置
  `e2e-config-flags` 在本机失败 —— 本 shell 设了 `UYA_AGENT_BASE_URL` /
  `UYA_AGENT_MODEL` 等变量，`--print-config` 自然是 `(source: env)` 而不是
  断言要的 `(source: default)`。换干净环境（`env -i`）即可；同一条链上其余
  前置（codegen/doc/ui 审计、e2e-version / exec / accept-nudge / retry）全过。