#!/usr/bin/env python3
"""27 条腿各自的 `run_*_leg()` 与只服务单族的断言。

场景表与入口在 `testdata/opencode_native_selftest.py`，假网关、报文组装与
**通用**断言在 `testdata/oc_selftest_harness.py`（被两条以上腿共用的断言一律
留在那边，不在这里复制）。本文件里的族：

  * 基础形状：A/B/C/D/E/F（`run_free_leg`）、G（`run_legacy_leg`）；
  * 反应式改路：H/I/J/L/M（`run_react_leg` / `run_stay_leg` / `run_keep_leg`
    / `run_once_leg`）；
  * 正文键集：N（`run_fields_leg` + `assert_official_chat_fields`）；
  * 429 提示族：O/P（`run_429_leg` / `run_429_quiet_leg`）与门 R/Q
    （`run_gate_off_leg` / `run_gate_host_leg`）；
  * 缺会话头：S/T（`run_missid_in_leg` / `run_missid_out_leg`）；
  * P208 入站映射：V/W（`run_map_inbound_leg` / `run_map_unsupported_leg`）；
  * P209 工具清单降级：X/Y/Z/U/AA（`run_downgrade*_leg` 等）及其单族断言
    `assert_manifest_segment` / `capture_tools_slice`。

每条腿返回若干**证据行**（打进 PASS 状态行下面），失败走 `fail()` 抛
`LegFail` 并带上落盘请求原文。
"""
import json
import os

from oc_selftest_harness import (
    CAP_TOOLS_REQ, CAUSE_MARKS, CHAT_PATH, DECOY429_BODY, DOWN_NOTE_MARK,
    DOWN_SWITCH_MARK, FORBIDDEN_429_PHRASE, FORCED_NOTE_MARK, FREE_MODEL,
    FREE_ONLY_WORDS, FREE_WHITELIST_TOOLS, GO_BASE, GO_CATALOG_FREE,
    GO_CHAT_PATH, INVENTED_NAMES, LEGACY, LIMIT429_BODY, LIMIT429_RETRY_AFTER,
    LIMIT429_TYPE, LegSkip, MISS_SID_BODY, MISS_SID_NAME_MARK, NOTGO_BODY,
    OFFICIAL_CHAT_KEYS, OFFICIAL_FORBIDDEN_KEYS, OFFICIAL_MAX_TOKENS,
    OFFICIAL_TOOL_NAMES, OPENAI_BASE, QUIET429_BODY, RL429_BODY, RL429_TYPE,
    TYPE_LINE_MARK, UYA_TOOLS_BYTES, UYA_TOOL_NAMES, _free_env,
    assert_body_sid, assert_env_body, assert_header_order,
    assert_no_body_metadata, assert_no_compat, assert_oc_headers,
    assert_tools, fail, get_exact, hdr_names, nonfree_env, norm_line,
    norm_path, official_asset, path_of, quiet_note_text, run_agent, sse_body,
    sse_tool_call_body, tool_names, tools_span,
)


def capture_tools_slice():
    """抓包那一份 tools 区原文（本机 /tmp/cap133 在才有；不在返回 None）。

    为什么不在判据里硬性要求它存在：判据必须能在新机器上复现，而抓包是
    一次性现场。所以这条腿是「有就再比一层、没有就在证据行里说实话」。
    """
    if not os.path.isfile(CAP_TOOLS_REQ):
        return None
    with open(CAP_TOOLS_REQ, "rb") as fh:
        raw = fh.read()
    a, b = tools_span(raw)
    return raw[a:b] if a >= 0 else None


def assert_manifest_segment(raw, reqs, tag):
    """body 的 tools 段 == 内嵌资产原文（且资产 == 抓包切片）。"""
    a, b = tools_span(raw)
    if a < 0:
        fail("%s：落盘 body 里找不到 \"tools\": 数组" % tag, reqs=reqs)
    asset = official_asset(reqs)
    seg = raw[a:b]
    if seg != asset:
        fail("%s：tools 段不是内嵌清单原文（%d B vs %d B，首处差异在 %d）"
             % (tag, len(seg), len(asset),
                next((i for i in range(min(len(seg), len(asset)))
                      if seg[i] != asset[i]), -1)), reqs=reqs)
    cap = capture_tools_slice()
    note = "抓包不在场（未比对 /tmp/cap133）"
    if cap is not None and cap != seg:
        fail("%s：内嵌清单与抓包 tools 区不等（资产漂了）" % tag, reqs=reqs)
    if cap is not None:
        note = "与 /tmp/cap133 抓包切片逐字节相等"
    return a, b, note


def assert_official_chat_fields(data, raw, req):
    """P205 主判据：free chat 正文的顶层键集**逐键等于**官方抓包那六个。

    每条都指回 cap133 的字节（见 OFFICIAL_CHAT_KEYS 上方注释）；不做任何
    「对本实现成立」的自证 —— 键集、键值、tools[].function 的键序全部来自
    官方明文请求。
    """
    got = set(data.keys())
    if got != OFFICIAL_CHAT_KEYS:
        fail("P205：顶层键集与官方抓包不等 缺=%s 多=%s"
             % (sorted(OFFICIAL_CHAT_KEYS - got), sorted(got - OFFICIAL_CHAT_KEYS)),
             reqs=[req])
    for k in OFFICIAL_FORBIDDEN_KEYS:
        if k in data:
            fail("P205：官方正文没有键 %r，uya 仍在发: keys=%s"
                 % (k, sorted(data.keys())), reqs=[req])
    mt = data.get("max_completion_tokens")
    if mt != OFFICIAL_MAX_TOKENS:
        fail("P205：max_completion_tokens=%r（官方 body+22202 与本 env 都是 %d）"
             % (mt, OFFICIAL_MAX_TOKENS), reqs=[req])
    if data.get("stream_options") != {"include_usage": True}:
        fail("P205：stream_options 不是官方的 {include_usage:true}: %r"
             % (data.get("stream_options"),), reqs=[req])
    tools = data.get("tools") or []
    names = tool_names(tools, "chat")
    # P209 默认档主判据：没吃到 429 就**不许**换表 —— tools 一段仍是 uya 自己
    # 那 32 项，正文因此与 main 同形（清单的字节判据搬到 X/Y/Z 三条腿）。
    # 拿 P208 版产物跑这条是红的：那一版一上来就发官方 12 项。
    if len(tools) != len(UYA_TOOL_NAMES) or names != UYA_TOOL_NAMES:
        fail("P209：默认档没发 uya 自己那 32 项 缺=%s 多=%s n=%d"
             % (sorted(set(UYA_TOOL_NAMES) - set(names)),
                sorted(set(names) - set(UYA_TOOL_NAMES)), len(tools)),
             reqs=[req])
    if len(set(names)) != len(names):
        fail("P209：工具名有重复（表被拼坏了）: %s" % names, reqs=[req])
    miss = [w for w in FREE_WHITELIST_TOOLS if w not in names]
    if miss:
        fail("P209：默认档少了免费门槛白名单项: %s（实发 %s）"
             % (miss, names), reqs=[req])
    a, b = tools_span(raw)
    if a < 0:
        fail("P209：落盘 body 里找不到 \"tools\": 数组", reqs=[req])
    if raw[a:b] == official_asset([req]):
        fail("P209：未降级就把 tools 换成了官方清单（默认档不许换表）",
             reqs=[req])
    if b - a != UYA_TOOLS_BYTES:
        fail("P209：默认档 tools 段 %d B / 应为 %d B（与 main 的字节锚不符）"
             % (b - a, UYA_TOOLS_BYTES), reqs=[req])
    assert_tools(tools, "chat", req, strict=True)
    # 字节级复核：原文里 `"strict":false}` 的出现次数 == 工具条数（P205 原位）
    if raw.count(b'"strict":false}') != len(tools):
        fail("P209：原文里 `\"strict\":false}` 的条数与工具数不符: %d vs %d"
             % (raw.count(b'"strict":false}'), len(tools)), reqs=[req])
    if b'"max_tokens"' in raw or b'"reasoning_effort"' in raw \
            or b'"metadata"' in raw:
        fail("P205：原文里还留着官方不发的键（字节级复核）", reqs=[req])
    return {"span": (a, b), "drift": "默认档=uya 32 项表（未降级）",
            "names": names}


