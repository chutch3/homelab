from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Generator
from dataclasses import replace
from pathlib import PurePosixPath
from unittest.mock import Mock, call, patch

import pytest
from dependency_injector import providers
from conftest import make_service, make_stack
from factories import SuiteFactory

from ci.apptests import SuiteRunner
from ci.cli import (
    main,
)
from ci.deploy import DeployPlanner
from ci.gc import RegistryGc
from ci.idempotence import IdempotenceCheck
from ci.models import SuiteKind, TestGroup, TestProject, Tier
from ci.git import Git, GitError
from ci.catalog import StackCatalog, UnresolvedGraph
from ci.testing.inventory import Inventory


WARDEN_AND_FIBER = {
    name: make_stack(name, services=(make_service(name),)) for name in ("warden", "fiber")
}

WARDEN_APP = TestProject(
    path=PurePosixPath("stacks/apps/warden/app"),
    suites=frozenset(
        {
            SuiteFactory.build(
                kind=SuiteKind.PYTHON,
                groups=frozenset(
                    {TestGroup(Tier.INTEGRATION, None), TestGroup(Tier.UNIT, None)}
                ),
            )
        }
    ),
)
FIBER_APP = replace(WARDEN_APP, path=PurePosixPath("stacks/apps/fiber/app"))
ALL_PROJECTS = [FIBER_APP, WARDEN_APP]

@pytest.fixture
def mock_suite_runner() -> Mock:
    mock = Mock(spec=SuiteRunner)
    return mock


@pytest.fixture
def mock_registry_gc() -> Mock:
    mock = Mock(spec=RegistryGc)
    return mock


@pytest.fixture
def mock_idepotence_check() -> Mock:
    mock = Mock(spec=IdempotenceCheck)
    return mock


@pytest.fixture
def mock_deploy_planner() -> Mock:
    mock = Mock(spec=DeployPlanner)
    return mock


@pytest.fixture
def mock_stack_catalog() -> Mock:
    mock = Mock(spec=StackCatalog)
    return mock


@pytest.fixture
def mock_inventory() -> Mock:
    return Mock(spec=Inventory)


@pytest.fixture
def mock_git() -> Mock:
    git = Mock(spec=Git)
    git.changed_files.return_value = None
    return git


@pytest.fixture
def fake_ratchet() -> frozenset[str]:
    return frozenset({"stack1", "stack2"})


@pytest.fixture
def subject_with_args(
    container,
    mock_suite_runner,
    mock_registry_gc,
    mock_idepotence_check,
    mock_deploy_planner,
    mock_stack_catalog,
    mock_inventory,
    mock_git,
    fake_ratchet,
) -> Generator[Callable[[list[str] | None], int], None, None]:
    original_argv = sys.argv.copy()

    with container.override_providers(
        suite_runner=mock_suite_runner,
        registry_gc=mock_registry_gc,
        idempotence=mock_idepotence_check,
        planner=mock_deploy_planner,
        stack_catalog=mock_stack_catalog,
        git=mock_git,
        inventory=mock_inventory,
        ratchet=providers.Object(fake_ratchet),
    ):

        def invoke_subject(args: list[str] | None = None) -> int:
            if args is not None:
                sys.argv = args
            return main(container)

        yield invoke_subject

        sys.argv = original_argv
        container.unwire()


def test_affected_command_prints_the_images_changed_since_the_ref(
    subject_with_args, container, mock_stack_catalog, mock_git, capsys
):
    mock_stack_catalog.stacks.return_value = WARDEN_AND_FIBER
    mock_git.changed_files.return_value = [PurePosixPath("stacks/apps/warden/app/main.py")]

    result = subject_with_args(["ci", "affected", "--since", "HEAD", "--all-if-changed", "x/**"])

    assert result == 0
    assert is_container_setup(container, os.path.abspath("."))
    mock_git.changed_files.assert_called_once_with("HEAD", ["x/**"])
    assert json.loads(capsys.readouterr().out) == [
        {
            "service": "warden",
            "image_name": "warden",
            "context": "stacks/apps/warden",
            "dockerfile": None,
            "compose_file": "stacks/apps/warden/docker-compose.yml",
            "stack_dir": "stacks/apps/warden",
        }
    ]


def test_affected_command_prints_every_image_when_git_says_everything_changed(
    subject_with_args, mock_stack_catalog, mock_git, capsys
):
    mock_stack_catalog.stacks.return_value = WARDEN_AND_FIBER
    mock_git.changed_files.return_value = None

    result = subject_with_args(["ci", "affected", "--since", "gone"])

    assert result == 0
    assert [e["service"] for e in json.loads(capsys.readouterr().out)] == ["warden", "fiber"]


def test_affected_command_propagates_the_error(subject_with_args, mock_stack_catalog):
    mock_stack_catalog.stacks.side_effect = RuntimeError("Test error")
    with pytest.raises(RuntimeError, match="Test error"):
        subject_with_args(["ci", "affected"])




