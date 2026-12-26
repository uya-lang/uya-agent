#!/usr/bin/env bash
# 用途：`--provider-config`（启动期读供应商配置文件）的离线端到端验收。
# 只跑 `--print-config` 与错误路径：不联网、不往仓里放 fixture；YAML 全在
# mktemp -d 里，退出即删；每次调用都用 `env -i` 起干净环境（HOME 也指向临时
# 目录），所以读不到也写不到真 HOME。
#
# 用例（编号与下面的段落一一对应）：
#   ① --provider ② 文件里的 default: ③ 唯一供应商 ④ 非交互 stdin 报错
#   ⑤ 不存在的供应商 ⑥ --model 压过文件 ⑦ 嵌套 llm-pi-ai ⑧ --no-dsh-config
#   ⑨ 坏文件 ⑩ provider_config 行 ⑪ env 通道（cli 压过它）⑫ TTY 选号
#   ⑬ 文件根上的 proxy: ⑭ 空串=直连且压过 env ⑮ 文件没写→env 照旧
#   ⑯ --proxy 压过文件 ⑰ --no-proxy 压过文件 ⑱ 取值非法
#   ⑲ 形状错（写成 map）⑳ 嵌套形状也认根级 proxy:
#
# 用法：bash scripts/e2e_provider_config.sh [二进制]
#   默认 build/uya-agent；本脚本只测，不负责构建。
set -euo pipefail

BIN="${1:-build/uya-agent}"
if [ ! -x "$BIN" ]; then
    echo "错误：$BIN 不存在或不可执行（先 make build；本脚本只测）" >&2
    exit 1
