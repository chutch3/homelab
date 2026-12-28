from __future__ import annotations

import json
from pathlib import PurePosixPath

import pytest
from ci.models import Suite, SuiteKind, TestGroup, Tier
from ci.testing.language import UNTIERED_LABEL
from conftest import ROOT


class TestPythonLanguage:
    @pytest.fixture
    def subject(self, container, filesystem):
        with container.override_providers(filesystem=filesystem):
            yield container.python_language()

    def test_find_suite_returns_a_tier_for_each_tier_dir_under_tests(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/stacks/apps/warden/app/tests/unit/test_a.py")
        filesystem.touch(f"{ROOT}/stacks/apps/warden/app/tests/integration/test_b.py")

        suite = subject.find_suite(ROOT / "stacks/apps/warden/app")

        assert suite == Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset(
                {
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit")),
                    TestGroup(Tier.INTEGRATION, PurePosixPath("tests/integration")),
                }
            ),
        )

    def test_find_suite_records_the_projects_test_compose(self, subject, filesystem):
        filesystem.touch(f"{ROOT}/stacks/apps/fiber/app/tests/unit/test_a.py")
        filesystem.touch(f"{ROOT}/stacks/apps/fiber/app/compose.test.yml")

        suite = subject.find_suite(ROOT / "stacks/apps/fiber/app")

        assert suite == Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset({TestGroup(Tier.UNIT, PurePosixPath("tests/unit"))}),
            compose=PurePosixPath("compose.test.yml"),
        )

    def test_find_suite_ignores_non_tier_dirs_and_other_projects(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/stacks/apps/warden/app/tests/unit/test_a.py")
        filesystem.touch(f"{ROOT}/stacks/apps/warden/app/tests/fixtures/conftest.py")
        filesystem.touch(f"{ROOT}/stacks/apps/fiber/app/tests/e2e/test_b.py")

        suite = subject.find_suite(ROOT / "stacks/apps/warden/app")

        assert suite == Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset({TestGroup(Tier.UNIT, PurePosixPath("tests/unit"))}),
        )

    def test_find_suite_returns_none_without_a_tests_dir(self, subject, filesystem):
        filesystem.touch(f"{ROOT}/stacks/apps/warden/app/pyproject.toml")
        filesystem.touch(f"{ROOT}/stacks/apps/warden/app/src/warden/main.py")

        suite = subject.find_suite(ROOT / "stacks/apps/warden/app")

        assert suite is None

    def test_find_suite_returns_an_untiered_suite_when_tests_has_no_tier_dirs(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/stacks/apps/warden/app/tests/test_a.py")

        suite = subject.find_suite(ROOT / "stacks/apps/warden/app")

        assert suite == Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset({TestGroup(None, None)}),
        )

    def test_find_suite_matches_tier_dirs_by_name_not_substring(
        self, subject, filesystem
    ):
        filesystem.touch(
            f"{ROOT}/stacks/apps/community/app/tests/integration/test_a.py"
        )

        suite = subject.find_suite(ROOT / "stacks/apps/community/app")

        assert suite == Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset(
                {TestGroup(Tier.INTEGRATION, PurePosixPath("tests/integration"))}
            ),
        )

    def test_find_suite_only_looks_in_the_projects_own_tests_dir(
        self, subject, filesystem
    ):
        filesystem.touch(
            f"{ROOT}/stacks/apps/warden/app/.venv/lib/python3.12/site-packages/dep/tests/unit/test_x.py"
        )

        suite = subject.find_suite(ROOT / "stacks/apps/warden/app")

        assert suite is None

    def test_find_suite_only_counts_dirs_directly_under_tests_as_tiers(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/stacks/apps/e2e/app/tests/integration/unit/test_x.py")

        suite = subject.find_suite(ROOT / "stacks/apps/e2e/app")

        assert suite == Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset(
                {TestGroup(Tier.INTEGRATION, PurePosixPath("tests/integration"))}
            ),
        )

    def test_find_suite_skips_a_tier_dir_without_python_tests(
        self, subject, filesystem
    ):
        filesystem.touch(
            f"{ROOT}/stacks/apps/disktracker/tests/unit/generate_test.bats"
        )
        filesystem.touch(f"{ROOT}/stacks/apps/disktracker/tests/e2e/test_ui.py")

        suite = subject.find_suite(ROOT / "stacks/apps/disktracker")

        assert suite == Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset({TestGroup(Tier.E2E, PurePosixPath("tests/e2e"))}),
        )

    def test_find_suite_returns_none_when_no_tier_dir_holds_python_tests(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/stacks/apps/kiwix/tests/unit/zim_manager_test.bats")

        assert subject.find_suite(ROOT / "stacks/apps/kiwix") is None

    def test_python_projects_are_marked_by_pyproject_toml(self, subject):
        assert subject.manifest == "pyproject.toml"
        assert subject.kind == SuiteKind.PYTHON

    def test_build_test_commands_runs_pytest_on_the_groups_with_opts(self, subject):
        suite = Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset(
                {
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit")),
                    TestGroup(Tier.INTEGRATION, PurePosixPath("tests/integration")),
                }
            ),
        )

        commands = subject.build_test_commands(suite, "-x -k quota", None)

        assert commands == [
            [
                "uv",
                "run",
                "pytest",
                "tests/integration",
                "tests/unit",
                "-x",
                "-k",
                "quota",
            ]
        ]

    def test_build_test_commands_runs_plain_pytest_for_an_untiered_suite(self, subject):
        suite = Suite(kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(None, None)}))

        commands = subject.build_test_commands(suite, "-x", None)

        assert commands == [["uv", "run", "pytest", "-x"]]

    def test_build_test_commands_runs_the_suite_inside_its_test_compose(self, subject):
        suite = Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset({TestGroup(Tier.UNIT, PurePosixPath("tests/unit"))}),
            compose=PurePosixPath("compose.test.yml"),
        )

        commands = subject.build_test_commands(suite, "-x", None)

        assert commands == [
            [
                "docker",
                "compose",
                "-f",
                "compose.test.yml",
                "run",
                "--rm",
                "--build",
                "tests",
                "uv",
                "run",
                "pytest",
                "tests/unit",
                "-x",
            ]
        ]

    def test_build_test_commands_keeps_e2e_on_the_host_and_clears_its_addopts(
        self, subject
    ):
        suite = Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset({TestGroup(Tier.E2E, PurePosixPath("tests/e2e"))}),
            compose=PurePosixPath("compose.test.yml"),
        )

        commands = subject.build_test_commands(suite, "-x", Tier.E2E)

        assert commands == [
            ["uv", "run", "pytest", "tests/e2e", "-o", "addopts=", "-x"]
        ]

    def test_describe_names_the_suites_tiers_in_run_order(self, subject):
        suite = Suite(
            kind=SuiteKind.PYTHON,
            groups=frozenset(
                {
                    TestGroup(Tier.INTEGRATION, PurePosixPath("tests/integration")),
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit")),
                }
            ),
        )

        assert subject.describe(suite) == "unit integration"

    def test_describe_gives_an_untiered_suite_the_untiered_label(self, subject):
        suite = Suite(kind=SuiteKind.PYTHON, groups=frozenset({TestGroup(None, None)}))

        assert subject.describe(suite) == UNTIERED_LABEL


