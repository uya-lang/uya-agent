# 发版 v1.4.0 设计 / 清单（1.3.2 → 1.4.0）

状态：本发版稿（只新增本文件 + 同步 egress 设计稿状态）。版本号（R1）与对外
活引用（R2）由并行工人改；发版门（§4）待固定验收工人在合并后的树跑完留回执。

发布清单见 [RELEASE.md](../RELEASE.md)；体例照
[release-1.3.2.md](release-1.3.2.md)。

> **时刻口径**：线上时刻一律 **UTC**，提交时间照 `git log` 输出的 +0800
> —— 两者差 8 小时，别混着读。

> **提交号口径**：本轮部分实质改动在 main 上出现两次（生产者提交 +
> `worker-finish` 的合并提交，标题沿用前者）。本文只引 `git log` 里已有
> 的号；发版提交待合并，不编造它们的提交号。

## 1. 版本与进位理由

* 上一版 tag：`v1.3.2`（annotated，指向 `14a0772`；tagger 时间
  2026-12-27 10:17:29 +0800；GitHub Release 发布于 2026-12-27T02:19:44Z）。
  本轮升 `v1.4.0`。本轮起点是 `v1.3.2` 之后的
  `be82562`（2026-12-27 10:33:37 +0800，发布资产体积口径同步）与
  `7159c85`，最新一条实质改动 `4cffd9e` 是 2026-12-29 18:07:08 +0800。
* 唯一版本定义：`src/foundation/verx.uya` 的 `VER_SEMVER`，本轮由
  `"1.3.2"` 升 `"1.4.0"`；`AGENT_VERSION` 保持空串（P114 起不随发版动）。
* 本轮的量（命令可复跑，别信本节的数字，自己跑一遍再签）：

  ```bash
  git log --oneline v1.3.2..HEAD | wc -l                       # 21
  git log --merges --oneline v1.3.2..HEAD | wc -l              # 10
  git log --first-parent --oneline v1.3.2..HEAD | wc -l        # 8
  git log --no-merges --format='%s' v1.3.2..HEAD \
      | sort -u | wc -l                                        # 8
  git diff --shortstat v1.3.2..HEAD     # 43 files, +4092 / -330
  ```

  21 个提交里 10 个是合并（`worker-finish` 进 main，标题沿用生产者那一条）
  —— 同一标题出现 2 次是重复计数；去重后 8 条实质改动（其中 2 条是
  v1.3.2 发布后的资产口径文档同步）。
* 判 **minor** 而非 patch / major 的三条判据：
  1. **有用户可见新能力**（所以不止 patch）：出站脱敏（出口E：模型请求体在
     发出去之前统一按规则脱敏、fail closed、无开关可关）、纯图会话标题带图
     与识别摘录、转录区按插入位置显示 `[img <8hex>]` 标记、端点硬拒超大
     `max_tokens` 时自动学上限降档重发。
  2. **无破坏性**（所以不是 major）：标题不含 `!`；`grep -ci breaking` 与
     revert 均印 0；既有 flag / 默认值保留。TUI 脚注不再显示分支、只显示
     cwd 末级目录，是显示层收口，不改命令、协议与退出码。
  3. **默认路径不改写既有语义**：脱敏只在有敏感模式命中时改字节（干净请求
     逐字节不变）；纯图标题只对纯图人类消息生效，纯文本标题请求逐字节不变；
     `max_tokens` 降档只发生在端点**明确**回结构化上限 400 时。
* 断言：升号后 `./build/uya-agent --version` 必须逐字节印
  `uya-agent 1.4.0`。

## 2. 本轮内容归纳（按域；标题取自 git log）

### 2.1 出站脱敏（出口E：请求体发出去前统一脱敏）

* 现场：既有四路脱敏（A 子代理终答 / B 后台任务 / C 后台通知 / D 会话日志）
  只管落盘与交付，发给模型端点的请求体（用户粘贴的 env 输出、`read`/`grep`
  读到的凭据文件）原样上线上请求；模型自身不可信，不能靠提示词让它「自己
  脱敏」，也不能给它开关。
* 修法（`4cffd9e`）：新增 `src/agent/ag_egress.uya`（`agent_egress_redact_buf`），
  在 `build_model_request` 末尾（chat / responses / anthropic 三条腿共用）对
  已序列化 JSON 请求体过一遍 `tools/redact.uya` 的 `redact_json_buf`；失败置
  `REQ_BUILD_FAIL_REDACT`、清空请求体、不发（`turn_retry` 映射成
  `TR_FAIL_BUILD_REDACT`，连续失败会落闸）。`net/webx.uya` 的 web_search
  请求体发送前同样过闸、失败回错误文本不发。规则层新增字面量 token
  （`sk-`/`gh*_`/`github_pat_`/`AKIA`/`Bearer`/私钥块）与
  `redact_json_text`/`redact_json_buf`，`session/sessred.uya` 转发同一份实现；
  历史与界面不动，请求头（API key）不脱敏。
