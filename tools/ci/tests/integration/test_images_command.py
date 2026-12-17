from __future__ import annotations

from pathlib import Path

import pytest

from conftest import BUILT_HERE, git, run_ci, write_file


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    write_file(tmp_path, "stacks/apps/app/docker-compose.yml", BUILT_HERE)
    write_file(tmp_path, "stacks/apps/twin/docker-compose.yml", BUILT_HERE)
    write_file(tmp_path, "stacks/apps/pulled/docker-compose.yml", "services:\n    a:\n        image: redis:7\n")
    return tmp_path


def test_images_lists_each_image_this_repository_builds_once(repo):
    result = run_ci(repo, "images")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "app\n"


def test_images_leaves_out_a_stack_git_ignores(repo):
    write_file(repo, ".gitignore", "stacks/apps/scratch/\n")
    write_file(repo, "stacks/apps/scratch/docker-compose.yml", BUILT_HERE.replace("app", "scratch"))

    result = run_ci(repo, "images")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "app\n"


def test_images_fails_naming_a_stack_whose_compose_file_is_broken(repo):
    write_file(repo, "stacks/apps/broken/docker-compose.yml", "services: [unclosed\n")

    result = run_ci(repo, "images")

    assert result.returncode == 1
    assert result.stderr.startswith("✗ broken: ")
    assert "Traceback" not in result.stderr
