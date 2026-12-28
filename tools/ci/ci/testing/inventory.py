from pathlib import Path, PurePosixPath

from ci.git import Git
from ci.models import Suite, TestProject
from ci.testing.language import Language


class Inventory:
    def __init__(self, git: Git, languages: list[Language], repo_root: str):
        self._git = git
        self._languages = languages
        self._root = Path(repo_root)

    def test_projects(self) -> list[TestProject]:
        """Discover every test project in the repository.

        Returns:
            Projects with at least one suite, sorted by path. A project at the
            repo root is ignored.
        """
        markers = self._git.locate([f"**/{lang.marker}" for lang in self._languages])
        suites: dict[PurePosixPath, list[Suite]] = {}
        for language in self._languages:
            depth = len(PurePosixPath(language.marker).parts)
            project_dirs = {
                marker.parents[depth - 1]
                for marker in markers
                if marker.match(language.marker)
            }
            for project_dir in sorted(project_dirs - {PurePosixPath(".")}):
                suite = language.find_suite(self._root / project_dir)

                if suite is not None:
                    suites.setdefault(project_dir, []).append(suite)

        return [
            TestProject(path=p, suites=frozenset(s)) for p, s in sorted(suites.items())
        ]
