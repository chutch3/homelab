"""Unit tests for the monorepo change-detection logic.

The pure functions (``buildable``, ``affected``, ``dedupe_by_repository``) are
exercised with hand-built ``Service`` values; :class:`UnitCatalog` reads through
an in-memory filesystem, so discovery is asserted without writing any files.
"""

from __future__ import annotations

import textwrap
from pathlib import PurePosixPath

import pytest
from conftest import ROOT, make_stack

from ci.affected import affected, buildable, dedupe_by_repository
from ci.stackgraph import Build, Service

WARDEN = Service("warden", "ghcr.io/ns/warden:1.4.0", Build(
    "stacks/apps/warden", None, ("stacks/apps/warden/**",),
    "stacks/apps/warden/docker-compose.yml", "stacks/apps/warden",
))
FIBER = Service("fiber", "ghcr.io/ns/fiber:0.9.0", Build(
    "stacks/apps/fiber", None, ("stacks/apps/fiber/**",),
    "stacks/apps/fiber/docker-compose.yml", "stacks/apps/fiber",
))
CODE = Service("code-server", "ghcr.io/ns/homelab-devbox:1.2.0", Build(
    "images/devbox", None, ("stacks/apps/code-server/**", "images/devbox/**"),
    "stacks/apps/code-server/docker-compose.yml", "stacks/apps/code-server",
))
CLAUDE = Service("claudecodeui", "ghcr.io/ns/homelab-devbox:1.2.0", Build(
    "images/devbox", None, ("stacks/apps/claudecodeui/**", "images/devbox/**"),
    "stacks/apps/claudecodeui/docker-compose.yml", "stacks/apps/claudecodeui",
))
ALL = [WARDEN, FIBER, CODE, CLAUDE]


def test_buildable_keeps_only_services_this_repo_builds_in_stack_order():
    redis = Service("redis", "redis:7", None)
    stacks = {
        "warden": make_stack("warden", services=(WARDEN, redis)),
        "fiber": make_stack("fiber", services=(FIBER,)),
    }
    assert buildable(stacks) == [WARDEN, FIBER]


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


def test_dedupe_collapses_services_building_the_same_image():
    deduped = dedupe_by_repository(affected(ALL, paths("images/devbox/Dockerfile")))
    assert len(deduped) == 1
    assert deduped[0].image_repository == "ghcr.io/ns/homelab-devbox"


def test_distinct_images_are_not_deduped():
    assert names(dedupe_by_repository([WARDEN, FIBER])) == ["fiber", "warden"]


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


