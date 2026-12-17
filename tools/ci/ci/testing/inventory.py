from collections.abc import Collection
from pathlib import Path, PurePosixPath

from ci.git import Git
from ci.models import Suite, TestProject
from ci.testing.language import Language


class Inventory:
    def __init__(self, git: Git, languages: list[Language], repo_root: str):
        self._git = git
        self._languages = languages
        self._root = Path(repo_root)

    def projects(
        self, *, changed: Collection[PurePosixPath] | None = None
    ) -> list[TestProject]:
        """Discover the test projects in the repository.

        Args:
            changed: Only the projects these repo-relative paths reach: the
                innermost project containing each, and every project under it
                (a changed directory, such as an image's build context). None
                keeps every project.

        Returns:
            Projects with at least one suite, sorted by path. Root-level manifests are ignored.
        """
        projects = self._discovered()
        if changed is None:
            return projects
        dirs = {p.path for p in projects}
        reached: set[PurePosixPath] = set()
        for path in changed:
            reached |= {d for d in dirs if d.is_relative_to(path)}
            if owner := next((d for d in path.parents if d in dirs), None):
                reached.add(owner)
        return [p for p in projects if p.path in reached]

    def _discovered(self) -> list[TestProject]:
        """Every test project, sorted by path."""
        manifests = self._git.locate([f"**/{l.manifest}" for l in self._languages])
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

        return [TestProject(path=p, suites=frozenset(s)) for p, s in sorted(suites.items())]
