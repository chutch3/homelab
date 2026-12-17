from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable
from pathlib import PurePosixPath

from dependency_injector.wiring import Provide, inject

from ci.affected import (
    affected,
    buildable,
    dedupe_by_repository,
    image_names,
    matches_any,
    matrix_entry,
)
from ci.apptests import SuiteRunner
from ci.containers import Container
from ci.deploy import DeployPlanner
from ci.gc import RegistryGc
from ci.git import Git, GitError
from ci.idempotence import IdempotenceCheck
from ci.models import Tier
from ci.stackcheck import check_stacks
from ci.stackgraph import StackTree, UnresolvedGraph
from ci.testing.filters import SelectionError, by_path, by_tier
from ci.testing.inventory import Inventory

log = logging.getLogger(__name__)


def _changed(args: argparse.Namespace, git: Git) -> list[PurePosixPath] | None:
    """The files changed since ``--since``, or None to treat everything as changed.

    None when there is no ref to compare against: no ``--since``, the null SHA
    of a branch's first push, or a ref git cannot diff against. Also None when a
    changed file matches an ``--all-if-changed`` glob.
    """
    if args.since is None or set(args.since) == {"0"}:
        return None
    try:
        changed = git.changed_since(args.since)
    except GitError as error:
        log.info("%s; treating everything as changed", error)
        return None
    if matches_any(changed, args.all_if_changed):
        return None
    return changed


@inject
def _cmd_affected(
    args: argparse.Namespace,
    tree: StackTree = Provide[Container.stack_tree],
    git: Git = Provide[Container.git],
) -> int:
    services = affected(buildable(tree.stacks()), _changed(args, git))
    print(json.dumps([matrix_entry(s) for s in dedupe_by_repository(services)]))
    return 0


@inject
def _cmd_test(
    args: argparse.Namespace,
    tree: StackTree = Provide[Container.stack_tree],
    inventory: Inventory = Provide[Container.inventory],
    suite_runner: SuiteRunner = Provide[Container.suite_runner],
    git: Git = Provide[Container.git],
) -> int:
    changed = _changed(args, git)
    if changed is not None:
        # A change inside an image's build context reaches every project under it.
        changed += [
            PurePosixPath(s.build.context)
            for s in affected(buildable(tree.stacks()), changed)
            if s.build
        ]
    try:
        # Checked against every project, so a path with nothing changed under it
        # selects nothing rather than looking like a typo.
        projects = by_path(inventory.projects(), args.path)
    except SelectionError as error:
        log.error("error: %s", error)
        return 1
    if changed is not None:
        reached = inventory.projects(changed=changed)
        projects = [p for p in projects if p in reached]
    projects = by_tier(projects, args.tier)
    if args.list:
        print(json.dumps([{"project": str(project.path)} for project in projects]))
        return 0
    return suite_runner.run(
        projects,
        python_opts=args.python_opts,
        js_opts=args.js_opts,
        tier=args.tier,
    )


@inject
def _cmd_images(
    args: argparse.Namespace,
    tree: StackTree = Provide[Container.stack_tree],
) -> int:
    try:
        stacks = tree.stacks()
    except UnresolvedGraph as error:
        log.error("✗ %s", error)
        return 1
    for image in image_names(buildable(stacks)):
        print(image)
    return 0


@inject
def _cmd_gc(
    args: argparse.Namespace,
    registry_gc: RegistryGc = Provide[Container.registry_gc],
) -> int:
    registry_gc.prune(cutoff_days=args.cutoff_days, apply=args.apply)
    return 0


@inject
def _cmd_idempotence(
    args: argparse.Namespace,
    idempotence: IdempotenceCheck = Provide[Container.idempotence],
) -> int:
    return idempotence.verify(args.playbook, args.ansible_args)


@inject
def _cmd_plan(
    args: argparse.Namespace,
    planner: DeployPlanner = Provide[Container.planner],
) -> int:
    return planner.report(args.stacks or None, as_json=args.json)


