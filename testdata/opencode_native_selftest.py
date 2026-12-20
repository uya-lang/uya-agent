#!/usr/bin/env python3
"""离线端到端验收：OpenCode V2 免费模型兼容（P187）。

用法（在仓库根先 make build）：
    python3 testdata/opencode_native_selftest.py

判据落在 mock 收到的**原始请求字节**（头顺序 / 头值 / 请求体），
不是 --print-config 的自述。三条腿：
  1) opencode_free + stream：官方头集 / ses_ id / <env> / pong；
  2) opencode_free + --no-stream：stream 被强制为 true；
  3) 默认模式回归：旧 Session-Id / x-deepseek-harness-session-id 仍在，
     UA 不被覆盖，不出现 opencode 头。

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
SID_RE = re.compile(r"^ses_[0-9a-f]{9}ffe[0-9A-Za-z]{14}$")
WHITELIST = {"bash", "shell", "read", "glob", "grep", "edit", "write",
             "task"}
OLD_HDRS = {"Session-Id", "x-deepseek-harness-session-id",
            "x-uya-subagent"}
OC_HDRS = {"Accept", "Authorization", "Content-Type", "User-Agent",
           "X-Session-Id", "x-opencode-client", "x-opencode-project",
           "x-opencode-session", "x-opencode-session-id",
           "x-session-affinity"}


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
            with self.lock:
                self.reqs.append({"head": head, "body": body,
                                  "headers": parse_headers(head)})
            stream = False
            try:
                data = json.loads(body.decode("utf-8"))
                stream = bool(data.get("stream"))
            except Exception:
                pass
            if stream:
                payload = sse_body("pong")
                ctype = "text/event-stream"
            else:
                payload = json_body("pong")
                ctype = "application/json"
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
                "DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
        env.pop(key, None)
    env["HOME"] = tmp
    env["UYA_AGENT_HOME"] = os.path.join(tmp, "agent-home")
    env["DSH_HOME"] = os.path.join(tmp, "dsh-home")
    return env


def run_agent(env, port, ws, extra, model="deepseek-v4.1-flash-free"):
    env = dict(env)
    env["UYA_AGENT_BASE_URL"] = (
        "http://127.0.0.1:%d/inference/openai/v1" % port)
    env["UYA_AGENT_MODEL"] = model
    env["UYA_AGENT_API"] = "openai-completions"
    env["UYA_AGENT_CONTEXT_WINDOW"] = "200000"
    env["UYA_AGENT_MAX_TOKENS"] = "32000"
    env["UYA_AGENT_REASONING_EFFORT"] = "max"
    cmd = [BIN, "--no-dsh-config", "--no-save", "--no-worktree",
           "--api-retry-max", "0", "--max-steps", "1",
           "--workspace", ws] + list(extra) + ["hi"]
    return subprocess.run(cmd, env=env, cwd=ws, capture_output=True,
                          text=True, timeout=60)


def fail(msg, proc=None, reqs=None):
    print("FAIL: " + msg)
    if proc is not None:
        print("rc=%s" % proc.returncode)
        print("stdout=%r" % proc.stdout[:2000])
        print("stderr=%r" % proc.stderr[:2000])
    if reqs:
        for i, r in enumerate(reqs):
            print("REQ %d headers:" % i)
            for line in r["head"].decode("latin-1").split("\r\n"):
                print("  " + line[:300])
            print("  body[:1000]=%r" % r["body"][:1000])
    raise SystemExit(1)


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
    if not SID_RE.match(sid):
        fail("会话 id 形状不对: %r" % sid, reqs=[req])
    comp = int(sid[4:16], 16)
    r = (~comp) & 0xffffffffffff
    n_ms = r >> 12
    now_lo = int(time.time() * 1000) % (1 << 36)
    diff = (now_lo - n_ms) % (1 << 36)
    if diff >= 60000:
        fail("会话 id 时间戳不接近当前: n_ms=%d now_lo=%d diff=%d"
             % (n_ms, now_lo, diff), reqs=[req])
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


def assert_env_body(body, req, ws):
    data = json.loads(body.decode("utf-8"))
    if data.get("stream") is not True:
        fail("body.stream 不是 true: %r" % data.get("stream"),
             reqs=[req])
    tools = data.get("tools") or []
    names = []
    for t in tools:
        fn = t.get("function") if isinstance(t, dict) else None
        if isinstance(fn, dict) and fn.get("name"):
            names.append(fn["name"])
    hits = WHITELIST.intersection(names)
    if len(hits) < 2:
        fail("白名单工具不足 2 个: %s" % names, reqs=[req])
    msgs = data.get("messages") or []
    if not msgs or msgs[0].get("role") != "system":
        fail("messages[0] 不是 system", reqs=[req])
    content = msgs[0].get("content") or ""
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


def scenario_opencode(mock, env, ws, extra, label):
    proc = run_agent(env, mock.port, ws, extra)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("%s: 进程未成功返回 pong" % label, proc, reqs)
    if not reqs:
        fail("%s: mock 没收到请求" % label, proc)
    req = reqs[0]
    hdrs = req["headers"]
    assert_oc_headers(hdrs, req)
    assert_header_order(req["head"], req)
    path = req["head"].decode("latin-1").split("\r\n")[0]
    if path != "POST /inference/openai/v1/chat/completions HTTP/1.1":
        fail("%s: 请求路径不对: %r" % (label, path), reqs=[req])
    assert_env_body(req["body"], req, ws)
    print("PASS %s (reqs=%d)" % (label, len(reqs)))


def scenario_default(mock, env, ws):
    env = dict(env)
    env["UYA_AGENT_API_KEY"] = "k"
    env["UYA_AGENT_USER_AGENT"] = "legacy/9 (regression)"
    proc = run_agent(env, mock.port, ws, ["--no-stream"],
                     model="legacy-model")
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("default: 进程未成功返回 pong", proc, reqs)
    if not reqs:
        fail("default: mock 没收到请求", proc)
    req = reqs[0]
    hdrs = req["headers"]
    names = [k for k, _ in hdrs]
    if get_exact(hdrs, "User-Agent") != "legacy/9 (regression)":
        fail("default: UA 被覆盖了", reqs=[req])
    old_sid = get_exact(hdrs, "Session-Id")
    old_hid = get_exact(hdrs, "x-deepseek-harness-session-id")
    if old_sid is None or old_hid is None or old_sid != old_hid:
        fail("default: 旧会话头缺失/不等", reqs=[req])
    if not old_sid.startswith("session-"):
        fail("default: 旧会话 id 形状不对: %r" % old_sid, reqs=[req])
    if get_exact(hdrs, "Authorization") != "Bearer k":
        fail("default: Authorization 不对", reqs=[req])
    for name in ("x-opencode-client", "x-opencode-project",
                 "x-session-affinity", "X-Session-Id",
                 "x-opencode-session", "x-opencode-session-id"):
        if name in names:
            fail("default: 不该有 opencode 头 %s" % name, reqs=[req])
    data = json.loads(req["body"].decode("utf-8"))
    if data.get("stream") is not False:
        fail("default: --no-stream 未保持 stream=false", reqs=[req])
    if data.get("model") != "legacy-model":
        fail("default: model 不对", reqs=[req])
    print("PASS default regression (reqs=%d)" % len(reqs))


def main():
    if not os.path.isfile(BIN):
        print("FAIL: 缺少产物 %s（先 make build）" % BIN)
        return 1
    tmp = tempfile.mkdtemp(prefix="uya-oc-free-")
    ws = os.path.join(tmp, "ws")
    os.makedirs(ws, exist_ok=True)
    mock = MockServer()
    try:
        env = base_env(tmp)
        env["UYA_AGENT_OPENCODE_FREE"] = "1"
        env["UYA_AGENT_API_KEY"] = "public"
        scenario_opencode(mock, env, ws, [], "opencode_free")
        scenario_opencode(mock, env, ws, ["--no-stream"],
                          "opencode_free --no-stream")
        env2 = base_env(tmp)
        scenario_default(mock, env2, ws)
    finally:
        mock.close()
        shutil.rmtree(tmp, ignore_errors=True)
    print("opencode_native_selftest: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
