import logging
import subprocess
from collections.abc import Collection, Sequence
from pathlib import PurePosixPath

log = logging.getLogger(__name__)


def matches_any(changed_files: Collection[PurePosixPath], globs: Sequence[str]) -> bool:
    """True if any changed file matches any of the globs.

    ``*`` stays inside one directory; ``**`` spans any number of them, including none.
    """
    return any(path.full_match(glob) for glob in globs for path in changed_files)


class GitError(Exception):
    """A git command failed.

    Attributes:
        returncode: The exit code git returned.
    """

    def __init__(self, message: str, returncode: int) -> None:
        super().__init__(message)
        self.returncode = returncode


class Git:
    """Reads the repository's state by running git."""

    def __init__(self, repo_root: str) -> None:
        """Create a git client for one repository.

        Args:
            repo_root: Path to the repository's working tree.
        """
        self._repo_root = repo_root

    def _run_git(self, *args: str) -> list[str]:
        """Run a git command in the repository and return its output lines.

        Args:
            *args: The git subcommand and its arguments.

        Returns:
            The non-empty lines git printed, with paths left unquoted.

        Raises:
            GitError: If git exits with a non-zero status.
        """
        result = subprocess.run(
            ["git", "-c", "core.quotePath=false", "-C", self._repo_root, *args],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise GitError(
                f"git {args[0]} failed: {result.stderr.strip()}", result.returncode
            )
        return [line for line in result.stdout.splitlines() if line]

    def _merge_base(self, ref: str) -> str:
        """Find the commit where HEAD's history and the ref's last met.

        Args:
            ref: The git ref to compare HEAD with.

        Returns:
            The merge-base commit's hash.

        Raises:
            GitError: If the ref is unknown or shares no history with HEAD.
        """
        try:
            [commit] = self._run_git("merge-base", ref, "HEAD")
        except GitError as error:
            if error.returncode == 1:  # merge-base's answer for "no common commit"
                raise GitError(
                    f"{ref} has no history in common with HEAD", error.returncode
                ) from None
            raise
        return commit

    def locate(
        self, patterns: Collection[str], *, include_untracked: bool = True
    ) -> list[PurePosixPath]:
        """Find the working tree's files matching these globs.

        Leaves out files git ignores and files deleted from the working tree.

        Args:
            patterns: Repo-relative globs. ``*`` stays inside one directory;
                ``**`` spans any number, e.g. ``**/pyproject.toml``.
            include_untracked: False keeps only the files git tracks — what the
                next commit holds.

        Returns:
            Sorted repo-relative paths.

        Raises:
            GitError: If git fails.
        """
        if not patterns:
            return []
        pathspecs = [f":(glob){pattern}" for pattern in patterns]
        listing = ["--cached", "--others", "--exclude-standard"] if include_untracked else ["--cached"]
        present = self._run_git("ls-files", *listing, "--", *pathspecs)
        deleted = self._run_git("ls-files", "--deleted", "--", *pathspecs)
        return sorted(PurePosixPath(path) for path in set(present) - set(deleted))

    def changed_files(
        self, since: str | None, all_if_changed: Sequence[str] = ()
    ) -> list[PurePosixPath] | None:
        """List the files changed since this branch left a git ref.

        Compares against the merge-base of the ref and HEAD, so changes made on
        the ref after the branch point are left out. Includes committed,
        uncommitted and untracked changes; a moved file is listed under both
        paths.

        Args:
            since: The git ref to compare against, e.g. ``origin/main``.
            all_if_changed: Globs that, if a changed file matches one, make
                everything count as changed.

        Returns:
            Sorted, de-duplicated repo-relative paths, deleted files included;
            or None when everything counts as changed: no ref, the null SHA of
            a branch's first push, a ref git cannot diff against (logged), or a
            change matching an ``all_if_changed`` glob.

        Raises:
            GitError: If git fails after finding where the branch left the ref.
        """
        if since is None or set(since) == {"0"}:
            return None
        try:
            common_ref = self._merge_base(since)
        except GitError as error:
            log.info("%s; treating everything as changed", error)
            return None
        changed = self._run_git("diff", "--name-only", "--no-renames", common_ref)
        changed.extend(self._run_git("ls-files", "--others", "--exclude-standard"))
        files = sorted({PurePosixPath(path) for path in changed})
        if matches_any(files, all_if_changed):
            return None
        return files
