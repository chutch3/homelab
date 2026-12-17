"""Tests for the app test-suite runner (the `ci test` logic).

:class:`SuiteRunner` runs real ``sh`` commands in ``tmp_path``.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from unittest.mock import create_autospec

import pytest
from factories import TestProjectFactory, SuiteFactory

from ci.models import SuiteKind, TestGroup, Tier
from ci.testing.language import PythonLanguage


class TestSuiteRunner:
    """`SuiteRunner` — running the suites of the projects it is handed."""

    PY = "stacks/apps/warden/app"

    @pytest.fixture
    def mock_python(self):
        language = create_autospec(PythonLanguage, instance=True)
        language.kind = SuiteKind.PYTHON
        return language

    @pytest.fixture
    def subject(self, container, mock_python, tmp_path):
        container.config.repo_root.from_value(str(tmp_path))
        with container.override_providers(languages=[mock_python]):
            yield container.suite_runner()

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

        result = subject.run([project], python_opts="-x", js_opts="", tier=Tier.UNIT)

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

        result = subject.run([project], python_opts="", js_opts="", tier=None)

        assert result == 1
        assert not (project_dir / "ran.txt").exists()

    def test_run_reports_when_there_is_nothing_to_run(self, subject, caplog):
        result = subject.run([], python_opts="", js_opts="", tier=None)

        assert result == 0
        assert caplog.messages == ["No matching test suites."]
