from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import BUILT_HERE, REPO_ROOT, git, run_ci, write_file

WORKFLOW = ".github/workflows/build.yml"
WATCHING = BUILT_HERE + """\
        x-homelab:
            watch: [stacks/apps/app/**, lib/*.sh, shared/**/config.toml]
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "user.name", "test")
    git(tmp_path, "config", "commit.gpgsign", "false")
    for name in ("app", "other"):
        write_file(tmp_path, f"stacks/apps/{name}/docker-compose.yml", built_here(name))
        write_file(tmp_path, f"stacks/apps/{name}/Dockerfile", "FROM scratch\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    return tmp_path


def test_affected_since_a_ref_selects_only_the_image_whose_files_changed(repo):
    write_file(repo, "stacks/apps/app/main.py", "print()\n")

    result = run_ci(repo, "affected", "--since", "HEAD")

    assert result.returncode == 0, result.stderr
    assert services(result) == ["app"]


@pytest.mark.parametrize(
    "changed, expected",
    [
        ("lib/run.sh", ["app"]),
        ("lib/vendor/run.sh", []),
        ("shared/deep/er/config.toml", ["app"]),
    ],
    ids=["star-in-its-directory", "star-does-not-cross-a-slash", "double-star-spans-directories"],
)
def test_affected_matches_watch_globs_by_directory(repo, changed, expected):
    write_file(repo, "stacks/apps/app/docker-compose.yml", WATCHING)
    git(repo, "commit", "-qam", "watch")
    write_file(repo, changed, "x\n")

    result = run_ci(repo, "affected", "--since", "HEAD")

    assert result.returncode == 0, result.stderr
    assert services(result) == expected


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


def test_every_image_in_this_repository_builds_from_a_context_and_dockerfile_that_exist():
    result = run_ci(REPO_ROOT, "affected")

    assert result.returncode == 0, result.stderr
    matrix = json.loads(result.stdout)
    assert matrix, "no images discovered"
    for entry in matrix:
        context = REPO_ROOT / entry["context"]
        assert context.is_dir(), f"{entry['service']}: no context {context}"
        dockerfile = context / (entry["dockerfile"] or "Dockerfile")
        assert dockerfile.is_file(), f"{entry['service']}: no Dockerfile {dockerfile}"


def built_here(name: str) -> str:
    """A stack whose one service builds its image from the stack's directory."""
    return BUILT_HERE.replace("app", name)


def services(result) -> list[str]:
    """The services in the matrix `ci affected` printed."""
    return [entry["service"] for entry in json.loads(result.stdout)]
