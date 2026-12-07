# 会话「退出后再进来找不到」——索引压实覆盖率多算（诊断与修法）

用户报：`session-b04bdadc-3e16-44e4-8c28-cb7034458aa7`（c6os 的 monitor 会话，
标题「修DNS·去asyncify」，日志 10.9 MB / 索引 2396 条记录）中途/`/exit` 退出后再进来
在 `/sessions` 里找不到。

## 已查：数据没丢

| 检查 | 结果 |
|---|---|
| 会话日志 | `~/.uya-agent/sessions/---home-winger-rtos-c6--/<id>/session.jsonl` 10.9 MB，完整 |
| 索引记录 | 2396 条，最后一条 `title=修DNS·去asyncify`、`delegationDepth=0`、`turns=67` |
| `--list-sessions-all`（真 home 副本） | **列出**（1013 条里能找到它） |
| 默认 `--list-sessions`（cwd=c6os 或其 worktree） | **列出** |
| `--resume <id>` / `--continue`（cwd=c6os） | **接得上**（已恢复 4423 条消息） |
| 默认 `--list-sessions`（cwd=/home/winger/rtos-c6、/home/winger） | 看不到（工作区口径，见下「次因」） |

## 真因（已复现）：压实覆盖率把 ws hex 字节算进去了

`src/session/sessidx.uya` 的 `sidx_load_snap`：

```uya
const tail_start: usize = l.idx.len;      // 快照原文长度
... sidx_read_tail(..., off0, &l.idx)     // 追加「索引尾部」原文
... 逐行解析尾部：need_ws=true 时 sidx_row_ws_hex() **继续往 l.idx 追加 ws hex**
const tailb: i64 = (l.idx.len - tail_start) as i64;   // ← 含 ws hex！
cov = off0 + tailb;                        // 覆盖率多算，提交进 index.snap
```

`off` 是「快照覆盖到 index.jsonl 的第几个字节」。多算出来的正好是尾部重放时追加的
ws hex 字节（每条 2×len(cwd)）——真相文件只追加、从不改写，所以这是一个**纯虚高**的
覆盖点。合成夹具实测（32000 条记录 / 11 MB 索引）：

| 步骤 | 结果 |
|---|---|
| 首次压实（整份兜底路） | `off` == 文件大小（诚实） |
| 二次压实（快照路 + `--workspace` ⇒ need_ws=true） | `off=9380890` vs 文件 `6164890`，**虚高 3216000** = 12000 条 × 268 B ws hex |
| 之后追加 1 条带标题的新会话记录（落在虚高窗口里）+ 13000 条填充 | `--list-sessions-all` **看不到那条**；29001 条唯一会话只列出 **20669** 条（少 8332） |

后果分两级：

1. **虚高期间**（`off > 文件大小`）：快照路作废（`sidx_read_tail` 有守卫），每次列表
   退回「整份 86 MB 全扫」——慢，且 `sidx_list_rows` 的 `want_compact` 判据不含
   `off > size`，自己不会修；
2. **文件追加越过虚高点之后**：尾部重放从虚高 `off` 开始，落在
   `(快照真实覆盖点, 虚高 off]` 里的记录**谁都看不到** ⇒ 这些会话从 `/sessions`、
   `--list-sessions`、`--continue` 里整体消失。

用户症状正对上：会话**退出**时写的最后一条索引记录落在窗口里 ⇒「再进来就找不到」；
还在跑的会话会被后续 `agent_sess_touch_index` 补记录，所以看起来「只有退出的丢」。
真 home 现场就有一个坏指针：`index.snap` off=`86343040`，快照真实覆盖到 `85810462`
（差 532978 = ws hex）；现在靠「`off > size` 守卫」退回全扫才看着正常，再追加约
200 KB 就会开始静默丢记录。

## 真机现场（副本实测，修复前 HEAD 二进制）

| 项 | 值 |
|---|---|
| `index.jsonl` | 86,180,063 B / 207,562 条记录（追加-only 唯一真相） |
| `index.snap` | gen `1796637831157-3481926`，**off = 86,343,040** |
| 快照真实覆盖 | 85,810,446（最大记录终点）⇒ **幽灵区 532,594 B** |
| 快照里的 id | **10,723**，真值 **10,981** ⇒ 有 **258 个 id 根本不在快照里**，末条记录分布在 57–82 MB 的多个带里 —— 历史上已经发生过若干次「跳段」，并被后来的压实烤进快照 |
| `--list-sessions-all` | 1,013 行 **= 真值 1,013**，missing/extra 均 0（因为坏指针越界 ⇒ 退回整份全扫） |
| 默认 `--list-sessions`（坏指针） | 1,961 ms（好指针 58–62 ms），strace 0 次写 ⇒ **不会自愈** |
| `--continue`（旧版也算） | 3,477 ms，把指针修成 off = 86,180,063 == size，快照重建为 **10,981/10,981** |
| 越阀模拟（把 size 填到刚好 = off） | 列表掉到 **1,002 行**、**11 条有标题会话整条消失**、262 个 id 不在快照、其余 ~1,002 条**内容冻结在 18:03 那一版** |
| 真 home 距越阀阈值 | 106,161 B（诊断时刻；本会话每轮 touch 还在追加） |

**结论：数据一条没丢（唯一真相完整），丢的是读侧视图；越阀之后会静默丢。**

## 修法

