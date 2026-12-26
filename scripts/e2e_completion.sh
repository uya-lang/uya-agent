#!/usr/bin/env bash
# 用途：shell 补全（`--completion` / `--completion-values`）的离线端到端验收。
# 只跑生成脚本、错误路径与候选清单：不联网、不调模型；所有 fixture 落在
# mktemp -d 里，退出即删；每次调用都用 `env -i` 起干净环境（HOME 也指到临时
# 目录），所以读不到真 HOME 里的 ~/.dsh。
#
# 用例（编号与下面的段落一一对应）：
#   ① bash 脚本 ② zsh 脚本 ③ 未知 shell ④ 缺参数 ⑤ 六组候选集
#   ⑥ 未知 KIND ⑦ providers/models 读 settings.yaml
#   ⑧ 复制品可用（功能烟测全走复制品）⑨ DSH 目录不存在时照样能生成
#   ⑩ 自包含：脚本不嵌仓库路径，回调调用方自己的二进制
#
# 用法：bash scripts/e2e_completion.sh [二进制]
#   默认 build/uya-agent；本脚本只测，不负责构建。
set -euo pipefail

BIN="${1:-build/uya-agent}"
if [ ! -x "$BIN" ]; then
    echo "错误：$BIN 不存在或不可执行（先 make build；本脚本只测）" >&2
    exit 1
