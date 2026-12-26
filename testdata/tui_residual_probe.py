#!/usr/bin/env python3
"""testdata/tui_residual_probe.py —— TUI「屏幕残字」取证探针（不属于产品）。

为什么要这个探针：`DESIGN.md` 踩坑 168/169/173/174（P135/P136/P158/P159）已经
把「偶发乱码」这一族拆过三轮，结论是**帧差分记的是「我发过什么」，不是屏幕
现在是什么**（`tui_row_bytes_eq`）。所以「屏幕上还有没有残字」这条判据只能靠
「同一条脚本化会话 + 一个够严的终端解释器 + 强制整屏重画前后逐格比对」。

判据（差分重放，见 docs/tui-caret-footer-residual-design.md §4）：

  1. 真 PTY 起 `build/uya-agent`，按脚本喂键把屏幕带到目标状态；
  2. 抓网格 `G_before`；
  3. **强制一次整屏重画**（TIOCSWINSZ 加宽一列再改回 + SIGWINCH；再补一次
     `ctrl+l` 的 `tui_invalidate()`）；
  4. 抓 `G_heal`，逐格比 `(字符, SGR 全量状态)`；
  5. 不一致的格子 = 残字 / 越界写 / 滚错的证据。

为什么解释器不能复用 `testdata/shot.py` 的 `Screen`：那个只认「定位 + 清行 +
SGR」，越过右边界的字符直接丢，不模拟折行/滚屏/延迟折行（`xenl`）——`DESIGN.md`
§11.3 明写「两套模拟器都不模拟折行/滚屏，所以这类毛病在自测里恒绿」。本文件
另写一套，忠实模拟（见 `Term` 的类注释）。

会动的格子怎么办（三类，全部**学出来**再排除，且每次都打印数量与位置）：

  a. **活格子** —— 同一屏连做三次全量重画，相邻两次之间变了的格子并起来。
     转轮（`⠋⠙⠹`）、已等时长、真采样都落在这一类。
  b. **真采样** —— 脚注最后一行里两边都是数字（`cpu 2%` → `cpu 3%`、`内存 4M`）
     或两边都是 braille 转轮的格子。这一类是 a 的漏网：采样值恰好隔一拍才变
     一次，光靠 a 抓不全。
  c. **跑马灯窗口** —— 行里出现 `…`（U+2026）就说明有一个窗口被裁过，窗口
     可能交给跑马灯（脚注 cwd 段 `TUI_MQ_FOOT`、信息行模型名 `TUI_MQ_INFO`），
     每 400ms 左移一格（`TUI_MQ_STEP_MS` / `TUI_MQ_HOLD`），相位不可复现，
     逐格比没有意义。排掉的是 `…` **右边**：左边是纯静态前缀（模式 chip、
     访问模式），照常判。触发条件见 `mask_spans`：这一行动过、或者它就是
     脚注行 / 信息行（这两个槽位会「停在端点」，光看动没动会漏）。

剩下的格子才是判据的战场：**重画会改、不重画就留着** —— 这正是残字的定义。

用法（零外部依赖，只用 python3 标准库；网关自己起、端口由内核分配）：

    python3 testdata/tui_residual_probe.py \
        --bin build/uya-agent --out /tmp/probe1

产物：`<out>/report.txt`（与 stdout 同一份）+ `<out>/<场景>-repN-*.txt`（逐场景的
网格与原字节，供人工复核）。

退出码：0 = 全部场景无证据（干净）；1 = 抓到 ≥1 处不一致（或场景本身不稳）。

**不改产品代码**：这个文件只量，不修。产品侧的可疑点由报告里「证据清单」给出。
"""
import argparse
import errno
import fcntl
import hashlib
import os
import pty
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import termios
import threading
import time
import unicodedata

# ============================================================
# 终端解释器：格子 / 字符宽度 / SGR 状态
# ============================================================

# SGR 全量状态：(fg, bg, bold, dim, italic, underline, blink, reverse,
# invisible, strike)。fg/bg 是 None（默认）/ int（256 色号）/ (r,g,b) 三元组。
DEFAULT_STYLE = (None, None, False, False, False, False, False, False, False,
                 False)

# 宽字符：与任务口径一致，`unicodedata.east_asian_width` 落 W/F 的占两列。
# 注意 'A'（ambiguous，含 braille 转轮 ⠋ 这种）按 1 列算 —— 与
# `tty_char_cols` 的宽度表同口径（U+2800 段不在它的 2 列区间里）。
WIDE_WIDTHS = ('W', 'F')

# 零宽：组合符 / 零宽空格这一族。`tty_char_cols` 把它们算 0 列。
ZERO_WIDTH = frozenset([0x0300, 0x036F, 0x200B, 0x200F, 0xFEFF])

CSI_FINALS = set(range(0x40, 0x7F))


def char_width(ch):
    """一个字符占几列（0 = 组合符，1 = 窄，2 = 宽）。"""
    cp = ord(ch)
    if cp == 0:
        return 0
    if cp < 0x20 or 0x7F <= cp < 0xA0:
        return 0
    if cp in ZERO_WIDTH:
        return 0
    if 0x0300 <= cp <= 0x036F:
        return 0
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in WIDE_WIDTHS else 1


def style_brief(st):
    """把 SGR 状态压成一行人读的短串（报告里用）。"""
    if st is None:
        return '-'
    fg, bg, bold, dim, ital, und, blink, rev, inv, strike = st
    parts = []
    if fg is not None:
        parts.append('fg=%s' % (fg,))
    if bg is not None:
        parts.append('bg=%s' % (bg,))
    if bold:
        parts.append('bold')
    if dim:
        parts.append('dim')
    if ital:
        parts.append('ital')
    if und:
        parts.append('und')
    if blink:
        parts.append('blink')
    if rev:
        parts.append('rev')
    if inv:
        parts.append('inv')
    if strike:
        parts.append('strike')
    return ','.join(parts) if parts else 'default'


def sgr_apply(st, params):
    """按一条 SGR 序列的参数更新状态，返回新状态（全量，不丢任何一位）。"""
    fg, bg, bold, dim, ital, und, blink, rev, inv, strike = st
    nums = [int(p) if p else 0 for p in params.split(b';')] if params else [0]
    i = 0
    while i < len(nums):
        n = nums[i]
        if n == 0:
            fg = bg = None
            bold = dim = ital = und = blink = rev = inv = strike = False
        elif n == 1:
            bold = True
        elif n == 2:
            dim = True
        elif n == 3:
            ital = True
        elif n == 4:
            und = True
        elif n == 5:
            blink = True
        elif n == 7:
            rev = True
        elif n == 8:
            inv = True
        elif n == 9:
            strike = True
        elif n == 22:
            bold = dim = False
        elif n == 23:
            ital = False
        elif n == 24:
            und = False
        elif n == 25:
            blink = False
        elif n == 27:
            rev = False
        elif n == 28:
            inv = False
        elif n == 29:
            strike = False
        elif 30 <= n <= 37:
            fg = n - 30
        elif n == 39:
            fg = None
        elif 40 <= n <= 47:
            bg = n - 40
        elif n == 49:
            bg = None
        elif 90 <= n <= 97:
            fg = n - 90 + 8
        elif 100 <= n <= 107:
            bg = n - 100 + 8
        elif n in (38, 48):
            which = 'fg' if n == 38 else 'bg'
            val = None
            if i + 1 < len(nums) and nums[i + 1] == 5 and i + 2 < len(nums):
                val = nums[i + 2]
                i += 2
            elif (i + 1 < len(nums) and nums[i + 1] == 2 and i + 4 < len(nums)):
                val = (nums[i + 2], nums[i + 3], nums[i + 4])
                i += 4
            if which == 'fg':
                fg = val
            else:
                bg = val
        i += 1
    return (fg, bg, bold, dim, ital, und, blink, rev, inv, strike)


