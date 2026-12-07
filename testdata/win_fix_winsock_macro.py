#!/usr/bin/env python3
"""testdata/win_fix_winsock_macro.py — `make windows` 的第 2 步之一（只改生成物）。

**为什么需要它**：生成物在 `#include <windows.h>` 之后还（由编译器自带的 win32
桥）拉进了 `<winsock2.h>`。MinGW 的 winsock2.h 为了兼容 Borland / 老代码，把
`struct in_addr` 的成员路径定义成了**宏**：

    #define s_addr S_un.S_addr

宏在 C 里是**无差别文本替换**：生成物里任何叫 `s_addr` 的**局部变量**都会被打碎。
比如 `src/selftest/st_async_net.uya` 里的那个 `uint8_t s_addr[16]`：

    uint8_t s_addr[16] = {0, ...};
    ...
    write(fd, s_addr, 16);

被展开成

    uint8_t S_un.S_addr[16] = {0, ...};   <- error: expected ';'
    write(fd, S_un.S_addr, 16);           <- error: 不是结构体

实测（build/win/cc.log）：

    build/win/single/agent.c:169653:25: error: expected ';' at end of
        declaration
    build/win/single/agent.c:169655:72: error: member reference base type
        'uint8_t' (aka 'unsigned char') is not a structure or union

**已核实**：本仓的 C / Uya 源码里**没有任何** `.s_addr` / `->s_addr` 的成员写法
（`grep -cE '\\.s_addr|->s_addr' build/win/single/agent.c` = 0），生成物里也没有
人碰 `struct in_addr` 的成员 —— 所以撤掉这个宏不会破坏任何真实用法。它是纯文本
替换带来的副作用，不是我们需要的东西（要取地址时用 `S_un.S_addr` 也不受影响）。

**修法**：在**第一条** `#include <windows.h>` 之后插一块说明注释 + `#undef s_addr`。
放在 windows.h 之后而不是文件头：宏是随 `#include <windows.h>`（以及其后的
winsock2 相关头）带进来的，插在它前面会被后面的 `#define` 再盖掉。

**幂等**：文件里已经能看到本脚本的标记 `win_fix_winsock_macro` 就跳过。
找不到 `#include <windows.h>` 时**明确报错退出非 0** —— 不静默跳过，因为这条错误
的报错点离本因很远（错在 `uint8_t s_addr[16]` 那一行，本因是一个宏）。

用法：
    python3 testdata/win_fix_winsock_macro.py <生成的 .c>
"""

import re
import sys

MARK = 'win_fix_winsock_macro'

INCLUDE_RE = re.compile(
    r'^[ \t]*#[ \t]*include[ \t]*<windows\.h>[ \t]*\r?\n',
    re.MULTILINE,
)

BLOCK = (
    '/* winsock2.h 把 struct in_addr 的兼容别名定义成了宏 `s_addr`\n'
    ' * （= S_un.S_addr）。宏是无差别文本替换：生成物里叫 s_addr 的\n'
    ' * **局部变量**会被打碎成 `uint8_t S_un.S_addr[16]`，C 编译器就在\n'
    ' * 那一行报「expected \';\'」。本仓没有任何 `.s_addr` / `->s_addr`\n'
    ' * 的成员写法，撤掉这个宏不会破坏真实用法。\n'
    ' * 见 testdata/' + MARK + '.py */\n'
    '#undef s_addr\n'
)


def fix(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as fh:
            text = fh.read()
    except OSError as exc:
        raise SystemExit('win_fix_winsock_macro: 打不开 %s: %s' % (path, exc))
    if MARK in text:
        return 0
    m = INCLUDE_RE.search(text)
    if m is None:
        raise SystemExit(
            'win_fix_winsock_macro: 生成物里找不到 `#include <windows.h>`，'
            '形状变了（编译器更新？）—— 请确认 windows.h 仍由生成物自己 include')
    at = m.end()
    new_text = text[:at] + BLOCK + text[at:]
    with open(path, 'w', encoding='utf-8', errors='replace') as fh:
        fh.write(new_text)
    return 1


def main(argv):
    if len(argv) != 2:
        print('用法: win_fix_winsock_macro.py <生成的 .c>', file=sys.stderr)
        return 2
    n = fix(argv[1])
    print('win_fix_winsock_macro: %s' % (
        '已在 windows.h 之后 #undef s_addr'
        '（winsock2.h 的兼容宏会把同名局部变量打碎）'
        if n else '无需修补（已经有了）'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))