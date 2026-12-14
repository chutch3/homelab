import logging
from dataclasses import replace
from pathlib import PurePosixPath

from dependency_injector.wiring import Provide, inject

from ci.git import Git, GitError
from ci.models import Project, Tier

log = logging.getLogger(__name__)

DEFAULT_TIERS = frozenset({Tier.UNIT, Tier.INTEGRATION})


class SelectionError(Exception):
    """The request can't select anything sensible: an error, not an empty run."""


def by_path(projects: list[Project], path: PurePosixPath | None) -> list[Project]:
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


@inject
def by_changes(
    projects: list[Project],
    since: str | None,
    git: Git = Provide["git"],
    *,
    tier: Tier | None = None,
) -> list[Project]:
    """Select the projects with a file changed since a ref.

    E2E suites cover their entire app, including sibling projects. Other
    tiers use the innermost project containing the changed file.

    Args:
        projects: The projects to select from.
        since: The ref to compare against, or None to keep every project.
        git: Reads what changed.
        tier: The requested test tier.

    Returns:
        The projects owning a changed file, in their original order. Every
        project when there's no usable ref: None, the null SHA of a branch's
        first push, or a ref git can't diff against.
    """
    if since is None:
        return projects
    if set(since) == {"0"}:
        log.info("--since %s is the null SHA; selecting every project", since)
        return projects

    try:
        changed = git.changed_since(since)
    except GitError as error:
        log.info("%s; selecting every project", error)
        return projects

    if tier == Tier.E2E:
        return _affected_e2e_projects(projects, changed)

    owners = {_find_parent_project(path, projects) for path in changed}
    return [project for project in projects if project in owners]


def _affected_e2e_projects(
    projects: list[Project], changed: list[PurePosixPath]
) -> list[Project]:
    if any(
        path.is_relative_to("tools/ci/ci")
        or path == PurePosixPath(".github/workflows/e2e.yml")
        for path in changed
    ):
        return projects

    selected = []
    for project in projects:
        root = project.path
        if root.is_relative_to("stacks/apps"):
            root = PurePosixPath(*root.parts[:3])
        if any(path.is_relative_to(root) for path in changed):
            selected.append(project)
    return selected


def by_tier(projects: list[Project], tier: Tier | None) -> list[Project]:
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


def _find_parent_project(
    path: PurePosixPath, projects: list[Project]
) -> Project | None:
    """Find the innermost project that contains a path.

    Args:
        path: A repo-relative path inside a project.
        projects: The projects to search.

    Returns:
        The project nearest above ``path``, or None if no project contains it.
    """
    by_path = {project.path: project for project in projects}
    return next((by_path[parent] for parent in path.parents if parent in by_path), None)
