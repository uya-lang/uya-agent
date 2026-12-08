#!/usr/bin/env python3
"""PTY 驱动（F1 验收用，不属于产品）：父进程 detach 之后工人要把当前回合跑完。

判据见 docs/monitor-worker-detach-resume-design.md §4.2 的 A 腿：
  1. 真 TUI 起得来；父代理派出工人，工人**真的跑到** `sleep N`
     （判据在 /proc 的子进程树里找那条 `sh -c`，不看屏 —— 屏上可能还没画）；
  2. 父代理那一轮收口（屏上出现 PARENT-DONE-OK = 它回到了空闲输入区）；
  3. 给父进程发 **ctrl+d**（优雅退出）：
     * 父进程退出码 0，并在 stderr（PTY 原始字节里）打出 detach 那一行；
     * **2 秒后工人进程仍活着且不是僵尸**（判据是 /proc 的 state + starttime，
       不看「是不是父进程的子进程」—— 父进程一退，它就被 init 收养了）；
  4. 随后工人把那一轮跑完：`<会话目录>/workers/sub-N/result` 落盘且含
     `STATUS: DONE`（工人自己的会话日志里也有 CHILD-DONE-OK），然后它自己退出。

老树（-2 分支直接置 quit）上第 3 步当场红：父进程一退，工人在 ~1 秒内就没了，
第 4 步的 result 永远不会出现。所有等待都有 deadline（`--timeout`，默认 90s），
不会卡到无限等。

用例：
    python3 testdata/pty_drive_detach.py --port PORT --workspace DIR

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


def launch(port, workspace):
    """起一对 PTY + 真 TUI（monitor 模式），返回 (tui_pid, master_fd)。"""
    env = dict(os.environ)
    env["UYA_AGENT_API_KEY"] = "dummy"
    env.pop("DEEPSEEK_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    argv = [BIN, "--no-dsh-config",
            "--base-url", "http://127.0.0.1:%d/v1" % port,
            "--api=chat", "--model", "detach-mock",
            "--workspace", workspace,
            "--agent-home", os.path.join(workspace, ".home"),
            "--monitor",
            "--tls-verify=none"]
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


def drive(port, workspace, timeout):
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--timeout", type=float, default=90.0,
                    help="整场判据的总上限（秒）；每一段等待都会被它再夹一次")
    args = ap.parse_args()

    v = drive(args.port, args.workspace, args.timeout)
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

    print("---- 判据 ----")
    for k in ("frame_ok", "gateway_state_ok", "worker_pid", "worker_spawned",
              "worker_seen_after", "tab_seen", "parent_idle",
              "alive_before_detach", "exit_code", "detach_line",
              "state_after_detach", "alive_after_detach", "worker_cpu_pct",
              "result_path",
              "result_has_done", "result_has_child", "worker_log_ok",
              "worker_gone", "parent_reqs", "child_reqs", "child_bash_calls",
              "child_final_reqs", "stray_reqs", "elapsed_secs"):
        if k in v:
            print("%-20s: %s" % (k, v.get(k)))
    if os.environ.get("PTY_DUMP") or failures:
        print("\n---- 最后一屏 ----")
        print(v.get("final_frame", ""))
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