# 发版 v1.3.0 设计 / 清单（1.2.0 → 1.3.0）

状态：本轮的文档活（只新增本文件）。版本号与活引用由**另一个工人在并行改**，
本文件只写清单与可执行判据，不动那些文件；发版门（§4）待固定验收工人在
生产者树跑完留回执。

发布清单见 [RELEASE.md](../RELEASE.md)；体例照
[release-1.2.0.md](release-1.2.0.md)。

## 1. 版本与进位理由

* 上一版 tag：`v1.2.0`（`git tag --sort=-creatordate | head -1`；打于
  2026-12-19）。本轮升 `v1.3.0`。
* 唯一版本定义：`src/foundation/verx.uya:38` 的 `VER_SEMVER`，本轮由
  `"1.2.0"` 升 `"1.3.0"`；`AGENT_VERSION` 保持空串（P114 起不随发版动）。
* 本轮的量（命令可复跑，别信本节的数字，自己跑一遍再签）：

  ```bash
  git log --oneline v1.2.0..HEAD | wc -l                      # 73
  git log --merges --oneline v1.2.0..HEAD | wc -l             # 40
  git log --no-merges --format='%s' v1.2.0..HEAD | sort -u | wc -l  # 33
  git log --format='%s' v1.2.0..HEAD | sed -E 's/^([a-z]+).*/\1/' \
      | sort | uniq -c | sort -rn
  ```

  73 个提交里 40 个是 `worker-finish` 的合并提交，标题沿用生产者那一条
  —— 同一标题出现 2–3 次是**重复计数**，不是重复内容；去重后 33 条实质
  改动。按 73 条标题前缀计：`fix` 32 / `docs` 19 / `feat` 12 / `tune` 5 /
  `test` 2 / `merge` 2 / `chore` 1。
* 判 **minor** 而非 major / patch 的三条判据：
  1. **有用户可见新能力**（所以不止 patch）：OpenCode V2 免费模型原生兼容
     与 Go→V2 自动改路、`--user-agent` / `UYA_AGENT_USER_AGENT`、`/status`
     的实发 `max_tokens` 行、TUI 输入行图片 chip、原生 TLS 1.3 + Bun 指纹。
  2. **无破坏性**（所以不是 major）：标题无 `!:` 前缀、`grep -ci breaking`
     对 `%s%n%b` 印 0、无 revert；`git diff v1.2.0..HEAD -- src/` 删掉的行里
     没有任何 `"--<flag>"` 字面量 —— 老开关一个没摘。
  3. **默认路径不变**：新行为要么按 env 开（`UYA_AGENT_OPENCODE_FREE`），
     要么只在「原来必吃 400」的组合上触发 —— P189 起是**反应式**的：base
     含 Go 前缀 + 网关真的回了那句 `isn't included in OpenCode Go`；
     compat 自动开只在 base 已含 `/inference/openai` + `*-free` 时发生
     （留在 Go 前缀不自动开）；离线判据的 G 腿专门钉默认模式回归（旧
     Session-Id 仍在、UA 不被覆盖、不发 opencode 头）。
* 断言：升号后 `./build/uya-agent --version` 必须逐字节印 `uya-agent 1.3.0`。

## 2. 本轮内容归纳（按域；标题取自 git log）

> 编号口径：本轮源码把 **P188** 用在「Go→V2 改路 + 兼容层自动开启」那批
> （`src/agent/ag_tools_schema.uya` 的改路段、`Makefile` 的 e2e 注释）。
> `switch_model` 也标 P188，那是 1.2.0 已发的另一件事，两者别混。
>
> **重号说明**：提交 `e5f3921` 与 `a3c6d12` 都用了 **P189** 这个标号，本文
> 里说的 P189 指「OpenCode 反应式改路」（§2.1），与更早那轮「goal 浮层」
> 用的 P189 **重号** —— 历史提交号不改，查号时请按提交号认。下一轮
> （body 字段对齐）用 **P205**。

### 2.1 OpenCode V2 免费模型（P187 / P188 / P189）

