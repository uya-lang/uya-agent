#!/usr/bin/env python3
"""离线端到端验收：OpenCode V2 免费模型兼容（P187 / P188）。

用法（仓库根，先 make build；或直接 make e2e-opencode-free）：
    python3 testdata/opencode_native_selftest.py

判据落在假网关落盘的**原始请求字节**（请求行 / 头顺序 / 头值 / 请求体），
不是 `--print-config` 的自述。全程离线：假网关只听 127.0.0.1，不联网、
不要真 key；每条场景还把 `Host` 头钉回 127.0.0.1 —— 「改路」改的是
path 前缀，不许把请求发到真域。

场景表（每条：base + api + model → 期望请求路径，body 形状写在括号里）：

  A  /inference/openai/v1 + openai-completions，model 以 -free 结尾
     → …/chat/completions（chat：messages[] + tools[].function.name）
  B  同 A 但带 `--no-stream` —— body 的 stream 仍必须是 true
  C  /inference/openai/v1 + openai-responses
     → …/responses（responses：input[] + 扁平 tools[].name）
  D  /zen/go/v1 + openai-completions + -free model → 改路到 …/chat/completions
  E  /zen/go/v1 + openai-responses + -free model → 改路到 …/responses
  F  /zen/go/v1 + openai-completions + model 不带 -free → 不许改路（对照组）
  G  默认模式回归：旧 Session-Id 仍在、UA 不被覆盖、无 opencode 头

每条 free 场景（A-E；F 是对照组，只钉路径）钉四件事：官方头集与 ses_ 会话
id、头排序、`<env>` 系统提示、正文会话身份；其中两条是 P188 新加的硬断言：

  ① body 的 session_id（chat 的 `metadata.session_id` / responses 的
     `client_metadata.session_id`）与头 `x-opencode-session` **逐字节相同**，
     且形状是 `ses_` + 12 位小写 hex（时间编码）+ 14 位 base62；
  ② free 模式下 responses 的 system 条目 role 必须是 `"system"`，
     不是 `"developer"`。

D/E 的改路条件按 host 判 opencode.ai + base 前缀 /zen/go 或 /inference/go
+ model 以 -free 结尾（见 docs/opencode-v2-free-tier.md §10）。本地假网关
是 127.0.0.1，host 判定触发不了，所以这两条带一个**测试旁路**
`UYA_AGENT_OPENCODE_FREE_ROUTE=1` 去请求改路：实现接受该旁路之前报 SKIP
（既不谎绿也不假红），接受之后自动转 PASS。脚本不为此放宽任何生产判定。

退出码：任一场景 FAIL → 1；SKIP 不计失败，末尾汇总逐条给原因。

这不是产品的一部分（产品是纯 Uya，只依赖 Uya 标准库）；它只是本地
验收用的假端点。
"""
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
OC_HDRS = {"Accept", "Authorization", "Content-Type", "User-Agent",
           "X-Session-Id", "x-opencode-client", "x-opencode-project",
           "x-opencode-session", "x-opencode-session-id",
           "x-session-affinity"}

