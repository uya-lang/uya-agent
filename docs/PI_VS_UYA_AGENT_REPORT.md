# Pi 编码 agent 与 uya-agent 对比研究

> 查询/核验日期：2026-11-30。Pi 侧事实统一附 `[Pn]`（URL 见 §7.1），
> uya-agent 侧事实附 `[Un]`（路径见 §7.2）。`[码]` = 源码/Makefile/
> 脚本中确证；`[文]` = 仓库文档自述，未真机复验。主观判断单独标注
> 「判断」，不与事实混写。本次研究**未改任何代码**。

## 0. 口径与版本锚点

- Pi 的旧地址 `mariozechner/pi-mono` 现返回 404；官方现址为
  `earendil-works/pi`（`badlogic/pi-mono` 也会重定向过去）[P0]。本报告
  以现址官方文档为准，不推断旧组织下的历史版本。
- Pi 参考版本：npm `@earendil-works/pi-coding-agent` `1.7.0`
  （2026-11-27 发布）[P20]，`main` HEAD `31f506b8…`[P21]。旧包
  `@mariozechner/pi-coding-agent` 0.73.1 已标记 deprecated [P20]。
- uya-agent 参考版本：当前工作树分支；以 `src/` 代码为事实源，
  `README.md` / `DESIGN.md` 只作补充——两者存在已记录的滞后口径
  （见 §6）。
- 研究计划、分解、验收标准与风险见文末附录 A；本次验收项均已满足。

## 1. 结论先行

**两者不是同一层的替代品。** 判断：Pi 是「通用终端编码 agent + 扩展
生态」，强调多 provider、可装包扩展、会话树与低门槛分发；uya-agent
是「自带语言/编译器、自带多智能体编排、强工程闸门的可分发 agent
runtime」，把 worktree、goal/monitor、subagent/workflow、离线自测
做成内建能力。

- 想快速获得一个多模型、可扩展的终端助手：Pi 更合适 [P1][P13]。
- 想要单静态二进制、内建监工/目标/工作树隔离、可机器验收的改动
  流程：uya-agent 更合适 [U10][U11][U17][U18]。
- Pi 官方明说默认不带 sub-agents 与 plan mode，需要扩展或装包 [P1]；
  uya-agent 把这两类能力放进工具/模式内建 [U10][U12]。这是最直观
  的产品定位差异。

## 2. 对比总表

