from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from conftest import built_here, commit_all, init_repo, run_ci, write_file

WORKFLOW = ".github/workflows/build.yml"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    init_repo(tmp_path)
    write_file(tmp_path, "stacks/apps/app/docker-compose.yml", built_here())
    write_file(tmp_path, "stacks/apps/app/Dockerfile", "FROM scratch\n")
    write_file(tmp_path, "stacks/apps/app/src/pyproject.toml")
    write_file(tmp_path, "stacks/apps/app/src/tests/test_app.py")
    write_file(tmp_path, "tools/ci/pyproject.toml")
    write_file(tmp_path, "tools/ci/tests/test_ci.py")
    commit_all(tmp_path)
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


def test_test_lists_every_project_whose_folder_holds_a_change(repo):
    write_file(repo, "tools/ci/plugin/pyproject.toml")
    write_file(repo, "tools/ci/plugin/tests/test_plugin.py")
    commit_all(repo)
    write_file(repo, "tools/ci/plugin/main.py", "print()\n")

    result = run_ci(repo, "test", "--since", "HEAD", "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["tools/ci", "tools/ci/plugin"]


def test_test_lists_nothing_when_a_change_only_touches_an_image_build(repo):
    write_file(repo, "stacks/apps/app/Dockerfile", "FROM alpine\n")

    result = run_ci(repo, "test", "--since", "HEAD", "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == []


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


def test_test_lists_an_ansible_project_by_its_config(repo):
    write_file(repo, "ansible/ansible.cfg", "[defaults]\n")
    write_file(repo, "ansible/tests/unit/test-role.yml", "- hosts: localhost\n")

    result = run_ci(repo, "test", "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["ansible", "stacks/apps/app/src", "tools/ci"]


def projects(result: subprocess.CompletedProcess[str]) -> list[str]:
    """The project paths `ci test --list` printed."""
    return [entry["project"] for entry in json.loads(result.stdout)]
