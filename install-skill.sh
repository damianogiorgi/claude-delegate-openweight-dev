#!/usr/bin/env bash
# Install the /setup-openweight-delegate Claude Code user skill.
# Compatible with macOS bash 3.2 and Linux bash.

set -eu

SKILL_NAME="setup-openweight-delegate"
MODE="symlink"
ACTION="install"

usage() {
  cat <<'EOF'
Usage: ./install-skill.sh [--copy] [--uninstall] [--help]

Install skills/setup-openweight-delegate into:
  ${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}/setup-openweight-delegate

Options:
  --copy        Copy the skill directory instead of creating a symlink
  --uninstall   Remove the installed skill and the checkout path hint
  --help        Show this help

Environment:
  CLAUDE_SKILLS_DIR                 Override the skills directory
  CLAUDE_DELEGATE_OPENWEIGHT_ROOT   Not required; the installer records the
                                    absolute path of this checkout for the skill
EOF
}

abspath_dir() {
  (CDPATH= cd -- "$1" && pwd)
}

resolve_script_dir() {
  script_path=$1
  while [ -L "$script_path" ]; do
    link_dir=$(abspath_dir "$(dirname -- "$script_path")")
    script_path=$(readlink "$script_path")
    case $script_path in
      /*) ;;
      *) script_path="$link_dir/$script_path" ;;
    esac
  done
  abspath_dir "$(dirname -- "$script_path")"
}

SCRIPT_DIR=$(resolve_script_dir "$0")
REPO_ROOT=$SCRIPT_DIR
SKILL_SRC="$REPO_ROOT/skills/$SKILL_NAME"
SKILLS_DIR=${CLAUDE_SKILLS_DIR:-"$HOME/.claude/skills"}
DEST="$SKILLS_DIR/$SKILL_NAME"
HINT_FILE="$SKILLS_DIR/.setup-openweight-delegate-root"

while [ $# -gt 0 ]; do
  case $1 in
    --copy) MODE="copy" ;;
    --uninstall) ACTION="uninstall" ;;
    --help|-h) usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
  shift
done

is_our_install() {
  if [ -L "$DEST" ]; then
    return 0
  fi
  if [ -d "$DEST" ] && [ -f "$DEST/SKILL.md" ]; then
    if grep -q '^name: setup-openweight-delegate$' "$DEST/SKILL.md" 2>/dev/null; then
      return 0
    fi
  fi
  return 1
}

write_hint() {
  mkdir -p "$SKILLS_DIR"
  printf '%s\n' "$REPO_ROOT" > "$HINT_FILE"
}

if [ "$ACTION" = "uninstall" ]; then
  if [ -e "$DEST" ] || [ -L "$DEST" ]; then
    if is_our_install; then
      rm -rf "$DEST"
      echo "Removed $DEST"
    else
      echo "Refusing to remove $DEST: it does not look like the $SKILL_NAME skill." >&2
      exit 1
    fi
  else
    echo "Skill is not installed at $DEST"
  fi
  if [ -f "$HINT_FILE" ]; then
    rm -f "$HINT_FILE"
    echo "Removed $HINT_FILE"
  fi
  exit 0
fi

if [ ! -f "$SKILL_SRC/SKILL.md" ]; then
  echo "Skill source not found: $SKILL_SRC/SKILL.md" >&2
  exit 1
fi

mkdir -p "$SKILLS_DIR"

if [ -e "$DEST" ] || [ -L "$DEST" ]; then
  if is_our_install; then
    rm -rf "$DEST"
  else
    echo "Refusing to overwrite $DEST: it does not look like the $SKILL_NAME skill." >&2
    exit 1
  fi
fi

if [ "$MODE" = "copy" ]; then
  cp -R "$SKILL_SRC" "$DEST"
  printf '%s\n' "$REPO_ROOT" > "$DEST/repo-root"
  echo "Copied $SKILL_NAME to $DEST"
else
  ln -s "$SKILL_SRC" "$DEST"
  echo "Symlinked $DEST -> $SKILL_SRC"
fi

write_hint
echo "Recorded checkout path in $HINT_FILE"
echo "Invoke /setup-openweight-delegate from a target project after restarting Claude Code if this is a new skill install."