* 现场：官方 CLI 能用 `deepseek-v4.1-flash-free`，本仓那份 Go conf 打
  `/zen/go/v1` 必吃 400 `isn't included in OpenCode Go`。免费档只在 V2
  端点（`/inference/openai/v1`，context 200000 / output 32000），且网关按
  **客户端门槛**放行：Bun 的 TLS ClientHello（JA4）+ HTTP/1、官方头集、
  `<env>` 系统提示前缀、`stream: true`、官方时间编码的 `ses_` 会话 id；
  不合格一律 429 + `Retry-After`（当时读作「配额按**出口 IP**」—— 这一条
  已被 §4.8 的同分钟对照改判，见 §8）。
* 修法（P187）：原生 TLS 1.3 + Bun ClientHello/HTTP1 profile（总闸
  `UYA_AGENT_OPENCODE_FREE`，新模块 `uya/stdlib/lib/tls/ssl/{bunhello,
  hkdf13,record13,tls13}.uya`）、compat 头集与空 key 用 `Bearer public`、
  会话 id 改官方时间编码（`ses_` + 12 位小写 hex + 14 位 base62，同会话
  稳定、换会话重生成）。**单文件边界**：不依赖 Bun、不做外部桥接。
* 修法（P188 落地、P189 收窄）：**Go 目录 → V2 自动改路**只换 path 前缀
  （`/zen/go` 或 `/inference/go` → `/inference/openai`；host / 端口 /
  协议后缀一字不动）。P188 那版按「model 以 `-free` 结尾」**预先**改路，
  误伤了 Go 目录里唯一实测 200 pong 的 `subq-savant-1.4-free`（§11 那条
  零改动通路）：搬到 V2 又套上 compat，同一天它也 429。P189 改成
  **反应式** —— 只有请求在 Go 前缀上真收到 400、且错误体含 `isn't
  included in OpenCode Go` 时才换前缀重发，目录内的模型必须留在 Go。
  重发那一发走内部码 `STEP_RETRY_REROUTE`，`attempt -= 1` ⇒ **不占**
  `--api-retry-max` 的预算；每进程每 `(base, model)` 只改一次。
  `UYA_AGENT_OPENCODE_GO_KEEP=1` 一个字都不改（宁可吃 400 + 一句人话）；
  `UYA_AGENT_OPENCODE_FREE_ROUTE=1` 是离线判据的旁路（没有 400 现场时
  预置一次改路，Go 前缀与 `-free` 两条照旧必须成立）。落点：
  `src/agent/ag_oc_route.uya` 与 `src/agent/ag_request_stream.uya`
  的两个 arm 点（流式 / 非流式）。
* 修法（compat **自动开启**，P189 同步收窄）：只在「base 路径含
  `/inference/openai` + model 以 `-free` 结尾 + `UYA_AGENT_OPENCODE_FREE`
  没说过话」时开，留在 Go 前缀的请求不自动开。`--print-config` 的
  `opencode_free` 行区分 `env` 与 `auto: 已在 V2 端点 + *-free`；改路后
  那一发补齐 compat（官方头集、官方 UA 立刻重推给传输层、`<env>` 真进
  system）。正文 sid 与头 `x-opencode-session` 同源逐字节相同；free 模式
  responses 的系统条目 role 强制 `system`；400/429 三类已知错误各补一句
  可行动提示（含 429 的 `Retry-After` 等多久）；这三类提示从此都要先过
  `oc_hint_open` 那道门 —— 只在 `cfg.opencode_free` 为真、或 base 的 host
  含 `opencode.ai` 时才开口（判据是下面的 R / Q 两条腿，另见 §8）。
