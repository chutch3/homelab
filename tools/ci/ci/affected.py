from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import PurePosixPath

from ci.stackgraph import Build, Service, Stack

Built = tuple[Service, Build]


def matches_any(changed_files: Collection[PurePosixPath], globs: Sequence[str]) -> bool:
    """True if any changed file matches any of the globs.

    ``*`` stays inside one directory; ``**`` spans any number of them, including none.
    """
    return any(path.full_match(glob) for glob in globs for path in changed_files)


def buildable(stacks: dict[str, Stack]) -> list[Built]:
    """Every service this repo builds an image for, with its build, in stack order."""
    return [(s, s.build) for stack in stacks.values() for s in stack.services if s.build]


def affected(built: list[Built], changed: Collection[PurePosixPath] | None) -> list[Built]:
    """The built services whose ``watch`` globs a changed file matches.

    Args:
        built: The built services to choose from.
        changed: Repo-relative changed files, or None when everything changed.

    Returns:
        The affected services, in their original order.
    """
    if changed is None:
        return built
    return [(s, b) for s, b in built if matches_any(changed, b.watch)]


def reach(
    built: list[Built], changed: list[PurePosixPath] | None
) -> list[PurePosixPath] | None:
    """The changed paths, plus the build context of every image they affect.

    A test project inside an affected image's build context is reached through
    that context even when no file in the project changed.
    """
    if changed is None:
        return None
    return [*changed, *(PurePosixPath(b.context) for _, b in affected(built, changed))]


def dedupe_by_repository(built: list[Built]) -> list[Built]:
    """One service per image repository, so an image shared by two services builds once."""
    seen: dict[str, Built] = {}
    for service, build in built:
        seen.setdefault(service.image_repository, (service, build))
    return list(seen.values())


def image_names(built: list[Built]) -> list[str]:
    """Each image's bare name, once, sorted — what a release promotes and gc prunes."""
    return sorted({service.image_name for service, _ in built})


def matrix_entry(service: Service, build: Build) -> dict[str, str | None]:
    """The build-matrix entry the workflow reads for one service."""
    return {
        "service": service.name,
        "image_name": service.image_name,
        "context": build.context,
        "dockerfile": build.dockerfile,
        "compose_file": build.compose_file,
        "stack_dir": build.stack_dir,
    }
