import subprocess
from pathlib import PurePosixPath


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

    def locate(self, filenames: set[str]) -> list[PurePosixPath]:
        """Find files with these names anywhere in the working tree.

        Includes tracked and untracked files git doesn't ignore, and leaves
        out files deleted from the working tree.

        Args:
            filenames: Bare filenames such as ``pyproject.toml``, matched at any depth.

        Returns:
            Sorted repo-relative paths, root-level files included.

        Raises:
            GitError: If git fails.
        """
        if not filenames:
            return []
        pathspecs = [f":(glob)**/{name}" for name in filenames]
        present = self._run_git(
            "ls-files", "--cached", "--others", "--exclude-standard", "--", *pathspecs
        )
        deleted = self._run_git("ls-files", "--deleted", "--", *pathspecs)
        return sorted(PurePosixPath(path) for path in set(present) - set(deleted))

    def tracked_files(self) -> set[PurePosixPath]:
        """List every file git tracks — what the next commit holds.

        Includes committed files and newly added ones; leaves out untracked
        files and files staged for deletion.

        Returns:
            Repo-relative paths.

        Raises:
            GitError: If git fails.
        """
        return {PurePosixPath(path) for path in self._run_git("ls-files", "--cached")}

    def changed_since(self, ref: str) -> list[PurePosixPath]:
        """List the files changed since this branch left a git ref.

        Compares against the merge-base of the ref and HEAD, so changes made on
        the ref after the branch point are left out. Includes committed,
        uncommitted and untracked changes; a moved file is listed under both
        paths.

        Args:
            ref: The git ref to compare against, e.g. ``origin/main``.

        Returns:
            Sorted, de-duplicated repo-relative paths, deleted files included.

        Raises:
            GitError: If the ref is unknown or shares no history with HEAD.
        """
        common_ref = self._merge_base(ref)
        changed = self._run_git("diff", "--name-only", "--no-renames", common_ref)
        changed.extend(self._run_git("ls-files", "--others", "--exclude-standard"))
        return sorted({PurePosixPath(path) for path in changed})