fi
# 脚本回调调用方自己的二进制（COMP_WORDS[0]），不嵌仓库路径；BIN_ABS 只给
# 复制品（⑧）用，本身不会进生成脚本。
case "$BIN" in
    /*) BIN_ABS=$BIN ;;
    *) BIN_ABS=$PWD/$BIN ;;
esac

tmp=$(mktemp -d "${TMPDIR:-/tmp}/uya-comp-e2e.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
fake_home=$tmp/home
mkdir -p "$fake_home"

# --- 断言小工具 -------------------------------------------------------
out=''
fail() {
    echo "FAIL: $1" >&2
    if [ -n "$out" ]; then
        printf '%s\n' "$out" >&2
    fi
    exit 1
}

# run <参数…>：干净环境调一次二进制。HOME 指向临时目录，所以 ~/.dsh 与
# ~/.uya-agent 都不会被读到；要换 DSH 根就显式给 --dsh-home。
run() {
    env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$fake_home" "$BIN_ABS" "$@"
}

# need <文件> <子串> <用例标签>：文件里必须出现这个子串。
need() {
    grep -Fq -- "$2" "$1" && return 0
    out=$(head -n 30 "$1")
    fail "$3：输出里没有 [$2]"
}

# --- ① bash 脚本 ------------------------------------------------------
comp_bash=$tmp/comp.bash
if ! run --completion bash >"$comp_bash" 2>"$tmp/err.bash"; then
    out=$(cat "$tmp/err.bash")
    fail '① --completion bash 应当退出 0'
fi
[ -s "$comp_bash" ] || fail '① bash 补全脚本是空的'
need "$comp_bash" 'complete -F _uya_agent uya-agent' '① 没注册补全函数'
need "$comp_bash" '_uya_agent()' '① 没定义 _uya_agent()'
for f in --provider-config --provider --model --dsh-home --permission \
    --completion; do
    need "$comp_bash" "$f" "① 脚本里没有 $f"
done
if ! out=$(bash -n "$comp_bash" 2>&1); then
    fail '① bash -n 语法检查没过'
fi

# --- ② zsh 脚本 -------------------------------------------------------
comp_zsh=$tmp/comp.zsh
if ! run --completion zsh >"$comp_zsh" 2>"$tmp/err.zsh"; then
    out=$(cat "$tmp/err.zsh")
    fail '② --completion zsh 应当退出 0'
fi
if [ "$(head -n 1 "$comp_zsh")" != '#compdef uya-agent' ]; then
    out=$(head -n 3 "$comp_zsh")
    fail '② zsh 脚本第一行必须是 #compdef uya-agent'
fi
need "$comp_zsh" '_uya_agent' '② 脚本里没有 _uya_agent'
need "$comp_zsh" '--provider-config' '② 脚本里没有 --provider-config'
if command -v zsh >/dev/null 2>&1; then
    if ! out=$(zsh -n "$comp_zsh" 2>&1); then
        fail '② zsh -n 语法检查没过'
    fi
else
    echo '跳过：本机没有 zsh，② 的 zsh -n 语法检查未跑'
fi

# --- ③ 未知 shell（fish）----------------------------------------------
rc=0
out=$(run --completion fish 2>&1) || rc=$?
[ "$rc" -ne 0 ] || fail '③ 未知 shell（fish）应当非 0 退出'
[ -n "$out" ] || fail '③ 未知 shell 没输出任何错误信息'
grep -qiE 'error|invalid|unknown|unsupported|usage|错误|不合法|非法|不支持|未知|不认识' \
    <<<"$out" || fail '③ 错误信息里看不出「不认识 fish」'

# --- ④ --completion 缺参数 --------------------------------------------
rc=0
out=$(run --completion 2>&1) || rc=$?
[ "$rc" -ne 0 ] || fail '④ --completion 缺参数应当非 0 退出'

# --- ⑤ 六组候选集（精确比对，排序后 diff）-----------------------------
expect_values() {
    kind=$1
    shift
    if ! run --completion-values "$kind" >"$tmp/raw" 2>"$tmp/err.vals"; then
        out=$(cat "$tmp/err.vals")
        fail "⑤ --completion-values $kind 应当退出 0"
    fi
    LC_ALL=C sort "$tmp/raw" >"$tmp/got"
    printf '%s\n' "$@" | LC_ALL=C sort >"$tmp/exp"
    if ! diff -u "$tmp/exp" "$tmp/got" >"$tmp/diff" 2>&1; then
        out=$(cat "$tmp/diff")
        fail "⑤ --completion-values $kind 的候选集不对"
    fi
}

expect_values shells bash zsh
# P226：apis 多四个取值（正式名 anthropic-messages + 三个简写，
# 与 llm_style_from_name 那张表逐字一致）
expect_values apis openai-completions completions chat \
    openai-responses responses anthropic-messages anthropic \
    claude claude-messages
expect_values permissions read-only workspace-write danger-full-access
expect_values clips auto term x11 helper off
expect_values tls none pin tofu chain
expect_values efforts off minimal low medium high xhigh max

# --- ⑥ 未知 KIND ------------------------------------------------------
rc=0
out=$(run --completion-values nope 2>&1) || rc=$?
[ "$rc" -ne 0 ] || fail '⑥ 未知 KIND（nope）应当非 0 退出'

# --- ⑦ providers / models 从 settings.yaml 来 -------------------------
dsh=$tmp/dsh
mkdir -p "$dsh"
cat >"$dsh/settings.yaml" <<'YAML'
llm-pi-ai:
  providers:
    alpha:
      baseURL: https://alpha.example/v1
      models: [{ id: a-plain }]
    beta:
      models: [{ id: b-one }, { id: b-two }]
YAML

if ! out=$(run --dsh-home "$dsh" --completion-values providers 2>&1); then
    fail '⑦ --completion-values providers 应当退出 0'
fi
if [ "$out" != "$(printf 'alpha\nbeta')" ]; then
    fail '⑦ providers 应当按 settings 顺序输出 alpha、beta 两行'
fi

if ! models=$(run --dsh-home "$dsh" --completion-values models 2>&1); then
    out=$models
    fail '⑦ --completion-values models 应当退出 0'
fi
for m in b-one b-two beta/b-one beta/b-two a-plain alpha/a-plain; do
    if ! grep -Fxq -- "$m" <<<"$models"; then
        out=$models
        fail "⑦ models 里没有 [$m]"
    fi
done

# --- ⑧ 复制品可用：功能烟测全部走复制品 --------------------------------
# 自包含的判据：把二进制拷到别处（$tmp/bin/uya-agent）它照样能用；生成
# 脚本只靠 ${COMP_WORDS[0]} / PATH 找命令，不嵌仓库路径（⑩ 再正面断言）。
mkdir -p "$tmp/bin"
cp -- "$BIN_ABS" "$tmp/bin/uya-agent" && chmod +x "$tmp/bin/uya-agent"
copy=$tmp/bin/uya-agent
comp_copy=$tmp/comp.copy.bash
if ! env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$fake_home" \
    "$copy" --completion bash >"$comp_copy" 2>"$tmp/err.copy"; then
    out=$(cat "$tmp/err.copy")
    fail '⑧ 复制品 --completion bash 应当退出 0'
fi

# 复制品自己的 --completion-values shells：恰好 bash、zsh 两行。
if ! out=$(env -i UYA_AGENT_RSI=0 PATH=/usr/bin:/bin HOME="$fake_home" \
    "$copy" --completion-values shells 2>&1); then
    fail '⑧ 复制品 --completion-values shells 应当退出 0'
fi
[ "$(LC_ALL=C sort <<<"$out")" = "$(printf 'bash\nzsh')" ] \
    || fail '⑧ 复制品 --completion-values shells 应当恰好两行'

# DSH 根的两条读法都指向 ⑦ 那份设置：$DSH_HOME 与缺省 ~/.dsh。
ln -sfn "$dsh" "$fake_home/.dsh"
# 非交互 shell 里 `complete` 可能抱怨，忽略该告警（函数定义成功就够了）。
smoke() {
    env -i UYA_AGENT_RSI=0 PATH="$tmp/bin:/usr/bin:/bin" HOME="$fake_home" \
        DSH_HOME="$dsh" COMP_SCRIPT="$comp_copy" BIN="$copy" \
        bash -c "$1" 2>/dev/null
}

if ! out=$(smoke '
    . "$COMP_SCRIPT" || true
    COMP_WORDS=(uya-agent --prov); COMP_CWORD=1
    _uya_agent || true
    printf "%s\n" "${COMPREPLY[@]}"
'); then
    fail '⑧ 词补全冒烟失败（source 或 _uya_agent 报错）'
fi
grep -Fxq -- '--provider-config' <<<"$out" \
    || fail '⑧ --prov 没有补出 --provider-config'
grep -Fxq -- '--provider' <<<"$out" \
    || fail '⑧ --prov 没有补出 --provider'

if ! out=$(smoke '
    . "$COMP_SCRIPT" || true
    COMP_WORDS=(uya-agent --provider al); COMP_CWORD=2
    _uya_agent || true
    printf "%s\n" "${COMPREPLY[@]}"
'); then
    fail '⑧ 值补全冒烟失败（source 或 _uya_agent 报错）'
fi
grep -Fxq -- 'alpha' <<<"$out" \
    || fail '⑧ --provider al 没有补出 settings 里的 alpha'

# --- ⑨ DSH 目录不存在，--completion 照样能生成 ------------------------
if ! run --dsh-home "$tmp/nope" --completion bash \
    >"$tmp/comp.nodsh" 2>"$tmp/err.nodsh"; then
    out=$(cat "$tmp/err.nodsh")
    fail '⑨ DSH 目录不存在时 --completion bash 仍应退出 0'
fi
[ -s "$tmp/comp.nodsh" ] || fail '⑨ DSH 缺失时生成的脚本是空的'
need "$tmp/comp.nodsh" 'complete -F _uya_agent uya-agent' \
    '⑨ DSH 缺失时脚本没有注册补全函数'

# --- ⑩ 自包含：不嵌仓库路径，回调调用方自己的二进制 --------------------
no_repo_path() {
    for pat in "$PWD" 'scripts/' 'build/uya-agent'; do
        if grep -Fq -- "$pat" "$1"; then
            out=$(grep -nF -- "$pat" "$1" | head -n 5)
            fail "$2：脚本里嵌了 [$pat]"
        fi
    done
}
no_repo_path "$comp_bash" '⑩ bash 脚本'
no_repo_path "$comp_zsh" '⑩ zsh 脚本'
need "$comp_bash" '${COMP_WORDS[0]}' '⑩ bash 脚本没回调 ${COMP_WORDS[0]}'
if ! grep -Fq -- 'words[1]' "$comp_zsh" &&
    ! grep -Fq -- 'command -v uya-agent' "$comp_zsh"; then
    fail '⑩ zsh 脚本没回调 $words[1]（或 command -v uya-agent）'
fi

# --- 收尾 -------------------------------------------------------------
echo "e2e-completion: 通过（bash/zsh 生成与自包含、未知 shell、缺参数、"\
"六组候选集、未知 KIND、providers/models、复制品冒烟、DSH 缺失）"
exit 0
