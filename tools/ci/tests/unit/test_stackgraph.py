"""Tests for the stack dependency graph (`ci plan`).

The dangerous case is a false pass: an order that puts a stack before something
it needs, or a declaration the tree does not actually satisfy. The graph
functions work over plain mappings and are tested as such; everything that
would read the tree goes through an in-memory filesystem.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from unittest.mock import Mock

import pytest
from conftest import ROOT, TRAEFIK_LABEL, make_stack
from fsspec import AbstractFileSystem

from ci.stackgraph import (
    Build,
    Service,
    Stack,
    StackTree,
    UnresolvedGraph,
    declared_edges,
    deploy_order,
    required_by,
    undeclared,
)

ROUTED = {
    "reverse-proxy": [],
    "authentik": ["reverse-proxy"],
    "paperless": ["reverse-proxy", "authentik"],
}

DECLARED = "x-homelab:\n    requires: [reverse-proxy]\n" + TRAEFIK_LABEL
CYCLE = {"authentik": ["paperless"], "paperless": ["authentik"], "komga": ["authentik"]}


def compose(**stacks: str) -> dict[str, str]:
    """Seed a fake tree: stack name -> compose text, all under stacks/apps/."""
    return {f"stacks/apps/{name}/docker-compose.yml": text for name, text in stacks.items()}


def test_deploy_order_orders_every_stack_after_its_dependencies():
    order = deploy_order(ROUTED)
    assert order.index("reverse-proxy") < order.index("authentik") < order.index("paperless")


def test_deploy_order_orders_the_whole_tree_when_no_targets_are_named():
    assert set(deploy_order(ROUTED)) == set(ROUTED)


def test_deploy_order_pulls_in_only_a_targets_own_dependencies():
    assert deploy_order(ROUTED, targets=["authentik"]) == ["reverse-proxy", "authentik"]


def test_deploy_order_orders_independent_stacks_alphabetically():
    assert deploy_order({"beta": [], "alpha": [], "gamma": []}) == ["alpha", "beta", "gamma"]


def test_deploy_order_is_deterministic():
    graph = {"d": ["a"], "c": ["a"], "b": ["c", "d"], "a": []}
    assert deploy_order(graph) == deploy_order(graph)


def test_deploy_order_fails_naming_both_ends_of_a_dependency_that_does_not_exist():
    with pytest.raises(UnresolvedGraph) as exc:
        deploy_order({"paperless": ["ghost-stack"]})
    assert "paperless requires ghost-stack" in str(exc.value)


def test_deploy_order_fails_naming_a_target_that_does_not_exist():
    with pytest.raises(UnresolvedGraph, match="no such stack: ghost-stack"):
        deploy_order(ROUTED, targets=["ghost-stack"])


def test_deploy_order_reports_a_cycle_naming_its_members_and_nothing_else():
    with pytest.raises(UnresolvedGraph) as exc:
        deploy_order(CYCLE)
    assert str(exc.value) == "dependency cycle among: authentik, paperless"


def test_deploy_order_treats_a_stack_requiring_itself_as_a_cycle():
    with pytest.raises(UnresolvedGraph) as exc:
        deploy_order({"loop": ["loop"]})
    assert str(exc.value) == "dependency cycle among: loop"


def test_deploy_order_fails_on_a_cycle_its_targets_do_not_touch():
    """A broken graph is broken for every target, as a dangling dependency already is."""
    with pytest.raises(UnresolvedGraph) as exc:
        deploy_order({**CYCLE, "standalone": []}, targets=["standalone"])
    assert str(exc.value) == "dependency cycle among: authentik, paperless"


def test_required_by_attributes_a_dependency_to_the_target_that_named_it():
    assert required_by(ROUTED, ["paperless"])["authentik"] == ["paperless"]


def test_required_by_attributes_a_transitive_dependency_to_the_target_not_the_middle():
    assert required_by(ROUTED, ["paperless"])["reverse-proxy"] == ["paperless"]


def test_required_by_names_every_target_that_reaches_a_shared_dependency():
    assert required_by(ROUTED, ["paperless", "authentik"])["reverse-proxy"] == [
        "authentik",
        "paperless",
    ]


def test_required_by_never_makes_a_target_its_own_dependency():
    assert "paperless" not in required_by(ROUTED, ["paperless"])


def test_required_by_rejects_a_dangling_edge_exactly_as_deploy_order_does():
    """Both walk the same declarations, so both must refuse the same broken ones."""
    with pytest.raises(UnresolvedGraph, match="paperless requires ghost-stack"):
        required_by({"paperless": ["ghost-stack"]}, ["paperless"])


def test_required_by_rejects_a_target_that_does_not_exist():
    with pytest.raises(UnresolvedGraph, match="no such stack: ghost-stack"):
        required_by(ROUTED, ["ghost-stack"])


def test_required_by_rejects_a_cycle_exactly_as_deploy_order_does():
    with pytest.raises(UnresolvedGraph) as exc:
        required_by(CYCLE, ["komga"])
    assert str(exc.value) == "dependency cycle among: authentik, paperless"


def test_declared_edges_are_each_stacks_declared_requires():
    stacks = {
        "paperless": make_stack("paperless", requires=("reverse-proxy",)),
        "reverse-proxy": make_stack("reverse-proxy"),
    }
    assert declared_edges(stacks) == {"paperless": ["reverse-proxy"], "reverse-proxy": []}


def test_undeclared_reports_only_the_stacks_with_a_gap():
    stacks = {
        "paperless": make_stack("paperless", DECLARED, requires=("reverse-proxy",)),
        "komga": make_stack("komga", TRAEFIK_LABEL),
    }
    assert undeclared(stacks) == {"komga": {"reverse-proxy"}}


class TestStack:
    """`Stack` — what a compose file gives away about its own dependencies."""

    def _stack(self, name: str, text: str, requires: tuple[str, ...] = ()) -> Stack:
        return Stack(name, ROOT / name / "docker-compose.yml", text, requires, ())

    def test_a_traefik_router_implies_the_reverse_proxy(self):
        assert make_stack("paperless", TRAEFIK_LABEL).inferred == {"reverse-proxy"}

    def test_no_traefik_router_implies_nothing(self):
        assert make_stack("kopia", "image: kopia/kopia").inferred == set()

    def test_a_forward_auth_middleware_implies_authentik(self):
        text = '- "traefik.http.routers.tor.middlewares=authentik@swarm"'
        assert make_stack("tor-browser", text).inferred == {"authentik"}

    def test_an_oidc_issuer_on_the_auth_host_implies_authentik(self):
        text = "- OIDC_CONFIGURATION_URL=https://auth.${BASE_DOMAIN}/x"
        assert make_stack("mealie", text).inferred == {"authentik"}

    def test_a_stack_never_infers_a_dependency_on_itself(self):
        text = TRAEFIK_LABEL + "\n- AUTHENTIK_HOST=https://auth.${BASE_DOMAIN}"
        assert make_stack("authentik", text).inferred == {"reverse-proxy"}
        assert make_stack("reverse-proxy", text).inferred == {"authentik"}

    def test_undeclared_is_what_it_reveals_minus_what_it_declares(self):
        stack = make_stack("paperless", TRAEFIK_LABEL, requires=("reverse-proxy",))
        assert stack.undeclared == set()

    def test_undeclared_names_the_gap(self):
        text = TRAEFIK_LABEL + '\n- "traefik.http.routers.p.middlewares=authentik@swarm"'
        stack = make_stack("paperless", text, requires=("reverse-proxy",))
        assert stack.undeclared == {"authentik"}


class TestStackTree:
    """`StackTree` — reading and validating the declarations off the filesystem."""

    @pytest.fixture
    def subject(self, filesystem, memory_git):
        return StackTree(filesystem, memory_git, ROOT)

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
        self, subject, filesystem, memory_git
    ):
        self._seed(filesystem, paperless=DECLARED, companion=DECLARED)
        memory_git.locate.side_effect = None
        memory_git.locate.return_value = [PurePosixPath("stacks/apps/paperless/docker-compose.yml")]

        assert set(subject.stacks(include_untracked=False)) == {"paperless"}
        memory_git.locate.assert_called_once_with(
            ["stacks/*/docker-compose.yml", "stacks/apps/*/docker-compose.yml"],
            include_untracked=False,
        )

    def test_without_untracked_never_reads_a_stack_git_does_not_track(
        self, subject, filesystem, memory_git
    ):
        self._seed(filesystem, paperless=DECLARED, companion="services: [unclosed\n")
        memory_git.locate.side_effect = None
        memory_git.locate.return_value = [PurePosixPath("stacks/apps/paperless/docker-compose.yml")]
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

    def _seed(self, filesystem: AbstractFileSystem, **stacks: str) -> None:
        for rel, text in compose(**stacks).items():
            filesystem.pipe_file(f"{ROOT}/{rel}", text.encode())


class TestThisRepo:
    """The declarations in the tree itself, against the real filesystem."""

    @pytest.fixture
    def stacks(self, repo_container) -> dict[str, Stack]:
        return repo_container.stack_tree().stacks()

    def test_every_stack_in_the_tree_resolves_in_dependency_order(self, stacks):
        edges = declared_edges(stacks)
        order = deploy_order(edges)
        assert len(order) == len(stacks)
        for stack, requires in edges.items():
            for dependency in requires:
                assert order.index(dependency) < order.index(stack)

    def test_every_dependency_the_tree_reveals_is_declared(self, stacks):
        assert undeclared(stacks) == {}
