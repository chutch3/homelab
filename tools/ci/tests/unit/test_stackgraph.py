"""Tests for the stack dependency graph (`ci plan`).

The dangerous case is a false pass: an order that puts a stack before something
it needs, or a declaration the tree does not actually satisfy. `resolve` and
`cycle_members` are functions over plain mappings and are tested as such;
everything that would read the tree goes through an in-memory filesystem.
"""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from conftest import ROOT
from fsspec import AbstractFileSystem

from ci.stackgraph import (
    Stack,
    StackTree,
    UnresolvedGraph,
    cycle_members,
    required_by,
    resolve,
)

ROUTED = {
    "reverse-proxy": [],
    "authentik": ["reverse-proxy"],
    "paperless": ["reverse-proxy", "authentik"],
}

TRAEFIK_LABEL = 'services:\n    a:\n        deploy:\n            labels: ["traefik.enable=true"]\n'
DECLARED = "x-homelab:\n    requires: [reverse-proxy]\n" + TRAEFIK_LABEL
CYCLE = {"authentik": ["paperless"], "paperless": ["authentik"], "komga": ["authentik"]}


def compose(**stacks: str) -> dict[str, str]:
    """Seed a fake tree: stack name -> compose text, all under stacks/apps/."""
    return {f"stacks/apps/{name}/docker-compose.yml": text for name, text in stacks.items()}


def test_resolve_orders_every_stack_after_its_dependencies():
    order = resolve(ROUTED)
    assert order.index("reverse-proxy") < order.index("authentik") < order.index("paperless")


def test_resolve_orders_the_whole_tree_when_no_targets_are_named():
    assert set(resolve(ROUTED)) == set(ROUTED)


def test_resolve_pulls_in_only_a_targets_own_dependencies():
    assert resolve(ROUTED, targets=["authentik"]) == ["reverse-proxy", "authentik"]


def test_resolve_orders_independent_stacks_alphabetically():
    assert resolve({"beta": [], "alpha": [], "gamma": []}) == ["alpha", "beta", "gamma"]


def test_resolve_is_deterministic():
    graph = {"d": ["a"], "c": ["a"], "b": ["c", "d"], "a": []}
    assert resolve(graph) == resolve(graph)


def test_resolve_fails_naming_both_ends_of_a_dependency_that_does_not_exist():
    with pytest.raises(UnresolvedGraph) as exc:
        resolve({"paperless": ["ghost-stack"]})
    assert "paperless requires ghost-stack" in str(exc.value)


def test_resolve_fails_naming_a_target_that_does_not_exist():
    with pytest.raises(UnresolvedGraph, match="no such stack: ghost-stack"):
        resolve(ROUTED, targets=["ghost-stack"])


def test_resolve_reports_a_cycle_naming_its_members_and_nothing_else():
    with pytest.raises(UnresolvedGraph) as exc:
        resolve(CYCLE)
    assert str(exc.value) == "dependency cycle among: authentik, paperless"


def test_resolve_treats_a_stack_requiring_itself_as_a_cycle():
    with pytest.raises(UnresolvedGraph) as exc:
        resolve({"loop": ["loop"]})
    assert str(exc.value) == "dependency cycle among: loop"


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


def test_required_by_rejects_a_dangling_edge_exactly_as_resolve_does():
    """Both walk the same declarations, so both must refuse the same broken ones."""
    with pytest.raises(UnresolvedGraph, match="paperless requires ghost-stack"):
        required_by({"paperless": ["ghost-stack"]}, ["paperless"])


def test_required_by_rejects_a_target_that_does_not_exist():
    with pytest.raises(UnresolvedGraph, match="no such stack: ghost-stack"):
        required_by(ROUTED, ["ghost-stack"])


def test_required_by_survives_a_cycle_rather_than_looping_forever():
    assert required_by(CYCLE, ["komga"]) == {"authentik": ["komga"], "paperless": ["komga"]}


def test_cycle_members_names_only_the_cycle_not_the_stacks_it_blocks():
    assert cycle_members(CYCLE, sorted(CYCLE)) == ["authentik", "paperless"]