* 边界（照实写）：规则型脱敏，不做 NER / 通用高熵检测；「换个说法的普通
  文本」无法自动识别。
* 判据：`UYA_SELFTEST_REDEGR_ONLY=1`（新轮 `redact-egress`：三协议请求体、
  干净请求逐字节不变、历史不动、OOM fail closed、容量）；`REDACT` /
  `REDACTLOG` / `REDACTJOBS` / `REDACTBGN` / `RDELEG` 全绿。设计稿见
  [egress-redaction-design.md](egress-redaction-design.md)。

### 2.2 纯图会话标题根据图片内容生成

* 修法（`8090cdd`）：`agent_title_generate` 对纯图人类消息（正文空或占位
  「（图片）」+ attachments）把附件挂到标题侧路请求的临时 user 消息上
  （chat/responses/anthropic 各自展开图项），并把主模型对该图的第一条非空
  assistant 正文清洗截断到 ≤512 B 作为识别上下文附在末尾；DSH 标题两段式
  前缀逐字保留；纯文本与「文字+图片」请求逐字节不变；不改主历史。
* 判据：`st_title.uya` 纯图标题腿（三协议带图项 + 前缀保留；纯文本无图）；
  `UYA_SELFTEST_TITLE_ONLY=1`、`make e2e-title-auto`。设计稿见
  [title-image-design.md](title-image-design.md)。

### 2.3 转录区按插入位置显示 `[img <8hex>]` 标记

* 修法（`b0b5f1a` / `81760d8` / `8fec98a` / `67777ff`）：新增
  `tui_chip_mark`（`term/tui/chip.uya`），`tui_submit_push` 同时存 clean 与
  marked（`tui_take_submit_marked`）；会话日志 `user/message` 增可选
  `"display"` 字段，`ag_tui_replay` 优先回放它；模型请求 / 历史仍是干净正文
  （纯图占位「（图片）」不变），标记只进显示层与日志 `display`。
* 判据：`st_imgwire` / `tuis_imgchip` 扩展；`make tui-selftest`。设计稿见
  [transcript-image-marker-design.md](transcript-image-marker-design.md)。

### 2.4 端点硬拒超大 `max_tokens` → 自动降上限并同一步重发（P260）

* 现场：窗口 1M、未配 `max_tokens` 时按「窗口 − 输入估算」发上限（实测
  924000），端点回结构化 400（输出上限 384000）；原路径按协议错收口，
  自动继续仍用同一上限再发，整轮白烧。
* 修法（`57d3587`）：`net/retryx.uya` 新增纯函数分类器
  `rtx_max_tokens_limit`（只认结构性措辞，六种文案，解析上限 N，溢出/认不出
  不认）；`ag_request_stream.uya` 新增 `STEP_RETRY_MAXTOK = 106`、
  `agent_adapt_max_tokens`（只在 lim 小于上一发实发上限时改
  `cfg.max_tokens = lim`、`src_max_tokens = 4`，印一行
  `[max-tokens] 端点限制输出上限为 N…`，不占重试预算、同一步重算请求体
  重发、同 400 再来一次不循环）；`ag_workspace_model.uya` 把 `src_max_tokens
  == 4` 与 env/cli 并列为钉子；流式与非流式两条非 200 路径都接。
* 判据：新文件 `st_maxout.uya`（769 行，12 正例 / 12 反例 / 溢出守卫 /
  settle 保留 src=4 / 假网关流式与非流式各一条降档重发 + 不循环负控）；
  `UYA_SELFTEST_MAXOUT_ONLY=1`。诊断稿见
  [diag-maxtokens-endpoint-limit.md](diag-maxtokens-endpoint-limit.md)。

### 2.5 TUI 脚注只显示 cwd 末级目录（worktree 折回主仓库根）

* 修法（`9060b68` / `74072be`）：`tui_draw_footer` 不再渲染 `:branch` 段
  （`tui_set_branch` / `g_tui_branch` 保留兼容）；`agent_footer_cwd_path`
  把 worktree 路径按 `sess_ws_fold_once` 折回主仓库根，非 worktree 路径原样；
  同步刷新 `docs/tui-demo.svg/.png` 快照。
* 判据：`tuis_core` / `tuis_tail` / `tuis_pane` / `tuis_sessions_big` /
  `tuis_title_ask` 与 `testdata/tui_residual_probe.py` 同步；
  `make tui-selftest`、`make shot` 后 `docs/` 无 diff。

### 2.6 文档与测试面同步

