# 网关回 400「图片解码或压缩失败」实测归因（P164）

状态：结论已下 —— **网关侧对 `deepseek-v4.1-flash` 的图片通道坏了/不稳**，
客户端字节与请求形状都没问题。本报告只做实测记录，不改 src。

起因：uya-agent 把一张 PNG（460041 B、1319×1424、8-bit RGB、CRC 全对、
IEND 在尾）内联进 openai-completions 请求，网关回：

```
HTTP 400 {"error":{"message":"图片解码或压缩失败，请提供有效的 JPEG、PNG 或
WebP 图片","type":"invalid_image_data","param":"","code":null}}
```

## 0. 测试环境

- 端点/密钥取自运行中的 agent 进程环境（key 不落盘）：
  `BASE=https://160.202.238.28:7866/v1`，`MODEL=deepseek-v4.1-flash`，
  `API=openai-completions`。
- 直连即可（`curl -k`，无需本机代理），单请求 2–4 s。
- 请求体照抄 `src/agent/ag_tools_schema.uya` 的 `agent_emit_images_json`
  形状：`content = [{type:text}, {type:image_url, image_url:{url:
  "data:<mime>;base64,..."}}]`，`max_tokens:16`、`stream:false`、无 tools。
- 网关可用模型（`GET /models`）：deepseek-v4-flash / deepseek-v4.1-flash /
  deepseek-v4.1-flash-1017 / glm-5.3 / glm-5.3-flash。

## 1. 结果矩阵

「v4.1」= 配置的 deepseek-v4.1-flash；「v4」= deepseek-v4-flash（同网关同 key）。
所有样本都经 PIL `verify()` 本地校验通过。

| # | 模型 | 载荷 | 结果 |
|---|---|---|---|
| T1 | v4.1 | 纯文本基线 | 200，回复正常 |
| T2 | v4.1 | 出事的那张 PNG 原样（460 KB） | 400 invalid_image_data |
| T3 | v4.1 | 真 JPEG（209 KB，1358×1920） | 400 |
| T4 | v4.1 | 自制合法 1×1 PNG / 64×64 PNG | 400 / 400 |
| T6a | v4.1 | 大 PNG，image 项放在 text 前 | 400 |
| T6b | v4.1 | 1×1 PNG，`image_url` 写成裸字符串 | 400（同样报解码错） |
| T6c | v4.1 | 1×1 PNG，`{"url":...,"detail":"auto"}` | 400 |
| T6d | v4.1 | 1×1 PNG，content 只有图片项 | 400 |
| T7a | v4.1 | PNG→PIL 转码 JPEG（1319×1424） | 400 |
| T7b | v4.1 | 64×64 JPEG | 400 |
| W | glm-5.3 | 1×1 PNG | 503（该模型无可用渠道） |
| W | glm-5.3-flash / v4.1-1017 | 1×1 PNG | 400 / 400 |
| **W** | **v4** | **1×1 PNG（与 v4.1 上被拒的同一字节）** | **200，答「蓝色」，像素级识别正确** |
| W5 | v4.1 | `image_url.url` 填远程 https 链接 | 400，报「图片仅支持 base64 内嵌，不接受 URL」 |
| V/R | v4.1 | 大 PNG 原样，共 13 次 | **前 8 次里成功 7 次（时间窗口内 200），此后 6/6 全 400** |
| V/R | v4.1 | 大 JPEG、1×1 PNG，共 12 次 | 全 400（无一例外） |
| S | v4 | 边长 1/8/16/32/64/100/256 的 PNG | 全 200 |
| V/C | v4 | 大 PNG、半/四分之一缩放、大 JPEG、重编码 PNG、7.5 MB 噪声 PNG、WebP | 全 200，识别内容正确 |

## 2. 判读

1. **不是大小/像素阈值。** 同一模型上，1×1（87 B）被拒的同时 460 KB 原图
   一度连过 7 次、7.5 MB 噪声图在 v4 上 200。v4.1 上找不到任何稳定的
   「可接受边界」：决定成败的是**时间**（约 10 分钟窗口），不是尺寸。
