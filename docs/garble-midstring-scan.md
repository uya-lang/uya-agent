# 字符串中间乱码（U+FFFD）扫描与新裁定

> 快照：2026-12-16 22:55 CST（活动会话仍在写，重跑会有个位数漂移）。
> 窗口：近14天 = 2026-12-02 22:55 CST 起；近7天 = 2026-12-09 22:55 CST 起；按
> session.jsonl mtime 过滤。只用读命令；方法沿用
> `docs/print-slice-garble-audit.md` §6 与 `docs/tui-notice-clip-utf8.md`，
> 不复述方法，只交本轮新数据 + 新裁定。
> 路径记号：$S := /home/winger/.uya-agent/sessions。
> 全部命中行均为合法 UTF-8：invalid_utf8_hitlines=0
>（真实命中行 865 + 审计命中行 188）；命中是字面
> `EF BF BD`（U+FFFD），不是 session.jsonl 里的裸坏字节。
> 审计扣除：排除 4 个 session 前缀 f8d9bac4/08ba01fb/13db8050/7a6a127f
> （含本轮自身与 7a6a127f 的 10 个子 worker，f53434e8 也在该路径下），
> 共 13 文件 / 188 命中行 / 7610 字节，不进入下表。
> 现场补核：`/tmp/*uya*/*.log` 当前 0 个文件（旧临时件已清）；
> index.jsonl 扫描 267720 行，raw 非法 UTF-8=12 行（lastActiveAt 全为
> 2026-10-02,2026-10-03 旧记录），字面 EF BF BD=0 行。

## 0. 裁定
**字符串中间的乱码主体不是“本仓 UTF-8 编码器把合法中文编坏”，
而是“字节被切 / 非 UTF-8 字节被当文本读”：上游产生了非法字节，
本仓写侧见非法字节才折成 U+FFFD。全量 MID 游程中 B（二进制/裸字节
当文本）占 34014/34572 = 98.4%；扣 B 后 MID=558，
其中真文本被切（C）只 20 游程/8 记录；近7天 C 的 MID
16/20 游程（7/8 记录）。A 是模型侧
偶发整字丢失（近7天 3 事件/6 记录），D 是旧 index 40B 截断（仅 12-07
回读，近7天 0），E 是文档/自测字面、错解码、探针分块解码、旧截断（已修）。
**二分裁定：判“有人在字节中间切了一刀 / 把二进制当文本读”——
更准确说：98.5%
的中间游程是这两件事的产物；只有 A（16 记录）和少量错 charset/分块
decode（E）才是字面意义的解码/编码错误，不是主体。**

## 1. 位置分布与“中间”口径
按同一字段的同一行判定：游程前后同一行都有 Unicode 字母/数字 (LN) =
MID；前有后无 = TAIL；前无后有 = HEAD；连续 U+FFFD ≥8 优先记 RUN8；
其余 = OTHER。E:doc 的计数/自测文案另列，不当作损坏证据。

| 位置 | 全量游程 | 占比 | 其中 B | 扣 B 后 |
| 中间 MID | 34572 | 87.4% | 34014 | 558 |
| 尾部 TAIL | 4185 | 10.6% | 2606 | 1579 |
| 游程≥8 | 265 | 0.7% | 262 | 3 |
| 头部 HEAD | 388 | 1.0% | 347 | 41 |
| 其它 OTHER | 147 | 0.4% | 143 | 4 |

真实14天：240 文件 / 865 命中记录 /
39557 游程 / 75470 个 U+FFFD。非二进制 MID 细分（扣 B 后）：

| 来源 | MID游程 | 说明 |
| A 模型丢字 | 15 | 见§4 |
| C 字节切接缝 | 20 | 见§6 |
| D 旧 index | 7 | 见§7 |
| E:doc 文档/自测字面 | 302 | 见§8 |
| E:screen 探针屏 | 128 | 见§8 |
| E:decode 错解码 | 84 | 见§8 |
| E:fixture 夹具 | 2 | 见§8 |
| 扣B后合计 | 558 | 其中 C 是真文本按字节切 |

## 2. 结论表（每桶占比 / 活跃度 / 是否 UTF-8 问题）

| 桶 | 记录(占比) | 7d/8-14d记录(活跃?) | MID游程 | 是UTF-8问题吗（一句话裁定） |
| A | 16 (1.8%) | 6/10 | 15 | 是·模型侧丢字，无字节切 |
| B | 60 (6.9%) | 15/45 | 34014 | 是·二进制当文本读(MID 主体) |
| C | 595 (68.8%) | 287/308 | 20 | 是·按字节切文本再接缝(C) |
| D | 3 (0.3%) | 0/3 | 7 | 是·旧index 40B截断(不活跃) |
| E | 191 (22.1%) | 49/142 | 516 | 混合·文档/错解码/探针/旧截断 |

逐桶一句话依据：
- A：是（模型侧丢字）——无控制字节、无 cut/head 命令，同消息正常中文；16 记录=7 事件+2 回显+7 拷贝。
- B：是（二进制当文本）——NUL/控制字节/ELF/wasm/LLVM/机器码；MID 34014/34572。
- C：是（字节切）——命令含 cut -c/head -c/tail -c/awk substr；本机实测均按字节；MID 只在接缝。
- D：是（旧 index 40B 截断）——raw 非法 12 行均在 2026-10-02,2026-10-03；近7天 0。
- E：混合（文档字面/错解码/探针分块/旧截断）——非当前写侧；详见 §8。

活跃度判读（近7天 vs 8-14天记录数）：
- A 6/10：仍活跃但量小，近7天 3 个模型事件。
- B 15/45：仍活跃；本轮形态是 ELF/wasm/LLVM BC/
  x64lang 裸字节/探针内存，JPEG/PNG/tools/fsx read 本轮14天 0 命中。
- C 287/308：仍活跃且记录数最多；MID 从 8-14天
  4 升到近7天 16 游程。
- D 0/3：不活跃；只在 12-07 回读旧 index。
- E 合计 49/142：doc/screen 仍活跃；decode 近7天
  2 条，trunc 近7天 1 条（上游日志），fixture 0。
处置建议一句话：A 观察模型；B 工具侧 sniff/转义二进制；C 禁对中文
用 cut -c/head -c/tail -c/awk substr（实测均按字节）；D 清/规范旧 index；
E 分项：doc/fixture 保留，错解码改 charset/分块 decode，旧 trunc 已修，
清掉 src/tools.uya 里无派发的 tool_run_shell 硬切循环。

## 3. 裁定表（桶 / 判据 / 例子(路径:行) / 处置建议）

| 桶 | 判据 | 例子（路径:行） | 处置建议 |
| A | 模型输出丢整字 | $S/…65afbe8a…:409 | 模型侧观察 |
| B | 二进制/裸字节当文本 | $S/…9e7b82dd…:1062 | 工具侧sniff/转义 |
| C | 命令按字节切文本 | $S/…b5cb54f5…:6574 | 禁对中文cut-c |
| D | 旧index 40B截断 | $S/…b0393dfb…:36 | 清旧行/读时规范 |
| E | 文档/解码/探针/旧截断 | $S/…34feab7f…:53 | 分项处置见§8/§9 |

表例的完整路径与 hex 见 §4–§8；$S 展开见文首。

## 4. A 类：模型输出偶发整字丢失（16 记录 / 16 游程 / 38 字符）
A = 7 个模型事件（6 条 assistant/message + 1 条 reasoning）+ 2 条
tool/result 回显（37300339:48935 是同一 printf 字符串的命令输出回显；
b232d6f7:17009 是 cfea2ffa 的 subagent_output 回显），其余 7 条是
tool/call/todo/write 同内容拷贝。全为 2–3 个 U+FFFD 的整字丢失，
同消息其他中文正常，无控制字节、无 cut/head 命令；判为模型生成侧/
上游解码残字，不是本仓写侧，也无字节切证据。近7天：3 事件/6 记录，
全 MID；8-14天 10 记录。A 的“是 UTF-8 问题吗”：是（模型侧/上游直接
产出 U+FFFD），但只占 1.8%。

