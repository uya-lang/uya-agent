# 发版 v1.2.0 设计 / 清单（1.1.0 → 1.2.0）

状态：全部门禁已通过（监工分支 HEAD 5158c41，待 finish/tag/push）。
发布清单见 [RELEASE.md](../RELEASE.md)；本文件只记本轮发版的版本口径、
要改的活引用、门禁与打标步骤（随会话 finish 一并提交）。

## 1. 版本与进位理由

* 唯一版本定义：`src/foundation/verx.uya` 的 `VER_SEMVER` = `"1.2.0"`。
* `AGENT_VERSION` 保持空串（P114 起不随发版动）。
* 自 `v1.1.0` 起 mainline 69 个变更，包含多处用户可见的新能力，按语义版本
  **minor 进位到 1.2.0**：
  * 监工默认只分派 + 每个工人一棵 worktree + 验收 / 合并 / 收尾交给同一个
    固定验收工人（`send_message` 续派、串行合并）；
  * 模型自切换工具 `switch_model`（P188）；
  * 标签条 v3：全量展示 / 左右滚动 / 下拉高亮 / tasks·agents 滚动点击
    （P192），认领工人 TUI 接管 reattach（P190）；
  * 工人推理强度继承与截断降档、交付契约续跑、`/watch` 标记行隐藏；
  * P197 字符串中间乱码修复；tok/s 改最近一次调用口径；运行时 `/proxy`
    开关、`--provider-config` 多供应商与根级 proxy；
  * 断言：`./build/uya-agent --version` 必须印 `uya-agent 1.2.0`。

## 2. 要改的活引用（11 个文件，照 bdabb3a 的口径）

* 代码 / 自测：
  * `src/foundation/verx.uya`：`VER_SEMVER` 升 `1.2.0`；文件头 / 注释里的
    `uya-agent 1.1.0` / `1.1.0` 事例同步；补 `1.2.0（minor）` 由来注释。
  * `src/selftest/st_version.uya`：写死的 `VER_WANT_LINE`
    （`uya-agent 1.2.0`）、`VER_WANT_IDENT`（`uya-agent/1.2.0`）与 UA 字面量
    同步；注释里的示例串同步。
  * `src/selftest/st_mock_server.uya`：UA 字面量
    `uya-agent/1.2.0 (deepseek-harness-compatible)`。
  * `src/agent/ag_tui_sessions.uya`：注释里的语义版本示例 `1.2.0`。
* 文档 / 外围活引用：
  * `README.md`（`--version` 示例 / 版本段 / 选项表）；
  * `RELEASE.md`（§0 核对命令、§2 打标示例命令与说明）；
  * `DESIGN.md`（人读行现在是 `uya-agent 1.2.0` 那一条）；
  * `index.html`（首屏 meta 的 `v1.2.0`）；
  * `install.sh`（头注释与报错提示里的 `--version v1.2.0`）；
  * `.github/workflows/release.yml`（workflow_dispatch 示例 `v1.2.0`）；
  * `docs/oschina-promo.md`（「现在是 v1.2.0」）。
* **不动**：`drama_plugin/docs/DRAMA_DESIGN.md` 的 `"plugin_version": "1.1.0"`
  是插件自己的版本；历史专题稿（如 `docs/tmux-tty-promo.md`）与
  `docs/monitor-fixed-worker-design.md` 等不涉及版本号的文档不动。

## 3. 提交与打标口径

* 版本提交：`chore(release): 版本 1.1.0 → 1.2.0`（照 bdabb3a 的格式说明
  进位理由与改动文件；由实现工人改完留树里不提交，验收工人
  `worker-finish` 合并时提交说明用此串）。
* 打标：annotated tag `v1.2.0`，说明一行：
  `uya-agent v1.2.0：监工固定验收工人、模型自切换、标签条 v3、乱码修复`
  （`RELEASE.md` §2 示例同步成这句；整条 `git tag -a` 命令 ≤80 码点）。
