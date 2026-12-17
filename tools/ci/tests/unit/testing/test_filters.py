from __future__ import annotations

from pathlib import PurePosixPath

import pytest
from factories import TestProjectFactory, SuiteFactory

from ci.models import SuiteKind, TestGroup, Tier
from ci.testing.filters import (
    SelectionError,
    by_path,
    by_tier,
)


def test_by_path_without_a_path_or_with_dot_keeps_every_project():
    projects = TestProjectFactory.batch(3)

    assert by_path(projects, None) == projects
    assert by_path(projects, PurePosixPath(".")) == projects


def test_by_path_with_a_directory_above_projects_keeps_the_projects_under_it():
    warden = TestProjectFactory.build(path=PurePosixPath("stacks/apps/warden/app"))
    backend = TestProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/backend")
    )
    frontend = TestProjectFactory.build(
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
    manager = TestProjectFactory.build(
        path=PurePosixPath("stacks/apps/takeout-manager/manager")
    )
    frontend = TestProjectFactory.build(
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
    warden = TestProjectFactory.build(path=PurePosixPath("stacks/apps/warden/app"))
    backend = TestProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/backend")
    )
    projects = [warden, backend]

    with pytest.raises(SelectionError, match="stacks/apps/nope"):
        by_path(projects, PurePosixPath("stacks/apps/nope"))
    with pytest.raises(SelectionError, match="stacks/apps/disk"):
        by_path(projects, PurePosixPath("stacks/apps/disk"))


def test_by_path_to_a_project_selects_only_that_project():
    warden = TestProjectFactory.build(path=PurePosixPath("stacks/apps/warden/app"))
    backend = TestProjectFactory.build(
        path=PurePosixPath("stacks/apps/disktracker/backend")
    )

    assert by_path([warden, backend], PurePosixPath("stacks/apps/warden/app")) == [
        warden
    ]


def test_by_tier_without_a_tier_keeps_unit_and_integration_but_not_e2e():
    warden = TestProjectFactory.build(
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
    project = TestProjectFactory.build(suites=frozenset({python, js}))

    [selected] = by_tier([project], None)

    assert selected.suites == frozenset({js})


def test_by_tier_drops_a_project_left_with_no_suites():
    e2e_only = TestProjectFactory.build(
        path=PurePosixPath("stacks/apps/warden/app"),
        suites=frozenset(
            {
                SuiteFactory.build(
                    kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(Tier.E2E, None)})
                )
            }
        ),
    )
    unit = TestProjectFactory.build(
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
    project = TestProjectFactory.build(suites=frozenset({js}))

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
    project = TestProjectFactory.build(suites=frozenset({js, untiered}))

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
    project = TestProjectFactory.build(suites=frozenset({python}))

    [selected] = by_tier([project], Tier.E2E)

    assert selected.suites == frozenset(
        {
            SuiteFactory.build(
                kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(Tier.E2E, None)})
            )
        }
    )