@pytest.mark.parametrize(
    "args,expected_run_calls",
    [
        pytest.param(
            ["ci", "test"],
            [call(ALL_PROJECTS, python_opts="", js_opts="", tier=None)],
            id="everything-when-no-path-is-given",
        ),
        pytest.param(
            ["ci", "test", "."],
            [call(ALL_PROJECTS, python_opts="", js_opts="", tier=None)],
            id="everything",
        ),
        pytest.param(
            ["ci", "test", "stacks/apps/warden"],
            [call([WARDEN_APP], python_opts="", js_opts="", tier=None)],
            id="everything-under-a-directory",
        ),
        pytest.param(
            ["ci", "test", "stacks/apps/fiber/app"],
            [call([FIBER_APP], python_opts="", js_opts="", tier=None)],
            id="one-project",
        ),
        pytest.param(
            ["ci", "test", "stacks/apps/warden/app", "--python-opts=-x -k quota"],
            [call([WARDEN_APP], python_opts="-x -k quota", js_opts="", tier=None)],
            id="python-opts",
        ),
        pytest.param(
            ["ci", "test", "--python-opts=-x", "--js-opts=--bail"],
            [call(ALL_PROJECTS, python_opts="-x", js_opts="--bail", tier=None)],
            id="python-and-js-opts",
        ),
    ],
)
def test_test_command_runs_tests(
    subject_with_args,
    container,
    mock_inventory,
    mock_suite_runner,
    mock_git,
    args,
    expected_run_calls,
):
    mock_inventory.projects.return_value = ALL_PROJECTS
    mock_suite_runner.run.return_value = 0

    result = subject_with_args(args)
    assert result == 0
    assert is_container_setup(container, os.path.abspath("."))

    assert mock_suite_runner.run.call_args_list == expected_run_calls


def test_test_command_with_a_tier_runs_only_that_tier(
    subject_with_args, mock_inventory, mock_suite_runner
):
    mock_inventory.projects.return_value = [WARDEN_APP]
    mock_suite_runner.run.return_value = 0

    subject_with_args(["ci", "test", "stacks/apps/warden/app", "--tier", "unit"])

    [unit_only] = mock_suite_runner.run.call_args.args[0]
    assert {g.tier for s in unit_only.suites for g in s.groups} == {Tier.UNIT}


def test_test_command_since_a_ref_runs_the_projects_inside_the_images_it_affects(
    subject_with_args, mock_stack_catalog, mock_inventory, mock_suite_runner, mock_git
):
    mock_stack_catalog.stacks.return_value = WARDEN_AND_FIBER
    mock_git.changed_files.return_value = [PurePosixPath("stacks/apps/warden/Dockerfile")]
    mock_inventory.projects.return_value = ALL_PROJECTS
    mock_suite_runner.run.return_value = 0

    subject_with_args(["ci", "test", "--since", "origin/main"])

    assert mock_suite_runner.run.call_args.args[0] == [WARDEN_APP]


def test_test_command_list_prints_the_selected_projects_instead_of_running_them(
    subject_with_args, mock_inventory, mock_suite_runner, capsys
):
    mock_inventory.projects.return_value = ALL_PROJECTS

    result = subject_with_args(["ci", "test", "--list"])

    assert result == 0
    assert json.loads(capsys.readouterr().out) == [
        {"project": "stacks/apps/fiber/app"},
        {"project": "stacks/apps/warden/app"},
    ]
    mock_suite_runner.run.assert_not_called()


def test_test_command_reports_a_selection_error_and_exits_1(
    subject_with_args, mock_inventory, mock_suite_runner, caplog
):
    mock_inventory.projects.return_value = ALL_PROJECTS

    result = subject_with_args(["ci", "test", "stacks/apps/nope"])

    assert result == 1
    assert caplog.messages == ["error: no projects at stacks/apps/nope"]
    mock_suite_runner.run.assert_not_called()


def test_test_command_propagates_the_error(subject_with_args, mock_inventory):
    mock_inventory.projects.side_effect = RuntimeError("Test error")
    with pytest.raises(RuntimeError, match="Test error"):
        subject_with_args(["ci", "test", "stacks/apps/warden/app"])


def test_images_command_prints_each_image_the_tree_builds(
    subject_with_args, container, mock_stack_catalog, capsys
):
    mock_stack_catalog.stacks.return_value = WARDEN_AND_FIBER

    result = subject_with_args(["ci", "images"])

    assert result == 0
    assert capsys.readouterr().out == "fiber\nwarden\n"
    assert is_container_setup(container, os.path.abspath("."))


def test_images_command_reports_a_tree_it_cannot_read_and_exits_1(
    subject_with_args, mock_stack_catalog, capsys, caplog
):
    mock_stack_catalog.stacks.side_effect = UnresolvedGraph("broken: compose file is not valid YAML")

    result = subject_with_args(["ci", "images"])

    assert result == 1
    assert caplog.messages == ["✗ broken: compose file is not valid YAML"]
    assert capsys.readouterr().out == ""


def test_images_command_propagates_the_error(subject_with_args, mock_stack_catalog):
    mock_stack_catalog.stacks.side_effect = RuntimeError("Test error")
    with pytest.raises(RuntimeError, match="Test error"):
        subject_with_args(["ci", "images"])


