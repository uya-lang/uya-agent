# 发版 v1.3.1 设计 / 清单（1.3.0 → 1.3.1）

状态：本轮的文档活（只新增本文件）。版本号与活引用由**另一个工人在并行改**，
`docs/opencode-v2-free-tier.md` 的计数同步也由另一人负责；本文件只写事实与
可执行判据，不动那些文件。发版门（§4）待固定验收工人在生产者树跑完留回执。

发布清单见 [RELEASE.md](../RELEASE.md)；体例照
[release-1.3.0.md](release-1.3.0.md)。

> **时刻口径**：线上时刻一律 **UTC**（照 `docs/opencode-v2-free-tier.md`
> §4.13 / §4.15 的原文），提交时间照 `git log` 输出的 +0800 —— 两者差 8 小时，
> 别混着读（上一版就为这个专门把秒级时刻降到分钟级，见 §2.9）。

> **提交号口径**：本轮每条实质改动在 `main` 上出现**两次**（生产者提交 +
> `worker-finish` 的合并提交，标题沿用前者）。本文一律引**首条**
> （first-parent）那个号：`git log --first-parent --oneline v1.3.0..HEAD`。

## 1. 版本与进位理由

* 上一版 tag：`v1.3.0`（打于 2026-12-21 15:10:04 +0800，`git log -1 v1.3.0`）。
  本轮升 `v1.3.1`。首条落地提交 `df51da2` 是 15:42 +0800 —— 距打标 32 分钟；
  最新一条 `05693ae` 是 2026-12-22 08:07 +0800。**整轮 16 小时 57 分，全部落在
  发布后 24 小时内**：这是一次 hotfix 发版，不是攒出来的一轮。
* 唯一版本定义：`src/foundation/verx.uya:40` 的 `VER_SEMVER`，本轮由
  `"1.3.0"` 升 `"1.3.1"`；`AGENT_VERSION` 保持空串（P114 起不随发版动）。
* 本轮的量（命令可复跑，别信本节的数字，自己跑一遍再签）：

  ```bash
  git log --oneline v1.3.0..HEAD | wc -l                        # 33
  git log --merges --oneline v1.3.0..HEAD | wc -l               # 17
  git log --first-parent --oneline v1.3.0..HEAD | wc -l         # 16
  git log --no-merges --format='%s' v1.3.0..HEAD | sort -u | wc -l  # 16
  git diff --shortstat v1.3.0..HEAD       # 28 files, +6455 / -1193
  ```

  33 个提交里 17 个是合并（16 条 `worker-finish` 进 main + 工人分支内部的
  `544da23`），标题沿用生产者那一条 —— 同一标题出现 2 次是**重复计数**，
  去重后 16 条实质改动。按首条前缀计：`docs` 6 / `fix` 5 / `feat` 1 /
  `opencode(P206)` 1 / `testdata` 1 / `release` 1 / `docs+注释` 1。
* 判 **patch** 而非 minor / major 的三条判据：
  1. **没有新的用户可见能力**（所以不止 minor）。这条**不是**按标题前缀说的
     —— `f92c857` 就写着 `feat`。它说的是：没有新命令、没有新界面、没有新协议；
     新增的三个 env（`UYA_AGENT_OPENCODE_ORG_ID` / `UYA_AGENT_OPENCODE_PROJECT` /
     `UYA_AGENT_OPENCODE_MANIFEST`）都是**可选**逃生门，未设置时的默认档正是
     本轮修好的形态。P209 那条 `feat` 的实质是**把 v1.3.0 自己承诺的「不砍能力」
     找回来**（§2.5）。
  2. **无破坏性**（所以不是 major）：标题里不含 `!`（`grep -c '!'` 对
     `--format='%s'` 印 **0**）；
     `git log --format='%s%n%b' v1.3.0..HEAD | grep -ci breaking` 印 **0**；
     `grep -ci revert` 印 **0**；`git diff v1.3.0..HEAD -- src/` 删掉的行里
     **没有任何** `"--<flag>"` 字面量（老开关一个没摘）；v1.3.0 那三个 env
     （`_FREE` / `_GO_KEEP` / `_FREE_ROUTE`）都还认，只是多了三个可选的；
     `--print-config` 只多印行（新增清单档位一行 + 身份头两行），改掉措辞的
     只有 `auto:` 那一档 —— 那是 §2.1 的判据换了，不是删了档位。
  3. **默认路径回到 v1.3.0 自己承诺的形状**：P189 之后 Go 目录里的模型留在
     Go（v1.3.0 的默认把它们搬走了 —— 那是**回归**，不是新语义）；P209 之后
     free 正文的默认仍是 uya 自己那张表（N 腿钉「没吃到 429 就不许换表」）；
     提示族的门让非 opencode 的网关逐字回到改前的沉默（R 腿钉逐字相等）。
* 断言：升号后 `./build/uya-agent --version` 必须逐字节印 `uya-agent 1.3.1`。

## 2. 本轮内容归纳（按域；标题取自 git log）

> **编号口径**：P189 反应式改路（`a3c6d12`）· P205 正文字段集（`1c17247`）·
> 提示族总门（`3432892`，没占新号）· P206 头序与身份（`3d2eb77`）·
> P204 worker cfg（`7a30b94`）· P208 入站映射 + P209 清单降级（同一发
> `f92c857`）· 自测面拆分（`aba70f0`）· 发布流水线补 strip（`df51da2`）·
> 429 时刻现算（`ebf1a1a`）。
>
> **重号 / 漂移说明**（沿用上一版的写法，查号请按提交号认）：`P189` 这个标号
> 在更早那轮还被「goal 浮层」用过一次；`P207` 与 `P208` 在不同注释里指的是同
> 一条清单通路（`ag_tools_schema.uya:189` 写「回到 P207 之前」、
> `ag_oc_route.uya:681` 写「P208 曾默认发官方 12 项」），而真正落 main 的形态
> 是 P209 且**默认不换表**。

