from __future__ import annotations

from pathlib import PurePosixPath

from conftest import paths

from ci.affected import reach
from ci.catalog import Build, Service

WARDEN = Service("warden", "ghcr.io/ns/warden:1.4.0", Build(
    "stacks/apps/warden", None, ("stacks/apps/warden/**",),
    "stacks/apps/warden/docker-compose.yml", "stacks/apps/warden",
), False)
FIBER = Service("fiber", "ghcr.io/ns/fiber:0.9.0", Build(
    "stacks/apps/fiber", None, ("stacks/apps/fiber/**",),
    "stacks/apps/fiber/docker-compose.yml", "stacks/apps/fiber",
), False)


ALL = [(s, s.build) for s in (WARDEN, FIBER)]


def test_reach_adds_the_build_context_of_each_image_a_change_affects():
    changed = paths("stacks/apps/warden/Dockerfile", "README.md")
    assert reach(ALL, changed) == [*changed, PurePosixPath("stacks/apps/warden")]


def test_reach_of_everything_is_everything():
    assert reach(ALL, None) is None
