from __future__ import annotations

import logging
from pathlib import PurePosixPath
from unittest.mock import create_autospec

import pytest
from factories import ProjectFactory, SuiteFactory

from ci.git import Git, GitError
from ci.models import SuiteKind, TestGroup, Tier
from ci.testing import filters
from ci.testing.filters import (
    SelectionError,
    by_changes,
    by_path,
    by_tier,
)


def test_by_path_without_a_path_or_with_dot_keeps_every_project():
    projects = ProjectFactory.batch(3)

    assert by_path(projects, None) == projects
    assert by_path(projects, PurePosixPath(".")) == projects


def test_by_path_with_a_directory_above_projects_keeps_the_projects_under_it():
    warden = ProjectFactory.build(path=PurePosixPath("stacks/apps/warden/app"))
    backend = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/backend")
    )
    frontend = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/frontend")
    )

    projects = [warden, backend, frontend]

    assert by_path(projects, PurePosixPath("stacks/apps/disktracker")) == [
        backend,
        frontend,
    ]
    assert by_path(projects, PurePosixPath("./stacks/apps/disktracker")) == [
        backend,
        frontend,
    ]
    assert by_path(projects, PurePosixPath("stacks/apps/disktracker/")) == [
        backend,
        frontend,
    ]


def test_by_path_raises_for_a_path_inside_a_project():
    """takeout-manager's manager/ is a Python service with its Vue frontend inside it."""
    manager = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/takeout-manager/manager")
    )
    frontend = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/takeout-manager/manager/frontend")
    )

    with pytest.raises(SelectionError, match="App.spec.js"):
        by_path(
            [manager, frontend],
            PurePosixPath(
                "stacks/apps/takeout-manager/manager/frontend/src/__tests__/App.spec.js"
            ),
        )


def test_by_path_raises_when_no_project_is_at_under_or_around_the_path():
    warden = ProjectFactory.build(path=PurePosixPath("stacks/apps/warden/app"))
    backend = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/backend")
    )
    projects = [warden, backend]

    with pytest.raises(SelectionError, match="stacks/apps/nope"):
        by_path(projects, PurePosixPath("stacks/apps/nope"))
    with pytest.raises(SelectionError, match="stacks/apps/disk"):
        by_path(projects, PurePosixPath("stacks/apps/disk"))


def test_by_path_to_a_project_selects_only_that_project():
    warden = ProjectFactory.build(path=PurePosixPath("stacks/apps/warden/app"))
    backend = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/backend")
    )

    assert by_path([warden, backend], PurePosixPath("stacks/apps/warden/app")) == [
        warden
    ]


def test_by_tier_without_a_tier_keeps_unit_and_integration_but_not_e2e():
    warden = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/warden/app"),
        suites=frozenset(
            {
                SuiteFactory.build(
                    kind=SuiteKind.PYTHON,
                    groups=frozenset(
                        {
                            TestGroup(Tier.UNIT, None),
                            TestGroup(Tier.INTEGRATION, None),
                            TestGroup(Tier.E2E, None),
                        }
                    ),
                )
            }
        ),
    )

    [selected] = by_tier([warden], None)

    assert selected.suites == frozenset(
        {
            SuiteFactory.build(
                kind=SuiteKind.PYTHON,
                groups=frozenset(
                    {TestGroup(Tier.UNIT, None), TestGroup(Tier.INTEGRATION, None)}
                ),
            )
        }
    )


def test_by_tier_drops_a_suite_left_with_no_tiers():
    python = SuiteFactory.build(
        kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(Tier.E2E, None)})
    )
    js = SuiteFactory.build(
        kind=SuiteKind.JS, groups=frozenset({TestGroup(Tier.UNIT, None)})
    )
    project = ProjectFactory.build(suites=frozenset({python, js}))

    [selected] = by_tier([project], None)

    assert selected.suites == frozenset({js})


def test_by_tier_drops_a_project_left_with_no_suites():
    e2e_only = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/warden/app"),
        suites=frozenset(
            {
                SuiteFactory.build(
                    kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(Tier.E2E, None)})
                )
            }
        ),
    )
    unit = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/backend"),
        suites=frozenset(
            {
                SuiteFactory.build(
                    kind=SuiteKind.PYTHON,
                    groups=frozenset({TestGroup(Tier.UNIT, None)}),
                )
            }
        ),
    )

    [selected] = by_tier([e2e_only, unit], None)

    assert selected == unit


def test_by_tier_without_a_tier_keeps_only_a_suites_untiered_group():
    js = SuiteFactory.build(
        kind=SuiteKind.JS,
        groups=frozenset(
            {
                TestGroup(None, None),
                TestGroup(Tier.UNIT, None),
                TestGroup(Tier.INTEGRATION, None),
            }
        ),
    )
    project = ProjectFactory.build(suites=frozenset({js}))

    [selected] = by_tier([project], None)

    assert selected.suites == frozenset(
        {
            SuiteFactory.build(
                kind=SuiteKind.JS, groups=frozenset({TestGroup(None, None)})
            )
        }
    )


def test_by_tier_with_a_tier_keeps_only_that_tier_and_skips_untiered_suites():
    js = SuiteFactory.build(
        kind=SuiteKind.JS,
        groups=frozenset({TestGroup(None, None), TestGroup(Tier.UNIT, None)}),
    )
    untiered = SuiteFactory.build(
        kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(None, None)})
    )
    project = ProjectFactory.build(suites=frozenset({js, untiered}))

    [selected] = by_tier([project], Tier.UNIT)

    assert selected.suites == frozenset(
        {
            SuiteFactory.build(
                kind=SuiteKind.JS, groups=frozenset({TestGroup(Tier.UNIT, None)})
            )
        }
    )


