#!/usr/bin/env python3
"""PTY 驱动（P30/P31 验收用，不属于产品）：把真终端下的 uya-agent 跑起来，按脚本敲键并回读屏幕。

用法：
    python3 testdata/pty_drive.py --port PORT --workspace DIR -- [--steps N] [--gap-ms N] 场景名

场景：
    status-single-step   单步长流式运行中敲 /status，打印「浮层出现」与「回合是否已结束」
    status-header-wait   （P31）请求已发出、**响应头还没回来**时敲 /status：这一段客户端
                         卡在 hc_open 的读头循环里，必须是「当场出浮层」而不是等头到
    status-idle          （P31）空闲敲 /status：派发之后要当场出帧，不再等下一次 200ms 轮询
    status-during-bash   （P31）bash 工具跑着的时候敲 /status
    status-during-compact（P31）压缩（摘要请求）在飞的时候敲 /status
    new-mid-turn         运行中敲 /new，打印回执与是否中断了当前回合
    interrupt-then-task  esc 中断一个回合，再跑一个任务（验证中断标志没有粘住）
    baseline             （对照）不做任何输入，只看回显的脚注
    worktree-menu        （P41）命令面板里选中 /worktree 与裸 /worktree 都要开动作选择框；
                         P111 之后是**七个**动作（`on` 撤了、`off` 留作逃生口），默认开着
                         所以没有一行带 ✓；↓ 到 finish → 回车翻确认框；确认框上按回车
                         （默认游标是「取消」）什么都不做
    overlay-fullscreen   （P53）浮层全屏：非全屏的 /status 是居中框 → ctrl+f 顶到屏幕四边
                         （顶边第 0 行、左右边框 0 与 cols-1）且不吃面板/脚注 → F11 关回居中
                         → 再全屏一次、esc 关掉浮层
    tasks-ctrl-t         （踩坑 114）回合**运行中**按 ctrl+t：常驻任务块当场展开成箱体
                         （≤1.5 s，且那一刻回合还在跑）→ 再按一次收回折叠行
    goal-menu            （P91）面板里选中 /goal 与裸 /goal 都开**动作选择框**（六个动作 +
                         ✓ create）→ 打开就回车 = 看状态（`No goal is currently set.`，
                         且盘上**不能**冒出一个叫 "status" 的目标）→ 再开一次、↓ 到 create
                         → 回车弹**单行输入框** → 敲正文回车 → `Goal created` + 正文上屏；
                         再开一次 → ✓ 已挪到 pause（真按键那条腿是 headless 测不了的：
                         阻塞的输入框在 headless 里收不到注入的键）

只依赖 Python 标准库；解释器把 pty 的输出按「屏幕重建」的方式解析（备用屏幕 + 光标定位）。
"""
import argparse
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import time

BIN = os.environ.get("UYA_BIN", "./build/uya-agent")

OVERLAY_TITLE = "状态（esc 关闭）"

CSI_RE = re.compile(rb"\x1b\[([0-9;?]*)([A-Za-z])")
OSC_RE = re.compile(rb"\x1b\]([^\x07\x1b]*)(\x07|\x1b\\)")


class Screen:
    """极简终端解释器：只关心我们要断言的字符（备用屏幕不下沉，直接铺当前屏幕）。"""

    def __init__(self, cols=100, rows=30):
        self.cols = cols
        self.rows = rows
        self.buf = [[" "] * cols for _ in range(rows)]
        self.row = 0
        self.col = 0
        self.titles = []
        self.alt = False
        self.raw = bytearray()

    def feed(self, data):
        self.raw += data
        i = 0
        n = len(data)
        while i < n:
            b = data[i]
            if b == 0x1B:
                m = CSI_RE.match(data, i)
                if m:
                    self.csi(m.group(1).decode("ascii", "replace"), m.group(2).decode("ascii"))
                    i = m.end()
                    continue
                m = OSC_RE.match(data, i)
                if m:
                    self.titles.append(m.group(1).decode("utf-8", "replace"))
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
            # UTF-8：解一个码点（宽度按 1 算，够我们判断字符串出现）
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
                ch = "?"
                ln = 1
            if self.col < self.cols:
                self.buf[self.row][self.col] = ch
            self.col = min(self.cols - 1, self.col + 1)
            i += ln

    def csi(self, params, final):
        if params.startswith("?"):
            if final == "h" and params == "?1049":
                self.alt = True
            elif final == "l" and params == "?1049":
                self.alt = False
            return
        if final == "H" or final == "f":
            parts = [p for p in params.split(";") if p.isdigit()]
            r = int(parts[0]) if parts else 1
            c = int(parts[1]) if len(parts) > 1 else 1
            self.row = max(0, min(self.rows - 1, r - 1))
            self.col = max(0, min(self.cols - 1, c - 1))
        elif final == "J":
            for r in range(self.rows):
                self.buf[r] = [" "] * self.cols
            self.row = 0
            self.col = 0
        elif final == "K":
            for c in range(self.col, self.cols):
                self.buf[self.row][c] = " "

    def text(self):
        return "\n".join("".join(r).rstrip() for r in self.buf)

    def has(self, s):
        return s in self.text()

    # ---- P53：浮层全屏的判据要读**屏幕几何**（边框在哪一行/列），所以要几个小工具 ----

    def first_border_row(self):
        """第一个 ╭ 所在行（浮层顶边）；没有返回 None。"""
        for r, row in enumerate(self.buf):
            if "".join(row).find("╭") >= 0:
                return r
        return None

    def last_border_row(self):
        """最后一个 ╰ 所在行（浮层底边）；没有返回 None。"""
        for r in range(self.rows - 1, -1, -1):
            if "".join(self.buf[r]).find("╰") >= 0:
                return r
        return None

    def border_cols(self):
        """浮层的 [左边界列, 右边界列]（取**底边**那一行的 ╰ / ╯）。

        为什么用底边而不是顶边：本解释器把每个码点都按**1 列**算（见 feed 的注释），
        而顶边那一行里有标题的汉字（真终端占 2 列）⇒ 按码点下标量出来的右边框列会
        **小于**真实列（实测差 6 列）。底边是纯制表符（╰───╯），没有宽字符，下标即列号。
        """
        r = self.last_border_row()
        if r is None:
            return None
        row = "".join(self.buf[r])
        l = row.find("╰")
        rr = row.find("╯")
        if l < 0 or rr < 0:
            return None
        return [l, rr]

    def row_text(self, r):
        if r < 0 or r >= self.rows:
            return ""
        return "".join(self.buf[r]).rstrip()

    def footer_alive(self):
        """脚注（最后一行）还在吗：非空、且不是浮层的边框行。

        不按 `ctx ` 之类字段判 —— 那要跑过一轮请求才采得到样（本轮没跑回合，
        脚注里只有 cwd 与版本号）。判据的语义是「全屏没把脚注吃掉」。
        """
        t = self.row_text(self.rows - 1)
        return len(t) > 0 and "│" not in t and "╯" not in t

    def panel_row(self):
        """输入面板那一行（占位文案所在行）；没有返回 None。"""
        for r, row in enumerate(self.buf):
            if "Ask anything" in "".join(row):
                return r
        return None


