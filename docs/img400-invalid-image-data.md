# invalid_image_data（HTTP 400）修因设计 —— session-9197f3be

## 现场与证据

* 会话：`~/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter--/session-9197f3be-…`
* 模型/端点：`deepseek-v4.1-flash`，`api=openai-completions`，端点
  `https://160.202.238.28:7866/v1`（freeshare 网关，key 只在进程 env 里）。
* 报错：`HTTP 400 {"error":{"message":"图片解码或压缩失败，请提供有效的 JPEG、PNG 或 WebP 图片","type":"invalid_image_data",...}}`
* 附件只有一张：`~/.uya-agent/attachments/5b710aa4….png`。已用 python 逐 chunk 校验：
  **PNG 结构完好**（1319×1424、8-bit RGB、460041 B，全部 CRC 通过，IEND 在文件尾），
  且在两道预算内（8 MiB / 4096000 px 均未超）。
* 会话内 turn/retry 行为：同一请求按 `protocol-error rc=3` 重试，每轮 3 次后
  `no-self-heal`；连续 3 个回合全是这个错 —— **确定性 400 被当瞬时错在烧**。
* 客户端链路（imgx_load 全量读 → imgx_b64 → data URI → jw_str）人工审过：
  base64 core 无明显错；jw 溢出有 `jw_overflow` 显式判据（不是静默截断）；
  imgx_store/imgx_load 读写循环完整。

## 待裁决的两个问题

* **Q1 网关侧**：同端点是否就拒这张 PNG（或拒所有 data-URI 内联图 / 拒大图）？
  → 活体 curl 矩阵裁决（文档 `docs/img400-gateway-probe.md`）。
* **Q2 客户端侧**：发出的请求体里 base64 是否逐字节无损（发出去的图 == 落盘的图）？
  → 在 `st_tty_sse` 那一轮加一条「构真实请求体 → mock 服务器收 body → 解 base64
  比对 sha256 + MIME 与嗅探一致」的自测腿。

## 修法（不依赖 Q1/Q2 结论也成立的部分先做）

1. **确定性判据**：`src/net/retryx.uya` 新增 `rtx_invalid_image(body)` —— 只认结构化
   措辞（`invalid_image_data` 这个 error.type、中文原句「图片解码或压缩失败」、
   `invalid image data` / `failed to decode image` / `unsupported image` 的英文族），
   不许泛化散文匹配（对齐 `rtx_context_overflow` 的纪律）。
2. **不再硬撞**：`ag_turn_retry` 的窄闸门里，签名命中 `rtx_invalid_image` 时：
   (a) 不再原样重发（本回合直接收口）；(b) 给用户一条**可执行**话术（点名附件路径 +
   大小 + 三条出路：`/image clear` / 缩图重挂 / `--no-input-image`）；
   (c) 自愈一次：把本回合请求里的图全部摘掉、纯文本重发一次（对齐 context-overflow
   「就地改请求再发」的既有先例）；再失败才落闸。日志 `outcome` 只追加新枚举名，
   不改旧名（P175 纪律）。
3. **Q1/Q2 的结论决定第四步**（尚未派）：
   * Q2 红 ⇒ 修客户端编码/缓冲 bug（阻塞一切话术方案）。
   * Q1 显示「PNG 拒、JPEG 收」⇒ 纯 Uya 没有 inflate（dshget.uya 明文拒绝写
     inflate，几百行纯负债），不能把 PNG 转 JPEG ⇒ 出口只能落在**挂图时**的提示
     （大 PNG 建议先转 JPEG）与上面的自愈摘图。
   * Q1 显示「全拒」⇒ 该端点属于 `--no-input-image` 的目标用户，落点仍在 2。

## Q1 已裁决（实测见 `docs/img400-gateway-probe.md`，21 项矩阵）

**网关侧坏了，不是客户端**：同一份逐字节相同的 PNG，`deepseek-v4-flash`
（同网关同 key）13/13 全收且识别正确；`deepseek-v4.1-flash` 失败窗口内
**6/6 全拒**，且 1×1 PNG、真 JPEG、PIL 转码 JPEG **一律 400** —— 没有任何
可对齐的字节/像素阈值，成败只取决于时间窗口。四种载荷形状（text 前/图前/
裸字符串/detail:auto）得到逐字相同的 400，而填远程 URL 时网关另报「仅支持
base64 内嵌」⇒ 客户端现在发的正是该网关唯一支持的形状。

由此**收敛**修法（原第 3 条的三个分支只留下最后一个）：

* **不做发前转码 / 不加像素或字节下限**（实测无效，白丢画质）；
* `rtx_invalid_image` 判据 + **不许原样重发**（窗口内连发必全拒）+ 摘图自愈
  一次 + 可执行话术，全部照原计划做；
* 话术里除 `/image clear`、缩图重挂、`--no-input-image` 三条出路外，
  **再加一条**：同网关已实测图片路 100% 可用的 `deepseek-v4-flash`
  （`/model` 切过去即可），并点明「这是该模型组当前的图片通道故障，
  不是你的图坏了」—— 用户此前收到的暗示恰恰相反（以为图有问题）。

## Worker 分工（互不碰同一文件）

* **probe**：只写 `docs/img400-gateway-probe.md`（curl 矩阵 + 结论），不动 src。
* **integrity**：只动 `src/selftest/st_tty_sse.uya`（既有 SSE 轮，已有 imgx_store
  夹具），发现损坏只报告不修。
* **retry**：动 `src/net/retryx.uya` + `src/agent/ag_turn_retry.uya` +
  `src/selftest/st_ctxfit.uya` + `src/selftest/st_turn_retry.uya`。
* 三条都受 AGENTS.md 三条硬指标约束（新行 ≤80 码点、函数 ≤100 行、文件 ≤2000 行），
  验证命令 `make lint-size` + 对应 `UYA_SELFTEST_*_ONLY=1 … --selftest` 单轮。

## 落地情况（待验收合入）

* **行为修复**（sub-3）：`src/net/retryx.uya` 新导出 `rtx_invalid_image`（只认
  `invalid_image_data` / 中文原句 / 英文确定措辞三族），`src/agent/ag_turn_retry.uya`
  的 P175 窄闸门接上它 ⇒ 命中即不再原样重发，改成**摘掉本次请求的图、纯文本重发
  一次**（实测失败窗口内文本照样 200，这条自愈真能救活回合），并给出四条出路话术；
  `st_ctxfit.uya` 补判据正负例、`st_turn_retry.uya` 补行为腿。
  `make build` / `make lint-size` / `UYA_SELFTEST_RETRY_ONLY=1` / `make selftest-fast` 绿。
* **回归测试**（sub-2 → sub-5）：新增 `src/selftest/st_imgwire.uya`（728 行，从
  2215 行的 `st_tty_sse.uya` 里**纯搬移**拆出，原文件只 +1 行调用点），钉住
  「三张真 PNG（len%3 = 0/1/2）走 `build_model_request` 上线往返逐字节无损 +
  MIME 与实字节一致 + `request_bytes_needed` 不溢出（含溢出反证）」。
  `UYA_SELFTEST_IMG_ONLY=1` / `make selftest-fast` 绿。
* **已知残留**（本次范围外，后继派单）：网关若把上游 400 包成 **HTTP 500**，
  图片错落在**传输层**（`src/agent/ag_request_stream.uya` 里 `rtx_context_overflow`
  的邻位）——那一层没有图片判据，会按 5xx 一路重发，回合级闸门根本看不到这个错。
  修法与溢出同构：并排加一条 `rtx_invalid_image` 早停。本轮把实现约束成「只动四个
  文件」，所以只记不追。