* 判据：`make e2e-opencode-free` —— 假网关落盘**请求原文**（不联网、不要
  真 key、`env -i` 隔掉继承的 `UYA_AGENT_*`）；腿数已从 7 条（A–G）一路扩到
  **20 条（A–T）**：H 反应式改路（流式）、M 反应式改路（非流式）、
  I 回归钉子（目录内 `-free` 必须留在 Go：改前红、改后绿）、
  J `GO_KEEP` 不许改路、K compat 自动开（V2 + `-free`）、
  L 每进程只改一次、N **官方字段集**（free chat 正文的顶层键集逐键等于
  官方 CLI v2.0.29 的抓包：恰好六个键、没有 `metadata` /
  `reasoning_effort`，`tools[].function.strict` 恒为 `false`）、
  O **429 文案**（点名网关回的 `error.type`、两种可能并列、不再出现
  排除性断言；另含「没有 Retry-After」与「非紧凑 JSON」两个子现场）、
  P **429 第四态**（错误体里既没有可认的名字、也抠不出 `error.type`
  ⇒ 不许编一个名字、不许谈原因，只报 `Retry-After` 给的窗口）、
  R **提示族的门（门外）**（非 free 且 host 不是 `opencode.ai` 时，第三方
  网关那发 429 一个字都不许多印 —— 钉的是 P205 遗留在三个调用点上的错，
  改前红）、Q **提示族的门（门内）**（只满足 host 时窗口与 `error.type`
  照印，但那两行不许出现「免费档」三字）、
  S **`MissingSessionID` 门内正腿（P206）**（Go 端点那条 400 的原文只有
  `message`、没有可认的错误名 ⇒ 旧触发面在门内也一个字不印，拿改前的
  树跑这条是红的；改后必须点名 `x-opencode-session` 并给出去哪儿开）、
  T **`MissingSessionID` 门外反腿（P206）**（同一发 400 落在非 free 且非
  `opencode.ai` host 时，与改前逐字一致地沉默，一字不多印）。

### 2.2 TLS 1.3 RSA-PSS 验签

* 现场：服务器的 CertificateVerify 用 RSA-PSS（0x0804）时验不过 —— PSS
  支路少做 `maskedDB XOR dbMask` 的反算，握手断在证书验证那一步。
* 修法：`uya/stdlib/lib/tls/crypto/rsa.uya` 补 XOR 反算与 MGF1 掩码、清掉
  调试代码；离线回归向量钉在 `src/selftest/st_tls_ca.uya` 腿 9 / 腿 10
  （RFC 8017 §9.1.2 固定向量 + 真实服务器 CV 串；篡改签名或摘要一字节
  **必须拒**）。
* 判据：`make selftest-fast` 的 `TLS` 轮（`tls-pin` + `tls-ca`）就覆盖。

### 2.3 上下文与输出上限（P198–P203）

* 现场三例：`session-6b247cc9` resume 后 `max_tokens` 塌到 16（估算把窗口
  钳空 → 空正文死锁）；`session-326154ad` 折完仍超窗（历史拟合漏计思考）；
  `session-70518738` 每步 `cannot build request` 且无限 `[turn-retry]` 自动
  续，`/compact` 自己也构不出来。
* 修法：P198 resume 播种上一发的**实测** usage、禁发被估算钳空的请求；
  P199 未配 `max_tokens` 时按窗口剩余自动定输出上限；P200 `/status` 显示
  上一发实发 `max_tokens` 与压力口径来源；P201 拟合与压力估算计入
  reasoning、认 400001 的 `exceed(s) the model context limit`、体内错误帧
  也走超窗并留 turn-retry 签名；P202 `agent_apply_dsh` 只在生效
  `(provider, model)` 仍是 DSH `agent-default-model` 时灌能力值，新增
  `agent_maxtokens_settle` 在换模型时重算；P203 `msg_request_bound` 按
  `jw_str_esc_len` 精确算转义膨胀（现场 4.19 倍），本地构请求失败记负哨兵
  状态（-1..-4）让同签名窄闸门落 3 次闸。
* 判据：`sess-clamp-resume` / `maxtokens` / `req-build-bounds` 三轮（另有
  `API_ONLY`、`MODEL_ONLY`、`SESS_ONLY` 快路）+ `st_ctxfit`（400001 与
  reasoning 拟合）+ `st_turn_retry::trbf_leg`（本地失败 3 次落闸、日志只
  1 条 `no-self-heal`）。

### 2.4 TUI 输入行图片 chip

* 现场：`ctrl+v` / `/paste` / `/image` 挂上待发图后，输入行只有一句 notice
  —— 图既看不见、也撤不掉（滚动模式与非 TUI 编辑器同样不加，见设计稿）。
