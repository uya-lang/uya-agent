# uya-agent 1.0.0：进入内置 tmux 与真 tty 时代

uya-agent 是一个单文件的编程 Agent：一个静态 ELF，不要 node、python、
glibc 和容器。1.0.0 里塞进了一件和「单文件」不太搭的事——一套 tmux
式的窗口管理，和一个真 tty。

以前用 Agent 改代码，想顺手敲条命令，得切到另一个终端。现在按
`ctrl+b`，再按 `c`，当前界面里就开出一个终端。它不是日志回放，
也不是把命令交给 Agent 执行；它有自己的 PTY、控制终端和你的 `$SHELL`。

## 按 ctrl+b，开一个真终端

`ctrl+b` 是 tmux 前缀：

- `c`：新建 USER 终端
- `n` / `p`：下一个 / 上一个窗口
- `g` / `w`：窗口列表（`main`、`tty-N`、`sub-N`、`＋ 新建终端`）
- `x`：关掉当前窗口
- `Esc`：取消

`/tty` 和 `ctrl+b c` 都能开 USER 终端。在里面 `cd`、`vim`、`top`、
`ssh` 都行，因为那就是一个真 shell。敲 `exit`，或者按 `x` 关标签，
整个进程组会被杀掉，标签自动收起。

注意：USER 终端不套 Agent 的沙箱，它就是你的 shell。

## 子代理的 TUI，也是真 TUI

AGENT 标签（`sub-N`）里跑的是子代理自己的全屏 TUI，不是把日志塞进
一个滚动框。父层用 E1/E2 的 VT 仿真把子进程的屏幕整块画出来；子代理
跑完，标签自动关闭。

键盘字节原样进 PTY：方向键、Alt、粘贴、UTF-8 半包都不过父层的键解码器。
窗口大小变化会同步到每条 PTY，并给前台进程发 `SIGWINCH`。

唯一例外是**工人 pane 的裸 `Esc`**：它是「离开工人视图」的视图键（回 `main`
并留一句提示），不转发 —— 工人的 TUI 会把 `Esc` 当「中断本回合」，转发一次
就会停掉正在干活的工人。要叫停工人用 `/stop sub-N`；`ESC [` / `ESC O` /
Alt+键这类序列，以及 USER 终端里的裸 `Esc`，都照旧原样进 PTY。

标签标题按这个顺序取：`/tab rename` 的自定义名 > pane 写的 OSC 0/2
标题 > 派发描述 > 规范名。标题会压成单行、最多 32 列，中文按 2 列算。

## 几个不显眼、但决定手感的细节

- 零个窗口时，窗口栏一行都不占。`--tui-demo` 的输出仍是 65021 字节，
  和加这个功能之前逐字节一样（这条在测试里卡着）。
- 鼠标坐标每个事件只消费一次，不会出现「点一下动两下」。
- pane 激活时，`shift+拖选` 走宿主终端自己的选择逻辑，不会和 Agent
  的鼠标处理打架。
- 前缀没有「按了没反应」的尴尬：按下 `ctrl+b` 后，footer 和标签栏会
  给出可见的提示。

![在 /tty 里真敲命令的截图][tty-shot]

[tty-shot]: https://raw.githubusercontent.com/uya-lang/uya-agent/main/docs/tmux-tty.png

## 还没做的

先说清楚，免得踩坑：

- 没有滚动回看 / 复制模式（`ctrl+b [`）。
- 不转发鼠标上报，不处理括号粘贴。
- 不支持 OSC 52 / OSC 8，不能从 pane 里写系统剪贴板或开超链接。
- 不能把外部终端接进来，没有 `/tty <cmd>`，没有分屏，没有多客户端。

这些是 E3 的范围，不是「已经支持但没写文档」。

## 怎么试

```bash
curl -fsSL \
  https://raw.githubusercontent.com/uya-lang/uya-agent/main/install.sh | sh
uya-agent --tui-demo     # 不联网、不要 key，先看界面
uya-agent                # 真跑
```

进去之后按 `ctrl+b`，再按 `c`。配图是在 `/tty` 里真敲了几条命令截的，
不是画的。

回归测试：`make tui-selftest`（`tui-pane` / `tui-user` / `tui-panein` /
`tui-ptytab` / `emu-vt` 等），`make panel-selftest`、`make web-selftest`
也覆盖了同一套终端仿真。

官网：https://uya-lang.github.io/uya-agent/
GitHub：https://github.com/uya-lang/uya-agent

MIT。star 不 star 随缘，issue 和拍砖都看。