class TestStack:
    """`Stack` — what a compose file gives away about its own dependencies."""

    def _stack(self, name: str, text: str, requires: tuple[str, ...] = ()) -> Stack:
        return Stack(name, ROOT / name / "docker-compose.yml", text, requires)

    def test_a_traefik_router_implies_the_reverse_proxy(self):
        assert self._stack("paperless", TRAEFIK_LABEL).inferred == {"reverse-proxy"}

    def test_no_traefik_router_implies_nothing(self):
        assert self._stack("kopia", "image: kopia/kopia").inferred == set()

    def test_a_forward_auth_middleware_implies_authentik(self):
        text = '- "traefik.http.routers.tor.middlewares=authentik@swarm"'
        assert self._stack("tor-browser", text).inferred == {"authentik"}

    def test_an_oidc_issuer_on_the_auth_host_implies_authentik(self):
        text = "- OIDC_CONFIGURATION_URL=https://auth.${BASE_DOMAIN}/x"
        assert self._stack("mealie", text).inferred == {"authentik"}

    def test_a_stack_never_infers_a_dependency_on_itself(self):
        text = TRAEFIK_LABEL + "\n- AUTHENTIK_HOST=https://auth.${BASE_DOMAIN}"
        assert self._stack("authentik", text).inferred == {"reverse-proxy"}
        assert self._stack("reverse-proxy", text).inferred == {"authentik"}

    def test_undeclared_is_what_it_reveals_minus_what_it_declares(self):
        stack = self._stack("paperless", TRAEFIK_LABEL, requires=("reverse-proxy",))
        assert stack.undeclared == set()

    def test_undeclared_names_the_gap(self):
        text = TRAEFIK_LABEL + '\n- "traefik.http.routers.p.middlewares=authentik@swarm"'
        stack = self._stack("paperless", text, requires=("reverse-proxy",))
        assert stack.undeclared == {"authentik"}


class TestStackTree:
    """`StackTree` — reading and validating the declarations off the filesystem."""

    @pytest.fixture
    def subject(self, filesystem):
        return StackTree(filesystem, ROOT)

    def _seed(self, filesystem: AbstractFileSystem, **stacks: str) -> None:
        for rel, text in compose(**stacks).items():
            filesystem.pipe_file(f"{ROOT}/{rel}", text.encode())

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

    def test_each_compose_file_is_read_exactly_once(self, subject, filesystem):
        self._seed(filesystem, paperless=DECLARED, komga=DECLARED, kopia=DECLARED)
        filesystem.read_text = Mock(wraps=filesystem.read_text)
        subject.stacks()
        reads = [c.args[0] for c in filesystem.read_text.call_args_list]
        assert sorted(reads) == sorted(set(reads))
        assert len(reads) == 3

    def test_stacks_asking_again_does_not_re_read_the_tree(self, subject, filesystem):
        """Callers ask several questions of one tree; the disk is read for the first."""
        self._seed(filesystem, paperless=DECLARED, komga=DECLARED, kopia=DECLARED)
        filesystem.read_text = Mock(wraps=filesystem.read_text)
        subject.stacks()
        subject.stacks()
        subject.stacks()
        assert filesystem.read_text.call_count == 3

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


class TestDependencyGraph:
    """`DependencyGraph` — the graph over the tree."""

    @pytest.fixture
    def subject(self, container):
        return container.graph()

    def _seed(self, filesystem: AbstractFileSystem, **stacks: str) -> None:
        for rel, text in compose(**stacks).items():
            filesystem.pipe_file(f"{ROOT}/{rel}", text.encode())

    def test_edges_are_the_declarations(self, subject, filesystem):
        self._seed(filesystem, paperless=DECLARED, **{"reverse-proxy": TRAEFIK_LABEL})
        assert subject.edges() == {"paperless": ["reverse-proxy"], "reverse-proxy": []}

    def test_undeclared_reports_only_the_stacks_with_a_gap(self, subject, filesystem):
        self._seed(filesystem, paperless=DECLARED, komga=TRAEFIK_LABEL)
        assert subject.undeclared() == {"komga": {"reverse-proxy"}}

    def test_resolves_in_dependency_order(self, subject, filesystem):
        self._seed(filesystem, paperless=DECLARED, **{"reverse-proxy": "services: {}\n"})
        assert subject.resolve() == ["reverse-proxy", "paperless"]

    def test_a_target_pulls_in_its_dependencies(self, subject, filesystem):
        self._seed(filesystem, paperless=DECLARED, komga=DECLARED,
                   **{"reverse-proxy": "services: {}\n"})
        assert subject.resolve(["paperless"]) == ["reverse-proxy", "paperless"]


class TestThisRepo:
    """The declarations in the tree itself, against the real filesystem."""

    @pytest.fixture
    def subject(self, repo_container):
        return repo_container.graph()

    def test_every_stack_in_the_tree_resolves_in_dependency_order(self, subject):
        order = subject.resolve()
        assert len(order) == len(subject.stacks())
        for stack, requires in subject.edges().items():
            for dependency in requires:
                assert order.index(dependency) < order.index(stack)

    def test_every_dependency_the_tree_reveals_is_declared(self, subject):
        assert subject.undeclared() == {}