* 修法：在光标处插一颗 `[img <8hex> x]`（`\x01 img <8hex> x \x02`，恰好
  16 字节 = 16 列；核心不变量「字节数 == 显示列数」，所以折行、光标行列、
  裁剪映射一处都不必改）；点 `×` / 退格 / Del / ctrl+w / ctrl+k 整颗删并
  撤图，提交时剥离，`/image clear` 同步清。
* 判据：`selftest[tui-imgchip]`（`src/selftest/tuis_imgchip.uya`）。

### 2.5 工人 TUI 乱码根治

* 现场：工人 TUI 里冒 U+FFFD —— 跨 read 块的半个 UTF-8 码点被拼坏、pane
  输出按字节裁剪正好切断字符、日志与预览没清洗。
* 修法：`emu_feed` 完整拼回跨块半码点（8 字节 / 16K 分片都验）、严格
  UTF-8 解码（代理项 / 过长编码 / 超界 → U+FFFD）、`ATAB_K_LOG` 正文与
  agents·tasks 预览过 canonical 清洗、`pane_write` 的 `PANE_OUT_MAX` 裁剪
  对齐字符边界。
* 判据：`tuis_bad_bytes` / `tuis_panein` 回归（`make tui-selftest`）。

### 2.6 X11 剪贴板粘图

* 现场：从 X11 应用复制大图粘不进来 —— 大图必走 INCR 增量传输，而分块全靠
  `PropertyNotify` 推进。
* 修法：事件掩码从 64（`PointerMotionMask`，等于没订阅）改成
  `PropertyChangeMask`、修 `PropertyNotify` 的读取偏移、补 TARGETS 协商与
  文本回退。
* 判据：新自测域 `src/selftest/st_clip_incr.uya`（202 行，INCR 分块与
  TARGETS/文本回退各钉一路）。

### 2.7 压缩阈值调参

* 现场：1M 窗口下按固定绝对线压得太勤（同轨迹压 8 次），摘要请求本身反而
  多烧 token。
* 修法（最终态）：增量线 = 上次压缩后的基线 + `floor(window × 50%)`
  （`cmp_growth_increment_permille = 500`）；窗口硬线 `× 0.8` 不变；只有
  窗口未知才退回固定 150k。中间那条 450‰/350‰ 的大窗口抬线已被这条取代。
* 判据：`st_stats_ctx.uya` 的断言 —— 1M 窗口 + 基线 100k 触发点 600k，
  旧触发点 200k / 300k / 450k 一律不压。

### 2.8 请求身份可配（P186）

* 现场：网关按 UA 落账号，用户没法把 UA 换成网关认的串。
* 修法：`--user-agent` / `UYA_AGENT_USER_AGENT`；CLI 压过 env；空串是显式
  指令 —— 压过 env 回到出厂身份 `uya-agent/<语义版本> (…)`。
* 判据：`make e2e-user-agent`（假网关落盘请求头**原文**）+
  `selftest[version]` 判据⑤、`selftest[web-childcfg]` 两条注入腿。

### 2.9 监工 prompt 与自测面

* 现场：监工 todo 里出现编造的 worker id（`[sub-014-selfhost]`），对不上
  真树里的工人；`doc-cover` 有 11 条注释缺口，`selftest-fast` 名义 19 域
  实际跑不满。
* 修法：prompt 强制用 `started` 通知里的真实 id（形如 `[sub-42]`）；补齐
  `httpc` / `ag_tools_schema` / `ag_title_prompt` / `st_clip_incr` 的前置
  注释。`FAST_ROUNDS` 现为 **19** 轮（`Makefile:596-597`）。
  ⚠ `RELEASE.md:14` 与 `README.md:156` 还写「17 个域」—— 那是过期数字，
  本轮以 Makefile 为准（发版时顺手提，别在本文档里改）。

## 3. 唯一版本定义与活引用联动清单

`src/foundation/verx.uya` 的 `VER_SEMVER` 是**真身**：它同时喂
`--version`、`User-Agent: uya-agent/<版本> (deepseek-harness-compatible)`
的身份段、`--dsh-web` 的 `host.describe.version`（见 `RELEASE.md` §0）。
其余全是引用：要改的活引用是 **11 个文件 / 34 处**（下表）。全仓
`grep -rn '1\.2\.0'` 另外命中的是上一版发版稿 `docs/release-1.2.0.md`
（29 处）、两份历史稿与本文档 —— 那些都不该动。

