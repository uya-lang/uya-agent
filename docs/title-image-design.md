# 纯图会话标题根据图片内容生成

需求（用户原话）：「用户只输入图片时，识别图片后要工具图片内容更新标题」
（即：用户只输入图片时，识别图片后要根据图片内容更新标题）。

## 1. 现状

* 纯图提交（输入行只有图片 chip、没有文字）由 `agent_submit_skip` 就地填成占位
  `AGENT_USER_IMG_PLACEHOLDER`（「（图片）」），附件挂在 `Msg.extra`（attachments JSON）。
* 自动起标题走 `agent_title_generate`：它用 `agent_title_user_into` 把所有人类消息
  序列化成 DSH 形状的 `[{"seq":…,"text":…}]` JSON 数组，只发 system + 一条 user
  文本。纯图消息在标题请求里只剩「（图片）」这个占位符，模型看不到图，标题只能
  是「（图片）」或无关的泛称。
* 主回合的模型请求本来就带图（`build_*_request` 会按 `Msg.extra` 展开图片项），
  识别结果也在历史里的 assistant 消息中；但标题侧路请求没有利用这两份信息。

## 2. 目标行为

* 第一条人类消息是纯图提交（正文为空或等于占位「（图片）」，且带 attachments）时：
  1. 标题侧路请求仍然保持 DSH 的两段式前缀不变（网关据此识别 `call_kind=title`），
     但把该纯图消息的**图片附件**带进标题请求（chat → `image_url`、responses →
     `input_image`、anthropic → image block），让标题模型真正“看到”图片并生成
     基于图片内容的标题；
  2. 若主模型已经给出对该图的文本回复（历史里纯图消息之后第一条非空 assistant
     正文），把清洗、截断后的短摘录附在标题请求的 user 文本末尾作为识别上下文，
     让标题在图片之外还有主模型的识别结果可用；
  3. user 文本末尾补一句明确指示（仅在带图时）：根据附加图片内容选择标题。
* 纯文本消息、以及“文字 + 图片”的消息：标题请求的提示词与请求体逐字节不变
  （仍按文字内容起标题），避免影响现有行为与网关识别。
* 旧形状历史（空正文 + attachments）也按纯图处理：`agent_title_user_into` 在 JSON
  里用占位「（图片）」代替空正文，不让标题生成因空文本返回 false。
* 标题请求失败/被用户打断的既有纪律不变；模型的标题仍过 `tty_title_fallback_into`
  的 3 词 / 45 B 收口。

## 3. 落点

| 文件 | 改动 |
|---|---|
| `src/agent/ag_title_prompt.uya` | 新增纯图消息判定与标题上下文收集辅助（取第一条纯图人类消息的 attachments；取其后第一条 assistant 识别文本，`tty_title_clean_into` 清洗截断）；`agent_title_generate` 在带图时把 attachments 挂到临时 user 消息上（`hist_push_msg`）并追加图片指示/识别摘录；无图时保持原有 `hist_push` 与提示词逐字节不变；`agent_title_user_into` 对空正文+附件的纯图消息按占位文本序列化 |
| `src/selftest/st_title.uya` | 增加纯图标题腿：纯图历史能收集到附件、`agent_title_user_into` 输出占位、带图标题请求三个协议（chat / responses / anthropic，至少 chat+responses）都带图项且保留 DSH 前缀；纯文本/文字+图片路径保持无图；旧空文本纯图不返回 false |
| `DESIGN.md` / `README.md` | 在 §11.7（终端标题）与 README 标题说明处补纯图标题口径 |
| `docs/title-image-design.md` | 本设计稿（实现时按实际落点同步） |

## 4. 不变量与边界

1. DSH 标题前缀 `Create a concise title for an AI coding-assistant session` 与
   `Generate the session title from this JSON array of human messages:` 必须逐字保留，
   且 user 文本仍以该前缀开头（图片只是同一 user 消息的额外 content part）。
2. 标题侧请求**不改主历史**（在临时 `History` 上挂附件和额外文本），主回合的
   `History` / 请求 / 日志 / 转录显示一个字节都不动。
3. 纯文本与文字+图片会话的标题请求逐字节不变；`agent_title_user_into` 的现有调用点
   与签名不变。
4. 只对**纯图**人类消息带图：正文是别的文字时，即使带附件也不把图片塞进标题请求。
5. 识别摘录只取第一条非空 assistant 正文，清洗并限制长度（≤512 B），不携带控制字节
   或半截 UTF-8；没有 assistant 正文时只带图。
6. 不新增网络请求；代码满足 AGENTS.md 三条硬指标（新增行 ≤80 字符 / 新函数 ≤100 行 /
   新文件 ≤2000 行）与 `doc-cover` 的函数前置注释要求。

## 5. 验收

* `make build`、`make lint-size`、`make doc-audit`、`make doc-cover`；
* `UYA_SELFTEST_TITLE_ONLY=1 ./build/uya-agent --selftest`（或 `make selftest-fast`）；
* `make e2e-title-auto`（现有自动标题真 PTY 回归不被破坏）；
* 新自测断言：纯图历史组出的标题请求 body 含图片项（`image_url` / `input_image` /
  anthropic `image`）且仍含 DSH user 前缀；纯文本与文字+图片的标题请求不带图项。