| 维度 | Pi | uya-agent | 证据 |
|---|---|---|---|
| 实现/运行时 | TypeScript/Node，Node ≥22.19；npm 全局安装或安装脚本 | Uya 语言，仓内自带编译器 v0.11.0；编译器先出 C，宿主 `cc` 静态链接 | [P1][P18][P20] / [U18] |
| Agent 循环 | 分层包：`pi-agent-core` 提供事件流；turn = 构造上下文→流式请求→执行工具→有新结果再起 turn；工具默认并发 | 三层回合循环（重试→记账→step）；step 边界处理 steer/通知/压缩；流式与非流式汇入同一 `agent_finish_step` | [P2][P3] / [U2] |
| 工具系统 | 8 个内置工具，默认 `read,bash,edit,write`；`pi.registerTool()` 动态注册；JSON Schema 校验 + 错误回灌 | 31 个内置工具；schema 是预计算常量按固定顺序拼接，调用是 if-else 分派，**无动态注册表** | [P4][P5] / [U3][U4] |
| 扩展机制 | Extensions（TS 模块）+ Skills（`SKILL.md`）+ Prompt 模板 + 主题，可打包为 npm/git 包，`pi install` | 内建 skill 发现（5 个根、两种布局）；MCP 插件；无通用扩展/装包市场 | [P5][P6][P7][P8] / [U13][U15] |
| 编排/协作 | 默认无 sub-agent/plan mode；可自行写扩展 | 内建 monitor/build/plan/chat 四模式，worktree 三道写闸门，goal CAS 状态机，subagent fork + workflow 脚本 | [P1] / [U10][U11][U12] |
| 模型接入 | 30+ provider（各厂 + OpenAI 兼容 + 本地 llama.cpp/Ollama/vLLM）；`models.json` 自定义 baseUrl；鉴权优先级明确 | 无插件式 provider 层；仅 OpenAI 兼容，chat/responses 两种线协议，404/405/501 才协商回退；凭据链 env→`.credentials.yaml`→`.env`→DSH | [P12][P13][P22] / [U5][U6] |
| 上下文/压缩 | `usage.totalTokens`，之后按字符数/4 估算；`contextWindow - 16384` 触发，保留最近 20000 token，LLM 摘要 + 原条目不删 | `prompt_tokens`（缺则字节/4）测压；`floor(window×0.8)` + 增量线（基线 + window×50%，窗口未知 150k 兜底）；安全估算 2.5 B/token；摘要不比遮蔽段短则拒绝 | [P11] / [U7] |
| 会话/分支 | JSONL 树（`id`/`parentId`），`/tree`、`/fork`、`/clone`、`/compact`，resume 恢复工作目录 | 追加式 `session.jsonl` + `index.jsonl`，按归一化 cwd 分目录；恢复时重注入 system/记忆并识别 compaction checkpoint | [P10] / [U8][U9][U20] |
| TUI | 差分渲染 + synchronized output（CSI 2026），编辑器键位、`/hotkeys`、可覆盖键位、JSON 主题/OKLCH | 逐行 SGR + 脏行 diff，滚动贴尾、鼠标选择、`/diff` 两栏、`/watch`、ask/queue/status 浮层 | [P14][P15][P16] / [U14] |
| 权限/安全 | 官方明确**无内建权限系统**、每次工具调用不询问；有 project trust（`.pi/` 配置需信任）；容器化靠扩展/沙箱方案 | 内建 monitor 模式为路径级写闸门（拒代码、放行文档）；另有 `UYA_AGENT_PERMISSION/SANDBOX` 配置入口，具体执行语义本次未核实 | [P9] / [U10][U6] |
| 测试/工程 | 公开文档未见与离线 e2e 套件对应的说明（未能核实） | `--selftest` 完全离线（mock LLM），173 个不重名轮；`make lint-size` 三条硬指标进 CI；多项静态审计 | （未核实）/ [U16][U17] |
| 部署 | npm / 安装脚本；macOS/Linux/Windows/Nix/Termux；`pi update` 自更新 | Linux 静态二进制 + `scratch` 镜像；zig 交叉编译 Windows PE（CI 为 continue-on-error）；`install.sh` 只取二进制 | [P18] / [U18][U19] |

## 3. 分项解读

### 3.1 实现与运行时

Pi 的 monorepo 按职责拆成 `pi-ai`（统一多 provider API）、
`pi-agent-core`（带工具执行与事件流的 runtime）、`pi-tui`（差分渲染）、
`pi-coding-agent`（CLI）以及 `pi-durable` 等包 [P1][P3]。uya-agent
反过来：一种语言、一棵源码树、一个静态二进制；编译器随仓携带，
`make build` 生成 C 再链接并做 `link-audit`（无 PT_INTERP/NEEDED）
[U18]。判断：Pi 的模块边界更适合被别的项目当库复用；uya-agent 的
单一产物更适合分发到离线/受限环境。

### 3.2 Agent 循环与工具调用

Pi 的 turn 语义在官方文档里写得最清楚：消息入 active branch →
带 system prompt、工具定义、模型设置发请求 → 流式返回文本/工具调用
→ 执行工具并记录结果 → 只要还有工具结果或排队消息就开启下一 turn；
事件序列可订阅，工具默认先 preflight 再并发执行 [P2][P3]。uya-agent
的循环更偏「协议韧性」：严格协议下 assistant 的 tool_calls 与 N 条
tool 结果作为原子组写历史，失败整组回滚，回合收尾还会修半组调用；
网络错、超窗、退化重发各有独立内部码 [U2]。判断：Pi 的抽象更干净，
uya-agent 的复杂度主要花在兼容不可靠端点与长会话修复上。

工具侧差异最本质：Pi 的扩展可以运行时 `registerTool()` [P5]；
uya-agent 的 31 个工具是编译期常量拼接 + if-else 分派 [U3][U4]，
要加工具必须改源码树并跑完整验收 [U16]。这也是 uya-agent 三条硬
指标存在的原因之一——改动必须可逐行审查 [U16]。