### 2.1 P189：v1.3.0 的回归修复（`a3c6d12`，本轮最重要的一条）

* 现场：v1.3.0 的改路判据是「model 以 `-free` 结尾」**预先**换前缀，于是 Go
  目录里唯一实测 200 `pong` 的免费模型 `subq-savant-1.4-free`
  （`docs/opencode-v2-free-tier.md` §11 那条零改动通路）也被搬去 V2、并套上
  compat 头集 —— 搬过去那天它也跟着 429。这是**上一版引入的回归**。
* 修法（反应式）：默认**不动**用户的 base。只有请求在 Go 前缀上真收到 400、
  且错误体逐字含 `isn't included in OpenCode Go`（特征串在
  `src/agent/ag_oc_route.uya:439`）时，才把 path 前缀换成 `/inference/openai`
  重发一次 —— host / 端口 / 协议后缀一字不动。
* 记账：重发走内部码 `STEP_RETRY_REROUTE`（`ag_request_stream.uya:64`），
  step 循环里 `attempt = attempt - 1`（`:2769`）⇒ 这一发**不占**
  `--api-retry-max` 的预算（它是换腿再试，不是又失败一次）；每进程每
  `(base, model)` 只改一次（去重在 `oc_rr_arm` 里）。两个 arm 点：流式
  `:1467`、非流式 `:2422`。
* 两个 env：`UYA_AGENT_OPENCODE_GO_KEEP=1` 一个字节都不改（宁可吃那条 400 +
  一句人话，`ag_oc_route.uya:557`）；`UYA_AGENT_OPENCODE_FREE_ROUTE=1`
  **只是离线判据的旁路** —— 没有 400 现场时预置一次改路，让「换前缀」这个
  形状可验（`:620`）。
* compat **自动开启**同步收窄：只在「base 已在 V2 端点（路径含
  `/inference/openai`）+ model 以 `-free` 结尾 + `UYA_AGENT_OPENCODE_FREE`
  没说过话」时开；留在 Go 前缀的请求不自动开。`--print-config` 的 `auto:`
  那一档要点名是谁开的（`ag_config.uya:2079` 起）。
* 判据：H（流式反应式改路）/ M（非流式，钉 `agent_step_plain` 那个 arm 点）
  钉本体；**I 是回归钉子** —— 目录内的 `-free` 必须只发一发、路径留在
  `/zen/go/v1`、不印改路提示、不带兼容头，**改前红、改后绿**；J 钉 `GO_KEEP`；
  K 钉 compat 自动开的正腿；L 钉「每进程一次」；G 钉默认模式回归。
* 为什么放弃后缀预判：后缀是**用户的命名习惯**，不是网关的目录事实。只有网关
  的回话能区分「这个模型在不在 Go 目录」，误伤面因此从「所有 `-free`」收窄到
  「网关点名的那一发」。
* 顺带清账（`45425bd`）：删掉 P189 之后仍然留着的两处陈旧预判 ——
  `OCFS_AUTO` 的旧触发条件注释、`hc_bun` profile 开关的猜测式说明，
  并把 `docs/release-1.3.0.md` §8 的腿数跟修。

### 2.2 P205：free 正文对齐官方抓包的字段集（`1c17247`）

* 依据：官方 opencode CLI **v2.0.29** 主 POST 的正文顶层**恰好六个键** ——
  `model / messages / tools / stream / stream_options / max_completion_tokens`
  （判据常量 `OFFICIAL_CHAT_KEYS`，`testdata/oc_selftest_harness.py:143`）；
  禁键名单里 `metadata` / `reasoning_effort` / `max_tokens` / `temperature` /
  `store` 一个都不许出现；输出上限的**键名**是 `max_completion_tokens`。
* `tools[].function` 的键序钉到抓包字节：`name / description / parameters /
  strict`，且 `strict` 恒为 `false`、恒为该对象的**最后一个键**
  （`ag_tools_schema.uya:921` 起的注释指向 body+10148 起连续三处）。
* **推翻的正是 v1.3.0 自创的那条**：P188 把「正文 `metadata.session_id` 与会话头
  逐字节同源」写成了判据。官方正文里**根本没有** `metadata` 这个字段 —— 保留一个
  官方没有的键本身就是差异。于是 chat 侧改成钉「body **不许含 `metadata`**」
  （`assert_no_body_metadata`），会话身份从此**只走请求头**。
* 没有放松的部分：`ses_` + 12 位小写 hex + 14 位 base62 的形状、以及「四个会话头
  同值」的要求原样保留在**头**上（`assert_oc_headers` / `assert_sid_shape`，
  一个字节没松）。responses 侧**没有官方样本**，继续钉它**现状**
  （`client_metadata.session_id` 与头逐字节相同）—— 那是「钉形状不回归」，
  不是「官方这么发」的证据；这个已知缺口记在脚本文件末。
* 429 文案同一发里按同分钟实测重写：不再下「不是 uya 的请求构造问题」这种
  排除性结论，改为点名网关自己回的 `error.type`、两种可能并列（细节与它的
  遗留问题见 §2.3）。
* 判据：N 腿（顶层键集**逐键**等于抓包那六个 + 禁键缺席 + `strict:false` 在末）
  与 G 腿的反向半句（「P205 只许改 free 模式」—— 默认模式的键集被动了就地红）。

### 2.3 提示族的总门与三处错话（`3432892` / `ebf1a1a`）

