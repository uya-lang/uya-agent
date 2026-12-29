# uya-agent — an entire coding agent in one 9 MB static binary

Give it one sentence. It reads files, edits them, runs commands, and loops until
the task is done. **One file is the whole thing**: full-screen TUI, browser UI,
kernel sandbox (bwrap), and its own TLS stack — `scp` it to any x86-64 Linux box
and run it. No node, no python, no glibc, no container (`readelf -lW` shows no
`PT_INTERP`, `readelf -dW` shows no `NEEDED`).

![uya-agent finishing a real task: read → edit one line → run → report](docs/tui-demo.png)

```bash
curl -fsSL https://raw.githubusercontent.com/uya-lang/uya-agent/main/install.sh | sh
~/.local/bin/uya-agent --tui-demo     # see the UI first: no network, no API key
~/.local/bin/uya-agent "change the greeting in hello.uya to Hello, uya!"
```

`install.sh` does exactly three things: pick an architecture, download that one
binary, `chmod` it. It writes no config and never touches `PATH`.

**By the way, it is written in a language hardly anyone has heard of.** All
code under `src/` is [Uya](https://github.com/uya-lang/uya) source (counts:
`git ls-files`), with zero `@c_import`. The only C is a few hundred lines
under `src/cshim/` — a Windows console bridge (`make windows`) plus C prototype
headers for GCC 14+. **The Linux build has no C logic written by this project.**

| What you want | Where |
|---|---|
| Install, run, every flag and slash command | [README.md](README.md) §1–§2 (Chinese) |
| **Why it is built this way**: layers, invariants, trade-offs | [DESIGN.md](DESIGN.md) (Chinese) |
| Conventions for changing the code | [CODING.md](CODING.md) (Chinese) |

---

## 0. Why it fits in one file

| | |
|---|---|
| **9 MB, statically linked** | one file, no `PT_INTERP`, no `NEEDED` |
| **Self-contained toolchain** | `uya/` ships the compiler and its stdlib (size varies — `du -sh uya/`); `make build` needs nothing pre-installed |
| **Zero external runtime** | No xterm.js, no CDN, no zlib — the browser terminal emulator and the JPEG encoder are both written here |
| **Provably offline** | offline assertions, `make e2e-*` targets, a built-in mock LLM: `make selftest` never touches the network |

> **State the size the release actually ships — never one lone number**:
> the asset ships stripped from v1.3.1 on (the pipeline runs strip). The
> current release is v1.4.0; its GitHub Release asset will be updated
> from measurement after publish. The previous v1.3.2 GitHub Release
> asset `uya-agent-linux-x86_64` is 10,085,584 bytes (10.09 MB,
> 2026-12-27); a local `make build STATIC=1` + `strip --strip-all`
> measures 8,416,064 bytes (8.42 MB), and a local unstripped build is
> 9,315,664 bytes (9.32 MB), still runnable on a machine with no
> compiler. The older v1.3.0 asset shipped unstripped at 10,580,944 bytes
> (10.58 MB); the published size drifts with the runner toolchain.

**The constraint chain** — not showing off, just three constraints pushing
downhill:

1. **No general-purpose libc facilities** → TLS, both OpenAI wire protocols,
   SSE, YAML, diff and markdown are all implemented here (`src/net/` 9.8k
   lines, `src/diff/` 2.2k lines).
2. **xterm.js is not an option** — it means either a CDN (which kills the
   offline test suite) or vendoring hundreds of KB of minified JS (which
   collides with "pure Uya"). So **the terminal emulator for the browser UI
   lives on the server** (`src/web/ttyemu.uya`).
3. **No zlib** → image downscaling is hand-written, and PNG/GIF/WebP can only
   be rejected, never silently corrupted.

## 1. Build and run

Three ways, easiest first:

1. **The release binary** (recommended): the `curl` above.
2. **Docker**: `docker build -t uya-agent . && docker run -it --rm uya-agent`.
   The image is `FROM scratch` plus that one binary — see `Dockerfile`.
3. **From source**: the repository ships its own compiler, so `make build`
   works with no pre-installed Uya and no network:

```bash
git clone https://github.com/uya-lang/uya-agent.git && cd uya-agent
make build          # produces build/uya-agent, statically linked
make install        # installs to ~/.local/bin/uya-agent (override with BINDIR=)
make selftest-fast  # 20 domains, one round each, ~10 s of test time
make selftest       # the full offline suite
```

The full `--selftest` takes about two minutes, and that is not slack: the
clipboard round waits on a real clipboard probe timeout. It must be run from
the repository root, because it uses the fixtures under `testdata/` and the
scratch directories under `build/`. To verify that the binary itself runs on a
given machine, use `--tui-demo` instead: one screen of plain text, a few
milliseconds, zero dependencies.

