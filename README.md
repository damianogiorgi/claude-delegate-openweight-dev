# claude-delegate-openweight-dev

Keep **Claude Code (Opus)** as the orchestrator — reading the tree, planning, inspecting `git diff`, running tests and linters — and send the actual code edits to an **open-weight model** served on an Anthropic-compatible `POST /v1/messages` endpoint.

The worker is a nested, isolated `claude -p` process pointed at that endpoint (vLLM, or any local server that speaks the same API, such as a suitably configured Ollama or llama.cpp stack). There is **no LiteLLM, Bifrost, or other gateway** in the path. The orchestrator session stays on your Claude Pro/Max login. The worker never silently falls back to Anthropic tokens.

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
2. Opus calls `delegate_health()` (`GET {DELEGATE_BASE_URL}/v1/models`).
3. Opus calls `delegate_implement(...)` with a bounded brief.
4. The MCP server starts `claude -p` with `ANTHROPIC_API_KEY` removed, nested-session guards removed, and every Claude model alias pinned to `DELEGATE_MODEL`.
5. The worker talks only to the open-weight `/v1/messages` endpoint.
6. Opus inspects the real `git diff`, runs tests and linters, and delegates again if needed.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- Claude Code CLI (`claude`) on `PATH` for both the orchestrator and the worker
- An Anthropic-compatible server that exposes:
  - `GET /v1/models`
  - `POST /v1/messages`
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

In the **project you want Opus to work on**, copy the templates:

```bash
# from the target project root
cp /absolute/path/to/claude-delegate-openweight-dev/templates/.mcp.json .mcp.json
cp /absolute/path/to/claude-delegate-openweight-dev/templates/CLAUDE.md CLAUDE.md
mkdir -p .claude
cp /absolute/path/to/claude-delegate-openweight-dev/templates/.claude/settings.local.json .claude/settings.local.json
```

Edit `.mcp.json` and replace `/absolute/path/to/claude-delegate-openweight-dev` with the real clone path on that machine. Leave `DELEGATE_BASE_URL` at `http://127.0.0.1:8000` when you use the SSH tunnel described below.

Start Claude Code in the target project, approve the project MCP server if prompted, and ask Opus to implement a change. With the hard guardrail in place, Opus cannot `Edit` or `Write` files itself.

Optional: run the server by hand (stdio; it will wait for an MCP host):

```bash
uv run claude-delegate-openweight
```

## MCP tools

### `delegate_health()`

Calls `GET {DELEGATE_BASE_URL}/v1/models` and reports:

- reachability
- latency in milliseconds
- HTTP status
- whether `DELEGATE_MODEL` is listed

If the backend is unreachable, the tool fails immediately with an actionable error (tunnel closed, instance stopped, local server down). It does not fall back to Anthropic.

### `delegate_implement(task, target_files=None, working_dir=None, max_turns=None)`

Runs an isolated headless worker:

```text
claude -p <brief> --model <DELEGATE_MODEL> --allowedTools <DELEGATE_ALLOWED_TOOLS> --permission-mode dontAsk
```

The tool returns JSON with stdout, stderr, exit code, elapsed seconds, timeout flag, and (inside a git repository) `git diff --stat` plus untracked files. A timeout or non-zero exit is returned as `ok: false`. The server never retries the same task against Anthropic.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `DELEGATE_BASE_URL` | `http://127.0.0.1:8000` | Origin of the open-weight server. Do **not** append `/v1`; Claude Code adds `/v1/messages` itself. Copied into the worker as `ANTHROPIC_BASE_URL`. |
| `DELEGATE_MODEL` | `qwen4` | Served model name. Passed as `--model` and written to all three `ANTHROPIC_DEFAULT_*_MODEL` aliases. Must match `--served-model-name` (no slash). |
| `DELEGATE_AUTH_TOKEN` | `dummy` | Copied into the worker as `ANTHROPIC_AUTH_TOKEN`. vLLM accepts a dummy value unless you configured real auth. |
| `DELEGATE_ALLOWED_TOOLS` | `Read,Edit,Write,Glob,Grep,Bash` | Passed to `claude -p --allowedTools`. |
| `DELEGATE_TIMEOUT_SECONDS` | `300` | Wall-clock limit for one worker run. On expiry the process is killed. |
| `DELEGATE_MAX_TURNS` | unset | Optional default for `--max-turns`. A `max_turns` argument on the tool overrides this. |
| `DELEGATE_CLAUDE_BIN` | `claude` | Claude Code executable name or path. |

The parent orchestrator environment is left unchanged. Isolation applies only to the worker subprocess.

## Anti-fallback design

Two independent layers keep implementation on the open-weight path.

### Layer 1 — orchestrator guardrails

