#!/usr/bin/env python3
"""假网关对（P188 验收用，不属于产品）：验收「模型自己切模型/提供方」。

现场：真进程里的 `uya-agent` 在第一家网关（A）上收到一个 `switch_model`
工具调用，切到第二家（B）的模型 —— 下一条请求必须打到 B 的端口、带 B 的
密钥。两个 listener 是**同一条脚本、两份角色**：

  * A（当前路线）：第 1 条请求 ⇒ SSE 回一条 `switch_model` 的 tool_calls，
    arguments 指向 B 家目录里的真模型；之后（切换没生效才会来的那些）回
    `A-ANSWER` —— 于是「第二条又回到 A」在日志里当场可判；
  * B（目标路线）：任何请求 ⇒ 回普通文本 `B-ANSWER`。

每条请求往 --log 打一行 `GW-<NAME> #N model=… auth=… path=…`。序号 N 是
**全局**的（两家共用一个计数器）：正常流程里第 1 条在 A、第 2 条必然在 B，
于是「切完还打旧提供方」与「旧密钥跨提供方发出」都能被 grep 出来。

用法（端口 0 = 让内核挑；首行打印两个端口，随后可以 grep --log）：
    python3 testdata/mock_gateway_switch.py --log /tmp/gw.log \
        [--port-a N] [--port-b N] [--model beta-1] [--provider beta]
退出：收到 SIGTERM / SIGINT 就收工（Makefile 用 trap kill）。
"""
import argparse
import json
import signal
import socket
import sys
import threading
import time

REQ_COUNT = {}
LOCK = threading.Lock()
SEQ = 0
LOG_PATH = ""
SWITCH_PROVIDER = "beta"
SWITCH_MODEL = "beta-1"


def next_seq(name):
    """全局序号 + 本网关计数：全局号用来断言「第 2 条在 B」，计数用来
    决定 A 的第 1 条（也只有第 1 条）回工具调用。"""
    global SEQ
    with LOCK:
        SEQ += 1
        REQ_COUNT[name] = REQ_COUNT.get(name, 0) + 1
        return SEQ, REQ_COUNT[name]


def log_line(line):
    with LOCK:
        if LOG_PATH:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        sys.stderr.write(line + "\n")
        sys.stderr.flush()


def read_request(conn):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(65536)
        if not chunk:
            break
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    clen = 0
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            clen = int(line.split(b":", 1)[1].strip())
    while len(rest) < clen:
        chunk = conn.recv(65536)
        if not chunk:
            break
        rest += chunk
    return head, rest


def sse(obj):
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n") \
        .encode("utf-8")


def send_chunk(conn, payload):
    if payload:
        conn.sendall(("%x\r\n" % len(payload)).encode() + payload + b"\r\n")


def sse_head(conn):
    conn.sendall(b"HTTP/1.1 200 OK\r\n"
                 b"Content-Type: text/event-stream\r\n"
                 b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n")


def send_tool_call(conn):
    """A 的第 1 条：要模型调 `switch_model`，参数指向 B 家的真模型。"""
    args = json.dumps({"provider": SWITCH_PROVIDER, "model": SWITCH_MODEL},
                      ensure_ascii=False)
    base = {"id": "chatcmpl-switch", "object": "chat.completion.chunk",
            "created": 0, "model": "switch-mock"}
    tc = [{"index": 0, "id": "call_switch", "type": "function",
           "function": {"name": "switch_model", "arguments": args}}]
    send_chunk(conn, sse(dict(base, choices=[{"index": 0, "delta": {
        "role": "assistant", "tool_calls": tc}}])))
    send_chunk(conn, sse(dict(base, choices=[{"index": 0, "delta": {},
                                             "finish_reason": "tool_calls"}])))
    send_chunk(conn, sse(dict(base, choices=[], usage={
        "prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})))
    send_chunk(conn, b"data: [DONE]\n\n")
    conn.sendall(b"0\r\n\r\n")


def send_text(conn, name):
    base = {"id": "chatcmpl-switch", "object": "chat.completion.chunk",
            "created": 0, "model": "switch-mock"}
    send_chunk(conn, sse(dict(base, choices=[{"index": 0, "delta": {
        "role": "assistant", "content": name + "-ANSWER"}}])))
    send_chunk(conn, sse(dict(base, choices=[{"index": 0, "delta": {},
                                             "finish_reason": "stop"}])))
    send_chunk(conn, sse(dict(base, choices=[], usage={
        "prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})))
    send_chunk(conn, b"data: [DONE]\n\n")
    conn.sendall(b"0\r\n\r\n")


def handle_for(name):
    def handle(conn):
        try:
            head, body = read_request(conn)
            auth = ""
            path = "?"
            for line in head.split(b"\r\n"):
                if line.lower().startswith(b"authorization:"):
                    auth = line.split(b":", 1)[1].strip() \
                        .decode("utf-8", "replace")
            parts = head.split(b" ")
            if len(parts) >= 2:
                path = parts[1].decode("utf-8", "replace")
            try:
                model = json.loads(body).get("model", "")
            except Exception:  # noqa: BLE001
                model = ""
            seq, nth = next_seq(name)
            log_line("GW-%s #%d model=%s auth=%s path=%s"
                     % (name, seq, model, auth, path))
            sse_head(conn)
            if name == "A" and nth == 1:
                send_tool_call(conn)
            else:
                send_text(conn, name)
        except Exception as exc:  # noqa: BLE001
            sys.stderr.write("ERR %r\n" % (exc,))
            sys.stderr.flush()
        finally:
            try:
                conn.close()
            except OSError:
                pass
    return handle


def spawn(name, port):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(16)
    print("PORT-%s %d" % (name, srv.getsockname()[1]), flush=True)

    def loop():
        handler = handle_for(name)
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=handler, args=(conn,),
                             daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return srv


def main():
    global LOG_PATH, SWITCH_PROVIDER, SWITCH_MODEL
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="", help="请求日志文件（空 = 只打 stderr）")
    ap.add_argument("--port-a", type=int, default=0)
    ap.add_argument("--port-b", type=int, default=0)
    ap.add_argument("--provider", default="beta")
    ap.add_argument("--model", default="beta-1")
    args = ap.parse_args()
    LOG_PATH = args.log
    SWITCH_PROVIDER = args.provider
    SWITCH_MODEL = args.model

    def bye(_sig, _frm):
        sys.exit(0)

    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    spawn("A", args.port_a)
    spawn("B", args.port_b)
    # 两个 accept 循环都在后台线程里：主线程只是陪着，等信号
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
