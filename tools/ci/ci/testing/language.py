import json
import logging
import shlex
from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath
from typing import ClassVar

from fsspec import AbstractFileSystem

from ci.models import Suite, SuiteKind, TestGroup, Tier

log = logging.getLogger(__name__)

UNTIERED_LABEL = "all tests"


class Language(ABC):
    """A test ecosystem that recognizes projects by their manifest file.

    Attributes:
        kind: The suite kind this language produces.
        manifest: Glob, relative to a project directory, of the files that mark
            it, e.g. ``pyproject.toml``.
    """

    kind: ClassVar[SuiteKind]
    manifest: ClassVar[str]

    @abstractmethod
    def find_suite(self, project_dir: Path) -> Suite | None:
        """Describe the suite in a project directory.

        Args:
            project_dir: Absolute path to the directory holding the manifest.

        Returns:
            The suite, or None if the project has no tests in this language.
        """

    @abstractmethod
    def build_test_commands(
        self, suite: Suite, opts: str, tier: Tier | None
    ) -> list[list[str]]:
        """Build the commands that run a suite, in order.

        Args:
            suite: The suite to run, already narrowed to the groups to run.
            opts: Extra arguments for the test runner, as one shell-style string.
            tier: The tier asked for, or None for the suite's default run.

        Returns:
            The argv of each command to run in the project directory. The
            runner stops at the first one that fails.
        """

    @abstractmethod
    def describe(self, suite: Suite) -> str:
        """Describe what running a suite will do, for the run's progress log.

        Args:
            suite: The suite about to run, already narrowed to the groups to run.

        Returns:
            A short label, e.g. its tiers or the script it runs.
        """


class PythonLanguage(Language):
    """A test ecosystem that recognizes projects by their manifest file.

    Attributes:
        kind: The suite kind this language produces.
        manifest: Filename that marks a project directory, e.g. ``pyproject.toml``.
        test_compose: Filename of a compose file whose ``tests`` service the
            suite runs inside.
    """

    kind: ClassVar[SuiteKind] = SuiteKind.PYTHON
    manifest: ClassVar[str] = "pyproject.toml"
    test_compose: ClassVar[str] = "compose.test.yml"

    def __init__(self, filesystem: AbstractFileSystem):
        self._filesystem = filesystem

    def find_suite(self, project_dir: Path) -> Suite | None:
        """Describe the suite in a project directory.

        Args:
            project_dir: Absolute path to the directory holding the manifest.

        Returns:
            The suite, recording the project's test compose when it has one, or
            None if the project has no tests in this language. A tier dir counts
            only if it holds Python tests, since another language's suite (e.g.
            bats) may share the project's ``tests/``.
        """
        tests_dir = project_dir / "tests"

        if not self._filesystem.isdir(str(tests_dir)):
            return None

        tier_dirs = [
            tier for tier in Tier if self._filesystem.isdir(str(tests_dir / tier.value))
        ]
        groups = [
            TestGroup(tier=tier, path=PurePosixPath(f"{tests_dir.name}/{tier.value}"))
            for tier in tier_dirs
            if self._holds_python_tests(tests_dir / tier.value)
        ]

        if not tier_dirs:
            groups.append(TestGroup(None, path=None))
        elif not groups:
            return None

        compose = (
            PurePosixPath(self.test_compose)
            if self._filesystem.exists(str(project_dir / self.test_compose))
            else None
        )
        return Suite(kind=self.kind, groups=frozenset(groups), compose=compose)

    def _holds_python_tests(self, tier_dir: Path) -> bool:
        """Whether pytest would collect anything under a tier dir.

        Args:
            tier_dir: Absolute path to one ``tests/<tier>`` dir.

        Returns:
            True if it holds a ``test_*.py`` or ``*_test.py`` at any depth.
        """
        return any(
            self._filesystem.glob(str(tier_dir / "**" / pattern))
            for pattern in ("test_*.py", "*_test.py")
        )

    def build_test_commands(
        self, suite: Suite, opts: str, tier: Tier | None
    ) -> list[list[str]]:
        """Build one pytest call over every group in the suite.

        A single tier is a partial run, so the project's ``addopts`` are cleared:
        its coverage gate measures the whole suite, and it may deselect the very
        tier asked for (``tools/ci`` deselects e2e by default). A suite with a
        test compose runs inside its ``tests`` service, except e2e.

        Args:
            suite: The Python suite to run.
            opts: Extra pytest arguments, as one shell-style string.
            tier: The tier asked for, or None for the suite's default run.

        Returns:
            A single ``uv run pytest`` command.
        """
        paths = sorted(str(group.path) for group in suite.groups if group.path)
        partial = ["-o", "addopts="] if tier else []
        # note: e2e bind mounts resolve on the Docker host, so it never runs inside.
        on_host = any(group.tier == Tier.E2E for group in suite.groups)
        inside = (
            [
                "docker",
                "compose",
                "-f",
                str(suite.compose),
                "run",
                "--rm",
                "--build",
                "tests",
            ]
            if suite.compose and not on_host
            else []
        )
        return [[*inside, "uv", "run", "pytest", *paths, *partial, *shlex.split(opts)]]

    def describe(self, suite: Suite) -> str:
        """Name the suite's tiers, in the order they run.

        Args:
            suite: The Python suite about to run.

        Returns:
            The tiers joined by spaces, e.g. ``unit integration``, or
            ``UNTIERED_LABEL`` for an untiered suite, which runs every test.
        """
        tiers = {group.tier for group in suite.groups}
        return " ".join(tier.value for tier in Tier if tier in tiers) or UNTIERED_LABEL


