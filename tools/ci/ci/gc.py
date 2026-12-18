"""ghcr version retention — the `ci gc` logic.

Per-commit ``:sha`` builds accumulate one version per main commit. This prunes
the stale ones (sha-only or untagged, older than a cutoff) while keeping releases
(semver tags) and the moving ``:latest`` / ``:main`` tags.

:func:`versions_to_prune` is pure; :class:`RegistryGc` takes the clock and the
command runner, so its tests fix "now" and assert on the gh calls it would make.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any

from ci.affected import buildable, image_names
from ci.ports import Clock, CommandRunner
from ci.catalog import StackCatalog

log = logging.getLogger(__name__)

# One ghcr package version as `gh api` returns it: id, created_at, and metadata.tags.
Version = dict[str, Any]

_SEMVER = re.compile(r"^\d+\.\d+\.\d+")
_KEEP_TAGS = {"latest", "main"}


def _is_release(tags: list[str]) -> bool:
    """A version worth keeping regardless of age: a release or a moving tag."""
    return any(t in _KEEP_TAGS or _SEMVER.match(t) for t in tags)


def _created_ts(version: Version) -> float:
    return datetime.fromisoformat(version["created_at"].replace("Z", "+00:00")).timestamp()


def versions_to_prune(versions: list[Version], now_ts: float, cutoff_days: int = 14) -> list[str]:
    """IDs of versions to delete: not a release/moving tag, and older than the cutoff."""
    cutoff = now_ts - cutoff_days * 86400
    prune: list[str] = []
    for v in versions:
        tags = (v.get("metadata", {}).get("container", {}) or {}).get("tags") or []
        if _is_release(tags):
            continue
        if _created_ts(v) < cutoff:
            prune.append(v["id"])
    return prune


class RegistryGc:
    """Lists each buildable image's stale ghcr versions and (optionally) deletes them."""

    def __init__(
        self,
        catalog: StackCatalog,
        commands: CommandRunner,
        clock: Clock,
    ) -> None:
        self._catalog = catalog
        self._commands = commands
        self._clock = clock

    def prune(self, cutoff_days: int = 14, apply: bool = False) -> int:
        """Dry-run by default. Uses the local ``gh`` CLI auth (read+delete:packages).

        Returns the number of versions pruned (or that would be).
        """
        now_ts = self._clock.now_timestamp()
        total = 0
        for image in image_names(buildable(self._catalog.stacks())):
            versions = self._gh_json(
                ["--paginate", f"/user/packages/container/{image}/versions"]
            )
            for vid in versions_to_prune(versions, now_ts, cutoff_days):
                total += 1
                if apply:
                    self._commands.run(
                        ["gh", "api", "-X", "DELETE",
                         f"/user/packages/container/{image}/versions/{vid}"],
                        check=True,
                    )
                    log.info("%s: deleted version %s", image, vid)
                else:
                    log.info("%s: [dry-run] would delete version %s", image, vid)
        log.info("%s %d version(s).", "Pruned" if apply else "Would prune", total)
        return total

    def _gh_json(self, args: list[str]) -> list[Version]:
        result = self._commands.run(["gh", "api", *args], capture=True, check=True)
        parsed: list[Version] = json.loads(result.stdout or "[]")
        return parsed
