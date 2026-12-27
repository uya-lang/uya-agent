# 发版 v1.3.2 设计 / 清单（1.3.1 → 1.3.2）

状态：本轮的文档活（只新增本文件）。版本号与活引用由并行工人改；
发版门（§4）待固定验收工人在生产者树与合并后的树跑完留回执。

发布清单见 [RELEASE.md](../RELEASE.md)；体例照
[release-1.3.1.md](release-1.3.1.md)。

> **时刻口径**：线上时刻一律 **UTC**，提交时间照 `git log` 输出的 +0800
> —— 两者差 8 小时，别混着读。

> **提交号口径**：本轮每条实质改动在 main 上出现两次（生产者提交 +
> `worker-finish` 的合并提交，标题沿用前者）。本文只引 `git log` 里已有
> 的号；本文件写就时版本 / 文档 / 快照三个发版提交待验收工人合并，不编造
> 它们的提交号。

## 1. 版本与进位理由

* 上一版 tag：`v1.3.1`（annotated，指向 `b95faf3`；tagger 时间
  2026-12-26 18:34:57 +0800；GitHub Release 发布于
  2026-12-26T10:36:54Z）。本轮升 `v1.3.2`。main 起点 `3a02bc3`
  （2026-12-27 09:18:34 +0800）。
* 唯一版本定义：`src/foundation/verx.uya` 的 `VER_SEMVER`，本轮由
  `"1.3.1"` 升 `"1.3.2"`；`AGENT_VERSION` 保持空串（P114 起不随发版动）。
* 本轮的量（命令可复跑，别信本节的数字，自己跑一遍再签）：

  ```bash
  git log --oneline v1.3.1..HEAD | wc -l                        # 24
  git log --merges --oneline v1.3.1..HEAD | wc -l               # 9
  git log --first-parent --oneline v1.3.1..HEAD | wc -l         # 3
  git log --no-merges --format='%s' v1.3.1..HEAD \
      | sort -u | wc -l                                         # 15
  git diff --shortstat v1.3.1..HEAD     # 27 files, +1570 / -460
  ```

  24 个提交里 9 个是合并（`worker-finish` 进 main），标题沿用生产者那一条
  —— 同一标题出现 2 次是重复计数；去重后 15 条实质改动。
* 判 **patch** 而非 minor / major 的三条判据：
  1. **没有新命令或新协议**（所以不止 minor）：`send_message` 只多了一个
     可选 `label` 字段；其余全是默认值 / 自动行为的收口（RSI 改回默认关、
     空正文截断自动降档）与函数长度搬移。
  2. **无破坏性**（所以不是 major）：标题不含 `!`；老开关 `--no-rsi` /
     `UYA_AGENT_RSI=0` 与既有 flag 全保留；默认起点回到 monitor 是恢复
     v1.3.1 之前的默认语义。
  3. **默认路径回到一直以来的形状**：RSI 在任何工作区默认关（含源仓），
     须 `--rsi` / `UYA_AGENT_RSI=1` / `/rsi on` 显式开启；无模式 flag 时
     默认 monitor。
* 断言：升号后 `./build/uya-agent --version` 必须逐字节印
  `uya-agent 1.3.2`。

## 2. 本轮内容归纳（按域；标题取自 git log）

> **编号口径**：本轮没有新的 P 编号条目；提交标题按 `rsi:` / `agent:` /
> `prompt(monitor):` / `docs:` 区分。查改动请按提交号认。

### 2.1 RSI 改回默认关、任何工作区都须显式开启

* 现场：v1.3.1 把 RSI 出厂默认翻成开（`g_cfg_rsi_default = true`），并在
  a12452e / de8ab75 里限定为只在 uya-agent 源仓自动开；这会让普通工作区
  的新会话默认从 build 起步并在空闲时自动改仓，偏离「默认 monitor」。
* 修法：ec8d23c / bc03ebf 把默认改回关（`g_cfg_rsi_default = false`），
  任何工作区都不自动开启（`rsi_settle_default`）；显式开启
  `--rsi` / `UYA_AGENT_RSI=1` / `/rsi on`，显式关闭 `--no-rsi` /
  `UYA_AGENT_RSI=0` / `/rsi off`。`--print-config` 默认印
  `rsi = off  (source: default)` 与 `mode = monitor`；`/rsi status`
  默认印 `[rsi] status: off` 与提示
  `note = RSI is off by default; enable via --rsi / UYA_AGENT_RSI=1 / /rsi on`。
