#!/usr/bin/env python3
"""离线端到端验收：OpenCode V2 免费模型兼容（P187 / P188）。

用法（仓库根，先 make build；或直接 make e2e-opencode-free）：
    python3 testdata/opencode_native_selftest.py

判据落在假网关落盘的**原始请求字节**（请求行 / 头顺序 / 头值 / 请求体），
不是 `--print-config` 的自述。全程离线：假网关只听 127.0.0.1，不联网、
不要真 key；除 I 腿（靠明文代理伪装 host，见下表）之外每条还把 `Host` 头
钉回 127.0.0.1 —— 「改路」改的是 path 前缀，不许把请求发到真域。

场景表（每条：base + api + model → 期望请求路径，body 形状写在括号里）：

  A  /inference/openai/v1 + openai-completions，model 以 -free 结尾
     → …/chat/completions（chat：messages[] + tools[].function.name）
  B  同 A 但带 `--no-stream` —— body 的 stream 仍必须是 true
  C  /inference/openai/v1 + openai-responses
     → …/responses（responses：input[] + 扁平 tools[].name）
  D  /zen/go/v1 + openai-completions + -free model → 改路到 …/chat/completions
     （旁路 UYA_AGENT_OPENCODE_FREE_ROUTE=1 预置「不在 Go 目录」这一现场：
      没有 400 也能走一次反应式改路 ⇒ 改路**形状**离线可验）
  E  同 D 但 openai-responses
  F  /zen/go/v1 + openai-completions + model 不带 -free → 不许改路（对照组）
  G  默认模式回归：旧 Session-Id 仍在、UA 不被覆盖、无 opencode 头
  H  反应式改路（P189 判据本体）：/zen/go/v1 先回 400 `isn't included in
     OpenCode Go`，随后 /inference/openai/v1 回 200 → 第一发必须留在 Go 前缀
     且不带兼容头，第二发自动改路 + 自动开兼容层，全程只改路这一次
  I  回归钉子（P188 的误伤现场）：Go 目录内的 -free 模型 subq-savant-1.4-free
     在 /zen/go/v1 上**正常 200** → 必须只发一发、路径留在 /zen/go/v1、
     不印改路提示、不带兼容头集。base_url 里必须真有 opencode.ai 才复现得
     出来（真判据看的是 host），本地假网关解析不了这个名字 —— 于是走
     「明文代理 + 绝对形式」伪装：base_url 写 http://opencode.ai/…，
     UYA_AGENT_PROXY 指到 127.0.0.1，请求行是绝对形式、Host 是 opencode.ai，
     一个字节都不出本机（见 run_agent 的 proxied 分支）。
  J  UYA_AGENT_OPENCODE_GO_KEEP=1：连反应式改路都不许发生，那条 400 原样
     给用户，并带可行动报错
  K  兼容层自动开启的正腿：/inference/openai/v1 + -free + 一个 env 都不设
     → 自动开（Go 前缀那一侧的反腿是 I）
  L  改路每进程一次：Go 与 V2 两个前缀都回那条 400 → 只许两发，第二发之后
     不许再抖第三发（提示行也只印一次）
  M  同 H，但第一发走**非流式**那条腿（--no-stream）：改路后兼容层强制 stream
     —— 钉的是 agent_step_plain 上那个 arm 点（流式那侧由 H 钉）
  N  P205 键集腿 + P209 **默认档**腿（free chat）：body 顶层键集**逐键等于**抓包
     那六个、`metadata` / `reasoning_effort` 缺席、`max_completion_tokens` 在位
     （P205 原样保留）；而 tools 一段仍是 **uya 自己那 32 项表**（名字与顺序 ==
     st_prompt_budget 的 PBM_TOOL_NAMES、每项 function.strict=false 在末、段长
     == UYA_TOOLS_BYTES）——「没吃到 429 就不许换表」，正文因此与 main 同形。
     清单原文的字节判据在 X/Y/Z 三条腿上。
  U  P209 off 档腿：`UYA_AGENT_OPENCODE_MANIFEST=0` + 假网关回 429 ⇒ **不降级**：
     只发 1 发、仍是 uya 32 项表、既有 429 文案照旧，且降级提示一字不印
  V  P208 入站映射腿：假网关回 `websearch{"query":…}`、`shell{"command":…}`、
     `read{"path":…}` 三个官方形态 tool_call ⇒ 第二发的 role=tool 结果必须分别
     来自 uya 的 `web_search`（缺凭据那句 WEB_PROVIDER_CREDENTIAL_MISSING，在任何
     联网之前）、`bash`（真跑出 stdout）与 `read`（file not found，而不是
     「file_path must be」）；默认档（未降级、未 forced）不印任何清单提示行
  W  P208 兜底腿：`question{"questions":[…官方形态…]}` 与 uya 无对应的
     `execute{"code":…}` ⇒ 一个落到 ask_user_question 的「没有回答渠道」可读文案，
     一个落到「has no uya implementation」那句错；进程不崩、不静默吞掉
  X  P209 降级主链腿（判据本体）：首试 32 项 → 假网关回官方那发 429 ⇒ uya **自动
     换 tools 重试同一发**：恰好 2 发；第二发的 tools 段**逐字节等于**内嵌资产
     （12 项、名字与顺序 == 官方、13534 B，本机有抓包时再比一层），且除 tools
     段外与第一发逐字节相同（P205/P206 已对齐的字节不许回退）；那一行人话印了、
     且点名两个逃生门取值；全程 `--api-retry-max 0` ⇒ 重试后仍拿到 200 正文，
     本身就证明这次重发**不占**失败预算
  Y  P209 每进程一次腿：同进程再走一步（429 → 清单重试 → tool_call → 下一发）
     ⇒ 3 发，其中只有第 1 发是 32 项、后两发都是清单原文，假网关只回了**一发**
     429、提示也只印一次 —— 状态机丢了就会变成 4 发（每发先白吃一次 429）
  Z  P209 forced 腿：`UYA_AGENT_OPENCODE_MANIFEST=1` ⇒ 只发 1 发、tools 直接是
     官方 12 项原文（跳过那发必然的 429），印 forced 那一行而不印降级那一行
  AA P209 门控腿：非 free + 非 opencode host + 429 ⇒ **绝不降级**（只 1 发、
     仍是 32 项表、不出现任何清单字样）—— R 腿钉「门外不多印话」，这条钉
     「门外不多发请求」
  O  P205 文案腿  O  P205 文案腿（free 的 429）：点名网关 error.type、两种可能并列、不再下
     排除性断言；另含「无 Retry-After」与「非紧凑 JSON 走名字兜底」两个子现场
  P  429 第四态（free）：错误体既无可认名字也锚不出 type ⇒ 不编名字、不谈
     原因，只报 Retry-After 现算的窗口（无名体 + 「无关 type 排前面」诱饵体）
  R  提示族的门（门外）：非 free + host 不是 opencode.ai ⇒ 第三方网关那发
     429 一个字都不多印（改前的 main 同样红：三个调用点没有门）
  Q  提示族的门（门内、free 为假）：host=opencode.ai ⇒ 窗口与 error.type
     照印，但那两行不许出现「免费档」
  S  P206 门内正腿：Go 端点那条 400 的原文只有 message（§4.7），旧触发面只认
     错误名 MissingSessionID ⇒ 改前门内也一个字不印（拿 main 跑这条是红的）；
     改后必须点名 x-opencode-session 并给出去哪儿开的下一步
  T  P206 门内反腿：同一个 400 落在门外（非 free 且非 opencode host）⇒
     与 main 逐字一致地沉默，一字不多印

每条 free 场景（A-E；F 是对照组，只钉路径）钉四件事：官方头集与 ses_ 会话
id、头排序、`<env>` 系统提示、正文**官方字段集**（P205）。

P206 把「官方头集」升级成**逐字节头序对齐**：官方那一发是「应用头块按头名
ASCII 升序（大写在前）+ 运行时尾段 Connection → Accept → Host →
Content-Length」，所以判据从「尾部三条 + 应用块有序」改成**全头序逐条相等**
（`OFFICIAL_HDR_ORDER`），并钉四件新事实：
  ① 官方会话头是**全小写** `x-session-id`；大写 `X-Session-Id` 不许再发
     （抓包里官方没有大写这份，两条同发等于让网关看到重复身份）；
  ② 官方 `Accept: */*`，且落在**运行时尾段**（不是应用块里的
     text/event-stream）—— 由 net/httpc 的 bun 分支补，agent 侧不发；
  ③ 每发带 `b3`（zipkin 单头四段形）与 `traceparent`（W3C 形），同一发内
     两条共用 trace 与 span，且值不许是常量（trace id 会话级复用）；
  ④ 两个身份 env：`UYA_AGENT_OPENCODE_ORG_ID`（配了才有 x-opencode-org-id）
     与 `UYA_AGENT_OPENCODE_PROJECT`（配了 project 才不再是 global）。A 腿带
     identity 现场，B/C/D/E 不配 ⇒ 同一份判据钉住「未配置时与 main 逐字相同」。

P205 把「正文会话身份」那条判据（P188 的①）**按官方抓包改写了**：
官方 opencode CLI v2.0.29 主 POST 的正文顶层只有
`model / messages / tools / stream / stream_options / max_completion_tokens`
六个键，**没有** `metadata`、也没有 `reasoning_effort`、也没有 `max_tokens`
（键名是 `max_completion_tokens`）。会话身份只走请求头。于是：

  ① chat 侧：body **不许含 `metadata` 键**（`assert_no_body_metadata`）。
     P188 的「body 与头逐字节同源」在 chat 侧被推翻 —— 官方 body 里根本没有
     这个字段，保留一个官方没有的字段本身就是差异。`ses_` 形状与「四个会话头
     同值」的同源要求**原样保留在头上**（`assert_oc_headers` +
     `assert_sid_shape`，一个字节没松）。
     responses 侧（无官方抓包）继续钉它**现状**：`client_metadata.session_id`
     与头 `x-opencode-session` 逐字节相同（`assert_body_sid_meta`）—— 这是
     钉形状不回归，不是「官方这么发」的证据，已知缺口见文件末「未对齐」。
  ② free 模式下 responses 的 system 条目 role 必须是 `"system"`（原样保留）。

新增的字段集判据全部指向抓包的具体键/字节（`OFFICIAL_CHAT_KEYS` 上方注释），
不是「对本实现成立」的自证。

P189 判据（改路不再按「-free 后缀」预判，改由网关告诉我们）：改路是
**反应式**的 —— 默认不动用户的 base，只有请求在 Go 前缀上真的收到 400 且
错误体含 `isn't included in OpenCode Go` 时，才把 path 前缀换成
/inference/openai 重发一次（每进程对同一 (base, model) 只此一次；这一发
重发**不占** `--api-retry-max` 的失败预算，与协议协商同形状）。假网关给得
出那条 400，所以 H 不需要任何旁路；D/E 用旁路只钉「换前缀」这个形状。
兼容层自动开启同理收窄成「已在 V2 端点上」（base 路径含 /inference/openai）
+ model 以 -free 结尾才自动开 —— I 是它的反腿，K 是正腿。
`UYA_AGENT_OPENCODE_FREE=1` 显式开启与 `"0"` 显式关闭的原语义不变。

退出码：任一场景 FAIL → 1；SKIP 不计失败，末尾汇总逐条给原因。

这不是产品的一部分（产品是纯 Uya，只依赖 Uya 标准库）；它只是本地
验收用的假端点。
"""

