from __future__ import annotations

import posixpath
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from fsspec import AbstractFileSystem

from ci.git import Git, matches_any

# Stacks live one directory deep in each of these, alongside a docker-compose.yml.
STACK_ROOTS = ("stacks", "stacks/apps")

# Edges a compose file gives away on its own, so a missing declaration is a
# check failure rather than a surprise at deploy time. Text patterns, not
# parsed YAML: the labels these match are free-form strings either way.
INFERENCE = (
    ("reverse-proxy", re.compile(r"traefik\.enable=true")),
    ("authentik", re.compile(r"middlewares=[^\"]*authentik@|auth\.\$\{BASE_DOMAIN\}")),
)


class UnresolvedGraph(Exception):
    """The declarations do not describe a deployable order."""


@dataclass(frozen=True)
class Build:
    """How a service's image is built, with every path repo-relative."""

    context: str
    dockerfile: str | None
    watch: tuple[str, ...]
    compose_file: str
    stack_dir: str

    @property
    def dockerfile_path(self) -> str:
        """The Dockerfile, repo-relative: compose reads ``dockerfile`` from the context."""
        return posixpath.join(self.context, self.dockerfile or "Dockerfile")


@dataclass(frozen=True)
class Service:
    """One compose service, and how its image is built if this repo builds it."""

    name: str
    image: str
    build: Build | None
    healthcheck: bool

    @property
    def image_repository(self) -> str:
        """The image without its tag or digest, e.g. ``ghcr.io/ns/warden``."""
        image = self.image.split("@", 1)[0]
        slash = image.rfind("/")
        # The tag separator is the first colon after the last '/': a registry
        # port sits before it, and ${IMAGE_TAG:-3.20.0} holds a colon of its own.
        colon = image.find(":", slash + 1)
        return image if colon == -1 else image[:colon]

    @property
    def image_name(self) -> str:
        """The repository's last segment, e.g. ``warden`` or ``homelab-devbox``."""
        return self.image_repository.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Stack:
    """One stack: its compose text, the dependencies it declares and its services."""

    name: str
    path: Path
    text: str
    requires: tuple[str, ...]
    services: tuple[Service, ...]

    @property
    def inferred(self) -> set[str]:
        """Dependencies the compose file reveals, whatever it declares."""
        return {p for p, pattern in INFERENCE if pattern.search(self.text)} - {
            self.name
        }

    @property
    def has_healthcheck(self) -> bool:
        """Whether *any* service declares one — enough for convergence to mean something."""
        return any(service.healthcheck for service in self.services)

    @property
    def undeclared(self) -> set[str]:
        """Dependencies its compose reveals but it does not declare."""
        return self.inferred - set(self.requires)


Built = tuple[Service, Build]


def buildable(stacks: dict[str, Stack]) -> list[Built]:
    """Every service this repo builds an image for, with its build, in stack order."""
    return [(s, s.build) for stack in stacks.values() for s in stack.services if s.build]


