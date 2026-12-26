#!/usr/bin/env python3
"""PTY 驱动（P163 验收用，不属于产品）：工人 Esc 停本回合 + 输入「继续」接着跑。

判据见 docs/worker-esc-stop-resume-design.md §4.2：
  1. 真 TUI 起得来；父代理派出工人，工人**真的跑到** `sleep N`
     （判据在 /proc 的子进程树里找那条 sh -c，不看屏 —— 屏上可能还没画）；
  2. `Ctrl+B n` 切到工人标签（屏上出现工人自己的提示词 = 父层正在 blit 它的屏），
     发**单独一个** ESC 字节（0x1b，后面至少 150ms 不跟任何字节）；
  3. 断言工人**还活着**（PTY 里那个父进程的 children 里仍有它、且不是僵尸）、
     屏上出现「已中断」、此时还没有 CHILD-DONE-OK；
  4. 敲「继续」+ 回车；
  5. 断言屏上出现 CHILD-DONE-OK、假网关收到带「继续」的工人请求、父层出现
     `[agents] sub-1 … idle` 的完成通知、TUI 在 ctrl+d 之后退出码 0。

老树（一次性工人）上第 3 步就红：Esc 之后工人直接收摊 ⇒ 进程没了。
所有等待都有 deadline（全局 `--timeout`，默认 60s），不会卡到无限等。

用例：
    python3 testdata/pty_drive_subesc.py --port PORT --workspace DIR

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

# 与 testdata/mock_gateway_subesc.py 是同一组常量（改一处就要改两处）。
MARK = "SUBESC_WORKER_MARK_9c31"
PARENT_TASK = "派一个工人"
CONTINUE = "继续"

COLS = 110
ROWS = 30

# 各段的等待预算（秒）。全局 deadline 会再夹一次（见 Deadline）。
FRAME_SECS = 1.2        # 首帧
WORKER_SECS = 20.0      # 等工人建标签 + 跑到慢 bash
PANE_SECS = 6.0         # 等 Ctrl+B n 切到工人标签
ALIVE_AFTER_ESC = 2.5   # Esc 之后多久判工人存活（设计要 2~3s）
INTERRUPT_SECS = 3.0    # 补等「已中断」
DONE_SECS = 25.0        # 输入「继续」之后等 CHILD-DONE-OK
NOTE_SECS = 15.0        # 等父层的完成通知
EXIT_SECS = 10.0        # ctrl+d 之后等退出

CSI_RE = re.compile(rb"\x1b\[([0-9;?]*)([A-Za-z])")
OSC_RE = re.compile(rb"\x1b\]([^\x07\x1b]*)(\x07|\x1b\\)")


class Screen:
    """极简终端解释器：够判断我们要找的字符串出现（与 pty_drive_watch.py 同一路子）。"""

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
def pump(fd, scr, seconds):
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


def proc_state(pid):
    """/proc/<pid>/stat 的状态字母：R/S/D/T/Z/X（读不到返回空串）。"""
    try:
        with open("/proc/%d/stat" % pid, "rb") as fh:
            raw = fh.read()
    except OSError:
        return ""
    # comm 里可能有空格 / 括号：状态在**最后一个** ')' 之后
    at = raw.rfind(b")")
    if at < 0:
        return ""
    parts = raw[at + 1:].split()
    if not parts:
        return ""
    return parts[0].decode("ascii", "replace")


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


def worker_alive(tui_pid, wpid):
    """工人还活着 = 仍是那个父进程的子进程，且不是僵尸（退出未收尸也不算活）。"""
    if not wpid:
        return False
    if wpid not in children_of(tui_pid):
        return False
    return proc_state(wpid) not in ("", "Z", "X")


# ============================================================
# 假网关 /state（判「第 2 个工人回合真的带了继续」）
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


def wait_text(fd, scr, needle, budget, dl):
    """等屏上出现 needle：budget 秒与全局 deadline 取小；到了就返回有没有。"""
    end = time.monotonic() + dl.slice(budget)
    while time.monotonic() < end:
        if needle in scr.text():
            return True
        if not pump(fd, scr, 0.1):
            break           # PTY EOF：TUI 已经退了，再等也没意义
    return needle in scr.text()


def wait_exit(pid, secs, fd, scr):
    """等 TUI 进程退出，返回退出码；超时返回 None（调用方负责 kill）。"""
    end = time.monotonic() + secs
    while time.monotonic() < end:
        w, status = os.waitpid(pid, os.WNOHANG)
        if w == pid:
            if os.WIFEXITED(status):
                return os.WEXITSTATUS(status)
            return -os.WTERMSIG(status)
        if not pump(fd, scr, 0.05):
            time.sleep(0.02)        # PTY EOF：别再自旋，等进程真的退出
    return None


def launch(port, workspace):
    """起一对 PTY + 真 TUI，返回 (tui_pid, master_fd)。"""
    env = dict(os.environ)
    env["UYA_AGENT_API_KEY"] = "dummy"
    # RSI 出厂默认已经开着：这一腿要的是老默认（monitor 起点、不跑改仓
    # 循环）。走 make 时环境里已 export UYA_AGENT_RSI=0，脚本单独跑也钉一次。
    env["UYA_AGENT_RSI"] = "0"
    env.pop("DEEPSEEK_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    argv = [BIN, "--no-dsh-config",
            "--base-url", "http://127.0.0.1:%d/v1" % port,
            "--api=chat", "--model", "subesc-mock",
            "--workspace", workspace,
            "--agent-home", os.path.join(workspace, ".home"),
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


def stage_worker(fd, scr, dl, v, port):
    """① 首帧 → 主屏派工人 → 等工人**真的**跑到那条慢 bash。返回工人 pid。"""
    pump(fd, scr, dl.slice(FRAME_SECS))
    v["frame_ok"] = "Ask anything" in scr.text()

    # 慢命令睡多久由假网关说了算（/state 里的 sleep_secs）：驱动按同一个数字
    # 去 /proc 的 cmdline 里认那条 sh -c，两处不会写歪。
    st = state_get(port)
    v["gateway_state_ok"] = bool(st)
    sleep_secs = int(st.get("sleep_secs", 20)) if st else 20
    needle = ("sleep %d" % sleep_secs).encode()

    send(fd, PARENT_TASK.encode("utf-8") + b"\r")
    worker = None
    end = time.monotonic() + dl.slice(WORKER_SECS)
    while time.monotonic() < end:
        worker = find_worker(v["tui_pid"], needle)
        if worker is not None and "sub-1 [subagent]" in scr.text():
            break
        if not pump(fd, scr, 0.2):
            break               # PTY EOF：TUI 已经退了，再等也没意义
    v["worker_pid"] = worker
    v["worker_spawned"] = worker is not None
    # 工人标签（主屏任务块里那一行）。它与 worker_spawned 是两条独立判据：
    # 一条看「真派了 / 真在跑」，一条看「标签条建出来了」。
    v["tab_seen"] = "sub-1 [subagent]" in scr.text()
    return worker


def stage_esc(fd, scr, dl, v, tui_pid, worker):
    """② Ctrl+B n 切工人标签 → 裸 Esc → 工人还活着 + 转录留了「已中断」。"""
    # 判据 = 屏上出现工人自己的提示词（MARK）：父代理那张工具卡片只显示
    # description、不带提示词，所以只有工人自己的屏会把 MARK 画出来。
    send(fd, b"\x02n")
    v["pane_seen"] = wait_text(fd, scr, MARK, PANE_SECS, dl)

    # 裸 Esc：只发一个字节，随后至少 ALIVE_AFTER_ESC 秒一个字节都不写
    # （>150ms 的静默窗口是「这是单独一个 Esc、不是某个序列的开头」的判据）。
    v["alive_before_esc"] = worker_alive(tui_pid, worker)
    send(fd, b"\x1b")
    t_esc = time.monotonic()
    while time.monotonic() - t_esc < ALIVE_AFTER_ESC:
        if not pump(fd, scr, 0.1):
            break
        if "已中断" in scr.text():
            v["interrupted_seen"] = True

    # Esc 之后 2~3s：工人必须仍是那个父进程的子进程、且不是僵尸。
    v["alive_after_esc"] = worker_alive(tui_pid, worker)
    v["done_before_resume"] = "CHILD-DONE-OK" in scr.text()
    if not v.get("interrupted_seen"):
        v["interrupted_seen"] = wait_text(fd, scr, "已中断",
                                          INTERRUPT_SECS, dl)


def stage_resume(fd, scr, dl, v, tui_pid, port):
    """③ 继续 → CHILD-DONE-OK → 完成通知 → ctrl+d。返回 TUI 是否已退出。"""
    send(fd, CONTINUE.encode("utf-8") + b"\r")
    # 前面两条绿 ⇒ 给足预算；已经知道红了（老树）就短等，别把 CI 拖到满。
    ok_before = bool(v.get("alive_after_esc") and v.get("interrupted_seen"))
    v["child_done"] = wait_text(fd, scr, "CHILD-DONE-OK",
                                DONE_SECS if ok_before else 8.0, dl)
    v["note_agents"] = wait_text(fd, scr, "[agents] sub-1",
                                 NOTE_SECS if v["child_done"] else 4.0, dl)
    v["note_idle"] = "idle" in scr.text()

    # 网关那一侧：第 2 个工人回合真的带了「继续」（防「屏上碰巧有个同名串」）。
    st = state_get(port)
    if st:
        v["gateway_state_ok"] = True
        v["child_reqs"] = st.get("child_reqs", 0)
        v["child_continue_reqs"] = st.get("child_continue_reqs", 0)
        v["child_bash_calls"] = st.get("child_bash_calls", 0)
        v["stray_reqs"] = st.get("stray_reqs", 0)

    # 收尾：ctrl+d 退出（用户主动退出 = 0，顺带证明父层真的回到了 main）。
    send(fd, b"\x04")
    v["exit_code"] = wait_exit(tui_pid, EXIT_SECS, fd, scr)
    return v["exit_code"] is not None


def drive(port, workspace, timeout):
    os.makedirs(workspace, exist_ok=True)
    tui_pid, fd = launch(port, workspace)
    dl = Deadline(timeout)
    scr = Screen()
    v = {"tui_pid": tui_pid}
    exited = False
    t0 = time.monotonic()
    try:
        worker = stage_worker(fd, scr, dl, v, port)
        stage_esc(fd, scr, dl, v, tui_pid, worker)
        exited = stage_resume(fd, scr, dl, v, tui_pid, port)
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
        try:
            os.close(fd)
        except OSError:
            pass
    v["elapsed_secs"] = round(time.monotonic() - t0, 1)
    v["final_frame"] = scr.text()
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--timeout", type=float, default=60.0,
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
    check(v.get("pane_seen"),
          "Ctrl+B n 之后没切到工人标签（屏上没有工人自己的提示词）")
    check(v.get("alive_before_esc"), "按 Esc 之前工人就已经不在了（判据不作数）")
    check(v.get("interrupted_seen"),
          "Esc 之后屏上没有「已中断」（工人没停下本回合）")
    check(v.get("alive_after_esc"),
          "Esc 之后工人进程没了（一次性的工人直接收摊，停不住也继续不了）")
    check(not v.get("done_before_resume"),
          "还没输入「继续」工人就给了 CHILD-DONE-OK（判据不作数）")
    check(v.get("child_done"), "输入「继续」之后没看到 CHILD-DONE-OK")
    check((v.get("child_continue_reqs") or 0) >= 1,
          "假网关没收到带「继续」的工人请求（第 2 个工人回合没跑起来）")
    check(v.get("note_agents") and v.get("note_idle"),
          "父层没收到 sub-1 的完成通知（屏上没有 `[agents] sub-1 … idle`）")
    check(v.get("exit_code") == 0,
          "TUI 没在 ctrl+d 之后以 0 退出（退出码 %r）" % (v.get("exit_code"),))

    print("---- 判据 ----")
    for k in ("frame_ok", "gateway_state_ok", "worker_pid", "worker_spawned",
              "tab_seen", "pane_seen", "alive_before_esc", "interrupted_seen",
              "alive_after_esc", "done_before_resume", "child_done",
              "note_agents", "note_idle", "child_reqs", "child_continue_reqs",
              "child_bash_calls", "stray_reqs", "exit_code", "elapsed_secs"):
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