class Term:
    """一台够严的终端：真折行 / 真滚屏 / 真宽字符 / 全量 SGR。

    与 `shot.py` 的 `Screen` 的差别（每一条都是「残字」族必须看见的行为）：

    * **延迟折行（xenl）**：宽字符/普通字符写进最后一列时先挂 `wrap_pending`，
      下一个字符才 CR+LF（这是 xterm 系的行为）；`xenl = False` 时当场折行 ——
      Linux 虚拟控制台（fbcon）没有 xenl，`DESIGN.md` 踩坑 168 的根因就是它。
    * **`ESC[?7l` / `ESC[?7h`（DECAWM）**：关掉之后写最后一列**不折行**，只覆盖
      最后一列（不滚屏）。TUI 进屏就关它，所以「写右下角滚一行」的旧病不该复发；
      一旦复发，本类会把它记成一次 `bottom_right_wrap` 危险事件。
    * **滚屏**：LF/IND 在滚屏区底行时把区域整体上滚一行；不加区域时滚整屏。
    * **DECSTBM（CSI r）+ SU（CSI S）/ SD（CSI T）**：滚屏区与区域上/下滚。
    * **`ESC[<r>H` 越界夹取**：行号超出行数时夹到最后一行（终端就是这么干的，
      `DESIGN.md` 踩坑 168「屏幕外行号被夹走 ⇒ 两段文字叠在同一格」）。
    * **宽字符占两列**与「半个宽字符」：写宽字符的任一半时把另一半抹成空格
      （xterm 的行为），所以「半个宽字符」这种残字在网格里可见。
    * **SGR 全量状态**（含 256 色 `38;5;n` / `48;5;n` 与反显 7）。
    """

    def __init__(self, cols, rows, xenl=True):
        self.cols, self.rows = cols, rows
        self.xenl = xenl
        self.autowrap = True
        self.cells = [self._blank_row() for _ in range(rows)]
        self.styles = [[DEFAULT_STYLE] * cols for _ in range(rows)]
        self.x = self.y = 0
        self.wrap_pending = False
        self.region = (0, rows - 1)
        self.style = DEFAULT_STYLE
        self.saved = (0, 0, DEFAULT_STYLE)
        self.pending = b''
        self.cursor_on = True
        # 每行最近一次「整行重画」以来的原始字节：[(kind, col, bytes, style)]
        self.seg = [[] for _ in range(rows)]
        # 危险事件计数器（比网格比对更早报警的那几条）
        self.hazard = {
            'bottom_right_wrap': 0,     # autowrap 开着写最后一行最后一格（会滚）
            'wrap_scroll': 0,           # 折行导致滚屏（同上族的另一种形态）
            'cup_clamped': 0,           # ESC[r;cH 行号越界被夹到最后一行
            'wide_clipped': 0,          # 宽字符在最后一列放不下（半个汉字）
            'last_cell': 0,             # 写到了屏幕右下角那一格（压力档是否真压上）
        }

    # ---------- 底层 ----------
    def _blank_row(self):
        return [(' ', DEFAULT_STYLE) for _ in range(self.cols)]

    def reset(self):
        self.cells = [self._blank_row() for _ in range(self.rows)]
        self.styles = [[DEFAULT_STYLE] * self.cols for _ in range(self.rows)]
        self.seg = [[] for _ in range(self.rows)]
        self.x = self.y = 0
        self.wrap_pending = False
        self.region = (0, self.rows - 1)

    def clear_row(self, r):
        if 0 <= r < self.rows:
            self.cells[r] = self._blank_row()
            self.styles[r] = [DEFAULT_STYLE] * self.cols

    def blank_cells(self, r, a, b):
        if not (0 <= r < self.rows):
            return
        for c in range(max(0, a), min(self.cols, b)):
            self.cells[r][c] = (' ', DEFAULT_STYLE)
            self.styles[r][c] = DEFAULT_STYLE

    def _split_wide(self, r, c):
        """写一格前把它与「宽字符的另一半」解耦（终端会把另一半抹成空格）。"""
        if not (0 <= r < self.rows) or not (0 <= c < self.cols):
            return
        txt = self.cells[r][c][0]
        if txt == '' and c > 0:
            self.cells[r][c - 1] = (' ', DEFAULT_STYLE)
            self.styles[r][c - 1] = DEFAULT_STYLE
        elif len(txt) == 1 and char_width(txt) == 2:
            if c + 1 < self.cols and self.cells[r][c + 1][0] == '':
                self.cells[r][c + 1] = (' ', DEFAULT_STYLE)
                self.styles[r][c + 1] = DEFAULT_STYLE

    def _store(self, r, c, txt, style):
        if 0 <= r < self.rows and 0 <= c < self.cols:
            self._split_wide(r, c)
            self.cells[r][c] = (txt, style)
            self.styles[r][c] = style

    # ---------- 滚动 ----------
    def index(self):
        """LF/IND：下移一行，在滚屏区底行时上滚一行。返回是否滚了。"""
        top, bot = self.region
        self.wrap_pending = False
        if self.y == bot:
            self.scroll_up(1)
            return True
        if self.y < self.rows - 1:
            self.y += 1
        return False

    def reverse_index(self):
        top, bot = self.region
        self.wrap_pending = False
        if self.y == top:
            self.scroll_down(1)
        elif self.y > 0:
            self.y -= 1

    def scroll_up(self, n):
        top, bot = self.region
        for _ in range(n):
            for r in range(top, bot):
                self.cells[r] = self.cells[r + 1]
                self.styles[r] = self.styles[r + 1]
                self.seg[r] = self.seg[r + 1]
            self.cells[bot] = self._blank_row()
            self.styles[bot] = [DEFAULT_STYLE] * self.cols
            self.seg[bot] = []

    def scroll_down(self, n):
        top, bot = self.region
        for _ in range(n):
            for r in range(bot, top, -1):
                self.cells[r] = self.cells[r - 1]
                self.styles[r] = self.styles[r - 1]
                self.seg[r] = self.seg[r - 1]
            self.cells[top] = self._blank_row()
            self.styles[top] = [DEFAULT_STYLE] * self.cols
            self.seg[top] = []

    # ---------- 写字符 ----------
    def put(self, ch, raw, sgr_raw):
        """写一个字符。`raw` 是它的原始字节，`sgr_raw` 是它前面那条 SGR。"""
        w = char_width(ch)
        if w == 0:
            self._combine(ch)
            return
        if self.wrap_pending:
            self.wrap_pending = False
            if self.autowrap:
                self.x = 0
                if self.index():
                    self.hazard['wrap_scroll'] += 1
        if w == 2 and self.x >= self.cols - 1:
            if not self.autowrap:
                self.hazard['wide_clipped'] += 1
                return
            self.x = 0
            if self.index():
                self.hazard['wrap_scroll'] += 1
        r, c = self.y, self.x
        if r == self.rows - 1 and c == self.cols - 1:
            self.hazard['last_cell'] += 1
        self._store(r, c, ch, self.style)
        if w == 2 and c + 1 < self.cols:
            self.cells[r][c + 1] = ('', self.style)
            self.styles[r][c + 1] = self.style
        self._record(r, c, raw, sgr_raw, ch)
        self.x += w
        if self.x >= self.cols:
            if not self.autowrap:
                self.x = self.cols - 1
            elif self.xenl:
                self.x = self.cols - 1
                self.wrap_pending = True
                if r == self.rows - 1 and c == self.cols - 1:
                    self.hazard['bottom_right_wrap'] += 1
            else:
                if r == self.rows - 1 and c == self.cols - 1:
                    self.hazard['bottom_right_wrap'] += 1
                self.x = 0
                if self.index():
                    self.hazard['wrap_scroll'] += 1

    def _combine(self, ch):
        """组合符/零宽字符：贴到前一格（终端不会为它另开一列）。"""
        r = self.y
        c = self.x - 1
        if c < 0 and r > 0:
            r, c = r - 1, self.cols - 1
        if 0 <= r < self.rows and 0 <= c < self.cols:
            txt, st = self.cells[r][c]
            self.cells[r][c] = (txt + ch, st)

    def _record(self, r, c, raw, sgr_raw, txt):
        """记原始字节（每行最近一次整行重画以来的那些），供第 5 条取证打印。"""
        segs = self.seg[r]
        if segs and segs[-1][0] == 'text' and segs[-1][5] == c:
            kind, col, data, st, old, end = segs[-1]
            # 段中间换 SGR 也要留住：否则打印出来的「原始字节」会骗人
            segs[-1] = (kind, col, data + (sgr_raw or b'') + raw, st,
                        old + txt, end + char_width(txt))
        else:
            segs.append(('text', c, (sgr_raw or b'') + raw, self.style, txt,
                         c + char_width(txt)))
        if len(segs) > 240:
            del segs[0:len(segs) - 120]

    # ---------- 擦除 ----------
    def erase_line(self, mode):
        r = self.y
        if mode == 0:
            self.blank_cells(r, self.x, self.cols)
        elif mode == 1:
            self.blank_cells(r, 0, self.x + 1)
        else:
            self.clear_row(r)
        self._record_el(r, mode)

    def erase_display(self, mode):
        if mode == 0:
            self.blank_cells(self.y, self.x, self.cols)
            for r in range(self.y + 1, self.rows):
                self.clear_row(r)
        elif mode == 1:
            self.blank_cells(self.y, 0, self.x + 1)
            for r in range(0, self.y):
                self.clear_row(r)
        else:
            for r in range(self.rows):
                self.clear_row(r)
        self.wrap_pending = False

    def _record_el(self, r, mode):
        """清行是「整行重画」的起点：把该行的原始字节清单重置。"""
        if mode == 2:
            kept = []
            if self.seg[r] and self.seg[r][-1][0] == 'CUP':
                kept = [self.seg[r][-1]]
            self.seg[r] = kept
        self.seg[r].append(('EL%d' % mode, 0, b'\x1b[%dK' % mode, None, '',
                            self.x))

    def erase_chars(self, n):
        self.blank_cells(self.y, self.x, self.x + n)

    # ---------- 光标 ----------
    def goto(self, row, col, raw):
        r = max(0, min(row, self.rows - 1))
        c = max(0, min(col, self.cols - 1))
        if row > self.rows - 1 or col > self.cols - 1:
            self.hazard['cup_clamped'] += 1
        self.y, self.x = r, c
        self.wrap_pending = False
        self.seg[r].append(('CUP', c, raw, None, '', c))
        if len(self.seg[r]) > 240:
            del self.seg[r][0:len(self.seg[r]) - 120]

    def move(self, dx=0, dy=0):
        top, bot = self.region
        self.y = max(top, min(self.y + dy, bot))
        self.x = max(0, min(self.x + dx, self.cols - 1))
        self.wrap_pending = False

    def set_column(self, c):
        self.x = max(0, min(c, self.cols - 1))
        self.wrap_pending = False

    def set_region(self, top, bot):
        top = max(0, top)
        bot = min(bot, self.rows - 1)
        if bot <= top:
            self.region = (0, self.rows - 1)
        else:
            self.region = (top, bot)
        self.x, self.y = 0, self.region[0]

    # ---------- 尺寸 ----------
    def resize(self, cols, rows):
        """无重排（不做 reflow）：加宽补空格、变窄截断。探针只做加宽一轮。"""
        if cols == self.cols and rows == self.rows:
            return
        for r in range(self.rows):
            row = self.cells[r]
            if cols < self.cols:
                self.cells[r] = row[:cols]
                self.styles[r] = self.styles[r][:cols]
            elif cols > self.cols:
                pad = [(' ', DEFAULT_STYLE)] * (cols - self.cols)
                self.cells[r] = row + pad
                self.styles[r] = (self.styles[r]
                                  + [DEFAULT_STYLE] * (cols - self.cols))
        if rows < self.rows:
            self.cells = self.cells[:rows]
            self.styles = self.styles[:rows]
            self.seg = self.seg[:rows]
        elif rows > self.rows:
            for _ in range(rows - self.rows):
                self.cells.append(self._blank_row())
                self.styles.append([DEFAULT_STYLE] * cols)
                self.seg.append([])
        self.cols, self.rows = cols, rows
        self.x = max(0, min(self.x, cols - 1))
        self.y = max(0, min(self.y, rows - 1))
        self.region = (0, rows - 1)
        self.wrap_pending = False

    # ---------- 快照 ----------
    def snapshot(self):
        return tuple(tuple(row) for row in self.cells)

    def row_text(self, r):
        if not (0 <= r < self.rows):
            return ''
        return ''.join(t for t, _ in self.cells[r]).rstrip()

    def row_plain(self, r):
        """不裁尾空格的行文本（列对齐看这个）。"""
        if not (0 <= r < self.rows):
            return ''
        return ''.join(t for t, _ in self.cells[r])

    def find_row(self, needle):
        for r in range(self.rows):
            if needle in self.row_plain(r):
                return r
        return -1


