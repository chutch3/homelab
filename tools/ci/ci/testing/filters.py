from collections.abc import Collection
from dataclasses import replace
from pathlib import PurePosixPath

from ci.models import TestProject, Tier

DEFAULT_TIERS = frozenset({Tier.UNIT, Tier.INTEGRATION})


class SelectionError(Exception):
    """The request can't select anything sensible: an error, not an empty run."""


def by_path(projects: list[TestProject], path: PurePosixPath | None) -> list[TestProject]:
    """Select the projects a path points at.

    Args:
        projects: The projects to select from.
        path: A repo-relative project, or a directory above projects, or
            None (or ``.``) for every project.

    Returns:
        Every project at or under ``path``.

    Raises:
        SelectionError: No project is at or under ``path``, including when
            it points inside a project.
    """
    where = path or PurePosixPath(".")

    if under := [p for p in projects if p.path.is_relative_to(where)]:
        return under
    raise SelectionError(f"no projects at {path}")


def by_changes(
    projects: list[TestProject], changed: Collection[PurePosixPath] | None
) -> list[TestProject]:
    """Select the projects a change reaches.

    A changed file belongs to the innermost project containing it, so a change
    in a nested project doesn't select the project around it. A changed
    directory, such as an affected image's build context, reaches every
    project under it.

    Args:
        projects: The projects to select from.
        changed: Repo-relative changed paths, or None when everything changed.

    Returns:
        The reached projects, in their original order.
    """
    if changed is None:
        return projects
    dirs = {p.path for p in projects}
    reached: set[PurePosixPath] = set()
    for path in changed:
        reached |= {d for d in dirs if d.is_relative_to(path)}
        if owner := next((d for d in path.parents if d in dirs), None):
            reached.add(owner)
    return [p for p in projects if p.path in reached]


def by_tier(projects: list[TestProject], tier: Tier | None) -> list[TestProject]:
    """Narrow each project's suites to the requested tiers.

    Without a tier, each suite runs its untiered group if it has one (a JS
    ``test`` script, or plain pytest), otherwise unit and integration; e2e only
    runs when asked for. With a tier, only that tier's group runs, so a suite
    without it is skipped.

    Args:
        projects: The projects to narrow.
        tier: The tier asked for, or None for each suite's default run.

    Returns:
        The projects with their suites narrowed, leaving out any suite with
        nothing left to run and any project with no suites left.
    """
    selected = []
    for project in projects:
        suites = []
        for suite in project.suites:
            if tier:
                groups = frozenset(g for g in suite.groups if g.tier == tier)
            else:
                groups = frozenset(
                    g for g in suite.groups if g.tier is None
                ) or frozenset(g for g in suite.groups if g.tier in DEFAULT_TIERS)
            if groups:
                suites.append(replace(suite, groups=groups))

        if suites:
            selected.append(replace(project, suites=frozenset(suites)))
    return selected
