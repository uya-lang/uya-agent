#!/usr/bin/env python3
"""收工提醒假网关（可脚本化）—— 用于 `make e2e-accept-note` 覆盖 accept 提醒矩阵。

从环境变量 `ACCEPT_NOTE_CMDS_FILE` 读一份命令清单（每行一条 bash 命令）；每一轮让
agent 依次执行一条，清单跑完后回最终答案 `ACCENT-NOTE-DONE`。每条命令都是一个独立
的 bash 工具调用，因此能精确控制「改动 / 只读 git / 验收命令 / 失败命令」的顺序与次数。

不是产品的一部分（产品是纯 Uya，只依赖 Uya 标准库）；只是本地验收用的假端点。
用法：
    ACCEPT_NOTE_CMDS_FILE=cmds.txt python3 testdata/mock_gateway_accept_note.py [port]
    port=0 → 随机端口，首行打印 `PORT n`。
"""
import json
import os
import socketserver
import sys
from http.server import BaseHTTPRequestHandler

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 0
CMDS_FILE = os.environ.get("ACCEPT_NOTE_CMDS_FILE", "")
if CMDS_FILE and os.path.exists(CMDS_FILE):
    with open(CMDS_FILE, "r", encoding="utf-8") as fh:
        CMDS = [line.rstrip("\n") for line in fh if line.strip()]
else:
    CMDS = ["make test"]

STATE = {"n": 0, "users": 0, "round": 0}


def args_for(cmd):
    return json.dumps({"command": cmd, "description": "accept note probe"}, ensure_ascii=False)


def completion(stream):
    STATE["n"] += 1
    idx = STATE["round"]
    STATE["round"] += 1
    if idx < len(CMDS):
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_accnote_%d" % STATE["n"],
                    "type": "function",
                    "function": {"name": "bash", "arguments": args_for(CMDS[idx])},
                }
            ],
        }
        finish = "tool_calls"
    else:
        message = {"role": "assistant", "content": "ACCEPT-NOTE-DONE"}
        finish = "stop"
    choice = {"index": 0, "finish_reason": finish}
    choice["delta" if stream else "message"] = message
    return {"id": "chatcmpl-accnote", "object": "chat.completion", "choices": [choice]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n)
        text = raw.decode("utf-8", "replace")
        stream = '"stream":true' in text
        # 多回合：每来一条新的 user 消息就从头放一遍脚本
        users = text.count('"role":"user"') + text.count('"role": "user"')
        if users > STATE["users"]:
            STATE["users"] = users
            STATE["round"] = 0
        print("REQ %d path=%s stream=%s cmds=%s"
              % (STATE["n"] + 1, self.path, stream, CMDS), flush=True)
        body = json.dumps(completion(stream), ensure_ascii=False).encode("utf-8")
        if stream:
            body = b"data: " + body + b"\n\ndata: [DONE]\n\n"
            ctype = "text/event-stream"
        else:
            ctype = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


with Server(("127.0.0.1", PORT), Handler) as httpd:
    print("PORT", httpd.server_address[1], flush=True)
    httpd.serve_forever()