class TestJsLanguage:
    @pytest.fixture
    def subject(self, container):
        return container.js_language()

    def test_find_suite_returns_the_test_script_and_a_tier_for_each_tier_script(
        self, subject, filesystem
    ):
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/fiber/ui/package.json",
            json.dumps(
                {
                    "scripts": {
                        "test": "vitest run",
                        "test:unit": "vitest run unit",
                        "test:integration": "vitest run integration",
                    }
                }
            ).encode(),
        )

        suite = subject.find_suite(ROOT / "stacks/apps/fiber/ui")

        assert suite == Suite(
            kind=SuiteKind.JS,
            groups=frozenset(
                {
                    TestGroup(None, None),
                    TestGroup(Tier.UNIT, None),
                    TestGroup(Tier.INTEGRATION, None),
                }
            ),
        )

    def test_find_suite_returns_none_without_a_test_script(self, subject, filesystem):
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/fiber/ui/package.json",
            json.dumps({"scripts": {"build": "vite build"}}).encode(),
        )

        suite = subject.find_suite(ROOT / "stacks/apps/fiber/ui")

        assert suite is None

    def test_find_suite_returns_an_untiered_suite_ignoring_non_tier_scripts(
        self, subject, filesystem
    ):
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/fiber/ui/package.json",
            json.dumps(
                {
                    "scripts": {
                        "test": "vitest run",
                        "test:watch": "vitest",
                        "test:coverage": "vitest run --coverage",
                    }
                }
            ).encode(),
        )

        suite = subject.find_suite(ROOT / "stacks/apps/fiber/ui")

        assert suite == Suite(
            kind=SuiteKind.JS, groups=frozenset({TestGroup(None, None)})
        )

    def test_js_projects_are_marked_by_package_json(self, subject):
        assert subject.manifest == "package.json"
        assert subject.kind == SuiteKind.JS

    def test_find_suite_returns_none_with_tier_scripts_but_no_test_script(
        self, subject, filesystem
    ):
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/fiber/ui/package.json",
            json.dumps({"scripts": {"test:unit": "vitest run unit"}}).encode(),
        )

        suite = subject.find_suite(ROOT / "stacks/apps/fiber/ui")

        assert suite is None

    def test_find_suite_returns_none_without_a_scripts_key(self, subject, filesystem):
        filesystem.pipe_file(
            f"{ROOT}/stacks/apps/fiber/ui/package.json",
            json.dumps({"name": "ui"}).encode(),
        )

        suite = subject.find_suite(ROOT / "stacks/apps/fiber/ui")

        assert suite is None

    def test_find_suite_returns_none_when_package_json_is_not_valid_json(
        self, subject, filesystem
    ):
        filesystem.pipe_file(f"{ROOT}/stacks/apps/fiber/ui/package.json", b"{not json")

        suite = subject.find_suite(ROOT / "stacks/apps/fiber/ui")

        assert suite is None

    def test_build_test_commands_installs_then_runs_each_tier_script_with_opts(
        self, subject
    ):
        suite = Suite(
            kind=SuiteKind.JS,
            groups=frozenset(
                {TestGroup(Tier.UNIT, None), TestGroup(Tier.INTEGRATION, None)}
            ),
        )

        commands = subject.build_test_commands(suite, "--bail 1", None)

        assert commands == [
            ["npm", "ci"],
            ["npm", "run", "test:integration", "--", "--bail", "1"],
            ["npm", "run", "test:unit", "--", "--bail", "1"],
        ]

    def test_build_test_commands_runs_the_test_script_for_an_untiered_suite(
        self, subject
    ):
        suite = Suite(kind=SuiteKind.JS, groups=frozenset({TestGroup(None, None)}))

        commands = subject.build_test_commands(suite, "", None)

        assert commands == [["npm", "ci"], ["npm", "run", "test"]]

    @pytest.mark.parametrize(
        "group,label",
        [
            pytest.param(TestGroup(None, None), "npm run test", id="default"),
            pytest.param(TestGroup(Tier.UNIT, None), "npm run test:unit", id="a-tier"),
        ],
    )
    def test_describe_names_the_script_it_runs(self, subject, group, label):
        suite = Suite(kind=SuiteKind.JS, groups=frozenset({group}))

        assert subject.describe(suite) == label


