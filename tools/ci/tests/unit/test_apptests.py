"""Tests for the app test-suite runner (the `ci test` logic).

:class:`SuiteRunner` runs real ``sh`` commands in ``tmp_path``.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from unittest.mock import Mock, create_autospec

import pytest
from ci.models import Suite, SuiteKind, TestGroup, TestProject, Tier
from ci.testing.filters import SelectionError
from ci.testing.inventory import Inventory
from ci.testing.language import AnsibleLanguage, PythonLanguage
from conftest import paths
from factories import SuiteFactory, TestProjectFactory

TIERED = Suite(
    SuiteKind.PYTHON,
    frozenset({TestGroup(Tier.UNIT, None), TestGroup(Tier.INTEGRATION, None)}),
)
WARDEN_APP = TestProject(PurePosixPath("stacks/apps/warden/app"), frozenset({TIERED}))
TOOLS_CI = TestProject(PurePosixPath("tools/ci"), frozenset({TIERED}))


class TestSuiteRunner:
    """`SuiteRunner` — running the suites of the projects it is handed."""

    PY = "stacks/apps/warden/app"
    ANSIBLE = "ansible"

    @pytest.fixture
    def mock_python(self):
        language = create_autospec(PythonLanguage, instance=True)
        language.kind = SuiteKind.PYTHON
        return language

    @pytest.fixture
    def mock_ansible(self):
        language = create_autospec(AnsibleLanguage, instance=True)
        language.kind = SuiteKind.ANSIBLE
        return language

    @pytest.fixture
    def subject(self, container, mock_python, mock_ansible, tmp_path):
        container.config.repo_root.from_value(str(tmp_path))
        with container.override_providers(languages=[mock_python, mock_ansible]):
            yield container.suite_runner()

    @pytest.fixture
    def mock_inventory(self):
        inventory = Mock(spec=Inventory)
        inventory.test_projects.return_value = [WARDEN_APP, TOOLS_CI]
        return inventory

    @pytest.fixture
    def selector(self, container, memory_git, mock_inventory):
        with container.override_providers(git=memory_git, inventory=mock_inventory):
            yield container.suite_runner()

    def test_select_without_a_ref_narrows_every_project_to_the_path_and_tier(
        self, selector
    ):
        [warden] = selector.select(PurePosixPath("stacks/apps"), Tier.UNIT)

        assert warden.path == WARDEN_APP.path
        assert {g.tier for s in warden.suites for g in s.groups} == {Tier.UNIT}

    def test_select_since_a_ref_keeps_the_projects_a_change_edits(
        self, selector, memory_git
    ):
        memory_git.changed_files.return_value = paths("tools/ci/ci/cli.py")

        selected = selector.select(
            None, None, since="main", all_if_changed=[".github/**"]
        )

        memory_git.changed_files.assert_called_once_with("main", [".github/**"])
        assert [p.path for p in selected] == [TOOLS_CI.path]

    def test_select_raises_for_a_path_with_no_projects_even_when_nothing_changed(
        self, selector, memory_git
    ):
        memory_git.changed_files.return_value = []

        assert selector.select(PurePosixPath("tools/ci"), None, since="main") == []
        with pytest.raises(SelectionError, match="no projects at nowhere"):
            selector.select(PurePosixPath("nowhere"), None, since="main")

    def test_run_announces_and_runs_each_suites_commands_in_its_project_dir(
        self, subject, mock_python, tmp_path, caplog
    ):
        project_dir = tmp_path / self.PY
        project_dir.mkdir(parents=True)
        suite = SuiteFactory.build(
            kind=SuiteKind.PYTHON,
            groups=frozenset({TestGroup(Tier.UNIT, PurePosixPath("tests/unit"))}),
        )
        project = TestProjectFactory.build(
            path=PurePosixPath(self.PY), suites=frozenset({suite})
        )
        mock_python.build_test_commands.return_value = [["sh", "-c", "pwd > ran.txt"]]
        mock_python.describe.return_value = "unit"

        result = subject.run([project], opts={SuiteKind.PYTHON: "-x"}, tier=Tier.UNIT)

        assert result == 0
        assert (project_dir / "ran.txt").read_text().strip() == str(project_dir)
        mock_python.build_test_commands.assert_called_once_with(suite, "-x", Tier.UNIT)
        assert caplog.messages == [f"==> {self.PY} : unit"]

    def test_run_stops_a_suite_at_its_first_failed_command_and_returns_1(
        self, subject, mock_python, tmp_path
    ):
        project_dir = tmp_path / self.PY
        project_dir.mkdir(parents=True)
        suite = SuiteFactory.build(kind=SuiteKind.PYTHON)
        project = TestProjectFactory.build(
            path=PurePosixPath(self.PY), suites=frozenset({suite})
        )
        mock_python.build_test_commands.return_value = [
            ["sh", "-c", "exit 3"],
            ["sh", "-c", "touch ran.txt"],
        ]

        result = subject.run([project], opts={}, tier=None)

        assert result == 1
        assert not (project_dir / "ran.txt").exists()

    def test_run_gives_each_suite_only_its_own_languages_opts(
        self, subject, mock_ansible, tmp_path
    ):
        (tmp_path / self.ANSIBLE).mkdir()
        suite = SuiteFactory.build(kind=SuiteKind.ANSIBLE)
        project = TestProjectFactory.build(
            path=PurePosixPath(self.ANSIBLE), suites=frozenset({suite})
        )
        mock_ansible.build_test_commands.return_value = [["true"]]

        result = subject.run(
            [project],
            opts={SuiteKind.PYTHON: "-x", SuiteKind.ANSIBLE: "-v"},
            tier=None,
        )

        assert result == 0
        mock_ansible.build_test_commands.assert_called_once_with(suite, "-v", None)

    def test_run_reports_when_there_is_nothing_to_run(self, subject, caplog):
        result = subject.run([], opts={}, tier=None)

        assert result == 0
        assert caplog.messages == ["No matching test suites."]
