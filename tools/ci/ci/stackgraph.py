"""The stack dependency graph declared by ``x-homelab: {requires: [...]}``.

Deploy order was the output of ``find``. It is now a topological sort of the
declarations. :class:`StackTree` owns the filesystem and git; :class:`DependencyGraph`
holds the logic over whatever stacks it is handed, so it never touches either.

Nothing here deploys — it only decides what order a deploy would use. The
invariants over the tree live in :mod:`ci.stackcheck`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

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
class Stack:
    """One stack: its compose text and the dependencies it declares."""

    name: str
    path: Path
    text: str
    requires: tuple[str, ...]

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
                tracks — what the next commit holds. The others are never read.
                Tracked files are still read from disk, so unstaged edits count;
                pre-commit stashes those before its hooks run.

        Returns:
            Each stack's parsed compose file and declarations.

        Raises:
            UnresolvedGraph: If two stacks share a name or a declaration is malformed.
        """
        paths = {
            Path(p)
            for stack_root in STACK_ROOTS
            for p in self._fs.glob(f"{self._root / stack_root}/*/docker-compose.yml")
        }
        if not include_untracked:
            paths &= {self._root / p for p in self._git.tracked_files()}
        stacks: dict[str, Stack] = {}
        for path in sorted(paths):
            name = path.parent.name
            if name in stacks:
                raise UnresolvedGraph(
                    f"two stacks named {name}: {stacks[name].path} and {path}"
                )
            text = self._fs.read_text(str(path))
            stacks[name] = Stack(name, path, text, self._declared(name, text))
        return stacks

    def _declared(self, name: str, compose_text: str) -> tuple[str, ...]:
        """The validated ``x-homelab.requires``, or empty when none is declared.

        The shape is also enforced by schemas/stack-manifest.schema.json at
        commit time; repeating it keeps a hand-run check from resolving garbage.
        """
        try:
            document = yaml.safe_load(compose_text) or {}
        except yaml.YAMLError as exc:
            raise UnresolvedGraph(
                f"{name}: compose file is not valid YAML: {exc}"
            ) from exc
        if not isinstance(document, dict):
            raise UnresolvedGraph(f"{name}: compose file is not a mapping")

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


class DependencyGraph:
    """Deploy order over the declarations, and what the declarations are missing."""

    def edges(self, stacks: dict[str, Stack]) -> dict[str, list[str]]:
        """Stack name -> declared requires."""
        return {name: list(stack.requires) for name, stack in stacks.items()}

    def undeclared(self, stacks: dict[str, Stack]) -> dict[str, set[str]]:
        """Stacks whose compose reveals a dependency they do not declare."""
        return {n: s.undeclared for n, s in stacks.items() if s.undeclared}

    def resolve(self, stacks: dict[str, Stack], targets: list[str] | None = None) -> list[str]:
        """Deploy order: every stack after all of its dependencies."""
        return resolve(self.edges(stacks), targets)

    def required_by(self, stacks: dict[str, Stack], targets: list[str]) -> dict[str, list[str]]:
        """For each stack a target pulls in, the targets that reach it."""
        return required_by(self.edges(stacks), targets)


def _declared_edges(
    graph: dict[str, list[str]],
) -> dict[str, set[str]]:
    """The declarations as edge sets.

    Raises rather than resolving a graph that names a stack which does not
    exist. Every walk over the declarations starts here, so they all agree
    about what counts as broken.
    """
    edges = {s: set(requires) for s, requires in graph.items()}
    if unknown := {(s, d) for s, ds in edges.items() for d in ds if d not in edges}:
        detail = ", ".join(f"{s} requires {d}" for s, d in sorted(unknown))
        raise UnresolvedGraph(f"dependency on a stack that does not exist: {detail}")
    return edges


def _check_targets(graph: dict[str, list[str]], targets: list[str]) -> None:
    if missing := sorted(set(targets) - set(graph)):
        raise UnresolvedGraph(f"no such stack: {', '.join(missing)}")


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
    graph: dict[str, list[str]],
    targets: list[str],
) -> dict[str, list[str]]:
    """Stack -> the named targets that reach it, transitively, over the declarations.

    A target never appears as its own dependency: `deploy paperless` reports
    reverse-proxy as required by paperless even though authentik sits between
    them, because paperless is the thing that was asked for.
    """
    edges = _declared_edges(graph)
    _check_targets(graph, targets)
    reached: dict[str, set[str]] = {}
    for target in targets:
        for stack in _reachable(edges, target):
            reached.setdefault(stack, set()).add(target)
    return {stack: sorted(ts) for stack, ts in reached.items()}


def cycle_members(edges: Mapping[str, Collection[str]], stuck: list[str]) -> list[str]:
    """The stacks actually in a cycle, dropping those merely blocked behind one."""
    members = set(stuck)
    while shed := {s for s in members if not any(s in edges[o] for o in members)}:
        members -= shed
    return sorted(members)


def resolve(
    graph: dict[str, list[str]],
    targets: list[str] | None = None,
) -> list[str]:
    """Deploy order over a plain {stack: requires} mapping.

    ``targets`` narrows the result to those stacks and what they need.
    """
    edges = _declared_edges(graph)

    if targets is None:
        wanted = set(edges)
    else:
        _check_targets(graph, targets)
        named = {t for t in targets}
        wanted = named.union(*(_reachable(edges, t) for t in named)) if named else set()

    order: list[str] = []
    placed: set[str] = set()
    # Alphabetical among stacks whose dependencies are all placed, so the same
    # graph always yields the same order.
    while remaining := sorted(wanted - placed):
        ready = [s for s in remaining if not edges[s] - placed]
        if not ready:
            raise UnresolvedGraph(
                f"dependency cycle among: {', '.join(cycle_members(edges, remaining))}"
            )
        order.extend(ready)
        placed.update(ready)
    return order