* 新增设计 / 诊断稿：`egress-redaction-design.md` +
  `egress-redaction-todo.md`、`title-image-design.md`、
  `transcript-image-marker-design.md`、`diag-maxtokens-endpoint-limit.md`。
* selftest 新增 / 扩展：`st_redact_egress.uya`（新，397 行）、
  `st_maxout.uya`（新，769 行）、`st_redact.uya`（+400 行）、
  `st_title.uya`（+290 行）、`tuis_imgchip.uya`、`tuis_tail.uya`、
  `selftest.uya`（`REDEGR` / `MAXOUT` 新分发、`q7e` / `m8f`）。
* `Makefile`：SRC 加 `ag_egress` / `st_redact_egress` / `st_maxout`。

## 3. 唯一版本定义与活引用联动清单

`src/foundation/verx.uya` 的 `VER_SEMVER` 是**真身**：它同时喂 `--version`、
`User-Agent: uya-agent/<版本> (deepseek-harness-compatible)` 的身份段、
`--dsh-web` 的 `host.describe.version`。下表是本次改动面：

| 文件 | 要改的位置 | 漏改的代价 |
|---|---|---|
| `src/foundation/verx.uya` | `VER_SEMVER` → `1.4.0` + 1.4.0 由来注释 | 真身没改 |
| `src/selftest/st_version.uya` | 写死字面量三处 + 注释 | 版本自测红 |
| `src/selftest/st_mock_server.uya` | UA 字面量 | 假网关断言红 |
| `src/agent/ag_tui_sessions.uya` | :143 脚注示例注释 | 注释过期（见下「明确不改」） |
| `README.md` / `README.en.md` | 版本行 + 资产口径段 | 用户找旧产物 |
| `install.sh` | `--version v1.4.0` 两处 | 钉错 tag |
| `index.html` | meta 版本 + 资产段 | 首屏版本号撒谎 |
| `.github/workflows/release.yml` | 示例 tag | 照抄旧号 |
| `docs/oschina-promo.md` | 资产口径 + 「现在是 v1.4.0」 | 文案过期 |
| `RELEASE.md` | 打标命令 / 核对串 / 域数 | 复制出旧 tag 命令 |
| `DESIGN.md` | §19.34 人读行 `uya-agent 1.4.0` | 设计稿不一致（见下） |

**明确不改**（陈述历史事实）：

| 位置 | 为什么不动 |
|---|---|
| `README.md` / `README.en.md` / `index.html` / `docs/oschina-promo.md` 的 v1.3.2 资产字节数与「从 v1.3.1 起 strip」 | 已发布的成交事实；v1.4.0 资产待发布后实测再写 |
| `docs/release-1.3.*.md`、`docs/release-1.2.0.md` | 历史发版稿 |
| `src/foundation/verx.uya` 的 1.3.0 / 1.3.1 / 1.3.2 由来段 | 历史 |
| `src/agent/ag_tui_sessions.uya:143` 注释里的 `1.3.2` | 本轮该文件在共享 checkout 里有其他会话的未提交改动，发版分支不碰它以免合并覆盖；留作 stale-comment nit |
| `DESIGN.md:12056` 的 `uya-agent 1.3.2` 与 DESIGN 的 `redact-egress` 自测轮行 | 同上：DESIGN.md 有未提交改动，本轮跳过；后续在同一文件补回 |

## 4. 发布门（可执行判据）

命令都在仓库根跑，离线；固定验收工人在合并后的树跑完并留下逐条回执：

1. `make build STATIC=1` + `make link-audit` —— 无 `PT_INTERP` /
   无 `NEEDED`
2. `make selftest-fast` —— `FAST_ROUNDS` 现为 20 轮（含 `e2e-version`）
3. 干净 HOME：
   `env -i PATH=/usr/bin:/bin HOME=$(mktemp -d) make selftest-fast`
4. `make lint-size` rc=0
5. `make e2e-version`；`./build/uya-agent --version` 逐字节
   `uya-agent 1.4.0`；`-V` 同输出；
   `--strict-dsh-config --dsh-home /nonexistent --version` 同串；
   `grep -n 'VER_SEMVER' src/foundation/verx.uya` 印 `1.4.0`
6. 本轮新面单轮：`UYA_SELFTEST_REDEGR_ONLY=1`、`UYA_SELFTEST_REDACT_ONLY=1`、
   `UYA_SELFTEST_REDACTLOG_ONLY=1`、`UYA_SELFTEST_REDACTJOBS_ONLY=1`、
   `UYA_SELFTEST_REDACTBGN_ONLY=1`、`UYA_SELFTEST_RDELEG_ONLY=1`、
   `UYA_SELFTEST_MAXOUT_ONLY=1`、`UYA_SELFTEST_TITLE_ONLY=1` 全 rc=0