# ---- 本文件的职责（P209 之后原文件被推到 2315 行、越过 2000 硬线）----
# 这里只留：入口 docstring（判据清单）+ 场景装配（SCENARIOS）+ KIND_RUNNERS
# + record/run_leg/summarize/main() 汇总。其余**逐字节搬移**到同目录的两个
# 模块：`oc_selftest_harness.py`（假网关、报文组装、通用 assert_* 家族）与
# `oc_selftest_legs.py`（27 条腿的 run_*_leg() 与单族断言）。
# 调用方式不变：`make e2e-opencode-free` 或直接
# `python3 testdata/opencode_native_selftest.py`。记账见 CODING.md §1.3。

import os
import shutil
import subprocess
import sys
import tempfile
import time

from oc_selftest_harness import (
    BIN, CHAT_PATH, GO_BASE, GO_CATALOG_FREE, GO_CHAT_PATH, IDENTITY, LEGACY,
    LegFail, LegSkip, MockServer, OPENAI_BASE, RESP_PATH, THIRD_PARTY_MODEL,
    base_env,
)

from oc_selftest_legs import (
    run_429_leg, run_429_quiet_leg, run_downgrade_gate_leg, run_downgrade_leg,
    run_downgrade_once_leg, run_fields_leg, run_free_leg, run_gate_host_leg,
    run_gate_off_leg, run_keep_leg, run_legacy_leg, run_manifest_forced_leg,
    run_manifest_off_leg, run_map_inbound_leg, run_map_unsupported_leg,
    run_missid_in_leg, run_missid_out_leg, run_once_leg, run_react_leg,
    run_stay_leg,
)


