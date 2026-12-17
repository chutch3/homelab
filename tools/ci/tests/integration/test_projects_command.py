from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import BUILT_HERE, git, run_ci, write_file

WORKFLOW = ".github/workflows/build.yml"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    write_file(tmp_path, "stacks/apps/app/docker-compose.yml", BUILT_HERE)
    write_file(tmp_path, "stacks/apps/app/Dockerfile", "FROM scratch\n")
    write_file(tmp_path, "stacks/apps/app/src/pyproject.toml")
    write_file(tmp_path, "stacks/apps/app/src/tests/test_app.py")
    write_file(tmp_path, "tools/ci/pyproject.toml")
    write_file(tmp_path, "tools/ci/tests/test_ci.py")
    return tmp_path


def test_projects_selects_every_test_project_when_a_listed_file_changes(repo):
    result = run_ci(repo, "projects", WORKFLOW, "--all-if-changed", WORKFLOW)

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["stacks/apps/app/src", "tools/ci"]


def test_projects_selects_only_the_ci_tool_when_only_the_ci_tool_changes(repo):
    result = run_ci(repo, "projects", "tools/ci/ci/cli.py")

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["tools/ci"]


def projects(result) -> list[str]:
    """The project paths `ci projects` printed."""
    return [entry["project"] for entry in json.loads(result.stdout)]