def run_free_leg(mock, env, ws, sc):
    e = dict(env)
    if not sc.get("auto"):
        e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    ident = sc.get("identity")
    if ident:
        # P206 的两个身份 env：只有这条腿设，其余 free 腿（B/C/D/E）保持不配
        # ⇒ 同一份判据里「配了才发、未配置逐字节等于 main」两面都有现场。
        e["UYA_AGENT_OPENCODE_ORG_ID"] = ident["org"]
        e["UYA_AGENT_OPENCODE_PROJECT"] = ident["project"]
    mock.reset(sc.get("rules"))
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("%s: 进程未成功返回 pong" % sc["label"], proc, reqs)
    if not reqs:
        fail("%s: mock 没收到请求" % sc["label"], proc)
    req = reqs[0]
    got = norm_line(req)
    if got != sc["want"]:
        if sc.get("route") and got == sc.get("unwant"):
            raise LegSkip("没有 400 现场时的预置改路旁路 "
                          "UYA_AGENT_OPENCODE_FREE_ROUTE=1 未被实现接受")
        fail("%s: 请求路径不对: %r（期望 %r）"
             % (sc["label"], got, sc["want"]), reqs=[req])
    host = get_exact(req["headers"], "Host")
    if host != "127.0.0.1:%d" % mock.port:
        fail("%s: Host 不是本地假网关（改路改的是 path，不是域名）: %r"
             % (sc["label"], host), reqs=[req])
    if sc.get("auto"):
        if "[opencode]" not in proc.stderr:
            fail("K: 没印自动开启兼容层的提示行", proc, reqs)
        if "已自动开启" not in proc.stderr:
            fail("K: 提示行没点名是自动开的: %r" % proc.stderr[-300:],
                 proc, reqs)
    if sc.get("minimal"):
        return ["reqs=%d path=%s（对照组只钉路径）" % (len(reqs), got)]
    sid = assert_oc_headers(req["headers"], req, ident)
    assert_header_order(req["head"], req, ident)
    data = json.loads(req["body"].decode("utf-8"))
    assert_env_body(data, req, ws, sc["shape"], sc.get("model", FREE_MODEL))
    assert_body_sid(data, sc["shape"], sid, req)
    if ident:
        return ["reqs=%d sid=%s org=%s… path=%s"
                % (len(reqs), sid, ident["org"][:12], got)]
    return ["reqs=%d sid=%s path=%s" % (len(reqs), sid, got)]


def run_legacy_leg(mock, env, ws):
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    e["UYA_AGENT_USER_AGENT"] = "legacy/9 (regression)"
    mock.reset([])
    proc = run_agent(e, mock.port, ws, LEGACY, model="legacy-model")
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("G: 进程未成功返回 pong", proc, reqs)
    if not reqs:
        fail("G: mock 没收到请求", proc)
    req = reqs[0]
    if path_of(req) != LEGACY["want"]:
        fail("G: 请求路径不对: %r（期望 %r）"
             % (path_of(req), LEGACY["want"]), reqs=[req])
    hdrs = req["headers"]
    names = [k for k, _ in hdrs]
    if get_exact(hdrs, "User-Agent") != "legacy/9 (regression)":
        fail("G: UA 被覆盖了", reqs=[req])
    old_sid = get_exact(hdrs, "Session-Id")
    old_hid = get_exact(hdrs, "x-deepseek-harness-session-id")
    if old_sid is None or old_hid is None or old_sid != old_hid:
        fail("G: 旧会话头缺失/不等", reqs=[req])
    if not old_sid.startswith("session-"):
        fail("G: 旧会话 id 形状不对: %r" % old_sid, reqs=[req])
    if get_exact(hdrs, "Authorization") != "Bearer k":
        fail("G: Authorization 不对", reqs=[req])
    for name in ("x-opencode-client", "x-opencode-project",
                 "x-opencode-org-id", "x-session-affinity", "x-session-id",
                 "x-opencode-session", "x-opencode-session-id",
                 "b3", "traceparent"):
        if name in names:
            fail("G: 不该有 opencode 头 %s" % name, reqs=[req])
    data = json.loads(req["body"].decode("utf-8"))
    if data.get("stream") is not False:
        fail("G: --no-stream 未保持 stream=false", reqs=[req])
    if data.get("model") != "legacy-model":
        fail("G: model 不对", reqs=[req])
    # 默认模式的正文会话身份仍是旧口径（不是 ses_ 同源那一套）。
    md = data.get("metadata") or {}
    if md.get("session_id") != old_sid:
        fail("G: 正文 metadata.session_id 与旧会话头不等", reqs=[req])
    # P205：字段集对齐只许发生在 free 模式 —— 默认模式的输出上限键还是
    # max_tokens，不许被换成 max_completion_tokens，也不许丢 metadata。
    if "max_tokens" not in data or "max_completion_tokens" in data \
            or "metadata" not in data:
        fail("G: P205 只许改 free 模式（默认模式 body 键集被动了）: keys=%s"
             % sorted(data.keys()), reqs=[req])

    return ["reqs=%d path=%s" % (len(reqs), path_of(req))]


