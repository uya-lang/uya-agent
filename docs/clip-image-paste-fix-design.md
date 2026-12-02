# 剪贴板粘图两处修复：回合运行中贴不上 / 图片被当文本

> 用户报告：「修复再思考中黏贴不了图片问题，和有时候黏贴图片编程乱码文本」。
> 截图回执：`已粘贴剪贴板文本（9156 字节），回车发送`，**没有来源后缀**。
> 本文是这条线的设计 / 取证 / 验收记录。

## 1. 现象（用户报告的两种）

1. **回合运行中贴不上图**：模型在思考 / 流式 / 跑工具时按 ctrl+v，
   屏幕上什么都不发生（图没挂上，文本也没插进输入行）。
2. **有时贴图变成乱码文本**：回执说「已粘贴剪贴板文本（N 字节）」，
   输入行里是一段乱码；N 看起来是图片的字节数（截图是 9156）。

## 2. 已确认的事实（读代码 + 现场）

### 2.1 事实 1：ctrl+v 只置请求

`src/term/tui/hook.uya` 的键处理里，ctrl+v 只写 `g_tui_req = TUI_REQ_PASTE`
（ctrl+t / shift+tab / ctrl+z 同一套分工）。请求位是**单槽** `g_tui_req`:
后续任何一条请求都会把它覆盖掉。

### 2.2 事实 2：空闲路径有人收，运行中路径没人收

* 空闲：主循环 `tui_take_request()` → `req == TUI_REQ_PASTE` →
  `agent_clip_paste(cfg)`（`src/agent/ag_plan_pump.uya` 主循环那一段）。
* 回合运行中：主循环整段不跑，改由 `agent_pump_block` 收请求。它现在
  **只收** TASKS / MODE / COPY / QUEUE_UNDO / SESS_ALL 五条（各有一个
  「只认自己」的取用口）。**PASTE 没有任何消费者** ⇒ 运行中按 ctrl+v
  既不执行、又会被下一条请求覆盖丢掉。这就是现象 1。

### 2.3 事实 3：粘连文本的唯一来源是 X11 文本段

回执文案由 `agent_clip_paste`（`src/agent/ag_interactive_tasks.uya`）在
`code == CLIP_TEXT` 时打。`clip_paste`（`src/media/clip.uya`）只有三种来源
能给出 `CLIP_TEXT`：终端 5522 / X11 / 外部 helper。本机：

* deepin-terminal 6.5.21：不实现 OSC 5522（P85 已有实测记录），
* PATH 里没有 `xclip` / `wl-paste` / `xsel` / `pngpaste`，
* `XDG_SESSION_TYPE=x11`、`DISPLAY=:0`。

回执里**没有来源后缀**（`clip_src_hint` 对 X11 本机会话返回空串），
因此命中的是 **X11 路**。也就是说：9156 字节的图片数据是在
`clipx_paste` 的**文本分支**被读出来的。

### 2.4 事实 4：X11 路的收数据段没有校验「这块数据是谁的」

`src/media/clipx.uya`：

* `clipx_convert`：只认事件类型 31（SelectionNotify），**不校验**事件里的
  selection / target / requestor 三个字段。任何一个迟到的 SelectionNotify
  都会被当前这次 convert 收下。
* `clipx_read_target`：`clipx_getprop` 用 `type = AnyPropertyType` 读属性，
  只回传 **format**、**不回传 type atom**；`clipx_read_target` 只拿
  `fmt == 32 && len == 4` 判 INCR，**完全不校验属性类型**。于是
  `image/png` 的属性内容（PNG 字节）会被当成 `UTF8_STRING` 的文本收下。
* 同一次 `clipx_paste` 里所有 target 复用同一个属性 atom（`UYA_CLIP`），
  且 `buf_reset(out)` 在 `clipx_getprop` **之后**才做 —— 属性里残留的
  上一档数据不会被清掉。
* 图片四个 target 各自跑一遍完整的 `TARGETS` 转换（4 次往返），
  既慢又放大上面那个「迟到应答被错认」的窗口。

⇒ 只要某一次图片转换的应答晚到（或对端把二进制塞进文本 target），
PNG 字节就会被当成文本插进输入行。这正是现象 2；「有时」= 时序相关。

