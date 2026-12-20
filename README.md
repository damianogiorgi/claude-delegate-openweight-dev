# claude-delegate-openweight-dev

Keep **Claude Code (Opus)** as the orchestrator — reading the tree, planning, inspecting `git diff`, running tests and linters — and send the actual code edits to an **open-weight model** served on an Anthropic-compatible `POST /v1/messages` endpoint.

The worker is a nested, isolated `claude -p` process pointed at that endpoint (vLLM, or any local server that speaks the same API, such as a suitably configured Ollama or llama.cpp stack). There is **no LiteLLM, Bifrost, or other gateway** in the path. The orchestrator session stays on your Claude Pro/Max login. The worker never silently falls back to Anthropic tokens.

## Install with Claude Code (Agent-Friendly Setup)

This repository is meant to be installable by Claude Code itself. Point an assistant at `https://github.com/damianogiorgi/claude-delegate-openweight-dev`, or open `claude` inside a local clone, and follow the steps below.

### Steps an AI assistant should follow

1. Clone the repository to a durable local path, unless a checkout already exists:

   ```bash
   git clone https://github.com/damianogiorgi/claude-delegate-openweight-dev.git \
     "${CLAUDE_DELEGATE_OPENWEIGHT_ROOT:-$HOME/.local/share/claude-delegate-openweight-dev}"
   ```

   A user-chosen path is fine. Do not clone into a temporary directory that will disappear.

2. In that checkout, install dependencies and the user-level skill:

   ```bash
   uv sync
   ./install-skill.sh
   ```

   `./install-skill.sh` symlinks `skills/setup-openweight-delegate` into `~/.claude/skills/setup-openweight-delegate` (override with `CLAUDE_SKILLS_DIR`) and records the checkout path so `/setup-openweight-delegate` can find the MCP server later. Use `./install-skill.sh --copy` to copy instead of symlink, or `./install-skill.sh --uninstall` to remove the skill.

3. If the user is already inside a **target project** directory, immediately follow [`skills/setup-openweight-delegate/SKILL.md`](skills/setup-openweight-delegate/SKILL.md) for that project. That skill creates or safely merges:
   - `.mcp.json`
   - `.claude/settings.local.json`
   - `CLAUDE.md` (delimited append; never overwrite existing instructions)
   - `.git/info/exclude` when the target is a git repository

   From a restarted Claude Code session in the target project, the same flow is `/setup-openweight-delegate`. Optional arguments: checkout path, base URL (default `http://127.0.0.1:8000`), served model name (default `qwen4`). Before writing `.mcp.json`, the skill curls `<base_url>/v1/models` (`NO_PROXY=localhost,127.0.0.1`, `--max-time 5`) and lists each served model `id` plus `max_model_len` when present. One discovered model can be proposed as the default; multiple models require a user pick; an unreachable endpoint warns and falls back to a manual model name without aborting setup.

4. Always finish by telling the user: **Claude Code only reads `.mcp.json` and `.claude/settings.local.json` at session startup.** They must **exit and restart `claude` in the target project directory** so the delegation MCP server and the `Edit` / `Write` / `Agent` deny rules become active. After the restart, run `delegate_health` as the first check.

If Claude Code is opened inside this clone, the root [`CLAUDE.md`](CLAUDE.md) repeats these install, test, and target-project setup instructions.

### Copy-paste prompt

Paste this into Claude Code to run the whole flow:

```text
Install and set up https://github.com/damianogiorgi/claude-delegate-openweight-dev for my project. Clone it to ~/.local/share/claude-delegate-openweight-dev if it is not already present, run uv sync, then run ./install-skill.sh so /setup-openweight-delegate is installed in ~/.claude/skills/. If I am already inside a target project directory, immediately follow skills/setup-openweight-delegate/SKILL.md to configure .mcp.json, .claude/settings.local.json, CLAUDE.md, and .git/info/exclude for that project. Before writing .mcp.json, curl the open-weight /v1/models endpoint, list the served model ids, and let me pick when more than one model is available. When finished, tell me to exit and restart claude in the target project directory because Claude Code only reads those files at session startup, then run delegate_health.
```

## Why this exists

Opus is strong at planning and review. Open-weight models such as `Qwen/Qwen4-35B-A3B-FP8` are strong enough to implement a bounded brief, and they can run on hardware you control. Mixing those roles only works if:

1. The Pro/Max orchestrator keeps using Anthropic. Rewriting the parent session to a custom `ANTHROPIC_BASE_URL` would take you off the subscription path.
2. The implementation worker is a **separate** Claude Code process whose environment is rewritten so every model alias resolves to the open-weight served name.
3. Failures stay failures. A closed SSH tunnel, a stopped EC2 instance, or a non-zero worker exit must not cause a retry against Anthropic, and must not cause Opus to quietly edit files itself.

This repository is a small MCP server plus drop-in Claude Code templates that enforce that split.

## Architecture

```mermaid
flowchart LR
    Opus["Claude Code (Opus)<br/>Pro/Max orchestrator"]
    MCP["MCP Server<br/>delegate_health / delegate_implement"]
    Worker["Isolated claude -p worker<br/>open-weight env"]
    Tunnel["SSH tunnel or Tailscale"]
    VLLM["vLLM /v1/messages<br/>Qwen4 on g6e.2xlarge"]

    Opus -->|"stdio MCP"| MCP
    MCP -->|"spawn, stripped env"| Worker
    Worker -->|"ANTHROPIC_BASE_URL"| Tunnel
    Tunnel --> VLLM
    Opus -->|"git diff, tests, lint"| Opus
```

Flow:

1. Opus reads the repository and writes a plan.
2. Opus calls `delegate_health()` (three-level preflight: models, text round-trip, tool-use round-trip).
3. Opus calls `delegate_implement(...)` with a bounded brief.
4. The MCP server starts `claude -p` in a dedicated `CLAUDE_CONFIG_DIR`, with Anthropic credentials removed, nested-session guards removed, and every Claude model alias pinned to `DELEGATE_MODEL`.
5. The worker talks only to the open-weight `/v1/messages` endpoint.
6. Opus inspects the real `git diff`, runs tests and linters, and on review-fix rounds resumes the same worker `session_id`.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- Claude Code CLI (`claude`) on `PATH` for both the orchestrator and the worker
- Claude Code **v2.1.257+** is required for `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1`
- Claude Code **v2.1.259+** is required for `--permission-prompts none` (the default `DELEGATE_PERMISSION_PROMPTS=auto` detects the installed version and skips the flag on older CLIs)
- An Anthropic-compatible server that exposes:
  - `GET /v1/models`
  - `POST /v1/messages` (including tool use)
- For the reference GPU setup: AWS `g6e.2xlarge` (NVIDIA L40S) running vLLM, reached over an SSH tunnel or Tailscale

## Quickstart

Clone this repository, then install it:

```bash
git clone https://github.com/damianogiorgi/claude-delegate-openweight-dev.git
cd claude-delegate-openweight-dev
uv sync
uv run pytest
```

Confirm the MCP server imports and registers its tools:

```bash
uv run python -c "from claude_delegate_openweight.server import registered_tool_names; print(registered_tool_names())"
```

Start the open-weight backend (see the EC2 guide below, or a local server) so that `http://127.0.0.1:8000/v1/models` responds.

Install the user-level skill once per machine:

```bash
./install-skill.sh
```

Then, in the **project you want Opus to work on**, start Claude Code and run:

```text
/setup-openweight-delegate
```

The skill locates this checkout, probes `<base_url>/v1/models` to list served models, then writes or safely merges `.mcp.json`, `.claude/settings.local.json`, and `CLAUDE.md`, and keeps those local files out of the target repo's `git status` via `.git/info/exclude`. Optional arguments: `/setup-openweight-delegate /absolute/path/to/claude-delegate-openweight-dev http://127.0.0.1:8000 qwen4`. If the endpoint is down, setup still continues after a warning and a manual model choice (default `qwen4`).

**Claude Code only reads `.mcp.json` and `.claude/settings.local.json` at session startup.** After `/setup-openweight-delegate` finishes, exit and restart `claude` in the target project, approve the project MCP server if prompted, then run `delegate_health`. With the hard guardrail in place, Opus cannot `Edit` or `Write` files itself and cannot spawn `Agent` subagents to bypass delegation.

Manual template copy remains available if you prefer not to use the skill:

```bash
# from the target project root
cp /absolute/path/to/claude-delegate-openweight-dev/templates/.mcp.json .mcp.json
cp /absolute/path/to/claude-delegate-openweight-dev/templates/CLAUDE.md CLAUDE.md
cp /absolute/path/to/claude-delegate-openweight-dev/templates/.gitignore .gitignore
mkdir -p .claude
cp /absolute/path/to/claude-delegate-openweight-dev/templates/.claude/settings.local.json .claude/settings.local.json
```

If the target project already has a `.gitignore`, append the `.delegate/` line from the template instead of overwriting the file. That directory holds the isolated worker home, session transcripts, and JSONL run metrics.

If you copied `.mcp.json` by hand, edit it and replace `/absolute/path/to/claude-delegate-openweight-dev` with the real clone path on that machine. Leave `DELEGATE_BASE_URL` at `http://127.0.0.1:8000` when you use the SSH tunnel described below. Restart Claude Code after copying the templates, then run `delegate_health`.

Optional: run the server by hand (stdio; it will wait for an MCP host):

```bash
uv run claude-delegate-openweight
```

## MCP tools

### `delegate_health(quick=False)`

Runs a structured preflight and returns `status` of `pass`, `warn`, or `fail`:

1. **Level 1 — models.** `GET {DELEGATE_BASE_URL}/v1/models`. Confirms the backend is reachable, reports latency and HTTP status, checks that `DELEGATE_MODEL` is listed, and inspects `max_model_len` when the server exposes it. If `max_model_len < 65536`, the result is a warning: Claude Code worker sessions often need a larger window.
2. **Level 2 — text round-trip.** `POST {DELEGATE_BASE_URL}/v1/messages` asking the model to reply `PONG`. Skipped when `quick=true`.
3. **Level 3 — tool use.** `POST /v1/messages` with a dummy `get_weather` tool. Passes only when the response contains a `tool_use` block. This catches a vLLM server that is missing `--enable-auto-tool-choice` / `--tool-call-parser`. Skipped when `quick=true`.

Use `delegate_health(quick=true)` for a fast metadata-only check. The default full preflight is the one to run before the first implementation of a session.

If the backend is unreachable, the tool fails immediately with an actionable error (tunnel closed, instance stopped, local server down). It does not fall back to Anthropic. A `warn` result still returns successfully so the orchestrator can decide whether the task fits the reported context window.

### `delegate_implement(task, target_files=None, working_dir=None, max_turns=None, resume_session_id=None)`

Runs an isolated headless worker:

```text
claude -p <brief> --model <DELEGATE_MODEL> --allowedTools <DELEGATE_ALLOWED_TOOLS> \
  --permission-mode acceptEdits --settings <worker-settings.json> \
  --setting-sources user --strict-mcp-config --bare --output-format json
```

On Claude Code v2.1.259+, the default configuration also passes `--permission-prompts none` so unanswered headless prompts are denied instead of hanging. Pass `resume_session_id` with the `session_id` from a previous result to continue that worker session (`--resume`).

The tool returns JSON with stdout, stderr, parsed `result`, `session_id`, exit code, elapsed seconds, timeout flag, token usage when Claude Code reports it, and (inside a git repository) `git diff --stat` plus untracked files. A timeout or non-zero exit is returned as `ok: false`. The server never retries the same task against Anthropic.

### Session resume workflow

1. First `delegate_implement` call starts a new worker session and returns `session_id`.
2. Opus reviews `git diff` and test output.
3. If fixes are needed, the next brief is sent with `resume_session_id=<session_id>`. The worker keeps its prior context, and vLLM prefix caching can reuse the shared prompt prefix.
4. Omit `resume_session_id` only when starting a genuinely new task or when the previous session is unusable.