def run_react_leg(mock, env, ws, sc):
    """H：网关在 Go 前缀上回 400「不在目录」→ 自动改路重发，最终成功。"""
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "public"
    mock.reset([(GO_BASE, 400, NOTGO_BODY)])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("H: 改路后没拿到 pong（进程未成功收口）", proc, reqs)
    if len(reqs) != 2:
        fail("H: 期望恰好两发（Go 一发 + 改路一发），实发 %d" % len(reqs),
             proc, reqs)
    first, second = reqs
    if norm_line(first) != GO_CHAT_PATH:
        fail("H: 第一发必须留在 Go 前缀: %r" % norm_line(first),
             proc, reqs)
    if norm_line(second) != CHAT_PATH:
        fail("H: 第二发没改路到 V2: %r" % norm_line(second), proc,
             reqs)
    assert_no_compat(first, "H 第一发")
    for i, req in enumerate(reqs):
        host = get_exact(req["headers"], "Host")
        if host != "127.0.0.1:%d" % mock.port:
            fail("H: 第 %d 发改的不是 path 前缀（Host 跑偏）: %r"
                 % (i + 1, host), proc, reqs)
    if "[opencode]" not in proc.stderr or "不在 Go 目录" not in proc.stderr:
        fail("H: 没印「网关判定该模型不在 Go 目录，已改路…」那一行",
             proc, reqs)
    if proc.stderr.count("已把") != 1:
        fail("H: 改路提示每进程只许一次", proc, reqs)
    sid = assert_oc_headers(second["headers"], second)
    assert_header_order(second["head"], second)
    data = json.loads(second["body"].decode("utf-8"))
    assert_env_body(data, second, ws, sc["shape"], FREE_MODEL)
    assert_body_sid(data, sc["shape"], sid, second)
    return ["reqs=2 %s → %s sid=%s"
            % (norm_path(first), norm_path(second), sid)]


def run_stay_leg(mock, env, ws, sc):
    """I（回归钉子）：Go 目录内的 -free 模型必须留在 /zen/go/v1，不被套兼容层。

    host 现场靠明文代理伪装成 opencode.ai（见 run_agent）；这条腿在 P188 的
    「按 -free 后缀预先改路」下是红的 —— 红就红在路径被搬走 + 兼容头出现。
    """
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    mock.reset(sc.get("rules"))
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("I: 进程未成功返回 pong", proc, reqs)
    if len(reqs) != 1:
        fail("I: 目录内模型只许发一发，实发 %d" % len(reqs), proc, reqs)
    req = reqs[0]
    if norm_line(req) != sc["want"]:
        fail("I: 请求被搬离 Go 前缀: %r（期望 %r）"
             % (norm_line(req), sc["want"]), proc, reqs)
    if get_exact(req["headers"], "Host") != "opencode.ai":
        fail("I: 伪装的 host 没生效（Host 头不对）: %r"
             % get_exact(req["headers"], "Host"), proc, reqs)
    if "[opencode]" in proc.stderr:
        fail("I: 不许印改路/兼容提示行", proc, reqs)
    assert_no_compat(req, "I")
    data = json.loads(req["body"].decode("utf-8"))
    if data.get("model") != GO_CATALOG_FREE:
        fail("I: body.model 不对: %r" % data.get("model"), reqs=[req])
    # P205 的边界钉子：这条腿没套兼容层 ⇒ 正文必须还是**旧键集**（max_tokens、
    # 带 metadata、tools 里没有 strict）。免费模式的字段集一旦漏出 free 这个
    # 门（比如判据写成「模型名带 -free」），这里就会红。
    if "max_tokens" not in data or "max_completion_tokens" in data:
        fail("I: 非 free 腿的输出上限键被改了: keys=%s"
             % sorted(data.keys()), reqs=[req])
    if "metadata" not in data:
        fail("I: 非 free 腿不该丢掉 metadata.session_id: keys=%s"
             % sorted(data.keys()), reqs=[req])
    leaked = [t["function"].get("name") for t in (data.get("tools") or [])
              if isinstance(t.get("function"), dict)
              and "strict" in t["function"]]
    if leaked:
        fail("I: strict 漏到了非 free 模式: %s" % leaked[:5], reqs=[req])

    return ["reqs=1 path=%s host=opencode.ai（留在 Go · 无兼容层）"
            % norm_path(req)]


def run_keep_leg(mock, env, ws, sc):
    """J：UYA_AGENT_OPENCODE_GO_KEEP=1 ⇒ 完全不反应式改路，吃那条 400。"""
    e = dict(env)
    e["UYA_AGENT_OPENCODE_GO_KEEP"] = "1"
    e["UYA_AGENT_API_KEY"] = "k"
    mock.reset([(GO_BASE, 400, NOTGO_BODY)])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("J: GO_KEEP 下这一发本该以 400 收口", proc, reqs)
    if len(reqs) != 1:
        fail("J: GO_KEEP 下只许发一发，实发 %d" % len(reqs), proc, reqs)
    if norm_line(reqs[0]) != GO_CHAT_PATH:
        fail("J: GO_KEEP 下路径被搬走: %r" % norm_line(reqs[0]), proc, reqs)
    if "[opencode]" in proc.stderr:
        fail("J: GO_KEEP 下不许印改路提示", proc, reqs)
    if "Go 目录里没有这个免费模型" not in proc.stderr:
        fail("J: 缺那句可行动报错（400 现场要说清去哪儿）", proc, reqs)
    return ["reqs=1 path=%s（GO_KEEP 留在 Go · 报 400）"
            % norm_path(reqs[0])]


def run_once_leg(mock, env, ws, sc):
    """L：改路每进程只此一次 —— V2 也回 400 时不再改、不再发第三发。"""
    e = dict(env)
    e["UYA_AGENT_API_KEY"] = "k"
    mock.reset([(GO_BASE, 400, NOTGO_BODY), (OPENAI_BASE, 400, NOTGO_BODY)])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("L: 两条腿都 400 时本该失败收口", proc, reqs)
    if len(reqs) != 2:
        fail("L: 只许改路一次（两发），实发 %d" % len(reqs), proc, reqs)
    if norm_line(reqs[0]) != GO_CHAT_PATH:
        fail("L: 第一发必须留在 Go 前缀: %r" % norm_line(reqs[0]),
             proc, reqs)
    if norm_line(reqs[1]) != CHAT_PATH:
        fail("L: 第二发没改到 V2: %r" % norm_line(reqs[1]), proc, reqs)
    if proc.stderr.count("已把") != 1:
        fail("L: 改路提示只许印一次", proc, reqs)
    return ["reqs=2 %s → %s（不再抖动）"
            % (norm_path(reqs[0]), norm_path(reqs[1]))]


