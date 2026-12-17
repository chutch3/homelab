from __future__ import annotations

from pathlib import PurePosixPath
from unittest.mock import create_autospec

import pytest
from conftest import ROOT
from dependency_injector import providers
from factories import SuiteFactory

from ci.git import Git
from ci.models import SuiteKind, TestGroup, TestProject, Tier
from ci.testing.language import Language


class TestInventory:
    @pytest.fixture
    def mock_git(self):
        return create_autospec(Git, instance=True)

    @pytest.fixture
    def mock_languages(self):
        python = create_autospec(Language, instance=True)
        python.manifest = "pyproject.toml"

        js = create_autospec(Language, instance=True)
        js.manifest = "package.json"
        return (python, js)

    @pytest.fixture
    def subject(self, container, mock_git, mock_languages):
        with container.override_providers(
            languages=providers.List(*mock_languages), git=mock_git
        ):
            yield container.inventory()

    def test_projects_groups_suites_by_manifest_dir(
        self, subject, mock_git, mock_languages
    ):
        mock_git.locate.return_value = [
            PurePosixPath("pyproject.toml"),
            PurePosixPath("stacks/apps/beholder/app/package.json"),
            PurePosixPath("stacks/apps/beholder/app/pyproject.toml"),
        ]
        (python, js) = mock_languages

        python.find_suite.return_value = SuiteFactory.build(
            kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(Tier.UNIT, None)})
        )
        js.find_suite.return_value = SuiteFactory.build(
            kind=SuiteKind.JS, groups=frozenset({TestGroup(None, None)})
        )

        projects = subject.projects()

        assert projects == [
            TestProject(
                path=PurePosixPath("stacks/apps/beholder/app"),
                suites=frozenset(
                    {python.find_suite.return_value, js.find_suite.return_value}
                ),
            )
        ]

        mock_git.locate.assert_called_once_with(["**/pyproject.toml", "**/package.json"])
        python.find_suite.assert_called_once_with(ROOT / "stacks/apps/beholder/app")
        js.find_suite.assert_called_once_with(ROOT / "stacks/apps/beholder/app")

    def test_projects_skips_languages_that_find_no_suite(
        self, subject, mock_git, mock_languages
    ):
        mock_git.locate.return_value = [
            PurePosixPath("stacks/apps/beholder/app/package.json"),
            PurePosixPath("stacks/apps/beholder/app/pyproject.toml"),
            PurePosixPath("stacks/apps/warden/app/pyproject.toml"),
        ]
        (python, js) = mock_languages
        python.find_suite.return_value = None
        js.find_suite.return_value = SuiteFactory.build(
            kind=SuiteKind.JS, groups=frozenset({TestGroup(None, None)})
        )

        projects = subject.projects()

        assert projects == [
            TestProject(
                path=PurePosixPath("stacks/apps/beholder/app"),
                suites=frozenset({js.find_suite.return_value}),
            )
        ]

    def test_projects_are_sorted_by_path(self, subject, mock_git, mock_languages):
        mock_git.locate.return_value = [
            PurePosixPath("stacks/apps/warden/app/pyproject.toml"),
            PurePosixPath("stacks/apps/beholder/app/pyproject.toml"),
        ]
        (python, _) = mock_languages
        python.find_suite.return_value = SuiteFactory.build(
            kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(Tier.UNIT, None)})
        )

        projects = subject.projects()

        assert [project.path for project in projects] == [
            PurePosixPath("stacks/apps/beholder/app"),
            PurePosixPath("stacks/apps/warden/app"),
        ]

    def test_projects_changed_keeps_only_those_owning_a_changed_file(
        self, subject, mock_git, mock_languages
    ):
        self._discover(mock_git, mock_languages, "stacks/apps/warden/app", "stacks/apps/disktracker/backend")

        projects = subject.projects(changed=paths("stacks/apps/warden/app/src/warden/quota.py", "README.md"))

        assert [p.path for p in projects] == paths("stacks/apps/warden/app")

    def test_projects_changed_gives_a_file_in_a_nested_project_to_the_innermost_only(
        self, subject, mock_git, mock_languages
    ):
        """A frontend change shouldn't run the Python service it sits inside."""
        self._discover(
            mock_git, mock_languages,
            "stacks/apps/takeout-manager/manager", "stacks/apps/takeout-manager/manager/frontend",
        )

        projects = subject.projects(
            changed=paths("stacks/apps/takeout-manager/manager/frontend/src/App.vue")
        )

        assert [p.path for p in projects] == paths("stacks/apps/takeout-manager/manager/frontend")

    def test_projects_changed_keeps_every_project_under_a_changed_directory(
        self, subject, mock_git, mock_languages
    ):
        self._discover(
            mock_git, mock_languages,
            "stacks/apps/takeout-manager/manager",
            "stacks/apps/takeout-manager/manager/frontend",
            "stacks/apps/warden/app",
        )

        projects = subject.projects(changed=paths("stacks/apps/takeout-manager/manager"))

        assert [p.path for p in projects] == paths(
            "stacks/apps/takeout-manager/manager", "stacks/apps/takeout-manager/manager/frontend"
        )

    def test_projects_changed_with_nothing_changed_keeps_none(
        self, subject, mock_git, mock_languages
    ):
        self._discover(mock_git, mock_languages, "stacks/apps/warden/app")

        assert subject.projects(changed=[]) == []

    def test_projects_changed_keeps_path_order_whatever_order_changes_arrive(
        self, subject, mock_git, mock_languages
    ):
        dirs = [f"stacks/apps/app{n}/app" for n in range(20)]
        self._discover(mock_git, mock_languages, *dirs)

        projects = subject.projects(changed=paths(*(f"{d}/main.py" for d in reversed(dirs))))

        assert [p.path for p in projects] == paths(*sorted(dirs))

    def _discover(self, mock_git, mock_languages, *dirs: str) -> None:
        """Have git find a Python project with a unit suite in each directory."""
        mock_git.locate.return_value = [PurePosixPath(d) / "pyproject.toml" for d in dirs]
        (python, _) = mock_languages
        python.find_suite.return_value = SuiteFactory.build(
            kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(Tier.UNIT, None)})
        )


def paths(*changed: str) -> list[PurePosixPath]:
    """Repo-relative paths."""
    return [PurePosixPath(p) for p in changed]
