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
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "build", "uya-agent")
# ses_ + 12 位小写 hex + 14 位 base62（官方形状，总长 30）。
SID_RE = re.compile(r"^ses_[0-9a-f]{12}[0-9A-Za-z]{14}$")
FREE_MODEL = "deepseek-v4.1-flash-free"
OPENAI_BASE = "/inference/openai/v1"
GO_BASE = "/zen/go/v1"
CHAT_PATH = "POST %s/chat/completions HTTP/1.1" % OPENAI_BASE
RESP_PATH = "POST %s/responses HTTP/1.1" % OPENAI_BASE
WHITELIST = {"bash", "shell", "read", "glob", "grep", "edit", "write",
             "task"}
OLD_HDRS = {"Session-Id", "x-deepseek-harness-session-id",
            "x-uya-subagent"}
# P206 逐字节对齐官方抓包（/tmp/cap133/caps/p2704632-003_opencode.ai_443/
# 10_plain_req.bin）：会话头是**全小写** `x-session-id`（旧的大写 `X-Session-Id`
# 官方根本不发），外加每条都带的 `b3` / `traceparent`；`x-opencode-org-id`
# 只在配了 UYA_AGENT_OPENCODE_ORG_ID 时出现（默认不配 ⇒ 缺席）。
OC_HDRS = {"Accept", "Authorization", "Content-Type", "User-Agent",
           "b3", "traceparent", "x-opencode-client", "x-opencode-project",
           "x-opencode-session", "x-opencode-session-id",
           "x-session-affinity", "x-session-id"}
# 官方那一发的**线上头序**（未配置 org-id 时的形状；`Accept-Encoding` 本仓
# 不发 —— 没有解压器，代价与工作量见 P206 报告的「已知缺口」）。
# 前 11 条是应用头块（Bun 按头名 ASCII 升序排，大写在前），后面 4 条是
# Bun 的 fetch 自己补的运行时尾段：Connection → Accept → Host → Content-Length。
OFFICIAL_HDR_ORDER = ["Authorization", "Content-Type", "User-Agent", "b3",
                      "traceparent", "x-opencode-client", "x-opencode-project",
                      "x-opencode-session", "x-opencode-session-id",
                      "x-session-affinity", "x-session-id",
                      "Connection", "Accept", "Host", "Content-Length"]
# zipkin 单头 + W3C traceparent 的形状（抓包实测：b3 = trace-span-1-parent，
# traceparent = 00-trace-span-01，**同一发里两条共用 trace 与 span**）。
B3_RE = re.compile(r"^([0-9a-f]{32})-([0-9a-f]{16})-1-([0-9a-f]{16})$")
TP_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-01$")
# 只有兼容层才会发的头（`x-opencode-session` 不在里面：普通模式对 opencode.ai
# 也会发这一份防御头，值是旧口径的 session-…，所以它的判据单独写）。
COMPAT_ONLY = {"x-opencode-session-id", "x-session-affinity", "x-session-id",
               "x-opencode-client", "x-opencode-project", "x-opencode-org-id",
               "b3", "traceparent"}
# Go 目录内的 -free 模型（docs/opencode-v2-free-tier.md §11 那条实测 200
# 的通路）：P188 的误伤现场，I 腿钉的就是它不许被搬走、不许被套兼容层。
GO_CATALOG_FREE = "subq-savant-1.4-free"
GO_CHAT_PATH = "POST %s/chat/completions HTTP/1.1" % GO_BASE
GO_RESP_PATH = "POST %s/responses HTTP/1.1" % GO_BASE
# 网关在 Go 前缀上判定「这个模型不在目录」时回的那一发 400（原文特征串
# `isn't included in OpenCode Go` 是 P189 反应式改路的唯一触发条件）。
NOTGO_BODY = json.dumps({"error": {"code": "model_not_in_go", "message":
    "Model %s isn't included in OpenCode Go. Use the OpenCode AI Gateway "
    "V2 endpoint instead." % FREE_MODEL}}).encode()
NOTGO_MARK = "isn't included in OpenCode Go"

# 官方 429 的原文（cap133 caps/p2704632-003_opencode.ai_443/11_plain_resp.bin，
# Content-Length 378；响应头带 `Retry-After: 4442`）。这里照抄它的**结构与键**，
# 只把 org id / 链接换成占位值 —— 判据要指向网关真实会回的那份形状。
LIMIT429_BODY = json.dumps({
    "type": "error",
    "error": {"type": "FreeLimitGoActiveError",
              "message": "Free usage limit reached. This workspace has "
                         "OpenCode Go: switch to an OpenCode Go model.",
              },
    "metadata": {"workspace": "org_PLACEHOLDER", "reason": "go_active"},
}, separators=(",", ":")).encode()
LIMIT429_TYPE = "FreeLimitGoActiveError"
LIMIT429_RETRY_AFTER = 125

# 429 的**第四态**（P 腿，P205 评审补的判据）：`oc_errtype_into` 与
# `oc_errtype_name` 双双落空 ⇒ 关于原因一个字都不许说，但响应头给的窗口照说。
# 这两发都在 free 模式下（过得了 `oc_hint_open` 那道门）；门外该不该印由 R 钉。
# 两种现场：
#   ① 纯无名体：网关换个说法，只有 message（`throttled`）—— 不许凭空点名一个
#      error.type，也不许挑「配额窗 / 指纹」里的任何一种；
#   ② 诱饵体：无关的 `"type"` 排在 error 对象**外面**（这次 `"error"` 是信封
#      的**值**、真值是个字符串，`detail.type` 才是唯一的 `"type":"`）—— 旧
#      启发式「`"error"` 之后第一处 `"type":"`」会把 DECOY429_NAME 抠成网关的
#      错误名，这条钉的就是 `oc_errtype_into` 的锚点边界。
DECOY429_NAME = "WeirdThing"
QUIET429_BODY = json.dumps({"error": {"message": "throttled"}},
                           separators=(",", ":")).encode()
DECOY429_BODY = json.dumps({"type": "error",
                            "detail": {"type": DECOY429_NAME},
                            "error": "slow down"},
                           separators=(",", ":")).encode()
# 第四态里 stderr 不许出现的东西：编出来的类型行、这一发体里根本不存在的名字、
# 以及任何关于「为什么是 429」的说法（谈原因的前提是网关自己给了名字）。
TYPE_LINE_MARK = "error.type="
CAUSE_MARKS = ("配额窗", "指纹", "两种可能", "判据只有一个")
INVENTED_NAMES = (LIMIT429_TYPE, "FreeUsageLimitError", DECOY429_NAME)

# 提示族的**门**（R / Q 腿，2026-12-21 复审补的判据）。旧代码 `oc_err_hint` 的
# 三个调用点都没有门 ⇒ 非 free 模式打第三方 OpenAI 兼容网关（OpenRouter / DSH
# 这类），回包 `{"error":{"type":"rate_limit_exceeded"}}` 也会印
# 「（免费档的 429 有两种可能…②请求指纹没被免费档放行」—— 对不是 opencode 的
# 提供方说「免费档」是指鹿为马（main 的 45425bd 实测同样复现，不是本轮引入）。
# R 钉「门外一个字都不多印」（逐字节等于改前 main 的默认模式输出）；Q 钉
# 「门内但 free 为假时不许出现『免费档』三字」。
THIRD_PARTY_MODEL = "legacy-model"
RL429_BODY = json.dumps({"error": {"type": "rate_limit_exceeded"}},
                        separators=(",", ":")).encode()
RL429_TYPE = "rate_limit_exceeded"
FREE_ONLY_WORDS = ("免费档", "指纹", "两种可能", "判据只有一个", "配额窗")


# P205 官方抓包实测（cap133，明文 MITM）：
#   /tmp/cap133/caps/p2704632-003_opencode.ai_443/10_plain_req.bin
#   body 自绝对偏移 809 起、共 22232 字节，逐键解析结果：
#     顶层键恰好六个：model / messages / tools / stream / stream_options /
#       max_completion_tokens（最后一个在 body+22202，值 32000）
#     顶层**没有** metadata / reasoning_effort / max_tokens / temperature / store
#     tools[] 每项 = {"type":"function","function":{name,description,parameters,
#       strict}}，`"strict":false` 是 function 的最后一个键（body+10148 起
#       连续三处 `"strict":false}},{"type":"function"...`；末项是
#       `..."additionalProperties":false},"strict":false}}]`）
# 本套件的 env（UYA_AGENT_MAX_TOKENS=32000 / CONTEXT_WINDOW=200000）与抓包同值，
# 所以「值 == 32000」这条判据有官方字节可指（body+22202），不是拍脑袋。
OFFICIAL_CHAT_KEYS = {"model", "messages", "tools", "stream",
                      "stream_options", "max_completion_tokens"}
OFFICIAL_FORBIDDEN_KEYS = {"metadata", "reasoning_effort", "max_tokens",
                           "temperature", "store"}
OFFICIAL_MAX_TOKENS = 32000
# 官方 tools[].function 的键序（body+8605 起逐项解析；strict 恒为最后一个键）。
OFFICIAL_FN_KEYS = ["name", "description", "parameters", "strict"]
# P206：两个身份 env 的**占位**取值（不是任何真账号 —— 判据只问「配了才发、
# 发的就是配置里那一串」，网关侧也不校验它们的形状）。
IDENTITY = {"org": "org_P206FAKE000000000000000000",
            "project": "0123456789abcdef0123456789abcdef01234567"}
# P206 的 `MissingSessionID` 现场（docs/opencode-v2-free-tier.md §4.7 原文）：
# Go 端点从 2026-12-21 起对缺会话头的请求一律 400，而回包里**只有 message 这一
# 句**，没有 `MissingSessionID` 这个串 ⇒ 只认错误名的旧判据一个字都不印（S 腿
# 在 main 上就是这么红的）。
MISS_SID_BODY = json.dumps({"error": {
    "message": "Request is missing x-opencode-session and cannot be routed "
               "efficiently"}}, separators=(",", ":")).encode()
MISS_SID_NAME_MARK = "x-opencode-session"
# 免费门槛的白名单项（用于默认档那几条腿：uya 自己那张表里必须有这六项。
# 官方清单里对应的是 read/glob/grep/shell/write/edit）。改名/删项都算回归。
FREE_WHITELIST_TOOLS = ["read", "glob", "grep", "bash", "write", "edit"]

# ---- P208/P209：官方工具清单与 429 反应式降级 ----
# 内嵌资产 = 抓包 `"tools":` 之后那个数组的**原文切片**（不经 parse→stringify）。
# 逐字节是这条通路的地基，所以判据全部指向字节，不做任何 JSON 规范化比对。
ASSET_TOOLS = os.path.join(ROOT, "src", "agent", "assets",
                           "opencode_free_tools.json")
# 行宽豁免：sha256 是不可断的十六进制字面量（拆成两段只为按 80 列放下）。
OFFICIAL_TOOLS_SHA = ("3d58a37a5d172be259d4f983bfd74100f967ecb2"
                      "ce476ce6c61eaa01518b9923")
OFFICIAL_TOOLS_BYTES = 13534
# 默认档（未降级）那一发 tools 段的字节数：uya 32 项表 + 每项 `"strict":false`。
# 它是「默认与 main 逐字节相同」的**字节锚**（实测 /tmp/ot2/m1.tools.bin）——
# 动工具描述必须同时改这里，N 腿的存在就是为了让这种改动不可能静默通过。
UYA_TOOLS_BYTES = 14447
# 降级提示行的三个锚点（X/Y 钉事件与逃生门点名，Z 钉 forced 那一档）。
DOWN_NOTE_MARK = "已改用官方 12 项工具清单重试"
DOWN_SWITCH_MARK = "UYA_AGENT_OPENCODE_MANIFEST=0"
FORCED_NOTE_MARK = "跳过首试"
# 严格 12 项，名字与顺序都钉死。为什么**不追加** uya 的其余工具：2026-12-21
# 两轮线上对照 —— 只发这 12 项 → 200 `pong`（15:22Z，/tmp/ot2/SUMMARY.md）；
# 同一份原文后面追加 uya 其余 25 项（37 项、25028 B）→ 429
# `FreeUsageLimitError`，`Retry-After=3996`（15:45:01.457Z，
# /tmp/ot3/log/shot.err.txt）⇒ 分桶要的是「整份数组就是那 12 项」。
OFFICIAL_TOOL_NAMES = ["edit", "glob", "grep", "question", "read", "shell",
                       "skill", "subagent", "webfetch", "websearch", "write",
                       "execute"]
