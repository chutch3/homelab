"""Tests for the stack dependency graph (`ci plan`).

The dangerous case is a false pass: an order that puts a stack before something
it needs, or a declaration the tree does not actually satisfy. The graph
functions work over plain mappings and are tested as such; everything that
would read the tree goes through an in-memory filesystem.
"""

from __future__ import annotations

import pytest
from conftest import DECLARED, ROOT, TRAEFIK_LABEL, make_stack

from ci.catalog import Stack, UnresolvedGraph
from ci.stackgraph import (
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

CYCLE = {"authentik": ["paperless"], "paperless": ["authentik"], "komga": ["authentik"]}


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


class TestThisRepo:
    """The declarations in the tree itself, against the real filesystem."""

    @pytest.fixture
    def stacks(self, repo_container) -> dict[str, Stack]:
        return repo_container.stack_catalog().stacks()

    def test_every_stack_in_the_tree_resolves_in_dependency_order(self, stacks):
        edges = declared_edges(stacks)
        order = deploy_order(edges)
        assert len(order) == len(stacks)
        for stack, requires in edges.items():
            for dependency in requires:
                assert order.index(dependency) < order.index(stack)

    def test_every_dependency_the_tree_reveals_is_declared(self, stacks):
        assert undeclared(stacks) == {}
