# opencode 兼容名工具标题 —— 执行清单与结论

口径见 [oc-tool-title-design.md](oc-tool-title-design.md)（含「落地结果」一节）。
状态：全部落地，验收两条命令 rc=0。

## 清单

- [x] `src/term/view_oc.uya`（新）：`view_oc_canonical` / `view_oc_title` /
      `view_oc_arg_path` / `view_oc_arg_tag` / `view_oc_arg_query`（+ 私有的
      `view_oc_index` / `view_oc_copy` / `view_oc_arg_queries` /
      `view_oc_name_title`）。三张等长表（线上名 / uya 名 / 标题）走同一个下标。
- [x] 「工具 → 标题」段自 `src/term/view.uya` 整段搬进新文件（`view_title` 保留原名，
      函数体只有本稿点名的两处接线改动）。
- [x] `view.uya` 只接线：`view_render_block` / `view_begin_tool` 各算一次 canonical
      （局部 `Buf` + `defer buf_free`，不用全局），行为判定
      （`view_tool_ok` / `view_tool_mutates` / `view_tool_prompts` /
      `view_tool_replies` / `view_suffix` / todo 那条 `view_name_is`）与
      `view_summary` 吃 canonical，标题吃线上原名（`view_build_head` 新增 `cname` 参数）。
- [x] `view_title` 兜底改成「原始名首字母大写、其余原样」；空名/无效名仍是 `Tool`。
- [x] `view_summary` 的键别名回退：`file_path`→`path`、skill 的 `name`→`id`、
      web_search 的 `queries`→`query`/`url`。
- [x] `Makefile`：`SRC` 里 `src/term/view_oc.uya` 排在 `src/term/view.uya` **之前**。
- [x] `src/selftest/st_view_watch.uya`：`view_round` 末尾加 M1–M12 段；A–H 与 L 段
      的既有断言一个字节未改。
- [x] `make lint-size` / `make selftest-fast` 全绿（另跑了一次全量
      `./build/uya-agent --selftest`，因为 `tool-view` 轮不在 FAST_ROUNDS 里）。

## 结论（兼容模式下现在印成什么样）

```
✓ Shell · npm test · exit 0          （官方 shell，无 description → 摘要取 command）
✗ Shell · npm test · exit 1          （后缀按退出码，不是 `· N lines`）
✓ Read · src/a.uya · lines 100-149   （官方 path + offset/limit）
✓ WebFetch · https://example.com/a · 1 lines
✓ WebSearch · uya lang · 1 lines     （官方 query 是单值字符串）
✓ Ask · 走哪条 · 1 lines             （官方 question → canonical ask_user_question）
✗ Execute · 1 lines                  （结果以 error: 开头 → ✗）
```

原生模式（`cfg.opencode_free=false`）逐字节不变：A–H 与 L 段仍钉着老口径，全绿。

## 三条实测要点

1. canonical 的返回值是「命中官方 12 项」，不是「out 写成功」—— 首跑自测就抓到把它
   误返回 `view_oc_copy(...)` 的写法（未命中时会返回 true）。
2. `view.uya` 已顶到 2000 行硬顶，任何新增都得靠搬移腾地方；本次腾出 34 行。
3. `tool-view` 轮不在 `FAST_ROUNDS` 里，`make selftest-fast` 不跑它 —— 验证 M 段要跑
   全量 `--selftest`（本仓现状如此，不是本轮引入的）。
