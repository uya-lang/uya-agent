# 根治：DSH 默认模型的 maxTokens 泄漏到 env 覆盖后的模型

## 症状

- 用户环境：`UYA_AGENT_MODEL=deepseek-v4.1-flash`、
  `UYA_AGENT_PROVIDER=freeshare.local.8787`、
  `UYA_AGENT_CONTEXT_WINDOW=1M`、`UYA_AGENT_REASONING_EFFORT=max`。
- 转录反复出现：
  `warning: 模型输出到达 token 上限（max_tokens）被截断，本回合到此为止（不是错误）`
- 会话日志（如 session-1584dd6d、session-326154ad）：每步
  `outputTokens=32768, reasoningTokens=32768, content=""`，随即
  `turn/end reason=max-tokens`。
- 真机 `--print-config`：
  `max_tokens = 32768  (source: dsh-settings; sent as max_tokens)`，
  而当前模型窗口是 1M；airouter 账本里 `out_tokens=32768` 成批出现。

## 根因

1. `src/agent/ag_interactive_tasks.uya::agent_apply_dsh` 无条件把
   `$DSH_HOME/settings.yaml` 中 `agent-default-model` 那条模型的能力
   （`dsh.max_tokens` / `dsh.context_window`）灌进 `cfg`：
   ```uya
   // 注：env 覆盖模型时 dsh.max_tokens 仍按 agent-default-model 灌入。
   if dsh.max_tokens > 0 && cfg.max_tokens == 0 {
       cfg.max_tokens = dsh.max_tokens;
       cfg.src_max_tokens = 1;
   }
   ```
   本机 DSH 的默认模型是 `qwen4-35b / Qwen4-35B-A3B`（`maxTokens: 32768`），
   而实际跑的模型是 env 覆盖后的 `deepseek-v4.1-flash`（窗口 1M、目录里
   没有 `maxTokens`）。于是所有请求都被钉在 **32768** 输出上限；在
   `reasoning_effort=max` 下思考即可吃光 32768，正文为空 → `max-tokens`。
2. `src/agent/ag_workspace_model.uya::agent_model_adopt_caps` 只在
   `cfg.max_tokens == 0` 时从模型目录补 `maxTokens`。一旦被 DSH 默认模型
   灌入 32768，后续 `/model`、`--model`、`--provider-config`、`--resume`
   切到别的模型都不会重算/清空这个陈旧上限。
3. `dsh.context_window` 同类泄漏：env 只覆盖模型（没覆盖窗口）时，qwen4 的
   `131072` 会留在 `cfg.context_window`（`agent_ctxwin_settle` 的「沿用」）
   —— 同样属于「不同模型的能力串用」。

## 修法

1. `agent_apply_dsh`：仅当生效的 `(provider, model)` 仍然是 DSH
   `agent-default-model` 那一条时才灌入 `dsh.context_window` 与
   `dsh.max_tokens`；env/CLI/pf 把模型或提供方换掉后一个字节都不灌。
2. 新增 `agent_maxtokens_settle(cfg)`（与 `agent_ctxwin_settle` 同形）：
   - 显式钉住（`src_max_tokens == 2` env / `3` cli）一律不动；
   - 否则按当前 `(provider, model)` 查模型目录：条目声明了 `maxTokens`
     就采用（src=1），没有就清成 `0`（未知 → 自动窗口/默认 256000）。
   - 在 main 收尾、`agent_model_apply`（命中与目录外两支）、
     `agent_session_model_pick` 调用，替换 `agent_model_adopt_caps` 里
     「仅在 0 时补」的旧逻辑。
3. 自测：新增 `maxtokens` 轮（env 覆盖模型不继承 DSH 默认模型能力、
   settle 采用目录 maxTokens / 清空陈旧上限 / 显式 env·cli 钉住、
   `/model` 切换时上限跟随或清空）；总表与 `MODEL_ONLY` 都挂上。

## 判据

- `make build` 通过。
- `make lint-size` 退出 0。
- `UYA_SELFTEST_MODEL_ONLY=1 ./build/uya-agent --selftest` 通过。
- `UYA_SELFTEST_SESS_ONLY=1 ./build/uya-agent --selftest` 通过。
- 真机 `--print-config`（env 模型 + env 窗口）：`max_tokens` 为
  `auto-window`（≈ 窗口 − 输入估算），不再出现 `32768 (source: dsh-settings)`。
