# P185：`--provider-config` 文件里的出站代理（`proxy:`）

状态：设计定稿，实施中。目标读者：实现工人。

## 1. 要解决的问题

`--provider-config FILE` 已经是「端点 / 凭据 / 线协议 / 模型目录」的完整来源（P150），
但**出站代理不在它里面**：机器上没有设 `UYA_AGENT_PROXY`、又不想把代理写进命令行时，
一份自包含的供应商配置文件仍然跑不通（只有代理能出网的环境里，症状是一片超时）。

本轮给它加**一个根级键** `proxy:`。

## 2. 文件形状（只加一个键，不碰已有键）

```yaml
proxy: http://127.0.0.1:2334   # 可省；写法与 --proxy 完全一致
providers:
  opencode:
    baseURL: https://opencode.ai/zen/go/v1/
    apiKeyEnv: OPENCODE_API_KEY
    models:
      - id: deepseek-v4.1-flash
```

* 位置：**文件根**（与 `providers:` / `llm-pi-ai:` / `default:` /
  `agent-default-model` 同级）。`llm-pi-ai: { providers: … }` 那种形状也认同一个
  根键。
* 语法：与 `--proxy` 同一套取值（`host:port` / `http://host:port` /
  `http://user:pass@host:port`，端口省了按 8080，只支持 `http://` 明文代理）。
  解析与校验**复用** `agent_setup_proxy` → `net/proxyx`，不另写一份。
* **空串 = 显式直连**：`proxy: ""` 表示「这一份文件说直连」，它会压过继承来的
  `UYA_AGENT_PROXY`。裸 `proxy:` 不算空串（解析成 `YK_NULL`），按形状错报错 ——
  静默当成直连等于把用户的半截笔误当成决定。
* 没写这个键 = 这份文件对代理**没有意见**（沿用环境变量那一档）。
* 值不是标量（写成 map / list）：**启动期按用法错退出**（`1`），并说清这个键
  只收字符串。
* 值非法（`socks5://…`、端口不是数、`host:port` 后面还有路径…）：走既有出口
  `agent_proxy_bad_value_report` 报错退出，`来源` 那一行点名
  `--provider-config 的 proxy:`。
* **本轮不做 per-provider `proxy:`**：代理是传输层的**进程级**状态，而「本机目标
  一律直连」已经把最常见的 per-provider 需求（本地网关 + 远端供应商共用一份文件）
  覆盖掉了；真要按提供方分，得在 `/model` 切提供方时重新解析代理，那是另一轮。

## 3. 优先级（本轮唯一一口径）

```
--no-proxy  >  --proxy  >  文件里的 proxy:  >  UYA_AGENT_PROXY  >  没配
```

为什么文件压过环境变量：`--provider-config` 是**人在命令行上显式点的那份文件**，
而环境变量是继承来的（可能是上一个 shell 留的）。写进文件的人必须看到自己写的那条
生效；想用环境变量的人不写这个键即可，命令行 `--proxy` / `--no-proxy` 仍然压得住它。
`--print-config` 的 `(source: provider-config)` 把这件事说在明处，不会静默。

## 4. 实现落点（改动清单）

1. `src/session/provcfg.uya`
   * 新增访问器
     `export fn provcfg_proxy(out: &Buf) i32`：
     `1` = 写了（`out` 是原文，**可能为空**）；`0` = 没写；
     `-1` = 写了但不是标量（已打 error，调用方按用法错退出）。
     判据：`yt_get(root, "proxy")` 命中后的 `yt_kind` 必须是 `YK_SCALAR`
     （裸 `proxy:` 若是 `YK_NULL`，按「形状不合法」报错，文案要说明
     「要写值，或写 `proxy: ""` 表示直连」）。
   * 文件头「文件形状」注释块补一行 `proxy:`。
2. `src/agent/ag_config.uya`
   * 新增 `export fn agent_pf_proxy_apply(cfg: &Config) i32`：`provcfg_ready()` 时
     取 `provcfg_proxy`，命中就把值写进 `cfg.proxy` 并置 `cfg.proxy_src = 4`
     （`4` = provider-config，与既有 `2 = env` / `3 = cli` 并列）；返回负 =
     形状不合法（调用方退出）。
   * `agent_setup_proxy`：`proxy_src == 3 && len == 0` 那条「清传输层」的分支
     扩成 `== 3 || == 4`（注释同步）。
   * `agent_proxy_bad_value_text` 的「来源」三档补 `4 → --provider-config 的 proxy:`。
   * `agent_print_proxy_line`：空值 + `src == 4` 印
     `(disabled by provider-config proxy:)`；来源标签补 `provider-config`。
   * `agent_proxy_fail_report` 的文案**不动**（e2e 有逐字断言）。
