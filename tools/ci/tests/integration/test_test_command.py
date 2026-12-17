from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from conftest import BUILT_HERE, git, run_ci, write_file

WORKFLOW = ".github/workflows/build.yml"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "user.name", "test")
    git(tmp_path, "config", "commit.gpgsign", "false")
    write_file(tmp_path, "stacks/apps/app/docker-compose.yml", BUILT_HERE)
    write_file(tmp_path, "stacks/apps/app/Dockerfile", "FROM scratch\n")
    write_file(tmp_path, "stacks/apps/app/src/pyproject.toml")
    write_file(tmp_path, "stacks/apps/app/src/tests/test_app.py")
    write_file(tmp_path, "tools/ci/pyproject.toml")
    write_file(tmp_path, "tools/ci/tests/test_ci.py")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    return tmp_path


def test_test_lists_only_the_project_a_change_edits(repo):
    write_file(repo, "tools/ci/ci/cli.py", "print()\n")

    result = run_ci(repo, "test", "--since", "HEAD", "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["tools/ci"]


def test_test_lists_every_project_when_a_change_matches_all_if_changed(repo):
    write_file(repo, WORKFLOW, "on: push\n")

    result = run_ci(repo, "test", "--since", "HEAD", "--all-if-changed", WORKFLOW, "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["stacks/apps/app/src", "tools/ci"]


def test_test_lists_the_projects_inside_an_image_whose_build_a_change_touches(repo):
    write_file(repo, "stacks/apps/app/Dockerfile", "FROM alpine\n")

    result = run_ci(repo, "test", "--since", "HEAD", "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["stacks/apps/app/src"]


def test_test_lists_only_changed_projects_under_the_path_it_is_given(repo):
    write_file(repo, "tools/ci/ci/cli.py", "print()\n")
    write_file(repo, "stacks/apps/app/src/main.py", "print()\n")

    result = run_ci(repo, "test", "stacks/apps", "--since", "HEAD", "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["stacks/apps/app/src"]


def test_test_lists_nothing_when_a_change_reaches_no_project(repo):
    write_file(repo, "README.md", "hello\n")

    result = run_ci(repo, "test", "--since", "HEAD", "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == []


def projects(result: subprocess.CompletedProcess[str]) -> list[str]:
    """The project paths `ci test --list` printed."""
    return [entry["project"] for entry in json.loads(result.stdout)]
