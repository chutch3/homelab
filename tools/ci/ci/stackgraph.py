"""The stack dependency graph declared by ``x-homelab: {requires: [...]}``.

Deploy order was the output of ``find``. It is now a topological sort of the
declarations. :class:`~ci.catalog.StackCatalog` owns the filesystem and git; the functions
below hold the logic over whatever stacks they are handed, so they never touch either.

Nothing here deploys — it only decides what order a deploy would use. The
invariants over the tree live in :mod:`ci.stackcheck`.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from ci.catalog import Stack, UnresolvedGraph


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