```bash
./build/uya-agent "task..."  # one-shot (RSI off by default)
./build/uya-agent            # REPL (blank line / exit / Ctrl-D to quit)
./build/uya-agent --selftest # offline end-to-end suite
./build/uya-agent --probe    # transport probe (expects HTTP 401)
./build/uya-agent --help
```

### 1.1 Interface

* **Full-screen TUI**, written in pure Uya: persistent status area, a live
  reasoning line, stats (`ctx` / `cpu` / memory), task blocks, a `/diff`
  overlay, markdown rendering, overlay full-screen, and terminal titles. Text
  that does not fit **scrolls** rather than being cut.
* **Browser UI** (`--web`): a tab per session showing **that session's real
  TTY**, with a `+` to create one. The page has zero external dependencies —
  no xterm.js, no CDN; the terminal emulator runs server-side.
* **Four session modes, cycled with `tab`**: monitor → chat → build → plan →
  monitor (monitor is the worker-supervision mode: same permissions as
  build, but code files are not writable — see DESIGN §9.1). A new session
  starts in **monitor**; RSI is off by default everywhere (opt in with
  `--rsi` / `UYA_AGENT_RSI=1` / `/rsi on`). Explicit `--plan` / `--chat` /
  `--build` / `--monitor` are still honoured, `/plan` / `/chat` / `/monitor`
  switch too, and explicit `--rsi` forces build over any mode flag. **The
  mode follows the session** across `--resume` / `--continue` / `/resume`
  (P146); an explicit start flag still wins.
* **Scrolling mode** (`--no-tui`) falls back to a plain-text transcript, for
  pipes and CI.

### 1.2 Capabilities

* **Protocols**: streaming SSE, a strict tool protocol, and three wire
  protocols — `openai-responses` (default), `openai-completions`, and
  `anthropic-messages` (Claude; aliases `anthropic` / `claude` /
  `claude-messages`) — with `--no-stream` and `--compat-fold` fallbacks.
  All three entries work for the third one too:
  `--api=anthropic`, `UYA_AGENT_API=anthropic-messages`, and a provider's
  `api: anthropic-messages` in `settings.yaml`. It is an **explicit**
  protocol: it never takes part in the one-shot "try `/responses` first,
  fall back to `chat/completions` on 404" negotiation, its endpoint is
  `{base}/messages`, credentials come from `ANTHROPIC_API_KEY` →
  `ANTHROPIC_AUTH_TOKEN`, and `https://api.anthropic.com/v1` is only used
  as the default when nobody gave a base URL. See DESIGN §4.8.
* **DSH interop**: reads `~/.dsh` directly (zero-config against a real
  gateway), uses DSH's original tool names, honours the read-before-write
  observation policy, and can import DSH's own sessions, including zstd.
* **Sessions**: on disk and resumable (`--continue` / `--resume` /
  `/sessions`), with pruning and automatic compaction. The **session mode**
  (build / plan / chat / monitor) is restored together with the transcript.
  Resuming an empty session (opened but never prompted) keeps the same id.
  `/sessions` lists the
  current project by default (session worktrees are folded back to the main
  repository); `ctrl+s` in the picker (or `/sessions all`) widens it to every
  workspace (`--list-sessions-all` on the CLI). The picker only lists titled
  sessions; a never-named monitor session (the default start mode)
  still gets one automatic title, so it cannot stay invisible. Worker
  (subagent) sessions (`delegationDepth > 0`) are never listed;
  `--resume <id>` still opens them.
* **Delegation**: subagents, `ralph` loops, `/watch` live following, and
  `workflow` (orchestration from a `.ush` script). Up to 20 workers may run
  in parallel; monitor asks for independent tasks to be dispatched in
  parallel (at most 20 workers). The transcript area is tabbed: the `main`
  transcript plus one tab per subagent, rendering the same content as
  `/watch` (each tab owns its `Watch` and scroll position; a hidden tab is
  caught up only when you switch to it). Switch with `ctrl+b`, a mouse click
  on the tab bar, or `/tab` (list / next / prev / main / sub-N / close
  N|done); click the `×` at the end of a tab to close that tab directly
  (`main` has none; closing a `tty-N` kills its process group). A subagent
  that reaches a terminal state (or whose slot is reclaimed) **auto-closes
  its log-level tab on the next 1 Hz reconcile** — one tick is kept so the
  ✓/✗/■ and the end marker are visible; use `/watch sub-N` to review a
  finished worker. With zero subagents the tab bar takes no rows at all.
  A subagent tab shows `sub-N: <title>` (P168; bare `sub-N` when there is no
  title), while the window list and `/tab` list keep the two-part
  `canonical-name title` form.
  Inside the `/watch` overlay the mouse wheel / `↑↓` / `pgup/pgdn` scroll
  the body (P164): scrolling up pauses follow, and reaching the bottom (or
  `f` / `End`) resumes tail-following.
  A bare `Esc` in a worker's TUI is passed through verbatim (P163, revoking
  P160's view-key rule): it stops the current turn, and the interrupted
  worker **does not exit** — type a line (e.g. "继续") and it resumes in the
  same history. Leave the worker view with `Ctrl+B n/p`, the tab bar, or
  `/tab main`; `Esc` sequences and user `tty-N` shells still keep the raw byte.
  Inside a worker's pane the mouse wheel is passed through verbatim too
  (P167), so the worker's own TUI scrolls its own transcript (5 lines per
  notch, all the way to the first line); user `tty-N` shells do not get it
  (they never enabled mouse reporting, so it would be garbage input).
