---
name: setup-openweight-delegate
description: Install the open-weight Claude Code delegation MCP into the current project so Opus orchestrates and an open-weight model implements. Use when the user asks to set up, install, or enable claude-delegate-openweight-dev in a target project.
when_to_use: The user invokes /setup-openweight-delegate, asks to configure open-weight delegation in this project, or asks to install https://github.com/damianogiorgi/claude-delegate-openweight-dev for the current project.
argument-hint: "[repo-path] [base-url] [model]"
arguments: [repo_path, base_url, model]
user-invocable: true
allowed-tools: Read Glob Grep Bash
license: Apache-2.0
---

# Set up open-weight delegation in this project

Install the `claude-delegate-openweight` MCP server, orchestrator deny rules, and delegation instructions into the **current project directory**. Do not overwrite unrelated project files.

Optional invocation arguments, in order:

- first argument (`repo_path`): absolute path to a local `claude-delegate-openweight-dev` checkout
- second argument (`base_url`): open-weight origin (default `http://127.0.0.1:8000`; do not append `/v1`)
- third argument (`model`): served model name (default `qwen4`)

Passed values for this invocation: repo_path=`$repo_path` base_url=`$base_url` model=`$model`
Raw arguments: `$ARGUMENTS`

If an argument is empty, use the default or the discovery steps below.

## 1. Locate the local checkout

Find the absolute path of `claude-delegate-openweight-dev` in this order. Stop at the first path that exists and contains `pyproject.toml` plus `templates/.mcp.json`:

1. The first invocation argument (`repo_path`) if the user passed it.
2. The `CLAUDE_DELEGATE_OPENWEIGHT_ROOT` environment variable, if set.
3. `${CLAUDE_SKILL_DIR}/repo-root` if that file exists (written by `./install-skill.sh --copy`).
4. The installer hint file:
   - `${CLAUDE_SKILLS_DIR}/.setup-openweight-delegate-root` when `CLAUDE_SKILLS_DIR` is set
   - otherwise `$HOME/.claude/skills/.setup-openweight-delegate-root`
5. Resolve this skill directory. If `${CLAUDE_SKILL_DIR}` is a symlink into a checkout, the repo root is two directories above the resolved `SKILL.md`.
6. If nothing is found, ask the user for the absolute checkout path.

Then verify:

- the checkout directory exists
- `uv` is on `PATH`
- `templates/.mcp.json`, `templates/CLAUDE.md`, and `templates/.claude/settings.local.json` exist

If `uv` or the checkout is missing, stop and tell the user how to clone the repo and run `uv sync`. Do not invent a path.

## 2. Confirm endpoint and discover served models

Do this **before** writing `.mcp.json`.

- If the second invocation argument (`base_url`) is empty, use `http://127.0.0.1:8000`.
- Do not append `/v1` to the base URL. The models URL is `<base_url>/v1/models`.
- If the user passed a third argument (`model`), remember it as an explicit choice.

Then probe the endpoint and list the models it serves. Use a short timeout and keep loopback traffic off any HTTP proxy:

```bash
NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 \
  curl -sS --max-time 5 \
  -H "Accept: application/json" \
  "<base_url>/v1/models"
```

If an auth token is configured, add it without printing the secret. Prefer `DELEGATE_AUTH_TOKEN` from the environment; otherwise reuse `mcpServers.claude-delegate-openweight.env.DELEGATE_AUTH_TOKEN` from an existing project `.mcp.json` when that value is present and is not the dummy default:

```bash
NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 \
  curl -sS --max-time 5 \
  -H "Accept: application/json" \
  -H "Authorization: Bearer <token>" \
  "<base_url>/v1/models"
```

Parse the JSON and show every served model:

- `id` (required for the choice)
- `max_model_len` when that field is present on the model object (also accept `max_model_length` or `context_length` if `max_model_len` is absent)

Choose the model as follows:

- **One model, and the user did not pass a model explicitly:** show that model (`id` and `max_model_len` if present) and propose it as the default. Confirm with the user when they are available; otherwise use that single served `id`.
- **Multiple models:** display the full list and let the user pick which model `id` to write into `.mcp.json`. Do not guess.
- **User passed a model explicitly:** keep that value, but still show the discovered list. If the explicit name is not among the served ids, warn and ask whether to keep it or pick a listed id.
- **Endpoint unreachable** (curl timeout or connection error, for example because the SSH tunnel is not open yet or the EC2 instance is stopped): warn cleanly. Do **not** fail the rest of setup. Fall back to letting the user specify the model name manually, with default `qwen4` if they do not choose another name.

Never retry this probe against Anthropic. A closed tunnel is a warning for setup, not a reason to skip writing the project files.

## 3. Apply the project files

Work in the current project root (`${CLAUDE_PROJECT_DIR}` when available, otherwise the directory where Claude Code was started). Prefer the helper so merges stay idempotent:

```bash
uv run --directory "<repo-root>" python "${CLAUDE_SKILL_DIR}/apply_setup.py" \
  --target "<project-root>" \
  --repo "<repo-root>" \
  --base-url "<base-url>" \
  --model "<model>"
```

If the helper cannot run, perform the same steps yourself:

### `.mcp.json`

Create or **safely merge** `.mcp.json` in the project root.

- Preserve every existing `mcpServers` entry.
- Add or update only `claude-delegate-openweight`.
- Use the exact structure from `<repo-root>/templates/.mcp.json`.
- Replace `/absolute/path/to/claude-delegate-openweight-dev` with the real checkout path.
- Set `DELEGATE_BASE_URL` and `DELEGATE_MODEL` to the chosen values.
- If `.mcp.json` exists but is invalid JSON, stop and report the error. Do not overwrite it.

### `.claude/settings.local.json`

Create or **safely merge** `.claude/settings.local.json`.

- Preserve existing settings and any existing `permissions.deny` entries.
- Ensure `permissions.deny` includes `"Edit"`, `"Write"`, and `"Agent"`.
- If the file exists but is invalid JSON, stop and report the error. Do not overwrite it.

### `CLAUDE.md`

Use `<repo-root>/templates/CLAUDE.md` as the delegation guidance.

- If `CLAUDE.md` does not exist, create it with the template wrapped in:

  `<!-- openweight-delegate:start -->`
  `<!-- openweight-delegate:end -->`

- If `CLAUDE.md` exists and already contains those markers, replace only the marked section.
- If `CLAUDE.md` exists without the markers, **append** the marked section. Never overwrite existing project instructions.

### Git exclude

If the target directory is a git repository, add these lines to `.git/info/exclude` idempotently (no duplicates):

- `.delegate/`
- `.mcp.json`
- `.claude/settings.local.json`

Handle `CLAUDE.md` transparently:

- Never exclude an already-tracked `CLAUDE.md`.
- If this setup **created** `CLAUDE.md` and it is untracked, mention that and exclude it cleanly so `git status` stays clean, or ask the user if they want it committed.
- If `CLAUDE.md` already existed, do not add it to the exclude file.
- Do not edit the target project's `.gitignore`.

## 4. Report the result

Summarize what was created, merged, appended, or left unchanged. Include the checkout path, endpoint, and model.

## 5. Mandatory restart notice

Once installation completes, you **must** tell the user all of the following, in your own reply:

**Claude Code only reads `.mcp.json` and `.claude/settings.local.json` at session startup.** They **must exit and restart `claude` in this project directory** for the delegation MCP server and the `Edit`/`Write`/`Agent` deny rules to become active. After the restart, the first check should be `delegate_health`.

Do not skip this notice. Do not claim the MCP server is already active in the current session.
