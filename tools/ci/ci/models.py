from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath


class SuiteKind(str, Enum):
    PYTHON = "python"
    JS = "js"


class Tier(str, Enum):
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

    __test__ = False  # not a pytest test class, despite the name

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
class Project:
    path: PurePosixPath
    suites: frozenset[Suite]

    def to_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "suites": [
                {
                    "kind": s.kind.value,
                    "tiers": sorted(g.tier.value for g in s.groups if g.tier),
                }
                for s in sorted(self.suites, key=lambda s: s.kind.value)
            ],
        }
