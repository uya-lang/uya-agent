#!/usr/bin/env python3
"""共享 harness：OpenCode V2 免费档验收的假网关与通用断言家族。

被 `testdata/opencode_native_selftest.py`（入口 + 场景表）与
`testdata/oc_selftest_legs.py`（27 条腿）共用。这里放的是：

  * 判据指向的官方抓包常量（头序 / 键集 / 字节锚 / 工具表）；
  * `MockServer` —— 只听 127.0.0.1 的假网关，按发数或 path 前缀决定怎么回，
    并把落盘的**原始请求字节**交给判据；
  * 报文组装（sse / json / responses / tool_call 四种回话体）；
  * 线上报文的解析与**通用** `assert_*` 家族（被 ≥2 条腿或 ≥2 个族共用的
    那些：头集、头序、sid 形状、`<env>` 正文骨架、工具表 strict、非兼容层
    反证、429 提示行的脱敏）；
  * env 组装（`base_env` / `nonfree_env` / `_free_env`）与 `run_agent`。

判据本身（每条腿问什么）在 legs 文件；本文件只保证「同一份事实、同一把尺」。
搬移前后每个函数逐字节相同（见 CODING.md §1.3 与本轮的验收报告）。
"""
import hashlib
import json
import os
import re
import socket
import subprocess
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


# 注：只有 G 腿的现场跟着 harness 走（其余场景表在入口）——
# `run_legacy_leg` 直接读它，放入口会让 legs 反向 import 入口。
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
    # RSI 出厂默认已经翻成开。这 27 条腿钉的是**线上报文形状**，起点必须是老
    # 默认（monitor、不驱动改仓循环），否则 G 腿那种「默认模式回归」判据读的
    # 就不是默认。走 make 时这值是导出的，脚本单独跑也要自己钉一次。
    env["UYA_AGENT_RSI"] = "0"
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


def nonfree_env(env):
    """非 free 现场：不碰 UYA_AGENT_OPENCODE_FREE（base_env 已摘掉），model
    不带 -free ⇒ 兼容层的 auto 判定（V2 端点 + -free）也不开。UA 与验收工人
    的探针同一份。"""
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    e["UYA_AGENT_USER_AGENT"] = "legacy/9"
    return e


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


def _free_env(env):
    """降级那几条腿共用的现场：显式开兼容层 + 匿名 public key。"""
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    return e