| # | 改动 | 文件 |
|---|---|---|
| F1 | 覆盖率只算**读进来的索引字节**：`sidx_read_tail` 之后、解析之前记下 `tail_end`，`cov/upto = off0 + (tail_end - tail_start)`（与 ws hex 追加解耦） | `src/session/sessidx.uya` |
| F2 | 自愈：`sidx_list_rows` 的 `want_compact` 补「指针越界」这一档（走 compact → load_snap 失败 → 整份兜底 → 写诚实指针） | `src/session/sessidx.uya` |
| F3 | 提交前自检：`sidx_compact` 在 `sidx_write_snapshot` 前 `fs_stat(index.jsonl)`，`upto > 实际大小` 就不提交（best-effort，宁可不建快照） | `src/session/sessidx.uya` |
| F4 | 读侧判据「指针可不可信」：`index.jsonl` 只整行追加 ⇒ 诚实 `off` 必满足 `off == 0 或 index.jsonl[off-1] == '\n'`；`load_snap` 不认、`maybe_compact`/`list_rows` 据此自愈（覆盖「已越阀但仍小于文件大小」那种在野坏指针） | `src/session/sessidx.uya` |
| F5 | 自测轮 `sess-compact`：二次压实后 `off` 逐字节等于文件大小；窗口里的新记录列表可见；行数 == 唯一 id 数；手写坏指针（越界一种、越过一种）→ 列表仍全且跑一次后被修诚实 | 新文件 `src/selftest/st_sess_compact.uya` + `src/selftest/selftest.uya` 注册 |
| F6 | 文档：`DESIGN.md` 踩坑 179 + 本设计稿验收记录 | `DESIGN.md` |

## 验收

- `make check`；`python3 /tmp/sess_compact_repro.py <bin>`（F1/F2/F3/F4 各腿）PASS
- `UYA_SELFTEST_SESS_ONLY=1 ./build/uya-agent --selftest` PASS（含新 `sess-compact` 轮，连跑两次）
- 真 home **副本**上：`--list-sessions-all` 条数与独立 python 真值（每 id 最后一条、
  `delegationDepth==0 && title`）逐 id 相等；`index.snap` 被自愈成诚实值（off == 当时 size）；
  越过阈值那种现场（`off < size` 的坏指针）也不丢记录
- `make lint-size`、`make doc-audit` PASS

## 验收记录（本机实测，F1–F5 已落地）

| 命令 | 结果 |
|---|---|
| `make build` | rc=0，静态 link-audit 通过 |
| `python3 /tmp/sess_compact_repro.py build/uya-agent` | `RESULT: PASS` 11/11：首次压实 `off=1626890`==size；二次 `off=6516890`==size；29001 个唯一会话列出 29001；越界坏指针下仍 29001 且自愈成 `11821306`==size；F4 腿（`off<size` 的行内坏指针 `2326890`，诚实点 `1626890`，size `4884890`）列出 12000/12000 少 0、自愈成 `4884890`==size |
| 同一夹具跑**修前**二进制 `/tmp/uya-agent-prefix` | `RESULT: FAIL`：二次压实 `off` 比文件大 **3,216,000 B**，29001 个唯一会话只列出 **20669**（这就是用户看到的「退出再进来找不到」） |
| `UYA_SELFTEST_SESS_ONLY=1 ./build/uya-agent --selftest` ×2 | `SELFTEST SESS PASS`；新 `sess-compact` 五条腿 ok（压实 off 逐字节等于索引大小 / 追加 12000 条后仍等于 / 刚退出的会话在尾部重放里看得见且行数不丢 / 越界指针整份兜底并自愈 / 行内指针 off<size 下仍一条不丢且自愈成行边界），两轮结果一致 |
| 真 home **副本**（`index.jsonl` 86,335,136 B，坏指针 `off=86,343,040`）→ `--list-sessions-all` | rc=0、**2,524 ms**；输出 1013 行 vs 独立 python 真值 1013（missing 0 / extra 0）；`index.snap` 自愈成 `86,335,136`==size；新快照 `10,990` 个 id（旧快照只有 `10,723`，差的 258 个就是「静默丢」的那批） |
| `make check` / `make lint-size` / `make doc-audit` | rc=0 / 通过 / 通过 |

核对脚本的一个细节：真索引里有 12 行标题含非法 UTF-8 字节，`json.loads(bytes)` 会
抛异常 —— 真值要用 `errors='replace'` 解码后再解析，否则会算出「工具多列了 8 条」
这种假差异（工具按字节解析，本来就不受 UTF-8 合法性影响）。

## 风险 / 边界

- 真 home 86 MB 索引 + 十几个 agent 在并发追加：**所有验收都在副本上做**，
  绝不在真 home 上跑压实；
- 压实只读真相文件 + 原子 rename，不改 `index.jsonl`，丢快照只会退回全扫；
- 本机 `index.snap` 现在就是坏的，修好后用户**首次**列表会触发一次自愈压实
  （86 MB 全扫一次，秒级），之后恢复正常。

## 次因（同案，另记）

`/sessions` 默认只列**当前项目**且有标题的会话。该会话的当前工作区是
`/media/winger/_dde_data/c6wk/c6os(.git/dsh-worktrees/…)`，所以从
`/home/winger/rtos-c6`（它的日志目录名还是 `---home-winger-rtos-c6--`）起跑时
默认列表里没有它，要 `/sessions all`（或 `--list-sessions-all`）。这层口径是
P143/P144 有意为之，不是数据丢；但「日志目录名叫 rtos-c6、会话却在 c6os」这种
搬过工作区的会话最容易撞上，需要在文档/提示里说清（本稿只记录，不在本轮改口径）。