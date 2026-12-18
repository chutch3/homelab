"""The invariants every stack in the tree must hold — the `ci check-stacks` verdict.

Four rules today: the ``x-homelab`` declarations resolve and are complete,
every stack declares a healthcheck, the ratchet exempting the stacks that
predate that rule names only stacks that still need exempting, and every image
built here has its Dockerfile in the commit. They share a command because they
share a question — is this tree deployable — and a tree read once answers all four.

Convergence is what makes the second rule matter: the deploy waits for each
stack to converge before starting the next, and Swarm calls a task ``running``
the moment its process starts unless a healthcheck says otherwise. See
docs/architecture/overview.md, "What converged means".

:func:`parse_ratchet` is pure — the composition root does the file read.
"""

from __future__ import annotations

import logging
from collections.abc import Collection
from pathlib import Path, PurePosixPath

import yaml

from fsspec import AbstractFileSystem
from ci.affected import buildable
from ci.catalog import Stack, UnresolvedGraph
from ci.stackgraph import declared_edges, deploy_order, undeclared

log = logging.getLogger(__name__)

# Where the baseline lives: data, beside the `exclude:` ratchets in
# .pre-commit-config.yaml that it mirrors, rather than a literal in this module.
RATCHET_FILE = ".stack-checks.yml"


def parse_ratchet(text: str) -> frozenset[str]:
    """The stacks exempt from the healthcheck rule. Absent or empty means none."""
    document = yaml.safe_load(text) or {}
    names = document.get("without_healthcheck") or []
    if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
        raise ValueError(f"{RATCHET_FILE}: without_healthcheck must be a list of stack names")
    return frozenset(names)


def load_ratchet(filesystem: AbstractFileSystem, repo_root: str | Path = ".") -> frozenset[str]:
    path = Path(repo_root) / RATCHET_FILE
    return parse_ratchet(
        filesystem.read_text(str(path)) if filesystem.exists(str(path)) else ""
    )


def check_stacks(
    stacks: dict[str, Stack],
    without_healthcheck: frozenset[str],
    *,
    tracked: Collection[PurePosixPath],
) -> int:
    """Every invariant over these stacks. Non-zero names what failed.

    Args:
        stacks: The stacks to judge.
        without_healthcheck: Stacks exempt from needing a healthcheck (the ratchet).
        tracked: The Dockerfiles git tracks; an image whose Dockerfile is not
            among them cannot be built from the commit.
    """
    try:
        deploy_order(declared_edges(stacks))
    except UnresolvedGraph as exc:
        log.error("✗ %s", exc)
        return 1

    problems = (
        _report_undeclared(stacks)
        | _report_bare(stacks, without_healthcheck)
        | _report_stale_ratchet(stacks, without_healthcheck)
        | _report_missing_builds(stacks, tracked)
    )
    if problems:
        return 1
    log.info("✓ %d stacks resolve, declare what they need, and say when they are ready", len(stacks))
    return 0


def _report_undeclared(stacks: dict[str, Stack]) -> bool:
    if not (missing := undeclared(stacks)):
        return False
    log.error("✗ dependencies visible in the compose file but not declared in x-homelab.requires:")
    for stack, requires in sorted(missing.items()):
        log.error("    %s: %s", stack, ", ".join(sorted(requires)))
    return True


def _report_bare(stacks: dict[str, Stack], exempt: frozenset[str]) -> bool:
    bare = sorted(n for n, s in stacks.items() if not s.has_healthcheck and n not in exempt)
    if not bare:
        return False
    log.error("✗ stacks with no healthcheck — the deploy cannot tell when they are ready:")
    for name in bare:
        log.error("    %s", name)
    return True


def _report_stale_ratchet(stacks: dict[str, Stack], exempt: frozenset[str]) -> bool:
    """The ratchet only shrinks, so an entry that no longer earns its place fails.

    Without this the list silently becomes a permanent exemption: a stack that
    gained a healthcheck, or was deleted, would go on suppressing the rule.
    """
    stale = sorted(n for n in exempt if n not in stacks or stacks[n].has_healthcheck)
    if not stale:
        return False
    log.error("✗ %s names stacks that no longer need exempting — delete them:", RATCHET_FILE)
    for name in stale:
        log.error("    %s", name)
    return True


def _report_missing_builds(stacks: dict[str, Stack], tracked: Collection[PurePosixPath]) -> bool:
    missing = sorted(
        (service.name, build.dockerfile_path)
        for service, build in buildable(stacks)
        if PurePosixPath(build.dockerfile_path) not in tracked
    )
    if not missing:
        return False
    log.error("✗ images built from a Dockerfile that is not in the commit:")
    for name, dockerfile in missing:
        log.error("    %s: %s", name, dockerfile)
    return True