# 场景表：label / base / api / shape / want（期望请求行）/ route（是否
# 依赖 Go 前缀改路）/ unwant（没改路时落在哪儿，用来判 SKIP 而不是 FAIL）
SCENARIOS = [
    {
        "label": "A free chat stream（+ 身份头 env 已配）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "want": CHAT_PATH, "identity": IDENTITY,
    },
    {
        "label": "B free chat --no-stream",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": ["--no-stream"], "want": CHAT_PATH,
    },
    {
        "label": "C free responses",
        "base": OPENAI_BASE, "api": "openai-responses", "shape": "responses",
        "extra": [], "want": RESP_PATH,
    },
    {
        "label": "D go-prefix chat 改路",
        "base": GO_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "want": CHAT_PATH, "route": True,
        "unwant": "POST %s/chat/completions HTTP/1.1" % GO_BASE,
    },
    {
        "label": "E go-prefix responses 改路",
        "base": GO_BASE, "api": "openai-responses", "shape": "responses",
        "extra": [], "want": RESP_PATH, "route": True,
        "unwant": "POST %s/responses HTTP/1.1" % GO_BASE,
    },
    {
        # 对照组：预置改路现场的旁路只顶替「网关回了那条 400」这一件事实，
        # model 以 -free 结尾这一个条件照旧必须成立 —— 不带 -free 时即使给了
        # 旁路也**不许**改路。这一条只钉路径这一个信号，红了就等于「预置放得
        # 太宽」。反应式那一条腿（H）没有后缀判据：网关说不在目录才改路。
        "label": "F go-prefix 非 -free 不改路",
        "base": GO_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "route": True, "minimal": True,
        "model": "deepseek-v4.1-flash",
        "want": GO_CHAT_PATH,
    },
    {
        # P189 判据本体：不设任何 env，靠网关那条 400 触发反应式改路。
        "label": "H 反应式改路（400 现场，无旁路）",
        "base": GO_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "react", "want": CHAT_PATH,
    },
    {
        # 同 H，但第一发走**非流式**那条腿（agent_step_plain 的 arm 点）。
        # 改路后兼容层强制 stream —— 第二发必须是流式的（H 验的是流式路径，
        # 这条验 plain 路径也能改路，且兼容层的定稿口径两处同源）。
        "label": "M 反应式改路（--no-stream 起路）",
        "base": GO_BASE, "api": "openai-completions", "shape": "chat",
        "extra": ["--no-stream"], "kind": "react", "want": CHAT_PATH,
    },
    {
        # 回归钉子：P188 按后缀预改路时这条腿是红的（真机实测 subq-savant-1.4-free
        # 昨天在 Go 上 200 pong，被 P188 搬去 V2 之后一起 429）。
        "label": "I 回归钉子：目录内 -free 留在 Go",
        "base": GO_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "stay", "proxied": True,
        "model": GO_CATALOG_FREE, "want": GO_CHAT_PATH,
    },
    {
        # UYA_AGENT_OPENCODE_GO_KEEP=1 = 用户明确要留在 Go 端点：一个字都不改，
        # 那条 400 原样报出来，并带「去哪儿自己配」的可行动提示。
        "label": "J GO_KEEP 不许反应式改路",
        "base": GO_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "keep", "want": GO_CHAT_PATH,
    },
    {
        # 兼容层自动开启的正腿（反腿是 I）：已经在 V2 端点上 + -free ⇒ 自动开。
        "label": "K compat 自动开（V2 端点 + -free）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "want": CHAT_PATH, "auto": True,
    },
    {
        # 改路只许一次：两条腿都回那条 400 时，第二发之后不再抖第三发。
        "label": "L 改路每进程一次（V2 也 400）",
        "base": GO_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "once",
    },
    {
        # P205 判据本体 + P209 默认档：free chat 的正文**顶层键集逐键等于官方
        # 抓包**（见 OFFICIAL_CHAT_KEYS 上方），而 tools 一段**整段等于内嵌官方
        # 12 项清单的抓包原文**（项数/名字/顺序/字节，外加本机有抓包时的第二层比对）。
        # 与 A/B 的分工：A/B 逐条给诊断信息，这条钉「整个键集不多不少 + 清单不多不少」。
        "label": "N 官方字段集 + 默认档不切表（free chat 仍是 uya 32 项）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "fields", "want": CHAT_PATH,
    },
    {
        # P205 文案腿：假网关回官方那发 429（错误体逐字节照抄
        # caps/p2704632-003/11_plain_resp.bin 的 error.type/metadata.reason），
        # 提示行必须①点名 error.type ②两种可能并列 ③不再出现排除性断言；
        # 第二发不带 Retry-After ⇒ 必须老实说「没拿到可读的 Retry-After」；
        # 第三发把错误体换成**非紧凑** JSON ⇒ 结构抠不出值时必须有名字兜底
        # （旧文案的触发面是「名字出现在体里」，钉覆盖面不变窄）。
        "label": "O 429 文案（不排除请求指纹）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "limit429", "want": CHAT_PATH,
    },
    {
        # 429 的**第四态**：O 腿跑的是「抠得到类型」的三态，这条跑抠不到的
        # 那一态 —— 不许出现任何 `error.type=` / 假名字 / 关于原因的说法，
        # 但 Retry-After 与由它现算的 UTC 时刻照印（那是响应头给的事实）。
        # 第二发是诱饵体：无关的 `"type"` 排在 error 对象外面。
        "label": "P 429 第四态（抠不出类型 ⇒ 不编名字，只报窗口）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "limit429_quiet", "want": CHAT_PATH,
    },
    {
        # 提示族的门（门外）：不设 UYA_AGENT_OPENCODE_FREE、model 不带 -free
        # （所以兼容层的 auto 判定也不开）、base 的 host 是 127.0.0.1 —— 这时
        # 假网关回一发第三方形状的 429，`oc_err_hint` 必须**一个字都不多印**：
        # 除了 `HTTP 429` 与「重试预算已用尽」那行，不许出现免费档 / 指纹 /
        # error.type / Retry-After。改前（含 main 的 45425bd）这里是红的。
        "label": "R 非 free 非 opencode host 的 429 一字不多印",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "gate429_off", "want": CHAT_PATH,
        "model": THIRD_PARTY_MODEL,
    },
    {
        # 提示族的门（门内、但 free 为假）：host 用明文代理伪成 opencode.ai
        # （同 I 腿的手法）⇒ 门过，窗口与 error.type 照印；可那两行不许说
        # 「免费档」—— 这条钉住「免费档」三个字只属于 free 模式。
        "label": "Q 非 free + opencode host：报窗口但不提免费档",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "gate429_host", "want": CHAT_PATH,
        "model": THIRD_PARTY_MODEL, "proxied": True,
    },
    {
        # P206 的正腿：Go 端点那条 400 只带 message（§4.7 原文），而旧触发面认的是
        # 错误名 `MissingSessionID` ⇒ 改前连门内都一个字不印（拿 main 跑这条红）。
        "label": "S 门内 400 缺会话头 ⇒ 点名 x-opencode-session",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "missid_in", "want": CHAT_PATH,
    },
    {
        # P206 的反腿：同一个 400 落在门外（非 free、host=127.0.0.1）必须沉默 ——
        # 放宽触发面不许把话说到第三方网关脸上（与 R 腿同一条纪律）。
        "label": "T 门外 400 缺会话头 一字不多印",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "missid_out", "want": CHAT_PATH,
        "model": THIRD_PARTY_MODEL,
    },
    {
        # P209 off 档：env=0 ⇒ 429 之后不降级、不重发（既有 429 文案照旧）。
        "label": "U off 档 MANIFEST=0 ⇒ 429 不降级不重试（只 1 发）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "manifest_off", "want": CHAT_PATH,
    },
    {
        # P208 入站映射：官方名 + 官方参数形态必须翻进 uya 的既有分派（证据在
        # 第二发的 role=tool 正文里，见 run_map_inbound_leg）。
        "label": "V 入站映射 websearch/shell/read{path} → web_search/bash/"
                 "file_path",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "map_inbound", "want": CHAT_PATH,
    },
    {
        # P208 兜底：question 走 ask_user_question 的可读文案；execute 在 uya
        # 无对应 ⇒ 点名它的 error，且什么都不执行、进程不崩。
        "label": "W 兜底 question 可读 / execute 明确 error 不崩",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "map_unsupported", "want": CHAT_PATH,
    },
    {
        # P209 判据本体：首试 32 项吃到免费档 429 ⇒ 自动换官方清单重试同一发。
        "label": "X 降级主链 429 → 换官方 12 项重试（恰好 2 发）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "downgrade", "want": CHAT_PATH,
    },
    {
        # P209 每进程一次：降级后同进程后续请求直接发清单，不再先吃 429。
        "label": "Y 每进程一次 降级后第 3 发直接官方清单（不再吃 429）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "downgrade_once", "want": CHAT_PATH,
    },
    {
        # P209 forced：env=1 ⇒ 跳过首试，只发 1 发且直接官方清单。
        "label": "Z forced MANIFEST=1 ⇒ 1 发直接官方清单（不试 32 项）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "manifest_forced", "want": CHAT_PATH,
    },
    {
        # P209 门控：非 free + 非 opencode host ⇒ 429 也绝不降级（不多一发）。
        "label": "AA 门控 门外 429 绝不降级（只 1 发、仍是 32 项）",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "kind": "down_gate", "want": CHAT_PATH,
        "model": THIRD_PARTY_MODEL,
    },

]