### 3.3 扩展与编排

Pi 的扩展生态是它的主要护城河：Extension 用 TS 写成，可注册工具、
命令、快捷键、消息渲染器，监听 `tool_call` 做拦截/确认；Skills 遵循
Agent Skills 规范、按需加载全文；Prompt 模板文件名即命令名；这些
都能打包成 npm/git 包用 `pi install` 分发 [P5][P6][P7][P8]。

uya-agent 没有通用扩展市场，但把「多代理协作」做进内核：
`subagent`/`subagent_fork`/`workflow` 等 7+ 个工具入口，workflow
脚本落成 `.ush` 由 `uya run` 执行并经钩子协议回父进程 [U12]；
goal 用会话级 `goal.json` + CAS（id/revision）管状态，round 只在
续跑开始后 +1 [U11]；worktree 模式在 `.git/dsh-worktrees` 建分支并
设三道写闸门 [U10]。判断：Pi 适合「装一个插件就有新能力」，
uya-agent 适合「让多个代理在同一套审计规则下分工」。

### 3.4 模型接入

Pi 的 provider 覆盖广：30+ 家、按模型路由、按子路径只注册单一
provider；`models.json` 可声明 `baseUrl`/`api`/`apiKey`，内置 provider
只改 baseUrl 就能走代理；`/model` 只列出有可用鉴权的 provider；
本地模型支持 llama.cpp router 与 Ollama/vLLM/LM Studio 等兼容端点
[P12][P13][P22]。

uya-agent 代码里只有两种线协议（`LLM_STYLE_CHAT` / `LLM_STYLE_RESPONSES`）
和统一的 `ChatOut` 解析，provider 差异折叠进 Config 的「路线」（base_url
+ key + 线协议 + 模型名），且只在 404/405/501 时协商回退 [U5][U6]。
因此不能说它「支持某某provider清单」，只能说「任意 OpenAI 兼容端点 +
两种线协议」[U5][U6]。判断：需要跨厂切换/本地模型生态选 Pi；只对接
一个内部网关时 uya-agent 的窄接口反而更少出错面。

### 3.5 上下文与压缩

Pi 的 token 口径是 provider 的 `usage.totalTokens`，之后的消息按
`ceil(chars/4)` 估算；压缩条件为
`contextTokens > contextWindow - reserveTokens`（reserve 默认 16384），
从后往前累计到 `keepRecentTokens`（默认 20000）作为切点，生成结构化
摘要写入 `CompactionEntry`，原条目不删；超窗/过早 `length` 结束时会
做一次 compact-and-retry [P11][P4]。

uya-agent 的口径是上次响应的 `prompt_tokens`（`usage_in +
cache_read`），缺失才按字节/4 估；触发线 `floor(window×0.8)`（硬安全线），
另有增量线「上次压后压力基线 + `floor(window×50%)`」（窗口未知退回固定
150k 兜底），以及阴影段 ≥16 KiB、净收益 ≥8 KiB、冷却 2 步、压力比上次
压缩后至少涨 8192 token 等闸门；摘要请求预算 `window×85%`，且摘要不比
被遮蔽内容短就拒绝应用 [U7]。剪枝在构请求层生效、不动历史 [U7]。判断：两者都
「摘要 + 保留最近」，uya-agent 的额外闸门明显是为长会话稳定性和
不可靠 token 统计做的防御。

### 3.6 会话与分支

Pi 的会话是 JSONL **树**，每项带 `id`/`parentId`，当前项决定 active
branch；`/tree` 可在同文件内跳分支，`/fork`、`/clone`、`/compact`
都是一等命令，resume 时会回到会话记录的工作目录 [P10][P2]。

uya-agent 是追加式 JSONL **线性日志**（首行 header + seq 连续的
`{"type","seq","time","data"}`），另建 `index.jsonl`；路径按归一化
cwd 分组，恢复时不按当前 cwd 重算路径，重放时识别 compaction
checkpoint 并重新注入 system/上下文/项目记忆 [U8][U9][U20]。
判断：Pi 的分支模型更适合探索多条解法；uya-agent 的线性日志更
容易做审计与崩溃恢复（尾部半行丢弃）。