* 判据：`make e2e-rsi` 覆盖仓库根 / 非源仓夹具 / 源仓形状夹具默认关，以及
  `--rsi`、`UYA_AGENT_RSI=1`、`/rsi on`、`--no-rsi`、`UYA_AGENT_RSI=0`
  各条腿；`selftest[RSI]` 同步扩展。

### 2.2 monitor 模式 RSI 派共享工作区轮工人

* 88e23fc / 498451d 新增 `DELEG_KIND_RSI = 2`：RSI 轮工人像子代理但**共享
  父会话工作区**（不建自己的 worktree），它留下的未提交改动正是驱动器要
  门控与提交的那一份；`deleg_worker_wt_want` 对 RSI 返回 false；
  `deleg_spawn` 的 monitor 报告尾注跳过 RSI 轮工人；`/rsi on` 在 monitor
  保持 monitor（plan / chat 才切 build）。
* a196998 / 4913c3d：默认启动仍保持 monitor，并在 RSI 开启时派 RSI 工人
  推进；`docs/rsi-design.md`、README 与 `selftest[RSI]` 同步。

### 2.3 `send_message` / `/msg` 续派更新工人标签

* 5dbccde / ab64dd4：`send_message` 工具 schema 加可选 `label`；
  运行中排队到 inbox 时也更新槽位显示标签；空闲续跑选新标签的优先级：
  显式非空 `label` > 消息第一条非空行（去首尾空白，>48 码点按完整 UTF-8
  截断补 `…`）> 旧标签 + ` (continued)`。新函数 `deleg_label_derive` /
  `deleg_label_choose` / `deleg_label_replace`；`/msg` 同口径。
* 83cee97 / 5818f4b：monitor 提示词要求复用 `send_message` 续派时带一个
  短 label，免得工人条目标题停在旧任务上。
* 判据：`selftest[DELEG_INBOX]` 扩展。

### 2.4 空正文截断自动降一档推理强度重试本回合

* 1b95de1 / 2f6009d：主交互会话收到 `AGENT_MAX_TOKENS` 且一个字节正文都
  没有时，先自动降一档推理强度再重跑本回合（`turn_retry_budget_go` /
  `turn_retry_budget_ready` / `tr_budget_ok`）；只读探测
  `agent_effort_step_target` / `agent_effort_can_step_down` 与降档共用
  同一份选档真值。不占 turn / retry / nudge 额度、不注入历史；子代理仍
  走 `tn_worker_budget_go`；`--turn-retry-max 0`、非交互且未显式设过、
  abort / 中断待处理、声明非推理或已到最低档时不降，落回旧路径交回人手。
* 屏幕话术：`[budget] 推理强度 <旧> → <新>，自动重试本回合` 与
  `这一步没有正文可留（输出预算全花在思考上）—— 自动降低推理强度重试本回合`。
* 判据：`selftest[TASKS]` 新增 `ws_budget_positive` 一族的断言。

### 2.5 RSI 轮顺手收清 lint-size 函数长度违规（只搬移不改行为）

* 7291013：`tui_poll_keys` 提取 `tui_poll_eof`（102 → <100 行）。
* 6381ccb：`tui_tick` 提取 `tui_redraw_skip`（101 → <100 行）。
* 7997aef：`whost.uya` 提取 `dwh_session_list_json` / `dwh_snapshot_tail`。
* 8be36dd：`ag_tui_sessions.uya` 提取 `agent_tui_cmd_safe_bare`。
* 6ef4133：`workflow.uya` 提取 `wf_hook_agent_wait`。
* 7318dba：`whost.uya` 补 6 行（同一轮收口）。
* 判据：`make lint-size` rc=0；既有自测全绿。

### 2.6 文档 / 测试面同步

* README.md / README.en.md / docs/rsi-design.md / Makefile 随 RSI 默认关
  与 e2e-rsi 新腿同步；`FAST_ROUNDS` 现为 20 个域。
* selftest 新增 / 扩展：st_rsi、st_deleg_inbox、st_tasks_ws、
  st_prompt_budget。

### 2.7 版本口径与快照漂移（发布前顺手收口）