**Soft guardrail.** `templates/CLAUDE.md` tells Opus to read and plan, call `delegate_health()`, send bounded briefs to `delegate_implement`, inspect the real `git diff`, and run tests and linters. It also forbids silent fallback: if the delegate fails, Opus must report the failure rather than edit files itself.

**Hard guardrail.** `templates/.claude/settings.local.json` sets:

```json
{
  "permissions": {
    "deny": ["Edit", "Write"]
  }
}
```

Claude Code will refuse orchestrator `Edit` and `Write` calls. Opus can still `Read`, `Glob`, `Grep`, and `Bash` (so it can run tests and `git diff`). Implementation has to go through the worker, which is a different process and is not bound by the orchestrator's deny list.

Copy `settings.local.json` only in projects where you want that lock. Keep it out of commits if your team treats local Claude settings as private; the template in this repository is the source of truth.

### Layer 2 — isolated worker environment

The MCP server copies the parent environment and then, **for the worker only**:

| Action | Why |
| --- | --- |
| Strip `ANTHROPIC_API_KEY` | Avoids Claude Code's `Auth conflict` warning and accidental Anthropic API billing. |
| Strip `CLAUDECODE` (and related nested-session guards) | Nested `claude -p` can start cleanly from an MCP server that Claude Code itself launched. |
| Set `ANTHROPIC_BASE_URL` = `DELEGATE_BASE_URL` | Worker traffic goes to vLLM / the local server, not `api.anthropic.com`. |
| Set `ANTHROPIC_AUTH_TOKEN` = `DELEGATE_AUTH_TOKEN` | Satisfies Claude Code's custom-endpoint auth without an Anthropic key. |
| Set `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, and `ANTHROPIC_DEFAULT_HAIKU_MODEL` to `DELEGATE_MODEL` | Internal sub-calls that resolve `opus` / `sonnet` / `haiku` stay on the open-weight model. |
| Pass `--model <DELEGATE_MODEL>` | The worker session itself starts on the served name. |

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

## Using the orchestrator day to day

1. Open the SSH tunnel (or confirm Tailscale).
2. In the target project, start `claude` on your Pro/Max login.
3. Ask for a change. Opus should health-check, delegate, then show you `git diff` and test output.

If you did **not** copy `settings.local.json`, the `CLAUDE.md` instructions are still in force, but they are advisory. The deny list is what makes direct edits impossible.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `delegate_health` says unreachable | Tunnel process still running? EC2 instance started? `curl http://127.0.0.1:8000/v1/models` on the laptop? |
| Health succeeds but `model_listed` is false | `DELEGATE_MODEL` must equal `--served-model-name` (`qwen4` in the guide). Hugging Face IDs with a slash are a poor fit for Claude Code. |
| Worker `Auth conflict` or Anthropic billing | The worker env must not contain `ANTHROPIC_API_KEY`. Confirm you are calling `delegate_implement`, not exporting a custom base URL in the parent shell. |
| Nested `claude -p` refuses to start | `CLAUDECODE` must be stripped in the worker env. This server does that; a hand-rolled subprocess may not. |
| Tool calls arrive as plain text | vLLM needs `--enable-auto-tool-choice --tool-call-parser qwen4`. Do not set `VLLM_USE_RUST_FRONTEND=1` on this image. |
| vLLM exits: `max_num_seqs exceeds available Mamba cache blocks` | Lower `--max-num-seqs` (the guide uses 16). |
| Root disk full | Confirm `/var/lib/docker` and `/var/lib/containerd` are symlinks onto `/mnt/models`. |
| Opus edits files itself | Copy `templates/.claude/settings.local.json` and restart Claude Code so `Edit`/`Write` are denied. |
| Worker times out | Raise `DELEGATE_TIMEOUT_SECONDS`, shrink the brief, or set `max_turns`. Inspect partial `git diff`. |

## Development

```bash
uv sync
uv run pytest
uv run python -c "from claude_delegate_openweight.server import mcp, registered_tool_names; print(registered_tool_names())"
```

Tests mock HTTP and the Claude CLI. They do not need a GPU, a tunnel, or Anthropic credentials.

## Roadmap

- **Tailscale zero-open-ports.** Join the instance to a tailnet, keep vLLM on loopback or the Tailscale interface only, and drop public SSH once Session Manager or Tailscale SSH is in place.
- **systemd idle auto-stop.** A unit that watches vLLM idle time and stops the EC2 instance after a quiet period, so a forgotten `g6e.2xlarge` does not run overnight.
- **On-demand EC2 start.** A small helper that starts the instance, waits for `/v1/models`, then opens the tunnel before the first `delegate_health()` of the day.
- Richer worker transcripts (`--output-format stream-json`) for Opus review without changing the isolation model.

## License

Apache License 2.0. See [LICENSE](LICENSE).
