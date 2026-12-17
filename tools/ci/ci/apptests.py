from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from ci.models import SuiteKind, TestProject, Tier
from ci.testing.language import Language

log = logging.getLogger(__name__)


class SuiteRunner:
    """Runs the test suites of the projects it is handed, in each project's directory."""

    def __init__(self, languages: list[Language], repo_root: str | Path = ".") -> None:
        self._languages = languages
        self._root = str(repo_root)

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
