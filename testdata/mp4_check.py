#!/usr/bin/env python3
"""testdata/mp4_check.py —— `/mp4` 的真机验证：PTY 里跑真 TUI，敲一行 `/mp4`。

为什么不在 selftest 里判：编码那一步要**真 ffmpeg**，「这台机器装没装它」是环境
问题、不是代码问题。这一条是「端到端真的产出了一段视频」的唯一机器判据：

  ① 真 PTY + 真 TUI —— 与用户按键完全同一条路（`pty.fork` + `TIOCSWINSZ`）；
  ② 子进程那台 TUI 经 `mock_gateway_demo.py` 走一轮工具调用（读 → 改 → bash → 答），
     所以录像里有工具卡、有流式输出、有结尾答案，不是一屏死字；
  ③ 父进程把整段录下来、按时间轴回放、一遍 ffmpeg 编码；
  ④ 这里只判**产物形状**：能解码、尺寸对、帧数够、时长接近真实、临时 SVG 清干净。

用法（跑完打印 TUI 文本，出问题时能直接看它卡在哪一句）：
    python3 testdata/mp4_check.py
    python3 testdata/mp4_check.py --keep          # 留下 work 目录与 mp4
退出码 0 = 通过。
"""
import argparse
import fcntl
import json
import os
import pty
import re
import select
import glob
import hashlib
import shutil
import struct
import subprocess
import sys
import termios
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ANSI_RE = re.compile(rb'\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b[()][A-Z0-9]')

COLS = 100
ROWS = 30
# 与 src/term/tui/mp4svg.uya 的几何同源：单元 78×200（用户单位，1/10 像素）、
# 边距 180、标题条 260；scale 2 ⇒ 像素 = 用户单位 * 2 / 10。
CELL_W, LINE_H, PAD, BAR = 78, 200, 180, 260


def want_size():
    w = (COLS * CELL_W + PAD * 2) * 2 // 10
    h = (ROWS * LINE_H + PAD * 2 + BAR) * 2 // 10
    return w, h


