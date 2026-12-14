"""Tests for `ci.deploy.DeployPlanner` — resolved order plus live cluster state.

A plan is only useful if it says what will happen rather than listing
everything, so the assertions here are about the two things that distinguish
the rows: the state each stack is already in, and why it is in the plan at all.
"""

from __future__ import annotations

import json
from unittest.mock import Mock

import pytest
from conftest import ROOT, argvs, responds

from ci.adapters import CommandResult
from ci.deploy import Action, Origin, PlanRow
from ci.stackstate import StackState

LABELS = 'services:\n    a:\n        deploy:\n            labels: [{}]\n'
TRAEFIK = LABELS.format('"traefik.enable=true"')
PROXY = "services: {}\n"
NEEDS_PROXY = "x-homelab:\n    requires: [reverse-proxy]\n" + TRAEFIK
NEEDS_AUTH = "x-homelab:\n    requires: [reverse-proxy, authentik]\n" + LABELS.format(
    '"traefik.enable=true", "traefik.http.routers.p.middlewares=authentik@swarm"'
)

# paperless → authentik → reverse-proxy, so one target exercises a transitive edge.
TREE = {
    "stacks/reverse-proxy/docker-compose.yml": PROXY,
    "stacks/apps/authentik/docker-compose.yml": NEEDS_PROXY,
    "stacks/apps/paperless/docker-compose.yml": NEEDS_AUTH,
}


def _stack_of(service: str, stacks: list[str]) -> str:
    """The namespace label docker would have stamped on the service."""
    owners = [s for s in stacks if service.startswith(f"{s}_")]
    return max(owners, key=len) if owners else ""


def _json_lines(objects) -> str:
    """Docker's `--format '{{json .}}'`: one JSON object per line."""
    return "".join(json.dumps(o) + "\n" for o in objects)