* 现场一（P205 遗留，**不是本轮引入**）：`oc_err_hint` 的三个调用点原先
  **一个门都没有**。于是非 free 模式打 OpenRouter / DSH 这类第三方 OpenAI
  兼容网关、回包带 `{"error":{"type":"rate_limit_exceeded"}}` 时，也会印
  「（免费档的 429 有两种可能…没被免费档放行」—— 对不是 opencode 的提供方说
  「免费档」是指鹿为马。main 的 `45425bd` 实测同样复现。
* 现场二（旧启发式**编造** error.type）：诱饵体
  `{"type":"error","detail":{"type":"WeirdThing"},"error":"slow down"}`
  实测把 `WeirdThing` 当成网关的错误名印出去 —— 编一个错名字比不印更坏。
* 修法（门）：`oc_hint_open`（`ag_oc_route.uya:1259`）两条通路任一成立才开口 ——
  ① `cfg.opencode_free` 为真；② base 的 host 含 `opencode.ai`。**门外逐字回到
  改前行为**。唯一留在门**外**的是 400「不在 Go 目录」那一支：它的触发条件本身
  就是网关自报家门（P189 用的同一个信号），一起关掉会让 J 腿那句可行动报错消失。
* 修法（锚点收紧）：抠 `error.type` 改成锚定 `"error"` 这个键 **加上它的 `{`**
  （值必须是对象），取其后紧邻的第一处 `"type":"`；**先撞上 `}` 就放弃这一处**
  （type 不在这个对象里 ⇒ 不许往外捡同名键），扫不到就退回**兜底名单**
  （官方实测的两个分桶名：`FreeUsageLimitError` / `FreeLimitGoActiveError`）。
  剩下的边界照实说：若 error 对象在 type 之前先关掉一个嵌套子对象
  （`{"error":{"meta":{},"type":"X"}}`），这一支返回 false ⇒ **少说一句，
  不会说错**（`oc_errtype_into`）。
* 修法（第四态）：错误体里既没有可认的名字、也锚不出 `error.type` ⇒ **不编名字、
  不谈原因**，只报 `Retry-After` 给的窗口。
* 修法（时刻，`ebf1a1a`）：删掉写死的「UTC 00:00 左右重置」，重置时刻一律由
  `Retry-After` 现算（`oc_err_retry_utc`，`ag_oc_route.uya:942`）。依据是当天
  八发八个不同的值 —— 3950 / 4016 / 4063 / 4276 / 4329 / 4387 / 4396 / 4442 s，
  没有固定周期可等；文案里不许出现任何没被实测数据支撑的时刻。
* 判据：R（门外一个字都不多印，**改前红**）· Q（门内但 free 为假：窗口与
  `error.type` 照印，但那两行不许出现「免费档」三字）· P（第四态，含「无名体」
  与「无关 type 排前面」两个诱饵子现场）三条腿。

### 2.4 P206：头序、大小写与身份头（`3d2eb77`）

* 判据从「尾部三条 + 应用块有序」升级成**全头序逐条相等**：
  `OFFICIAL_HDR_ORDER`（`testdata/oc_selftest_harness.py:54`，15 项）照抄抓包 ——
  应用头块按头名 ASCII 升序（大写在前）+ 运行时尾段
  `Connection → Accept → Host → Content-Length`。
* 四件新事实：① 官方会话头是**全小写** `x-session-id`，大写那份不许再发
  （抓包里没有；两条同发等于让网关看到重复身份）；② `Accept: */*` 且落在
  **运行时尾段** —— 由 `src/net/httpc.uya:2763` 的 bun 分支补，agent 侧不发；
  ③ 每发带 `b3`（zipkin 单头四段形）与 `traceparent`（W3C 形），同一发内两条
  **共用 trace 与 span**，值不许是常量（trace id 会话级复用、换会话重生成）；
  ④ 身份头只走 env。
* 身份头的纪律：`x-opencode-org-id` 只在 `UYA_AGENT_OPENCODE_ORG_ID` 配了才发；
  `x-opencode-project` 配了 `UYA_AGENT_OPENCODE_PROJECT` 才用真 hash，否则维持
  `global`。**未设置时不发，绝不硬编码账号值**；`--print-config` 的回显
  **截断到 16 字节**（org id / project hash 是账号标识，与 token 同档处理）。
  离线判据用的是写明给读者的假占位串（`org_P206FAKE…`，harness `:152`），
  仓库里不存在任何真账号值。
* `MissingSessionID` 的触发面放宽：Go 端点那条 400 的原文**只有 `message`**、
  里面没有 `MissingSessionID` 这个串（docs §4.7）⇒ 只认错误名的旧判据在门内
  也一个字不印。改成「错误名 **或** 那句 message 原文」，**门照旧**。
* 判据：S（门内正腿：拿改前的 main 跑这条是红的；改后必须点名
  `x-opencode-session` 并给出去哪儿开）· T（门外反腿：与改前逐字一致地沉默）·
  A 腿带 identity 现场，而 B/C/D/E 不配 ⇒ 同一份判据钉住「未配置时与改前逐字
  相同」。
* 照实记（`844843a`）：docs §4.8 / §9.2 / §10 明确写下「P206 头序对齐后**没有**
  换桶、同分钟复照仍 429」—— 别把「对齐头序」读成放行条件（放行口径的来龙去脉
  见 §2.9 与 §8.2）。

### 2.5 P209：默认保住工具表，429 才换官方清单（`f92c857`）

