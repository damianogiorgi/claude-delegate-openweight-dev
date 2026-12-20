"""install-skill.sh installs, copies, and uninstalls the user skill."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "install-skill.sh"
SKILL_SRC = ROOT / "skills" / "setup-openweight-delegate"
SKILL_NAME = "setup-openweight-delegate"


def _run_installer(
    skills_dir: Path, *args: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["CLAUDE_SKILLS_DIR"] = str(skills_dir)
    env["HOME"] = str(skills_dir.parent / "home")
    return subprocess.run(
        ["bash", str(INSTALLER), *args],
        check=check,
        capture_output=True,
        text=True,
        env=env,
        cwd=str(ROOT),
    )


def test_installer_is_executable() -> None:
    mode = INSTALLER.stat().st_mode
    assert mode & stat.S_IXUSR


def test_default_install_symlinks_skill_and_writes_hint(tmp_path: Path) -> None:
    skills_dir = tmp_path / "custom-skills"
    result = _run_installer(skills_dir)
    dest = skills_dir / SKILL_NAME
    hint = skills_dir / ".setup-openweight-delegate-root"

    assert result.returncode == 0
    assert dest.is_symlink()
    assert dest.resolve() == SKILL_SRC.resolve()
    assert (dest / "SKILL.md").is_file()
    assert hint.read_text(encoding="utf-8").strip() == str(ROOT)
    assert not (SKILL_SRC / "repo-root").exists()


def test_copy_install_writes_repo_root_inside_the_copy(tmp_path: Path) -> None:
    skills_dir = tmp_path / "skills"
    _run_installer(skills_dir, "--copy")
    dest = skills_dir / SKILL_NAME

    assert dest.is_dir()
    assert not dest.is_symlink()
    assert (dest / "SKILL.md").is_file()
    assert (dest / "apply_setup.py").is_file()
    assert (dest / "repo-root").read_text(encoding="utf-8").strip() == str(ROOT)
    assert (skills_dir / ".setup-openweight-delegate-root").read_text(
        encoding="utf-8"
    ).strip() == str(ROOT)


def test_uninstall_removes_symlink_copy_and_hint(tmp_path: Path) -> None:
    skills_dir = tmp_path / "skills"
    _run_installer(skills_dir)
    _run_installer(skills_dir, "--uninstall")
    assert not (skills_dir / SKILL_NAME).exists()
    assert not (skills_dir / ".setup-openweight-delegate-root").exists()

    _run_installer(skills_dir, "--copy")
    _run_installer(skills_dir, "--uninstall")
    assert not (skills_dir / SKILL_NAME).exists()
    assert not (skills_dir / ".setup-openweight-delegate-root").exists()


def test_reinstall_replaces_copy_with_symlink(tmp_path: Path) -> None:
    skills_dir = tmp_path / "skills"
    _run_installer(skills_dir, "--copy")
    _run_installer(skills_dir)
    dest = skills_dir / SKILL_NAME
    assert dest.is_symlink()
    assert dest.resolve() == SKILL_SRC.resolve()


def test_custom_claude_skills_dir_is_honored(tmp_path: Path) -> None:
    skills_dir = tmp_path / "elsewhere" / "claude-skills"
    default_home_skills = tmp_path / "home" / ".claude" / "skills"
    _run_installer(skills_dir)
    assert (skills_dir / SKILL_NAME / "SKILL.md").is_file()
    assert not default_home_skills.exists()


def test_installer_refuses_to_overwrite_unrelated_directory(tmp_path: Path) -> None:
    skills_dir = tmp_path / "skills"
    dest = skills_dir / SKILL_NAME
    dest.mkdir(parents=True)
    (dest / "SKILL.md").write_text("name: something-else\n", encoding="utf-8")
    result = _run_installer(skills_dir, check=False)
    assert result.returncode != 0
    assert "Refusing to overwrite" in result.stderr
    assert (dest / "SKILL.md").read_text(encoding="utf-8") == "name: something-else\n"
