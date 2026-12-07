#!/usr/bin/env python3
"""让 uya 生成物在 Darwin x86_64 上取到 **INODE64** 版的 `readdir`。

## 为什么需要（踩坑 184）

生成物里 `uya_macos_host_readdir_fill` 用 `dlsym((void *)-1, "readdir")` 查符号，
再按 **Darwin 64 位 inode 布局**读返回值：

    dst[18]   = src[20];              /* src->d_type  */
    ...           src[21 + i]         /* src->d_name  */

布局本身没错 —— 错在查到的**符号**。Darwin 的 SDK 头里那一行是

    #define readdir readdir$INODE64

dlsym 走的是**链接名**，不做宏替换，于是拿到的是老符号 `readdir` —— 也就是
**legacy 32 位 inode** 的 `struct dirent`：

    struct dirent {          /* 老布局 */
        __uint32_t d_ino;    /* 4 字节 */
        ...
    };

它的字段整体前移 4 字节（`d_ino` 之后是 `d_reclen` / `d_namlen`…），按 INODE64
的偏移去读，`d_type` 与 `d_name` 全部错位 ⇒ 目录项名字是垃圾。CI 上的现场
（`macos-15-intel`，arm64 同代码全绿）：

    tree=f:emory,f:?4,f:?4            /* `memory` 少首字母 + 非 ASCII 字节 */
    logs=0: picked=0/0                /* sessions/ 那个真目录压根没出现 */

**只有 x86_64 中招**：arm64 Darwin 从第一天起就只有 64 位 inode 布局，`readdir`
与 `readdir$INODE64` 是同一个实现（同布局），所以取老符号也无害。x86_64 为了
兼容老二进制两者并存，才会拿到不同布局。

## 怎么修

只在**生成物**上改，编译器与源码一字不动（与 `fix_darwin_headers.py` 同一口径）：
把 `uya_macos_host_readdir_fill` 里那次 dlsym 改成

1. 先取 `readdir$INODE64`；
2. 取不到（非 Darwin 或未来符号改名）再退回 `"readdir"` —— 退路保留老行为，
   不会比修之前更坏。

只碰 `uya_macos_host_readdir_fill` 那两行，`opendir` / `closedir` 不动（它们的
签名与结构体无关，没有这个问题）。

* 幂等：文本里已经有 `readdir$INODE64` 就跳过（每次 `uya build` 都会重新生成
  整份产物，所以不能靠哨兵文件）；
* 找不到锚点（函数不存在 / 那两行形状变了）就**报错退出 3**，别静默 —— 静默
  等于把「修了」与「编译器换了形状」混为一谈，CI 会再红一次却看不出原因。

用法：`fix_readdir_inode64.py <生成物目录>`（只处理该目录下的
`uya_part1_types.h`）。
"""

import sys
from pathlib import Path

HEADER = "uya_part1_types.h"

# 幂等标记 = 本脚本要插进去的那个符号名（同时也是判据）。
MARKER = 'readdir$INODE64'

# 函数头：用它把改写范围限定在 `uya_macos_host_readdir_fill` 里。
FUNC_HEAD = (
    "static int32_t uya_macos_host_readdir_fill("
    "void *dirp, void *out) {"
)

# 锚点：编译器生成的**原文逐字**那一行（含 4 空格缩进）。
OLD = (
    '    if (real_readdir == (uya_macos_readdir_fn)0) real_readdir = '
    '(uya_macos_readdir_fn)dlsym((void *)-1, "readdir");\n'
)

# 换成两行：INODE64 优先，老符号兜底。
NEW = (
    '    /* 踩坑 184：dlsym 绕过 `#define readdir readdir$INODE64`，\n'
    '       x86_64 Darwin 上老符号是 legacy 32 位 inode 布局（d_name 错位）。\n'
    '       见 testdata/macos/fix_readdir_inode64.py。 */\n'
    '    if (real_readdir == (uya_macos_readdir_fn)0) real_readdir = '
    '(uya_macos_readdir_fn)dlsym((void *)-1, "readdir$INODE64");\n'
    + OLD
)


def fix_header(path: Path) -> str:
    """处理一个 uya_part1_types.h，返回一行结果说明。"""
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    if MARKER in text:
        return f"{path.name}: 已是 INODE64 版本，跳过"
    head = text.find(FUNC_HEAD)
    if head < 0:
        sys.stderr.write(
            f"fix_readdir_inode64: 找不到锚点（{FUNC_HEAD!r}）: {path}\n"
            "  生成物形状变了，请对照 testdata/macos/fix_readdir_inode64.py "
            "的说明更新锚点。\n"
        )
        raise SystemExit(3)
    # 函数体范围：从函数头到下一个行首 `}`（生成物每个函数都是这样收尾）。
    end = text.find("\n}\n", head)
    if end < 0:
        end = len(text)
    body = text[head:end]
    if body.count(OLD) != 1:
        sys.stderr.write(
            "fix_readdir_inode64: 函数体内的 dlsym 行数与预期不符"
            f"（{body.count(OLD)} 处，期望 1）: {path}\n"
            "  生成物形状变了，请对照脚本说明更新锚点。\n"
        )
        raise SystemExit(3)
    text = text[:head] + body.replace(OLD, NEW, 1) + text[end:]
    path.write_text(text, encoding="utf-8", errors="surrogateescape")
    return f"{path.name}: 已改为先取 {MARKER}、再退回 readdir"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write("用法: fix_readdir_inode64.py <生成物目录>\n")
        return 2
    root = Path(argv[1])
    if not root.is_dir():
        sys.stderr.write(f"fix_readdir_inode64: 目录不存在: {root}\n")
        return 2
    path = root / HEADER
    if not path.is_file():
        sys.stderr.write(f"fix_readdir_inode64: 缺 {path}\n")
        return 2
    print(f"fix_readdir_inode64: {fix_header(path)}（{root}）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))