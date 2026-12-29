#!/usr/bin/env python3
"""给 uya 生成的 C 产物补 Darwin 的「同名 tag」避让。

## 为什么需要

uya 的 hosted 生成物自带一份最小 libc 类型：`struct timeval` / `struct sigaction`
/ `struct stat` / `struct timespec` …（`uya_part1_types.h` 里那一段）。Linux 上它们
和 glibc 不冲突（glibc 把真正的时间类型放在 `<sys/time.h>`，生成的产物并不 include
它）。Darwin 的 SDK 头则**顺手**就把 `sys/_types/_timeval.h` 带进来，于是同一份 TU
里出现两个 `struct timeval`：

    ./uya_part1_types.h:6894:8: error: redefinition of 'timeval'
    .../any-darwin-any/sys/_types/_timeval.h:34:1: note: previous definition …

`struct sigaction` / `struct stat` / `struct timespec` 同理。

## 怎么绕

编译器后续版本（0.11.0）的做法是把 **SDK 那一份**改名，让两边共存：在 include 系统
头**之前** `#define timeval uya_darwin_host_timeval_tag`，include 完再 `#undef`。
于是 SDK 里那个 tag 变成了另一个名字（布局还是 Darwin 的真布局），而 uya 自己用的
仍是自己的 `struct timeval`。本脚本对旧版编译器用文本复刻同一招：

* 只给**每一行 `#include <...>`** 前后加 `#define` / `#undef` 块 —— 改写区间只有
  那一行 include，不碰字符串字面量（词法改名做不到这点）；
* 幂等：产物里已经有 `UYA_DARWIN_HOST_RENAME` 标记就跳过；
* 只改**生成物**（`build/macos/uyacache`），源码与编译器一字不动。

用法：`fix_darwin_headers.py <生成物目录>`（递归处理 `*.h` / `*.c`）。

## 另一处：`uya_common.c` 里的弱引用钩子

生成物在 `uya_common.c` 里给「可选宿主入口」留了个钩子：

    extern int32_t uya_pipeline_worker_main_if_requested(void)
        __attribute__((weak));

ELF 里未定义的 weak 声明解析为 0，代码也照 0 判断，所以 Linux 上没事；Mach-O 没有
这个语义，ld 直接报

    error: undefined symbol: _uya_pipeline_worker_main_if_requested

编译器 0.11.0 已经为 `__APPLE__` 生成了 `dlsym(RTLD_DEFAULT, …)` 版本，旧版没有，
所以这里对旧版生成的产物做文本替换，换成同样的 dlsym 版本。

## 另一处：macOS libSystem 桥接（mmap / unlink 族）

随仓编译器是上游 v0.11.0（2026-10-23），早于上游 76e0b307 / 00d0cd67，生成的
`uya_part1_types.h` 缺 8 个 Darwin libSystem 桥接：
`uya_macos_mmap` / `munmap` / `mprotect` / `unlink` / `mkdir` / `rmdir` /
`rename` / `dup`。macOS 目标生成的 C 会调用它们，交叉编译直接报
「call to undeclared function」。本脚本按上游原文补上（dlsym 解析 libSystem），
按函数是否存在判断幂等；`--macos-wrappers` 只做这一段、只改头文件。

## 另一处：macOS 的 dirent / stat 函数体（缺上游 e2368089）

旧编译器在 macOS 目标上把 `stdlib.uya` 里带函数体的 `opendir` / `readdir` /
`closedir` / `stat` 当成裸 hosted libc 符号，跳过它们的 Uya 实现：生成头只剩
`extern` 声明、生成的 `uya/stdlib/lib/libc/stdlib.c` 里没有定义，调用方直接链到
Darwin libc，`struct dirent` 布局与 Uya 的 `Dirent` 对不上（README §4.1）。
`--macos-dirent` 在 `stdlib.c` 末尾补回 4 个定义（走头文件里的
`uya_macos_host_*` 与 `sys_stat` 桥接），按标记判幂等；只改这一个文件。
"""

import re
import sys
from pathlib import Path

MARKER = "UYA_DARWIN_HOST_RENAME"

# SDK 会定义、而 uya 生成物也自己定义的同名 tag / 函数名。
# timeval / sigaction / rusage 是 struct tag；signal / gettimeofday 是函数名（SDK 的
# 原型形参用 SDK 的 tag，两边原型会打架）。
# 注意**不要**列 stat / timespec：编译器自己已经用 uya_macos_native_* 避让过了
# （生成物里 `#define stat uya_macos_native_stat_call` 那一段），再改一次会互相
# 覆盖（实测报 'stat' macro redefined）。
RENAMES = ["timeval", "sigaction", "rusage", "signal", "gettimeofday"]

