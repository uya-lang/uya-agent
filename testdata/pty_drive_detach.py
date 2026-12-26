#!/usr/bin/env python3
"""PTY 驱动（F1/F2 验收用，不属于产品）：detach 之后工人接着干 / 恢复后续跑。

判据见 docs/monitor-worker-detach-resume-design.md §4.2：
  A 腿（F1，默认 `--leg a`）：
  1. 真 TUI 起得来；父代理派出工人，工人**真的跑到** `sleep N`
     （判据在 /proc 的子进程树里找那条 `sh -c`，不看屏 —— 屏上可能还没画）；
  2. 父代理那一轮收口（屏上出现 PARENT-DONE-OK = 它回到了空闲输入区）；
  3. 给父进程发 **ctrl+d**（优雅退出）：
     * 父进程退出码 0，并在 stderr（PTY 原始字节里）打出 detach 那一行；
     * **2 秒后工人进程仍活着且不是僵尸**（判据是 /proc 的 state + starttime，
       不看「是不是父进程的子进程」—— 父进程一退，它就被 init 收养了）；
  4. 随后工人把那一轮跑完：`<会话目录>/workers/sub-N/result` 落盘且含
     `STATUS: DONE`（工人自己的会话日志里也有 CHILD-DONE-OK），然后它自己退出。
  B 腿（F2，`--leg b`）：
  1. 同 A 的第 1~3 步拿到 ctrl+d 之后的父退出码 0；
  2. **杀掉**工人整棵子树（SIGKILL，模拟崩掉）；杀之前断言 sub-1 的 result
     不存在或没有 STATUS: DONE（否则 F2 判据正确地不续，B 腿会假红）；
  3. `--continue` 起新 TUI；三层断言：
     * 真进程：新 TUI 的 /proc 子树里出现 `sh -c sleep N`；
     * 注册表：父会话日志有 `subagent/handoff` from=1,to=2、`subagent/start`
       id=2、`workers/sub-2/result` 含 STATUS: DONE；
     * 网关：/state.resume_reqs>=2、resume_done_reqs>=1、parent_note_reqs>=1，
       父会话日志有「已自动续跑为」；
  4. 再 ctrl+d 退出码 0，并断言**没有第二次**续跑（resume_reqs 不再涨、
     `subagent/handoff` 只有一条）。

D 腿（认领腿，`--leg d`，独立 workspace + 独立假网关；用户原话的另一半）：
  1. 同 A 的第 1~2 步：工人跑到慢 bash → 父进程 ctrl+d 退出码 0、detach 事件落盘；
     区别只在**判活的时间点**：退出那一刻工人必须还在跑（不是「2s 后还在」）；
  2. **工人还在跑**时立刻 `--continue` 起新 TUI（这是用户更常见的现场）：
     * 必须「认领」：父会话日志/屏上出现「已认领，仍在运行」，假网关收到
       一发 parent-claim 回话（`parent_claim_reqs` >= 1）；
     * 父会话日志里**没有** `subagent/handoff`，也没有第二条 `subagent/start`
       （`"id":2` 不许出现）；假网关 `resume_reqs` / `resume_done_reqs` 一直是 0；
     * 真进程：认领来的工人**不是**新 TUI 的子进程（父进程一退它就被 init
       收养），所以判据是「全局只有一条 `sh -c sleep N`」+「它仍在原工人的
       子树里」+「新 TUI 子树里一个工人都没有」——多出一个就是重复工人；
  3. 原工人跑完：`workers/sub-1/result` 含 `STATUS: DONE`；
  4. 监工被自动叫醒：假网关收到一发带「[子代理完成] sub-1」的父请求
     （`parent_done_reqs` >= 1），屏上出现 `PARENT-WOKE-OK`，且
     `[子代理完成] sub-1` 在父会话日志里**只出现一次**（去重）；
  5. 再 ctrl+d ⇒ 退出码 0。

C 腿（F2 复核补丁，`--leg b` 内、紧接在 B 腿 ③ 之后）：等自动续跑出来的
   sub-2 把 result 写到 STATUS: DONE，**在同一个会话里**给父层再派一个新任务：
     1. 新工人必须拿到 **id 3**（`subagent/start` 的 `"id":3` 事件 +
        `workers/sub-3` 目录）；拿到 2 就是 `deleg_resume_scan` 末尾把 next_id
        改小了的那个 bug（撞进 `workers/sub-2`）；
     2. `workers/sub-2/result` 内容**一字不变**（仍是那轮 CHILD-DONE-OK 的
        STATUS: DONE，没被新工人覆盖）。

老树（F1 之前：-2 分支直接置 quit）上 A 腿第 3 步当场红：父进程一退，工人在
~1 秒内就没了，第 4 步的 result 永远不会出现。没有 F2 时 B 腿在第 6 步超时
（新工人不存在、resume_reqs==0）。所有等待都有 deadline（`--timeout`，默认
90s；B 腿默认 150s），不会卡到无限等。

用例：
    python3 testdata/pty_drive_detach.py --port PORT --workspace DIR \
        [--leg a|b|d]

输出一行 VERDICT: PASS/FAIL 并列出各判据；PTY_DUMP=1 时总是打屏。
"""
import argparse
import json
import os
import pty
import re
import select
import signal
import socket
import struct
import sys
import time

BIN = os.environ.get("UYA_BIN", "./build/uya-agent")

# 与 testdata/mock_gateway_detach.py 是同一组常量（改一处就要改两处）。
MARK = "DETACH_WORKER_MARK_7f42"
PARENT_TASK = "派一个工人"
RESUME_MARK = "上一回合被主进程退出打断"
PARENT_NOTE_MARK = "已自动续跑为"
# C 腿（补丁 1）：同一个会话里再派一发新任务（标记独立，见假网关的说明）。
PARENT2_TASK = "再派一个工人"
MARK2 = "DETACH_WORKER2_MARK_9a11"
CHILD2_FINAL = "CHILD2-DONE-OK"
PARENT2_DONE = "PARENT-DONE2-OK"
# D 腿（认领腿）：工人**还在跑**时回会话 —— 必须认领，不许再造一个工人。
# 前三条是产品文案（`deleg_resume_scan` / `bg_notes_push_agent` 里的原文），
# 后两条是假网关对「认领通知」「完成通知」那两发的回话（与 mock 同一组常量）。
CLAIM_MARK = "已认领，仍在运行"
DONE_SUB1_MARK = "[子代理完成] sub-1"
CLAIM_OK = "PARENT-CLAIM-OK"
WAKE_OK = "PARENT-WOKE-OK"

COLS = 110
ROWS = 30

# 各段的等待预算（秒）。全局 deadline 会再夹一次（见 Deadline）。
FRAME_SECS = 2.0        # 首帧
WORKER_SECS = 25.0      # 等工人建标签 + 跑到慢 bash
PARENT_SECS = 20.0      # 等父代理那一轮收口（PARENT-DONE-OK）
EXIT_SECS = 15.0        # ctrl+d 之后等父进程退出
ALIVE_AFTER_DETACH = 2.0   # detach 之后多久判工人存活（设计要求 ≥2s）
RESULT_SECS = 40.0      # 等工人的 result 落盘（那条 sleep 最多 12s）
GONE_SECS = 15.0        # 等工人自己退出（跑完就该走，不留长期挂着的进程）
B_WORKER_SECS = 40.0    # B 腿：等**新**工人跑到慢 bash（续跑链路更长）
B_STATE_SECS = 45.0     # B 腿：等假网关计数器
B_NOTE_SECS = 30.0      # B 腿：等监工上下文出现「已自动续跑为」
B_RESULT_SECS = 60.0    # B 腿：等 workers/sub-2/result 含 STATUS: DONE
B_DEDUP_SECS = 8.0      # B 腿：第三次 --continue 的观察窗（去重；续跑会在 ~1s 内起）
B_FRAME3_SECS = 20.0    # B 腿：第三次 --continue 的首帧 / 恢复行（会话更长，回放更慢）
C_PARENT_SECS = 30.0    # C 腿：等父层再派那一发收口（PARENT-DONE2-OK）
C_RESULT_SECS = 40.0    # C 腿：等 workers/sub-3/result 落盘（那条命令只有 sleep 1）
C_STATE_SECS = 20.0     # C 腿：等假网关 parent2 / child2 计数器
D_CLAIM_SECS = 30.0     # D 腿：等「已认领，仍在运行」那条通知被投递 + 认领回话
D_RESULT_SECS = 40.0    # D 腿：等原工人跑完（那条 sleep 最多 15s）
D_WAKE_SECS = 40.0      # D 腿：等完成通知叫醒监工（网关 parent_done_reqs）
D_TAB_PANE_SECS = 3.0   # D 腿：切到工人标签后等它自己的 TUI（`Build` chip）
D_TAB_BACK_SECS = 5.0   # D 腿：切回主标签后等主屏回来

CSI_RE = re.compile(rb"\x1b\[([0-9;?]*)([A-Za-z])")
OSC_RE = re.compile(rb"\x1b\]([^\x07\x1b]*)(\x07|\x1b\\)")