### A-1  session-65afbe8a-c386-4831-9a09-a3e29f705c01  [12-11]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-65afbe8a-c386-4831-9a09-a3e29f70--/
    session-65afbe8a-c386-4831-9a09-a3e29f705c01/session.jsonl:409

角色/事件: assistant / reasoning
字段: data.message.reasoning_content
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
文本: …);\n\t\tlet accepted = null;\n\t\tconst acceptedRe = /\[tty-|��开 tty-|f
    ork 失败|打不开 \/dev\/ptmx|取不到 PTY|\/tty 打不开终端|找不到可…
前40B hex: 6564203d206e756c6c3b0a0909636f6e73742061
          636365707465645265203d202f5c5b7474792d7c
坏串 hex: efbfbdefbfbd
后40B hex: e5bc80207474792d7c666f726b20e5a4b1e8b4a5
          7ce68993e4b88de5bc80205c2f6465765c2f7074

### A-2  session-a7524ab7-65ea-4752-bbe1-bd9cfd9c8224  [12-15]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter-
    .git-dsh-worktrees-session-a7524ab7-65ea-4752-bbe1-bd9cfd9c--/
    session-a7524ab7-65ea-4752-bbe1-bd9cfd9c8224/session.jsonl:1132

角色/事件: assistant / assistant/message
字段: data.message.tool_calls[].function.arguments
位置: MID | 当前游程=3 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
文本: …tatus": "in_progress"}, {"content": "docs/HANGREPRO.md ���步 case5 章节 + 
    两态/基线数据", "status": "pending"}, {"content"…
前40B hex: 6772657373227d2c207b22636f6e74656e74223a
          2022646f63732f48414e47524550524f2e6d6420
坏串 hex: efbfbdefbfbdefbfbd
后40B hex: e6ada520636173653520e7aba0e88a82202b20e4
          b8a4e680812fe59fbae7babfe695b0e68dae222c

### A-3  session-cfea2ffa-645d-4b8d-b8da-1c266de5fdfc  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-a387defd-2ad1-4a84-9af6-9bd1fff1--/
    session-cfea2ffa-645d-4b8d-b8da-1c266de5fdfc/session.jsonl:631

角色/事件: assistant / assistant/message
字段: data.message.content
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
文本: …2f\n    36c6: call   *0x2f395(%rip)             # 32a60 �� __rtld_mallo
    c.malloc\n    36cc: mov    %rax,%rbx       …
前40B hex: 6c6c2020202a3078326633393528257269702920
          2020202020202020202020202320333261363020
坏串 hex: efbfbdefbfbd
后40B hex: 205f5f72746c645f6d616c6c6f632e6d616c6c6f
          630a20202020333663633a206d6f762020202025

### A-4  session-a2bab780-8245-4312-aa55-f9535fa338b8  [12-07]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-b04bdadc-3e16-44e4-8c28-cb703445--/
    session-a2bab780-8245-4312-aa55-f9535fa338b8/session.jsonl:610

角色/事件: assistant / assistant/message
字段: data.message.tool_calls[].function.arguments
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
文本: …s(nm)) nrByName.set(nm, nr);\n\t/* adapter 的 normName 用��几个不在 x86-64 表里
    的名字（软 MMU 层\n\t * 自己接的号），补上，避免把它们当成\"未知号\…
前40B hex: 286e6d2c206e72293b5c6e5c742f2a2061646170
          74657220e79a84206e6f726d4e616d6520e794a8
坏串 hex: efbfbdefbfbd
后40B hex: e587a0e4b8aae4b88de59ca8207838362d363420
          e8a1a8e9878ce79a84e5908de5ad97efbc88e8bd

### A-5  session-37300339-1d56-4345-a175-87bde276cf41  [12-04]

路径: /home/winger/.uya-agent/sessions/---home-winger-rtos-c6--/
    session-37300339-1d56-4345-a175-87bde276cf41/session.jsonl:48933

角色/事件: assistant / assistant/message
字段: data.message.tool_calls[].function.arguments
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
文本: … int*)(0x$A+20)\nprintf \"GDB 实时(26014) = %08x   ← 现在读到��\\n\", *(unsig
    ned int*)0x60026014\nprintf \"固件快照(2600C)…
前40B hex: 20e5ae9ee697b628323630313429203d20253038
          78202020e2869020e78eb0e59ca8e8afbbe588b0
坏串 hex: efbfbdefbfbd
后40B hex: 5c5c6e5c222c202a28756e7369676e656420696e
          742a29307836303032363031345c6e7072696e74

### A-6  session-37300339-1d56-4345-a175-87bde276cf41  [12-04]

路径: /home/winger/.uya-agent/sessions/---home-winger-rtos-c6--/
    session-37300339-1d56-4345-a175-87bde276cf41/session.jsonl:72274

角色/事件: assistant / assistant/message
字段: data.message.tool_calls[].function.arguments
位置: MID | 当前游程=3 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
文本: …146（关键）：扫描驱动循环连接守候间歇 AP —— sweep 命中即钉信道 AUTH，9 分钟窗口守到对话���目标 [w2]m1→m2→
    m3→Msg4→connect status 1","status":"in_pro…
前40B hex: e4bfa1e981932041555448efbc8c3920e58886e9
          929fe7aa97e58fa3e5ae88e588b0e5afb9e8af9d
坏串 hex: efbfbdefbfbdefbfbd
后40B hex: e79baee6a087205b77325d6d31e286926d32e286
          926d33e286924d736734e28692636f6e6e656374

## 5. B 类：二进制/裸字节按文本进历史（60 记录 / 37372 游程 / 72125 字符）
判据（优先于 C）：内容含 NUL/DEL 或 C0 控制字节，或连续 U+FFFD≥8，
或 ELF/LLVM BC/wasm/机器码/探针内存特征；即使命令是 head -c/tail -c，
只要读的是二进制也归 B。B 是 MID 主体：
MID 34014 / 全量 MID 34572 = 98.4%。
细分（按内容特征近似）：

| B 子类 | 记录 | 近7天 | 说明 |
| B1 ELF | 12 | 3 | 见例 |
| B2 LLVM BC | 2 | 1 | 见例 |
| B3 wasm/伪装JSON二进制 | 2 | 2 | 见例 |
| B3 wasm/模块二进制 | 10 | 5 | 见例 |
| B4 x64lang/编译器裸字节 | 12 | 1 | 见例 |
| B5 内存/探针/其它裸字节 | 22 | 3 | 见例 |

上轮单会话 124–327 KB JPEG 本轮14天 0 命中；`tools/fsx` read 输出 0
命中（只见命令/文档文字）；本轮 B 是 ELF/wasm/LLVM BC/裸机器码/
探针内存。近7天 15 记录仍活跃，含 head -5 $(which uya-agent) 产 ELF、
wasm 模块 dump、head/cat 读构建产物、C6XIMG/JSON.parse 二进制伪装。

### B-1  session-e56fd30d-7ca1-40d3-9c5b-429e64ff0b1f  [12-07]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-b04bdadc-3e16-44e4-8c28-cb703445--/
    session-e56fd30d-7ca1-40d3-9c5b-429e64ff0b1f/session.jsonl:1291

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
命令节选: …ion-b04bdadc-3e16-44e4-8c28-cb703445 && python3 tools/x64lang/fix-sta
      rt-sym.py /tmp/bbfix/busybox-1.38.0/busybox_unst…
文本: …5\nx64lang: /tmp/fold/busybox-lift.elf: x87 fld/fst/fstp�(H\n总计 456\n-r
    w-rw-r-- 1 winger winger 465896 12月 7日 12:4…
前40B hex: 2f666f6c642f62757379626f782d6c6966742e65
          6c663a2078383720666c642f6673742f66737470
坏串 hex: efbfbd
后40B hex: 28480ae680bbe8aea1203435360a2d72772d7277
          2d722d2d20312077696e6765722077696e676572

### B-2  session-c98ae152-1c5b-42b4-a053-db0227a2d647  [12-09]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-x64lang--/
    session-c98ae152-1c5b-42b4-a053-db0227a2d647/session.jsonl:7695

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 5 游程 {'MID': 3, 'TAIL': 2}
命令节选: … -c build/m2/lift-c6os.log 2>/dev/null; tail -20 build/m2/lift-c6os.l
      og 2>/dev/null; echo '=== tree:'; du -sh buil…
文本: …-agent/build/uya-agent:10073380: unexpected character '�' [%t204 = xor 
    i1 %t202,H�� ���H��\x10�����}]\n=== tree:\n30…
前40B hex: 612d6167656e743a31303037333338303a20756e
          6578706563746564206368617261637465722027
坏串 hex: efbfbd
后40B hex: 27205b2574323034203d20786f72206931202574
          3230322c48efbfbdefbfbd20efbfbdefbfbdefbf

### B-3  session-396575c8-42f7-4208-80a1-6fefc5fa4bd3  [12-05]

路径: /home/winger/.uya-agent/sessions/---home-winger-rtos-c6-.git-dsh-
    worktrees-session-b04bdadc-3e16-44e4-8c28-cb703445--/
    session-396575c8-42f7-4208-80a1-6fefc5fa4bd3/session.jsonl:1132

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
命令节选: …k-base.wasm --lift-all --linux-abi 2>&1|tail -5
文本: x64lang: blk.elf: �\x17H\n[exit code: 0]
前40B hex: 7836346c616e673a20626c6b2e656c663a20
坏串 hex: efbfbd
后40B hex: 17480a5b6578697420636f64653a20305d

### B-4  session-cd6f2be3-5a74-4f05-a585-897a36faed83  [12-15]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-cd6f2be3-5a74-4f05-a585-897a36fa--/
    session-cd6f2be3-5a74-4f05-a585-897a36faed83/session.jsonl:2392

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 99 游程 {'MID': 94, 'TAIL': 4, 'RUN8': 1}
命令节选: … '^ok' build/tmp/final-gates/insns.log; tail -1 build/tmp/final-gates
      /insns.log; diff -u /media/winger/_dde_data/x…
文本: …sh: 行 254: 警告：命令替换：忽略输入中的 null 字节\n      first record: \x08�\x01\x08\x0
    1D\x02\x08\x07D\x03\x08�\x04\x10�\x05\x10\x01D\x06\x10\x0fD\x07\x10\x10D
    \x08\x10�\t �\n-tests/insns.sh: 行 255…
前40B hex: e4b8ade79a84206e756c6c20e5ad97e88a820a20
          20202020206669727374207265636f72643a2008
坏串 hex: efbfbd
后40B hex: 01080144020807440308efbfbd0410efbfbd0510
          014406100f44071010440810efbfbd0920efbfbd

### B-5  session-9e7b82dd-b6f6-41c9-a8d7-0438af08e461  [12-15]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter-
    -/session-9e7b82dd-b6f6-41c9-a8d7-0438af08e461/session.jsonl:1062

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 443 游程 {'MID': 427, 'RUN8': 4, 'HEAD': 4, '
    TAIL': 4, 'OTHER': 4}
命令节选: …a-agent 2>/dev/null); do echo "--- $p"; head -5 "$p"; done; echo "===
       grep in node_modules ==="; ls ~/.dsh/llm-dee…
文本: …/.local/share/../bin/uya-agent\n\x7fELF\x02\x01\x01\x03\x00\x00\x00\x00
    \x00\x00\x00\x00\x02\x00>\x00\x01\x00\x00\x00�\x14@\x00\x00\x00\x00\x00@
    \x00\x00\x00\x00\x00\x00\x00���\x00\x00\x00\x00\x00\x00\x00\x00\x00@\x00
    8\x00\n\x00@\x00\x1a\x00\x19\x00\x01\x00\x00\x00\x04\x00\x00\x00\x00\x00
    \x00\x00\x00\x00\x00\x00…
前40B hex: 2e2f62696e2f7579612d6167656e740a7f454c46
          02010103000000000000000002003e0001000000
坏串 hex: efbfbd
后40B hex: 144000000000004000000000000000efbfbdefbf
          bdefbfbd000000000000000000400038000a0040

### B-6  session-532461ad-7c13-4efa-87e5-b5e2d125fec2  [12-15]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-a387defd-2ad1-4a84-9af6-9bd1fff1--/
    session-532461ad-7c13-4efa-87e5-b5e2d125fec2/session.jsonl:416

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 1195 游程 {'MID': 8, 'TAIL': 1154, 'OTHER': 3
    3}
命令节选: …tmp/xl-final-gates /tmp/xl-final-tools; cat /tmp/xl-final-neg/* 2>/de
      v/null | head -50; ls -la /tmp/xl-c3a-base |…
文本: …\x05linux\x07syscall\x00\x00\x03env\x0e__x64_bad_addr\x00\x02\x03env\n_
    _x64_trap\x00\x02\x03�\x0c�\x0b\x00\x01\x04\x03\x03\x03\x03\x03\x03\x03\
    x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\
    x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\x03\
    x03\x03\x03\x03\x03\x03…
前40B hex: 0003656e760e5f5f7836345f6261645f61646472
          000203656e760a5f5f7836345f74726170000203
坏串 hex: efbfbd
后40B hex: 0cefbfbd0b000104030303030303030303030303
          0303030303030303030303030303030303030303

### B-7  session-05de349e-5572-4574-bcfa-07202807159f  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-1c6e4977-6ef6-48dc-bb9f-dc40cad0--/
    session-05de349e-5572-4574-bcfa-07202807159f/session.jsonl:777

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 140 游程 {'HEAD': 3, 'MID': 132, 'TAIL': 1, '
    RUN8': 4}
命令节选: …mp/gsig /tmp/*busy* /tmp/*guest* 2>&1 | head -40; find /tmp -maxdepth
       3 -type f \( -iname '*busybox*' -o -iname '*…
文本: … \x00\x00\x00\x00\x00\x00\x00 @\x00\x00\x00\x00\x00\x00 @\x00\x00\x00\x
    00\x00q\x00\x00\x00\x00\x00\x00\x00q\x00\x00\x00\x00\x00\x00\x00\x00\x10
    \x00\x00\x00\x00\x00\x00\x01\x00\x00\x00\x06\x00\x00\x00�/\x00\x00\x00\x
    00\x00\x00�?@\x00\x00\x00\x00\x00�?@\x00\x00\x00\x00\x00\x08\x00\x00\x00
    \x00\x00\x00\x00\x08\x00\x00\x00\x00\x00\x00\x00\x00\x10\x00\x00\x00\x00
    \x00\x00\x04\x00\x00\x00\x04\x00\x00\x00…
前40B hex: 0020400000000000710000000000000071000000
          0000000000100000000000000100000006000000
坏串 hex: efbfbd
后40B hex: 2f000000000000efbfbd3f400000000000efbfbd
          3f40000000000008000000000000000800000000

### B-8  session-bdff2db0-acea-4b50-893c-de9f869aa14d  [12-10]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-x64lang--/
    session-bdff2db0-acea-4b50-893c-de9f869aa14d/session.jsonl:6723

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 1885 游程 {'MID': 1728, 'RUN8': 4, 'HEAD': 71
    , 'TAIL': 56, 'OTHER': 26}
命令节选: …== ~/.local/bin/uya-agent wrapper ==="; head -40 ~/.local/bin/uya-age
      nt 2>/dev/null; echo "=== does it export rout…
文本: …ocal/bin/uya-agent wrapper ===\n\x7fELF\x02\x01\x01\x03\x00\x00\x00\x00
    \x00\x00\x00\x00\x02\x00>\x00\x01\x00\x00\x00�\x14@\x00\x00\x00\x00\x00@
    \x00\x00\x00\x00\x00\x00\x00���\x00\x00\x00\x00\x00\x00\x00\x00\x00@\x00
    8\x00\n\x00@\x00\x1a\x00\x19\x00\x01\x00\x00\x00\x04\x00\x00\x00\x00\x00
    \x00\x00\x00\x00\x00\x00…
前40B hex: 656e742077726170706572203d3d3d0a7f454c46
          02010103000000000000000002003e0001000000
坏串 hex: efbfbd
后40B hex: 144000000000004000000000000000efbfbdefbf
          bdefbfbd000000000000000000400038000a0040

### B-9  session-b74e4e8b-b41c-41b5-bc74-dbe35bfec116  [12-04]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-superc-.git-
    dsh-worktrees-session-18c1085c-c9b8-42f0-8e99-5eb03afe--/
    session-b74e4e8b-b41c-41b5-bc74-dbe35bfec116/session.jsonl:146

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 6194 游程 {'MID': 6027, 'RUN8': 51, 'TAIL': 7
    1, 'HEAD': 44, 'OTHER': 1}
命令节选: file tcc/c6; head -50 tcc/c6 2>/dev/null; ls -la tcc/
文本: …with debug_info, not stripped\n\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\
    x00\x00\x00\x00\x03\x00>\x00\x01\x00\x00\x00P�\x00\x00\x00\x00\x00\x00@\
    x00\x00\x00\x00\x00\x00\x000j2\x00\x00\x00\x00\x00\x00\x00\x00\x00@\x008
    \x00\r\x00@\x00'\x00&\x00\x06\x00\x00\x00\x04\x00\x00\x00@\x00\x00\x00\x
    00\x00\x00\x00@…
前40B hex: 2c206e6f742073747269707065640a7f454c4602
          010100000000000000000003003e000100000050
坏串 hex: efbfbd
后40B hex: 0000000000004000000000000000306a32000000
          000000000000400038000d004000270026000600

### B-10  session-24af47fd-39bc-4c5e-9cd0-5fae0e01d0b5  [12-04]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-superc--/
    session-24af47fd-39bc-4c5e-9cd0-5fae0e01d0b5/session.jsonl:381

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 32 游程 {'MID': 32}
命令节选: …18c1085c-c9b8-42f0-8e99-5eb03afe43c3 && python3 - <<'EOF' \n import j
      son \n evs=[json.loads(l) for l in open('session.jsonl…
文本: … 1 winger        winger         '\ntail repr: '\x00\x00H��0���Hǅ@���\x0
    0\x00\x00\x00H��P���H��@���H+�P���H��0���H…
前40B hex: 202077696e676572202020202020202020270a74
          61696c20726570723a20275c7830305c78303048
坏串 hex: efbfbdefbfbd
后40B hex: 30efbfbdefbfbdefbfbd48c78540efbfbdefbfbd
          efbfbd5c7830305c7830305c7830305c78303048

## 6. C 类：命令按字节切 UTF-8 文本（595 记录 / 1457 游程 / 2221 字符）
判据：工具结果是文本（无 NUL/控制字节/二进制 magic），且同一条
tool/call 命令含 cut -c/head -c/tail -c/awk substr/printf %.*s/python 切片。
本机只读实测：printf '中文' | cut -c1-2 → e4b8（半个“中”）；
awk substr(...,1,2) 同为 e4b8；head -c 2 同为 e4b8；即这些命令
在本环境按字节切，不是按字符。命令词分布：

| 命令词 | 记录 | 近7天 | 说明 |
| cut -c | 538 | 248 | 强证据 |
| head -c | 18 | 7 | 强证据 |
| tail -c | 10 | 4 | 强证据 |
| awk %.Ns | 11 | 10 | 强证据 |
| substr | 5 | 5 | 强证据 |
| python/printf | 2 | 2 | 强证据 |
| bg/job_output(上游cut-c) | 10 | 10 | 上游同因 |
| 自写c6探针分块 | 1 | 1 | 上游同因 |
| dd bs=1 | 0 | 0 | 本轮0命中 |

注意：C 绝大多数是 TAIL（1425/1457 游程）——cut 输出
常在行尾截断；用户看到的“字符串中间”只出在 **接缝拼接**：
MID 仅 20 游程/8 记录（近7天 16 游程/7 记录；
8-14天 4 游程/1 记录），全部是以下接缝：
cut -c 输出被 tr 换行成空格、echo "$(cut ...) 后缀"、awk printf
循环拼多行、tail -c 切片前加 printf 前缀。
单会话 b5cb54f5 占 C 184/595 记录，
根因同为 cut -c（含 7 条 bg/notify 回显；bgn_tail_into 已回退续字节，
非写侧造乱码）。afa40539:1854 是模型自写 c6 探针按 200B 分块
printf("%.*s") 打印，归 C 边界但注明不是 shell cut -c。

C 的 MID 全部记录（共 8 条）逐条如下：

### C-1  session-d42c4cce-bdda-49af-864b-ed22b80ec3cc  [12-07]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-b04bdadc-3e16-44e4-8c28-cb703445--/
    session-d42c4cce-bdda-49af-864b-ed22b80ec3cc/session.jsonl:895

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 4 游程 {'MID': 4}
命令线索: …rintf '%s: %s\n' "$n" "$(echo "$rest" | tail -c 90)"; done; echo "===
       grep 7a6530ed count:"; grep -c "7a6530ed" docs/…
文本: 195: ��，见 `docs/x64lang-s5-tcb-argv-plan.md` §6.1.9；本行保留该切片当时的…
前40B hex: 3139353a20
坏串 hex: efbfbdefbfbd
后40B hex: efbc8ce8a7812060646f63732f7836346c616e67
          2d73352d7463622d617267762d706c616e2e6d64

### C-2  session-18a53424-15c1-40f3-9317-40c0c2a57144  [12-14]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter-
    .git-dsh-worktrees-session-18a53424-15c1-40f3-9317-40c0c2a5--/
    session-18a53424-15c1-40f3-9317-40c0c2a57144/session.jsonl:1363

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 7 游程 {'MID': 7}
命令线索: …t "\|^static Str MCP_' src/air/mcp.c6 | awk -F: '{printf "%s:%s ", $1
      , substr($2,1,12)}'; echo
文本: 67:static Str M 110:/* ---- 输� 288:/* ---- 操� 510:/* ---- 操� 573:/* ----
     操� 613:/* --…
前40B hex: 36373a73746174696320537472204d203131303a
          2f2a202d2d2d2d20e8be93
坏串 hex: efbfbd
后40B hex: 203238383a2f2a202d2d2d2d20e6938defbfbd20
          3531303a2f2a202d2d2d2d20e6938defbfbd2035

### C-3  session-b5cb54f5-f1b0-42df-a505-51d2b80f0f0e  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter-
    -/session-b5cb54f5-f1b0-42df-a505-51d2b80f0f0e/session.jsonl:6574

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 4 游程 {'MID': 4}
命令线索: …grep -n "bg_ver" src/air/bill_gate.c6 | cut -c1-60 | tr '\n' ' '; ech
      o; echo "=== 请求热路径里有没有读它 ==="; awk '/^int bg_re…
文本: … int bg 264:    bg_bound_ver = st->version;   /* 真绑过的那一� 272:/* 换代 + 重绑
     = 同一个临界区。bg_ver 是「� 281:    if (v == bg…
前40B hex: 72203d2073742d3e76657273696f6e3b2020202f
          2a20e79c9fe7bb91e8bf87e79a84e982a3e4b880
坏串 hex: efbfbd
后40B hex: 203237323a2f2a20e68da2e4bba3202b20e9878d
          e7bb91203d20e5908ce4b880e4b8aae4b8b4e795

### C-4  session-b5cb54f5-f1b0-42df-a505-51d2b80f0f0e  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter-
    -/session-b5cb54f5-f1b0-42df-a505-51d2b80f0f0e/session.jsonl:10026

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
命令线索: …cho "HEAD=$(git log -1 --format='%h %s'|cut -c1-40) 脏项=$(git status -
      -short|wc -l) 工人树=$(ls .git/dsh-worktrees 2>/de…
文本: …c50414\n=== main 状态 ===\nHEAD=fc50414 AGENTS: 更正 c99 的两个过� 脏项=0 工人树=5\n
    === 在飞工人端口段占用（防互相共听）===\n191: 0\n194: 0\n195: …
前40B hex: 3d66633530343134204147454e54533a20e69bb4
          e6ada32063393920e79a84e4b8a4e4b8aae8bf87
坏串 hex: efbfbd
后40B hex: 20e8848fe9a1b93d3020e5b7a5e4babae6a0913d
          350a3d3d3d20e59ca8e9a39ee5b7a5e4babae7ab

### C-5  session-b5cb54f5-f1b0-42df-a505-51d2b80f0f0e  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter-
    -/session-b5cb54f5-f1b0-42df-a505-51d2b80f0f0e/session.jsonl:12957

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
命令线索: … "=== main ==="; git log --oneline -3 | cut -c1-76 \n echo "  HEAD=$(
      git rev-parse --short HEAD)  parents=$(git rev-lis…
文本: …==\nsub-123 树: 697aaa5 收尾 sub-119：合并 main 完成 + admin.c6 � ahead=0\n[exi
    t code: 0]
前40B hex: 7375622d313139efbc9ae59088e5b9b6206d6169
          6e20e5ae8ce68890202b2061646d696e2e633620
坏串 hex: efbfbd
后40B hex: 2061686561643d300a5b6578697420636f64653a
          20305d

### C-6  session-74548b2d-006f-4d99-8ede-f2a9d90282e6  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-airouter-
    .git-dsh-worktrees-session-74548b2d-006f-4d99-8ede-f2a9d902--/
    session-74548b2d-006f-4d99-8ede-f2a9d90282e6/session.jsonl:267

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
命令线索: …ion-47633f1b-3b71-4ede-b8fa-9d92d5e4 && awk 'NR==140 || NR==179 {prin
      tf "%d| tail: %.40s\n", NR, substr($0, length($0)-40)}' AGENTS.md; ech
      o "=== 表行校验 ==="; a…
文本: …是 `INT64_MIN`（槽 `0x612F`） \n=== 表行校验 ===\nusage_log 行结尾: �在 `air.usage`
    ） |\nusage_scan 行结尾: 形）；槽 0x6133 |\n=== 穷尽句 …
前40B hex: 3d20e8a1a8e8a18ce6a0a1e9aa8c203d3d3d0a75
          736167655f6c6f6720e8a18ce7bb93e5b0be3a20
坏串 hex: efbfbd
后40B hex: e59ca820606169722e757361676560efbc89207c
          0a75736167655f7363616e20e8a18ce7bb93e5b0

### C-7  session-4e93fcda-fc8f-44f5-8beb-8266f6590c3d  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-superc--/
    session-4e93fcda-fc8f-44f5-8beb-8266f6590c3d/session.jsonl:3227

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
命令线索: …*$' $M/c6c/tests/c99-out-of-scope.txt | cut -c1-24 | tr '\n' '|')" &&
       echo "=== sub-29 自己的树 ===" && git -C $T status…
文本: …mit-backend.inc\n它树生效行数=3 :: 00046 匿名成员是 C1|invlpg 旧后端同样��|ltr_clflush 
    旧后端同|\n=== 它树是否仍含被撤销的 2 条生效行 ===\n62:invlpg …
前40B hex: 8cbfe5908de68890e59198e698af2043317c696e
          766c706720e697a7e5908ee7abafe5908ce6a0b7
坏串 hex: efbfbdefbfbd
后40B hex: 7c6c74725f636c666c75736820e697a7e5908ee7
          abafe5908c7c0a3d3d3d20e5ae83e6a091e698af

### C-8  session-4e93fcda-fc8f-44f5-8beb-8266f6590c3d  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-superc--/
    session-4e93fcda-fc8f-44f5-8beb-8266f6590c3d/session.jsonl:5013

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
命令线索: … log -1 --format='%s' $br 2>/dev/null | head -c 60); d=$(git worktree
       list --porcelain | grep -A1 "session-$b\$" | gr…
文本: …EAD.. 独有提交=0 | 顶点: 合并 c6c 帮助信息补齐：CLI -h 与 README/docs 速�� | 树: session-
    94c44a3f-a46b-4b82-a3a4-b12b104f\ndsh/sess…
前40B hex: bfa1e681afe8a1a5e9bd90efbc9a434c49202d68
          20e4b88e20524541444d452f646f637320e9809f
坏串 hex: efbfbdefbfbd
后40B hex: 207c20e6a0913a2073657373696f6e2d39346334
          346133662d613436622d346238322d613361342d

## 7. D 类：index.jsonl 陈旧 title（3 记录 / 7 游程 / 7 字符）
index.jsonl 现状：267720 行 / raw 非法 UTF-8 12 行（title 40 B 截断，
末字节是汉字前导字节）/ 字面 EF BF BD 0 行；非法行 lastActiveAt
全在 2026-10-02,2026-10-03（旧写侧），近14天无新增坏行。D 的 3 条
记录全是 12-07 用 head -c/读 index 把旧 title 原字节带进历史，读侧折成
U+FFFD；形态全 MID（title 内部，后面还有 `","model"` 等）。近7天 0 活跃；
当前 session.uya:768-769 的 sess_write_index 经 jw_str_into 整串编码，
无 40 B 截断代码；故 D 是旧遗留读取回声，不是当前写侧。

### D-1  session-b0393dfb-3d33-4f90-8ddd-0e421f54aa01  [12-07]

路径: /home/winger/.uya-agent/sessions/---home-winger-rtos-c6--/
    session-b0393dfb-3d33-4f90-8ddd-0e421f54aa01/session.jsonl:36

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 2 游程 {'MID': 2}
命令节选: cd ~/.uya-agent && head -c 1200 index.jsonl; echo; echo ===; tail -1 i
      ndex.jsonl | head -c 15…
文本: …ws","lastActiveAt":1790946896062,"title":"用一句话说明你现在用的是哪�","model":"Deep
    Seek-V4.1-Flash","turns":1,"events":5,"p…
前40B hex: 22e794a8e4b880e58fa5e8af9de8afb4e6988ee4
          bda0e78eb0e59ca8e794a8e79a84e698afe593aa
坏串 hex: efbfbd
后40B hex: 222c226d6f64656c223a22446565705365656b2d
          56342e312d466c617368222c227475726e73223a

### D-2  session-a3f17339-5126-414b-b17a-3ded5db4bc50  [12-07]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent--/
    session-a3f17339-5126-414b-b17a-3ded5db4bc50/session.jsonl:92

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 3 游程 {'MID': 3}
命令节选: cd ~/.uya-agent && python3 - <<'EOF' \n import json, collections \n re
      cs=[] \n for line in open('index.js…
文本: …b3df7221e70 | /home/winger/uya-agent\n  1 '这是一个连通性与能力自检任�' session-fc00
    1f26-9944-4441-a9d6-521744d2c5e9 | /home/…
前40B hex: 27e8bf99e698afe4b880e4b8aae8bf9ee9809ae6
          80a7e4b88ee883bde58a9be887aae6a380e4bbbb
坏串 hex: efbfbd
后40B hex: 272073657373696f6e2d66633030316632362d39
          3934342d343434312d613964362d353231373434

### D-3  session-a3f17339-5126-414b-b17a-3ded5db4bc50  [12-07]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent--/
    session-a3f17339-5126-414b-b17a-3ded5db4bc50/session.jsonl:162

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 2 游程 {'MID': 2}
命令节选: cd ~/.uya-agent && python3 - <<'EOF' \n import json \n MARK='/.git/dsh
      -worktrees/' \n def key(cwd): \n     c…
文本: … probe. Write t' 1790976078542\n  worker: '这是一个连通性与能力自检任�' 179097618899
    9\n  worker: '续话通道测试：请回答，(a) 你' 1790976200…
前40B hex: 27e8bf99e698afe4b880e4b8aae8bf9ee9809ae6
          80a7e4b88ee883bde58a9be887aae6a380e4bbbb
坏串 hex: efbfbd
后40B hex: 2720313739303937363138383939390a2020776f
          726b65723a2027e7bbade8af9de9809ae98193e6

## 8. E 类：其它（191 记录 / 705 游程 / 1079 字符）
六子类：

| 子类 | 记录 | 近7天 | MID | 判读 |
| doc/selftest | 122 | 28 | 302 | 字面/文档，非损坏 |
| screen/probe | 37 | 18 | 128 | 探针分块decode/屏幕 |
| decode/错编码 | 23 | 2 | 84 | 错charset/上游探针 |
| 旧截断 | 6 | 1 | 0 | 旧硬切已修/上游日志 |
| fixture | 3 | 0 | 2 | 自测夹具 |
| 未归类 | 0 | 0 | 0 | 0=无残留 |

子类判读：
- E:doc：文档/selftest 文案本身含 U+FFFD 字面或「坏字节折成 ` � `」
  的引文（非损坏）；读文档/回显同样带出，故中部计数多。
- E:screen：TUI/probe 截屏/内存探针/Node 分块 Buffer.toString 跨
  ring 边界 decode，或脚本把原始字节按 chunk 打印；多为瞬时探针数据。
- E:decode：错 charset（GB2312/EUC-JP/SSID）、Python decode replace、
  wasm 名字错位、qwen4 探针日志 content_head 上游截断/探针输出。
- E:trunc：34feab7f:53(12-04) 是 c9cc0da 前 max_tool_out 65536B 硬切，
  已修且 12-06 后未复发；387af6f2:198/348/357 是 12-03 旧二进制 help
  捕获日志在 12611B 处截断（当前源码 ag_worktree.uya:1041 完整帮助
  14036B，截点落在该行「小」字中间；非源码 bug）；6551381c:90 是固件
  HTTPS 探针 body=1024B 上游截断；4e93fcda:7431 是 12-16 上游日志行
  写侧截断（tail -12 只读）。
- E:fixture：自测 selftest 夹具/堆残留字节（f:�4、/tmp/wor\x00�、
  serverInfo�），非生产乱码。

可疑本仓写侧线索核对结论：**本仓写侧无证据**。
- jw_str (jsonx.uya:150)、append_utf8 (:423)、jw_str_into (session.uya:584)、
  tty_clean_into (entry.uya:513/521/527) 都是“遇非法字节 → 写 U+FFFD”
  的转码器，只忠实记录上游残片，不凭空造乱码。
- bufx_utf8_prefix_bytes (bufx.uya:536) 的所有调用点 (webx.uya:354、
  instr.uya:262、ag_plan_pump.uya:341、ag_turn_nudge.uya:398、
  compact.uya:53/195/222/470/1116) 全按码点切/回退边界，无中切证据。
- bgn_tail_into (ag_bg_notes.uya:321) 跳过续字节；bgn_enqueue (:229)
  回退边界；b5cb 的 bg/notify 乱码来自上游 cut -c，不是 bgn。
- shx_utf8_trim_tail (shxwait.uya:105) 已用于 shx_drain_public(:88)、
  shellx.uya:467-468、search.uya:134/189；c9cc0da(12-06) 修了 max_tool_out
  65536B 硬切；本轮旧写侧硬切实锤仅 34feab7f:53(12-04)，12-06 后零复发。
- 仍存风险：src/tools.uya:241-364 的旧 tool_run_shell 仍按字节硬切 +
  ` [output truncated]`；schema 在 ag_tools_schema.uya:105，但派发
  (ag_request_stream.uya:249-250) 只走 bash→sh_tool_bash，日志无调用证据；
  建议删/改到 shx_utf8_trim_tail。

### E:trunc 例子（E-trunc）
### E-trunc-1  session-34feab7f-9d09-4992-b738-a656daf383e5  [12-04]

路径: /home/winger/.uya-agent/sessions/---home-winger--/
    session-34feab7f-9d09-4992-b738-a656daf383e5/session.jsonl:53

角色/事件: tool / result(bash)
字段: data.content
位置: TAIL | 当前游程=2 个 U+FFFD | 本记录共 1 游程 {'TAIL': 1}
命令节选: …st:2334 all_proxy=http://localhost:2334 \n python3 - <<'EOF' \n impor
      t re,json \n s=open('/tmp/kyro_apple_kr.html',encoding='u…
文本: … 목적, 설정 이력 등에 따라 분석 결과 및 의학적 판단은 달라질 수 있으며, 더 정확한 개인별 진��\n[output trun
    cated]\n[exit code: 0]
前40B hex: 9820ec9e88ec9cbceba9b02c20eb8d9420eca095
          ed9995ed959c20eab09cec9db8ebb38420eca784
坏串 hex: efbfbdefbfbd
后40B hex: 0a5b6f7574707574207472756e63617465645d0a
          5b6578697420636f64653a20305d

### E-trunc-2  session-387af6f2-5fa3-4522-8e0b-1ffb0c03f2d7-r1  [12-03]

路径: /home/winger/.uya-agent/sessions/---home-winger-rtos-c6--/
    session-387af6f2-5fa3-4522-8e0b-1ffb0c03f2d7-r1/session.jsonl:198

角色/事件: tool / result(bash)
字段: data.content
位置: TAIL | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'TAIL': 1}
命令节选: cat /tmp/uya-help-wasm-run.log; echo ===; cat /tmp/verify-wasm.out; ec
      ho …
文本: …TLE=0 同口径）\n  --no-title-auto     不让模型自动起标题（每来一条人类消息多一次小�===\n-rw-rw-r-
    - 1 winger winger       635 12月 2日 22:56 /…
前40B hex: 98efbc88e6af8fe69da5e4b880e69da1e4babae7
          b1bbe6b688e681afe5a49ae4b880e6aca1e5b08f
坏串 hex: efbfbd
后40B hex: 3d3d3d0a2d72772d72772d722d2d20312077696e
          6765722077696e67657220202020202020363335

### E-trunc-3  session-6551381c-41e3-4614-aba5-ee6d32f652e8  [12-03]

路径: /home/winger/.uya-agent/sessions/---home-winger-rtos-c6-.git-dsh-
    worktrees-wifi-37300339-wt--/session-6551381c-41e3-4614-aba5-
    ee6d32f652e8/session.jsonl:90

角色/事件: tool / result(bash)
字段: data.content
位置: TAIL | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'TAIL': 1}
命令节选: …cs/evidence/ | grep -i https; echo ===; sed -n '80,140p' docs/evidenc
      e/idf-https-ok.log 2>/dev/null; echo ===; gr…
文本: …t="telephone=no" />\r\n  <meta name="Keywords" content="资�\r\n[https] O
    K body=1024 bytes\r\n[https] done\r\n\n===\n1:/* 参…
前40B hex: 2f3e0d0a20203c6d657461206e616d653d224b65
          79776f7264732220636f6e74656e743d22e8b584
坏串 hex: efbfbd
后40B hex: 0d0a5b68747470735d204f4b20626f64793d3130
          32342062797465730d0a5b68747470735d20646f

### E-trunc-4  session-4e93fcda-fc8f-44f5-8beb-8266f6590c3d  [12-16]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-superc--/
    session-4e93fcda-fc8f-44f5-8beb-8266f6590c3d/session.jsonl:7431

角色/事件: tool / result(bash)
字段: data.content
位置: TAIL | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'TAIL': 1}
命令节选: tail -12 /media/winger/_dde_data/tmp-probe/b15v/log; date +%T
文本: …ia/winger/_dde_data/tmp-probe/b15v/s1b_overlap.ast.c: 没�]\n[s1c_fall] n
    ative=[fall 3 2 -1] 旧=[fall 3 2 -1] 新=[fa…
前40B hex: 74612f746d702d70726f62652f623135762f7331
          625f6f7665726c61702e6173742e633a20e6b2a1
坏串 hex: efbfbd
后40B hex: 5d0a5b7331635f66616c6c5d206e61746976653d
          5b66616c6c20332032202d315d20e697a73d5b66

### E:decode 例子（E-decode）
### E-decode-1  session-1cb48481-6488-44f1-b360-fa873b2e0e2c  [12-06]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data--/
    session-1cb48481-6488-44f1-b360-fa873b2e0e2c/session.jsonl:336

角色/事件: tool / result(bash)
字段: data.content
位置: TAIL | 当前游程=2 个 U+FFFD | 本记录共 2 游程 {'TAIL': 2}
命令节选: …local && nvidia-smi --query-gpu=memory.used,memory.free --format=csv;
       nvidia-smi --query-compute-apps=pid,used_me…
文本: …d_per_second": 33.961546472980196, "content_head": "用户要��\n[11:48:35] S
    1/short1 rc=0 {"ok": true, "status": 200, …
前40B hex: 3534363437323938303139362c2022636f6e7465
          6e745f68656164223a2022e794a8e688b7e8a681
坏串 hex: efbfbdefbfbd
后40B hex: 0a5b31313a34383a33355d2053312f73686f7274
          312072633d30207b226f6b223a20747275652c20

### E-decode-2  session-c1176436-0517-4021-a8fd-9d2af147324d  [12-04]

路径: /home/winger/.uya-agent/sessions/---home-winger--/
    session-c1176436-0517-4021-a8fd-9d2af147324d/session.jsonl:176

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=4 个 U+FFFD | 本记录共 7 游程 {'MID': 7}
命令节选: …like Gecko) Chrome/131.0 Safari/537.36' \n curl -sL -m 45 -A "$UA" "h
      ttps://www.linkedin.com/posts/travisfrenzel_impr…
文本: …quiv="Cache-Control" content="no-transform" />\r\n<title>⟨U+FFFD×4⟩Ȧ���
    �-����ȦԤԼ��׿��v5.14.0-PC6��׿��</title>\r\n<meta http-…
前40B hex: 74726f6c2220636f6e74656e743d226e6f2d7472
          616e73666f726d22202f3e0d0a3c7469746c653e
坏串 hex: efbfbdefbfbdefbfbdefbfbd
后40B hex: c8a6efbfbdefbfbdefbfbdefbfbd2defbfbdefbf
          bdefbfbdefbfbdc8a6d4a4d4bcefbfbdefbfbdd7

### E-decode-3  session-33d43172-b9a4-40eb-827e-109e068283b0  [12-03]

路径: /home/winger/.uya-agent/sessions/---home-winger-rtos-c6-.git-dsh-
    worktrees-wifi-37300339-wt--/session-33d43172-b9a4-40eb-827e-
    109e068283b0/session.jsonl:357

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=6 个 U+FFFD | 本记录共 6 游程 {'MID': 4, 'RUN8': 2}
命令节选: cd /tmp && python3 - <<'EOF' \n import re \n d=open('capV1.txt','rb').
      read() \n seen=set() \n for m …
文本: …a1 n=9 f=17552\n[cen] ch=6 bssid=1a:e9:1d:43:68:70 ssid=⟨U+FFFD×6⟩wifi 
    rssi=-87 st=5\n[csa] ch=6 rssi=-87 ssid=������wifi …
前40B hex: 5b63656e5d2063683d362062737369643d31613a
          65393a31643a34333a36383a373020737369643d
坏串 hex: efbfbdefbfbdefbfbdefbfbdefbfbdefbfbd
后40B hex: 7769666920727373693d2d38372073743d350a5b
          6373615d2063683d3620727373693d2d38372073

### E-decode-4  session-fec45604-fb29-426a-969d-3064946e142a  [12-04]

路径: /home/winger/.uya-agent/sessions/---home-winger--/
    session-fec45604-fb29-426a-969d-3064946e142a/session.jsonl:220

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=5 个 U+FFFD | 本记录共 48 游程 {'HEAD': 6, 'MID': 39, 'RUN8': 1, 'TA
    IL': 2}
命令节选: …http://localhost:2334 \n echo '=== soumu'; curl -sSL --max-time 25 -A
       "Mozilla/5.0" "https://www.soumu.go.jp/main_sos…
文本: …质 MISS \n   外部送信 MISS \n### /tmp/soumu2.html 7201\n�����ȁb⟨U+FFFD×5⟩Ɋւ�
    ���񂪑�O�҂ɑ��M�����ꍇ�A ���g�Ŋm�F�ł���悤�ɂȂ�܂��B\n���ׂĂ̋@…
前40B hex: 2f746d702f736f756d75322e68746d6c20373230
          310aefbfbdefbfbdefbfbdefbfbdefbfbdc88162
坏串 hex: efbfbdefbfbdefbfbdefbfbdefbfbd
后40B hex: c98ad682efbfbdefbfbdefbfbdefbfbdf182aa91
          efbfbd4fefbfbdd282c991efbfbdefbfbd4defbf

### E:screen 例子（E-screen）
### E-screen-1  session-b55f73a2-fc45-4d35-9f6c-c8f40fedec29  [12-11]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-b55f73a2-fc45-4d35-9f6c-c8f40fed--/
    session-b55f73a2-fc45-4d35-9f6c-c8f40fedec29/session.jsonl:312

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=2 个 U+FFFD | 本记录共 5 游程 {'MID': 5}
命令节选: …GATE_MS=60000 STALL_MS=20000 timeout 90 node probe-responses.mjs > ru
      n-fix-r1.log 2>&1; echo "rc=$?"; tail -20 run…
文本: …               █▓  █▓ █▓  █▓  ███▓          ███▓   ████��  ███▓  █▓██▓ 
      █▓                                     …
前40B hex: e2969320202020202020202020e29688e29688e2
          9688e29693202020e29688e29688e29688e29688
坏串 hex: efbfbdefbfbd
后40B hex: 2020e29688e29688e29688e296932020e29688e2
          9693e29688e29688e29693202020e29688e29693

### E-screen-2  session-265d6be0-eba7-4717-964e-5400550b306e  [12-11]

路径: /home/winger/.uya-agent/sessions/---media-winger-_dde_data-c6wk-c6os-
    .git-dsh-worktrees-session-265d6be0-eba7-4717-964e-5400550b--/
    session-265d6be0-eba7-4717-964e-5400550b306e/session.jsonl:461

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=3 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
命令节选: …-265d6be0 && echo "=== tls screen ==="; node -e ' \n const fs=require
      ("fs"); \n try { \n const j=JSON.parse(fs.readFileSync…
文本: …                                                   ⠋ 思考��� · esc 中断    
                                              …
前40B hex: 2020202020202020202020202020202020202020
          20202020202020202020e2a08b20e6809de88083
坏串 hex: efbfbdefbfbdefbfbd
后40B hex: 20c2b72065736320e4b8ade696ad202020202020
          2020202020202020202020202020202020202020

### E-screen-3  session-24a6b6ce-0d2a-4043-9124-35f7f8d7496f  [12-05]

路径: /home/winger/.uya-agent/sessions/---home-winger-rtos-c6-.git-dsh-
    worktrees-session-b04bdadc-3e16-44e4-8c28-cb703445--/
    session-24a6b6ce-0d2a-4043-9124-35f7f8d7496f/session.jsonl:554

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 12 游程 {'MID': 12}
命令节选: cd /tmp/idle && python3 - <<'EOF' \n p='/tmp/idle/phases.mjs' \n s=ope
      n(p).read() \n s=s.replace("""	c…
文本: …000\u0000\u0000\u00000P\f\u0000\u0000\u0000\u0000\u0000�\u0000\u0000\u0
    000\u0000\u0000\u0000\u0000\u0000\u0000\…
前40B hex: 5c753030303030505c665c75303030305c753030
          30305c75303030305c75303030305c7530303030
坏串 hex: efbfbd
后40B hex: 5c75303030305c75303030305c75303030305c75
          303030305c75303030305c75303030305c753030

### E:doc 例子（E-doc）
### E-doc-1  session-42fa192d-83ba-4ddd-a8f3-b0ca8d6e17ec  [12-03]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent--/
    session-42fa192d-83ba-4ddd-a8f3-b0ca8d6e17ec/session.jsonl:1243

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'MID': 1}
文本: …*（P135，踩坑 168）。用户报的「偶发乱码」——\n2670:**屏幕文本的口径：坏字节一律折成「一个 `�` + 一句计数」**（P1
    36，踩坑 169）。同一台\n4502:| 两道预算（8 MiB + 409600…
前40B hex: 8fa3e5be84efbc9ae59d8fe5ad97e88a82e4b880
          e5be8be68a98e68890e3808ce4b880e4b8aa2060
坏串 hex: efbfbd
后40B hex: 60202b20e4b880e58fa5e8aea1e695b0e3808d2a
          2aefbc8850313336efbc8ce8b8a9e59d91203136

### E-doc-2  session-c944904b-2e98-4236-9855-3f32a9c08f51  [12-05]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent-.git-dsh-
    worktrees-session-5351df90-db42-4aab-82b2-b02a82d7--/
    session-c944904b-2e98-4236-9855-3f32a9c08f51/session.jsonl:154

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 2 游程 {'MID': 2}
文本: …清洗闸门（无 NUL 结尾的 Buf 也不越界）+ 512 B 二进制与 170 个 U+FFFD 都折成 `�` + 一句计数 + 半截汉字
    仍是一个 `�` + 合法中文/emoji 一个字节都没改 + fd 2 通道同…
前40B hex: 20e4ba8ce8bf9be588b6e4b88e2031373020e4b8
          aa20552b4646464420e983bde68a98e688902060
坏串 hex: efbfbd
后40B hex: 60202b20e4b880e58fa5e8aea1e695b0202b20e5
          8d8ae688aae6b189e5ad97e4bb8de698afe4b880

### E-doc-3  session-222ea5d9-56c4-4563-92b2-0736f1c20635  [12-08]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent-.git-dsh-
    worktrees-session-686dd020-03ef-41a0-ae25-c17b97ad--/
    session-222ea5d9-56c4-4563-92b2-0736f1c20635/session.jsonl:557

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 2 游程 {'MID': 2}
文本: …清洗闸门（无 NUL 结尾的 Buf 也不越界）+ 512 B 二进制与 170 个 U+FFFD 都折成 `�` + 一句计数 + 半截汉字
    仍是一个 `�` + 合法中文/emoji 一个字节都没改 + fd 2 通道同…
前40B hex: 20e4ba8ce8bf9be588b6e4b88e2031373020e4b8
          aa20552b4646464420e983bde68a98e688902060
坏串 hex: efbfbd
后40B hex: 60202b20e4b880e58fa5e8aea1e695b0202b20e5
          8d8ae688aae6b189e5ad97e4bb8de698afe4b880

### E-doc-4  session-632c726c-3d9e-4d4d-a057-bdb04a214344  [12-07]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent--/
    session-632c726c-3d9e-4d4d-a057-bdb04a214344/session.jsonl:447

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 2 游程 {'MID': 2}
文本: …清洗闸门（无 NUL 结尾的 Buf 也不越界）+ 512 B 二进制与 170 个 U+FFFD 都折成 `�` + 一句计数 + 半截汉字
    仍是一个 `�` + 合法中文/emoji 一个字节都没改 + fd 2 通道同…
前40B hex: 20e4ba8ce8bf9be588b6e4b88e2031373020e4b8
          aa20552b4646464420e983bde68a98e688902060
坏串 hex: efbfbd
后40B hex: 60202b20e4b880e58fa5e8aea1e695b0202b20e5
          8d8ae688aae6b189e5ad97e4bb8de698afe4b880

### E:fixture 例子（E-fixture）
### E-fixture-1  session-606b7203-5fb7-49a1-bbf0-2e3b232caa8b  [12-08]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent--/
    session-606b7203-5fb7-49a1-bbf0-2e3b232caa8b/session.jsonl:2732

角色/事件: tool / result(bash)
字段: data.content
位置: MID | 当前游程=1 个 U+FFFD | 本记录共 2 游程 {'MID': 2}
文本: …home_paste cwd=build/selftest_ws_paste  tree=f:emory,f:�4,f:�4\n[exit c
    ode: 0]
前40B hex: 6275696c642f73656c66746573745f77735f7061
          7374652020747265653d663a656d6f72792c663a
坏串 hex: efbfbd
后40B hex: 342c663aefbfbd340a5b6578697420636f64653a
          20305d

### E-fixture-2  session-0e3fda5a-2164-4751-8600-19df2b5f2717  [12-08]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent--/
    session-0e3fda5a-2164-4751-8600-19df2b5f2717/session.jsonl:339

角色/事件: tool / result(bash)
字段: data.content
位置: TAIL | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'TAIL': 1}
文本: …s-own] FAIL: 再切换之后 FsCtx 解析出来的不是 B\n  FsCtx 解析=/tmp/wor\x00�\n$x\x7f\x0
    0\x00ld/selftest_ws_own_b/x\x00\n  want=/tmp/work212/build…
前40B hex: bae69da5e79a84e4b88de698af20420a20204673
          43747820e8a7a3e69e903d2f746d702f776f7200
坏串 hex: efbfbd
后40B hex: 0a24787f00006c642f73656c66746573745f7773
          5f6f776e5f622f78000a202077616e743d2f746d

### E-fixture-3  session-7a078227-0c2b-4354-832f-ffcf59aab043  [12-08]

路径: /home/winger/.uya-agent/sessions/---home-winger-uya-agent--/
    session-7a078227-0c2b-4354-832f-ffcf59aab043/session.jsonl:360

角色/事件: tool / result(bash)
字段: data.content
位置: TAIL | 当前游程=1 个 U+FFFD | 本记录共 1 游程 {'TAIL': 1}
文本: …x"}\n}\na":{"content":"DEEPSEEK_API_KEY=***"}}\nserverInfo�\n-- /tmp/se
    lftest_sess_redact_453149d":"abc"}\nP=1"}\n=x"…
前40B hex: 656e74223a22444545505345454b5f4150495f4b
          45593d2a2a2a227d7d0a736572766572496e666f
坏串 hex: efbfbd
后40B hex: 0a2d2d202f746d702f73656c66746573745f7365
          73735f7265646163745f34353331343964223a22

## 9. 处置建议（按桶）
- A：无需改写侧；若模型丢字变多，查模型/网关输出。
- B：工具输出层检测二进制（NUL/控制字节/ELF/wasm magic），不要直接
  以文本入历史；提示模型用 xxd/file/strings，不要 cat/head 原始 ELF/wasm；
  `head -5 $(which uya-agent)` 这类命令要换掉。
- C：系统提示/工具提示明确禁止对中文行用 cut -c/head -c/tail -c/awk
  substr（本机实测都按字节）；需要截显示改用 python3 按字符切或 sed 整行。
  工具封装已把非法 UTF-8 折成 U+FFFD，可再加“检测到 N 个非法字节”的
  计数提示，帮助模型发现自己在切字节。
- D：index.jsonl append-only，旧 12 行可留可清；读侧/回显不要直接 head
  原始 index 行；若要清理，用离线规范化保留最新记录即可。
- E：doc/selftest 字面保留；错 charset 改正确解码（不 replace）；探针改
  整块/增量 UTF-8 解码而不是逐 chunk Buffer.toString；旧 12-03/04 写侧
  截断已由 c9cc0da 修复；清理 src/tools.uya 旧 tool_run_shell 硬切循环。

## 10. 遗留与口径限制
- 活动会话仍在写，本快照后可能有新记录；所有数字为单次快照。
- 审计前缀按 4 个会话树名扣除；7a6a127f 下的 10 个子 worker
  （含 f53434e8）均计入审计。
- “中间”按同一行前后 LN 判定；E:doc 的文档/自测字面单列，不当作损坏。
- B 子类按内容特征近似划分；JPEG/PNG/tools/fsx 本轮14天 0 命中。
- /tmp/*uya*/*.log 当前 0 文件，无额外日志证据。
- 未改 src/、未 build/selftest、未 commit。
