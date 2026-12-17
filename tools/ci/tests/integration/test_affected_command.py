from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from conftest import built_here, commit_all, git, init_repo, run_ci, write_file

WORKFLOW = ".github/workflows/build.yml"
WATCHING = built_here() + """\
        x-homelab:
            watch: [stacks/apps/app/**, lib/*.sh]
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    init_repo(tmp_path)
    for name in ("app", "other"):
        write_file(tmp_path, f"stacks/apps/{name}/docker-compose.yml", built_here(name))
        write_file(tmp_path, f"stacks/apps/{name}/Dockerfile", "FROM scratch\n")
    commit_all(tmp_path)
    return tmp_path


def test_affected_without_a_ref_selects_every_image(repo):
    result = run_ci(repo, "affected")

    assert result.returncode == 0, result.stderr
    assert services(result) == ["app", "other"]


def test_affected_since_a_ref_selects_only_the_image_whose_files_changed(repo):
    write_file(repo, "stacks/apps/app/main.py", "print()\n")

    result = run_ci(repo, "affected", "--since", "HEAD")

    assert result.returncode == 0, result.stderr
    assert services(result) == ["app"]


def test_affected_matches_watch_globs_one_directory_at_a_time(repo):
    write_file(repo, "stacks/apps/app/docker-compose.yml", WATCHING)
    git(repo, "commit", "-qam", "watch")
    write_file(repo, "lib/vendor/run.sh", "x\n")

    result = run_ci(repo, "affected", "--since", "HEAD")

    assert result.returncode == 0, result.stderr
    assert services(result) == []


def test_affected_fails_naming_a_stack_whose_compose_file_is_broken(repo):
    write_file(repo, "stacks/apps/broken/docker-compose.yml", "services: [unclosed\n")

    result = run_ci(repo, "affected")

    assert result.returncode == 1
    assert result.stderr.startswith("✗ broken: ")
    assert "Traceback" not in result.stderr


def test_affected_builds_every_image_when_a_change_matches_all_if_changed(repo):
    write_file(repo, WORKFLOW, "on: push\n")

    result = run_ci(repo, "affected", "--since", "HEAD", "--all-if-changed", WORKFLOW)

    assert result.returncode == 0, result.stderr
    assert services(result) == ["app", "other"]


def test_affected_selects_nothing_for_a_change_outside_every_build(repo):
    write_file(repo, "tools/ci/ci/cli.py", "print()\n")

    result = run_ci(repo, "affected", "--since", "HEAD")

    assert result.returncode == 0, result.stderr
    assert services(result) == []



def services(result: subprocess.CompletedProcess[str]) -> list[str]:
    """The services in the matrix `ci affected` printed."""
    return [entry["service"] for entry in json.loads(result.stdout)]
