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
            Projects with at least one suite, sorted by path. Root-level manifests
            are ignored.
        """
        manifests = self._git.locate(
            [f"**/{lang.manifest}" for lang in self._languages]
        )
        suites: dict[PurePosixPath, list[Suite]] = {}
        for language in self._languages:
            for manifest in manifests:
                if (
                    manifest.name != language.manifest
                    or manifest.parent == PurePosixPath(".")
                ):
                    continue
                suite = language.find_suite(self._root / manifest.parent)

                if suite is not None:
                    suites.setdefault(manifest.parent, []).append(suite)

        return [
            TestProject(path=p, suites=frozenset(s)) for p, s in sorted(suites.items())
        ]
