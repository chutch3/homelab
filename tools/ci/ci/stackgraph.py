"""The stack dependency graph declared by ``x-homelab: {requires: [...]}``.

Deploy order was the output of ``find``. It is now a topological sort of the
declarations. :class:`StackTree` owns the filesystem and git; the functions
below hold the logic over whatever stacks they are handed, so they never touch either.

Nothing here deploys — it only decides what order a deploy would use. The
invariants over the tree live in :mod:`ci.stackcheck`.
"""

from __future__ import annotations

import logging
import posixpath
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from fsspec import AbstractFileSystem

from ci.git import Git

log = logging.getLogger(__name__)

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
    services: tuple[Service, ...] = ()

    @property
    def inferred(self) -> set[str]:
        """Dependencies the compose file reveals, whatever it declares."""
        return {p for p, pattern in INFERENCE if pattern.search(self.text)} - {
            self.name
        }

    @property
    def has_healthcheck(self) -> bool:
        """Whether *any* service declares one — enough for convergence to mean something."""
        document = yaml.safe_load(self.text) or {}
        services = document.get("services") or {}
        return any(
            isinstance(spec, dict) and "healthcheck" in spec
            for spec in services.values()
        )

    @property
    def undeclared(self) -> set[str]:
        """Dependencies its compose reveals but it does not declare."""
        return self.inferred - set(self.requires)


class StackTree:
    """Reads the stacks from their compose files, each parsed once per call."""

    def __init__(
        self, filesystem: AbstractFileSystem, git: Git, repo_root: str | Path = "."
    ) -> None:
        """Create a tree over one repository's stacks.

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
            services.append(Service(service, spec.get("image", ""), build))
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


def declared_edges(stacks: dict[str, Stack]) -> dict[str, list[str]]:
    """Stack name -> the stacks it declares it requires."""
    return {name: list(stack.requires) for name, stack in stacks.items()}


def undeclared(stacks: dict[str, Stack]) -> dict[str, set[str]]:
    """Stacks whose compose reveals a dependency they do not declare."""
    return {name: stack.undeclared for name, stack in stacks.items() if stack.undeclared}


def _sorted_graph(
    edges: dict[str, list[str]], targets: list[str] | None = None
) -> tuple[dict[str, set[str]], list[str]]:
    """The edge sets and the full deploy order, once the graph is sound.

    Every walk over the declarations starts here, so they all agree about what
    counts as broken. The order places every stack after all of its dependencies,
    alphabetical among those ready together, so the same graph always yields the
    same order.

    Raises:
        UnresolvedGraph: If a stack requires one that does not exist, a target
            is not a stack, or the declarations form a cycle.
    """
    edge_sets = {s: set(requires) for s, requires in edges.items()}
    if unknown := {(s, d) for s, ds in edge_sets.items() for d in ds if d not in edge_sets}:
        detail = ", ".join(f"{s} requires {d}" for s, d in sorted(unknown))
        raise UnresolvedGraph(f"dependency on a stack that does not exist: {detail}")
    if missing := sorted(set(targets or ()) - set(edge_sets)):
        raise UnresolvedGraph(f"no such stack: {', '.join(missing)}")

    order: list[str] = []
    placed: set[str] = set()
    while remaining := sorted(set(edge_sets) - placed):
        ready = [s for s in remaining if not edge_sets[s] - placed]
        if not ready:
            raise UnresolvedGraph(
                f"dependency cycle among: {', '.join(_cycle_members(edge_sets, remaining))}"
            )
        order.extend(ready)
        placed.update(ready)
    return edge_sets, order


def _reachable(edges: dict[str, set[str]], start: str) -> set[str]:
    """Everything `start` depends on, transitively. Never includes `start` itself."""
    seen: set[str] = set()
    frontier = list(edges.get(start, ()))
    while frontier:
        if (stack := frontier.pop()) not in seen:
            seen.add(stack)
            frontier.extend(edges.get(stack, ()))
    return seen


def required_by(
    edges: dict[str, list[str]],
    targets: list[str],
) -> dict[str, list[str]]:
    """Stack -> the named targets that reach it, transitively, over the declarations.

    A target never appears as its own dependency: `deploy paperless` reports
    reverse-proxy as required by paperless even though authentik sits between
    them, because paperless is the thing that was asked for.
    """
    edge_sets, _ = _sorted_graph(edges, targets)
    reached: dict[str, set[str]] = {}
    for target in targets:
        for stack in _reachable(edge_sets, target):
            reached.setdefault(stack, set()).add(target)
    return {stack: sorted(ts) for stack, ts in reached.items()}


def _cycle_members(edges: Mapping[str, Collection[str]], stuck: list[str]) -> list[str]:
    """The stacks actually in a cycle, dropping those merely blocked behind one."""
    members = set(stuck)
    while shed := {s for s in members if not any(s in edges[o] for o in members)}:
        members -= shed
    return sorted(members)


def deploy_order(
    edges: dict[str, list[str]],
    targets: list[str] | None = None,
) -> list[str]:
    """Deploy order over a plain {stack: requires} mapping.

    ``targets`` narrows the result to those stacks and what they need.
    """
    edge_sets, order = _sorted_graph(edges, targets)
    if targets is None:
        return order
    wanted = set(targets).union(*(_reachable(edge_sets, t) for t in targets))
    return [stack for stack in order if stack in wanted]