class TestAnsibleLanguage:
    @pytest.fixture
    def subject(self, container, filesystem):
        with container.override_providers(filesystem=filesystem):
            yield container.ansible_language()

    def test_ansible_projects_are_marked_by_ansible_cfg(self, subject):
        assert subject.manifest == "ansible.cfg"

    def test_find_suite_returns_a_group_for_each_test_playbook_in_a_tier_dir(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/ansible/tests/unit/test-dns.yml")
        filesystem.touch(f"{ROOT}/ansible/tests/unit/test-preflight.yml")
        filesystem.touch(f"{ROOT}/ansible/tests/e2e/test-deploy.yml")

        suite = subject.find_suite(ROOT / "ansible")

        assert suite == Suite(
            kind=SuiteKind.ANSIBLE,
            groups=frozenset(
                {
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit/test-dns.yml")),
                    TestGroup(
                        Tier.UNIT, PurePosixPath("tests/unit/test-preflight.yml")
                    ),
                    TestGroup(Tier.E2E, PurePosixPath("tests/e2e/test-deploy.yml")),
                }
            ),
        )

    def test_find_suite_ignores_files_that_are_not_test_playbooks(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/ansible/tests/unit/test-dns.yml")
        filesystem.touch(f"{ROOT}/ansible/tests/unit/inventory/hosts.yml")
        filesystem.touch(f"{ROOT}/ansible/tests/unit/fixtures/test-stub.yml")
        filesystem.touch(f"{ROOT}/ansible/tests/unit/dns/test-nested.yml")
        filesystem.touch(f"{ROOT}/ansible/tests/unit/helpers.yml")

        suite = subject.find_suite(ROOT / "ansible")

        assert suite == Suite(
            kind=SuiteKind.ANSIBLE,
            groups=frozenset(
                {TestGroup(Tier.UNIT, PurePosixPath("tests/unit/test-dns.yml"))}
            ),
        )

    def test_find_suite_returns_none_without_test_playbooks(self, subject, filesystem):
        filesystem.touch(f"{ROOT}/ansible/ansible.cfg")
        filesystem.touch(f"{ROOT}/ansible/playbooks/site.yml")

        assert subject.find_suite(ROOT / "ansible") is None

    @pytest.mark.parametrize(
        "opts,args",
        [
            pytest.param("", [], id="no-opts"),
            pytest.param("-v --diff", ["-v", "--diff"], id="opts"),
        ],
    )
    def test_build_test_commands_runs_each_playbook_on_its_tiers_inventory_with_opts(
        self, subject, opts, args
    ):
        suite = Suite(
            kind=SuiteKind.ANSIBLE,
            groups=frozenset(
                {
                    TestGroup(
                        Tier.UNIT, PurePosixPath("tests/unit/test-preflight.yml")
                    ),
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit/test-dns.yml")),
                }
            ),
        )

        commands = subject.build_test_commands(suite, opts, Tier.UNIT)

        assert commands == [
            playbook("tests/unit/inventory/", "tests/unit/test-dns.yml", *args),
            playbook("tests/unit/inventory/", "tests/unit/test-preflight.yml", *args),
        ]

    def test_describe_names_the_suites_tiers_in_run_order(self, subject):
        suite = Suite(
            kind=SuiteKind.ANSIBLE,
            groups=frozenset(
                {
                    TestGroup(
                        Tier.INTEGRATION, PurePosixPath("tests/integration/test-a.yml")
                    ),
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit/test-b.yml")),
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit/test-c.yml")),
                }
            ),
        )

        assert subject.describe(suite) == "unit integration"


class TestBashLanguage:
    @pytest.fixture
    def subject(self, container, filesystem):
        with container.override_providers(filesystem=filesystem):
            yield container.bash_language()

    def test_bash_projects_are_marked_by_bats_files_in_a_tier_dir(self, subject):
        assert subject.manifest == "tests/*/*.bats"
        assert subject.kind == SuiteKind.BASH

    def test_find_suite_returns_a_group_for_each_tier_dir_holding_bats_files(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/stacks/apps/kiwix/tests/unit/zim_manager_test.bats")
        filesystem.touch(f"{ROOT}/stacks/apps/kiwix/tests/unit/setup_test.bats")
        filesystem.touch(f"{ROOT}/stacks/apps/kiwix/tests/integration/nas_test.bats")
        filesystem.touch(f"{ROOT}/stacks/apps/kiwix/tests/e2e/test_ui.py")

        suite = subject.find_suite(ROOT / "stacks/apps/kiwix")

        assert suite == Suite(
            kind=SuiteKind.BASH,
            groups=frozenset(
                {
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit")),
                    TestGroup(Tier.INTEGRATION, PurePosixPath("tests/integration")),
                }
            ),
        )

    def test_find_suite_returns_none_without_bats_files_in_a_tier_dir(
        self, subject, filesystem
    ):
        filesystem.touch(f"{ROOT}/stacks/apps/kiwix/tests/helper_test.bats")
        filesystem.touch(f"{ROOT}/stacks/apps/kiwix/tests/unit/test_helper.bash")

        assert subject.find_suite(ROOT / "stacks/apps/kiwix") is None

    @pytest.mark.parametrize(
        "opts,args",
        [
            pytest.param("", [], id="no-opts"),
            pytest.param("--tap --jobs 2", ["--tap", "--jobs", "2"], id="opts"),
        ],
    )
    def test_build_test_commands_runs_bats_on_the_tier_dirs_with_opts(
        self, subject, opts, args
    ):
        suite = Suite(
            kind=SuiteKind.BASH,
            groups=frozenset(
                {
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit")),
                    TestGroup(Tier.INTEGRATION, PurePosixPath("tests/integration")),
                }
            ),
        )

        commands = subject.build_test_commands(suite, opts, None)

        assert commands == [["bats", "tests/integration", "tests/unit", *args]]

    def test_describe_names_the_suites_tiers_in_run_order(self, subject):
        suite = Suite(
            kind=SuiteKind.BASH,
            groups=frozenset(
                {
                    TestGroup(Tier.INTEGRATION, PurePosixPath("tests/integration")),
                    TestGroup(Tier.UNIT, PurePosixPath("tests/unit")),
                }
            ),
        )

        assert subject.describe(suite) == "unit integration"


def playbook(inventory: str, path: str, *opts: str) -> list[str]:
    """The command that runs one test playbook."""
    return ["uv", "run", "ansible-playbook", "-i", inventory, path, *opts]
