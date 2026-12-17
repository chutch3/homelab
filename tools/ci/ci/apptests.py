from __future__ import annotations

import logging
import subprocess
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from ci.affected import UnitCatalog, matches_any
from ci.models import Project, SuiteKind, Tier
from ci.testing.filters import by_changes, by_path, by_tier
from ci.testing.inventory import Inventory
from ci.testing.language import Language

log = logging.getLogger(__name__)


class SuiteRunner:
    """Everything `ci test` does: pick the projects, run both languages, report.

    Lives here rather than in the CLI handler so the selection rules — including
    ``--affected``, which needs a git diff and the build matrix — are inner-ring
    logic with tests, not something only reachable through argparse.
    """

    def __init__(
        self,
        catalog: UnitCatalog,
        inventory: Inventory,
        languages: list[Language],
        repo_root: str | Path = ".",
    ) -> None:
        self._catalog = catalog
        self._inventory = inventory
        self._languages = languages
        self._root = str(repo_root)

    def select(
        self,
        path: PurePosixPath | None = None,
        since: str | None = None,
        tier: Tier | None = None,
    ) -> list[Project]:
        projects = self._inventory.projects()
        projects = by_path(projects, path)
        projects = by_changes(projects, since)
        projects = by_tier(projects, tier)
        return projects

    def affected_projects(
        self, changed: list[str], all_if_changed: Sequence[str] = ()
    ) -> list[Project]:
        """Projects a change reaches, by either route — or every project.

        A project is affected if it sits under a build context the change touched —
        which honours ``x-homelab.watch`` fan-out — *or* if the change edited a file
        inside it. The second route is what reaches projects that build no image,
        such as ``tools/ci``.

        Args:
            changed: Repo-relative paths of the changed files.
            all_if_changed: Globs that, if any changed file matches one, make
                every project affected, whether or not it builds an image.

        Returns:
            The affected projects, in inventory order.
        """
        if matches_any(changed, all_if_changed):
            return self._inventory.projects()
        contexts = [
            PurePosixPath(context)
            for entry in self._catalog.matrix(changed)
            if (context := entry["context"])
        ]
        files = [PurePosixPath(path) for path in changed]
        return [
            project
            for project in self._inventory.projects()
            if any(project.path.is_relative_to(context) for context in contexts)
            or any(file.is_relative_to(project.path) for file in files)
        ]

    def run(
        self,
        projects: list[Project],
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
