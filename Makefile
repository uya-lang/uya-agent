# /home/winger/uya-agent/Makefile — 仅构建胶水；agent 本体全部是 Uya 源码
#
# 用法：
#   make check      # 只做词法/语法/类型检查
#   make build      # 产出 build/uya-agent（**静态链接**，见下）
#   make install    # 装到 ~/.local/bin/uya-agent（BINDIR=… 可改）
#   make link-audit # 核对产物真是静态链接（无 PT_INTERP / 无 NEEDED）
#   make selftest   # 离线端到端自测（内置 mock LLM，无需网络与 key）
#   make probe      # 传输层探针（默认打 api.deepseek.com，期望 HTTP 401）
#   make e2e-diff   # /diff：真 git 的改动列表 + 单列文本回退 + 非仓库报错（离线）
#   make e2e-ws     # 工作区：恢复时跟随会话记录 + 日志不改挂 + 显式优先 + 记录目录被删（离线）
#   make e2e-portable # 拷一个二进制到「新机器」（空 HOME/无 DSH/无仓库）还能跑完整功能（离线）
#   make e2e-dns    # 名字解析：自家解析器（假 DNS + .invalid 域名）与失败时的人话（离线）
#   make e2e-proxy  # 出站代理：穿过假代理到达上游（绝对形式 + CONNECT 隧道），反腿说人话（离线）
#   make e2e-tasks  # /tasks：报告头 / 空态串 / open / toggle / 非法参数（离线）
#   make e2e-tasks-resume # 清单跨进程恢复：一个进程写、另一个进程 --resume 还看得到（离线）
#   make e2e-goal   # /goal：看状态 / 创建 / 拒绝顶掉 / edit / pause / resume / clear（离线）
#   make e2e-rsi    # /rsi：print-config / 命令面 / state.json（离线）
#   make rsi        # RSI 自改进真实运行（需要 API 凭据；沿用配置的 agent home）
#   make e2e-sessions  # /sessions 默认只看当前工作区 / all 看全部 / 搬家会话只属于新目录（离线）
#   make e2e-resume-big # ~3 MiB 会话日志 --resume 不段错误 + 最后一条 workspace 取到（离线）
#   make e2e TASK="..." PIN=<leaf sha256> [STEPS=N]   # 真实调用（需要 DEEPSEEK_API_KEY；STEPS 不给就不限步数）
#   make e2e-watch  # /watch：子代理实时过程消息（真终端 + 假网关，离线）
#   make e2e-steps  # 步数默认值回归（离线，不联网）
#   make clean
#
# 换编译器（例如 0.11，未实测）：make UYA=/home/winger/uya-0.11/bin/uya UYA_ROOT=/home/winger/uya-0.11/lib/ ...
#
# 静态链接：默认开（`STATIC=0` 退回动态）。开关必须落在 Makefile 里，且**只**加在编译
# 那一条命令上 —— 编译器把环境里的 LDFLAGS 透传给它生成的 build/uyacache/Makefile 的
# 链接行（`$(CC) $(OBJS) -o $(UYA_OUT) $(LDFLAGS) -lm`），所以链路是
# Makefile → 环境变量 → 编译器生成的 make → cc。
# 为什么不 `export`（全局）：那样 LDFLAGS=-static 会漏进**所有** recipe 的环境，包括
# `make selftest`（它内部会 fork bash、由 agent 自己去 `uya build` 编东西），等于悄悄
# 改掉别人的编译行为。行内赋值只作用于那一条命令。
# 为什么不用 `?=`：`?=` 对「已定义（哪怕空串）」的外部变量不生效，调用方环境里的
# LDFLAGS= 会把静态吃掉；行内赋值永远覆盖。命令行的 `LDFLAGS=-static make build`
# 同样不算数（下一次不带它就静默换回动态，见踩坑 90）。
# 0.10 文档里的 `LINK_MODE=static` 对本路径**无效**（实测产物仍是 PIE 动态，那个变量
# 是编译器自身构建脚本 compile.sh 用的）。

# 编译器：用本仓的 ./uya/bin/uya（版本现看 `--version`，含下面四条「固定表」修复）。
# 历史：0.10.3 时它指向 /home/winger/uya/uya；现在工具链随仓走，换机不用再装。
# 为什么不用 /home/winger/uya-0.10（0.10.1）：
#   ① 0.10.1 的**显式输入文件数硬上限是 64**（第 65 个报「收集模块依赖失败: <编译器路径>」，
#      报错指不到根因）。本仓拆完 17937/12957/11583 三个大文件后有 **264 个构建文件**，
#      0.10.1 直接编不动；
#   ② 0.10.1 的 checker 函数表与 codegen `reachable_function_decls`（4096 槽）都是**定长表**，
#      满了就**静默丢函数**（定义与原型都不发射、调用点还在 ⇒ 宿主 C 报 implicit declaration
#      + invalid initializer / 链接期 undefined reference）。本仓 3600+ 个函数正好踩在边界上。
# 这四条都已在 0.11.0 修掉（`fc577783` checker 五张定长表改动态哈希表、`7c49de57`
# 输入文件表可增长、`1267dbc6` reachable 函数表按实际条数分配）。第四条是**回移**：
# checker 的 root/reachable 表（8192 定长）满时先报「顶层函数 reachable 集合已满」再
# **提前 return**（闭包只算一半）⇒ 链接期一屏 `undefined reference` 指向你没改过的函数
# （`jpeg_*`、`hs_p_hash_sha256`、selftest 的 helper），错误行号落在无关文件的 `(` 上
# （示例：`src/web/whost.uya:(NNNN:1)`）；`UYA_DEBUG_REACHABILITY=1` 打出
# `roots=/reachable=/edges=`。修法即上游 `393e711d`（合入 main `0b3a81c9`：两张表与 BFS
# 队列按需倍增），回移落在 uya 分支 `dsh/u1-backport-011` / `46cfe4e4`。不直接取 main
# 是因为它已是 0.14 语义，0.14 编译器会把本仓报出几十条新安全证明错误。
# 四条约束的完整表见 DESIGN.md §2.3。
# 换别的编译器时请先确认这四条都已修，否则 build 会以看不懂的方式失败。
# 工具链现在就在本仓（`uya/`），**自包含**：`uya/bin/uya` 是启动器脚本（找库、钉版本），
# `uya/bin/uya-real` 是含上面那条回移的真二进制（ELF 静态，版本看 `--version`），标准库源码在
# `uya/stdlib/lib/`。
# UYA_ROOT 指 `uya/stdlib` —— 随仓编译器按这个布局找库（`$UYA_ROOT/lib/...`），
# 指 `uya/lib` 那种老布局会报「链接失败」（实测）。
# 为什么不要 `uya/lib`：那是上一版工具链留下的**生成物**（.c + .o，3.3 MB，无源），
# 编译器自己会把它从 `uya/stdlib/lib/*.uya` 重新生成到 `build/uyacache`。见 CODING.md §6。
# 用 `?=` 是为了 `make UYA=… UYA_ROOT=…` 换编译器（README §3）。
UYA_ROOT ?= ./uya/stdlib/
UYA      ?= ./uya/bin/uya
# 构建重试器：随仓的编译器偶尔把 split-C 的某个 .c 写坏（见脚本头注释），
# 撞上那种形状就删掉坏文件重跑，最多 3 次。CI 上是必现的，本地偶发。
UYA_RETRY ?= $(CURDIR)/scripts/uya_build_retry.sh
# 前端并行度（`uya build --jobs N`）：**默认不传**，按编译器的默认值走（CPU 数）。
#
# 曾经把它默认成 1 试过「串行能不能绕开坏文件」——**结论是不能**（run #12 用
# `--jobs 1` 照样坏在 `src/session/dshfile.c`）。所以这里不硬改编译器行为，原因
# 见 testdata/macos/README.md §7「坏文件」那一段。
# 需要临时串行/限速时：`make build UYA_JOBS=1`。
UYA_JOBS ?=
UYA_JOBS_ARG := $(if $(UYA_JOBS),--jobs $(UYA_JOBS))

STATIC ?= 1
ifeq ($(STATIC),1)
AGENT_LDFLAGS := -static
else
AGENT_LDFLAGS :=
endif

# 给「无体 extern "libc" fn」（setsid / sigaction）补 C 原型 —— 编译器**故意**不发射
# 这类原型（见 ../uya/src/codegen/c99/function.uya），它假设宿主系统头已声明；而 split-C
# 的每个 .c 只 include uya_*.h，从不 include 系统头，所以调用点在 C 里是隐式声明。
# GCC 14 起隐式函数声明是**错误**（本机 cc 版本以 `cc --version` 为准），不修就构建不过（踩坑 131）。
#
# 这也修「implicit declaration」，但与上面 ② 的**原因完全不同**，别混：
#   上面 ② 是编译器**静默丢函数**（定长表满），修在编译器；
#   这里是编译器**故意不发原型**，修在本仓的 CFLAGS 注入。
#
# 怎么注入：driver 按 `make -C <cache> CC=… CFLAGS=… LDFLAGS=… …` 调生成出来的
# build/uyacache/Makefile（见 ../uya/src/driver/toolchain.uya 的 link_split_with_make），
# **命令行 CFLAGS 压过生成 Makefile 里的 `CFLAGS ?=`** —— 所以 build 那条命令上写的
# `CFLAGS=`（见 AGENT_CFLAGS）才是本次构建真用的宿主档位；生成 Makefile 里那行
# `-std=c99 -Wall -Wextra -pedantic -I.` 对本路径**从不生效**（它只管「有人手跑
# make -C build/uyacache」那一路）。
#
# 于是写回来的是 **driver 的默认值**（toolchain.uya：get_env_or_default("CFLAGS",
# "-std=c99 -O0 -fno-builtin")），而且要写**全**：漏掉 `-std=c99` 会让
# `typedef _Bool bool` 当场报「'bool' cannot be defined via 'typedef'」。
#
# 千万别照抄生成 Makefile 那行 —— 那不是「基线」，是**另一套档位**（丢 -fno-builtin、
# 多开 -Wall -Wextra -pedantic）：这几条旗标落在**编译器生成的** C 上会刷出 1.8 万条
# 告警（uya_part1_types.h 的 `_Atomic` 不算 C99、uya_split_protos.h 与 builtin 原型
# 不匹配、asbang 的 `({})`、生成函数的 unused-function/parameter…），而那些一行都不
# 归本仓修，只会把真告警淹掉。实测：抄它 0 条 → 1.8 万条。
# 换编译器时对齐这里：`uya build` 回显的 cc 命令行里 `-c` 与 `-I.` 之间就是它。
# 换档位用 AGENT_CFLAGS_BASE（`make build CFLAGS=…` 不算数，同踩坑 90 的 LDFLAGS）。
# 原型也必须出现在**出错的那个 .c** 里：单放一个 .c 文件（@c_import）没用 ——
# 那只是另一个翻译单元，看不到本 TU 的隐式声明。
AGENT_C_PROTOS    := $(CURDIR)/src/cshim/uya_agent_libc_protos.h
AGENT_CFLAGS_BASE ?= -std=c99 -O0 -fno-builtin
AGENT_CFLAGS      := $(AGENT_CFLAGS_BASE) -include $(AGENT_C_PROTOS)

# ---- Windows 交叉编译（`make windows`）----
# ZIG：交叉编译用 zig cc（clang 内核 + 自带 MinGW 头与 libc，不用装 MinGW、不用 wine）。
# 找不到 `zig` 时退到本机那个固定路径（与 uya-term 的 Makefile 同一处约定）。
ZIG        ?= $(shell command -v zig 2>/dev/null || echo /home/winger/zig-x86_64-linux-0.16.0/zig)
WIN_OUT    := build/uya-agent.exe
WIN_CACHE  := $(CURDIR)/build/win/uyacache
WIN_INC    := $(CURDIR)/src/cshim/win32_agent.h
# ⚠ `-target` 必须挂在 **CC** 上而不是只放 CFLAGS：生成的 Makefile 里链接行是
# `$(CC) $(OBJS) -o $(UYA_OUT) $(LDFLAGS) -lm`，**CFLAGS 不进链接行** —— 于是 zig cc
# 会按宿主（Linux）去找 `-lws2_32`，报 "unable to find dynamic system library
# 'ws2_32'"。这与编译器自己 `CC_TARGET_FLAGS` 的做法一致（它也把 `-target` 拼进 cc）。
WIN_CC     := $(ZIG) cc -target x86_64-windows-gnu
WIN_CFLAGS := -std=c99 -O0 -fno-builtin -I.
# -lwinmm：`timeBeginPeriod(1)` 在 winmm 里（见 src/cshim/win32_agent.c 的「时钟粒度」）。
WIN_LDFLAGS:= -lws2_32 -lwinmm
WIN_JOBS   ?= $(shell nproc 2>/dev/null || echo 4)
# 用哪个编译器生成 C 目标。默认与 Linux 构建同一个 `$(UYA)`；**可覆盖**是因为
# 那个二进制偶尔会处在「编译器自身正在改」的状态（实测有过一次连
# `lib/std/async.uya` 都解析不过），而同一棵树的 `bin/uya-hosted` 能完整跑通 ——
# 那时 `make windows WIN_UYA=…/uya-hosted` 不必等编译器修好。只影响**生成**这一步。
WIN_UYA    ?= $(UYA)

# 为什么用行内赋值而不是 export（同踩坑 90 那条 LDFLAGS 的教训）：export 会漏进**所有**
# recipe 的环境，包括 `make selftest`（它内部 fork bash、由 agent 自己去 `uya build` 编
# 东西）—— 那等于把本仓的原型头强加给**别人**的构建。所以只加在编译那一条命令上。

# 源码按**域**分目录（一个域一个子目录，一文件一职责）—— 见 CODING.md。
# Uya 的模块是「目录即模块」，且跨目录**合并命名空间**，所以：
#   ① 搬文件进子目录**不需要**改源代码里的 export / use；
#   ② 但**文件顺序有意义**：checker 按 SRC 顺序扫，`if c { CONST_A } else { CONST_B }`
#      这种表达式要求常量所在文件**排在用它之前**，否则报「期望类型 u8，推断为 void」
#      （实测：把 style.uya 排到 ask/entry/diff 之后，三处当场红）。所以下面
#      term/tui/ 与 diff/ 两块是按**依赖序**排的，不是字母序 —— 加文件别打乱。
#   ③ 显式输入文件数的硬上限是 **64**（uya 0.10.1）：第 65 个开始报「收集模块依赖失败」，
#      报错完全指不到根因。**这条已在 0.10.3 解除**（输入文件表改为可增长，无数量上限），
#      本仓文件数以现数为准（见下行）；加文件只要守 ①② 与 CODING.md §1.3 的粒度。
#      数文件：`make -s print-src | wc -w`。
# 留在 src/ 根的 tools.uya 是 P50 起就不在构建里的已知死代码，故意不列。
SRC := src/foundation/bufx.uya src/foundation/verx.uya src/foundation/jsonx.uya src/foundation/yamlcfg.uya \
       src/foundation/dirent.uya \
       src/term/wincon.uya \
       src/rt/rtloop.uya src/rt/rtio.uya \
       src/net/tlspin.uya src/net/proxyx.uya src/net/rsav.uya src/net/x509min.uya src/net/cachain.uya \
       src/net/httpc.uya src/net/tlsa.uya src/net/httpsrv.uya src/net/httpstream.uya src/net/ahttp.uya src/net/llm.uya src/net/llm_anth.uya src/net/allm.uya src/net/retryx.uya src/net/sse.uya src/net/webx.uya \
       src/term/emu.uya src/term/emu_op.uya src/term/emu_vt.uya \
       src/term/oscin.uya src/term/mdview.uya src/term/tasks.uya src/term/tty.uya src/term/pty.uya src/term/pane.uya \
       src/term/tui/style.uya src/term/tui/chip.uya src/term/tui/keys.uya src/term/tui/frame.uya src/term/tui/entry.uya src/term/tui/screen.uya src/term/tui/queue.uya src/term/tui/sel.uya src/term/tui/overlay.uya src/term/tui/tabs.uya src/term/tui/paneblit.uya src/term/tui/panein.uya src/term/tui/status.uya src/term/tui/ask.uya src/term/tui/watch.uya src/term/tui/diff.uya src/term/tui/hook.uya src/term/tui/inp.uya \
       src/term/view_oc.uya src/term/view.uya src/term/watch.uya \
       src/ui/ui_port.uya src/ui/be_null.uya src/ui/be_tui.uya src/ui/be_events.uya src/ui/ui_reg.uya src/ui/ui_fwd.uya \
       src/tools/askuser.uya src/tools/fsx.uya src/tools/jobs.uya src/tools/perm.uya src/tools/sandboxx.uya src/tools/search.uya src/tools/shxwait.uya src/tools/shellx.uya src/tools/redact.uya \
       src/plugin/mcpcfg.uya src/plugin/mcprun.uya src/plugin/mcp.uya src/plugin/mcptool.uya \
       src/session/dshcfg.uya src/session/dshcred.uya src/session/dshdoc.uya src/session/dshfile.uya src/session/dshsave.uya src/session/dshsess.uya src/session/inbox.uya src/session/provcfg.uya src/session/modelx.uya src/session/procx.uya src/session/sessred.uya src/session/session.uya src/session/sessidx.uya src/session/sigx.uya src/session/stats.uya src/session/resprobe.uya \
       src/agent/agent.uya src/agent/ag_completion.uya src/agent/ag_config.uya src/agent/ag_egress.uya src/agent/ag_proxy_cmd.uya src/agent/ag_title_prompt.uya src/agent/ag_oc_route.uya src/agent/ag_tools_schema.uya src/agent/ag_anth_req.uya src/agent/ag_stream_async.uya src/agent/ag_request_stream.uya src/agent/ag_turn_retry.uya src/agent/ag_turn_nudge.uya src/agent/ag_workspace_model.uya src/agent/ag_wt_worker.uya src/agent/ag_worktree.uya src/agent/ag_bg_notes.uya src/agent/ag_interactive_tasks.uya src/agent/ag_tui_sessions.uya src/agent/ag_tabs.uya src/agent/ag_tabs_pty.uya src/agent/ag_user.uya src/agent/ag_plan_pump.uya src/agent/ag_tui_replay.uya src/agent/ag_pm.uya src/agent/ag_memory_tui.uya src/agent/compact.uya src/agent/deleg_paths.uya src/agent/deleg.uya src/agent/deleg_tui.uya src/agent/deleg_persist.uya src/agent/deleg_tokens.uya src/agent/goal.uya src/agent/rsi.uya src/agent/instr.uya src/agent/plan.uya src/agent/prompt.uya src/agent/skill.uya src/agent/todo.uya src/agent/workflow.uya src/agent/ag_sweep.uya src/agent/par_cap.uya \
       src/pm/pm_repo.uya src/pm/pm_store.uya src/pm/pm_ingest.uya src/pm/pm_seed.uya src/pm/pm_digest.uya \
       src/vcs/gitx.uya src/vcs/worktreex.uya src/vcs/wtworker.uya src/vcs/wtproc.uya src/vcs/wtreclaim.uya src/vcs/tmpsweep.uya \
       src/web/dshauth.uya src/web/dshget.uya src/web/webui.uya src/web/wsess.uya src/web/dwhchild.uya src/web/dwhmodel.uya src/web/dwhschema.uya src/web/dwhset.uya src/web/whost.uya src/web/websrv.uya src/web/webhttp.uya src/web/webpump.uya \
       src/media/clipx.uya src/media/clipw.uya src/media/clipt.uya src/media/cliphelp.uya src/media/clipwin.uya src/media/clip.uya src/media/imgx.uya src/media/imgz.uya src/media/clipkind.uya \
       src/term/tui/mp4svg.uya src/term/tui/mp4.uya \
       src/selftest/selftest.uya src/selftest/shellselftest.uya src/selftest/sigselftest.uya src/selftest/tuiselftest.uya src/selftest/st_par_cap.uya src/selftest/st_resprobe.uya \
       src/selftest/st_async_rt.uya src/selftest/st_async_io.uya src/selftest/st_async_keys.uya src/selftest/st_async_net.uya src/selftest/st_async_turn.uya src/selftest/st_async_conc.uya src/selftest/st_mem_leak.uya src/selftest/st_core.uya src/selftest/st_mock_server.uya src/selftest/st_round_driver.uya src/selftest/st_turn_retry.uya src/selftest/st_bg_notify.uya src/selftest/st_bg_wake.uya src/selftest/st_resume_auto.uya src/selftest/st_turn_nudge.uya src/selftest/st_tty_sse.uya src/selftest/st_imgwire.uya src/selftest/st_sessions.uya src/selftest/st_read_window.uya src/selftest/st_read_bin.uya src/selftest/st_view_watch.uya src/selftest/tuis_watch_since.uya src/selftest/st_live_cfg.uya src/selftest/st_responses.uya src/selftest/st_anthropic.uya src/selftest/st_stats_ctx.uya src/selftest/st_deleg_usage.uya src/selftest/st_deleg_paths.uya src/selftest/st_deleg_inbox.uya src/selftest/st_prune_report.uya src/selftest/st_ctxfit.uya src/selftest/st_prompt_budget.uya src/selftest/st_title.uya src/selftest/st_tasks_ws.uya src/selftest/st_model_switch.uya src/selftest/st_workspace_own.uya src/selftest/st_vision.uya src/selftest/st_goal_worktree.uya src/selftest/st_sweep.uya src/selftest/st_goal_sess.uya src/selftest/st_goal_idle.uya src/selftest/st_goal.uya src/selftest/st_rsi.uya src/selftest/st_todo_resume.uya src/selftest/st_mode_resume.uya src/selftest/st_cstrz.uya src/selftest/st_pm.uya src/selftest/st_pm2.uya src/selftest/st_mcp.uya \
       src/selftest/st_sess_compact.uya src/selftest/st_sess_prefix.uya \
       src/selftest/st_sess_clamp_resume.uya \
       src/selftest/st_sess_clamp_auto.uya \
       src/selftest/st_wt_worker.uya \
       src/selftest/st_wt_reclaim.uya \
       src/selftest/st_redact_bgn.uya \
       src/selftest/tuis_core.uya src/selftest/tuis_title_pty.uya src/selftest/tuis_exit_cmd.uya src/selftest/tuis_diff_scroll.uya src/selftest/tuis_title_ask.uya src/selftest/tuis_sessions_big.uya src/selftest/tuis_tail.uya src/selftest/tuis_tabs.uya src/selftest/tuis_pane.uya src/selftest/tuis_user.uya src/selftest/tuis_panein.uya src/selftest/tuis_ptytab.uya src/selftest/tuis_marquee_row.uya src/selftest/tuis_sel.uya src/selftest/tuis_mem.uya src/selftest/tuis_mem_menu.uya src/selftest/tuis_queue.uya src/selftest/tuis_frame_audit.uya src/selftest/tuis_bad_bytes.uya src/selftest/tuis_input_wrap.uya src/selftest/tuis_imgchip.uya src/selftest/tuis_pane_scroll.uya src/selftest/emu_vt.uya \
       src/selftest/tuis_overlay_wheel.uya \
       src/selftest/tuis_overlay_budget.uya \
       src/selftest/tuis_hint_caret.uya \
       src/selftest/tuis_inforow.uya \
       src/selftest/tuis_selfheal.uya \
       src/selftest/st_deleg_detach.uya \
       src/selftest/st_web.uya src/selftest/st_web_childcfg.uya src/selftest/st_web_live.uya src/selftest/st_web_logpath.uya src/selftest/st_tls_pin.uya src/selftest/st_tls_ca.uya src/selftest/st_redact.uya src/selftest/st_redact_deleg.uya src/selftest/st_redact_jobs.uya src/selftest/st_redact_log.uya src/selftest/st_redact_egress.uya \
       src/selftest/st_dns.uya src/selftest/st_proxy.uya \
       src/selftest/st_clip.uya src/selftest/st_wire.uya src/selftest/tuis_ui_port.uya src/selftest/tuis_events.uya \
       src/selftest/st_version.uya src/selftest/st_mp4.uya \
       src/selftest/st_web_dshget.uya src/selftest/tuis_ov_utf8.uya \
       src/selftest/st_web_eventspath.uya \
       src/diff/model.uya src/diff/gitcmd.uya src/diff/rows.uya src/diff/view.uya src/diff/render.uya
# clip-x11 的 INCR / TARGETS 回退自测分片（挂在 st_clip.uya 的 clipx_round 里）
SRC += src/selftest/st_clip_incr.uya
# P202：DSH 默认模型的 maxTokens 不泄漏到 env 覆盖后的模型
SRC += src/selftest/st_maxtokens.uya
# P260：端点硬拒超大 max_tokens 时自动降上限重发
SRC += src/selftest/st_maxout.uya
OUT := build/uya-agent

BASE ?= https://api.deepseek.com/v1
PIN  ?=
TASK ?= 创建 hello.uya，编译并运行它

# 编译器按 UYA_ROOT 找标准库，按 UYA_SPLIT_C_DIR 放多文件 C 缓存
export UYA_ROOT
export UYA_SPLIT_C_DIR := $(CURDIR)/build/uyacache

# RSI 出厂默认**关**（`g_cfg_rsi_default`）。离线/自测类目标仍整份钉成
# `UYA_AGENT_RSI=0`：挡的是调用者 shell 继承来的 `UYA_AGENT_RSI=1`，让
# `--selftest` 与离线目标拿到确定初值（`env -i` 那批目标环境被清空，
# 这条 export 传不进去）。`make rsi` 在 CLI 上给 `--rsi`（cli 压过 env）；
# `e2e-rsi` 用 `env -u UYA_AGENT_RSI` 验默认关与各条显式开关腿。
export UYA_AGENT_RSI := 0

# 行宽豁免：一条 .PHONY 就是一张全仓目标清单，拆行反而看不清哪条丢了
.PHONY: all check wire-schema wire-probe wire-probe-real dsh-web-check dsh-settings-check print-src print-cflags build link-audit selftest codegen-audit doc-audit lint-size lint-size-all doc-cover macos macos-arm64 macos-check ui-audit probe e2e e2e-config e2e-exec e2e-accept-nudge e2e-accept-note e2e-retry e2e-version e2e-user-agent e2e-opencode-free e2e-config-flags e2e-title e2e-title-cmd e2e-title-auto e2e-mouse e2e-api e2e-anthropic e2e-steps e2e-maxtokens e2e-permission e2e-sandbox e2e-tasks e2e-tasks-resume e2e-goal e2e-rsi e2e-memory e2e-memory-live e2e-sessions e2e-resume-big e2e-diff e2e-ws e2e-mode-restore e2e-model e2e-model-save e2e-model-route e2e-model-switch e2e-provider e2e-provider-config e2e-completion e2e-ctxwindow e2e-inputimage e2e-worktree e2e-watch e2e-watch-pick e2e-sub-esc e2e-sub-detach e2e-dsh e2e-portable e2e-proxy p30-check tui-demo tui-selftest web-selftest sess-selftest diff-selftest model-selftest panel-selftest clean shell-selftest pm-selftest mcp-selftest proxy-selftest notify-selftest windows win-check mp4-check rsi rsi-selftest install uninstall

all: build

# 打印源文件清单（一行，空格分隔）。给「不走 make 的手工编译」和脚手架用：
#   CFLAGS="$(make -s print-cflags)" uya build $(make -s print-src) -o build/uya-agent
# 清单只在这一个地方维护（SRC），别在 README / 脚本里手抄。
print-src:
	@echo $(SRC)

# 打印本仓需要的宿主 CFLAGS（driver 默认档位 + 原型头的 -include）。手工编译时按上面
# 那条命令行带上；少了它，GCC 14+ 会把隐式函数声明当错误（踩坑 131）。
print-cflags:
	@echo $(AGENT_CFLAGS)

check:
	@mkdir -p build
	$(UYA) check $(SRC)

# ---- `build` 的两处修复：① 增量 stamp；② 并发等待锁 ----
#
# ① 空跑也全量重编（缺陷）：`build` 在 .PHONY 清单里（:216），源码一个字节没改时
#    `make build` 仍每次真的起一遍编译器 —— 实测空跑两次 41.6s / 42.5s；全仓七十来
#    个目标（selftest、e2e-model-route 等几乎全部 e2e 腿）都以它为前置，每条腿白付
#    这 40s。改法：编译成功后把 mtime 记进 stamp（$(BUILD_STAMP)），下次进来先
#    `find $(BUILD_DEPS) -newer $(BUILD_STAMP) -print -quit` 判「要不要重编」：
#    命中即编，没命中亚秒返回。刻意**不**把 $(SRC) 展开成几千条 prerequisites ——
#    make 解析贵，且 SRC 清单漏列的文件反而兜不住；按目录起点扫是保守超集。
#    口径：宁可保守（多编）也别漏 —— 漏 = 拿旧产物给 e2e 当判据，比慢 40s 严重。
#    ⚠ stamp 的扫描集必须覆盖**编译器可执行文件与标准库**（uya/bin/ 里启动器真正
#    exec 的 uya-real、uya/stdlib/，即 $(UYA)/$(UYA_ROOT) 的默认指向）：生成 .c /
#    uya_*.h 的形状由 codegen 决定，换编译器、动 stdlib 时 .uya 一个没变，产物也
#    必须跟着变 —— 只盯源码会一直复用旧编译器编出的旧产物，而这正是 README §3
#    「make UYA=… 换编译器」要撞的场景。目录 mtime 兜「原地替换」；
#    $(BUILD_STAMP).cfg 里的档位指纹（编译器/根/重试脚本路径 + CFLAGS/LDFLAGS/
#    STATIC/jobs）兜「换了个路径」—— 后者 mtime 根本看不见。
#    ⚠ 其余保守边界：src 全树任一变动（含 src/cshim/*.h 原型头、SRC 之外的文件）
#    触发重编；**删除**源文件会动目录 mtime，同样触发；Makefile 自己触发（SRC 清单
#    改了也逃不掉）；find 自身失败（某起点不存在）按「需要重编」算，绝不跳过。
#    强制重编出口：`make build FORCE=1`；或既有 `make clean`（文件末尾，整个 build/
#    连 stamp / 锁一起删）。
#
# ② 并发互杀（缺陷）：编译器对 UYA_SPLIT_C_DIR（:213 导出为 build/uyacache）持一把
#    **排他锁**，第二个进程直接失败 —— 实测同一棵树两条字面 `make e2e-model-route`
#    并发 ⇒ 一绿一红，红的那条死在前置上、0 条 VERDICT、recipe 一字节没执行：
#      错误：多文件 C 输出目录 '…/build/uyacache' 正在被另一编译进程使用
#    改法：编译步先抢 $(BUILD_LOCK) 这把**等待型** flock —— 第二条排队等第一条编完，
#    等到后多半直接命中 ① 的「已是最新」；拿不到锁**绝不静默跳过编译**（否则 e2e
#    拿旧二进制跑判据）；超时（$(BUILD_LOCK_WAIT)s）报明确错误 + 可行动提示。
#    ⚠ 为什么**不能**把这个锁错误塞给 scripts/uya_build_retry.sh 重试：那个脚本的
#    重试判据是「生成物 .c / uya_*.h 的行列错、或末尾缺换行」，动作是 **rm -rf 整个
#    缓存目录**（见其头注释「为什么整目录清」）。锁错误的语义是「**别人正在编译**」，
#    不是「生成物坏了」，而两种失败的日志形状重叠（锁错误原文里就带 …/uyacache/…
#    路径）—— 一旦误判，就会把**另一条正在编译的腿的缓存**整个清掉：一条腿的预期
#    失败升级成给别人使坏。正解是本步用 flock 串行化，锁错误根本不再发生。
#    ⚠ 锁文件放 build/ 下：与 uyacache 同一棵树，`make clean` 一并带走，换机器/挪
#    仓不留残锁。用 fd 语义（`exec 9>` + flock），**不用**编译器那种「建目录当锁」
#    —— 那种被 kill -9 / 断电后留残，要人手工自救；flock 在进程退出时由内核释放。
#    起编译子进程时 `9>&-` 关掉继承的锁 fd，防 uya 的遗留子进程把锁拖到 recipe 后。

BUILD_STAMP := build/.build-stamp
BUILD_LOCK  := build/.build.lock
# 等锁上限：全量重编约 42s（实测），最坏再叠 uya_build_retry 清缓存重试（共 4 次
# ≈ 170s）；900s 还在等只能是持锁者挂死 —— 报错带提示，好过无限等。
BUILD_LOCK_WAIT ?= 900
# find 的起点（目录整扫 = 保守超集，判据口径见上）。带上 $(UYA)/$(UYA_ROOT) 当前
# 指向：默认与 uya/ 重叠（多扫一遍，代价可忽略），被覆盖成仓外路径时才显出作用。
BUILD_DEPS := src uya Makefile $(UYA) $(UYA_ROOT) scripts/uya_build_retry.sh

build:
	@mkdir -p build
	@conf='UYA=$(UYA) UYA_ROOT=$(UYA_ROOT) RETRY=$(UYA_RETRY)'; \
	conf="$$conf CFLAGS=$(AGENT_CFLAGS) LDFLAGS=$(AGENT_LDFLAGS)"; \
	conf="$$conf JOBS=$(UYA_JOBS_ARG) STATIC=$(STATIC)"; \
	exec 9>"$(BUILD_LOCK)" || { echo "build: 打不开锁文件 $(BUILD_LOCK)"; exit 1; }; \
	if ! command -v flock >/dev/null 2>&1; then \
		echo "build: 找不到 flock（util-linux），无法给编译步加等待锁；拒绝裸跑"; exit 1; \
	fi; \
	if ! flock -w $(BUILD_LOCK_WAIT) 9; then \
		echo "build: 等编译锁 $(BUILD_LOCK) 超过 $(BUILD_LOCK_WAIT)s，放弃"; \
		echo "  持锁的 make 要么还在编译（全量约 42s，最坏叠重试），要么挂死了。"; \
		echo "  排查：fuser -v $(BUILD_LOCK) 看谁持锁；确认没有编译在跑后直接重跑。"; \
		echo "  锁是 flock 的 fd 语义，进程退出自动释放，不用手工删锁文件。"; \
		exit 1; \
	fi; \
	if [ -n "$(FORCE)" ]; then need=1; why='FORCE=1'; \
	elif [ ! -f $(OUT) ] || [ ! -f $(BUILD_STAMP) ]; then \
		need=1; why='产物或 stamp 缺失（首次 / clean 后）'; \
	elif [ "$$conf" != "$$(cat $(BUILD_STAMP).cfg 2>/dev/null)" ]; then \
		need=1; why='编译档位指纹变了'; \
	else \
		newer=$$(find $(BUILD_DEPS) -newer $(BUILD_STAMP) -print -quit 2>/dev/null); \
		if [ $$? -ne 0 ]; then need=1; why='依赖扫描失败（保守重编）'; \
		elif [ -n "$$newer" ]; then need=1; why="有更新的依赖: $$newer"; \
		else need=; fi; \
	fi; \
	if [ -n "$$need" ]; then \
		echo "build: 重编（$$why）"; \
		CFLAGS="$(AGENT_CFLAGS)" LDFLAGS="$(AGENT_LDFLAGS)" \
			$(UYA_RETRY) "$(CURDIR)/build/uyacache" build/build.log 4 -- \
			$(UYA) build $(UYA_JOBS_ARG) $(SRC) -o $(OUT) 9>&- || exit 1; \
		touch $(BUILD_STAMP); \
		printf '%s\n' "$$conf" > $(BUILD_STAMP).cfg; \
	else \
		echo "build: 无变化，跳过重编（stamp $(BUILD_STAMP)）"; \
	fi
ifeq ($(STATIC),1)
	@$(MAKE) --no-print-directory link-audit
endif

# Windows 交叉编译（**不需要 Windows 机器**，也不需要装 MinGW）。
#
# 用 **单 TU**（`--no-split-c`）而不是 split-C，原因只有一个但很硬：
# 生成物 `uya_part1_types.h` 在 Windows 目标下**带定义**（`uya_windows_syscall` 那一整套
# Win32 桥、以及 `chdir` / `fork` / `stat` / `getpid` 这些 POSIX 垫片），而 split-C 的
# **每一个 .c 都 include 它** ⇒ 200 多个 TU 各定义一份，链接期 lld-link 报一屏
# `duplicate symbol: chdir`。zig 的 COFF 链接器又不认 `--allow-multiple-definition`，
# 所以只能从生成方式上避开。代价是编一个大文件（35 MB），可接受。
#
# 生成后要修两处（**都不碰源码、不碰编译器**）：
#   1) `_rotr64` 与 MinGW 的 <stdlib.h> 撞名：std 的 tls/crypto/sha384 自己定义了
#      `_rotr64(u64,u32)`，MinGW 声明的是 `_rotr64(u64,int)` —— 同一个 TU 里两个原型，
#      clang 报 conflicting types。把生成物里的这个符号改个名即可。
#   2) 一处全局初始化顺序：`g_rtio_abort_frame_i`（接口值）排在它要装箱的
#      `g_rtio_abort_frame` 之前，C 里那是「用还没初始化的对象取地址」，clang 报
#      undeclared identifier。把两行交换即可（**只动生成物**）。
#   3) 有符号左移溢出：codegen 把 `u64` 常量拆成高低两半时写成
#      `((int64_t)(uint32_t)HI << 32)`，HI >= 0x80000000 就是**有符号左移溢出**
#      （C 里的未定义行为）。宿主 GCC 不插桩所以一直没暴露，而 zig cc（clang）默认
#      开 UBSan ⇒ 真机上**启动即 panic**
#      （实测 `left shift of 3421674724 by 32 places cannot be represented in
#      type 'int64_t'`）。把 `(int64_t)` 换成 `(uint64_t)` 即可：值相同、无 UB。
#   4) 服务端 socket 缺 case：桥里没有 `bind`(49) / `listen`(50) / `accept`(43) /
#      `getsockname`(51) / `getpeername`(52) / `shutdown`(48)，全落到 `return -38`
#      （ENOSYS）⇒ 任何**监听端口**的东西都起不来（离线自测的 mock LLM、`--web`、
#      `--dsh-web`）。真机上第一行就是 `selftest: bind() failed`。
#   5) `nanosleep` 的 ABI：桥把它当成 `(sec, nsec)` 两个整数，而 Linux 侧传的是
#      **两个 `TimeSpec*` 指针** ⇒ 一个堆地址被当成秒数乘 1000，`Sleep()` 一个天文
#      数字 ⇒ 进程**静默挂死**（实测：自测停在 `async-rt` 之前，无 panic、无输出）。
#   6) `gettimeofday` 的 ABI：桥把第二参（timezone）当成 usec 输出位，而调用点传 null
#      ⇒ `tv_usec` 永远不写 ⇒ `ua_now_ms()` 精度退化成 **1000ms**。实测后果：自测里
#      「三次 40ms 的 sleep 落在 100–1200ms」与「取消 ≤400ms 收口」双双红。
#   7) 非阻塞语义：`uya_windows_read` 直接 `_read`（Windows 管道没有真正的
#      O_NONBLOCK）⇒ 空管道读**永久阻塞**；`uya_windows_poll` 对非 socket fd
#      **无条件报就绪** ⇒ EAGAIN 重试循环空转。实测：自测跑到 `async-io` 的
#      「空管道读必须报 deadline」就永久挂住。
#
# 为什么需要 `-include src/cshim/win32_agent.h`：Uya 的 `extern "libc" fn` **不生成
# C 原型**，而 zig cc（clang）在 C99 下把未声明调用当**错误**（宿主 GCC 只当警告）。
#
# ⚠ `-target` 必须挂在 **CC** 上而不是只放 CFLAGS：生成的链接行不含 CFLAGS，
# 否则 zig cc 会按宿主 Linux 去找 `-lws2_32`。
windows:
	@mkdir -p build/win/single
	@echo "== windows 1/3：生成单 TU C 目标（TARGET_OS=windows）"
	@rm -f build/win/single/agent.c
	@TARGET_OS=windows TARGET_ARCH=x86_64 TARGET_TRIPLE=x86_64-windows-gnu \
		$(WIN_UYA) build --no-split-c --c99 $(SRC) \
		-o build/win/single/agent.c > build/win/gen.log 2>&1 || { \
			echo "windows: 生成失败（完整日志 build/win/gen.log）："; \
			tail -20 build/win/gen.log; exit 1; }
	@echo "== windows 2/3：修生成物（_rotr64 撞名 + 一处初始化顺序）"
	@sed -i 's/\b_rotr64\b/uya_agent_rotr64/g' build/win/single/agent.c
	@python3 testdata/win_fix_init_order.py build/win/single/agent.c
	@python3 testdata/win_fix_shift_ub.py build/win/single/agent.c
	@python3 testdata/win_fix_socket_srv.py build/win/single/agent.c
	@python3 testdata/win_fix_nanosleep.py build/win/single/agent.c
	@python3 testdata/win_fix_gettimeofday.py build/win/single/agent.c
	@python3 testdata/win_fix_nonblock.py build/win/single/agent.c
	@python3 testdata/win_fix_winsock_macro.py build/win/single/agent.c
	@echo "== windows 3/3：zig cc 交叉编译（$(WIN_CC)）"
	@$(WIN_CC) $(WIN_CFLAGS) -include $(WIN_INC) \
		build/win/single/agent.c src/cshim/win32_agent.c \
		-o $(WIN_OUT) $(WIN_LDFLAGS) > build/win/cc.log 2>&1 || { \
			echo "windows: 编译失败（完整日志 build/win/cc.log）："; \
			grep -E 'error:' build/win/cc.log | head -20; exit 1; }
	@echo "windows: 产物 $(WIN_OUT)"
	@ls -l $(WIN_OUT)
	@file $(WIN_OUT)

# Windows 产物的**形状**判据（不需要 Windows 机器）：PE32+、x86-64、控制台子系统。
# 真机行为（编码 / 按键 / 剪贴板 / 退出码）在 dockur/windows 的 win10 客户机里验，
# 见 testdata/win_guest_verify.sh。
win-check:
	@if [ ! -f $(WIN_OUT) ]; then echo "win-check: 先 make windows"; exit 1; fi; \
	if ! file $(WIN_OUT) | grep -q 'PE32+'; then \
		echo "win-check: 不是 PE32+"; file $(WIN_OUT); exit 1; fi; \
	if ! file $(WIN_OUT) | grep -q 'x86-64'; then \
		echo "win-check: 不是 x86-64"; file $(WIN_OUT); exit 1; fi; \
	if ! file $(WIN_OUT) | grep -q 'console'; then \
		echo "win-check: 不是控制台子系统"; file $(WIN_OUT); exit 1; fi; \
	echo "win-check: 通过（PE32+ x86-64 控制台程序）"

# ---- macOS 交叉编译（`make macos`）----
# 在 Linux 宿主上用 zig cc 造出能在 **x86_64 macOS** 上跑的 Mach-O。与 windows 那路
# 的差别：
# ① Darwin 没有静态 libc，`-static` 不可用 → 这条 recipe 直接给 LDFLAGS=""（不跟
#    STATIC 变量走），产物动态链接 /usr/lib/libSystem.B.dylib；
# ② 生成物有三处要后处理 —— Mach-O 符号下划线前缀、u64 常量拆半的有符号左移 UB、
#    Darwin SDK 与生成物同名 tag（timeval / sigaction …）撞车 + ELF 弱引用钩子在
#    Mach-O 上变成 undefined symbol。三者都收在 testdata/macos/zig-darwin-cc.sh 里、
#    随每次 cc 调用生效，所以这里不必像 windows 那样另开「生成 → 修 → 单 TU 编译」三段
#    流水线；
# ③ 关掉 UBSan：zig cc（clang）在 -O0 给 C 代码插 `-fsanitize=undefined`，Linux 这边
#    的 GCC -O0 不插。于是同一份有 UB 的 codegen 产物在 macOS 上会**运行期 abort**
#    （实测 readdir 返回的 dirent 指针在 Darwin 上只有 4 字节对齐，成员访问直接 panic）。
#    宿主档位是 -O0 调试构建，这里对齐 Linux：显式 -fno-sanitize=undefined。
# ④ `-target` 必须是 `x86_64-macos`：zig 0.16 的 target query 不认
#    `x86_64-apple-darwin`（报 UnknownOperatingSystem）。
# ⑤ 主线程栈要 64 MB（`-Wl,-stack_size`）：自测里还有几处 MB 级的按值对象
#    （`struct EmuGrid` 的 100000 格 emu 屏 ≈ 2.8 MB/个，一轮里同时活着的叠起来
#    就过 8 MB）。Linux 侧同款门槛 —— 默认 `ulimit -s 8192` 跑 web/tui 组是
#    `rc=139`，开发机一直是 `ulimit -s 65536`。macOS 主线程栈被 dyld 固定在 8 MB
#    且 `ulimit -s` 改不动它，所以只能链接时声明：LC_MAIN.stacksize = 0x4000000。
#    （`struct WebTable` 那 22 MB 已改为堆上分配，见 src/web/websrv.uya。）
# ⑥ 两档 arch：`MACOS_ARCH=x86_64`（默认）或 `arm64`。三种拼法只在这一处归一 ——
#    zig 的 triple 里 arm64 叫 `aarch64-macos`，`file` 把产物认作 `arm64`，uya 的
#    TARGET_ARCH 收 `arm64`（实测写 `aarch64` 也认）。命令行里就写 `arm64`。
#    缓存目录**必须按 arch 分**：两个 arch 的 struct 布局与函数签名大多一致，混进来
#    的 .o 在链接期一声不响，跑到运行期才炸。产物名也分开（默认档沿用
#    `build/macos/uya-agent`，别的档加后缀）。
#    arm64 档目前只有「编译 + 形状」证据：本机是 x86_64 宿主，dockur/macos 那种
#    QEMU 客户机起不了 arm64 macOS（要 Apple Silicon 上的 Virtualization.framework），
#    真机跑法与没验到的部分见 testdata/macos/README.md §6。
MACOS_ARCH    ?= x86_64
ifeq ($(filter $(MACOS_ARCH),x86_64 arm64),)
$(error MACOS_ARCH 只认 x86_64 或 arm64（zig triple 里的 aarch64 在这里写 arm64）)
endif
ifeq ($(MACOS_ARCH),x86_64)
MACOS_TRIPLE  ?= x86_64-macos
MACOS_OUT     := build/macos/uya-agent
else
MACOS_TRIPLE  ?= aarch64-macos
MACOS_OUT     := build/macos/uya-agent-arm64
endif
MACOS_CC      := $(CURDIR)/testdata/macos/zig-darwin-cc.sh
MACOS_CACHE   := $(CURDIR)/build/macos/uyacache-$(MACOS_ARCH)
MACOS_CFLAGS  := $(AGENT_CFLAGS) -fno-sanitize=undefined
MACOS_STACK   := 0x4000000
MACOS_LDFLAGS := -Wl,-stack_size,$(MACOS_STACK)

macos:
	@mkdir -p build/macos
	@CFLAGS="$(MACOS_CFLAGS)" LDFLAGS="$(MACOS_LDFLAGS)" UYA_SPLIT_C_DIR="$(MACOS_CACHE)" \
		HOST_OS=macos TARGET_OS=macos HOST_ARCH=$(MACOS_ARCH) TARGET_ARCH=$(MACOS_ARCH) \
		TARGET_TRIPLE="$(MACOS_TRIPLE)" ZIG="$(ZIG)" \
		CC_DRIVER="$(MACOS_CC)" \
		$(UYA_RETRY) "$(MACOS_CACHE)" build/macos/build-$(MACOS_ARCH).log 6 -- \
		$(UYA) build $(UYA_JOBS_ARG) $(SRC) -o $(MACOS_OUT) \
		|| { echo "macos: 构建失败（日志 build/macos/build-$(MACOS_ARCH).log）："; \
			grep -E 'error:' build/macos/build-$(MACOS_ARCH).log | head -20; exit 1; }
	@echo "macos: 产物 $(MACOS_OUT)（$(MACOS_ARCH)）"
	@ls -l $(MACOS_OUT)
	@file $(MACOS_OUT)

# arm64 一步到位：编译 + 形状检查。**不含**真机跑（要 Apple Silicon 的 macOS）。
macos-arm64:
	@$(MAKE) --no-print-directory macos macos-check MACOS_ARCH=arm64

# macOS 产物的**形状**判据（不需要 macOS 机器）：Mach-O 64 位可执行文件、arch 与
# `MACOS_ARCH` 一致、且只依赖 libSystem —— Darwin 的动态链接是规矩，不是缺陷（那边
# 没有 libc.a 可静链）；再加上 LC_MAIN.stacksize ≥ 64 MB：这条挡的是
# 「-Wl,-stack_size 没传下去」—— 少了它产物照样能起，只是自测跑到 web/tui 组就
# SIGSEGV，和在 Linux 上忘了 `ulimit -s 65536` 一模一样，而那种崩法在 macOS 上不留
# crash report（见 testdata/macos/README.md §5）。
# 真机行为（TUI 渲染 / 按键 / 自检）在 dockur/macos 的 macOS 15 客户机里验（那台是
# x86_64，所以只有默认档有真机证据），见 testdata/macos/README.md。
macos-check:
	@if [ ! -f $(MACOS_OUT) ]; then echo "macos-check: 先 make macos"; exit 1; fi; \
	if ! file $(MACOS_OUT) | grep -q 'Mach-O 64-bit $(MACOS_ARCH)'; then \
		echo "macos-check: 不是 Mach-O 64 位 $(MACOS_ARCH)"; \
		file $(MACOS_OUT); exit 1; fi; \
	if ! file $(MACOS_OUT) | grep -q 'executable'; then \
		echo "macos-check: 不是可执行文件"; file $(MACOS_OUT); exit 1; fi; \
	if ! strings $(MACOS_OUT) | grep -q '/usr/lib/libSystem\.B\.dylib'; then \
		echo "macos-check: 没有链接 libSystem"; exit 1; fi; \
	if ! python3 testdata/macos/macho_stack.py $(MACOS_OUT) $(MACOS_STACK); then \
		echo "macos-check: 主线程栈没到 $(MACOS_STACK)"; exit 1; fi; \
	echo "macos-check: 通过（Mach-O 64 位 $(MACOS_ARCH)，libSystem，栈 $(MACOS_STACK)）"

# 静态链接审计：产物必须**没有** PT_INTERP、没有 NEEDED 项。两条都走 readelf 的
# 结构性 token（`INTERP` / `(NEEDED)`），不解析本机化后的散文（中文环境下 readelf
# 会把「There is no dynamic section」翻掉，但类型名不翻）—— 踩坑 90 的对照实验就
# 靠它，写错了要能当场红。`file` 那行的「statically linked」同样本机化，不采用。
# build 末尾会自己调一次（STATIC=1 时），于是 **build 绿就等于真静态**：这条断言
# 挡的是「LDFLAGS 没传下去」这一路（换了编译器、有人把那条命令前缀挪走、generated
# Makefile 的链接行变了），那几种情况产物会悄悄退回动态而构建全程无异常。
link-audit:
	@if [ "$(STATIC)" != "1" ]; then echo "link-audit: 跳过（STATIC=$(STATIC)，显式要的动态链接）"; exit 0; fi; \
	if [ ! -f $(OUT) ]; then echo "link-audit: $(OUT) 不存在，先 make build"; exit 1; fi; \
	interp=$$(readelf -lW $(OUT) 2>/dev/null | grep -c "INTERP" || true); \
	if [ "$$interp" != "0" ]; then \
		echo "link-audit: 产物有 PT_INTERP（= 动态链接，STATIC=0？）"; \
		readelf -lW $(OUT) | grep "INTERP"; exit 1; \
	fi; \
	needed=$$(readelf -dW $(OUT) 2>/dev/null | grep -c "(NEEDED)" || true); \
	if [ "$$needed" != "0" ]; then \
		echo "link-audit: 产物有 NEEDED 项（= 依赖共享库）"; \
		readelf -dW $(OUT) | grep "(NEEDED)"; exit 1; \
	fi; \
	echo "link-audit: 通过（无 PT_INTERP、无 NEEDED，真静态）"

# 代码生成审计：uya 0.10 把 `&"字面量"[a:b]` 传给 `*const byte` 形参时会生成
# 「切片描述符（{ptr,len} 结构体）地址 → char*」的强转 —— sys_write 于是把描述符里
# 那 8 字节指针的前几字节写到终端，屏幕上就是乱码（实测提示符前挂 `\xb9x\xe0gi`）。
# 构建产物里再出现这种形状就直接失败，防止再写回去。
# 扫的是**真生成物**：split-C 逐文件的 `build/uyacache/src/**/*.c`，加上缓存目录顶层
# 的 `*.c`（单 TU `--no-split-c` 就落在顶层）。扫描根**不存在必须红**——这条审计曾经
# 扫 `build/uyacache/uya-agent`（该条目根本不存在），grep 恒定 No such file 又被
# `2>/dev/null || true` 吞掉，于是常年空转（与踩坑 94 同族：全绿只覆盖被断言过的东西）。
CG_ROOT := $(CURDIR)/build/uyacache
CG_SLICE := const char \*)(&(struct uya_slice_uint8_t)

codegen-audit: build
	@files=$$({ [ -d $(CG_ROOT)/src ] && find $(CG_ROOT)/src -name '*.c'; \
		[ -d $(CG_ROOT) ] && find $(CG_ROOT) -maxdepth 1 -name '*.c'; }); \
	if [ -z "$$files" ]; then \
		echo "codegen-audit: 扫描根不存在（$(CG_ROOT)/src 与 $(CG_ROOT)/*.c 均无）"; \
		echo "codegen-audit: 生成物没落盘或路径漂移，先 make build，不许静默通过"; \
		exit 1; \
	fi; \
	nf=$$(echo "$$files" | wc -l); nl=$$(cat $$files | wc -l); \
	bad=$$(grep -n "$(CG_SLICE)" $$files); rc=$$?; \
	if [ $$rc -gt 1 ]; then echo "codegen-audit: grep 失败 rc=$$rc"; exit 1; fi; \
	if [ -n "$$bad" ]; then \
		echo "codegen-audit: 发现「切片描述符强转成字节指针」（输出会乱码）："; \
		echo "$$bad"; \
		exit 1; \
	fi; \
	echo "codegen-audit: 通过（扫了 $$nf 个生成 .c / $$nl 行，无切片描述符强转）"

# 文档覆盖审计（CODING.md §2 / §3 的可执行版本）：文件头必须有「本文件 / 不变量 / 依赖 /
# 命名」四行、第 1 行的路径必须与文件实际位置一致，且**每个 fn / export fn 的紧邻上方要有
# `//` 注释**。为什么单开一条：这两件事**没有任何测试看得见** —— 漏一行头注释、少一句函数
# 注释，build / selftest / link-audit / codegen-audit / doc-audit 全绿（与踩坑 94 同族：
# 「全绿」只覆盖被断言过的东西）。只读检查，不动文件。
doc-cover:
	@python3 testdata/doc_cover.py
	@echo "doc-cover: 完成"

# P80 界面后端接缝审计（`testdata/ui_audit.py`）。守的是**结构约束**，不是行为：
#   ① 最要命的一条 —— `&具体struct as &接口`（**能编译、能链接，运行期 SIGSEGV**：
#      codegen 不构造 {vtable, data} 对。实测退出码 139）。编译期与自测都看不见它，
#      只有跑到那条路径才炸；
#   ② 执行层直呼后端私有符号（`betui_` 等）= 绕过了端口，换后端又得改执行核；
#   ③ 端口层依赖执行核（`Config` / `agent_` / `g_sess`）= 后端换不动、也不能独立自测；
#   ④ `be_*.uya` 里的后端忘了写 `: UiBackend`（漏实现**方法**是编译期错误，
#      但整个 struct 忘了标注不报错）；
#   ⑤ 注册表 `g_reg` 槽位没填满（空槽 vtable = null，切过去即崩）。
# 六条判据的机器实现与防假绿对照见 CODING.md §1.4 与 DESIGN.md §11.9。
ui-audit:
	@python3 testdata/ui_audit.py

# P80：形状适配层（本仓日志 → DSH SessionEvent）的**外部** oracle。
# 为什么不能只靠 `selftest[wire-adapt]`：那一轮的断言都是**子串**判据，而「JSON 结构
# 坏掉」能完全绕过它们 —— 实测抓到过两种（`…"time":1{"role":…` 漏收尾引号、
# `"data":{{` 多花括号），两次都是子串全中、只有 schema 判红。
# 所以这条判据交给 **DSH 自己的 zod schema** 来判（我们适配出的东西必须是它认得的
# —— 这就是「不改 DSH 的 webui」的前提）。本机没装 DSH 时**跳过**（不是失败）。
wire-schema: build
	@python3 testdata/wire_schema_check.py

# P80：**阶段 0 探针** —— 「不改 DSH 的 webui 能不能当本仓的前端」这句可证伪的话。
# 它起一个最小宿主（只读服务 DSH 自己那份 dist + 复刻它的 `bootInjections()` +
# 最小 14 包 roster + `/api` 接本仓适配层的输出），再起 headless chromium 用 CDP
# 驱动到「消息渲染出来」，断言标题与正文（两条只可能来自我们的事件流）。
# 本机没装 DSH 或没有 chromium 时**跳过**（不是失败）—— 它在别的机器上也该能跑。
wire-probe:
	@python3 testdata/wire_probe_host.py --selftest-drive

# P80：**真日志**那一腿 —— 用产品适配层（web/wsess.uya）翻一份真的本仓 session.jsonl，
# 再走同一个探针。它与上一条的分工：上一条验「形状与最小面能起来」，这一条验
# 「**一整份真会话**能从头翻到尾并渲染出来」（含本仓那些 DSH 不认识的私有事件）。
# LOG 不给时自动挑 build/ 下第一份真有内容的 session.jsonl。
# P80：**产品侧**的端到端验收 —— 起 --dsh-web（产品二进制，不是 python 探针），
# 再用 headless chromium + CDP 驱动到「DSH 的界面里渲染出本仓会话的消息」。
# 这是本目标（基于 ui_backend 接入 DSH webui）在**产品**上的判据。
# 没装 DSH / 没 chromium 时跳过（退出 0）。
dsh-web-check: build
	@sh testdata/dsh_web_check.sh

# P88：设置页那一簇 RPC 的判据（`--dsh-web` 里「加提供方 / 改 / 删 / 凭据」那几条）。
# 与 `dsh-web-check` 的分工：那条走**真 chromium**（页面真的画出来了没有），这条走
# **RPC + 磁盘字节**（写进去的东西对不对）—— 一次写操作的失败模式往往只在后者可见
# （页面显示成功、文件没变，或者反过来）。
dsh-settings-check: build
	@python3 testdata/dsh_settings_probe.py --bin $(OUT)

wire-probe-real:
	@log="$(LOG)"; \
	if [ -z "$$log" ]; then \
		log=$$(find build -name session.jsonl -size +500c 2>/dev/null | head -1); \
	fi; \
	if [ -z "$$log" ]; then echo "wire-probe-real: 跳过 —— 找不到真会话日志（先跑 make selftest 生成一份）"; exit 0; fi; \
	echo "wire-probe-real: 用 $$log"; \
	python3 testdata/wire_probe_host.py --selftest-drive --real-log "$$log"

# 文档审计：仓库里不许留 Git 冲突标记（`<<<<<<<` / `=======` / `>>>>>>>`）。
# 来历见 §16 踩坑 94：一条合并残留的 `=======` 从 P53 那次合并（3e62301）
# 一直躺到 P56 —— 编译、自测、link-audit 全绿，**没有任何测试看得见它**，所以只能靠这条审计扫。
# 只扫文本（源码 / 文档 / 脚本 / Makefile），跳过 .git 与构建产物；行首锚定，
# 所以源码注释里的 `// ============` 这类分隔线不会误报。
doc-audit:
	@bad=$$(grep -rnE '^(<<<<<<<|=======|>>>>>>>)' \
		--include='*.uya' --include='*.md' --include='*.py' --include='*.sh' --include='*.yml' \
		--include='Makefile' --include='Makefile.*' \
		--exclude-dir=.git --exclude-dir=build --exclude-dir=__pycache__ \
		$(CURDIR) 2>/dev/null || true); \
	if [ -n "$$bad" ]; then \
		echo "doc-audit: 发现冲突标记（合并残留，必须删掉才准提交）："; \
		echo "$$bad"; \
		exit 1; \
	fi; \
	echo "doc-audit: 通过（没有冲突标记）"

# AGENTS.md 三条硬指标：文件 ≤2000 行 / 函数 ≤100 行 / 行宽 ≤80 字符。
# 判据与例外条款见 AGENTS.md；检查器是 scripts/lint_size.py（口径写死在那里）。
#   * `lint-size`     —— **评审门槛**：只看 `git diff` 新增的行 + 未跟踪的新文件。
#     改一行老代码不会因为那个函数本来就超长而红（历史存量不追，见 AGENTS.md）。
#   * `lint-size-all` —— 看存量：全量报，**退出码恒 0**（只用来量进度，不当场红）。
lint-size:
	@python3 scripts/lint_size.py --changed

lint-size-all:
	@python3 scripts/lint_size.py --all

# 函数表容量（0.10.1 里写死的 FUNCTION_TABLE_SIZE，无开关）：**绝对条数**上限，不是「本仓还能加 0 个」。
#   P53 实测：main 6756 声明通过、**+1 个空函数**就报「函数表容量不足」；
#   P54 实测（同一台机器、同一份 uya 0.10）：6792 声明通过，再 +6 个空函数仍通过，+8 个红
#   —— 也就是表容量在 6796 上下，而本仓当时余量约 4 个函数（各线合并后会变）。
#   要命的地方在于增量编译看不出来（缓存），只有 `rm -rf build` 重编才炸，报错点还落在标准库里。
#   变量与常量不占这个额度，只有函数占；整理手段见踩坑 87。
# ⇒ **0.10.3 已解除**：checker 的五张定长表改成通用动态哈希表（编译器提交 `fc577783`）。
#   本仓实测：90 文件树上净增 50 个函数 + `rm -rf build && make build` → 通过（静态链接审计通过）。
#   因此「净增函数按 0 处理」那条纪律作废。这段留下的用处只有一个：**换/降编译器时认得出症状**
#   （报错点落在标准库、`make check` 全绿、只有清缓存重编才炸）。
# 行宽豁免：`selftest` 是一整份全仓聚合清单，拆行反而看不清哪条丢了（同 .PHONY）
selftest: build codegen-audit doc-audit doc-cover ui-audit e2e-version e2e-user-agent e2e-opencode-free e2e-exec e2e-accept-nudge e2e-accept-note e2e-retry e2e-config-flags e2e-title e2e-title-cmd e2e-title-auto e2e-mouse e2e-api e2e-anthropic e2e-steps e2e-maxtokens e2e-permission e2e-sandbox e2e-tasks e2e-tasks-resume e2e-goal e2e-rsi e2e-memory e2e-memory-live e2e-sessions e2e-resume-big e2e-diff e2e-ws e2e-mode-restore e2e-model e2e-model-save e2e-model-route e2e-model-switch e2e-provider e2e-provider-config e2e-completion e2e-ctxwindow e2e-inputimage e2e-worktree e2e-portable e2e-dns e2e-proxy p30-check
	UYA_BIN=$(UYA) $(OUT) --selftest

# **快速档**：给 CI 与「只想确认没把地基踩塌」的人用。它不是全量的一个子集那么简单 ——
# 挑的是**每一条腿覆盖一个域、且都在 1 s 量级**的轮次（本机实测：TITLE 7ms / DIFF 62ms /
# TASKS 21ms / SHELL 211ms / PERM 125ms / GOAL 27ms / EMPTY 53ms / PM 29ms / PANEL 8ms /
# WS 41ms / PROXY 108ms / DNS 7ms / ASYNC 811ms / MCP 826ms / MODEL 1.0s / SESS 1.1s /
# TLS 0.98s）。
# 十八轮加起来的**测试时间约 11 s**；整体墙上时间 52 s，其中 42 s 是 `make build`
# （无改动的重建也是这个数 —— 编译器每次都把 `SRC` 里的文件重新烘一遍，不走增量）。
#
# 为什么必须有一条快档：`--selftest` 全量**两分钟还打不住**（CLIP 一轮 13.4 s —— 它要
# 等真剪贴板的探测超时；RETRY 7.8 s —— 要等退避窗口）。路人 clone 下来敲 `make selftest`
# 等两分钟没动静，体验上等同于「这仓没测过」；CI 更等不起。
#
# 为什么是「串一串 *_ONLY」而不是给 selftest.uya 加一个 FAST 开关：那一轮的分发是一个
# 700 行的函数（`selftest_main` 的顺序执行体），往里插一个分支就要动全仓最长的那个函数，
# 而这一步对**产品**没有任何价值 —— 它只是「跑哪些轮」的编排，本来就该在 Makefile 里。
# 代价是这份清单可能与 selftest.uya 的轮次表脱节；失败模式是**安全的**：某个 env 名字
# 写错时那一轮会落回全量（慢），而不是静默跳过（假绿）。
#
# 故意**不跑**的两轮（要全量请跑 `make selftest`）：
#   * CLIP —— 要真 X11 / 剪贴板，无头机器上本来就是跳过态，还慢 13 s；
#   * RETRY —— 要等退避窗口，改一行文档时它零信息量。
# NET 传输层重试那几条腿（n0..n5）也不在这里：它们要等退避，由 `make e2e-retry` 单独覆盖。
FAST_ROUNDS := TITLE DIFF TASKS SHELL SESS PANEL MODEL PM PERM GOAL RSI EMPTY \
               PROXY DNS MCP NOTIFY ASYNC WS TLS PROMBUDGET

selftest-fast: build codegen-audit doc-audit doc-cover ui-audit e2e-version
	@set -e; total=0; for r in $(FAST_ROUNDS); do \
		echo "== selftest-fast: $$r"; \
		if env UYA_SELFTEST_$${r}_ONLY=1 UYA_BIN=$(UYA) $(OUT) --selftest >/dev/null; then \
			total=$$((total+1)); \
		else \
			echo "selftest-fast: FAIL（$$r 那一轮红了）"; exit 1; \
		fi; \
	done; \
	echo "selftest-fast: PASS（$$total 个域各跑一轮；全量用 make selftest）"

probe: build
	$(OUT) --probe --tls-verify=none --base-url $(BASE)

# 文档截图：起一个**脚本化**假网关（testdata/mock_gateway_demo.py，不联网、不要 key），
# fork 一个真 TUI、喂一句话、把字节流喂给 testdata/shot.py 的终端解释器，写成
# docs/tui-demo.svg（进仓，README 首屏引用）+ .png（有 rsvg-convert 才生成）。
# 为什么要一条 make：README 里那句「界面改了就重出这张图」必须是一条命令，
# 否则图会悄悄与真界面脱节 —— 而这一屏的全部价值就在「它真的长这样」。
# 判据：同样的二进制在任意外部环境下（调用方的 UYA_AGENT_* 被 shot.py 白名单隔离）
# 跑两次，SVG / PNG 逐字节相同；脚注里的 cpu/内存/LLM 采样由 shot.py 在渲染层
# 归一化为固定示例值（产品界面仍真采样，见 shot.py 文件头）。
shot: build
	@python3 testdata/shot.py --bin $(OUT) --out docs/tui-demo

# `/mp4` 的真机验收：PTY 里跑真 TUI、敲一行 /mp4，再用 ffprobe 查产物形状。
# 不进 selftest —— 它要真 ffmpeg（有没有是环境问题），这一条单列成目标。
mp4-check: build
	@python3 testdata/mp4_check.py --bin $(OUT)

# P21：访问模式的来源链（离线，--print-config 不联网）
#   默认 = danger-full-access；--permission <v> 与 --permission=<v> 都是 cli；
#   UYA_AGENT_PERMISSION 是 env；DSH 设置里的 permission.defaultPreset 是 dsh-settings；
#   非法取值必须报错退出（静默按默认跑会让人以为模式生效了）。
e2e-permission: build
	@set -e; \
	out=$$($(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "permission = danger-full-access  (source: default)" \
		|| { echo "FAIL: 默认访问模式应当是 danger-full-access"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --permission read-only --print-config 2>&1); \
	echo "$$out" | grep -q "permission = read-only  (source: cli)" \
		|| { echo "FAIL: --permission read-only 没生效"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --permission=workspace-write --print-config 2>&1); \
	echo "$$out" | grep -q "permission = workspace-write  (source: cli)" \
		|| { echo "FAIL: --permission=workspace-write 没生效"; exit 1; }; \
	out=$$(UYA_AGENT_PERMISSION=workspace-write $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "permission = workspace-write  (source: env)" \
		|| { echo "FAIL: UYA_AGENT_PERMISSION 没生效"; exit 1; }; \
	rm -rf build/selftest_dsh_perm; mkdir -p build/selftest_dsh_perm; \
	printf 'permission:\n  defaultPreset: read-only\n' > build/selftest_dsh_perm/settings.yaml; \
	out=$$($(OUT) --dsh-home build/selftest_dsh_perm --print-config 2>&1); \
	echo "$$out" | grep -q "permission = read-only  (source: dsh-settings)" \
		|| { echo "FAIL: DSH 的 permission.defaultPreset 没生效"; exit 1; }; \
	if $(OUT) --no-dsh-config --permission bogus --print-config >/dev/null 2>&1; then \
		echo "FAIL: 非法 --permission 应当报错退出"; exit 1; \
	fi; \
	out=$$(printf '/permission\n/permission workspace-write\n/permission\n/permission bogus\n/exit\n' | \
		$(OUT) --no-dsh-config --no-tui --api-key dummy-key --quiet 2>&1); \
	echo "$$out" | grep -q "当前访问模式：Full access（danger-full-access）" \
		|| { echo "FAIL: 裸 /permission 没有报出当前模式"; exit 1; }; \
	echo "$$out" | grep -q "\[permission\] Workspace Write" \
		|| { echo "FAIL: /permission workspace-write 没有切过去"; exit 1; }; \
	echo "$$out" | grep -q "当前访问模式：Workspace Write（workspace-write）" \
		|| { echo "FAIL: 切换之后当前值不对"; exit 1; }; \
	echo "$$out" | grep -q '未知预设 "bogus"' \
		|| { echo "FAIL: 非法预设名应当回未知预设"; exit 1; }; \
	echo "e2e-permission: 通过（四级来源 + 非法值报错 + 行式 REPL /permission 查/切/报错）"

# P21：内核沙箱后端（离线）：探测结果必须可见；--no-sandbox 明确关；指定不存在的 bwrap 判不可用
e2e-sandbox: build
	@set -e; \
	out=$$($(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "^sandbox = " || { echo "FAIL: 没打印 sandbox 行"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --no-sandbox --print-config 2>&1); \
	echo "$$out" | grep -q "sandbox = off  (source: cli, probe: skipped)" \
		|| { echo "FAIL: --no-sandbox 没生效"; exit 1; }; \
	out=$$(UYA_AGENT_BWRAP=/nonexistent $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "sandbox = none" || { echo "FAIL: 指定不存在的 bwrap 应当判不可用"; exit 1; }; \
	echo "e2e-sandbox: 通过（探测结果可见 / --no-sandbox / 显式 bwrap 路径不可用）"

# P22：/tasks 任务状态（离线，不联网）：裸命令出报告、空态串、open/toggle 回显、非法参数报错、
# /help 里能查到它。常驻块的排版与活体刷新在 selftest 的 tasks-render / tui-tasks 两轮里断言。
e2e-tasks: build
	@set -e; \
	out=$$(printf '/tasks\n/tasks open\n/tasks toggle\n/tasks bogus\n/help\n/exit\n' | \
		$(OUT) --no-dsh-config --no-tui --api-key dummy-key --quiet 2>&1); \
	echo "$$out" | grep -qF -- "--- 任务 ---" \
		|| { echo "FAIL: 裸 /tasks 没有打出报告头"; exit 1; }; \
	echo "$$out" | grep -qF "（没有任务：todo 清单为空，也没有后台任务 / 子代理 / 目标）" \
		|| { echo "FAIL: 空态串不对"; exit 1; }; \
	echo "$$out" | grep -qF "[tasks] 常驻块：展开（ctrl+t 同效）" \
		|| { echo "FAIL: /tasks open 没有回显展开"; exit 1; }; \
	echo "$$out" | grep -qF "[tasks] 常驻块：收起" \
		|| { echo "FAIL: /tasks toggle 没有回显收起"; exit 1; }; \
	echo "$$out" | grep -qF '未知参数 "bogus"' \
		|| { echo "FAIL: 非法参数没有报错"; exit 1; }; \
	echo "$$out" | grep -qF "/tasks     任务状态进度" \
		|| { echo "FAIL: /help 里没有 /tasks"; exit 1; }; \
	echo "e2e-tasks: 通过（报告头 / 空态串 / open / toggle / 非法参数 / /help）"

# 清单的**跨进程**恢复（踩坑 155）：一个进程里让模型写一份清单（假网关第一次请求回
# `todo_write`，夹具见 testdata/mock_gateway_sse.py 的 TODO_FIRST=1），**另一个进程**
# `--resume` 那条会话再敲 `/tasks` —— 清单必须还在。
#   为什么必须跨进程：进程内的「折回来对不对」由 selftest 的 todo-resume 轮钉（那边
#   可以直接调 `agent_hist_from_log`）；这一条钉的是**线上那条链**（真二进制 + 真日志 +
#   真 argv 解析），它坏掉时 selftest 可以全绿（同族：P89 的 pair-recover 立的规矩）。
#   判据是夹具里那三条清单的正文与计数行，落在 `/tasks` 打出来的**报告文本**上。
e2e-tasks-resume: build
	@set -e; \
	ws=build/selftest_tasks_resume; rm -rf $$ws; mkdir -p $$ws/ws; \
	python3 testdata/mock_gateway_sse.py 0 1 200 0 "" 1 > $$ws/gw.log 2>&1 & \
	gw=$$!; \
	trap "kill $$gw 2>/dev/null || true" EXIT; \
	sleep 1.2; \
	port=$$(awk '/^PORT/{print $$2}' $$ws/gw.log); \
	[ -n "$$port" ] || { echo "FAIL: 假网关没打印端口"; cat $$ws/gw.log; exit 1; }; \
	( cd $$ws/ws && printf '做一件事\n/exit\n' | \
		UYA_AGENT_HOME=$$PWD/../home ../../../$(OUT) --no-dsh-config --no-tui \
		--api-key dummy-key --quiet --base-url "http://127.0.0.1:$$port/v1" \
		--api=chat --model mock-model >/dev/null 2>&1 ); \
	sid=$$(grep -o '"id":"session-[0-9a-f-]*"' $$ws/home/index.jsonl | head -1 | cut -d'"' -f4); \
	[ -n "$$sid" ] || { echo "FAIL: 没开出会话（index.jsonl 里找不到 id）"; exit 1; }; \
	log=$$(find $$ws/home/sessions -name session.jsonl | head -1); \
	grep -qF '"type":"todo/write"' $$log \
		|| { echo "FAIL: 日志里没有 todo/write（清单没落盘）"; exit 1; }; \
	( cd $$ws/ws && printf '/tasks\n/exit\n' | \
		UYA_AGENT_HOME=$$PWD/../home ../../../$(OUT) --no-dsh-config --no-tui \
		--api-key dummy-key --resume $$sid 2>&1 ) > $$ws/out.txt; \
	grep -qF "在真 PTY 里按 ctrl+t" $$ws/out.txt \
		|| { echo "FAIL: --resume 之后 /tasks 里没有那条清单（恢复会话看不到清单）"; cat $$ws/out.txt; exit 1; }; \
	grep -qF "清单      1/3" $$ws/out.txt \
		|| { echo "FAIL: --resume 之后 /tasks 的计数行不对"; cat $$ws/out.txt; exit 1; }; \
	grep -qF "钉住三条静默路" $$ws/out.txt \
		|| { echo "FAIL: --resume 之后 /tasks 里少了 completed 那条"; cat $$ws/out.txt; exit 1; }; \
	echo "e2e-tasks-resume: 通过（另一个进程 --resume 之后 /tasks 里清单还在，三条与计数都对）"

# P29：/goal（离线，行式 REPL 走真二进制）：空态用法 / 创建 / 拒绝顶掉未完成的 goal /
# edit 只换目标 / pause·resume 翻 armed / clear 幂等 / 字面目标规则 / /help 里查得到。
# TUI 那条腿（浮层 + 常驻块目标段刷新）在 selftest 的 tui-tasks 轮里断言。
e2e-goal: build
	@set -e; \
	home=build/selftest_goal_e2e; rm -rf $$home; mkdir -p $$home; \
	out=$$(printf '/goal\n/goal 把 make release 跑绿\n/goal\n/goal 第二个目标\n/goal edit 改成跑绿全部测试\n/goal pause\n/goal resume\n/goal clear\n/goal clear\n/goal pause after verification\n/help\n/exit\n' | \
		UYA_AGENT_HOME=$$home $(OUT) --no-dsh-config --no-tui --api-key dummy-key --quiet 2>&1); \
	echo "$$out" | grep -qF "No goal is currently set." \
		|| { echo "FAIL: 空态没有报「当前没有目标」"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "Usage: /goal [<objective>|clear|edit <objective>|pause|resume]" \
		|| { echo "FAIL: 空态没有给出用法"; exit 1; }; \
	echo "$$out" | grep -qF "Goal created" || { echo "FAIL: 没有建出目标"; exit 1; }; \
	echo "$$out" | grep -qF "Status: active" || { echo "FAIL: 创建后不是 active"; exit 1; }; \
	echo "$$out" | grep -qF "Rounds: 0/256" || { echo "FAIL: 轮数显示不对"; exit 1; }; \
	echo "$$out" | grep -qF "Objective: 把 make release 跑绿" || { echo "FAIL: 目标正文不对"; exit 1; }; \
	echo "$$out" | grep -qF "A goal is already active." \
		|| { echo "FAIL: 未完成的 goal 被第二个目标顶掉了"; exit 1; }; \
	echo "$$out" | grep -qF "Goal updated" || { echo "FAIL: edit 没生效"; exit 1; }; \
	echo "$$out" | grep -qF "Objective: 改成跑绿全部测试" || { echo "FAIL: edit 没换掉目标正文"; exit 1; }; \
	echo "$$out" | grep -qF "Status: paused" || { echo "FAIL: pause 之后不是 paused"; exit 1; }; \
	echo "$$out" | grep -qF "Activation: disarmed" || { echo "FAIL: pause 没有关掉自动续跑"; exit 1; }; \
	echo "$$out" | grep -qF "Goal resumed" || { echo "FAIL: resume 没生效"; exit 1; }; \
	echo "$$out" | grep -qF "Goal cleared." || { echo "FAIL: clear 没生效"; exit 1; }; \
	echo "$$out" | grep -qF "No goal to clear." || { echo "FAIL: 重复 clear 不幂等"; exit 1; }; \
	echo "$$out" | grep -qF "Objective: pause after verification" \
		|| { echo "FAIL: 带后缀的 pause 应当按字面目标创建"; exit 1; }; \
	echo "$$out" | grep -qF "/goal [<objective>|edit <objective>|pause|resume|clear]" \
		|| { echo "FAIL: /help 里没有 /goal"; exit 1; }; \
	echo "e2e-goal: 通过（用法 / 创建 / 拒绝顶掉 / edit / pause·resume / clear 幂等 / 字面目标 / /help）"

rsi-selftest: build
	UYA_SELFTEST_RSI_ONLY=1 $(OUT) --selftest

# RSI：默认关（仓库根 / 非源仓夹具 / 源仓形状夹具）/ --rsi / UYA_AGENT_RSI=1 /
# /rsi on 显式开 / --no-rsi / UYA_AGENT_RSI=0 显式关，加行式 REPL 的 /rsi
# 命令面与 state.json 落盘（离线，不联网）。
# ⚠ 本文件顶部 export 了 UYA_AGENT_RSI=0（挡调用者 shell 继承来的开关），所以
#   「默认关」与 env=1 那几条腿一律 `env -u UYA_AGENT_RSI` 现摘，否则读到的总是 env。
e2e-rsi: build
	@set -e; \
	base=build/selftest_rsi_e2e; rm -rf $$base; \
	mkdir -p $$base/home $$base/ws $$base/ws_off $$base/ws_src/src/agent; \
	: > $$base/ws_src/src/agent/rsi.uya; : > $$base/ws_src/Makefile; \
	ws=$$(cd $$base/ws && pwd); \
	wsoff=$$(cd $$base/ws_off && pwd); \
	wssrc=$$(cd $$base/ws_src && pwd); \
	home=$$(cd $$base/home && pwd); \
	pc="$(OUT) --no-dsh-config --print-config"; \
	rp="$(OUT) --no-dsh-config --no-tui --api-key dummy-key --quiet"; \
	: "① 仓库根什么都不给 ⇒ 默认关、起点 monitor、值与来源都是 default"; \
	cfg=$$(env -u UYA_AGENT_RSI $$pc 2>&1); \
	echo "$$cfg" | grep -qF "mode = monitor" \
		|| { echo "FAIL: 默认没从 monitor 起步"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi = off  (source: default)" \
		|| { echo "FAIL: 仓库根默认 rsi 不是 off"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi_max = 20  (source: default)" \
		|| { echo "FAIL: 默认 rsi_max 行不对"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi_gate = (default)" \
		|| { echo "FAIL: 默认 rsi_gate 行不对"; echo "$$cfg"; exit 1; }; \
	: "①b 非源仓夹具默认关"; \
	cfg=$$(env -u UYA_AGENT_RSI $$pc --workspace $$ws 2>&1); \
	echo "$$cfg" | grep -qF "rsi = off  (source: default)" \
		|| { echo "FAIL: 非源仓夹具默认 rsi 不是 off"; \
			echo "$$cfg"; exit 1; }; \
	: "①c 源仓形状夹具（Makefile + src/agent/rsi.uya）默认也关"; \
	cfg=$$(env -u UYA_AGENT_RSI $$pc --workspace $$wssrc 2>&1); \
	echo "$$cfg" | grep -qF "rsi = off  (source: default)" \
		|| { echo "FAIL: 源仓形状夹具默认 rsi 不是 off"; \
			echo "$$cfg"; exit 1; }; \
	: "② --no-rsi ⇒ 显式关（cli）：起点仍 monitor"; \
	cfg=$$(env -u UYA_AGENT_RSI $$pc --no-rsi 2>&1); \
	echo "$$cfg" | grep -qF "mode = monitor" \
		|| { echo "FAIL: --no-rsi 没回到 monitor"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi = off  (source: cli)" \
		|| { echo "FAIL: --no-rsi 的 rsi 行不对"; echo "$$cfg"; exit 1; }; \
	: "③ env=0 ⇒ 显式关（env）"; \
	cfg=$$(env -u UYA_AGENT_RSI UYA_AGENT_RSI=0 $$pc 2>&1); \
	echo "$$cfg" | grep -qF "mode = monitor" \
		|| { echo "FAIL: env=0 没回到 monitor"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi = off  (source: env)" \
		|| { echo "FAIL: env=0 的 rsi 行不对"; echo "$$cfg"; exit 1; }; \
	: "④ env=1 ⇒ 显式开，来源 env，起点仍 monitor"; \
	cfg=$$(env -u UYA_AGENT_RSI UYA_AGENT_RSI=1 $$pc 2>&1); \
	echo "$$cfg" | grep -qF "mode = monitor" \
		|| { echo "FAIL: env=1 没从 monitor 起步"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi = on  (source: env)" \
		|| { echo "FAIL: env=1 的 rsi 行不对"; echo "$$cfg"; exit 1; }; \
	: "⑤ --rsi 压过 env=0：来源 cli，起点 build，max/gate 照旗标"; \
	cfg=$$(env UYA_AGENT_RSI=0 $$pc --rsi --rsi-max 7 --rsi-gate true 2>&1); \
	echo "$$cfg" | grep -qF "mode = build" \
		|| { echo "FAIL: --rsi 没有切到 build 模式"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi = on  (source: cli)" \
		|| { echo "FAIL: rsi 行不对"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi_max = 7" \
		|| { echo "FAIL: rsi_max 行不对"; echo "$$cfg"; exit 1; }; \
	echo "$$cfg" | grep -qF "rsi_gate = true" \
		|| { echo "FAIL: rsi_gate 行不对"; echo "$$cfg"; exit 1; }; \
	: "⑥ 默认关的 REPL（非源仓夹具）：裸 /rsi 报 off + 默认关提示、不写状态"; \
	out=$$(printf '/rsi\n/exit\n' | \
		env -u UYA_AGENT_RSI UYA_AGENT_HOME=$$home $$rp \
		--workspace $$ws 2>&1); \
	echo "$$out" | grep -qF "[rsi] status: off" \
		|| { echo "FAIL: 非源仓默认裸 /rsi 没报 off"; \
			echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "note = RSI is off by default" \
		|| { echo "FAIL: 默认关提示不对"; echo "$$out"; exit 1; }; \
	[ ! -f "$$ws/.uya-agent/rsi/state.json" ] \
		|| { echo "FAIL: 默认关启动不该写出 state.json"; exit 1; }; \
	: "⑥b 非源仓夹具显式 /rsi on 仍可用：enabled → on → paused → off"; \
	out=$$(printf '/rsi on\n/rsi\n/rsi off\n/rsi\n/help\n/exit\n' | \
		env -u UYA_AGENT_RSI UYA_AGENT_HOME=$$home $$rp \
		--workspace $$ws 2>&1); \
	echo "$$out" | grep -qF "[rsi] enabled" \
		|| { echo "FAIL: /rsi on 没有 enabled 回执"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[rsi] status: on" \
		|| { echo "FAIL: /rsi on 之后状态不是 on"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[rsi] paused" \
		|| { echo "FAIL: /rsi off 没有 paused 回执"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[rsi] status: off" \
		|| { echo "FAIL: /rsi off 之后没报 off"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "/rsi" \
		|| { echo "FAIL: /help 里没有 /rsi"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "$$ws/.uya-agent/rsi/state.json" \
		|| { echo "FAIL: 回执没指向工作区里的 state.json"; \
			echo "$$out"; exit 1; }; \
	[ -f "$$ws/.uya-agent/rsi/state.json" ] \
		|| { echo "FAIL: /rsi on 没写出 state.json"; exit 1; }; \
	: "⑥c 源仓形状夹具默认也关：裸 /rsi 报 off、不写 state.json"; \
	out=$$(printf '/rsi\n/exit\n' | \
		env -u UYA_AGENT_RSI UYA_AGENT_HOME=$$home $$rp \
		--workspace $$wssrc 2>&1); \
	echo "$$out" | grep -qF "[rsi] status: off" \
		|| { echo "FAIL: 源仓形状夹具默认裸 /rsi 没报 off"; \
			echo "$$out"; exit 1; }; \
	[ ! -f "$$wssrc/.uya-agent/rsi/state.json" ] \
		|| { echo "FAIL: 源仓形状夹具默认启动不该写出 state.json"; \
			exit 1; }; \
	: "⑥d 源仓形状夹具显式 /rsi on 可用：enabled 且写出 state.json"; \
	out=$$(printf '/rsi on\n/rsi\n/exit\n' | \
		env -u UYA_AGENT_RSI UYA_AGENT_HOME=$$home $$rp \
		--workspace $$wssrc 2>&1); \
	echo "$$out" | grep -qF "[rsi] enabled" \
		|| { echo "FAIL: 源仓夹具 /rsi on 没 enabled"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[rsi] status: on" \
		|| { echo "FAIL: 源仓夹具 /rsi on 后状态不是 on"; \
			echo "$$out"; exit 1; }; \
	[ -f "$$wssrc/.uya-agent/rsi/state.json" ] \
		|| { echo "FAIL: 源仓夹具 /rsi on 没写出 state.json"; exit 1; }; \
	: "⑦ env=0 的 REPL：裸 /rsi 报 off，/rsi on 才 enabled"; \
	out=$$(printf '/rsi\n/rsi on\n/rsi\n/rsi off\n/rsi\n/help\n/exit\n' | \
		env UYA_AGENT_RSI=0 UYA_AGENT_HOME=$$home $$rp \
		--workspace $$wsoff 2>&1); \
	echo "$$out" | grep -qF "[rsi] status:" \
		|| { echo "FAIL: 没有 [rsi] status 回执"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[rsi] status: off" \
		|| { echo "FAIL: env=0 时裸 /rsi 没报 off"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[rsi] enabled" \
		|| { echo "FAIL: /rsi on 没有 enabled 回执"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[rsi] paused" \
		|| { echo "FAIL: /rsi off 没有 paused 回执"; echo "$$out"; exit 1; }; \
	[ -f "$$wsoff/.uya-agent/rsi/state.json" ] \
		|| { echo "FAIL: state.json 没落在工作区 .uya-agent/rsi 下"; \
			exit 1; }; \
	echo "e2e-rsi: 通过（默认关：仓库根/非源仓/源仓形状 / --no-rsi / " \
		"env 两档 / --rsi / REPL 默认与 /rsi on）"

# `make rsi`：真实 RSI 自改进运行。需要真实 API 凭据，沿用配置的 agent home（不注入 env -i）。
# 例：make rsi RSI_MAX=5 RSI_GATE="make lint-size" RSI_TASK="继续自改进"
RSI_MAX ?= 20
RSI_GATE ?=
RSI_TASK ?= Continue the RSI loop: improve this repository with one evaluation-gated change.

rsi: build
	$(OUT) --rsi --rsi-max $(RSI_MAX) $(if $(RSI_GATE),--rsi-gate "$(RSI_GATE)",) "$(RSI_TASK)"

# P68：项目记忆的人类命令面（离线）：/memory 报告 / off / forget + --no-memory 的 print-config。
# 开工包的**内容与注入**由 selftest 的 pm-e2e 轮断言（那边才拿得到历史）。
e2e-memory: build
	@set -e; \
	home=build/selftest_pm_e2e; rm -rf $$home; mkdir -p $$home; \
	out=$$($(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "memory = on  (source: default)" \
		|| { echo "FAIL: 默认应当是开"; exit 1; }; \
	echo "$$out" | grep -q "budget = 3072 (default)" \
		|| { echo "FAIL: 默认预算应当是 3072"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --no-memory --print-config 2>&1); \
	echo "$$out" | grep -q "memory = off  (source: cli)" \
		|| { echo "FAIL: --no-memory 没生效"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --memory-budget 512 --print-config 2>&1); \
	echo "$$out" | grep -q "budget = 512" \
		|| { echo "FAIL: --memory-budget 没生效"; exit 1; }; \
	out=$$(printf '/memory\n/memory bogus\n/memory off\n/memory\n/help\n/exit\n' | \
		UYA_AGENT_HOME=$$home $(OUT) --no-dsh-config --no-tui --api-key dummy-key --quiet 2>&1); \
	echo "$$out" | grep -qF -- "--- 项目记忆 ---" \
		|| { echo "FAIL: 裸 /memory 没有打出报告头"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "（这个项目还没有积累到任何事实" \
		|| { echo "FAIL: 空态串不对"; exit 1; }; \
	echo "$$out" | grep -qF "[memory] 用法：/memory" \
		|| { echo "FAIL: 非法参数应当回用法"; exit 1; }; \
	echo "$$out" | grep -qF "项目记忆：已关闭" \
		|| { echo "FAIL: /memory off 之后报告应当说已关闭"; exit 1; }; \
	echo "$$out" | grep -qF "/memory    记忆" \
		|| { echo "FAIL: /help 里没有 /memory"; exit 1; }; \
	echo "e2e-memory: 通过（print-config 两条 / 报告头 / 空态 / 非法参数 / off / /help）"

# P68 尾巴：项目记忆的**真机接线**回归（离线，靠 testdata/mock_gateway_memory.py）。
#
# 为什么必须单开一轮：`src/selftest/st_pm2.uya` 的 pm-e2e 轮**直接调**摄取函数、并手写正确
# 的参数（`res.ptr` / `res.len`），所以它证明的是「摄取函数本身对」，**不是接线对** ——
# 生产代码里那两处坏调用点它一条都覆盖不到：
#   ① `agent_pm_set_sid` 排在 `agent_pm_begin` 之前 ⇒ 绑定失败 ⇒ `g_pm_ing.enabled` 恒 false；
#   ② 传 `&res.ptr` / `&res.len`（**字段的地址**）而不是 `res.ptr` / `res.len`（值）
#      ⇒ 野指针 + 天文数字长度 ⇒ 段错误。
# 两处叠加的后果是**记忆从来没写进盘过**（现象被读成「记忆一直不失效」，其实盘上是空的），
# 而当时 151 轮 selftest + 6 轮 pm-selftest 全绿。这一轮跑**真二进制**，钉五条腿：
#   ① 摄取真的落盘，且 layout 那条**带真 stat 锚点**（锚点全 0 = 摄取没拿到 stat）；
#   ② 跨会话真的注入（只看 `<pm-memory>…</pm-memory>` 那一小段，不看整包请求）；
#   ③ 改了文件那条真的标 STALE；④ 删了文件那条真的标 GONE；⑤ `--no-memory` 真的不落盘。
e2e-memory-live: build
	@set -e; \
	ws=$(CURDIR)/build/e2e_mem_ws; \
	home=$(CURDIR)/build/e2e_mem_home; \
	home_nm=$(CURDIR)/build/e2e_mem_home_nomem; \
	rm -rf $$ws $$home $$home_nm; mkdir -p $$ws; \
	printf 'build:\n\t@echo MEM-BUILD-OK\n' > $$ws/Makefile; \
	printf 'mem live line one\nmem live line two\n' > $$ws/README.md; \
	: "夹具必须是**自己的** git 仓：否则 pm_repo_root 一路走到本仓的 .git，"; \
	: "项目键会跟真仓库撞上（那就不隔离了，也会污染真记忆目录）"; \
	: "没有 git 也不 skip：项目键会退化成 workspace 路径本身，五条腿照样成立（与 e2e-diff 的 skip 不同）"; \
	( cd $$ws && git init -q . ) || true; \
	dl=$(CURDIR)/build/e2e_mem_d1; d2=$(CURDIR)/build/e2e_mem_d2; \
	d3=$(CURDIR)/build/e2e_mem_d3; d4=$(CURDIR)/build/e2e_mem_d4; \
	d5=$(CURDIR)/build/e2e_mem_d5; \
	: "每会话一个**新**网关进程：脚本按本进程收到的第几次请求推进，复用会错位"; \
	run_sess() { \
		dump="$$1"; h="$$2"; task="$$3"; shift 3; \
		rm -f "$$dump" "$$dump.gw"; \
		UYA_MEM_DUMP="$$dump" python3 testdata/mock_gateway_memory.py 0 README.md "make -n" > "$$dump.gw" 2>&1 & \
		pid=$$!; \
		i=0; \
		while [ ! -s "$$dump.gw" ] && [ $$i -lt 60 ]; do sleep 0.1; i=$$((i+1)); done; \
		port=$$(awk '/^PORT/{print $$2}' "$$dump.gw"); \
		if [ -z "$$port" ]; then \
			echo "FAIL: 假网关没起来"; cat "$$dump.gw"; \
			kill $$pid 2>/dev/null || true; exit 1; \
		fi; \
		rc=0; \
		UYA_AGENT_API_KEY=k $(OUT) --no-dsh-config --no-stream --no-tui --quiet \
			--base-url "http://127.0.0.1:$$port/v1" --api=chat --model mock-model \
			--workspace $$ws --agent-home "$$h" --tls-verify=none "$$@" "$$task" \
			> "$$dump.out" 2>&1 || rc=$$?; \
		kill $$pid 2>/dev/null || true; \
		if [ $$rc -ne 0 ]; then \
			echo "FAIL: agent 退出码 $$rc（139=段错误，通常是把字段地址当值传）"; \
			tail -5 "$$dump.out"; exit 1; \
		fi; \
	}; \
	: "只取注入的那一小段：整包请求里 README.md 还会从工具参数里出现，那是假绿"; \
	mem_block() { grep -o '<pm-memory>.*</pm-memory>' "$$1" | head -1; }; \
	: "---- 会话 1：摄取 ----"; \
	run_sess "$$dl" "$$home" "第一个会话"; \
	shard=$$(find $$home -path '*memory*/obs/*.jsonl' | head -1); \
	if [ -z "$$shard" ]; then \
		echo "FAIL: 一个记忆分片都没落盘（摄取整条死了）"; \
		echo "      先查 agent_pm_set_sid 的绑定时机，再查 note_tool 的传参"; \
		tail -5 "$$dl.out"; exit 1; \
	fi; \
	lg=$$(grep '"kind":"layout"' $$shard | head -1); \
	echo "$$lg" | grep -q '"key":"README.md"' \
		|| { echo "FAIL: layout 事实里没有 README.md"; cat $$shard; exit 1; }; \
	echo "$$lg" | grep -q '"mt":0,' \
		&& { echo "FAIL: layout 的 mtime 锚点是 0（摄取没拿到真 stat）"; exit 1; } || true; \
	echo "$$lg" | grep -q '"mtNs":0,' \
		&& { echo "FAIL: layout 的 mtime_nsec 锚点是 0（摄取没拿到真 stat）"; exit 1; } || true; \
	echo "$$lg" | grep -q '"size":0,' \
		&& { echo "FAIL: layout 的 size 锚点是 0（摄取没拿到真 stat）"; exit 1; } || true; \
	grep -q '"kind":"command"' $$shard \
		|| { echo "FAIL: bash 那条命令没被记成 commands"; cat $$shard; exit 1; }; \
	: "---- 会话 2：跨会话注入（记忆的定义）+ 未改动时不许标 STALE ----"; \
	run_sess "$$d2" "$$home" "第二个会话"; \
	blk2=$$(mem_block "$$d2"); \
	[ -n "$$blk2" ] || { echo "FAIL: 第二个会话没有注入开工包"; tail -5 "$$d2.out"; exit 1; }; \
	echo "$$blk2" | grep -qF 'README.md' \
		|| { echo "FAIL: 开工包里没有上个会话记下的路径"; echo "$$blk2"; exit 1; }; \
	echo "$$blk2" | grep -qF 'make -n' \
		|| { echo "FAIL: 开工包里没有上个会话记下的命令"; echo "$$blk2"; exit 1; }; \
	: "按 'STALE <路径>' 判，不按裸 STALE —— 头一句提示语里本来就有 STALE 这个词"; \
	echo "$$blk2" | grep -qF 'STALE README.md' \
		&& { echo "FAIL: 文件没动却标了 STALE（锚点比对口径不对）"; echo "$$blk2"; exit 1; } || true; \
	: "---- 会话 3：改了文件 → 那条必须降级为 STALE ----"; \
	printf 'mem live line one\nmem live line two\nMOVED\n' > $$ws/README.md; \
	run_sess "$$d3" "$$home" "第三个会话"; \
	blk3=$$(mem_block "$$d3"); \
	[ -n "$$blk3" ] || { echo "FAIL: 第三个会话没有注入开工包"; exit 1; }; \
	echo "$$blk3" | grep -qF 'STALE README.md' \
		|| { echo "FAIL: 改了文件却仍当断言注入（失效校验没生效）"; echo "$$blk3"; exit 1; }; \
	echo "$$blk3" | grep -qF 'README.md' \
		|| { echo "FAIL: 过期那条被整条丢掉了（索引仍有用，应当保留并标 STALE）"; exit 1; }; \
	echo "$$blk3" | grep -qF 'mem live line one' \
		&& { echo "FAIL: 文件正文被注入了（只许给指针，不许给内容）"; exit 1; } || true; \
	: "---- 会话 4：删了文件 → 那条必须标 GONE ----"; \
	rm -f $$ws/README.md; \
	run_sess "$$d4" "$$home" "第四个会话"; \
	blk4=$$(mem_block "$$d4"); \
	[ -n "$$blk4" ] || { echo "FAIL: 第四个会话没有注入开工包"; exit 1; }; \
	echo "$$blk4" | grep -qF 'GONE README.md' \
		|| { echo "FAIL: 删掉的文件没标 GONE"; echo "$$blk4"; exit 1; }; \
	: "---- 会话 5：--no-memory 全程不读不写 ----"; \
	run_sess "$$d5" "$$home_nm" "第五个会话" --no-memory; \
	if [ -d $$home_nm/memory ]; then \
		echo "FAIL: --no-memory 仍然建了记忆目录"; find $$home_nm/memory | head; exit 1; \
	fi; \
	blk5=$$(mem_block "$$d5"); \
	[ -z "$$blk5" ] \
		|| { echo "FAIL: --no-memory 仍然注入了开工包"; exit 1; }; \
	echo "e2e-memory-live: 通过（摄取落盘带真锚点 / 跨会话注入 / 改→STALE / 删→GONE / --no-memory 不落盘）"

# P26：/diff（离线）：在临时仓库里跑**真二进制**（滚动模式的单列文本回退）——
# 必须列出改动文件（含未跟踪）、打出旧/新两侧内容；非仓库目录必须报错而不是静默无事发生。
# 两处调用都要 --no-worktree：这一轮的被测主体是 `$$ws` 这个仓库里的**工作区改动**，而
# worktree 会在开会话时把工作区搬进 `$$ws/.git/dsh-worktrees/<slug>` —— 那是个刚建出来的
# 干净目录，`/diff` 看到 0 个文件，`3 个文件` / `M  a.uya` 那几条全红（P111 之后实测：
# `当前: [diff] …/.git/dsh-worktrees/session-… · 0 个文件`）。非仓库那一腿同样要它：不加的话
# 判据会退化成「worktree 里不是仓库」，不再是「非仓库目录 fail soft」。
e2e-diff: build
	@set -e; \
	if ! command -v git >/dev/null 2>&1; then echo "e2e-diff: skip（本机没有 git）"; exit 0; fi; \
	ws=build/selftest_diff_e2e; \
	rm -rf $$ws; mkdir -p $$ws; \
	( cd $$ws && git init -q . && git config user.email t@t && git config user.name t && \
	  printf 'line1\nline2\nline3\n' > a.uya && printf 'gone\n' > c.uya && \
	  git add -A && git commit -qm fixture && \
	  printf 'line1\nCHANGED\nline3\n' > a.uya && printf 'new1\nnew2\n' > b.uya && rm c.uya ); \
	out=$$(cd $$ws && printf '/diff\n/exit\n' | $(CURDIR)/$(OUT) --no-dsh-config --no-tui --quiet --api-key dummy-key --no-worktree 2>&1); \
	echo "$$out" | grep -q "\[diff\] " || { echo "FAIL: /diff 没有输出 [diff] 头"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "3 个文件" || { echo "FAIL: /diff 没报出改动文件数"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "M  a.uya" || { echo "FAIL: 列表里没有改了一行的 a.uya"; exit 1; }; \
	echo "$$out" | grep -q "??  b.uya" || { echo "FAIL: 列表里没有未跟踪的 b.uya"; exit 1; }; \
	echo "$$out" | grep -q -- "-line2" || { echo "FAIL: 没有打出旧内容（-line2）"; exit 1; }; \
	echo "$$out" | grep -q -- "+CHANGED" || { echo "FAIL: 没有打出新内容（+CHANGED）"; exit 1; }; \
	echo "$$out" | grep -q -- "+new1" || { echo "FAIL: 未跟踪文件的正文没打出来"; exit 1; }; \
	out=$$(cd /tmp && printf '/diff\n/exit\n' | $(CURDIR)/$(OUT) --no-dsh-config --no-tui --quiet --api-key dummy-key --no-worktree 2>&1 || true); \
	echo "$$out" | grep -q "not a git repository" || { echo "FAIL: 非仓库目录没有报出「不是 git 仓库」"; echo "$$out"; exit 1; }; \
	echo "e2e-diff: 通过（真 git 的列表 + 单列文本回退 + 非仓库报错）"

# P34：工作区（离线）—— 真二进制跑四条：
#   ① 恢复会话时工作区跟着**会话记录**走，/diff 打的是那个工作区的改动；
#   ② 恢复不去动日志的存放位置（不再造出同 id 的空文件、索引 cwd 不被改写）；
#   ③ 显式 --workspace 优先于会话记录；
# P37：模型选择 + 推理强度（离线，全程不联网）
#   ① 目录来自 DSH 设置：--print-config 要报 provider / 档位清单（构造一份假 settings.yaml）；
#   ② 不认识模型名：只换名字，provider / contextWindow 保持不动（静默清空会让压缩失效）；
#   ③ 行式 REPL：/model 报告 + 切换、/effort 报告 + 合法档位收、非法档位拒并列出可选；
#   ④ 不公布档位的模型：--effort 原样透传（不 clamp），/effort 仍能报出当前值；
#   ⑤ P62 **同名跨提供方**：beta 也发布 a-think ⇒ 用 `beta/a-think` 必须换到 beta（provider 与
#      contextWindow 都跟着走），只给名字时用当前提供方并在回执里点出同名的那一家。
# 为什么要 --no-worktree（P111 之后出厂就开）：`$$home` 是**相对**路径（build/ 下面），
# 而 P111 的 worktree 会在开会话时真 chdir 进 `.git/dsh-worktrees/<slug>` —— 写回那一步拿的
# 是启动时**解析出来的那份** dsh home（相对值，见 ag_model_save_default 的 g_dsh_home），
# 一 chdir 就指到 worktree 里去了：`⑤d` 的 `/model beta/a-think` 于是报「这个 DSH 目录里
# 没有 settings.yaml：没有写回」（实测；加 --no-worktree 就绿）。本轮验的是**模型选择**，
# 不该顺便把工作区搬走。
e2e-model: build
	@set -e; \
	home=build/selftest_p37_e2e; rm -rf $$home; mkdir -p $$home; \
	printf 'llm-pi-ai:\n  providers:\n    {\n      alpha:\n        {\n          api: openai-responses,\n          baseURL: https://alpha.example/v1,\n          models:\n            [\n              { id: a-plain, contextWindow: 111000 },\n              { id: a-think, contextWindow: 222000, reasoningEfforts: { off: none, low: low, high: high } }\n            ]\n        },\n      beta:\n        {\n          api: openai-completions,\n          baseURL: https://beta.example/v1,\n          models:\n            [\n              { id: a-think, contextWindow: 444000, reasoningEfforts: { off: none } }\n            ]\n        }\n    }\nagent-default-model:\n  provider: alpha\n  model: a-think\n  reasoningEffort: high\n' > $$home/settings.yaml; \
	run="$(CURDIR)/$(OUT) --dsh-home $$home --no-tui --quiet --api-key dummy-key --no-worktree"; \
	out=$$($$run --print-config 2>&1); \
	echo "$$out" | grep -q "model = a-think  (source: dsh-settings)" || { echo "FAIL: DSH 的默认模型没生效"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "provider = alpha  (source: dsh-settings)" || { echo "FAIL: provider 没解析出来"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "model_catalog = 3 model(s)" || { echo "FAIL: 目录条目数不对"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "^efforts = off, low, high" || { echo "FAIL: 公布的档位清单不对"; echo "$$out"; exit 1; }; \
	out=$$($$run --model not-in-catalog --print-config 2>&1); \
	echo "$$out" | grep -q "model = not-in-catalog" || { echo "FAIL: 目录外的模型名没换上去"; exit 1; }; \
	echo "$$out" | grep -q "provider = alpha" || { echo "FAIL: 目录外的模型不该清掉 provider"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "context_window = 222000" || { echo "FAIL: 目录外的模型不该清掉 contextWindow"; echo "$$out"; exit 1; }; \
	: "⑤ P62：同名 a-think 在 beta 下也有一份 ⇒ provider/名字 必须真的换到那一家"; \
	out=$$($$run --model beta/a-think --print-config 2>&1); \
	echo "$$out" | grep -q "provider = beta" || { echo "FAIL: \`--model beta/a-think\` 没把 provider 换到 beta（同名模型选不中）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "context_window = 444000" || { echo "FAIL: 同名 a-think 换到 beta 之后能力没跟着换"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "base_url = https://beta.example/v1" || { echo "FAIL: 同名 a-think 换到 beta 之后端点没跟过去"; echo "$$out"; exit 1; }; \
	: "⑤b 只给名字 = 用当前提供方（alpha），同名的那一家在 /model 报告里看得见"; \
	out=$$($$run --model a-think --print-config 2>&1); \
	echo "$$out" | grep -q "provider = alpha" || { echo "FAIL: 只给名字时应当用当前提供方"; echo "$$out"; exit 1; }; \
	: "⑤c --provider 与 --model 的先后顺序无关（两条路都要落在 beta 上）"; \
	out=$$($$run --provider beta --model a-think --print-config 2>&1); \
	echo "$$out" | grep -q "provider = beta" || { echo "FAIL: \`--provider beta --model a-think\` 没落在 beta 上"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "base_url = https://beta.example/v1" || { echo "FAIL: \`--provider beta --model a-think\` 的端点没跟着换"; echo "$$out"; exit 1; }; \
	out=$$($$run --model a-think --provider beta --print-config 2>&1); \
	echo "$$out" | grep -q "provider = beta" || { echo "FAIL: \`--model a-think --provider beta\` 没落在 beta 上"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "base_url = https://beta.example/v1" || { echo "FAIL: \`--model a-think --provider beta\` 的端点没跟着换"; echo "$$out"; exit 1; }; \
	: "⑤c2 显式优先：P 下没有这个模型时不许跨提供方回退（否则用户点的 P 会被悄悄换掉）"; \
	out=$$($$run --provider beta --model a-plain --print-config 2>&1); \
	echo "$$out" | grep -q "provider = beta" || { echo "FAIL: 显式 --provider beta + 不在它目录里的模型，provider 被跨提供方回退改掉了"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "model = a-plain" || { echo "FAIL: 显式 --provider beta + a-plain 的模型名不对"; echo "$$out"; exit 1; }; \
	out=$$(printf '/model\n/effort\n/effort bogus\n/effort low\n/effort\n/exit\n' | $$run 2>&1); \
	echo "$$out" | grep -q "model      a-think  ·  provider alpha" || { echo "FAIL: /model 报告不对"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "^efforts    off, low, high" || { echo "FAIL: /model 报告里没有档位清单"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "# alpha" || { echo "FAIL: /model 报告没有按提供方分组"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "a-think · alpha" || { echo "FAIL: /model 报告里同名两行没有各自标出提供方"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "a-think · beta" || { echo "FAIL: /model 报告里同名两行没有各自标出提供方"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "不是这个模型公布的档位" || { echo "FAIL: 非法档位没有报错"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "推理强度已切换" || { echo "FAIL: /effort low 没切过去"; echo "$$out"; exit 1; }; \
	: "⑤d 文本命令 /model beta/a-think 也要能指定同名里的另一家"; \
	out=$$(printf '/model beta/a-think\n/model\n/exit\n' | $$run 2>&1); \
	echo "$$out" | grep -q "模型已切换" || { echo "FAIL: \`/model beta/a-think\` 没切过去"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "model      a-think  ·  provider beta" || { echo "FAIL: \`/model beta/a-think\` 没换到 beta"; echo "$$out"; exit 1; }; \
	: "④ 不公布档位的模型：原样透传"; \
	out=$$($$run --model a-plain --effort xhigh --print-config 2>&1); \
	echo "$$out" | grep -q "reasoning_effort = xhigh" || { echo "FAIL: 不公布档位时应当原样透传"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "not a level this model publishes" || { echo "FAIL: 透传的值应当被标出来（不是模型公布的档位）"; echo "$$out"; exit 1; }; \
	: "⑥ P71：人敲的 /model 切完要写回设置（⑤d 刚切到 beta/a-think 的那一下也落盘）"; \
	grep -q "provider: beta" $$home/settings.yaml || { echo "FAIL: 文本命令 /model beta/a-think 没有写回 settings.yaml"; cat $$home/settings.yaml; exit 1; }; \
	grep -q "model: a-think" $$home/settings.yaml || { echo "FAIL: 写回设置时 model 不对"; cat $$home/settings.yaml; exit 1; }; \
	echo "e2e-model: 通过（目录/能力跟随/目录外只换名字/REPL 报告与切换/非法档位拒/透传标注/同名跨提供方指定与提示/--provider 顺序无关/人敲的 /model 写回设置）"

# P90：**提供方键的 env 档**（`UYA_AGENT_PROVIDER`；离线，真二进制 + 真 settings.yaml）
#   现场：容器 / CI / `--dsh-web` 的对话子进程都只有环境这一条入口，而「换一家提供方跑」
#   以前只能靠命令行，或者改 settings.yaml 里的 `agent-default-model.provider` ——
#   后者顺带改掉的是**用户自己的**默认路线。判据：
#     ① env 压过 settings.yaml，且**路线跟着走**（端点 / `apiKeyEnv` 解出来的密钥 /
#        线协议一起换）；
#     ② cli 压过 env（`--provider`）；
#     ③ 显式优先：env 钉住的提供方不会被 `--model <别家的名字>` 跨提供方回退换掉；
#     ④ env 给全两个（provider + model）时按**二元组**定稿（窗口来自那一条目录条目）；
#     ⑤ 凭据不跨提供方（新提供方解析不出凭据 ⇒ 清空 key + 一行告警）、没声明 `baseURL`
#        的提供方**不动端点**（两件事都不许猜）；
#     ⑥ 反腿：没给 env ⇒ 一切照旧是 dsh-settings；
#     ⑦ 与 `--provider P` **同口径**：同一份设置、两条路，除来源标签外逐字节相同；
#     ⑧ `--resume` 仍跟随会话记录（env 给的是**默认路线**，不是把这一次恢复钉死）。
#   ⚠ 一律 `env -i` 起（宿主导出的 `UYA_AGENT_*` 会把这几条判据搅在一起，同 e2e-ctxwindow）。
e2e-provider: build
	@set -e; \
	home=build/selftest_p90_e2e; rm -rf $$home; mkdir -p $$home; \
	printf 'llm-pi-ai:\n  providers:\n    {\n      alpha:\n        {\n          api: openai-responses,\n          baseURL: https://alpha.example/v1,\n          apiKeyEnv: ALPHA_KEY,\n          models:\n            [\n              { id: a-plain, contextWindow: 111000 }\n            ]\n        },\n      beta:\n        {\n          api: openai-completions,\n          baseURL: https://beta.example/v1,\n          apiKeyEnv: BETA_KEY,\n          models:\n            [\n              { id: a-think, contextWindow: 444000, reasoningEfforts: { off: none, low: low } }\n            ]\n        },\n      gamma:\n        {\n          api: openai-completions,\n          models:\n            [\n              { id: g-one }\n            ]\n        }\n    }\nagent-default-model:\n  provider: alpha\n  model: a-plain\n' > $$home/settings.yaml; \
	bin=$(CURDIR)/$(OUT); \
	cfg="--dsh-home $$home --agent-home $$home/agent --no-dsh-writeback"; \
	: "e = 「干净环境 + 两个假凭据」的包装：所有腿都从它走，别的变量一个都不许漏进来"; \
	e() { env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME ALPHA_KEY=alpha-key-1234 BETA_KEY=beta-key-5678 "$$@"; }; \
	: "⑥ 反腿：没给 env ⇒ provider / 端点 / 凭据还是设置里那一条"; \
	out=$$(e $$bin $$cfg --print-config 2>&1); \
	echo "$$out" | grep -q "^provider = alpha  (source: dsh-settings)" || { echo "FAIL: 没给 env 时 provider 应当还是设置里的 alpha"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^api_key = alp…1234  (source: dsh-settings)" || { echo "FAIL: 没给 env 时密钥应当来自设置里的 ALPHA_KEY"; echo "$$out" | head -12; exit 1; }; \
	: "① env 压过设置，且路线（端点 / 凭据 / 协议）跟着这家走"; \
	out=$$(e UYA_AGENT_PROVIDER=beta $$bin $$cfg --print-config 2>&1); \
	echo "$$out" | grep -q "^provider = beta  (source: env)" || { echo "FAIL: UYA_AGENT_PROVIDER=beta 没生效"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^base_url = https://beta.example/v1" || { echo "FAIL: 端点没跟着 env 给的提供方走（请求会打在 alpha 上）"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^api_key = bet…5678" || { echo "FAIL: 凭据没跟着 env 给的提供方走"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^api = openai-completions" || { echo "FAIL: 线协议没跟着 env 给的提供方走"; echo "$$out" | head -12; exit 1; }; \
	: "② cli 压过 env"; \
	out=$$(e UYA_AGENT_PROVIDER=beta $$bin $$cfg --provider alpha --print-config 2>&1); \
	echo "$$out" | grep -q "^provider = alpha  (source: cli)" || { echo "FAIL: --provider alpha 没压过 env 里的 beta"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^base_url = https://alpha.example/v1" || { echo "FAIL: cli 压过 env 之后端点没跟着回 alpha"; exit 1; }; \
	echo "$$out" | grep -q "^api_key = alp…1234" || { echo "FAIL: cli 压过 env 之后凭据没跟着回 alpha"; exit 1; }; \
	: "③ 显式优先：env 钉住的 beta 不许被 --model 跨提供方回退换掉（a-plain 只在 alpha 下）"; \
	out=$$(e UYA_AGENT_PROVIDER=beta $$bin $$cfg --model a-plain --print-config 2>&1); \
	echo "$$out" | grep -q "^provider = beta  (source: env)" || { echo "FAIL: env 给的提供方被 --model 的跨提供方回退改掉了"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^model = a-plain" || { echo "FAIL: --model a-plain 的模型名不对"; exit 1; }; \
	echo "$$out" | grep -q "^base_url = https://beta.example/v1" || { echo "FAIL: 回退发生之后端点也跟着跑了"; exit 1; }; \
	: "④ env 给全两个 ⇒ 按二元组定稿（窗口来自 beta 下那一条）"; \
	out=$$(e UYA_AGENT_PROVIDER=beta UYA_AGENT_MODEL=a-think $$bin $$cfg --print-config 2>&1); \
	echo "$$out" | grep -q "^model = a-think  (source: env)" || { echo "FAIL: UYA_AGENT_MODEL 没生效（或来源没印成 env）"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^context_window = 444000  (source: dsh-settings)" || { echo "FAIL: 窗口没有按 (provider, model) 二元组取（同名模型跨提供方时能力各是各的）"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^efforts = off, low" || { echo "FAIL: 档位清单没按 beta 下的 a-think 取"; exit 1; }; \
	: "⑤ 两处不许猜：解析不出凭据 ⇒ 清空；没声明 baseURL ⇒ 端点一个字节不动"; \
	out=$$(e UYA_AGENT_PROVIDER=gamma $$bin $$cfg --print-config 2>&1); \
	echo "$$out" | grep -q "warning: provider gamma 没解析出凭据" || { echo "FAIL: 新提供方解析不出凭据时没有告警"; exit 1; }; \
	echo "$$out" | grep -q "^api_key = (none)" || { echo "FAIL: 旧提供方的密钥被沿用了（凭据泄露）"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "^base_url = https://alpha.example/v1" || { echo "FAIL: gamma 没声明 baseURL，端点就该保持不动（不许清空也不许猜）"; exit 1; }; \
	: "⑦ 与 --provider P 同口径（除来源标签外逐字节相同）"; \
	e UYA_AGENT_PROVIDER=beta $$bin $$cfg --print-config > $$home/env.txt 2>&1; \
	e $$bin $$cfg --provider beta --print-config > $$home/cli.txt 2>&1; \
	sed 's/^provider = beta  (source: env)$$/provider = beta  (source: PIN)/' $$home/env.txt > $$home/env.norm; \
	sed 's/^provider = beta  (source: cli)$$/provider = beta  (source: PIN)/' $$home/cli.txt > $$home/cli.norm; \
	cmp -s $$home/env.norm $$home/cli.norm || { echo "FAIL: env 与 cli 两条路的 provider 口径不一致"; diff $$home/env.norm $$home/cli.norm | head -20; exit 1; }; \
	: "⑧ --resume 仍跟随会话记录（env 是默认路线，不是钉子）"; \
	sid=session-00000000-0000-4000-8000-000000000090; \
	mkdir -p $$home/agent/sessions/--selftest-p90--/$$sid; \
	printf '{"type":"session","version":0,"id":"%s","createdAt":1790000000000,"cwd":"%s","delegationDepth":0,"agentPreset":"standard","model":"a-plain","provider":"uya-agent"}\n{"type":"user/message","seq":0,"time":1,"data":{"content":[{"type":"text","text":"hello"}]}}\n{"type":"session/model","seq":1,"time":2,"data":{"provider":"alpha","model":"a-plain"}}\n' "$$sid" "$(CURDIR)" > $$home/agent/sessions/--selftest-p90--/$$sid/session.jsonl; \
	out=$$(printf '/model\n/exit\n' | e UYA_AGENT_PROVIDER=beta $$bin $$cfg --no-tui --quiet --resume $$sid 2>&1); \
	echo "$$out" | grep -q "\[session\] 模型跟随会话：a-plain" || { echo "FAIL: --resume 没有跟随会话记录的模型"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "model      a-plain  ·  provider alpha" || { echo "FAIL: 恢复出来的路线不是会话记录那一条（env 不该钉住它）"; echo "$$out" | head -12; exit 1; }; \
	echo "$$out" | grep -q "provider beta" && { echo "FAIL: env 给的提供方把会话记录的路线顶掉了"; echo "$$out" | head -12; exit 1; }; \
	echo "e2e-provider: 通过（env 压过设置且路线跟随 / cli 压过 env / 显式优先不回退 / 二元组定稿能力 / 凭据与端点两处不猜 / 反腿未给 env 照旧 / 与 --provider 同口径 / --resume 仍跟随会话）"

# P150：`--provider-config` —— 一份 YAML 里的多提供方（离线，不需要网络与 key）。
# 判据跑在 `scripts/e2e_provider_config.sh` 里（真二进制 + 真 YAML 夹具）：选提供方
# （显式 / default: / agent-default-model / 唯一一家）、非 TTY 下多提供方必须报错、
# 模型跟随（agent-default-model.model 或 models[0].id）、凭据四档来源与
# `apiKey:` 明文兜底、`--no-dsh-config` 也能用、文件坏了当场失败。
e2e-provider-config: build
	@bash scripts/e2e_provider_config.sh "$(CURDIR)/$(OUT)"

# P151：shell 补全（bash/zsh）—— 生成脚本、候选值域、错误路径与自包含（复制品可用）。
e2e-completion: build
	@bash scripts/e2e_completion.sh "$(CURDIR)/$(OUT)"

# P81：**上下文窗口的来源链**（离线，真二进制 + 真 settings.yaml）。
# 四档来源：目录条目（dsh-settings）< `uya-agent.contextWindows`（uya-agent）<
# `UYA_AGENT_CONTEXT_WINDOW`（env）< `--context-window`（cli）；都没有就沿用。
# 判据：
#   ① 目录条目；② 映射压过目录条目（含 `提供方/名字` 精确口径）；③ env 压过映射
#   （env 另认 K/M/G **十进制**单位：`256K`=256000、`1G`=1000000000）；④ cli 压过
#   env；⑤ **两个 flag 的先后顺序无关**（以前是「谁在后面谁赢」，同一对参数
#   结果不同 —— 这条是回归腿）；⑥ 非法值：CLI 报错退出（usage），env 只告警并忽略，
#   设置里那条被跳过并计数（映射不认单位：`bad-one: 256K` 仍算非法）；
#   ⑦ `--no-dsh-config` 不读映射，什么都没有时是 `-1 (unknown)`；
#   ⑧ 人这一侧的出口：/model 报告的 ctx 行带来源，沿用要说出来。
# ⚠ 一律 `env -i` 起：宿主环境里的 `UYA_AGENT_MODEL` / `UYA_AGENT_BASE_URL` 之类会把这些
#   判据搅在一起（本仓的 e2e 目标里就属它最依赖「干净的机器」）。
e2e-ctxwindow: build
	@set -e; \
	home=build/selftest_p80_e2e; rm -rf $$home; mkdir -p $$home; \
	printf 'llm-pi-ai:\n  providers:\n    {\n      alpha:\n        {\n          api: openai-responses,\n          baseURL: https://alpha.example/v1,\n          apiKeyEnv: ALPHA_KEY,\n          models:\n            [\n              { id: w-one, contextWindow: 111000 },\n              { id: w-two },\n              { id: w-five, contextWindow: 222000 },\n              { id: w-six }\n            ]\n        }\n    }\nagent-default-model:\n  provider: alpha\n  model: w-one\nui-theme:\n  preference: dark\nuya-agent:\n  contextWindows:\n    w-one: 555000\n    alpha/w-two: 666000\n    bad-one: 256K\n' > $$home/settings.yaml; \
	run() { env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config "$$@"; }; \
	: "① 映射没写、目录条目写了 ⇒ dsh-settings"; \
	out=$$(run --model w-five 2>&1); \
	echo "$$out" | grep -q "context_window = 222000  (source: dsh-settings)" || { echo "FAIL: 目录条目的 contextWindow 没生效"; echo "$$out"; exit 1; }; \
	: "② 映射压过目录条目（111000 被 555000 盖掉）"; \
	out=$$(run 2>&1); \
	echo "$$out" | grep -q "context_window = 555000  (source: uya-agent)" || { echo "FAIL: uya-agent.contextWindows 没压过目录条目"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "context_window_map = 2 model(s)  (skipped 1 entry/entries" || { echo "FAIL: 映射的条数/跳过计数不对"; echo "$$out"; exit 1; }; \
	out=$$(run --model w-two 2>&1); \
	echo "$$out" | grep -q "context_window = 666000  (source: uya-agent)" || { echo "FAIL: \`提供方/名字\` 那条映射没查到（目录条目里 w-two 没有窗口）"; echo "$$out"; exit 1; }; \
	: "③ env 压过映射；④ cli 压过 env"; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME UYA_AGENT_CONTEXT_WINDOW=123456 $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config --model w-two 2>&1); \
	echo "$$out" | grep -q "context_window = 123456  (source: env)" || { echo "FAIL: UYA_AGENT_CONTEXT_WINDOW 没压过映射"; echo "$$out"; exit 1; }; \
	: "③b env 的 K/M/G 单位（十进制进位：K=1000 / M=1e6 / G=1e9）"; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME UYA_AGENT_CONTEXT_WINDOW=256K $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config --model w-two 2>&1); \
	echo "$$out" | grep -q "context_window = 256000  (source: env)" || { echo "FAIL: UYA_AGENT_CONTEXT_WINDOW=256K 应当是 256000（十进制，不是 256）"; echo "$$out"; exit 1; }; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME UYA_AGENT_CONTEXT_WINDOW=1G $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config --model w-two 2>&1); \
	echo "$$out" | grep -q "context_window = 1000000000  (source: env)" || { echo "FAIL: UYA_AGENT_CONTEXT_WINDOW=1G 应当是 1000000000"; echo "$$out"; exit 1; }; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME UYA_AGENT_CONTEXT_WINDOW=123456 $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config --model w-two --context-window 99999 2>&1); \
	echo "$$out" | grep -q "context_window = 99999  (source: cli)" || { echo "FAIL: --context-window 没压过 env"; echo "$$out"; exit 1; }; \
	: "⑤ 顺序无关：同一对参数、两种顺序，整份 --print-config 逐字节相同"; \
	run --model w-two --context-window 99999 > $$home/order-a.txt 2>&1; \
	run --context-window 99999 --model w-two > $$home/order-b.txt 2>&1; \
	cmp -s $$home/order-a.txt $$home/order-b.txt || { echo "FAIL: --model 与 --context-window 的先后顺序会改变结果"; diff $$home/order-a.txt $$home/order-b.txt | head -20; exit 1; }; \
	grep -q "context_window = 99999  (source: cli)" $$home/order-a.txt || { echo "FAIL: 顺序 A 里 cli 的窗口没生效"; exit 1; }; \
	: "⑥ 非法值：CLI 报错退出（usage），env 只告警并忽略（256KB 不是单位写法）"; \
	if run --context-window abc >/dev/null 2>&1; then \
		echo "FAIL: --context-window abc 应当报错退出"; exit 1; \
	fi; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME UYA_AGENT_CONTEXT_WINDOW=256KB $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config 2>&1); \
	echo "$$out" | grep -q "warning: UYA_AGENT_CONTEXT_WINDOW 不是正整数" || { echo "FAIL: 非法 env 值没有告警"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "context_window = 555000  (source: uya-agent)" || { echo "FAIL: 非法 env 值被忽略之后应当回落到映射"; echo "$$out"; exit 1; }; \
	: "⑦ --no-dsh-config：映射不读；一次都没人给过就是 -1 (unknown)"; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(CURDIR)/$(OUT) --no-dsh-config --no-dsh-writeback --api-key dummy-key --print-config 2>&1); \
	echo "$$out" | grep -q "context_window = -1 (unknown)  (source: default)" || { echo "FAIL: 没有来源时窗口应当印成 -1 (unknown)（不许把 -1 当 usize 印成天文数字）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "context_window_map = 0 model(s)  (--no-dsh-config: settings not read)" || { echo "FAIL: --no-dsh-config 时不该读 contextWindows（且要说明）"; echo "$$out"; exit 1; }; \
	: "⑧ 人这一侧的出口：/model 报告的 ctx 行带来源，沿用要说出来"; \
	out=$$(printf '/model\n/exit\n' | env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --no-tui --quiet 2>&1); \
	echo "$$out" | grep -q "ctx        555000  (source: uya-agent)" || { echo "FAIL: /model 报告没有印出窗口与来源"; echo "$$out"; exit 1; }; \
	out=$$(printf '/model w-six\n/model\n/exit\n' | env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --no-tui --quiet 2>&1); \
	echo "$$out" | grep -q "ctx        555000  (source: default，沿用上一个模型的值)" || { echo "FAIL: 切到没有窗口的模型之后应当说清是「沿用」，不许照抄上一个模型的来源"; echo "$$out"; exit 1; }; \
	echo "e2e-ctxwindow: 通过（目录条目 < 映射 < env < cli；env 认 K/M/G 十进制单位；顺序无关；非法值 CLI 拒·env 忽略·设置跳过并计数；--no-dsh-config 不读映射；-1 (unknown) 口径；/model 报告的 ctx 行）"

# P84：**收图能力位**（离线，真二进制 + 真 settings.yaml + 真 PNG）。
#   口径是「默认支持」：出厂就是开，只有**明确说不支持**才关 ——
#     ① 目录条目 `input:` 含 image ⇒ 开；**存在但不含**（`[text]`）⇒ **关**（以前只 OR 真、
#        从不清零，切到纯文本模型照收图，收下的必然 400）；**整键没写** ⇒ 沿用（默认支持）；
#     ② 纯 env 路线（`--no-dsh-config` + `UYA_AGENT_MODEL`）**零配置**就能挂图 —— 本轮的正题；
#     ③ `UYA_AGENT_INPUT_IMAGE=0`（env）与 `--input-image` / `--no-input-image`（cli）是**钉子**：
#        压过目录条目、且切模型也不动；
#     ④ 非法值只告警并忽略（绝不静默当开）；
#     ⑤ `--print-config` 的 `input_image = … (source: …)` 四档逐条可证。
#   图是 45 字节的**真 PNG**（IHDR 1×1）：`printf` 八进制写出，不往仓里加二进制夹具。
#   ②b 另有一张 33 字节的 **2K 文件头**（IHDR 2560×1600，CRC 是 0）：踩坑 167 的端到端
#      判据 —— 修前像素缺省是 640000，2K 屏截图必然被拒；判定层只读文件头，所以够用。
#   ②c P161：`/image clear` 清掉**还没发出去**的待发图 —— 判据钉三条腿：清掉之后
#      裸 `/image` 报 0 张、**同一张图还能再挂上**（只丢引用不删盘）、空表再清要**明说**
#      没得清（不许静默）。顺带数回执张数：两次「已清掉 1 张」一次都不能漏。
#   ⚠ 一律 `env -i` 起（宿主导出的 `UYA_AGENT_*` 会把这几条判据搅在一起，同 e2e-ctxwindow）。
# 夹具根必须落在**任何 git 仓之外**（mktemp 到 /tmp，唯一后缀，收尾删）：这条腿以前把
# 夹具建在仓库里（build/selftest_p84_e2e），跑 REPL 的会话会给自己建一条
# `<仓根>/.git/dsh-worktrees/session-<新 id>` 并搬进去（session.uya 的 sess_ws_key
# 纯字符串折叠 + P144 的工作区归类），于是别的树上次跑这条腿留下的 index.jsonl 会把
# cwd 指回那棵早已删除的 worktree ⇒ 本次再跑继承到别人的 workspace 路径，相对图片
# 路径解析到不存在的目录（与二进制版本无关，实测同红）。挪出 git 仓后 P144 那条路
# 无从命中。HOME 一并指临时根：本腿判据不依赖宿主 HOME，/image 用的是绝对路径。
e2e-inputimage: build
	@set -e; \
	root=$$(mktemp -d /tmp/uya-e2e-inputimage.XXXXXX); \
	cleanup() { rm -rf $$root; }; \
	trap cleanup EXIT; \
	home=$$root/home; mkdir -p $$home/att; \
	printf 'llm-pi-ai:\n  providers:\n    {\n      alpha:\n        {\n          api: openai-responses,\n          baseURL: https://alpha.example/v1,\n          apiKeyEnv: ALPHA_KEY,\n          models:\n            [\n              { id: a-vision, input: [ text, image ] },\n              { id: a-plain, input: [ text ] },\n              { id: a-none }\n            ]\n        }\n    }\nagent-default-model:\n  provider: alpha\n  model: a-vision\n' > $$home/settings.yaml; \
	printf '\211PNG\015\012\032\012\000\000\000\015IHDR\000\000\000\001\000\000\000\001\010\002\000\000\000\220wS\336\000\000\000\000IEND\256B\140\202' > $$home/att/one.png; \
	printf '\211PNG\015\012\032\012\000\000\000\015IHDR\000\000\012\000\000\000\006\100\000\000\000\000\000\000\000\000\000' > $$home/att/twok.png; \
	run() { env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key "$$@"; }; \
	: "① 目录条目：含 image ⇒ 开；存在但不含 ⇒ 关；整键没写 ⇒ 沿用（默认支持）"; \
	out=$$(run --print-config 2>&1); \
	echo "$$out" | grep -q "^input_image = true  (source: dsh-settings)" || { echo "FAIL: \`input: [text, image]\` 没被认成支持"; echo "$$out"; exit 1; }; \
	out=$$(run --print-config --model a-plain 2>&1); \
	echo "$$out" | grep -q "^input_image = false  (source: dsh-settings)" || { echo "FAIL: \`input: [text]\` 是**明确声明不支持**，必须真的关掉（以前只 OR 真、从不清零）"; echo "$$out"; exit 1; }; \
	out=$$(run --print-config --model a-none 2>&1); \
	echo "$$out" | grep -q "^input_image = true  (source: default；没有声明过 ⇒ 默认支持)" || { echo "FAIL: 整键没写 \`input:\` 时应当沿用「默认支持」，且来源不许冒称 dsh-settings"; echo "$$out"; exit 1; }; \
	: "② 纯 env 路线**零配置**就能挂图（本轮的正题：以前这里必被拒）"; \
	out=$$(printf '/image %s\n/exit\n' "$$home/att/one.png" | env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root UYA_AGENT_MODEL=my-vlm $(CURDIR)/$(OUT) --no-dsh-config --agent-home $$home/agent2 --no-dsh-writeback --api-key k --base-url http://127.0.0.1:1/v1 --no-tui --quiet 2>&1); \
	echo "$$out" | grep -q "已挂上：" || { echo "FAIL: 纯 env 路线（默认支持）应当能挂上图，实际被拒了"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "图片 image/png" || { echo "FAIL: 挂上的图没有逐项元数据行"; echo "$$out"; exit 1; }; \
	: "②b 2K 屏截图（2560×1600）必须收下（踩坑 167：修前被像素预算当场拒）"; \
	out=$$(printf '/image %s\n/exit\n' "$$home/att/twok.png" | env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root UYA_AGENT_MODEL=my-vlm $(CURDIR)/$(OUT) --no-dsh-config --agent-home $$home/agent4 --no-dsh-writeback --api-key k --base-url http://127.0.0.1:1/v1 --no-tui --quiet 2>&1); \
	echo "$$out" | grep -q "已挂上：" || { echo "FAIL: 2K 截图被拒了（缺省像素上限还是 640000？）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "2560×1600" || { echo "FAIL: 2K 图挂上后占位行没有真尺寸"; echo "$$out"; exit 1; }; \
	: "②c P161：/image clear 清掉**还没发出去**的待发图（只丢引用，盘上字节还在）"; \
	out=$$(printf '/image %s\n/image\n/image clear\n/image\n/image %s\n/image clear\n/image clear\n/exit\n' "$$home/att/one.png" "$$home/att/one.png" | env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root UYA_AGENT_MODEL=my-vlm $(CURDIR)/$(OUT) --no-dsh-config --agent-home $$home/agent3 --no-dsh-writeback --api-key k --base-url http://127.0.0.1:1/v1 --no-tui --quiet 2>&1); \
	echo "$$out" | grep -q "待发图片 1 张" || { echo "FAIL: 挂上一张后裸 /image 应报待发图片 1 张"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "待发图片 0 张" || { echo "FAIL: /image clear 之后裸 /image 应报待发图片 0 张"; echo "$$out"; exit 1; }; \
	[ "$$(echo "$$out" | grep -c "已挂上：")" = "2" ] || { echo "FAIL: 清掉后同一张图应还能再挂上（盘上字节不许删）"; echo "$$out"; exit 1; }; \
	[ "$$(echo "$$out" | grep -c "已清掉 1 张待发图片")" = "2" ] || { echo "FAIL: /image clear 的回执张数不对或漏报"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "没有待发图片可清" || { echo "FAIL: 空表再 /image clear 必须明确说没得清（不许静默）"; echo "$$out"; exit 1; }; \
	: "③ 钉子：env=0 压过目录的「支持」；cli 压过 env；--no-input-image 压过目录"; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root UYA_AGENT_INPUT_IMAGE=0 $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config 2>&1); \
	echo "$$out" | grep -q "^input_image = false  (source: env)" || { echo "FAIL: UYA_AGENT_INPUT_IMAGE=0 没压过目录条目里的「支持」"; echo "$$out"; exit 1; }; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root UYA_AGENT_INPUT_IMAGE=0 $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config --input-image 2>&1); \
	echo "$$out" | grep -q "^input_image = true  (source: cli)" || { echo "FAIL: --input-image 没压过 env"; echo "$$out"; exit 1; }; \
	out=$$(run --print-config --no-input-image 2>&1); \
	echo "$$out" | grep -q "^input_image = false  (source: cli)" || { echo "FAIL: --no-input-image 没压过目录里的「支持」"; echo "$$out"; exit 1; }; \
	: "③b 钉子切模型也不动（显式优先）"; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root UYA_AGENT_INPUT_IMAGE=0 $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config --model a-vision 2>&1); \
	echo "$$out" | grep -q "^input_image = false  (source: env)" || { echo "FAIL: env 给的钉子被 --model 的目录条目覆盖了"; echo "$$out"; exit 1; }; \
	: "④ 非法值只告警并忽略（绝不静默当开）」"; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root UYA_AGENT_INPUT_IMAGE=maybe $(CURDIR)/$(OUT) --dsh-home $$home --agent-home $$home/agent --no-dsh-writeback --api-key dummy-key --print-config --model a-plain 2>&1); \
	echo "$$out" | grep -q "warning: UYA_AGENT_INPUT_IMAGE 取值须为" || { echo "FAIL: 非法 env 值没有告警"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "^input_image = false  (source: dsh-settings)" || { echo "FAIL: 非法 env 值被忽略之后应当回落到目录条目"; echo "$$out"; exit 1; }; \
	: "⑤ 人这一侧的出口：/model 报告的 image 行（含「要收图」的出口名）」"; \
	out=$$(printf '/model\n/exit\n' | run --no-input-image --no-tui --quiet 2>&1); \
	echo "$$out" | grep -q "^image      off  (source: cli" || { echo "FAIL: /model 报告没有 image 行"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "要收图：--input-image 或 UYA_AGENT_INPUT_IMAGE=1" || { echo "FAIL: 关掉收图时没给出怎么打开的出口"; echo "$$out"; exit 1; }; \
	out=$$(printf '/model\n/exit\n' | run --no-tui --quiet 2>&1); \
	echo "$$out" | grep -q "^image      on  (source: dsh-settings)" || { echo "FAIL: 目录声明支持时 image 行应当印 on + dsh-settings"; echo "$$out"; exit 1; }; \
	echo "e2e-inputimage: 通过（默认支持；目录三态；纯 env 零配置可挂图；2K 截图收得下；/image clear 清得掉待发图且不删盘；env/cli 钉住且切模型不动；非法值告警忽略；--print-config 与 /model 两个出口）"

# P71：**人运行中切模型/强度 ⇒ 这份选择写回 DSH 设置**（离线，真二进制 + 真 settings.yaml）
#   对齐 DSH 自己的行为：`selectModel` → `agentDefaultModel.saveSelection()` → 同一个
#   `agent-default-model` 节。判据都是**文件本身**（textcmp 对照副本），不是回执文案：
#     ① 两个提供方的夹具带注释 + 兄弟节；`/model beta/a-think` 之后：那三行变了，
#        **注释与兄弟节逐字节不变**（`cmp` 只允许差异出现在节里 —— 用「去掉节之后相同」验）；
#     ② `/effort low` 之后 `reasoningEffort` 跟着落；
#     ③ **反腿**：`--model X`（CLI，一次性）一个字节都不写 —— 与 ① 共用同一份夹具快照；
#     ④ **反腿**：`--no-dsh-config` 不写；`--no-dsh-writeback` 不写（且 print-config 说清来源）；
#     ⑤ **反腿**：目录里没有 settings.yaml ⇒ 不新建、只留一行回执；
#     ⑥ **反腿**：flow 写法的节 ⇒ 拒写、文件逐字节不变（不猜、也不整份重写）。
# 为什么要 --no-worktree（P111 之后出厂就开）：这一轮判的是**文件本身**（`grep` 那几行
# 直接读 `$$home/settings.yaml`），而 `$$home` 是相对路径、worktree 会在开会话时 chdir 走
# —— 写回目标跟着搬到 worktree 下面，主检出里那份一个字节都不动，① 立刻红（与 e2e-model
# 同一个根因）。判据读的是**这个目录**里的文件，就不许工作目录先被搬走。
e2e-model-save: build
	@set -e; \
	home=build/selftest_p71_save; rm -rf $$home; mkdir -p $$home; \
	printf '# 顶层注释：写回必须保留它\nui-theme:\n  preference: dark\nagent-default-model:\n  provider: alpha\n  model: a-plain\n  reasoningEffort: high\nllm-pi-ai:\n  providers:\n    {\n      alpha:\n        {\n          api: openai-responses,\n          baseURL: https://alpha.example/v1,\n          models:\n            [\n              { id: a-plain, contextWindow: 111000 },\n              { id: a-think, contextWindow: 222000, reasoningEfforts: { off: none, low: low, high: high } }\n            ]\n        },\n      beta:\n        {\n          api: openai-completions,\n          baseURL: https://beta.example/v1,\n          models:\n            [\n              { id: a-think, contextWindow: 444000, reasoningEfforts: { off: none, low: low, high: high } }\n            ]\n        }\n    }\n' > $$home/settings.yaml; \
	run="$(CURDIR)/$(OUT) --dsh-home $$home --no-tui --quiet --api-key dummy-key --no-worktree"; \
	cp $$home/settings.yaml $$home/snap0; \
	: "① 人敲 /model：三行跟着改，注释与兄弟节逐字节不变"; \
	out=$$(printf '/model beta/a-think\n/effort low\n/exit\n' | $$run 2>&1); \
	echo "$$out" | grep -q "已写回" || { echo "FAIL: /model 之后没有写回回执"; echo "$$out"; exit 1; }; \
	grep -q "^  provider: beta$$" $$home/settings.yaml || { echo "FAIL: provider 没写回"; cat $$home/settings.yaml; exit 1; }; \
	grep -q "^  model: a-think$$" $$home/settings.yaml || { echo "FAIL: model 没写回"; cat $$home/settings.yaml; exit 1; }; \
	grep -q "^  reasoningEffort: low$$" $$home/settings.yaml || { echo "FAIL: reasoningEffort 没写回"; cat $$home/settings.yaml; exit 1; }; \
	grep -q "^# 顶层注释：写回必须保留它$$" $$home/settings.yaml || { echo "FAIL: 顶层注释被写回弄丢了"; cat $$home/settings.yaml; exit 1; }; \
	grep -q "^ui-theme:$$" $$home/settings.yaml || { echo "FAIL: 兄弟节 ui-theme 被写回弄丢了"; cat $$home/settings.yaml; exit 1; }; \
	grep -q "a-plain, contextWindow: 111000" $$home/settings.yaml || { echo "FAIL: llm-pi-ai 那一大块被写回弄丢了"; cat $$home/settings.yaml; exit 1; }; \
	: "①b 行数不变 = 只改了值、没增删任何一行"; \
	a=$$(wc -l < $$home/snap0); b=$$(wc -l < $$home/settings.yaml); \
	[ "$$a" = "$$b" ] || { echo "FAIL: 写回改了行数（$$a → $$b）——叶级替换不该增删行"; exit 1; }; \
	: "② 反腿：CLI 的 --model/--effort 是**一次性**的，一个字节都不许写"; \
	cp $$home/settings.yaml $$home/snap1; \
	$$run --model a-plain --effort high --print-config >/dev/null 2>&1; \
	cmp -s $$home/snap1 $$home/settings.yaml || { echo "FAIL: CLI 的 --model/--effort 把设置写了（那是一次性的）"; exit 1; }; \
	: "③ 反腿：--no-dsh-writeback 之后 /model 不写（且 print-config 说实话）"; \
	out=$$($$run --no-dsh-writeback --print-config 2>&1); \
	echo "$$out" | grep -q "dsh_writeback = off  (source: cli)" || { echo "FAIL: --no-dsh-writeback 没生效"; echo "$$out"; exit 1; }; \
	printf '/model alpha/a-plain\n/exit\n' | $$run --no-dsh-writeback >/dev/null 2>&1; \
	cmp -s $$home/snap1 $$home/settings.yaml || { echo "FAIL: --no-dsh-writeback 之后仍然写了设置"; exit 1; }; \
	out=$$($$run --print-config 2>&1); \
	echo "$$out" | grep -q "dsh_writeback = on  (source: default)" || { echo "FAIL: 默认应当是开"; echo "$$out"; exit 1; }; \
	: "③b env 那一档（UYA_AGENT_DSH_WRITEBACK=0）"; \
	out=$$(UYA_AGENT_DSH_WRITEBACK=0 $$run --print-config 2>&1); \
	echo "$$out" | grep -q "dsh_writeback = off  (source: env)" || { echo "FAIL: UYA_AGENT_DSH_WRITEBACK=0 没生效"; echo "$$out"; exit 1; }; \
	: "④ 反腿：--no-dsh-config 不写（压根没读设置）"; \
	printf '/model alpha/a-plain\n/exit\n' | $$run --no-dsh-config >/dev/null 2>&1; \
	cmp -s $$home/snap1 $$home/settings.yaml || { echo "FAIL: --no-dsh-config 之后仍然写了设置"; exit 1; }; \
	: "⑤ 反腿：目录里没有 settings.yaml ⇒ 不新建、只留一行说明"; \
	none=build/selftest_p71_none; rm -rf $$none; mkdir -p $$none; \
	out=$$(printf '/model a-think\n/exit\n' | $(CURDIR)/$(OUT) --dsh-home $$none --no-tui --quiet --api-key dummy-key --no-worktree 2>&1); \
	echo "$$out" | grep -q "没有 settings.yaml" || { echo "FAIL: 缺设置文件时没有留下可见说明"; echo "$$out"; exit 1; }; \
	[ -z "$$(ls -A $$none)" ] || { echo "FAIL: 缺设置文件时我们新建了东西：$$(ls -A $$none)"; exit 1; }; \
	: "⑥ 反腿：flow 写法的节 ⇒ 拒写且文件逐字节不变"; \
	flow=build/selftest_p71_flow; rm -rf $$flow; mkdir -p $$flow; \
	printf 'agent-default-model: {provider: alpha, model: a-plain}\nllm-pi-ai:\n  providers: { alpha: { api: openai-completions, baseURL: "https://alpha.example/v1", models: [ { id: b-think } ] } }\n' > $$flow/settings.yaml; \
	cp $$flow/settings.yaml $$flow/snap; \
	out=$$(printf '/model b-think\n/exit\n' | $(CURDIR)/$(OUT) --dsh-home $$flow --no-tui --quiet --api-key dummy-key --no-worktree 2>&1); \
	echo "$$out" | grep -q "不是块状写法" || { echo "FAIL: flow 节没有被拒（应当留一行说明）"; echo "$$out"; exit 1; }; \
	cmp -s $$flow/snap $$flow/settings.yaml || { echo "FAIL: 被拒之后文件被改了"; exit 1; }; \
	echo "e2e-model-save: 通过（/model 与 /effort 写回那三行 + 注释与兄弟节逐字节保留 + 行数不变 / CLI 一次性不写 / --no-dsh-writeback 与 env 两档 / --no-dsh-config 不写 / 缺文件不新建 / flow 节拒写）"

# P37：**切模型要连端点与凭据一起跟随**（离线，真终端 + 两个假网关，不联网）
#   用户报的症状是「中途切换不了模型」：切换看起来成功了（信息行/model 报告都变了），
#   但请求**继续发往旧提供方的端点、还带着旧提供方的密钥** —— 于是表现为「切了没反应 /
#   401 / 回答还是旧模型的」。根因是 agent_model_apply 只搬 contextWindow 一类的**能力**，
#   从不重解析 base_url / api_key / api_style（模型目录故意不存 baseURL，见 §16 踩坑 96）。
#   两条腿（`--mode text` 带参命令 / `--mode overlay` 浮层），判据都是**屏幕 + 网关记账**：
#     ① 回合被一条慢 bash 撑住时敲 /model <另一提供方的模型> ⇒ **回合结束前**信息行就变了；
#     ② 之后那条请求打到**新提供方**的网关（旧网关不再收到请求）；
#     ③ 那条请求带的是**新提供方**的 `Authorization`（旧密钥绝不跨提供方发出）；
#     ④ 那一轮的答案是新提供方给的（屏幕上 PROV-B-ANSWER）。
#   对照旧行为：请求继续打到 prov-a（假网关的 stderr 记账里看得见）、带 prov-a 的 key，
#   于是屏幕上永远只有 PROV-A-ANSWER；带参那条还会被当成**给模型的文本**（`/model b-two`
#   出现在请求体里）。两个假网关的记账是各自独立的，所以「打到哪」是硬事实不是推断。
#   ⚠ 夹具目录必须**每次都不一样**（下面用 mktemp）：这条腿的 DSH home 是 `<ws>/dsh`，
#   两次并发跑共用同一个目录时，开头那句 `rm -rf` 会把**另一次正在跑的同一腿**的设置
#   文件一起抽走 —— 而切换那一刻 `agent_route_apply` 要**再读一次** settings.yaml
#   （模型目录是启动时读的，早就成功了），于是那条腿必红：`switch_visible True` +
#   `final_screen_has_b_answer False` + 屏幕上回执说端点没跟上。共享机器上「同一腿被
#   跑两次」就是这个形状（本轮实测：切换前手工把 settings.yaml 抽掉 ⇒ 那组判据逐条
#   复现），不是产品回归。
#   ⚠ 也别图省事写成 `selftest_p37_route.$$`：recipe 里的 `$` 会被 make **展开一次**，
#   `$$` 到 shell 只剩一个字面的 `$`（实测 `make -n` 印出 `ws=build/selftest_p37_route.$`），
#   目录于是恒定同名 —— 看着像按进程隔离、其实一点没隔离。真要 shell 的 PID 得写
#   `$$$$`；这里直接 mktemp 更稳（不依赖 PID 语义，也不会撞名）。与 :1099 那句
#   「一律 `env -i` 起」同族：都是「写法看着对、展开/继承之后不是那回事」。
e2e-model-route: build
	@set -e; \
	ws=$$(mktemp -d "$(CURDIR)/build/selftest_p37_route.XXXXXX"); \
	python3 testdata/mock_gateway_route.py 10 > $$ws/gw.log 2>&1 & \
	gw=$$!; \
	trap "kill $$gw 2>/dev/null || true; rm -rf $$ws" EXIT; \
	sleep 1.2; \
	pa=$$(awk '/^PORT-A/{print $$2}' $$ws/gw.log); \
	pb=$$(awk '/^PORT-B/{print $$2}' $$ws/gw.log); \
	[ -n "$$pa" ] && [ -n "$$pb" ] || { echo "FAIL: 假网关没打印两个端口"; cat $$ws/gw.log; exit 1; }; \
	UYA_BIN=$(OUT) python3 testdata/pty_drive_model.py --port-a $$pa --port-b $$pb \
		--workspace $$ws/overlay --mode overlay --slow 10; \
	kill -0 $$gw 2>/dev/null || { echo "FAIL: 假网关在第一条腿里就退出了"; cat $$ws/gw.log; exit 1; }; \
	: "② 网关侧硬事实：prov-a 只该收到第一条（撑回合那条），之后全打 prov-b"; \
	a_after=$$(grep -c "^GW-PROV-A #" $$ws/gw.log || true); \
	b_hits=$$(grep -c "^GW-PROV-B #" $$ws/gw.log || true); \
	[ "$$b_hits" -ge 1 ] || { echo "FAIL: prov-b 的网关一条请求都没收到（切换没换端点）"; cat $$ws/gw.log; exit 1; }; \
	: "③ 密钥不跨提供方：prov-b 收到的每一条都必须是 B 的 key"; \
	if grep "^GW-PROV-B #" $$ws/gw.log | grep -qv "auth=Bearer key-of-prov-b"; then \
		echo "FAIL: prov-b 的网关收到了不是它自己的密钥（切完还带着旧提供方的 key）"; \
		grep "^GW-PROV-B #" $$ws/gw.log; exit 1; \
	fi; \
	if grep "^GW-PROV-B #" $$ws/gw.log | grep -q "key-of-prov-a"; then \
		echo "FAIL: prov-a 的密钥被发到了 prov-b 的主机（凭据泄露）"; exit 1; \
	fi; \
	echo "e2e-model-route: 通过（回合运行中切换当场生效 + 请求改打新提供方 + 换用新提供方的密钥）"

# P188：**模型自己切模型/提供方**（`switch_model`，真进程 + 两个假网关，离线）。
# 工具面在真回合循环里跑：模型收到 A 网关给的 `switch_model` 工具调用，切到 B 家
# 的模型，下一条请求必须打到 B 的端口并带 B 的密钥。判据全是进程外可观察的事实：
#   ① 会话日志里有工具回执 `switched: beta/beta-1`（工具真的被派发并生效）；
#   ② 第 2 条请求打到网关 B：model=beta-1、auth 是 B 的密钥、path 是端点上；
#   ③ 网关 A 只有第 1 条（切换没生效的话那条会回到 A，日志里当场可判）；
#   ④ 最终答复是 B 给的（输出里是 B-ANSWER，A 那条只会回 A-ANSWER）；
#   ⑤ settings.yaml 前后逐字节相同（session-only：模型不替人改下次的默认）；
#   ⑥ 会话日志的 `session/model` 事件 `source` 是 `model`（不是 human）。
# 两个网关是同一份脚本（testdata/mock_gateway_switch.py）的两个 listener：
# A 的第 1 条回 `switch_model` 的 tool_calls，B 回普通文本 B-ANSWER（全局序号
# 于是「第 2 条必须在 B」是可 grep 的事实）。
# 宿主 env 一律清掉（`env -i`）：本机导出了 UYA_AGENT_*，不清会把判据搅在一起。
e2e-model-switch: build
	@set -e; \
	ws=build/selftest_p188_switch; rm -rf $$ws; \
	mkdir -p $$ws/home $$ws/ws; \
	python3 testdata/mock_gateway_switch.py --log $$ws/gw.log \
	    > $$ws/ports.txt 2>&1 & \
	gw=$$!; \
	trap 'kill $$gw 2>/dev/null || true' EXIT; \
	i=0; pa=""; pb=""; \
	while [ $$i -lt 100 ]; do \
	    pa=$$(sed -n 's/^PORT-A //p' $$ws/ports.txt); \
	    pb=$$(sed -n 's/^PORT-B //p' $$ws/ports.txt); \
	    if [ -n "$$pa" ] && [ -n "$$pb" ]; then break; fi; \
	    i=$$((i+1)); sleep 0.05; \
	done; \
	if [ -z "$$pa" ] || [ -z "$$pb" ]; then \
	    echo "FAIL: 假网关没打印两个端口"; cat $$ws/ports.txt; \
	    exit 1; \
	fi; \
	home=$$ws/home; \
	printf 'agent-default-model:\n  provider: alpha\n  model: alpha-1\n' \
	    > $$home/settings.yaml; \
	printf '%s\n' \
	    'llm-pi-ai:' \
	    '  providers:' \
	    '    {' \
	    '      alpha:' \
	    '        {' \
	    '          api: openai-completions,' \
	    '          apiKeyEnv: SWITCH_KEY_A,' \
	    "          baseURL: http://127.0.0.1:$$pa/v1," \
	    '          models: [ { id: alpha-1, contextWindow: 111000 } ]' \
	    '        },' \
	    '      beta:' \
	    '        {' \
	    '          api: openai-completions,' \
	    '          apiKeyEnv: SWITCH_KEY_B,' \
	    "          baseURL: http://127.0.0.1:$$pb/v1," \
	    '          models: [ { id: beta-1, contextWindow: 222000 } ]' \
	    '        }' \
	    '    }' \
	    >> $$home/settings.yaml; \
	cp $$home/settings.yaml $$home/settings.before; \
	env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$$HOME" \
	    SWITCH_KEY_A=key-of-prov-a SWITCH_KEY_B=key-of-prov-b \
	    $(CURDIR)/$(OUT) --dsh-home $$home \
	    --agent-home $$home/agent --workspace $$ws/ws \
	    --no-tui --quiet --no-worktree --no-memory \
	    --no-title --no-title-auto --max-steps 6 \
	    "切到 beta 那家回答一下" > $$ws/out.txt 2>&1 || true; \
	slog=$$(find $$home/agent -name session.jsonl | head -1); \
	if [ -z "$$slog" ]; then \
	    echo "FAIL: 一次性回合没写出会话日志"; \
	    cat $$ws/out.txt; exit 1; \
	fi; \
	if ! grep -q 'switched: beta/beta-1' "$$slog"; then \
	    echo "FAIL: 会话日志里没有 switch_model 的回执"; \
	    echo "--- out ---"; tail -n 20 $$ws/out.txt; \
	    echo "--- tool/result ---"; grep '"tool/result"' "$$slog" | tail -n 3; \
	    exit 1; \
	fi; \
	b=$$(grep '^GW-B #' $$ws/gw.log || true); \
	if ! echo "$$b" | grep -q '^GW-B #2 '; then \
	    echo "FAIL: 网关 B 没收到第 2 条请求（切换没换到 B）"; \
	    tail -n 10 $$ws/gw.log; exit 1; \
	fi; \
	if ! echo "$$b" | grep -q 'model=beta-1 '; then \
	    echo "FAIL: 发到 B 的请求 model 不是 beta-1"; echo "$$b"; exit 1; \
	fi; \
	if ! echo "$$b" | grep -q 'auth=Bearer key-of-prov-b '; then \
	    echo "FAIL: 发到 B 的请求没带 B 的密钥"; echo "$$b"; exit 1; \
	fi; \
	if echo "$$b" | grep -q 'key-of-prov-a'; then \
	    echo "FAIL: A 的密钥被发到了 B（凭据跨提供方）"; \
	    echo "$$b"; exit 1; \
	fi; \
	if ! echo "$$b" | grep -q 'path=/v1/chat/completions$$'; then \
	    echo "FAIL: 发到 B 的请求 path 不是那个端点"; \
	    echo "$$b"; exit 1; \
	fi; \
	a_hits=$$(grep -c '^GW-A #' $$ws/gw.log || true); \
	if [ "$$a_hits" != "1" ]; then \
	    echo "FAIL: 网关 A 收到了 $$a_hits 条请求（应当只有第 1 条）"; \
	    tail -n 10 $$ws/gw.log; exit 1; \
	fi; \
	if grep -q '^GW-A #2 ' $$ws/gw.log; then \
	    echo "FAIL: 网关 A 收到了第 2 条请求（切完还在打旧提供方）"; \
	    tail -n 10 $$ws/gw.log; exit 1; \
	fi; \
	if ! grep -q 'B-ANSWER' $$ws/out.txt; then \
	    echo "FAIL: 最终答复不是 B 给的（输出里没有 B-ANSWER）"; \
	    cat $$ws/out.txt; exit 1; \
	fi; \
	if ! cmp -s $$home/settings.before $$home/settings.yaml; then \
	    echo "FAIL: settings.yaml 被写回了（模型不许改人的默认）"; \
	    diff -u $$home/settings.before $$home/settings.yaml || true; \
	    exit 1; \
	fi; \
	sm=$$(grep '"type":"session/model"' "$$slog" || true); \
	if ! echo "$$sm" | grep -q '"source":"model"'; then \
	    echo "FAIL: session/model 的 source 不是 model"; \
	    echo "$$sm" | tail -n 3; exit 1; \
	fi; \
	if ! echo "$$sm" | grep -q '"model":"beta-1"'; then \
	    echo "FAIL: session/model 里没有新模型 beta-1"; \
	    echo "$$sm" | tail -n 3; exit 1; \
	fi; \
	echo "e2e-model-switch: 通过（回执 + 第 2 条打到 B + 不写回设置 + source=model）"

# P37：Git worktree（离线，真 git）：独立工作区执行 → 合并 → 删除
#   ① 默认就开（P111：不需要任何参数；以前这里传的是 --worktree）：会话里真的有
#      worktree + dsh/<slug> 分支（状态报告里看得见，
#      而且 `git status` 在它里面跑得通 —— 光有路径说明不了目录真的存在）；
#   ② P49 残留回收：**没干活**就退出（/exit）⇒ 目录与分支当场回收，一个都不留；
#   ③ P49 判据：`/worktree reclaim` 只清「确定的垃圾」—— 干净零提交的清了，
#      带未提交改动的原样留着（那是别人的半成品，不许替他扔）；
#   ④ 非仓库 / --no-worktree：不建（fail soft；--no-worktree 是 P111 之后仅剩的那一档）。
#   数「会话建出来的 worktree」时**不要**用 `git worktree list | grep dsh-worktrees`：从 worktree 会话里
#   跑这轮时，主检出的路径本身就带 `.git/dsh-worktrees/`（CURDIR 在它下面），会把主检出也算进去、数出 2 个
#   （实测）—— 按「非主 worktree 的条数」数（git 保证主检出排第一）才是这条断言的本意。
# **这里不许加 --no-worktree**（与同一批修订里其它 e2e 目标相反）：这一轮的被测主体就是
# worktree 本身 —— ① 断言它默认建出来、② 断言空跑退出回收、③ 断言 reclaim 的取舍。
# 加了等于把整轮变成空跑。④b 那一腿本来就自带 --no-worktree（验「关得掉」）。
e2e-worktree: build
	@set -e; \
	if ! command -v git >/dev/null 2>&1; then echo "e2e-worktree: skip（本机没有 git）"; exit 0; fi; \
	ws=build/selftest_p37_e2e_wt; rm -rf $$ws; mkdir -p $$ws; \
	( cd $$ws && git init -q . && git config user.email t@t && git config user.name t && \
	  printf 'base\n' > base.txt && git add -A && git commit -qm init ); \
	run="$(CURDIR)/$(OUT) --no-dsh-config --no-tui --quiet --api-key dummy-key --no-save"; \
	: "① 不带任何开关，会话里就有 worktree（默认开；路径 + 分支 + git status 在它里面跑得通）"; \
	out=$$(cd $$ws && printf '/worktree status\n/exit\n' | $$run 2>&1); \
	echo "$$out" | grep -q "worktree: .*\.git/dsh-worktrees/session-" || { echo "FAIL: /worktree status 没报出 worktree 路径"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "branch:   dsh/session-" || { echo "FAIL: /worktree status 没报出会话分支"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "uncommitted: (none)" || { echo "FAIL: 会话里的 worktree 读不到 git status（目录没真建出来？）"; echo "$$out"; exit 1; }; \
	: "② P49：空跑的会话退出 ⇒ 残留当场回收（目录与分支都不留）"; \
	n=$$(cd $$ws && git worktree list | tail -n +2 | wc -l); \
	[ "$$n" = "0" ] || { echo "FAIL: 空跑的会话退出后还留着 worktree（数量=$$n）—— P49 的退出回收没生效"; exit 1; }; \
	b=$$(cd $$ws && git branch --list 'dsh/*' | wc -l); \
	[ "$$b" = "0" ] || { echo "FAIL: 空跑的会话退出后还留着 dsh/* 分支（数量=$$b）"; exit 1; }; \
	: "③ P49：reclaim 只清确定的垃圾（干净零提交清掉 / 带改动留着）"; \
	( cd $$ws && git worktree add -b dsh/junk .git/dsh-worktrees/junk master >/dev/null 2>&1 && \
	  git worktree add -b dsh/half .git/dsh-worktrees/half master >/dev/null 2>&1 && \
	  printf 'half done\n' > .git/dsh-worktrees/half/half.txt ); \
	out=$$(cd $$ws && printf '/worktree reclaim\n/exit\n' | $$run 2>&1); \
	echo "$$out" | grep -q "reclaimed dsh/junk" || { echo "FAIL: 干净零提交的残留没被回收"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "kept dsh/half" || { echo "FAIL: 带改动的残留没被明确留下（要看到 kept 那一行）"; echo "$$out"; exit 1; }; \
	[ ! -d $$ws/.git/dsh-worktrees/junk ] || { echo "FAIL: 该清的残留目录还在"; exit 1; }; \
	[ -f $$ws/.git/dsh-worktrees/half/half.txt ] || { echo "FAIL: 带改动的残留被误删了（那是别人的半成品）"; exit 1; }; \
	[ "$$(cd $$ws && git branch --list 'dsh/half' | wc -l)" = "1" ] || { echo "FAIL: 带改动的残留分支被误删了"; exit 1; }; \
	[ "$$(cd $$ws && git worktree list | tail -n +2 | wc -l)" = "1" ] || { echo "FAIL: reclaim 之后应当只剩带改动的那一个"; exit 1; }; \
	: "④ 非仓库 / --no-worktree：不建"; \
	: "   注意：norepo 必须放在 /tmp —— 放在 build/ 下面它会**继承外层仓库**（git 会往上找）"; \
	: "   跑完要删掉：不删的话每跑一次 make e2e-worktree 就在 /tmp 里留一个（实测 2 天攒了 62 个）"; \
	nr=/tmp/selftest_p37_e2e_norepo_$$$$; rm -rf $$nr; mkdir -p $$nr; \
	out=$$(cd $$nr && printf '/worktree status\n/exit\n' | $$run 2>&1); \
	rm -rf $$nr; \
	echo "$$out" | grep -q "not inside a Git repository" || { echo "FAIL: 非仓库目录没有 fail soft"; echo "$$out"; exit 1; }; \
	[ "$$(cd $$ws && git worktree list | tail -n +2 | wc -l)" = "1" ] || { echo "FAIL: 非仓库那一次把 $$ws 的 worktree 弄丢了"; exit 1; }; \
	: "④b --no-worktree 明确关"; \
	ws2=build/selftest_p37_e2e_wt_off; rm -rf $$ws2; mkdir -p $$ws2; \
	( cd $$ws2 && git init -q . && git config user.email t@t && git config user.name t && printf 'x\n' > x.txt && git add -A && git commit -qm init ); \
	out=$$(cd $$ws2 && printf '/worktree status\n/exit\n' | $(CURDIR)/$(OUT) --no-dsh-config --no-tui --quiet --api-key dummy-key --no-worktree --no-save 2>&1); \
	echo "$$out" | grep -q "worktree mode is off" || { echo "FAIL: --no-worktree 没有关掉"; echo "$$out"; exit 1; }; \
	[ "$$(cd $$ws2 && git worktree list | tail -n +2 | wc -l)" = "0" ] || { echo "FAIL: --no-worktree 还是建了 worktree"; exit 1; }; \
	: "⑤ P147：--resume / 进程重启之后 finish 必须有效（用户报的原始场景）"; \
	: "   真进程两段式：建会话 → 留未提交改动 → 退出 → 另一个进程 --resume → 合并 → 删除"; \
	: "   夹具与 home 都用**绝对**路径：恢复是另一个进程，相对路径会被带进 worktree"; \
	: "   与上面几节相反，这里**不许**带 --no-save：必须真落盘才 --resume 得到"; \
	wsr=$(CURDIR)/build/selftest_p37_e2e_wt_resume; \
	rh=$(CURDIR)/build/selftest_p37_e2e_home_resume; \
	fifo=$(CURDIR)/build/selftest_p37_e2e_wt_resume.fifo; \
	log=$(CURDIR)/build/selftest_p37_e2e_wt_resume.log; \
	rm -rf $$wsr $$rh; rm -f $$fifo $$log; mkdir -p $$wsr; \
	( cd $$wsr && git init -q . && git config user.email t@t && \
	  git config user.name t && printf 'base\n' > base.txt && \
	  git add -A && git commit -qm init ); \
	: "⑤-1 建会话：真建 worktree → 往里写一个未提交改动 → 正常退出"; \
	: "   fifo 用读写方式打开（exec 9<>）：Linux 上不会因为没有读者而阻塞，"; \
	: "   同时保证 agent 的 stdin 不会 EOF（死等固定秒数不算等待，见下面有界轮询）"; \
	mkfifo $$fifo; \
	( cd $$wsr && "$(CURDIR)/$(OUT)" --no-dsh-config --no-tui --quiet \
	    --api-key dummy-key --agent-home "$$rh" < $$fifo > $$log 2>&1 ) & \
	pid=$$!; \
	trap 'kill $$pid 2>/dev/null || true' EXIT; \
	exec 9<> $$fifo; \
	wt=""; \
	for i in $$(seq 1 100); do \
		wt=$$(ls -d $$wsr/.git/dsh-worktrees/* 2>/dev/null | head -1); \
		[ -n "$$wt" ] && break; \
		sleep 0.1; \
	done; \
	if [ -z "$$wt" ]; then \
		echo "FAIL: 会话没建出 worktree（10s 内没等到）"; cat $$log; \
		kill $$pid 2>/dev/null || true; exec 9>&-; rm -f $$fifo; exit 1; \
	fi; \
	sleep 0.2; \
	printf 'added\n' > "$$wt/added.txt"; \
	printf '/exit\n' >&9; \
	wait $$pid || { echo "FAIL: 第一段 agent 退出码非零"; \
		cat $$log; exec 9>&-; exit 1; }; \
	exec 9>&-; rm -f $$fifo; \
	[ -d "$$wt" ] || { echo "FAIL: 有未提交改动却把 worktree 回收了"; exit 1; }; \
	: "⑤-2 另一个进程 --resume：status 认回来（P147 的认领）→ finish 合并 + 删除"; \
	wt=$$(ls -d $$wsr/.git/dsh-worktrees/* 2>/dev/null | head -1); \
	[ -n "$$wt" ] || { echo "FAIL: 第二段找不到 worktree 目录"; exit 1; }; \
	sid=$$(basename $$(ls -d $$rh/sessions/*/session-*/ 2>/dev/null | head -1)); \
	[ -n "$$sid" ] || { echo "FAIL: 第一段没留下会话（sessions 下没有 session-*）"; exit 1; }; \
	out=$$(cd $$wsr && printf '/worktree status\n/worktree finish\n/exit\n' | \
		"$(CURDIR)/$(OUT)" --no-dsh-config --no-tui --quiet --api-key dummy-key \
		--agent-home "$$rh" --resume "$$sid" 2>&1); \
	echo "$$out" | grep -q "工作区跟随会话" \
		|| { echo "FAIL: --resume 之后工作区没跟随会话"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qE "worktree: .*\.git/dsh-worktrees/session-" \
		|| { echo "FAIL: --resume 之后 status 认不回 worktree"; \
		     echo "$$out"; exit 1; }; \
	if echo "$$out" | grep -q "no worktree is provisioned"; then \
		echo "FAIL: --resume 之后 finish 仍报 no worktree is provisioned"; \
		echo "$$out"; exit 1; \
	fi; \
	echo "$$out" | grep -qE "merged dsh/session-.* into " \
		|| { echo "FAIL: --resume 之后 finish 没合并"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "removed worktree" \
		|| { echo "FAIL: --resume 之后 finish 没删 worktree"; \
		     echo "$$out"; exit 1; }; \
	[ -f $$wsr/added.txt ] || { echo "FAIL: worktree 里的改动没进主检出"; exit 1; }; \
	[ ! -d "$$wt" ] || { echo "FAIL: finish 之后 worktree 目录还在"; exit 1; }; \
	[ -z "$$(cd $$wsr && git branch --list 'dsh/*')" ] \
		|| { echo "FAIL: finish 之后 dsh/* 分支还在"; exit 1; }; \
	echo "e2e-worktree: 通过（默认开：会话里真建 worktree / 退出回收残留 / reclaim 只清确定的垃圾 / 非仓库 fail soft / --no-worktree 关闭 / resume 后 finish）"

#   ④ 记录的工作区被删（worktree 合并后就删是常态）→ 留在当前工作区 + 留话 + 记一条 fallback。
# 会话日志用 python3 手写（格式与 sess_open 逐字节一致）：这一轮**不联网、不用模型**。
# 两个工作区都用**绝对**路径：切换是真的 chdir，相对路径会被带到新工作区下面去。
# P73：可搬运性 —— 「把 build/uya-agent 拷到别的机器上还能跑完整功能（含 web）」。
# 这一轮把那个说法做成机器判据：**空 HOME + 无 DSH + 无仓库**（真新机器的样子），
# 只带一个二进制。
#
# 两条腿，都是本轮修掉的静默降级：
#   ① **plan 策略段**：以前只在磁盘上的 DSH preset 里，没装 DSH 时整段消失，而写闸门
#      照样硬拒 write/edit（模型被挡住写、又没被告知该调 exit_plan_mode）。现在有
#      编译期内嵌快照兜底 ⇒ 假网关收到的请求里必须出现只在那个文件里才有的句子。
#      判据串在工作树与编译器树里 **0 命中**，所以它不可能假绿。
#   ② **web 会话子进程的配置**：子进程是 fork+execve 出来的、argv 只带 `--tui`，
#      父进程从命令行拿到的配置以前一个都没传 ⇒ 权限被悄悄放宽成 Full access、
#      自建网关被换成默认端点。现在按环境变量注入 ⇒ 会话必须走父进程给的网关，
#      且日志落在父进程给的 --agent-home 下。
# 反向断言（不许夺权）：磁盘上真有 preset 时，**磁盘赢**（内嵌只是「没装」的兜底）。
# 全程离线：假网关在 127.0.0.1，--print-config 不联网。
e2e-portable: build
	@set -e; \
	root=$$(pwd); \
	ws=/tmp/e2e_portable_$$$$; home=$$ws/home; newbin=$$ws/bin; \
	gwlog=$$ws/gw.log; req=$$ws/req.bin; \
	rm -rf $$ws; mkdir -p $$home $$newbin; \
	cleanup() { kill $$gwp 2>/dev/null || true; rm -rf $$ws; }; \
	trap cleanup EXIT; \
	: "新机器：只拷一个二进制过去，HOME 是个空目录"; \
	cp $(CURDIR)/$(OUT) $$newbin/uya-agent; \
	python3 testdata/mock_gateway_portable.py 0 $$req > $$gwlog 2>&1 & \
	gwp=$$!; \
	sleep 0.5; \
	port=$$(awk '/^PORT/{print $$2}' $$gwlog); \
	if [ -z "$$port" ]; then echo "FAIL: 假网关没起来"; cat $$gwlog; exit 1; fi; \
	: "---- ① 内嵌 preset 兜底：没装 DSH 也要有完整的 plan 段 ----"; \
	out=$$(env -u UYA_AGENT_DSH_ROOT HOME=$$home $$newbin/uya-agent --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "knobs (source: embedded)" \
		|| { echo "FAIL: 没装 DSH 时旋钮来源应当是 embedded"; echo "$$out" | grep knobs; exit 1; }; \
	: "旋钮值必须与内置缺省逐字节相同（内嵌只是换来源，不改值）"; \
	echo "$$out" | grep -q "readLimit=2000 readMaxBytes=51200 readMaxLine=2000" \
		|| { echo "FAIL: 内嵌来源下 read 旋钮不是缺省值"; exit 1; }; \
	echo "$$out" | grep -q "prune=8192/4096/1024/0/0 glob=100 grep=250/2000" \
		|| { echo "FAIL: 内嵌来源下剪枝/搜索旋钮不是缺省值"; exit 1; }; \
	: "跑一轮 plan：请求里必须有只存在于上游 preset 里的那句"; \
	: "⚠ 这一发**必须** --api-retry-max 0（P82）：本轮的假网关回的是**非 SSE** 的整段 JSON，"; \
	: "   而客户端要的是流 ⇒ 那是 LlmStreamClosed（分类表里可重试）⇒ 不退避的话它会一直重发"; \
	: "   （实测：req.bin 从几百字节涨到 30 MB，整轮 make selftest 卡死 35 分钟）。"; \
	: "   这一轮的判据是「请求里有没有 plan 段」，不是「网关答得好不好」，所以关掉重试最贴题。"; \
	env -u UYA_AGENT_DSH_ROOT HOME=$$home UYA_AGENT_API_KEY=k \
		$$newbin/uya-agent --no-dsh-config --plan --api=chat --model portable-m \
		--base-url "http://127.0.0.1:$$port/v1" --workspace $$ws --agent-home $$home \
		--api-retry-max 0 \
		--max-steps 1 --quiet "plan something" >/dev/null 2>&1 || true; \
	sleep 0.5; \
	if [ ! -s $$req ]; then echo "FAIL: 假网关没收到请求（内嵌 preset 那一轮没跑起来）"; exit 1; fi; \
	grep -q "Make the plan decision-complete" $$req \
		|| { echo "FAIL: 没装 DSH 时 plan 策略段缺失（内嵌兜底没生效）"; exit 1; }; \
	grep -q "Stay in plan mode" $$req \
		|| { echo "FAIL: plan 段不在请求里"; exit 1; }; \
	: "---- 反向断言：磁盘上有 preset 时磁盘赢 ----"; \
	out=$$(env -u UYA_AGENT_DSH_ROOT HOME=$$home $$newbin/uya-agent \
		--dsh-root testdata/preset-root --print-config 2>&1); \
	echo "$$out" | grep -q "knobs (source: preset)" \
		|| { echo "FAIL: 磁盘上有 preset 时来源应当是 preset（内嵌不许夺权）"; exit 1; }; \
	echo "$$out" | grep -q "readLimit=1777" \
		|| { echo "FAIL: 磁盘预设的旋钮没生效（被内嵌顶掉了）"; exit 1; }; \
	: "---- ② web 会话子进程拿到父进程的命令行配置 ----"; \
	rm -f $$req; webhome=$$ws/agenthome; mkdir -p $$webhome; \
	setsid env -u UYA_AGENT_DSH_ROOT -u UYA_AGENT_BASE_URL -u UYA_AGENT_MODEL \
		HOME=$$home UYA_AGENT_API_KEY=k \
		$$newbin/uya-agent --no-dsh-config --web 127.0.0.1:0 --workspace $$ws \
		--agent-home $$webhome --api=chat --model portable-child \
		--permission read-only --base-url "http://127.0.0.1:$$port/v1" \
		> $$ws/web.log 2>&1 < /dev/null & \
	wpid=$$!; \
	sleep 2; \
	wport=$$(sed -n 's/.*http:\/\/127\.0\.0\.1:\([0-9]*\)\/.*/\1/p' $$ws/web.log | head -1); \
	if [ -z "$$wport" ]; then echo "FAIL: --web 没起来"; cat $$ws/web.log; exit 1; fi; \
	sid=$$(curl -s -X POST "http://127.0.0.1:$$wport/api/sessions" \
		| sed 's/.*"id":"\([^"]*\)".*/\1/'); \
	[ -n "$$sid" ] || { echo "FAIL: 建不了 web 会话"; exit 1; }; \
	sleep 1; \
	printf 'hello\r' > $$ws/keys.bin; \
	curl -s -X POST --data-binary @$$ws/keys.bin \
		"http://127.0.0.1:$$wport/api/input?id=$$sid" >/dev/null; \
	sleep 3; \
	kill $$wpid 2>/dev/null || true; \
	if [ ! -s $$req ]; then \
		echo "FAIL: web 会话没走父进程给的网关（子进程丢配置 / 权限被放宽）"; \
		cat $$ws/web.log; exit 1; \
	fi; \
	grep -q '"model":"portable-child"\|"model": *"portable-child"' $$req \
		|| { echo "FAIL: web 会话子进程没用父进程给的 --model"; exit 1; }; \
	logs=$$(find $$webhome -name session.jsonl 2>/dev/null | wc -l); \
	[ "$$logs" -ge 1 ] \
		|| { echo "FAIL: web 会话日志没落在 --agent-home 下（子进程用了默认 home）"; exit 1; }; \
	grep -q "不会.*传进会话子进程" $$ws/web.log \
		|| { echo "FAIL: 没有把「不传的开关」说出来（--no-dsh-config 应当被点名）"; exit 1; }; \
	echo "e2e-portable: 通过（空 HOME/无 DSH/无仓库：内嵌 preset 兜底 + plan 段在 + 磁盘优先 + web 子进程继承父配置与权限）"

# e2e-ws（本段）为什么要 --no-worktree：四条腿的判据全是**工作区路径**——
# `/workspace` 报的那一行、`/diff` 头里那个目录、索引里的 `"cwd"`、以及「工作区被删之后
# 留在当前工作区 $$b」。P111 之后出厂就开 worktree，会话一开始就会 chdir 进
# `.git/dsh-worktrees/<slug>`，这些路径断言立刻对不上（实测 e2e-diff 就是这么红的）。
e2e-ws: build
	@set -e; \
	root=$$(pwd); ws=$$root/build/selftest_p31_e2e; home=$$ws/home; a=$$ws/a; b=$$ws/b; c=$$ws/c; \
	sid=session-aaaa1111-2222-3333-4444-555566667777; \
	rm -rf $$ws; mkdir -p $$a $$b $$c; \
	( cd $$a && git init -q . && git config user.email t@t && git config user.name t && \
	  printf 'one\n' > f.txt && git add -A && git commit -qm init && printf 'changed-in-A\n' > f.txt ); \
	( cd $$b && git init -q . && git config user.email t@t && git config user.name t && \
	  printf 'two\n' > g.txt && git add -A && git commit -qm init && printf 'changed-in-B\n' > g.txt ); \
	python3 -c "import json,os,sys;\
home,a,sid=sys.argv[1],sys.argv[2],sys.argv[3];\
d=os.path.join(home,'sessions','--'+a.replace('/','-')+'--',sid);\
os.makedirs(d,exist_ok=True);\
p=os.path.join(d,'session.jsonl');\
rows=[{'type':'session','version':0,'id':sid,'createdAt':1790993000000,'cwd':a,'delegationDepth':0,'agentPreset':'standard','model':'deepseek-chat','provider':'uya-agent'},\
{'type':'user/message','seq':0,'time':1790993000001,'data':{'role':'user','content':[{'type':'text','text':'记住 5150'}],'source':{'kind':'user'}}},\
{'type':'assistant/message','seq':1,'time':1790993000002,'data':{'turn':1,'step':1,'message':{'role':'assistant','content':[{'type':'text','text':'记住了'}]}}},\
{'type':'turn/end','seq':2,'time':1790993000003,'data':{'turn':1,'reason':'completed'}}];\
open(p,'w').write(''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+chr(10) for r in rows));\
open(os.path.join(home,'index.jsonl'),'w').write(json.dumps({'id':sid,'cwd':a,'lastActiveAt':1790993000003,'title':'记住 5150','model':'deepseek-chat','delegationDepth':0,'turns':1,'events':3,'path':p},ensure_ascii=False,separators=(',',':'))+chr(10))" $$home $$a $$sid; \
	run="$(CURDIR)/$(OUT) --no-dsh-config --no-tui --quiet --api-key dummy-key --agent-home $$home --no-worktree"; \
	: "① + ② 从 B 恢复 A 的会话"; \
	out=$$(cd $$b && printf '/workspace\n/diff\n/exit\n' | $$run --resume $$sid 2>&1 || true); \
	echo "$$out" | grep -q "工作区跟随会话：$$a" || { echo "FAIL: 恢复会话没有把工作区切到会话记录的那一个"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "workspace: $$a (source: session)" || { echo "FAIL: /workspace 报告的工作区或来源不对"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "\[diff\] .*selftest_p31_e2e/a " || { echo "FAIL: /diff 的头里不是会话的工作区"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q -- "+changed-in-A" || { echo "FAIL: /diff 打的不是工作区 A 的改动"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "changed-in-B" && { echo "FAIL: /diff 里混进了当前目录（B）的改动"; echo "$$out"; exit 1; } || true; \
	n=$$(find $$home/sessions -name session.jsonl | wc -l); \
	[ "$$n" = "1" ] || { echo "FAIL: 恢复之后日志被改挂（session.jsonl 份数=$$n，应当只有 1 份）"; find $$home/sessions -name session.jsonl; exit 1; }; \
	tail -1 $$home/index.jsonl | grep -q "\"cwd\":\"$$a\"" || { echo "FAIL: 索引里的工作区不是会话那一个（被当前目录改写了？）"; tail -1 $$home/index.jsonl; exit 1; }; \
	: "③ 显式 --workspace 优先"; \
	out=$$(cd $$b && printf '/workspace\n/exit\n' | $$run --workspace $$c --resume $$sid 2>&1 || true); \
	echo "$$out" | grep -q "工作区按显式指定" || { echo "FAIL: 显式 --workspace 没有优先于会话记录"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "workspace: $$c (source: cli)" || { echo "FAIL: 显式指定之后报告不对"; echo "$$out"; exit 1; }; \
	: "④ 记录的工作区被删"; \
	mv $$a $$a-gone; \
	out=$$(cd $$b && printf '/exit\n' | $$run --resume $$sid 2>&1 || true); \
	echo "$$out" | grep -q "会话记录的工作区已不存在" || { echo "FAIL: 记录的工作区被删之后没有留话"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "留在当前工作区 $$b" || { echo "FAIL: 被删之后没有留在当前工作区"; echo "$$out"; exit 1; }; \
	grep -q '"source":"fallback"' $$home/sessions/--*--/$$sid/session.jsonl || { echo "FAIL: 日志里没有 fallback 那一条记录"; exit 1; }; \
	echo "e2e-ws: 通过（跟随会话工作区 + 日志不改挂 + 索引 cwd 正确 + 显式优先 + 记录目录被删的退路）"


# P146：会话模式跟着会话走（离线，真二进制）：日志是真相、显式 flag 优先。
#   ① `--print-config --resume` 印的是**恢复后**会落到的模式（session_mode = chat，
#      即会话记录的那一条）；没有 flag 时 `mode =` 是默认起点 monitor
#      （以前按 flag 推导，印的是 build）；
#   ② `--resume` 一条记录 chat 的日志（与默认 monitor 不同）⇒ stderr 说
#      「模式跟随会话：chat」，且**不再写**一条 plan/mode
#      （跟随后与记录一致时一个字节都不写）；
#   ③ 显式 `--build` 压过记录 ⇒ 说「按显式指定」，并把实际模式补记进日志；
#   ④ 旧日志（无记录）⇒ 保持起点 monitor，并补写一条（下一次恢复才有真相）；
#   ⑤ 只有 header + 一条 plan/mode 的「空会话」⇒ 不许被当成损坏日志（踩坑 154）：
#      stderr 说「空会话，沿用这条会话继续」，会话目录数不增。
# 夹具的 header cwd 用 `$$ws`（真目录）：恢复时 `agent_session_workspace_pick`
# 因此不必 chdir，判据里也不会混进工作区那一路的话。
e2e-mode-restore: build
	@set -e; \
	base=$(CURDIR)/build/selftest_p146_e2e; home=$$base/home; ws=$$base/ws; \
	rm -rf $$base; mkdir -p $$home/agent/sessions/--selftest-p146-- $$ws; \
	sid=session-f146f146-1111-4111-8111-111111111111; \
	sid2=session-f146f146-2222-4222-8222-222222222222; \
	d1=$$home/agent/sessions/--selftest-p146--/$$sid; \
	d2=$$home/agent/sessions/--selftest-p146--/$$sid2; \
	log1=$$d1/session.jsonl; log2=$$d2/session.jsonl; \
	sid3=session-f146f146-3333-4333-8333-333333333333; \
	d3=$$home/agent/sessions/--selftest-p146--/$$sid3; \
	log3=$$d3/session.jsonl; \
	mkdir -p $$d1 $$d2 $$d3; \
	printf '%s\n' \
		"{\"type\":\"session\",\"version\":0,\"id\":\"$$sid\",\"createdAt\":1790993000000,\"cwd\":\"$$ws\",\"delegationDepth\":0,\"agentPreset\":\"standard\",\"model\":\"selftest-model\",\"provider\":\"uya-agent\"}" \
		"{\"type\":\"plan/mode\",\"seq\":0,\"time\":1790993000001,\"data\":{\"active\":false,\"mode\":\"chat\"}}" \
		"{\"type\":\"user/message\",\"seq\":1,\"time\":1790993000002,\"data\":{\"role\":\"user\",\"content\":[{\"type\":\"text\",\"text\":\"hello\"}],\"source\":{\"kind\":\"user\"}}}" \
		> $$log1; \
	printf '%s\n' \
		"{\"type\":\"session\",\"version\":0,\"id\":\"$$sid2\",\"createdAt\":1790993000000,\"cwd\":\"$$ws\",\"delegationDepth\":0,\"agentPreset\":\"standard\",\"model\":\"selftest-model\",\"provider\":\"uya-agent\"}" \
		"{\"type\":\"user/message\",\"seq\":0,\"time\":1790993000002,\"data\":{\"role\":\"user\",\"content\":[{\"type\":\"text\",\"text\":\"hello\"}],\"source\":{\"kind\":\"user\"}}}" \
		> $$log2; \
	printf '%s\n' \
		"{\"type\":\"session\",\"version\":0,\"id\":\"$$sid3\",\"createdAt\":1790993000000,\"cwd\":\"$$ws\",\"delegationDepth\":0,\"agentPreset\":\"standard\",\"model\":\"selftest-model\",\"provider\":\"uya-agent\"}" \
		"{\"type\":\"plan/mode\",\"seq\":0,\"time\":1790993000001,\"data\":{\"active\":false,\"mode\":\"chat\"}}" \
		> $$log3; \
	pc() { env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(CURDIR)/$(OUT) \
		--no-dsh-config --no-tui --no-dsh-writeback --no-worktree \
		--workspace $$ws --agent-home $$home/agent --api-key dummy-key \
		--print-config "$$@"; }; \
	resume() { printf '/exit\n' | env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME \
		$(CURDIR)/$(OUT) --no-dsh-config --no-tui --quiet \
		--no-dsh-writeback --no-worktree --workspace $$ws \
		--agent-home $$home/agent --api-key dummy-key "$$@" 2>&1 || true; }; \
	: "① --print-config：session_mode + 起点模式"; \
	out=$$(pc --resume $$sid 2>&1); \
	echo "$$out" | grep -q '^mode = monitor$$' \
		|| { echo "FAIL: --print-config 的起点模式不是 monitor（还按 flag 推导？）"; \
		echo "$$out" | head -3; exit 1; }; \
	echo "$$out" | grep -q '^session_mode = chat' \
		|| { echo "FAIL: --print-config 没有说出会话记录的模式（chat）"; \
		echo "$$out" | head -3; exit 1; }; \
	out=$$(pc --build --resume $$sid 2>&1); \
	echo "$$out" | grep -q '^mode = build$$' \
		|| { echo "FAIL: --print-config --build 的起点模式不是 build"; \
		echo "$$out" | head -3; exit 1; }; \
	: "② --resume 跟随会话记录，且不重复写"; \
	out=$$(resume --resume $$sid); \
	echo "$$out" | grep -qF '[session] 会话模式跟随会话：chat' \
		|| { echo "FAIL: --resume 没有跟随会话记录的模式（chat）"; \
		echo "$$out" | tail -3; exit 1; }; \
	n=$$(grep -c '"type":"plan/mode"' $$log1 || true); \
	[ "$$n" = "1" ] \
		|| { echo "FAIL: 恢复一条本来就在该模式的会话却多写了 plan/mode（n=$$n）"; \
		exit 1; }; \
	: "③ 显式 --build 压过记录，并补记实际模式"; \
	out=$$(resume --build --resume $$sid); \
	echo "$$out" | grep -qF '[session] 会话模式按显式指定（会话记录的是 chat）' \
		|| { echo "FAIL: 显式 --build 没有压过会话记录"; \
		echo "$$out" | tail -3; exit 1; }; \
	grep -q '"mode":"build"' $$log1 \
		|| { echo "FAIL: 显式指定的实际模式没有补记进日志"; exit 1; }; \
	n=$$(grep -c '"type":"plan/mode"' $$log1 || true); \
	[ "$$n" = "2" ] \
		|| { echo "FAIL: 显式 --build 之后 plan/mode 不是 2 条（n=$$n）"; \
		exit 1; }; \
	: "④ 旧日志（无记录）保持起点并补写一条"; \
	out=$$(resume --resume $$sid2); \
	if echo "$$out" | grep -qF '模式跟随会话'; then \
		echo "FAIL: 旧日志没有记录却报了「跟随会话」"; \
		echo "$$out" | tail -3; exit 1; fi; \
	grep -q '"mode":"monitor"' $$log2 \
		|| { echo "FAIL: 旧日志没有补写生效模式（monitor）"; exit 1; }; \
	n=$$(grep -c '"type":"plan/mode"' $$log2 || true); \
	[ "$$n" = "1" ] \
		|| { echo "FAIL: 旧日志补写的 plan/mode 不是正好一条（n=$$n）"; \
		exit 1; }; \
	: "⑤ 只有 header + plan/mode 的空会话沿用原 id（不许被当成损坏日志）"; \
	dirs0=$$(find $$home/agent/sessions/--selftest-p146-- -mindepth 1 -maxdepth 1 -type d | wc -l); \
	out=$$(resume --resume $$sid3); \
	echo "$$out" | grep -qF '[session] 日志里还没有事件（空会话），沿用这条会话继续' \
		|| { echo "FAIL: 只有 plan/mode 的空会话被当成了损坏日志"; \
		echo "$$out" | tail -3; exit 1; }; \
	if echo "$$out" | grep -qF '日志无法解析，改为新建会话'; then \
		echo "FAIL: 空会话走了「改为新建会话」（踩坑 154 回归）"; \
		echo "$$out" | tail -3; exit 1; fi; \
	dirs1=$$(find $$home/agent/sessions/--selftest-p146-- -mindepth 1 -maxdepth 1 -type d | wc -l); \
	[ "$$dirs0" = "$$dirs1" ] \
		|| { echo "FAIL: 空会话恢复新造了会话目录（$$dirs0 -> $$dirs1）"; \
		exit 1; }; \
	n=$$(grep -c '"type":"plan/mode"' $$log3 || true); \
	[ "$$n" = "1" ] \
		|| { echo "FAIL: 空会话恢复时多写了 plan/mode（n=$$n）"; \
		exit 1; }; \
	echo "e2e-mode-restore: 通过（print-config 报 session_mode；resume 跟随会话且不重复写；显式 --build 优先并补记；旧日志补一条；空会话沿用原 id）"

# 真实网关端到端：默认走 DSH 设置（零参数就能拿到 base-url/model/key），
# 也可以显式覆盖。TLS：给了 PIN 用 pin，否则用 none（真机链校验过不去，见 §18）
# 步数默认不限（跑到模型给出最终答案）；要熔断就 make e2e STEPS=N
e2e: build
	@echo "== e2e: 真实网关（配置来自 DSH 设置，除非显式覆盖）=="
	$(OUT) $(if $(PIN),--tls-verify=pin --tls-pin $(PIN),--tls-verify=none) \
		$(if $(BASE_OVERRIDE),--base-url $(BASE_OVERRIDE),) \
		$(if $(MODEL),--model $(MODEL),) \
		$(if $(STEPS),--max-steps $(STEPS),) "$(TASK)"

# 零参数自检：只用 DSH 设置就能跑（不联网，只打印生效配置与旋钮来源）
e2e-config: build
	$(OUT) --print-config

# P55 执行期两条纪律的开关（低思考执行态 + 收工预算）：默认关、CLI/env 都要在 --print-config
# 上看得见、`--help` 要列出来。三条纪律本身（提醒文案）由 --selftest 的 prompt 钉子守。
e2e-exec: build
	@set -e; \
	out=$$($(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "exec_effort" \
		&& { echo "FAIL: 默认没配也打印了 exec 段（两个机制应当默认关）"; exit 1; } || true; \
	out=$$($(OUT) --no-dsh-config --exec-effort low --exec-after 7 --grace-steps 5 --print-config 2>&1); \
	echo "$$out" | grep -q "exec_effort = low  exec_after = 7  grace_steps = 5" \
		|| { echo "FAIL: --exec-effort/--exec-after/--grace-steps 没有生效"; echo "$$out"; exit 1; }; \
	out=$$(UYA_AGENT_EXEC_EFFORT=medium UYA_AGENT_EXEC_AFTER=3 UYA_AGENT_GRACE_STEPS=2 \
		$(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "exec_effort = medium  exec_after = 3  grace_steps = 2" \
		|| { echo "FAIL: env 口径（UYA_AGENT_EXEC_EFFORT/EXEC_AFTER/GRACE_STEPS）没有生效"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --exec-effort low --exec-after 7 --print-config 2>&1); \
	echo "$$out" | grep -q "grace_steps = 0" \
		|| { echo "FAIL: 没给 --grace-steps 时应当是 0（只提醒、不设硬上限）"; exit 1; }; \
	$(OUT) --help 2>&1 | grep -q -- "--exec-effort" \
		|| { echo "FAIL: --help 里没有 --exec-effort"; exit 1; }; \
	$(OUT) --help 2>&1 | grep -q -- "--grace-steps" \
		|| { echo "FAIL: --help 里没有 --grace-steps"; exit 1; }; \
	echo "e2e-exec: 通过（两个机制默认关；CLI/env 都生效；--help 有；--grace-steps 缺省 0）"; \
	: "低思考执行态的切换与**回合结束还原**（借假网关跑两个回合）"; \
	ws=$(CURDIR)/build/e2e_exec_ws; rm -rf $$ws; mkdir -p $$ws; \
	printf 'build:\n\t@echo EXEC-OK\n' > $$ws/Makefile; \
	home=$(CURDIR)/build/e2e_exec_home; rm -rf $$home; mkdir -p $$home; \
	python3 testdata/mock_gateway_accept.py 0 > $(CURDIR)/build/e2e_exec_gw.log 2>&1 & \
	gw=$$!; \
	sleep 0.4; \
	port=$$(awk '/^PORT/{print $$2}' $(CURDIR)/build/e2e_exec_gw.log); \
	if [ -z "$$port" ]; then echo "FAIL: 假网关没起来"; kill $$gw 2>/dev/null || true; exit 1; fi; \
	: "第二行延迟喂：早喂会被当成运行中的 steer，就不是新回合了（也就测不到还原）"; \
	: "基准档位必须配（--effort xhigh）：没配就没东西可还原，exec-restore 本来就不该出现"; \
	( printf '任务一\n'; sleep 3; printf '任务二\n'; sleep 3; printf '/exit\n' ) | \
		UYA_AGENT_API_KEY=k $(OUT) --no-dsh-config --no-stream --no-tui --quiet \
		--base-url "http://127.0.0.1:$$port/v1" --api=chat --model mock-model \
		--workspace $$ws --agent-home $$home --tls-verify=none \
		--effort xhigh --exec-effort low --exec-after 1 > $(CURDIR)/build/e2e_exec_out.txt 2>&1 || true; \
	kill $$gw 2>/dev/null || true; \
	log=$$(ls $$home/sessions/*/*/session.jsonl 2>/dev/null | head -1); \
	if [ -z "$$log" ]; then echo "FAIL: 执行期降档那两回合没有落会话日志"; cat $(CURDIR)/build/e2e_exec_out.txt; exit 1; fi; \
	grep -q '"source":"exec-effort"' $$log || { echo "FAIL: 没有切档记录（source=exec-effort）"; exit 1; }; \
	grep -q '"source":"exec-restore"' $$log || { echo "FAIL: 第二个回合开始没有把档位还原（source=exec-restore）"; exit 1; }; \
	turns=$$(grep -c '"type":"turn/start"' $$log || true); \
	[ "$$turns" = "2" ] || { echo "FAIL: 期望 2 个回合，实际 $$turns（第二行被当成 steer 了？）"; exit 1; }; \
	echo "e2e-exec: 通过（默认关；CLI/env 生效；--help 有；降档 → exec-effort；回合开始 → exec-restore；2 回合）"

# P82：**传输层失败 → 退避重发**（离线，真二进制 + 假网关，不联网）。
#   现场见 DESIGN §19.1 坑二：上游一次 5xx / 超时 / 掐断流，本仓原来一层重试都没有 ——
#   直接退出码 2，整个任务作废（配对窗口内本仓 163 次请求 2 次失败，丢的全是能解的题）。
#
#   四条腿（判据全落在**网关侧收到的请求体**与退出码上，不只看转录）：
#     ① 默认（不限次数）：503→503→200 ⇒ 退出 0、两条 `[retry]`、日志两条 `llm/retry`、
#        **三次请求逐字节相同**（同一步重发、历史一个字节没动）；
#     ② `--api-retry-max 0`：503 之后**当场**退出，网关只收到 1 次请求（闸门关得掉）；
#     ③ `--api-retry-max 1`：发满 1 次就不再发，网关只收到 1 次请求（上限被尊重）；
#     ④ `--api-retry-max 2`：503→200 ⇒ 退出 0、只有一条 `[retry]`（上限 2 = 最多发 2 次）；
#     ⑤ 死端口（传输错，连不上）：`--api-retry-max 3` ⇒ 退出 **2**（不是 3）+ 两条 `[retry]`
#        —— 第 ⑤ 条专门钉「退出码与失败种类对得上」：非 200 走 AGENT_PROTO(3)，
#        传输错走 AGENT_NET(2)，重试**不许**把这个区别抹平（脚本靠它分辨该不该重跑）。
#   为什么②③要单独成腿：`0` 这一档最要紧（CI 要的 fail fast），而它最容易写错 ——
#   `parse_i32_arg` 把 0 当无效值，照抄过来 `--api-retry-max 0` 会静默变成「无限重试」。
e2e-retry: build
	@set -e; \
	ws=$(CURDIR)/build/e2e_retry_ws; rm -rf $$ws; mkdir -p $$ws; \
	: "规范和值本身（离线，不联网）"; \
	out=$$($(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "api_retry_max = unlimited (-1)  (source: default)" \
		|| { echo "FAIL: 默认应当是「不限次数」"; echo "$$out" | grep api_retry_max; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --api-retry-max 0 --print-config 2>&1); \
	echo "$$out" | grep -q "api_retry_max = 0  (source: cli)" \
		|| { echo "FAIL: --api-retry-max 0 没生效（0 被当成无效值了？）"; echo "$$out" | grep api_retry_max; exit 1; }; \
	out=$$(UYA_AGENT_API_RETRY_MAX=3 $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "api_retry_max = 3  (source: env)" \
		|| { echo "FAIL: UYA_AGENT_API_RETRY_MAX 没生效"; exit 1; }; \
	out=$$(UYA_AGENT_API_RETRY_MAX=zz $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "warning: UYA_AGENT_API_RETRY_MAX" \
		|| { echo "FAIL: 非法 UYA_AGENT_API_RETRY_MAX 没有告警"; exit 1; }; \
	echo "$$out" | grep -q "api_retry_max = unlimited (-1)" \
		|| { echo "FAIL: 非法值应回落到默认（不限）"; exit 1; }; \
	$(OUT) --help 2>&1 | grep -q -- "--api-retry-max" \
		|| { echo "FAIL: --help 里没有 --api-retry-max"; exit 1; }; \
	: "四条端到端腿：每条一个**全新的**网关进程（脚本按收到的请求数推进，复用会错位）"; \
	run_leg() { \
		tag="$$1"; fails="$$2"; maxarg="$$3"; want_rc="$$4"; want_req="$$5"; \
		want_retry="$$6"; \
		home=$(CURDIR)/build/e2e_retry_home_$$tag; rm -rf $$home; mkdir -p $$home; \
		gwlog=$(CURDIR)/build/e2e_retry_gw_$$tag.log; \
		python3 testdata/mock_gateway_retry.py 0 $$fails 503 > $$gwlog 2>&1 & \
		gw=$$!; \
		sleep 0.7; \
		port=$$(awk '/^PORT/{print $$2}' $$gwlog); \
		if [ -z "$$port" ]; then echo "FAIL: $$tag 的假网关没起来"; cat $$gwlog; kill $$gw 2>/dev/null || true; exit 1; fi; \
		rc=0; \
		UYA_AGENT_API_KEY=k $(OUT) --no-dsh-config --no-tui --quiet \
			--base-url "http://127.0.0.1:$$port/v1" --api=chat --model mock-model \
			--workspace $$ws --agent-home $$home --tls-verify=none \
			$$maxarg "say hi" > $(CURDIR)/build/e2e_retry_out_$$tag.txt 2>&1 || rc=$$?; \
		sleep 0.3; kill $$gw 2>/dev/null || true; \
		[ "$$rc" = "$$want_rc" ] \
			|| { echo "FAIL: $$tag 退出码 $$rc（期望 $$want_rc）"; cat $(CURDIR)/build/e2e_retry_out_$$tag.txt; exit 1; }; \
		n=$$(grep -c "^REQ " $$gwlog || true); \
		[ "$$n" = "$$want_req" ] \
			|| { echo "FAIL: $$tag 网关收到 $$n 次请求（期望 $$want_req）"; cat $$gwlog; exit 1; }; \
		: "重发的请求必须与首次**逐字节相同**（same=0 就是有人在中途动了历史/请求）"; \
		bad=$$(grep -c "same=0" $$gwlog || true); \
		[ "$$bad" = "0" ] \
			|| { echo "FAIL: $$tag 有请求与首次不同（重发路径动了请求体）"; cat $$gwlog; exit 1; }; \
		k=$$(grep -c "\[retry\] " $(CURDIR)/build/e2e_retry_out_$$tag.txt || true); \
		[ "$$k" = "$$want_retry" ] \
			|| { echo "FAIL: $$tag 转录里的 [retry] 行数 $$k（期望 $$want_retry）"; cat $(CURDIR)/build/e2e_retry_out_$$tag.txt; exit 1; }; \
		log=$$(ls $$home/sessions/*/*/session.jsonl 2>/dev/null | head -1); \
		if [ -z "$$log" ]; then echo "FAIL: $$tag 没有落会话日志"; exit 1; fi; \
		ev=$$(grep -c '"type":"llm/retry"' $$log || true); \
		[ "$$ev" = "$$want_retry" ] \
			|| { echo "FAIL: $$tag 日志里的 llm/retry 条数 $$ev（期望 $$want_retry）"; grep llm/retry $$log; exit 1; }; \
		st=$$(grep -c '"type":"step/start"' $$log || true); \
		[ "$$st" = "1" ] || { echo "FAIL: $$tag 的 step/start 不是 1 条（重发必须同一步）"; exit 1; }; \
	}; \
	run_leg default 2 "" 0 3 2; \
	run_leg off 2 "--api-retry-max 0" 3 1 0; \
	run_leg one 2 "--api-retry-max 1" 3 1 0; \
	run_leg two 1 "--api-retry-max 2" 0 2 1; \
	: "重试确实等了：那一行的 backoff= 必须在 [0.5s, 3.0s] 区间里"; \
	grep -q "backoff=[0-2]\.[0-9]s" $(CURDIR)/build/e2e_retry_out_default.txt \
		|| { echo "FAIL: 默认腿的退避值不在 0.5–3.0 s 区间里"; grep retry $(CURDIR)/build/e2e_retry_out_default.txt; exit 1; }; \
	grep -q "ctrl+c 中断" $(CURDIR)/build/e2e_retry_out_default.txt \
		|| { echo "FAIL: [retry] 行没有告诉用户怎么停（ctrl+c）"; exit 1; }; \
	: "⑤ 传输错（死端口）：重试了、但退出码仍是 2（不许与「服务端说不行」的 3 混为一谈）"; \
	home=$(CURDIR)/build/e2e_retry_home_dead; rm -rf $$home; mkdir -p $$home; \
	: "端口 1 上不会有人监听（connect 立刻 ECONNREFUSED）—— 用它当「连不上」的稳定现场"; \
	rc=0; \
	UYA_AGENT_API_KEY=k $(OUT) --no-dsh-config --no-tui --quiet --api-retry-max 3 \
		--base-url "http://127.0.0.1:1/v1" --api=chat --model mock-model \
		--workspace $$ws --agent-home $$home --tls-verify=none \
		"say hi" > $(CURDIR)/build/e2e_retry_out_dead.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "2" ] \
		|| { echo "FAIL: 死端口那一次的退出码是 $$rc（期望 2 = 传输错）"; cat $(CURDIR)/build/e2e_retry_out_dead.txt; exit 1; }; \
	k=$$(grep -c "\[retry\] transport" $(CURDIR)/build/e2e_retry_out_dead.txt || true); \
	[ "$$k" = "2" ] \
		|| { echo "FAIL: 死端口那次的重试行数 $$k（期望 2：发了 3 次 = 重试 2 次）"; cat $(CURDIR)/build/e2e_retry_out_dead.txt; exit 1; }; \
	: "  预算用尽之后**要说对是哪一档**（P92 收紧：以前这条腿断言的是那句笼统的"; \
	: "  「网络或 TLS 校验」，而那正是踩坑 133 要消灭的谎 —— 死端口是「连不上」不是 TLS。"; \
	: "  现在断言「连不上服务器」：它同时证了「失败档位跨重试没丢」这条"; \
	grep -q "请求失败（连不上服务器）" $(CURDIR)/build/e2e_retry_out_dead.txt \
		|| { echo "FAIL: 预算用尽后没说清是「连不上服务器」（档位在重试路上丢了）"; \
		cat $(CURDIR)/build/e2e_retry_out_dead.txt; exit 1; }; \
	if grep -q "TLS 校验" $(CURDIR)/build/e2e_retry_out_dead.txt; then \
		echo "FAIL: 死端口却说成了 TLS 校验"; exit 1; fi; \
	echo "e2e-retry: 通过（默认重发到成功 + 0/1/2 三个上限各自生效 + 重发逐字节相同 + 同一步 + 退出码分类不变）"

# P112：版本输出（`--version` / `-V`）的**真二进制**判据。自测里那一轮（`selftest[version]`）
# 断的是拼装函数与 UA/DSH 三处的一致性，够不到「命令行真的能印出来」这一段，所以补一条
# 端到端。四条腿各自钉一件事：
#   ① stdout 只有**一行**且退出码 0（脚本 `v=$(uya-agent --version)` 要拿得到干净的值）；
#   ② 行里有程序名 + 语义版本，而且语义版本与 RELEASE 的 tag 同口径（无 `v` 前缀）；
#   ③ `-V` 与 `--version` **逐字节相同**（两个旗标不许有两个输出）；
#   ④ **不读设置也能印**：`--strict-dsh-config` + 一个不存在的 dsh-home，本来必报错退出，
#      版本查询必须在它之前收口（这一条是「换机第一步先认版本」那个用场的唯一机器判据）。
e2e-version: build
	@set -e; \
	v=$$($(OUT) --version); \
	n=$$($(OUT) --version | wc -l); \
	[ "$$n" = "1" ] || { echo "FAIL: --version 不是一行（$$n 行）"; exit 1; }; \
	echo "$$v" | grep -q "^uya-agent [0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*" \
		|| { echo "FAIL: --version 不是 `uya-agent <语义版本>[ (<阶段串>)]` 形状：$$v"; exit 1; }; \
	vv=$$($(OUT) -V); \
	[ "$$v" = "$$vv" ] || { echo "FAIL: -V 与 --version 输出不同：$$vv vs $$v"; exit 1; }; \
	sv=$$($(OUT) --strict-dsh-config --dsh-home /nonexistent --version); \
	[ "$$sv" = "$$v" ] \
		|| { echo "FAIL: 设置读不到时印不出同一个版本（版本查询没有排到读设置之前）"; exit 1; }; \
	echo "e2e-version: 通过（一行 · 语义版本形状 · -V 同输出 · 不依赖设置）"

# P186：请求的 User-Agent 可配（`--user-agent` / `UYA_AGENT_USER_AGENT`）。
# 判据落在**线上字节**（假网关落盘的请求头原文），不是 `--print-config` 的自述 ——
# 只验解析能把值收进 cfg 证不了「它真的进了请求头」（漏了 main 里那次定稿就全绿）。
# 五条腿：① CLI 逐字节照发、且**不拼**出厂身份/网关后缀；② env 同效；③ CLI 压过 env；
# ④ 不给 = 出厂身份；⑤ `--user-agent=`（空串）显式回到出厂身份并压过继承来的 env。
e2e-user-agent: build
	@set -e; \
	ws=$$(pwd)/build/selftest_ua_e2e; hd=$$ws/heads.bin; req=$$ws/req.bin; \
	rm -rf $$ws; mkdir -p $$ws; \
	gwlog=$$ws/gw.log; \
	cleanup() { kill $$gwp 2>/dev/null || true; rm -rf $$ws; }; \
	trap cleanup EXIT; \
	python3 testdata/mock_gateway_portable.py 0 $$req $$hd > $$gwlog 2>&1 & gwp=$$!; \
	sleep 0.6; \
	port=$$(awk '/^PORT/{print $$2}' $$gwlog); \
	[ -n "$$port" ] || { echo "FAIL: 假网关没起来"; cat $$gwlog; exit 1; }; \
	ua_args="--no-dsh-config --no-tui --no-stream --api=chat --model ua-m"; \
	ua_tail="--base-url http://127.0.0.1:$$port/v1 --workspace $$ws --agent-home $$ws/home --timeout-ms 20000 --api-retry-max 0 hi"; \
	: "---- ① CLI：逐字节照发（不拼身份段/网关后缀）----"; \
	rm -f $$hd; rc=0; \
	env -u UYA_AGENT_USER_AGENT -u UYA_AGENT_BASE_URL UYA_AGENT_API_KEY=k \
		$(OUT) $$ua_args --user-agent "ua-cli/7 (e2e)" $$ua_tail \
		> $$ws/out.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: --user-agent 那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out.txt; exit 1; }; \
	tr -d '\r' < $$hd | grep -qx "User-Agent: ua-cli/7 (e2e)" \
		|| { echo "FAIL: --user-agent 没逐字节进请求头"; \
			tr -d '\r' < $$hd | grep -i user-agent; exit 1; }; \
	tr -d '\r' < $$hd | grep -q "deepseek-harness-compatible" \
		&& { echo "FAIL: 自定义 UA 还拼着网关后缀（覆盖不是整串覆盖）"; exit 1; }; \
	: "---- ② env：同效 ----"; \
	rm -f $$hd; rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_USER_AGENT="ua-env/8 (e2e)" UYA_AGENT_API_KEY=k \
		$(OUT) $$ua_args $$ua_tail > $$ws/out.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: UYA_AGENT_USER_AGENT 那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out.txt; exit 1; }; \
	tr -d '\r' < $$hd | grep -qx "User-Agent: ua-env/8 (e2e)" \
		|| { echo "FAIL: UYA_AGENT_USER_AGENT 没进请求头"; \
			tr -d '\r' < $$hd | grep -i user-agent; exit 1; }; \
	: "---- ③ CLI 压过 env ----"; \
	rm -f $$hd; rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_USER_AGENT="ua-env/8 (e2e)" UYA_AGENT_API_KEY=k \
		$(OUT) $$ua_args --user-agent "ua-cli/9 (e2e)" $$ua_tail \
		> $$ws/out.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: CLI 压 env 那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out.txt; exit 1; }; \
	tr -d '\r' < $$hd | grep -qx "User-Agent: ua-cli/9 (e2e)" \
		|| { echo "FAIL: --user-agent 没压过 UYA_AGENT_USER_AGENT"; \
			tr -d '\r' < $$hd | grep -i user-agent; exit 1; }; \
	: "---- ④ 不给：出厂身份 ----"; \
	rm -f $$hd; rc=0; \
	env -u UYA_AGENT_USER_AGENT -u UYA_AGENT_BASE_URL UYA_AGENT_API_KEY=k \
		$(OUT) $$ua_args $$ua_tail > $$ws/out.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: 出厂身份那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out.txt; exit 1; }; \
	tr -d '\r' < $$hd | grep -q "^User-Agent: uya-agent/[0-9]" \
		|| { echo "FAIL: 默认 UA 不是出厂身份"; \
			tr -d '\r' < $$hd | grep -i user-agent; exit 1; }; \
	tr -d '\r' < $$hd | grep -q "(deepseek-harness-compatible)" \
		|| { echo "FAIL: 默认 UA 的网关后缀丢了（网关会落 unknown）"; exit 1; }; \
	: "---- ⑤ --user-agent=（空串）：显式回到出厂身份并压过 env ----"; \
	rm -f $$hd; rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_USER_AGENT="ua-env/8 (e2e)" UYA_AGENT_API_KEY=k \
		$(OUT) $$ua_args --user-agent= $$ua_tail > $$ws/out.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: --user-agent= 那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out.txt; exit 1; }; \
	tr -d '\r' < $$hd | grep -q "^User-Agent: uya-agent/[0-9]" \
		|| { echo "FAIL: --user-agent= 没回到出厂身份"; \
			tr -d '\r' < $$hd | grep -i user-agent; exit 1; }; \
	tr -d '\r' < $$hd | grep -q "ua-env/8" \
		&& { echo "FAIL: --user-agent=（空串）没压过继承来的 env"; exit 1; }; \
	echo "e2e-user-agent: 通过（CLI/env 逐字节进请求头 · CLI 压过 env · 空串回到出厂身份 · 默认出厂身份）"

# P188/P189：OpenCode 免费门户兼容的**场景化**离线判据（假网关落盘请求原文：
# 不联网、不要真 key、不读宿主设置 —— `env -i` 把继承来的 UYA_AGENT_* 一并隔掉）。
# 二十六条场景（A–T + U/V/W/X/Y/Z/AA）加 G 回归共 27 条，见
# testdata/opencode_native_selftest.py 文件头：
#   A/B chat（`--no-stream` 也必须发 stream=true）· C responses（input[] + 扁平
#   tools[].name）· D/E Go 前缀改路**形状**（P189 起改路是反应式的，这两条用测试
#   旁路 UYA_AGENT_OPENCODE_FREE_ROUTE=1 预置那条 400 的现场）·
#   F 非 -free model 不许预置改路（对照组，只钉路径）· G 默认模式回归 ·
#   H 反应式改路本体（假网关回 400 `isn't included in OpenCode Go` → 自动换
#   path 前缀重发，第一发留在 Go 且不带兼容头，最终 pong）·
#   I **回归钉子**（Go 目录内的 subq-savant-1.4-free 正常 200 时必须留在
#   /zen/go/v1，不被搬走、不被套兼容层；host 现场靠明文代理绝对形式伪装）·
#   J UYA_AGENT_OPENCODE_GO_KEEP=1 完全不改路，吃那条 400 + 可行动报错 ·
#   K 兼容层自动开启的正腿（base 已在 V2 端点 + -free）·
#   L 改路每进程一次（V2 也回那条 400 时不许抖第三发）·
#   N P205 官方字段集 + P209 **默认档**（free chat 的顶层键集逐键等于抓包那六个；
#   tools 一段仍是 uya 自己那 32 项表 —— 名字与顺序 == PBM_TOOL_NAMES、段长 ==
#   UYA_TOOLS_BYTES，即「没吃到 429 不许换表」，正文与 main 同形）·
#   U P209 off 档（UYA_AGENT_OPENCODE_MANIFEST=0 ⇒ 429 后不降级不重试，只 1 发，
#   既有 429 文案照旧、降级提示一字不印）· V 入站映射（websearch/shell/read{path}
#   官方形态 → web_search/bash/file_path，证据在第二发的 role=tool 正文）·
#   W 兜底（question 落「没有回答渠道」的可读文案、execute 无对应 ⇒ 点名它的
#   error 且不崩）· X P209 降级主链（首试 32 项吃官方那发 429 ⇒ 自动换 tools 重试
#   同一发：恰好 2 发，第二发 tools 段逐字节等于内嵌清单原文、段外逐字节相同、
#   --api-retry-max 0 下仍拿到 200 正文）· Y 每进程一次（3 发里只有第 1 发是
#   32 项、假网关只回 1 发 429、提示只印一次）· Z forced（=1 ⇒ 1 发直接官方
#   清单，不试 32 项）· AA 门控（非 free + 非 opencode host 的 429 绝不降级）·
#   O P205 文案（429 提示不再下「不是 uya 的
#   请求构造问题」这种排除性结论，并把网关的 error.type 报出来）。
# 断言钉在**线上字节**上，不是 `--print-config` 的自述：
#   ① 会话身份（P205 按官方抓包改写）：chat 侧 body **不含 metadata** ——
#      官方正文里没有这个键，会话身份只走头；responses 侧没有官方样本，
#      继续钉现状（client_metadata.session_id 与头 `x-opencode-session` 逐字节
#      相同）。`ses_` + 12 位小写 hex（时间编码）+ 14 位 base62 的形状与四个
#      会话头同值，原样钉在**头**上；
#   ② free 模式 responses 的系统条目 role 必须是 `system`，不是 `developer`。
#   ③ P206：free 那一发的**头序逐条等于官方抓包**（`OFFICIAL_HDR_ORDER`：会话头
#      是全小写 `x-session-id`、`Accept: */*` 落在运行时尾段、每发带 b3 +
#      traceparent 且两 header 同源）；两个身份头只走配置
#      （`UYA_AGENT_OPENCODE_ORG_ID` / `UYA_AGENT_OPENCODE_PROJECT`，未设置时报文
#      与改前逐字相同 —— A 腿配、B/C/D/E 不配，正反同判据）；§4.7 那条只带
#      message 的 400 在门内必须点名 `x-opencode-session`、门外一字不印（S/T）。
# 不挂进 selftest-fast：那里的 FAST_ROUNDS 是 `--selftest` 的 .uya 轮次清单
# （按 UYA_SELFTEST_<轮>_ONLY 分发），本条是一条独立的 e2e 目标。
# 行宽豁免：Makefile 的注释行带 target/变量语义，折行会改 recipe 结构。
e2e-opencode-free: build
	@set -e; \
	home=$$(mktemp -d); \
	cleanup() { rm -rf $$home; }; \
	trap cleanup EXIT; \
	env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$home TMPDIR=$$home \
		PYTHONUTF8=1 PYTHONIOENCODING=utf-8 \
		python3 $(CURDIR)/testdata/opencode_native_selftest.py; \
	echo "e2e-opencode-free: 通过（头序逐字节 · 身份 env · 缺会话头门 · 默认不切表 + 429 反应式降级 · 入站映射）"

# CLI flag 回归：--dsh-home / --no-dsh-config / --strict-dsh-config 决定「去哪儿读设置」，
# 必须在下一次加载之前生效（曾经因为完整 CLI 解析排在加载之后而三个 flag 全部静默失效，
# 见 §16 踩坑 25）。离线可跑：--print-config 不联网。
# 尾巴四腿钉「一个都没配时说什么」：没有凭据时除了那一行 error（脚本在 grep，字面不许变），
# 还得印出可粘贴的下一步 —— 先说 DSH 设置查到哪儿（没读到 / --no-dsh-config 没读 / 已读到
# 但里面没凭据），再给环境变量与 --api-key 两条配方；--strict-dsh-config 则要指名找的是哪个
# settings.yaml。
# ⚠ 一律 `env -i` 起（照 :1099 e2e-ctxwindow 的纪律）：这台机器导出了
#   `UYA_AGENT_BASE_URL` / `UYA_AGENT_MODEL` / `UYA_AGENT_PROVIDER` 之类，头一腿会把
#   「base_url 来源 = default」读成「来源 = env」—— 判据被宿主搅浑，不是产品缺陷。
#   env -i 之后只补这条腿真需要的 PATH 与 HOME（--print-config 不联网、不读别的）。
# 夹具根走 mktemp（唯一后缀）：与 e2e-sessions 并发跑时两边各自一棵临时树，
#   收尾各删各的，不撞名，也不在 build/ 里留残渣。
e2e-config-flags: build
	@set -e; \
	root=$$(mktemp -d /tmp/uya-e2e-cfgflags.XXXXXX); \
	cleanup() { rm -rf $$root; }; \
	trap cleanup EXIT; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(OUT) \
		--no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "base_url = https://api.deepseek.com/v1  (source: default)" \
		|| { echo "FAIL: --no-dsh-config 没有生效（仍在读 DSH 设置）"; exit 1; }; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(OUT) \
		--dsh-home /nonexistent --print-config 2>&1); \
	echo "$$out" | grep -q "dsh_home = /nonexistent  (loaded: no)" \
		|| { echo "FAIL: --dsh-home 没有生效"; exit 1; }; \
	echo "$$out" | grep -q "tls_verify = tofu  (source: default)" \
		|| { echo "FAIL: 读不到 DSH 设置时应回落到内置默认 tofu"; exit 1; }; \
	echo "$$out" | grep -q "tls_tofu_learn = true  (source: default)" \
		|| { echo "FAIL: P92 的学习开关默认应当开且来源是 default"; exit 1; }; \
	echo "$$out" | grep -q "ca_bundle = (auto:" \
		|| { echo "FAIL: P92 没打印系统 CA 库的落点（默认自动找）"; exit 1; }; \
	if env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(OUT) \
		--strict-dsh-config --dsh-home /nonexistent \
		--print-config >/dev/null 2>&1; then \
		echo "FAIL: --strict-dsh-config 读不到设置却没有报错退出"; exit 1; \
	fi; \
	nh=$$root/nokey_home; \
	mkdir -p $$nh; \
	if env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$nh $(CURDIR)/$(OUT) "hi" >$$nh/out.txt 2>&1; then \
		echo "FAIL: 一个凭据都没配却退出 0"; exit 1; \
	fi; \
	grep -q "^error: no API key. set UYA_AGENT_API_KEY / DEEPSEEK_API_KEY / OPENAI_API_KEY$$" $$nh/out.txt \
		|| { echo "FAIL: 没有凭据时那一行 error 被改动了（脚本在 grep 它）"; exit 1; }; \
	grep -q "DSH 设置：没读到（找的是 $$nh/.dsh" $$nh/out.txt \
		|| { echo "FAIL: 提示没说 DSH 设置找的是哪个目录（无从判断该配哪儿）"; exit 1; }; \
	grep -q "export UYA_AGENT_BASE_URL=https://api.deepseek.com/v1" $$nh/out.txt \
		|| { echo "FAIL: 提示没给出可粘贴的 UYA_AGENT_* 配方"; exit 1; }; \
	grep -q "uya-agent --print-config" $$nh/out.txt \
		|| { echo "FAIL: 提示没指向 --print-config（没见过生效值就没法自查）"; exit 1; }; \
	env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$nh $(CURDIR)/$(OUT) --no-dsh-config "hi" >$$nh/out2.txt 2>&1 || true; \
	grep -q "DSH 设置：按 --no-dsh-config 没读" $$nh/out2.txt \
		|| { echo "FAIL: --no-dsh-config 时提示还在教人配 DSH 设置"; exit 1; }; \
	env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$nh $(CURDIR)/$(OUT) --strict-dsh-config --dsh-home /nonexistent --print-config >$$nh/out3.txt 2>&1 || true; \
	grep -q "hint: 找的是 /nonexistent/settings.yaml" $$nh/out3.txt \
		|| { echo "FAIL: --strict-dsh-config 的提示没指名找的是哪个 settings.yaml"; exit 1; }; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(OUT) \
		--dsh-root testdata/preset-root --print-config 2>&1); \
	echo "$$out" | grep -q "knobs (source: preset)" \
		|| { echo "FAIL: --dsh-root 没有生效（旋钮仍来自内置默认）"; exit 1; }; \
	echo "$$out" | grep -q "readLimit=1777" \
		|| { echo "FAIL: --dsh-root 指到的 preset 树没被读到（夹具 readLimit=1777 没出现）"; exit 1; }; \
	out=$$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$HOME $(OUT) \
		--print-config 2>&1); \
	echo "$$out" | grep -q "readLimit=1777" \
		&& { echo "FAIL: 没给 --dsh-root 却读到了夹具的值"; exit 1; }; \
	echo "e2e-config-flags: 通过（--dsh-home / --no-dsh-config / --strict-dsh-config / --dsh-root 都在加载前生效；没凭据时印出下一步）"

# P55 收工提醒（--grace-steps 的锚点也靠它）：疑似验收类命令在**改动之后**跑绿时，工具结果尾部要出现
# 一行 `[harness] …`；三种反例都不该出现 —— 非验收类命令（`ls -la`）、以及**文本里出现过
# make 但没有哪一段以验收命令开头**（`grep -n "make build" Makefile && echo ok`，第一版误报的形状）、
# 以及「还没改动就跑验收」（这里由假网关的第一发 touch 之外的单测覆盖）。
e2e-accept-nudge: build
	@set -e; \
	ws=$(CURDIR)/build/e2e_nudge_ws; \
	rm -rf $$ws; mkdir -p $$ws; \
	printf 'build:\n\t@echo NUDGE-BUILD-OK\ntest:\n\t@echo NUDGE-TEST-OK\n' > $$ws/Makefile; \
	for spec in ACCEPT-NUDGE:1 ACCEPT-CONTROL:0 ACCEPT-FALSEPOS:0; do \
		mode=$${spec%%:*}; want=$${spec##*:}; \
		home=$(CURDIR)/build/e2e_nudge_home_$$mode; \
		rm -rf $$home; mkdir -p $$home; \
		python3 testdata/mock_gateway_accept.py 0 > $(CURDIR)/build/e2e_nudge_gw_$$mode.log 2>&1 & \
		gw=$$!; \
		sleep 0.4; \
		port=$$(awk '/^PORT/{print $$2}' $(CURDIR)/build/e2e_nudge_gw_$$mode.log); \
		if [ -z "$$port" ]; then echo "FAIL: 假网关没起来"; cat $(CURDIR)/build/e2e_nudge_gw_$$mode.log; kill $$gw 2>/dev/null || true; exit 1; fi; \
		env -u UYA_AGENT_ACCEPT_CMD UYA_AGENT_API_KEY=k $(OUT) --no-dsh-config --no-stream --no-tui --quiet --no-worktree \
			--base-url "http://127.0.0.1:$$port/v1" --api=chat --model mock-model \
			--workspace $$ws --agent-home $$home --tls-verify=none \
			"任务标记 $$mode" > $(CURDIR)/build/e2e_nudge_out_$$mode.txt 2>&1 || true; \
		kill $$gw 2>/dev/null || true; \
		log=$$(ls $$home/sessions/*/*/session.jsonl 2>/dev/null | head -1); \
		if [ -z "$$log" ]; then echo "FAIL: $$mode 没有落会话日志"; cat $(CURDIR)/build/e2e_nudge_out_$$mode.txt; exit 1; fi; \
		cnt=$$(grep -c "\[harness\] 疑似验收命令刚跑绿" $$log || true); \
		[ "$$cnt" = "$$want" ] || { echo "FAIL: $$mode 期望 $$want 条提醒，实际 $$cnt 条"; exit 1; }; \
		grep -q "touch nudge_changed.txt" $(CURDIR)/build/e2e_nudge_gw_$$mode.log || { echo "FAIL: $$mode 的假网关没发改动类命令"; exit 1; }; \
	done; \
	echo "e2e-accept-nudge: 通过（验收类 → 1 条；ls -la / 文本里含 make 的非验收命令 → 0 条）"

# P55 收工提醒的**误判**回归（2026-12 修复）：旧表把任何 make 都当验收 → 裸 make /
# make toolchain / make web-assets / make debug 都诱导提前收工；新表收窄为真测试类，
# 并新增 UYA_AGENT_ACCEPT_CMD 显式声明口。本目标用可脚本化假网关逐条钉住：
#   ① 裸 make / make toolchain / web-assets / debug → 不追加；
#   ② make test（改动后）→ 追加一次；未再改动再跑 → 不追加；改动后再跑 → 上限 2 条；
#   ③ git status（只读）不算改动；写侧 git 照算；真实改动后 git status 再跑仍追加；
#   ④ 退出码非 0 → 不追加；
#   ⑤ UYA_AGENT_ACCEPT_CMD 生效（make test 追加 / make check 不追加），未设时内置表 make check 追加；
#   ⑥ 文案不得再出现「验收命令已通过 / 不要再跑 / 提交并给出最终答复」，且必须带 [harness]；
#   ⑦ 内置表按 target **词首/整词**匹配：`make latest` / `make fastest`（只含 "test"
#      子串）不追加，`make e2e-accept-note` / `make check-split` 这类前缀命中要追加。
e2e-accept-note: build
	@set -e; \
	base=$(CURDIR)/build/e2e_accnote; \
	rm -rf $$base; mkdir -p $$base/ws_ok $$base/ws_fail; \
	printf 'all:\n\t@echo ALL-OK\ntoolchain:\n\t@echo TOOLCHAIN-OK\nweb-assets:\n\t@echo WEB-OK\ndebug:\n\t@echo DEBUG-OK\ntest:\n\t@echo TEST-OK\ncheck:\n\t@echo CHECK-OK\ncheck-split:\n\t@echo CHECK-SPLIT-OK\nlatest:\n\t@echo LATEST-OK\nfastest:\n\t@echo FASTEST-OK\ne2e-accept-note:\n\t@echo ACCNOTE-OK\n' > $$base/ws_ok/Makefile; \
	printf 'test:\n\t@echo TEST-FAIL; exit 1\n' > $$base/ws_fail/Makefile; \
	run_case() { \
		name=$$1; ws=$$2; want=$$3; acc=$$4; shift 4; \
		cmdsfile=$$base/cmds_$$name.txt; : > $$cmdsfile; \
		for c in "$$@"; do printf '%s\n' "$$c" >> $$cmdsfile; done; \
		home=$$base/home_$$name; rm -rf $$home; mkdir -p $$home; \
		ACCEPT_NOTE_CMDS_FILE=$$cmdsfile python3 testdata/mock_gateway_accept_note.py 0 > $$base/gw_$$name.log 2>&1 & \
		gw=$$!; \
		sleep 0.4; \
		port=$$(awk '/^PORT/{print $$2}' $$base/gw_$$name.log); \
		if [ -z "$$port" ]; then echo "FAIL: $$name 假网关没起来"; cat $$base/gw_$$name.log; kill $$gw 2>/dev/null || true; exit 1; fi; \
		if [ -n "$$acc" ]; then \
			env "$$acc" UYA_AGENT_API_KEY=k $(OUT) --no-dsh-config --no-stream --no-tui --quiet --no-worktree --base-url "http://127.0.0.1:$$port/v1" --api=chat --model mock-model --workspace "$$ws" --agent-home "$$home" --tls-verify=none "任务 $$name" > $$base/out_$$name.txt 2>&1 || true; \
		else \
			env -u UYA_AGENT_ACCEPT_CMD UYA_AGENT_API_KEY=k $(OUT) --no-dsh-config --no-stream --no-tui --quiet --no-worktree --base-url "http://127.0.0.1:$$port/v1" --api=chat --model mock-model --workspace "$$ws" --agent-home "$$home" --tls-verify=none "任务 $$name" > $$base/out_$$name.txt 2>&1 || true; \
		fi; \
		kill $$gw 2>/dev/null || true; \
		log=$$(ls $$home/sessions/*/*/session.jsonl 2>/dev/null | head -1); \
		if [ -z "$$log" ]; then echo "FAIL: $$name 没有落会话日志"; cat $$base/out_$$name.txt; exit 1; fi; \
		cnt=$$(grep -o '\[harness\] 疑似验收命令刚跑绿' "$$log" | wc -l | tr -d ' '); \
		[ "$$cnt" = "$$want" ] || { echo "FAIL: $$name 期望 $$want 条 [harness] 提醒，实际 $$cnt 条"; exit 1; }; \
		if grep -q '验收命令已通过\|不要再跑\|提交并给出最终答复' "$$log"; then echo "FAIL: $$name 文案里还有旧断言/越权指令"; exit 1; fi; \
		if [ "$$want" != "0" ]; then grep -q '未核对这是否真是本任务的验收命令' "$$log" || { echo "FAIL: $$name 提醒缺少诚实声明"; exit 1; }; fi; \
	}; \
	run_case noaccept_make $$base/ws_ok 0 "" "touch mut.txt" "make toolchain" "make web-assets" "make debug" "make"; \
	run_case builtin_test $$base/ws_ok 1 "" "touch mut.txt" "make test"; \
	run_case builtin_twice $$base/ws_ok 1 "" "touch mut.txt" "make test" "make test"; \
	run_case builtin_gracemax $$base/ws_ok 2 "" "touch mut.txt" "make test" "touch mut2.txt" "make test" "touch mut3.txt" "make test"; \
	run_case git_after_mod $$base/ws_ok 1 "" "touch mut.txt" "git status" "make test"; \
	run_case git_readonly_no_mut $$base/ws_ok 1 "" "touch mut.txt" "make test" "git status" "make test"; \
	run_case readonly_git_only $$base/ws_ok 0 "" "git status" "make test"; \
	run_case wgit_counts $$base/ws_ok 1 "" "git add foo" "make test"; \
	run_case exit_nonzero $$base/ws_fail 0 "" "touch mut.txt" "make test"; \
	run_case decl_test $$base/ws_ok 1 "UYA_AGENT_ACCEPT_CMD=make test" "touch mut.txt" "make test"; \
	run_case decl_check_no $$base/ws_ok 0 "UYA_AGENT_ACCEPT_CMD=make test" "touch mut.txt" "make check"; \
	run_case builtin_check $$base/ws_ok 1 "" "touch mut.txt" "make check"; \
	run_case builtin_check_split $$base/ws_ok 1 "" "touch mut.txt" "make check-split"; \
	run_case builtin_substr_no $$base/ws_ok 0 "" "touch mut.txt" "make latest" "make fastest"; \
	run_case builtin_prefix_acc $$base/ws_ok 1 "" "touch mut.txt" "make e2e-accept-note"; \
	run_case decl_bare_no $$base/ws_ok 0 "UYA_AGENT_ACCEPT_CMD=make test" "touch mut.txt" "make"; \
	echo "e2e-accept-note: 通过（make test 才提醒；git 只读不算改动；非零退出不提醒；ACCEPT_CMD 生效；target 词首匹配；文案诚实）"

# 终端标题开关（P22）回归：默认开；--no-title / UYA_AGENT_TITLE=0 都要在 --print-config 的
# 来源列上看得出来（来源码与 cfg_src_name 同口径：default / env / cli），而且 CLI 压过 env。
e2e-title:
	@set -e; \
	out=$$($(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "title = on  (source: default)" \
		|| { echo "FAIL: 终端标题默认应当是开"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --no-title --print-config 2>&1); \
	echo "$$out" | grep -q "title = off  (source: cli)" \
		|| { echo "FAIL: --no-title 没有生效"; exit 1; }; \
	out=$$(UYA_AGENT_TITLE=0 $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "title = off  (source: env)" \
		|| { echo "FAIL: UYA_AGENT_TITLE 没有生效"; exit 1; }; \
	out=$$(UYA_AGENT_TITLE=0 $(OUT) --no-dsh-config --title --print-config 2>&1); \
	echo "$$out" | grep -q "title = on  (source: cli)" \
		|| { echo "FAIL: --title 应当压过 UYA_AGENT_TITLE=0"; exit 1; }; \
	echo "e2e-title: 通过（默认开；--no-title / UYA_AGENT_TITLE 同口径；CLI 优先）"

# P46：会话标题可在执行过程中修改（离线，行式 REPL 走真二进制）
#
# 两件事：
#   ① 命令语义与措辞：/title 的用法串、改名回执、/status 里的 title 行与开关、/title clear、
#      清洗后为空要报错且**标题不动**、/help 里查得到；
#   ② 落盘：日志里一条 kind=user 的 session/title、index.jsonl 的 title 就是新值。
# 为什么要 --no-worktree（P111 之后出厂就开）：② 落盘判据是 `grep` 这个 `$$home` 里的
# index.jsonl / session.jsonl，而 `$$home` 是相对路径 —— worktree 一 chdir，会话就落进
# `.git/dsh-worktrees/<slug>` 下面那份 home 了，主检出里这两个文件根本不生成（实测：①那一
# 串措辞全对、②三处 grep 全空）。这一轮验的是标题，不是工作区。
e2e-title-cmd: build
	@set -e; \
	home=build/selftest_title_cmd_e2e; rm -rf $$home; mkdir -p $$home; \
	run="$(CURDIR)/$(OUT) --no-dsh-config --no-tui --quiet --api-key dummy-key --agent-home $$home --no-worktree"; \
	out=$$(printf '/title\n/title 把中文文件名修好\n/status\n/title clear\n/status\n/title \033[31m\007\n/status\n/help\n/exit\n' | $$run 2>&1); \
	echo "$$out" | grep -qF "用法：/title <新标题> · /title clear（清回基标题）· 裸 /title 让模型起一个建议" \
		|| { echo "FAIL: 裸 /title 没有给出用法"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[title] 会话标题已更新：把中文文件名修好" \
		|| { echo "FAIL: /title <新标题> 没有生效（措辞也不对）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "title=把中文文件名修好 (pinned" \
		|| { echo "FAIL: /status 里没有新的会话标题（或没标 pinned）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "[title] 已清回基标题" \
		|| { echo "FAIL: /title clear 没有生效"; exit 1; }; \
	echo "$$out" | grep -qF "title=(无标题，终端显示基标题)" \
		|| { echo "FAIL: clear 之后 /status 还挂着标题"; exit 1; }; \
	echo "$$out" | grep -qF "这个标题清洗后是空的" \
		|| { echo "FAIL: 清洗后为空的标题没有报错（静默成功最坏）"; exit 1; }; \
	echo "$$out" | grep -qF "title_auto=on" \
		|| { echo "FAIL: /status 里没有自动起标题的开关"; exit 1; }; \
	echo "$$out" | grep -qF "/title [<新标题>|clear]" \
		|| { echo "FAIL: /help 里没有 /title"; exit 1; }; \
	grep -qF '"title":"把中文文件名修好"' $$home/index.jsonl \
		|| { echo "FAIL: 索引里的标题不是新值（/sessions 的标题列会空着）"; exit 1; }; \
	grep -qF '"source":{"kind":"user"}' $$home/sessions/*/*/session.jsonl \
		|| { echo "FAIL: 显式改名落的 kind 不是 user"; exit 1; }; \
	: "clear 之后索引里的标题要被清空（否则 /sessions 还显示旧标题）"; \
	tail -1 $$home/index.jsonl | grep -qF '"title":""' \
		|| { echo "FAIL: clear 之后索引里的标题没清空"; exit 1; }; \
	echo "e2e-title-cmd: 通过（用法/改名回执/status 行/clear/空标题报错/命令表/索引与日志落盘）"

# P46：自动起标题真的发了一次请求、落了 provider 事件（离线；真 PTY + 假网关）
#
# 为什么必须真 PTY：自动起标题**只服务交互界面**（管道/CI 上 tty_title_set 本来就是空操作，
# 为一个看不见的东西多发请求没有道理）—— 所以行式 REPL 那一路它根本不会跑，
# 这一条只能拿真终端验。驱动脚本见 testdata/pty_drive_title.py（pty.fork 起真二进制）。
# 判据：日志里出现 kind=provider 的 session/title，且假网关收到了 ≥2 次请求；
#       --no-title-auto 时两样都没有。
#
# P74 加第三腿（HOME_C）：打完任务**立刻 esc 中断** —— 首发点在回合里（第一个 step 跑完的
# 边界），不是回合收尾，所以 aborted 的回合同样换得到标题。改前（只在 completed 收尾挂待办）
# 这一腿的日志里一个 provider 事件都没有 —— 控制台的会话标题列正是因此空着的。
e2e-title-auto: build
	@set -e; \
	ws=build/selftest_title_auto_e2e; rm -rf $$ws; mkdir -p $$ws/home $$ws/home2 $$ws/home3; \
	python3 testdata/mock_gateway_sse.py 0 1 200 > $$ws/gw.log 2>$$ws/gw.err & \
	gw=$$!; \
	python3 testdata/mock_gateway_sse.py 0 1 3000 > $$ws/gw2.log 2>$$ws/gw2.err & \
	gw2=$$!; \
	trap "kill $$gw $$gw2 2>/dev/null || true" EXIT; \
	sleep 1.2; \
	port=$$(awk '/^PORT/{print $$2}' $$ws/gw.log); \
	port2=$$(awk '/^PORT/{print $$2}' $$ws/gw2.log); \
	[ -n "$$port" ] && [ -n "$$port2" ] || { echo "FAIL: 假网关没打印端口"; cat $$ws/gw.log $$ws/gw2.log; exit 1; }; \
	UYA_BIN="$(CURDIR)/$(OUT)" PORT="$$port" PORT_SLOW="$$port2" HOME_A="$$ws/home" \
		HOME_B="$$ws/home2" HOME_C="$$ws/home3" python3 testdata/pty_drive_title.py; \
	: "① 默认（--title-auto）：起标题多发一次请求，并落 provider 事件"; \
	n=$$(grep -c "REQ #" $$ws/gw.err || true); \
	[ "$$n" -ge 2 ] || { echo "FAIL: 自动起标题没有多发请求（只看到 $$n 次）"; exit 1; }; \
	grep -qF '"source":{"kind":"provider"}' $$ws/home/sessions/*/*/session.jsonl \
		|| { echo "FAIL: 日志里没有 kind=provider 的 session/title"; exit 1; }; \
	: "①b 网关看得见会话身份与工作区（每一次请求都要带；含标题那次侧路请求）"; \
	sid=$$(grep -oF 'x-deepseek-harness-session-id: session-' $$ws/gw.err | head -1); \
	[ -n "$$sid" ] || { echo "FAIL: 请求头里没有 DSH 口径的会话 id"; grep -F 'HEAD #' $$ws/gw.err | head -5; exit 1; }; \
	[ "$$(grep -cF 'Session-Id: session-' $$ws/gw.err)" -eq "$$n" ] \
		|| { echo "FAIL: 不是每个请求都带 Session-Id（网关实读的那一个）"; exit 1; }; \
	[ "$$(grep -cF 'x-deepseek-harness-session-id: session-' $$ws/gw.err)" -eq "$$n" ] \
		|| { echo "FAIL: 不是每个请求都带 x-deepseek-harness-session-id"; exit 1; }; \
	[ "$$(grep -cF '"session_id":"session-' $$ws/gw.err)" -eq "$$n" ] \
		|| { echo "FAIL: 不是每个请求的正文都带 session_id"; exit 1; }; \
	grep -qF 'session workspace: \"' $$ws/gw.err \
		|| { echo "FAIL: 运行时上下文里没有网关要的 session workspace 机读句"; exit 1; }; \
	: "①c 标题侧路请求用 DSH 的两段式前缀（网关据此认 call_kind=title）"; \
	grep -qF 'Create a concise title for an AI coding-assistant session' $$ws/gw.err \
		|| { echo "FAIL: 标题请求的 system 段不是 DSH 前缀"; exit 1; }; \
	grep -qF 'Generate the session title from this JSON array of human messages:' $$ws/gw.err \
		|| { echo "FAIL: 标题请求的 user 段不是 DSH 前缀"; exit 1; }; \
	grep -qF 'within 15 characters' $$ws/gw.err \
		|| { echo "FAIL: 词数句不是本项目的「15 字以内」口径"; exit 1; }; \
	: "①d 标题请求里带的是人类消息原文（网关据此归组并抓标题）"; \
	grep -qF '写一个 hello' $$ws/gw.err \
		|| { echo "FAIL: 标题请求里没有那条人类消息"; exit 1; }; \
	: "② --no-title-auto：只有主请求，且没有 provider 事件"; \
	if grep -qF '"source":{"kind":"provider"}' $$ws/home2/sessions/*/*/session.jsonl 2>/dev/null; then \
		echo "FAIL: --no-title-auto 下仍然落了 provider 事件"; exit 1; \
	fi; \
	: "③ esc 中断的回合（aborted）同样换得到标题：首发在回合里，不在收尾"; \
	grep -qF '"reason":"aborted"' $$ws/home3/sessions/*/*/session.jsonl \
		|| { echo "FAIL: 中断那一腿的回合不是 aborted（没测到中断回合）"; exit 1; }; \
	grep -qF '"source":{"kind":"provider"}' $$ws/home3/sessions/*/*/session.jsonl \
		|| { echo "FAIL: 被 esc 打断的回合没有起出标题（首发点还在收尾？）"; exit 1; }; \
	t=$$(cat $$ws/gw.err $$ws/gw2.err | grep -cF 'Generate the session title from this JSON array of human messages:' || true); \
	[ "$$t" -eq 2 ] || { echo "FAIL: 标题请求不是 2 次（A 一条 + 中断那条 C 一条；实为 $$t）"; exit 1; }; \
	: "④ 三来源都看得出来，CLI 压过 env"; \
	out=$$($(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "title_auto = on  (source: default)" \
		|| { echo "FAIL: 自动起标题默认应当是开"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --no-title-auto --print-config 2>&1); \
	echo "$$out" | grep -q "title_auto = off  (source: cli)" \
		|| { echo "FAIL: --no-title-auto 没有生效"; exit 1; }; \
	out=$$(UYA_AGENT_TITLE_AUTO=0 $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "title_auto = off  (source: env)" \
		|| { echo "FAIL: UYA_AGENT_TITLE_AUTO 没有生效"; exit 1; }; \
	out=$$(UYA_AGENT_TITLE_AUTO=0 $(OUT) --no-dsh-config --title-auto --print-config 2>&1); \
	echo "$$out" | grep -q "title_auto = on  (source: cli)" \
		|| { echo "FAIL: --title-auto 应当压过 UYA_AGENT_TITLE_AUTO=0"; exit 1; }; \
	echo "e2e-title-auto: 通过（回合里首发+落 provider；中断的回合也有标题；--no-title-auto 两样都没有；三来源与 CLI 优先）"

# 踩坑 72：鼠标上报开关回归（离线，不联网）。默认开（滚轮要靠它）；--no-mouse / UYA_AGENT_MOUSE=0
# 都要在 --print-config 的来源列上看得出来（来源码与 cfg_src_name 同口径），而且 CLI 压过 env。
# 这是「TUI 里不能拖选复制文本」的出口：关掉之后终端重新接管拖选（真 PTY 的字节级验证在
# selftest 的 tui-mouse 轮里；这里只钉配置来源链）。
e2e-mouse:
	@set -e; \
	out=$$($(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "mouse = on  (source: default)" \
		|| { echo "FAIL: 鼠标上报默认应当是开（滚轮依赖它）"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --no-mouse --print-config 2>&1); \
	echo "$$out" | grep -q "mouse = off  (source: cli)" \
		|| { echo "FAIL: --no-mouse 没有生效"; exit 1; }; \
	out=$$(UYA_AGENT_MOUSE=0 $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "mouse = off  (source: env)" \
		|| { echo "FAIL: UYA_AGENT_MOUSE 没有生效"; exit 1; }; \
	out=$$(UYA_AGENT_MOUSE=0 $(OUT) --no-dsh-config --mouse --print-config 2>&1); \
	echo "$$out" | grep -q "mouse = on  (source: cli)" \
		|| { echo "FAIL: --mouse 应当压过 UYA_AGENT_MOUSE=0"; exit 1; }; \
	out=$$(printf '/mouse\n/mouse bogus\n/mouse off\n/exit\n' | \
		$(OUT) --no-dsh-config --no-tui --api-key dummy-key --quiet 2>&1); \
	echo "$$out" | grep -q "滚动模式没开鼠标上报" \
		|| { echo "FAIL: 滚动模式下的 /mouse 应当说明没开鼠标上报"; exit 1; }; \
	echo "e2e-mouse: 通过（默认开；--no-mouse / UYA_AGENT_MOUSE 同口径；CLI 优先；滚动模式 /mouse 有说明）"

# 线协议 flag 回归（离线，--print-config / --dry-run 都不联网）：
#   * 默认（没有任何声明）= 先 responses + 允许一次性协商回退 chat；
#   * --api= / UYA_AGENT_API 显式声明后**不协商**（声明即权威）；
#   * 非法取值必须报错退出（静默按默认跑会让人以为协议生效了）；
#   * 组装出来的请求体也得跟着协议走（--dry-run 直接看 body）。
# P226 另加 anthropic-messages（claude）四条：显式声明（cli / env 两条入口）、
#   端点 /messages、没给 base_url 时兜官方端点、ANTHROPIC_API_KEY 进凭据链，
#   并且**不许**出现 negotiable；非法值 --api=nope 仍报错退出。
e2e-api: build
	@set -e; \
	out=$$(env -u UYA_AGENT_API $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "api = openai-responses  (source: default, negotiable→chat/completions)" \
		|| { echo "FAIL: 默认协议应当是 responses + 可协商"; exit 1; }; \
	echo "$$out" | grep -q "endpoint = responses" \
		|| { echo "FAIL: 默认端点应当是 /responses"; exit 1; }; \
	out=$$($(OUT) --no-dsh-config --api=chat --print-config 2>&1); \
	echo "$$out" | grep -q "api = openai-completions  (source: cli)" \
		|| { echo "FAIL: --api=chat 没生效"; exit 1; }; \
	if echo "$$out" | grep -q "negotiable"; then echo "FAIL: 显式声明后不该标 negotiable"; exit 1; fi; \
	out=$$(UYA_AGENT_API=responses $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "api = openai-responses  (source: env)" \
		|| { echo "FAIL: UYA_AGENT_API 没生效"; exit 1; }; \
	if $(OUT) --api=bogus --print-config >/dev/null 2>&1; then \
		echo "FAIL: 非法 --api 应当报错退出"; exit 1; \
	fi; \
	out=$$(env -u UYA_AGENT_API_KEY -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN \
		-u UYA_AGENT_BASE_URL $(OUT) --no-dsh-config --api=anthropic \
		--print-config 2>&1); \
	echo "$$out" | grep -q "api = anthropic-messages  (source: cli)" \
		|| { echo "FAIL: --api=anthropic 没落到 anthropic-messages"; echo "$$out" | head -6; exit 1; }; \
	echo "$$out" | grep -q "endpoint = messages" \
		|| { echo "FAIL: anthropic 腿的端点应当是 /messages"; exit 1; }; \
	echo "$$out" | grep -q "base_url = https://api.anthropic.com/v1" \
		|| { echo "FAIL: 没给 base_url 时 anthropic 腿应当兜官方端点"; exit 1; }; \
	echo "$$out" | grep -q "sent as max_tokens" \
		|| { echo "FAIL: anthropic 腿的输出上限键名就叫 max_tokens"; exit 1; }; \
	if echo "$$out" | grep -q "negotiable"; then echo "FAIL: anthropic 是显式协议，不该标 negotiable"; exit 1; fi; \
	out=$$(env -u UYA_AGENT_API_KEY -u UYA_AGENT_BASE_URL \
		UYA_AGENT_API=anthropic-messages ANTHROPIC_API_KEY=sk-ant-e2e-key \
		$(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "api = anthropic-messages  (source: env)" \
		|| { echo "FAIL: UYA_AGENT_API=anthropic-messages 没生效"; echo "$$out" | head -6; exit 1; }; \
	echo "$$out" | grep -q "api_key = sk-…-key  (source: env)" \
		|| { echo "FAIL: ANTHROPIC_API_KEY 没进 anthropic 腿的凭据链"; exit 1; }; \
	if $(OUT) --api=nope --print-config >/dev/null 2>&1; then \
		echo "FAIL: 非法 --api=nope 应当报错退出"; exit 1; \
	fi; \
	out=$$(env -u UYA_AGENT_API $(OUT) --no-dsh-config --dry-run "x" 2>&1); \
	echo "$$out" | grep -q '\"input\":' \
		|| { echo "FAIL: 默认应当组装 responses 请求体"; exit 1; }; \
	if echo "$$out" | grep -q '\"messages\":'; then echo "FAIL: responses 请求体里不该有 messages"; exit 1; fi; \
	out=$$($(OUT) --no-dsh-config --api=chat --dry-run "x" 2>&1); \
	echo "$$out" | grep -q '\"messages\":' \
		|| { echo "FAIL: --api=chat 应当组装 chat 请求体"; exit 1; }; \
	echo "e2e-api: 通过（默认 responses+一次性协商；--api= / UYA_AGENT_API 显式声明；非法值报错）"

# W4-8：Anthropic Messages（claude）腿的离线端到端（--print-config / --dry-run）。
# 判据：显式声明落到 anthropic-messages + /messages 端点；请求体是 anthropic 形状
# （messages / system 块数组 / tools[].input_schema / max_tokens / stream），
# 不带 OpenAI 的 input / temperature / thinking；显式协议不标 negotiable；
# --no-stream 时请求体里的 stream 是 false。
e2e-anthropic: build
	@set -e; \
	out=$$(env -u UYA_AGENT_API -u UYA_AGENT_API_KEY -u ANTHROPIC_API_KEY \
		-u ANTHROPIC_AUTH_TOKEN -u UYA_AGENT_BASE_URL \
		$(OUT) --no-dsh-config --api=anthropic --print-config 2>&1); \
	echo "$$out" | grep -q "api = anthropic-messages  (source: cli)" \
		|| { echo "FAIL: --api=anthropic 没落到 anthropic-messages"; echo "$$out" | head -6; exit 1; }; \
	echo "$$out" | grep -q "endpoint = messages" \
		|| { echo "FAIL: anthropic 腿的端点应当是 /messages"; exit 1; }; \
	if echo "$$out" | grep -q "negotiable"; then \
		echo "FAIL: anthropic 是显式协议，不该标 negotiable"; exit 1; fi; \
	out=$$(env -u UYA_AGENT_API -u UYA_AGENT_API_KEY -u ANTHROPIC_API_KEY \
		-u ANTHROPIC_AUTH_TOKEN -u UYA_AGENT_BASE_URL \
		$(OUT) --no-dsh-config --api=anthropic --dry-run "x" 2>&1); \
	echo "$$out" | grep -q "\[dry-run\] api=anthropic-messages" \
		|| { echo "FAIL: --dry-run 没按 anthropic 组装"; echo "$$out" | head -4; exit 1; }; \
	if echo "$$out" | grep -q "negotiable"; then \
		echo "FAIL: dry-run 里不该出现 negotiable"; exit 1; fi; \
	echo "$$out" | grep -q '\"messages\":' \
		|| { echo "FAIL: anthropic 请求体里没有 messages"; exit 1; }; \
	echo "$$out" | grep -q '\"system\":\[{\"type\":\"text\"' \
		|| { echo "FAIL: anthropic 请求体里没有 system 块数组"; exit 1; }; \
	echo "$$out" | grep -q '\"input_schema\":' \
		|| { echo "FAIL: anthropic 工具表应当是 input_schema"; exit 1; }; \
	echo "$$out" | grep -q '\"max_tokens\":' \
		|| { echo "FAIL: anthropic 请求体里没有 max_tokens"; exit 1; }; \
	echo "$$out" | grep -q '\"stream\":true' \
		|| { echo "FAIL: 流式 anthropic 请求体里 stream 应当是 true"; exit 1; }; \
	if echo "$$out" | grep -q '\"input\":'; then \
		echo "FAIL: anthropic 请求体里不该出现 responses 的 input"; exit 1; fi; \
	if echo "$$out" | grep -q '\"temperature\"'; then \
		echo "FAIL: anthropic 腿不该发 temperature"; exit 1; fi; \
	if echo "$$out" | grep -q '\"thinking\"'; then \
		echo "FAIL: anthropic 腿默认不该发 thinking"; exit 1; fi; \
	out=$$(env -u UYA_AGENT_API -u UYA_AGENT_API_KEY -u ANTHROPIC_API_KEY \
		-u ANTHROPIC_AUTH_TOKEN -u UYA_AGENT_BASE_URL \
		$(OUT) --no-dsh-config --api=anthropic --no-stream --dry-run "x" 2>&1); \
	echo "$$out" | grep -q '\"stream\":false' \
		|| { echo "FAIL: --no-stream 的 anthropic 请求体里 stream 应当是 false"; exit 1; }; \
	echo "e2e-anthropic: 通过（anthropic-messages 显式声明；/messages 端点；请求体形状；无 negotiable；--no-stream）"

# DNS 解析器发现的端到端（离线，踩坑 133）：全程只打 127.0.0.1。
#   * 正腿：`UYA_AGENT_DNS` 指向假解析器 + `--base-url http://mock-dns-e2e.invalid:…`
#     —— `.invalid` 是 RFC 2606 保留域，任何**真**解析器都一定回 NXDOMAIN，所以这一轮
#     跑绿只可能是本进程把查询发到了假解析器上（判据不可能靠机器上碰巧存在的 DNS 蒙对）；
#   * 反腿：同一个域名、把解析器换成一个没人听的端口 ⇒ 必须是「域名解析失败」+ 退出码 2 +
#     给 `UYA_AGENT_DNS` 这条自救路，**且不许提 TLS**（那正是这条线要修的谎）；
#     流式与非流式**各跑一遍** —— 两条路的档位映射以前是各写一份的（非流式那份连档位
#     都没有，DNS 失败只会说「检查 base-url / 网络」）；
#   * `--print-config` 的 `dns = … (source: …)`：显式解析器与本地文件两个来源各验一条。
e2e-dns: build
	@set -e; \
	ws=$$(pwd)/build/selftest_dns_e2e; req=$$ws/req.bin; \
	rm -rf $$ws; mkdir -p $$ws; \
	dnslog=$$ws/dns.log; gwlog=$$ws/gw.log; \
	cleanup() { kill $$dnsp 2>/dev/null || true; kill $$gwp 2>/dev/null || true; \
		rm -rf $$ws; }; \
	trap cleanup EXIT; \
	python3 testdata/mock_dns.py 0 127.0.0.1 > $$dnslog 2>&1 & dnsp=$$!; \
	python3 testdata/mock_gateway_portable.py 0 $$req > $$gwlog 2>&1 & gwp=$$!; \
	sleep 0.6; \
	dp=$$(awk '/^PORT/{print $$2}' $$dnslog); \
	gp=$$(awk '/^PORT/{print $$2}' $$gwlog); \
	[ -n "$$dp" ] || { echo "FAIL: 假 DNS 没起来"; cat $$dnslog; exit 1; }; \
	[ -n "$$gp" ] || { echo "FAIL: 假网关没起来"; cat $$gwlog; exit 1; }; \
	: "---- ① 正腿：自家解析器 + .invalid 域名（真解析器必然解不出来）----"; \
	: "  假网关回的是整段 JSON，所以两条腿都走 --no-stream（SSE 那条由 selftest 的轮次管）"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_DNS=127.0.0.1:$$dp UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=chat --model dns-m \
		--base-url "http://mock-dns-e2e.invalid:$$gp/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 20000 "hi" \
		> $$ws/out.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: 显式解析器那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out.txt; cat $$dnslog; exit 1; }; \
	grep -q "PORTABLE-OK" $$ws/out.txt \
		|| { echo "FAIL: 假网关的答复没上屏（请求没到）"; cat $$ws/out.txt; exit 1; }; \
	[ -s $$req ] || { echo "FAIL: 假网关一个请求都没收到"; exit 1; }; \
	grep -q '"model":"dns-m"\|"model": *"dns-m"' $$req \
		|| { echo "FAIL: 请求里的模型不是父进程给的那个"; head -c 400 $$req; exit 1; }; \
	: "---- ①b 正腿：responses 那条协议上也一样（同一个解析器）----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_DNS=127.0.0.1:$$dp UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=responses --model dns-r \
		--base-url "http://mock-dns-e2e.invalid:$$gp/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 20000 "hi" \
		> $$ws/out2.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: responses 那条腿没跑通（rc=$$rc）"; \
		cat $$ws/out2.txt; exit 1; }; \
	grep -q '"model":"dns-r"\|"model": *"dns-r"' $$req \
		|| { echo "FAIL: responses 那次请求没到假网关"; head -c 400 $$req; exit 1; }; \
	: "---- ② 反腿：解析器不通（流式）----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_DNS=127.0.0.1:1 UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --api=chat --model dns-m \
		--base-url "http://mock-dns-e2e.invalid:$$gp/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 5000 "hi" > $$ws/bad.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "2" ] || { echo "FAIL: 解析失败时退出码应当是 2（传输错），实际 $$rc"; \
		cat $$ws/bad.txt; exit 1; }; \
	grep -q "域名解析失败" $$ws/bad.txt \
		|| { echo "FAIL: 没说是域名解析失败"; cat $$ws/bad.txt; exit 1; }; \
	grep -q "UYA_AGENT_DNS" $$ws/bad.txt \
		|| { echo "FAIL: 没给出 UYA_AGENT_DNS 这条自救路"; cat $$ws/bad.txt; exit 1; }; \
	if grep -q "TLS" $$ws/bad.txt; then \
		echo "FAIL: DNS 失败却说成了 TLS（这条线要修的就是这个谎）"; \
		cat $$ws/bad.txt; exit 1; fi; \
	: "---- ③ 反腿：解析器不通（非流式：另一条路也要分类）----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_DNS=127.0.0.1:1 UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=chat --model dns-m \
		--base-url "http://mock-dns-e2e.invalid:$$gp/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 5000 "hi" > $$ws/bad2.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "2" ] || { echo "FAIL: 非流式那条路的退出码应当是 2，实际 $$rc"; \
		cat $$ws/bad2.txt; exit 1; }; \
	grep -q "域名解析失败" $$ws/bad2.txt \
		|| { echo "FAIL: 非流式那条路还在说「网络或 TLS 校验」"; \
		cat $$ws/bad2.txt; exit 1; }; \
	: "---- ④ --print-config 的 dns 行（两个来源）----"; \
	out=$$(env -u UYA_AGENT_DNS $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "^dns = " \
		|| { echo "FAIL: print-config 没有 dns 那一行"; echo "$$out" | grep -i dns; exit 1; }; \
	out=$$(UYA_AGENT_DNS=127.0.0.1:$$dp $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "dns = 127.0.0.1:$$dp  (source: \$$UYA_AGENT_DNS)" \
		|| { echo "FAIL: 显式解析器的来源没报成 env"; echo "$$out" | grep "^dns"; exit 1; }; \
	echo "e2e-dns: 通过（自家解析器跑通 .invalid；流式与非流式都把 DNS 失败说成人话；print-config 两个来源）"

# P92：出站代理（离线，全程只打 127.0.0.1）。
#   判据的形状：
#     * 正腿必须**穿过代理到达上游** —— 断言假网关真收到了请求（`req.bin` 非空）**且**
#       代理日志里那一行是**绝对形式**（`ABS POST http://…`）。只断言「答复上屏」时，
#       直连的实现也能跑绿（那就成了假绿）。
#     * 反腿必须说人话且**不许提 TLS/DNS** —— 配了代理时「连不上」的真原因是代理，
#       而这条线要修的正是「三种失败糊成同一句」（与 e2e-dns 的反腿同形）。
#     * 回环那条腿是「本机目标一律直连」的落点：代理指向一个死端口，请求照样跑通。
e2e-proxy: build
	@set -e; \
	ws=$$(pwd)/build/selftest_proxy_e2e; req=$$ws/req.bin; \
	rm -rf $$ws; mkdir -p $$ws; \
	plog=$$ws/proxy.log; gwlog=$$ws/gw.log; \
	cleanup() { for p in $$pp $$gwp $$rp $$gws $$ps2 $$dp $$pp2; do \
		kill $$p 2>/dev/null || true; done; rm -rf $$ws; }; \
	trap cleanup EXIT; \
	: "--- 起夹具：网关先起（代理要把它当 --upstream 的目标改写）---"; \
	python3 testdata/mock_gateway_portable.py 0 $$req > $$gwlog 2>&1 & gwp=$$!; \
	python3 testdata/mock_proxy.py 0 $$ws/reject.log --reject 407 \
		> $$ws/reject.port 2>&1 & rp=$$!; \
	sleep 0.6; \
	gport=$$(awk '/^PORT/{print $$2}' $$gwlog); \
	[ -n "$$gport" ] || { echo "FAIL: 假网关没起来"; cat $$gwlog; exit 1; }; \
	: "--- 假代理：目标名（.invalid）只用于断言，真连接经 --upstream 落到假网关 ---"; \
	python3 testdata/mock_proxy.py 0 $$plog --upstream 127.0.0.1:$$gport \
		> $$ws/proxy.port 2>&1 & pp=$$!; \
	: "--- 流式那条路要真的 SSE 上游：另一个网关 + 另一个代理 ---"; \
	python3 testdata/mock_gateway_sse.py 0 1 50 > $$ws/gwsse.log 2>&1 & gws=$$!; \
	sleep 0.8; \
	sport=$$(awk '/^PORT/{print $$2}' $$ws/gwsse.log); \
	[ -n "$$sport" ] || { echo "FAIL: SSE 假网关没起来"; \
		cat $$ws/gwsse.log; exit 1; }; \
	python3 testdata/mock_proxy.py 0 $$ws/proxysse.log \
		--upstream 127.0.0.1:$$sport > $$ws/proxysse.port 2>&1 & ps2=$$!; \
	: "--- 掐断腿的假代理：CONNECT 照收、200 照回，然后把隧道掐断 ---"; \
	python3 testdata/mock_proxy.py 0 $$ws/drop.log --tunnel-drop \
		> $$ws/drop.port 2>&1 & dp=$$!; \
	sleep 0.6; \
	pport=$$(awk '/^PORT/{print $$2}' $$ws/proxy.port); \
	rport=$$(awk '/^PORT/{print $$2}' $$ws/reject.port); \
	sport2=$$(awk '/^PORT/{print $$2}' $$ws/proxysse.port); \
	dport=$$(awk '/^PORT/{print $$2}' $$ws/drop.port); \
	[ -n "$$pport" ] || { echo "FAIL: 假代理没起来"; cat $$ws/proxy.port; exit 1; }; \
	[ -n "$$rport" ] || { echo "FAIL: 拒绝腿的假代理没起来"; \
		cat $$ws/reject.port; exit 1; }; \
	[ -n "$$sport2" ] || { echo "FAIL: 流式那条腿的假代理没起来"; \
		cat $$ws/proxysse.port; exit 1; }; \
	[ -n "$$dport" ] || { echo "FAIL: 掐断腿的假代理没起来"; \
		cat $$ws/drop.port; exit 1; }; \
	: "---- ① 正腿：env 档，请求穿过代理到达上游（明文目标 = 绝对形式）----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_PROXY=127.0.0.1:$$pport UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=chat --model px-m \
		--base-url "http://mock-proxy-e2e.invalid:$$gport/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 20000 "hi" \
		> $$ws/out.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: 走代理那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out.txt; cat $$plog; exit 1; }; \
	grep -q "PORTABLE-OK" $$ws/out.txt \
		|| { echo "FAIL: 假网关的答复没上屏"; cat $$ws/out.txt; exit 1; }; \
	[ -s $$req ] || { echo "FAIL: 假网关一个请求都没收到（请求没穿过代理）"; exit 1; }; \
	grep -q '"model":"px-m"\|"model": *"px-m"' $$req \
		|| { echo "FAIL: 请求里的模型不是父进程给的那个"; head -c 400 $$req; exit 1; }; \
	grep -q "^ABS POST http://mock-proxy-e2e.invalid:$$gport/v1" $$plog \
		|| { echo "FAIL: 代理日志里没有绝对形式的请求行（代理模式没生效）"; \
		cat $$plog; exit 1; }; \
	: "---- ② 正腿：流式那条路（hc_open）也走同一个代理 ----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_PROXY=127.0.0.1:$$sport2 UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --api=chat --model px-s \
		--base-url "http://mock-proxy-e2e.invalid:$$sport/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 20000 "hi" \
		> $$ws/out2.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: 流式那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out2.txt; exit 1; }; \
	grep -q "SELFTEST_OK" $$ws/out2.txt \
		|| { echo "FAIL: 流式那条路的答复没上屏"; cat $$ws/out2.txt; exit 1; }; \
	grep -q "^ABS POST http://mock-proxy-e2e.invalid:$$sport/v1" $$ws/proxysse.log \
		|| { echo "FAIL: 流式那条路的请求没走代理"; \
		cat $$ws/proxysse.log; exit 1; }; \
	: "---- ③ 凭据腿：user:pass@ 要变成 Proxy-Authorization: Basic … ----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL \
		UYA_AGENT_PROXY="http://user:pass@127.0.0.1:$$pport" UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=chat --model px-c \
		--base-url "http://mock-proxy-e2e.invalid:$$gport/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 20000 "hi" \
		> $$ws/out3.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: 带凭据那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out3.txt; exit 1; }; \
	grep -q "^AUTH Basic dXNlcjpwYXNz" $$plog \
		|| { echo "FAIL: 代理没收到 Proxy-Authorization（凭据没发出去）"; \
		cat $$plog; exit 1; }; \
	: "---- ④ CLI 档：--proxy 与 env 同效 ----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL -u UYA_AGENT_PROXY UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=chat --model px-cli \
		--proxy 127.0.0.1:$$pport \
		--base-url "http://mock-proxy-e2e.invalid:$$gport/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 20000 "hi" \
		> $$ws/out4.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: --proxy 那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out4.txt; exit 1; }; \
	grep -q '"model":"px-cli"\|"model": *"px-cli"' $$req \
		|| { echo "FAIL: --proxy 那一轮的请求没到上游"; exit 1; }; \
	: "---- ⑤ --no-proxy 压过 env（直连：代理日志里不该再多一行）----"; \
	before=$$(wc -l < $$plog); \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_PROXY=127.0.0.1:$$pport UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=chat --model px-off \
		--no-proxy --base-url "http://127.0.0.1:$$gport/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 20000 "hi" \
		> $$ws/out5.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: --no-proxy 那一轮没跑通（rc=$$rc）"; \
		cat $$ws/out5.txt; exit 1; }; \
	after=$$(wc -l < $$plog); \
	[ "$$before" = "$$after" ] \
		|| { echo "FAIL: --no-proxy 之后代理还是被用了"; cat $$plog; exit 1; }; \
	: "---- ⑥ 反腿：代理连不上 ⇒ rc=2、说代理、不许提 TLS/DNS ----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_PROXY=127.0.0.1:1 UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --api=chat --model px-m --api-retry-max 0 \
		--base-url "http://mock-proxy-e2e.invalid:$$gport/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 5000 "hi" > $$ws/bad.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "2" ] || { echo "FAIL: 代理连不上时退出码应当是 2（传输错），实际 $$rc"; \
		cat $$ws/bad.txt; exit 1; }; \
	grep -q "代理没打通" $$ws/bad.txt \
		|| { echo "FAIL: 没说是代理没打通"; cat $$ws/bad.txt; exit 1; }; \
	grep -q "UYA_AGENT_PROXY" $$ws/bad.txt \
		|| { echo "FAIL: 没给出 UYA_AGENT_PROXY 这条自救路"; cat $$ws/bad.txt; exit 1; }; \
	if grep -q "TLS\|域名解析" $$ws/bad.txt; then \
		echo "FAIL: 代理失败却说成了 TLS/DNS（这条线要修的就是这个谎）"; \
		cat $$ws/bad.txt; exit 1; fi; \
	: "---- ⑥b 反腿：代理接了 CONNECT 却把隧道掐断 ⇒ 报握手失败，"; \
	: "  但目标要写**真目标**（不是代理）、且不许印上一次的证书指纹 ----"; \
	: "  P95 用户报的现场：报告里「目标 = 本机代理:端口」与「leaf = 上一个回合那台"; \
	: "  站点的证书」互相矛盾，看的人被指向完全错的方向。"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_PROXY=127.0.0.1:$$dport \
		UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=chat --model px-drop \
		--api-retry-max 0 \
		--base-url "https://mock-proxy-e2e.invalid:443/v1" --workspace $$ws \
		--agent-home $$ws/drophome --timeout-ms 5000 "hi" \
		> $$ws/drop.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "2" ] || { echo "FAIL: 隧道被掐断时退出码应当是 2，实际 $$rc"; \
		cat $$ws/drop.txt; exit 1; }; \
	grep -q "TLS 握手失败" $$ws/drop.txt \
		|| { echo "FAIL: 隧道被掐断没按握手失败报出来"; \
		cat $$ws/drop.txt; exit 1; }; \
	grep -q "目标 = mock-proxy-e2e.invalid:443" $$ws/drop.txt \
		|| { echo "FAIL: 目标写错了（应当是隧道里的真目标，不是代理）"; \
		cat $$ws/drop.txt; exit 1; }; \
	grep -q "（经代理 127.0.0.1:$$dport）" $$ws/drop.txt \
		|| { echo "FAIL: 没把「代理是谁」印出来"; cat $$ws/drop.txt; exit 1; }; \
	grep -q "隧道多半被对端掐断" $$ws/drop.txt \
		|| { echo "FAIL: 经代理那条路的下一步提示没给出来"; \
		cat $$ws/drop.txt; exit 1; }; \
	if grep -q "leaf SHA-256" $$ws/drop.txt; then \
		echo "FAIL: 这一次没拿到证书却印了指纹（那是上一次的，报告在说谎）"; \
		cat $$ws/drop.txt; exit 1; fi; \
	: "---- ⑦ 反腿：CONNECT 被回 407 ⇒ rc=2、文案点名凭据 ----"; \
	: "  目标写成 https://（走 CONNECT 隧道）：隧道被拒时根本不会开始 TLS 握手，"; \
	: "  所以这条腿不需要证书，也不联网 —— 它判的正是「代理拒绝」那一档。"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_PROXY=127.0.0.1:$$rport UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --api=chat --model px-m --api-retry-max 0 \
		--base-url "https://mock-proxy-e2e.invalid:$$gport/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 5000 "hi" > $$ws/bad2.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "2" ] || { echo "FAIL: 407 时退出码应当是 2，实际 $$rc"; \
		cat $$ws/bad2.txt; exit 1; }; \
	grep -q "407" $$ws/bad2.txt \
		|| { echo "FAIL: 407 的文案里没带状态码（用户不知道该改凭据）"; \
		cat $$ws/bad2.txt; exit 1; }; \
	: "---- ⑧ 反腿：取值非法（env 与 CLI 各一次）⇒ rc=1 + 形状提示 ----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_PROXY="socks5://127.0.0.1:1080" \
		UYA_AGENT_API_KEY=k $(OUT) --no-dsh-config --no-tui --print-config \
		> $$ws/bad3.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "1" ] || { echo "FAIL: 非法代理取值应当 rc=1（用法错），实际 $$rc"; \
		cat $$ws/bad3.txt; exit 1; }; \
	grep -q "只支持 http://" $$ws/bad3.txt \
		|| { echo "FAIL: 没点出「只支持 http://」"; cat $$ws/bad3.txt; exit 1; }; \
	grep -q "UYA_AGENT_PROXY" $$ws/bad3.txt \
		|| { echo "FAIL: 没点名来源是 UYA_AGENT_PROXY"; cat $$ws/bad3.txt; exit 1; }; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL -u UYA_AGENT_PROXY UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --proxy=127.0.0.1:70000 --print-config \
		> $$ws/bad4.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "1" ] || { echo "FAIL: 端口越界的 --proxy= 应当 rc=1，实际 $$rc"; \
		cat $$ws/bad4.txt; exit 1; }; \
	grep -q "来源：--proxy" $$ws/bad4.txt \
		|| { echo "FAIL: 没点名来源是 --proxy"; cat $$ws/bad4.txt; exit 1; }; \
	: "---- ⑨ --print-config 的 proxy 行（default / env / cli / --no-proxy）----"; \
	out=$$(env -u UYA_AGENT_PROXY $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "^proxy = (none)  (source: default)" \
		|| { echo "FAIL: 默认应当是 (none)/default"; echo "$$out" | grep "^proxy"; exit 1; }; \
	out=$$(UYA_AGENT_PROXY=127.0.0.1:$$pport $(OUT) --no-dsh-config --print-config 2>&1); \
	echo "$$out" | grep -q "^proxy = 127.0.0.1:$$pport  (source: env)" \
		|| { echo "FAIL: env 档没印成 env"; echo "$$out" | grep "^proxy"; exit 1; }; \
	out=$$(env -u UYA_AGENT_PROXY $(OUT) --no-dsh-config --print-config \
		--proxy 127.0.0.1:$$pport 2>&1); \
	echo "$$out" | grep -q "^proxy = 127.0.0.1:$$pport  (source: cli)" \
		|| { echo "FAIL: cli 档没印成 cli"; echo "$$out" | grep "^proxy"; exit 1; }; \
	out=$$(UYA_AGENT_PROXY=127.0.0.1:$$pport $(OUT) --no-dsh-config --print-config \
		--no-proxy 2>&1); \
	echo "$$out" | grep -q "^proxy = (disabled by --no-proxy)  (source: cli)" \
		|| { echo "FAIL: --no-proxy 没印成「显式关掉」"; echo "$$out" | grep "^proxy"; \
		exit 1; }; \
	: "---- ⑩ 回环绕过：代理指向死端口，本机目标照样直连跑通 ----"; \
	rc=0; \
	env -u UYA_AGENT_BASE_URL UYA_AGENT_PROXY=127.0.0.1:1 UYA_AGENT_API_KEY=k \
		$(OUT) --no-dsh-config --no-tui --no-stream --api=chat --model px-loop \
		--base-url "http://127.0.0.1:$$gport/v1" --workspace $$ws \
		--agent-home $$ws/home --timeout-ms 20000 "hi" \
		> $$ws/out6.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: 回环目标没绕过代理（rc=$$rc）"; \
		cat $$ws/out6.txt; exit 1; }; \
	grep -q "PORTABLE-OK" $$ws/out6.txt \
		|| { echo "FAIL: 绕过代理那一轮没拿到答复"; cat $$ws/out6.txt; exit 1; }; \
	: "---- ⑪ 正腿：代理写在 --provider-config 的根级 proxy: 里 ----"; \
	: "  环境里没有 UYA_AGENT_PROXY：要绿就只能靠那份 pf 文件里的 proxy: 。"; \
	: "  判据落在代理日志的**绝对形式**请求行上 —— 直连（假绿）印不出来。"; \
	python3 testdata/mock_proxy.py 0 $$ws/pf.log \
		--upstream 127.0.0.1:$$gport > $$ws/pf.port 2>&1 & pp2=$$!; \
	sleep 0.6; \
	pfport=$$(awk '/^PORT/{print $$2}' $$ws/pf.port); \
	[ -n "$$pfport" ] || { echo "FAIL: pf 腿的假代理没起来"; \
		cat $$ws/pf.port; exit 1; }; \
	: "--- pf 文件：端点/协议/模型全在文件里，代理也在文件里 ---"; \
	printf '%s\n' \
		"proxy: 127.0.0.1:$$pfport" \
		"providers:" \
		"  mock:" \
		"    api: openai-completions" \
		"    baseURL: http://mock-proxy-e2e.invalid:$$gport/v1" \
		"    apiKey: k" \
		"    models:" \
		"      - id: px-pf" \
		"default: mock" > $$ws/pf.yaml; \
	: "--- 不给 --model/--api/--base-url，env 里也不留任何代理 ---"; \
	: "  路线/模型/协议/目录这一族 env 也全摘掉：宿主里一般留着"; \
	: "  UYA_AGENT_PROVIDER / MODEL / BASE_URL 这些值，它们会顶掉 pf 文件"; \
	: "  里的 default:，于是这条腿的证据就不再只来自文件 —— 红了也分不清"; \
	: "  是「文件没生效」还是「环境赢了」。前提是文件唯一，所以摘干净。"; \
	rc=0; \
	env -u UYA_AGENT_PROVIDER -u UYA_AGENT_MODEL -u UYA_AGENT_BASE_URL \
		-u UYA_AGENT_PROXY -u UYA_AGENT_API -u UYA_AGENT_API_KEY \
		-u UYA_AGENT_PROVIDER_CONFIG -u UYA_AGENT_CONTEXT_WINDOW \
		-u UYA_AGENT_REASONING_EFFORT -u DSH_HOME \
		$(OUT) --no-dsh-config --no-tui --no-stream \
		--provider-config $$ws/pf.yaml --workspace $$ws \
		--agent-home $$ws/pfhome --timeout-ms 20000 "hi" \
		> $$ws/pfout.txt 2>&1 || rc=$$?; \
	[ "$$rc" = "0" ] || { echo "FAIL: pf 文件里的 proxy: 那一轮没跑通（rc=$$rc）"; \
		cat $$ws/pfout.txt; cat $$ws/pf.log; exit 1; }; \
	grep -q "PORTABLE-OK" $$ws/pfout.txt \
		|| { echo "FAIL: pf 腿的答复没上屏"; cat $$ws/pfout.txt; exit 1; }; \
	grep -q "^ABS POST http://mock-proxy-e2e.invalid:$$gport/v1" $$ws/pf.log \
		|| { echo "FAIL: 文件里的 proxy: 没生效（代理日志里没有绝对形式请求行）"; \
		echo "      直连也能让答复上屏，所以这里绿了就是假绿：代理被绕过"; \
		cat $$ws/pf.log; cat $$ws/pfout.txt; exit 1; }; \
	grep -q '"model":"px-pf"\|"model": *"px-pf"' $$req \
		|| { echo "FAIL: 请求里的模型不是 pf 文件写的 px-pf（被别处默认值顶掉）"; \
		head -c 400 $$req; exit 1; }; \
	echo "e2e-proxy: 通过（请求真穿过代理到上游；流式/凭据/CLI 档各一条；代理失败说人话；非法值 rc=1；回环绕过；隧道掐断时目标/代理分开印且不印旧指纹；pf 文件里的 proxy: 在无环境代理时也真走代理）"


# 步数默认值回归（离线，--print-config 不联网）：默认不限步数（0）；CLI 与环境变量同口径。
# 默认值从「12 步熔断」改成「不限」是本仓库的显式决策（对齐 DSH：没有步数上限），
# 所以这条常驻守着：默认值、显式值、0、非法值告警四条路径都要对。
e2e-steps: build
	@set -e; \
	out=$$($(OUT) --print-config 2>&1); \
	echo "$$out" | grep -q "max_steps = unlimited (0)" \
		|| { echo "FAIL: 默认不是不限步数"; exit 1; }; \
	out=$$($(OUT) --max-steps 7 --print-config 2>&1); \
	echo "$$out" | grep -q "max_steps = 7" \
		|| { echo "FAIL: --max-steps 7 没有生效"; exit 1; }; \
	out=$$($(OUT) --max-steps 0 --print-config 2>&1); \
	echo "$$out" | grep -q "max_steps = unlimited (0)" \
		|| { echo "FAIL: --max-steps 0 不等于不限步数"; exit 1; }; \
	out=$$(UYA_AGENT_MAX_STEPS=9 $(OUT) --print-config 2>&1); \
	echo "$$out" | grep -q "max_steps = 9" \
		|| { echo "FAIL: UYA_AGENT_MAX_STEPS 没有生效"; exit 1; }; \
	out=$$(UYA_AGENT_MAX_STEPS=0 $(OUT) --print-config 2>&1); \
	echo "$$out" | grep -q "max_steps = unlimited (0)" \
		|| { echo "FAIL: UYA_AGENT_MAX_STEPS=0 不等于不限步数"; exit 1; }; \
	out=$$($(OUT) --max-steps nope --print-config 2>&1); \
	echo "$$out" | grep -q "warning: --max-steps" \
		|| { echo "FAIL: 非法 --max-steps 没有告警"; exit 1; }; \
	echo "$$out" | grep -q "max_steps = unlimited (0)" \
		|| { echo "FAIL: 非法 --max-steps 应回落到默认（不限）"; exit 1; }; \
	echo "e2e-steps: 通过（默认不限步数；--max-steps / UYA_AGENT_MAX_STEPS 同口径）"

# 输出上限的 env 档（离线，--print-config 不联网）。P133 现场：端点对 max_tokens
# 是**硬拒绝**而不是截断 —— freeshare 的 claude-fable-5-1 只给 128000，而本仓默认发
# DEFAULT_MAX_OUTPUT_TOKENS（256000，P61）⇒ 每一回合第一发都是
# `HTTP 400 max_tokens: 256000 > 128000`。conf 能写的只有 env（`. ~/xxx.conf`），
# 所以这一档要常驻守着：默认值 / env 生效 / 带单位 / CLI 压过 env / 非法值告警。
e2e-maxtokens: build
	@set -e; \
	out=$$($(OUT) --print-config 2>&1); \
	echo "$$out" | grep -q "max_tokens = 256000  (source: default" \
		|| { echo "FAIL: 默认输出上限不是 256000"; exit 1; }; \
	out=$$(UYA_AGENT_MAX_TOKENS=128000 $(OUT) --print-config 2>&1); \
	echo "$$out" | grep -q "max_tokens = 128000  (source: env" \
		|| { echo "FAIL: UYA_AGENT_MAX_TOKENS 没有生效"; exit 1; }; \
	out=$$(UYA_AGENT_MAX_TOKENS=128K $(OUT) --print-config 2>&1); \
	echo "$$out" | grep -q "max_tokens = 128000  (source: env" \
		|| { echo "FAIL: UYA_AGENT_MAX_TOKENS=128K 应当是 128000"; exit 1; }; \
	out=$$(UYA_AGENT_MAX_TOKENS=128000 $(OUT) --max-tokens 64000 --print-config 2>&1); \
	echo "$$out" | grep -q "max_tokens = 64000  (source: cli" \
		|| { echo "FAIL: --max-tokens 应压过 env"; exit 1; }; \
	out=$$(UYA_AGENT_MAX_TOKENS=128KB $(OUT) --print-config 2>&1); \
	echo "$$out" | grep -q "warning: UYA_AGENT_MAX_TOKENS 不是正整数" \
		|| { echo "FAIL: 非法 env 值没有告警"; exit 1; }; \
	echo "$$out" | grep -q "max_tokens = 256000  (source: default" \
		|| { echo "FAIL: 非法 env 值应回落到默认"; exit 1; }; \
	echo "e2e-maxtokens: 通过（默认 256000；env / K 单位 / cli 优先级 / 非法值告警）"

# DSH 自己的会话列表（读 ~/.dsh/sessions，含 zstd）
e2e-dsh: build
	$(OUT) --list-dsh-sessions

# P30：运行中的命令不再等 step 边界（真终端 + 假网关；离线，不联网）
#   三条验收（脚本见 testdata/pty_drive.py，假网关见 testdata/mock_gateway_sse.py）：
#     1) 单步长流式里敲 /status：浮层必须 ≤800ms 出现，且那一刻回合还在跑
#        （旧实现要等这一步走完 —— 3s 的单步流实测 2245ms，用户看到的就是卡死）
#     2) 回合运行中敲 /new：立刻回执 + 中断当前回合（随后由主循环开新会话）
#     3) esc 中断一回合之后再发一条任务：必须正常跑完（曾经被粘住的中断标志秒断）
#   P31 起再加四条「请求在飞」的验收（判据与数字见 §19 的 P31 验收记录）：
#     4) 响应头还没回来时敲 /status：≤800ms（旧实现要等头到 —— 3s 的头实测 2280ms）
#     5) 空闲敲 /status：≤150ms（旧实现 242ms = 等下一次 200ms 轮询）
#     6) bash 跑着时敲 /status：≤200ms（且回合仍在跑）
#     7) 压缩的摘要请求在飞时敲 /status：≤300ms（且必须证明压缩真发过请求）
#   P41 起再加一条「选择框」的验收（真终端里的人机路径，本场不发请求、不建 worktree）：
#     8) 命令面板里选中 /worktree（ctrl+p → 过滤 → 回车）与裸 /worktree 都要开出动作选择框
#        （七行 + ✓ 标当前模式）→ ↓ 到 finish → 回车翻出「确认 finish？」→ 再回车
#        （默认游标是「取消」）什么都不做
#   P53 起再加一条「浮层全屏」的验收（真终端里的 ctrl+f / F11，判据全是屏幕几何）：
#     9) /status 开出来是居中框（顶边 > 0 行、左边框 > 0 列）→ ctrl+f 顶到屏幕四边
#        （顶边第 0 行、左右边框正好 0 与 cols-1、标题带 ` · 全屏`）→ **面板与脚注都还在**、
#        底边压在面板之上 → F11 关回居中（顶边 > 0 行）→ 再 ctrl+f、esc 关掉浮层
#   踩坑 114 起再加一条「运行中按 ctrl+t」的验收（真终端；假网关第 6 个参数 todo_first=1
#   让第一次请求回一个 todo_write，于是常驻块的折叠行真的在屏幕上）：
#    10) 回合运行中（第 2 步流式在飞）按 ctrl+t → `┌─ tasks ` ≤1.5s 上屏，且那一刻
#        SELFTEST_OK 还没出现（＝不是「回合跑完才补画」）→ 再按一次收回折叠行
#   PTY_DUMP=1 会把子进程屏幕打出来（P41 那场会多打两张框的屏幕）；单跑一个场景：
#     python3 testdata/pty_drive.py --port <假网关端口> --workspace /tmp/ws status-single-step
p30-check: build
	@python3 testdata/pty_drive.py --suite

# P42：/watch —— 子代理的实时过程消息（真终端 + 假网关；离线，不联网）
#   判据（脚本见 testdata/pty_drive_watch.py，假网关见 testdata/mock_gateway_watch.py）：
#     父代理派一个「先思考、再跑 sleep N 的 bash」的子代理；期间敲 /watch sub-1，
#     `[step …]` 与 `▸ bash …` 必须**在子代理结束之前**就上屏（这才是「实时」）。
#   对照旧行为：子代理的 fd 1/2 → /dev/null，管道只承载终态答复，所以面板上那列
#   「已收输出行数」对普通 subagent 恒为 0 —— 运行中从管道看不到任何过程消息。
e2e-watch: build
	@set -e; \
	ws=build/selftest_p41_watch; rm -rf $$ws; mkdir -p $$ws; \
	python3 testdata/mock_gateway_watch.py 0 8 > $$ws/gw.log 2>&1 & \
	gw=$$!; \
	trap "kill $$gw 2>/dev/null || true" EXIT; \
	sleep 1.2; \
	port=$$(awk '/^PORT/{print $$2}' $$ws/gw.log); \
	[ -n "$$port" ] || { echo "FAIL: 假网关没打印端口"; cat $$ws/gw.log; exit 1; }; \
	UYA_BIN=$(OUT) python3 testdata/pty_drive_watch.py --port $$port --workspace $$ws; \
	echo "e2e-watch: 通过（/watch 在子代理结束前就读到 [step]/▸ bash）"

# P46：/watch 现役清单「选中即跟随」+ 回合运行中当场派发（真终端 + 假网关；离线，不联网）
#   判据（同一条脚本的两条腿，见 testdata/pty_drive_watch.py）：
#     pick    ：裸 /watch → 清单浮层（游标默认落在第一个代理行）→ **一次回车**就开跟随浮层，
#               且 `[step …]` / `▸ bash …` 仍在子代理结束之前上屏；
#     running ：假网关把父代理的收尾按住 12 s（响应头都不发），这段时间里敲 /watch sub-1
#               → 必须**当场**开跟随浮层（屏幕上还没有 PARENT-DONE-OK），而不是等回合结束。
#   对照旧行为：①清单借 /tasks 的 TUI_OVK_TASKS kind ⇒ 回车交出的行没人接、被静默丢掉
#   （「选中一个代理」= 什么都没发生）；②回合运行中敲的 `/watch sub-1` 在 step 边界那条路上
#   整行匹配不上安全集，被当成给模型的文本 —— 两条都是「敲了没反应」。
e2e-watch-pick: build
	@set -e; \
	ws=build/selftest_p46_watchpick; rm -rf $$ws; mkdir -p $$ws; \
	python3 testdata/mock_gateway_watch.py 0 10 0 > $$ws/gw-pick.log 2>&1 & \
	gw1=$$!; \
	python3 testdata/mock_gateway_watch.py 0 10 12 > $$ws/gw-run.log 2>&1 & \
	gw2=$$!; \
	trap "kill $$gw1 $$gw2 2>/dev/null || true" EXIT; \
	sleep 1.2; \
	p1=$$(awk '/^PORT/{print $$2}' $$ws/gw-pick.log); \
	p2=$$(awk '/^PORT/{print $$2}' $$ws/gw-run.log); \
	[ -n "$$p1" ] && [ -n "$$p2" ] || { echo "FAIL: 假网关没打印端口"; cat $$ws/gw-*.log; exit 1; }; \
	UYA_BIN=$(OUT) python3 testdata/pty_drive_watch.py --port $$p1 --workspace $$ws/pick --sleep 10 --mode pick; \
	UYA_BIN=$(OUT) python3 testdata/pty_drive_watch.py --port $$p2 --workspace $$ws/running --sleep 10 --mode running --parent-hold 12; \
	echo "e2e-watch-pick: 通过（清单一次回车即跟随 + 回合运行中当场开跟随浮层）"

# P163：工人 Esc 停本回合 + 输入「继续」接着跑（真 TUI + 假网关 + PTY 驱动；离线）
#   判据（docs/worker-esc-stop-resume-design.md §4.2）：
#     ① 父代理派工人，工人**真的跑到** `sleep 20`（按 /proc 的子进程树判，不看屏）；
#     ② Ctrl+B n 切到工人标签 → 发**单独一个** ESC 字节（0x1b，后跟 ≥150ms 静默）
#        → 工人**还活着**（PTY 里那个父进程的 children 里仍有它、且不是僵尸）、
#        屏上出现「已中断」、此时还没有 CHILD-DONE-OK；
#     ③ 敲「继续」+ 回车 → 工人给 CHILD-DONE-OK、网关收到带「继续」的工人请求、
#        父层出现 `[agents] sub-1 … idle`、TUI ctrl+d 之后退出码 0。
#   对照老树（一次性工人）：②就红 —— Esc 之后工人直接收摊，进程没了。
e2e-sub-esc: build
	@set -e; \
	ws=build/selftest_p163_subesc; rm -rf $$ws; mkdir -p $$ws; \
	python3 testdata/mock_gateway_subesc.py 0 > $$ws/gw.log 2>&1 & \
	gw=$$!; \
	trap "kill $$gw 2>/dev/null || true" EXIT; \
	sleep 1.2; \
	port=$$(awk '/^PORT/{print $$2}' $$ws/gw.log); \
	[ -n "$$port" ] || { echo "FAIL: 假网关没打印端口"; cat $$ws/gw.log; exit 1; }; \
	UYA_BIN=$(OUT) python3 testdata/pty_drive_subesc.py --port $$port --workspace $$ws; \
	echo "e2e-sub-esc: 通过（Esc 停本回合、工人不退出、输入继续接着跑完）"

# F1（P6 的 detach 契约）：**用户退出 agent 之后，真 TUI worker 要把当前回合跑完**。
# 现场是「工人没做完就退出」：主进程优雅退出会把它那块 PTY 的 master 带走，
# worker 的 fd 0 立刻 POLLHUP，而 `tui_poll_keys` 的 -2 分支以前不分青红皂白就置
# quit ⇒ worker 在下一个 step 边界按「用户要停」收口（docs/monitor-worker-detach-
# resume-design.md §1）。
# F2（恢复会话自动续跑）：detach 之后**已经死了**且没做完的 worker，`--continue`
# 时要自动续跑（同 sid + 固定提示词 + 新槽位 + 「已自动续跑为」通知）。
# 装置（testdata/mock_gateway_detach.py + pty_drive_detach.py，照 e2e-sub-esc 的套路）：
#   A 腿（--leg a）：① 父代理派一个工人；工人**真的**跑到那条慢 bash（判据在 /proc
#     的子进程树里）；② 父代理那一轮收口之后，驱动给它发 ctrl+d（优雅退出）；
#     ③ 断言父进程退出码 0 并打出 `[monitor] … detached`、**2 s 后工人仍活着且不是
#     僵尸**；随后工人把那一轮跑完（`<会话目录>/workers/sub-N/result` 含
#     `STATUS: DONE`），然后自己退出（不留长期挂着的孤儿）。
#   B 腿（--leg b）：同上拿到 detach，但驱动**立刻 SIGKILL** 工人（模拟崩掉；杀之前
#     断言旧 result 不存在或没有 STATUS: DONE），再 `--continue`。三层断言：新 TUI
#     的 /proc 子树里出现 `sh -c sleep N`；父会话日志有 `subagent/handoff` from=1,to=2
#     + `subagent/start` id=2 + `workers/sub-2/result` 含 STATUS: DONE；假网关
#     resume_reqs>=2 / resume_done_reqs>=1 / parent_note_reqs>=1 且日志有「已自动续跑为」。
#     最后再 ctrl+d 一次，断言**没有第二次**续跑（handoff 只有 1 条）。
# 对照老树（-2 直接置 quit）：A 腿③ 就红 —— 父进程一退，工人 ~1 s 内没了，result 不落盘。
# 对照无 F2：B 腿在「续跑的新工人不存在」与 resume_reqs==0 上红。
#   D 腿（--leg d，用户原话的另一半）：退出时工人**还在跑**，而且很快就 `--continue`
#     回来了。正确行为是「认领 + 让它接着跑 + 跑完叫醒监工」，**绝不能**再续跑出
#     一个重复的工人（F2 的 `alive` gate 就是为它设的，但一直没端到端证据）：
#     ① 同 A 拿到 ctrl+d 退出码 0，但判活的时间点是「退出那一刻」（工人还在跑）；
#     ② 立刻 `--continue`；③ 断言认领而不是续跑：屏上/日志有「已认领，仍在运行」、
#     父会话日志没有 `subagent/handoff` 也没有第二条 `subagent/start`（不许出现
#     `"id":2`）、假网关 resume_reqs==0、全局只有一条 `sh -c sleep N` 且它仍在原工人
#     子树里（认领来的工人已被 init 收养，**不在**新 TUI 的子树里 —— 所以判据是
#     「全局唯一」而不是「新子树里唯一」）；④ 原工人跑完写 result；⑤ 完成通知把
#     监工叫醒（parent_done_reqs>=1、屏上 `PARENT-WOKE-OK`），且「[子代理完成] sub-1」
#     在父会话日志里只出现一次；⑥ 再 ctrl+d 退出码 0。
#     ②′ 顺手切一趟标签（Ctrl+B n / Ctrl+B p）：认领来的工人标签必须是**工人
#     自己的 TUI pane**（信息行 `Build` chip + 底部 `shift+拖选` 提示），不是
#     日志级正文（缺 Build、底部写「输入仍发给主代理」）；切回主标签要能回主屏。
#     D 腿用**独立 workspace + 独立假网关**（计数器从 0 开始，不被 A/B 污染）；
#     sleep 取 15s：够「父退出 → 立刻回来」那段窗口，又不拖长。
# 收尾用**单引号** trap（`'kill $$gw $$gw2 …'`）：trap 体在**退出时**才展开；
# 双引号会在设置那一刻就展开，而 `gw2` 要到 D 腿才赋值 ⇒ D 腿的假网关会漏成孤儿。
# sleep 取 18s（>=15s）：给「父退出 → 杀工人」留足窗口，又不会把 CI 拖太长。
e2e-sub-detach: build
	@set -e; \
	ws=build/selftest_f1_detach; rm -rf $$ws; mkdir -p $$ws; \
	gw2=; \
	python3 testdata/mock_gateway_detach.py 0 18 > $$ws/gw.log 2>&1 & \
	gw=$$!; \
	trap 'kill $$gw $$gw2 2>/dev/null || true' EXIT; \
	sleep 1.2; \
	port=$$(awk '/^PORT/{print $$2}' $$ws/gw.log); \
	[ -n "$$port" ] || { echo "FAIL: 假网关没打印端口"; cat $$ws/gw.log; exit 1; }; \
	UYA_BIN=$(OUT) python3 testdata/pty_drive_detach.py --port $$port --workspace $$ws --leg a; \
	UYA_BIN=$(OUT) python3 testdata/pty_drive_detach.py --port $$port \
	    --workspace $$ws/resume --leg b --timeout 180; \
	mkdir -p $$ws/claim; \
	python3 testdata/mock_gateway_detach.py 0 15 > $$ws/claim/gw.log 2>&1 & \
	gw2=$$!; \
	sleep 1.2; \
	port2=$$(awk '/^PORT/{print $$2}' $$ws/claim/gw.log); \
	[ -n "$$port2" ] || { echo "FAIL: D 腿假网关没打印端口"; \
	    cat $$ws/claim/gw.log; exit 1; }; \
	UYA_BIN=$(OUT) python3 testdata/pty_drive_detach.py --port $$port2 \
	    --workspace $$ws/claim --leg d --timeout 120; \
	echo "e2e-sub-detach: 通过（A：detach 后工人跑完；B：自动续跑；C：编号不撞；D：认领、不重复、叫醒）"

# P33/P35：/sessions 列表（离线，行式 REPL 走真二进制）：三列 = 标题 / 工作区 / session id，
# **只列有标题的会话**（空标题的行整条不见），同 id 只留最后一条；
# **P35 起最新的排最后一行**（`--list-sessions` 与 `/sessions` 同一份）。
# TUI 浮层那条腿（宽箱体 / 逐行宽度不变量 / 默认游标落在最新那条 / 选中项取完整 id）
# 在 selftest 的 tui-sessions 轮里断言。
# P143：默认口径 = 当前工作区。夹具里有两条搬家记录（同一 id：先 ws_b 后 ws_a）：
#   * ws_a 的默认口径只看得见它自己那条（空标题那条被渲染层过滤）；
#   * `/sessions all` 看得见 ws_b 的 CTITLE，且搬家的 id 只出现一次、最新排最后一行；
#   * ws_b 的默认口径里**看不到**已经搬走的 id（过滤在去重之后 —— 否则两边都出现）；
#   * `--list-sessions` / `--list-sessions-all` 两条 CLI 入口各钉一次。
# 夹具根必须落在**任何 git 仓之外**（mktemp 到 /tmp，收尾删）：夹具建在仓库里时，
# 每一次 run 都会给会话另建一条 `<仓根>/.git/dsh-worktrees/session-<新 id>` 并搬进去
# （跑完的 index.jsonl 里就留着那些 cwd），P144 的归类于是把 want 折回**主仓根**，
# 与记录侧 ws-a / ws-b 的键再也对不上 —— 默认口径只剩空态（与二进制版本无关，
# 实测老二进制同红）。挪出 git 仓后 `pm_repo_root` 与 worktree 那条路都无从命中，
# 两侧键逐字节同旧口径，断言一条不松。
# 宿主 env 一并隔掉（`env -i`，照 :1099 e2e-ctxwindow 的纪律）：`UYA_AGENT_WORKSPACE`
# 之类会和 --workspace 打架；HOME 指到临时根，别把会话落进操作者的真家目录。
e2e-sessions: build
	@set -e; \
	root=$$(mktemp -d /tmp/uya-e2e-sessions.XXXXXX); \
	cleanup() { rm -rf $$root; }; \
	trap cleanup EXIT; \
	home=$$root/agent; \
	mkdir -p $$home/ws-a $$home/ws-b $$home/ws-empty $$home/ws-wt; \
	ws_a=$$(cd $$home/ws-a && pwd -P); \
	ws_b=$$(cd $$home/ws-b && pwd -P); \
	ws_e=$$(cd $$home/ws-empty && pwd -P); \
	ws_w=$$(cd $$home/ws-wt && pwd -P); \
	ida=session-aaaa1111-1111-4111-8111-111111111111; \
	idb=session-cccc3333-3333-4333-8333-333333333333; \
	idc=session-dddd4444-4444-4444-8444-444444444444; \
	idw=session-eeee5555-5555-4555-8555-555555555555; \
	idk=session-ffff6666-6666-4666-8666-666666666666; \
	{ \
	  printf '%s\n' "{\"id\":\"$$ida\",\"cwd\":\"$$ws_b\",\"lastActiveAt\":1000,\"title\":\"OLDTITLE-旧会话第一次记录\",\"model\":\"m\",\"delegationDepth\":0,\"turns\":0,\"events\":0,\"path\":\"/x\"}"; \
	  printf '%s\n' "{\"id\":\"$$idb\",\"cwd\":\"$$ws_b\",\"lastActiveAt\":7000,\"title\":\"CTITLE-中间会话\",\"model\":\"m\",\"delegationDepth\":0,\"turns\":0,\"events\":0,\"path\":\"/x\"}"; \
	  printf '%s\n' "{\"id\":\"$$ida\",\"cwd\":\"$$ws_a\",\"lastActiveAt\":9000,\"title\":\"NEWTITLE-最新会话第二次记录\",\"model\":\"m\",\"delegationDepth\":0,\"turns\":0,\"events\":0,\"path\":\"/x\"}"; \
	  printf '%s\n' "{\"id\":\"$$idc\",\"cwd\":\"$$ws_a\",\"lastActiveAt\":11000,\"title\":\"\",\"model\":\"m\",\"delegationDepth\":0,\"turns\":0,\"events\":0,\"path\":\"/x\"}"; \
	  printf '%s\n' "{\"id\":\"$$idw\",\"cwd\":\"$$ws_w/.git/dsh-worktrees/session-eeee5555-5555-4555-8555-555555555555\",\"lastActiveAt\":8000,\"title\":\"WTTITLE-工作树里的会话\",\"model\":\"m\",\"delegationDepth\":0,\"turns\":0,\"events\":0,\"path\":\"/x\"}"; \
	  printf '%s\n' "{\"id\":\"$$idk\",\"cwd\":\"$$ws_a\",\"lastActiveAt\":10000,\"title\":\"WORKERTITLE-工人会话\",\"model\":\"m\",\"delegationDepth\":1,\"turns\":0,\"events\":0,\"path\":\"/x\"}"; \
	} > $$home/index.jsonl; \
	ei() { env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME=$$root "$$@"; }; \
	run() { printf '%s\n' "$$1" '/exit' | ei $(OUT) --no-dsh-config \
			--no-tui --quiet --api-key dummy-key --agent-home $$home \
			--workspace "$$2" 2>&1; }; \
	out=$$(run /sessions "$$ws_a"); \
	echo "$$out" | grep -qF "NEWTITLE" \
		|| { echo "FAIL: 默认口径里没有当前工作区的会话"; echo "$$out"; exit 1; }; \
	[ "$$(echo "$$out" | grep -c 'session-')" -eq 1 ] \
		|| { echo "FAIL: 默认口径不是 1 行（别的工作区的会话混进来了？）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "CTITLE" \
		&& { echo "FAIL: 默认口径里混进了别的工作区的会话"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "OLDTITLE" \
		&& { echo "FAIL: 被取代的旧记录还在列表里（同 id 没取最后一条）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "$$idc" \
		&& { echo "FAIL: 空标题的会话还在列表里"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "(无标题)" \
		&& { echo "FAIL: 空标题的会话还在列表里（占位串又出现了）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "WORKERTITLE" \
		&& { echo "FAIL: 工人（子代理）会话进了默认列表"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "$$idk" \
		&& { echo "FAIL: 工人会话的 id 进了默认列表"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qE "ws-a +session-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$$" \
		|| { echo "FAIL: 工作区列与完整 session id 没有排成「工作区在前、id 在行尾」"; echo "$$out"; exit 1; }; \
	out=$$(run '/sessions all' "$$ws_a"); \
	echo "$$out" | grep -qF "CTITLE-中间会话" \
		|| { echo "FAIL: all 口径里没有别的工作区的会话"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "WORKERTITLE" \
		&& { echo "FAIL: all 口径里混进了工人（子代理）会话"; echo "$$out"; exit 1; }; \
	[ "$$(echo "$$out" | grep -c 'session-')" -eq 3 ] \
		|| { echo "FAIL: all 口径不是 3 行（一侧漏了？）"; echo "$$out"; exit 1; }; \
	[ "$$(echo "$$out" | grep -c "$$ida")" -eq 1 ] \
		|| { echo "FAIL: all 口径里同一个 id 出现次数 != 1（去重没生效）"; echo "$$out"; exit 1; }; \
	n_new=$$(echo "$$out" | grep -n "NEWTITLE" | head -1 | cut -d: -f1); \
	n_mid=$$(echo "$$out" | grep -n "CTITLE" | head -1 | cut -d: -f1); \
	[ -n "$$n_new" ] && [ -n "$$n_mid" ] && [ "$$n_new" -gt "$$n_mid" ] \
		|| { echo "FAIL: 最新的没有排在最后一行（P35 的展示序）"; echo "$$out"; exit 1; }; \
	last_id=$$(echo "$$out" | grep "session-" | tail -1 | sed 's/.*\(session-[0-9a-f-]*\).*/\1/'); \
	[ "$$last_id" = "$$ida" ] \
		|| { echo "FAIL: 最后一行不是 NEWTITLE 的 id（实际 $$last_id）"; echo "$$out"; exit 1; }; \
	first_id=$$(echo "$$out" | grep "session-" | head -1 | sed 's/.*\(session-[0-9a-f-]*\).*/\1/'); \
	[ "$$first_id" = "$$idb" ] \
		|| { echo "FAIL: 第一行不是最旧的 CTITLE（实际 $$first_id）"; echo "$$out"; exit 1; }; \
	out=$$(run /sessions "$$ws_b"); \
	echo "$$out" | grep -qF "CTITLE" \
		|| { echo "FAIL: 第二个工作区的默认口径里没有它自己的会话"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -q "$$ida" \
		&& { echo "FAIL: 搬走的会话还留在旧工作区的列表里（过滤在去重之前？）"; echo "$$out"; exit 1; }; \
	out=$$(run /sessions "$$ws_w"); \
	echo "$$out" | grep -qF "WTTITLE" \
		|| { echo "FAIL: 工作树里的会话没有折回当前项目（P144）"; echo "$$out"; exit 1; }; \
	[ "$$(echo "$$out" | grep -c 'session-')" -eq 1 ] \
		|| { echo "FAIL: 从工作树里看默认口径不是 1 行（折回把别的项目混进来了？）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qE "ws-wt +session-eeee5555" \
		|| { echo "FAIL: 工作树会话的工作区列没画成主仓名（P144 的归类没接到显示层）"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "NEWTITLE" \
		&& { echo "FAIL: 工作树折回时把别的项目的会话混进来了"; echo "$$out"; exit 1; }; \
	out=$$(ei $(OUT) --no-dsh-config --no-tui --quiet \
		--api-key dummy-key --agent-home $$home \
		--workspace "$$ws_w" --list-sessions 2>&1); \
	echo "$$out" | grep -qF "WTTITLE" \
		|| { echo "FAIL: --list-sessions 从工作树里没折回当前项目（P144）"; echo "$$out"; exit 1; }; \
	out=$$(ei $(OUT) --no-dsh-config --no-tui --quiet \
		--api-key dummy-key --agent-home $$home \
		--workspace "$$ws_a" --list-sessions 2>&1); \
	echo "$$out" | grep -qF "NEWTITLE" \
		|| { echo "FAIL: --list-sessions 没列出当前工作区的会话"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "CTITLE" \
		&& { echo "FAIL: --list-sessions 混进了别的工作区的会话"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "WORKERTITLE" \
		&& { echo "FAIL: --list-sessions 里混进了工人（子代理）会话"; echo "$$out"; exit 1; }; \
	out=$$(ei $(OUT) --no-dsh-config --no-tui --quiet \
		--api-key dummy-key --agent-home $$home \
		--workspace "$$ws_e" --list-sessions-all 2>&1); \
	echo "$$out" | grep -qF "NEWTITLE" \
		|| { echo "FAIL: --list-sessions-all 没列出全部工作区"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "CTITLE" \
		|| { echo "FAIL: --list-sessions-all 里没有别的工作区的会话"; echo "$$out"; exit 1; }; \
	echo "$$out" | grep -qF "WORKERTITLE" \
		&& { echo "FAIL: --list-sessions-all 里混进了工人（子代理）会话"; echo "$$out"; exit 1; }; \
	echo "e2e-sessions: 通过（默认只看当前项目 / 工作树里的会话折回主仓 / all 看全部 / 搬家会话只属于新目录 / 只列有标题的 / 工人（子代理）会话不进列表 / 三列 / 最新在最后一行 / 同 id 取最后一条 / id 完整）"

# P35：恢复会话段错误回归（离线，真二进制）：造一份 ~3 MiB 的会话日志，末尾再补一条
# **没有换行**的残行，然后 --resume --dry-run。未修版本在这里稳定 SIGSEGV（退出码 139），
# 修好后必须 0 且打得出 [dry-run]（语义侧那条断言在 selftest 的 sess-meta-big 轮里）。
# 3 MiB 是有意的：1 MiB 时越界窗口恰好还能落在同一个 mmap 里、侥幸不崩（实测），
# 而 3 MiB 稳定崩 —— 这样这条 e2e 才真的能抓到 139。
e2e-resume-big: build
	@set -e; \
	home=build/selftest_resume_big; rm -rf $$home; mkdir -p $$home; \
	sid=session-b19b19b1-2222-4333-8444-555566667777; \
	python3 testdata/make_big_session.py $$home; \
	set +e; \
	out=$$($(OUT) --no-dsh-config --no-tui --api-key dummy-key --agent-home $$home --resume $$sid --dry-run 2>&1); \
	rc=$$?; \
	set -e; \
	[ "$$rc" -eq 0 ] \
		|| { echo "FAIL: 大日志 --resume 退出码 = $$rc（139 = 段错误，见 §16 踩坑 54）"; echo "$$out" | tail -5; exit 1; }; \
	echo "$$out" | grep -q "\[dry-run\]" \
		|| { echo "FAIL: --dry-run 没打出请求摘要"; echo "$$out" | tail -5; exit 1; }; \
	echo "$$out" | grep -q "/selftest/meta-big/final" \
		|| { echo "FAIL: 恢复出来的工作区不是日志里最后一条 session/workspace"; echo "$$out" | tail -5; exit 1; }; \
	echo "e2e-resume-big: 通过（~3 MiB 日志不崩 / 最后一条 workspace 取到）"

# TUI：打印 home / chat 两屏纯文本快照（本文引用的就是它，改动排版时先看这个）
tui-demo: build
	$(OUT) --no-dsh-config --tui-demo

# TUI 相关自测轮（只跑 frame/keys/sink/turn/pty，改动 TUI 时比整轮 selftest 快得多）
tui-selftest: build
	UYA_SELFTEST_TUI_ONLY=1 $(OUT) --selftest

# P92：出站代理的两段自测（纯函数：形状/默认端口/凭据头字节/回环绕过/七类非法值各指原因；
# 现地假代理：CONNECT 原文与隧道透明 / 绝对形式请求行 / 407 与 502 各自归位 / 回环绕过）。
# 改 net/proxyx 或那条路由时比整轮 selftest 快得多 —— 判据全是线上字节与回环套接字，不联网。
proxy-selftest: build
	UYA_SELFTEST_PROXY_ONLY=1 $(OUT) --selftest

# P37：模型选择 / 推理强度 / worktree 的自测轮（改这条线时比整轮 selftest 快）
model-selftest: build
	UYA_SELFTEST_MODEL_ONLY=1 $(OUT) --selftest

# P60：web 界面（服务端终端解释器 + 页面）的自测轮，改 web 时比整轮快
web-selftest: build
	UYA_SELFTEST_WEB_ONLY=1 $(OUT) --selftest

# P33：/sessions 列表的自测轮（纯函数排版 + TUI 浮层 + 大索引排序/大列表取行 + 索引写入时机），
# 改会话列表 / 索引那条线时比整轮 selftest 快（踩坑 166 的 sess-touch 也挂在这里）
sess-selftest: build
	UYA_SELFTEST_SESS_ONLY=1 $(OUT) --selftest

# P22：/diff 的自测轮（纯解析 + 真 git 端到端），改 /diff 时比整轮 selftest 快
diff-selftest: build
	UYA_SELFTEST_DIFF_ONLY=1 $(OUT) --selftest

# P38：bash 工具的进程侧自测轮（终端收口 / 停住即收口 / 整组收子孙），改 shellx 时比整轮快
shell-selftest: build
	UYA_SELFTEST_SHELL_ONLY=1 $(OUT) --selftest

# P104：后台任务/子代理的**异步完成通知**（端到端投递 / 队列语义 / 让路判据），
# 改 agent/ag_bg_notes.uya 或 jobs/deleg 的结算时比整轮快
notify-selftest: build
	UYA_SELFTEST_NOTIFY_ONLY=1 $(OUT) --selftest

# P15/P40：子代理窗口面板的自测轮（几何 / 每行等宽 / 消息预览贴尾），改面板排版时比整轮快
panel-selftest: build
	UYA_SELFTEST_PANEL_ONLY=1 $(OUT) --selftest

# P66：项目记忆的自测轮（项目身份归一 / 只追加分片 / 并发归并不丢更新），改 pm/ 时比整轮快
pm-selftest: build
	UYA_SELFTEST_PM_ONLY=1 $(OUT) --selftest

# P70：MCP 插件的自测轮（公开名规则 / 真子进程握手与工具发现 / 派发与投影 / 降级不留孤儿）。
# 它现场写一个纯 sh 的 MCP server 到 build/selftest_mcp/，不联网、不需要 python/node。
mcp-selftest: build
	UYA_SELFTEST_MCP_ONLY=1 $(OUT) --selftest

# ---- 安装（`make install`）----
# 默认装到用户级 bin：~/.local/bin/uya-agent —— 与 install.sh 的目的地一致
# （不需要 sudo；这个目录不在 PATH 里时下面会点一句，不静默）。
# 换地方：`make install PREFIX=~/.local`（换前缀，装 $(PREFIX)/bin）或
#         `make install BINDIR=~/bin`（直接钉目录）。
# 打包 / 暂存：`make install DESTDIR=/tmp/pkg PREFIX=/usr` —— DESTDIR 只在
# 安装时拼在路径前面，不进二进制内容（GNU 惯例）。
# 与 install.sh 的分工：那条走**发布下载**，这条只装**本地构建产物**，
# `make build` 之后一行就到「能直接跑」。`make uninstall` 只删这一个文件。
PREFIX      ?= $(HOME)/.local
BINDIR      ?= $(PREFIX)/bin
DESTDIR     ?=
INSTALL_BIN := $(DESTDIR)$(BINDIR)/uya-agent

# 为什么要先写临时名再 mv（而不是直接 cp 覆盖）：Linux 上覆盖**正在运行**的
# 可执行文件会 ETXTBSY（Text file busy），而 uya-agent 恰恰可能正跑着
# （本机当 agent 用、或者 --web 起在后台）。同目录 rename 是原子的，在跑的
# 那个进程继续用旧 inode，下一次启动才是新版。
install: build
	@if [ -z "$$HOME" ] && [ "$(BINDIR)" = "/.local/bin" ]; then \
		echo "install: HOME 为空，默认会落进根目录"; \
		echo "         用 BINDIR=… 指定安装目录再装"; \
		exit 1; \
	fi
	@mkdir -p "$(DESTDIR)$(BINDIR)"
	@tmp="$(INSTALL_BIN).tmp.$$$$"; \
	cp $(OUT) "$$tmp" && chmod 755 "$$tmp" \
		&& mv "$$tmp" "$(INSTALL_BIN)" \
		|| { rm -f "$$tmp"; echo "install: 写 $(INSTALL_BIN) 失败"; exit 1; }
	@v=$$("$(INSTALL_BIN)" --version 2>/dev/null || true); \
	if [ -z "$$v" ]; then \
		echo "install: 装好的二进制跑不起来"; \
		echo "         试 $(INSTALL_BIN) --version 看报错"; \
		exit 1; \
	fi; \
	echo "install: 装好了 → $(INSTALL_BIN)（自检 $${v}）"
	@if [ -z "$(DESTDIR)" ]; then \
		case ":$$PATH:" in \
		*":$(BINDIR):"*) ;; \
		*) echo "install: 注意 $(BINDIR) 不在 PATH 里";; \
		esac; \
	fi

# 只删 install 放下的那一个文件。配置 / 会话在 $DSH_HOME 与 ~/.dsh，**不碰**。
uninstall:
	@if [ -e "$(INSTALL_BIN)" ]; then \
		rm -f "$(INSTALL_BIN)"; \
		echo "uninstall: 已删除 $(INSTALL_BIN)"; \
	else \
		echo "uninstall: $(INSTALL_BIN) 不存在，什么都没删"; \
	fi

clean:
	rm -rf build