| 文件 | 要改的位置 | 漏改的代价 |
|---|---|---|
| `src/foundation/verx.uya` | `VER_SEMVER` 升 `1.3.0` + 由来注释 | 真身没改，全线仍 1.2.0 |
| `src/selftest/st_version.uya` | 写死的 `VER_WANT_*` 与 UA 串 | 版本自测当场红 |
| `src/selftest/st_mock_server.uya` | UA 字面量 `uya-agent/1.3.0` | 假网关的 UA 断言红 |
| `README.md` | `--version` 示例、版本段、选项表（4 处） | 用户照 README 找的是 1.2.0 那份产物 |
| `install.sh` | 头注释与报错提示的 `--version v1.3.0`（2 处） | 提示让人钉一个没发过的 tag → 404 |
| `index.html` | 首屏 meta 的 `v1.3.0`（1 处） | Pages 首屏版本号撒谎 |
| `.github/workflows/release.yml` | workflow_dispatch 的示例 tag | 手动发版时照抄旧号 |
| `docs/oschina-promo.md` | 「现在是 v1.3.0」 | 推广文案过期 |
| `RELEASE.md` | §0 核对命令、§2 打标与手工兜底示例（8 处） | 发布者复制出打旧 tag 的命令 |
| `DESIGN.md` | 人读行 `uya-agent 1.3.0`（§19.34 附近） | 设计稿与二进制不一致 |
| `src/agent/ag_tui_sessions.uya` | 脚注语义版本的示例注释 | 注释与现实不符（评审按撒谎算） |

**明确不改**的 1.2.0 / 旧号出现处：本文件引用的 `docs/release-1.2.0.md`、
`docs/tty-tab-close-design.md:6`（历史语气：「发版 v1.2.0 排在其后」）、
`docs/opencode-v2-free-tier.md:294`（那是当时被测二进制 `version 1.2.0` 的
实测记录，改掉等于造数据）、`drama_plugin/docs/DRAMA_DESIGN.md:436` 的
`"plugin_version": "1.1.0"`（插件自己的版本，与主程序无关）。

## 4. 发布门（可执行判据）

命令都在仓库根跑，全部离线；验收工人在生产者树跑完并留下逐条回执：

1. `make build STATIC=1` + `make link-audit` —— 真静态：无 `PT_INTERP` /
   无 `NEEDED`
2. `make selftest-fast` —— 19 个域各跑一轮（含 `e2e-version`）
3. 干净 HOME：`env -i PATH=/usr/bin:/bin HOME=$(mktemp -d) make selftest-fast`
   —— P113 的教训：夹具不许依赖宿主的 `~/.gitconfig` 或继承来的
   `UYA_AGENT_*`。若 `/usr/bin` 缺依赖，按 `RELEASE.md` 原意记录现场，
   不因此改判据
4. `make lint-size` rc=0
5. `make e2e-opencode-free` —— 本轮新能力的判据，20 条腿（A–T）要 **全
   PASS**。SKIP 不会让退出码变红，但 D/E 若仍 SKIP 就说明改路旁路
   `UYA_AGENT_OPENCODE_FREE_ROUTE=1` 没被实现接受 —— 那等于本轮的核心
   改动没落地，按不发处理；I 腿（目录内 `-free` 必须留在 Go）红 = P189
   的反应式判据被退回成 P188 的后缀预判，同样按不发处理；R 腿红 = 提示族的
   门没关上（对第三方 OpenAI 兼容网关说「免费档」），Q 腿红 = 门内还在
   非 free 模式下说「免费档」
6. `./build/uya-agent --version` 逐字节 `uya-agent 1.3.0`；`-V` 同输出；
   `--strict-dsh-config --dsh-home /nonexistent --version` 也同一串；
   `grep -n 'VER_SEMVER' src/foundation/verx.uya` 印 `1.3.0`
7. `make shot` 后 `git status --short docs/` 为空 —— 本轮动了 TUI（输入行
   chip、tabs、脚注），README 首屏那张图必须与新界面一致