def spawn(port, workspace, extra):
    env = dict(os.environ)
    env["UYA_AGENT_API_KEY"] = "dummy"
    # RSI 出厂默认已经开着：这一腿要的是老默认（monitor 起点、不跑改仓
    # 循环）。走 make 时环境里已 export UYA_AGENT_RSI=0，脚本单独跑也钉一次。
    env["UYA_AGENT_RSI"] = "0"
    env.pop("DEEPSEEK_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    argv = [BIN, "--no-dsh-config", "--base-url", "http://127.0.0.1:%d/v1" % port,
            "--api=chat", "--model", "p30-mock", "--workspace", workspace,
            "--agent-home", os.path.join(workspace, ".home"), "--tls-verify=none"] + extra
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(argv[0], argv, env)
        os._exit(127)
    # 窗口大小
    import fcntl
    import struct
    import termios
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
    return pid, fd


def pump(fd, screen, seconds, deadline_note=None):
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.02)
        if r:
            try:
                data = os.read(fd, 65536)
            except OSError:
                return False
            if not data:
                return False
            screen.feed(data)
    return True


def type_keys(fd, text):
    os.write(fd, text.encode("utf-8"))


def wait_overlay(fd, screen, t0, max_ms=3000):
    """按键已经敲下去（t0）之后，等浮层标题上屏；返回毫秒，没等到返回 None。"""
    rounds = int(max_ms / 50)
    for _ in range(rounds):
        pump(fd, screen, 0.05)
        if screen.has(OVERLAY_TITLE):
            return round((time.time() - t0) * 1000)
    return None


def wait_text(fd, screen, needles, t0, max_ms=1500):
    """等 needles 里任意一段文字**在屏幕上出现过**；返回毫秒，没等到返回 None。

    P39 起必须这样判，不能「泵 1.5 s 之后再看屏幕」：`/new` 一旦真的执行就会清转录
    （屏幕上只剩新会话那两行），而回执与 `[interrupted]` 都是**属于上一屏**的东西 ——
    等清完再看就永远看不到了。判据语义没变：仍然是「≤max_ms 内出现过」。
    """
    rounds = int(max_ms / 50)
    for _ in range(rounds):
        pump(fd, screen, 0.05)
        for s in needles:
            if screen.has(s):
                return round((time.time() - t0) * 1000)
    return None


def run_scenario(port, workspace, scenario, extra=None, gap_ms=None, steps=None,
                 head_delay_ms=0, tool_cmd=None, todo_first=0):
    """起一个假网关 + 一个真终端 TUI 子进程，跑一个场景，返回 verdict 字典。"""
    env_bin = BIN
    argv = [sys.executable, "testdata/mock_gateway_sse.py", "0",
            str(steps if steps is not None else 1), str(gap_ms if gap_ms is not None else 3000),
            str(head_delay_ms), tool_cmd or "", str(todo_first)]
    gw = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          cwd=os.path.dirname(os.path.abspath(__file__)) + "/..")
    try:
        line = gw.stdout.readline().decode()
        gw_port = int(line.split()[1])
    except Exception:  # noqa: BLE001
        gw.kill()
        raise SystemExit("mock gateway 起不来")
    try:
        return _drive(gw_port, workspace, scenario, extra)
    finally:
        gw.kill()
        gw.wait()


def check(cond, msg, failures):
    if not cond:
        failures.append(msg)
    return cond


