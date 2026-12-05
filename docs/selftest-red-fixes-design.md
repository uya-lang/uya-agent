# 修绿灯：workflow / api-negotiate / web-childcfg 与 doc-cover

**目标**：把仓库里**既有**的红灯修掉 —— `make doc-cover` 通过、`--selftest` 里
`workflow` / `api-negotiate` / `web-childcfg` 三轮不再 FAIL，全量 `--selftest`
跑到 `SELFTEST PASS`。这不是新功能：改动只允许落在**根因**上，不许顺手重构。

## 根因（已实测复现，不是猜）

### 1. `selftest[workflow]`（三条断言一起红）

`src/agent/workflow.uya` 的 `wf_write_hooks` 在写 `hooks.uya` **之前**多追加了一个
NUL 字节：

```uya
if !buf_append_byte(&src, 0) { return false; }   // ← 多余
return write_text_file_compat(path, src.ptr[0: src.len]);
```

`write_text_file_compat` 收的是「指针 + 长度」的切片，不是 C 串，所以那个 NUL
原样落进文件。`uya run` 的词法分析器现在直接报

```
错误: 无法识别的字符 ' '（ASCII 0），位于第 363 行第 1 列
错误: 语法分析失败: /tmp/uya-wf-…/hooks.uya
```

于是脚本编译失败 → 退出码非 0 → 父进程既收不到 `wf_done` 结果，也没有 phase。
**证据**：把 `/tmp/uya-wf-*/hooks.uya` 尾字节的 NUL 去掉后 `uya run` 直接 rc=0
（并照常打印脚本自己写的那行）。

### 2. `selftest[api-negotiate]`（DSH 的 `api:` 没落到 cfg）

宿主机（agent 运行时）的进程环境里带着 `UYA_AGENT_API=openai-completions`；
`agent_apply_dsh` 的 `api:` 分支前置是 `!env_present("UYA_AGENT_API")`。

那条前置是**产品正确语义**（环境变量显式声明就是权威，设置文件不许覆盖它），
错的是自测**不密闭**：它断言的是「未声明时设置才生效」，却依赖跑测试那台机器的
环境变量。→ 修自测：断言前保存 + `unsetenv("UYA_AGENT_API")`，断言后恢复。

### 3. `selftest[web-childcfg]`（设置里来的提供方被注入）

子进程的环境从 `saved_envp`（**进程启动时**的快照，`unsetenv` 改不动）继承，
宿主机带着 `UYA_AGENT_PROVIDER=freeshare`；`web_t_env_present` 查的是**最终环境
数组**，于是「继承来的」被读成「父进程注入的」。

③ 的语义是「父进程**没有注入**」，不是「环境里没有这个名字」——产品侧
`web_child_env_cfg` 的前置（`src_provider == 2 || 3`）本来是对的。→ 修自测：改成
**值断言**（`web_t_env_is("UYA_AGENT_PROVIDER", "from-dsh")` 必须为假），对继承的
同名项免疫；注入了就一定等于 `from-dsh`。

### 4. `make doc-cover`（两处函数缺紧邻注释）

* `src/agent/workflow.uya` 的 `wf_tool_workflow`
* `src/selftest/tuis_hint_caret.uya` 的 `tuihc_case_narrow`

## 拆解

| # | 任务 | 文件 |
|---|------|------|
| A | 去掉 `wf_write_hooks` 尾部多余的 NUL 追加 | `src/agent/workflow.uya` |
| A | 补两处函数前置注释（doc-cover） | `src/agent/workflow.uya`、`src/selftest/tuis_hint_caret.uya` |
| A | 加 `UYA_SELFTEST_WF_ONLY` / `UYA_SELFTEST_API_ONLY` 单轮分流 | `src/selftest/selftest.uya` |
| B | api-negotiate：DSH 断言前后 unset/恢复 `UYA_AGENT_API` | `src/selftest/st_responses.uya` |
| B | web-childcfg：③ 改值断言 | `src/selftest/st_web_childcfg.uya` |

A、B 两组文件不重叠，但**共用同一棵构建树**（`build/` 与 `build/selftest_*` 夹具），
并发 `make build` 会互相踩，所以**串行**派工。

## 验收

1. `make build`、`make lint-size`、`make doc-cover`（**必须真的绿**，不再是
   「2 个函数缺前置注释」）、`make doc-audit`；
2. 单轮：`UYA_SELFTEST_WF_ONLY=1` / `UYA_SELFTEST_API_ONLY=1` /
   `UYA_SELFTEST_WEBCHILD_ONLY=1` 三个 `./build/uya-agent --selftest`；
3. 全量 `./build/uya-agent --selftest` 到 `SELFTEST PASS`（rc=0）；
4. `./build/uya-agent --tui-demo 200x30` 脚注与改动前逐字节相同。

## 风险

* 新增的 ONLY 分流只加 `if`，不改全量路径；分流里也必须走
  `wt_set_on(false)` / `rtx_set_max(0)` / `turn_retry_set_max(0)` 那套初值（它们在
  `selftest_main` 开头，分流在其后，天然满足）。
* `unsetenv` 后必须**恢复**（`setenv(name, saved, 1)`），否则后面的轮次少一个环境
  变量会被带歪；值可能很长，保存用 `Buf` 拷贝。
* 值断言不能弱化成「名字不在」：反过来要做反例 —— 显式给 `src_provider = 3` 时
  断言 `web_t_env_is(..., "from-dsh")` 为**真**，证明这条判据抓得住真注入。
* 已知的既有欠账（本轮**不修**，只在报告里记一行）：`wf_write_hooks` 生成的
  `wf_pick_str` 里 `(const uint8_t *)kv.key.ptr[k]` 是 C 侧警告级的强制转换优先级
  问题；以及宿主的 `UYA_AGENT_*` 会让任何依赖「未声明」的轮次假红 —— 本轮只修
  已经红的两处，不把整套自测改成环境隔离。