### 3.7 TUI 交互

Pi 的 TUI 是独立包：差分渲染 + synchronized output、主屏/备用屏、
Markdown/Editor/ScrollView 组件、行内图片、路径与命令补全；编辑器
支持 `Enter` 发送 / `Shift+Enter` 换行 / `@` 搜文件 / `Ctrl+G` 外部
编辑器，`Ctrl+O` 折叠工具输出、`Ctrl+L` 选模型，`/hotkeys` 可查，
键位与主题（JSON/OKLCH）都可覆盖 [P14][P15][P16]。

uya-agent 自己做逐行 SGR 编码与脏行 diff，提供滚动贴尾、SGR 鼠标
滚轮与拖选、`/diff` 两栏对照、`/watch`、`/queue`、`/status` 等浮层，
输入统一走 `tui_input_wait`，fd 0 只有一个读者 [U14]。判断：Pi 的
可定制性更强；uya-agent 的浮层（尤其 `/diff`、监工）更贴合代码
审查场景。

### 3.8 权限与安全

Pi 官方明确写「无内建权限系统」，以启动用户权限运行，不会每次工具
调用都询问批准；`.pi/settings.json`、`.pi/mcp.json`、扩展等需要
project trust，决策存 `~/.pi/agent/trust.json`；路径保护与危险命令
确认只是官方给出的**扩展示例**，沙箱靠容器/微 VM 方案 [P9][P5]。

uya-agent 内建 monitor 模式的路径级闸门（只拒代码、放行文档），
这是本会话正在运行的约束 [U10]；另有 `UYA_AGENT_PERMISSION`、
`UYA_AGENT_SANDBOX` 等配置入口 [U6]，但具体执行语义本次未核实，
不能据此声称它有完整沙箱。判断：两者都不是「默认逐次确认」型；
uya-agent 多了模式化的写闸门，Pi 多了项目信任与可插拔的确认钩子。

### 3.9 工程约束与测试

uya-agent 的三条硬指标（文件 ≤2000 行、函数 ≤100 行、行宽 ≤80 码点）
只约束本次 diff 新增行与新文件，由 `scripts/lint_size.py` 机器判定并
进 CI，`--all` 只报告历史欠账不红 [U16]；`--selftest` 是完全离线的
mock LLM e2e，配合 `selftest-fast` 的分域轮次 [U17]。Pi 侧公开文档
中未找到对应的离线自测套件说明（未核实，不等于不存在）。

代价也要写清：uya-agent 全量自测两分钟以上、构建约 42 秒且无增量
优势 [U16][U17]；纯搬移也要跑完整验收 [文]。Pi 依赖 Node 但与
npm 生态工具链天然兼容 [P18]。

### 3.10 部署与平台

Pi：`npm install -g --ignore-scripts @earendil-works/pi-coding-agent`
或 `curl …/install.sh | sh` / PowerShell 安装器，`pi update` 自更新，
支持 macOS/Linux/Windows/Nix/Termux [P18]。uya-agent：`install.sh`
只判架构、取二进制、chmod，仅 Linux x86_64（macOS/aarch64 明确拒绝）；
`Dockerfile` 多阶段后 `FROM scratch` 只放一个静态二进制；Windows
走 `make windows` 的 zig 交叉编译，CI 里标为 continue-on-error
[U18][U19]。判断：Pi 的跨平台覆盖更广；uya-agent 的交付物更单一、
更适合 air-gapped 场景。

## 4. 差异清单

**uya-agent 独有（Pi 官方文档未见等价物）**

- 内建 worktree 模式与写闸门 [U10]、goal CAS 状态机 [U11]、
  subagent fork + workflow [U12]、monitor 模式 [U10]。
- Uya 语言与随仓编译器、静态链接 + link-audit、`scratch` 镜像 [U18]。
- 三条硬指标 + 离线 selftest 的机器验收闭环 [U16][U17]。

**Pi 独有（uya-agent 代码未见）**