8. `grep -rn '1\.2\.0'` 复核：§3 表里的活引用都成 `1.3.0`，只余 §3 末列的
   历史出现处
9. 任一条红 → 不打标。先看日志定位，再定是否重跑

## 5. 提交与打标口径

* 版本提交说明：`chore(release): 版本 1.2.0 → 1.3.0`（照 1.2.0 那轮的
  bdabb3a 格式：进位理由 + 改动文件清单）。实现工人改完留树里**不提交**，
  固定验收工人 `worker-finish` 合并时用此串。
* 监工把本设计 + 版本改动合入 `main`：`merge: 发版 v1.3.0（1.2.0 → 1.3.0）`。
* `verx.uya` 里 `1.3.0` 的由来注释，用下面同一句话概括。
* 打标（annotated；整条命令 78 码点，照 `docs/release-1.2.0.md` §3 的体例）：

```bash
git tag -a v1.3.0 -m "uya-agent v1.3.0：OpenCode 免费模型、RSA-PSS 验签、上下文上限、图片 chip"
```

* 推送：先核对 `origin/main` 是本地 `main` 的祖先（可快进），再
  `git push origin main v1.3.0`。`.github/workflows/release.yml` 的触发是
  `on: push: tags: ['v*']` —— 推 tag 即发版。
* **产物名必须是 `uya-agent-linux-x86_64`**：`install.sh:47,52` 按
  `uya-agent-${ARCH}` 拼下载地址，改名等于让所有 `curl | sh` 的用户拿 404。
  工作流同时生成 `SHA256SUMS`；Windows 段（`uya-agent-windows-x86_64.exe`）
  依赖 zig，本机没 zig 时是 `continue-on-error`，Linux 照发。

## 6. 发布后验证（三分钟）

```bash
# ① 装得上、跑得起来（干净机器 / 容器里跑）
curl -fsSL \
  https://raw.githubusercontent.com/uya-lang/uya-agent/main/install.sh | sh
uya-agent --version          # 逐字节 uya-agent 1.3.0
# ② release 里有产物与校验和，且对得上
gh release view v1.3.0
ws=$(mktemp -d); gh release download v1.3.0 -D "$ws"
(cd "$ws" && sha256sum -c SHA256SUMS)
```

* ③ README 首屏那张图能显示（相对路径 `docs/tui-demo.png`）；仓根
  `index.html` 的 meta 是 `v1.3.0`。
* 语言条那一段照 `RELEASE.md` §3 的口径核：`Uya` 还没进 linguist 的
  `languages.yml`（上游 PR #8296 开着），`.uya` 不进统计是**已知未生效**，
  不作为发版判据，也别为此动 `.gitattributes`。

## 7. 边界与不做的事

* 只做 1.2.0 → 1.3.0；不碰无关分支；不 force push；不把历史稿里的 1.2.0
  改写成 1.3.0（§3 末列的四处尤其别动）。
* **不发 npm / PyPI / Homebrew**：那三个生态各自要求引一个包管理器、一套
  构建脚本，而本仓卖的就是「不需要那三样」。要装就一个 curl。
* **不引 CDN**：`docs/` 里的图必须进仓（相对路径引用），否则离线自测与
  外网不通的环境都会看到碎图。
* **不发布「还在红」的产物**：发布门是 §4 那几条命令的回执，不是「我觉得
  没问题」。
* 本文档只新增 `docs/release-1.3.0.md` 一个文件：不写代码、不动 §3 表里
  的活引用（并行工人在改）、不动 `docs/opencode-v2-free-tier.md`。
  判据：本文档所在树的 `git status --short` 只有这一条 `??` 条目。

## 8. 验证状态（照实写）

* 已核实：§1 的提交统计、§3 的活引用文件与处数、§4 每条命令对应的
  Makefile 目标 / `RELEASE.md` 小节，都是本轮对着仓库现跑现查出来的。