* **RSI self-improvement** (**off by default everywhere**; opt in with
  `--rsi` / `UYA_AGENT_RSI=1` / `/rsi on`, opt out with `--no-rsi` /
  `UYA_AGENT_RSI=0` / `/rsi off`): an evaluation-gated loop that edits this
  repository itself, runs a gate, commits passing candidates, stashes
  failing ones, records a ledger, and iterates to a round budget.
  Interactive sessions arm at startup when RSI is on and the idle driver
  advances one gated round per idle while armed and in build or monitor
  mode (monitor dispatches a shared-workspace worker); headless one-shot
  tasks continue into the loop after the initial task. See
  [docs/rsi-design.md](docs/rsi-design.md).
* **Safety**: three permission tiers plus a bwrap kernel sandbox; Git worktree
  sessions (execute → merge → delete, with leftover reclamation).
* **Project memory**: remembers across sessions how a project is built, where
  the key files are, and what was still red last time. Stored as append-only
  shards keyed by normalised repository root, injected as a single user
  message at session start so the prompt prefix cache survives.
* **Images and clipboard**: image attachments (`/image`, `ctrl+v`, `/paste`)
  through a clipboard client written in pure Uya over X11; `/image clear`
  drops the ones not sent yet (the content-addressed bytes stay on disk).
* **Screen recording**: `/mp4 <prompt>` runs one real session in a child TUI
  (own PTY, own agent home), replays its byte stream on the session's own
  timeline (`--fps`, 12 by default) as one self-contained SVG per frame, and
  pipes the frames through `ffmpeg`/librsvg into an H.264 mp4. No X server, no
  screen grabber, no font setup; `esc` aborts without leaving a half-written
  file. The child flags the end of its turn in the frame stream, so a recording
  stops when the session does instead of running to `--max`.

### 1.3 Known limits worth reading up front

* The browser UI has **no authentication and no HTTPS**; it binds
  `127.0.0.1` by default, and binding a non-loopback address is an explicit,
  warned-about decision.
* The browser terminal emulator is a whitelist implementation: it understands
  exactly the sequences this TUI emits, not the full VT100 repertoire.
* Markdown rendering covers a practical subset — no syntax highlighting, no
  reference links, no HTML blocks, no footnotes.
* Linux and Windows only. There is no macOS build.

The exhaustive list, with the reason for every item, is in
[README.md §7](README.md) (Chinese).

### 1.4 RSI self-improvement mode

RSI (Recursive Self-Improvement) turns uya-agent into an evaluation-gated
self-improvement loop: the model makes one small verifiable improvement per
round (following AGENTS.md / CODING.md), the driver runs the gate after the
turn ends, and a passing candidate is committed
(`rsi: round N - <hypothesis>`) while a failing candidate is
`git stash push -u`d (never hard-reset). Every round appends to
`ledger.jsonl`, and the loop stops once `round >= maxRounds`. Details:
[docs/rsi-design.md](docs/rsi-design.md).

**Off by default everywhere**: with no explicit switch, `cfg.rsi` is off
(`--print-config`: `rsi = off  (source: default)`), in every workspace —
including the uya-agent source repo itself. Startup does not auto-arm,
does not write `.uya-agent/rsi/state.json`, does not dispatch RSI rounds,
and `/rsi status` shows `[rsi] status: off` plus a note:
`note = RSI is off by default; enable via --rsi / UYA_AGENT_RSI=1 / /rsi on`

Explicit opt-in works in any workspace: `--rsi` (`source: cli`, forces
build mode and the headless loop when given a task), `UYA_AGENT_RSI=1`
(`source: env`, default start still monitor), and `/rsi on` (sets
`cfg.rsi` and `src=3`). Explicit opt-out: `--no-rsi`, `UYA_AGENT_RSI=0`,
`/rsi off`. Workers running make RSI yield; subagents never inherit RSI;
no push.

CLI / env:

