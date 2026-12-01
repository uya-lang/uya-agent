# 标签条鼠标关闭按钮（P156）

状态：已实现并验收（`make check` / `make build` / `make lint-size` /
`make doc-cover` / `make tui-selftest`；`--tui-demo` 仍 65021 B 逐字节不变）。
用户原话：

> 实现会话的标签能直接用鼠标关闭的小按钮

## 1. 目标

浏览器式标签条的每一格（`sub-N` / `tty-N`）右侧画一个 `×` 小按钮，
**鼠标左键点它 = 关掉这个标签**，不用先切过去再按 `Ctrl+B x` 或敲
`/tab close`。`main` 不能关，不画按钮。

这是 v3 设计 §5 里记的增强项：「窗口条/列表行上的 `×` 点击是增强项，尚未做」。
本轮只做**标签条上的 ×**；窗口列表浮层不吃鼠标，行上的 × 不在本轮。

## 2. 显示契约

| 标签 | 非活动 | 活动 |
|---|---|---|
| main | ` main ` | `[main] ` |
| 可关闭（id != 0） | ` label ● × ` | `[label ● ×] ` |

* 字形固定为 `×`（U+00D7，UTF-8 两字节、**1 显示列**），放在状态字形之后、
  右括号/尾部空格之前。样式：活动项 `TUI_ST_SEL`，非活动项 `TUI_ST_DIM`。
* 每一格宽度 +2（一个分隔空格 + `×` 本身）。滑窗、右侧提示、命中列区间
  全部继续按「本帧实际画出的列」算。
* 极窄终端（`budget < tabsbar_item_w`）的退化成整路径**不画 ×**（先保标签名），
  那一格整块仍是「点选切换」——没有按钮就没有可点的关闭区，不造假命中。
* 零标签 / 只有 main 时标签条仍然不占行：`--tui-demo` 逐字节不变。

## 3. 命中与动作

* 关闭热区 = **2 列**：`×` 左边那一格分隔空格 + `×` 本身
  （视觉上就是按钮及其内边距）。格内其余列（`[`、名字、状态字形、尾空格）
  仍然是「切到该标签」。
* `src/term/tui/tabs.uya` 负责几何：
  * 新增 `g_tabsbar_close0/close1[TABS_MAX]`（按槽位记关闭区列区间）。
  * `tabsbar_draw_bar` 每帧清零并重算；`tabsbar_sync_end` 压缩时必须和
    `g_tabsbar_col0/col1` 一起搬（P155 的同类坑：搬结构体不搬列区间，
    下一帧重绘前命中会落到错的标签上）。
  * `tabsbar_sync_end` 压缩之后还要把 `[w, TABS_MAX)` 这段**已确认 unused 的
    尾槽位**四套列区间一起清 0：关掉最后一个标签时它走的是「free 但不参与搬运」
    那条路，旧 `×` 热区会留在槽位上，下一拍 `tabsbar_alloc` 把槽位分给新标签
    后，重绘之前点旧 `×` 列会关掉**刚新建的那个标签**（`tty-N` 就是杀错 shell）。
  * 新导出 `tabsbar_close_hit(r, c, out_id) bool`：行 == 标签条行、
    `c` 落在某格的关闭区 ⇒ 写 `out_id` 并返回 true。
* `src/term/tui/hook.uya` 的鼠标按下（`tabsbar_hit` 命中标签条之后）：
  先问 `tabsbar_close_hit`，命中就调 agent 层的 `atabs_close_id(id)`；
  否则走原来的 `tabsbar_pick` 切换。**坐标仍然只在 `tui_handle_one` 入口
  消费一次**（invariant 不变）。
* `src/agent/ag_tabs.uya` 新增 `atabs_close_id(id) bool`：
  把现有 `atabs_close_active()` 的函数体原样改成按 `id` 收口
  （0 = main 回一句不能关；< 0 = `atabs_user_close` + 回执；> 0 =
  `atabs_remove` + `atabs_closed_add/prune` + `atabs_reconcile` + 置脏），
  `atabs_close_active()` 变成 `return atabs_close_id(tabsbar_active());`。
  不新增状态、不改关标签的语义（关标签 ≠ 杀 worker）。