* v1.3.1 实际 GitHub Release 资产 `uya-agent-linux-x86_64` = 10,065,104
  字节（strip 后），而 README / index.html 仍写 8.10 MB（2026-12-22 实测，
  早于 RSI 合入）；本轮发布后按 v1.3.2 实际资产更新文案。
* `make shot` 在 main 上会重出 `docs/tui-demo.svg/.png` —— P257（9d37d23，
  2026-12-24）给信息行加生效线协议段后快照没刷新（最后更新是 ba18287，
  2026-12-19）。本轮发版前一并刷新快照（`docs(shot): 刷新 tui-demo 快照
  （P257 信息行协议段）`），使 RELEASE.md §0 的「make shot 后 docs/ 无
  diff」判据重新成立。

## 3. 唯一版本定义与活引用联动清单

`src/foundation/verx.uya` 的 `VER_SEMVER` 是**真身**：它同时喂 `--version`、
`User-Agent: uya-agent/<版本> (deepseek-harness-compatible)` 的身份段、
`--dsh-web` 的 `host.describe.version`。下表 11 个文件：

| 文件 | 要改的位置 | 漏改的代价 |
|---|---|---|
| `src/foundation/verx.uya` | `VER_SEMVER` → `1.3.2` + 由来注释 | 真身没改 |
| `src/selftest/st_version.uya` | 三处写死字面量 + 注释 | 版本自测红 |
| `src/selftest/st_mock_server.uya` | UA 字面量 | 假网关断言红 |
| `src/agent/ag_tui_sessions.uya` | :143 脚注示例注释 | 注释与现实不符 |
| `README.md` | :28 :131 :139 :321（4 处） | 用户找旧产物 |
| `install.sh` | :6 :156 的 `--version v1.3.2` | 钉错 tag |
| `index.html` | :24 首屏 meta 版本 | 首屏版本号撒谎 |
| `.github/workflows/release.yml` | :16 示例 tag | 照抄旧号 |
| `docs/oschina-promo.md` | :178「现在是 v1.3.2」 | 文案过期 |
| `RELEASE.md` | 8 处活引用 + 17→20 域 | 复制出旧 tag 命令 |
| `DESIGN.md` | :12046 人读行 `uya-agent 1.3.2` | 设计稿不一致 |

⚠ `RELEASE.md` 是 1.3.1 轮漏改的：本轮开始前它仍全是 `v1.3.0`（8 处）与
「17 个域」；本轮一并修成 `v1.3.2` 与 20 个域。

`verx.uya` 那一处不只是改常量：`VER_SEMVER` 上方补 1.3.2 的由来注释，
注释里的示例串也跟着新号走；1.3.0 / 1.3.1 两段由来历史保留。

**明确不改**（陈述历史事实）：

| 位置 | 为什么不动 |
|---|---|
| `README.md:70`、`README.en.md:44` | 「从 v1.3.1 起按 strip」是历史起点 |
| `index.html:46`、`docs/oschina-promo.md:51` | 同上；数字待新资产实测后更新 |
| `RELEASE.md:103-106` | v1.3.0 资产未 strip 的来历说明 |
| `docs/release-1.3.0.md`、`docs/release-1.3.1.md` | 上一版发版稿，历史 |
| `drama_plugin/docs/DRAMA_DESIGN.md` | 插件自己的版本，与本程序无关 |

## 4. 发布门（可执行判据）

命令都在仓库根跑，全部离线；固定验收工人在生产者树与合并后的树跑完并
留下逐条回执：

1. `make build STATIC=1` + `make link-audit` —— 无 `PT_INTERP` /
   无 `NEEDED`
2. `make selftest-fast` —— `FAST_ROUNDS` 现为 20 轮
   （Makefile:688-689）
3. 干净 HOME：
   `env -i PATH=/usr/bin:/bin HOME=$(mktemp -d) make selftest-fast`
4. `make lint-size` rc=0
5. `make e2e-version` 与 `make e2e-rsi` rc=0（默认关 / 显式开 / 显式关）
6. `./build/uya-agent --version` 逐字节 `uya-agent 1.3.2`；`-V` 同输出；
   `--strict-dsh-config --dsh-home /nonexistent --version` 也同一串；
   `grep -n 'VER_SEMVER' src/foundation/verx.uya` 印 `1.3.2`