# uya 自己那张 32 项表的名字与顺序（与 src/selftest/st_prompt_budget.uya 的
# PBM_TOOL_NAMES 同一条口径）。P209 起它是**默认档**该发的那一份；官方清单只在
# 「429 已降级」或 forced 时出现 —— 两个方向各有腿，谁也冒充不了谁。
UYA_TOOL_NAMES = ["read", "write", "edit", "glob", "grep",
                  "bash", "job_list", "job_output", "job_kill",
                  "workspace", "worktree", "set_title", "todo_write",
                  "compact", "exit_plan_mode", "exit_chat_mode",
                  "ask_user_question", "skill", "uya_notes", "web_search",
                  "subagent", "subagent_fork", "list_agents",
                  "subagent_output", "send_message", "interrupt_agent",
                  "ralph", "create_goal", "get_goal", "update_goal",
                  "workflow", "switch_model"]
# 抓包出处（本机有就再比一层，没有就在证据行里注明 —— 判据不许依赖 /tmp）。
CAP_TOOLS_REQ = ("/tmp/cap133/caps/p2704632-003_opencode.ai_443/"
                 "10_plain_req.bin")
# 429 文案（P205）：这句已被 2026-12-21 的同分钟对照实测证伪 —— 官方 CLI 200、
# uya 429（同 key / 同出口 / 同分钟），且 MITM 腿里官方自己也拿到
# FreeLimitGoActiveError(go_active)。文案不许再出现下面这句排除性断言。
FORBIDDEN_429_PHRASE = "不是 uya 的请求构造问题"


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

LEGACY = {
    "label": "G 默认模式回归",
    "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
    "extra": ["--no-stream"], "want": CHAT_PATH, "free": False,
}


class LegFail(Exception):
    """一条场景红：带上落盘请求原文，由 runner 打在状态行后面。"""

    def __init__(self, msg, proc=None, reqs=None):
        Exception.__init__(self, msg)
        self.lines = evidence(proc, reqs)


class LegSkip(Exception):
    """一条场景判不了（依赖本地触发不了的 host 判定）。"""


def evidence(proc, reqs):
    """失败现场：请求行 + 头前两行 + 路径 + 头名 + body 片段。"""
    out = []
    if proc is not None:
        out.append("rc=%s" % proc.returncode)
        out.append("stdout[-400:]=%r" % proc.stdout[-400:])
        out.append("stderr[-400:]=%r" % proc.stderr[-400:])
    for i, req in enumerate(reqs or []):
        lines = req["head"].decode("latin-1").split("\r\n")
        out.append("REQ %d 头[0:2]=%r" % (i, lines[:2]))
        out.append("REQ %d path=%r" % (i, path_of(req)))
        out.append("REQ %d 头名=%s" % (i, [k for k, _ in req["headers"]]))
        out.append("REQ %d body[:600]=%r" % (i, req["body"][:600]))
    return out


def fail(msg, proc=None, reqs=None):
    raise LegFail(msg, proc, reqs)


def sse_body(text):
    frame = {"choices": [{"index": 0, "delta": {"role": "assistant",
                                               "content": text}}]}
    done = {"choices": [{"index": 0, "delta": {},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1,
                      "total_tokens": 2}}
    out = b""
    for obj in (frame, done):
        out += b"data: " + json.dumps(obj).encode() + b"\n\n"
    out += b"data: [DONE]\n\n"
    return out


def json_body(text):
    return json.dumps({
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1,
                  "total_tokens": 2},
    }).encode()


def responses_sse_body(text):
    """responses 的流：output_text.delta 给正文，completed 收终局。"""
    delta = {"type": "response.output_text.delta", "item_id": "msg_mock",
             "output_index": 0, "content_index": 0, "delta": text}
    term = {"type": "response.completed",
            "response": {"id": "resp_mock", "status": "completed",
                         "usage": {"input_tokens": 1, "output_tokens": 1,
                                   "total_tokens": 2}}}
    out = b""
    for obj in (delta, term):
        out += b"data: " + json.dumps(obj).encode() + b"\n\n"
    return out


def responses_json_body(text):
    return json.dumps({
        "id": "resp_mock", "status": "completed",
        "output": [{"type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": text}]}],
        "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
    }).encode()


def read_request(conn):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(65536)
        if not chunk:
            return None
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    clen = 0
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            clen = int(line.split(b":", 1)[1].strip())
    while len(body) < clen:
        chunk = conn.recv(65536)
        if not chunk:
            break
        body += chunk
    return head, body[:clen]


def parse_headers(head):
    lines = head.decode("latin-1").split("\r\n")
    out = []
    for line in lines[1:]:
        if not line:
            continue
        if ":" in line:
            name, val = line.split(":", 1)
            out.append((name, val.strip()))
    return out


def path_of(req):
    return req["head"].decode("latin-1").split("\r\n")[0]


def norm_line(req):
    """请求行折成相对形式：明文代理（I 腿）送的是绝对形式目标。

    为什么这样折：改路的判据是「只换 path 前缀」，而绝对形式里 path 前面多了
    `http://host`。折回来之后所有腿都能用同一张 want 表比字节，不必为 I 单开
    一套期望串（那等于把断言写松）。
    """
    parts = path_of(req).split(" ", 2)
    if len(parts) < 2:
        return path_of(req)
    method, target = parts[0], parts[1]
    for scheme in ("http://", "https://"):
        if target.startswith(scheme):
            rest = target[len(scheme):]
            slash = rest.find("/")
            target = rest[slash:] if slash >= 0 else "/"
            break
    return "%s %s HTTP/1.1" % (method, target)


def norm_path(req):
    """只要 path 部分（规则表按它匹配）。"""
    parts = norm_line(req).split(" ", 2)
    return parts[1] if len(parts) > 1 else ""


def is_responses(req):
    """按请求路径认形状：任何 `…/responses` 都按 responses 事件回话。"""
    return norm_path(req).endswith("/responses")


def get_exact(headers, name):
    for k, v in headers:
        if k == name:
            return v
    return None


def get_ci(headers, name):
    low = name.lower()
    for k, v in headers:
        if k.lower() == low:
            return v
    return None


class MockServer:
    def __init__(self):
        self.reqs = []
        self.rules = []
        self.seq = []
        self.lock = threading.Lock()
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        self._stop = threading.Event()
        self._th = threading.Thread(target=self._accept, daemon=True)
        self._th.start()

    def reset(self, rules=None, seq=None):
        """清落盘请求 + 换回话表；每条腿开跑前必须调一次。

        `rules` 是 [(path 前缀, 状态码, 响应体[, 额外响应头 dict])]：按序取第一个
        命中的；一条都不命中就回默认的 200 pong。回话表**只决定网关怎么答**，
        不参与判据 —— 判据全在落盘的请求字节里。第 4 项（P205 的 O 腿用）给
        429 那种必须带 `Retry-After` 的现场补响应头；不写就没有。

        P208 加的 `seq` 是**按发数**顺序消费的回话表（[(状态, 体, ctype, 头)]）：
        入站映射那两条腿要先喂一发 tool_call、再喂一发正文，而 rules 只按 path
        前缀匹配 —— 同一个 path 的两发分不开，所以另开一条按序取的口子。
        seq 用完后回落到 rules / 默认 pong。
        """
        with self.lock:
            self.reqs = []
            self.rules = list(rules or [])
            self.seq = list(seq or [])

    def _reply_for(self, req, body):
        """按回话表决定这一发怎么回（默认按请求形状回 200 pong）。

        P208：先按序消费 `self.seq`（用完为止，见 reset 的注释），再按 path
        前缀查 `self.rules`，最后回落到默认 pong。⚠ 调用方 `_handle` 已经持有
        self.lock（普通 Lock **不可重入**），这里绝不能再加一层锁。"""
        extra = {}
        if self.seq:
            entry = self.seq.pop(0)
            status, payload = entry[0], entry[1]
            ctype = entry[2] if len(entry) > 2 else "application/json"
            extra = entry[3] if len(entry) > 3 and isinstance(entry[3], dict) \
                else {}
            return status, payload, ctype, extra
        for rule in list(self.rules):
            prefix, status, payload = rule[0], rule[1], rule[2]
            extra = rule[3] if len(rule) > 3 and isinstance(rule[3], dict) \
                else {}
            if norm_path(req).startswith(prefix):
                return status, payload, "application/json", extra
        stream = False
        try:
            data = json.loads(body.decode("utf-8"))
            stream = bool(data.get("stream"))
        except Exception:
            pass
        # 回话形状跟着**请求路径**走：/responses 就按 responses 事件回。
        if is_responses(req):
            payload = responses_sse_body("pong") if stream else \
                responses_json_body("pong")
        else:
            payload = sse_body("pong") if stream else json_body("pong")
        return 200, payload, ("text/event-stream" if stream
                              else "application/json"), {}

    def _accept(self):
        self.srv.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self.srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,),
                             daemon=True).start()

    def _handle(self, conn):
        try:
            got = read_request(conn)
            if got is None:
                return
            head, body = got
            req = {"head": head, "body": body,
                   "headers": parse_headers(head)}
            with self.lock:
                self.reqs.append(req)
                got4 = self._reply_for(req, body)
                status, payload, ctype, extra = got4
            reason = "OK" if status == 200 else "Too Many Requests" \
                if status == 429 else "Bad Request"
            resp = ("HTTP/1.1 %d %s\r\nContent-Type: %s\r\n"
                    "Content-Length: %d\r\nConnection: close\r\n"
                    % (status, reason, ctype, len(payload)))
            for k, v in (extra or {}).items():
                resp += "%s: %s\r\n" % (k, v)
            resp += "\r\n"
            conn.sendall(resp.encode() + payload)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def take(self):
        with self.lock:
            reqs = list(self.reqs)
            self.reqs = []
        return reqs

    def close(self):
        self._stop.set()
        try:
            self.srv.close()
        except OSError:
            pass