* 提交标题只写 P209，P208 的**入站映射**在同一发里落（`ag_request_stream.uya:279`
  起）：只碰 12 个官方名，其余（uya 原生名、`mcp__…`）原样透传；7 个与 uya
  重名的不改名、只在官方键在场时重建参数；换名的是 `shell`→`bash`、
  `question`→`ask_user_question`、`websearch`/`webfetch`→`web_search`
  （`webfetch.url` 塞进 `queries`，是**有意的降级**）；参数口径
  `path`↔`file_path`、`oldString`↔`old_string`、`cwd`↔`workdir`；
  只有 `execute` 本仓无对应实现 ⇒ 回一句点名它的可读 error，不崩、不静默吞。
* **默认档**：free + chat 照旧发 uya 自己那张 **32 项**表（名字与顺序等于
  `src/selftest/st_prompt_budget.uya:41` 的 `PBM_TOOL_NAMES`；抓包对照里这一段的
  长度是 14447 B）—— 正文因此与 main 同形。为什么不默认切清单：换表的代价是
  25 项 uya 工具 + 全部 MCP 插件工具对模型不可见，**宁可白吃一发 429**
  也不默认砍能力。
* **反应式降级**：首遇 429 才整段换成内嵌的官方 **12 项**清单、**重试同一发**。
  资产 `src/agent/assets/opencode_free_tools.json` 是抓包 `"tools":` 之后那个数组的
  **原文切片**：13534 B、sha256 前 8 位 `3d58a37a`（本机 `stat` / `sha256sum`
  实算），走 `@embed` 编译期内嵌 + `OC_FREE_TOOLS_BYTES` 常量钉漂移 ——
  发的过程中不 parse、不转义、不排序、不补 `strict`。
* 五条门槛缺一不可（`oc_down_should_retry`）：① 状态码 429；② 只有 chat 有
  这份清单（responses 无官方样本，不动）；③ 逃生门没关（`=0` ⇒ 完全不降级）；
  ④ 门内且这个 `(base, model)` 还没降过级；⑤ 刚才那一发用的**不是**官方清单 ——
  已经用了还 429，那是配额窗或别的原因，再换一次没有出路，交给既有的 429 文案
  （**不许原地抖动**）。
* 降级那道门比提示族总门**更窄**（`oc_down_gate_open`，`ag_oc_route.uya:758`）：
  要 `cfg.opencode_free` 且（host 含 `opencode.ai` **或**这一发实际落在 V2 端点）。
  第三方网关两条都不成立 ⇒ **永不降级** —— R/Q 钉的是「门外不多印话」，
  AA 钉的是「门外不多发请求」。
* 记账与提示：重发走 `STEP_RETRY_DOWNGRADE`（`ag_request_stream.uya:76`），
  step 循环里 `attempt = attempt - 1`（`:2781`）⇒ **不占** `--api-retry-max`；
  每进程每 `(base, model)` 一次；那一行人话必须点名两个逃生门取值，末尾复用
  `--print-config` 那份措辞（同一句话两处各写一遍迟早写岔）。
* 开关与回显：`UYA_AGENT_OPENCODE_MANIFEST` 未设 = 默认档（32 项首试、429 才
  降级）、`=1` = 跳过那发必然的 429 首试、`=0` = 永不降级；`--print-config` 的
  `opencode_tools_manifest` 行有四态 —— default / forced / off / 已降级
  （`ag_config.uya:2106` 起）。⚠ 第四档只有在**已降过级的活进程**里才为真：
  `--print-config` 是早退路径（发不出请求），自己永远显示前三档。
* 判据：N（默认档：键集等于抓包六键 **且** tools 仍是 32 项）· X（降级主链：
  恰好 2 发，第二发 tools 段**逐字节**等于内嵌资产、段外逐字节相同、
  `--api-retry-max 0` 下仍拿到 200 正文 —— 这本身就证明重发不占失败预算）·
  Y（每进程一次：3 发里只有第 1 发是 32 项，假网关只回了 1 发 429，提示只印
  一次）· Z（forced）· U（off 档）· AA（门控）· V / W（入站映射与兜底）。

### 2.6 P204：worker cfg 副本不再污染父进程（`7a30b94`）

* 现场：派发带 `profile=` 的子代理时，worker 配置是在**父进程内**克隆的，
  而 `agent_model_apply` / `agent_effort_apply` 的收口**无条件**调
  `agent_model_refresh_ui(cfg)`，它直接写 TUI 的全局状态 —— 于是父进程信息行的
  「模型 · 提供方 · 强度」在会话中途自己变了，用户没敲过 `/model`。同一类污染
  还有第二处：`agent_model_log` 往父进程的 `g_sess` 追加 `session/model` 事件、
  改写会话索引里的 model，`/sessions` 跟着显示错的模型。
* 修法（最小收口）：`Config` 加 `worker_cfg` 标记（`ag_config.uya`），
  `deleg_clone_cfg()` 里置真 —— 它是所有父进程内 worker cfg 副本的唯一漏斗，
  而 apply 发生在克隆**之后**，标记已就位；refresh_ui 与 log 两处见到标记就
  整段跳过。
* 判据：`selftest[tasks]` 轮（`src/selftest/st_tasks_ws.uya:2904` 断言克隆体
  带标记、父进程状态不动）；根因与修复设计整篇记在
  `docs/fix-worker-profile-ui-pollution.md`。

### 2.7 发布产物：strip 进流水线（`df51da2`）

* 现场：v1.3.0 的发布资产是 **10,580,944 B（未 strip）**，而首屏与 README 写的
  是 8.92 MB —— `RELEASE.md` §2.1 的手工路径一直有 `strip --strip-all`，
  工作流里没有，「首屏不许撒谎」就是被这个缺口撞掉的。