Resume requires the same working directory and the same dedicated `CLAUDE_CONFIG_DIR` (default `.delegate/worker-home` under the target project).

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `DELEGATE_BASE_URL` | `http://127.0.0.1:8000` | Origin of the open-weight server. Do **not** append `/v1`; Claude Code adds `/v1/messages` itself. Copied into the worker as `ANTHROPIC_BASE_URL`. |
| `DELEGATE_MODEL` | `qwen4` | Served model name. Passed as `--model` and written to `ANTHROPIC_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `ANTHROPIC_DEFAULT_FABLE_MODEL`, and `CLAUDE_CODE_SUBAGENT_MODEL`. Must match `--served-model-name` (no slash). |
| `DELEGATE_AUTH_TOKEN` | `dummy` | Copied into the worker as `ANTHROPIC_AUTH_TOKEN`. vLLM accepts a dummy value unless you configured real auth. |
| `DELEGATE_ALLOWED_TOOLS` | `Read,Edit,Write,Glob,Grep,Bash` | Passed to `claude -p --allowedTools`. |
| `DELEGATE_TIMEOUT_SECONDS` | `300` | Wall-clock limit for one worker run. On expiry the process is killed. |
| `DELEGATE_MAX_TURNS` | unset | Optional default for `--max-turns`. A `max_turns` argument on the tool overrides this. |
| `DELEGATE_CLAUDE_BIN` | `claude` | Claude Code executable name or path. |
| `DELEGATE_PERMISSION_MODE` | `acceptEdits` | Worker `--permission-mode`. Do **not** set `auto`: auto mode relies on Anthropic's server-side classifier, which an isolated open-weight worker cannot reach. The server rejects `auto`. |
| `DELEGATE_PERMISSION_PROMPTS` | `auto` | Controls `--permission-prompts`. `auto` adds `none` only on Claude Code v2.1.259+. `none` or `host` always pass the flag (requires v2.1.259+). `off` never passes the flag. |
| `DELEGATE_CLAUDE_CONFIG_DIR` | `.delegate/worker-home` | Dedicated worker `CLAUDE_CONFIG_DIR`. Relative paths are resolved against the worker `working_dir`. Created automatically. Keeps the worker away from `~/.claude` (claude.ai login, user skills, user MCPs, user memory). |
| `DELEGATE_WORKER_SETTINGS` | packaged `worker_settings.json` | Path passed to `claude -p --settings`. The default file denies dangerous git mutations, `WebFetch`, and `WebSearch`, while allowing normal read/edit/test tools under `acceptEdits`. |
| `DELEGATE_MAX_CONTEXT_TOKENS` | unset | When set, copied to the worker as `CLAUDE_CODE_MAX_CONTEXT_TOKENS`. |
| `DELEGATE_METRICS_FILE` | `.delegate/runs.jsonl` | JSONL metrics path, resolved against `working_dir` when relative. Set to `off` to disable logging. |
| `DELEGATE_HEALTH_TIMEOUT_SECONDS` | `5` | Timeout for `GET /v1/models`. |
| `DELEGATE_HEALTH_PROBE_TIMEOUT_SECONDS` | `30` | Timeout for the level-2 and level-3 `POST /v1/messages` probes. |

The parent orchestrator environment is left unchanged. Isolation applies only to the worker subprocess.

## Anti-fallback design

Two independent layers keep implementation on the open-weight path.

### Layer 1 — orchestrator guardrails

**Soft guardrail.** `templates/CLAUDE.md` tells Opus to read and plan, call `delegate_health()`, send bounded briefs to `delegate_implement`, inspect the real `git diff`, and run tests and linters. It also forbids silent fallback: if the delegate fails, Opus must report the failure rather than edit files itself.

**Hard guardrail.** `templates/.claude/settings.local.json` sets:

```json
{
  "permissions": {
    "deny": ["Edit", "Write", "Agent"]
  }
}
```

Claude Code will refuse orchestrator `Edit`, `Write`, and `Agent` calls. Denying `Agent` stops Opus from spawning internal Claude cloud subagents to bypass delegation. Opus can still `Read`, `Glob`, `Grep`, and `Bash` (so it can run tests and `git diff`). Implementation has to go through the worker, which is a different process. The worker is started with `--setting-sources user`, `--bare`, and `--strict-mcp-config` so it does not inherit the orchestrator's project deny list, `CLAUDE.md`, or `.mcp.json`.

Copy `settings.local.json` only in projects where you want that lock. Keep it out of commits if your team treats local Claude settings as private; the template in this repository is the source of truth.

### Layer 2 — isolated worker environment

The MCP server copies the parent environment and then, **for the worker only**:

| Action | Why |
| --- | --- |
| Strip `ANTHROPIC_API_KEY` | Avoids Claude Code's `Auth conflict` warning and accidental Anthropic API billing. |
| Strip `CLAUDE_CODE_OAUTH_TOKEN` | The worker must not reuse the user's claude.ai OAuth login. |
| Strip `CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT` (and related nested-session guards) | Nested `claude -p` can start cleanly from an MCP server that Claude Code itself launched. |
| Set `CLAUDE_CONFIG_DIR` to a dedicated worker home | The worker never reads `~/.claude`: no user login, skills, MCPs, or memory. |
| Set `ANTHROPIC_BASE_URL` = `DELEGATE_BASE_URL` | Worker traffic goes to vLLM / the local server, not `api.anthropic.com`. |
| Set `ANTHROPIC_AUTH_TOKEN` = `DELEGATE_AUTH_TOKEN` | Satisfies Claude Code's custom-endpoint auth without an Anthropic key. |
| Set `ANTHROPIC_MODEL` and every `ANTHROPIC_DEFAULT_*_MODEL` alias, including Fable, to `DELEGATE_MODEL` | Internal sub-calls that resolve `opus` / `sonnet` / `haiku` / `fable` stay on the open-weight model. |
| Set `CLAUDE_CODE_SUBAGENT_MODEL` = `DELEGATE_MODEL` and `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` | Any worker subagent is forced onto the open-weight model (Claude Code v2.1.257+). |
| Set `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1` and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` | Avoids beta headers and phone-home traffic that a local OpenAI/Anthropic-compatible server may reject. |
| Ensure `localhost` and `127.0.0.1` are in `NO_PROXY` / `no_proxy` | Loopback traffic to a local vLLM or SSH tunnel is not sent through an HTTP proxy. Existing entries are preserved. |
| Pass `--model <DELEGATE_MODEL>` | The worker session itself starts on the served name. |
| Pass `--settings` with the worker deny list | Blocks `git commit` / `push` / `reset` / `checkout` / `switch` / `rebase` / `stash`, plus `WebFetch` and `WebSearch`. |

