# 出站脱敏（出口E）todo

设计：[docs/egress-redaction-design.md](egress-redaction-design.md)

## 任务

- [x] W1 规则与共享 JSON 脱敏：`src/tools/redact.uya` 增加字面量 token 规则 +
  `redact_json_text` / `redact_json_buf`；`src/session/sessred.uya` 的
  `sess_log_redact` 改为转发（API 不变）；`src/selftest/st_redact.uya` 补用例。
- [x] W2 出站闸门 + 接线：新增 `src/agent/ag_egress.uya`；`build_model_request`
  末尾统一脱敏；新失败码 `REQ_BUILD_FAIL_REDACT` 与
  `TR_FAIL_BUILD_REDACT` 的诊断文案；`Makefile` SRC 加 ag_egress 与
  st_redact_egress；`selftest.uya` 挂新轮（含 `UYA_SELFTEST_REDEGR_ONLY`）；
  新增 `src/selftest/st_redact_egress.uya`。
- [x] W3 web_search 出站脱敏：`src/net/webx.uya` 发请求体前过
  `redact_json_buf`，失败回错误文本不发请求。
- [x] 验收：在生产者树跑 `make lint-size && make build` + 指定 selftest 轮次
  （REDACT / REDACTLOG / REDACTJOBS / REDACTBGN / RDELEG / REDEGR / ANTHROPIC /
  TITLE、doc-cover、doc-audit）；已合入 main（4cffd9e）。
- [x] 文档同步：本设计稿 / 本 todo 与实现对齐；DESIGN.md 的自测轮表曾补
  `redact-egress` 行，但收尾合并时因共享 checkout 的 DESIGN.md 有其他未提交改动
  被让出（避免覆盖他人工作），该行待后续在 DESIGN.md 补回。