* 修法：`.github/workflows/release.yml` 的 linux 作业补这一步（`:47` 起的注释
  写了来历）—— runner 上**没有 `strip` 就拒绝发布**，不静默出未 strip 的产物；
  strip 之后对**最终**产物再核一遍静态性（`PT_INTERP` / `NEEDED` 两个计数
  仍须为 0，publish 有 `needs.linux.result == 'success'` 这道闸）。
* 体积口径：对外写数字一律按 strip **后**说，并带上未 strip 的那份 —— 发布产物
  大小随 runner 工具链浮动，只报一个小数会被打脸。本机实测
  8,924,232 → 8,050,560 B（`--tui-demo` 验过能跑）。
* 对 1.3.1 的意义：这是本轮唯一**用户可量化**的变化（下载体积小了约四分之一），
  其余十二条改动修的都是「说错话」或「走错路」。

### 2.8 自测面：判据 20 → 27 条，脚本拆分（`aba70f0`）

* 腿数：v1.3.0 发出去时是 **20 条（A–T）**。本轮加 7 条 —— U（off 档）·
  V（入站映射）· W（兜底）· X（降级主链）· Y（每进程一次）· Z（forced）·
  **AA**（门外绝不降级）—— 合计 **27 条（A–Z + AA）**。逐条说明的唯一真值是
  `testdata/opencode_native_selftest.py` 文件头的场景表，别抄本节。
* 为什么拆：P209 加腿把那个文件推到 **2315 行**，越过 AGENTS.md 的 2000 硬线。
  本轮按 CODING.md §1.3 的口径**只搬移、不重写**：入口 **459 行**（路径与调用
  方式不变，`Makefile` 一行没改）+ `testdata/oc_selftest_harness.py` **980 行**
  （假网关、报文组装与落盘、被 ≥2 条腿共用的 `assert_*` 家族、env 组装）+
  `testdata/oc_selftest_legs.py` **964 行**（27 条腿的 `run_*_leg()` 与只服务
  单族的断言）。三份各 ≤2000。
* 等价性（**本文档树实跑**，不引用别人的数）：拆前 / 拆后顶层函数各 **66** 个、
  含嵌套各 **74** 处 `def`、`assert_*` 调用点各 **41** 处；66 个顶层函数的函数体
  `ast.dump` 比对**逐字节一致（0 处差异）** —— 搬移没夹带改写。
* 记账（`CODING.md` §1.3）：一是这条 .py 的越线史（main 上 1754 行 → 2315 行），
  二是一个**盲区** —— `scripts/lint_size.py` 只在两处认 `.uya`（`:275` 未跟踪
  新文件、`:299` `collect_targets` 且只走 `src/`），所以 `testdata/*.py`
  （同理 `docs/*.md`）长过 2000 行时 `make lint-size` / `lint-size-all` 照旧报
  「通过」、退出码 0，这类越线只能靠人肉 `wc -l` 发现。要不要把检查面扩到
  `.py` / `testdata/` 是另一个决定，本轮没动 `scripts/` 与 `Makefile`。
* 同一条盲区下的另一处存量（照实记，本轮没拆）：`docs/opencode-v2-free-tier.md`
  从 v1.3.0 的 828 行长到 **2107 行**，也过了线。

### 2.9 文档侧的改判（6 条，全是「把话说准」）

* `11a5f5e`：**证伪「出口 IP 配额论」** —— 同分钟、同 key、同出口，官方 CLI
  200 `pong` / uya 429；阻塞点改判为**请求指纹**，§4.8 / §4.9 记下官方逐字节
  抓包与 MITM 腿的反向证据。
* `65ab90b`：新增 §4.10，记 ClientHello 里 `0x11ec` 的三个现场与 HRR 脆弱点。
* `2bcd68c`：§4.10 / §10 的秒级时刻降到**分钟级**（落盘时间不可当证据），
  并把 429 总门的归因改对 —— P / Q / R 三条腿属 `165c081`/`3432892`，不是 P205。
* `eca1350`：§4.11–§4.14 门槛收敛 —— 当时的读法是「换桶项与放行项都是整份
  12 项」（`tools` 当门），并把「TLS 栈差分 / ML-KEM」降为**不必做**；
  前半句下一轮被 `05693ae` 收窄（见下）。
* `844843a`：`ag_oc_route.uya` 注释里的 trace / span id **改占位**（真实 trace 值
  不许进仓库）；离线判据计数跟到 20 条并补 S / T；§4.10 的 req.bin 算式补
  CRLFCRLF；§4.8 / §9.2 / §10 如实记 P206 未换桶。
* `05693ae`：**把「tools = 放行门」降级为「清单定归桶、额度定放行」**，记入
  23:42Z 默认档那一发 200（新增 §4.15），§4.13 标注 gate-off 对照仍欠，
  注释里的 uya 工具数 22→25（`ag_oc_route.uya`、`ag_tools_schema.uya` 各一行）。
  这是本轮线上口径的**定稿**，§8.2 照它写。

## 3. 唯一版本定义与活引用联动清单

`src/foundation/verx.uya` 的 `VER_SEMVER` 是**真身**：它同时喂 `--version`、
`User-Agent: uya-agent/<版本> (deepseek-harness-compatible)` 的身份段、
`--dsh-web` 的 `host.describe.version`（见 `RELEASE.md` §0）。其余全是引用。
下表按**本文档树的 `grep -n '1\.3\.0'` 实跑结果**列必改的 **11 个文件**：

