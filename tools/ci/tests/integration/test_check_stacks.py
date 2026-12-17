from __future__ import annotations

from pathlib import Path

import pytest

from conftest import BARE, HEALTHY, git, run_ci


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    return tmp_path


def test_check_stacks_ignores_a_stack_that_is_not_in_the_commit(repo):
    git(repo, "add", str(write_stack(repo, "staged", HEALTHY)))
    write_stack(repo, "half-built", BARE)

    result = run_ci(repo, "check-stacks")

    assert result.returncode == 0, result.stderr
    assert "✓ 1 stacks resolve" in result.stderr


def test_check_stacks_fails_a_stack_whose_dependency_is_not_in_the_commit(repo):
    needs_proxy = "x-homelab:\n    requires: [proxy]\n" + HEALTHY
    git(repo, "add", str(write_stack(repo, "app", needs_proxy)))
    write_stack(repo, "proxy", HEALTHY)

    result = run_ci(repo, "check-stacks")

    assert result.returncode == 1
    assert "app requires proxy" in result.stderr


def test_check_stacks_ignores_an_unreadable_stack_that_is_not_in_the_commit(repo):
    git(repo, "add", str(write_stack(repo, "staged", HEALTHY)))
    write_stack(repo, "half-built", "services: [unclosed\n")

    result = run_ci(repo, "check-stacks")

    assert result.returncode == 0, result.stderr
    assert "✓ 1 stacks resolve" in result.stderr


def test_check_stacks_fails_an_image_whose_dockerfile_is_not_in_the_commit(repo):
    built = HEALTHY.replace("a:\n", "a:\n        build: .\n", 1)
    git(repo, "add", str(write_stack(repo, "app", built)))
    (repo / "stacks/apps/app/Dockerfile").write_text("FROM scratch\n")

    result = run_ci(repo, "check-stacks")

    assert result.returncode == 1
    assert "stacks/apps/app/Dockerfile" in result.stderr


def test_check_stacks_outside_a_repository_fails_with_a_message_not_a_crash(tmp_path):
    write_stack(tmp_path, "staged", HEALTHY)

    result = run_ci(tmp_path, "check-stacks")

    assert result.returncode == 1
    assert result.stderr.startswith("✗ ")
    assert "Traceback" not in result.stderr


def write_stack(root: Path, name: str, compose: str) -> Path:
    path = root / "stacks/apps" / name / "docker-compose.yml"
    path.parent.mkdir(parents=True)
    path.write_text(compose)
    return path