- 30+ provider 与按模型路由、`models.json` 自定义端点、llama.cpp
  router [P12][P13][P22]。
- Extensions / Skills / Prompt 模板 / 主题 + `pi install` 包生态
  [P5][P6][P7][P8][P16]。
- JSONL 会话树与 `/tree`/`/fork`/`/clone` [P10]。
- 内建 MCP（stdio / streamable HTTP、codemode、`2026-07-28` 协议）
  [P17][P23]；uya-agent 也有 MCP 元工具 [U15]，但协议面窄得多。

**双方都有但做法不同**：工具调用 [P3]/[U2]、上下文压缩 [P11]/[U7]、
TUI [P15]/[U14]、会话持久化 [P10]/[U8]、skill [P6]/[U13]。

## 5. 可借鉴点（仅建议，本次不改代码）

1. **把工具注册表数据化**：uya-agent 的固定拼接 [U3] 换成「声明表 →
   生成 schema 与分派」，可复用 lint 检查并保持逐行可审。
2. **会话分支**：参考 Pi 的 `parentId` 树 [P10]，在现有线性 checkpoint
   日志 [U8] 上加分支标记，比整体换存储格式代价小。
3. **扩展的轻量版**：Pi 的 Skills 只注入名称/描述、命中后再读全文
   [P6]，与 uya-agent 现有 skill 发现 [U13] 思路一致，可补足
   `disable-model-invocation` 之类的显式调用语义。
4. **权限钩子**：Pi 用 `tool_call` 事件 + `ctx.ui.confirm()` 实现路径
   保护示例 [P5]；uya-agent 已有派发出口的统一钩子 [U4]，可在此加
   可配置确认，而不必引入通用扩展系统。
5. **模型接入**：参考 `models.json` 的 baseUrl/compat 思路 [P12]，
   在现有「路线」Config [U6] 上加少量字段即可覆盖更多网关差异。

## 6. 未核实与口径冲突

- Pi 旧仓库 404；旧组织版本未核实 [P0]。
- Pi「瞬时错误」的具体判定清单、`estimateTokens` 对各模型 tokenizer
  的精度校准、公开离线测试套件：未核实。
- uya-agent `README.md` 写 30 个工具，代码注释与拼接是 31 个
  [U3][文]；`uya` 编译器版本文档写 0.10.4，实测 `--version` 为
  v0.11.0 [U18][文]；构建文件数文档写 90/113，`make -s print-src`
  实测 197 [U18][文]。本报告以实测/源码为准。
- `UYA_AGENT_PERMISSION/SANDBOX` 的执行语义、Windows 真机数字
  （README 称 77 ok/93 SKIP/0 FAIL [文]）、`uya-ssh` 本体
  （不在本仓库）：均未复验。
- `DESIGN.md`（约 1 MB）与 `README.md`（约 112 KB）只选择性阅读，
  未逐字通读；历史设计不等于当前行为。

## 7. 证据索引

### 7.1 Pi（全部查询于 2026-11-30）

- [P0] 仓库现址/重定向：`https://github.com/earendil-works/pi`
  （旧址 `https://github.com/mariozechner/pi-mono` 返回 404；
  `https://github.com/badlogic/pi-mono` 重定向至现址，本次 curl 实测）。
- [P1] `https://github.com/earendil-works/pi/blob/main/README.md`
- [P2] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/how-pi-works.md`
- [P3] `https://github.com/earendil-works/pi/blob/main/packages/agent/README.md`
- [P4] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/settings.md`
- [P5] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md`
- [P6] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md`
- [P7] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/prompt-templates.md`
- [P8] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/cli.md`
- [P9] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/security.md`
- [P10] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/sessions.md`
- [P11] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/compaction.md`
- [P12] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/models.md`
- [P13] `https://github.com/earendil-works/pi/blob/main/packages/ai/README.md`
- [P14] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/usage.md`
- [P15] `https://github.com/earendil-works/pi/blob/main/packages/tui/README.md`
- [P16] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/themes.md`
- [P17] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/mcp.md`
- [P18] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/quickstart.md`
- [P19] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/configuration.md`
- [P20] `https://registry.npmjs.org/@earendil-works/pi-coding-agent/latest`
- [P21] `https://api.github.com/repos/earendil-works/pi/commits/main`
- [P22] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/llama-cpp.md`
- [P23] `https://github.com/earendil-works/pi/blob/main/packages/coding-agent/CHANGELOG.md`
- [P24] `https://pi.dev/`