| 文件 | 要改的位置 | 漏改的代价 |
|---|---|---|
| `src/foundation/verx.uya` | `:40` `VER_SEMVER` → `1.3.1` | 真身没改，全线仍 1.3.0 |
| `src/selftest/st_version.uya` | `:31` `:32` `:127` 写死的串 | 版本自测当场红 |
| `src/selftest/st_mock_server.uya` | `:13` UA 字面量 | 假网关的 UA 断言红 |
| `README.md` | `:28` `:124` `:132` `:297`（4 处） | 用户照 README 找的是 1.3.0 那份产物 |
| `install.sh` | `:6` `:156` 的 `--version v1.3.1`（2 处） | 提示让人钉一个没发过的 tag → 404 |
| `index.html` | `:24` 首屏 meta（1 处） | Pages 首屏版本号撒谎 |
| `.github/workflows/release.yml` | `:16` 手动发版的示例 tag | 照抄旧号打旧 tag |
| `docs/oschina-promo.md` | `:178`「现在是 v1.3.0」 | 推广文案过期 |
| `RELEASE.md` | `:20 :24 :25 :28 :85 :87 :108 :109`（8 处） | 发布者复制出打旧 tag 的命令 |
| `DESIGN.md` | `:12015` 人读行 `uya-agent 1.3.0` | 设计稿与二进制不一致 |
| `src/agent/ag_tui_sessions.uya` | `:143` 脚注语义版本的示例注释 | 注释与现实不符（评审按撒谎算） |

⚠ **口径差**：并行工人那份清单是 9 个文件，本文 grep 出来是 **11 个** —— 差的
两个是 `RELEASE.md`（8 处：§0 的核对命令 + §2 的打标与手工兜底示例）与
`src/agent/ag_tui_sessions.uya:143`。漏 `RELEASE.md` 的代价不是难看与否：
发布者会照着它复制出打 `v1.3.0` 的命令。升号请**带上这两个文件**。

`verx.uya` 那一处**不只是改常量**：`:30` 与 `:37-39` 的「由来注释」要补 1.3.1 的
理由（按 §1 那三条判据说清「发布后 24 小时内的 hotfix」），而 `:6 :48 :51 :56 :82`
里那些「印出来长这样」的示例串跟着新号走 —— 留着旧号就是注释撒谎。

**明确不改**（那些是在陈述 1.3.0 的事实，改成 1.3.1 等于造数据）：

| 位置 | 为什么不动 |
|---|---|
| `README.md:71`、`README.en.md:45` | 记的是 v1.3.0 资产未 strip 的实测 10,580,944 B |
| `index.html:46`、`release.yml:48`、`oschina-promo.md:51` | 同一事实的其它落点（§2.7） |
| `RELEASE.md:104` | 同上：那条注释解释的就是「漏了 strip」这个缺口 |
| `src/agent/ag_config.uya:520` | 「v1.3.0 的回归，判据腿 I」是**归因**，不是版本号 |
| `docs/opencode-v2-free-tier.md:469`、`:1990` | 被测二进制 version 的实测记录与该轮判读 |
| `docs/release-1.3.0.md`（25 处） | 上一版发版稿，整篇是历史 |
| `drama_plugin/docs/DRAMA_DESIGN.md:436` | 插件自己的 `plugin_version`，与主程序无关 |

产物体积的口径在升号后要跟着 **1.3.1 的实测**走：`index.html:24`（必改表里的
那一行）说的是「当前发布产物」；`README.md:71` 现在记的是 1.3.0 资产的实测，
1.3.1 资产出来后补/改那一行时按**新资产**写（strip 后与未 strip 两个数都报，
见 §2.7）—— 别把 1.3.0 的两个数直接抄成 1.3.1 的，也别在产物没落地前先改文案。

## 4. 发布门（可执行判据）

命令都在仓库根跑，全部离线；验收工人在生产者树跑完并留下逐条回执：

1. `make build STATIC=1` + `make link-audit` —— 真静态：无 `PT_INTERP` /
   无 `NEEDED`
2. `make selftest-fast` —— `FAST_ROUNDS` 现为 **19** 轮（`Makefile:596-597`）。
   ⚠ `RELEASE.md:14` 还写「17 个域」—— 那是 1.3.0 轮就记过的过期数字，本轮
   仍未改；以 Makefile 为准，**别在本文档里顺手改**（动 `RELEASE.md` 的人同批
   处理 §3 的活引用）
3. 干净 HOME：`env -i PATH=/usr/bin:/bin HOME=$(mktemp -d) make selftest-fast`
   —— P113 的教训：夹具不许依赖宿主的 `~/.gitconfig` 或继承来的 `UYA_AGENT_*`。
   本轮**尤其**要看这一条：`_ORG_ID` / `_PROJECT` / `_MANIFEST` 三个新 env 一旦
   被宿主继承，A–E 与 N / X / Z 的「默认档」断言就不是默认档了（e2e 目标自己
   已经 `env -i`，但 `selftest-fast` 那一层没有）
4. `make lint-size` rc=0 —— 但要知道它**看不见** `docs/*.md` 与 `testdata/*.py`
   （§2.8 的盲区），所以本文档的行宽与行数是作者按码点自己量的，见 §8.1 末条
5. `make e2e-opencode-free` —— 本轮的**主判据**：27 条腿（A–Z + AA）要**全 PASS**。
   SKIP 不会让退出码变红，但 D/E 若仍 SKIP 就说明 P189 的旁路
   `UYA_AGENT_OPENCODE_FREE_ROUTE=1` 没被实现接受 —— 那等于核心改动没落地，
   按不发处理；I 腿红 = 反应式判据被退回成后缀预判；R 腿红 = 提示族的门没关上
   （还在对第三方网关说「免费档」）；X 腿红 = P209 的降级主链断；Y 腿红 =
   每进程一次的状态机丢了；AA 腿红 = 门外多发了请求（对第三方网关的新回归）
6. `./build/uya-agent --version` 逐字节 `uya-agent 1.3.1`；`-V` 同输出；
   `--strict-dsh-config --dsh-home /nonexistent --version` 也同一串；
   `grep -n 'VER_SEMVER' src/foundation/verx.uya` 印 `1.3.1`