def base_env(tmp):
    env = os.environ.copy()
    for key in ("UYA_AGENT_OPENCODE_FREE", "UYA_AGENT_USER_AGENT",
                "UYA_AGENT_PROXY", "UYA_AGENT_BASE_URL", "UYA_AGENT_MODEL",
                "UYA_AGENT_API", "UYA_AGENT_API_KEY",
                "UYA_AGENT_CONTEXT_WINDOW", "UYA_AGENT_MAX_TOKENS",
                "UYA_AGENT_REASONING_EFFORT", "UYA_AGENT_PROVIDER",
                "UYA_AGENT_OPENCODE_GO_KEEP",
                "UYA_AGENT_OPENCODE_FREE_ROUTE",
                "UYA_AGENT_OPENCODE_ORG_ID", "UYA_AGENT_OPENCODE_PROJECT",
                "DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
        env.pop(key, None)
    env["HOME"] = tmp
    env["UYA_AGENT_HOME"] = os.path.join(tmp, "agent-home")
    env["DSH_HOME"] = os.path.join(tmp, "dsh-home")
    return env


def run_agent(env, port, ws, sc, model=None):
    env = dict(env)
    if sc.get("proxied"):
        # I 腿：判据看的是 base_url 里有没有 opencode.ai 这个 host，本地
        # 127.0.0.1 造不出来。走**明文代理 + 绝对形式** —— uya 把整条 URL 写
        # 进请求行发给代理（见 net/httpc::hc_append_target），代理就是我们这个
        # 假网关，于是「host 看起来是 opencode.ai」而字节一个都不出本机。
        env["UYA_AGENT_BASE_URL"] = "http://opencode.ai%s" % sc["base"]
        env["UYA_AGENT_PROXY"] = "http://127.0.0.1:%d" % port
    else:
        env["UYA_AGENT_BASE_URL"] = "http://127.0.0.1:%d%s" % (port,
                                                               sc["base"])
    env["UYA_AGENT_MODEL"] = model or sc.get("model") or FREE_MODEL
    env["UYA_AGENT_API"] = sc["api"]
    env["UYA_AGENT_CONTEXT_WINDOW"] = "200000"
    env["UYA_AGENT_MAX_TOKENS"] = "32000"
    env["UYA_AGENT_REASONING_EFFORT"] = "max"
    if sc.get("route"):
        # 测试旁路：在没有 400 现场的情况下预置一次反应式改路（D/E 钉形状用）。
        # 它只顶替「网关回了那条 400」这一个事实，Go 前缀与 -free 两条照旧。
        env["UYA_AGENT_OPENCODE_FREE_ROUTE"] = "1"
    cmd = [BIN, "--no-dsh-config", "--no-save", "--no-worktree",
           "--api-retry-max", "0", "--max-steps", "1",
           "--workspace", ws] + list(sc.get("extra", [])) + ["hi"]
    # P208：stdin 一律给 /dev/null。W 腿要喂一发 `question`（官方清单里的问
    # 人类工具），而 uya 在没有回答渠道时回的是可读文案 —— 继承 make 的终端
    # 就成了「等人来按键」，那条腿会拖到 60 s 超时。
    return subprocess.run(cmd, env=env, cwd=ws, capture_output=True,
                          text=True, timeout=60, stdin=subprocess.DEVNULL)


def assert_sid_shape(sid, req):
    if not SID_RE.match(sid):
        fail("会话 id 形状不对（ses_ + 12 位小写 hex + 14 位 base62）: %r"
             % sid, reqs=[req])
    if sid[13:16] != "ffe":
        fail("会话 id 不是时间编码（counter=1 ⇒ hex 段末三位应为 ffe）: %r"
             % sid, reqs=[req])
    comp = int(sid[4:16], 16)
    r = (~comp) & 0xffffffffffff
    n_ms = r >> 12
    now_lo = int(time.time() * 1000) % (1 << 36)
    diff = (now_lo - n_ms) % (1 << 36)
    if diff >= 60000:
        fail("会话 id 时间戳不接近当前: n_ms=%d now_lo=%d diff=%d"
             % (n_ms, now_lo, diff), reqs=[req])


def hdr_names(req):
    """落盘请求的**线上头序**（头名原样大小写）。"""
    lines = req["head"].decode("latin-1").split("\r\n")[1:]
    return [ln.split(":", 1)[0] for ln in lines if ln]


def assert_oc_headers(hdrs, req, identity=None):
    """free 那一发的**头集**：逐条等于官方抓包那 11/12 条（配了 org-id 才 12）。

    `identity` = {"org": …, "project": …}：给了就必须带上，且值逐字相等；
    没给 ⇒ `x-opencode-org-id` 不许出现、`x-opencode-project` 仍是 `global`
    —— 这一支钉的就是「两个新 env 未设置时报文与 main 逐字节相同」那条红线。
    """
    old = [k for k, _ in hdrs if k in OLD_HDRS]
    if old:
        fail("仍发了旧头: %s" % old, reqs=[req])
    if "X-Session-Id" in [k for k, _ in hdrs]:
        fail("大写 X-Session-Id 不许再发（官方只有小写 x-session-id，"
             "两条同发会让网关看到重复身份）", reqs=[req])
    want = set(OC_HDRS)
    if identity:
        want.add("x-opencode-org-id")
    names = [k for k, _ in hdrs
             if k not in ("Connection", "Host", "Content-Length")]
    if set(names) != want:
        fail("OpenCode 头集合不对: %s" % sorted(names), reqs=[req])
    if get_exact(hdrs, "User-Agent") != "opencode/latest/2.0.29/cli":
        fail("User-Agent 不对: %r" % get_exact(hdrs, "User-Agent"),
             reqs=[req])
    if get_exact(hdrs, "x-opencode-client") != "cli":
        fail("x-opencode-client 不对", reqs=[req])
    if identity:
        if get_exact(hdrs, "x-opencode-org-id") != identity["org"]:
            fail("x-opencode-org-id 没带上配置值: %r"
                 % get_exact(hdrs, "x-opencode-org-id"), reqs=[req])
        if get_exact(hdrs, "x-opencode-project") != identity["project"]:
            fail("x-opencode-project 没换成真 hash: %r"
                 % get_exact(hdrs, "x-opencode-project"), reqs=[req])
    else:
        if get_exact(hdrs, "x-opencode-project") != "global":
            fail("未配置时 project 必须仍是 global", reqs=[req])
    if get_exact(hdrs, "Content-Type") != "application/json":
        fail("Content-Type 不对", reqs=[req])
    # P206：官方是 `Accept: */*`（不是 text/event-stream），而且它落在 **Bun 的
    # 运行时尾段**（Connection 之后、Host 之前）—— 顺序由 assert_header_order 钉。
    if get_exact(hdrs, "Accept") != "*/*":
        fail("Accept 不对（官方实测 */*）: %r" % get_exact(hdrs, "Accept"),
             reqs=[req])
    if get_exact(hdrs, "Authorization") != "Bearer public":
        fail("Authorization 不对", reqs=[req])
    sids = {
        "x-opencode-session-id": get_exact(hdrs, "x-opencode-session-id"),
        "x-opencode-session": get_exact(hdrs, "x-opencode-session"),
        "x-session-affinity": get_exact(hdrs, "x-session-affinity"),
        "x-session-id": get_exact(hdrs, "x-session-id"),
    }
    vals = set(sids.values())
    if len(vals) != 1 or None in vals:
        fail("四个会话头不等或缺失: %s" % sids, reqs=[req])
    sid = vals.pop()
    assert_sid_shape(sid, req)
    assert_trace_hdrs(hdrs, req)
    return sid


def assert_trace_hdrs(hdrs, req):
    """b3 / traceparent：形状 + 同一发内两条必须共用 trace 与 span。

    抓包实测（cap133 002/003）：b3 = `<trace>-<span>-1-<parent>`、
    traceparent = `00-<trace>-<span>-01`，两发的 trace 相同（会话级）而
    span/parent 各不相同（每发新摇）。值写死成常量就等于伪造指纹，
    所以「不许是 0/全 f 这类一眼假的常量」也在这里钉。
    """
    b3 = get_exact(hdrs, "b3")
    tp = get_exact(hdrs, "traceparent")
    mb = B3_RE.match(b3 or "")
    mt = TP_RE.match(tp or "")
    if not mb:
        fail("b3 不是 zipkin 单头形 <32hex>-<16hex>-1-<16hex>: %r" % b3,
             reqs=[req])
    if not mt:
        fail("traceparent 不是 W3C 形 00-<32hex>-<16hex>-01: %r" % tp,
             reqs=[req])
    if mb.group(1) != mt.group(1) or mb.group(2) != mt.group(2):
        fail("b3 与 traceparent 的 trace/span 不同源（官方同一发里是同一对）:"
             " b3=%r traceparent=%r" % (b3, tp), reqs=[req])
    for v in (mb.group(1), mb.group(2), mb.group(3)):
        if len(set(v)) < 4:
            fail("追踪 id 看着像写死的常量: %r" % v, reqs=[req])


def assert_header_order(head, req, identity=None):
    """**逐字节比头序**：必须等于官方那一发（含小写 x-session-id 与尾段的 Accept）。

    这一条是 P206 的落点：官方 Bun 把应用头按头名 ASCII 升序排（大写在前），
    再把运行时尾段按 Connection → Accept → Host → (Accept-Encoding) →
    Content-Length 补上。少一条、错一处大小写、把 Accept 排进应用块，都会红。
    """
    lines = [ln for ln in head.decode("latin-1").split("\r\n")[1:] if ln]
    names = [ln.split(":", 1)[0] for ln in lines]
    if "Accept-Encoding" in names:
        fail("不该发 Accept-Encoding（仓内无解压器，发了就拿到解不开的 body）",
             reqs=[req])
    want = list(OFFICIAL_HDR_ORDER)
    if identity:
        want.insert(want.index("x-opencode-project"), "x-opencode-org-id")
    if names != want:
        fail("头序/大小写不是官方那一份:\n       got =%s\n       want=%s"
             % (names, want), reqs=[req])
    if get_exact(parse_headers(head), "Connection") != "keep-alive":
        fail("Connection 不是 keep-alive", reqs=[req])


def tool_names(tools, shape):
    names = []
    for t in tools:
        if not isinstance(t, dict):
            continue
        if shape == "chat":
            fn = t.get("function")
            if isinstance(fn, dict) and fn.get("name"):
                names.append(fn["name"])
        elif t.get("name"):
            names.append(t["name"])
    return names


def assert_tools(tools, shape, req, strict=False):
    if not isinstance(tools, list) or not tools:
        fail("tools 不是非空数组: %r" % (tools,), reqs=[req])
    if shape == "chat":
        bad = [t for t in tools
               if not isinstance(t, dict) or not isinstance(
                   t.get("function"), dict)]
        if bad:
            fail("chat 工具不是 {type,function:{name}} 嵌套形状", reqs=[req])
        if strict:
            # P205：官方抓包每一项都在 **function 对象的最后一个键**发
            # `"strict":false`（cap133 body+10148 起三处
            # `"strict":false}},{"type":"function","function":{`；末项
            # `..."additionalProperties":false},"strict":false}}]`）。
            # 位置也要对：加在 tools[] 顶层不算对齐。
            for t in tools:
                fn = t["function"]
                if "strict" not in fn:
                    fail("P205：tools[%r] 的 function 缺 strict 键"
                         % fn.get("name"), reqs=[req])
                if fn["strict"] is not False:
                    fail("P205：strict 必须是 false（官方实测值），实为 %r"
                         % (fn["strict"],), reqs=[req])
                if list(fn.keys())[-1] != "strict":
                    fail("P205：strict 不是 function 的最后一个键: %s"
                         % list(fn.keys()), reqs=[req])
                if "strict" in t:
                    fail("P205：strict 跑到了 tools[] 顶层（官方在 function "
                         "里）: %s" % list(t.keys()), reqs=[req])
    else:
        # responses 是扁平形状：name 在条目顶层，不能再套 function。
        bad = [t for t in tools
               if not isinstance(t, dict) or not t.get("name")
               or "function" in t]
        if bad:
            fail("responses 工具不是扁平形状（应为 tools[].name）", reqs=[req])
        if strict:
            # P205 边界：responses 一侧**没有**官方抓包（cap133 只解出 chat
            # 那条腿）⇒ 扁平形状一个字都不许跟着改，包括不许补 strict。
            hit = [t.get("name") for t in tools if "strict" in t]
            if hit:
                fail("P205：responses 腿无官方样本，tools 不该被补 strict: %s"
                     % hit[:5], reqs=[req])
    names = tool_names(tools, shape)
    hits = WHITELIST.intersection(names)
    if len(hits) < 2:
        fail("白名单工具不足 2 个: %s" % names, reqs=[req])


def assert_env_text(content, req, ws):
    if not isinstance(content, str):
        fail("system content 不是字符串", reqs=[req])
    if not content.startswith("<env>\n  Working directory: "):
        fail("system 未以 <env> 开头: %r" % content[:120], reqs=[req])
    if "</env>" not in content:
        fail("system 缺 </env>", reqs=[req])
    idx = content.find("</env>\n\n")
    if idx < 0 or not content[idx + 8:].strip():
        fail("</env> 后没有原 prompt", reqs=[req])
    if ("Working directory: " + ws) not in content:
        fail("Working directory 不是 cfg workspace: %r"
             % content[:160], reqs=[req])


def assert_no_body_metadata(data, req):
    """P205 改写 P188 的断言①（chat 侧）：官方正文里**没有** metadata 键。

    证据：cap133 caps/p2704632-003/10_plain_req.bin 的 body（22232 字节）顶层
    逐键解析只有 model/messages/tools/stream/stream_options/
    max_completion_tokens；会话身份只走四个同值的 ses_ 请求头。
    「ses_ 形状 + 四个头同值」的同源要求由 assert_oc_headers /
    assert_sid_shape 继续钉在**头**上，一个字节没放松。
    """
    if "metadata" in data:
        fail("P205：free chat 的 body 不该含 metadata（官方正文没这个键，"
             "sid 只走头）: metadata=%r keys=%s"
             % (data.get("metadata"), sorted(data.keys())), reqs=[req])
    if "reasoning_effort" in data:
        fail("P205：free chat 的 body 不该含 reasoning_effort（官方实测无此"
             "键；--effort 只在非 free 模式与 responses 腿生效）: keys=%s"
             % sorted(data.keys()), reqs=[req])


def assert_body_sid_meta(data, shape, sid, req):
    """responses 侧：继续钉**现状**（client_metadata.session_id 与头同源）。

    口径写清楚：这一条不是「官方这么发」的证据 —— cap133 没抓到官方的
    /responses 请求。它是 P205 的边界条款「缺官方样本就不许凭猜改形状」的
    回归钉：谁哪天动了 responses 的正文，这条必须响。
    """
    if shape != "responses":
        fail("assert_body_sid_meta 只该给 responses 腿调（chat 侧见 "
             "assert_no_body_metadata）", reqs=[req])
    md = data.get("client_metadata")
    if not isinstance(md, dict):
        fail("responses 腿现状：body 缺 client_metadata: keys=%s"
             % sorted(data.keys()), reqs=[req])
    got = md.get("session_id")
    if not isinstance(got, str):
        fail("responses 腿现状：client_metadata.session_id 不是字符串: %r"
             % (got,), reqs=[req])
    if got.encode("utf-8") != sid.encode("utf-8"):
        fail("responses 腿现状：client_metadata.session_id 与头 "
             "x-opencode-session 不同源: body=%r header=%r" % (got, sid),
             reqs=[req])
    assert_sid_shape(got, req)


def assert_body_sid(data, shape, sid, req):
    """按形状分流：chat 走 P205 的新事实，responses 钉现状（无官方样本）。"""
    if shape == "chat":
        assert_no_body_metadata(data, req)
    else:
        assert_body_sid_meta(data, shape, sid, req)


def tools_span(raw):
    """落盘 body 里 `"tools":` 之后那个数组的原文区间 (start, end)。

    为什么不 parse 再 dumps：P208 的判据问的就是「发出去的那一段字节是不是
    抓包原文」，走 json.loads→dumps 会把键序、空格、转义规范化掉，判据自己
    就失效了。逻辑与诊断脚本 /tmp/ot2/verify.py 同源（同一份实现，别各写一份）。
    """
    key = b'"tools":'
    i = raw.find(key)
    if i < 0:
        return (-1, -1)
    start = i + len(key)
    depth = 0
    in_str = False
    esc = False
    j = start
    while j < len(raw):
        c = raw[j:j + 1]
        if in_str:
            if esc:
                esc = False
            elif c == b"\\":
                esc = True
            elif c == b'"':
                in_str = False
        elif c == b'"':
            in_str = True
        elif c in b"[{":
            depth += 1
        elif c in b"]}":
            depth -= 1
            if depth == 0:
                return (start, j + 1)
        j += 1
    return (-1, -1)


def official_asset(reqs=None):
    """读内嵌资产本体，并钉住它的 sha256 / 字节数（漂移 = 直接红）。

    资产是这条功能的**基准**：它变了而判据还绿，就等于把门悄悄换了。
    """
    if not os.path.isfile(ASSET_TOOLS):
        fail("P208：缺内嵌资产 %s" % ASSET_TOOLS, reqs=reqs)
    with open(ASSET_TOOLS, "rb") as fh:
        blob = fh.read()
    if len(blob) != OFFICIAL_TOOLS_BYTES:
        fail("P208：内嵌资产 %d B / 应为 %d B"
             % (len(blob), OFFICIAL_TOOLS_BYTES), reqs=reqs)
    got = hashlib.sha256(blob).hexdigest()
    if got != OFFICIAL_TOOLS_SHA:
        fail("P208：内嵌资产 sha256=%s / 应为 %s"
             % (got, OFFICIAL_TOOLS_SHA), reqs=reqs)
    return blob


def capture_tools_slice():
    """抓包那一份 tools 区原文（本机 /tmp/cap133 在才有；不在返回 None）。

    为什么不在判据里硬性要求它存在：判据必须能在新机器上复现，而抓包是
    一次性现场。所以这条腿是「有就再比一层、没有就在证据行里说实话」。
    """
    if not os.path.isfile(CAP_TOOLS_REQ):
        return None
    with open(CAP_TOOLS_REQ, "rb") as fh:
        raw = fh.read()
    a, b = tools_span(raw)
    return raw[a:b] if a >= 0 else None


def assert_manifest_segment(raw, reqs, tag):
    """body 的 tools 段 == 内嵌资产原文（且资产 == 抓包切片）。"""
    a, b = tools_span(raw)
    if a < 0:
        fail("%s：落盘 body 里找不到 \"tools\": 数组" % tag, reqs=reqs)
    asset = official_asset(reqs)
    seg = raw[a:b]
    if seg != asset:
        fail("%s：tools 段不是内嵌清单原文（%d B vs %d B，首处差异在 %d）"
             % (tag, len(seg), len(asset),
                next((i for i in range(min(len(seg), len(asset)))
                      if seg[i] != asset[i]), -1)), reqs=reqs)
    cap = capture_tools_slice()
    note = "抓包不在场（未比对 /tmp/cap133）"
    if cap is not None and cap != seg:
        fail("%s：内嵌清单与抓包 tools 区不等（资产漂了）" % tag, reqs=reqs)
    if cap is not None:
        note = "与 /tmp/cap133 抓包切片逐字节相等"
    return a, b, note


def assert_official_chat_fields(data, raw, req):
    """P205 主判据：free chat 正文的顶层键集**逐键等于**官方抓包那六个。

    每条都指回 cap133 的字节（见 OFFICIAL_CHAT_KEYS 上方注释）；不做任何
    「对本实现成立」的自证 —— 键集、键值、tools[].function 的键序全部来自
    官方明文请求。
    """
    got = set(data.keys())
    if got != OFFICIAL_CHAT_KEYS:
        fail("P205：顶层键集与官方抓包不等 缺=%s 多=%s"
             % (sorted(OFFICIAL_CHAT_KEYS - got), sorted(got - OFFICIAL_CHAT_KEYS)),
             reqs=[req])
    for k in OFFICIAL_FORBIDDEN_KEYS:
        if k in data:
            fail("P205：官方正文没有键 %r，uya 仍在发: keys=%s"
                 % (k, sorted(data.keys())), reqs=[req])
    mt = data.get("max_completion_tokens")
    if mt != OFFICIAL_MAX_TOKENS:
        fail("P205：max_completion_tokens=%r（官方 body+22202 与本 env 都是 %d）"
             % (mt, OFFICIAL_MAX_TOKENS), reqs=[req])
    if data.get("stream_options") != {"include_usage": True}:
        fail("P205：stream_options 不是官方的 {include_usage:true}: %r"
             % (data.get("stream_options"),), reqs=[req])
    tools = data.get("tools") or []
    names = tool_names(tools, "chat")
    # P209 默认档主判据：没吃到 429 就**不许**换表 —— tools 一段仍是 uya 自己
    # 那 32 项，正文因此与 main 同形（清单的字节判据搬到 X/Y/Z 三条腿）。
    # 拿 P208 版产物跑这条是红的：那一版一上来就发官方 12 项。
    if len(tools) != len(UYA_TOOL_NAMES) or names != UYA_TOOL_NAMES:
        fail("P209：默认档没发 uya 自己那 32 项 缺=%s 多=%s n=%d"
             % (sorted(set(UYA_TOOL_NAMES) - set(names)),
                sorted(set(names) - set(UYA_TOOL_NAMES)), len(tools)),
             reqs=[req])
    if len(set(names)) != len(names):
        fail("P209：工具名有重复（表被拼坏了）: %s" % names, reqs=[req])
    miss = [w for w in FREE_WHITELIST_TOOLS if w not in names]
    if miss:
        fail("P209：默认档少了免费门槛白名单项: %s（实发 %s）"
             % (miss, names), reqs=[req])
    a, b = tools_span(raw)
    if a < 0:
        fail("P209：落盘 body 里找不到 \"tools\": 数组", reqs=[req])
    if raw[a:b] == official_asset([req]):
        fail("P209：未降级就把 tools 换成了官方清单（默认档不许换表）",
             reqs=[req])
    if b - a != UYA_TOOLS_BYTES:
        fail("P209：默认档 tools 段 %d B / 应为 %d B（与 main 的字节锚不符）"
             % (b - a, UYA_TOOLS_BYTES), reqs=[req])
    assert_tools(tools, "chat", req, strict=True)
    # 字节级复核：原文里 `"strict":false}` 的出现次数 == 工具条数（P205 原位）
    if raw.count(b'"strict":false}') != len(tools):
        fail("P209：原文里 `\"strict\":false}` 的条数与工具数不符: %d vs %d"
             % (raw.count(b'"strict":false}'), len(tools)), reqs=[req])
    if b'"max_tokens"' in raw or b'"reasoning_effort"' in raw \
            or b'"metadata"' in raw:
        fail("P205：原文里还留着官方不发的键（字节级复核）", reqs=[req])
    return {"span": (a, b), "drift": "默认档=uya 32 项表（未降级）",
            "names": names}


def assert_env_body(data, req, ws, shape, model=FREE_MODEL):
    """两条线共用的正文骨架：stream / model / tools / <env> 系统提示。"""
    if data.get("stream") is not True:
        fail("body.stream 不是 true: %r" % data.get("stream"), reqs=[req])
    if data.get("model") != model:
        fail("body.model 不对: %r（期望 %r）"
             % (data.get("model"), model), reqs=[req])
    # P205：free 腿的工具表一律按官方抓包查 strict（chat 查有没有、responses
    # 查有没有被误补；两条都是「按证据办事」的那一侧）。
    assert_tools(data.get("tools"), shape, req, strict=True)
    if shape == "chat":
        if "messages" not in data:
            fail("chat 场景 body 没有 messages: keys=%s"
                 % sorted(data.keys()), reqs=[req])
        msgs = data.get("messages") or []
        if not msgs or msgs[0].get("role") != "system":
            fail("messages[0] 不是 system", reqs=[req])
        assert_env_text(msgs[0].get("content") or "", req, ws)
    else:
        if "input" not in data:
            fail("responses 场景 body 没有 input: keys=%s"
                 % sorted(data.keys()), reqs=[req])
        items = data.get("input") or []
        if not isinstance(items, list) or not items:
            fail("responses 的 input 不是非空数组: %r" % (items,),
                 reqs=[req])
        # 新断言②：free 模式下系统条目的 role 是 system，不是 developer。
        sysitems = [it for it in items if isinstance(it, dict)
                    and it.get("role") in ("system", "developer")]
        if not sysitems:
            fail("断言②：responses 的 input 里没有 system 条目", reqs=[req])
        dev = [it for it in sysitems if it.get("role") != "system"]
        if dev:
            fail("断言②：free 模式 responses 的系统条目是 developer（应为 "
                 "system）: %r" % [it.get("role") for it in dev],
                 reqs=[req])
        assert_env_text(sysitems[0].get("content") or "", req, ws)


def run_free_leg(mock, env, ws, sc):
    e = dict(env)
    if not sc.get("auto"):
        e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    ident = sc.get("identity")
    if ident:
        # P206 的两个身份 env：只有这条腿设，其余 free 腿（B/C/D/E）保持不配
        # ⇒ 同一份判据里「配了才发、未配置逐字节等于 main」两面都有现场。
        e["UYA_AGENT_OPENCODE_ORG_ID"] = ident["org"]
        e["UYA_AGENT_OPENCODE_PROJECT"] = ident["project"]
    mock.reset(sc.get("rules"))
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("%s: 进程未成功返回 pong" % sc["label"], proc, reqs)
    if not reqs:
        fail("%s: mock 没收到请求" % sc["label"], proc)
    req = reqs[0]
    got = norm_line(req)
    if got != sc["want"]:
        if sc.get("route") and got == sc.get("unwant"):
            raise LegSkip("没有 400 现场时的预置改路旁路 "
                          "UYA_AGENT_OPENCODE_FREE_ROUTE=1 未被实现接受")
        fail("%s: 请求路径不对: %r（期望 %r）"
             % (sc["label"], got, sc["want"]), reqs=[req])
    host = get_exact(req["headers"], "Host")
    if host != "127.0.0.1:%d" % mock.port:
        fail("%s: Host 不是本地假网关（改路改的是 path，不是域名）: %r"
             % (sc["label"], host), reqs=[req])
    if sc.get("auto"):
        if "[opencode]" not in proc.stderr:
            fail("K: 没印自动开启兼容层的提示行", proc, reqs)
        if "已自动开启" not in proc.stderr:
            fail("K: 提示行没点名是自动开的: %r" % proc.stderr[-300:],
                 proc, reqs)
    if sc.get("minimal"):
        return ["reqs=%d path=%s（对照组只钉路径）" % (len(reqs), got)]
    sid = assert_oc_headers(req["headers"], req, ident)
    assert_header_order(req["head"], req, ident)
    data = json.loads(req["body"].decode("utf-8"))
    assert_env_body(data, req, ws, sc["shape"], sc.get("model", FREE_MODEL))
    assert_body_sid(data, sc["shape"], sid, req)
    if ident:
        return ["reqs=%d sid=%s org=%s… path=%s"
                % (len(reqs), sid, ident["org"][:12], got)]
    return ["reqs=%d sid=%s path=%s" % (len(reqs), sid, got)]


def run_legacy_leg(mock, env, ws):
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    e["UYA_AGENT_USER_AGENT"] = "legacy/9 (regression)"
    mock.reset([])
    proc = run_agent(e, mock.port, ws, LEGACY, model="legacy-model")
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("G: 进程未成功返回 pong", proc, reqs)
    if not reqs:
        fail("G: mock 没收到请求", proc)
    req = reqs[0]
    if path_of(req) != LEGACY["want"]:
        fail("G: 请求路径不对: %r（期望 %r）"
             % (path_of(req), LEGACY["want"]), reqs=[req])
    hdrs = req["headers"]
    names = [k for k, _ in hdrs]
    if get_exact(hdrs, "User-Agent") != "legacy/9 (regression)":
        fail("G: UA 被覆盖了", reqs=[req])
    old_sid = get_exact(hdrs, "Session-Id")
    old_hid = get_exact(hdrs, "x-deepseek-harness-session-id")
    if old_sid is None or old_hid is None or old_sid != old_hid:
        fail("G: 旧会话头缺失/不等", reqs=[req])
    if not old_sid.startswith("session-"):
        fail("G: 旧会话 id 形状不对: %r" % old_sid, reqs=[req])
    if get_exact(hdrs, "Authorization") != "Bearer k":
        fail("G: Authorization 不对", reqs=[req])
    for name in ("x-opencode-client", "x-opencode-project",
                 "x-opencode-org-id", "x-session-affinity", "x-session-id",
                 "x-opencode-session", "x-opencode-session-id",
                 "b3", "traceparent"):
        if name in names:
            fail("G: 不该有 opencode 头 %s" % name, reqs=[req])
    data = json.loads(req["body"].decode("utf-8"))
    if data.get("stream") is not False:
        fail("G: --no-stream 未保持 stream=false", reqs=[req])
    if data.get("model") != "legacy-model":
        fail("G: model 不对", reqs=[req])
    # 默认模式的正文会话身份仍是旧口径（不是 ses_ 同源那一套）。
    md = data.get("metadata") or {}
    if md.get("session_id") != old_sid:
        fail("G: 正文 metadata.session_id 与旧会话头不等", reqs=[req])
    # P205：字段集对齐只许发生在 free 模式 —— 默认模式的输出上限键还是
    # max_tokens，不许被换成 max_completion_tokens，也不许丢 metadata。
    if "max_tokens" not in data or "max_completion_tokens" in data \
            or "metadata" not in data:
        fail("G: P205 只许改 free 模式（默认模式 body 键集被动了）: keys=%s"
             % sorted(data.keys()), reqs=[req])

    return ["reqs=%d path=%s" % (len(reqs), path_of(req))]


def assert_no_compat(req, tag):
    """这一发**不许**是兼容层口径：无兼容层专属头、UA 不是官方口径。

    `x-opencode-session` 单独判：普通模式对 opencode.ai 的 host 也会发这一份
    防御头（值是旧口径 `session-…`），兼容层发的才是 `ses_…`。
    """
    hdrs = req["headers"]
    hit = [k for k, _ in hdrs if k in COMPAT_ONLY]
    if hit:
        fail("%s: 不该出现兼容层专属头: %s" % (tag, hit), reqs=[req])
    ua = get_exact(hdrs, "User-Agent")
    if ua is not None and ua.startswith("opencode/"):
        fail("%s: UA 被换成官方口径: %r" % (tag, ua), reqs=[req])
    sid = get_exact(hdrs, "x-opencode-session")
    if sid is not None and sid.startswith("ses_"):
        fail("%s: x-opencode-session 是兼容层的 ses_ 形状: %r"
             % (tag, sid), reqs=[req])


def run_react_leg(mock, env, ws, sc):
    """H：网关在 Go 前缀上回 400「不在目录」→ 自动改路重发，最终成功。"""
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "public"
    mock.reset([(GO_BASE, 400, NOTGO_BODY)])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("H: 改路后没拿到 pong（进程未成功收口）", proc, reqs)
    if len(reqs) != 2:
        fail("H: 期望恰好两发（Go 一发 + 改路一发），实发 %d" % len(reqs),
             proc, reqs)
    first, second = reqs
    if norm_line(first) != GO_CHAT_PATH:
        fail("H: 第一发必须留在 Go 前缀: %r" % norm_line(first),
             proc, reqs)
    if norm_line(second) != CHAT_PATH:
        fail("H: 第二发没改路到 V2: %r" % norm_line(second), proc,
             reqs)
    assert_no_compat(first, "H 第一发")
    for i, req in enumerate(reqs):
        host = get_exact(req["headers"], "Host")
        if host != "127.0.0.1:%d" % mock.port:
            fail("H: 第 %d 发改的不是 path 前缀（Host 跑偏）: %r"
                 % (i + 1, host), proc, reqs)
    if "[opencode]" not in proc.stderr or "不在 Go 目录" not in proc.stderr:
        fail("H: 没印「网关判定该模型不在 Go 目录，已改路…」那一行",
             proc, reqs)
    if proc.stderr.count("已把") != 1:
        fail("H: 改路提示每进程只许一次", proc, reqs)
    sid = assert_oc_headers(second["headers"], second)
    assert_header_order(second["head"], second)
    data = json.loads(second["body"].decode("utf-8"))
    assert_env_body(data, second, ws, sc["shape"], FREE_MODEL)
    assert_body_sid(data, sc["shape"], sid, second)
    return ["reqs=2 %s → %s sid=%s"
            % (norm_path(first), norm_path(second), sid)]


def run_stay_leg(mock, env, ws, sc):
    """I（回归钉子）：Go 目录内的 -free 模型必须留在 /zen/go/v1，不被套兼容层。

    host 现场靠明文代理伪装成 opencode.ai（见 run_agent）；这条腿在 P188 的
    「按 -free 后缀预先改路」下是红的 —— 红就红在路径被搬走 + 兼容头出现。
    """
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    mock.reset(sc.get("rules"))
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("I: 进程未成功返回 pong", proc, reqs)
    if len(reqs) != 1:
        fail("I: 目录内模型只许发一发，实发 %d" % len(reqs), proc, reqs)
    req = reqs[0]
    if norm_line(req) != sc["want"]:
        fail("I: 请求被搬离 Go 前缀: %r（期望 %r）"
             % (norm_line(req), sc["want"]), proc, reqs)
    if get_exact(req["headers"], "Host") != "opencode.ai":
        fail("I: 伪装的 host 没生效（Host 头不对）: %r"
             % get_exact(req["headers"], "Host"), proc, reqs)
    if "[opencode]" in proc.stderr:
        fail("I: 不许印改路/兼容提示行", proc, reqs)
    assert_no_compat(req, "I")
    data = json.loads(req["body"].decode("utf-8"))
    if data.get("model") != GO_CATALOG_FREE:
        fail("I: body.model 不对: %r" % data.get("model"), reqs=[req])
    # P205 的边界钉子：这条腿没套兼容层 ⇒ 正文必须还是**旧键集**（max_tokens、
    # 带 metadata、tools 里没有 strict）。免费模式的字段集一旦漏出 free 这个
    # 门（比如判据写成「模型名带 -free」），这里就会红。
    if "max_tokens" not in data or "max_completion_tokens" in data:
        fail("I: 非 free 腿的输出上限键被改了: keys=%s"
             % sorted(data.keys()), reqs=[req])
    if "metadata" not in data:
        fail("I: 非 free 腿不该丢掉 metadata.session_id: keys=%s"
             % sorted(data.keys()), reqs=[req])
    leaked = [t["function"].get("name") for t in (data.get("tools") or [])
              if isinstance(t.get("function"), dict)
              and "strict" in t["function"]]
    if leaked:
        fail("I: strict 漏到了非 free 模式: %s" % leaked[:5], reqs=[req])

    return ["reqs=1 path=%s host=opencode.ai（留在 Go · 无兼容层）"
            % norm_path(req)]


def run_keep_leg(mock, env, ws, sc):
    """J：UYA_AGENT_OPENCODE_GO_KEEP=1 ⇒ 完全不反应式改路，吃那条 400。"""
    e = dict(env)
    e["UYA_AGENT_OPENCODE_GO_KEEP"] = "1"
    e["UYA_AGENT_API_KEY"] = "k"
    mock.reset([(GO_BASE, 400, NOTGO_BODY)])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("J: GO_KEEP 下这一发本该以 400 收口", proc, reqs)
    if len(reqs) != 1:
        fail("J: GO_KEEP 下只许发一发，实发 %d" % len(reqs), proc, reqs)
    if norm_line(reqs[0]) != GO_CHAT_PATH:
        fail("J: GO_KEEP 下路径被搬走: %r" % norm_line(reqs[0]), proc, reqs)
    if "[opencode]" in proc.stderr:
        fail("J: GO_KEEP 下不许印改路提示", proc, reqs)
    if "Go 目录里没有这个免费模型" not in proc.stderr:
        fail("J: 缺那句可行动报错（400 现场要说清去哪儿）", proc, reqs)
    return ["reqs=1 path=%s（GO_KEEP 留在 Go · 报 400）"
            % norm_path(reqs[0])]


def run_once_leg(mock, env, ws, sc):
    """L：改路每进程只此一次 —— V2 也回 400 时不再改、不再发第三发。"""
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    mock.reset([(GO_BASE, 400, NOTGO_BODY), (OPENAI_BASE, 400, NOTGO_BODY)])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("L: 两条腿都 400 时本该失败收口", proc, reqs)
    if len(reqs) != 2:
        fail("L: 只许改路一次（两发），实发 %d" % len(reqs), proc, reqs)
    if norm_line(reqs[0]) != GO_CHAT_PATH:
        fail("L: 第一发必须留在 Go 前缀: %r" % norm_line(reqs[0]),
             proc, reqs)
    if norm_line(reqs[1]) != CHAT_PATH:
        fail("L: 第二发没改到 V2: %r" % norm_line(reqs[1]), proc, reqs)
    if proc.stderr.count("已把") != 1:
        fail("L: 改路提示只许印一次", proc, reqs)
    return ["reqs=2 %s → %s（不再抖动）"
            % (norm_path(reqs[0]), norm_path(reqs[1]))]


def run_fields_leg(mock, env, ws, sc):
    """N（P205 主判据）：free chat 正文的顶层键集逐键等于官方抓包。

    A/B 那两条腿给的是逐项诊断；这条钉「整个键集不多不少」，外加字节级复核
    （原文里 `\"strict\":false}` 的条数必须等于工具条数）。证据指回
    /tmp/cap133/caps/p2704632-003_opencode.ai_443/10_plain_req.bin。
    """
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    mock.reset(sc.get("rules"))
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("N: 进程未成功返回 pong", proc, reqs)
    if len(reqs) != 1:
        fail("N: 只许发一发，实发 %d" % len(reqs), proc, reqs)
    req = reqs[0]
    if norm_line(req) != sc["want"]:
        fail("N: 请求路径不对: %r（期望 %r）" % (norm_line(req), sc["want"]),
             reqs=[req])
    sid = assert_oc_headers(req["headers"], req)
    assert_header_order(req["head"], req)
    data = json.loads(req["body"].decode("utf-8"))
    assert_env_body(data, req, ws, "chat", FREE_MODEL)
    assert_no_body_metadata(data, req)
    man = assert_official_chat_fields(data, req["body"], req)
    tools = data.get("tools") or []
    names = man["names"]
    n_strict = sum(1 for t in tools
                   if isinstance(t.get("function"), dict)
                   and t["function"].get("strict") is False)
    # P206 的子现场：**同一进程两发** compat 请求必须复用同一个 trace id
    # （官方抓包 002/003 两发的 trace 相同、span 与 parent 各发不同）。
    # 现场用「显式 free + Go 前缀 + 网关回那条 400」凑出两发 compat 请求 ——
    # 反应式改路重发那一发也是兼容层口径，于是同一进程里就有两条 b3。
    e2 = dict(e)
    sc2 = dict(sc)
    sc2["base"] = GO_BASE
    mock.reset([(GO_BASE, 400, NOTGO_BODY)])
    proc2 = run_agent(e2, mock.port, ws, sc2)
    reqs2 = mock.take()
    if len(reqs2) != 2:
        fail("N: trace 复用现场凑不出两发（实发 %d）" % len(reqs2),
             proc2, reqs2)
    traces = []
    for i, req in enumerate(reqs2):
        b3 = get_exact(req["headers"], "b3")
        if b3 is None:
            fail("N: 第 %d 发没有 b3（两发都该是 compat 口径）: %s"
                 % (i + 1, hdr_names(req)), reqs=reqs2)
        traces.append(b3.split("-"))
    if traces[0][0] != traces[1][0]:
        fail("N: 同一会话两发的 trace id 不同（官方是复用的）: %s vs %s"
             % (traces[0][0], traces[1][0]), reqs=reqs2)
    if traces[0][1] == traces[1][1]:
        fail("N: 两发的 span id 相同 ⇒ span 没做到每发新摇", reqs=reqs2)
    return ["reqs=1 sid=%s keys=%s" % (sid, sorted(data.keys())),
            "默认档 tools=uya %d 项表 段[%d,%d)=%d B（未降级，与 main 同形）"
            % (len(names), man["span"][0], man["span"][1],
               man["span"][1] - man["span"][0]),
            "两发复用 trace=%s…，span %s≠%s"
            % (traces[0][0][:12], traces[0][1], traces[1][1])]


def run_429_leg(mock, env, ws, sc):
    """O（P205 文案）：429 提示不再下排除性结论，并点名网关的 error.type。

    背景（2026-12-21 cap133 现场）：同 key / 同出口 IPv4 / 同一分钟，官方 CLI
    200 pong、uya 429 ⇒「按出口 IP 配额、不是请求构造问题」这句已被证伪；
    MITM 腿里官方自己也拿到 FreeLimitGoActiveError(go_active)。判据只剩
    「与官方 CLI 同分钟对照」，所以文案必须把 error.type 报给用户。
    """
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    notes = []
    rules = [(OPENAI_BASE, 429, LIMIT429_BODY,
              {"Retry-After": str(LIMIT429_RETRY_AFTER)})]
    mock.reset(rules)
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("O: 429 必须以失败收口", proc, reqs)
    if "HTTP 429" not in proc.stderr:
        fail("O: 没报状态码那一行: %r" % proc.stderr[-400:], proc, reqs)
    if FORBIDDEN_429_PHRASE in proc.stderr:
        fail("O: 429 文案仍在下排除性结论（同分钟对照已证伪它）: %r"
             % FORBIDDEN_429_PHRASE, proc, reqs)
    if LIMIT429_TYPE not in proc.stderr:
        fail("O: 没把网关的 error.type 报给用户（区分两件事就靠它）: %r"
             % proc.stderr[-500:], proc, reqs)
    for word in ("配额窗", "指纹"):
        if word not in proc.stderr:
            fail("O: 文案缺「%s」这一种可能（两种必须并列）: %r"
                 % (word, proc.stderr[-500:]), proc, reqs)
    if "官方" not in proc.stderr:
        fail("O: 文案没给「与官方 CLI 同分钟对照」这个判据", proc, reqs)
    if "Retry-After=%d s" % LIMIT429_RETRY_AFTER not in proc.stderr:
        fail("O: 没带上响应头的 Retry-After 秒数: %r" % proc.stderr[-500:],
             proc, reqs)
    if " UTC " not in proc.stderr:
        fail("O: 没由 Retry-After 反推 UTC 时刻（sub-30 的实现必须保住）",
             proc, reqs)
    notes.append("带 Retry-After：error.type=%s 已点名、两可能并列"
                 % LIMIT429_TYPE)
    mock.reset([(OPENAI_BASE, 429, LIMIT429_BODY, {})])
    proc2 = run_agent(e, mock.port, ws, sc)
    reqs2 = mock.take()
    if proc2.returncode == 0:
        fail("O: 无 Retry-After 的 429 也该失败收口", proc2, reqs2)
    if FORBIDDEN_429_PHRASE in proc2.stderr:
        fail("O: 第二发又出现排除性断言", proc2, reqs2)
    if "没拿到可读的 Retry-After" not in proc2.stderr:
        fail("O: 缺 Retry-After 时没老实说拿不到（不许编时刻）: %r"
             % proc2.stderr[-500:], proc2, reqs2)
    notes.append("无 Retry-After：说「拿不到」而非编时刻")
    # 子现场 c：错误体不是紧凑 JSON（键与冒号之间有空格）⇒ 结构抠不出值，
    # 必须走「认得的名字」兜底。旧文案的触发面就是「名字出现在体里」，这条
    # 钉的是覆盖面不因为 P205 的重写而变窄。
    loose = json.dumps(json.loads(LIMIT429_BODY.decode()),
                       indent=1).encode()
    mock.reset([(OPENAI_BASE, 429, loose,
                 {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
    proc3 = run_agent(e, mock.port, ws, sc)
    reqs3 = mock.take()
    if proc3.returncode == 0:
        fail("O: 非紧凑错误体的 429 也该失败收口", proc3, reqs3)
    if LIMIT429_TYPE not in proc3.stderr:
        fail("O: 非紧凑 JSON 下没走名字兜底（提示覆盖面变窄了）: %r"
             % proc3.stderr[-500:], proc3, reqs3)
    if FORBIDDEN_429_PHRASE in proc3.stderr:
        fail("O: 兜底那一支又冒出排除性断言", proc3, reqs3)
    notes.append("非紧凑 JSON：名字兜底仍点名 %s" % LIMIT429_TYPE)
    return notes


def quiet_note_text(stderr):
    """只留 uya 自己写的提示行。

    `out_diag` 会把假网关的**原文错误体**按 `body: …` 抄进 stderr（流式那条
    收口路上），那是「网关说了什么」，不是「uya 编了什么」。第四态问的正是
    后者，所以先把预览行摘掉再判「有没有编一个名字」。
    """
    keep = []
    for ln in stderr.splitlines():
        if ln.startswith("body: ") or ln.startswith("model/gateway error: "):
            continue
        keep.append(ln)
    return "\n".join(keep)


def run_429_quiet_leg(mock, env, ws, sc):
    """P（429 第四态）：认不出 error.type ⇒ 不编名字、不谈原因，只报窗口。

    `oc_429_note` 有一条 O 腿没盖到的路径：`oc_errtype_into` 与
    `oc_errtype_name` 都落空。改动前它一个字都不印（连响应头明写的
    Retry-After 也吞了）；现在要求「只报事实」——窗口那一截照印，原因一句不提。
    第二发是诱饵体（无关 `"type"` 排在 error 对象外），钉的是锚点收紧之后
    不会把 `WeirdThing` 当成网关的错误名印出去。
    """
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    notes = []
    for tag, body in (("无名体", QUIET429_BODY),
                      ("无关 type 排前面", DECOY429_BODY)):
        mock.reset([(OPENAI_BASE, 429, body,
                     {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
        proc = run_agent(e, mock.port, ws, sc)
        reqs = mock.take()
        if proc.returncode == 0:
            fail("P: %s 的 429 必须以失败收口" % tag, proc, reqs)
        if not reqs:
            fail("P: %s：假网关一发都没收到" % tag, proc, reqs)
        if "HTTP 429" not in proc.stderr:
            fail("P: %s：没报状态码那一行: %r" % (tag, proc.stderr[-400:]),
                 proc, reqs)
        note = quiet_note_text(proc.stderr)
        if TYPE_LINE_MARK in note:
            fail("P: %s：抠不出类型却仍印了 %r（等于编一个名字）: %r"
                 % (tag, TYPE_LINE_MARK, note[-400:]), proc, reqs)
        for name in INVENTED_NAMES:
            if name in note:
                fail("P: %s：印了这一发体里根本不存在的错误名 %r: %r"
                     % (tag, name, note[-400:]), proc, reqs)
        for word in CAUSE_MARKS:
            if word in note:
                fail("P: %s：认不出 error.type 还在咬死原因（出现 %r）: %r"
                     % (tag, word, note[-400:]), proc, reqs)
        if FORBIDDEN_429_PHRASE in note:
            fail("P: %s：又冒出那句排除性断言" % tag, proc, reqs)
        want = "Retry-After=%d s" % LIMIT429_RETRY_AFTER
        if want not in note:
            fail("P: %s：窗口那一截没印出来（缺 %r）: %r"
                 % (tag, want, note[-400:]), proc, reqs)
        if " UTC " not in note:
            fail("P: %s：没由 Retry-After 反推 UTC 时刻: %r"
                 % (tag, note[-400:]), proc, reqs)
        notes.append("%s：无 error.type、无原因，只报 %s + UTC 时刻"
                     % (tag, want))
    return notes


def run_missid_in_leg(mock, env, ws, sc):
    """S（P206 的正腿）：门内遇到 §4.7 那条 400 ⇒ 必须点名 x-opencode-session。

    现场（docs/opencode-v2-free-tier.md §4.7，2026-12-21 复测）：Go 端点对缺
    `x-opencode-session` 的请求一律 400，回体**只有 message 这一句**
    （`Request is missing x-opencode-session and cannot be routed efficiently`），
    里面并没有 `MissingSessionID` 这个串。改动前 `oc_err_hint` 只认那个串
    ⇒ free 模式下这一发**一个字都不提示**（拿 main 的产物跑这条就是红的）。
    改后：门内必须印出点名那个头名、并且给出「去哪儿开」的可行动下一步。
    """
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    mock.reset([(OPENAI_BASE, 400, MISS_SID_BODY, {})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("S: 400 必须以失败收口", proc, reqs)
    if len(reqs) != 1:
        fail("S: 只许发一发，实发 %d" % len(reqs), proc, reqs)
    if "HTTP 400" not in proc.stderr:
        fail("S: 没报状态码那一行: %r" % proc.stderr[-400:], proc, reqs)
    note = quiet_note_text(proc.stderr)
    if MISS_SID_NAME_MARK not in note:
        fail("S: 门内没点名 x-opencode-session（网关说的就是那个头）: %r"
             % note[-400:], proc, reqs)
    if "UYA_AGENT_OPENCODE_FREE=1" not in note:
        fail("S: 提示没给「去哪儿开」这一步 ⇒ 不可行动: %r" % note[-400:],
             proc, reqs)
    hint = [ln for ln in note.splitlines() if ln.startswith("  （")]
    if not hint:
        fail("S: 没有解释行（提示族被门挡掉了？）: %r" % note[-400:],
             proc, reqs)
    return ["reqs=1 门内点名 %s + 给出开关" % MISS_SID_NAME_MARK]


def run_missid_out_leg(mock, env, ws, sc):
    """T（P206 的反腿）：门外（非 free 且非 opencode host）同一发 400 ⇒ 沉默。

    钉的是「放宽触发面」的副作用：新判据认的是 message 正文那句
    `Request is missing x-opencode-session`，而第三方 OpenAI 兼容网关完全可能
    回一句带同样字样的话。那时对非 opencode 的提供方讲 opencode 的会话头就是
    指鹿为马 ⇒ 门外必须与 main 的默认模式输出逐字一致：只有状态码那一行。
    """
    e = nonfree_env(env)
    mock.reset([(OPENAI_BASE, 400, MISS_SID_BODY, {})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("T: 400 必须以失败收口", proc, reqs)
    if len(reqs) != 1:
        fail("T: 只许发一发，实发 %d" % len(reqs), proc, reqs)
    assert_no_compat(reqs[0], "T")
    if "HTTP 400" not in proc.stderr:
        fail("T: 没报状态码那一行: %r" % proc.stderr[-400:], proc, reqs)
    note = quiet_note_text(proc.stderr)
    for word in (MISS_SID_NAME_MARK, "ses_", "兼容模式"):
        if word in note:
            fail("T: 门外还在说 opencode 会话头的话（出现 %r）: %r"
                 % (word, note[-400:]), proc, reqs)
    for ln in note.splitlines():
        if ln.startswith("  （") and "重试预算已用尽" not in ln:
            fail("T: 门外多印了解释行: %r" % ln, proc, reqs)
    return ["reqs=1 门外无声：%s / ses_ / 兼容模式 一个字不印"
            % MISS_SID_NAME_MARK]


def nonfree_env(env):
    """非 free 现场：不碰 UYA_AGENT_OPENCODE_FREE（base_env 已摘掉），model
    不带 -free ⇒ 兼容层的 auto 判定（V2 端点 + -free）也不开。UA 与验收工人
    的探针同一份。"""
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    e["UYA_AGENT_USER_AGENT"] = "legacy/9"
    return e


def run_gate_off_leg(mock, env, ws, sc):
    """R（提示族的门 · 门外）：非 free 且 host 不是 opencode.ai ⇒ 一字不多印。

    现场（2026-12-21 验收实测，main 的 45425bd 同样复现）：假网关回第三方
    OpenAI 兼容形状的 429（`{"error":{"type":"rate_limit_exceeded"}}`，带
    Retry-After），旧代码 `oc_err_hint` 没有门 ⇒ 对 OpenRouter / DSH 这类
    提供方也印「（免费档的 429 有两种可能…没被免费档放行」。改后门外必须与
    main 的默认模式输出逐字节一致：只有状态码与「重试预算已用尽」两行。
    """
    e = nonfree_env(env)
    mock.reset([(OPENAI_BASE, 429, RL429_BODY,
                 {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("R: 429 必须以失败收口", proc, reqs)
    if len(reqs) < 1:
        fail("R: 假网关一发都没收到", proc, reqs)
    if "HTTP 429" not in proc.stderr:
        fail("R: 没报状态码那一行: %r" % proc.stderr[-400:], proc, reqs)
    note = quiet_note_text(proc.stderr)
    for word in FREE_ONLY_WORDS + (TYPE_LINE_MARK, "Retry-After"):
        if word in note:
            fail("R: 门外还在说 opencode 的话（出现 %r）: %r"
                 % (word, note[-400:]), proc, reqs)
    for ln in note.splitlines():
        if ln.startswith("  （") and "重试预算已用尽" not in ln:
            fail("R: 门外多印了解释行: %r" % ln, proc, reqs)
    return ["reqs=%d 门外无声：%s / error.type= / Retry-After 一个字不印"
            % (len(reqs), FREE_ONLY_WORDS[0])]


def run_gate_host_leg(mock, env, ws, sc):
    """Q（提示族的门 · 门内但 free 为假）：host=opencode.ai ⇒ 报窗口不提免费档。

    反证面：如果门被写成「只认 free 位」，这条现场会被整段沉默 —— 那等于把
    P205 立的「把网关 error.type 交给用户」在 opencode Go 目录（非 free 也常
    打它）上砍掉。所以门内断言「该说的都在」，门外才有 R。
    """
    e = nonfree_env(env)
    mock.reset([(OPENAI_BASE, 429, RL429_BODY,
                 {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("Q: 429 必须以失败收口", proc, reqs)
    if len(reqs) != 1:
        fail("Q: 只许发一发，实发 %d" % len(reqs), proc, reqs)
    if get_exact(reqs[0]["headers"], "Host") != "opencode.ai":
        fail("Q: 伪装的 host 没生效: %r" % norm_line(reqs[0]), proc, reqs)
    assert_no_compat(reqs[0], "Q")     # free 必须是关的，否则这条钉不到门
    note = quiet_note_text(proc.stderr)
    if "免费档" in note:
        fail("Q: 非 free 模式还在说「免费档」: %r" % note[-400:], proc, reqs)
    for want in ("两种可能", "error.type=%s" % RL429_TYPE,
                 "Retry-After=%d s" % LIMIT429_RETRY_AFTER, " UTC "):
        if want not in note:
            fail("Q: 门内该说的没印（缺 %r）: %r" % (want, note[-400:]),
                 proc, reqs)
    return ["reqs=1 host=opencode.ai free=off：报窗口与 error.type，不提免费档"]


def sse_tool_call_body(calls):
    """一发带 tool_calls 的 chat SSE（P208 的 V/W 腿用）。

    形状按 net/llm.uya 的 delta.tool_calls 解析器给：index / id / type /
    function{name, arguments}；arguments 一帧给全（解析器按片段反转义后拼接，
    整段给等价）。finish_reason=tool_calls。
    """
    frame = {"choices": [{"index": 0, "delta": {"role": "assistant",
             "tool_calls": [
                 {"index": i, "id": cid, "type": "function",
                  "function": {"name": name, "arguments": json.dumps(args)}}
                 for i, (cid, name, args) in enumerate(calls)]}}]}
    done = {"choices": [{"index": 0, "delta": {},
            "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1,
                      "total_tokens": 2}}
    out = b""
    for obj in (frame, done):
        out += b"data: " + json.dumps(obj).encode() + b"\n\n"
    out += b"data: [DONE]\n\n"
    return out


def _take_tool_results(reqs, tag, want_n):
    """拿回传发的 body 与 role=tool 结果文本（入站映射的落盘证据）。"""
    if len(reqs) != want_n:
        fail("%s：期望恰好 %d 发（tool_call 一发 + 结果回传一发），实发 %d"
             % (tag, want_n, len(reqs)), reqs=reqs)
    d = json.loads(reqs[1]["body"].decode("utf-8"))
    msgs = d.get("messages") or []
    results = [m.get("content") or "" for m in msgs
               if isinstance(m, dict) and m.get("role") == "tool"]
    return d, "\n".join(results)


def _run_seq_leg(mock, env, ws, sc, seq):
    """V/W 共用现场：free 显式开、第一发喂 tool_calls、第二发回正文。"""
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    sc2 = dict(sc)
    sc2["extra"] = list(sc.get("extra", [])) + ["--max-steps", "3"]
    mock.reset(seq=seq)
    proc = run_agent(e, mock.port, ws, sc2)
    return proc, mock.take()


def run_map_inbound_leg(mock, env, ws, sc):
    """V（P208 入站映射）：官方名/官方参数形态 → uya 的既有分派。

    证据在**第二发的 role=tool 正文**里：
      * `websearch{"query":…}` ⇒ web_search 的「缺凭据」错误
        （WEB_PROVIDER_CREDENTIAL_MISSING）—— 这一句发生在任何联网之前
        （webx.uya 在凭据检查后才发请求），而 queries 参数检查在它之前，
        所以能同时证明「名字翻对了 + query→queries 数组建对了」；
      * `shell{"command":…}` ⇒ bash 真跑出了 stdout 与 [exit code: 0]。
    """
    seq = [(200, sse_tool_call_body([
                ("call_v1", "websearch", {"query": "uya agent"}),
                ("call_v2", "shell",
                 {"command": "printf oc-shell-ok\\n", "workdir": ws}),
                ("call_v3", "read", {"path": "no-such-p208.txt"}),
            ]), "text/event-stream", {}),
           (200, sse_body("done"), "text/event-stream", {})]
    proc, reqs = _run_seq_leg(mock, env, ws, sc, seq)
    if proc.returncode != 0 or "done" not in proc.stdout:
        fail("V: 进程未正常收口（rc=%d）stdout=%r"
             % (proc.returncode, proc.stdout[-200:]), proc, reqs)
    _, text = _take_tool_results(reqs, "V", 2)
    if "WEB_PROVIDER_CREDENTIAL_MISSING" not in text:
        fail("V: websearch 没被翻进 web_search 分派（没有 uya 的缺凭据那句）"
             ": %r" % text[-400:], proc, reqs)
    if "oc-shell-ok" not in text or "[exit code: 0]" not in text:
        fail("V: shell 没被翻进 bash 分派（没有命令输出 / 退出码）: %r"
             % text[-400:], proc, reqs)
    # 同名族：官方 `read{"path":…}` 必须走 uya 的 read（`file_path` 那条键）。
    # 没翻译的话 fs_tool_read 会先报「file_path must be a non-empty string」，
    # 翻译对了才会去 stat 那个文件 ⇒ 两句错文案正好把两种结果分开。
    if "file_path must be" in text:
        fail("V: read 的官方键 path 没翻成 file_path（uya 报了缺键）: %r"
             % text[-400:], proc, reqs)
    if "no-such-p208.txt" not in text or "file not found" not in text:
        fail("V: read{\"path\":…} 没被当成 uya 的 read 处理: %r"
             % text[-400:], proc, reqs)
    return ["reqs=2 tool 结果=%d 段：websearch→web_search（缺凭据文案）+ "
            "shell→bash（真跑）+ read{path}→file_path（file not found）"
            % text.count("\n"),
            "默认档不印清单提示行：%s"
            % ("是" if (DOWN_NOTE_MARK not in proc.stderr and
                        FORCED_NOTE_MARK not in proc.stderr) else "否")]


def run_map_unsupported_leg(mock, env, ws, sc):
    """W（P208 兜底）：没有实现的那一类要回**可读**的 error，不崩、不静默。

    `question`（官方形态没有 id/multi_select）落到 uya 的 ask_user_question：
    无人值守的进程里没有回答渠道 ⇒ 可读文案。`execute` 在 uya 没有对应实现
    ⇒ 一句话说明白去哪儿找替代，参数一个字节没执行。
    """
    seq = [(200, sse_tool_call_body([
                ("call_w1", "question",
                 {"questions": [{"question": "选哪个？", "header": "选",
                                 "options": [{"label": "A", "description":
                                              "甲"},
                                             {"label": "B", "description":
                                              "乙"}]}]}),
                ("call_w2", "execute", {"code": "print(1)"}),
            ]), "text/event-stream", {}),
           (200, sse_body("done"), "text/event-stream", {})]
    proc, reqs = _run_seq_leg(mock, env, ws, sc, seq)
    if proc.returncode != 0:
        fail("W: 进程以 rc=%d 收口（兜底不许把轮次打死）"
             % proc.returncode, proc, reqs)
    _, text = _take_tool_results(reqs, "W", 2)
    if "no answer channel" not in text:
        fail("W: question 没有给出「没有回答渠道」的可读文案: %r"
             % text[-400:], proc, reqs)
    if "has no uya implementation" not in text or '"execute"' not in text:
        fail("W: execute 没有给出点名它无对应的 error: %r" % text[-400:],
             proc, reqs)
    if "print(1)" in text:
        fail("W: execute 的参数竟被执行了（必须什么都不跑）", proc, reqs)
    return ["reqs=2：question→ask_user_question（no answer channel）+ "
            "execute→明确 error，rc=0"]


def _free_env(env):
    """降级那几条腿共用的现场：显式开兼容层 + 匿名 public key。"""
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    return e


def _tools_digest(raw):
    """该发的 (tools 段区间, 项数, 名字列表) —— 每条降级腿都要逐发报这个摘要。"""
    d = json.loads(raw.decode("utf-8"))
    tools = d.get("tools") or []
    a, b = tools_span(raw)
    return (a, b), len(tools), tool_names(tools, "chat")


def _429_seq(tail=None):
    """官方 FreeUsageLimitError 那一发 429（带 Retry-After）打头的回话序列。"""
    head = [(429, LIMIT429_BODY, "application/json",
             {"Retry-After": str(LIMIT429_RETRY_AFTER)})]
    return head + list(tail or [])


def run_downgrade_leg(mock, env, ws, sc):
    """X（P209 判据本体）：首试 32 项 → 429 → 自动换官方清单重试同一发。

    发数恰好 2（既不多试一次，也没有直接收口）；第二发的 tools 段**逐字节等于**
    内嵌资产；两发在 tools 段之外逐字节相同 ⇒ 降级只许动那一段。全程带
    `--api-retry-max 0` 还能拿到 200 正文，就是「这次重发不占失败预算」的直接
    证据；顺带钉「重试预算已用尽」那句不出现。
    """
    e = _free_env(env)
    mock.reset(seq=_429_seq([(200, sse_body("pong"), "text/event-stream",
                              {})]))
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if len(reqs) != 2:
        fail("X：期望恰好 2 发（32 项首试 + 清单重试），实发 %d"
             % len(reqs), proc, reqs)
    (a1, b1), n1, names1 = _tools_digest(reqs[0]["body"])
    if names1 != UYA_TOOL_NAMES:
        fail("X：首试那发不该已经是官方清单: %s" % names1[:8], proc, reqs)
    (a2, b2), n2, names2 = _tools_digest(reqs[1]["body"])
    assert_manifest_segment(reqs[1]["body"], reqs, "X 重试发")
    if names2 != OFFICIAL_TOOL_NAMES:
        fail("X：重试发的名字/顺序不等于官方 12 项: %s" % names2, proc, reqs)
    if (reqs[0]["body"][:a1] != reqs[1]["body"][:a2]
            or reqs[0]["body"][b1:] != reqs[1]["body"][b2:]):
        fail("X：降级除了 tools 段之外还动了别的字节（P205/P206 对齐回退了）",
             proc, reqs)
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("X：降级重试后没拿到 200 正文（rc=%d）" % proc.returncode,
             proc, reqs)
    if DOWN_NOTE_MARK not in proc.stderr:
        fail("X：没印「已改用官方 12 项工具清单重试」那一行", proc, reqs)
    if DOWN_SWITCH_MARK not in proc.stderr:
        fail("X：那一行没点名逃生门 UYA_AGENT_OPENCODE_MANIFEST", proc, reqs)
    if "重试预算已用尽" in proc.stderr:
        fail("X：降级被算进了 --api-retry-max 的失败预算", proc, reqs)
    return ["reqs=2 r1=%d项/%dB → r2=%d项/%dB（r2 段 == 内嵌清单原文）"
            % (n1, b1 - a1, n2, b2 - a2),
            "两发除 tools 段外逐字节相同；提示行印了；失败预算未占"]


def run_downgrade_once_leg(mock, env, ws, sc):
    """Y（P209 每进程一次）：降级之后同进程的后续请求**直接**发官方清单。

    现场：429 → 清单重试（回一发 tool_call）→ 第三次请求。判据是「3 发里只有
    第 1 发是 32 项、后两发都是清单原文，而假网关只回了 1 次 429、提示只印 1 次」。
    状态机若丢（每发都先首试），这里会变成 4 发且第三发是 32 项 —— 正是这条腿
    要钉的「别每次请求都白打一发」。
    """
    e = _free_env(env)
    sc2 = dict(sc)
    sc2["extra"] = list(sc.get("extra", [])) + ["--max-steps", "3"]
    mock.reset(seq=_429_seq([
        (200, sse_tool_call_body([("call_y1", "read",
                                   {"path": "no-such-y.txt"})]),
         "text/event-stream", {}),
        (200, sse_body("pong"), "text/event-stream", {})]))
    proc = run_agent(e, mock.port, ws, sc2)
    reqs = mock.take()
    if len(reqs) != 3:
        fail("Y：期望 3 发（429 首试 + 清单重试 + 后续一步），实发 %d"
             % len(reqs), proc, reqs)
    digests = []
    for i, r in enumerate(reqs):
        (a, b), n, names = _tools_digest(r["body"])
        digests.append("r%d=%d项/%dB" % (i + 1, n, b - a))
        if i == 0:
            if names != UYA_TOOL_NAMES:
                fail("Y：首试那发不是 uya 32 项表: %s" % names[:8],
                     proc, reqs)
            continue
        if names != OFFICIAL_TOOL_NAMES:
            fail("Y：第 %d 发没沿用官方清单（状态机丢了？）: %s"
                 % (i + 1, names[:8]), proc, reqs)
        if r["body"][a:b] != official_asset(reqs):
            fail("Y：第 %d 发的 tools 段不是内嵌清单原文" % (i + 1),
                 proc, reqs)
    if proc.stderr.count(DOWN_NOTE_MARK) != 1:
        fail("Y：降级提示印了 %d 次（每进程每 (base, model) 只许一次）"
             % proc.stderr.count(DOWN_NOTE_MARK), proc, reqs)
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("Y：没在清单档上拿到 pong", proc, reqs)
    return ["reqs=3 " + " ".join(digests) + "；假网关只回了 1 发 429",
            "降级提示行数=1 ⇒ 第 3 发没有再先吃 429"]


def run_manifest_forced_leg(mock, env, ws, sc):
    """Z（P209 forced）：MANIFEST=1 ⇒ 只发 1 发、直接官方清单（不试 32 项）。"""
    e = _free_env(env)
    e["UYA_AGENT_OPENCODE_MANIFEST"] = "1"
    mock.reset([])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if len(reqs) != 1:
        fail("Z：forced 档只该发 1 发（不必先吃那发 429），实发 %d"
             % len(reqs), proc, reqs)
    (a, b), n, names = _tools_digest(reqs[0]["body"])
    assert_manifest_segment(reqs[0]["body"], reqs, "Z")
    if names != OFFICIAL_TOOL_NAMES:
        fail("Z：forced 档的 tools 不是官方 12 项: %s" % names, proc, reqs)
    if FORCED_NOTE_MARK not in proc.stderr:
        fail("Z：没印 forced 那一档的提示行", proc, reqs)
    if DOWN_NOTE_MARK in proc.stderr:
        fail("Z：forced 档却印了降级事件那一行（根本没吃 429）", proc, reqs)
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("Z：forced 那一发没拿到 pong", proc, reqs)
    return ["reqs=1 r1=%d项/%dB == 内嵌清单原文（forced，未打 429 首试）"
            % (n, b - a)]


def run_manifest_off_leg(mock, env, ws, sc):
    """U（P209 off 档）：MANIFEST=0 ⇒ 429 之后**不降级、不重试**。

    钉三件事：只发 1 发、那一发仍是 uya 32 项表、既有 429 文案照旧（点名网关的
    error.type 与 Retry-After 窗口），且降级提示一个字都不出现。
    """
    e = _free_env(env)
    e["UYA_AGENT_OPENCODE_MANIFEST"] = "0"
    mock.reset(seq=_429_seq())
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if len(reqs) != 1:
        fail("U：off 档只许发 1 发（不许降级重发），实发 %d" % len(reqs),
             proc, reqs)
    _, n, names = _tools_digest(reqs[0]["body"])
    if names != UYA_TOOL_NAMES:
        fail("U：off 档的 tools 不是 uya 32 项表: %s" % names[:8], proc, reqs)
    if DOWN_NOTE_MARK in proc.stderr:
        fail("U：off 档还印了降级提示", proc, reqs)
    if proc.returncode == 0:
        fail("U：429 必须以失败收口", proc, reqs)
    for want in ("HTTP 429", "error.type=%s" % LIMIT429_TYPE,
                 "Retry-After=%d s" % LIMIT429_RETRY_AFTER):
        if want not in proc.stderr:
            fail("U：既有 429 文案缺 %r: %r" % (want, proc.stderr[-300:]),
                 proc, reqs)
    return ["reqs=1 tools=uya %d 项表 / 429 不降级、不重试、不印提示行" % n]


def run_downgrade_gate_leg(mock, env, ws, sc):
    """AA（P209 门控）：非 free + 非 opencode host 的 429 ⇒ 绝不降级。

    与 R 腿同一条纪律的另一半：R 钉「门外不多印话」，这条钉「门外不多发请求」。
    第三方形状的 429（rate_limit_exceeded）打在 127.0.0.1 上时必须只有 1 发、
    仍是 uya 32 项表，且 stderr 里不出现任何清单/降级的话。
    """
    e = nonfree_env(env)
    mock.reset([(OPENAI_BASE, 429, RL429_BODY,
                 {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if len(reqs) != 1:
        fail("AA：门外网关的 429 触发了降级重发（实发 %d）" % len(reqs),
             proc, reqs)
    _, n, names = _tools_digest(reqs[0]["body"])
    if names != UYA_TOOL_NAMES:
        fail("AA：门外那发的 tools 被换掉了: %s" % names[:8], proc, reqs)
    for mark in (DOWN_NOTE_MARK, FORCED_NOTE_MARK, "官方 12 项"):
        if mark in proc.stderr:
            fail("AA：门外印了清单相关的话（出现 %r）" % mark, proc, reqs)
    return ["reqs=1 门外不降级：tools=uya %d 项表 / 无清单提示" % n]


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
