# opencode 兼容模式下工具行只显示「Tool」—— 修法

## 现场

兼容模式（`cfg.opencode_free` + P209 的官方 12 项工具清单）跑起来，转录里每个
工具块首行长这样：

```
✓ Tool · 2 lines
✓ Tool · 22 lines
```

原生模式下是 `✓ Bash · run tests · exit 0` / `✓ Read · src/a.uya · lines 100-149`。

## 根因（两处，缺一不可）

1. **名字对不上**。兼容模式发给模型的是官方清单（`src/agent/assets/opencode_free_tools.json`：
   `edit glob grep question read shell skill subagent webfetch websearch write execute`）。
   入站那一路 P208 已经在 `src/agent/ag_request_stream.uya` 的 `oc_inbound_map` /
   `oc_in_fill_name` 里把 `shell→bash`、`question→ask_user_question`、
   `websearch|webfetch→web_search` 翻成 uya 名再分派，**但显示层拿到的是线上原始名**
   （`ag_request_stream.uya:2169/2175` 传的是 `o.calls[ci].name`）。
   `src/term/view.uya` 的 `view_title` 用大小写敏感的 `view_name_is` 精确匹配 uya 名，
   官方名一条不中 → 落到兜底字面量 `"Tool"`（`view.uya:261`）。
2. **参数键名也对不上**。就算只把名字补进标题表，摘要还是空的，因为官方 schema 的键不同：
   `read/write/edit` 用 `path`（uya 是 `file_path`）、`skill` 用 `id`（uya 是 `name`）、
   `websearch` 用 `query` 字符串（uya 是 `queries` 数组）、`webfetch` 用 `url`、
   `shell` 没有 `description`。`view_summary` 取不到键 → 后缀退化成「结果行数」兜底。

## 修法：只在显示层加一层「官方名 → 口径」，不碰 P208 的入站翻译

入站翻译是逐字节地基（e2e 的 N/V/W 腿钉它），改它风险大且收益零；显示层是渲染口径，
加别名是纯增量。

### 新文件 `src/term/view_oc.uya`

`view.uya` 现在 1996 行，硬顶 2000（AGENTS.md），所以新代码必须落在新文件里。
三条导出入口：

* `export fn view_oc_canonical(name: &const Buf, out: &Buf) bool`
  官方名 → uya 名（`shell→bash`、`question→ask_user_question`、
  `websearch/webfetch→web_search`、`execute` 原样、其余七个同名）。命中官方名返回 true。
  用途：让 `view_tool_ok` / `view_tool_mutates` / `view_tool_prompts` /
  `view_tool_replies` / `view_suffix` 这些**行为**判定继续按 uya 名走，一行不用改判据。
* `export fn view_oc_title(out: &const Buf, name: &const Buf) bool`
  官方 12 项的标题（`Shell` / `WebFetch` / `Ask` / `Execute` …）。**显示优先用官方名**
  ——用户要看的就是「模型这一发到底调了哪个工具」，把 `shell` 印成 `Bash` 是替模型撒谎。
* `export fn view_oc_arg_*`（别名取键）：`path` 族、skill 的 `id`、
  websearch 的 `query` / webfetch 的 `url`。

### `view.uya` 侧只接线

* `view_render_block` / `view_begin_tool` 各算一次 canonical（局部 Buf，arena 之外），
  行为判定传 canonical，标题传原名。
* `view_title`：先问 `view_oc_title`，再走既有 uya 表；**兜底从死字面量 `"Tool"` 改成
  原始名首字母大写**（MCP 的 `mcp__server__tool`、以后新增的工具都能看出名字）。
* `view_summary` 的 `read/write/edit`、`skill`、`web_search` 三条加别名回退。
* 净增行数必须让 `view.uya` ≤2000：接不进去就把「工具 → 标题」那一段
  （`view.uya` 229–262）整体搬进新文件 —— **只搬移、不重写**（CODING.md §1.3）。

### Makefile

`SRC` 里把 `src/term/view_oc.uya` 插在 `src/term/view.uya` **之前**（文件顺序有意义，
见 CODING.md §1.2 / Makefile 注释）。

## 判据

`src/selftest/st_view_watch.uya` 现有 A–H 段钉的是 uya 原生名的逐字节输出，**一条不许改**。
新增一段：对 12 个官方名各渲染一块（官方参数键 + 真实结果样本），断言

* 标题不是 `Tool`，且等于官方标题；
* `read`/`write`/`edit` 摘要取到 `path`，`read` 仍出 `· lines a-b`；
* `shell` 摘要取到 `command`、后缀走 `· exit N`（不是 `· N lines`）、失败出 `✗`；
* `webfetch` 摘要取到 `url`、`websearch` 摘要取到 `query`；
* `question` 摘要取到 `questions[0].question`（且 `view_tool_prompts` 认它）；
* `execute` 是 `✗`（它的结果本来就是 `error: …`）。

## 验收命令

```bash
make lint-size          # 三条硬指标（新文件 + 本次新增行）
make selftest-fast      # 含 st_view_watch 那一批
```

## 落地结果

走了「搬移」那条路：`view.uya` 的「工具 → 标题」段（原 229–262 行，含段落 banner）整体
搬进了 `src/term/view_oc.uya`，`view_title` 保留原名（`view.uya` 的调用方一行没改）；
搬移后的函数体里只有本稿「修法」要求的两处接线改动 —— 开头先问 `view_oc_title`，末尾
兜底从死字面量 `"Tool"` 换成 `view_oc_name_title`（原始名首字母大写，空名/无效名仍
`Tool`）。uya 名表 27 行逐字未动（脚本比对与 HEAD 逐字节相同）。新写的部分落成三张等长表（线上名 / uya 名 / 标题）
+ `view_oc_index`，canonical 与标题共用同一下标，保证两套口径不漂移。

* `wc -l src/term/view.uya`：**1975**（搬移前 1996 / 硬顶 2000；搬走 34 行，接线净增 13 行）。
* `src/term/view_oc.uya`：**254** 行（新文件，AGENTS.md 三条全过，表区有
  `// 行宽豁免` 声明 —— 表是整段搬来的老行，拆行就破坏「逐行可审」）。
* `view_summary` 收 **canonical 名**：`view_build_head` 加了 `cname` 参数，标题传线上
  原名、摘要传 canonical —— 于是 `bash` 分支直接命中官方 `shell`、
  `ask_user_question` 分支直接命中官方 `question`，键别名只补了三处：
  `view_oc_arg_path`（read/write/edit 的 `path`）、`view_oc_arg_tag`（skill 的 `id`）、
  `view_oc_arg_query`（websearch 的 `query` / webfetch 的 `url`；uya 的 queries 数组
  循环整段搬进 `view_oc_arg_queries`，逐行未改）。
* 与本稿的出入（按现实落，都是可证行为等价）：
  1. 本稿把 `view_oc_title` 签名写成 `out: &const Buf` —— 写不进去（要 reset/append），
     按任务书落成 `out: &Buf`；
  2. 本稿点名 `view_summary` 的 `glob/grep`、`bash` 也要键别名 —— 对照
     `opencode_free_tools.json` 实测两侧键同名（pattern/path/include、command），经
     canonical 传名后原样命中，**无需**别名代码，只给 glob 的目录查值挂了
     `view_oc_arg_path` 作保险；
  3. 自测在 `st_view_watch.uya` 的 `view_round` 末尾加 M1–M12 段（A–H/L 一字未动），
     M10 直接钉了 `view_oc_canonical` 的返回口径 —— 首跑抓到一个真 bug：未命中时
     误把「拷贝成功」当返回值（返回 true），已改成命中才 true。