7. `make shot` 后 `git status --short docs/` 为空 —— 本轮动了 TUI 的状态守卫
   （P204），**显示形态**不该变；有 diff 就是顺手改了界面，README 首屏那张图
   在撒谎
8. `grep -rn '1\.3\.0'` 复核：§3 表里的活引用都成 `1.3.1`，只余 §3 末列的
   历史出现处
9. 任一条红 → 不打标。先看日志定位，再定是否重跑

## 5. 提交与打标口径

* 版本提交说明：`chore(release): 版本 1.3.0 → 1.3.1`（照 1.2.0 / 1.3.0 两轮的
  格式：进位理由 + 改动文件清单）。实现工人改完留树里**不提交**，固定验收工人
  `worker-finish` 合并时用此串。
* 监工把本设计 + 版本改动合入 `main`：`merge: 发版 v1.3.1（1.3.0 → 1.3.1）`。
* `verx.uya` 里 `1.3.1` 的由来注释，用下面那一句打标语概括。
* 打标（annotated；整条命令 **76** 码点，照 `docs/release-1.3.0.md` §5 的体例）：

```bash
git tag -a v1.3.1 -m "uya-agent v1.3.1：P189 回归修复、free 正文/头序对齐抓包、默认保 32 项工具表"
```

* 推送：先核对 `origin/main` 是本地 `main` 的祖先（可快进），再
  `git push origin main v1.3.1`。`.github/workflows/release.yml` 的触发是
  `on: push: tags: ['v*']` —— 推 tag 即发版。
* **产物名必须是 `uya-agent-linux-x86_64`**：`install.sh:47,52` 按
  `uya-agent-${ARCH}` 拼下载地址，改名等于让所有 `curl | sh` 的用户拿 404。
  Windows 段依赖 zig，本机没 zig 时是 `continue-on-error`，Linux 照发。
* **1.3.1 是第一个走 strip 流水线的版本**（§2.7）：发布后 `gh release view`
  里那个资产应当落在 8.05 MB 一档；若又是个 10 MB 级的数，说明那一步没生效，
  按发版事故处理 —— 先修流水线，再谈首屏写什么数字。

## 6. 发布后验证（三分钟）

```bash
# ① 装得上、跑得起来（干净机器 / 容器里跑）
curl -fsSL \
  https://raw.githubusercontent.com/uya-lang/uya-agent/main/install.sh | sh
uya-agent --version          # 逐字节 uya-agent 1.3.1
# ② release 里有产物与校验和，且对得上
gh release view v1.3.1
ws=$(mktemp -d); gh release download v1.3.1 -D "$ws"
(cd "$ws" && sha256sum -c SHA256SUMS)
ls -l "$ws/uya-agent-linux-x86_64"   # strip 生效 = 8 MB 量级（§5 末条）
```

* ③ 两条**离线**能验的新面（不需要任何线上请求）：
  `uya-agent --print-config | grep -E 'opencode_(free|tools_manifest)'` 应印出
  两行（§2.4 的兼容开关 + §2.5 的清单档位），未设 env 时印
  `opencode_tools_manifest = default (source: 未设置)`；
  UA 的身份段与 `--version` 同源（`selftest[version]` 判据②，
  `st_version.uya:70`）。
* ④ README 首屏那张图能显示（相对路径 `docs/tui-demo.png`）；仓根 `index.html`
  的 meta 是 `v1.3.1`。
* 语言条那段照 `RELEASE.md` §3 的口径核：`Uya` 还没进 linguist 的
  `languages.yml`（上游 PR #8296 开着），`.uya` 不进统计是**已知未生效**，
  不作为发版判据，也别为此动 `.gitattributes`。

## 7. 边界与不做的事

* 只做 1.3.0 → 1.3.1；不碰无关分支；不 force push；不把历史稿里的 1.3.0 改写
  成 1.3.1（§3「明确不改」那一栏尤其别动）。
* **不发 npm / PyPI / Homebrew**：那三个生态各自要求引一个包管理器、一套构建
  脚本，而本仓卖的就是「不需要那三样」。要装就一个 curl。
* **不引 CDN**：`docs/` 里的图必须进仓（相对路径引用），否则离线自测与外网
  不通的环境都会看到碎图。
* **不发布「还在红」的产物**：发布门是 §4 那几条命令的回执，不是「我觉得
  没问题」。
* **不打任何线上请求**：本文档写就的这一轮，`opencode.ai` 一个字节都没发；
  §8.2 的线上结论**全部**引自 `docs/opencode-v2-free-tier.md` §4.13 / §4.15 /
  §9.2 的既有取证记录。要补 §8.2 那条未闭的 gate-off 对照，得自己重新走一遍
  取证纪律（脱敏、每轮发数预算、同分钟对照），不在本轮范围。
* 本文档只新增 `docs/release-1.3.1.md` 一个文件：不写代码、不动 §3 表里的
  活引用（并行工人在改）、不动 `docs/opencode-v2-free-tier.md`（另有其人在
  同步计数）。判据：本文档所在树的 `git status --short` 只有这一条 `??` 条目。

## 8. 验证状态（照实写）

### 8.1 本文档树实跑过什么、没跑什么

* §1 / §2 / §3 的每个数字都是现跑现查的：提交统计走 `git log`，行号与字面量
  走读盘 `grep -n`，资产字节数与散列走 `stat` / `sha256sum`，脚本拆分的等价性
  走 `ast` 比对（§2.8），线上结论走 `docs/opencode-v2-free-tier.md` 原文。