class Screen:
    """极简终端解释器：够判断我们要找的字符串出现（与 pty_drive_subesc.py 同一路子）。"""

    def __init__(self, cols=COLS, rows=ROWS):
        self.cols, self.rows = cols, rows
        self.buf = [[" "] * cols for _ in range(rows)]
        self.row = self.col = 0

    def feed(self, data):
        i, n = 0, len(data)
        while i < n:
            b = data[i]
            if b == 0x1B:
                m = CSI_RE.match(data, i)
                if m:
                    self.csi(m.group(1).decode("ascii", "replace"),
                             m.group(2).decode("ascii"))
                    i = m.end()
                    continue
                m = OSC_RE.match(data, i)
                if m:
                    i = m.end()
                    continue
                i += 1
                continue
            if b == 0x0A:
                self.row = min(self.rows - 1, self.row + 1)
                i += 1
                continue
            if b == 0x0D:
                self.col = 0
                i += 1
                continue
            ln = 1
            if b >= 0xF0:
                ln = 4
            elif b >= 0xE0:
                ln = 3
            elif b >= 0xC0:
                ln = 2
            try:
                ch = data[i:i + ln].decode("utf-8")
            except UnicodeDecodeError:
                ch, ln = "?", 1
            if self.col < self.cols:
                self.buf[self.row][self.col] = ch
            self.col = min(self.cols - 1, self.col + 1)
            i += ln

    def csi(self, params, final):
        if params.startswith("?"):
            return
        if final in ("H", "f"):
            parts = [p for p in params.split(";") if p.isdigit()]
            r = int(parts[0]) if parts else 1
            c = int(parts[1]) if len(parts) > 1 else 1
            self.row = max(0, min(self.rows - 1, r - 1))
            self.col = max(0, min(self.cols - 1, c - 1))
        elif final == "J":
            self.buf = [[" "] * self.cols for _ in range(self.rows)]
            self.row = self.col = 0
        elif final == "K":
            for c in range(self.col, self.cols):
                self.buf[self.row][c] = " "

    def text(self):
        return "\n".join("".join(r).rstrip() for r in self.buf)


# ============================================================
# PTY / 进程树
# ============================================================
class Raw:
    """PTY 原始字节日志。

    detach 那一行是**退出时**打在 stderr 上的（进不了那段网格：屏幕已经退了备用
    屏、光标在最后一行反复覆写）。判据要读事实，所以除了网格之外再留一份原始流。
    """

    def __init__(self):
        self.buf = b""

    def feed(self, data):
        self.buf += data

    def has(self, needle):
        return needle.encode("utf-8") in self.buf


def pump(fd, scr, seconds, raw=None):
    """读 PTY（最多 seconds 秒），喂给 Screen。返回 False = 对端 EOF。"""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.02)
        if r:
            try:
                data = os.read(fd, 65536)
            except OSError:
                return False
            if not data:
                return False
            if raw is not None:
                raw.feed(data)
            scr.feed(data)
    return True


def send(fd, data):
    try:
        os.write(fd, data)
        return True
    except OSError:
        return False


def children_of(pid):
    """pid 的直接子进程（读 /proc/<pid>/task/<pid>/children；读不到就空）。"""
    try:
        path = "/proc/%d/task/%d/children" % (pid, pid)
        with open(path, "rb") as fh:
            return [int(x) for x in fh.read().split()]
    except OSError:
        return []