# 只包系统头（`#include <...>`）。包 `#include "..."` 会把工程头整段包进去 ——
# 那一段里的 `struct timeval {` 也会被改名，反而与 SDK 的定义撞车（实测）。
INCLUDE_RE = re.compile(r"^[ \t]*#[ \t]*include[ \t]*<", re.M)

# Darwin 的 `<signal.h>` 把 `sa_handler` / `sa_sigaction` 定义成**宏**
# （展开成 `__sigaction_u.__sa_handler`），会把 uya 自己那个 `struct sigaction`
# 的成员名改掉，所以 include 完必须 undef。
UNDEF_AFTER = ["sa_handler", "sa_sigaction"]


def wrap(text: str) -> str:
    out = []
    for line in text.splitlines(keepends=True):
        if not INCLUDE_RE.match(line):
            out.append(line)
            continue
        out.append("#ifdef __APPLE__\n")
        for name in RENAMES:
            out.append(f"#define {name} uya_darwin_host_{name}_tag\n")
        out.append("#endif\n")
        out.append(line)
        out.append("#ifdef __APPLE__\n")
        for name in RENAMES:
            out.append(f"#undef {name}\n")
        for name in UNDEF_AFTER:
            out.append(f"#undef {name}\n")
        out.append("#endif\n")
    return "".join(out)


HOOK_MARKER = "UYA_DARWIN_WEAK_HOOK"

# 编译器 0.10.4 生成的弱引用钩子（原文逐字）。
HOOK_OLD = """#if defined(__GNUC__) || defined(__clang__)
extern int32_t uya_pipeline_worker_main_if_requested(void) __attribute__((weak));
int32_t uya_pipeline_worker_dispatch(void) {
    if (uya_pipeline_worker_main_if_requested == (void *)0) return -1;
    return uya_pipeline_worker_main_if_requested();
}
"""

# 换成的版本：Darwin 走 dlsym（与编译器 0.11.0 为 __APPLE__ 生成的一致）。
HOOK_NEW = """#if defined(__APPLE__)
/* Mach-O 没有 ELF 的弱引用语义：未定义的 weak 声明照样是 undefined，
   只能在运行期查符号。见 testdata/macos/fix_darwin_headers.py。 */
#include <dlfcn.h>
typedef int32_t (*uya_pipeline_worker_fn)(void);
int32_t uya_pipeline_worker_dispatch(void) {
    static uya_pipeline_worker_fn real_fn = (uya_pipeline_worker_fn)0;
    static int32_t looked_up = 0;
    if (looked_up == 0) {
        real_fn = (uya_pipeline_worker_fn)dlsym(
            (void *)-2, "uya_pipeline_worker_main_if_requested");
        looked_up = 1;
    }
    if (real_fn == (uya_pipeline_worker_fn)0) return -1;
    return real_fn();
}
#elif defined(__GNUC__) || defined(__clang__)
extern int32_t uya_pipeline_worker_main_if_requested(void) __attribute__((weak));
int32_t uya_pipeline_worker_dispatch(void) {
    if (uya_pipeline_worker_main_if_requested == (void *)0) return -1;
    return uya_pipeline_worker_main_if_requested();
}
"""


def fix_pipeline_hook(root: Path) -> int:
    """把 uya_common.c 里的弱引用钩子换成 Darwin 可链接的 dlsym 版本。"""
    path = root / "uya_common.c"
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    if HOOK_MARKER in text or HOOK_OLD not in text:
        return 0
    text = text.replace(HOOK_OLD, f"/* {HOOK_MARKER} */\n" + HOOK_NEW, 1)
    path.write_text(text, encoding="utf-8", errors="surrogateescape")
    return 1


WRAPPER_MARKER = "UYA_DARWIN_MACOS_SYSCALL_WRAPPERS"
WRAPPER_NAMES = [
    "uya_macos_unlink",
    "uya_macos_mkdir",
    "uya_macos_rmdir",
    "uya_macos_rename",
    "uya_macos_dup",
    "uya_macos_mmap",
    "uya_macos_munmap",
    "uya_macos_mprotect",
]
WRAPPER_ANCHOR = (
    "#endif\n#if defined(_WIN32) || defined(UYA_TARGET_WINDOWS)\n"
)