* `make build` + `make link-audit`：通过。本文档树的产物 8,974,144 B（未 strip），
  无 `PT_INTERP`、无 `NEEDED` —— 这是**本机树**的数，不是发布资产。
* `make e2e-opencode-free`：**合计 27 条 —— PASS 27 / SKIP 0 / FAIL 0，0.53 s**
  （二进制同树现编）。D/E 不是 SKIP ⇒ P189 的旁路被实现接受；
  I / R / Q / P / S / T / N / U / V / W / X / Y / Z / AA 全绿。
* `make lint-size` rc=0；`make doc-cover` rc=0（275 个构建文件 / 6599 个函数
  声明，缺注释 0 个）。
* 本文档自身：行宽按 **Unicode 码点**逐行量过（与 `lint_size.py` 同口径，
  中文算 1），最长一行 ≤ 80；文件行数 ≤ 2000。`make lint-size` 看不见 `.md`
  （§2.8 的盲区），所以这一条是作者实测量出来的，**不是**门禁给的。
* **没跑**：`make selftest-fast`（含干净 HOME 那一条）、`make shot`、升号之后
  的 `--version` 断言。它们要等并行工人把 §3 的活引用升完，由固定验收工人在
  生产者树跑完留回执 —— **别引用本文档当那份回执**。
* 脱敏自查：本文档不出现任何 key / org id / project hash / 真实 trace 值；
  要指那些字段时写 `<redacted:key:51>` / `<redacted:org30>` / `<redacted:proj40>`
  （沿用 docs §4.12 的记法）。仓库侧同一条纪律见 §2.9 的 `844843a`。

### 8.2 线上结论（照实，措辞要精确）

全部引自既有取证记录，本文档没有新数据。

* **2026-12-21 15:22:38Z**：uya **自研栈** + 官方 **12 项** tools 原文 →
  **HTTP 200、stdout 逐字 `pong`**（docs §4.13，15:22:33.579Z → 15:22:38.985Z）。
  限定条件：这一发靠**临时 env 开关**换清单，当时那套开关与资产**只在另一棵
  未提交的 worker 树** ⇒ 它是**诊断通路**，不是当时可用的功能（正式形态是
  P209，落 `f92c857`）。同轮**没有**同分钟 gate-off 对照：发数预算 1/2，
  守卫是「非 429 即停」。
  归因纪律：把当天所有 429 的「时刻 + `Retry-After`」列出来，网关自报**最早
  结束**的窗口是 **15:53:49Z**，而 200 落在 15:22:38Z —— **早 31 分钟** ⇒ 这发
  **不可归因**于「配额窗自己开了」；那一轮唯一被改的维度是 `body.tools`。
* **2026-12-21 23:42:03–05Z**：**main（含 P209）的默认档** —— 完整 32 项表、
  不设任何 `UYA_AGENT_OPENCODE_MANIFEST` —— 在真网关 **HTTP 200、`pong`（4 B）、
  rc=0**，恰好 **1 发**，**没有触发降级**（docs §4.15；取证目录的 stderr 里
  `免费` / `清单` / `429` 三个 `grep -c` 都是 0）。
  ⇒ 这是「**要发版的那份报文**在真网关上、当发可用」的唯一一发实证。
  **限定条件必须一起抄**：默认档不是每次都有额度 —— **同一张 32 项表**当天
  14:42:49Z 吃的是 429 `FreeUsageLimitError`（`Retry-After=3743`），配额回来时
  它照样回 429。**不许**据此写「free 档已可用 / 已解决」。
* **归因定稿**（`05693ae`）：**`tools` 决定请求归到哪个配额桶，桶内当时有没有
  额度决定 200 还是 429** —— 所以清单对齐既**非必要**（23:42Z 的 32 项直接
  200）也**非充分**（§4.11 里官方 12 项逐字原文在 node 栈 429；§4.14 的 A′
  「官方 12 项 + 25 项尾巴」也 429，15:45:01Z、`FreeUsageLimitError`、
  `Retry-After=3996`，按新口径只证「尾巴把请求挪回了 `free` 桶」）。
  对照面：同日 14:4x–15:1xZ 期间 32 / 37 / 24 / 19 项全落 `free` 桶、
  13 / 15 项进 `go_active`，两桶皆 429。
* **未闭的一条**：**同分钟 gate-off 对照至今没有成立** —— 23:42Z 默认档直接
  200，**没有出现可对照的 429 事件**（docs §4.13 残留条、§4.15）。要证它，得在
  **正在回 429 的时段**同分钟打 `UYA_AGENT_OPENCODE_MANIFEST=1` 与 `=0` 两档。
  ⇒ 在此之前，「反应式降级链在真网关上跑通」**只有离线判据**（X / Y 腿），
  **没有**线上证据，别写成线上验过。
* 其它仍未闭（照实，别当已修）：多步工具闭环没在线上验过（两发 200 都靠
  `--max-steps 1` 硬闸止住，官方 12 个名字回来时的完整闭环未测）；15:22Z 那发
  的**响应头未取**（本仓 200 通路不打印响应头，时刻取自本机落盘戳）；
  当天 8 个 `Retry-After` 各不相同 ⇒ 没有可等的固定周期；responses 侧的
  `client_metadata` 形状没有官方样本（§2.2）。

### 8.3 与 1.3.0 那份 §8 的差别（一句话）

1.3.0 的 §8 写的是「线上 200 **至今未由 uya-agent 达成**」；本轮之后那句话
**不再为真**（两发：15:22Z 诊断通路、23:42Z main 默认档）。但替代说法也**不是**
「已可用」—— 唯一正确的口径是 §8.2 那三条：**当发可用、清单定归桶、额度定
放行**，且同分钟 gate-off 对照**未闭**。