KIND_RUNNERS = {
    "react": run_react_leg,
    "stay": run_stay_leg,
    "keep": run_keep_leg,
    "once": run_once_leg,
    "fields": run_fields_leg,
    "limit429": run_429_leg,
    "limit429_quiet": run_429_quiet_leg,
    "gate429_off": run_gate_off_leg,
    "gate429_host": run_gate_host_leg,
    "missid_in": run_missid_in_leg,
    "missid_out": run_missid_out_leg,
    "manifest_off": run_manifest_off_leg,
    "downgrade": run_downgrade_leg,
    "downgrade_once": run_downgrade_once_leg,
    "manifest_forced": run_manifest_forced_leg,
    "down_gate": run_downgrade_gate_leg,
    "map_inbound": run_map_inbound_leg,
    "map_unsupported": run_map_unsupported_leg,
}


def record(results, status, label, reason="", lines=None):
    tail = (" —— " + reason) if reason else ""
    print("%-4s %s%s" % (status, label, tail))
    for ln in lines or []:
        print("     %s" % ln)
    results.append((status, label, reason))


def run_leg(mock, env, ws, sc, results):
    label = sc["label"]
    try:
        runner = KIND_RUNNERS.get(sc.get("kind"))
        if runner is not None:
            details = runner(mock, env, ws, sc)
        elif sc.get("free") is False:
            details = run_legacy_leg(mock, env, ws)
        else:
            details = run_free_leg(mock, env, ws, sc)
        record(results, "PASS", label, "", details)
    except LegSkip as exc:
        record(results, "SKIP", label, str(exc))
    except LegFail as exc:
        record(results, "FAIL", label, str(exc), exc.lines)
    except subprocess.TimeoutExpired:
        record(results, "FAIL", label, "60 s 超时（进程没在假网关上收口）")
    except Exception as exc:
        record(results, "FAIL", label, "脚本异常 %r" % (exc,))