3. `src/agent/agent.uya`
   * 第 2.6 步（`--provider-config` 那段）之后、第 3 步之前，加一次
     `if provcfg_ready() { if agent_pf_proxy_apply(&cfg) < 0 {` +
     ` return AGENT_USAGE; } }`（照此缩进合并成两行）。
     位置理由：CLI 的 `--proxy` / `--no-proxy` 在第 4 步解析且**无条件**覆盖
     `cfg.proxy` / `proxy_src`，所以这里先落文件档，CLI 与 env 的相对次序由
     「位置就是优先级」自然得到，不新写判据。
4. `src/agent/ag_proxy_cmd.uya`
   * 裸 `/proxy` 与 `/proxy on` 在**没有值**时的两档文案补第三档（`src == 4`）：
     说清「文件里写的是空串（直连）—— 要开就 `--proxy <host:port>` 重跑」。
   * 其它文案逐字不动（`st_proxy` 有断言）。
5. `src/web/websrv.uya`
   * `web_child_env_cfg2` 注入代理那一段：`src == 3 且值为空`（`--no-proxy`）的
     分支扩成 `3 || 4`，即文件写直连时也注入**空值**挡住继承来的
     `UYA_AGENT_PROXY`，父子不许分叉。注释补第 5 档。
6. `src/agent/ag_worktree.uya`
   * `-h` 的 `--provider-config` 段补两行：根上的 `proxy:` 是什么、空值表示直连。
7. 文档：`README.md`（`--provider-config` 那一行 / §1.6 的文件形状代码块 /
   `--proxy`、`UYA_AGENT_PROXY` 两行 / `provider_config` 说明）与 `DESIGN.md`
   §19.16 末尾一小节。

## 5. 验收（可执行）

单测 / 自测：

* `src/selftest/st_proxy.uya`：`proxy_src = 4` 有值 ⇒ 生效、空值 ⇒ 不 active；
  `/proxy` 回执第三档文案。
* `src/selftest/st_web_childcfg.uya`：`src == 4` 且值为空 ⇒ 注入的
  `UYA_AGENT_PROXY` 是**空值**。
* `scripts/e2e_provider_config.sh` 新增用例（编号 ⑬ 起）：
  * 文件 `proxy:` 有值 ⇒ `--print-config` 印值 + `(source: provider-config)`；
  * 文件 `proxy: ""` ⇒ 值空 + 来源 provider-config，且**压过**
    `UYA_AGENT_PROXY=…`（后者不再出现在输出里）；
  * 文件没写 `proxy:` + 环境变量有值 ⇒ `(source: env)`（不被文件影响）；
  * `--proxy` 压过文件 ⇒ `(source: cli)`；
  * `--no-proxy` 压过文件 ⇒ `(disabled by --no-proxy)` + `(source: cli)`；
  * 文件 `proxy: socks5://x:1` ⇒ 非 0 退出，文案点 `来源：--provider-config`；
  * 文件 `proxy:` 写成 map ⇒ 非 0 退出并指出只收字符串。
* `Makefile` 的 `e2e-proxy` 加一条**真链路**：另一台假代理 + 一份 pf 文件
  （`baseURL` 指假网关、`proxy:` 指这台假代理），**不设** `UYA_AGENT_PROXY`，
  断言假网关收到请求、且那台假代理日志里是**绝对形式**的请求行。只断言
  「答复上屏」是假绿（直连也能绿）。

命令（在仓库根）：

```bash
make build
make lint-size          # 新增行：文件 ≤2000 / 函数 ≤100 / 行宽 ≤80
make doc-cover doc-audit codegen-audit
make proxy-selftest
make e2e-provider-config
make e2e-proxy
```

## 6. 边界与不做的事

* 不读 `settings.yaml` 的 `proxy:`（本轮只认 `--provider-config`）。
* 不做 `no_proxy` 列表（回环绕过仍是唯一例外，见 DESIGN §19.16）。
* 不做 `https://` / `socks5://` 代理（既有范围）。
* 不改 `--proxy` / `--no-proxy` / `UYA_AGENT_PROXY` 的语义与文案。