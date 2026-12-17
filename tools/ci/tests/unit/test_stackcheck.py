"""Tests for the invariants `ci check-stacks` holds the stacks to, and the ratchet file."""

from __future__ import annotations

from dataclasses import replace
from pathlib import PurePosixPath

import pytest
from conftest import ROOT, TRAEFIK_LABEL, make_service, make_stack, pulled

from ci.stackcheck import RATCHET_FILE, check_stacks, load_ratchet, parse_ratchet
from ci.stackgraph import Stack


def test_check_stacks_passes_stacks_that_resolve_declare_and_report_readiness(caplog):
    paperless = make_stack("paperless", TRAEFIK_LABEL, requires=("reverse-proxy",))
    proxy = make_stack("reverse-proxy", services=(pulled(healthcheck=True),))
    assert check(paperless, proxy, ratchet=frozenset({"paperless"})) == 0
    assert "✓ 2 stacks" in caplog.text


def test_check_stacks_names_the_stack_hiding_an_undeclared_dependency(caplog):
    komga = make_stack("komga", TRAEFIK_LABEL)
    assert check(komga, make_stack("reverse-proxy", services=(pulled(healthcheck=True),)), ratchet=frozenset({"komga"})) == 1
    assert "    komga: reverse-proxy" in caplog.text


def test_check_stacks_fails_on_an_unresolvable_graph_before_looking_for_gaps(caplog):
    assert check(make_stack("gamarr", "services: {}\n", requires=("romm",))) == 1
    assert "gamarr requires romm" in caplog.text


def test_check_stacks_names_a_stack_with_no_healthcheck(caplog):
    assert check(make_stack("newcomer", services=(pulled(),))) == 1
    assert "newcomer" in caplog.text


def test_check_stacks_accepts_one_service_with_a_healthcheck_out_of_several():
    assert check(make_stack("newcomer", services=(pulled(healthcheck=True), pulled("b")))) == 0


def test_check_stacks_names_every_offender_not_just_the_first(caplog):
    assert check(make_stack("one", services=(pulled(),)), make_stack("two", services=(pulled(),))) == 1
    assert "one" in caplog.text and "two" in caplog.text


def test_check_stacks_lets_a_stack_on_the_ratchet_lack_a_healthcheck():
    """The baseline is the debt that exists today; it fails only when it grows."""
    assert check(make_stack("legacy", services=(pulled(),)), ratchet=frozenset({"legacy"})) == 0


def test_check_stacks_still_fails_a_stack_the_ratchet_does_not_name(caplog):
    legacy, newcomer = make_stack("legacy", services=(pulled(),)), make_stack("newcomer", services=(pulled(),))
    assert check(legacy, newcomer, ratchet=frozenset({"legacy"})) == 1
    assert "newcomer" in caplog.text and "    legacy" not in caplog.text


def test_check_stacks_fails_a_ratchet_naming_a_stack_that_has_gained_a_healthcheck(caplog):
    """A name left on the list after the fact hides the next regression."""
    assert check(make_stack("reformed", services=(pulled(healthcheck=True),)), ratchet=frozenset({"reformed"})) == 1
    assert "reformed" in caplog.text


def test_check_stacks_fails_a_ratchet_naming_a_stack_that_no_longer_exists(caplog):
    assert check(make_stack("newcomer", services=(pulled(healthcheck=True),)), ratchet=frozenset({"deleted-stack"})) == 1
    assert "deleted-stack" in caplog.text


def test_check_stacks_names_an_image_whose_dockerfile_is_not_in_the_commit(caplog):
    assert check(make_stack("warden", services=(make_service("warden", healthcheck=True),))) == 1
    assert "    warden: stacks/apps/warden/Dockerfile" in caplog.text


def test_check_stacks_accepts_an_image_whose_dockerfile_is_in_the_commit():
    warden = make_stack(
        "warden", services=(make_service("warden", healthcheck=True), pulled("redis"))
    )
    assert check(warden, tracked=frozenset({PurePosixPath("stacks/apps/warden/Dockerfile")})) == 0


def test_check_stacks_reads_a_named_dockerfile_relative_to_its_build_context(caplog):
    service = make_service("warden", healthcheck=True)
    assert service.build is not None
    named = replace(service, build=replace(service.build, dockerfile="app/Dockerfile"))
    assert check(make_stack("warden", services=(named,))) == 1
    assert "    warden: stacks/apps/warden/app/Dockerfile" in caplog.text


def test_check_stacks_says_which_names_to_delete_from_the_ratchet(caplog):
    exempt = frozenset({"reformed", "deleted-stack"})
    assert check(make_stack("reformed", services=(pulled(healthcheck=True),)), ratchet=exempt) == 1
    assert RATCHET_FILE in caplog.text
    assert "reformed" in caplog.text and "deleted-stack" in caplog.text


def test_load_ratchet_reads_the_file_at_the_repo_root(filesystem):
    filesystem.pipe_file(f"{ROOT}/{RATCHET_FILE}", b"without_healthcheck:\n  - komga\n")
    assert load_ratchet(filesystem, ROOT) == {"komga"}


def test_load_ratchet_treats_a_missing_file_as_no_exemptions(filesystem):
    assert load_ratchet(filesystem, ROOT) == frozenset()


def test_parse_ratchet_reads_the_names_it_lists():
    assert parse_ratchet("without_healthcheck:\n  - komga\n  - radarr\n") == {"komga", "radarr"}


def test_parse_ratchet_treats_an_absent_or_empty_file_as_no_exemptions():
    assert parse_ratchet("") == frozenset()
    assert parse_ratchet("without_healthcheck:\n") == frozenset()


@pytest.mark.parametrize("text", ["without_healthcheck: komga\n", "without_healthcheck:\n  - [x]\n"])
def test_parse_ratchet_refuses_anything_that_is_not_a_list_of_names(text):
    with pytest.raises(ValueError, match="without_healthcheck"):
        parse_ratchet(text)


def check(
    *stacks: Stack,
    ratchet: frozenset[str] = frozenset(),
    tracked: frozenset[PurePosixPath] = frozenset(),
) -> int:
    return check_stacks({s.name: s for s in stacks}, ratchet, tracked=tracked)
