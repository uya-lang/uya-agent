# 出站脱敏（出口E）设计

状态：已实现并合入 main（4cffd9e，W1/W2/W3 落地，验收轮次通过）。目标：用户输入/工具结果/历史里的敏感信息在**发往模型端点之前**
统一脱敏；模型不能关掉它、也不能让未脱敏字节出去（结构闸门，不是提示词建议）。

## 1. 结论（讨论的落点）

能做，而且必须做在**唯一出站口**而不是「靠模型自觉」：

* 现有四路脱敏（A 子代理终答 / B 后台任务 / C 后台通知 / D 会话日志）都只管
  **落盘与交付给模型**，唯独**发给模型的请求体**没脱敏 —— 用户把 env 输出粘进
  输入框、或 `read`/`grep` 读到 `.env` / 凭据文件，原值照样上线上请求。
* 模型的输出不可信：它可以把密钥换个说法、放进工具参数、放进 web_search
  query。因此**不能**在提示词里要求模型「自己脱敏」，也不能给模型一个开关。
* 结构解法：在**构请求的单一收口点**（`build_model_request`）与 web_search 的
  请求体组装处，对**已序列化的 JSON 请求体**再过一遍脱敏规则（与日志侧同一份
  `tools/redact.uya`），失败就**不发**（fail closed）。
* 规则仍然只有一份：`tools/redact.uya`。日志侧 `session/sessred.uya` 与出站侧
  共用同一个「JSON 文档 -> 脱敏副本」函数，不出现第二套判据。

## 2. 覆盖面

| 出站路径 | 入口 | 落点 |
|---|---|---|
| 主回合（chat / responses / anthropic） | `agent_turn_loop_inner` → `build_model_request` | `build_model_request` 末尾统一过 `agent_egress_redact_buf` |
| 自动起标题侧路请求 | `ag_title_prompt` → `build_model_request` | 同上，自动覆盖 |
| 上下文压缩摘要请求 | `ag_worktree` 压缩路径 → `build_model_request` | 同上，自动覆盖 |
| `--dry-run` 预览 | `agent_dry_run` → `build_model_request` | 同上（预览也只印脱敏后的字节） |
| web_search | `net/webx.uya` 的 `web_tool_search` | `web_build_body` 之后过 `redact_json_buf` |
| 请求头（API key / 鉴权） | `build_headers` | **不**脱敏（那是发给端点的凭据本身） |

## 3. 规则（唯一一份，`tools/redact.uya`）

在原有「行首 `[export |declare -x ]NAME=VALUE` 且 NAME 敏感 -> 值换 `***`」之外，
补一类**字面量 token**（不依赖赋值形态，盖住用户直接粘进来的裸 token）：

* `sk-` 后接至少 8 个 token 字符（`A-Za-z0-9_-`）
* `ghp_` / `gho_` / `ghu_` / `ghs_` / `ghr_` / `github_pat_` 后接至少 8 个 token 字符
* `AKIA` 后接 16 位 `[A-Z0-9]`
* `Bearer `（大小写不敏感）后接至少 8 个 token 字符
* `-----BEGIN ... PRIVATE KEY-----` 到 `-----END ... PRIVATE KEY-----` 的整块

替换成固定 `***`（不泄露原值长度）；规则幂等（`***` 不匹配任何前缀）；
大小写与误伤取舍写进自测表（`MONKEY=banana` / `AUTHOR=nobody` / `PATH=/...` 不动）。

限制照实写：不做通用高熵检测；行首规则之外的 `NAME=VALUE` 仍不认（除非值本身
命中字面量 token）；「换个说法」的普通文本无法自动识别 —— 这是规则型脱敏的边界。

## 4. 不变量

1. **结构闸门**：脱敏发生在请求体构造完成后、交给传输层之前；没有 CLI / env /
   模型工具能关闭它。
2. **fail closed**：脱敏缓冲分配失败或规则处理失败 ⇒ `build_model_request` 返回
   false（新失败码 `REQ_BUILD_FAIL_REDACT`），请求体清空、这一发不发；web_search
   回错误文本、不发请求。绝不退化成「发原文」。
3. **字节等价**：日志侧等价式不变（`sess_log_redact` 与先脱敏再转义逐字节相同）；
   出站侧只在 JSON 字符串内部改字节，改完仍是合法 JSON（`***` 无需转义）。
4. **不动历史**：脱敏只改「这一发要发出去的那份缓冲」；内存里的 `History` 与
   界面照旧（与出口D 同一口径），下一发重新过闸。
5. **容量**：掩码可能比原值长（`A_KEY=x` -> `A_KEY=***`，最多每处 +2 字节）；
   出站缓冲按需扩容，扩容失败按 fail closed 处理，不许半截请求出门。
6. **失败可诊断**：`REQ_BUILD_FAIL_REDACT` 在 step 循环与 `--dry-run` 都有独立
   文案；`turn_retry` 映射成负哨兵 `TR_FAIL_BUILD_REDACT`（同一处连续失败会落闸，
   不再无限自动继续）。

## 5. 非目标（v1）

* 不提供「关闭出站脱敏」的开关（否则模型/配置就能把它变成「发原文」）。
* 不做通用 NER / 高熵密钥检测，不引入外部脱敏库。
* 不改传输层（`net/httpc`、`net/llm`）：闸门在 agent 构请求层，各协议共用。
* 不改历史存储与滚动转录显示（那两处是本地，不是出站）。
* 不改四路既有出口（A–D）的语义，只把 JSON 逻辑抽成共用的
  `redact_json_text` / `redact_json_buf`，`sess_log_redact` 保持原签名转发。

## 6. 验证

* 单轮：`UYA_SELFTEST_REDACT_ONLY=1`、`UYA_SELFTEST_REDACTLOG_ONLY=1`、
  `UYA_SELFTEST_REDEGR_ONLY=1`（新轮次 `redact-egress`）。
* 新轮 `st_redact_egress.uya` 覆盖：chat / responses / anthropic 三协议请求体里
  的赋值脱敏、裸 token 脱敏、私钥块、无关行逐字节保留、干净请求逐字节不变、幂等、
  历史不被改动、OOM fail closed、`REQ_BUILD_FAIL_REDACT` 常量存在、大量短赋值
  时按 `request_bytes_needed` 开的缓冲不溢出（**不**在单轮里伪造走
  `build_model_request` 的失败码路径 —— fail closed 只钉 `agent_egress_redact_buf`
  与常量）。
* web_search 出站脱敏由全量的 `skills-web-search` 轮（`st_read_window` / 假网关腿）
  与 `REDACT` 轮的规则用例共同覆盖，新轮不重复测它。
* 全量回归：`make build && make selftest-fast` + 受影响单轮
  （REDACT / REDACTLOG / REDACTJOBS / REDACTBGN / REDELEG / ANTHROPIC / TITLE /
  RESPONSES / SESS / IMGWIRE / READBIN）。
