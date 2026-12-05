#!/usr/bin/env python3
"""工人 Esc 的编排假网关（P163 验收用，不属于产品）：离线、纯 python3 标准库。

现场（docs/worker-esc-stop-resume-design.md §4.2）：
    父代理派一个工人 → 工人跑一条慢 bash → 用户在工人标签页按**裸 Esc** 停本回合
    → 工人留在原地等输入 → 用户敲「继续」→ 工人接着跑并收口。

本脚本把这些请求都编排好。**谁发的那一发只按「父代理那句任务」判**：
  * 父代理的两发都带那句任务（第 2 发还带着工人的工具结果）；
  * 工人的请求里只有派发提示词（MARK）。
为什么**不能**只按 MARK 判：父代理的 tool_calls 参数里会回显工人提示词，于是
父代理的收尾请求也带 MARK（同款踩坑见 mock_gateway_watch.py 的注释）。
顺带挡掉「既没有父任务也没有 MARK」的杂请求（标题自动机之类）：一律当普通终答，
绝不给它们发工具调用 —— 否则它们会被误当成工人、凭空多跑一条 sleep。

编排：
    父 1 发（没有工具结果）        → subagent 工具调用（提示词带 MARK）
    工人请求（请求体里没有「继续」）→ bash 工具调用 `sleep N`（description 必填）
    工人请求（请求体里有「继续」）  → 流式终答 `CHILD-DONE-OK`
    父带工具结果的那一发            → 终答收口

第 2 条工人请求里没有「继续」时**再发一次** bash sleep：老树（Esc 没转发或工人
被中断就退出）会一直转，驱动按 deadline 判红 —— 不允许「没修好也假绿」。

用法（首行打印 PORT）：
    python3 testdata/mock_gateway_subesc.py 0 [SLEEP_SECS] > $ws/gw.log 2>&1 &
    PORT=$(awk '/^PORT/{print $2}' $ws/gw.log)

另外给驱动一个只读计数器口（判「工人第 2 发真的带了继续」）：
    GET /state → {"parent_reqs":1,"child_reqs":2,"child_continue_reqs":1,
                  "child_bash_calls":2,"stray_reqs":0,"sleep_secs":20}
"""
import json
import socket
import sys
import threading

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 0
# 工人那条慢命令睡多久（驱动从 /state 读这个值去 /proc 里认那条 sleep）。
SLEEP_SECS = int(sys.argv[2]) if len(sys.argv) > 2 else 20

# 工人提示词里的标记（与 pty_drive_subesc.py 是同一个常量：改一处要改两处）。
MARK = "SUBESC_WORKER_MARK_9c31"
# 驱动原样敲进去的那句父代理任务：判「这条请求是谁发的」唯一的父层判据。
PARENT_TASK = "派一个工人"
# 驱动在工人标签里敲的那一行；工人请求体里出现它 = 「继续」那一发。
CONTINUE = "继续"
# 工人的标签名（tab 显示名 = subagent 的 description；驱动不靠它断言）。
LABEL = "esc 验收"

LOCK = threading.Lock()
STATE = {
    "req_seq": 0,
    "parent_reqs": 0,
    "child_reqs": 0,
    "child_continue_reqs": 0,
    "child_bash_calls": 0,
    "stray_reqs": 0,
    "bash_call_seq": 0,
    "sleep_secs": SLEEP_SECS,
}

BASE = {"id": "chatcmpl-subesc", "object": "chat.completion.chunk",
        "created": 0, "model": "subesc-mock"}


def read_request(conn):
    """读一整条 HTTP 请求：返回 (请求行, 头, 体)。"""
    data = b""
    while b"\r\n\r\n" not in data:
        c = conn.recv(65536)
        if not c:
            break
        data += c
    head, _, rest = data.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    req_line = lines[0] if lines else b""
    clen = 0
    for line in lines:
        if line.lower().startswith(b"content-length:"):
            clen = int(line.split(b":", 1)[1].strip())
    while len(rest) < clen:
        c = conn.recv(65536)
        if not c:
            break
        rest += c
    return req_line, head, rest[:clen]


def send_json(conn, obj):
    payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                 b"Content-Length: " + str(len(payload)).encode() +
                 b"\r\nConnection: close\r\n\r\n" + payload)


def state_snapshot():
    with LOCK:
        return {k: STATE[k] for k in STATE}


def handle_get(conn, req_line):
    parts = req_line.split()
    path = parts[1] if len(parts) > 1 else b"/"
    if path.split(b"?")[0].endswith(b"/state"):
        send_json(conn, state_snapshot())
        return
    # 其它 GET（/health 探针之类）给一个最小响应：不是验收判据，别报错。
    body = b"OK"
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                 b"Content-Length: 2\r\nConnection: close\r\n\r\n" + body)