7. `make shot` 后 `git status --short docs/` 为空（快照与当前界面一致）
8. `grep -rn '1\.3\.2' README.md README.en.md RELEASE.md install.sh index.html
   docs/oschina-promo.md .github/workflows/release.yml` 复核：活引用全成
   1.4.0，只余历史 / 资产来源句
9. 任一条红 → 不打标。先看日志定位，再定是否重跑

## 5. 提交与打标口径

* 版本提交说明（R1）：
  `chore(release): 版本 1.3.2 → 1.4.0（VER_SEMVER / 自测 / 注释活引用同步）`
* 对外文档提交说明（R2）：
  `docs(release): 同步 v1.4.0 活引用（README/RELEASE/首页/安装脚本/工作流/推广稿）`
* 发版稿提交说明：
  `docs(release): 新增 1.4.0 发版设计与清单（1.3.2 → 1.4.0：出站脱敏/纯图标题/图片标记/max_tokens 自学习/脚注收口）`
* 合入 main：`merge: 发版 v1.4.0（1.3.2 → 1.4.0）`
* 打标（annotated）：

```bash
git tag -a v1.4.0 -m "uya-agent v1.4.0：出站请求体统一脱敏（出口E）、\
纯图标题、转录区图片标记、max_tokens 上限自学习重发、脚注只显示 cwd 末级目录"
```

* 推送：先核 `origin/main` 可快进（本机 `main` 领先 `origin/main`
  18 个提交，含本轮的 3 个合并），再 `git push origin main v1.4.0`。
  `.github/workflows/release.yml` 触发是 `on: push: tags: ['v*']` ——
  推 tag 即发版。
* 产物名必须是 `uya-agent-linux-x86_64`（`install.sh` 按
  `uya-agent-${ARCH}` 拼 URL）；Windows 段依赖 zig，本机有 zig 也可本地
  `make windows` 兜底；strip 步骤缺失时拒绝发布。

## 6. 发布后验证（三分钟）

```bash
# ① 装得上、跑得起来（干净机器 / 容器里跑）
curl -fsSL \
  https://raw.githubusercontent.com/uya-lang/uya-agent/main/install.sh | sh
uya-agent --version          # 逐字节 uya-agent 1.4.0
# ② release 里有产物与校验和，且对得上
gh release view v1.4.0
ws=$(mktemp -d); gh release download v1.4.0 -D "$ws"
(cd "$ws" && sha256sum -c SHA256SUMS)
ls -l "$ws/uya-agent-linux-x86_64"   # strip 后体积，用于更新首屏/README 的 v1.4.0 段
```

* ③ 离线能验的新面：`--version` 印 `uya-agent 1.4.0`；请求体出站脱敏可
  用 `UYA_SELFTEST_REDEGR_ONLY=1 ./build/uya-agent --selftest` 复现。
* ④ README 首屏图能显示（相对路径 `docs/tui-demo.png`，本轮 9060b68 已
  刷新）；仓根 `index.html` meta 是 `v1.4.0`。
* ⑤ 发布后按实测资产字节数更新 README / README.en / index.html /
  docs/oschina-promo.md 的 v1.4.0 体积句。
* 语言条照 `RELEASE.md` §3 口径核：`Uya` 还没进 linguist 的
  `languages.yml`（PR #8296 开着），`.uya` 不进统计是已知未生效，不作为
  发版判据，也别为此动 `.gitattributes`。

## 7. 边界与不做的事

* 只做 1.3.2 → 1.4.0；不碰无关分支；不 force push；不重写历史稿。
* 不发 npm / PyPI / Homebrew；不引 CDN；不发「还在红」的产物。
* 不伪造验证：本文档树没跑的门禁（构建 / selftest-fast / 干净 HOME /
  新面单轮 / --version 等）由固定验收工人跑完留回执，见 §8。

## 8. 验证状态（照实写）

### 8.1 本文档树实跑过什么、没跑什么

* 本文档的提交统计、文件 / 行号引用、历史句清单均走 `git log` /
  `git diff` / `grep -n` 现查；行宽按 Unicode 码点量过，正文最长行 ≤80。
* **没跑**：`make build`、`make selftest-fast`（含干净 HOME）、
  `make lint-size`、`make e2e-version`、`make shot`、升号后的 `--version`
  —— 这些由固定验收工人在合并后的树跑，回执不在本文档里，别引用本文档
  当回执。

### 8.2 与 1.3.2 那份 §8 的差别（一句话）

1.3.2 是 hotfix 收口；本轮核心是**出站请求体脱敏（出口E）**这一新防线，
  外加纯图标题、转录区图片标记、max_tokens 上限自学习重发与脚注收口；
  **未做任何新的线上请求**。
