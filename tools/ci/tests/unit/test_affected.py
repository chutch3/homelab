from __future__ import annotations

from pathlib import PurePosixPath

import pytest
from conftest import make_stack

from ci.affected import affected, buildable, dedupe_by_repository, image_names, matches_any, reach
from ci.stackgraph import Build, Service

WARDEN = Service("warden", "ghcr.io/ns/warden:1.4.0", Build(
    "stacks/apps/warden", None, ("stacks/apps/warden/**",),
    "stacks/apps/warden/docker-compose.yml", "stacks/apps/warden",
), False)
FIBER = Service("fiber", "ghcr.io/ns/fiber:0.9.0", Build(
    "stacks/apps/fiber", None, ("stacks/apps/fiber/**",),
    "stacks/apps/fiber/docker-compose.yml", "stacks/apps/fiber",
), False)
CODE = Service("code-server", "ghcr.io/ns/homelab-devbox:1.2.0", Build(
    "images/devbox", None, ("stacks/apps/code-server/**", "images/devbox/**"),
    "stacks/apps/code-server/docker-compose.yml", "stacks/apps/code-server",
), False)
CLAUDE = Service("claudecodeui", "ghcr.io/ns/homelab-devbox:1.2.0", Build(
    "images/devbox", None, ("stacks/apps/claudecodeui/**", "images/devbox/**"),
    "stacks/apps/claudecodeui/docker-compose.yml", "stacks/apps/claudecodeui",
), False)


ALL = [(s, s.build) for s in (WARDEN, FIBER, CODE, CLAUDE)]



def test_buildable_pairs_each_service_this_repo_builds_with_its_build_in_stack_order():
    redis = Service("redis", "redis:7", None, False)
    stacks = {
        "warden": make_stack("warden", services=(WARDEN, redis)),
        "fiber": make_stack("fiber", services=(FIBER,)),
    }
    assert buildable(stacks) == built(WARDEN, FIBER)


def test_change_in_one_app_affects_only_that_app():
    assert names(affected(ALL, paths("stacks/apps/warden/app/main.py"))) == ["warden"]


def test_unrelated_change_affects_nothing():
    assert affected(ALL, paths("README.md", "docs/index.md")) == []


def test_no_changed_files_affect_nothing():
    assert affected(ALL, []) == []


def test_everything_changed_affects_every_service():
    assert affected(ALL, None) == ALL


def test_shared_dockerfile_fans_out_to_all_consumers():
    # The headline requirement: one changed file → multiple services.
    assert names(affected(ALL, paths("images/devbox/Dockerfile"))) == ["claudecodeui", "code-server"]


def test_reach_adds_the_build_context_of_each_image_a_change_affects():
    changed = paths("stacks/apps/warden/Dockerfile", "README.md")
    assert reach(ALL, changed) == [*changed, PurePosixPath("stacks/apps/warden")]


def test_reach_of_everything_is_everything():
    assert reach(ALL, None) is None


@pytest.mark.parametrize(
    "path, glob, expected",
    [
        ("lib/run.sh", "lib/*.sh", True),
        ("lib/vendor/run.sh", "lib/*.sh", False),
        ("shared/deep/er/config.toml", "shared/**/config.toml", True),
        ("shared/config.toml", "shared/**/config.toml", True),
        ("stacks/apps/warden-other/x", "stacks/apps/warden/**", False),
    ],
    ids=[
        "star-in-its-directory",
        "star-does-not-cross-a-slash",
        "double-star-spans-directories",
        "double-star-spans-none",
        "subtree-is-not-a-prefix",
    ],
)
def test_matches_any_matches_globs_by_directory(path, glob, expected):
    assert matches_any(paths(path), [glob]) is expected


def test_matches_any_is_true_when_only_a_later_glob_matches():
    assert matches_any(paths("docs/index.md"), [".github/**", "docs/*.md"])


def test_matches_any_with_no_globs_matches_nothing():
    assert not matches_any(paths("docs/index.md"), [])


def test_dedupe_collapses_services_building_the_same_image():
    ((service, _),) = dedupe_by_repository(affected(ALL, paths("images/devbox/Dockerfile")))
    assert service.image_repository == "ghcr.io/ns/homelab-devbox"


def test_distinct_images_are_not_deduped():
    assert names(dedupe_by_repository(built(WARDEN, FIBER))) == ["fiber", "warden"]


def test_image_names_are_deduped_and_sorted():
    # homelab-devbox is built for two services -> one entry.
    assert image_names(built(WARDEN, CODE, CLAUDE)) == ["homelab-devbox", "warden"]


def test_image_repository_strips_tag_and_digest():
    assert WARDEN.image_repository == "ghcr.io/ns/warden"
    assert image("ghcr.io/ns/x:1.0@sha256:abc").image_repository == "ghcr.io/ns/x"


def test_registry_port_is_not_mistaken_for_a_tag():
    assert image("registry:5000/ns/x:1.0").image_repository == "registry:5000/ns/x"


def test_image_name_is_bare_last_segment():
    assert WARDEN.image_name == "warden"
    assert CODE.image_name == "homelab-devbox"
    assert image("${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/warden:latest").image_name == "warden"


def test_templated_tag_with_default_is_stripped():
    # The deploy pin is ${IMAGE_TAG:-3.20.0} — its ':-' colon must not be mistaken
    # for the name:tag separator (which is the first colon after the last '/').
    templated = image("${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/warden:${IMAGE_TAG:-3.20.0}")
    assert templated.image_name == "warden"
    assert templated.image_repository == "${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/warden"


def paths(*changed: str) -> list[PurePosixPath]:
    """Changed files, as git reports them."""
    return [PurePosixPath(p) for p in changed]


def built(*services: Service) -> list[tuple[Service, Build]]:
    """Services this repo builds, paired with their builds as `buildable` hands them out."""
    return [(s, s.build) for s in services if s.build]


def names(pairs: list[tuple[Service, Build]]) -> list[str]:
    """The services' names, sorted."""
    return sorted(s.name for s, _ in pairs)


def image(ref: str) -> Service:
    """A service pulled from ``ref``, for asserting how the ref is read."""
    return Service("x", ref, None, False)
