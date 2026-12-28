from __future__ import annotations

from pathlib import PurePosixPath
from unittest.mock import create_autospec

import pytest
from ci.git import Git
from ci.models import SuiteKind, TestGroup, TestProject, Tier
from ci.testing.language import Language
from conftest import ROOT
from dependency_injector import providers
from factories import SuiteFactory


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

        projects = subject.test_projects()

        assert projects == [
            TestProject(
                path=PurePosixPath("stacks/apps/beholder/app"),
                suites=frozenset(
                    {python.find_suite.return_value, js.find_suite.return_value}
                ),
            )
        ]

        mock_git.locate.assert_called_once_with(
            ["**/pyproject.toml", "**/package.json"]
        )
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

        projects = subject.test_projects()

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

        projects = subject.test_projects()

        assert [project.path for project in projects] == [
            PurePosixPath("stacks/apps/beholder/app"),
            PurePosixPath("stacks/apps/warden/app"),
        ]

    def test_projects_find_the_project_a_nested_manifest_marks_once(
        self, container, mock_git
    ):
        bash = create_autospec(Language, instance=True)
        bash.manifest = "tests/*/*.bats"
        bash.find_suite.return_value = SuiteFactory.build(
            kind=SuiteKind.BASH, groups=frozenset({TestGroup(Tier.UNIT, None)})
        )
        mock_git.locate.return_value = [
            PurePosixPath("stacks/apps/kiwix/tests/unit/a_test.bats"),
            PurePosixPath("stacks/apps/kiwix/tests/unit/b_test.bats"),
            PurePosixPath("stacks/apps/kiwix/tests/helper.bats"),
        ]

        with container.override_providers(languages=providers.List(bash), git=mock_git):
            projects = container.inventory().test_projects()

        assert projects == [
            TestProject(
                path=PurePosixPath("stacks/apps/kiwix"),
                suites=frozenset({bash.find_suite.return_value}),
            )
        ]
        mock_git.locate.assert_called_once_with(["**/tests/*/*.bats"])
        bash.find_suite.assert_called_once_with(ROOT / "stacks/apps/kiwix")