On timeout or error the process is killed or returned as a failure. There is no second attempt with Anthropic credentials restored.

This split is what keeps the setup compatible with Claude Pro/Max: the interactive Opus session continues to authenticate as usual, while only the nested worker uses the custom base URL.

## AWS EC2 `g6e.2xlarge` + vLLM (Qwen4)

Reference implementation target:

- Model: `Qwen/Qwen4-35B-A3B-FP8`
- Instance: `g6e.2xlarge` — 1× NVIDIA L40S (48 GB VRAM, Ada Lovelace SM89), 8 vCPUs, **64 GiB RAM**
- Image: `vllm/vllm-openai:qwen4`
- Bind: host loopback only (`127.0.0.1:8000`)

### Why `g6e.2xlarge` rather than `g6e.xlarge`

Both sizes have the same L40S GPU. The FP8 checkpoint keeps a **20.5 GB PLE N-gram table in host RAM**, plus the OS, Docker, and vLLM runtime. `g6e.xlarge` has only 32 GiB of system memory, which is too tight once that table is pinned. `g6e.2xlarge` has 64 GiB, which leaves room for the table, page cache, and the serving process.

### Persistent disk for models and Docker

Deep Learning / Ubuntu GPU images often ship a small root volume. Model weights, Docker layers, and containerd snapshots will fill it. Attach a persistent EBS `gp3` volume, mount it at `/mnt/models`, and put Docker data there.

Identify the new volume (NVMe names vary; confirm with `lsblk` before formatting):

```bash
lsblk
# Example only: format a brand-new empty volume. Do not format a disk that already has data.
sudo mkfs.ext4 /dev/nvme1n1
sudo mkdir -p /mnt/models
sudo mount /dev/nvme1n1 /mnt/models
echo '/dev/nvme1n1 /mnt/models ext4 defaults,nofail 0 2' | sudo tee -a /etc/fstab
```

Move Docker and containerd onto that volume:

```bash
sudo systemctl stop docker.socket docker containerd || true
sudo mkdir -p /mnt/models/docker /mnt/models/containerd
if [ -d /var/lib/docker ] && [ ! -L /var/lib/docker ]; then
  sudo rsync -aHAX /var/lib/docker/ /mnt/models/docker/
  sudo rm -rf /var/lib/docker
fi
if [ -d /var/lib/containerd ] && [ ! -L /var/lib/containerd ]; then
  sudo rsync -aHAX /var/lib/containerd/ /mnt/models/containerd/
  sudo rm -rf /var/lib/containerd
fi
sudo ln -sfn /mnt/models/docker /var/lib/docker
sudo ln -sfn /mnt/models/containerd /var/lib/containerd
sudo systemctl start containerd docker
```

