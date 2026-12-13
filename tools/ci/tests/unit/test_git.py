from __future__ import annotations

import subprocess
from pathlib import Path, PurePosixPath

import pytest

from ci.git import GitError


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


class TestGit:
    @pytest.fixture
    def repo(self, tmp_path):
        _git(tmp_path, "init", "-q")
        _git(tmp_path, "config", "user.email", "test@example.com")
        _git(tmp_path, "config", "user.name", "test")
        _git(tmp_path, "config", "commit.gpgsign", "false")
        return tmp_path

    @pytest.fixture
    def subject(self, container, repo):
        container.config.repo_root.from_value(str(repo))
        return container.git()

    def test_locate_finds_tracked_and_untracked_files_by_name(self, subject, repo):
        (repo / "pyproject.toml").write_text("")
        (repo / "stacks/apps/warden/app").mkdir(parents=True)
        (repo / "stacks/apps/warden/app/pyproject.toml").write_text("")
        _git(repo, "add", "pyproject.toml")
        _git(repo, "commit", "-q", "-m", "init")

        assert subject.locate({"pyproject.toml"}) == [
            PurePosixPath("pyproject.toml"),
            PurePosixPath("stacks/apps/warden/app/pyproject.toml"),
        ]

    def test_locate_finds_every_requested_name(self, subject, repo):
        (repo / "app").mkdir()
        (repo / "app/pyproject.toml").write_text("")
        (repo / "app/package.json").write_text("")

        assert subject.locate({"pyproject.toml", "package.json"}) == [
            PurePosixPath("app/package.json"),
            PurePosixPath("app/pyproject.toml"),
        ]

    def test_locate_leaves_out_files_deleted_from_the_working_tree(self, subject, repo):
        (repo / "app").mkdir()
        (repo / "app/package.json").write_text("")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")
        (repo / "app/package.json").unlink()

        assert subject.locate({"package.json"}) == []

    def test_locate_raises_when_git_fails(self, container, tmp_path):
        container.config.repo_root.from_value(str(tmp_path / "not-a-repo"))

        with pytest.raises(GitError, match="git ls-files failed"):
            container.git().locate({"pyproject.toml"})

    def test_locate_leaves_out_ignored_files(self, subject, repo):
        (repo / ".gitignore").write_text(".venv/\n")
        (repo / ".venv/lib/dep").mkdir(parents=True)
        (repo / ".venv/lib/dep/pyproject.toml").write_text("")

        assert subject.locate({"pyproject.toml"}) == []

    def test_locate_returns_non_ascii_paths_unquoted(self, subject, repo):
        (repo / "café").mkdir()
        (repo / "café/pyproject.toml").write_text("")

        assert subject.locate({"pyproject.toml"}) == [
            PurePosixPath("café/pyproject.toml")
        ]

    def test_locate_matches_the_exact_filename_only(self, subject, repo):
        (repo / "pyproject.toml.bak").write_text("")
        (repo / "old-pyproject.toml").write_text("")

        assert subject.locate({"pyproject.toml"}) == []

    def test_locate_finds_nothing_when_asked_for_no_names(self, subject, repo):
        (repo / "pyproject.toml").write_text("")

        assert subject.locate(set()) == []

    def test_changed_since_lists_files_committed_since_the_ref(self, subject, repo):
        (repo / "README.md").write_text("")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")
        _git(repo, "branch", "base")
        (repo / "stacks/apps/warden/app").mkdir(parents=True)
        (repo / "stacks/apps/warden/app/main.py").write_text("")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "change warden")

        assert subject.changed_since("base") == [
            PurePosixPath("stacks/apps/warden/app/main.py")
        ]

    def test_changed_since_ignores_changes_made_on_the_ref_after_branching(
        self, subject, repo
    ):
        (repo / "README.md").write_text("")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")
        _git(repo, "branch", "base")
        _git(repo, "switch", "-q", "base")
        (repo / "upstream.py").write_text("upstream")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "moved on")
        _git(repo, "switch", "-q", "-")
        (repo / "mine.py").write_text("mine")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "my change")

        assert subject.changed_since("base") == [PurePosixPath("mine.py")]

    def test_changed_since_lists_both_paths_of_a_moved_file(self, subject, repo):
        (repo / "stacks/apps/a/app").mkdir(parents=True)
        (repo / "stacks/apps/a/app/x.py").write_text("print('x')\n")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")
        _git(repo, "branch", "base")
        (repo / "stacks/apps/b/app").mkdir(parents=True)
        _git(repo, "mv", "stacks/apps/a/app/x.py", "stacks/apps/b/app/x.py")
        _git(repo, "commit", "-q", "-m", "move x to b")

        assert subject.changed_since("base") == [
            PurePosixPath("stacks/apps/a/app/x.py"),
            PurePosixPath("stacks/apps/b/app/x.py"),
        ]

    def test_changed_since_includes_uncommitted_and_untracked_changes(
        self, subject, repo
    ):
        (repo / "modified.py").write_text("before")
        (repo / "deleted.py").write_text("doomed")
        (repo / ".gitignore").write_text(".venv/\n")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")
        _git(repo, "branch", "base")
        (repo / "modified.py").write_text("after")
        (repo / "deleted.py").unlink()
        (repo / "staged.py").write_text("staged")
        _git(repo, "add", "staged.py")
        (repo / "untracked.py").write_text("new")
        (repo / ".venv").mkdir()
        (repo / ".venv/ignored.py").write_text("ignored")

        assert subject.changed_since("base") == [
            PurePosixPath("deleted.py"),
            PurePosixPath("modified.py"),
            PurePosixPath("staged.py"),
            PurePosixPath("untracked.py"),
        ]

    def test_changed_since_lists_a_file_untracked_after_the_ref_once(
        self, subject, repo
    ):
        (repo / "x.py").write_text("one")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")
        _git(repo, "branch", "base")
        _git(repo, "rm", "-q", "--cached", "x.py")

        assert subject.changed_since("base") == [PurePosixPath("x.py")]

    def test_changed_since_raises_for_an_unknown_ref(self, subject, repo):
        (repo / "README.md").write_text("")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")

        with pytest.raises(GitError):
            subject.changed_since("no-such-ref")

    def test_changed_since_explains_a_ref_with_no_shared_history(
        self, subject, repo
    ):
        (repo / "README.md").write_text("main")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")
        _git(repo, "branch", "base")
        _git(repo, "checkout", "-q", "--orphan", "unrelated")
        _git(repo, "rm", "-q", "-r", "--cached", ".")
        (repo / "other.md").write_text("other")
        _git(repo, "add", "other.md")
        _git(repo, "commit", "-q", "-m", "unrelated root")

        with pytest.raises(GitError, match="no history in common"):
            subject.changed_since("base")