class StackCatalog:
    """Reads the stacks from their compose files, each parsed once per call."""

    def __init__(
        self, filesystem: AbstractFileSystem, git: Git, repo_root: str | Path = "."
    ) -> None:
        """Create a catalog of one repository's stacks.

        Args:
            filesystem: Where the compose files are found and read.
            git: The repository, asked which files it tracks.
            repo_root: The repository the stack roots are relative to.
        """
        self._fs = filesystem
        self._git = git
        self._root = Path(repo_root)

    def stacks(self, *, include_untracked: bool = True) -> dict[str, Stack]:
        """The stacks on disk, by name.

        Args:
            include_untracked: False keeps only the stacks whose compose file git
                tracks — what the next commit holds. Either way, files git
                ignores are left out and nothing else is read. Tracked files
                are still read from disk, so unstaged edits count; pre-commit
                stashes those before its hooks run.

        Returns:
            Each stack's parsed compose file and declarations.

        Raises:
            UnresolvedGraph: If two stacks share a name or a declaration is malformed.
        """
        found = self._git.locate(
            [f"{stack_root}/*/docker-compose.yml" for stack_root in STACK_ROOTS],
            include_untracked=include_untracked,
        )
        paths = {self._root / p for p in found}
        stacks: dict[str, Stack] = {}
        for path in sorted(paths):
            name = path.parent.name
            if name in stacks:
                raise UnresolvedGraph(
                    f"two stacks named {name}: {stacks[name].path} and {path}"
                )
            text = self._fs.read_text(str(path))
            document = self._parsed(name, text)
            stacks[name] = Stack(
                name,
                path,
                text,
                self._declared(name, document),
                self._services(name, path, document),
            )
        return stacks

    def images(
        self, *, since: str | None = None, all_if_changed: Sequence[str] = ()
    ) -> list[Built]:
        """The images this repo builds, one service per image repository.

        Args:
            since: A git ref; only images whose ``watch`` globs a file changed
                since it matches. None for every image.
            all_if_changed: Globs that, if a changed file matches one, select
                every image.

        Returns:
            Each image's first service in stack order, with its build.
        """
        changed = self._git.changed_files(since, all_if_changed)
        built = buildable(self.stacks())
        if changed is not None:
            built = [(s, b) for s, b in built if matches_any(changed, b.watch)]
        images: dict[str, Built] = {}
        for service, build in built:
            images.setdefault(service.image_repository, (service, build))
        return list(images.values())

    def _parsed(self, name: str, compose_text: str) -> dict[str, Any]:
        """The compose file as a mapping."""
        try:
            document = yaml.safe_load(compose_text) or {}
        except yaml.YAMLError as exc:
            raise UnresolvedGraph(
                f"{name}: compose file is not valid YAML: {exc}"
            ) from exc
        if not isinstance(document, dict):
            raise UnresolvedGraph(f"{name}: compose file is not a mapping")
        return document

    def _services(
        self, name: str, path: Path, document: dict[str, Any]
    ) -> tuple[Service, ...]:
        """Each service, with its build resolved to repo-relative paths."""
        specs = document.get("services") or {}
        if not isinstance(specs, dict):
            raise UnresolvedGraph(f"{name}: services must be a mapping")
        services = []
        for service, spec in specs.items():
            spec = spec if isinstance(spec, dict) else {}
            build = None
            if "build" in spec:
                build = self._build(f"{name}: {service}", path, spec)
            services.append(
                Service(service, spec.get("image", ""), build, healthcheck="healthcheck" in spec)
            )
        return tuple(services)

    def _build(self, where: str, path: Path, spec: dict[str, Any]) -> Build:
        """A service's ``build:``, given as a context path or a mapping."""
        build = spec["build"]
        if isinstance(build, str) or build is None:
            build = {"context": build or "."}
        if not isinstance(build, dict):
            raise UnresolvedGraph(f"{where}: build must be a context path or a mapping")
        stack_dir = path.parent.relative_to(self._root).as_posix()
        watch = (spec.get("x-homelab") or {}).get("watch") or [f"{stack_dir}/**"]
        return Build(
            context=posixpath.normpath(posixpath.join(stack_dir, build.get("context", "."))),
            dockerfile=build.get("dockerfile"),
            watch=tuple(watch),
            compose_file=path.relative_to(self._root).as_posix(),
            stack_dir=stack_dir,
        )

    def _declared(self, name: str, document: dict[str, Any]) -> tuple[str, ...]:
        """The validated ``x-homelab.requires``, or empty when none is declared.

        The shape is also enforced by schemas/stack-manifest.schema.json at
        commit time; repeating it keeps a hand-run check from resolving garbage.
        """
        manifest = document.get("x-homelab")
        if manifest is None:
            return ()
        if not isinstance(manifest, dict):
            raise UnresolvedGraph(
                f"{name}: x-homelab must be a mapping, got {type(manifest).__name__}"
            )
        requires = manifest.get("requires", [])
        if not isinstance(requires, list):
            raise UnresolvedGraph(
                f"{name}: x-homelab.requires must be a list of stack names, "
                f"got {type(requires).__name__}"
            )
        if bad := [r for r in requires if not isinstance(r, str)]:
            raise UnresolvedGraph(
                f"{name}: x-homelab.requires entries must be stack names: {bad}"
            )
        return tuple(requires)