def run_fields_leg(mock, env, ws, sc):
    """N（P205 主判据）：free chat 正文的顶层键集逐键等于官方抓包。

    A/B 那两条腿给的是逐项诊断；这条钉「整个键集不多不少」，外加字节级复核
    （原文里 `\"strict\":false}` 的条数必须等于工具条数）。证据指回
    /tmp/cap133/caps/p2704632-003_opencode.ai_443/10_plain_req.bin。
    """
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    mock.reset(sc.get("rules"))
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("N: 进程未成功返回 pong", proc, reqs)
    if len(reqs) != 1:
        fail("N: 只许发一发，实发 %d" % len(reqs), proc, reqs)
    req = reqs[0]
    if norm_line(req) != sc["want"]:
        fail("N: 请求路径不对: %r（期望 %r）" % (norm_line(req), sc["want"]),
             reqs=[req])
    sid = assert_oc_headers(req["headers"], req)
    assert_header_order(req["head"], req)
    data = json.loads(req["body"].decode("utf-8"))
    assert_env_body(data, req, ws, "chat", FREE_MODEL)
    assert_no_body_metadata(data, req)
    man = assert_official_chat_fields(data, req["body"], req)
    tools = data.get("tools") or []
    names = man["names"]
    n_strict = sum(1 for t in tools
                   if isinstance(t.get("function"), dict)
                   and t["function"].get("strict") is False)
    # P206 的子现场：**同一进程两发** compat 请求必须复用同一个 trace id
    # （官方抓包 002/003 两发的 trace 相同、span 与 parent 各发不同）。
    # 现场用「显式 free + Go 前缀 + 网关回那条 400」凑出两发 compat 请求 ——
    # 反应式改路重发那一发也是兼容层口径，于是同一进程里就有两条 b3。
    e2 = dict(e)
    sc2 = dict(sc)
    sc2["base"] = GO_BASE
    mock.reset([(GO_BASE, 400, NOTGO_BODY)])
    proc2 = run_agent(e2, mock.port, ws, sc2)
    reqs2 = mock.take()
    if len(reqs2) != 2:
        fail("N: trace 复用现场凑不出两发（实发 %d）" % len(reqs2),
             proc2, reqs2)
    traces = []
    for i, req in enumerate(reqs2):
        b3 = get_exact(req["headers"], "b3")
        if b3 is None:
            fail("N: 第 %d 发没有 b3（两发都该是 compat 口径）: %s"
                 % (i + 1, hdr_names(req)), reqs=reqs2)
        traces.append(b3.split("-"))
    if traces[0][0] != traces[1][0]:
        fail("N: 同一会话两发的 trace id 不同（官方是复用的）: %s vs %s"
             % (traces[0][0], traces[1][0]), reqs=reqs2)
    if traces[0][1] == traces[1][1]:
        fail("N: 两发的 span id 相同 ⇒ span 没做到每发新摇", reqs=reqs2)
    return ["reqs=1 sid=%s keys=%s" % (sid, sorted(data.keys())),
            "默认档 tools=uya %d 项表 段[%d,%d)=%d B（未降级，与 main 同形）"
            % (len(names), man["span"][0], man["span"][1],
               man["span"][1] - man["span"][0]),
            "两发复用 trace=%s…，span %s≠%s"
            % (traces[0][0][:12], traces[0][1], traces[1][1])]