# 上游 76e0b307 / 00d0cd67 的 typedef 原文。off_t 在生成头文件的 APPLE 守卫块
# 里由 <sys/stat.h> 提供（锚点在该 include 之后），与上游原文保持一致。
WRAPPER_TYPEDEFS = [
    "typedef void *(*uya_macos_mmap_fn)(void *, size_t, int, int, int, off_t);",
    "typedef int (*uya_macos_munmap_fn)(void *, size_t);",
    "typedef int (*uya_macos_mprotect_fn)(void *, size_t, int);",
    "typedef int (*uya_macos_path2_i_fn)(const char *, const char *);",
    "typedef int (*uya_macos_path_mode_i_fn)(const char *, int);",
]

# 上游 76e0b307 / 00d0cd67 的 8 个桥接函数原文（逐字照抄）。
# 行宽豁免：下面每行都是上游生成的 C 原文（静态字符串），拆行会改变生成代码
# 的字节内容；本仓 lint-size 只量 .uya，这里仅为记录口径。
WRAPPER_BODIES = {
    "uya_macos_unlink": """\
static struct err_union_int32_t uya_macos_unlink(const char *pathname) {
    static uya_macos_path_i_fn real_unlink = (uya_macos_path_i_fn)0;
    if (real_unlink == (uya_macos_path_i_fn)0) real_unlink = (uya_macos_path_i_fn)dlsym((void *)-1, "unlink");
    if (real_unlink == (uya_macos_path_i_fn)0) return uya_macos_err_i32(78);
    int ret = real_unlink(pathname);
    if (ret == -1) return uya_macos_err_i32(uya_macos_errno_value());
    return uya_macos_ok_i32(ret);
}
""",
    "uya_macos_mkdir": """\
static struct err_union_int32_t uya_macos_mkdir(const char *pathname, int32_t mode) {
    static uya_macos_path_mode_i_fn real_mkdir = (uya_macos_path_mode_i_fn)0;
    if (real_mkdir == (uya_macos_path_mode_i_fn)0) real_mkdir = (uya_macos_path_mode_i_fn)dlsym((void *)-1, "mkdir");
    if (real_mkdir == (uya_macos_path_mode_i_fn)0) return uya_macos_err_i32(78);
    int ret = real_mkdir(pathname, (int)mode);
    if (ret == -1) return uya_macos_err_i32(uya_macos_errno_value());
    return uya_macos_ok_i32(ret);
}
""",
    "uya_macos_rmdir": """\
static struct err_union_int32_t uya_macos_rmdir(const char *pathname) {
    static uya_macos_path_i_fn real_rmdir = (uya_macos_path_i_fn)0;
    if (real_rmdir == (uya_macos_path_i_fn)0) real_rmdir = (uya_macos_path_i_fn)dlsym((void *)-1, "rmdir");
    if (real_rmdir == (uya_macos_path_i_fn)0) return uya_macos_err_i32(78);
    int ret = real_rmdir(pathname);
    if (ret == -1) return uya_macos_err_i32(uya_macos_errno_value());
    return uya_macos_ok_i32(ret);
}
""",
    "uya_macos_rename": """\
static struct err_union_int32_t uya_macos_rename(const char *oldpath, const char *newpath) {
    static uya_macos_path2_i_fn real_rename = (uya_macos_path2_i_fn)0;
    if (real_rename == (uya_macos_path2_i_fn)0) real_rename = (uya_macos_path2_i_fn)dlsym((void *)-1, "rename");
    if (real_rename == (uya_macos_path2_i_fn)0) return uya_macos_err_i32(78);
    int ret = real_rename(oldpath, newpath);
    if (ret == -1) return uya_macos_err_i32(uya_macos_errno_value());
    return uya_macos_ok_i32(ret);
}
""",
    "uya_macos_dup": """\
static struct err_union_int32_t uya_macos_dup(int32_t oldfd) {
    static uya_macos_sig_i_fn real_dup = (uya_macos_sig_i_fn)0;
    if (real_dup == (uya_macos_sig_i_fn)0) real_dup = (uya_macos_sig_i_fn)dlsym((void *)-1, "dup");
    if (real_dup == (uya_macos_sig_i_fn)0) return uya_macos_err_i32(78);
    int ret = real_dup((int)oldfd);
    if (ret == -1) return uya_macos_err_i32(uya_macos_errno_value());
    return uya_macos_ok_i32(ret);
}
""",
    "uya_macos_mmap": """\
static void *uya_macos_mmap(void *addr, size_t length, int32_t prot, int32_t flags, int32_t fd, int64_t offset) {
    static uya_macos_mmap_fn real_mmap = (uya_macos_mmap_fn)0;
    if (real_mmap == (uya_macos_mmap_fn)0) real_mmap = (uya_macos_mmap_fn)dlsym((void *)-1, "mmap");
    if (real_mmap == (uya_macos_mmap_fn)0) return (void *)-1;
    return real_mmap(addr, (size_t)length, (int)prot, (int)flags, (int)fd, (off_t)offset);
}
""",
    "uya_macos_munmap": """\
static int32_t uya_macos_munmap(void *addr, size_t length) {
    static uya_macos_munmap_fn real_munmap = (uya_macos_munmap_fn)0;
    if (real_munmap == (uya_macos_munmap_fn)0) real_munmap = (uya_macos_munmap_fn)dlsym((void *)-1, "munmap");
    if (real_munmap == (uya_macos_munmap_fn)0) return -1;
    return (int32_t)real_munmap(addr, (size_t)length);
}
""",
    "uya_macos_mprotect": """\
static int32_t uya_macos_mprotect(void *addr, size_t length, int32_t prot) {
    static uya_macos_mprotect_fn real_mprotect = (uya_macos_mprotect_fn)0;
    if (real_mprotect == (uya_macos_mprotect_fn)0) real_mprotect = (uya_macos_mprotect_fn)dlsym((void *)-1, "mprotect");
    if (real_mprotect == (uya_macos_mprotect_fn)0) return -1;
    return (int32_t)real_mprotect(addr, (size_t)length, (int)prot);
}
""",
}


