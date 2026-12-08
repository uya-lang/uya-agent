#!/usr/bin/env python3
"""工人 detach 的编排假网关（F1 验收用，不属于产品）：离线、纯标准库。

现场（docs/monitor-worker-detach-resume-design.md §4.2 的 A 腿）：
    父代理派一个工人 → 工人跑一条慢 bash → **用户给父进程发 ctrl+d（优雅退出）**
    → P6 的 detach 契约要求工人把当前回合跑完（它不是「用户要停」）→ 工人跑完
    那条 bash、拿到终答、写 `<会话目录>/workers/sub-N/result` 之后才退出。

本脚本把这些请求都编排好。**谁发的那一发只按「父代理那句任务」判**（与
mock_gateway_subesc.py 的判据逐条相同，那边踩过的坑这里不重踩）：
  * 父代理的两发都带 PARENT_TASK（第 2 发还带着工人的工具结果）；
  * 工人的请求里只有派发提示词（MARK）。
为什么**不能**只按 MARK 判：父代理的 tool_calls 参数里会回显工人提示词，于是
父代理的收尾请求也带 MARK。顺带挡掉「既没有父任务也没有 MARK」的杂请求
（标题自动机之类）：一律当普通终答，绝不给它们发工具调用。

编排：
    父 1 发（没有工具结果）        → subagent 工具调用（提示词带 MARK，
                                     run_in_background=true：父代理不阻塞）
    工人 1 发（请求体里没有工具结果）→ bash 工具调用 `sleep N`
    工人 2 发（请求体里带工具结果）  → 流式终答 `CHILD-DONE-OK` + `STATUS: DONE`
    父带工具结果的那一发            → 终答收口（屏上出现 PARENT-DONE-OK）

第 2 条工人请求里**没有**工具结果时不会再发一次 bash（与 subesc 的防假绿写法
不同：那里是「没修好就一直转」，这里是「工人真的跑完那条 sleep 才走终答」）——
假绿那一侧的对照交给 e2e 的红腿（把 hook 的 -2 分支改回置 quit，工人当场没了，
result 永远不会落盘）。

用法（首行打印 PORT）：
    python3 testdata/mock_gateway_detach.py 0 [SLEEP_SECS] > $ws/gw.log 2>&1 &
    PORT=$(awk '/^PORT/{print $2}' $ws/gw.log)

另外给驱动一个只读计数器口（判「真的按编排走了」）：
    GET /state → {"parent_reqs":1,"child_reqs":2,"child_bash_calls":1,
                  "child_final_reqs":1,"stray_reqs":0,"sleep_secs":12}
"""
import json
import socket
import sys
import threading

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 0
# 工人那条慢命令睡多久（驱动从 /state 读这个值去 /proc 里认那条 sleep）。
# 12 s：父进程 ctrl+d 到 worker 被 HUP 只隔几十毫秒，留出的窗口足够判
# 「2 秒后仍活着」，又不至于把 CI 拖长。
SLEEP_SECS = int(sys.argv[2]) if len(sys.argv) > 2 else 12

# 工人提示词里的标记（与 pty_drive_detach.py 是同一个常量：改一处要改两处）。
MARK = "DETACH_WORKER_MARK_7f42"
# 驱动原样敲进去的那句父代理任务：判「这条请求是谁发的」唯一的父层判据。
PARENT_TASK = "派一个工人"

LOCK = threading.Lock()
STATE = {
    "req_seq": 0,
    "parent_reqs": 0,
    "child_reqs": 0,
    "child_bash_calls": 0,
    "child_final_reqs": 0,
    "stray_reqs": 0,
    "sleep_secs": SLEEP_SECS,
}

BASE = {"id": "chatcmpl-detach", "object": "chat.completion.chunk",
        "created": 0, "model": "detach-mock"}

# 工人终答的两段（屏/日志里都要能找到；result 文件里是拼接后的正文）。
CHILD_FINAL = "CHILD-DONE-OK"
CHILD_STATUS = "\nSTATUS: DONE\nCHANGED: testdata/pty_drive_detach.py\n"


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
        # 工人的第 2 发 = 那条慢 bash 的工具结果已经进了历史（这一发才走终答）。
        kind = "child-final" if has_tool else "child-bash"
    else:
        kind = "stray"

    with LOCK:
        STATE["req_seq"] += 1
        n = STATE["req_seq"]
        if parent:
            STATE["parent_reqs"] += 1
        elif child:
            STATE["child_reqs"] += 1
            if kind == "child-final":
                STATE["child_final_reqs"] += 1
            else:
                STATE["child_bash_calls"] += 1
        else:
            STATE["stray_reqs"] += 1
    sys.stderr.write("REQ #%d kind=%s (%d bytes)\n" % (n, kind, len(body)))
    sys.stderr.flush()

    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                 b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n")

    if kind == "parent-spawn":
        tool_call(conn, "call_sub_1", "subagent", {
            "prompt": MARK + " 请先跑一条慢命令，跑完之后给终答。",
            "description": "detach 验收",
            # 后台跑：父代理这一发收完工具结果就回空闲，驱动才能给它发 ctrl+d
            # （前台跑的话父进程正卡在工具循环里，ctrl+d 的语义是另一档）。
            "run_in_background": True,
        })
        stream_end(conn, "tool_calls")
        return

    if kind == "child-bash":
        tool_call(conn, "call_bash_1", "bash", {
            "command": "sleep %d && echo CHILD_SLEEP_DONE" % SLEEP_SECS,
            # description 必须带：bash 工具会当场拒掉没有它的调用。
            "description": "跑一条慢命令",
        })
        stream_end(conn, "tool_calls")
        return

    if kind == "child-final":
        sse(conn, {"role": "assistant", "content": CHILD_FINAL})
        sse(conn, {"content": CHILD_STATUS})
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