def test_gc_command_invokes_registry_gc(subject_with_args, container, mock_registry_gc):
    result = subject_with_args(["ci", "gc", "--cutoff-days", "30", "--apply"])
    assert result == 0
    assert is_container_setup(container, os.path.abspath("."))
    mock_registry_gc.prune.assert_called_once_with(cutoff_days=30, apply=True)


def test_gc_command_propagates_the_error(subject_with_args, mock_registry_gc):
    mock_registry_gc.prune.side_effect = RuntimeError("Test error")
    with pytest.raises(RuntimeError, match="Test error"):
        subject_with_args(["ci", "gc", "--cutoff-days", "30", "--apply"])
    mock_registry_gc.prune.assert_called_once_with(cutoff_days=30, apply=True)


def test_idempotence_command_invokes_idempotence_check(
    subject_with_args, container, mock_idepotence_check
):
    mock_idepotence_check.verify.return_value = 0
    result = subject_with_args(
        ["ci", "idempotence", "playbook.yml", "--", "--extra-arg"]
    )
    assert result == 0
    assert is_container_setup(container, os.path.abspath("."))

    mock_idepotence_check.verify.assert_called_once_with(
        "playbook.yml", ["--extra-arg"]
    )


def test_idempotence_command_propagates_the_error(
    subject_with_args, mock_idepotence_check
):
    mock_idepotence_check.verify.side_effect = RuntimeError("Test error")
    with pytest.raises(RuntimeError, match="Test error"):
        subject_with_args(["ci", "idempotence", "playbook.yml"])
    mock_idepotence_check.verify.assert_called_once_with("playbook.yml", [])


def test_plan_command_invokes_deploy_planner(
    subject_with_args, container, mock_deploy_planner
):
    mock_deploy_planner.report.return_value = 0
    result = subject_with_args(["ci", "plan", "stack1", "stack2", "--json"])
    assert result == 0

    assert is_container_setup(container, os.path.abspath("."))
    mock_deploy_planner.report.assert_called_once_with(
        ["stack1", "stack2"], as_json=True
    )


def test_plan_command_propagates_the_error(subject_with_args, mock_deploy_planner):
    mock_deploy_planner.report.side_effect = RuntimeError("Test error")
    with pytest.raises(RuntimeError, match="Test error"):
        subject_with_args(["ci", "plan", "stack1", "stack2"])
    mock_deploy_planner.report.assert_called_once_with(
        ["stack1", "stack2"], as_json=False
    )


@patch("ci.cli.check_stacks", return_value=0)
def test_check_stacks_command_should_check_stack_invariants(
    mock_check_stacks,
    subject_with_args,
    container,
    mock_stack_catalog,
    mock_git,
    fake_ratchet,
):
    mock_stack_catalog.stacks.return_value = WARDEN_AND_FIBER
    mock_git.locate.return_value = [PurePosixPath("stacks/apps/warden/Dockerfile")]

    result = subject_with_args(["ci", "check-stacks"])
    assert result == 0

    assert is_container_setup(container, os.path.abspath("."))

    mock_stack_catalog.stacks.assert_called_once_with(include_untracked=False)
    mock_git.locate.assert_called_once_with(
        ["stacks/apps/warden/Dockerfile", "stacks/apps/fiber/Dockerfile"],
        include_untracked=False,
    )
    mock_check_stacks.assert_called_once_with(
        WARDEN_AND_FIBER,
        fake_ratchet,
        tracked=frozenset({PurePosixPath("stacks/apps/warden/Dockerfile")}),
    )


@patch("ci.cli.check_stacks", side_effect=RuntimeError("Test error"))
def test_check_stacks_command_propagates_the_error(
    mock_check_stacks,
    subject_with_args,
    mock_stack_catalog,
    mock_git,
    fake_ratchet,
):
    mock_stack_catalog.stacks.return_value = {}
    mock_git.locate.return_value = []
    with pytest.raises(RuntimeError, match="Test error"):
        subject_with_args(["ci", "check-stacks"])
    mock_check_stacks.assert_called_once_with({}, fake_ratchet, tracked=frozenset())


@pytest.mark.parametrize(
    "error",
    [
        GitError("git ls-files failed: fatal: not a git repository", 128),
        UnresolvedGraph("two stacks named dns: stacks/dns and stacks/apps/dns"),
    ],
    ids=["git-fails", "unreadable-tree"],
)
@patch("ci.cli.check_stacks")
def test_check_stacks_command_reports_a_tree_it_cannot_read_and_exits_1(
    mock_check_stacks, subject_with_args, mock_stack_catalog, caplog, error
):
    mock_stack_catalog.stacks.side_effect = error

    result = subject_with_args(["ci", "check-stacks"])

    assert result == 1
    assert caplog.messages == [f"✗ {error}"]
    mock_check_stacks.assert_not_called()


def is_container_setup(container, expected_repo_root: str):
    return (
        container.config.repo_root() == expected_repo_root
        and len(container.wired_to_modules) == 1
    )