def sse(conn, delta, finish=None):
    ch = {"index": 0, "delta": delta}
    if finish is not None:
        ch["finish_reason"] = finish
    payload = ("data: " + json.dumps(dict(BASE, choices=[ch]),
                                     ensure_ascii=False) + "\n\n")
    raw = payload.encode("utf-8")
    conn.sendall(("%x\r\n" % len(raw)).encode() + raw + b"\r\n")


def stream_end(conn, finish_reason):
    sse(conn, {}, finish_reason)
    usage = dict(BASE, choices=[],
                 usage={"prompt_tokens": 1, "completion_tokens": 1,
                        "total_tokens": 2})
    raw = ("data: " + json.dumps(usage, ensure_ascii=False) +
           "\n\n").encode("utf-8")
    conn.sendall(("%x\r\n" % len(raw)).encode() + raw + b"\r\n")
    data = b"data: [DONE]\n\n"
    conn.sendall(("%x\r\n" % len(data)).encode() + data + b"\r\n")
    conn.sendall(b"0\r\n\r\n")


def tool_call(conn, call_id, name, args):
    tc = [{"index": 0, "id": call_id, "type": "function",
           "function": {"name": name,
                        "arguments": json.dumps(args, ensure_ascii=False)}}]
    sse(conn, {"role": "assistant", "tool_calls": tc})


def handle_chat(conn, body):
    text = body.decode("utf-8", "replace")
    parent = PARENT_TASK in text
    child = (not parent) and (MARK in text)
    has_tool = '"role":"tool"' in text
    # 顺序重要：父代理先判（它的 tool_calls 参数里回显 MARK）。
    if parent:
        kind = "parent-final" if has_tool else "parent-spawn"
    elif child:
        # 「继续」必须按**整条消息正文**判（引号夹住）：派发提示词里也谈「继续」，
        # 裸子串会把工人的第 1 发误判成第 2 发 —— 那样「Esc 停住本回合」这条
        # 判据就变成了假绿（工人还没被打断就已经拿到终答）。
        kind = "child-continue" if ('"' + CONTINUE + '"') in text \
            else "child-bash"
    else:
        kind = "stray"

    with LOCK:
        STATE["req_seq"] += 1
        n = STATE["req_seq"]
        if parent:
            STATE["parent_reqs"] += 1
        elif child:
            STATE["child_reqs"] += 1
            if kind == "child-continue":
                STATE["child_continue_reqs"] += 1
        else:
            STATE["stray_reqs"] += 1
        seq = 0
        if kind == "child-bash":
            # 每次 bash 调用给一个新的 call id：同一份历史里重复的 id 会让
            # 工具结果的配对错位（第二次之后就对不上了）。
            STATE["child_bash_calls"] += 1
            STATE["bash_call_seq"] += 1
            seq = STATE["bash_call_seq"]
    sys.stderr.write("REQ #%d kind=%s (%d bytes)\n" % (n, kind, len(body)))
    sys.stderr.flush()

    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                 b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n")

    if kind == "parent-spawn":
        tool_call(conn, "call_sub_1", "subagent", {
            # 提示词里**不许出现「继续」**（哪怕是引号夹住的形式）：否则工人的
            # 第 1 发就会被判成「继续」那一发（见 handle_chat 的判据）。
            "prompt": MARK + " 请先跑一条慢命令，然后按提示接着跑。",
            "description": LABEL,
            "run_in_background": True,
        })
        stream_end(conn, "tool_calls")
        return

    if kind == "child-bash":
        tool_call(conn, "call_bash_%d" % seq, "bash", {
            "command": "sleep %d && echo CHILD_SLEEP_DONE" % SLEEP_SECS,
            # description 必须带：bash 工具会当场拒掉没有它的调用。
            "description": "跑一条慢命令",
        })
        stream_end(conn, "tool_calls")
        return

    if kind == "child-continue":
        sse(conn, {"role": "assistant", "content": "CHILD-DONE-OK"})
        stream_end(conn, "stop")
        return

    if kind == "parent-final":
        sse(conn, {"role": "assistant",
                   "content": "PARENT-DONE-OK（父代理收尾）"})
        stream_end(conn, "stop")
        return

    # stray（标题自动机之类）：一条无害终答，绝不发工具调用。
    sse(conn, {"role": "assistant", "content": "OK"})
    stream_end(conn, "stop")


def handle(conn):
    try:
        req_line, _head, body = read_request(conn)
        if req_line.startswith(b"GET "):
            handle_get(conn, req_line)
            return
        handle_chat(conn, body)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write("ERR %r\n" % (exc,))
        sys.stderr.flush()
    finally:
        try:
            conn.close()
        except OSError:
            pass


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PORT))
    srv.listen(16)
    print("PORT %d" % srv.getsockname()[1], flush=True)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=handle, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()