def run_429_leg(mock, env, ws, sc):
    """O（P205 文案）：429 提示不再下排除性结论，并点名网关的 error.type。

    背景（2026-12-21 cap133 现场）：同 key / 同出口 IPv4 / 同一分钟，官方 CLI
    200 pong、uya 429 ⇒「按出口 IP 配额、不是请求构造问题」这句已被证伪；
    MITM 腿里官方自己也拿到 FreeLimitGoActiveError(go_active)。判据只剩
    「与官方 CLI 同分钟对照」，所以文案必须把 error.type 报给用户。
    """
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    notes = []
    rules = [(OPENAI_BASE, 429, LIMIT429_BODY,
              {"Retry-After": str(LIMIT429_RETRY_AFTER)})]
    mock.reset(rules)
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("O: 429 必须以失败收口", proc, reqs)
    if "HTTP 429" not in proc.stderr:
        fail("O: 没报状态码那一行: %r" % proc.stderr[-400:], proc, reqs)
    if FORBIDDEN_429_PHRASE in proc.stderr:
        fail("O: 429 文案仍在下排除性结论（同分钟对照已证伪它）: %r"
             % FORBIDDEN_429_PHRASE, proc, reqs)
    if LIMIT429_TYPE not in proc.stderr:
        fail("O: 没把网关的 error.type 报给用户（区分两件事就靠它）: %r"
             % proc.stderr[-500:], proc, reqs)
    for word in ("配额窗", "指纹"):
        if word not in proc.stderr:
            fail("O: 文案缺「%s」这一种可能（两种必须并列）: %r"
                 % (word, proc.stderr[-500:]), proc, reqs)
    if "官方" not in proc.stderr:
        fail("O: 文案没给「与官方 CLI 同分钟对照」这个判据", proc, reqs)
    if "Retry-After=%d s" % LIMIT429_RETRY_AFTER not in proc.stderr:
        fail("O: 没带上响应头的 Retry-After 秒数: %r" % proc.stderr[-500:],
             proc, reqs)
    if " UTC " not in proc.stderr:
        fail("O: 没由 Retry-After 反推 UTC 时刻（sub-30 的实现必须保住）",
             proc, reqs)
    notes.append("带 Retry-After：error.type=%s 已点名、两可能并列"
                 % LIMIT429_TYPE)
    mock.reset([(OPENAI_BASE, 429, LIMIT429_BODY, {})])
    proc2 = run_agent(e, mock.port, ws, sc)
    reqs2 = mock.take()
    if proc2.returncode == 0:
        fail("O: 无 Retry-After 的 429 也该失败收口", proc2, reqs2)
    if FORBIDDEN_429_PHRASE in proc2.stderr:
        fail("O: 第二发又出现排除性断言", proc2, reqs2)
    if "没拿到可读的 Retry-After" not in proc2.stderr:
        fail("O: 缺 Retry-After 时没老实说拿不到（不许编时刻）: %r"
             % proc2.stderr[-500:], proc2, reqs2)
    notes.append("无 Retry-After：说「拿不到」而非编时刻")
    # 子现场 c：错误体不是紧凑 JSON（键与冒号之间有空格）⇒ 结构抠不出值，
    # 必须走「认得的名字」兜底。旧文案的触发面就是「名字出现在体里」，这条
    # 钉的是覆盖面不因为 P205 的重写而变窄。
    loose = json.dumps(json.loads(LIMIT429_BODY.decode()),
                       indent=1).encode()
    mock.reset([(OPENAI_BASE, 429, loose,
                 {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
    proc3 = run_agent(e, mock.port, ws, sc)
    reqs3 = mock.take()
    if proc3.returncode == 0:
        fail("O: 非紧凑错误体的 429 也该失败收口", proc3, reqs3)
    if LIMIT429_TYPE not in proc3.stderr:
        fail("O: 非紧凑 JSON 下没走名字兜底（提示覆盖面变窄了）: %r"
             % proc3.stderr[-500:], proc3, reqs3)
    if FORBIDDEN_429_PHRASE in proc3.stderr:
        fail("O: 兜底那一支又冒出排除性断言", proc3, reqs3)
    notes.append("非紧凑 JSON：名字兜底仍点名 %s" % LIMIT429_TYPE)
    return notes


def run_429_quiet_leg(mock, env, ws, sc):
    """P（429 第四态）：认不出 error.type ⇒ 不编名字、不谈原因，只报窗口。

    `oc_429_note` 有一条 O 腿没盖到的路径：`oc_errtype_into` 与
    `oc_errtype_name` 都落空。改动前它一个字都不印（连响应头明写的
    Retry-After 也吞了）；现在要求「只报事实」——窗口那一截照印，原因一句不提。
    第二发是诱饵体（无关 `"type"` 排在 error 对象外），钉的是锚点收紧之后
    不会把 `WeirdThing` 当成网关的错误名印出去。
    """
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    notes = []
    for tag, body in (("无名体", QUIET429_BODY),
                      ("无关 type 排前面", DECOY429_BODY)):
        mock.reset([(OPENAI_BASE, 429, body,
                     {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
        proc = run_agent(e, mock.port, ws, sc)
        reqs = mock.take()
        if proc.returncode == 0:
            fail("P: %s 的 429 必须以失败收口" % tag, proc, reqs)
        if not reqs:
            fail("P: %s：假网关一发都没收到" % tag, proc, reqs)
        if "HTTP 429" not in proc.stderr:
            fail("P: %s：没报状态码那一行: %r" % (tag, proc.stderr[-400:]),
                 proc, reqs)
        note = quiet_note_text(proc.stderr)
        if TYPE_LINE_MARK in note:
            fail("P: %s：抠不出类型却仍印了 %r（等于编一个名字）: %r"
                 % (tag, TYPE_LINE_MARK, note[-400:]), proc, reqs)
        for name in INVENTED_NAMES:
            if name in note:
                fail("P: %s：印了这一发体里根本不存在的错误名 %r: %r"
                     % (tag, name, note[-400:]), proc, reqs)
        for word in CAUSE_MARKS:
            if word in note:
                fail("P: %s：认不出 error.type 还在咬死原因（出现 %r）: %r"
                     % (tag, word, note[-400:]), proc, reqs)
        if FORBIDDEN_429_PHRASE in note:
            fail("P: %s：又冒出那句排除性断言" % tag, proc, reqs)
        want = "Retry-After=%d s" % LIMIT429_RETRY_AFTER
        if want not in note:
            fail("P: %s：窗口那一截没印出来（缺 %r）: %r"
                 % (tag, want, note[-400:]), proc, reqs)
        if " UTC " not in note:
            fail("P: %s：没由 Retry-After 反推 UTC 时刻: %r"
                 % (tag, note[-400:]), proc, reqs)
        notes.append("%s：无 error.type、无原因，只报 %s + UTC 时刻"
                     % (tag, want))
    return notes


def run_missid_in_leg(mock, env, ws, sc):
    """S（P206 的正腿）：门内遇到 §4.7 那条 400 ⇒ 必须点名 x-opencode-session。

    现场（docs/opencode-v2-free-tier.md §4.7，2026-12-21 复测）：Go 端点对缺
    `x-opencode-session` 的请求一律 400，回体**只有 message 这一句**
    （`Request is missing x-opencode-session and cannot be routed efficiently`），
    里面并没有 `MissingSessionID` 这个串。改动前 `oc_err_hint` 只认那个串
    ⇒ free 模式下这一发**一个字都不提示**（拿 main 的产物跑这条就是红的）。
    改后：门内必须印出点名那个头名、并且给出「去哪儿开」的可行动下一步。
    """
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    mock.reset([(OPENAI_BASE, 400, MISS_SID_BODY, {})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("S: 400 必须以失败收口", proc, reqs)
    if len(reqs) != 1:
        fail("S: 只许发一发，实发 %d" % len(reqs), proc, reqs)
    if "HTTP 400" not in proc.stderr:
        fail("S: 没报状态码那一行: %r" % proc.stderr[-400:], proc, reqs)
    note = quiet_note_text(proc.stderr)
    if MISS_SID_NAME_MARK not in note:
        fail("S: 门内没点名 x-opencode-session（网关说的就是那个头）: %r"
             % note[-400:], proc, reqs)
    if "UYA_AGENT_OPENCODE_FREE=1" not in note:
        fail("S: 提示没给「去哪儿开」这一步 ⇒ 不可行动: %r" % note[-400:],
             proc, reqs)
    hint = [ln for ln in note.splitlines() if ln.startswith("  （")]
    if not hint:
        fail("S: 没有解释行（提示族被门挡掉了？）: %r" % note[-400:],
             proc, reqs)
    return ["reqs=1 门内点名 %s + 给出开关" % MISS_SID_NAME_MARK]


def run_missid_out_leg(mock, env, ws, sc):
    """T（P206 的反腿）：门外（非 free 且非 opencode host）同一发 400 ⇒ 沉默。

    钉的是「放宽触发面」的副作用：新判据认的是 message 正文那句
    `Request is missing x-opencode-session`，而第三方 OpenAI 兼容网关完全可能
    回一句带同样字样的话。那时对非 opencode 的提供方讲 opencode 的会话头就是
    指鹿为马 ⇒ 门外必须与 main 的默认模式输出逐字一致：只有状态码那一行。
    """
    e = nonfree_env(env)
    mock.reset([(OPENAI_BASE, 400, MISS_SID_BODY, {})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("T: 400 必须以失败收口", proc, reqs)
    if len(reqs) != 1:
        fail("T: 只许发一发，实发 %d" % len(reqs), proc, reqs)
    assert_no_compat(reqs[0], "T")
    if "HTTP 400" not in proc.stderr:
        fail("T: 没报状态码那一行: %r" % proc.stderr[-400:], proc, reqs)
    note = quiet_note_text(proc.stderr)
    for word in (MISS_SID_NAME_MARK, "ses_", "兼容模式"):
        if word in note:
            fail("T: 门外还在说 opencode 会话头的话（出现 %r）: %r"
                 % (word, note[-400:]), proc, reqs)
    for ln in note.splitlines():
        if ln.startswith("  （") and "重试预算已用尽" not in ln:
            fail("T: 门外多印了解释行: %r" % ln, proc, reqs)
    return ["reqs=1 门外无声：%s / ses_ / 兼容模式 一个字不印"
            % MISS_SID_NAME_MARK]


def run_gate_off_leg(mock, env, ws, sc):
    """R（提示族的门 · 门外）：非 free 且 host 不是 opencode.ai ⇒ 一字不多印。

    现场（2026-12-21 验收实测，main 的 45425bd 同样复现）：假网关回第三方
    OpenAI 兼容形状的 429（`{"error":{"type":"rate_limit_exceeded"}}`，带
    Retry-After），旧代码 `oc_err_hint` 没有门 ⇒ 对 OpenRouter / DSH 这类
    提供方也印「（免费档的 429 有两种可能…没被免费档放行」。改后门外必须与
    main 的默认模式输出逐字节一致：只有状态码与「重试预算已用尽」两行。
    """
    e = nonfree_env(env)
    mock.reset([(OPENAI_BASE, 429, RL429_BODY,
                 {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("R: 429 必须以失败收口", proc, reqs)
    if len(reqs) < 1:
        fail("R: 假网关一发都没收到", proc, reqs)
    if "HTTP 429" not in proc.stderr:
        fail("R: 没报状态码那一行: %r" % proc.stderr[-400:], proc, reqs)
    note = quiet_note_text(proc.stderr)
    for word in FREE_ONLY_WORDS + (TYPE_LINE_MARK, "Retry-After"):
        if word in note:
            fail("R: 门外还在说 opencode 的话（出现 %r）: %r"
                 % (word, note[-400:]), proc, reqs)
    for ln in note.splitlines():
        if ln.startswith("  （") and "重试预算已用尽" not in ln:
            fail("R: 门外多印了解释行: %r" % ln, proc, reqs)
    return ["reqs=%d 门外无声：%s / error.type= / Retry-After 一个字不印"
            % (len(reqs), FREE_ONLY_WORDS[0])]


def run_gate_host_leg(mock, env, ws, sc):
    """Q（提示族的门 · 门内但 free 为假）：host=opencode.ai ⇒ 报窗口不提免费档。

    反证面：如果门被写成「只认 free 位」，这条现场会被整段沉默 —— 那等于把
    P205 立的「把网关 error.type 交给用户」在 opencode Go 目录（非 free 也常
    打它）上砍掉。所以门内断言「该说的都在」，门外才有 R。
    """
    e = nonfree_env(env)
    mock.reset([(OPENAI_BASE, 429, RL429_BODY,
                 {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if proc.returncode == 0:
        fail("Q: 429 必须以失败收口", proc, reqs)
    if len(reqs) != 1:
        fail("Q: 只许发一发，实发 %d" % len(reqs), proc, reqs)
    if get_exact(reqs[0]["headers"], "Host") != "opencode.ai":
        fail("Q: 伪装的 host 没生效: %r" % norm_line(reqs[0]), proc, reqs)
    assert_no_compat(reqs[0], "Q")     # free 必须是关的，否则这条钉不到门
    note = quiet_note_text(proc.stderr)
    if "免费档" in note:
        fail("Q: 非 free 模式还在说「免费档」: %r" % note[-400:], proc, reqs)
    for want in ("两种可能", "error.type=%s" % RL429_TYPE,
                 "Retry-After=%d s" % LIMIT429_RETRY_AFTER, " UTC "):
        if want not in note:
            fail("Q: 门内该说的没印（缺 %r）: %r" % (want, note[-400:]),
                 proc, reqs)
    return ["reqs=1 host=opencode.ai free=off：报窗口与 error.type，不提免费档"]


def _take_tool_results(reqs, tag, want_n):
    """拿回传发的 body 与 role=tool 结果文本（入站映射的落盘证据）。"""
    if len(reqs) != want_n:
        fail("%s：期望恰好 %d 发（tool_call 一发 + 结果回传一发），实发 %d"
             % (tag, want_n, len(reqs)), reqs=reqs)
    d = json.loads(reqs[1]["body"].decode("utf-8"))
    msgs = d.get("messages") or []
    results = [m.get("content") or "" for m in msgs
               if isinstance(m, dict) and m.get("role") == "tool"]
    return d, "\n".join(results)


def _run_seq_leg(mock, env, ws, sc, seq):
    """V/W 共用现场：free 显式开、第一发喂 tool_calls、第二发回正文。"""
    e = dict(env)
    e["UYA_AGENT_OPENCODE_FREE"] = "1"
    e["UYA_AGENT_API_KEY"] = "public"
    sc2 = dict(sc)
    sc2["extra"] = list(sc.get("extra", [])) + ["--max-steps", "3"]
    mock.reset(seq=seq)
    proc = run_agent(e, mock.port, ws, sc2)
    return proc, mock.take()


def run_map_inbound_leg(mock, env, ws, sc):
    """V（P208 入站映射）：官方名/官方参数形态 → uya 的既有分派。

    证据在**第二发的 role=tool 正文**里：
      * `websearch{"query":…}` ⇒ web_search 的「缺凭据」错误
        （WEB_PROVIDER_CREDENTIAL_MISSING）—— 这一句发生在任何联网之前
        （webx.uya 在凭据检查后才发请求），而 queries 参数检查在它之前，
        所以能同时证明「名字翻对了 + query→queries 数组建对了」；
      * `shell{"command":…}` ⇒ bash 真跑出了 stdout 与 [exit code: 0]。
    """
    seq = [(200, sse_tool_call_body([
                ("call_v1", "websearch", {"query": "uya agent"}),
                ("call_v2", "shell",
                 {"command": "printf oc-shell-ok\\n", "workdir": ws}),
                ("call_v3", "read", {"path": "no-such-p208.txt"}),
            ]), "text/event-stream", {}),
           (200, sse_body("done"), "text/event-stream", {})]
    proc, reqs = _run_seq_leg(mock, env, ws, sc, seq)
    if proc.returncode != 0 or "done" not in proc.stdout:
        fail("V: 进程未正常收口（rc=%d）stdout=%r"
             % (proc.returncode, proc.stdout[-200:]), proc, reqs)
    _, text = _take_tool_results(reqs, "V", 2)
    if "WEB_PROVIDER_CREDENTIAL_MISSING" not in text:
        fail("V: websearch 没被翻进 web_search 分派（没有 uya 的缺凭据那句）"
             ": %r" % text[-400:], proc, reqs)
    if "oc-shell-ok" not in text or "[exit code: 0]" not in text:
        fail("V: shell 没被翻进 bash 分派（没有命令输出 / 退出码）: %r"
             % text[-400:], proc, reqs)
    # 同名族：官方 `read{"path":…}` 必须走 uya 的 read（`file_path` 那条键）。
    # 没翻译的话 fs_tool_read 会先报「file_path must be a non-empty string」，
    # 翻译对了才会去 stat 那个文件 ⇒ 两句错文案正好把两种结果分开。
    if "file_path must be" in text:
        fail("V: read 的官方键 path 没翻成 file_path（uya 报了缺键）: %r"
             % text[-400:], proc, reqs)
    if "no-such-p208.txt" not in text or "file not found" not in text:
        fail("V: read{\"path\":…} 没被当成 uya 的 read 处理: %r"
             % text[-400:], proc, reqs)
    return ["reqs=2 tool 结果=%d 段：websearch→web_search（缺凭据文案）+ "
            "shell→bash（真跑）+ read{path}→file_path（file not found）"
            % text.count("\n"),
            "默认档不印清单提示行：%s"
            % ("是" if (DOWN_NOTE_MARK not in proc.stderr and
                        FORCED_NOTE_MARK not in proc.stderr) else "否")]


def run_map_unsupported_leg(mock, env, ws, sc):
    """W（P208 兜底）：没有实现的那一类要回**可读**的 error，不崩、不静默。

    `question`（官方形态没有 id/multi_select）落到 uya 的 ask_user_question：
    无人值守的进程里没有回答渠道 ⇒ 可读文案。`execute` 在 uya 没有对应实现
    ⇒ 一句话说明白去哪儿找替代，参数一个字节没执行。
    """
    seq = [(200, sse_tool_call_body([
                ("call_w1", "question",
                 {"questions": [{"question": "选哪个？", "header": "选",
                                 "options": [{"label": "A", "description":
                                              "甲"},
                                             {"label": "B", "description":
                                              "乙"}]}]}),
                ("call_w2", "execute", {"code": "print(1)"}),
            ]), "text/event-stream", {}),
           (200, sse_body("done"), "text/event-stream", {})]
    proc, reqs = _run_seq_leg(mock, env, ws, sc, seq)
    if proc.returncode != 0:
        fail("W: 进程以 rc=%d 收口（兜底不许把轮次打死）"
             % proc.returncode, proc, reqs)
    _, text = _take_tool_results(reqs, "W", 2)
    if "no answer channel" not in text:
        fail("W: question 没有给出「没有回答渠道」的可读文案: %r"
             % text[-400:], proc, reqs)
    if "has no uya implementation" not in text or '"execute"' not in text:
        fail("W: execute 没有给出点名它无对应的 error: %r" % text[-400:],
             proc, reqs)
    if "print(1)" in text:
        fail("W: execute 的参数竟被执行了（必须什么都不跑）", proc, reqs)
    return ["reqs=2：question→ask_user_question（no answer channel）+ "
            "execute→明确 error，rc=0"]


def _tools_digest(raw):
    """该发的 (tools 段区间, 项数, 名字列表) —— 每条降级腿都要逐发报这个摘要。"""
    d = json.loads(raw.decode("utf-8"))
    tools = d.get("tools") or []
    a, b = tools_span(raw)
    return (a, b), len(tools), tool_names(tools, "chat")


def _429_seq(tail=None):
    """官方 FreeUsageLimitError 那一发 429（带 Retry-After）打头的回话序列。"""
    head = [(429, LIMIT429_BODY, "application/json",
             {"Retry-After": str(LIMIT429_RETRY_AFTER)})]
    return head + list(tail or [])


def run_downgrade_leg(mock, env, ws, sc):
    """X（P209 判据本体）：首试 32 项 → 429 → 自动换官方清单重试同一发。

    发数恰好 2（既不多试一次，也没有直接收口）；第二发的 tools 段**逐字节等于**
    内嵌资产；两发在 tools 段之外逐字节相同 ⇒ 降级只许动那一段。全程带
    `--api-retry-max 0` 还能拿到 200 正文，就是「这次重发不占失败预算」的直接
    证据；顺带钉「重试预算已用尽」那句不出现。
    """
    e = _free_env(env)
    mock.reset(seq=_429_seq([(200, sse_body("pong"), "text/event-stream",
                              {})]))
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if len(reqs) != 2:
        fail("X：期望恰好 2 发（32 项首试 + 清单重试），实发 %d"
             % len(reqs), proc, reqs)
    (a1, b1), n1, names1 = _tools_digest(reqs[0]["body"])
    if names1 != UYA_TOOL_NAMES:
        fail("X：首试那发不该已经是官方清单: %s" % names1[:8], proc, reqs)
    (a2, b2), n2, names2 = _tools_digest(reqs[1]["body"])
    assert_manifest_segment(reqs[1]["body"], reqs, "X 重试发")
    if names2 != OFFICIAL_TOOL_NAMES:
        fail("X：重试发的名字/顺序不等于官方 12 项: %s" % names2, proc, reqs)
    if (reqs[0]["body"][:a1] != reqs[1]["body"][:a2]
            or reqs[0]["body"][b1:] != reqs[1]["body"][b2:]):
        fail("X：降级除了 tools 段之外还动了别的字节（P205/P206 对齐回退了）",
             proc, reqs)
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("X：降级重试后没拿到 200 正文（rc=%d）" % proc.returncode,
             proc, reqs)
    if DOWN_NOTE_MARK not in proc.stderr:
        fail("X：没印「已改用官方 12 项工具清单重试」那一行", proc, reqs)
    if DOWN_SWITCH_MARK not in proc.stderr:
        fail("X：那一行没点名逃生门 UYA_AGENT_OPENCODE_MANIFEST", proc, reqs)
    if "重试预算已用尽" in proc.stderr:
        fail("X：降级被算进了 --api-retry-max 的失败预算", proc, reqs)
    return ["reqs=2 r1=%d项/%dB → r2=%d项/%dB（r2 段 == 内嵌清单原文）"
            % (n1, b1 - a1, n2, b2 - a2),
            "两发除 tools 段外逐字节相同；提示行印了；失败预算未占"]


def run_downgrade_once_leg(mock, env, ws, sc):
    """Y（P209 每进程一次）：降级之后同进程的后续请求**直接**发官方清单。

    现场：429 → 清单重试（回一发 tool_call）→ 第三次请求。判据是「3 发里只有
    第 1 发是 32 项、后两发都是清单原文，而假网关只回了 1 次 429、提示只印 1 次」。
    状态机若丢（每发都先首试），这里会变成 4 发且第三发是 32 项 —— 正是这条腿
    要钉的「别每次请求都白打一发」。
    """
    e = _free_env(env)
    sc2 = dict(sc)
    sc2["extra"] = list(sc.get("extra", [])) + ["--max-steps", "3"]
    mock.reset(seq=_429_seq([
        (200, sse_tool_call_body([("call_y1", "read",
                                   {"path": "no-such-y.txt"})]),
         "text/event-stream", {}),
        (200, sse_body("pong"), "text/event-stream", {})]))
    proc = run_agent(e, mock.port, ws, sc2)
    reqs = mock.take()
    if len(reqs) != 3:
        fail("Y：期望 3 发（429 首试 + 清单重试 + 后续一步），实发 %d"
             % len(reqs), proc, reqs)
    digests = []
    for i, r in enumerate(reqs):
        (a, b), n, names = _tools_digest(r["body"])
        digests.append("r%d=%d项/%dB" % (i + 1, n, b - a))
        if i == 0:
            if names != UYA_TOOL_NAMES:
                fail("Y：首试那发不是 uya 32 项表: %s" % names[:8],
                     proc, reqs)
            continue
        if names != OFFICIAL_TOOL_NAMES:
            fail("Y：第 %d 发没沿用官方清单（状态机丢了？）: %s"
                 % (i + 1, names[:8]), proc, reqs)
        if r["body"][a:b] != official_asset(reqs):
            fail("Y：第 %d 发的 tools 段不是内嵌清单原文" % (i + 1),
                 proc, reqs)
    if proc.stderr.count(DOWN_NOTE_MARK) != 1:
        fail("Y：降级提示印了 %d 次（每进程每 (base, model) 只许一次）"
             % proc.stderr.count(DOWN_NOTE_MARK), proc, reqs)
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("Y：没在清单档上拿到 pong", proc, reqs)
    return ["reqs=3 " + " ".join(digests) + "；假网关只回了 1 发 429",
            "降级提示行数=1 ⇒ 第 3 发没有再先吃 429"]


def run_manifest_forced_leg(mock, env, ws, sc):
    """Z（P209 forced）：MANIFEST=1 ⇒ 只发 1 发、直接官方清单（不试 32 项）。"""
    e = _free_env(env)
    e["UYA_AGENT_OPENCODE_MANIFEST"] = "1"
    mock.reset([])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if len(reqs) != 1:
        fail("Z：forced 档只该发 1 发（不必先吃那发 429），实发 %d"
             % len(reqs), proc, reqs)
    (a, b), n, names = _tools_digest(reqs[0]["body"])
    assert_manifest_segment(reqs[0]["body"], reqs, "Z")
    if names != OFFICIAL_TOOL_NAMES:
        fail("Z：forced 档的 tools 不是官方 12 项: %s" % names, proc, reqs)
    if FORCED_NOTE_MARK not in proc.stderr:
        fail("Z：没印 forced 那一档的提示行", proc, reqs)
    if DOWN_NOTE_MARK in proc.stderr:
        fail("Z：forced 档却印了降级事件那一行（根本没吃 429）", proc, reqs)
    if proc.returncode != 0 or "pong" not in proc.stdout:
        fail("Z：forced 那一发没拿到 pong", proc, reqs)
    return ["reqs=1 r1=%d项/%dB == 内嵌清单原文（forced，未打 429 首试）"
            % (n, b - a)]


def run_manifest_off_leg(mock, env, ws, sc):
    """U（P209 off 档）：MANIFEST=0 ⇒ 429 之后**不降级、不重试**。

    钉三件事：只发 1 发、那一发仍是 uya 32 项表、既有 429 文案照旧（点名网关的
    error.type 与 Retry-After 窗口），且降级提示一个字都不出现。
    """
    e = _free_env(env)
    e["UYA_AGENT_OPENCODE_MANIFEST"] = "0"
    mock.reset(seq=_429_seq())
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if len(reqs) != 1:
        fail("U：off 档只许发 1 发（不许降级重发），实发 %d" % len(reqs),
             proc, reqs)
    _, n, names = _tools_digest(reqs[0]["body"])
    if names != UYA_TOOL_NAMES:
        fail("U：off 档的 tools 不是 uya 32 项表: %s" % names[:8], proc, reqs)
    if DOWN_NOTE_MARK in proc.stderr:
        fail("U：off 档还印了降级提示", proc, reqs)
    if proc.returncode == 0:
        fail("U：429 必须以失败收口", proc, reqs)
    for want in ("HTTP 429", "error.type=%s" % LIMIT429_TYPE,
                 "Retry-After=%d s" % LIMIT429_RETRY_AFTER):
        if want not in proc.stderr:
            fail("U：既有 429 文案缺 %r: %r" % (want, proc.stderr[-300:]),
                 proc, reqs)
    return ["reqs=1 tools=uya %d 项表 / 429 不降级、不重试、不印提示行" % n]


def run_downgrade_gate_leg(mock, env, ws, sc):
    """AA（P209 门控）：非 free + 非 opencode host 的 429 ⇒ 绝不降级。

    与 R 腿同一条纪律的另一半：R 钉「门外不多印话」，这条钉「门外不多发请求」。
    第三方形状的 429（rate_limit_exceeded）打在 127.0.0.1 上时必须只有 1 发、
    仍是 uya 32 项表，且 stderr 里不出现任何清单/降级的话。
    """
    e = nonfree_env(env)
    mock.reset([(OPENAI_BASE, 429, RL429_BODY,
                 {"Retry-After": str(LIMIT429_RETRY_AFTER)})])
    proc = run_agent(e, mock.port, ws, sc)
    reqs = mock.take()
    if len(reqs) != 1:
        fail("AA：门外网关的 429 触发了降级重发（实发 %d）" % len(reqs),
             proc, reqs)
    _, n, names = _tools_digest(reqs[0]["body"])
    if names != UYA_TOOL_NAMES:
        fail("AA：门外那发的 tools 被换掉了: %s" % names[:8], proc, reqs)
    for mark in (DOWN_NOTE_MARK, FORCED_NOTE_MARK, "官方 12 项"):
        if mark in proc.stderr:
            fail("AA：门外印了清单相关的话（出现 %r）" % mark, proc, reqs)
    return ["reqs=1 门外不降级：tools=uya %d 项表 / 无清单提示" % n]