* 离线判据：本文档所在树上**实跑过** `make e2e-opencode-free` —— 合计 20 条
  PASS 20 / SKIP 0 / FAIL 0（脚本 0.37 s，二进制是同棵树现编的；
  2026-12-21 14:38Z 在含 P206 的树（tip `2bcd68c`）上复测过这个数）。
  **compat 自动开启不再是没有离线判据的那一档**：P189 起一正一反两条腿 ——
  K = base 已在 `/inference/openai` + `*-free` ⇒ 自动开；I = 模型就在 Go
  目录里 ⇒ 必须留在 Go，不自动开、也不许改路（改前红、改后绿）。反应式
  改路本体由 H（流式）/ M（非流式 `--no-stream` 起路）钉，
  `UYA_AGENT_OPENCODE_GO_KEEP` 由 J 钉，「每进程每 `(base, model)` 只改
  一次」由 L 钉。P205 再加两条：N = free chat 正文的**顶层键集逐键等于
  官方 CLI v2.0.29 抓包**（六个键、无 `metadata` / `reasoning_effort`、
  `tools[].function.strict=false`），O = **429 文案**（点名网关回的
  `error.type`、两种可能并列、不再出现排除性断言，另含「没有 Retry-After」
  与「非紧凑 JSON 走名字兜底」两个子现场）。本轮再补三条腿：
  P = **429 第四态**（错误体里既无可认名字也锚不出 `error.type` ⇒ 不编名字、
  不谈原因，只报 `Retry-After` 现算的窗口；改前那一发连窗口都不印，而诱饵体
  会把无关的 `"type"` 印成 `error.type=WeirdThing` —— 改前红）；
  R = **提示族的门（门外）**，钉的是 P205 遗留在 `oc_err_hint` 三个调用点上
  的错（**不是**本轮引入）：那里原先一个门都没有，非 free 模式打第三方
  OpenAI 兼容网关、回 `{"error":{"type":"rate_limit_exceeded"}}` 时也会印
  「（免费档的 429 有两种可能…没被免费档放行」—— main 的 `45425bd` 实测
  同样复现；改后门外只剩 `HTTP 429` 与「重试预算已用尽」两行；
  Q = **门内但 free 为假**（host 伪成 `opencode.ai`）：窗口与 `error.type`
  照印，可那两行改成「opencode 网关的 429 / 没被网关放行」——「免费档」三个
  字从此只出现在 `cfg.opencode_free` 为真的措辞里。逐腿说明见
  `docs/opencode-v2-free-tier.md` §9.1。
  `tls-ca` 腿 9/10、`sess-clamp-resume`、`maxtokens`、`req-build-bounds`、
  `tui-imgchip` 都在自测树里。
* **未线上验证**：线上 200 **至今未由 uya-agent 达成**，而且旧结论已经作废 ——
  「P188 / P189 的复测仍待**出口 IP 的配额窗**」被 `11a5f5e` 记进
  `docs/opencode-v2-free-tier.md` §4.8 的**同分钟、同 key、同出口**对照证伪
  （官方 CLI 200 pong / uya 429），§4.9 的逐字节抓包 + MITM 腿再给反向证据
  （网关的错误本来就分桶，一律读成配额是错的）⇒ **阻塞点已改判为请求指纹**：
  TLS ClientHello 的 `0x11ec` / key_share、HTTP 头集与头序、body 字段集。
  后两档此后已落地并排除（body = P205，头集/头序/身份头 = P206，同分钟
  复照仍 429，见 `docs/opencode-v2-free-tier.md` §4.8 末与 §10 第 2 条）；
  线上 200 **至今未由 uya-agent 达成**。
  唯一可靠的判据是**同分钟对照官方 CLI 并比 `error.type`**（见
  `docs/opencode-v2-free-tier.md` §4.8 / §4.9 / §10）。当天实测的
  `Retry-After` 落在 3950 / 4016 / 4063 / 4276 / 4329 / 4387 / 4396 / 4442 s
  —— 八发八个不同的值，没有固定周期可等。不影响发版门：§4 里没有一条依赖
  真网关，全是离线判据。但 release notes 与推广文案**别写成「已线上验证」**。
* §4 的门禁（含 §3 的 11 个文件升号）由并行工人落地后，由固定验收工人在
  生产者树跑完留回执；本文档写就时那一步还没跑，别引用本文档当回执。