* 为什么在键层直接调 agent：与 `Ctrl+B x`（`panein_cmd` 调
  `atabs_close_active`）同一条路，空闲/回合运行中的泵点都能立刻生效；
  走请求位反而要等主循环。

## 4. 改动文件

| 文件 | 改动 |
|---|---|
| `src/term/tui/tabs.uya` | `×` 绘制、宽度、关闭列区间、`tabsbar_close_hit`、压缩搬运 |
| `src/term/tui/hook.uya` | 鼠标按下先判关闭区，命中调 `atabs_close_id` |
| `src/agent/ag_tabs.uya` | 新增 `atabs_close_id`，`atabs_close_active` 改为薄壳 |
| `src/selftest/tuis_tabs.uya` | 标签条文本更新 + 关闭区/压缩/点关闭/尾槽位清零的新段 |
| `src/term/tui/panein.uya` | 只补文件头依赖注释（`atabs_close_id` 由 hook 直调） |
| `src/selftest/tuis_panein.uya` | pane 活动时用真 SGR 点击 `×` 关标签（坐标路由回归） |
| `src/selftest/tuis_pane.uya` | `[sub-1]` → `[sub-1 ×]` |
| `src/selftest/tuis_user.uya` | `[tty-1 ●]` → `[tty-1 ● ×]`；点 × 真杀 shell |

## 5. 不做

* 窗口列表浮层行上的 ×（浮层目前不吃鼠标，另开任务）。
* hover 高亮 / 双击 / 右键菜单。
* 键盘快捷键变化（`Ctrl+B x`、`/tab close` 原样）。
* `main` 的关闭按钮（main 不能关）。
* 不改外部终端窗口标题、不做 pane 内鼠标转发。

## 6. 验收

```bash
make check
make build
make lint-size
make doc-cover
make tui-selftest
./build/uya-agent --no-dsh-config --tui-demo >/tmp/after.txt
cmp /tmp/tui-demo-baseline.txt /tmp/after.txt
```

自测必须钉住：

1. main 没有关闭区；每个可关闭标签都有且只有一处关闭区。
2. 点关闭区调 `atabs_close_id` 关的是**那一格**（不是活动格）；点名字仍然只切换。
3. 关掉中间一格之后、下一帧重绘前的命中几何（close/col 两套列区间）跟着压缩搬。
4. pane 活动时 SGR 点击 `×` 能关（鼠标序列走 panein 路由，坐标不错位）。
5. `tty-N` 点 × 真的杀进程组（`atabs_user_count` 归零、回 main）。
6. 零标签快照不变：`./build/uya-agent --no-dsh-config --tui-demo` 与改动前 cmp。
7. 关掉**最后一个**子标签腾出的尾槽位四套列区间全 0；下一拍复用该槽位的新标签
   在重绘前点旧 `×` 列**不命中**，重绘后才有 2 列关闭区（突变验证过：去掉尾段
   清零，这两条断言立刻红）。

## 7. 风险

* **列区间两套记账**：`col0/col1` 与 `close0/close1` 必须同生同死（画、清、搬
  三处）。漏搬一处 = 刚关一个标签后点另一个点错/点不中（P155 已踩过）。
* **尾槽位的陈旧热区**：压缩只搬「还活着」的槽位，被 free 的尾槽位不在搬运
  路径上；不清就会把旧 `×` 热区递给下一拍复用该槽位的新标签。清尾段数组是
  一行循环，别只在「搬走」那条分支里清。
* **宽度 +2 让窄屏更早滑窗**：不能因此把活动格挤出去；`tuis_scan_rows` 的
  四条不变量必须继续全绿。
* **关闭非活动标签**：不能顺便把活动标签切走；只有关掉的就是活动标签时才
  由 `tabsbar_sync_end` 回 main（现有语义）。
* **鼠标序列与浮层/pane 的坐标契约**：关闭分支必须在 `tui_handle_one` 已
  消费坐标之后，分支里不许再调 `tui_mouse_xy`。
* **点关闭区旁边的边界**：区间是闭开 `[close0, close1)`，`×` 右侧一格
  （活动项是 `]`）仍算切标签，自测要钉左右边界。
