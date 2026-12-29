#!/bin/sh
# 用途：作为 Uya 的 CC_DRIVER 使用，包装 zig cc 以便交叉编译 macOS 目标。
#
# 六件事，都在**生成物**上做，源码与编译器一字不动，然后把参数原样交给 zig cc：
#
# ① Mach-O 的下划线前缀。uya 生成的头文件 uya_part1_types.h 里，libc 桥接符号写成
#    __asm__("write")，这会绕过 Mach-O 的自动下划线前缀，链接时找不到 _write。
#    只碰 uya_host_ / uya_macos_real_ 那几行，__asm__("r10") 这类寄存器名不受影响。
#    幂等：改过的行不再匹配。
#
# ② 有符号左移溢出。codegen 把 u64 常量拆成高低两半时写的是
#    ((int64_t)(uint32_t)0x…ULL << 32) —— 高半 >= 0x80000000 就是 UB。
#    宿主 GCC 默认不开 UBSan 看不见，而 **zig cc（clang）在 -O0 默认开**
#    （-fsanitize=undefined 的 shift 检查），于是 macOS 上跑到 tui_mq_key 就 panic：
#      thread N panic: left shift of 3421674724 by 32 places cannot be represented
#    Windows 构建早就踩过同一条（见 testdata/win_fix_shift_ub.py），这里复用同一个
#    修补脚本，按「即将编译的那个 .c」逐个修。
#
# ③ Darwin SDK 与生成物自带的同名 tag 撞车（timeval / sigaction / stat …）。
#    见 testdata/macos/fix_darwin_headers.py 的说明；那里按「整份生成物」一次处理。
#
# ④ readdir 的 INODE64 符号（踩坑 184）。Darwin SDK 里是
#    `#define readdir readdir$INODE64`，而生成物用 dlsym 查 "readdir" —— dlsym 走
#    链接名、不做宏替换，于是 x86_64 上拿到 **legacy 32 位 inode** 的 struct dirent，
#    可生成物按 64 位布局读 d_type / d_name（src[20] / src[21+i]）⇒ 目录项名字整体
#    错位（CI 上 <home> 列出来是 `f:emory` / `f:?4`，sessions/ 直接不出现）。
#    arm64 上两种符号都是 64 位布局，所以只有 intel 中招。见
#    testdata/macos/fix_readdir_inode64.py（先取 INODE64，取不到再退回老符号）。
#
# ⑤ 随仓编译器是上游 v0.11.0（2026-10-23），早于上游 76e0b307 / 00d0cd67，生成的
#    uya_part1_types.h 缺 8 个 Darwin libSystem 桥接（uya_macos_mmap / munmap /
#    mprotect / unlink / mkdir / rmdir / rename / dup），macOS 目标编译报
#    「call to undeclared function」。由 fix_darwin_headers.py --macos-wrappers
#    按上游原文补齐；按函数存在判断幂等，独立于 ③ 的 rename 守卫每次运行。
#
# ⑥ 随仓编译器还早于上游 e2368089：macOS 目标上它把 stdlib.uya 里带函数体的
#    opendir / readdir / closedir / stat 当成裸 hosted libc 符号、跳过 Uya 实现，
#    生成的 stdlib.c 里没有这 4 个定义，调用方直接链到 Darwin libc ⇒
#    struct dirent 布局错位（踩坑 184 / README §4.1），tui-paste 红。由
#    fix_darwin_headers.py --macos-dirent 在 stdlib.c 末尾补回（走头文件里的
#    uya_macos_host_* 与 sys_stat 桥接），按标记判断幂等，独立于 ③ 与 ⑤。
#
# 用法：CC_DRIVER="$PWD/testdata/macos/zig-darwin-cc.sh" TARGET_TRIPLE=x86_64-macos …
set -e

: "${ZIG:=/home/winger/zig-x86_64-linux-0.16.0/zig}"

# 本脚本所在目录 → 仓库根（testdata/macos/..）
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)

