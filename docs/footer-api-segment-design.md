# 设计：信息行尾部的线协议段（P257）

## 需求

用户原话：**「在脚注的思考强度旁边添加使用的 api」** —— 也就是 TUI 面板信息行
（口语叫「脚注」）里 ` · <强度>` 那一段旁边，再挂一段**当前生效的线协议**。
看的时刻正是「这一发请求在打哪条协议」最需要一眼确认的时刻（换模型、404
协商翻转）。

## 设计

### 短名映射（`llm_style_short`，src/net/llm.uya）

正式名太长（`openai-completions` 18 字符），信息行预算按字节吃紧；显示用**短
名**，三个名字统一按**端点形状**命名：

| style | 端点 | 短名 |
|---|---|---|
| LLM_STYLE_RESPONSES | `/v1/responses` | `responses` |
| LLM_STYLE_CHAT | `/v1/chat/completions` | `completions` |
| LLM_STYLE_ANTHROPIC | `/v1/messages` | `messages` |
| 未知 | —— | `completions`（与 llm_style_name 同兜底） |

第三段**不叫 `anthropic`**：那是厂商名，放进协议段会和「提供方」段
（`g_tui_provider`，那里印的正是 alpha/beta/anthropic 这类厂商键）混起来；
按端点形状命名则三段同一口径，读的人不需要在两个段之间做语义切换。
正式名仍走 `llm_style_name`（日志/错误信息用）。

### 段序与排版（`tui_draw_info_row`，src/term/tui/screen.uya）

信息行模型段固定为：**模型 → 提供方 → 强度（P37）→ 线协议（P257）**。
强度段与协议段合成**一份 `tail` 缓冲**（每段前缀 ` · `，4 字节 3 列），先按
`g_tui_effort`、再按 `g_tui_api` 拼；`model_w` 预算加的就是这块 tail ——
预算与绘制同源，没有第二份算术。两段皆空时 tail.len == 0，整行与从前
**逐字节相同**（默认排版不变的老承诺顺延）。哪段为空哪段不画：没设置过
强度不画强度段，协议段没值（理论不发生，兜底）也不画，两段互不牵连。

### 显示层端口（src/term/tui/status.uya）

ui-audit ③：端口层不许依赖执行核 —— 显示层只收字符串。新增
`g_tui_api: Buf`（与 `g_tui_effort` 并列，`tui_state_ensure` 一并拉起）、
写入 `tui_set_api(p, n)`（幂等：值没变不标脏；变了才 `tui_mark_dirty`）、
只读 `tui_state_api()`（自测断言用，仿 `tui_state_effort`）。

### 刷新点（agent 侧算好再推，共四处）

口径统一走 `api_style_now(cfg)` —— 「本次请求实际用什么协议」，含 404 协商
结果（`g_api_probe_done` / `g_api_resolved`）；短名走 `llm_style_short`：

1. `agent_api_refresh_ui(cfg)`（src/agent/ag_workspace_model.uya，新增）：
   `cfg.worker_cfg` 为真直接 return —— P204 同一守卫（worker cfg 副本不许
   碰父进程的全局显示状态，docs/fix-worker-profile-ui-pollution.md）；否则
   `tui_set_api(llm_style_short(api_style_now(cfg)), ...)`。
2. `agent_model_refresh_ui` 在 `tui_set_effort(...)` 之后调用它 —— 换模型/
   强度那两条 apply 路（含 /model、/effort 浮层与 worker 之外的 CLI 命令）
   一并覆盖。
3. `agent_tui_start` 与 `agent_tui_demo`（src/agent/ag_plan_pump.uya）在
   `tui_set_effort(...)` 之后各调一次 —— 开机屏 / 演示屏也带线协议段。
4. `agent_step` 里 `api_negotiate` 翻转为真时（src/ag_request_stream.uya）
   `continue` 之前调一次 —— 协商翻到 completions 后信息行当场跟着换，
   别等下一回合。

## 回归判据（四处自测，均已进 make selftest / tui-selftest）

1. `src/selftest/tuis_tail.uya`（tui-model 轮）：
   - 4b) 切到 beta（声明 openai-completions）后屏上有 ` · completions`；
     切回 alpha/a-one 后回到 ` · responses` —— 钉「换模型/提供方协议段跟着换」；
   - 5) `tui_set_effort("high")` + `tui_set_api("responses")` 后屏上有
     ` · high · responses`（段序固定）；清 api 后强度段还在；清强度只留 api
     时 api 段**照画**（两段独立，120 列档避免跑马灯裁字造成假绿/假红）。
2. `src/selftest/tuis_inforow.uya`：`tuii_plan` 镜像与生产同口径（尾段分隔符
   按 4 字节，原 effort 的 `3 + len` 一并纠正为 `4 + len`）；新腿：api 段在场
   时 88 列档（带任务块）模型段仍 ≥ TUI_INFO_MODEL_MIN —— 镜像算术写错口径
   时第③条逐列核对当场红。
3. `src/selftest/st_tasks_ws.uya`（ws_profile_ui 轮）：父侧多钉一段
   `tui_set_api("parent-api", 10)`，profile apply 之后断言 `tui_state_api()`
   仍是 `parent-api` —— worker 路线（delta 声明 openai-completions）一旦越线
   写父全局，协议段当场分得出来。
4. `src/selftest/st_anthropic.uya`（anth-names 轮）：`llm_style_short` 三条
   断言 `responses` / `completions` / `messages`（外加未知 style 兜底
   completions）。

## 验收命令（CODING.md §5）

```bash
make lint-size
rm -rf build && make build
make check
make tui-selftest
make model-selftest
make selftest
```

## 涉及文件

- `src/net/llm.uya`（`llm_style_short`）
- `src/term/tui/status.uya`（`g_tui_api` / `tui_set_api` / `tui_state_api`）
- `src/term/tui/screen.uya`（`tui_draw_info_row` 尾段两段一份算术）
- `src/agent/ag_workspace_model.uya`（`agent_api_refresh_ui` + 守卫 + 接线）
- `src/agent/ag_plan_pump.uya`（开机 / 演示屏两处刷新）
- `src/agent/ag_request_stream.uya`（协商翻转当场刷新）
- `src/selftest/tuis_tail.uya` / `tuis_inforow.uya` / `st_tasks_ws.uya` /
  `st_anthropic.uya`（回归判据）
