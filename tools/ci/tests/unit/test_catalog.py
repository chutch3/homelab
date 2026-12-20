from __future__ import annotations

from pathlib import PurePosixPath
from unittest.mock import Mock

import pytest
from conftest import BARE, DECLARED, ROOT, built_here, paths
from fsspec import AbstractFileSystem

from ci.catalog import Build, Service, UnresolvedGraph

DEVBOX = (
    "services:\n  {name}:\n    image: ghcr.io/ns/homelab-devbox:1.2.0\n"
    "    build:\n      context: ../../../images/devbox\n"
    "    x-homelab:\n      watch: [stacks/apps/{name}/**, images/devbox/**]\n"
)
DEVBOX_PAIR = {name: DEVBOX.format(name=name) for name in ("code-server", "claudecodeui")}


class TestStackCatalog:
    """`StackCatalog` — reading and validating the declarations off the filesystem."""

    @pytest.fixture
    def subject(self, container, memory_git):
        with container.override_providers(git=memory_git):
            yield container.stack_catalog()

    def test_reads_the_declared_requires(self, subject, filesystem):
        self._seed(filesystem, paperless=DECLARED)
        assert subject.stacks()["paperless"].requires == ("reverse-proxy",)

    def test_a_stack_declaring_nothing_has_no_requires(self, subject, filesystem):
        self._seed(filesystem, flaresolverr="services:\n    a:\n        image: x\n")
        assert subject.stacks()["flaresolverr"].requires == ()

    def test_reads_both_stack_roots(self, subject, filesystem):
        filesystem.pipe_file(f"{ROOT}/stacks/monitoring/docker-compose.yml", DECLARED.encode())
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/paperless/docker-compose.yml", DECLARED.encode()
        )
        assert set(subject.stacks()) == {"monitoring", "paperless"}

    def test_without_untracked_keeps_only_the_stacks_git_tracks(
        self, subject, filesystem, tracked
    ):
        self._seed(filesystem, paperless=DECLARED, companion=DECLARED)
        tracked.add(PurePosixPath("stacks/apps/paperless/docker-compose.yml"))

        assert set(subject.stacks(include_untracked=False)) == {"paperless"}

    def test_without_untracked_never_reads_a_stack_git_does_not_track(
        self, subject, filesystem, tracked
    ):
        self._seed(filesystem, paperless=DECLARED, companion="services: [unclosed\n")
        tracked.add(PurePosixPath("stacks/apps/paperless/docker-compose.yml"))
        filesystem.read_text = Mock(wraps=filesystem.read_text)

        subject.stacks(include_untracked=False)

        filesystem.read_text.assert_called_once_with(
            f"{ROOT}/stacks/apps/paperless/docker-compose.yml"
        )

    def test_each_compose_file_is_read_exactly_once(self, subject, filesystem):
        self._seed(filesystem, paperless=DECLARED, komga=DECLARED, kopia=DECLARED)
        filesystem.read_text = Mock(wraps=filesystem.read_text)
        subject.stacks()
        reads = [c.args[0] for c in filesystem.read_text.call_args_list]
        assert sorted(reads) == sorted(set(reads))
        assert len(reads) == 3

    def test_reads_a_build_resolving_paths_and_defaulting_watch_to_the_stack_dir(
        self, subject, filesystem
    ):
        self._seed(filesystem, warden=(
            "services:\n  warden:\n    image: ghcr.io/ns/warden:1.4.0\n"
            "    build:\n      context: .\n      dockerfile: app/Dockerfile\n"
        ))
        assert subject.stacks()["warden"].services == (
            Service("warden", "ghcr.io/ns/warden:1.4.0", Build(
                context="stacks/apps/warden",
                dockerfile="app/Dockerfile",
                watch=("stacks/apps/warden/**",),
                compose_file="stacks/apps/warden/docker-compose.yml",
                stack_dir="stacks/apps/warden",
            ), healthcheck=False),
        )

    def test_reads_an_explicit_watch_and_a_context_outside_the_stack(self, subject, filesystem):
        self._seed(filesystem, **{"code-server": (
            "services:\n  code-server:\n    image: ghcr.io/ns/homelab-devbox:1.2.0\n"
            "    build:\n      context: ../../../images/devbox\n"
            "    x-homelab:\n      watch: [stacks/apps/code-server/**, images/devbox/**]\n"
        )})
        (code_server,) = subject.stacks()["code-server"].services
        assert code_server.build == Build(
            context="images/devbox",
            dockerfile=None,
            watch=("stacks/apps/code-server/**", "images/devbox/**"),
            compose_file="stacks/apps/code-server/docker-compose.yml",
            stack_dir="stacks/apps/code-server",
        )

    def test_reads_a_pulled_service_and_whether_each_declares_a_healthcheck(
        self, subject, filesystem
    ):
        self._seed(filesystem, paperless=(
            "services:\n  redis:\n    image: redis:7\n"
            "    healthcheck:\n      test: [CMD, redis-cli, ping]\n"
            "  tika:\n    image: apache/tika\n"
        ))
        assert subject.stacks()["paperless"].services == (
            Service("redis", "redis:7", None, healthcheck=True),
            Service("tika", "apache/tika", None, healthcheck=False),
        )

    def test_reads_a_build_given_as_just_its_context(self, subject, filesystem):
        self._seed(filesystem, warden="services:\n  warden:\n    image: w\n    build: app\n")
        (warden,) = subject.stacks()["warden"].services
        assert warden.build is not None
        assert (warden.build.context, warden.build.dockerfile) == ("stacks/apps/warden/app", None)

    def test_an_empty_build_builds_from_the_stack_dir(self, subject, filesystem):
        self._seed(filesystem, warden="services:\n  warden:\n    image: w\n    build: {}\n")
        (warden,) = subject.stacks()["warden"].services
        assert warden.build is not None
        assert warden.build.context == "stacks/apps/warden"

    def test_a_name_used_in_both_roots_fails_rather_than_shadowing(self, subject, filesystem):
        filesystem.pipe_file(f"{ROOT}/stacks/dns/docker-compose.yml", DECLARED.encode())
        filesystem.pipe_file(f"{ROOT}/stacks/apps/dns/docker-compose.yml", DECLARED.encode())
        with pytest.raises(UnresolvedGraph, match="two stacks named dns"):
            subject.stacks()

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("x-homelab:\n    requires: reverse-proxy\nservices: {}\n", "must be a list"),
            ("x-homelab:\n    requires: [{a: b}]\nservices: {}\n", "must be stack names"),
            ("x-homelab: [reverse-proxy]\nservices: {}\n", "must be a mapping"),
            ("services: [\n  unclosed\n", "not valid YAML"),
            ("- just\n- a list\n", "not a mapping"),
            ("services:\n    a:\n        build: [app]\n", "a: build must be"),
            ("services: [a]\n", "services must be a mapping"),
        ],
    )
    def test_a_malformed_declaration_fails_naming_the_stack_and_the_problem(
        self, subject, filesystem, text, expected
    ):
        self._seed(filesystem, paperless=text)
        with pytest.raises(UnresolvedGraph) as exc:
            subject.stacks()
        assert str(exc.value).startswith("paperless: ")
        assert expected in str(exc.value)

    def test_images_are_every_service_built_here_once_per_repository(self, subject, filesystem):
        self._seed(filesystem, warden=built_here("warden"), redis=BARE, **DEVBOX_PAIR)
        assert image_names(subject.images()) == ["homelab-devbox", "warden"]

    def test_images_since_a_ref_are_those_whose_watch_a_change_matches(
        self, subject, filesystem, memory_git
    ):
        self._seed(filesystem, warden=built_here("warden"), fiber=built_here("fiber"))
        memory_git.changed_files.return_value = paths("stacks/apps/warden/app/main.py")

        images = subject.images(since="main", all_if_changed=[".github/**"])

        memory_git.changed_files.assert_called_once_with("main", [".github/**"])
        assert image_names(images) == ["warden"]

    def test_images_since_a_ref_build_a_shared_image_once(self, subject, filesystem, memory_git):
        self._seed(filesystem, warden=built_here("warden"), **DEVBOX_PAIR)
        memory_git.changed_files.return_value = paths("images/devbox/Dockerfile")

        assert image_names(subject.images(since="main")) == ["homelab-devbox"]

    def test_images_since_a_ref_are_none_when_no_watch_matches(self, subject, filesystem, memory_git):
        self._seed(filesystem, warden=built_here("warden"))
        memory_git.changed_files.return_value = paths("README.md")

        assert subject.images(since="main") == []

    def test_images_are_every_image_when_git_says_everything_changed(
        self, subject, filesystem, memory_git
    ):
        self._seed(filesystem, warden=built_here("warden"), fiber=built_here("fiber"))
        memory_git.changed_files.return_value = None

        assert image_names(subject.images(since="gone")) == ["fiber", "warden"]

    def _seed(self, filesystem: AbstractFileSystem, **stacks: str) -> None:
        for rel, text in compose(**stacks).items():
            filesystem.pipe_file(f"{ROOT}/{rel}", text.encode())


