"""Fakes for the outer ring, and the container fixtures that inject them.

These stand in for :mod:`ci.ports` — interfaces we own — so no test patches a
stdlib or third-party name. Process output is not among them: diagnostics go
through :mod:`logging` (read with ``caplog``) and payload goes to stdout (read
with ``capsys``) — both already have a seam, so owning one would add nothing. The command boundary is a ``Mock(spec=CommandRunner)``
so ``assert_called_with`` validates it; the filesystem is fsspec's in-memory one.

``test_ports.py`` asserts every fake here still satisfies the port it stands for.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Generator
from unittest.mock import Mock

import pytest
from fsspec.implementations.memory import MemoryFileSystem

from ci.adapters import CommandResult
from ci.containers import Container
from ci.git import Git
from ci.ports import CommandRunner
from ci.catalog import Build, Service, Stack

ROOT = Path("/repo")
REPO_ROOT = Path(__file__).resolve().parents[3]

# Compose files shared across the stack tests.
HEALTHY = 'services:\n    a:\n        healthcheck:\n            test: ["CMD", "true"]\n'
BARE = "services:\n    a:\n        image: alpine\n"
TRAEFIK_LABEL = 'services:\n    a:\n        deploy:\n            labels: ["traefik.enable=true"]\n'
DECLARED = "x-homelab:\n    requires: [reverse-proxy]\n" + TRAEFIK_LABEL


class FixedClock:
    def __init__(self, timestamp: float = 1_700_000_000.0) -> None:
        self.timestamp = timestamp

    def now_timestamp(self) -> float:
        return self.timestamp


def responds(commands: Mock, *results: CommandResult) -> None:
    """Queue results for the next calls; anything after them succeeds silently."""
    queued = list(results)
    commands.run.side_effect = lambda *a, **k: (
        queued.pop(0) if queued else CommandResult(0)
    )


def argvs(commands: Mock) -> list[list[str]]:
    """The argv of every command the runner was asked to run, in order.

    Preferred over ``assert_called_with`` at this boundary: what matters is the
    whole sequence a subcommand issues, and a list of argvs shows an unexpected
    extra call — which a per-call assertion silently ignores.
    """
    return [call.args[0] for call in commands.run.call_args_list]


@pytest.fixture
def filesystem() -> Generator[MemoryFileSystem, None, None]:
    """An in-memory tree. Its store is class-level, so it is emptied after each test."""
    fs = MemoryFileSystem(skip_instance_cache=True)
    yield fs
    fs.store.clear()
    fs.pseudo_dirs[:] = [""]


@pytest.fixture
def tracked() -> set[PurePosixPath]:
    """The repo-relative files `memory_git` reports as tracked. Add to it in a test."""
    return set()


@pytest.fixture
def memory_git(filesystem: MemoryFileSystem, tracked: set[PurePosixPath]) -> Mock:
    """Git over the in-memory tree: every file is in the working tree, `tracked` in the index."""

    def locate(patterns: list[str], include_untracked: bool = True) -> list[PurePosixPath]:
        found = {
            PurePosixPath(path).relative_to(ROOT)
            for pattern in patterns
            for path in filesystem.glob(f"{ROOT}/{pattern}")
        }
        return sorted(found if include_untracked else found & tracked)

    git = Mock(spec=Git)
    git.locate.side_effect = locate
    git.changed_files.return_value = None  # no ref: everything counts as changed
    return git


@pytest.fixture
def mock_command_runner() -> Mock:
    """The command boundary. `spec` stops a renamed method being silently spoofed."""
    mock = Mock(spec=CommandRunner)
    mock.run.return_value = CommandResult(0)
    return mock


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture(autouse=True)
def _diagnostics(caplog):
    """Diagnostics are logged, so every test captures them at INFO by default."""
    caplog.set_level(logging.INFO)


@pytest.fixture
def container(
    filesystem, mock_command_runner, clock
) -> Generator[Container, None, None]:
    """A container with every outer-ring provider overridden by a fake."""
    container = Container()
    with container.override_providers(
        filesystem=filesystem,
        commands=mock_command_runner,
        clock=clock,
    ):
        container.config.repo_root.from_value(str(ROOT))
        yield container


@pytest.fixture
def repo_container() -> Container:
    """A real container pointed at this repository — the integration seam."""
    c = Container()
    c.config.repo_root.from_value(str(REPO_ROOT))
    return c


def git(root: Path, *args: str) -> None:
    """Run git in a throwaway repository, failing the test if git fails."""
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def run_ci(
    root: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the real `ci` CLI as its own process against a repository."""
    return subprocess.run(
        [sys.executable, "-m", "ci.cli", *args, "--repo-root", str(root)],
        capture_output=True,
        text=True,
        env=env,
    )


def make_stack(
    name: str,
    text: str = "services: {}\n",
    requires: tuple[str, ...] = (),
    services: tuple[Service, ...] = (),
) -> Stack:
    """A parsed stack, as `StackCatalog` would hand one over."""
    return Stack(name, ROOT / "stacks/apps" / name / "docker-compose.yml", text, requires, services)


def make_service(name: str, healthcheck: bool = False) -> Service:
    """A service built from its own stack's directory, as `StackCatalog` would read it."""
    stack_dir = f"stacks/apps/{name}"
    return Service(
        name,
        f"ghcr.io/ns/{name}:1.0.0",
        Build(
            context=stack_dir,
            dockerfile=None,
            watch=(f"{stack_dir}/**",),
            compose_file=f"{stack_dir}/docker-compose.yml",
            stack_dir=stack_dir,
        ),
        healthcheck,
    )


def pulled(name: str = "a", healthcheck: bool = False) -> Service:
    """A service whose image is pulled, not built here."""
    return Service(name, "alpine", None, healthcheck)


def write_file(root: Path, path: str, text: str = "") -> None:
    """Write a file into a repository, creating its directories."""
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def init_repo(root: Path) -> Path:
    """A throwaway git repository that can commit without the user's config."""
    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "test")
    git(root, "config", "commit.gpgsign", "false")
    return root


def commit_all(root: Path, message: str = "base") -> None:
    """Commit everything in the working tree."""
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", message)


def built_here(name: str = "app") -> str:
    """A compose file whose one service builds its image from the stack's directory."""
    return (
        f"services:\n    {name}:\n        image: ghcr.io/ns/{name}:1.0.0\n"
        "        build:\n            context: .\n"
    )


def paths(*changed: str) -> list[PurePosixPath]:
    """Repo-relative paths."""
    return [PurePosixPath(p) for p in changed]