def cmdline_of(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as fh:
            return fh.read()
    except OSError:
        return b""


def stat_fields(pid):
    """/proc/<pid>/stat 里 ')' 之后的字段（0 = state）；读不到返回 []。"""
    try:
        with open("/proc/%d/stat" % pid, "rb") as fh:
            raw = fh.read()
    except OSError:
        return []
    # comm 里可能有空格 / 括号：状态在**最后一个** ')' 之后
    at = raw.rfind(b")")
    if at < 0:
        return []
    return raw[at + 1:].split()


def proc_state(pid):
    """状态字母：R/S/D/T/Z/X（读不到返回空串）。"""
    parts = stat_fields(pid)
    if not parts:
        return ""
    return parts[0].decode("ascii", "replace")


def proc_starttime(pid):
    """第 22 个字段 starttime（**防 pid 复用**的判据）；读不到返回 None。"""
    parts = stat_fields(pid)
    if len(parts) < 20:
        return None
    try:
        return int(parts[19])
    except ValueError:
        return None


def proc_cpu_ticks(pid):
    """utime + stime（第 14/15 个字段）；读不到返回 None。

    判据是**空转**：写死掉的 PTY 不许把 tick 变成忙等 —— 那种现场在 `top` 里
    就是 worker 100% CPU。
    """
    parts = stat_fields(pid)
    if len(parts) < 13:
        return None
    try:
        return int(parts[11]) + int(parts[12])
    except ValueError:
        return None


def cpu_hz():
    """USER_HZ（Linux 恒 100，但别写死：读 sysconf）。"""
    try:
        return float(os.sysconf("SC_CLK_TCK"))
    except (ValueError, OSError):
        return 100.0


def subtree(pid, depth=0):
    """pid 及其全部后代（深度有限：真跑不会超过 4 层）。"""
    out = [pid]
    if depth >= 4:
        return out
    for c in children_of(pid):
        out.extend(subtree(c, depth + 1))
    return out


def find_worker(tui_pid, needle):
    """在 PTY 里那个父进程的**直接子进程**里找「树里跑着 needle 那条命令」的那个。

    工人是 TUI 进程 fork 出来的子进程（它自己再 fork `/bin/sh -c sleep N …`），
    所以直接子进程 + 子树 cmdline 里含 `sleep N` 就是它 —— 不用猜 pid。
    """
    for c in children_of(tui_pid):
        for p in subtree(c):
            if needle in cmdline_of(p):
                return c
    return None


def find_needle_pids(needle):
    """全局扫 /proc：cmdline 里含 needle 的所有 pid。

    D 腿专用的另一条口径：认领来的工人**不是**新 TUI 的子进程（父进程一退它
    就被 init 收养），所以「有没有第二个工人」只能按「全局唯一的那条
    `sh -c sleep N`」判，不能只看某一棵子树。
    """
    out = []
    try:
        names = os.listdir("/proc")
    except OSError:
        return out
    for name in names:
        if not name.isdigit():
            continue
        pid = int(name)
        if needle in cmdline_of(pid):
            out.append(pid)
    return out


def alive(pid, starttime):
    """还活着 = /proc 里还有这个 pid、状态不是僵尸、且 starttime 对得上（防 pid 复用）。"""
    if not pid:
        return False
    if proc_state(pid) in ("", "Z", "X"):
        return False
    if starttime is not None and proc_starttime(pid) != starttime:
        return False
    return True


# ============================================================
# 假网关 /state 与 workspace 里的 result
# ============================================================
def state_get(port, timeout=1.5):
    try:
        sk = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    except OSError:
        return None
    data = b""
    try:
        sk.sendall(b"GET /state HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
        while True:
            c = sk.recv(65536)
            if not c:
                break
            data += c
    except OSError:
        return None
    finally:
        try:
            sk.close()
        except OSError:
            pass
    _, _, body = data.partition(b"\r\n\r\n")
    try:
        return json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def find_results(workspace):
    """`<workspace>/.home/sessions/--*--/<sid>/workers/sub-N/result` 全部找出来。"""
    out = []
    for dirpath, _dirnames, filenames in os.walk(workspace):
        if os.path.basename(dirpath) == "workers":
            for sub in sorted(os.listdir(dirpath)):
                p = os.path.join(dirpath, sub, "result")
                if os.path.isfile(p):
                    out.append(p)
    return out


def find_worker_logs(workspace):
    """工人自己的会话日志（含 CHILD-DONE-OK 正文的那些 session.jsonl）。"""
    out = []
    for dirpath, _dirnames, filenames in os.walk(workspace):
        for fn in filenames:
            if fn == "session.jsonl":
                out.append(os.path.join(dirpath, fn))
    return out


def read_text(path, limit=200000):
    try:
        with open(path, "rb") as fh:
            return fh.read(limit).decode("utf-8", "replace")
    except OSError:
        return ""


def result_has_done(workspace):
    """workspace 下任何 `workers/sub-*/result` 含 `STATUS: DONE`（B 腿的竞态挡法）。"""
    return any("STATUS: DONE" in read_text(p) for p in find_results(workspace))


def result_text_for(workspace, sub):
    """`workers/<sub>/result` 的正文；没有返回空串。"""
    tail = os.sep + "workers" + os.sep + sub + os.sep + "result"
    for p in find_results(workspace):
        if tail in p:
            return read_text(p)
    return ""


def logs_contain(workspace, needle):
    """任意会话日志里有 needle（父/工人的 session.jsonl 都算）。"""
    return any(needle in read_text(p) for p in find_worker_logs(workspace))


def logs_count(workspace, needle):
    """needle 在所有会话日志里出现的总次数（B 腿的去重判据）。"""
    return sum(read_text(p).count(needle) for p in find_worker_logs(workspace))


def log_line_has(workspace, *needles):
    """有没有**同一行**同时含全部 needles（比分开找两条更严：钉的是同一条事件）。"""
    for p in find_worker_logs(workspace):
        for ln in read_text(p).splitlines():
            if all(n in ln for n in needles):
                return True
    return False


def logs_count_line(workspace, *needles):
    """所有会话日志里**同一行**同时含全部 needles 的行数（跨文件求和）。

    比 `logs_count` 严：一条事件的所有字段一定在同一行，而分开找会把别人
    同名的标记也算进来 —— 例如工人会话的**头部**事件也是一条
    `{"type":"subagent/start",…,"delegationDepth":1}`，它是「这个会话是子代理
    开的」，不是「父层又派了一个工人」。
    """
    n = 0
    for p in find_worker_logs(workspace):
        for ln in read_text(p).splitlines():
            if all(x in ln for x in needles):
                n += 1
    return n


def worker_dir_exists(workspace, sub):
    """`<父会话目录>/workers/<sub>` 这个目录在不在（C 腿判编号落点）。"""
    for dirpath, dirnames, _filenames in os.walk(workspace):
        if os.path.basename(dirpath) == "workers" and sub in dirnames:
            return True
    return False


def wait_state(port, pred, budget, dl):
    """等假网关 /state 满足 pred，返回最后一次快照（超时也返回当时的快照）。"""
    end = time.monotonic() + dl.slice(budget)
    st = state_get(port)
    while time.monotonic() < end:
        if st and pred(st):
            return st
        time.sleep(0.2)
        st = state_get(port)
    return st


# ============================================================
# 驱动
# ============================================================
class Deadline:
    """全局 deadline：每一段等待都再夹一次，保证整体不超 --timeout。"""

    def __init__(self, secs):
        self.at = time.monotonic() + secs

    def left(self):
        return max(0.0, self.at - time.monotonic())

    def slice(self, budget):
        return min(budget, self.left())


def wait_text(fd, scr, needle, budget, dl, raw=None):
    """等屏上出现 needle：budget 秒与全局 deadline 取小；到了就返回有没有。"""
    end = time.monotonic() + dl.slice(budget)
    while time.monotonic() < end:
        if needle in scr.text():
            return True
        if not pump(fd, scr, 0.1, raw):
            break           # PTY EOF：TUI 已经退了，再等也没意义
    return needle in scr.text()


def wait_exit(pid, secs, fd, scr, raw=None):
    """等 TUI 进程退出，返回退出码；超时返回 None（调用方负责 kill）。"""
    end = time.monotonic() + secs
    while time.monotonic() < end:
        w, status = os.waitpid(pid, os.WNOHANG)
        if w == pid:
            if os.WIFEXITED(status):
                return os.WEXITSTATUS(status)
            return -os.WTERMSIG(status)
        if not pump(fd, scr, 0.05, raw):
            time.sleep(0.02)        # PTY EOF：别再自旋，等进程真的退出
    return None


def launch(port, workspace, extra=None):
    """起一对 PTY + 真 TUI（monitor 模式），返回 (tui_pid, master_fd)。

    `extra` 追加到 argv 尾部（B 腿的 `--continue`）。
    """
    env = dict(os.environ)
    env["UYA_AGENT_API_KEY"] = "dummy"
    # RSI 出厂默认已经开着：这一腿要的是老默认（monitor 起点、不跑改仓
    # 循环）。走 make 时环境里已 export UYA_AGENT_RSI=0，脚本单独跑也钉一次。
    env["UYA_AGENT_RSI"] = "0"
    env.pop("DEEPSEEK_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    argv = [BIN, "--no-dsh-config",
            "--base-url", "http://127.0.0.1:%d/v1" % port,
            "--api=chat", "--model", "detach-mock",
            "--workspace", workspace,
            "--agent-home", os.path.join(workspace, ".home"),
            "--monitor",
            "--tls-verify=none"]
    if extra:
        argv.extend(extra)
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(argv[0], argv, env)
        os._exit(127)
    import fcntl
    import termios
    fcntl.ioctl(fd, termios.TIOCSWINSZ,
                struct.pack("HHHH", ROWS, COLS, 0, 0))
    return pid, fd


def stage_spawn(fd, scr, dl, v, port, raw):
    """① 首帧 → 派工人 → 等工人**真的**跑到那条慢 bash → 等父代理收口。"""
    pump(fd, scr, dl.slice(FRAME_SECS), raw)
    v["frame_ok"] = "Ask anything" in scr.text()

    # 慢命令睡多久由假网关说了算（/state 里的 sleep_secs）：驱动按同一个数字
    # 去 /proc 的 cmdline 里认那条 sh -c，两处不会写歪。
    st = state_get(port)
    v["gateway_state_ok"] = bool(st)
    sleep_secs = int(st.get("sleep_secs", 12)) if st else 12
    needle = ("sleep %d" % sleep_secs).encode()

    send(fd, PARENT_TASK.encode("utf-8") + b"\r")
    worker = None
    t_start = time.monotonic()
    end = time.monotonic() + dl.slice(WORKER_SECS)
    while time.monotonic() < end:
        worker = find_worker(v["tui_pid"], needle)
        if worker is not None:
            break
        if not pump(fd, scr, 0.2, raw):
            break               # PTY EOF：TUI 已经退了，再等也没意义
    v["worker_pid"] = worker
    v["worker_starttime"] = proc_starttime(worker) if worker else None
    v["worker_spawned"] = worker is not None
    v["worker_seen_after"] = round(time.monotonic() - t_start, 1)
    # 工人标签（主屏任务块里那一行）。它与 worker_spawned 是两条独立判据：
    # 一条看「真派了 / 真在跑」，一条看「标签条建出来了」。
    v["tab_seen"] = "sub-1 [subagent]" in scr.text()
    # 父代理那一轮收口（屏上出现 PARENT-DONE-OK）：不等到它就发 ctrl+d，键可能
    # 落进回合运行中的泵点（那是另一档语义，判据就不再是「优雅退出」了）。
    v["parent_idle"] = wait_text(fd, scr, "PARENT-DONE-OK", PARENT_SECS, dl, raw)
    return worker


def stage_detach(fd, scr, dl, v, raw):
    """② 父进程 ctrl+d 优雅退出 → 退出码 0 + detach 那一行 + 工人 2s 后仍活着。"""
    # 动刀之前再确认一次「工人正卡在那条 sleep 上」：不在就不是这条用例的现场。
    v["alive_before_detach"] = alive(v.get("worker_pid"),
                                     v.get("worker_starttime"))
    send(fd, b"\x04")
    v["exit_code"] = wait_exit(v["tui_pid"], EXIT_SECS, fd, scr, raw)
    v["detach_line"] = raw.has("[monitor]") and raw.has("detached")
    # 父进程一退，工人就被 init 收养 —— 「2 秒后仍活着」只能按 /proc 的
    # state + starttime 判，不能再按「是不是 tui_pid 的子进程」判。
    wpid = v.get("worker_pid") or 0
    cpu0 = proc_cpu_ticks(wpid) if wpid else None
    t0 = time.monotonic()
    end = t0 + ALIVE_AFTER_DETACH
    while time.monotonic() < end:
        time.sleep(0.1)
    v["alive_after_detach"] = alive(v.get("worker_pid"),
                                    v.get("worker_starttime"))
    v["state_after_detach"] = proc_state(wpid)
    # 空转判据：这段窗口里 worker 正卡在那条 `sleep` 上，它自己不该烧 CPU。
    # 写帧失败被忽略是**对的**（不许升级成退出），但不能变成忙等。
    cpu1 = proc_cpu_ticks(wpid) if wpid else None
    span = max(0.001, time.monotonic() - t0)
    if cpu0 is None or cpu1 is None:
        v["worker_cpu_pct"] = None
    else:
        v["worker_cpu_pct"] = round((cpu1 - cpu0) / cpu_hz() / span * 100.0, 1)


def stage_finish(fd, scr, dl, v, workspace, raw):
    """③ 工人把那一轮跑完：result 落盘 + 含 STATUS: DONE + 它自己退出。"""
    end = time.monotonic() + dl.slice(RESULT_SECS)
    got = False
    while time.monotonic() < end:
        for p in find_results(workspace):
            txt = read_text(p)
            if "STATUS: DONE" in txt:
                v["result_path"] = os.path.relpath(p, workspace)
                v["result_has_done"] = True
                v["result_has_child"] = "CHILD-DONE-OK" in txt
                got = True
                break
        if got:
            break
        # 顺手把 PTY 读空（父进程已经没了，这里基本读不到东西，但别让 fd 缓冲着）
        pump(fd, scr, 0.2, raw)
    if not got:
        v["result_path"] = None
        v["result_has_done"] = False
        v["result_has_child"] = False
        v["results_seen"] = find_results(workspace)
    # 工人的会话日志里也该有那句终答（result 之外的第二条腿：防「result 是空壳」）。
    v["worker_log_ok"] = any(
        "CHILD-DONE-OK" in read_text(p) for p in find_worker_logs(workspace))

    # 跑完就该走：不留长期挂着的孤儿（P6 的风险清单里那一条）。
    end = time.monotonic() + dl.slice(GONE_SECS)
    gone = False
    while time.monotonic() < end:
        if not alive(v.get("worker_pid"), v.get("worker_starttime")):
            gone = True
            break
        time.sleep(0.1)
    v["worker_gone"] = gone


def stage_b_detach_kill(fd, scr, dl, v, raw, workspace):
    """B 腿 ②：父 ctrl+d 退出 → 立刻杀工人整棵子树（模拟崩掉）。"""
    v["alive_before_detach"] = alive(v.get("worker_pid"),
                                     v.get("worker_starttime"))
    send(fd, b"\x04")
    v["exit_code"] = wait_exit(v["tui_pid"], EXIT_SECS, fd, scr, raw)
    v["detach_line"] = raw.has("[monitor]") and raw.has("detached")
    # 竞态挡法（施工图 §6.2）：杀之前断言旧 result 不存在或没有 STATUS: DONE，
    # 否则 F2 判据正确地不续跑，B 腿会假红。SLEEP_SECS >= 15 给了窗口。
    v["old_result_absent_or_partial"] = not result_has_done(workspace)
    wpid = v.get("worker_pid") or 0
    killed = []
    if wpid:
        for p in subtree(wpid):
            try:
                os.kill(p, signal.SIGKILL)
                killed.append(p)
            except OSError:
                pass
    v["killed_pids"] = killed
    end = time.monotonic() + 3.0
    while time.monotonic() < end:
        if not alive(wpid, v.get("worker_starttime")):
            break
        time.sleep(0.05)
    v["worker_killed"] = not alive(wpid, v.get("worker_starttime"))


def stage_b_resume(fd2, scr2, dl, v, port, workspace, raw2):
    """B 腿 ③：`--continue` 起新 TUI → 自动续跑的新工人跑到慢 bash。"""
    pump(fd2, scr2, dl.slice(FRAME_SECS), raw2)
    v["frame2_ok"] = "Ask anything" in scr2.text()
    # 触发监工的一个回合：step 边界把「已自动续跑为」那条 bg 通知投递进历史，
    # 假网关据此认出 parent-note、回 PARENT-RESUMED-OK。
    send(fd2, "请汇报自动续跑结果".encode("utf-8") + b"\r")
    st = state_get(port)
    sleep_secs = int(st.get("sleep_secs", 15)) if st else 15
    needle = ("sleep %d" % sleep_secs).encode()
    worker = None
    end = time.monotonic() + dl.slice(B_WORKER_SECS)
    while time.monotonic() < end:
        worker = find_worker(v["tui_pid2"], needle)
        if worker is not None:
            break
        if not pump(fd2, scr2, 0.2, raw2):
            break
    v["worker2_pid"] = worker
    v["worker2_starttime"] = proc_starttime(worker) if worker else None
    v["worker2_spawned"] = worker is not None


def stage_c_respawn(fd2, scr2, dl, v, port, workspace, raw2):
    """C 腿（补丁 1）：同一个会话里再派一发新任务 → 编号必须 3、sub-2 不被覆盖。

    为什么必须在这个会话里做：把 next_id 改小的是 `deleg_resume_scan` 的**末尾**，
    只有「扫的时候真的 spawn 过」的那个会话才会掉进去（扫描前 maxid=1，扫描中
    续跑出 sub-2 把 next_id 推到 3，末尾又改回 2）。换一个会话就复现不出来。
    """
    before = result_text_for(workspace, "sub-2")
    v["result2_text_before_c"] = before
    send(fd2, PARENT2_TASK.encode("utf-8") + b"\r")
    v["parent2_final_seen"] = wait_text(fd2, scr2, PARENT2_DONE,
                                        C_PARENT_SECS, dl, raw2)
    # 新工人（id 3）跑完一条 sleep 1 → workers/sub-3/result
    txt3 = ""
    end = time.monotonic() + dl.slice(C_RESULT_SECS)
    while time.monotonic() < end:
        txt3 = result_text_for(workspace, "sub-3")
        if "STATUS: DONE" in txt3:
            break
        if not pump(fd2, scr2, 0.2, raw2):
            break
    v["sub3_dir"] = worker_dir_exists(workspace, "sub-3")
    v["result3_has_done"] = "STATUS: DONE" in txt3
    # 判据一：父会话日志里那条新工人的 start 事件，id 必须是 3（同一条事件里找）。
    v["start_id3"] = log_line_has(workspace, '"type":"subagent/start"',
                                  '"id":3')
    # 判据二：sub-2 的 result 没被这个新工人覆盖（内容一字不变、也没有 C 的终答）。
    after = result_text_for(workspace, "sub-2")
    v["result2_intact"] = (bool(before) and before == after
                           and "CHILD-DONE-OK" in after
                           and CHILD2_FINAL not in after)
    # 假网关侧：确认这一发真的按 C 腿编排走了（不是「什么都没发生」的假绿）。
    st = wait_state(
        port,
        lambda s: (s.get("parent2_spawns", 0) >= 1
                   and s.get("child2_final_reqs", 0) >= 1),
        C_STATE_SECS, dl)
    v["parent2_spawns"] = st.get("parent2_spawns", 0) if st else None
    v["child2_reqs"] = st.get("child2_reqs", 0) if st else None
    v["child2_final_reqs"] = st.get("child2_final_reqs", 0) if st else None


def stage_b_verify(fd2, scr2, dl, v, port, workspace, raw2):
    """B 腿 ③ 的三层断言 + ④ 再退出不重复续跑。"""
    v["parent_resumed"] = wait_text(fd2, scr2, "PARENT-RESUMED-OK",
                                    B_NOTE_SECS, dl, raw2)
    # 监工上下文：「已自动续跑为」那条通知进了父会话日志 / 屏。
    note_needle = PARENT_NOTE_MARK
    end = time.monotonic() + dl.slice(B_NOTE_SECS)
    while time.monotonic() < end:
        if logs_contain(workspace, note_needle) \
                or note_needle in scr2.text():
            break
        pump(fd2, scr2, 0.2, raw2)
    v["note_seen"] = (logs_contain(workspace, note_needle)
                      or note_needle in scr2.text())
    # 第一层：注册表（父会话日志）+ 新工人的 result。
    v["handoff_from_to"] = logs_contain(
        workspace, '"type":"subagent/handoff"') and logs_contain(
            workspace, '"from":1,"to":2')
    v["start_id2"] = logs_contain(workspace, '"type":"subagent/start"') \
        and logs_contain(workspace, '"id":2')
    end = time.monotonic() + dl.slice(B_RESULT_SECS)
    got = False
    while time.monotonic() < end:
        txt = result_text_for(workspace, "sub-2")
        if "STATUS: DONE" in txt:
            v["result2_has_done"] = True
            v["result2_has_child"] = "CHILD-DONE-OK" in txt
            got = True
            break
        pump(fd2, scr2, 0.2, raw2)
    if not got:
        v["result2_has_done"] = False
        v["result2_has_child"] = False
        v["results_seen"] = find_results(workspace)
    # 第二层：假网关计数器（result 落盘之后读，此时续跑工人的两发都记完了）。
    st = wait_state(
        port,
        lambda s: (s.get("resume_reqs", 0) >= 2
                   and s.get("resume_done_reqs", 0) >= 1
                   and s.get("parent_note_reqs", 0) >= 1),
        B_STATE_SECS, dl)
    v["resume_reqs"] = st.get("resume_reqs", 0) if st else None
    v["resume_done_reqs"] = st.get("resume_done_reqs", 0) if st else None
    v["parent_note_reqs"] = st.get("parent_note_reqs", 0) if st else None
    v["parent_spawns"] = st.get("parent_spawns", 0) if st else None
    v["handoff_count"] = logs_count(
        workspace, '"type":"subagent/handoff"')
    # C 腿（补丁 1）：sub-2 收口之后，**在同一个会话里**再派一发 → 编号必须是 3。
    # 放在 ④ 的 ctrl+d 之前：父层得还是活的。
    stage_c_respawn(fd2, scr2, dl, v, port, workspace, raw2)
    # ④ 再 ctrl+d：退出码 0，且没有第二次自动续跑（去重腿真的管用）。
    v["resume_reqs_before_exit2"] = (state_get(port) or {}).get(
        "resume_reqs", 0)
    send(fd2, b"\x04")
    v["exit2_code"] = wait_exit(v["tui_pid2"], EXIT_SECS, fd2, scr2, raw2)
    v["resume_reqs_after_exit2"] = (state_get(port) or {}).get(
        "resume_reqs", 0)
    v["handoff_count_after_exit2"] = logs_count(
        workspace, '"type":"subagent/handoff"')
    v["no_second_resume"] = (
        v["resume_reqs_after_exit2"] == v["resume_reqs_before_exit2"]
        and v["handoff_count_after_exit2"] == v["handoff_count"])


def stage_b_third(fd3, scr3, dl, v, port, workspace, raw3):
    """B 腿 ④：第三次 `--continue` —— 去重腿必须让扫描一条都不续。

    C 腿（补丁 1）已经在同一个会话里**合法地**造出了 sub-3，所以这里不能再按
    「日志里没有 id:3」判（那会与 C 腿打架）。改成按**事件计数不变** + 没有
    sub-4 + resume_reqs 不变来判 —— 判的仍是「第三次 resume 一条都没续」。
    """
    pump(fd3, scr3, dl.slice(FRAME_SECS), raw3)
    # 第三次是「只起来看它续不续」，只要会话恢复那一行 / 输入行出现即可。
    # 判据看**原始字节流**（raw3），不看最后那一屏：会话被 C 腿撑长之后回放的内容
    # 会把「已恢复」那行顶出可视区（30 行），按屏判会假红。
    end = time.monotonic() + dl.slice(B_FRAME3_SECS)
    while time.monotonic() < end:
        if raw3.has("[session] 已恢复") or "Ask anything" in scr3.text():
            break
        if not pump(fd3, scr3, 0.2, raw3):
            break
    v["frame3_ok"] = (raw3.has("[session]") or "Ask anything" in scr3.text())
    # 诊断（假红时要能一眼看出是「没起来」还是「那条通知滚出屏 / 被样式切开」）。
    # 实测：`已恢复` 那几个字在原始流里被样式切开了（`frame3_raw_resumed` 恒假），
    # 所以只认 `[session]` 这个不会跨段的前缀 + 退出码 0。
    v["frame3_raw_len"] = len(raw3.buf)
    v["frame3_raw_session"] = raw3.has("[session]")
    v["frame3_raw_resumed"] = raw3.has("已恢复")
    st0 = state_get(port) or {}
    v["resume_reqs_before_third"] = st0.get("resume_reqs", 0)
    sleep_secs = int(st0.get("sleep_secs", 18)) if st0 else 18
    needle = ("sleep %d" % sleep_secs).encode()
    starts_before = logs_count(workspace, '"type":"subagent/start"')
    v["starts_before_third"] = starts_before
    spawned = False
    end = time.monotonic() + dl.slice(B_DEDUP_SECS)
    while time.monotonic() < end:
        # 再续一个的话编号会接着往后走（C 腿之后是 4）：目录/事件/真进程三条都看。
        if result_text_for(workspace, "sub-4") \
                or logs_contain(workspace, '"from":3,"to":4'):
            spawned = True
            break
        if find_worker(v["tui_pid3"], needle) is not None:
            spawned = True
            break
        if not pump(fd3, scr3, 0.2, raw3):
            break
    v["third_resume_spawned"] = spawned
    v["handoff_count_after_third"] = logs_count(
        workspace, '"type":"subagent/handoff"')
    v["start_count_after_third"] = logs_count(
        workspace, '"type":"subagent/start"')
    st = state_get(port) or {}
    v["resume_reqs_after_third"] = st.get("resume_reqs", 0)
    send(fd3, b"\x04")
    v["exit3_code"] = wait_exit(v["tui_pid3"], EXIT_SECS, fd3, scr3, raw3)
    v["no_third_resume"] = (
        not spawned
        and v["handoff_count_after_third"] == v["handoff_count"]
        and v["start_count_after_third"] == starts_before
        and v["resume_reqs_after_third"] == v["resume_reqs_before_third"])


def drive_leg_b(port, workspace, timeout):
    """B 腿：父派工人 → ctrl+d → SIGKILL 工人 → --continue → 自动续跑。"""
    os.makedirs(workspace, exist_ok=True)
    dl = Deadline(timeout)
    v = {"leg": "b"}
    t0 = time.monotonic()
    tui_pid, fd = launch(port, workspace)
    v["tui_pid"] = tui_pid
    scr = Screen()
    raw = Raw()
    tui2 = None
    fd2 = None
    scr2 = None
    raw2 = None
    tui3 = None
    fd3 = None
    exited = False
    exited2 = False
    exited3 = False
    try:
        stage_spawn(fd, scr, dl, v, port, raw)
        stage_b_detach_kill(fd, scr, dl, v, raw, workspace)
        exited = True               # 父 #1 已在 stage_b_detach_kill 收尸
        tui2, fd2 = launch(port, workspace, extra=["--continue"])
        v["tui_pid2"] = tui2
        scr2 = Screen()
        raw2 = Raw()
        stage_b_resume(fd2, scr2, dl, v, port, workspace, raw2)
        stage_b_verify(fd2, scr2, dl, v, port, workspace, raw2)
        v["state_at_end"] = state_get(port)
        exited2 = True              # 父 #2 已在 stage_b_verify 收尸
        # ④ 第三次 --continue：handoff/end 去重腿在这儿才看得见（绿：一条都不续）。
        tui3, fd3 = launch(port, workspace, extra=["--continue"])
        v["tui_pid3"] = tui3
        scr3 = Screen()
        raw3 = Raw()
        stage_b_third(fd3, scr3, dl, v, port, workspace, raw3)
        v["final_frame3"] = scr3.text()
        exited3 = True              # 父 #3 已在 stage_b_third 收尸
    finally:
        if not exited:
            try:
                os.kill(tui_pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(tui_pid, 0)
            except OSError:
                pass
        if tui2 is not None and not exited2:
            try:
                os.kill(tui2, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(tui2, 0)
            except OSError:
                pass
        if tui3 is not None and not exited3:
            for p in subtree(tui3):
                try:
                    os.kill(p, signal.SIGKILL)
                except OSError:
                    pass
            try:
                os.waitpid(tui3, 0)
            except OSError:
                pass
        # 两个工人万一还活着就杀掉（本驱动自己的产物，不留垃圾）。
        for wpid, st in ((v.get("worker_pid"), v.get("worker_starttime")),
                         (v.get("worker2_pid"),
                          v.get("worker2_starttime"))):
            if wpid and alive(wpid, st):
                try:
                    os.kill(wpid, signal.SIGKILL)
                except OSError:
                    pass
        for fd_ in (fd, fd2, fd3):
            if fd_ is not None:
                try:
                    os.close(fd_)
                except OSError:
                    pass
    st = state_get(port)
    if st:
        for k in ("parent_reqs", "child_reqs", "child_bash_calls",
                  "child_final_reqs", "stray_reqs", "resume_reqs",
                  "resume_done_reqs", "parent_note_reqs", "parent_spawns"):
            v.setdefault(k, st.get(k, 0))
    v["elapsed_secs"] = round(time.monotonic() - t0, 1)
    v["final_frame"] = scr2.text() if scr2 is not None else ""
    return v


def drive_leg_a(port, workspace, timeout):
    """A 腿：父派工人 → ctrl+d → 工人把当前回合跑完才退出（F1）。"""
    os.makedirs(workspace, exist_ok=True)
    tui_pid, fd = launch(port, workspace)
    dl = Deadline(timeout)
    scr = Screen()
    raw = Raw()
    v = {"tui_pid": tui_pid}
    exited = False
    t0 = time.monotonic()
    try:
        stage_spawn(fd, scr, dl, v, port, raw)
        stage_detach(fd, scr, dl, v, raw)
        exited = True               # 父进程在 stage_detach 里已经收了尸
        stage_finish(fd, scr, dl, v, workspace, raw)
    finally:
        if not exited:
            try:
                os.kill(tui_pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(tui_pid, 0)
            except OSError:
                pass
        # 收尾：工人万一还活着就杀掉（本驱动自己的产物，不留垃圾）
        wpid = v.get("worker_pid")
        if wpid and alive(wpid, v.get("worker_starttime")):
            try:
                os.kill(wpid, signal.SIGKILL)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass
    st = state_get(port)
    if st:
        v["parent_reqs"] = st.get("parent_reqs", 0)
        v["child_reqs"] = st.get("child_reqs", 0)
        v["child_bash_calls"] = st.get("child_bash_calls", 0)
        v["child_final_reqs"] = st.get("child_final_reqs", 0)
        v["stray_reqs"] = st.get("stray_reqs", 0)
    v["elapsed_secs"] = round(time.monotonic() - t0, 1)
    v["final_frame"] = scr.text()
    return v


def check_leg_a(v):
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    check(v.get("frame_ok"), "首帧没画出来（'Ask anything' 不在屏上）")
    check(v.get("gateway_state_ok"), "假网关的 /state 读不到（判据少一条腿）")
    check(v.get("worker_spawned"),
          "没找到跑 `sleep N` 的工人子进程（工人没派出去 / 没跑到慢 bash）")
    check(v.get("tab_seen"), "主屏没出现 sub-1 [subagent]（工人标签没建出来）")
    check(v.get("parent_idle"),
          "父代理那一轮没收口（屏上没有 PARENT-DONE-OK，ctrl+d 的语义不作数）")
    check(v.get("alive_before_detach"),
          "发 ctrl+d 之前工人就已经不在了（判据不作数）")
    check(v.get("exit_code") == 0,
          "父进程没在 ctrl+d 之后以 0 退出（退出码 %r）" % (v.get("exit_code"),))
    check(v.get("detach_line"),
          "父进程没打出 detach 那一行（`[monitor] … detached`）")
    check(v.get("alive_after_detach"),
          "detach 之后 2s 工人就没了（老现场：-2 被当成「用户要停」；state=%r）"
          % (v.get("state_after_detach"),))
    # 空转：那条 sleep 跑着的窗口里，worker 自己不该烧 CPU（写死掉的 PTY 不许
    # 变成忙等）。阈值 60% 单核：CI 上有抖动，但忙等是 100%。
    pct = v.get("worker_cpu_pct")
    check(pct is None or pct < 60.0,
          "detach 之后 worker 在空转（%.1f%% 单核：写死掉的 PTY 变成了忙等）"
          % (pct or 0.0,))
    check(v.get("result_has_done"),
          "工人的 result 没落盘 / 不含 STATUS: DONE（当前回合没跑完）")
    check(v.get("result_has_child"),
          "工人的 result 不含 CHILD-DONE-OK（终答不对）")
    check(v.get("worker_log_ok"),
          "工人的会话日志里没有 CHILD-DONE-OK（终答没进历史）")
    check(v.get("worker_gone"), "工人跑完却没退出（留了个长期挂着的孤儿）")
    return failures


def check_leg_b(v):
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    check(v.get("frame_ok"), "首帧没画出来（'Ask anything' 不在屏上）")
    check(v.get("gateway_state_ok"), "假网关的 /state 读不到（判据少一条腿）")
    check(v.get("worker_spawned"), "工人没派出去 / 没跑到慢 bash")
    check(v.get("tab_seen"), "主屏没出现 sub-1 [subagent]")
    check(v.get("parent_idle"), "父代理那一轮没收口（没有 PARENT-DONE-OK）")
    check(v.get("alive_before_detach"), "发 ctrl+d 之前工人就已经不在了")
    check(v.get("exit_code") == 0,
          "父进程 ctrl+d 之后没以 0 退出（%r）" % (v.get("exit_code"),))
    check(v.get("detach_line"), "父进程没打出 detach 那一行")
    check(v.get("old_result_absent_or_partial"),
          "杀工人之前旧 result 已有 STATUS: DONE（竞态：B 腿前提不成立）")
    check(v.get("worker_killed"), "工人没被杀掉（模拟崩溃失败）")
    check(v.get("frame2_ok"), "第二个 TUI 首帧没画出来")
    check(v.get("worker2_spawned"), "续跑的新工人不存在（F2 没自动续跑）")
    check(v.get("handoff_from_to"),
          "父会话日志没有 subagent/handoff from=1,to=2")
    check(v.get("start_id2"), "父会话日志没有 subagent/start id=2")
    check(v.get("note_seen"), "监工上下文没有「已自动续跑为」")
    check(v.get("parent_resumed"), "屏上没有 PARENT-RESUMED-OK")
    check((v.get("resume_reqs") or 0) >= 2,
          "网关 resume_reqs < 2（%r）：续跑请求没到" % (v.get("resume_reqs"),))
    check((v.get("resume_done_reqs") or 0) >= 1,
          "网关 resume_done_reqs < 1（%r）" % (v.get("resume_done_reqs"),))
    check((v.get("parent_note_reqs") or 0) >= 1,
          "网关 parent_note_reqs < 1（%r）" % (v.get("parent_note_reqs"),))
    check(v.get("result2_has_done"),
          "workers/sub-2/result 没落盘 / 不含 STATUS: DONE")
    check(v.get("result2_has_child"),
          "workers/sub-2/result 不含 CHILD-DONE-OK")
    check(v.get("exit2_code") == 0,
          "第二次 ctrl+d 退出码不是 0（%r）" % (v.get("exit2_code"),))
    check(v.get("handoff_count") == 1,
          "subagent/handoff 不是 1 条（%r）：去重失效" % (v.get("handoff_count"),))
    # C 腿（补丁 1）：同一个会话里再派一发 → 编号 3，且 sub-2 的 result 没被覆盖。
    check(v.get("parent2_final_seen"),
          "C 腿：父层再派一发之后没收口（屏上没有 PARENT-DONE2-OK）")
    check(v.get("sub3_dir"),
          "C 腿：没有 workers/sub-3 目录（新工人没拿到编号 3）")
    check(v.get("result3_has_done"),
          "C 腿：workers/sub-3/result 没落盘 / 不含 STATUS: DONE")
    check(v.get("start_id3"),
          "C 腿：父会话日志没有 subagent/start id=3 —— 新工人拿到的编号不是 3"
          "（`deleg_resume_scan` 末尾把 next_id 改小了？）")
    check(v.get("result2_intact"),
          "C 腿：workers/sub-2/result 被新工人覆盖了（%r）：编号撞车"
          % (v.get("result2_intact"),))
    check((v.get("parent2_spawns") or 0) >= 1,
          "C 腿：网关 parent2_spawns < 1（%r）：那一发没按编排走"
          % (v.get("parent2_spawns"),))
    check((v.get("child2_final_reqs") or 0) >= 1,
          "C 腿：网关 child2_final_reqs < 1（%r）：新工人没跑完"
          % (v.get("child2_final_reqs"),))
    check(v.get("no_second_resume"),
          "第二次 resume 又续了一个（resume_reqs 继续涨 / handoff 变多）")
    check(v.get("frame3_ok"), "第三次 --continue 的首帧没画出来")
    check(v.get("exit3_code") == 0,
          "第三次 ctrl+d 退出码不是 0（%r）" % (v.get("exit3_code"),))
    check(v.get("no_third_resume"),
          "第三次 --continue 又续了一个（handoff/end 去重失效："
          "spawned=%r handoff=%r starts=%r→%r resume=%r/%r）"
          % (v.get("third_resume_spawned"),
             v.get("handoff_count_after_third"),
             v.get("starts_before_third"),
             v.get("start_count_after_third"),
             v.get("resume_reqs_before_third"),
             v.get("resume_reqs_after_third")))
    return failures


# ============================================================
# D 腿（认领腿）：退出时工人还在跑 → 立刻回来 → 认领它，不许续跑第二个
# ============================================================
def stage_d_detach(fd, scr, dl, v, workspace, raw):
    """D 腿 ①：父 ctrl+d 优雅退出，而工人**还在跑**（认领腿的前提）。"""
    v["alive_before_detach"] = alive(v.get("worker_pid"),
                                     v.get("worker_starttime"))
    send(fd, b"\x04")
    v["exit_code"] = wait_exit(v["tui_pid"], EXIT_SECS, fd, scr, raw)
    v["detach_line"] = raw.has("[monitor]") and raw.has("detached")
    v["detach_event"] = logs_contain(
        workspace, '"type":"subagent/detach"')
    # 判活的时间点与 A 腿不同：这里是「退出那一刻还活着」——D 腿要的就是
    # 「退出时工人还在跑」，晚一秒它跑完了，现场就变成 A/B 那两条腿了。
    v["alive_at_exit"] = alive(v.get("worker_pid"),
                               v.get("worker_starttime"))


def claim_tab_probe(fd, scr, dl, raw, before, budget):
    """D 腿：Ctrl+B n 之后边等边认「工人标签」——pane 态 / 日志态都算切到了。

    返回 (pane_seen, switched_seen)：pane_seen 要求屏上出现**工人自己的 TUI**
    （信息行 `Build` chip；主代理那套是 `Monitor`）；switched_seen 只要求屏
    确实换成了工人标签（日志级正文的 `[started` / `[turn 开始]`，或底部那句
    「输入仍发给主代理」/ pane 态的 `shift+拖选`）—— 后者在没有 PTY 的老二进制
    上也能绿，用来把「切标签这个动作」与「标签是不是 TUI pane」分开判。
    """
    pane_seen = False
    switched = False
    end = time.monotonic() + dl.slice(budget)
    while time.monotonic() < end:
        t = scr.text()
        if t != before:
            if "Build" in t:
                pane_seen = True
            if ("Build" in t or "[started" in t or "[turn 开始]" in t
                    or "输入仍发给主代理" in t or "shift+拖选" in t):
                switched = True
        if pane_seen:
            break
        if not pump(fd, scr, 0.1, raw):
            break
    return pane_seen, switched


def wait_main_tab(fd, scr, budget, dl, raw):
    """等主标签回来：标签条上 `[main]` 又是活动格，两种子标签提示都消失。

    不能只看 `Monitor`：日志级子标签的底部仍是主代理那套输入区（也有 Monitor
    chip）。也不能靠「屏上没有 `Build`」：逐行差分重画会留下没被覆写的旧格，
    所以正判据取活动格的方括号（见 `tabsbar_draw_item`：活动格是 `[名字]`）。
    """
    end = time.monotonic() + dl.slice(budget)
    while time.monotonic() < end:
        t = scr.text()
        if ("[main]" in t and "Ask anything" in t
                and "shift+拖选" not in t
                and "输入仍发给主代理" not in t):
            return True
        if not pump(fd, scr, 0.1, raw):
            break
    return False


def claim_tab_check(fd2, scr2, dl, v, raw2):
    """D 腿 ②：认领来的工人标签必须是**工人自己的 TUI pane**，不是日志级正文。

    时机很紧：工人那条 `sleep 15` 还在跑，它一跑完标签就关、活动标签自动回
    main —— 所以这段放在 `frame2_ok` 之后立刻做，超时给短，失败不抛异常。
    """
    before = scr2.text()
    send(fd2, b"\x02n")                    # Ctrl+B n = 下一个标签（工人）
    pane, switched = claim_tab_probe(fd2, scr2, dl, raw2, before,
                                     D_TAB_PANE_SECS)
    pump(fd2, scr2, 0.25, raw2)            # 让这一帧画完再读底部提示
    t = scr2.text()
    v["claim_tab_pane"] = pane
    v["claim_tab_switched"] = switched
    # pane 态底部是 `shift+拖选 = 原生选择`；日志级子标签是「输入仍发给主代理」
    # （文案见 src/term/tui/tabs.uya 的 tabsbar_hint_draw）。
    v["claim_tab_hint"] = ("shift+拖选" in t
                           and "输入仍发给主代理" not in t)
    send(fd2, b"\x02p")                    # Ctrl+B p = 上一个标签（回 main）
    v["claim_tab_back"] = wait_main_tab(fd2, scr2, D_TAB_BACK_SECS, dl, raw2)


def stage_d_claim(fd2, scr2, dl, v, port, workspace, raw2):
    """D 腿 ②：`--continue` 回来 → **认领**原工人，不许续跑出第二个。"""
    pump(fd2, scr2, dl.slice(FRAME_SECS), raw2)
    v["frame2_ok"] = "Ask anything" in scr2.text()
    # 趁工人还在 `sleep 15` 的窗口里切一趟标签：认领来的工人标签应当是它自己
    # 的 TUI pane（`Build` chip + pane 态提示），不是日志级正文。
    claim_tab_check(fd2, scr2, dl, v, raw2)
    st = state_get(port)
    sleep_secs = int(st.get("sleep_secs", 15)) if st else 15
    # 全局扫描用**整条命令**当 needle：本机 / CI 上可能还有别人的 `sleep 15`
    # （那是别的会话的现场），只按 `sleep N` 找会把它算成第二个工人。
    needle = ("sleep %d && echo CHILD_SLEEP_DONE" % sleep_secs).encode()
    wpid = v.get("worker_pid")
    # 「已认领，仍在运行」是 `deleg_resume_scan` 认领成功那一刻入队的通知；
    # 空闲循环（`bg_notes_drive`）把它投递成一条 user 消息并自己开一回合 ——
    # 所以它会在父会话日志里，也换来假网关的一发 parent-claim 回话。
    #
    # 等它的同时**边采样本**：绿 = 任何时刻都恰好一个工人在跑、都在原工人
    # 子树里、新 TUI 子树里一个都没有；红对照（撤掉 alive gate）会同时出现
    # 两个工人 —— 只看「等完之后那一刻」会漏掉，因为两条 `sleep 15` 都会跑完。
    max_sleeps = len(find_needle_pids(needle))
    in_orig_ok = True
    new_tree_seen = None
    end = time.monotonic() + dl.slice(D_CLAIM_SECS)
    claim_seen = False
    while time.monotonic() < end:
        cur = find_needle_pids(needle)
        if len(cur) > max_sleeps:
            max_sleeps = len(cur)
        if cur and wpid is not None and not all(
                p in subtree(wpid) for p in cur):
            in_orig_ok = False
        nw = find_worker(v["tui_pid2"], needle)
        if nw is not None and new_tree_seen is None:
            new_tree_seen = nw
        if logs_contain(workspace, CLAIM_MARK) or CLAIM_MARK in scr2.text():
            claim_seen = True
            break
        if not pump(fd2, scr2, 0.2, raw2):
            break
    v["claim_note"] = claim_seen
    v["max_sleeps"] = max_sleeps
    v["sleep_in_orig"] = in_orig_ok
    v["new_tree_worker"] = new_tree_seen
    v["claim_ok_seen"] = wait_text(fd2, scr2, CLAIM_OK, D_CLAIM_SECS, dl, raw2)
    st = wait_state(port, lambda s: s.get("parent_claim_reqs", 0) >= 1,
                    D_CLAIM_SECS, dl)
    v["parent_claim_reqs"] = st.get("parent_claim_reqs", 0) if st else None
    v["parent_spawns_d"] = st.get("parent_spawns", 0) if st else None
    # 注册表：只有原来那一条 start（id 1），一条 handoff 都不许有。
    # 用「同一行同时含 `"id":`」的口径：工人会话头部那条 subagent/start 不算
    # 「父层又派了一个工人」（见 `logs_count_line`）。
    v["start_count"] = logs_count_line(workspace, '"type":"subagent/start"',
                                       '"id":')
    v["start_id2"] = log_line_has(workspace, '"type":"subagent/start"',
                                  '"id":2')
    v["handoff_count"] = logs_count(workspace, '"type":"subagent/handoff"')
    # 诊断：等完之后那一刻还剩几条（工人跑完就没了，不作判据）。
    sleeps = find_needle_pids(needle)
    v["sleep_pids"] = sleeps
    v["sleep_count"] = len(sleeps)
    v["orig_worker_alive"] = alive(wpid, v.get("worker_starttime"))
    # 假网关：认领腿一条续跑请求都不该有（续跑走 RESUME_MARK 那一支）。
    st = state_get(port) or {}
    v["resume_reqs"] = st.get("resume_reqs", 0)
    v["resume_done_reqs"] = st.get("resume_done_reqs", 0)


def stage_d_finish(fd2, scr2, dl, v, port, workspace, raw2):
    """D 腿 ③④：原工人跑完写 result → 完成通知叫醒监工（只一次）→ 退出码 0。"""
    txt = ""
    end = time.monotonic() + dl.slice(D_RESULT_SECS)
    while time.monotonic() < end:
        txt = result_text_for(workspace, "sub-1")
        if "STATUS: DONE" in txt:
            break
        if not pump(fd2, scr2, 0.2, raw2):
            break
    v["result1_has_done"] = "STATUS: DONE" in txt
    v["result1_has_child"] = "CHILD-DONE-OK" in txt
    # 跑完就该走（不留长期挂着的孤儿）。
    end = time.monotonic() + dl.slice(GONE_SECS)
    gone = False
    while time.monotonic() < end:
        if not alive(v.get("worker_pid"), v.get("worker_starttime")):
            gone = True
            break
        time.sleep(0.1)
    v["worker_gone"] = gone
    # 被完成通知叫醒：假网关收到一发 parent-done（正文带「[子代理完成] sub-1」）。
    v["wake_ok_seen"] = wait_text(fd2, scr2, WAKE_OK, D_WAKE_SECS, dl, raw2)
    st = wait_state(port, lambda s: s.get("parent_done_reqs", 0) >= 1,
                    D_WAKE_SECS, dl)
    v["parent_done_reqs"] = st.get("parent_done_reqs", 0) if st else None
    v["parent_claim_reqs_end"] = (st or {}).get("parent_claim_reqs", 0)
    v["resume_reqs_end"] = (st or {}).get("resume_reqs", 0)
    v["resume_done_reqs_end"] = (st or {}).get("resume_done_reqs", 0)
    # 去重（这族 bug 的常见形态：每次 resume 都补发一条旧完成通知）。
    v["done_note_count"] = logs_count(workspace, DONE_SUB1_MARK)
    v["claim_note_count"] = logs_count(workspace, CLAIM_MARK)
    v["done_note_on_screen"] = DONE_SUB1_MARK in scr2.text()
    send(fd2, b"\x04")
    v["exit2_code"] = wait_exit(v["tui_pid2"], EXIT_SECS, fd2, scr2, raw2)


def drive_leg_d(port, workspace, timeout):
    """D 腿：退出时工人还在跑 → `--continue` 认领它（不许续跑出第二个）。"""
    os.makedirs(workspace, exist_ok=True)
    dl = Deadline(timeout)
    v = {"leg": "d"}
    t0 = time.monotonic()
    tui_pid, fd = launch(port, workspace)
    v["tui_pid"] = tui_pid
    scr = Screen()
    raw = Raw()
    tui2 = None
    fd2 = None
    scr2 = None
    raw2 = None
    exited = False
    exited2 = False
    try:
        stage_spawn(fd, scr, dl, v, port, raw)
        stage_d_detach(fd, scr, dl, v, workspace, raw)
        exited = True               # 父 #1 已在 stage_d_detach 收尸
        # **立刻**回来：工人还在跑（`stage_d_detach` 的 alive_at_exit 钉着）。
        tui2, fd2 = launch(port, workspace, extra=["--continue"])
        v["tui_pid2"] = tui2
        scr2 = Screen()
        raw2 = Raw()
        stage_d_claim(fd2, scr2, dl, v, port, workspace, raw2)
        stage_d_finish(fd2, scr2, dl, v, port, workspace, raw2)
        v["state_at_end"] = state_get(port)
        exited2 = True              # 父 #2 已在 stage_d_finish 收尸
    finally:
        if not exited:
            try:
                os.kill(tui_pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(tui_pid, 0)
            except OSError:
                pass
        if tui2 is not None and not exited2:
            for p in subtree(tui2):
                try:
                    os.kill(p, signal.SIGKILL)
                except OSError:
                    pass
            try:
                os.waitpid(tui2, 0)
            except OSError:
                pass
        # 工人万一还活着就杀掉（本驱动自己的产物，不留垃圾）。
        wpid = v.get("worker_pid")
        if wpid and alive(wpid, v.get("worker_starttime")):
            try:
                os.kill(wpid, signal.SIGKILL)
            except OSError:
                pass
        for fd_ in (fd, fd2):
            if fd_ is not None:
                try:
                    os.close(fd_)
                except OSError:
                    pass
    st = state_get(port)
    if st:
        for k in ("parent_reqs", "child_reqs", "child_bash_calls",
                  "child_final_reqs", "stray_reqs", "resume_reqs",
                  "resume_done_reqs", "parent_note_reqs", "parent_spawns",
                  "parent_claim_reqs", "parent_done_reqs"):
            v.setdefault(k, st.get(k, 0))
    v["elapsed_secs"] = round(time.monotonic() - t0, 1)
    v["final_frame"] = scr2.text() if scr2 is not None else ""
    return v


def check_leg_d(v):
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    check(v.get("frame_ok"), "首帧没画出来（'Ask anything' 不在屏上）")
    check(v.get("gateway_state_ok"), "假网关的 /state 读不到（判据少一条腿）")
    check(v.get("worker_spawned"), "工人没派出去 / 没跑到慢 bash")
    check(v.get("tab_seen"), "主屏没出现 sub-1 [subagent]")
    check(v.get("parent_idle"), "父代理那一轮没收口（没有 PARENT-DONE-OK）")
    check(v.get("alive_before_detach"), "发 ctrl+d 之前工人就已经不在了")
    check(v.get("exit_code") == 0,
          "父进程 ctrl+d 之后没以 0 退出（%r）" % (v.get("exit_code"),))
    check(v.get("detach_line"), "父进程没打出 detach 那一行")
    check(v.get("detach_event"),
          "父会话日志没有 subagent/detach 事件（优雅退出才写 detach）")
    check(v.get("alive_at_exit"),
          "父进程退出那一刻工人已经不在了（D 腿前提不成立：它应该还在跑）")
    # 认领而不是续跑：通知、回合、注册表、网关四条腿。
    check(v.get("frame2_ok"), "第二个 TUI 首帧没画出来")
    # 认领来的工人标签：得是**工人自己的 TUI pane**，不是日志级正文。
    check(v.get("claim_tab_pane"),
          "认领来的工人标签不是 TUI pane（屏上没有 Build chip）")
    check(v.get("claim_tab_hint"),
          "认领来的工人标签底部不是 pane 提示（缺 shift+拖选 / "
          "出现『输入仍发给主代理』）")
    check(v.get("claim_tab_back"), "切回主标签失败")
    check(v.get("claim_note"),
          "监工上下文没有「已认领，仍在运行」（工人没被认领回来）")
    check(v.get("claim_ok_seen"),
          "屏上没有 PARENT-CLAIM-OK（认领通知没被投递成一个回合）")
    check((v.get("parent_claim_reqs") or 0) >= 1,
          "网关 parent_claim_reqs < 1（%r）：认领通知没进模型上下文"
          % (v.get("parent_claim_reqs"),))
    check(v.get("handoff_count") == 0,
          "父会话日志出现了 subagent/handoff（%r 条）：F2 又续了一个工人"
          % (v.get("handoff_count"),))
    check(not v.get("start_id2"),
          "父会话日志出现了 subagent/start id=2：续跑出了第二个工人")
    check(v.get("start_count") == 1,
          "subagent/start 不是 1 条（%r）：工人数量不对"
          % (v.get("start_count"),))
    check((v.get("resume_reqs") or 0) == 0,
          "网关 resume_reqs == %r（应为 0）：出现了续跑请求"
          % (v.get("resume_reqs"),))
    check((v.get("resume_done_reqs") or 0) == 0,
          "网关 resume_done_reqs == %r（应为 0）：续跑工人跑完了"
          % (v.get("resume_done_reqs"),))
    # 真进程：认领窗口里任何时刻都只有一个工人在跑，而且是原来那个
    # （不是新起的）；新 TUI 的子树里一个都不许有。
    check(v.get("max_sleeps") == 1,
          "认领窗口里同时跑着 %r 个工人（应恰好 1 个）：重复工人"
          % (v.get("max_sleeps"),))
    check(v.get("sleep_in_orig"),
          "那条 sleep 不在原工人的子树里（%r）：认领的不是同一个工人"
          % (v.get("sleep_pids"),))
    check(v.get("new_tree_worker") is None,
          "新 TUI 的子树里冒出一个工人（pid %r）：重复工人"
          % (v.get("new_tree_worker"),))
    check(v.get("orig_worker_alive"),
          "认领之后原工人不在了（并不是「接着跑」）")
    # 工人跑完 → result 落盘 → 完成通知叫醒监工 → 只叫一次。
    check(v.get("result1_has_done"),
          "workers/sub-1/result 没落盘 / 不含 STATUS: DONE")
    check(v.get("result1_has_child"),
          "workers/sub-1/result 不含 CHILD-DONE-OK")
    check(v.get("worker_gone"), "工人跑完却没退出（留了个长期挂着的孤儿）")
    check(v.get("wake_ok_seen"), "屏上没有 PARENT-WOKE-OK（监工没被叫醒）")
    check((v.get("parent_done_reqs") or 0) >= 1,
          "网关 parent_done_reqs < 1（%r）：完成通知没进模型上下文"
          % (v.get("parent_done_reqs"),))
    check(v.get("done_note_count") == 1,
          "「[子代理完成] sub-1」在父会话日志里出现 %r 次（应为 1）：去重失效"
          % (v.get("done_note_count"),))
    check((v.get("resume_reqs_end") or 0) == 0,
          "收尾时网关 resume_reqs == %r（应为 0）：中途续跑过"
          % (v.get("resume_reqs_end"),))
    check(v.get("exit2_code") == 0,
          "第二次 ctrl+d 退出码不是 0（%r）" % (v.get("exit2_code"),))
    return failures


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--leg", choices=("a", "b", "d"), default="a",
                    help="a = F1 detach 后工人跑完；b = F2 恢复时自动续跑；"
                         "d = 工人还在跑时恢复必须认领它（不许续跑第二个）")
    ap.add_argument("--timeout", type=float, default=90.0,
                    help="整场判据的总上限（秒）；B 腿建议 150+")
    args = ap.parse_args()

    if args.leg == "d":
        v = drive_leg_d(args.port, args.workspace, args.timeout)
        failures = check_leg_d(v)
        keys = ("frame_ok", "gateway_state_ok", "worker_pid", "worker_spawned",
                "tab_seen", "parent_idle", "alive_before_detach",
                "exit_code", "detach_line", "detach_event", "alive_at_exit",
                "frame2_ok", "claim_tab_switched", "claim_tab_pane",
                "claim_tab_hint", "claim_tab_back",
                "claim_note", "claim_ok_seen",
                "parent_claim_reqs", "parent_spawns_d", "start_count",
                "start_id2", "handoff_count", "sleep_pids", "sleep_count",
                "max_sleeps", "orig_worker_alive", "sleep_in_orig",
                "new_tree_worker",
                "resume_reqs", "resume_done_reqs", "result1_has_done",
                "result1_has_child", "worker_gone", "wake_ok_seen",
                "parent_done_reqs", "parent_claim_reqs_end",
                "resume_reqs_end", "resume_done_reqs_end", "done_note_count",
                "claim_note_count", "done_note_on_screen", "exit2_code",
                "state_at_end", "elapsed_secs")
    elif args.leg == "b":
        v = drive_leg_b(args.port, args.workspace, args.timeout)
        failures = check_leg_b(v)
        keys = ("frame_ok", "gateway_state_ok", "worker_pid", "worker_spawned",
                "tab_seen", "parent_idle", "alive_before_detach",
                "exit_code", "detach_line", "old_result_absent_or_partial",
                "worker_killed", "killed_pids", "frame2_ok", "worker2_pid",
                "worker2_spawned", "handoff_from_to", "start_id2",
                "note_seen", "parent_resumed", "resume_reqs",
                "resume_done_reqs", "parent_note_reqs", "parent_spawns",
                "result2_has_done", "result2_has_child", "exit2_code",
                "handoff_count", "no_second_resume", "state_at_end",
                "parent2_final_seen", "sub3_dir", "result3_has_done",
                "start_id3", "result2_intact", "parent2_spawns",
                "child2_reqs", "child2_final_reqs",
                "frame3_ok", "frame3_raw_len", "frame3_raw_session",
                "frame3_raw_resumed", "third_resume_spawned",
                "starts_before_third",
                "start_count_after_third",
                "handoff_count_after_third", "resume_reqs_before_third",
                "resume_reqs_after_third", "exit3_code", "no_third_resume",
                "elapsed_secs")
    else:
        v = drive_leg_a(args.port, args.workspace, args.timeout)
        failures = check_leg_a(v)
        keys = ("frame_ok", "gateway_state_ok", "worker_pid", "worker_spawned",
                "worker_seen_after", "tab_seen", "parent_idle",
                "alive_before_detach", "exit_code", "detach_line",
                "state_after_detach", "alive_after_detach", "worker_cpu_pct",
                "result_path", "result_has_done", "result_has_child",
                "worker_log_ok", "worker_gone", "parent_reqs", "child_reqs",
                "child_bash_calls", "child_final_reqs", "stray_reqs",
                "elapsed_secs")

    print("---- 判据 ----")
    for k in keys:
        if k in v:
            print("%-20s: %s" % (k, v.get(k)))
    if os.environ.get("PTY_DUMP") or failures:
        print("\n---- 最后一屏 ----")
        print(v.get("final_frame", ""))
        if v.get("final_frame3"):
            print("\n---- 第三次 --continue 收尾屏 ----")
            print(v.get("final_frame3", ""))
    if failures:
        print("\n---- 失败 ----")
        for f in failures:
            print("FAIL:", f)
        print("\nVERDICT: FAIL")
        return 1
    print("\nVERDICT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())