def test_image_repository_strips_tag_and_digest():
    assert image("ghcr.io/ns/warden:1.4.0").image_repository == "ghcr.io/ns/warden"
    assert image("ghcr.io/ns/x:1.0@sha256:abc").image_repository == "ghcr.io/ns/x"


def test_registry_port_is_not_mistaken_for_a_tag():
    assert image("registry:5000/ns/x:1.0").image_repository == "registry:5000/ns/x"


def test_image_name_is_bare_last_segment():
    assert image("ghcr.io/ns/warden:1.4.0").image_name == "warden"
    assert image("ghcr.io/ns/homelab-devbox:1.2.0").image_name == "homelab-devbox"
    assert image("${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/warden:latest").image_name == "warden"


def test_templated_tag_with_default_is_stripped():
    # The deploy pin is ${IMAGE_TAG:-3.20.0} — its ':-' colon must not be mistaken
    # for the name:tag separator (which is the first colon after the last '/').
    templated = image("${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/warden:${IMAGE_TAG:-3.20.0}")
    assert templated.image_name == "warden"
    assert templated.image_repository == "${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/warden"


def compose(**stacks: str) -> dict[str, str]:
    """Seed a fake tree: stack name -> compose text, all under stacks/apps/."""
    return {f"stacks/apps/{name}/docker-compose.yml": text for name, text in stacks.items()}


def image_names(images: list[tuple[Service, Build]]) -> list[str]:
    """The images' bare names, sorted."""
    return sorted(service.image_name for service, _ in images)


def image(ref: str) -> Service:
    """A service pulled from ``ref``, for asserting how the ref is read."""
    return Service("x", ref, None, False)