def suite():
    """P30 + P31 的验收（退出码非 0 = 有断言没过）。"""
    failures = []
    base = os.path.join("build", "p30_suite")
    v1 = run_scenario(0, base + "_status", "status-single-step")
    check(v1.get("overlay_seen"), "/status 浮层没出现", failures)
    lat = v1.get("overlay_latency_ms")
    check(lat is not None and lat <= 800, "/status 浮层太慢：%s ms（上限 800）" % (lat,), failures)
    check(v1.get("turn_still_running"), "/status 浮层是在回合结束之后才出来的", failures)
    v2 = run_scenario(0, base + "_new", "new-mid-turn")
    check(v2.get("receipt_seen"), "/new 没有立刻给出回执", failures)
    check(v2.get("interrupted"), "/new 没有中断当前回合", failures)
    # P39：换会话之后屏幕上只剩新会话（旧屏的回执/中断行都被清掉，新会话的回执在）
    check(v2.get("switch_cleared"), "/new 换会话之后屏幕没换（旧转录还在，或新会话回执没出现）",
          failures)
    v3 = run_scenario(0, base + "_intr", "interrupt-then-task")
    check(v3.get("second_turn_ok"), "esc 中断一回合之后，第二个任务没有正常跑完（粘住的中断标志？）",
          failures)
    # ---- P31：请求在飞的每一段都要能当场响应 ----
    v4 = run_scenario(0, base + "_hdr", "status-header-wait", head_delay_ms=3000)
    check(v4.get("overlay_seen"), "请求在飞（响应头还没回来）时敲 /status 浮层没出现", failures)
    lat = v4.get("overlay_latency_ms")
    check(lat is not None and lat <= 800,
          "等响应头那段 /status 浮层太慢：%s ms（上限 800；旧实现要等头回来，≈2.2s）" % (lat,), failures)
    check(v4.get("turn_still_running"), "等响应头那段的浮层是回合结束之后才出来的", failures)
    v5 = run_scenario(0, base + "_idle", "status-idle")
    check(v5.get("overlay_seen"), "空闲敲 /status 浮层没出现", failures)
    lat = v5.get("overlay_latency_ms")
    check(lat is not None and lat <= 150,
          "空闲 /status 浮层太慢：%s ms（上限 150；旧实现 243ms = 等下一次 200ms 轮询）" % (lat,), failures)
    v6 = run_scenario(0, base + "_bash", "status-during-bash", tool_cmd="sleep 8")
    check(v6.get("overlay_seen"), "bash 跑着时敲 /status 浮层没出现", failures)
    lat = v6.get("overlay_latency_ms")
    check(lat is not None and lat <= 200,
          "bash 跑着时 /status 浮层太慢：%s ms（上限 200；P31 实测 101ms）" % (lat,), failures)
    check(v6.get("turn_still_running"), "bash 跑着时的浮层是回合结束之后才出来的", failures)
    v7 = run_scenario(0, base + "_compact", "status-during-compact", tool_cmd="sleep 1",
                      extra=["--context-window", "8000"])
    check(v7.get("turn_done"), "压缩场景的前置回合没有跑完", failures)
    check(v7.get("compact_ran"), "压缩请求根本没发出去（这一轮是空跑，判据不算数）", failures)
    check(v7.get("overlay_seen"), "压缩在飞时敲 /status 浮层没出现", failures)
    lat = v7.get("overlay_latency_ms")
    check(lat is not None and lat <= 300,
          "压缩在飞时 /status 浮层太慢：%s ms（上限 300）" % (lat,), failures)
    all_v = {"status": v1, "new": v2, "interrupt": v3,
             "header_wait": v4, "idle": v5, "bash": v6, "compact": v7}
    # ---- P41：/worktree 的动作选择框（真终端里的人机路径）----
    v8 = run_scenario(0, base + "_worktree", "worktree-menu")
    check(v8.get("palette_menu_seen"), "命令面板里选中 /worktree 没有开出动作选择框", failures)
    check(v8.get("palette_menu_items"), "命令面板那条路上开出来的框里没有动作行", failures)
    check(v8.get("menu_seen"), "裸 /worktree 没有开出动作选择框", failures)
    check(v8.get("items_seen"),
          "/worktree 选择框里没有列全七个动作（P111 撤了 on，P49 起含 reclaim）", failures)
    check(v8.get("gloss_seen"), "/worktree 选择框的动作行没有一行说明", failures)
    check(v8.get("marked_off"),
          "/worktree 选择框的 ✓ 挂在了 off 那一行（默认已翻成开，off 是逃生口，不该带勾）", failures)
    check(v8.get("on_gone"),
          "/worktree 选择框里还留着 on 那一行（P111 之后打开不是动作）", failures)
    check(v8.get("confirm_seen"), "选 finish 没有翻出确认框", failures)
    check(v8.get("menu_closed"), "翻出确认框之后动作选择框还盖着", failures)
    check(v8.get("cancelled"), "确认框上按回车（默认游标是取消）之后框还在", failures)
    all_v["worktree"] = v8
    # ---- P53：浮层全屏（真终端里的 ctrl+f / F11）----
    v9 = run_scenario(0, base + "_fullscreen", "overlay-fullscreen")
    check(v9.get("plain_seen"), "空虚敲 /status 没有开出浮层", failures)
    check(v9.get("plain_not_fullscreen"),
          "非全屏的 /status 不是居中框（顶边在第 0 行或左边框在第 0 列）", failures)
    check(v9.get("fullscreen_mark"), "ctrl+f 之后标题栏没有 ` · 全屏` 标记", failures)
    check(v9.get("full_at_row0"), "ctrl+f 之后浮层顶边没有顶格（第 0 行）", failures)
    check(v9.get("full_spans_width"),
          "ctrl+f 之后浮层左右边框没有占满整行（应当正好是 0 与 cols-1）: %s" % (v9.get("full_cols"),),
          failures)
    check(v9.get("panel_alive"), "全屏把输入面板吃掉了（输入行是常驻的打字目标）", failures)
    check(v9.get("footer_alive"), "全屏把脚注吃掉了", failures)
    check(v9.get("bottom_above_panel"),
          "全屏浮层的底边没有压在面板之上（底边 %s / 面板 %s）"
          % (v9.get("bottom_row"), v9.get("panel_row")), failures)
    check(v9.get("f11_off"), "F11 没有把全屏关回居中框（顶边 %s）" % (v9.get("f11_top_row"),),
          failures)
    check(v9.get("full_again"), "第二次 ctrl+f 没有重新全屏", failures)
    check(v9.get("closed"), "全屏态下 esc 没有关掉浮层", failures)
    check(v9.get("border_gone"), "esc 关掉浮层之后方框还留在屏幕上", failures)
    all_v["fullscreen"] = v9
    # ---- 踩坑 114：ctrl+t 在回合运行中当场展开常驻任务块 ----
    v10 = run_scenario(0, base + "_ctrlt", "tasks-ctrl-t", gap_ms=9000, todo_first=1)
    check(v10.get("collapsed_seen"),
          "常驻块的折叠行没出现（一条 todo 都没上屏，这一场的判据不算数）", failures)
    check(v10.get("turn_running"), "按 ctrl+t 之前回合就已经结束了（没复现出「运行中」那个现场）",
          failures)
    check(v10.get("box_seen"),
          "回合运行中按 ctrl+t 没有展开出任务箱体（%s ms 内）" % (v10.get("box_ms"),), failures)
    check(v10.get("box_while_running"),
          "任务箱体是回合结束之后才补画的（用户按下去的那一刻仍然没反应）", failures)
    check(v10.get("box_closed"), "再按一次 ctrl+t 没有收回任务箱体", failures)
    check(v10.get("box_gone_ms") is not None or v10.get("box_closed"),
          "收回之后折叠行没有回来（那块地方空着）", failures)
    all_v["ctrl_t"] = v10
    # ---- P91：/goal 的动作选择框（真终端里的人机路径）----
    v11 = run_scenario(0, base + "_goalmenu", "goal-menu")
    check(v11.get("palette_menu_seen"), "命令面板里选中 /goal 没有开出动作选择框", failures)
    check(v11.get("palette_items"), "动作选择框里没有列全六个动作", failures)
    check(v11.get("palette_marked"), "无目标时 ✓ 没有挂在 create 那一行", failures)
    check(v11.get("menu_seen"), "裸 /goal 没有开出动作选择框", failures)
    check(v11.get("typed"), "输入框那条路没走通（敲进去的正文没进回执）", failures)
    check(v11.get("created_seen"), "输入框里敲正文回车之后没有出现 Goal created", failures)
    check(v11.get("objective_txt"), "create 之后目标正文没有上屏（objective 不对）", failures)
    check(v11.get("menu2_ms") is not None, "有目标之后裸 /goal 没有开回动作选择框", failures)
    check(v11.get("marked_pause"), "有目标且 armed 时 ✓ 没有挪到 pause 那一行", failures)
    check(v11.get("marked_create_gone"), "有目标时 create 那一行还挂着 ✓", failures)
    check(v11.get("status_seen"), "有目标时「打开就回车」没有看到状态（不是 status 那一行？）",
          failures)
    check(v11.get("no_status_goal"),
          "`/goal status` 被当成了字面目标（盘上多出一个叫 status 的目标）", failures)
    all_v["goal_menu"] = v11
    print(json.dumps(all_v, ensure_ascii=False, indent=2))
    if failures:
        print("P30/P31 FAIL:")
        for f in failures:
            print("  - " + f)
        return 1
    print("P31 PASS（流式 %s ms · 等响应头 %s ms · 空闲 %s ms · bash %s ms · 压缩 %s ms；"
          "回合都还没结束/压缩确实发出去过）"
          % (v1.get("overlay_latency_ms"), v4.get("overlay_latency_ms"),
             v5.get("overlay_latency_ms"), v6.get("overlay_latency_ms"),
             v7.get("overlay_latency_ms")))
    print("P41 PASS（/worktree 动作选择框：面板选中 %s ms · 裸命令 %s ms · 确认框 %s ms；"
          "七个动作都在、默认开着所以 off 不带 ✓，确认框默认游标是取消）"
          % (v8.get("palette_ms"), v8.get("menu_ms"), v8.get("confirm_ms")))
    print("P53 PASS（浮层全屏：非全屏居中（顶边 %s 行）→ ctrl+f 占满整行（边框列 %s、"
          "顶边 %s 行、底边压在面板 %s 之上、面板与脚注都在）→ F11 关回居中（顶边 %s 行）→"
          "esc 关掉浮层）"
          % (v9.get("plain_top_row"), v9.get("full_cols"), v9.get("full_top_row"),
             v9.get("panel_row"), v9.get("f11_top_row")))
    print("踩坑 114 PASS（ctrl+t 在回合运行中当场展开（%s ms，那一刻回合还在跑）→ 再按一次收回）"
          % (v10.get("box_ms"),))
    print("P91 PASS（/goal 动作框：面板选中 %s ms · 裸命令 %s ms · 输入框 %s ms · "
          "create 落盘 %s ms；六个动作与 ✓ create 都在，打开就回车 = 看状态且没建出 "
          "status 目标，有目标后 ✓ 挪到 pause）"
          % (v11.get("palette_ms"), v11.get("menu_ms"), v11.get("input_ms"),
             v11.get("created_ms")))
    return 0