Store Hugging Face / vLLM caches under `/mnt/models` as well (`/mnt/models/huggingface`, `/mnt/models/vllm-cache`).

### NVIDIA driver, Docker, and the container toolkit

Skip driver install if `nvidia-smi` already works (common on AWS GPU AMIs). On a stock Ubuntu GPU host:

```bash
sudo apt-get update
sudo apt-get install -y nvidia-driver-570-server-open nvidia-utils-570-server
sudo reboot
nvidia-smi
```

If the `570` packages are not in your apt pocket, install the current `nvidia-driver-*-server-open` / `nvidia-utils-*-server` pair from the same release family.

Install Docker Engine from Docker's Ubuntu repository (or your AMI's documented method), then the NVIDIA Container Toolkit:

```bash
sudo apt-get install -y docker.io
sudo systemctl enable --now docker

curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update
sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
sudo docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```

Add your user to the `docker` group if you do not want to use `sudo` for every `docker` command.

### Start vLLM

L40S is Ada Lovelace (SM89). Use **FP8 KV cache**, not the Blackwell NVFP4 recipe. Cap `--max-num-seqs` at 16 so startup stays under the ~250 Mamba cache-block budget typical of this hybrid model on 48 GB. Bind the published port to loopback. Omit `VLLM_USE_RUST_FRONTEND=1`: on this image the Rust frontend has been observed to break `--enable-auto-tool-choice`, which Claude Code needs for tool calls.

```bash
sudo docker run -d \
  --name qwen4-vllm \
  --gpus all \
  --ipc=host \
  --shm-size 16g \
  -p 127.0.0.1:8000:8000 \
  -v /mnt/models/huggingface:/root/.cache/huggingface \
  -v /mnt/models/vllm-cache:/root/.cache/vllm \
  vllm/vllm-openai:qwen4 \
  Qwen/Qwen4-35B-A3B-FP8 \
  --served-model-name qwen4 \
  --trust-remote-code \
  --enable-prefix-caching \
  --language-model-only \
  --kv-cache-dtype fp8 \
  --attention-config.indexer_kv_dtype fp8 \
  --max-num-seqs 16 \
  --enable-auto-tool-choice \
  --tool-call-parser qwen4 \
  --reasoning-parser qwen4 \
  --speculative-config '{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}'
```

Watch startup (the first run downloads weights into `/mnt/models/huggingface`):

```bash
sudo docker logs -f qwen4-vllm
curl -sS http://127.0.0.1:8000/v1/models
```

Do **not** open port 8000 on the instance security group to `0.0.0.0/0`. The server should be reachable only through a tunnel or a private overlay.

### Connect from your laptop

SSH local forward (keep this terminal open while you use Claude Code):

```bash
ssh -N -L 8000:127.0.0.1:8000 ubuntu@<ec2-public-dns>
```

Then, on the laptop:

```bash
curl -sS http://127.0.0.1:8000/v1/models
```

Tailscale works the same way if the instance and the laptop share a tailnet: point `DELEGATE_BASE_URL` at the instance's Tailscale address **only if** vLLM is bound to that interface, or keep the SSH tunnel and leave the default `http://127.0.0.1:8000`. Prefer loopback plus a tunnel so the Anthropic-compatible port is never published on a public address.

### Local alternatives

Any process that serves `GET /v1/models` and Anthropic-compatible `POST /v1/messages` can replace vLLM. Set `DELEGATE_BASE_URL` to that origin and `DELEGATE_MODEL` to the served name. Tool calling must work; Claude Code's worker is an agent, not a plain chat client.

## JSONL run metrics

When metrics are enabled (the default), each `delegate_implement` call appends one JSON object to `.delegate/runs.jsonl` in the target project, or to `DELEGATE_METRICS_FILE` when that variable is set. Each line includes a UTC timestamp, model, `session_id`, `resumed`, `duration_sec`, `exit_code`, `is_error`, `num_turns`, token usage fields when Claude Code reports them (`input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`), and a `git diff --shortstat` summary.

The log never includes auth tokens, API keys, or the implementation prompt. Keep `.delegate/` gitignored.