# 从「这次要编译的 .c」往上找含 uya_part1_types.h 的目录 = 多文件 C 的缓存根。
# 链接步没有 .c（也就不用修），找不到就什么都不做。
CACHE=
for arg in "$@"; do
    case "$arg" in
    *.c)
        [ -f "$arg" ] || continue
        dir=$(dirname -- "$arg")
        i=0
        while [ "$i" -lt 4 ]; do
            if [ -f "$dir/uya_part1_types.h" ]; then
                CACHE=$dir
                break
            fi
            dir=$dir/..
            i=$((i + 1))
        done
        [ -n "$CACHE" ] && break
        ;;
    esac
done

if [ -n "$CACHE" ]; then
    # make -j 会同时拉起几十个本脚本；整棵生成物的改写必须串行，否则两个
    # fix_darwin_headers.py 同时写同一个文件就会留下半截内容（CI 上见到的坏
    # catch 块 / 头文件丢 typedef 正是这个形状）。② 也进同一把锁，别互相写坏。
    exec 9>"$CACHE/.uya_darwin_fix.lock"
    flock 9
    # ① 符号前缀
    sed -i -E \
        '/uya_host_|uya_macos_real_/ s/__asm__\("([a-z][a-z_0-9]*)"\)/__asm__("_\1")/' \
        "$CACHE/uya_part1_types.h"
    # ④ readdir 取 INODE64 符号（踩坑 184；脚本自身幂等，已经在锁里就不怕重入）。
    # 放在 ① 之后：两条改的是不同的行，谁先都行，挨着写是因为都属于「符号名」类。
    python3 "$ROOT/testdata/macos/fix_readdir_inode64.py" "$CACHE" >/dev/null
    # ③ 同名 tag 避让（整份生成物一次）。
    # 用头文件里的标记判断「这次生成的产物是否已经补过」——每次 uya build 都会重新
    # 生成整份产物，所以不能靠哨兵文件，否则第二次构建会跳过修补。
    if ! grep -q UYA_DARWIN_HOST_RENAME "$CACHE/uya_part1_types.h"; then
        python3 "$ROOT/testdata/macos/fix_darwin_headers.py" "$CACHE" >/dev/null
    fi
    # ⑤ 旧编译器的 macOS libSystem 桥接（mmap/unlink 族）。独立于 ③ 的守卫：
    # 即使 rename 已补过也可能还缺桥接；脚本按函数存在判断幂等。
    if ! grep -q 'static void \*uya_macos_mmap(' \
        "$CACHE/uya_part1_types.h"; then
        python3 "$ROOT/testdata/macos/fix_darwin_headers.py" \
            --macos-wrappers "$CACHE" >/dev/null
    fi
    # ⑥ 旧编译器的 macOS dirent/stat 函数体（缺上游 e2368089）。独立于 ③/⑤：
    # 生成的 stdlib.c 里没有 opendir/readdir/closedir/stat 定义；按标记判幂等。
    if ! grep -q 'UYA_DARWIN_MACOS_DIRENT_BODIES' \
        "$CACHE/uya/stdlib/lib/libc/stdlib.c" 2>/dev/null; then
        python3 "$ROOT/testdata/macos/fix_darwin_headers.py" \
            --macos-dirent "$CACHE" >/dev/null
    fi
    # ② 本次的 .c 里的常量拆半左移（只认编译步：argv 里有 -c 才动手）
    is_compile=0
    for arg in "$@"; do
        [ "$arg" = "-c" ] && is_compile=1
    done
    if [ "$is_compile" = "1" ]; then
        for arg in "$@"; do
            case "$arg" in
            *.c)
                [ -f "$arg" ] && \
                    python3 "$ROOT/testdata/win_fix_shift_ub.py" "$arg" >/dev/null
                ;;
            esac
        done
    fi
    exec 9>&-          # 别把锁带进 cc：编译可能很慢，后面还要并行
fi

exec "$ZIG" cc "$@"
