#!/usr/bin/env python3
"""工人 detach 的编排假网关（F1/F2 验收用，不属于产品）：离线、纯标准库。

现场（docs/monitor-worker-detach-resume-design.md §4.2）：
    A 腿（F1）：父代理派一个工人 → 工人跑一条慢 bash → **用户给父进程发 ctrl+d
    （优雅退出）** → P6 的 detach 契约要求工人把当前回合跑完（它不是「用户要停」）
    → 工人跑完那条 bash、拿到终答、写 `<会话目录>/workers/sub-N/result` 之后才退出。
    B 腿（F2）：同上，但父进程退出后驱动把工人 **SIGKILL**（模拟崩掉）→ 再
    `--continue` → 恢复时自动续跑一个新工人（同一会话、固定续跑提示词）。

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

B 腿增量（判据顺序不能反：RESUME_MARK → PARENT_TASK → MARK）：
    续跑工人 1 发（无工具结果）      → bash `sleep N`（保住「真进程」这条腿）
    续跑工人 2 发（带工具结果）      → `CHILD-DONE-OK` + `STATUS: DONE`
    父带「已自动续跑为」的那一发     → `PARENT-RESUMED-OK`

C 腿（F2 复核补丁：`deleg_resume_scan` 末尾的 next_id 只许往上抬）：
    同一个会话（自动续跑过 sub-2 的那个）里，父层**再派一个新任务**：
      * 判据是「新工人编号必须是 3」——自动续跑已经占了 2；末尾若把 next_id
        改回 maxid+1，新工人会拿 2、撞进 workers/sub-2（result 互相覆盖）。
      * 这一发用独立标记 PARENT2_TASK / MARK2：那个会话的历史里已经有
        PARENT_TASK 与「已自动续跑为」，用老标记会被判成 parent-note /
        parent-final（判据顺序：RESUME_MARK → PARENT2_TASK → PARENT_TASK）。
    父再派一发（无工具结果）        → subagent 工具调用（提示词带 MARK2）
    C 工人 1 发（无工具结果）       → bash `sleep 1 && echo CHILD2_SLEEP_DONE`
    C 工人 2 发（带工具结果）       → `CHILD2-DONE-OK` + `STATUS: DONE`
    父带「C 工人工具结果」的那一发  → `PARENT-DONE2-OK`

D 腿（认领腿：退出时工人还在跑，用户很快就 `--continue` 回来）：
    这个假网关由 Makefile 为 D 腿**单独起一个**（独立 workspace + 独立进程），
    所以下面的计数器从 0 开始，不会被 A/B 腿的请求污染。
      * 判据顺序：`[子代理完成] sub-1` → `已认领，仍在运行` → PARENT_TASK。
        两条都是父会话历史里的**粘性**标记（后面的请求都带着），所以完成通知
        必须排在认领通知之前 —— 认领之后的那发一出现完成通知就是「叫醒」。
      * 认领腿**不该**出现续跑请求（`resume_reqs` 恒 0）。这里不做额外拦截：
        F2 的 `alive` gate 若被撤掉，续跑请求会真的打进来（`resume_reqs` 涨、
        `resume-bash` 那一支会再发一条 `sleep N` ⇒ 现场出现第二个工人），
        这正是红对照要看到的东西。
    认领通知那一发（无工具结果，历史里有「已认领，仍在运行」）→ `PARENT-CLAIM-OK`
    完成通知那一发（历史里有「[子代理完成] sub-1」）  → `PARENT-WOKE-OK`

第 2 条工人请求里**没有**工具结果时不会再发一次 bash（与 subesc 的防假绿写法
不同：那里是「没修好就一直转」，这里是「工人真的跑完那条 sleep 才走终答」）——
假绿那一侧的对照交给 e2e 的红腿（把 F2 判定接回「一律不续」，B 腿当场红）。

用法（首行打印 PORT）：
    python3 testdata/mock_gateway_detach.py 0 [SLEEP_SECS] > $ws/gw.log 2>&1 &
    PORT=$(awk '/^PORT/{print $2}' $ws/gw.log)

另外给驱动一个只读计数器口（判「真的按编排走了」）：
    GET /state → {"parent_reqs":1,"child_reqs":2,"child_bash_calls":1,
                  "child_final_reqs":1,"stray_reqs":0,"sleep_secs":12,
                  "resume_reqs":0,"resume_done_reqs":0,
                  "parent_note_reqs":0,"parent_spawns":1,
                  "parent2_reqs":0,"parent2_spawns":0,
                  "child2_reqs":0,"child2_final_reqs":0,
                  "parent_claim_reqs":0,"parent_done_reqs":0}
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
# 自动续跑提示词的首句（与 agent/deleg_persist.uya 的 `deleg_resume_prompt`
# 是同一个字符串：改一处要改两处）。续跑请求里带着**整段历史**（含 MARK），
# 所以它必须先于 PARENT_TASK / MARK 判。
RESUME_MARK = "上一回合被主进程退出打断"
# 监工那一条「已自动续跑为」通知（续跑成功后入队，下一个回合边界投递）。
PARENT_NOTE_MARK = "已自动续跑为"
# C 腿（补丁 1）：同一个会话里**再派一个新任务**。标记必须独立于 PARENT_TASK /
# RESUME_MARK —— 那个会话的历史里已经有「派一个工人」与「已自动续跑为」，用老
# 标记这一发会被判成 parent-note（C 腿就永远等不到 subagent 调用）。
PARENT2_TASK = "再派一个工人"
# C 工人的提示词标记（同样独立：不能含 MARK 的子串，否则会被判成工人那一支）。
MARK2 = "DETACH_WORKER2_MARK_9a11"
# C 工人那条**短**命令（只有 1 秒：C 腿是判编号，不需要再占一个长窗口）。
CHILD2_CMD = "sleep 1 && echo CHILD2_SLEEP_DONE"
CHILD2_FINAL = "CHILD2-DONE-OK"
CHILD2_STATUS = "\nSTATUS: DONE\nCHANGED: testdata/mock_gateway_detach.py\n"

# D 腿（认领腿）：工人还在跑时 `--continue` 回来 —— 必须认领，不许续跑第二个。
# 前两条是产品文案（`deleg_resume_scan` 的认领通知 / `bg_notes_push_agent` 的
# 完成通知原文），后两条是本假网关各自那一发的回话（与驱动同一组常量）。
CLAIM_MARK = "已认领，仍在运行"
DONE_SUB1_MARK = "[子代理完成] sub-1"
CLAIM_OK = "PARENT-CLAIM-OK（监工认领仍在跑的工人）"
WAKE_OK = "PARENT-WOKE-OK（监工被完成通知叫醒）"

LOCK = threading.Lock()
STATE = {
    "req_seq": 0,
    "parent_reqs": 0,
    "child_reqs": 0,
    "child_bash_calls": 0,
    "child_final_reqs": 0,
    "stray_reqs": 0,
    "sleep_secs": SLEEP_SECS,
    "resume_reqs": 0,
    "resume_done_reqs": 0,
    "parent_note_reqs": 0,
    "parent_spawns": 0,
    # C 腿（补丁 1）：同一个会话里再派一发新任务后的计数。
    "parent2_reqs": 0,
    "parent2_spawns": 0,
    "child2_reqs": 0,
    "child2_final_reqs": 0,
    # D 腿（认领腿）：认领通知那一发 / 完成通知叫醒那一发。
    "parent_claim_reqs": 0,
    "parent_done_reqs": 0,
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
    has_tool = '"role":"tool"' in text
    # 顺序必须是这样：续跑请求里带着**整段历史**（含派发提示词 MARK），
    # 所以 RESUME_MARK 必须先判，否则会被当成「第一次派发」，永远走不到续跑那支。
    if RESUME_MARK in text:
        kind = "resume-done" if has_tool else "resume-bash"
    elif DONE_SUB1_MARK in text:
        # D 腿：完成通知那一发（历史里已经有了认领通知，所以它必须排在后面）。
        kind = "parent-done"
    elif CLAIM_MARK in text:
        # D 腿：认领通知那一发（`deleg_resume_scan` 认领成功后入队、空闲循环投递）。
        kind = "parent-claim"
    elif PARENT2_TASK in text:
        # C 腿：这个会话的历史里已有「已自动续跑为」，所以这一支必须排在
        # PARENT_TASK 那支**之前**（先判它，否则会被判成 parent-note）。
        # **不能**照搬 `has_tool` 判「已经拿到工人结果」：这个会话的历史里早就
        # 有别的工具结果（sub-2 那次派发）了，每一发都是 True。只认本次派发的
        # 那一条 —— `call_sub_2` 的 tool_call_id 出现 = 工人的结果已经回来了。
        kind = "parent2-final" if "call_sub_2" in text else "parent2-spawn"
    elif PARENT_TASK in text:
        if PARENT_NOTE_MARK in text:      # 监工看完通知后的那一发
            kind = "parent-note"
        elif has_tool:
            kind = "parent-final"
        else:
            kind = "parent-spawn"
    elif MARK2 in text:
        # C 工人的第 2 发 = 那条短 bash 的工具结果已经进了历史。
        kind = "child2-final" if has_tool else "child2-bash"
    elif MARK in text:
        # 工人的第 2 发 = 那条慢 bash 的工具结果已经进了历史（这一发才走终答）。
        kind = "child-final" if has_tool else "child-bash"
    else:
        kind = "stray"

    with LOCK:
        STATE["req_seq"] += 1
        n = STATE["req_seq"]
        if kind in ("parent-spawn", "parent-final", "parent-note"):
            STATE["parent_reqs"] += 1
            if kind == "parent-spawn":
                STATE["parent_spawns"] += 1
            elif kind == "parent-note":
                STATE["parent_note_reqs"] += 1
        elif kind in ("resume-bash", "resume-done"):
            STATE["resume_reqs"] += 1
            if kind == "resume-done":
                STATE["resume_done_reqs"] += 1
        elif kind in ("child-bash", "child-final"):
            STATE["child_reqs"] += 1
            if kind == "child-final":
                STATE["child_final_reqs"] += 1
            else:
                STATE["child_bash_calls"] += 1
        elif kind in ("parent-claim", "parent-done"):
            # 两条都是父层那一侧的请求（进 parent_reqs 总数，语义与 parent-note
            # 一致）；各自再记一个专用计数器给 D 腿用。
            STATE["parent_reqs"] += 1
            if kind == "parent-claim":
                STATE["parent_claim_reqs"] += 1
            else:
                STATE["parent_done_reqs"] += 1
        elif kind in ("parent2-spawn", "parent2-final"):
            STATE["parent2_reqs"] += 1
            if kind == "parent2-spawn":
                STATE["parent2_spawns"] += 1
        elif kind in ("child2-bash", "child2-final"):
            STATE["child2_reqs"] += 1
            if kind == "child2-final":
                STATE["child2_final_reqs"] += 1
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

    if kind == "child-bash" or kind == "resume-bash":
        tool_call(conn, "call_bash_1", "bash", {
            "command": "sleep %d && echo CHILD_SLEEP_DONE" % SLEEP_SECS,
            # description 必须带：bash 工具会当场拒掉没有它的调用。
            "description": "跑一条慢命令",
        })
        stream_end(conn, "tool_calls")
        return

    if kind == "child-final" or kind == "resume-done":
        sse(conn, {"role": "assistant", "content": CHILD_FINAL})
        sse(conn, {"content": CHILD_STATUS})
        stream_end(conn, "stop")
        return

    if kind == "parent2-spawn":
        tool_call(conn, "call_sub_2", "subagent", {
            "prompt": MARK2 + " 请再跑一条短命令，跑完之后给终答。",
            "description": "detach 验收 C",
            "run_in_background": True,
        })
        stream_end(conn, "tool_calls")
        return

    if kind == "child2-bash":
        tool_call(conn, "call_bash_2", "bash", {
            "command": CHILD2_CMD,
            # description 必须带：bash 工具会当场拒掉没有它的调用。
            "description": "跑一条短命令",
        })
        stream_end(conn, "tool_calls")
        return

    if kind == "child2-final":
        sse(conn, {"role": "assistant", "content": CHILD2_FINAL})
        sse(conn, {"content": CHILD2_STATUS})
        stream_end(conn, "stop")
        return

    if kind == "parent2-final":
        sse(conn, {"role": "assistant",
                   "content": "PARENT-DONE2-OK（父层再派一发收口）"})
        stream_end(conn, "stop")
        return

    if kind == "parent-claim":
        sse(conn, {"role": "assistant", "content": CLAIM_OK})
        stream_end(conn, "stop")
        return

    if kind == "parent-done":
        sse(conn, {"role": "assistant", "content": WAKE_OK})
        stream_end(conn, "stop")
        return

    if kind == "parent-note":
        sse(conn, {"role": "assistant",
                   "content": "PARENT-RESUMED-OK（监工看完续跑通知）"})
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
