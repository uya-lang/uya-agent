# 未发送的粘贴图片：清除功能（P161）

状态：已实现并验收（P161，验收记录见 §7）
起因：用户报「实现未发送的黏贴的图片的清除功能」。

## 1. 现象与根因

`ctrl+v` / `/paste` / `/image <路径>` 把图片挂进 `g_pending_imgs`（P51），随**下一条**
用户消息一起发出。批次语义本身没问题，但**唯一的出口是「发出去」**：

* `agent_imgs_clear()` 只在构历史成功之后被调一次
  （`ag_tools_schema.uya` 的 `agent_push_user_with_imgs`）；
* 命令面没有清空入口：`/image` 裸命令只报张数，带参数一律当路径；
* `ctrl+z`（P137）撤的是「待发**消息**」，不是图片附件。

于是粘错一张图之后，用户只有两条路：带着它发出去，或者退出进程。这是 P51
「挂上了要看得见」的对偶面 —— 看得见，却撤不掉。

## 2. 交互设计

**一条命令：`/image clear`。**

为什么不做快捷键：`ctrl+z` 已经是「撤回最后一条待发消息」，让它再兼职清图会把
「待发消息队列」与「待发图片表」两种先后语义混在一起（谁算「最后一条」说不清）；
新开一个键又要动键层（`term/tui/keys.uya`）+ 请求位（`hook.uya`）+ 泵点 + 主循环
四层，并在 TUI 自测里补键路由——收益远小于一条可发现、可补全、两种模式都能用的
斜杠命令。

可发现性从四个地方给：

1. 裸 `/image` 的状态行里加一行用法；
2. 挂图回执本身带一句「/image clear 可清掉」；
3. `/help` 浮层与命令面板（`agent_tui_commands`）的命令行；
4. 滚动模式（`--no-tui`）的 `/help` 文本。

## 3. 行为口径

| 场景 | 行为 |
|---|---|
| 表里 N>0 | 清空整表，回执 `已清掉 N 张待发图片（不会随下一条消息发出）`；下一张挂图从 1 数起 |
| 表里 N==0 | 不动任何东西，回执 `没有待发图片可清（还没挂上任何图）` —— **绝不静默** |
| 回合运行中 | 泵点（`ag_plan_pump.uya`）的 `/image` 分支已经能派发，清图与挂图同一条路 |
| 滚动模式 | REPL 的 `/image` 分支同一个函数，回执走 `[image] ` 前缀（`agent_attach_notice`） |
| 清掉之后 | 再挂同一张图仍能挂上（内容寻址落盘幂等，见下） |

**只丢引用，不删盘上的文件**：附件按 `<id>.<ext>` 内容寻址，同一张图可能已经随
某条历史消息发出去过（恢复会话要按路径读回），也可能在别的待发批次里复用。
按 id 删会把「已经发过的」那张一起弄丢，症状是恢复会话后构请求**静默跳过**它
（与踩坑 164 同族）。所以清图 = `imgx_list_free` + 复位一张空表，磁盘那份留给
`imgx_store` 的幂等复用。

**不做的事**（明确非目标）：单张删除（`/image drop N`）、`ctrl+z` 兼职清图、
删盘上字节、清理「已发出」的附件。

## 4. 代码落点

| 文件 | 改动 |
|---|---|
| `src/agent/ag_interactive_tasks.uya` | `agent_cmd_image` 识别 `clear`；新增 `agent_image_clear_cmd`（带函数头注释，`doc-cover` 要求）；裸命令状态行补用法；挂图回执补提示 |
| `src/agent/ag_tui_sessions.uya` | 命令面板 / `/help` 的 `/image` 行改成 `[路径|clear]` |
| `src/agent/ag_worktree.uya` | 滚动模式 `/help` 同一行 |
| `src/term/tui/hook.uya` | 帮助浮层的键位说明里补一句（整段字面量有行宽豁免） |
| `src/agent/ag_plan_pump.uya` | 该分支的注释补一句「clear 也走这里」 |
| `Makefile` | `e2e-inputimage` 加 ②c：真二进制 + 真 REPL 的清除三条腿 |

## 5. 测试（防假绿）

`make e2e-inputimage` 的 ②c 用真二进制、真 REPL（`--no-tui --quiet`），顺序固定：

```
/image <png>      → 已挂上：
/image            → [image] 待发图片 1 张
/image clear      → 已清掉 1 张待发图片
/image            → [image] 待发图片 0 张
/image <同一个>   → 已挂上：            （证明盘上那份还在，幂等可复用）
/image clear      → 已清掉 1 张待发图片
/image clear      → 没有待发图片可清
```

判据是**逐条子串**（`grep -c` 数出现次数），不是「跑完没报错」。缺任何一条、
或把清空写成默默返回，这一轮就红。

## 6. 风险

* 文案与面板/帮助表两处不同步 ⇒ 用户查不到出口。判据只钉 `e2e-inputimage` 的
  回执；帮助行由肉眼 + `make doc-audit`/`doc-cover` 守（它们不校验文案内容）。
* 误以为清图会删盘：文档三处（本文件 / `DESIGN.md` §13.1 / `README.md`）写明
  「只丢引用」。
* `agent_cmd_image` 已 30 行上下，加一个分支仍在 100 行内；新函数 20 行内，
  新行全部 ≤80 码点（`make lint-size` 守）。
* 文件 `ag_interactive_tasks.uya` 存量已 2289 行（>2000）—— 历史欠账，本轮
  不追；只保证**新增的行**合规（AGENTS.md 的口径）。

## 7. 验收命令

```bash
make build
make lint-size
make e2e-inputimage
make doc-audit
make doc-cover
```

验收记录（P161）：

* `make lint-size` → `通过（本次改动的 5 个文件满足 AGENTS.md 三条指标）`；
* `make e2e-inputimage` → `通过（…；/image clear 清得掉待发图且不删盘；…）`，
  ②c 五条判据全绿（清后 0 张、同图可再挂、回执张数两次、空表明说没得清）；
* `make doc-audit` → `通过（没有冲突标记）`；
* `make doc-cover` 的两处红（`agent/workflow.uya:720` 的 `wf_tool_workflow`、
  `selftest/tuis_hint_caret.uya:240` 的 `tuihc_case_narrow`）是**既有欠账**：
  两处在 `HEAD` 就没有前置注释，本轮一个字节没动这两个文件；新函数
  `agent_image_clear_cmd` 没有出现在缺口清单里。

## 8. 分解与里程碑

1. 设计 + todo（本文件）；
2. worker 实现 + 补 e2e（一次派发，改动集中在 `src/agent/` + `Makefile`）；
3. 集成者复核 diff、跑上面五条命令、按任务提交一次；
4. 文档同步（本文件 §7、`DESIGN.md` §13.1、`README.md` / `README.en.md`）。