def has_wrapper(text: str, name: str) -> bool:
    """头文件里是否已经有该桥接函数的 static 定义。"""
    pat = r"static [^\n]*\b" + re.escape(name) + r"\("
    return re.search(pat, text) is not None


def add_macos_wrappers(root: Path) -> int:
    """给旧编译器生成的 uya_part1_types.h 补 8 个 Darwin libSystem 桥接。

    返回新增的函数个数；已齐（幂等）返回 0；找不到锚点或自检失败退出码 3。
    """
    path = root / "uya_part1_types.h"
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    missing = [n for n in WRAPPER_NAMES if not has_wrapper(text, n)]
    if not missing:
        return 0
    if text.count(WRAPPER_ANCHOR) != 1:
        sys.stderr.write(
            "fix_darwin_headers: uya_part1_types.h 缺唯一的 "
            "WIN 守卫锚点，无法补 macOS 桥接\n"
        )
        sys.exit(3)
    # 先检查前置 typedef 是否齐全（path_i / sig_i 由编译器老版本已有）。
    for pre in ("uya_macos_path_i_fn", "uya_macos_sig_i_fn"):
        if f"(*{pre})" not in text:
            sys.stderr.write(
                f"fix_darwin_headers: 缺前置 typedef {pre}，"
                "无法补 macOS 桥接\n"
            )
            sys.exit(3)
    block = [
        f"/* {WRAPPER_MARKER}: 见 "
        "testdata/macos/fix_darwin_headers.py */\n"
    ]
    for line in WRAPPER_TYPEDEFS:
        name = line.split("(*")[1].split(")")[0]
        if f"(*{name})" not in text:
            block.append(line + "\n")
    for name in WRAPPER_NAMES:
        if name in missing:
            block.append(WRAPPER_BODIES[name])
    new_text = text.replace(WRAPPER_ANCHOR, "".join(block) + WRAPPER_ANCHOR, 1)
    still = [n for n in WRAPPER_NAMES if not has_wrapper(new_text, n)]
    if still:
        sys.stderr.write(
            "fix_darwin_headers: macOS 桥接自检失败，缺: "
            + ", ".join(still) + "\n"
        )
        sys.exit(3)
    path.write_text(new_text, encoding="utf-8", errors="surrogateescape")
    return len(missing)


DIRENT_MARKER = "UYA_DARWIN_MACOS_DIRENT_BODIES"

# 旧编译器（v0.11.0，缺上游 e2368089）在 macOS 目标上把 opendir/readdir/
# closedir/stat 当裸 hosted libc 符号，跳过 stdlib.uya 里的 Uya 函数体：
# uya_part1_types.h 里只有 extern 声明，生成的 stdlib.c 里没有定义，调用方
# 直接链到 Darwin libc ⇒ struct dirent 布局错位（README §4.1）。
# 按旧编译器生成物（pre-Dec-9 的 stdlib.c）补回同语义的 4 个定义：
# opendir/readdir/closedir 走头文件里的 uya_macos_host_* 桥接，stat 走
# sys_stat；签名对齐新头文件的 extern 声明（void * / int）。
DIRENT_BODIES = """\
/* UYA_DARWIN_MACOS_DIRENT_BODIES: 见 testdata/macos/fix_darwin_headers.py */
static struct Dirent readdir_result;
__attribute__((used)) void * opendir(const char * name) {
    if (name == NULL) return NULL;
    void * const host_dir = uya_macos_host_opendir(name);
    if (host_dir == NULL) return NULL;
    return host_dir;
}
__attribute__((used)) void * readdir(void * dirp) {
    if (dirp == NULL) return NULL;
    const int32_t host_result = uya_macos_host_readdir_fill(
        dirp, (void *)(&readdir_result));
    if (host_result <= 0) return NULL;
    return (void *)(&readdir_result);
}
__attribute__((used)) int closedir(void * dirp) {
    if (dirp == NULL) return -1;
    return uya_macos_host_closedir(dirp);
}
__attribute__((used)) int stat(const char * path, struct Stat * buf) {
    if (path == NULL || buf == NULL) return -1;
    struct err_union_int32_t result = sys_stat(path, buf);
    if (result.error_id != 0) return -1;
    return 0;
}
"""