## 3. 方案（两条线，改的文件互不重叠）

### A. 回合运行中贴图（worker A）

1. `hook.uya`：加 `tui_take_paste_request()` —— **只认 PASTE**、不碰别的
   请求（照抄 `tui_take_tasks_request` / `tui_take_copy_request` 的形状，
   理由写进注释：拿 `tui_take_request()` 顶替会吃掉 shift+tab）。
2. `ag_plan_pump.uya` 的 `agent_pump_block`：在 COPY 附近消费 PASTE 并
   就地执行 `agent_clip_paste(cfg)`（只读剪贴板 + 写输入行/挂附件，
   不动历史，与 COPY 同一条安全性论证）。
3. **阻塞上限**：粘贴是用户显式动作，但运行中不能把流式/中断卡住。
   要实测「回合中贴一张图」的最坏停顿（5522 探测 1500ms 已被缓存；
   X11 每步 2500ms），并保证贴完之后中断检查与流式继续正常。
   若停顿不可接受，只允许走已知快路径，并在报告里给出数字。
4. 请求单槽覆盖：本轮不扩成多槽；泵点每圈都跑（流式 ≤50ms），
   窗口很小。若实现时发现确有丢请求，再单独说明并给最小改法。

### B. 图片被当文本（worker B）

1. `clipx_convert`：校验 SelectionNotify 的 `selection` / `target` /
   `requestor` 与本次请求一致；不一致就**丢弃并继续等**（迟到应答
   不能再被后来的 target 收下）。
2. 每次 convert 之前清一次属性（或按 target 用不同属性 atom），
   保证「这一档拿到的数据一定是这一档的」。
3. `clipx_getprop` 回传 **type atom**；`clipx_read_target` 校验：
   图片 target 的属性类型必须就是该图片 atom；文本 target 只认
   `UTF8_STRING` / `STRING` / `TEXT` / `text/plain*`。类型不符 →
   丢弃该数据（`out` 清空）并返回失败，绝不跨档使用。
4. `TARGETS` 只读一次（现在四个图片 target 各读一遍），在本地列表里
   比对四档 atom —— 少 3 次往返，也少 3 个错认窗口。
5. 兜底（`agent_clip_paste`）：拿到 `CLIP_TEXT` 后先嗅魔数
   （PNG / JPEG / GIF / WebP）→ 是图片就走附件管线（`agent_image_attach_bytes`）；
   文本里含 NUL / 非法 UTF-8 → 明确回执「剪贴板数据不像文本」，
   **绝不**把二进制插进输入行。这是防回归的最后一层，不是替代 1–4。

## 4. 验收

* A1 `make build` 通过。
* A2 `make tui-selftest` 通过（含新增用例）。
* A3 `make lint-size` 通过（新增行 ≤80 码点、函数 ≤100 行、文件 ≤2000 行）。
* A4 `make codegen-audit` 通过。
* A5 新增用例都要有「改前红、改后绿」的反证记录（把关键判断临时
  改成 `while false` / 直接 return true 看它红）。
* A6 真机 X11 证据：用 /tmp 下的 C/Xlib 夹具（不入库）复现
  「图片字节被当文本」；修复后同一夹具不再复现。报告里给命令与输出。

## 5. 非目标 / 风险

* 不改三源优先级、不改已有回执措辞、不动 imgx 的预算口径。
* 运行中读剪贴板是阻塞 IO：必须实测并报告最坏停顿。
* 请求位仍是单槽：本线只把 PASTE 接到泵点，不扩多槽。
* 不动 `watch_since` / NOTICE 截断那条已修的线（docs/tui-notice-clip-utf8.md）。

## 6. 文件清单（谁改谁）

| 线 | 文件 |
|----|------|
| A | `src/term/tui/hook.uya`、`src/agent/ag_plan_pump.uya`、TUI 自测片 |
| B | `src/media/clipx.uya`、`src/agent/ag_interactive_tasks.uya`、`src/selftest/st_clip.uya` |
| 记录 | 本文件（monitor 写，两条线合入后补落地清单） |

## 7. 落地清单（合入后补）

| 症状 | 修复 | 回归判据 |
|------|------|----------|
| （待填） | | |
