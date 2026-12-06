# `/proxy on|off` 设计（运行时出站代理开关）

目标：让**人**在交互会话里当场开关出站代理（P92 的 `--proxy` / `UYA_AGENT_PROXY`
只在启动时定稿），不再为了换一条出口重启 agent。形状对齐已有的
`/mouse [on|off]`、`/fullscreen [on|off]`、`/memory off`：一条命令、一句回执、
状态只看一眼。

## 1. 语义

| 输入 | 行为 | 回执（`[proxy] …`） |
|---|---|---|
| `/proxy` | 只读：报告开/关 + 生效取值 + 能不能开回来 | on → 取值；off → 「配置里有 X，`/proxy on` 开回来」/「启动时没配代理」 |
| `/proxy on` | `cfg.proxy_off = false` + 重新钉进传输层 | 成功 → 取值；已是开 → 「已经是开的」；没值 → 点名 `--proxy` / `UYA_AGENT_PROXY`；值非法 → 原因 |
| `/proxy off` | `cfg.proxy_off = true` + `hpx_set(null)` | 「本会话直连（`/proxy on` 开回来）」；已是关 → 「已经是关的」 |
| 其它参数 | 不改状态 | 一行用法 |

参数只认 `on` / `off`（大小写敏感，与 `/mouse` / `/fullscreen` 同口径）；
空参数 = 看状态。**不做** `/proxy <url>`：本轮不加「运行中换地址」的第二条取值
口径（见 §5）。

## 2. 状态放在哪：`Config.proxy_off`

* **不**在 `off` 时清 `cfg.proxy`。理由有两条，都不是洁癖：
  ① 要能 `/proxy on` 开回来（值被清掉就没得开）；
  ② `web_child_env_cfg2` 给 `--web` / `--dsh-web` 子进程注入 `UYA_AGENT_PROXY`
  是看 `cfg.proxy` 的 —— 值留着、由 `proxy_off` 决定「注值还是注空」，
  一处状态说一件事（与 `--no-proxy` = `src==3 && 空` 那条既有口径并排）。
* 生命周期 = **进程**：不写会话日志、`--resume` 不回填、`/new` 不重置。
  代理是传输设置，不是会话内容；写进会话日志会让「恢复一条旧会话」有副作用
  （回放时突然打开代理），这类副作用比省一个开关更贵。
* 启动路径不变：`agent_setup_proxy` 只看 `cfg`，所以 `off` 的判据只有一条 ——
  在它最前面加 `proxy_off` 分支（一处定义，启动与运行中同一条路）。

## 3. 生效范围

* 本进程**之后**的每一条出站请求（`net/httpc` / `net/ahttp` 在连接时才读 `hpx_*`）。
* 之后 fork 出来的 `--web` / `--dsh-web` 子进程：`proxy_off` 时注入**空值**
  挡住继承（与 `--no-proxy` 同一手法）。
* **不**影响：已经在跑的子进程（环境在 spawn 时定下）；入站监听；本机目标
  照旧直连（`hpx_bypass` 不动）。

## 4. 回合运行中可当场派发

放进 `agent_tui_cmd_safe`（命令名形态 + 整行形态，两处都要 —— steer 那条按整行
判，漏了就会把 `/proxy on` 当一句话发给模型，踩坑 96 那个形状）。

安全性的判据不是「有没有副作用」而是「碰不碰 History / 返不返回『停』」：
本命令只翻一个 bool + `hpx_set`，不碰历史、不返回停。`hpx_set` 会释放旧缓冲，
而泵点（step 边界 / bash 等待）上没有任何请求正握着 `hpx_host_ptr()` ——
拨号与隧道都整段收在一个函数里，中途不派发命令。

## 5. 明确不做

* `/proxy <url>` 运行中换地址（会多一条取值来源，`--print-config` 的「来源」
  列与子进程注入的语义都要跟着长）。
* 持久化（写 settings / 会话日志）。要持久就写在启动参数里，那是唯一权威。
* HTTPS / SOCKS5 代理、`HTTP_PROXY` / `NO_PROXY` —— 仍按 P92 的边界。

## 6. 验收

| 判据 | 命令 |
|---|---|
| 编译 + 三条硬指标（新文件 / 新行） | `make build` · `make lint-size` |
| 状态机：on/off/幂等/没值/非法值/参数不认识；取值保留可开回；`hpx_active()` 真的翻 | `make proxy-selftest` |
| 子进程注入：`proxy_off` 时注空值 | `make web-selftest` |
| 命令表 / 面板 / 回合内派发不回归 | `make tui-selftest` |
| 文件头四字段 + 函数前置注释 | `make doc-cover` |

防假绿：`/proxy off` 之后断言 `hpx_active() == false` **且**代理主机长度为 0；
`/proxy on` 之后断言 `hpx_active() == true` 且主机/端口与取值一致 —— 只看回执
文案等于让判据与实现共享同一个错误。

## 7. 风险

* `Config` 加字段会动到所有 `cfg_default()` 调用点 —— 只加一行初始化，
  其它调用点按值传递/清零，无需改（selftest 里大量 `cfg_default()` 是回归网）。
* 命令表加一行会让「面板高度 / 滚动」类自测的期望行数敏感 —— 由
  `make tui-selftest` 兜。
* 新源文件必须进 `Makefile` 的 `SRC`，且文件头四字段齐全（`doc-cover` 判红）。