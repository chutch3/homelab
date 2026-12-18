from __future__ import annotations

import logging
import subprocess
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from ci.affected import reach
from ci.catalog import StackCatalog, buildable
from ci.git import Git
from ci.models import SuiteKind, TestProject, Tier
from ci.testing.filters import by_changes, by_path, by_tier
from ci.testing.inventory import Inventory
from ci.testing.language import Language

log = logging.getLogger(__name__)


class SuiteRunner:
    """Chooses the test projects a run covers, and runs their suites in each project's directory."""

    def __init__(
        self,
        git: Git,
        catalog: StackCatalog,
        inventory: Inventory,
        languages: list[Language],
        repo_root: str | Path = ".",
    ) -> None:
        self._git = git
        self._catalog = catalog
        self._inventory = inventory
        self._languages = languages
        self._root = str(repo_root)

    def select(
        self,
        path: PurePosixPath | None,
        tier: Tier | None,
        *,
        since: str | None = None,
        all_if_changed: Sequence[str] = (),
    ) -> list[TestProject]:
        """The projects to run, each narrowed to the suites the tier asks for.

        Args:
            path: A repo-relative project, or a directory above projects, or
                None for every project.
            tier: The tier to run, or None for each suite's default run.
            since: A git ref; only projects a change since it reaches. None for
                every project.
            all_if_changed: Globs that, if a changed file matches one, select
                every project.

        Returns:
            The selected projects, sorted by path.

        Raises:
            SelectionError: No project is at or under ``path``.
        """
        changed = self._git.changed_files(since, all_if_changed)
        if changed is not None:
            changed = reach(buildable(self._catalog.stacks()), changed)
        return by_tier(by_changes(by_path(self._inventory.test_projects(), path), changed), tier)

    def run(
        self,
        projects: list[TestProject],
        python_opts: str,
        js_opts: str,
        tier: Tier | None,
    ) -> int:
        if not projects:
            log.info("No matching test suites.")
            return 0
        opts = {SuiteKind.PYTHON: python_opts, SuiteKind.JS: js_opts}
        failed = False
        for project in projects:
            project_dir = Path(self._root) / project.path
            for suite in project.suites:
                language = next(
                    language
                    for language in self._languages
                    if language.kind == suite.kind
                )
                log.info("==> %s : %s", project.path, language.describe(suite))
                for argv in language.build_test_commands(suite, opts[suite.kind], tier):
                    if subprocess.run(argv, cwd=project_dir, check=False).returncode:
                        failed = True
                        break
        return 1 if failed else 0
