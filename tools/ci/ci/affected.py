"""Change detection for the homelab monorepo build pipeline.

A *unit* is a docker-compose service that declares a ``build:`` section. Given the
set of files a change touched, :func:`affected_units` returns every unit whose
``x-homelab.watch`` globs match — many-to-many on purpose, so one shared file
(e.g. ``images/devbox/Dockerfile``) flags every consumer that watches it.

Discovery (YAML I/O) lives in :class:`UnitCatalog`, which takes a filesystem;
matching is the pure function :func:`affected_units` so it can be unit-tested
with plain data.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from fsspec import AbstractFileSystem

from ci.stackgraph import Service, Stack


# Roots walked for buildable units — recursive, so the monitoring stack
# (stacks/monitoring/docker-compose.yml) and any nested compose are covered.
# Only services that declare build: become units, so scanning broadly is safe.
DISCOVERY_GLOBS = ("stacks/**/docker-compose.yml", "images/**/docker-compose.yml")


@dataclass(frozen=True)
class Unit:
    """One buildable image: a compose service with a ``build:`` section."""

    service: str
    image: str
    stack_dir: str  # repo-relative dir of the compose file
    context: str  # repo-relative build context
    dockerfile: str | None
    compose_file: str  # repo-relative
    watch: tuple[str, ...] = field(default_factory=tuple)  # repo-relative globs

    @property
    def image_key(self) -> str:
        """Image ref without tag/digest — the dedup key when two units build the same image."""
        return _image_key(self.image)

    @property
    def image_name(self) -> str:
        """Bare image name (last path segment), e.g. ``warden`` or ``homelab-devbox``."""
        return self.image_key.rsplit("/", 1)[-1]

    def as_dict(self) -> dict[str, str | None]:
        """JSON-serializable view shared by the build matrix and release resolution."""
        return {
            "service": self.service,
            "image_name": self.image_name,
            "context": self.context,
            "dockerfile": self.dockerfile,
            "compose_file": self.compose_file,
            "stack_dir": self.stack_dir,
        }


def _image_key(image: str) -> str:
    image = image.split("@", 1)[0]  # drop @sha256:... digest
    slash = image.rfind("/")
    # The tag separator is the FIRST colon after the last '/'. Using rfind here would
    # grab a colon inside a templated tag like ${IMAGE_TAG:-3.20.0}; image names can't
    # contain ':', so the first colon after the name is always the tag separator.
    colon = image.find(":", slash + 1)
    if colon != -1:  # a tag (registry :port sits before the last /, so it's excluded)
        image = image[:colon]
    return image


def _norm(path: str) -> str:
    return os.path.normpath(path).replace(os.sep, "/")


def _match(path: str, glob: str) -> bool:
    """Match a repo-relative path against a watch glob, treating ``/**`` as a subtree."""
    if glob.endswith("/**"):
        prefix = glob[:-3]
        return path == prefix or path.startswith(prefix + "/")
    return fnmatch.fnmatch(path, glob)




def affected_units(changed_files: list[str], units: list[Unit]) -> list[Unit]:
    """Return every unit with a ``watch`` glob matching any changed file (many-to-many)."""
    changed = [_norm(f) for f in changed_files]
    return [
        unit
        for unit in units
        if any(_match(path, glob) for glob in unit.watch for path in changed)
    ]


def matches_any(changed_files: Iterable[str | PurePosixPath], globs: Sequence[str]) -> bool:
    """True if any changed file matches any of the globs."""
    changed = [_norm(str(f)) for f in changed_files]
    return any(_match(path, glob) for glob in globs for path in changed)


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


def dedupe_by_image(units: list[Unit]) -> list[Unit]:
    """Collapse units that build the same image ref (build once, e.g. the devbox consumers)."""
    seen: dict[str, Unit] = {}
    for unit in units:
        seen.setdefault(unit.image_key, unit)
    return list(seen.values())


class UnitCatalog:
    """Every buildable unit in the tree, and the build matrix for a change."""

    def __init__(self, filesystem: AbstractFileSystem, repo_root: str | os.PathLike[str] = ".") -> None:
        self._fs = filesystem
        self._root = Path(repo_root)

    def units(self) -> list[Unit]:
        """Parse every compose file under the discovery roots into :class:`Unit` objects."""
        units: list[Unit] = []
        for pattern in DISCOVERY_GLOBS:
            paths = sorted(Path(p) for p in self._fs.glob(f"{self._root}/{pattern}"))
            for compose_path in paths:
                try:
                    data = yaml.safe_load(self._fs.read_text(str(compose_path))) or {}
                except yaml.YAMLError:
                    continue
                units.extend(self._units_in(compose_path, data))
        return units

    def _units_in(self, compose_path: Path, data: dict[str, Any]) -> list[Unit]:
        stack_dir = _norm(str(compose_path.parent.relative_to(self._root)))
        found = []
        for name, svc in (data.get("services") or {}).items():
            if not isinstance(svc, dict) or "build" not in svc:
                continue
            build = svc["build"]
            if isinstance(build, str):
                context, dockerfile = build, None
            else:
                context = build.get("context", ".")
                dockerfile = build.get("dockerfile")
            homelab = svc.get("x-homelab") or {}
            found.append(
                Unit(
                    service=name,
                    image=svc.get("image", ""),
                    stack_dir=stack_dir,
                    context=_norm(os.path.join(stack_dir, context)),
                    dockerfile=dockerfile,
                    compose_file=_norm(str(compose_path.relative_to(self._root))),
                    watch=tuple(homelab.get("watch") or [f"{stack_dir}/**"]),
                )
            )
        return found

    def matrix(
        self, changed_files: list[str], all_if_changed: Sequence[str] = ()
    ) -> list[dict[str, str | None]]:
        """The deduped build matrix (one entry per image) for a set of changed files.

        Args:
            changed_files: Repo-relative paths of the changed files.
            all_if_changed: Globs that, if any changed file matches one, put every
                unit in the matrix.
        """
        units = self.units()
        if matches_any(changed_files, all_if_changed):
            selected = units
        else:
            selected = affected_units(changed_files, units)
        return [u.as_dict() for u in dedupe_by_image(selected)]

    def image_names(self) -> list[str]:
        """Every buildable image name (deduped, sorted) — used to promote on release."""
        return sorted({u.image_name for u in self.units()})
