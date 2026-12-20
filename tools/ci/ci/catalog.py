from __future__ import annotations

import posixpath
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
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


class BuildFactory:
    """Reads a service's ``build:`` and ``x-homelab.watch`` into a Build."""

    def create(self, service: str, spec: dict[str, Any], compose_file: PurePosixPath) -> Build:
        """Resolve a service's build to repo-relative paths.

        Args:
            service: The service's name, for error messages.
            spec: The service's compose mapping; it has a ``build`` key.
            compose_file: The repo-relative compose file declaring the service.

        Returns:
            The build, watching the whole stack directory unless it says otherwise.

        Raises:
            UnresolvedGraph: ``build`` is neither a context path nor a mapping.
        """
        build = spec["build"]
        if isinstance(build, str) or build is None:
            build = {"context": build or "."}
        if not isinstance(build, dict):
            raise UnresolvedGraph(
                f"{compose_file.parent.name}: {service}: build must be a context path or a mapping"
            )
        stack_dir = compose_file.parent.as_posix()
        watch = (spec.get("x-homelab") or {}).get("watch") or [f"{stack_dir}/**"]
        return Build(
            context=posixpath.normpath(posixpath.join(stack_dir, build.get("context", "."))),
            dockerfile=build.get("dockerfile"),
            watch=tuple(watch),
            compose_file=compose_file.as_posix(),
            stack_dir=stack_dir,
        )


class ServiceFactory:
    """Reads one compose service into a Service."""

    def __init__(self, builds: BuildFactory) -> None:
        """Create a factory that hands each ``build:`` to ``builds``.

        Args:
            builds: Reads a service's build.
        """
        self._builds = builds

    def create(self, name: str, spec: Any, compose_file: PurePosixPath) -> Service:
        """Read a service's image, healthcheck and build.

        Args:
            name: The service's name.
            spec: Its compose value; anything but a mapping counts as empty.
            compose_file: The repo-relative compose file declaring it.

        Returns:
            The service, with a build only when it declares one.
        """
        spec = spec if isinstance(spec, dict) else {}
        build = self._builds.create(name, spec, compose_file) if "build" in spec else None
        return Service(name, spec.get("image", ""), build, healthcheck="healthcheck" in spec)


class StackFactory:
    """Reads one compose file into a Stack."""

    def __init__(self, services: ServiceFactory, repo_root: str | Path = ".") -> None:
        """Create a factory for one repository's stacks.

        Args:
            services: Reads each compose service.
            repo_root: The repository compose files are made relative to.
        """
        self._services = services
        self._root = Path(repo_root)

    def create(self, path: Path, text: str) -> Stack:
        """Read a stack from its compose file.

        Args:
            path: The compose file, under the repository root; its directory names the stack.
            text: The compose file's contents.

        Returns:
            The stack, with its declared requires and its services.

        Raises:
            UnresolvedGraph: The file isn't a YAML mapping, or its services or
                ``x-homelab`` are malformed.
        """
        name = path.parent.name
        document = self._document(name, text)
        specs = document.get("services") or {}
        if not isinstance(specs, dict):
            raise UnresolvedGraph(f"{name}: services must be a mapping")
        compose_file = PurePosixPath(path.relative_to(self._root).as_posix())
        services = tuple(
            self._services.create(service, spec, compose_file) for service, spec in specs.items()
        )
        return Stack(name, path, text, self._requires(name, document), services)

    def _document(self, name: str, text: str) -> dict[str, Any]:
        """The compose file as a mapping."""
        try:
            document = yaml.safe_load(text) or {}
        except yaml.YAMLError as exc:
            raise UnresolvedGraph(f"{name}: compose file is not valid YAML: {exc}") from exc
        if not isinstance(document, dict):
            raise UnresolvedGraph(f"{name}: compose file is not a mapping")
        return document

    def _requires(self, name: str, document: dict[str, Any]) -> tuple[str, ...]:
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
            raise UnresolvedGraph(f"{name}: x-homelab.requires entries must be stack names: {bad}")
        return tuple(requires)


class StackCatalog:
    """Finds the stacks' compose files and reads each one into a Stack, once per call."""

    def __init__(
        self,
        filesystem: AbstractFileSystem,
        git: Git,
        stacks: StackFactory,
        repo_root: str | Path = ".",
    ) -> None:
        """Create a catalog of one repository's stacks.

        Args:
            filesystem: Where the compose files are read.
            git: The repository, asked which compose files it holds.
            stacks: Reads each compose file into a stack.
            repo_root: The repository the stack roots are relative to.
        """
        self._fs = filesystem
        self._git = git
        self._stacks = stacks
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
            stacks[name] = self._stacks.create(path, self._fs.read_text(str(path)))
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
