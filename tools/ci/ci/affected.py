from __future__ import annotations

from pathlib import PurePosixPath

from ci.catalog import Build, Built, Service
from ci.git import matches_any


def reach(
    built: list[Built], changed: list[PurePosixPath] | None
) -> list[PurePosixPath] | None:
    """The changed paths, plus the build context of every image they affect.

    A test project inside an affected image's build context is reached through
    that context even when no file in the project changed.
    """
    if changed is None:
        return None
    return [*changed, *(PurePosixPath(b.context) for _, b in built if matches_any(changed, b.watch))]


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
