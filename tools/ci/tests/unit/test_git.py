from __future__ import annotations

from pathlib import PurePosixPath

import pytest
from conftest import git, init_repo, paths

from ci.git import GitError, matches_any


class TestGit:
    @pytest.fixture
    def repo(self, tmp_path):
        return init_repo(tmp_path)

    @pytest.fixture
    def subject(self, container, repo):
        container.config.repo_root.from_value(str(repo))
        return container.git()

    def test_locate_finds_tracked_and_untracked_files_matching_a_pattern(self, subject, repo):
        (repo / "pyproject.toml").write_text("")
        (repo / "stacks/apps/warden/app").mkdir(parents=True)
        (repo / "stacks/apps/warden/app/pyproject.toml").write_text("")
        git(repo, "add", "pyproject.toml")
        git(repo, "commit", "-q", "-m", "init")

        assert subject.locate(["**/pyproject.toml"]) == [
            PurePosixPath("pyproject.toml"),
            PurePosixPath("stacks/apps/warden/app/pyproject.toml"),
        ]

    def test_locate_finds_files_matching_every_requested_pattern(self, subject, repo):
        (repo / "app").mkdir()
        (repo / "app/pyproject.toml").write_text("")
        (repo / "app/package.json").write_text("")

        assert subject.locate(["**/pyproject.toml", "**/package.json"]) == [
            PurePosixPath("app/package.json"),
            PurePosixPath("app/pyproject.toml"),
        ]

    def test_locate_keeps_a_single_star_inside_one_directory(self, subject, repo):
        for path in ("stacks/dns/docker-compose.yml", "stacks/apps/warden/docker-compose.yml"):
            (repo / path).parent.mkdir(parents=True)
            (repo / path).write_text("")

        assert subject.locate(["stacks/*/docker-compose.yml"]) == [
            PurePosixPath("stacks/dns/docker-compose.yml")
        ]

    def test_locate_leaves_out_files_deleted_from_the_working_tree(self, subject, repo):
        (repo / "app").mkdir()
        (repo / "app/package.json").write_text("")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")
        (repo / "app/package.json").unlink()

        assert subject.locate(["**/package.json"]) == []

    def test_locate_raises_when_git_fails(self, container, tmp_path):
        container.config.repo_root.from_value(str(tmp_path / "not-a-repo"))

        with pytest.raises(GitError, match="git ls-files failed"):
            container.git().locate(["**/pyproject.toml"])

    def test_locate_leaves_out_ignored_files(self, subject, repo):
        (repo / ".gitignore").write_text(".venv/\n")
        (repo / ".venv/lib/dep").mkdir(parents=True)
        (repo / ".venv/lib/dep/pyproject.toml").write_text("")

        assert subject.locate(["**/pyproject.toml"]) == []

    def test_locate_returns_non_ascii_paths_unquoted(self, subject, repo):
        (repo / "café").mkdir()
        (repo / "café/pyproject.toml").write_text("")

        assert subject.locate(["**/pyproject.toml"]) == [
            PurePosixPath("café/pyproject.toml")
        ]

    def test_locate_matches_the_exact_filename_only(self, subject, repo):
        (repo / "pyproject.toml.bak").write_text("")
        (repo / "old-pyproject.toml").write_text("")

        assert subject.locate(["**/pyproject.toml"]) == []

    def test_locate_finds_nothing_when_asked_for_no_patterns(self, subject, repo):
        (repo / "pyproject.toml").write_text("")

        assert subject.locate([]) == []

    def test_locate_without_untracked_lists_committed_files(self, subject, repo):
        (repo / "README.md").write_text("")
        git(repo, "add", "README.md")
        git(repo, "commit", "-q", "-m", "init")

        assert subject.locate(["README.md"], include_untracked=False) == [PurePosixPath("README.md")]

    def test_locate_without_untracked_lists_files_added_but_not_yet_committed(self, subject, repo):
        (repo / "README.md").write_text("")
        git(repo, "add", "README.md")

        assert subject.locate(["README.md"], include_untracked=False) == [PurePosixPath("README.md")]

    def test_locate_without_untracked_leaves_out_untracked_files(self, subject, repo):
        (repo / "stacks/apps/companion").mkdir(parents=True)
        (repo / "stacks/apps/companion/docker-compose.yml").write_text("")

        assert subject.locate(["stacks/apps/*/docker-compose.yml"], include_untracked=False) == []

    def test_locate_without_untracked_leaves_out_files_staged_for_deletion(self, subject, repo):
        (repo / "stacks/apps/gone").mkdir(parents=True)
        (repo / "stacks/apps/gone/docker-compose.yml").write_text("")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")
        git(repo, "rm", "-q", "stacks/apps/gone/docker-compose.yml")

        assert subject.locate(["stacks/apps/*/docker-compose.yml"], include_untracked=False) == []

    def test_changed_files_lists_files_committed_since_the_ref(self, subject, repo):
        (repo / "README.md").write_text("")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")
        git(repo, "branch", "base")
        (repo / "stacks/apps/warden/app").mkdir(parents=True)
        (repo / "stacks/apps/warden/app/main.py").write_text("")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "change warden")

        assert subject.changed_files("base") == [
            PurePosixPath("stacks/apps/warden/app/main.py")
        ]

    def test_changed_files_ignores_changes_made_on_the_ref_after_branching(
        self, subject, repo
    ):
        (repo / "README.md").write_text("")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")
        git(repo, "branch", "base")
        git(repo, "switch", "-q", "base")
        (repo / "upstream.py").write_text("upstream")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "moved on")
        git(repo, "switch", "-q", "-")
        (repo / "mine.py").write_text("mine")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "my change")

        assert subject.changed_files("base") == [PurePosixPath("mine.py")]

    def test_changed_files_lists_both_paths_of_a_moved_file(self, subject, repo):
        (repo / "stacks/apps/a/app").mkdir(parents=True)
        (repo / "stacks/apps/a/app/x.py").write_text("print('x')\n")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")
        git(repo, "branch", "base")
        (repo / "stacks/apps/b/app").mkdir(parents=True)
        git(repo, "mv", "stacks/apps/a/app/x.py", "stacks/apps/b/app/x.py")
        git(repo, "commit", "-q", "-m", "move x to b")

        assert subject.changed_files("base") == [
            PurePosixPath("stacks/apps/a/app/x.py"),
            PurePosixPath("stacks/apps/b/app/x.py"),
        ]

    def test_changed_files_includes_uncommitted_and_untracked_changes(
        self, subject, repo
    ):
        (repo / "modified.py").write_text("before")
        (repo / "deleted.py").write_text("doomed")
        (repo / ".gitignore").write_text(".venv/\n")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")
        git(repo, "branch", "base")
        (repo / "modified.py").write_text("after")
        (repo / "deleted.py").unlink()
        (repo / "staged.py").write_text("staged")
        git(repo, "add", "staged.py")
        (repo / "untracked.py").write_text("new")
        (repo / ".venv").mkdir()
        (repo / ".venv/ignored.py").write_text("ignored")

        assert subject.changed_files("base") == [
            PurePosixPath("deleted.py"),
            PurePosixPath("modified.py"),
            PurePosixPath("staged.py"),
            PurePosixPath("untracked.py"),
        ]

    def test_changed_files_lists_a_file_untracked_after_the_ref_once(
        self, subject, repo
    ):
        (repo / "x.py").write_text("one")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")
        git(repo, "branch", "base")
        git(repo, "rm", "-q", "--cached", "x.py")

        assert subject.changed_files("base") == [PurePosixPath("x.py")]

    def test_changed_files_is_everything_for_an_unknown_ref(self, subject, repo):
        (repo / "README.md").write_text("")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")

        assert subject.changed_files("no-such-ref") is None

    def test_changed_files_is_everything_and_says_why_for_a_ref_with_no_shared_history(
        self, subject, repo, caplog
    ):
        (repo / "README.md").write_text("main")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")
        git(repo, "branch", "base")
        git(repo, "checkout", "-q", "--orphan", "unrelated")
        git(repo, "rm", "-q", "-r", "--cached", ".")
        (repo / "other.md").write_text("other")
        git(repo, "add", "other.md")
        git(repo, "commit", "-q", "-m", "unrelated root")

        assert subject.changed_files("base") is None
        assert "base has no history in common with HEAD" in caplog.text

    def test_changed_files_is_everything_without_a_ref(self, subject):
        assert subject.changed_files(None) is None

    def test_changed_files_is_everything_for_the_null_sha(self, subject):
        assert subject.changed_files("0" * 40) is None

    def test_changed_files_is_everything_when_a_change_matches_an_all_if_changed_glob(
        self, subject, repo
    ):
        committed(repo, "README.md")
        (repo / ".github/workflows").mkdir(parents=True)
        (repo / ".github/workflows/build.yml").write_text("on: push\n")

        assert subject.changed_files("HEAD", [".github/workflows/*.yml"]) is None

    def test_changed_files_lists_the_changes_when_none_matches_an_all_if_changed_glob(
        self, subject, repo
    ):
        committed(repo, "README.md")
        (repo / "main.py").write_text("")

        assert subject.changed_files("HEAD", [".github/workflows/*.yml"]) == [
            PurePosixPath("main.py")
        ]


@pytest.mark.parametrize(
    "path, glob, expected",
    [
        ("lib/run.sh", "lib/*.sh", True),
        ("lib/vendor/run.sh", "lib/*.sh", False),
        ("shared/deep/er/config.toml", "shared/**/config.toml", True),
        ("shared/config.toml", "shared/**/config.toml", True),
        ("stacks/apps/warden-other/x", "stacks/apps/warden/**", False),
    ],
    ids=[
        "star-in-its-directory",
        "star-does-not-cross-a-slash",
        "double-star-spans-directories",
        "double-star-spans-none",
        "subtree-is-not-a-prefix",
    ],
)
def test_matches_any_matches_globs_by_directory(path, glob, expected):
    assert matches_any(paths(path), [glob]) is expected


def test_matches_any_is_true_when_only_a_later_glob_matches():
    assert matches_any(paths("docs/index.md"), [".github/**", "docs/*.md"])


def test_matches_any_with_no_globs_matches_nothing():
    assert not matches_any(paths("docs/index.md"), [])


def committed(repo, path: str) -> None:
    """Commit one empty file, so HEAD exists to compare against."""
    (repo / path).write_text("")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