class JsLanguage(Language):
    """JS projects, whose suites are declared as ``package.json`` scripts.

    A ``test`` script makes the project a suite, and each ``test:<tier>``
    script adds that tier.

    Attributes:
        kind: Always ``SuiteKind.JS``.
        manifest: ``package.json``, which marks a JS project directory.
    """

    kind: ClassVar[SuiteKind] = SuiteKind.JS
    manifest: ClassVar[str] = "package.json"

    def __init__(self, filesystem: AbstractFileSystem):
        self._filesystem = filesystem

    def find_suite(self, project_dir: Path) -> Suite | None:
        """Describe the suite declared in a project's ``package.json`` scripts.

        Args:
            project_dir: Absolute path to the directory holding ``package.json``.

        Returns:
            A suite with a group for the ``test`` script and one for each
            ``test:<tier>`` script, or None if there is no ``test`` script or
            ``package.json`` isn't valid JSON.
        """
        path = project_dir / self.manifest
        try:
            content = json.loads(self._filesystem.read_text(str(path)))
        except json.JSONDecodeError:
            log.warning("%s isn't valid JSON; skipping it", path)
            return None

        scripts = content.get("scripts") or {}
        if "test" not in scripts:
            return None

        groups = [TestGroup(None, path=None)]
        groups += [
            TestGroup(tier, path=None)
            for tier in Tier
            if f"test:{tier.value}" in scripts
        ]

        return Suite(kind=self.kind, groups=frozenset(groups))

    def build_test_commands(
        self, suite: Suite, opts: str, tier: Tier | None
    ) -> list[list[str]]:
        """Install the project's packages, then run its npm script for each group.

        Args:
            suite: The JS suite to run.
            opts: Extra arguments for the test scripts, as one shell-style string.
            tier: The tier asked for, or None for the suite's default run.

        Returns:
            ``npm ci``, then one ``npm run`` per group: ``test`` for the
            untiered group, ``test:<tier>`` for the others.
        """
        extra = ["--", *shlex.split(opts)] if opts else []
        return [
            ["npm", "ci"],
            *(["npm", "run", script, *extra] for script in self.npm_scripts(suite)),
        ]

    def describe(self, suite: Suite) -> str:
        """Name the npm script the suite runs.

        Args:
            suite: The JS suite about to run.

        Returns:
            The ``npm run`` call, e.g. ``npm run test:unit``.
        """
        return " ".join(["npm", "run", *self.npm_scripts(suite)])

    def npm_scripts(self, suite: Suite) -> list[str]:
        """Name each group's npm script: ``test`` untiered, ``test:<tier>`` otherwise.

        Args:
            suite: The JS suite to map.

        Returns:
            The script names, sorted.
        """
        return sorted(
            f"test:{group.tier.value}" if group.tier else "test"
            for group in suite.groups
        )


