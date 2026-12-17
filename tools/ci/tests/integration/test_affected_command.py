from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import BUILT_HERE, git, run_ci, write_file

WORKFLOW = ".github/workflows/build.yml"
REPO_ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    write_file(tmp_path, "stacks/apps/app/docker-compose.yml", BUILT_HERE)
    write_file(tmp_path, "stacks/apps/app/Dockerfile", "FROM scratch\n")
    return tmp_path


def test_affected_builds_every_image_when_a_listed_file_changes(repo):
    result = run_ci(repo, "affected", WORKFLOW, "--all-if-changed", WORKFLOW)

    assert result.returncode == 0, result.stderr
    assert [entry["service"] for entry in json.loads(result.stdout)] == ["app"]


def test_affected_builds_nothing_when_only_the_ci_tool_changes(repo):
    result = run_ci(repo, "affected", "tools/ci/ci/cli.py")

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []


def test_every_image_in_this_repository_builds_from_a_context_and_dockerfile_that_exist():
    result = run_ci(REPO_ROOT, "affected", WORKFLOW, "--all-if-changed", WORKFLOW)

    assert result.returncode == 0, result.stderr
    matrix = json.loads(result.stdout)
    assert matrix, "no images discovered"
    for entry in matrix:
        context = REPO_ROOT / entry["context"]
        assert context.is_dir(), f"{entry['service']}: no context {context}"
        dockerfile = context / (entry["dockerfile"] or "Dockerfile")
        assert dockerfile.is_file(), f"{entry['service']}: no Dockerfile {dockerfile}"