class TestDeployPlanner:
    """`DeployPlanner` — the plan it builds, and the plan it prints."""

    @pytest.fixture
    def subject(self, container, filesystem):
        for rel, text in TREE.items():
            filesystem.pipe_file(f"{ROOT}/{rel}", text.encode())
        return container.planner()

    @pytest.fixture
    def live(self, mock_command_runner):
        """Seed what the cluster reports, written as `service<TAB>replicas` for brevity.

        Rendered into the JSON reads `ci.docker` makes, with each service
        labelled for the stack whose name prefixes it. `updates` maps a service to
        `(state, started, [created, ...])` — its update and its running tasks — and
        adds the two task reads, which only a service with an update needs.
        """

        def _live(stacks: str = "", services: str = "", updates=None) -> None:
            rows = [line.partition("\t") for line in services.splitlines() if line.strip()]
            deployed = stacks.split()
            updates = updates or {}
            reads = [
                CommandResult(0, _json_lines(
                    {"Name": name, "Replicas": replicas} for name, _, replicas in rows
                )),
                CommandResult(0, _json_lines(
                    {"Name": name, "ID": name, "Stack": _stack_of(name, deployed),
                     "Update": updates.get(name, ("none",))[0],
                     **({"Started": updates[name][1]} if name in updates else {})}
                    for name, _, _ in rows
                )),
            ]
            if updates:
                tasks = [(name, created) for name, (_, _, made) in updates.items() for created in made]
                reads += [
                    CommandResult(0, _json_lines({"ID": f"{name}.{i}"} for i, (name, _) in enumerate(tasks))),
                    CommandResult(0, _json_lines(
                        {"Service": name, "Created": created} for name, created in tasks
                    )),
                ]
            responds(mock_command_runner, *reads)

        return _live

    # --- the plan it builds -------------------------------------------------

    def test_rows_a_target_pulls_in_its_chain_each_carrying_its_live_state(
        self, subject, live
    ):
        """One assertion for the whole plan: order, state, and why each row is there."""
        live(
            stacks="reverse-proxy\nauthentik\n",
            services="reverse-proxy_traefik\t1/1\nauthentik_server\t0/1\n",
        )
        assert subject.rows(["paperless"]) == [
            PlanRow("reverse-proxy", StackState.CONVERGED, Origin.DEPENDENCY, ("paperless",)),
            PlanRow("authentik", StackState.PRESENT, Origin.DEPENDENCY, ("paperless",)),
            PlanRow("paperless", StackState.ABSENT, Origin.TARGET),
        ]

    def test_rows_a_shared_dependency_names_every_target_that_needs_it(
        self, subject, live
    ):
        live()
        assert subject.rows(["paperless", "authentik"]) == [
            PlanRow(
                "reverse-proxy",
                StackState.ABSENT,
                Origin.DEPENDENCY,
                ("authentik", "paperless"),
            ),
            PlanRow("authentik", StackState.ABSENT, Origin.TARGET),
            PlanRow("paperless", StackState.ABSENT, Origin.TARGET),
        ]

    def test_rows_a_full_plan_has_no_target_to_attribute_rows_to(self, subject, live):
        live()
        assert subject.rows(None) == [
            PlanRow("reverse-proxy", StackState.ABSENT, Origin.WHOLE_TREE),
            PlanRow("authentik", StackState.ABSENT, Origin.WHOLE_TREE),
            PlanRow("paperless", StackState.ABSENT, Origin.WHOLE_TREE),
        ]

    def test_rows_reads_the_tree_once_though_it_asks_the_graph_twice(
        self, subject, live, filesystem
    ):
        """Order and attribution are two questions; the compose files answer both."""
        filesystem.read_text = Mock(wraps=filesystem.read_text)
        live()
        subject.rows(["paperless"])
        assert filesystem.read_text.call_count == len(TREE)

    # --- what each row will actually do -------------------------------------

    def test_rows_a_converged_dependency_is_skipped_so_its_spec_is_never_touched(
        self, subject, live
    ):
        """Deploying paperless must not restart authentik."""
        live(
            stacks="reverse-proxy\nauthentik\n",
            services="reverse-proxy_traefik\t1/1\nauthentik_server\t1/1\n",
        )
        assert [(r.stack, r.action) for r in subject.rows(["paperless"])] == [
            ("reverse-proxy", Action.SKIP),
            ("authentik", Action.SKIP),
            ("paperless", Action.DEPLOY),
        ]

    def test_rows_a_dependency_short_of_converged_is_deployed(self, subject, live):
        live(stacks="authentik\n", services="authentik_server\t0/1\n")
        assert [(r.stack, r.action) for r in subject.rows(["paperless"])] == [
            ("reverse-proxy", Action.DEPLOY),
            ("authentik", Action.DEPLOY),
            ("paperless", Action.DEPLOY),
        ]

    @pytest.mark.parametrize(
        "replicas,created,action",
        [
            pytest.param(
                "1/1", ["2026-12-14T02:10:19.323261757Z"], Action.SKIP,
                id="its-only-task-is-new",
            ),
            pytest.param(
                "3/3",
                ["2026-12-14T02:10:19.323261757Z",
                 "2026-12-13T18:00:00.000000001Z", "2026-12-13T18:00:00.5Z"],
                Action.DEPLOY,
                id="two-tasks-still-run-the-old-spec",
            ),
        ],
    )
    def test_rows_a_dependency_whose_update_paused_is_judged_by_its_tasks(
        self, subject, live, replicas, created, action
    ):
        live(
            stacks="authentik\n",
            services=f"authentik_server\t{replicas}\n",
            updates={"authentik_server": ("paused", "2026-12-14T02:09:34.661984095Z", created)},
        )
        assert [(r.stack, r.action) for r in subject.rows(["paperless"])] == [
            ("reverse-proxy", Action.DEPLOY),
            ("authentik", action),
            ("paperless", Action.DEPLOY),
        ]

    def test_rows_an_explicit_target_deploys_even_when_already_converged(
        self, subject, live
    ):
        live(stacks="paperless\n", services="paperless_web\t1/1\n")
        assert [r for r in subject.rows(["paperless"]) if r.stack == "paperless"][0].action is (
            Action.DEPLOY
        )

    def test_rows_a_full_plan_over_a_converged_cluster_has_nothing_to_do(
        self, subject, live
    ):
        """The resume: a re-run from the top redeploys nothing it already converged."""
        live(
            stacks="reverse-proxy\nauthentik\npaperless\n",
            services=(
                "reverse-proxy_traefik\t1/1\nauthentik_server\t1/1\npaperless_web\t1/1\n"
            ),
        )
        assert [r.action for r in subject.rows(None)] == [Action.SKIP] * 3

    # --- the plan it prints --------------------------------------------------

    def test_report_leads_each_row_with_what_will_happen_to_it(
        self, subject, live, capsys
    ):
        """One column says what the run does, the other why the row is here."""
        live(stacks="reverse-proxy\n", services="reverse-proxy_traefik\t1/1\n")
        assert subject.report(["paperless"]) == 0
        assert [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()] == [
            "skip reverse-proxy converged → required by paperless",
            "deploy authentik absent → required by paperless",
            "deploy paperless absent → explicit target",
        ]

    def test_report_a_full_plan_skips_what_has_converged_and_names_no_cause(
        self, subject, live, capsys
    ):
        live(stacks="reverse-proxy\n", services="reverse-proxy_traefik\t1/1\n")
        assert subject.report(None) == 0
        assert [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()] == [
            "skip reverse-proxy converged",
            "deploy authentik absent",
            "deploy paperless absent",
        ]

    def test_report_aligns_the_columns_so_the_states_can_be_scanned(self, subject, live, capsys):
        live()
        subject.report(["paperless"])
        assert len({line.index("→") for line in capsys.readouterr().out.splitlines()}) == 1

    def test_report_logs_the_count_so_stdout_carries_only_the_plan(
        self, subject, live, capsys, caplog
    ):
        live()
        subject.report(["paperless"])
        assert "3 stack(s), 3 to deploy — plan only, nothing deployed." in caplog.text
        assert "stack(s)" not in capsys.readouterr().out

    def test_report_a_whole_tree_plan_over_an_empty_repo_is_not_an_error(
        self, subject, filesystem, live, capsys
    ):
        """Nothing asked for and nothing found is empty, not wrong."""
        filesystem.rm(str(ROOT), recursive=True)
        live()
        assert subject.report(None) == 0
        assert capsys.readouterr().out == ""

    def test_report_as_json_emits_the_deploy_order_the_playbook_loops_over(
        self, subject, live, capsys
    ):
        """Three fields, all of them read: the playbook deploys, skips, and reports."""
        live(stacks="reverse-proxy\n", services="reverse-proxy_traefik\t1/1\n")
        assert subject.report(["paperless"], as_json=True) == 0
        assert json.loads(capsys.readouterr().out) == [
            {"stack": "reverse-proxy", "state": "converged", "action": "skip"},
            {"stack": "authentik", "state": "absent", "action": "deploy"},
            {"stack": "paperless", "state": "absent", "action": "deploy"},
        ]

    def test_report_as_json_stays_silent_on_stdout_when_the_graph_is_broken(
        self, subject, filesystem, capsys
    ):
        """A parse of half a plan is worse than none, so stdout carries nothing."""
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/ghost/docker-compose.yml",
            b"x-homelab:\n    requires: [nope]\nservices: {}\n",
        )
        assert subject.report(None, as_json=True) == 1
        assert capsys.readouterr().out == ""

    def test_report_only_ever_reads_the_cluster(self, subject, live, mock_command_runner):
        """One listing, and the inspect only when there is something to inspect."""
        live()
        subject.report(None)
        assert [argv[:3] for argv in argvs(mock_command_runner)] == [["docker", "service", "ls"]]

    def test_report_inspects_the_services_the_listing_named(self, subject, live, mock_command_runner):
        live(stacks="reverse-proxy", services="reverse-proxy_traefik\t1/1\n")
        subject.report(None)
        assert [argv[:3] for argv in argvs(mock_command_runner)] == [
            ["docker", "service", "ls"],
            ["docker", "service", "inspect"],
        ]

    def test_report_an_unresolvable_graph_exits_one_before_touching_the_cluster(
        self, subject, filesystem, capsys, caplog, mock_command_runner
    ):
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/ghost/docker-compose.yml",
            b"x-homelab:\n    requires: [nope]\nservices: {}\n",
        )
        assert subject.report(None) == 1
        assert capsys.readouterr().out == ""
        assert "ghost requires nope" in caplog.text
        assert argvs(mock_command_runner) == []

    def test_report_an_unreachable_cluster_exits_one_and_explains(self, subject, mock_command_runner, caplog):
        responds(mock_command_runner, CommandResult(1, "", "Cannot connect to the Docker daemon"))
        assert subject.report(None) == 1
        assert "Cannot connect to the Docker daemon" in caplog.text
