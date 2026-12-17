from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from pathlib import PurePosixPath

from ci.stackgraph import Service, Stack


def matches_any(changed_files: Iterable[str | PurePosixPath], globs: Sequence[str]) -> bool:
    """True if any changed file matches any of the globs.

    ``*`` stays inside one directory; ``**`` spans any number of them, including none.
    """
    return any(
        PurePosixPath(path).full_match(glob) for glob in globs for path in changed_files
    )


def buildable(stacks: dict[str, Stack]) -> list[Service]:
    """Every service this repo builds an image for, in stack order."""
    return [s for stack in stacks.values() for s in stack.services if s.build]


def affected(
    services: list[Service], changed: Collection[PurePosixPath] | None
) -> list[Service]:
    """The services whose ``watch`` globs a changed file matches.

    Args:
        services: The buildable services to choose from.
        changed: Repo-relative changed files, or None when everything changed.

    Returns:
        The affected services, in their original order.
    """
    if changed is None:
        return services
    return [s for s in services if s.build and matches_any(changed, s.build.watch)]


def dedupe_by_repository(services: list[Service]) -> list[Service]:
    """One service per image repository, so an image shared by two services builds once."""
    seen: dict[str, Service] = {}
    for service in services:
        seen.setdefault(service.image_repository, service)
    return list(seen.values())


def image_names(services: list[Service]) -> list[str]:
    """Each image's bare name, once, sorted — what a release promotes and gc prunes."""
    return sorted({s.image_name for s in services})


def matrix_entry(service: Service) -> dict[str, str | None]:
    """The build-matrix entry the workflow reads for one service."""
    assert service.build is not None
    return {
        "service": service.name,
        "image_name": service.image_name,
        "context": service.build.context,
        "dockerfile": service.build.dockerfile,
        "compose_file": service.build.compose_file,
        "stack_dir": service.build.stack_dir,
    }