* `verx.uya` 的 `1.2.0` 由来注释用同一句话概括。

## 4. 发版门禁（RELEASE.md §0）

验收工人在生产者树跑完并留下回执：
1. `make build STATIC=1` + `make link-audit`（真静态：无 PT_INTERP / NEEDED）
2. `make selftest-fast`（正常 HOME）
3. 干净 HOME：`env -i PATH=/usr/bin:/bin HOME=$(mktemp -d) make selftest-fast`
   （若 /usr/bin 缺依赖，按 RELEASE.md 原意记录现场，不改判据）
4. `make lint-size`
5. `./build/uya-agent --version` 逐字节 `uya-agent 1.2.0`；`-V` 同输出；
   `grep -n 'VER_SEMVER' src/foundation/verx.uya` 印 1.2.0
6. `make shot` 后 `git status --short docs/` 为空（TUI 图仍与界面一致；
   若环境不支持跑 shot，如实记 FAIL 并回报）；本轮已把
   `testdata/shot.py` 环境白名单 + 页脚归一化并刷新
   `docs/tui-demo.{svg,png}` 合入监工分支 `c38b065`，字面 gate 8 在
   新 base 的生产者树上复验。
7. 全仓 grep 1.1.0：活引用都成 1.2.0，只余历史语气 / 插件版本 / 1.1.0
   由来注释。

## 5. 执行流程

1. 监工写本设计 + todo（本文件）；`worktree start` 已开新会话工作区。
2. 派实现工人改 11 个文件（版本号 + 活引用），报 `DONE`（不提交）。
3. 固定验收工人（同一 sid，`send_message` 续派）在生产者树跑 §4 门禁，
   通过则 `worker-finish` 合入监工分支，报 PASS + 回执。
4. 监工 `worktree finish` 把设计文档 + 版本改动合入 `main`（提交说明
   `merge: 发版 v1.2.0（1.1.0 → 1.2.0）`），删会话 worktree 与分支。
5. 在 `main` 上打 annotated tag `v1.2.0`；核对 `origin/main` 是本地 main
   的祖先（可快进）后 `git push origin main v1.2.0`；等 release workflow
   构建 Linux 静态 + Windows（可选）产物并发布，`gh release view v1.2.0`
   核对资产与 `SHA256SUMS`。

## 6. 边界

* 只做 1.1.0 → 1.2.0 的发布；不碰无关分支（如 WIP TLS 的
  `dsh/session-d096f7b5`）；不 force push；不把历史 1.1.0 记述改成 1.2.0。
* 门禁有一条红就不打标；若 workflow 红，先看 run 日志定位再定是否重跑。
* 限定 11 个活引用文件 + 本设计 doc；版本号仍只在 `verx.uya` 写一次。

## 7. 本轮追加收口（1.2.0 打标前）
* `/tty` 标签莫名消失修复：fork 子代理 `deleg_tui_inherit_reset` 不再经
  `atabs_clear_all` 跨 fork 杀父 `/tty` shell；回归钉在 `tuis_user.uya`。
* NOTIFY `worker-claim-stale` 夹具截断修复需基于新 base（含 shot 刷新与
  TTY 修复）重做并跑全套门禁后再打标。

## 8. 合并与门禁结论（打标前）
* 监工分支已并入：shot 刷新 + 环境隔离 `c38b065`、`/tty` 修复
  `22a2104`、NOTIFY 夹具截断 `5158c41`（提交 dce5d8d 合并）。
* 最终验收（固定验收工人，producer `5158c41` 前树）：lint-size、build
  STATIC=1 + link-audit、doc-cover/doc-audit/ui-audit、`--version`/`-V`/
  strict 三路 `uya-agent 1.2.0`、e2e-version、NOTIFY-only、selftest-fast
  19 域（普通 HOME + 干净 HOME）、字面 gate 8（`make shot` 后 docs 干净）
  全绿；1.1.0 仅插件版本与历史注释。