def has_dirent_body(text: str) -> bool:
    """stdlib.c 里是否已经有 dirent/stat 定义（判断幂等）。"""
    if DIRENT_MARKER in text or "readdir_result" in text:
        return True
    return re.search(r"\breaddir\s*\([^)]*\)\s*\{", text) is not None


def add_macos_dirent_bodies(root: Path) -> int:
    """给旧编译器生成的 stdlib.c 补回 opendir/readdir/closedir/stat。

    返回新增的块数（1）；已齐（幂等）或文件不存在返回 0；自检失败退出码 3。
    """
    path = root / "uya/stdlib/lib/libc/stdlib.c"
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    if has_dirent_body(text):
        return 0
    header = root / "uya_part1_types.h"
    if not header.is_file():
        return 0
    header_text = header.read_text(
        encoding="utf-8", errors="surrogateescape")
    missing = [
        n for n in (
            "uya_macos_host_opendir",
            "uya_macos_host_readdir_fill",
            "uya_macos_host_closedir",
        ) if n not in header_text
    ]
    if missing:
        sys.stderr.write(
            "fix_darwin_headers: uya_part1_types.h 缺 macOS dirent 桥接: "
            + ", ".join(missing) + "\n"
        )
        sys.exit(3)
    if text and not text.endswith("\n"):
        text += "\n"
    new_text = text + ("\n" if text else "") + DIRENT_BODIES
    for name in ("opendir", "readdir", "closedir", "stat"):
        pat = r"__attribute__\(\(used\)\)\s+[^\n]*\b" + name + r"\s*\("
        if not re.search(pat, new_text):
            sys.stderr.write(
                f"fix_darwin_headers: macOS dirent 自检失败，缺 {name}\n"
            )
            sys.exit(3)
    if "readdir_result" not in new_text:
        sys.stderr.write(
            "fix_darwin_headers: macOS dirent 自检失败，缺 readdir_result\n"
        )
        sys.exit(3)
    path.write_text(new_text, encoding="utf-8", errors="surrogateescape")
    return 1


def main(argv: list[str]) -> int:
    args = list(argv[1:])
    only_wrappers = False
    only_dirent = False
    if args and args[0] == "--macos-wrappers":
        only_wrappers = True
        args = args[1:]
    elif args and args[0] == "--macos-dirent":
        only_dirent = True
        args = args[1:]
    if len(args) != 1:
        sys.stderr.write(
            "用法: fix_darwin_headers.py "
            "[--macos-wrappers|--macos-dirent] <生成物目录>\n"
        )
        return 2
    root = Path(args[0])
    if not root.is_dir():
        sys.stderr.write(f"fix_darwin_headers: 目录不存在: {root}\n")
        return 2
    if only_wrappers:
        added = add_macos_wrappers(root)
        print(f"fix_darwin_headers: macOS 桥接 +{added}（{root}）")
        return 0
    if only_dirent:
        added = add_macos_dirent_bodies(root)
        print(f"fix_darwin_headers: macOS dirent +{added}（{root}）")
        return 0
    touched = 0
    for path in sorted(root.rglob("*")):
        if path.suffix not in (".h", ".c") or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="surrogateescape")
        if MARKER in text:
            continue
        if not INCLUDE_RE.search(text):
            continue
        body = wrap(text)
        path.write_text(
            f"/* {MARKER}: 见 testdata/macos/fix_darwin_headers.py */\n" + body,
            encoding="utf-8",
            errors="surrogateescape",
        )
        touched += 1
    hook = fix_pipeline_hook(root)
    wrappers = add_macos_wrappers(root)
    dirent = add_macos_dirent_bodies(root)
    print(
        f"fix_darwin_headers: 处理 {touched} 个文件（{root}）, "
        f"钩子 {hook}, 桥接 +{wrappers}, dirent +{dirent}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