@inject
def _cmd_check_stacks(
    args: argparse.Namespace,
    tree: StackTree = Provide[Container.stack_tree],
    ratchet: frozenset[str] = Provide[Container.ratchet],
    git: Git = Provide[Container.git],
) -> int:
    try:
        stacks = tree.stacks(include_untracked=False)
        dockerfiles = [s.build.dockerfile_path for s in buildable(stacks) if s.build]
        tracked = git.locate(dockerfiles, include_untracked=False)
    except (UnresolvedGraph, GitError) as error:
        log.error("✗ %s", error)
        return 1
    return check_stacks(stacks, ratchet, tracked=frozenset(tracked))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ci")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # Made absolute here: fsspec returns absolute paths, which `relative_to` can't
    # compare against a relative root.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo-root", default=".", type=os.path.abspath)

    aff = sub.add_parser(
        "affected", parents=[common], help="print the affected build matrix as JSON"
    )
    aff.add_argument(
        "--since",
        default=None,
        metavar="REF",
        help="only images with changes since this git ref; omit for every image",
    )
    aff.add_argument(
        "--all-if-changed",
        action="append",
        default=[],
        metavar="GLOB",
        help="select every image if any changed file matches GLOB (repeatable)",
    )
    aff.set_defaults(func=_cmd_affected)

    test = sub.add_parser(
        "test", parents=[common], help="run app pytest suites by tier"
    )
    test.add_argument(
        "path",
        nargs="?",
        default=None,
        type=PurePosixPath,
        help="repo-relative project, or a directory above projects, to run; "
        "omit (or use .) to run every project",
    )
    test.add_argument(
        "--tier", default=None, type=Tier, choices=[t.value for t in Tier]
    )
    test.add_argument(
        "--since",
        default=None,
        metavar="REF",
        help="only projects with changes since this git ref "
        "(committed since its merge-base with HEAD, plus uncommitted and untracked files)",
    )

    test.add_argument(
        "--python-opts",
        default="",
        metavar='"OPTS"',
        help='extra arguments passed to pytest, e.g. --python-opts="-x -k quota" (use the = form)',
    )
    test.add_argument(
        "--js-opts",
        default="",
        metavar='"OPTS"',
        help='extra arguments passed to the npm test script, e.g. --js-opts="--bail" (use the = form)',
    )
    test.add_argument(
        "--all-if-changed",
        action="append",
        default=[],
        metavar="GLOB",
        help="with --since, select every project if any changed file matches GLOB (repeatable)",
    )
    test.add_argument(
        "--list",
        action="store_true",
        help="print the selected projects as JSON instead of running them",
    )
    test.set_defaults(func=_cmd_test)

    images = sub.add_parser(
        "images",
        parents=[common],
        help="list every buildable image name (one per line)",
    )
    images.set_defaults(func=_cmd_images)

    gc_p = sub.add_parser(
        "gc",
        parents=[common],
        help="prune stale :sha/untagged ghcr versions (dry-run by default)",
    )
    gc_p.add_argument("--cutoff-days", type=int, default=14)
    gc_p.add_argument(
        "--apply", action="store_true", help="actually delete (default: dry-run)"
    )
    gc_p.set_defaults(func=_cmd_gc)

    idem = sub.add_parser(
        "idempotence",
        parents=[common],
        help="run a playbook twice; the second must change nothing",
    )
    idem.add_argument("playbook")
    # REMAINDER so ansible's own flags (-i, --limit, --skip-tags) pass through unparsed.
    idem.add_argument(
        "ansible_args",
        nargs=argparse.REMAINDER,
        help="passed through to ansible-playbook",
    )
    idem.set_defaults(func=_cmd_idempotence)

    # `ci` plans; ansible/playbooks/deploy/stacks.yml executes.
    plan = sub.add_parser(
        "plan",
        parents=[common],
        help="print the deploy plan and live state; deploy nothing",
    )
    plan.add_argument("stacks", nargs="*", help="deploy targets; omit for every stack")
    plan.add_argument(
        "--json",
        action="store_true",
        help="print the plan as JSON, for the deploy playbook to loop over",
    )
    plan.set_defaults(func=_cmd_plan)

    checks = sub.add_parser(
        "check-stacks",
        parents=[common],
        help="the tree's invariants: declarations and healthchecks",
    )
    checks.set_defaults(func=_cmd_check_stacks)
    return parser


def initialize_container(
    container: Container | None, repo_root: str = "."
) -> Container:
    """Wire the container for one invocation: this run's repo root."""
    container = container or Container()
    container.config.repo_root.from_value(repo_root)
    container.wire(modules=[__name__])
    return container


def main(container: Container | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    args = build_parser().parse_args()
    initialize_container(container, repo_root=args.repo_root)
    func: Callable[[argparse.Namespace], int] = args.func
    return func(args)


if __name__ == "__main__":
    raise SystemExit(main())