def summarize(results):
    print("")
    print("opencode_native_selftest 场景汇总：")
    for status, label, reason in results:
        print("  %-4s %s%s"
              % (status, label, ("（%s）" % reason) if reason else ""))
    n = {s: sum(1 for st, _, _ in results if st == s)
         for s in ("PASS", "SKIP", "FAIL")}
    print("合计 %d 条：PASS %d / SKIP %d / FAIL %d"
          % (len(results), n["PASS"], n["SKIP"], n["FAIL"]))
    if n["FAIL"]:
        print("opencode_native_selftest: FAIL（%d 条红；每条红上面都带了"
              "落盘请求原文）" % n["FAIL"])
        return 1
    print("opencode_native_selftest: PASS（SKIP %d 条，原因见汇总）"
          % n["SKIP"])
    return 0


def main():
    if not os.path.isfile(BIN):
        print("FAIL: 缺少产物 %s（先 make build）" % BIN)
        return 1
    tmp = tempfile.mkdtemp(prefix="uya-oc-free-")
    ws = os.path.join(tmp, "ws")
    os.makedirs(ws, exist_ok=True)
    mock = MockServer()
    results = []
    started = time.time()
    try:
        for sc in SCENARIOS:
            run_leg(mock, base_env(tmp), ws, sc, results)
        run_leg(mock, base_env(tmp), ws, LEGACY, results)
    finally:
        mock.close()
        shutil.rmtree(tmp, ignore_errors=True)
    rc = summarize(results)
    print("耗时 %.2f s" % (time.time() - started))
    return rc


if __name__ == "__main__":
    sys.exit(main())