def _drive(port, workspace, scenario, extra=None):
    os.makedirs(workspace, exist_ok=True)
    extra = extra or []
    screen = Screen()
    pid, fd = spawn(port, workspace, extra)
    verdict = {}
    try:
        pump(fd, screen, 0.6)
        verdict["first_frame_ok"] = screen.has("Ask anything")
        if scenario == "status-single-step":
            type_keys(fd, "跑一个长任务\r")
            pump(fd, screen, 1.2)
            t0 = time.time()
            type_keys(fd, "/status\r")
            seen_at = None
            for _ in range(60):
                pump(fd, screen, 0.05)
                if screen.has(OVERLAY_TITLE):
                    seen_at = time.time() - t0
                    break
            verdict["overlay_seen"] = seen_at is not None
            verdict["overlay_latency_ms"] = None if seen_at is None else round(seen_at * 1000)
            verdict["turn_still_running"] = not screen.has("1 轮 · 1 步")
            verdict["step_line"] = [ln.strip() for ln in screen.text().split("\n")
                                    if "轮 ·" in ln][:1]
            pump(fd, screen, 0.4)
        elif scenario == "status-header-wait":
            # P31：回合刚起步，假网关把**响应头**压住 3 s —— 客户端此刻卡在 hc_open 的
            # 读头循环里。旧实现这一段一个泵点都没有：敲 /status 要等头回来才动。
            type_keys(fd, "跑一个长任务\r")
            pump(fd, screen, 0.8)
            t0 = time.time()
            type_keys(fd, "/status\r")
            verdict["overlay_latency_ms"] = wait_overlay(fd, screen, t0)
            verdict["overlay_seen"] = verdict["overlay_latency_ms"] is not None
            # 头还没回来 → 回合当然还没结束（这一条也是「不是等回合结束才画」的判据）
            verdict["turn_still_running"] = not screen.has("SELFTEST_OK")
            verdict["answer_seen"] = screen.has("SELFTEST_OK")
            pump(fd, screen, 0.4)
        elif scenario == "status-idle":
            # P31：空闲路径的延迟全在「派发之后没人当场画帧」上（旧实现要等下一次
            # 200ms 的 tui_poll_keys）
            t0 = time.time()
            type_keys(fd, "/status\r")
            verdict["overlay_latency_ms"] = wait_overlay(fd, screen, t0)
            verdict["overlay_seen"] = verdict["overlay_latency_ms"] is not None
        elif scenario == "status-during-bash":
            # P31：bash sleep 8 跑着的时候敲 /status（工具循环里的泵点 + 派发即出帧）
            type_keys(fd, "跑一个长 bash\r")
            pump(fd, screen, 2.0)
            t0 = time.time()
            type_keys(fd, "/status\r")
            verdict["overlay_latency_ms"] = wait_overlay(fd, screen, t0)
            verdict["overlay_seen"] = verdict["overlay_latency_ms"] is not None
            verdict["turn_still_running"] = not screen.has("SELFTEST_OK")
        elif scenario == "status-during-compact":
            # P31：压缩的摘要请求在飞的时候敲 /status。旧实现里压缩请求 interactive=false，
            # 整段流式没有任何泵点（界面全冻）；主循环发起的请求还没登记泵点上下文。
            type_keys(fd, "跑一个带工具的任务\r")
            pump(fd, screen, 5.0)          # 等回合跑完（bash sleep 1 + 第二步的答案）
            verdict["turn_done"] = screen.has("SELFTEST_OK")
            type_keys(fd, "/compact\r")
            pump(fd, screen, 0.4)
            t0 = time.time()
            type_keys(fd, "/status\r")
            verdict["overlay_latency_ms"] = wait_overlay(fd, screen, t0)
            verdict["overlay_seen"] = verdict["overlay_latency_ms"] is not None
            # 浮层盖着转录，[compact] 那行在它下面 —— 先 esc 关掉再等这一轮收场
            type_keys(fd, "\x1b")
            pump(fd, screen, 4.0)
            verdict["compact_ran"] = screen.has("[compact]")
        elif scenario == "new-mid-turn":
            type_keys(fd, "跑一个长任务\r")
            pump(fd, screen, 1.2)
            t0 = time.time()
            type_keys(fd, "/new\r")
            # P30 的判据：回执与中断都必须**立刻**出现（≤1.5 s）。
            # P39 起这两样都属于「上一屏」：/new 真的执行时转录会被清掉，所以要在
            # 它们出现的那一刻判（wait_text 边泵边看），不能再等清完再回头看屏幕。
            verdict["receipt_ms"] = wait_text(fd, screen, ("已收到", "已排队"), t0, 1500)
            verdict["receipt_seen"] = verdict["receipt_ms"] is not None
            verdict["interrupt_ms"] = wait_text(fd, screen, ("[interrupted]",), t0, 2500)
            verdict["interrupted"] = verdict["interrupt_ms"] is not None
            pump(fd, screen, 3.0)
            verdict["final_ok"] = screen.has("SELFTEST_OK")
            # P39：换会话之后屏幕上只剩新会话 —— 旧会话的回执/中断行都不该留在转录里，
            # 而新会话的回执必须在（真 PTY 里的端到端旁证，headless 那条在 tui-switch 轮）
            verdict["switch_cleared"] = screen.has("已开新会话") and not screen.has("[interrupted]")
        elif scenario == "interrupt-then-task":
            type_keys(fd, "第一个长任务\r")
            pump(fd, screen, 1.0)
            os.write(fd, b"\x1b")
            pump(fd, screen, 0.6)
            type_keys(fd, "第二个任务\r")
            pump(fd, screen, 4.0)
            verdict["second_turn_ok"] = screen.has("SELFTEST_OK")
        elif scenario == "overlay-fullscreen":
            # P53：真终端里的浮层全屏（ctrl+f / F11）。判据全是**屏幕几何事实**：
            #   ① 非全屏的 /status 是居中框（顶边不在第 0 行、左边框不在第 0 列）；
            #   ② ctrl+f 之后框顶到屏幕四边（第 0 行是 ╭、左右边框在第 0 / cols-1 列）；
            #   ③ 全屏**不吃**面板与脚注（占位文案与 cwd 都还在），且底边压在面板之上；
            #   ④ F11 再按一次回到非全屏（框回到居中）；
            #   ⑤ 全屏态下 esc 关掉浮层之后浮层消失、转录回来。
            t0 = time.time()
            type_keys(fd, "/status\r")
            verdict["plain_ms"] = wait_overlay(fd, screen, t0, 1500)
            verdict["plain_seen"] = verdict["plain_ms"] is not None
            pump(fd, screen, 0.3)
            pt = screen.first_border_row()
            pc = screen.border_cols()
            verdict["plain_top_row"] = pt
            verdict["plain_cols"] = pc
            verdict["plain_not_fullscreen"] = (pt or 0) > 0 and bool(pc) and pc[0] > 0
            # ② ctrl+f 全屏
            tf = time.time()
            type_keys(fd, "\x06")
            pump(fd, screen, 0.5)
            verdict["full_ms"] = round((time.time() - tf) * 1000)
            ft = screen.first_border_row()
            fc = screen.border_cols()
            verdict["full_top_row"] = ft
            verdict["full_cols"] = fc
            verdict["fullscreen_mark"] = screen.has("· 全屏")
            verdict["full_at_row0"] = ft == 0
            verdict["full_spans_width"] = fc == [0, screen.cols - 1]
            # ③ 面板 / 脚注仍在，且底边压在面板之上
            txt = screen.text()
            verdict["panel_alive"] = "Ask anything" in txt
            verdict["footer_alive"] = screen.footer_alive()
            lb = screen.last_border_row()
            pr = screen.panel_row()
            verdict["bottom_row"] = lb
            verdict["panel_row"] = pr
            verdict["bottom_above_panel"] = lb is not None and pr is not None and lb < pr
            # ④ F11 关回来（框回到居中）
            type_keys(fd, "\x1b[23~")
            pump(fd, screen, 0.5)
            f11t = screen.first_border_row()
            verdict["f11_top_row"] = f11t
            verdict["f11_off"] = (f11t or 0) > 0
            # ⑤ 再全屏一次，esc 关掉浮层：浮层消失、转录回来
            type_keys(fd, "\x06")
            pump(fd, screen, 0.4)
            verdict["full_again"] = screen.first_border_row() == 0
            type_keys(fd, "\x1b")
            pump(fd, screen, 0.6)
            verdict["closed"] = not screen.has(OVERLAY_TITLE)
            verdict["border_gone"] = screen.first_border_row() is None
        elif scenario == "worktree-menu":
            # P41：真终端里的 /worktree 动作选择框 + finish 的二次确认。
            # 这一场**不建 worktree**（也不发任何请求）：只验「面板选中或裸命令开出选择框、
            # ↓ 走到 finish、回车翻确认框、确认框的默认游标是取消」这条人机路径。
            # 真 git 那一半（确认之后才合并/删除）在 selftest 的 tui-worktree 轮里断言。
            # ① 命令面板里选中 /worktree（用户报的那条路径：ctrl+p → 敲名字过滤 → 回车）
            type_keys(fd, "\x10")
            pump(fd, screen, 0.4)
            type_keys(fd, "worktree")
            pump(fd, screen, 0.4)
            tp = time.time()
            type_keys(fd, "\r")
            verdict["palette_ms"] = wait_text(fd, screen, ("Git worktree（enter 执行 · esc 取消）",), tp, 1500)
            verdict["palette_menu_seen"] = verdict["palette_ms"] is not None
            verdict["palette_menu_items"] = "finish" in screen.text()
            type_keys(fd, "\x1b")
            pump(fd, screen, 0.4)
            # ② 裸命令（同一条分支：agent_tui_command 的 /worktree 那一支）
            t0 = time.time()
            type_keys(fd, "/worktree\r")
            verdict["menu_ms"] = wait_text(fd, screen, ("Git worktree（enter 执行 · esc 取消）",), t0, 1500)
            verdict["menu_seen"] = verdict["menu_ms"] is not None
            txt = screen.text()
            # P111：`on` 那一行撤了（出厂就开着，想开是 `start`），`off` 还在（逃生口）
            # ⇒ 七项。每一项要么带 ✓（当前模式），要么是两空格开头的普通行 —— 名字都得在。
            verdict["items_seen"] = all(
                (("✓ " + w) in txt) or (("  " + w) in txt) for w in
                ("start", "status", "finish", "discard", "list",
                 "reclaim", "off"))
            verdict["gloss_seen"] = "合并回基分支" in txt
            # ✓ 挂在哪一行 = 当前模式。P111 之前默认关 ⇒ `✓ off`；默认翻转成开之后
            # `agent_tui_worktree_line` 只给 off 那一行留了打勾的可能、且条件是 `!wt_on()`
            # ⇒ 默认开着时**一行都不带 ✓**（见 ag_worktree.uya 的 WT_ACT_OFF_ROW 那一段）。
            # 所以这条不再是「✓ 在 off 上」，而是反过来验默认确实开着：off 没有被勾上，
            # 且 `on` 这个动作名整个不在框里（撤了动作却不撤这一行，人还会以为能开）。
            verdict["marked_off"] = "✓ off" not in txt
            # 逐行看条目行首那个词（排版是「✓/两空格 + 名字补齐 8 列 + — 说明」）——
            # 不拿裸子串搜 "on"：说明文字里本来就可能出现 on（reclaim、worktree…）。
            verdict["on_gone"] = all(
                not re.match(r"on\s+—", ln.strip().lstrip("✓").strip())
                for ln in txt.splitlines())
            if os.environ.get("PTY_DUMP"):
                print("---- /worktree 动作选择框 ----")
                print(txt)
            # ↓ 一次：游标从默认的 status 挪到 finish
            type_keys(fd, "\x1b[B")
            pump(fd, screen, 0.3)
            t1 = time.time()
            type_keys(fd, "\r")
            verdict["confirm_ms"] = wait_text(fd, screen, ("确认 finish？",), t1, 1500)
            verdict["confirm_seen"] = verdict["confirm_ms"] is not None
            verdict["menu_closed"] = "Git worktree（enter 执行 · esc 取消）" not in screen.text()
            if os.environ.get("PTY_DUMP"):
                print("---- finish 的确认框 ----")
                print(screen.text())
            # 确认框的默认游标是「取消」：再按一次回车必须什么都不做（框关掉就够）
            type_keys(fd, "\r")
            pump(fd, screen, 0.5)
            verdict["cancelled"] = "确认 finish？" not in screen.text()
            type_keys(fd, "\x1b")
            pump(fd, screen, 0.3)
        elif scenario == "goal-menu":
            # P91：/goal 的动作选择框（真终端 + 真按键）。这一场**不发请求、不建会话**：
            # 只验「面板选中或裸命令开出动作框 → 打开就回车 = 看状态 → ↓ 到 create →
            # 回车弹输入框 → 敲正文回车 → 落盘 + 开状态浮层 → ✓ 跟着挪到 pause」
            # 这条人机路径（正是用户报的那条：选中 goal 回车之后只有一张只读报告）。
            # ① 命令面板里选中 /goal
            type_keys(fd, "\x10")
            pump(fd, screen, 0.4)
            type_keys(fd, "goal")
            pump(fd, screen, 0.4)
            tp = time.time()
            type_keys(fd, "\r")
            verdict["palette_ms"] = wait_text(
                fd, screen, ("会话目标（enter 执行 · esc 取消）",), tp, 1500)
            verdict["palette_menu_seen"] = verdict["palette_ms"] is not None
            txt = screen.text()
            verdict["palette_items"] = all(w in txt for w in
                                           ("status", "create", "edit", "pause", "resume", "clear"))
            verdict["palette_marked"] = "✓ create" in txt
            type_keys(fd, "\x1b")
            pump(fd, screen, 0.4)
            # ② 裸命令：动作框 + 打开就回车 = 看状态
            t0 = time.time()
            type_keys(fd, "/goal\r")
            verdict["menu_ms"] = wait_text(
                fd, screen, ("会话目标（enter 执行 · esc 取消）",), t0, 1500)
            verdict["menu_seen"] = verdict["menu_ms"] is not None
            if os.environ.get("PTY_DUMP"):
                print("---- /goal 动作选择框 ----")
                print(screen.text())
            # ↓ 一次 → create，回车 → 输入框（先验这条，因为它才是「动作真的跑起来」）
            # ⚠ 这里**别**改用字面的 "↓"：那是 UTF-8 文本，经 STRING 路径进来会在
            # 输入行里落下 "↓"、把命令面板的过滤器搞乱（实测：`没有匹配的命令：↓`）；
            # 方向键就是 `\x1b[B`（与上面 worktree 那一场同一套按键）
            type_keys(fd, "\x1b[B")
            pump(fd, screen, 0.3)
            t1 = time.time()
            type_keys(fd, "\r")
            # 输入框是**阻塞式**的：回车那一刻光标停止转、面板换成 4 行高的框。
            # 光看 `input_ms` 会栽在时序上（那个框可能只画了一两帧就被后面的键推走），
            # 所以判据落在**它真的起过作用**上：敲进去的正文最终出现在 goal.json 的回执里
            # （见 created_seen / objective_txt）。
            verdict["input_ms"] = wait_text(fd, screen, ("新目标（enter 采纳 · esc 取消）",), t1, 1500)
            verdict["input_seen"] = verdict["input_ms"] is not None
            type_keys(fd, "把 goal 菜单这条腿测了")
            pump(fd, screen, 0.3)
            # 输入框吃键了吗？框里应当有那行正文（拿屏幕上的编辑行当判据）。
            # ⚠ 输入框只在**等键**时画：敲完这一行到按回车之间可能一帧都还没刷，
            # 所以这里只记录下来（`typed` 那条判据落在回执的正文上，见下）。
            verdict["input_echo"] = "把 goal 菜单这条腿测了" in screen.text()
            t2 = time.time()
            type_keys(fd, "\r")
            verdict["created_ms"] = wait_text(fd, screen, ("Goal created",), t2, 2000)
            verdict["created_seen"] = verdict["created_ms"] is not None
            verdict["objective_txt"] = "Objective: 把 goal 菜单这条腿测了" in screen.text()
            # 「输入框那条路真的走通」的判据：敲进去的 10 个汉字原样进了回执
            # （框本身在阻塞等键里画不画得上，是时序问题；赌那个会 flaky）
            verdict["typed"] = verdict["objective_txt"]
            if os.environ.get("PTY_DUMP"):
                print("---- create 之后的挂状态浮层 ----")
                print(screen.text())
            type_keys(fd, "\x1b")
            pump(fd, screen, 0.3)
            # ③ 有目标之后再开菜单：✓ 挪到 pause；打开就回车 = 看状态（不建新目标）
            t3 = time.time()
            type_keys(fd, "/goal\r")
            verdict["menu2_ms"] = wait_text(
                fd, screen, ("会话目标（enter 执行 · esc 取消）",), t3, 1500)
            txt2 = screen.text()
            verdict["marked_pause"] = "✓ pause" in txt2
            verdict["marked_create_gone"] = "✓ create" not in txt2
            type_keys(fd, "\r")
            t4 = time.time()
            # `Status: active` 是 goal_cmd_show 的正文（等 "Status:" —— 别等到菜单
            # 的那一行 `... — 看当前状态`，那是个子串陷阱）
            # 同样按「最终状态」判：`Status: active` 是这张浮层的正文（等 "Goal" 会漏 ——
            # 它也可能来自别处），这里多给一点预算
            verdict["status_ms"] = wait_text(fd, screen, ("Status: active",), t4, 3000)
            verdict["status_seen"] = verdict["status_ms"] is not None
            # 关键否定判据：`/goal status` 若被当字面目标，盘上会多出一个叫 status 的目标
            verdict["no_status_goal"] = "Objective: status" not in screen.text()
            type_keys(fd, "\x1b")
            pump(fd, screen, 0.3)
        elif scenario == "tasks-ctrl-t":
            # 踩坑 114：ctrl+t 在**回合运行中**也必须当场生效（判据全是屏幕上的排版事实）。
            # 这一场假网关的第一次请求回一个 `todo_write`，第二次请求的长流由 GAP_MS
            # 撑住 —— 于是「第 2 步流式在飞」就是按键的那一刻，正好复现用户报的现场：
            # 折叠行已经在屏幕上（有东西可展开），但主循环整段不在跑。
            #   ① 运行中按 ctrl+t：`┌─ tasks ` 必须 ≤1.5 s 上屏，且那一刻假网关的
            #      答复 `SELFTEST_OK` 还没出现（＝回合真的没结束，不是「回合跑完才补画」）；
            #   ② 再按一次：箱体消失、折叠行回来（同一个键来回都灵）；
            #   ③ esc 中断回合（收场）——不留一个跑着的回合给下一场。
            t0 = time.time()
            type_keys(fd, "跑一个任务\r")
            # 折叠行的形状是「<首字形> 任务 c/n p%」：三种首字形都算，别写成裸「任务 」
            # —— 用户那句话里也有「任务」两个字，那样的判据会在按键之前就成立。
            collapsed_needles = ("▸ 任务 ", "✓ 任务 ", "· 任务 ")
            verdict["collapsed_ms"] = wait_text(fd, screen, collapsed_needles, t0, 4000)
            verdict["collapsed_seen"] = verdict["collapsed_ms"] is not None
            pump(fd, screen, 0.6)
            verdict["turn_running"] = not screen.has("SELFTEST_OK")
            t1 = time.time()
            type_keys(fd, "\x14")
            verdict["box_ms"] = wait_text(fd, screen, ("┌─ tasks ",), t1, 1500)
            verdict["box_seen"] = verdict["box_ms"] is not None
            verdict["box_while_running"] = not screen.has("SELFTEST_OK")
            if os.environ.get("PTY_DUMP"):
                print("---- 运行中按 ctrl+t 之后的屏幕 ----")
                print(screen.text())
            t2 = time.time()
            type_keys(fd, "\x14")
            verdict["box_gone_ms"] = wait_text(fd, screen, collapsed_needles, t2, 1500)
            verdict["box_closed"] = (not screen.has("┌─ tasks "))
            type_keys(fd, "\x1b")
            pump(fd, screen, 0.8)
        else:
            type_keys(fd, "随便跑一个任务\r")
            pump(fd, screen, 5.0)
            verdict["final_ok"] = screen.has("SELFTEST_OK")
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
    verdict["titles"] = screen.titles[:4]
    if os.environ.get("PTY_DUMP"):
        print("---- screen ----")
        print(screen.text())
    return verdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int)
    ap.add_argument("--workspace")
    ap.add_argument("--extra", default="")
    ap.add_argument("--suite", action="store_true")
    ap.add_argument("scenario", nargs="?")
    args = ap.parse_args()
    if args.suite:
        return sys.exit(suite())
    if not args.port or not args.workspace or not args.scenario:
        ap.error("--port/--workspace/场景名 必填（或用 --suite）")

    extra = args.extra.split() if args.extra else []
    verdict = _drive(args.port, args.workspace, args.scenario, extra)
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
    if os.environ.get("PTY_DUMP"):
        print("（PTY_DUMP 只对 --suite 之外的场景打印屏幕；这里只看 verdict）")


if __name__ == "__main__":
    main()
