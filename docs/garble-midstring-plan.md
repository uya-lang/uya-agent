# P197 派工表（收口轮补上实际合入结果）

> **这份文件是收口轮新建的**：P197 开工时派工只写在会话与提交信息里，
> 没有落成 `docs/garble-midstring-plan.md`（`git log --all --oneline --
> '*garble-midstring-plan*'` 无记录）。所以任务 D 说的「状态列改成实际
> 合入结果」= 从零把派工表写出来，状态列按**已合入的 commit** 填。
> 参照点：父分支 tip `3e8fad7`（2026-12-17）。
>
> 与 `docs/garble-midstring-fixes.md` 的分工：那份按**症状**查代码
> （每条给 `file:line` / 根因 / 验收命令），这份按**工单**查进度。
> 取证口径见 `docs/garble-midstring-scan.md`；上一轮裁定里被推翻的两处
> 已在 `docs/print-slice-garble-audit.md` 就地标注「更正（P197）」。

## 1. 已派工 · 已合入

| # | 派工 | 状态 | commit | 判据轮名 |
|---|---|---|---|---|
| 1 | SEC_BASH 禁按字节切的命令 | 已合入 | 48578eb | prompt-budget |
| 2 | read 撞二进制不再吐正文 | 已合入 | 1470fc2 | read-bin |
| 3 | `/watch` 兜底切点回退码点 | 已合入 | e0cf43f | tui-ov-utf8 |
| 4 | sink 跨块暂存半个汉字 | 已合入 | e0cf43f | tui-bad-bytes |
| 5 | 工具结果交付缝回退 | 已合入 | 58d732b | redact-jobs |
| 6 | 子代理交付缝回退 | 已合入 | 58d732b | redact-deleg |
| 7 | A 类跨帧切点 / 替身计数 | 已合入 | 319429a | resp-split-resp |
| 8 | 销账时机（OOM 不许抹掉） | 已合入 | 3e8fad7 | redact-jobs |
| 9 | 终态快照尾巴同口径收口 | 已合入 | 3e8fad7 | redact-deleg |

* 第 7 行同一个 commit 还落了两处计数（`jsonx.uya:133/449`、
  `session.uya:649`），判据是 `resp-split-chat` 与 `json-escape`。
* 第 8、9 行是 `58d732b` 的返工：`3e8fad7` 之前，OOM 那一刀会把
  替身抹掉，终答 / 通知的尾巴也没有封口。

## 2. 未做（本轮边界，逐条给原因）

| # | 事项 | 状态 | 原因 |
|---|---|---|---|
| 10 | 编码器侧游程折一 | 未做 | 改口径要同步既有期望，另轮拍板 |
| 11 | `codeaudit` 并入构建 | 未做 | 沿用 `make codegen-audit`（`Makefile:441`） |
| 12 | `search` 按码点截断 | 未做 | `tools/search.uya:521` 第三参是码点数 |
| 13 | A 类上游修复 | 不派 | 坏在提供方 / 网关，本仓只留归因计数 |

* 第 10 行：屏幕侧早就只折一个（`tui/entry.uya:606`，上限
  `TUI_BAD_MAX` 在 `:465`），但 `jsonx.uya:134-136`、
  `session/session.uya:652-658`、`emu.uya:1047-1049` 仍是逐字节一个
  替身。历史 / JSON 的口径是产品决定，不是本轮能顺手改的。
* 第 11 行：`docs/garble-midstring-codeaudit.md` 是一次性取证文档，
  门槛仍由 `make codegen-audit` 兜（`Makefile:441`）。
* 第 12 行：搜索结果里出现半个字的形态与本轮六条不同源 —— 那是按
  码点数截断的实现，不是按字节下刀。
* 第 13 行：见 `docs/garble-midstring-fixes.md` §5。

## 3. 已知边界外（写了但没改代码）

`docs/garble-midstring-fixes.md` §4 逐条列了真实符号与行号，其中要后续
派工的三条：

* `tools/fsx.uya:717-719` 注释明写的漏判形态（纯 ASCII 伪装的二进制）；
* `agent/deleg_persist.uya:439-446` 回退装载不过封口，`tail_lost` 停在
  初值 `false`（`agent/deleg.uya:180`）；
* `session/session.uya:216` 的 `sess_diag_repl` 无条数上限。

另外记一笔硬约束：`session/session.uya` 实测 **1998 行 / 顶 2000**，
**新诊断腿必须另置文件**（`1470fc2` 已经把判据拆进
`selftest/st_read_bin.uya` 就是这个原因）。

## 4. 门槛口径（验收只看这两件事）

* 红绿只认 `UYA_SELFTEST_*_ONLY=1 ./build/uya-agent --selftest` 的 rc
  与它打印的轮名；`make X-selftest` 的 rc=2 是 make 自己的码。
* 全量 `./build/uya-agent --selftest` 允许的红集合**只有**
  `worker-claim-stale`×2（`selftest/st_bg_notify.uya:1817`）与 `bg0`
  （`selftest/selftest.uya:1270`）—— 既有环境红，别再当新红追。
* 单轮 env 名与轮名不同名：`read-bin` 走 `UYA_SELFTEST_READBIN_ONLY`
  （`selftest/selftest.uya:319`），`resp-*` / `json-escape` 没有单轮
  闸门，只能跑全量。