def _text_of(raw):
    """原始字节 → 文本（只用于字节清单里给人看）。"""
    try:
        return raw.decode('utf-8', 'replace')
    except Exception:
        return '?'

def text_of(raw):
    """原始字节 → 文本（只用于字节清单里给人看）。"""
    try:
        return raw.decode('utf-8', 'replace')
    except Exception:
        return '?'


class Emu(Term):
    """`Term` + 字节流解析（够用的白名单：只解 uya-agent 真会发的那些序列）。"""

    def __init__(self, cols, rows, xenl=True):
        Term.__init__(self, cols, rows, xenl)
        self.sgr_raw = b''
        self.unknown = []

    # ---------- 入口 ----------
    def feed(self, buf):
        """灌一段 pty 字节流。切开的序列/半个 UTF-8 存进 `pending` 等下一段。"""
        data = self.pending + buf
        self.pending = b''
        i, n = 0, len(data)
        while i < n:
            b = data[i]
            if b == 0x1b:
                nxt = self._esc(data, i)
                if nxt is None:
                    self.pending = data[i:]
                    return
                i = nxt
                continue
            if b < 0x20 or b == 0x7f:
                self._control(b)
                i += 1
                continue
            nb, ch = _utf8_at(data, i)
            if nb == 0:
                self.pending = data[i:]
                return
            # SGR 只属于**紧跟其后**的那个字符：记进原始字节之后就清掉，
            # 免得后面每一格都挂同一条（那样打印出来的字节就不忠实了）。
            self.put(ch, data[i:i + nb], self.sgr_raw)
            self.sgr_raw = b''
            i += nb

    def _control(self, b):
        if b == 0x0d:
            self.x = 0
            self.wrap_pending = False
        elif b == 0x0a:
            self.index()
        elif b == 0x08:
            self.x = max(0, self.x - 1)
            self.wrap_pending = False
        elif b == 0x09:
            self.x = min(self.cols - 1, ((self.x // 8) + 1) * 8)
            self.wrap_pending = False
        # 其余 C0（BEL / NUL / …）忽略

    # ---------- ESC 分派 ----------
    def _esc(self, data, i):
        n = len(data)
        if i + 1 >= n:
            return None
        c = data[i + 1]
        if c == 0x5b:                      # '[' CSI
            return self._csi_at(data, i)
        if c == 0x5d:                      # ']' OSC
            return _skip_osc(data, i)
        if c in (0x28, 0x29, 0x2a, 0x2b, 0x2d, 0x2e, 0x2f):
            return i + 3 if i + 2 < n else None
        if c == 0x37:                      # ESC 7 存光标
            self.saved = (self.x, self.y, self.style)
        elif c == 0x38:                    # ESC 8 取光标
            x, y, st = self.saved
            self.x = max(0, min(x, self.cols - 1))
            self.y = max(0, min(y, self.rows - 1))
            self.style = st
        elif c == 0x4d:                    # ESC M RI
            self.reverse_index()
        elif c == 0x44:                    # ESC D IND
            self.index()
        elif c == 0x45:                    # ESC E NEL
            self.x = 0
            self.index()
        elif c == 0x63:                    # ESC c RIS
            self.reset()
        return i + 2

    def _csi_at(self, data, i):
        n = len(data)
        j = i + 2
        priv = b''
        if j < n and data[j:j + 1] in b'?<>!=':
            priv = data[j:j + 1]
            j += 1
        pstart = j
        while j < n and 0x30 <= data[j] <= 0x3f:
            j += 1
        pend = j
        while j < n and 0x20 <= data[j] <= 0x2f:
            j += 1
        if j >= n:
            return None
        final = data[j]
        if final not in CSI_FINALS:
            return j + 1
        params = data[pstart:pend]
        raw = data[i:j + 1]
        self._csi(priv, params, final, raw)
        return j + 1

    def _csi(self, priv, params, final, raw):
        if priv:
            self._dec_mode(priv, params, final)
            return
        nums = _nums(params)
        n0 = nums[0] if nums else 0
        one = n0 if n0 > 0 else 1
        if final in (0x48, 0x66):          # H / f CUP
            self.goto(n0 - 1 if n0 else 0,
                      (nums[1] - 1) if len(nums) > 1 and nums[1] else 0, raw)
        elif final == 0x41:                # A CUU
            self.move(dy=-one)
        elif final == 0x42:                # B CUD
            self.move(dy=one)
        elif final == 0x43:                # C CUF
            self.move(dx=one)
        elif final == 0x44:                # D CUB
            self.move(dx=-one)
        elif final == 0x45:                # E CNL
            self.move(dy=one)
            self.x = 0
        elif final == 0x46:                # F CPL
            self.move(dy=-one)
            self.x = 0
        elif final in (0x47, 0x60):        # G / ` CHA
            self.set_column(one - 1)
        elif final == 0x64:                # d VPA
            self.goto(one - 1, self.x, raw)
        elif final == 0x4a:                # J ED
            self.erase_display(n0)
        elif final == 0x4b:                # K EL
            self.erase_line(n0)
        elif final == 0x58:                # X ECH
            self.erase_chars(one)
        elif final == 0x50:                # P DCH
            self.delete_chars(one)
        elif final == 0x40:                # @ ICH
            self.insert_chars(one)
        elif final == 0x4c:                # L IL
            self.insert_lines(one)
        elif final == 0x4d:                # M DL
            self.delete_lines(one)
        elif final == 0x53:                # S SU
            self.scroll_up(one)
        elif final == 0x54:                # T SD
            self.scroll_down(one)
        elif final == 0x72:                # r DECSTBM
            if not nums:
                self.set_region(0, self.rows - 1)
            else:
                top = (nums[0] - 1) if nums[0] else 0
                bot = (nums[1] - 1) if len(nums) > 1 and nums[1] else \
                    self.rows - 1
                self.set_region(top, bot)
        elif final == 0x6d:                # m SGR
            self.style = sgr_apply(self.style, params)
            self.sgr_raw = raw
        elif final in (0x68, 0x6c):        # h / l（无 '?' 的 ANSI 模式）
            pass
        else:
            if len(self.unknown) < 40:
                self.unknown.append(raw)

    def _dec_mode(self, priv, params, final):
        off = final == 0x6c            # 0x6c = 'l'（复位）
        if priv != b'?':
            return
        for m in _nums(params):
            if m == 7:                # DECAWM（进屏 `?7l`、退屏 `?7h`）
                self.autowrap = not off
                if off:
                    self.wrap_pending = False
            elif m == 25:             # 光标可见（网格比对不看它，记着备用）
                self.cursor_on = not off
            # 1049 / 1000 / 1006 / 2004 这些对本探针的网格没有影响：忽略

    # ---------- 行内编辑（TUI 不发，但「够严」的解释器得认） ----------
    def delete_chars(self, n):
        r = self.y
        row = self.cells[r]
        st = self.styles[r]
        del row[self.x:self.x + n]
        del st[self.x:self.x + n]
        row.extend((' ', DEFAULT_STYLE) for _ in range(self.cols - len(row)))
        st.extend([DEFAULT_STYLE] * (self.cols - len(st)))
        self.seg[r] = []

    def insert_chars(self, n):
        r = self.y
        row = self.cells[r]
        st = self.styles[r]
        for _ in range(n):
            row.insert(self.x, (' ', DEFAULT_STYLE))
            st.insert(self.x, DEFAULT_STYLE)
        del row[self.cols:]
        del st[self.cols:]
        self.seg[r] = []

    def insert_lines(self, n):
        top, bot = self.region
        y = max(self.y, top)
        for _ in range(n):
            for r in range(bot, y, -1):
                self.cells[r] = self.cells[r - 1]
                self.styles[r] = self.styles[r - 1]
                self.seg[r] = self.seg[r - 1]
            self.cells[y] = self._blank_row()
            self.styles[y] = [DEFAULT_STYLE] * self.cols
            self.seg[y] = []
        self.x = 0

    def delete_lines(self, n):
        top, bot = self.region
        y = max(self.y, top)
        for _ in range(n):
            for r in range(y, bot):
                self.cells[r] = self.cells[r + 1]
                self.styles[r] = self.styles[r + 1]
                self.seg[r] = self.seg[r + 1]
            self.cells[bot] = self._blank_row()
            self.styles[bot] = [DEFAULT_STYLE] * self.cols
            self.seg[bot] = []
        self.x = 0


def _nums(params):
    """CSI 参数 → int 列表（空参数算 0，与 DEC 口径一致）。"""
    if not params:
        return []
    out = []
    for part in params.split(b';'):
        part = part.strip()
        out.append(int(part) if part.isdigit() else 0)
    return out


def _skip_osc(data, i):
    """跳过 OSC（标题等）：到 BEL 或 ST 为止；没等到就返回 None（等下一段）。"""
    n = len(data)
    k = i + 2
    while k < n:
        if data[k] == 0x07:
            return k + 1
        if data[k] == 0x1b and k + 1 < n and data[k + 1] == 0x5c:
            return k + 2
        k += 1
    return None


def _utf8_at(data, i):
    """解一个 UTF-8 字符。返回 (字节数, 字符)；字节数 0 = 还没收全。"""
    b = data[i]
    if b < 0x80:
        return 1, chr(b)
    if b >= 0xf0:
        ln = 4
    elif b >= 0xe0:
        ln = 3
    elif b >= 0xc0:
        ln = 2
    else:
        return 1, '\ufffd'
    if i + ln > len(data):
        return 0, ''
    try:
        return ln, data[i:i + ln].decode('utf-8')
    except UnicodeDecodeError:
        return 1, '\ufffd'


# ============================================================
# 网关：脚本化假网关（testdata/mock_gateway_demo.py）+ 「暂扣响应」中继
# ============================================================

HERE = os.path.dirname(os.path.abspath(__file__))

PROMPT = '把 hello.uya 的问候语改成 Hello, uya!'
OLD_BODY = 'export fn main() i32 {\n    @println("Hello, DSH!");\n' \
           '    return 0;\n}\n'
DONE_MARK = '已把 hello.uya'
USER_MARKS = (b'"role": "user"', b'"role":"user"')


def start_gateway():
    """起 `mock_gateway_demo.py 0`（端口 0 = 内核分配，并发跑不会撞端口）。"""
    proc = subprocess.Popen(
        [sys.executable, os.path.join(HERE, 'mock_gateway_demo.py'), '0'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    line = proc.stdout.readline().decode('utf-8', 'replace')
    for tok in line.split():
        if tok.isdigit():
            return proc, int(tok)
    proc.kill()
    proc.wait()
    raise RuntimeError('起不来假网关（输出 %r）' % line[:200])


class StallRelay(object):
    """转发 app → 网关；把**命中 user 消息那条请求**的响应正文放成慢动作。

    为什么需要它：`mock_gateway_demo` 在本机是毫秒级响应，「思考中 · esc 中断」
    这一帧一闪就过去了 —— 而用户报的残字就长在这个状态里（截图现场）。中继只
    做**时序整形**，不改任何字节，也不制造传输错误：直接掐断连接会让客户端重试，
    屏幕上多出「· 重试中（transport，第 N 次）」那样一行自己会变的字，判据就
    被污染了。这里响应头照常立刻给，正文按 `byte_ms` 一格一格喂 —— 每个字节
    都把客户端的读超时归零，于是「等模型回话」这个稳态（`TUI_RUN_THINK`）停住。
    """

    def __init__(self, upstream_port, byte_ms=300):
        self.upstream = upstream_port
        self.byte_ms = byte_ms
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(8)
        self.srv.settimeout(0.2)
        self.port = self.srv.getsockname()[1]
        self.stop = threading.Event()
        self.stalled = threading.Event()
        self.dropped = 0

    def start(self):
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def close(self):
        self.stop.set()
        try:
            self.srv.close()
        except OSError:
            pass

    def _accept_loop(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,),
                             daemon=True).start()

    def _serve(self, conn):
        conn.settimeout(0.2)
        try:
            up = socket.create_connection(('127.0.0.1', self.upstream), 3)
        except OSError:
            conn.close()
            return
        up.settimeout(0.2)
        state = {'slow': False, 'head': b'', 'resp': b'', 'head_sent': False}
        threading.Thread(target=self._c2s, args=(conn, up, state),
                         daemon=True).start()
        self._s2c(up, conn, state)
        for sk in (conn, up):
            try:
                sk.close()
            except OSError:
                pass

    def _c2s(self, conn, up, state):
        while not self.stop.is_set():
            try:
                data = conn.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            if not state['slow']:
                state['head'] = (state['head'] + data)[-262144:]
                for mk in USER_MARKS:
                    if mk in state['head']:
                        state['slow'] = True
                        break
            try:
                up.sendall(data)
            except OSError:
                break
        try:
            up.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def _s2c(self, up, conn, state):
        while not self.stop.is_set():
            try:
                data = up.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            if not state['slow']:
                try:
                    conn.sendall(data)
                except OSError:
                    break
                continue
            data = self._slow_forward(conn, state, data)
            if data is None:
                return

    def _slow_forward(self, conn, state, data):
        """慢放：头整段发（否则客户端等头超时），正文一格一格喂。"""
        if not state['head_sent']:
            buf = state['resp'] + data
            k = buf.find(b'\r\n\r\n')
            if k < 0:
                state['resp'] = buf[-65536:]
                return b''
            try:
                conn.sendall(buf[:k + 4])
            except OSError:
                return None
            state['head_sent'] = True
            self.stalled.set()
            data = buf[k + 4:]
        for i in range(len(data)):
            if self.stop.is_set():
                return None
            try:
                conn.sendall(data[i:i + 1])
            except OSError:
                return None
            self.dropped += 1
            if self.byte_ms > 0:
                time.sleep(self.byte_ms / 1000.0)
        return b''


# ============================================================
# PTY 里的真 TUI
# ============================================================

def clean_env(home):
    """最小环境：TERM 决定上滚闸门（xterm 系 = 吃 DECSTBM/SU），其余一律不借。"""
    env = {
        'PATH': os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin'),
        'HOME': home,
        'TERM': 'xterm-256color',
        'LANG': 'C.UTF-8',
        'LC_ALL': 'C.UTF-8',
        # RSI 出厂默认已开：离线网格判据要老默认（make 里也是 export 0）
        'UYA_AGENT_RSI': '0',
    }
    return env


class PtyApp(object):
    """一个真 PTY 里的 uya-agent + 一个忠实的网格模型。"""

    def __init__(self, args, cols, rows, cwd, env):
        self.cols, self.rows = cols, rows
        self.grid = Emu(cols, rows)
        mfd, sfd = pty.openpty()
        fcntl.ioctl(sfd, termios.TIOCSWINSZ,
                    struct.pack('HHHH', rows, cols, 0, 0))
        self.proc = subprocess.Popen(
            args, stdin=sfd, stdout=sfd, stderr=sfd, cwd=cwd, env=env,
            start_new_session=True, close_fds=True)
        os.close(sfd)
        self.fd = mfd
        self.rx = 0
        self.last_rx = time.monotonic()
        self.eof = False

    # ---- 读 ----
    def _read_once(self, timeout):
        if self.eof:
            return False
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return False
        try:
            chunk = os.read(self.fd, 65536)
        except OSError as e:
            if e.errno in (errno.EIO, errno.EBADF):
                self.eof = True
            return False
        if not chunk:
            self.eof = True
            return False
        self.grid.feed(chunk)
        self.rx += len(chunk)
        self.last_rx = time.monotonic()
        return True

    def pump(self, quiet_ms=250, limit_ms=8000):
        """读到「安静了 quiet_ms」为止（或超时）。"""
        end = time.monotonic() + limit_ms / 1000.0
        while time.monotonic() < end:
            self._read_once(0.02)
            if (time.monotonic() - self.last_rx) * 1000.0 >= quiet_ms:
                return True
            if self.eof:
                return False
        return False

    def pump_for(self, ms):
        end = time.monotonic() + ms / 1000.0
        while time.monotonic() < end:
            self._read_once(0.02)

    def wait_until(self, pred, limit_ms=8000, step_ms=60):
        end = time.monotonic() + limit_ms / 1000.0
        while time.monotonic() < end:
            self._read_once(step_ms / 1000.0)
            if pred(self.grid):
                return True
            if self.eof:
                return False
        return False

    # ---- 写 ----
    def send(self, data):
        try:
            os.write(self.fd, data)
        except OSError:
            pass

    # ---- 尺寸（整屏重画的合法触发器之一） ----
    def set_size(self, cols, rows):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ,
                    struct.pack('HHHH', rows, cols, 0, 0))
        self.grid.resize(cols, rows)
        try:
            os.kill(self.proc.pid, signal.SIGWINCH)
        except ProcessLookupError:
            pass

    # ---- 收工 ----
    def kill(self):
        try:
            os.kill(self.proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass


# ============================================================
# 场景矩阵
# ============================================================

# 输入行里的 CJK（宽字符）：插入点列必须按显示列走，不能按字节数
CJK_TEXT = '中文输入行：残字探针（宽字符占两列）'
# 40 列下一定折行（输入编辑器按显示列折：wrap 宽 = cols - 7）
WRAP_TEXT = '一二三四五六七八九十' * 4
# 信息行塞满：长模型名 + 推理强度（provider 由 base-url 那条路自己填）
LONG_MODEL = 'mock-model-long-name-deepseek-v4.1-flash'

SCENARIOS = [
    # 用户截图那个现场：80x24、空输入、回合运行中（等模型回话）
    {'name': 'run80', 'cols': 80, 'rows': 24, 'turn': True, 'stall': True},
    {'name': 'run40', 'cols': 40, 'rows': 24, 'turn': True, 'stall': True},
    {'name': 'run60', 'cols': 60, 'rows': 24, 'turn': True, 'stall': True},
    {'name': 'run100', 'cols': 100, 'rows': 24, 'turn': True, 'stall': True},
    {'name': 'run120', 'cols': 120, 'rows': 24, 'turn': True, 'stall': True},
    # 输入行走宽字符（占两列），回合同样停在「思考中」
    {'name': 'cjk80', 'cols': 80, 'rows': 24, 'turn': True, 'stall': True,
     'text': CJK_TEXT},
    # 输入行超长折行（40 列）；这一档让回合**跑完**，覆盖收尾之后的静止屏
    {'name': 'wrap40', 'cols': 40, 'rows': 24, 'turn': True, 'stall': False,
     'text': WRAP_TEXT},
    # 信息行三段都挂上（模式 + 访问模式 + 长模型 + 强度 + 提示）
    {'name': 'model80', 'cols': 80, 'rows': 24, 'turn': True, 'stall': True,
     'model': LONG_MODEL, 'effort': 'high'},
    # 压力档：输入行正好填到最后一格（插入点落到行尾/下一显示行），
    # 回合跑完再量：右下角那一格与插入点同一行，是最容易写越界的一张
    {'name': 'edge80', 'cols': 80, 'rows': 24, 'turn': True, 'stall': False,
     'fill_row': True},
]


def fill_text(cols):
    """把输入行填到最后一列（插入点列 = cols-1 那一格被真字符占住）。"""
    return 'x' * (cols - 7)


def scenario_text(sc):
    if sc.get('fill_row'):
        return fill_text(sc['cols'])
    return sc.get('text', '')


def build_args(bin_path, port, workspace, home, model, effort, tool_lines):
    """与 `testdata/shot.py` 同口径的启动参数（TUI 走 chat API 打假网关）。"""
    args = [bin_path, '--no-dsh-config', '--no-stream', '--api=chat',
            '--base-url', 'http://127.0.0.1:%d/v1' % port,
            '--api-key', 'probe', '--model', model,
            '--workspace', workspace, '--agent-home', home,
            '--tls-verify=none', '--no-save', '--no-title-auto',
            '--tool-lines', str(tool_lines)]
    if effort:
        args += ['--effort', effort]
    return args


def drive_scenario(app, sc):
    """按脚本喂键，把屏幕带到目标状态。返回 (ok, note)。"""
    if not app.pump(quiet_ms=300, limit_ms=8000):
        return False, '起步屏没有安静下来（进程没起来 / 一直在刷帧）'
    # 空输入时 tab = 轮转模式：monitor → chat → build（与 shot.py 同序）
    for _ in range(2):
        app.send(b'\t')
        app.pump(quiet_ms=200, limit_ms=2500)
    if app.grid.find_row('Build') < 0:
        return False, 'tab 两次之后信息行还没有 Build（模式没切过去）'
    if sc['turn']:
        app.send(PROMPT.encode('utf-8'))
        app.pump(quiet_ms=150, limit_ms=2500)
        app.send(b'\r')
        if sc['stall']:
            if not app.wait_until(lambda g: g.find_row('思考中') >= 0, 10000):
                return False, '没有进入「思考中」（回合没有停在等模型那一段）'
            app.pump_for(300)
        else:
            if not app.wait_until(lambda g: g.find_row(DONE_MARK) >= 0,
                                  30000):
                return False, '回合没有跑完（屏幕上看不到收尾正文）'
            app.pump(quiet_ms=300, limit_ms=6000)
    text = scenario_text(sc)
    if text:
        app.send(text.encode('utf-8'))
        app.pump(quiet_ms=250, limit_ms=3000)
    return True, ''


# ============================================================
# 差分重放：G_before → 强制整屏重画 → G_heal
# ============================================================

def diff_grids(a, b):
    """两个网格逐格比 (字符, SGR 全量状态)，返回 [(row, col)]。"""
    out = []
    for r in range(len(a)):
        ra, rb = a[r], b[r]
        if ra == rb:
            continue
        for c in range(len(ra)):
            if ra[c] != rb[c]:
                out.append((r, c))
    return out


def measure(app, sc):
    """跑一次差分重放。

    返回 (G_before, G_heal, G_ctrl_l, G_live1, G_live2, 两个光标, 原始字节)：
    前两个是两个不同的整屏重画触发，后两个是隔拍的两次重画（学活格子用）。
    """
    cols, rows = sc['cols'], sc['rows']
    g0 = app.grid.snapshot()
    caret = (app.grid.y, app.grid.x, app.grid.cursor_on)
    seg_before = list(app.grid.seg[app.grid.y])
    # ① 尺寸触发（任务要求的那条）：加宽一列再改回 —— 两次都 SIGWINCH
    #    ⇒ tui_size_refresh() 见尺寸变 ⇒ tui_invalidate() ⇒ 整屏逐行重画。
    #    加宽而不是变窄：不丢格子（窄了要裁，宽了只补空格）。
    app.set_size(cols + 1, rows)
    app.pump(quiet_ms=250, limit_ms=4000)
    app.set_size(cols, rows)
    app.pump(quiet_ms=250, limit_ms=5000)
    g1 = app.grid.snapshot()
    caret1 = (app.grid.y, app.grid.x, app.grid.cursor_on)
    # ② ctrl+l（TUI_K_CTRL_L → tui_invalidate）：第二条互不相同的整屏重画触发
    app.send(b'\x0c')
    app.pump(quiet_ms=250, limit_ms=4000)
    g2 = app.grid.snapshot()
    # ③ 再隔一拍来两次：这几次之间变了的格子 = **活格子**（真采样 / 转轮 /
    #    跑马灯 / 时钟），它们不是残字，必须先从判据里排掉（见文件头那段说明）。
    #    为什么要两轮：脚注的 cwd 跑马灯是「滚一格、停一下」的，只取一次采样
    #    有可能正好落在同一相位上，那一格就会被误判成证据。
    g3 = _heal_again(app)
    g4 = _heal_again(app)
    return g0, g1, g2, g3, g4, (caret, caret1), seg_before


def _heal_again(app, wait_ms=1000):
    """隔一小段再触发一次整屏重画（ctrl+l → tui_invalidate）并抓网格。"""
    app.pump_for(wait_ms)
    app.send(b'\x0c')
    app.pump(quiet_ms=300, limit_ms=4000)
    return app.grid.snapshot()


def mask_spans(snaps, rows, live):
    """要整段排除的列区间：`{row: 起始列}` —— 从该行最左那个 `…` 一直到行尾。

    一行里出现 U+2026 就说明这一行有「窗口」被裁过。裁出来的窗口可能交给
    跑马灯：脚注的 cwd 段（`TUI_MQ_FOOT`）、信息行的模型名（`TUI_MQ_INFO`），
    每 `TUI_MQ_STEP_MS`(400ms) 往左挪一格、到端点停 `TUI_MQ_HOLD` 拍。
    那种格子**相位不可复现**，逐格比只会制造假证据，所以：

      * 只要这一行在某两次重画之间动过（live 打在这一行），窗口就必须排掉；
      * 脚注行、信息行更狠一点：只要见到 `…` 就排 —— 这两个槽位是跑马灯的
        常客，而它们在「停在端点」的那 1.6 秒里可以一动不动，光看 live 会漏。

    排的是 `…` **右边**：`…` 左边仍是纯静态前缀（模式 chip、访问模式），照常判。
    """
    spans = {}
    cols = len(snaps[0][0]) if snaps and snaps[0] else 0
    hot = set(r for (r, _c) in live)
    for r in range(min(rows, len(snaps[0]))):
        idx = None
        for snap in snaps:
            k = ''.join(t for t, _ in snap[r]).find('\u2026')
            if k >= 0 and (idx is None or k < idx):
                idx = k
        if idx is None:
            continue
        if r in hot or r >= rows - 2:
            spans[r] = (idx, cols - 1)
    return spans


def analyse(g0, g1, heals, rows):
    """返回 (活格子, 采样类格子, 跑马灯格子, 证据, 触发不一致)。

    * 活格子：几次全量重画之间自己变的格子（转轮 / 跑马灯 / 时钟）。
    * 采样类：证据位置上「两边都是数字类字符」的脚注格子 —— cpu / 内存 / ctx
      是真采样，变的是数字不是残字（空格上冒出字形不算采样，仍判证据）。
    * 跑马灯格子：落在双侧省略号窗口里的格子（相位不可复现）。
    * 证据 / 触发：剩下的、真的「只有重画才变」的格子 —— 那才是残字。
    """
    g2 = heals[0]
    live = set()
    for i in range(len(heals) - 1):
        live |= set(diff_grids(heals[i], heals[i + 1]))
    # 跑马灯窗口（脚注 cwd 段、信息行模型名）在滚：那一段的相位没法复现，
    # 逐格比无意义，整段排除（见 mask_spans 的注释）。
    spans = mask_spans([g0, g1] + list(heals), rows, live)
    ev = []
    sampled = []
    marq = []
    for (r, c) in diff_grids(g0, g1):
        if (r, c) in live:
            continue
        sp = spans.get(r)
        if sp and c >= sp[0]:
            marq.append((r, c))
            continue
        if live_like(g0[r][c], g1[r][c], r, rows):
            sampled.append((r, c))
            continue
        ev.append((r, c))
    trig = []
    for (r, c) in diff_grids(g1, g2):
        if (r, c) in live:
            continue
        sp = spans.get(r)
        if sp and c >= sp[0]:
            continue
        if live_like(g1[r][c], g2[r][c], r, rows):
            continue
        trig.append((r, c))
    return live, sampled, marq, ev, trig


def fmt_cell(cell):
    txt, st = cell
    shown = "'<宽字符后半>'" if txt == '' else repr(txt)
    return '%s/%s' % (shown, style_brief(st))


def screen_dump(snap, title, rows):
    """把一个**快照**（tuple of rows）落成文本，附非默认 SGR 的格子清单。"""
    lines = ['# %s' % title]
    for r in range(rows):
        lines.append('%2d|%s' % (r, snap_row_text(snap, r)))
    nondef = []
    for r in range(rows):
        for c in range(len(snap[r])):
            st = snap[r][c][1]
            if st != DEFAULT_STYLE:
                nondef.append('  r%dc%d %s' % (r, c, style_brief(st)))
    if nondef:
        lines.append('# 非默认 SGR 的格子（%d 个，只列前 60）' % len(nondef))
        lines.extend(nondef[:60])
    return lines


# ============================================================
# 一次运行（一个场景的一个 rep）
# ============================================================

def snap_row_text(snap, r):
    return ''.join(t for t, _ in snap[r]).rstrip()


class Out(object):
    """报告：同时打 stdout 与落盘（`<out>/report.txt`）。"""

    def __init__(self, path):
        self.lines = []
        self.path = path

    def w(self, s=''):
        self.lines.append(s)
        print(s, flush=True)

    def close(self):
        with open(self.path, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(self.lines) + '\n')


def run_once(bin_path, sc, rep, out_dir, opts, out):
    """起网关 + 起 TUI + 驱动 + 量。返回结果 dict（失败时 ok=False）。"""
    name = sc['name']
    # 工作区路径**必须短且跨 rep 一致**：脚注最左边画的是 cwd，超过
    # TUI_FOOT_WIN(30) 列就交给跑马灯滚 —— 那一条会自己动，判据就少了半行；
    # 而且路径里带 rep 号的话，两次 rep 的脚注天然不同（跨 rep 比对就没意义）。
    base = os.path.join(opts['work_root'], 'run')
    ws = os.path.join(base, 'ws')
    home = os.path.join(base, 'home')
    agent_home = os.path.join(base, 'agent-home')
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(ws)
    os.makedirs(home)
    with open(os.path.join(ws, 'hello.uya'), 'w', encoding='utf-8') as fh:
        fh.write(OLD_BODY)
    gw = relay = app = None
    try:
        gw, port = start_gateway()
        if sc.get('stall'):
            relay = StallRelay(port)
            relay.start()
            port = relay.port
        args = build_args(bin_path, port, ws, agent_home,
                          sc.get('model', 'mock-model'), sc.get('effort', ''),
                          opts['tool_lines'])
        app = PtyApp(args, sc['cols'], sc['rows'], ws, clean_env(home))
        ok, note = drive_scenario(app, sc)
        res = {'ok': ok, 'note': note, 'name': name, 'rep': rep,
               'sc': sc, 'rx': app.rx}
        if not ok:
            return res
        g0, g1, g2, g3, g4, carets, seg0 = measure(app, sc)
        seg1 = [list(s) for s in app.grid.seg]
        live, sampled, marq, ev, trig = analyse(g0, g1, [g2, g3, g4],
                                                sc['rows'])
        caret, caret1 = carets
        # 光标落点也是判据的一部分（设计文档 §3 的 A②：光标列与绘制列错开）。
        # 只在两次都**显示光标**时比：藏起来的那一帧本来就没有落点可谈。
        caret_bad = bool(caret[2] and caret1[2] and caret[:2] != caret1[:2])
        res.update({'g0': g0, 'g1': g1, 'g2': g2, 'g3': g3,
                    'live': live, 'sampled': sampled, 'marq': marq,
                    'ev': ev, 'trig': trig, 'caret': caret,
                    'caret1': caret1,
                    'caret_bad': caret_bad, 'seg0': seg0, 'seg1': seg1,
                    'hazard': dict(app.grid.hazard),
                    'stalled': bool(relay and relay.stalled.is_set())})
        return res
    except Exception as exc:                    # 探针自己出错也要有个结果
        return {'ok': False, 'name': name, 'rep': rep, 'sc': sc,
                'note': '%s: %s' % (type(exc).__name__, exc)}
    finally:
        if app is not None:
            app.kill()
        if relay is not None:
            relay.close()
        if gw is not None:
            gw.kill()
            gw.wait()


def report_rep(out, res):
    """一个 rep 的报告（证据 / 触发不一致 / 活格子 / 危险事件 + 网格落盘）。"""
    sc = res['sc']
    head = '--- %s rep%d (%dx%d) ---' % (res['name'], res['rep'],
                                         sc['cols'], sc['rows'])
    if not res['ok']:
        out.w(head)
        out.w('  场景失败：%s' % res['note'])
        return
    g0, g1, g2 = res['g0'], res['g1'], res['g2']
    out.w(head)
    out.w('  收到字节 %d；回合停在「思考中」=%s'
          % (res['rx'], '是' if res['stalled'] else '否（不需要）'))
    out.w('  证据（G_before != G_heal，逐格比字符+SGR）：%d 处'
          % len(res['ev']))
    dump_cells(out, res, res['ev'], '证据')
    out.w('  重画触发不一致（尺寸触发 vs ctrl+l）：%d 处' % len(res['trig']))
    dump_cells(out, res, res['trig'], '触发')
    out.w('  活格子（两次全量重画之间自己变的，已排除）：%d 处'
          % len(res['live']))
    out.w('    %s' % compact_cells(res['live'], sc['rows']))
    out.w('  真采样格子（脚注里两边都是数字的 cpu/内存/ctx，已排除）：%d 处'
          % len(res['sampled']))
    out.w('    %s' % compact_cells(res['sampled'], sc['rows']))
    out.w('  跑马灯窗口（`…` 右边的滚动段，整段排除）：%d 处'
          % len(res['marq']))
    out.w('    %s' % compact_cells(res['marq'], sc['rows']))
    out.w('  光标落点：G_before row=%d col=%d / G_heal row=%d col=%d ⇒ %s'
          % (res['caret'][0], res['caret'][1], res['caret1'][0],
             res['caret1'][1],
             '**不一致**' if res['caret_bad'] else '一致'))
    out.w('  危险事件：%s' % fmt_hazard(res['hazard']))
    path = os.path.join(os.path.dirname(out.path),
                        '%s-rep%d.txt' % (res['name'], res['rep']))
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(screen_dump(g0, 'G_before', sc['rows'])))
        fh.write('\n\n')
        fh.write('\n'.join(screen_dump(g1, 'G_heal（尺寸触发）', sc['rows'])))
        fh.write('\n\n证据：%s\n活格子：%s\n'
                 % (res['ev'], sorted(res['live'])))


def dump_cells(out, res, cells, tag):
    """证据（G_before vs G_heal）与触发（G_heal vs ctrl+l）共用一个打印器。"""
    g0, g1, g2 = res['g0'], res['g1'], res['g2']
    segs = res['seg1']
    if tag == '证据':
        a_snap, b_snap, la, lb = g0, g1, 'G_before', 'G_heal'
    else:
        a_snap, b_snap, la, lb = g1, g2, 'G_heal', 'G_ctrl+l'
    for (r, c) in cells[:40]:
        out.w('    row=%d col=%d %s=%s %s=%s'
              % (r, c, la, fmt_cell(a_snap[r][c]), lb,
                 fmt_cell(b_snap[r][c])))
        out.w('      %s 该行: %r' % (la, snap_row_text(a_snap, r)))
        out.w('      %s 该行: %r' % (lb, snap_row_text(b_snap, r)))
        out.w('      该行最近一次整行重画的原始字节：')
        for line in row_seg_lines_from(segs, r, max(0, c - 2), c + 4):
            out.w(line)
    if len(cells) > 40:
        out.w('    …（还有 %d 处，见落盘文件）' % (len(cells) - 40))


def row_seg_lines_from(segs, row, lo, hi):
    """按列区间挑出原始字节段（证据旁边只打相关的几段）。"""
    out = []
    if row >= len(segs):
        return out
    for ent in segs[row]:
        kind, col, data, st, txt, end = ent
        if kind == 'text' and (end <= lo or col >= hi):
            continue
        if kind == 'text':
            out.append('      text 起始列=%-3d 结束列=%-3d SGR=%-22s '
                       '字节=%s' % (col, end, style_brief(st), repr(data)))
        else:
            out.append('      %-4s 起始列=%-3d 字节=%s'
                       % (kind, col, repr(data)))
    return out


def compact_cells(cells, rows):
    """[(r,c)] → 'r23c28..31; r21c6' 这种紧凑串。"""
    if not cells:
        return '（无）'
    by_row = {}
    for (r, c) in sorted(cells):
        by_row.setdefault(r, []).append(c)
    parts = []
    for r in sorted(by_row):
        cs = by_row[r]
        runs = []
        start = prev = cs[0]
        for c in cs[1:]:
            if c == prev + 1:
                prev = c
                continue
            runs.append((start, prev))
            start = prev = c
        runs.append((start, prev))
        seg = []
        for (a, b) in runs:
            seg.append('c%d' % a if a == b else 'c%d..%d' % (a, b))
        parts.append('r%d %s' % (r, ','.join(seg)))
    return '; '.join(parts)


def fmt_hazard(hz):
    keys = ('bottom_right_wrap', 'wrap_scroll', 'cup_clamped',
            'wide_clipped', 'last_cell')
    return ' '.join('%s=%d' % (k, hz.get(k, 0)) for k in keys)


# ============================================================
# 第 5 条：插入点那一格的字节级取证
# ============================================================

def forensic_caret(out, res):
    """80x24 / 空输入 / 回合运行中：插入点那一格到底是不是一个空格。"""
    sc = res['sc']
    row, col = res['caret'][0], res['caret'][1]
    g0, g1 = res['g0'], res['g1']
    out.w('=== 取证：插入点那一格（%s rep%d，%dx%d）==='
          % (sc['name'], res['rep'], sc['cols'], sc['rows']))
    out.w('  终端上报的光标（本帧最后一帧的 tui_cursor_place）: '
          'row=%d col=%d' % (row, col))
    out.w('  该行 G_before: %r' % snap_row_text(g0, row))
    out.w('  该行 G_heal  : %r' % snap_row_text(g1, row))
    out.w('  光标所在行往下各行（G_before）：')
    for r in range(row, min(row + 3, sc['rows'])):
        out.w('    %2d|%r' % (r, snap_row_text(g0, r)))
    if not (0 <= row < sc['rows']):
        out.w('  光标行不在屏幕内，取证跳过')
        return
    out.w()
    out.w('  第 0..20 列：G_before / G_heal / 是否一致')
    for c in range(0, 21):
        b = g0[row][c]
        h = g1[row][c]
        mark = 'same' if b == h else '**DIFF**'
        out.w('    col=%-2d before=%-28s heal=%-28s %s'
              % (c, fmt_cell(b), fmt_cell(h), mark))
    out.w()
    out.w('  该行「最近一次整行重画」收到的原始字节（G_before 那一刻，'
          'repr 保转义）：')
    for ent in res['seg0']:
        kind, c0, data, st, txt, end = ent
        if kind == 'text':
            out.w('    text 起始列=%-3d 结束列=%-3d SGR=%-22s 字节=%s'
                  % (c0, end, style_brief(st), repr(data)))
        else:
            out.w('    %-4s 起始列=%-3d 字节=%s'
                  % (kind, c0, repr(data)))
    out.w()
    cell6 = g1[row][6]
    txt6 = cell6[0]
    before6 = g0[row][6][0]
    if txt6 == ' ':
        out.w('  结论：插入点那一格（0 基第 6 列）在**重建出来的网格**里是'
              ' 一个空格（样式 %s）。' % style_brief(cell6[1]))
        if before6 == ' ':
            out.w('        重画前也是空格 —— 这一格**没有**残字。')
        else:
            out.w('        但重画前是 %r —— 这一格**有**残字（会随重画'
                  '被抹掉）。' % before6)
    else:
        out.w('  结论：插入点那一格（0 基第 6 列）在这一帧里**不是空格**'
              '（%r，样式 %s）—— 红框里的字形就是它。'
              % (txt6, style_brief(cell6[1])))
    out.w('  （对照：P159 的设计是光标停在 0 基第 6 列、占位从第 7 列起画）')


# ============================================================
# 跨 rep / 跨次运行的稳定性（G_heal 必须逐格稳定）
# ============================================================

# 脚注行里会自己变的：真采样（cpu / 内存 / ctx）与时钟（LLM 0s）。只在
# 「两边都是数字类字符」时才当活格子 —— 空格上冒出一个字形仍然算不稳定。
NUMISH = '0123456789%Ms.'


def numish(s):
    return s != '' and all(ch in NUMISH for ch in s)


def braille(s):
    return s != '' and all(0x2800 <= ord(ch) <= 0x28FF for ch in s)


def live_like(a, b, row, rows):
    """跨 rep 比时，这一对格子能不能解释成「真采样 / 转轮」而不是残字。"""
    ca, cb = a[0], b[0]
    if row == rows - 1 and numish(ca) and numish(cb):
        return True
    if braille(ca) and braille(cb):
        return True
    return False


def cross_compare(out, name, a, b, rows, live_a, live_b):
    """比两次运行（或两次 rep）的 G_heal，返回 (活, 不稳)。"""
    live = []
    bad = []
    # 跑马灯窗口的相位两次运行之间天然不同，一并当活格子看（见 mask_spans）。
    spans = mask_spans([a, b], rows, set(live_a) | set(live_b))
    for (r, c) in diff_grids(a, b):
        sp = spans.get(r)
        if sp and c >= sp[0]:
            live.append((r, c))
        elif (r, c) in live_a or (r, c) in live_b:
            live.append((r, c))
        elif live_like(a[r][c], b[r][c], r, rows):
            live.append((r, c))
        else:
            bad.append((r, c))
    if bad:
        out.w('  %s: G_heal 有 %d 处**跨次不稳定**（非活格子）' % (name,
                                                                    len(bad)))
        for (r, c) in bad[:20]:
            out.w('    row=%d col=%d A=%s B=%s'
                  % (r, c, fmt_cell(a[r][c]), fmt_cell(b[r][c])))
            out.w('      A 行: %r' % snap_row_text(a, r))
            out.w('      B 行: %r' % snap_row_text(b, r))
    out.w('  %s: G_heal 跨次比对 %d 处差异，其中活格子 %d 处、'
          '不稳定 %d 处' % (name, len(live) + len(bad), len(live), len(bad)))
    return live, bad


# ============================================================
# main
# ============================================================

def pick_scenarios(only):
    if not only:
        return SCENARIOS
    want = [s.strip() for s in only.split(',') if s.strip()]
    picked = [sc for sc in SCENARIOS if sc['name'] in want]
    missing = [w for w in want if w not in [sc['name'] for sc in picked]]
    if missing:
        raise SystemExit('探针: 不认识的场景 %s（可选：%s）'
                         % (','.join(missing),
                            ','.join(sc['name'] for sc in SCENARIOS)))
    return picked


def bin_stamp(path):
    """被测二进制的指纹。

    并行构建时「量的到底是哪一个」必须写进报告：同一份报告隔一小时重跑，
    中途 `make build` 换了二进制，那两次的结论就不能互相印证。
    """
    h = hashlib.md5()
    with open(path, 'rb') as fh:
        for blk in iter(lambda: fh.read(1 << 20), b''):
            h.update(blk)
    return '%d B, md5 %s' % (os.path.getsize(path), h.hexdigest())


def summarise(out, scenarios, results):
    """汇总表：每个场景的证据数、触发不一致数、活格子数、跨 rep 稳定性。"""
    out.w('=== 汇总 ===')
    tot = {'ev': 0, 'trig': 0, 'caret': 0, 'breaks': 0}
    rows = []
    for sc in scenarios:
        reps = results.get(sc['name'], [])
        bad_reps = [r for r in reps if not r['ok']]
        if bad_reps:
            tot['breaks'] += 1
            rows.append((sc['name'], '场景失败：%s'
                     % [r.get('note') for r in bad_reps], '-', '-',
                     '-', '-'))
            continue
        ev = sum(len(r['ev']) for r in reps)
        trig = sum(len(r['trig']) for r in reps)
        live = sum(len(r['live']) for r in reps)
        caret = sum(1 for r in reps if r.get('caret_bad'))
        tot['ev'] += ev
        tot['trig'] += trig
        tot['caret'] += caret
        stable = '是'
        if len(reps) > 1:
            _, bad = cross_compare(out, sc['name'], reps[0]['g1'],
                                   reps[1]['g1'], sc['rows'],
                                   reps[0]['live'], reps[1]['live'])
            if bad:
                stable = '否（%d 处）' % len(bad)
                tot['breaks'] += 1
        rows.append((sc['name'], ev, trig, live, caret, stable))
    out.w('%-9s %-6s %-6s %-9s %-6s %s'
          % ('场景', '证据', '触发', '活格子', '光标', 'G_heal 逐格稳定'))
    for row in rows:
        out.w('%-9s %-6s %-6s %-9s %-6s %s' % row)
    return tot


def main():
    ap = argparse.ArgumentParser(
        description='TUI「屏幕残字」取证探针：真 PTY + 严格终端解释器 + '
                    '整屏重画前后逐格比对')
    ap.add_argument('--bin', default='build/uya-agent')
    ap.add_argument('--out', default='/tmp/tui-residual-probe')
    ap.add_argument('--reps', type=int, default=2,
                    help='每个场景跑几遍（默认 2；G_heal 必须逐格稳定）')
    ap.add_argument('--only', default='', help='只跑这些场景（逗号分隔）')
    ap.add_argument('--tool-lines', type=int, default=3)
    ap.add_argument('--work-root', default='',
                    help='工作区根目录（默认 /tmp/uyaprobe/<pid>；'
                         '路径必须短，见 run_once 里那段注释）')
    args = ap.parse_args()

    bin_path = os.path.abspath(args.bin)
    if not os.path.isfile(bin_path) or not os.access(bin_path, os.X_OK):
        raise SystemExit('探针: 找不到可执行文件 %s（先 make build）'
                         % bin_path)
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    work_root = args.work_root or os.path.join('/tmp/uyaprobe',
                                               str(os.getpid()))
    work_root = os.path.abspath(work_root)
    shutil.rmtree(work_root, ignore_errors=True)
    os.makedirs(work_root, exist_ok=True)
    opts = {'tool_lines': args.tool_lines, 'work_root': work_root}
    scenarios = pick_scenarios(args.only)
    out = Out(os.path.join(out_dir, 'report.txt'))

    out.w('# TUI 屏幕残字探针报告')
    out.w('# 被测二进制：%s（%s）' % (bin_path, bin_stamp(bin_path)))
    out.w('# 解释器：真折行/xenl、滚屏、DECSTBM+SU/SD、?7h/l、CUP 夹取、'
          '2K/K/2J、宽字符两列、全量 SGR')
    out.w('# 判据：G_before 与「强制整屏重画」后的 G_heal 逐格比；'
          '两次重画之间自己变的格子算活格子，排除')
    out.w('# 触发器：TIOCSWINSZ 加宽一列再改回（两次 SIGWINCH）+ ctrl+l；'
          '两者结果必须一致')
    out.w('# 网关：testdata/mock_gateway_demo.py（端口 0，内核分配）'
          '+ 传输层慢动作中转')
    out.w('#       响应头立刻转发、正文 1 字节/300ms ⇒ 回合一真停在「思考中」'
          '（不改字节）')
    out.w('# 场景：%s' % ', '.join('%s(%dx%d)' % (sc['name'], sc['cols'],
                                                   sc['rows'])
                                   for sc in scenarios))
    out.w('')

    results = {}
    for sc in scenarios:
        for rep in range(1, args.reps + 1):
            res = run_once(bin_path, sc, rep, out_dir, opts, out)
            results.setdefault(sc['name'], []).append(res)
            report_rep(out, res)
            if res['ok'] and sc['name'] == 'run80' and rep == 1:
                forensic_caret(out, res)
            out.w('')

    tot = summarise(out, scenarios, results)
    out.close()
    print('')
    print('报告已写到 %s（逐屏网格在同目录的 <场景>-repN.txt）'
          % os.path.join(out_dir, 'report.txt'))
    if tot['ev'] or tot['trig'] or tot['caret'] or tot['breaks']:
        print('结论: 不干净 —— 证据 %d 处 / 触发不一致 %d 处 / '
              '光标落点不一致 %d 处 / 场景问题 %d 个'
              % (tot['ev'], tot['trig'], tot['caret'], tot['breaks']))
        return 1
    print('结论: 干净 —— %d 个场景 × %d 遍，重画前后逐格一致'
          % (len(scenarios), args.reps))
    return 0


if __name__ == '__main__':
    sys.exit(main())