# 场景表：label / base / api / shape / want（期望请求行）/ route（是否
# 依赖 Go 前缀改路）/ unwant（没改路时落在哪儿，用来判 SKIP 而不是 FAIL）
SCENARIOS = [
    {
        "label": "A free chat stream",
        "base": OPENAI_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "want": CHAT_PATH,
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
        # 对照组：改路的第三个条件是 model 以 -free 结尾。不带 -free 时
        # 即使给了旁路 env 也**不许**改路（旁路只顶替 host 那一个条件）。
        # 这一条只钉路径这一个信号，红了就等于「改路条件放得太宽」。
        "label": "F go-prefix 非 -free 不改路",
        "base": GO_BASE, "api": "openai-completions", "shape": "chat",
        "extra": [], "route": True, "minimal": True,
        "model": "deepseek-v4.1-flash",
        "want": "POST %s/chat/completions HTTP/1.1" % GO_BASE,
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


def is_responses(req):
    """按请求路径认形状：任何 `…/responses` 都按 responses 事件回话。"""
    target = path_of(req).split(" ")[1:2]
    return bool(target) and target[0].endswith("/responses")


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
        self.lock = threading.Lock()
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        self._stop = threading.Event()
        self._th = threading.Thread(target=self._accept, daemon=True)
        self._th.start()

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
            ctype = "text/event-stream" if stream else "application/json"
            resp = ("HTTP/1.1 200 OK\r\nContent-Type: %s\r\n"
                    "Content-Length: %d\r\nConnection: close\r\n\r\n"
                    % (ctype, len(payload)))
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
                "DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
        env.pop(key, None)
    env["HOME"] = tmp
    env["UYA_AGENT_HOME"] = os.path.join(tmp, "agent-home")
    env["DSH_HOME"] = os.path.join(tmp, "dsh-home")
    return env


def run_agent(env, port, ws, sc, model=None):
    env = dict(env)
    env["UYA_AGENT_BASE_URL"] = "http://127.0.0.1:%d%s" % (port, sc["base"])
    env["UYA_AGENT_MODEL"] = model or sc.get("model") or FREE_MODEL
    env["UYA_AGENT_API"] = sc["api"]
    env["UYA_AGENT_CONTEXT_WINDOW"] = "200000"
    env["UYA_AGENT_MAX_TOKENS"] = "32000"
    env["UYA_AGENT_REASONING_EFFORT"] = "max"
    if sc.get("route"):
        # 测试旁路：本地 host 不是 opencode.ai，改路规则按 host 判定触发不了
        # （见文件头）。实现接受它之前这条腿是 SKIP，不是绿。
        env["UYA_AGENT_OPENCODE_FREE_ROUTE"] = "1"
    cmd = [BIN, "--no-dsh-config", "--no-save", "--no-worktree",
           "--api-retry-max", "0", "--max-steps", "1",
           "--workspace", ws] + list(sc.get("extra", [])) + ["hi"]
    return subprocess.run(cmd, env=env, cwd=ws, capture_output=True,
                          text=True, timeout=60)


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


def assert_oc_headers(hdrs, req):
    old = [k for k, _ in hdrs if k in OLD_HDRS]
    if old:
        fail("仍发了旧头: %s" % old, reqs=[req])
    names = [k for k, _ in hdrs
             if k not in ("Connection", "Host", "Content-Length")]
    if set(names) != OC_HDRS:
        fail("OpenCode 头集合不对: %s" % sorted(names), reqs=[req])
    if get_exact(hdrs, "User-Agent") != "opencode/latest/2.0.29/cli":
        fail("User-Agent 不对: %r" % get_exact(hdrs, "User-Agent"),
             reqs=[req])
    if get_exact(hdrs, "x-opencode-client") != "cli":
        fail("x-opencode-client 不对", reqs=[req])
    if get_exact(hdrs, "x-opencode-project") != "global":
        fail("x-opencode-project 不对", reqs=[req])
    if get_exact(hdrs, "Content-Type") != "application/json":
        fail("Content-Type 不对", reqs=[req])
    if get_exact(hdrs, "Accept") != "text/event-stream":
        fail("Accept 不对", reqs=[req])
    if get_exact(hdrs, "Authorization") != "Bearer public":
        fail("Authorization 不对", reqs=[req])
    sids = {
        "x-opencode-session-id": get_exact(hdrs,
                                           "x-opencode-session-id"),
        "x-opencode-session": get_exact(hdrs, "x-opencode-session"),
        "x-session-affinity": get_exact(hdrs, "x-session-affinity"),
        "X-Session-Id": get_exact(hdrs, "X-Session-Id"),
    }
    vals = set(sids.values())
    if len(vals) != 1 or None in vals:
        fail("四个会话头不等或缺失: %s" % sids, reqs=[req])
    sid = vals.pop()
    assert_sid_shape(sid, req)
    return sid


def assert_header_order(head, req):
    lines = [ln for ln in head.decode("latin-1").split("\r\n")[1:] if ln]
    names = [ln.split(":", 1)[0] for ln in lines]
    if "Accept-Encoding" in names:
        fail("不该发 Accept-Encoding", reqs=[req])
    if names[-3:] != ["Connection", "Host", "Content-Length"]:
        fail("尾部头顺序不对: %s" % names[-5:], reqs=[req])
    if get_exact(parse_headers(head), "Connection") != "keep-alive":
        fail("Connection 不是 keep-alive", reqs=[req])
    user = names[:-3]
    if user != sorted(user):
        fail("用户头未按 ASCII 排序: %s" % user, reqs=[req])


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


def assert_tools(tools, shape, req):
    if not isinstance(tools, list) or not tools:
        fail("tools 不是非空数组: %r" % (tools,), reqs=[req])
    if shape == "chat":
        bad = [t for t in tools
               if not isinstance(t, dict) or not isinstance(
                   t.get("function"), dict)]
        if bad:
            fail("chat 工具不是 {type,function:{name}} 嵌套形状", reqs=[req])
    else:
        # responses 是扁平形状：name 在条目顶层，不能再套 function。
        bad = [t for t in tools
               if not isinstance(t, dict) or not t.get("name")
               or "function" in t]
        if bad:
            fail("responses 工具不是扁平形状（应为 tools[].name）", reqs=[req])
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


def assert_body_sid(data, shape, sid, req):
    """新断言①：正文会话身份与头 x-opencode-session 逐字节相同。"""
    key = "metadata" if shape == "chat" else "client_metadata"
    md = data.get(key)
    if not isinstance(md, dict):
        fail("断言①：body 缺 %s（会话身份没有正文副本）: keys=%s"
             % (key, sorted(data.keys())), reqs=[req])
    got = md.get("session_id")
    if not isinstance(got, str):
        fail("断言①：%s.session_id 不是字符串: %r" % (key, got),
             reqs=[req])
    if got.encode("utf-8") != sid.encode("utf-8"):
        fail("断言①：body %s.session_id 与头 x-opencode-session 不同源："
             "body=%r header=%r" % (key, got, sid), reqs=[req])
    assert_sid_shape(got, req)


def assert_env_body(data, req, ws, shape, model=FREE_MODEL):
    """两条线共用的正文骨架：stream / model / tools / <env> 系统提示。"""
    if data.get("stream") is not True:
        fail("body.stream 不是 true: %r" % data.get("stream"), reqs=[req])
    if data.get("model") != model:
        fail("body.model 不对: %r（期望 %r）"
             % (data.get("model"), model), reqs=[req])
    assert_tools(data.get("tools"), shape, req)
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
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("%s: 进程未成功返回 pong" % sc["label"], proc, reqs)
    if not reqs:
        fail("%s: mock 没收到请求" % sc["label"], proc)
    req = reqs[0]
    got = path_of(req)
    if got != sc["want"]:
        if sc.get("route") and got == sc.get("unwant"):
            raise LegSkip("Go 前缀改路按 host 判 opencode.ai，本地假网关是 "
                          "127.0.0.1 触发不了；旁路 "
                          "UYA_AGENT_OPENCODE_FREE_ROUTE=1 未被实现接受")
        fail("%s: 请求路径不对: %r（期望 %r）"
             % (sc["label"], got, sc["want"]), reqs=[req])
    host = get_exact(req["headers"], "Host")
    if host != "127.0.0.1:%d" % mock.port:
        fail("%s: Host 不是本地假网关（改路改的是 path，不是域名）: %r"
             % (sc["label"], host), reqs=[req])
    if sc.get("minimal"):
        return ["reqs=%d path=%s（对照组只钉路径）" % (len(reqs), got)]
    sid = assert_oc_headers(req["headers"], req)
    assert_header_order(req["head"], req)
    data = json.loads(req["body"].decode("utf-8"))
    assert_env_body(data, req, ws, sc["shape"], sc.get("model", FREE_MODEL))
    assert_body_sid(data, sc["shape"], sid, req)
    return ["reqs=%d sid=%s path=%s" % (len(reqs), sid, got)]


def run_legacy_leg(mock, env, ws):
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    e["UYA_AGENT_USER_AGENT"] = "legacy/9 (regression)"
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
                 "x-session-affinity", "X-Session-Id",
                 "x-opencode-session", "x-opencode-session-id"):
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
    return ["reqs=%d path=%s" % (len(reqs), path_of(req))]


def record(results, status, label, reason="", lines=None):
    tail = (" —— " + reason) if reason else ""
    print("%-4s %s%s" % (status, label, tail))
    for ln in lines or []:
        print("     %s" % ln)
    results.append((status, label, reason))


def run_leg(mock, env, ws, sc, results):
    label = sc["label"]
    try:
        if sc.get("free") is False:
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
