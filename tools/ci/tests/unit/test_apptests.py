"""Tests for the app test-suite runner (the `ci test` logic).

:class:`SuiteRunner` runs real ``sh`` commands in ``tmp_path``.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from unittest.mock import create_autospec, patch

import pytest
from conftest import ROOT
from factories import ProjectFactory, SuiteFactory

from ci.models import SuiteKind, TestGroup, Tier
from ci.testing.inventory import Inventory
from ci.testing.language import PythonLanguage


class TestSuiteRunner:
    """`SuiteRunner` — the whole `ci test` decision, moved out of the CLI handler."""

    PY = "stacks/apps/warden/app"
    BUILDABLE = (
        "services:\n  warden:\n    image: ghcr.io/ns/warden:1.0.0\n"
        "    build: { context: ., dockerfile: Dockerfile }\n"
    )

    @pytest.fixture
    def mock_inventory(self):
        return create_autospec(Inventory, instance=True)

    @pytest.fixture
    def mock_python(self):
        language = create_autospec(PythonLanguage, instance=True)
        language.kind = SuiteKind.PYTHON
        return language

    @pytest.fixture
    def subject(self, container, mock_inventory, mock_python, tmp_path):
        container.config.repo_root.from_value(str(tmp_path))
        with container.override_providers(
            inventory=mock_inventory,
            languages=[mock_python],
        ):
            yield container.suite_runner()

    @patch("ci.apptests.by_path", autospec=True)
    @patch("ci.apptests.by_changes", autospec=True)
    @patch("ci.apptests.by_tier", autospec=True)
    def test_select_should_apply_each_filter_return_applicable_projects(
        self,
        mock_by_tier,
        mock_by_changes,
        mock_by_path,
        subject,
        mock_inventory,
    ):
        expected_projects = [ProjectFactory.build()]
        mock_inventory.projects.return_value = expected_projects

        mock_by_path.return_value = expected_projects
        mock_by_changes.return_value = expected_projects
        mock_by_tier.return_value = expected_projects

        actual = subject.select(
            path=PurePosixPath("stacks/apps"), since="HEAD", tier=Tier.UNIT
        )
        assert actual == expected_projects

        mock_by_path.assert_called_once_with(
            expected_projects, PurePosixPath("stacks/apps")
        )
        mock_by_changes.assert_called_once_with(expected_projects, "HEAD")
        mock_by_tier.assert_called_once_with(expected_projects, Tier.UNIT)

    def test_a_project_is_affected_when_the_diff_edits_a_file_inside_it(
        self, subject, mock_inventory
    ):
        warden = ProjectFactory.build(path=PurePosixPath(self.PY))
        mock_inventory.projects.return_value = [warden]

        assert subject.affected_projects([f"{self.PY}/main.py"]) == [warden]

    def test_a_project_is_not_affected_by_an_unrelated_change(
        self, subject, mock_inventory
    ):
        mock_inventory.projects.return_value = [
            ProjectFactory.build(path=PurePosixPath(self.PY))
        ]

        assert subject.affected_projects(["docs/readme.md"]) == []

    def test_a_prefix_that_is_not_a_directory_boundary_does_not_count(
        self, subject, mock_inventory
    ):
        mock_inventory.projects.return_value = [
            ProjectFactory.build(path=PurePosixPath("a/warden"))
        ]

        assert subject.affected_projects(["a/warden-other/x.py"]) == []

    def test_a_project_is_affected_through_the_build_context_it_sits_under(
        self, container, filesystem, mock_inventory
    ):
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/warden/docker-compose.yml", self.BUILDABLE.encode()
        )
        warden = ProjectFactory.build(path=PurePosixPath(self.PY))
        mock_inventory.projects.return_value = [warden]
        with container.override_providers(inventory=mock_inventory):
            runner = container.suite_runner()
        # The compose file sits outside the project but inside its build context,
        # so only the context route can reach the project.
        assert runner.affected_projects(["stacks/apps/warden/docker-compose.yml"]) == [
            warden
        ]

    def test_a_project_that_builds_no_image_is_still_reached_by_a_path_edit(
        self, subject, mock_inventory
    ):
        ci = ProjectFactory.build(path=PurePosixPath("tools/ci"))
        mock_inventory.projects.return_value = [ci]

        assert subject.affected_projects(["tools/ci/ci/stackgraph.py"]) == [ci]

    def test_every_project_is_affected_when_a_change_matches_all_if_changed(
        self, subject, mock_inventory
    ):
        everything = [
            ProjectFactory.build(path=PurePosixPath(self.PY)),
            ProjectFactory.build(path=PurePosixPath("tools/ci")),
        ]
        mock_inventory.projects.return_value = everything

        assert (
            subject.affected_projects(
                [".github/workflows/build.yml"], [".github/workflows/*.yml"]
            )
            == everything
        )

    def test_run_announces_and_runs_each_suites_commands_in_its_project_dir(
        self, subject, mock_python, tmp_path, caplog
    ):
        project_dir = tmp_path / self.PY
        project_dir.mkdir(parents=True)
        suite = SuiteFactory.build(
            kind=SuiteKind.PYTHON,
            groups=frozenset({TestGroup(Tier.UNIT, PurePosixPath("tests/unit"))}),
        )
        project = ProjectFactory.build(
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
        project = ProjectFactory.build(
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