class AnsibleLanguage(Language):
    """Ansible projects, tested by playbooks named ``test-*.yml`` in each tier dir.

    Every playbook in ``tests/<tier>/`` runs against that tier's inventory,
    ``tests/<tier>/inventory/``; anything else a test needs is set in the playbook.

    Attributes:
        kind: Always ``SuiteKind.ANSIBLE``.
        manifest: ``ansible.cfg``, which marks an Ansible project directory.
    """

    kind: ClassVar[SuiteKind] = SuiteKind.ANSIBLE
    manifest: ClassVar[str] = "ansible.cfg"

    def __init__(self, filesystem: AbstractFileSystem):
        self._filesystem = filesystem

    def find_suite(self, project_dir: Path) -> Suite | None:
        """Describe the test playbooks in a project's tier dirs.

        Args:
            project_dir: Absolute path to the directory holding ``ansible.cfg``.

        Returns:
            A suite with a group for each ``tests/<tier>/test-*.yml``, or None
            if there are none.
        """
        groups = [
            TestGroup(tier, PurePosixPath(f"tests/{tier.value}/{Path(path).name}"))
            for tier in Tier
            for path in self._filesystem.glob(
                str(project_dir / "tests" / tier.value / "test-*.yml")
            )
        ]
        return Suite(kind=self.kind, groups=frozenset(groups)) if groups else None

    def build_test_commands(
        self, suite: Suite, opts: str, tier: Tier | None
    ) -> list[list[str]]:
        """Run each test playbook against its tier's inventory.

        Args:
            suite: The Ansible suite to run.
            opts: Extra ``ansible-playbook`` arguments, as one shell-style string.
            tier: Unused; the suite is already narrowed to the tiers to run.

        Returns:
            One ``uv run ansible-playbook`` per playbook, sorted by path.
        """
        return [
            [
                "uv",
                "run",
                "ansible-playbook",
                "-i",
                f"{path.parent}/inventory/",
                str(path),
                *shlex.split(opts),
            ]
            for path in sorted(group.path for group in suite.groups if group.path)
        ]

    def describe(self, suite: Suite) -> str:
        """Name the suite's tiers, in the order they run.

        Args:
            suite: The Ansible suite about to run.

        Returns:
            The tiers joined by spaces, e.g. ``unit e2e``.
        """
        tiers = {group.tier for group in suite.groups}
        return " ".join(tier.value for tier in Tier if tier in tiers)


class BashLanguage(Language):
    """Bash projects, tested by bats files in each tier dir.

    Bash has no manifest, so the bats files mark the project: any dir whose
    ``tests/<tier>/`` holds a ``*.bats`` file.

    Attributes:
        kind: Always ``SuiteKind.BASH``.
        manifest: ``tests/*/*.bats``, the bats files in a tier dir.
    """

    kind: ClassVar[SuiteKind] = SuiteKind.BASH
    manifest: ClassVar[str] = "tests/*/*.bats"

    def __init__(self, filesystem: AbstractFileSystem):
        self._filesystem = filesystem

    def find_suite(self, project_dir: Path) -> Suite | None:
        """Describe the tier dirs that hold bats files.

        Args:
            project_dir: Absolute path to the project directory.

        Returns:
            A suite with a group for each ``tests/<tier>/`` holding a
            ``*.bats`` file, or None if there are none.
        """
        groups = [
            TestGroup(tier, PurePosixPath(f"tests/{tier.value}"))
            for tier in Tier
            if self._filesystem.glob(str(project_dir / "tests" / tier.value / "*.bats"))
        ]
        return Suite(kind=self.kind, groups=frozenset(groups)) if groups else None

    def build_test_commands(
        self, suite: Suite, opts: str, tier: Tier | None
    ) -> list[list[str]]:
        """Run bats once over every tier dir in the suite.

        Args:
            suite: The bash suite to run.
            opts: Extra ``bats`` arguments, as one shell-style string.
            tier: Unused; the suite is already narrowed to the tiers to run.

        Returns:
            A single ``bats`` command over the tier dirs, sorted by path.
        """
        paths = sorted(str(group.path) for group in suite.groups if group.path)
        return [["bats", *paths, *shlex.split(opts)]]

    def describe(self, suite: Suite) -> str:
        """Name the suite's tiers, in the order they run.

        Args:
            suite: The bash suite about to run.

        Returns:
            The tiers joined by spaces, e.g. ``unit integration``.
        """
        tiers = {group.tier for group in suite.groups}
        return " ".join(tier.value for tier in Tier if tier in tiers)