def test_by_tier_with_e2e_keeps_only_e2e():
    python = SuiteFactory.build(
        kind=SuiteKind.PYTHON,
        groups=frozenset(
            {
                TestGroup(Tier.UNIT, None),
                TestGroup(Tier.INTEGRATION, None),
                TestGroup(Tier.E2E, None),
            }
        ),
    )
    project = ProjectFactory.build(suites=frozenset({python}))

    [selected] = by_tier([project], Tier.E2E)

    assert selected.suites == frozenset(
        {
            SuiteFactory.build(
                kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(Tier.E2E, None)})
            )
        }
    )


@pytest.fixture
def mock_git():
    return create_autospec(Git, instance=True)


@pytest.fixture
def wired_container(container, mock_git):
    """The container wired into the filters, so ``Provide["git"]`` resolves."""
    container.wire(modules=[filters])
    with container.override_providers(git=mock_git):
        yield container
    container.unwire()


def test_by_changes_keeps_only_projects_with_a_changed_file(wired_container, mock_git):
    warden = ProjectFactory.build(path=PurePosixPath("stacks/apps/warden/app"))
    backend = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/backend")
    )
    mock_git.changed_since.return_value = [
        PurePosixPath("stacks/apps/warden/app/src/warden/quota.py"),
        PurePosixPath("README.md"),
    ]

    selected = by_changes([warden, backend], "origin/main")

    assert selected == [warden]
    mock_git.changed_since.assert_called_once_with("origin/main")


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        (["stacks/apps/authentik/checks/tests/e2e/test_login.py"], ["authentik"]),
        (["stacks/apps/authentik/blueprints/apps.yaml"], ["authentik"]),
        (["stacks/apps/disktracker/backend/main.py"], ["disktracker"]),
        (["stacks/apps/disktracker/tests/e2e/test_ui.py"], ["disktracker"]),
        (["tools/ci/tests/e2e/test_plan.py"], ["ci"]),
        (["ansible/playbooks/setup.yml"], []),
        (
            [
                "stacks/apps/authentik/copy-blueprints.sh",
                "tools/ci/tests/e2e/test_plan.py",
            ],
            ["authentik", "ci"],
        ),
        (["tools/ci/ci/apptests.py"], ["authentik", "disktracker", "ci"]),
        ([".github/workflows/e2e.yml"], ["authentik", "disktracker", "ci"]),
    ],
)
def test_by_changes_selects_affected_e2e_projects(
    wired_container, mock_git, changed, expected
):
    projects = {
        "authentik": ProjectFactory.build(
            path=PurePosixPath("stacks/apps/authentik/checks")
        ),
        "disktracker": ProjectFactory.build(
            path=PurePosixPath("stacks/apps/disktracker/frontend")
        ),
        "ci": ProjectFactory.build(path=PurePosixPath("tools/ci")),
    }
    mock_git.changed_since.return_value = list(map(PurePosixPath, changed))

    selected = by_changes(list(projects.values()), "origin/main", tier=Tier.E2E)

    assert selected == [projects[name] for name in expected]


def test_by_changes_in_a_nested_project_selects_only_the_innermost_project(
    wired_container, mock_git
):
    """A frontend change shouldn't run the Python service it sits inside."""
    manager = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/takeout-manager/manager")
    )
    frontend = ProjectFactory.build(
        path=PurePosixPath("stacks/apps/takeout-manager/manager/frontend")
    )
    mock_git.changed_since.return_value = [
        PurePosixPath("stacks/apps/takeout-manager/manager/frontend/src/App.vue")
    ]

    selected = by_changes([manager, frontend], "origin/main")

    assert selected == [frontend]


def test_by_changes_keeps_every_project_when_git_cannot_diff(
    wired_container, mock_git, caplog
):
    projects = ProjectFactory.batch(3)
    mock_git.changed_since.side_effect = GitError(
        "origin/main has no history in common with HEAD", 1
    )

    with caplog.at_level(logging.INFO):
        selected = by_changes(projects, "origin/main")

    assert selected == projects
    [record] = caplog.records
    assert record.levelno == logging.INFO
    assert "no history in common" in record.getMessage()


def test_by_changes_keeps_every_project_for_a_branchs_first_push(
    wired_container, mock_git
):
    """On a new branch's first push, GitHub's ``before`` SHA is all zeros."""
    projects = ProjectFactory.batch(3)

    selected = by_changes(projects, "0" * 40)

    assert selected == projects
    mock_git.changed_since.assert_not_called()


def test_by_changes_without_a_ref_keeps_every_project(wired_container, mock_git):
    projects = ProjectFactory.batch(3)

    selected = by_changes(projects, None)

    assert selected == projects
    mock_git.changed_since.assert_not_called()


def test_by_changes_returns_projects_in_path_order(wired_container, mock_git):
    projects = [
        ProjectFactory.build(path=PurePosixPath(f"stacks/apps/app{n}/app"))
        for n in range(20)
    ]
    mock_git.changed_since.return_value = [
        PurePosixPath(f"{project.path}/main.py") for project in reversed(projects)
    ]

    assert by_changes(projects, "origin/main") == projects
