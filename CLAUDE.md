# claude-delegate-openweight-dev

This repository is the **open-weight delegation MCP server**, not a target application project. Do not treat `templates/CLAUDE.md` as instructions for working *in this repo*. That template is copied into other projects so Opus orchestrates and an open-weight worker implements.

## When Claude Code is opened in this clone

1. Install Python dependencies if needed: `uv sync`
2. Run the test suite: `uv run pytest`
3. Install the user-level skill so any project can run `/setup-openweight-delegate`:

   ```bash
   ./install-skill.sh
   ```

   Use `./install-skill.sh --copy` if the user prefers a copy over a symlink. Use `./install-skill.sh --uninstall` to remove it.

4. If the user wants delegation in a **different** project directory, either:
   - tell them to restart `claude` in that project and run `/setup-openweight-delegate`, or
   - follow `skills/setup-openweight-delegate/SKILL.md` against that target path.

## Agent-friendly install from a GitHub URL

If the user asked to install and set up `https://github.com/damianogiorgi/claude-delegate-openweight-dev`:

1. Clone to a durable path such as `~/.local/share/claude-delegate-openweight-dev`, unless they chose another path or a clone already exists.
2. In the clone: `uv sync` then `./install-skill.sh`.
3. If a target project directory is known, apply `skills/setup-openweight-delegate/SKILL.md` there. Probe `<base_url>/v1/models` and list served models before writing `.mcp.json`, then configure `.claude/settings.local.json`, `CLAUDE.md`, and `.git/info/exclude`.
4. Tell the user to **exit and restart `claude` in the target project** because Claude Code only reads `.mcp.json` and `.claude/settings.local.json` at session startup. After restart, run `delegate_health`.

## Do not

- Point this repository's own Claude Code session at the open-weight worker unless the user explicitly wants that.
- Commit `.delegate/`, `.mcp.json` with a machine-specific path, or `.claude/settings.local.json`.
- Hardcode personal filesystem paths, hosts, account IDs, or secrets.