* `--rsi` — explicit opt-in in any workspace: forces build mode (winning
  over `--plan` / `--chat` / `--monitor`) and runs the headless loop when
  given a task; model credentials are required.
* `--no-rsi` / `UYA_AGENT_RSI=0` — explicit opt-out; default start mode
  stays **monitor**. CLI wins over env.
* `UYA_AGENT_RSI=1` (or any non-empty value other than `0`) enables RSI
  in any workspace; the default start mode stays **monitor**. CLI wins.
* `--rsi-max N` / `UYA_AGENT_RSI_MAX` — max rounds, default 20, cap 500.
* `--rsi-gate CMD` / `UYA_AGENT_RSI_GATE` — per-round gate, default
  `make lint-size && make selftest-fast`; gate stdout may print
  `RSI_SCORE=<integer>` (higher is better; a passing gate whose score drops
  below `bestScore` is rejected as `score-regressed`).
* `--print-config` shows `rsi = off  (source: default)` by default in any
  workspace, plus `rsi_max = 20  (source: default)`, `rsi_gate = (default)`.
* `make rsi` passes `--rsi` explicitly (CLI overrides the env the other
  recipes pin); variables `RSI_MAX`, `RSI_GATE` optional, `RSI_TASK`.
* **Test isolation**: `make` recipes export `UYA_AGENT_RSI=0` (blocking
  any inherited opt-in) for deterministic offline tests and snapshots;
  `make e2e-rsi` covers default off at the repo root, in a non-source
  fixture, and in a source-like fixture, plus explicit on/off legs. To
  check the default by hand, run outside make or run
  `env -u UYA_AGENT_RSI uya-agent --print-config`.
* `make rsi-selftest` and `make e2e-rsi` are the focused checks.

Slash command: `/rsi [status|on|off|pause|resume|run]` — `/rsi` or
`/rsi status` shows state; `on` / `resume` / `run` re-arms (switches to
build from plan / chat, keeps monitor in monitor); `off` / `pause`
disarms and pauses; unknown arguments print usage. When RSI is off,
`status` shows `[rsi] status: off` and the default-off note, and
`/rsi on` turns it on. `ESC` during an RSI turn pauses (disarms); the
next `--rsi` or `/rsi on` resumes. `/new` and `--resume` do not
auto-resume an older paused run; state stays on disk.

State lives under `<root>/.uya-agent/rsi/` (the main worktree root for
linked worktrees, else the workspace) and is not created while RSI is
off: `state.json`, `ledger.jsonl`, `backlog.md`, `hypothesis.txt`,
`last_failure.txt`.

Safety: changes stay in the session worktree when worktree mode is on;
only passing candidates are committed; failing candidates are stashed (not
hard-reset); the gate runs only after the model ends its turn; RSI
requires build or monitor mode (monitor dispatches a shared-workspace
worker) and yields if you tab to plan/chat or while a worker is running;
subagents never inherit RSI; no push. Known MVP limits: RSI is off by
default everywhere; once explicitly enabled, gated rounds can edit the
repo on their own at idle — use `--no-rsi` / `UYA_AGENT_RSI=0` (or
`/rsi off` / `/rsi pause`) when that is not what you want; one active RSI
loop per repo (no cross-process lock), the gate itself is trusted, scores
are compared only when the gate emits `RSI_SCORE=`, and headless RSI needs
configured API credentials.

## 2. Testing

```bash
make check          # lex / parse / type check
make link-audit     # assert the binary really is static
make selftest-fast  # 20 domains, one round each, ~10 s of test time
make selftest       # the full suite: offline, no API key, no network
make doc-audit      # no merge-conflict markers anywhere
make codegen-audit  # assert the codegen never casts slice headers to pointers
make lint-size      # the three hard limits, on this diff only
make rsi            # headless RSI loop (explicit --rsi; RSI_MAX=20)
make rsi-selftest   # RSI self-test only
make e2e-rsi        # RSI e2e (default off everywhere / explicit on/off)
make shot           # regenerate docs/tui-demo.svg + .png
```

Every one of these runs offline. The suite uses a mock LLM that speaks both
wire protocols and asserts on the request bodies it receives — so "it works"
means the wire format is right, not that a model happened to agree. The
test and snapshot recipes also export `UYA_AGENT_RSI=0` (blocking any
inherited opt-in), so the loop cannot edit the repository during them;
`make rsi` re-enables it by passing `--rsi` on the command line, which
beats that env. RSI is off by default everywhere, including the uya-agent
source repository; explicit opt-in still works in any workspace.

## 3. License

MIT — see [LICENSE](LICENSE). No third-party code is vendored: the build uses
the Uya compiler and its standard library (also MIT), and the runtime talks to
Linux syscalls and libc directly.