class TestUnitCatalog:
    """`UnitCatalog` — discovery, the build matrix and the image list, over an in-memory tree."""

    @pytest.fixture
    def subject(self, container):
        return container.catalog()

    def _seed(self, filesystem, path: str, compose: str) -> None:
        filesystem.pipe_file(f"{ROOT}/{path}", textwrap.dedent(compose).encode())

    def test_reads_build_and_defaults_watch_to_the_stack_dir(self, subject, filesystem):
        self._seed(filesystem, "stacks/apps/warden/docker-compose.yml", """
            services:
              warden:
                image: ghcr.io/ns/warden:1.4.0
                build:
                  context: .
                  dockerfile: app/Dockerfile
            """)
        units = subject.units()
        assert len(units) == 1
        assert units[0].service == "warden"
        assert units[0].context == "stacks/apps/warden"
        assert units[0].dockerfile == "app/Dockerfile"
        assert units[0].watch == ("stacks/apps/warden/**",)

    def test_honours_explicit_watch_and_skips_services_without_build(self, subject, filesystem):
        self._seed(filesystem, "stacks/apps/code-server/docker-compose.yml", """
            services:
              code-server:
                image: ghcr.io/ns/homelab-devbox:1.2.0
                build:
                  context: ../../../images/devbox
                  dockerfile: Dockerfile
                x-homelab:
                  watch:
                    - stacks/apps/code-server/**
                    - images/devbox/**
              sidecar:
                image: redis:7
            """)
        units = subject.units()
        assert [u.service for u in units] == ["code-server"]  # sidecar has no build:
        assert units[0].context == "images/devbox"  # ../../../ resolved repo-relative
        assert set(units[0].watch) == {"stacks/apps/code-server/**", "images/devbox/**"}

    def test_finds_nested_non_apps_compose(self, subject, filesystem):
        # The monitoring stack lives at stacks/monitoring/docker-compose.yml.
        self._seed(filesystem, "stacks/monitoring/docker-compose.yml", """
            services:
              prometheus:
                image: prom/prometheus:v2.55.0
              iperf3-exporter:
                image: ghcr.io/ns/iperf3-exporter:latest
                build: { context: custom-exporter, dockerfile: custom-exporter/Dockerfile }
                x-homelab:
                  watch: [stacks/monitoring/custom-exporter/**]
            """)
        units = subject.units()
        assert [u.service for u in units] == ["iperf3-exporter"]
        assert units[0].context == "stacks/monitoring/custom-exporter"

    def test_multiple_images_per_app(self, subject, filesystem):
        self._seed(filesystem, "stacks/apps/takeout-manager/docker-compose.yml", """
            services:
              manager:
                image: ghcr.io/ns/takeout-manager:2.0.0
                build: { context: manager, dockerfile: manager/Dockerfile }
              worker:
                image: ghcr.io/ns/takeout-worker:2.0.0
                build: { context: worker, dockerfile: worker/Dockerfile }
            """)
        assert sorted(u.service for u in subject.units()) == ["manager", "worker"]
        assert {u.context for u in subject.units()} == {
            "stacks/apps/takeout-manager/manager",
            "stacks/apps/takeout-manager/worker",
        }

    def test_unparseable_compose_is_skipped_not_fatal(self, subject, filesystem):
        self._seed(filesystem, "stacks/apps/broken/docker-compose.yml", "services: [\n unclosed\n")
        self._seed(filesystem, "stacks/apps/warden/docker-compose.yml", """
            services:
              warden:
                image: ghcr.io/ns/warden:1.4.0
                build: { context: ., dockerfile: Dockerfile }
            """)
        assert [u.service for u in subject.units()] == ["warden"]

    def test_image_names_dedupe_and_sort(self, subject, filesystem):
        for name, img in [("warden", "warden"), ("code-server", "homelab-devbox"),
                          ("claudecodeui", "homelab-devbox")]:
            self._seed(filesystem, f"stacks/apps/{name}/docker-compose.yml", f"""
                services:
                  {name}:
                    image: ghcr.io/ns/{img}:latest
                    build: {{ context: ., dockerfile: Dockerfile }}
                """)
        # homelab-devbox appears twice (two consumers) -> deduped to one entry.
        assert subject.image_names() == ["homelab-devbox", "warden"]

    def test_matrix_selects_only_the_affected_unit(self, subject, filesystem):
        for name in ("warden", "fiber"):
            self._seed(filesystem, f"stacks/apps/{name}/docker-compose.yml", f"""
                services:
                  {name}:
                    image: ghcr.io/ns/{name}:1.0.0
                    build: {{ context: ., dockerfile: Dockerfile }}
                """)
        matrix = subject.matrix(["stacks/apps/warden/app/main.py"])
        assert [e["image_name"] for e in matrix] == ["warden"]

    def test_a_change_matching_all_if_changed_puts_every_unit_in_the_matrix(
        self, subject, filesystem
    ):
        for name in ("warden", "fiber"):
            self._seed(filesystem, f"stacks/apps/{name}/docker-compose.yml", f"""
                services:
                  {name}:
                    image: ghcr.io/ns/{name}:1.0.0
                    build: {{ context: ., dockerfile: Dockerfile }}
                """)
        matrix = subject.matrix([".github/workflows/build.yml"], [".github/workflows/*.yml"])
        assert sorted(e["image_name"] for e in matrix) == ["fiber", "warden"]


def paths(*changed: str) -> list[PurePosixPath]:
    """Changed files, as git reports them."""
    return [PurePosixPath(p) for p in changed]


def names(services: list[Service]) -> list[str]:
    """The services' names, sorted."""
    return sorted(s.name for s in services)


def image(ref: str) -> Service:
    """A service pulled from ``ref``, for asserting how the ref is read."""
    return Service("x", ref, None)