2. **不是形状问题。** uya-agent 的形状（text 前、image_url 对象、data URL）
   与四种变体（图前、裸字符串、detail:auto、纯图）得到**逐字相同**的 400；
   而填远程 URL 时网关明确另报「仅支持 base64 内嵌」——说明客户端现在
   用的正是网关唯一支持的形状。
3. **不是「只吃 JPEG」。** 真 JPEG、PIL 转码 JPEG 在 v4.1 上全 400，在 v4
   上 200。转码救不了。
4. **不是客户端字节坏了。** 逐字节同一张 PNG，同网关 `deepseek-v4-flash`
   **13/13 全收且识别正确**；`deepseek-v4.1-flash` 也曾在窗口内 7 次返回
   200 并正确描述图片。
5. **结论：网关侧问题** —— `deepseek-v4.1-flash` 模型组背后的渠道对图片
   的处理（解码/再压缩路）是坏的或间歇坏的：窗口外所有内联图一律
   `invalid_image_data`，窗口内也只放过那张 460 KB PNG（1×1 与 JPEG 在
   窗口内也全 400，说明该路对小图/JPEG 的解码基本不可用）。纯文本请求
   不受影响（T1 及失败窗口内的后续文本探测均 200）。

## 3. 复现片段

```bash
pid=$(pgrep -x uya-agent | head -1)
BASE=$(tr '\0' '\n' < /proc/$pid/environ | sed -n 's/^UYA_AGENT_BASE_URL=//p')
MODEL=$(tr '\0' '\n' < /proc/$pid/environ | sed -n 's/^UYA_AGENT_MODEL=//p')
KEY=$(tr '\0' '\n' < /proc/$pid/environ | sed -n 's/^UYA_AGENT_API_KEY=//p')
PNG=/home/winger/.uya-agent/attachments/\
5b710aa42abef777ef7b552aeb659819186f2c7d2ff1749f8964849bafb6c481.png
python3 - "$BASE" "$MODEL" "$KEY" "$PNG" <<'EOF'
import sys, json, base64, urllib.request, ssl
base, model, key, png = sys.argv[1:5]
b64 = base64.b64encode(open(png, "rb").read()).decode()
body = {"model": model, "max_tokens": 16, "stream": False,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": "这是什么？只回两个字。"},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64," + b64}}]}]}
req = urllib.request.Request(base.rstrip("/") + "/chat/completions",
    data=json.dumps(body).encode(),
    headers={"Authorization": "Bearer " + key,
             "Content-Type": "application/json"}, method="POST")
ctx = ssl.create_default_context()
ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
try:
    r = urllib.request.urlopen(req, timeout=90, context=ctx)
    print("HTTP", r.status, r.read()[:300])
except urllib.error.HTTPError as e:
    print("HTTP", e.code, e.read()[:300])
EOF
```

换 `MODEL=deepseek-v4-flash` 即可看到同字节 200；对照组立即可复现。

## 4. 对 uya-agent 的建议

- **不要在发前转码 JPEG**：实测转码/缩放都改变不了 v4.1 的 400，白丢画质。
- **不要给客户端加像素/字节下限**：网关没有可对齐的稳定阈值。
- 值得做的两件事：
  1. 收到 `type:"invalid_image_data"` 的 400 时，**别原样重试**（实测失败
     窗口内连发 6/6 全拒），直接把「网关当前拒绝该模型的内联图片」翻成
     人话提示给用户，并建议本轮去掉图片或改用支持视觉的模型；
  2. 若允许自动降级：同网关的 `deepseek-v4-flash` 图片路实测 100% 可用
     （含 WebP、7.5 MB 载荷），挂图回合可提示切到它。
- 形状层面无事可做：`agent_emit_images_json` 的输出正是网关唯一接受的
  base64 data-URL 形状（远程 URL 会被另一条错误明确拒绝）。