fi
# ⑫ 要把二进制交给 python 的 execve，那边没有 cd，所以必须绝对路径。
case "$BIN" in
    /*) BIN_ABS=$BIN ;;
    *) BIN_ABS=$PWD/$BIN ;;
esac

tmp=$(mktemp -d "${TMPDIR:-/tmp}/uya-pc-e2e.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
fake_home=$tmp/home
mkdir -p "$fake_home/agent"

# --- 断言小工具 -------------------------------------------------------
out=''
fail() {
    echo "FAIL: $1" >&2
    if [ -n "$out" ]; then
        printf '%s\n' "$out" >&2
    fi
    exit 1
}

# want <子串> <用例标签>：$out 里必须出现这个子串。
want() {
    case "$out" in
        *"$1"*) return 0 ;;
    esac
    fail "$2：输出里没有 [$1]"
}

# nowant <子串> <用例标签>：$out 里不该出现这个子串。
nowant() {
    case "$out" in
        *"$1"*) fail "$2：输出里不该出现 [$1]" ;;
    esac
}

# avail_has <名字> <用例标签>：「可用：」那一行必须点名这个供应商。
avail_has() {
    case "$out" in
        *可用：*"$1"*) return 0 ;;
    esac
    fail "$2：可用清单里没有 [$1]"
}

# run <参数…>：干净环境 + 临时 HOME 调一次二进制（别把宿主环境漏进去）。
run() {
    env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$fake_home" ALPHA_KEY=alpha-key-1234 \
        "$BIN_ABS" --no-dsh-config --no-dsh-writeback \
        --agent-home "$fake_home/agent" "$@"
}

# --- fixture（全部落在 $tmp 里）---------------------------------------
cfg_two=$tmp/two.yaml
cat > "$cfg_two" <<'YAML'
providers:
  alpha:
    api: openai-completions
    baseURL: https://alpha.example/v1
    apiKeyEnv: ALPHA_KEY
    models:
      - id: a-plain
        contextWindow: 111000
  beta:
    api: openai-responses
    baseURL: https://beta.example/v1
    apiKeyEnv: BETA_KEY
    apiKey: beta-literal-key
    models:
      - id: b-model
        contextWindow: 444000
YAML

# 同一份两家配置，外加文件级 `default: alpha`（`sed 1i` 是 GNU 专有，别用）。
cfg_default=$tmp/default.yaml
{ printf 'default: alpha\n'; cat "$cfg_two"; } > "$cfg_default"

# 只留 alpha 那一家（beta 是最后一块，截到它为止）。
cfg_single=$tmp/single.yaml
awk '/^  beta:/{exit} {print}' "$cfg_two" > "$cfg_single"

# 嵌套形状：把两家整块再缩进一层塞进 `llm-pi-ai:` 下面。
# `default:` 的落点（块内还是块外）契约没钉死，所以这条腿**显式**给
# --provider，只证「嵌套的 providers 认」。
cfg_nested=$tmp/nested.yaml
{ printf 'llm-pi-ai:\n'; sed 's/^/  /' "$cfg_two"; } > "$cfg_nested"

cfg_empty=$tmp/empty.yaml
printf 'providers: {}\n' > "$cfg_empty"

# P185：文件根上的 `proxy:` —— 有值 / 空串（= 显式直连）/ 两种坏值。
# 前两份从 cfg_single 派生（`printf + cat` 前缀拼，别用 GNU 专有的 sed -i），
# 这样「唯一供应商自动选中」这条老路子不变，断言只看代理那一行。
cfg_proxy=$tmp/proxy.yaml
{ printf 'proxy: http://127.0.0.1:2334\n'; cat "$cfg_single"; } \
    > "$cfg_proxy"

cfg_proxy_direct=$tmp/proxy-direct.yaml
{ printf 'proxy: ""\n'; cat "$cfg_single"; } > "$cfg_proxy_direct"

# 嵌套形状（llm-pi-ai: 缩进一层）——根上的 proxy: 与 providers 的形状无关。
cfg_proxy_nested=$tmp/proxy-nested.yaml
{ printf 'proxy: http://127.0.0.1:2334\n'; cat "$cfg_nested"; } \
    > "$cfg_proxy_nested"

# 取值非法（socks5 不在本轮范围）与形状错（写成 flow map，不是标量）。
cfg_proxy_bad=$tmp/proxy-bad.yaml
{ printf 'proxy: socks5://127.0.0.1:1\n'; cat "$cfg_single"; } \
    > "$cfg_proxy_bad"
cfg_proxy_map=$tmp/proxy-map.yaml
{ printf 'proxy: {url: 127.0.0.1:1}\n'; cat "$cfg_single"; } \
    > "$cfg_proxy_map"

# --- ① 多供应商、没有 default、--provider beta ------------------------
# BETA_KEY 故意不给：beta 的 `apiKey:` 字面量必须兜底，否则是 (none)。
# 掩码是「前 3 字符…后 4 字符」，alpha 的键会印 alp…，所以 bet 这个前缀
# 同时证「用了字面量」和「没串到 alpha 的键」。
if ! out=$(run --provider-config "$cfg_two" --provider beta \
    --print-config 2>&1); then
    fail '① --provider beta 应当成功（退出码非 0）'
fi
want 'provider = beta' '① 提供方没选中 beta'
want 'base_url = https://beta.example/v1' '① 端点没跟着 beta 走'
want 'api = openai-responses' '① 线协议没跟着 beta 走'
want 'model = b-model' '① beta 的默认模型不对'
want 'api_key = bet' '① 文件里的 apiKey 字面量没兜底（或串到了 alpha 的键）'
nowant 'api_key = (none)' '① beta 没解析出凭据'

# --- ② 文件里的 default: alpha，没有 --provider ------------------------
if ! out=$(run --provider-config "$cfg_default" --print-config 2>&1); then
    fail '② default: alpha 应当被选中（退出码非 0）'
fi
want 'provider = alpha' '② default: alpha 没生效'
want 'base_url = https://alpha.example/v1' '② 端点没跟着 alpha 走'
want 'model = a-plain' '② alpha 的默认模型不对'
# ⑩ 同一次输出里证「读的是哪个文件」——`--print-config` 必须印全路径。
want "provider_config = $cfg_default" '⑩ 没有印出 provider_config = <文件路径>'

# --- ③ 唯一供应商，没有 --provider ------------------------------------
if ! out=$(run --provider-config "$cfg_single" --print-config 2>&1); then
    fail '③ 唯一供应商应当被自动选中（退出码非 0）'
fi
want 'provider = alpha' '③ 唯一供应商没被自动选中'
want 'base_url = https://alpha.example/v1' '③ 端点不对'
want 'model = a-plain' '③ 模型不对'

# --- ④ 两个供应商、没有 default、stdin 不是终端 -----------------------
# 这一条必须「选不出来就报错」，不许默默挑第一个。
rc=0
out=$(run --provider-config "$cfg_two" --print-config </dev/null 2>&1) || rc=$?
[ "$rc" -ne 0 ] || fail '④ 非交互 stdin 下应当非 0 退出（不许默默挑一个）'
want '非交互环境（stdin 不是终端）必须用 --provider' '④ 报错文案不对'
want '可用：' '④ 报错里没有可用清单'
avail_has alpha '④'
avail_has beta '④'

# --- ⑤ --provider gamma（文件里没有）----------------------------------
rc=0
out=$(run --provider-config "$cfg_two" --provider gamma \
    --print-config </dev/null 2>&1) || rc=$?
[ "$rc" -ne 0 ] || fail '⑤ --provider gamma 应当非 0 退出'
want '不在' '⑤ 报错没说明 gamma 不在文件里'
want '可用：' '⑤ 报错里没有可用清单'
avail_has alpha '⑤'
avail_has beta '⑤'

# --- ⑥ --model 压过文件里的模型 ---------------------------------------
# 端点必须还留在显式钉住的 beta 上（现有口径：显式优先，不做跨提供方回退）。
if ! out=$(run --provider-config "$cfg_two" --provider beta \
    --model a-plain --print-config 2>&1); then
    fail '⑥ --provider beta --model a-plain 应当成功'
fi
want 'model = a-plain' '⑥ --model 没压过文件里的模型'
nowant 'model = b-model' '⑥ 文件里的模型把 --model 顶掉了'
want 'base_url = https://beta.example/v1' '⑥ 端点跨提供方回退了'

# --- ⑦ 嵌套形状 llm-pi-ai: providers: ---------------------------------
if ! out=$(run --provider-config "$cfg_nested" --provider alpha \
    --print-config 2>&1); then
    fail '⑦ 嵌套形状应当被接受（退出码非 0）'
fi
want 'provider = alpha' '⑦ 嵌套形状下提供方没选中'
want 'base_url = https://alpha.example/v1' '⑦ 嵌套形状下端点不对'
want 'model = a-plain' '⑦ 嵌套形状下模型不对'

# --- ⑧ --no-dsh-config：连 DSH home 都不存在也照样工作 ----------------
# 与 run() 的差别只有一条：HOME / --agent-home 指到一个**不存在**的目录。
nohome=$tmp/nohome
if ! out=$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$nohome" \
    "$BIN_ABS" --no-dsh-config --no-dsh-writeback \
    --agent-home "$nohome/agent" --provider-config "$cfg_default" \
    --provider alpha --print-config 2>&1); then
    fail '⑧ --no-dsh-config 下应当照常成功'
fi
want 'provider = alpha' '⑧ --no-dsh-config 下提供方没选中'
want 'base_url = https://alpha.example/v1' '⑧ --no-dsh-config 下端点不对'
want 'model = a-plain' '⑧ --no-dsh-config 下模型不对'

# --- ⑨ 坏文件：路径不存在 / 没有供应商 --------------------------------
for bad in "$tmp/nope.yaml" "$cfg_empty"; do
    rc=0
    out=$(run --provider-config "$bad" --provider alpha \
        --print-config 2>&1) || rc=$?
    [ "$rc" -ne 0 ] || fail "⑨ $bad 应当非 0 退出"
done

# --- ⑪ env 通道 UYA_AGENT_PROVIDER_CONFIG（cli 压过它）----------------
if ! out=$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$fake_home" \
    ALPHA_KEY=alpha-key-1234 UYA_AGENT_PROVIDER_CONFIG="$cfg_default" \
    "$BIN_ABS" --no-dsh-config --no-dsh-writeback \
    --agent-home "$fake_home/agent" --provider alpha \
    --print-config 2>&1); then
    fail '⑪ UYA_AGENT_PROVIDER_CONFIG 没生效（退出码非 0）'
fi
want 'provider = alpha' '⑪ env 通道下提供方没选中'
want 'base_url = https://alpha.example/v1' '⑪ env 通道下端点不对'
# env 指 default.yaml（只有 alpha 有 a-plain），cli 指 two.yaml 的 beta：
# 若 cli 没压过 env，这腿会印 alpha 的端点。
if ! out=$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$fake_home" \
    ALPHA_KEY=alpha-key-1234 UYA_AGENT_PROVIDER_CONFIG="$cfg_default" \
    "$BIN_ABS" --no-dsh-config --no-dsh-writeback \
    --agent-home "$fake_home/agent" --provider-config "$cfg_two" \
    --provider beta --print-config 2>&1); then
    fail '⑪ --provider-config 压过 env 时应当成功'
fi
want 'base_url = https://beta.example/v1' '⑪ cli 的文件没压过 env 的文件'

# --- ⑫ 真 TTY：多个供应商要提示用户选号 -------------------------------
# pty.fork 给子进程一个真终端；父进程看到提示就送 `2\n`。
# 读循环与 waitpid 都有界（5s + 5s），所以这条腿不会把 CI 挂住。
command -v python3 >/dev/null 2>&1 || fail '⑫ 需要 python3 跑伪终端用例'
if ! out=$(python3 - "$BIN_ABS" "$cfg_two" "$fake_home" 2>&1 <<'PY'
import os, pty, select, sys, time

binp, cfg, home = sys.argv[1], sys.argv[2], sys.argv[3]
env = {"PATH": "/usr/bin:/bin", "HOME": home, "UYA_AGENT_RSI": "0"}
args = [binp, "--no-dsh-config", "--no-dsh-writeback", "--agent-home",
        os.path.join(home, "agent"), "--provider-config", cfg,
        "--print-config"]
pid, fd = pty.fork()
if pid == 0:
    try:
        os.execve(binp, args, env)
    finally:
        os._exit(127)
buf, sent, end = b"", False, time.time() + 5.0
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.2)
    if not r:
        continue
    try:
        chunk = os.read(fd, 4096)
    except OSError:
        break
    if not chunk:
        break
    buf += chunk
    text = buf.decode("utf-8", "ignore")
    if not sent and ("选择" in text or "[1-" in text or "1)" in text):
        try:
            os.write(fd, b"2\n")
        except OSError:
            break
        sent = True
done = False
for _ in range(50):
    wpid, _st = os.waitpid(pid, os.WNOHANG)
    if wpid == pid:
        done = True
        break
    time.sleep(0.1)
sys.stdout.write(buf.decode("utf-8", "replace"))
if not done:
    os.kill(pid, 9)
    os.waitpid(pid, 0)
    sys.stderr.write("FAIL: ⑫ 子进程超时未退出（提示语没认出来？）\n")
    sys.exit(1)
PY
); then
    fail '⑫ TTY 交互用例失败（见上面的输出）'
fi
want '选择' '⑫ 没有出现「多个供应商请选择」的提示'
case "$out" in
    *'[1-'*|*'1)'*) ;;
    *) fail '⑫ 提示里没有编号清单（期望形如 选择 [1-2]）' ;;
esac
want 'provider = beta' '⑫ 选 2 之后应当落在 beta（提示顺序 alpha、beta）'
want 'model = b-model' '⑫ 选 2 之后模型不对'

# --- ⑬ 文件根上的 proxy: 生效 -----------------------------------------
# 抓的假绿：把 `proxy:` 解析出来却没接进 cfg —— 那时这行仍然印
# `(none)  (source: default)`，只有真接上了才会出现 provider-config 来源。
if ! out=$(run --provider-config "$cfg_proxy" --print-config 2>&1); then
    fail '⑬ 文件里的 proxy: 有值应当照常成功'
fi
want 'proxy = http://127.0.0.1:2334  (source: provider-config)' \
    '⑬ 文件里的 proxy: 没生效（或来源标签不对）'

# --- ⑭ 空串 = 显式直连，且压过继承来的 UYA_AGENT_PROXY ---------------
# 抓的假绿：只在「没别的来源」时才承认文件的空串 —— 那时 env 那条会漏出来，
# 值印成 127.0.0.1:9999、来源印成 env。这里绕过 run()，显式塞 env（照 ⑧/⑪）。
if ! out=$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$fake_home" \
    ALPHA_KEY=alpha-key-1234 UYA_AGENT_PROXY=127.0.0.1:9999 \
    "$BIN_ABS" --no-dsh-config --no-dsh-writeback \
    --agent-home "$fake_home/agent" --provider-config "$cfg_proxy_direct" \
    --print-config 2>&1); then
    fail '⑭ proxy: "" 应当照常成功（退出码非 0）'
fi
want 'proxy = (disabled by provider-config proxy:)' \
    '⑭ 文件的空串没被认成「显式直连」'
want '(source: provider-config)' '⑭ 来源标签不对（env 那条赢了？）'
nowant '9999' '⑭ 继承来的 UYA_AGENT_PROXY 漏出来了（空串没压过 env）'

# --- ⑮ 文件没写 proxy: ⇒ 环境变量照旧生效（⑬⑭ 不是恒真的反例）------
# 抓的假绿：把文件那一档写成了无条件覆盖 —— 文件没意见时却把 env 顶掉，
# 这里会印 (none)。
if ! out=$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$fake_home" \
    ALPHA_KEY=alpha-key-1234 UYA_AGENT_PROXY=127.0.0.1:9999 \
    "$BIN_ABS" --no-dsh-config --no-dsh-writeback \
    --agent-home "$fake_home/agent" --provider-config "$cfg_single" \
    --print-config 2>&1); then
    fail '⑮ 文件没写 proxy: 时应当照常成功'
fi
want 'proxy = 127.0.0.1:9999  (source: env)' \
    '⑮ 文件没写这个键却把 env 顶掉了'

# --- ⑯ --proxy 压过文件里的 proxy: ------------------------------------
# 抓的假绿：文件那一档被写在 CLI 之后 —— 那会印 2334 + provider-config。
if ! out=$(run --provider-config "$cfg_proxy" --proxy 127.0.0.1:7777 \
    --print-config 2>&1); then
    fail '⑯ --proxy 压过文件时应当成功'
fi
want 'proxy = 127.0.0.1:7777  (source: cli)' '⑯ --proxy 没压过文件'
nowant '2334' '⑯ 文件里的代理漏出来了（CLI 没压过它）'

# --- ⑰ --no-proxy 压过文件里的 proxy: ---------------------------------
if ! out=$(run --provider-config "$cfg_proxy" --no-proxy \
    --print-config 2>&1); then
    fail '⑰ --no-proxy 压过文件时应当成功'
fi
want 'proxy = (disabled by --no-proxy)  (source: cli)' \
    '⑰ --no-proxy 没压过文件（或来源标签不对）'

# --- ⑱ 文件里的取值非法 ⇒ 启动期就报错退出 ----------------------------
# 抓的假绿：把文件里的值当成「自己人」跳过校验 —— 只有真走
# agent_setup_proxy 才会在启动期退出并点「来源：--provider-config」。
rc=0
out=$(run --provider-config "$cfg_proxy_bad" --print-config 2>&1) || rc=$?
[ "$rc" -ne 0 ] || fail '⑱ 文件里的 socks5:// 代理应当非 0 退出'
want '只支持 http://' '⑱ 报错没说清只收 http://'
want '来源：--provider-config' '⑱ 报错没点明是文件里的 proxy: 给的'

# --- ⑲ 形状错（proxy: 写成 map）⇒ 报错 --------------------------------
# 抓的假绿：把非标量静默当成「没写」（等于悄悄改成直连），或者直接崩。
# 只断短语「proxy」「字符串」，不锁死整句文案。
rc=0
out=$(run --provider-config "$cfg_proxy_map" --print-config 2>&1) || rc=$?
[ "$rc" -ne 0 ] || fail '⑲ proxy: 写成 map 应当非 0 退出'
want 'proxy' '⑲ 报错没点出是 proxy 这个键'
want '字符串' '⑲ 报错没说清只收字符串'

# --- ⑳ 嵌套形状（llm-pi-ai:）也认**根级** proxy: ----------------------
# 抓的假绿：把查找绑在 providers 的某一种形状上 —— 嵌套那份会找不到，
# 这里印 (none)。
if ! out=$(run --provider-config "$cfg_proxy_nested" --provider alpha \
    --print-config 2>&1); then
    fail '⑳ 嵌套形状 + 根级 proxy: 应当成功'
fi
want 'proxy = http://127.0.0.1:2334  (source: provider-config)' \
    '⑳ 嵌套形状下根级 proxy: 没被认（查找绑到了 providers 形状上）'
want 'provider = alpha' '⑳ 嵌套形状下的供应商选择被带坏了'

# --- 收尾 -------------------------------------------------------------
echo "e2e-provider-config: 通过（cli/env 两档选择、default、唯一供应商、" \
    "非交互报错、不存在的供应商、--model 压过文件、嵌套形状、" \
    "--no-dsh-config、坏文件、provider_config 行、TTY 选号、" \
    "文件根上的 proxy:（生效/空串直连压过 env/被 --proxy 与 " \
    "--no-proxy 压过/值非法/形状错/嵌套形状））"
exit 0