7. `make shot` 后 `git status --short docs/` 为空（快照刷新后应成立）
8. `grep -rn '1\.3\.1'` 复核：活引用全成 1.3.2，只余历史句
9. 任一条红 → 不打标。先看日志定位，再定是否重跑

## 5. 提交与打标口径

* 版本提交说明：
  `chore(release): 版本 1.3.1 → 1.3.2（VER_SEMVER / 自测 / 注释活引用同步）`
* 对外文档提交说明：
  `docs(release): 同步 v1.3.2 活引用（README/RELEASE/首页/安装脚本/工作流/推广稿/DESIGN）`
* 快照提交说明：
  `docs(shot): 刷新 tui-demo 快照（P257 信息行协议段）`
* 发版稿提交说明：
  `docs(release): 新增 1.3.2 发版设计与清单（1.3.1 → 1.3.2：RSI 默认关、标签更新、空正文截断自动降档）`
* 合入 main：`merge: 发版 v1.3.2（1.3.1 → 1.3.2）`
* 打标（annotated）：

```bash
git tag -a v1.3.2 -m "uya-agent v1.3.2：RSI 默认关并显式开启、\
send_message 续派更新标签、空正文截断自动降档"
```

* 推送：先核 `origin/main` 是本地 `main` 祖先（可快进），再
  `git push origin main v1.3.2`。`.github/workflows/release.yml` 触发是
  `on: push: tags: ['v*']` —— 推 tag 即发版。
* 产物名必须是 `uya-agent-linux-x86_64`（`install.sh` 按
  `uya-agent-${ARCH}` 拼 URL）；Windows 段依赖 zig，本机没 zig 时
  `continue-on-error`，Linux 照发；strip 步骤缺失时拒绝发布。

## 6. 发布后验证（三分钟）

```bash
# ① 装得上、跑得起来（干净机器 / 容器里跑）
curl -fsSL \
  https://raw.githubusercontent.com/uya-lang/uya-agent/main/install.sh | sh
uya-agent --version          # 逐字节 uya-agent 1.3.2
# ② release 里有产物与校验和，且对得上
gh release view v1.3.2
ws=$(mktemp -d); gh release download v1.3.2 -D "$ws"
(cd "$ws" && sha256sum -c SHA256SUMS)
ls -l "$ws/uya-agent-linux-x86_64"   # strip 后体积，用于更新首屏/README
```

* ③ 离线能验的新面：`uya-agent --print-config` 默认印
  `rsi = off  (source: default)` 与 `mode = monitor`；`--rsi` 后印
  `rsi = on  (source: cli)`；`/rsi status` 默认带 off 提示。
* ④ README 首屏图能显示（相对路径 `docs/tui-demo.png`，本轮已刷新）；
  仓根 `index.html` 的 meta 是 `v1.3.2`。
* 语言条照 `RELEASE.md` §3 口径核：`Uya` 还没进 linguist 的
  `languages.yml`（PR #8296 开着），`.uya` 不进统计是已知未生效，不作为
  发版判据，也别为此动 `.gitattributes`。

## 7. 边界与不做的事

* 只做 1.3.1 → 1.3.2；不碰无关分支；不 force push；不重写历史稿。
* 不发 npm / PyPI / Homebrew；不引 CDN；不发「还在红」的产物。
* 不伪造验证：本文档树没跑的门禁（构建 / selftest-fast / 干净 HOME /
  e2e-rsi / --version 等）由固定验收工人跑完留回执，见 §8。

## 8. 验证状态（照实写）

### 8.1 本文档树实跑过什么、没跑什么

* 本文档的提交统计、文件 / 行号引用、历史句清单均走 `git log` /
  `git diff` / `grep -n` 现查；行宽按 Unicode 码点用 python `len()` 量过，
  最长行 ≤80。
* **没跑**：`make build`、`make selftest-fast`（含干净 HOME）、
  `make lint-size`、`make e2e-version`、`make e2e-rsi`、`make shot`、
  升号后的 `--version` —— 这些由固定验收工人在生产者树与合并后的树跑，
  回执不在本文档里，别引用本文档当回执。

### 8.2 与 1.3.1 那份 §8 的差别（一句话）

1.3.1 的 §8 记的是 OpenCode 线上取证；本轮的核心是 RSI 默认关与两个
交互行为修复（标签更新、空正文自动降档），外加把 v1.3.1 之后漂移的快照
与文档口径收口；**未做任何新的线上请求**。