## Using the orchestrator day to day

1. Open the SSH tunnel (or confirm Tailscale).
2. In the target project, start `claude` on your Pro/Max login.
3. If this is the first session after `/setup-openweight-delegate` or a template copy, confirm you restarted `claude` so `.mcp.json` and `.claude/settings.local.json` loaded, then run `delegate_health`.
4. Ask for a change. Opus should health-check, delegate, then show you `git diff` and test output.
5. If review finds problems, Opus should call `delegate_implement` again with `resume_session_id` set to the previous `session_id`.

If you did **not** copy `settings.local.json`, the `CLAUDE.md` instructions are still in force, but they are advisory. The deny list is what makes direct edits impossible.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `delegate_health` says unreachable | Tunnel process still running? EC2 instance started? `curl http://127.0.0.1:8000/v1/models` on the laptop? |
| Health succeeds but `model_listed` is false | `DELEGATE_MODEL` must equal `--served-model-name` (`qwen4` in the guide). Hugging Face IDs with a slash are a poor fit for Claude Code. |
| Worker `Auth conflict` or Anthropic billing | The worker env must not contain `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`. Confirm you are calling `delegate_implement`, not exporting a custom base URL in the parent shell. |
| Nested `claude -p` refuses to start | `CLAUDECODE` must be stripped in the worker env. This server does that; a hand-rolled subprocess may not. |
| Worker sees your skills, MCPs, or claude.ai login | Confirm `CLAUDE_CONFIG_DIR` points at `.delegate/worker-home` (or `DELEGATE_CLAUDE_CONFIG_DIR`), not `~/.claude`. |
| `unknown option --permission-prompts` | Upgrade Claude Code to v2.1.259+, or set `DELEGATE_PERMISSION_PROMPTS=off`. The default `auto` setting already skips the flag on older CLIs. |
| Tool calls arrive as plain text | Full `delegate_health()` level 3 should fail. vLLM needs `--enable-auto-tool-choice --tool-call-parser qwen4`. Do not set `VLLM_USE_RUST_FRONTEND=1` on this image. |
| Health warns that `max_model_len < 65536` | Raise vLLM `--max-model-len` if the model supports it, or keep briefs small. Set `DELEGATE_MAX_CONTEXT_TOKENS` so Claude Code assumes the correct window. |
| vLLM exits: `max_num_seqs exceeds available Mamba cache blocks` | Lower `--max-num-seqs` (the guide uses 16). |
| Root disk full | Confirm `/var/lib/docker` and `/var/lib/containerd` are symlinks onto `/mnt/models`. |
| Opus edits files itself or spawns `Agent` | Run `/setup-openweight-delegate` (or copy `templates/.claude/settings.local.json`) and restart Claude Code so `Edit`/`Write`/`Agent` are denied. |
| `/setup-openweight-delegate` is missing | From this checkout run `./install-skill.sh`, then restart `claude`. Confirm `~/.claude/skills/setup-openweight-delegate/SKILL.md` exists. |
| Delegation MCP tools are missing after setup | Claude Code loads `.mcp.json` only at session startup. Exit and restart `claude` in the target project, then run `delegate_health`. |
| Worker times out | Raise `DELEGATE_TIMEOUT_SECONDS`, shrink the brief, or set `max_turns`. Inspect partial `git diff`. |

## Development

```bash
uv sync
uv run pytest
./install-skill.sh
uv run python -c "from claude_delegate_openweight.server import mcp, registered_tool_names; print(registered_tool_names())"
```

Tests mock HTTP and the Claude CLI. They do not need a GPU, a tunnel, or Anthropic credentials.

## Roadmap

- **Tailscale zero-open-ports.** Join the instance to a tailnet, keep vLLM on loopback or the Tailscale interface only, and drop public SSH once Session Manager or Tailscale SSH is in place.
- **systemd idle auto-stop.** A unit that watches vLLM idle time and stops the EC2 instance after a quiet period, so a forgotten `g6e.2xlarge` does not run overnight.
- **On-demand EC2 start.** A small helper that starts the instance, waits for `/v1/models`, then opens the tunnel before the first `delegate_health()` of the day.
- Richer worker transcripts for Opus review without changing the isolation model. Session resume and JSON `--output-format` are already in place.

## License

Apache License 2.0. See [LICENSE](LICENSE).
