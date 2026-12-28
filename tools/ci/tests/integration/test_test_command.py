from __future__ import annotations

import json
import os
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

    result = run_ci(
        repo, "test", "--since", "HEAD", "--all-if-changed", WORKFLOW, "--list"
    )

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


def test_test_runs_each_ansible_playbook_against_its_tiers_inventory(repo, tmp_path):
    write_ansible_project(repo, "tests/unit/test-b.yml", "tests/unit/test-a.yml")
    calls = tmp_path / "calls.log"

    result = run_ci(
        repo, "test", "ansible", "--tier", "unit", env=fake_tools(tmp_path, calls, "uv")
    )

    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [
        playbook_run(repo, "tests/unit/test-a.yml"),
        playbook_run(repo, "tests/unit/test-b.yml"),
    ]


def test_test_fails_an_ansible_suite_at_its_first_failing_playbook(repo, tmp_path):
    write_ansible_project(repo, "tests/unit/test-a.yml", "tests/unit/test-b.yml")
    write_file(repo, "ansible/tests/unit/test-a.yml", "FAIL\n")
    calls = tmp_path / "calls.log"

    result = run_ci(
        repo, "test", "ansible", "--tier", "unit", env=fake_tools(tmp_path, calls, "uv")
    )

    assert result.returncode == 1
    assert calls.read_text().splitlines() == [
        playbook_run(repo, "tests/unit/test-a.yml"),
    ]


def test_test_lists_a_bash_project_by_its_bats_files(repo):
    write_file(
        repo, "stacks/apps/tool/tests/unit/tool_test.bats", "@test x { true; }\n"
    )

    result = run_ci(repo, "test", "--list")

    assert result.returncode == 0, result.stderr
    assert projects(result) == ["stacks/apps/app/src", "stacks/apps/tool", "tools/ci"]


def test_test_runs_a_bash_projects_tier_with_bats(repo, tmp_path):
    write_file(
        repo, "stacks/apps/tool/tests/unit/tool_test.bats", "@test x { true; }\n"
    )
    calls = tmp_path / "calls.log"

    result = run_ci(
        repo,
        "test",
        "stacks/apps/tool",
        "--tier",
        "unit",
        env=fake_tools(tmp_path, calls, "bats"),
    )

    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [
        f"{repo}/stacks/apps/tool bats tests/unit"
    ]


def test_test_leaves_a_bats_only_tier_out_of_a_python_projects_run(repo, tmp_path):
    write_file(repo, "stacks/apps/tool/pyproject.toml")
    write_file(repo, "stacks/apps/tool/tests/e2e/test_tool.py")
    write_file(
        repo, "stacks/apps/tool/tests/unit/tool_test.bats", "@test x { true; }\n"
    )
    calls = tmp_path / "calls.log"

    result = run_ci(
        repo,
        "test",
        "stacks/apps/tool",
        "--tier",
        "unit",
        env=fake_tools(tmp_path, calls, "uv", "bats"),
    )

    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [
        f"{repo}/stacks/apps/tool bats tests/unit"
    ]


def test_test_passes_bash_opts_to_bats(repo, tmp_path):
    write_file(
        repo, "stacks/apps/tool/tests/unit/tool_test.bats", "@test x { true; }\n"
    )
    calls = tmp_path / "calls.log"

    result = run_ci(
        repo,
        "test",
        "stacks/apps/tool",
        "--bash-opts=--tap --jobs 2",
        env=fake_tools(tmp_path, calls, "bats"),
    )

    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [
        f"{repo}/stacks/apps/tool bats tests/unit --tap --jobs 2"
    ]


def test_test_passes_ansible_opts_to_each_playbook(repo, tmp_path):
    write_ansible_project(repo, "tests/unit/test-a.yml")
    calls = tmp_path / "calls.log"

    result = run_ci(
        repo,
        "test",
        "ansible",
        "--tier",
        "unit",
        "--ansible-opts=-v --diff",
        env=fake_tools(tmp_path, calls, "uv"),
    )

    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [
        playbook_run(repo, "tests/unit/test-a.yml") + " -v --diff"
    ]


def projects(result: subprocess.CompletedProcess[str]) -> list[str]:
    """The project paths `ci test --list` printed."""
    return [entry["project"] for entry in json.loads(result.stdout)]


def playbook_run(repo: Path, playbook: str) -> str:
    """The line the fake `uv` logs for one test playbook in the ansible/ project."""
    return f"{repo}/ansible uv run ansible-playbook -i tests/unit/inventory/ {playbook}"


def write_ansible_project(repo: Path, *playbooks: str) -> None:
    """An Ansible project at ansible/ with these test playbooks.

    Each passes unless it says FAIL.
    """
    write_file(repo, "ansible/ansible.cfg", "[defaults]\n")
    for playbook in playbooks:
        write_file(repo, f"ansible/{playbook}", "- hosts: localhost\n")


def fake_tools(tmp_path: Path, calls: Path, *tools: str) -> dict[str, str]:
    """An environment whose tools log their directory, name and arguments.

    Each fails when its last argument is a file saying FAIL.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in tools:
        fake = bin_dir / tool
        fake.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            f'echo "$PWD {tool} $*" >> "{calls}"\n'
            'if [ -f "${@: -1}" ] && grep -q FAIL "${@: -1}"; then exit 1; fi\n'
        )
        fake.chmod(0o755)
    return {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