### 7.2 uya-agent（路径相对仓库根）

- [U1] `src/agent/agent.uya:1394-1414`（入口分派）
- [U2] `src/agent/ag_request_stream.uya:1737,1758,1962,2014,2031-2078,2130-2243`；
  `src/agent/ag_stream_async.uya:141`；`src/rt/rtloop.uya:1-12`
- [U3] `src/agent/ag_tools_schema.uya:14-90,124-255`
- [U4] `src/agent/ag_request_stream.uya:229-329,334-461`
- [U5] `src/net/llm.uya:23-33,62-97,103-143`；
  `src/agent/ag_config.uya:462-505`
- [U6] `src/agent/ag_config.uya:11-15,351,503-539,956-1050`；
  `src/session/dshcfg.uya:178,198,251,350`；`src/session/modelx.uya:527`
- [U7] `src/agent/compact.uya:37-64,590-600,643-655,749-817,835-930,1120-1155`；
  `src/agent/ag_worktree.uya:571-585,649,788-792`
- [U8] `src/session/session.uya:11-46,69-94,118-141,249,590,649`；
  `src/agent/ag_title_prompt.uya:999,1015-1024,1085-1194`
- [U9] `src/agent/ag_request_stream.uya:2521-2635,2682-2727`
- [U10] `src/agent/plan.uya:58-71,175-176`；`src/vcs/worktreex.uya:1-18`；
  `src/agent/ag_worktree.uya:8-24`；`src/selftest/st_goal_worktree.uya:1-18`
- [U11] `src/agent/goal.uya:1-35,443,458,521`
- [U12] `src/agent/deleg.uya:1-30`；`src/agent/workflow.uya:1-32,516,680,919`
- [U13] `src/agent/skill.uya:1-24`
- [U14] `src/term/tui/frame.uya:1-8,124,542`；`src/term/tui/screen.uya:1-8,445-521`；
  `src/term/tui/keys.uya:1-8`；`src/term/tui/hook.uya:376-497`；
  `src/term/tui/sel.uya:1-19`；`src/term/tui/inp.uya:1-31`；`src/ui/be_tui.uya:1-16`
- [U15] `src/agent/ag_tools_schema.uya:235-270`；`src/plugin/mcptool.uya:34,60`；
  `src/plugin/mcp.uya:1059`
- [U16] `AGENTS.md:1-50`；`scripts/lint_size.py:14-33,155-212,351-352`；
  `Makefile:505-514`；`.github/workflows/ci.yml:26-33`
- [U17] `src/selftest/selftest.uya:1-30,116-160`；`Makefile:526-527,551-563`；
  `README.md:713-743`[文]
- [U18] `uya/bin/uya:1-8`；`Makefile:59-75,89-94,208-215,393-406`；
  `Dockerfile:19-47`；`install.sh:2-20,29-50`；`Makefile:2645-2680`
- [U19] `Makefile:113-127,217-259`；`.github/workflows/ci.yml:79-94`；
  `README.md:523-576`[文]
- [U20] `src/agent/ag_config.uya:1746-1769`

## 附录 A：研究计划与验收（monitor 记录）

- **目标**：产出可核对的中文对比报告；不改任何代码。
- **分解**：Pi 架构侧、Pi 特性生态侧、uya 架构侧、uya 工程运维侧
  四路并行研究 → monitor 综合交叉核验。
- **验收**：Pi 事实带 URL + 查询日期；uya 事实带 `path:line`；
  覆盖 12 个指定维度；区分事实与判断；无代码改动。
- **实际结果**：四路研究均完成；Pi 版本/仓库现址与 uya 关键数字
  已由 monitor 用 curl 与 grep 独立复核；全部验收项满足。
- **风险处置**：Pi 仓库迁移已在 §0 注明；外网经本机代理
  `http://localhost:2334` 访问成功；uya 文档滞后以源码/实测为准。