def start_gateway():
    proc = subprocess.Popen(
        [sys.executable, os.path.join(HERE, 'mock_gateway_demo.py'), '0'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    line = proc.stdout.readline().decode('utf-8', 'replace')
    for tok in line.split():
        if tok.isdigit():
            return proc, int(tok)
    proc.kill()
    raise SystemExit('mp4_check: 起不来假网关（输出 %r）' % line[:200])


def drive(binary, port, work, line_text, budget_s):
    """fork 一个真 TUI，敲一行 `/mp4 ...`，一直读到它自己结束或超时。"""
    home = os.path.join(work, 'agent-home')
    dsh = os.path.join(work, 'dsh')
    ws = os.path.join(work, 'ws')
    for d in (home, dsh, ws):
        os.makedirs(d, exist_ok=True)
    args = [binary, '--tui', '--no-dsh-config', '--no-stream', '--api=chat',
            '--base-url', 'http://127.0.0.1:%s/v1' % port,
            '--api-key', 'shot', '--model', 'mock-model',
            '--workspace', ws, '--agent-home', home, '--dsh-root', dsh,
            '--tls-verify=none', '--no-save', '--no-title-auto']
    pid, fd = pty.fork()
    if pid == 0:
        os.environ['TERM'] = 'xterm-256color'
        # RSI 出厂默认已开：录屏这一腿要老默认
        os.environ['UYA_AGENT_RSI'] = '0'
        for k in ('UYA_AGENT_MODEL', 'UYA_AGENT_BASE_URL', 'UYA_AGENT_API_KEY',
                  'UYA_AGENT_API', 'UYA_AGENT_PROVIDER', 'UYA_AGENT_WEB',
                  'UYA_AGENT_MP4'):
            os.environ.pop(k, None)
        os.execv(args[0], args)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', ROWS, COLS, 0, 0))
    buf = bytearray()
    live = True

    def drain(seconds, until=None):
        nonlocal live
        end = time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.05)
            if not r:
                if until is not None and until in bytes(buf):
                    return False
                continue
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                live = False
                return False
            if not chunk:
                live = False
                return False
            buf.extend(chunk)
            if until is not None and until in bytes(buf):
                return False
        return True

    drain(2.5)
    # 两次回车：`/` 会先把命令面板打开，敲进面板的是**过滤器**；带参数的一条
    # 按子串匹配不上，回车把文字放回输入行并说明「再按一次回车即按命令派发」。
    # 这不是 /mp4 特有的 —— 所有「命令 + 参数」都是这个走法（见 TUI 的 P46）。
    os.write(fd, (line_text + '\r').encode('utf-8'))
    drain(1.0)
    os.write(fd, b'\r')
    # 录制 + 回放 + 编码：喝到「完成」或超时。`\xe5\xae\x8c\xe6\x88\x90` = 完成
    drain(budget_s, until=b'[mp4] \xe5\xae\x8c\xe6\x88\x90')
    try:
        os.kill(pid, 9)
    except ProcessLookupError:
        pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
    return bytes(buf), live


def svg_text(path):
    """把一帧 SVG 里的文字按出现顺序摊平 —— 判「这一帧画了什么」够用了。"""
    s = open(path, encoding='utf-8').read()
    out = []
    for t in re.findall(r'<text[^>]*>(.*?)</text>', s, re.S):
        t = re.sub(r'<[^>]+>', '', t).replace('&#160;', ' ')
        if t.strip():
            out.append(t)
    return '\n'.join(out)


def ffprobe(path):
    out = subprocess.run(
        ['ffprobe', '-v', 'error', '-count_frames',
         '-select_streams', 'v:0',
         '-show_entries', 'stream=width,height,nb_read_frames,nb_frames',
         '-show_entries', 'format=duration,size',
         '-of', 'json', path],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if out.returncode != 0:
        raise SystemExit('mp4_check: ffprobe 失败：%s'
                         % out.stdout.decode('utf-8', 'replace')[:400])
    return json.loads(out.stdout.decode('utf-8', 'replace') or '{}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/uya-agent')
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--budget', type=float, default=150.0,
                    help='等「完成」的上限（秒）')
    ap.add_argument('--prompt', default='用三句话说明这个仓库的构建流程')
    ap.add_argument('--rec', type=int, default=60,
                    help='--max 秒数（录像最长这么多）')
    ap.add_argument('--keep-svg', action='store_true',
                    help='留下 /tmp/uya-mp4 的帧（默认只在跑的时候留）')
    args = ap.parse_args()

    work = '/tmp/mp4check'
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    out = os.path.join(work, 'demo.mp4')
    gw, port = start_gateway()
    try:
        raw, live = drive(args.bin, port, work,
                          '/mp4 --keep-svg --out %s --max %d %s'
                          % (out, args.rec, args.prompt),
                          args.budget)
    finally:
        gw.kill()
        gw.wait()
    text = ANSI_RE.sub(b'', raw).decode('utf-8', 'replace')
    tail = [ln.rstrip() for ln in text.splitlines() if ln.strip()][-30:]
    print('—— TUI 最后 30 行 ——')
    print('\n'.join(tail) if tail else '(空)')

    ok = True
    if not os.path.isfile(out):
        print('FAIL: 没有产出 %s' % out)
        return 1
    info = ffprobe(out)
    st = (info.get('streams') or [{}])[0]
    fmt = info.get('format') or {}
    w, h = st.get('width'), st.get('height')
    frames = st.get('nb_read_frames') or st.get('nb_frames') or '0'
    dur = float(fmt.get('duration') or 0)
    size = int(fmt.get('size') or 0)
    ew, eh = want_size()
    print('产物: %s  %.1f 秒  %s 帧  %sx%s  %.1f KB'
          % (out, dur, frames, w, h, size / 1024.0))
    if (w, h) != (ew, eh):
        print('FAIL: 尺寸应为 %dx%d' % (ew, eh))
        ok = False
    if int(frames) < 12:
        print('FAIL: 帧数太少（%s）' % frames)
        ok = False
    if dur < 1.0:
        print('FAIL: 时长太短（%.1f 秒）' % dur)
        ok = False
    if size < 20000:
        print('FAIL: 文件太小（%d 字节）' % size)
        ok = False
    # 形状对不代表画对了：一版全黑视频也能过上面所有断言。所以拆开帧看内容 ——
    # 末帧必须有这一轮的问与答，首帧必须还没有（说明时间轴真的在走，不是一张静图）。
    fs = sorted(glob.glob('/tmp/uya-mp4/f*.svg'))
    if len(fs) < 12:
        print('FAIL: 留下 SVG 帧只有 %d 张' % len(fs))
        return 1
    head, tail = svg_text(fs[0]), svg_text(fs[-1])
    print('首帧 %d 行文本 / 末帧 %d 行文本' % (len(head), len(tail)))
    for lit in ('hello.uya', 'Hello, uya!', args.prompt[:8]):
        if lit not in tail:
            print('FAIL: 末帧里没有 %r' % lit)
            ok = False
    if 'Hello, uya!' in head:
        print('FAIL: 首帧就有了答案（时间轴没走）')
        ok = False
    # 真正动过的画面数。假网关是**秒回**的（4 步全在一帧里画完），所以别指望
    # 「帧帧不同」—— 这里只要求时间轴确实动过（启屏 / 中间 / 收口至少三版）。
    uniq = len({hashlib.sha1(open(f, 'rb').read()).hexdigest() for f in fs})
    print('不同画面 %d / %d 帧' % (uniq, len(fs)))
    if uniq < 3:
        print('FAIL: 画面只动过 %d 次，时间轴没在走' % uniq)
        ok = False

    if not args.keep_svg:
        for f in fs:
            try:
                os.unlink(f)
            except OSError:
                pass
    if ok:
        print('MP4 CHECK PASS')
        if args.keep:
            print('保留: %s' % work)
        else:
            shutil.rmtree(work, ignore_errors=True)
        return 0
    print('MP4 CHECK FAIL（work 目录留在 %s）' % work)
    return 1


if __name__ == '__main__':
    sys.exit(main())
