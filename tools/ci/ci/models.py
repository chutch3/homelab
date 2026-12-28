from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath


class SuiteKind(StrEnum):
    PYTHON = "python"
    JS = "js"
    ANSIBLE = "ansible"
    BASH = "bash"


class Tier(StrEnum):
    UNIT = "unit"
    INTEGRATION = "integration"
    E2E = "e2e"


@dataclass(frozen=True)
class TestGroup:
    """A runnable group of tests within a suite.

    Attributes:
        tier: The tier the group belongs to, or None if the suite is untiered.
        path: What to run, relative to the project, or None for the language's
            default (e.g. a JS tier's ``test:<tier>`` script).
    """

    __test__ = False  # note: not a pytest test class, despite the name

    tier: Tier | None
    path: PurePosixPath | None


@dataclass(frozen=True)
class Suite:
    """A project's tests in one language.

    Attributes:
        kind: The language the suite is written in.
        groups: The groups of tests that can be run.
        compose: A compose file, relative to the project, whose ``tests``
            service the suite runs inside; None to run on the host.
    """

    kind: SuiteKind
    groups: frozenset[TestGroup]
    compose: PurePosixPath | None = None


@dataclass(frozen=True)
class TestProject:
    """A directory with test suites, run from that directory."""

    __test__ = False  # note: not a pytest test class, despite the name

    path: PurePosixPath
    suites: frozenset[Suite]
