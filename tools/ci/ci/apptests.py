"""Run Python and JavaScript suites discovered from project manifests.

Python projects may provide compose.test.yml with a tests service.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from ci.affected import UnitCatalog
from ci.ports import CommandRunner, FileSystem

log = logging.getLogger(__name__)

TIERS = ("unit", "integration", "e2e")
VENDORED = frozenset({".venv", "venv", "node_modules", ".git", "site-packages"})
DEFAULT_TIERS = ("unit", "integration")
TEST_COMPOSE = "compose.test.yml"


def select_projects(projects: list[str], selector: str | None) -> list[str]:
    """Filter by a path segment or a repo-relative path prefix."""
    if not selector:
        return list(projects)
    selected = []
    for rel in projects:
        if "/" in selector:
            if rel == selector or rel.startswith(selector + "/"):
                selected.append(rel)
        elif selector in rel.split("/"):
            selected.append(rel)
    return selected


def tiers_to_run(tier: str | None) -> list[str]:
    if tier is None:
        return list(DEFAULT_TIERS)
    if tier in TIERS:
        return [tier]
    raise ValueError(f"unknown tier {tier!r} (want unit|integration|e2e)")


def js_script_for_tier(tier: str | None) -> str:
    return "test" if tier is None else f"test:{tier}"


class AppSuites:

    def __init__(
        self,
        filesystem: FileSystem,
        commands: CommandRunner,
        repo_root: str | Path = ".",
    ) -> None:
        self._fs = filesystem
        self._commands = commands
        self._root = Path(repo_root)

    def projects_with(self, manifest: str) -> list[str]:
        """Return project directories with a manifest, excluding the repository root."""
        found = set()
        for path in self._fs.glob(self._root, f"**/{manifest}"):
            if VENDORED & set(path.parts):
                continue
            rel = path.parent.relative_to(self._root).as_posix()
            if rel != ".":
                found.add(rel)
        return sorted(found)

    def python_projects(self) -> list[str]:
        return self.projects_with("pyproject.toml")

    def js_projects(self) -> list[str]:
        return [
            rel for rel in self.projects_with("package.json")
            if "test" in self._scripts(self._root / rel / "package.json")
        ]

    def _scripts(self, package_json: Path) -> dict[str, str]:
        try:
            return json.loads(self._fs.read_text(package_json)).get("scripts") or {}
        except (json.JSONDecodeError, OSError):
            return {}

    def run_python(
        self, projects: list[str], tiers: list[str], gated: bool = True
    ) -> tuple[int, bool]:
        """Return (exit_code, ran_any), preserving coverage settings for gated runs."""
        rc, ran_any = 0, False
        for rel in projects:
            proj = self._root / rel
            present = [t for t in tiers if self._fs.is_dir(proj / "tests" / t)]
            if not present:
                continue
            ran_any = True
            log.info("==> %s : %s", rel, " ".join(present))
            paths = [f"tests/{t}" for t in present]
            extra = [] if gated else ["-o", "addopts="]
            # E2E bind mounts resolve on the Docker host.
            inside = [] if "e2e" in present else self._inside(proj)
            argv = [*inside, "uv", "run", "pytest", *paths, *extra]
            if not self._commands.run(argv, cwd=proj).ok:
                rc = 1
        return rc, ran_any

    def _inside(self, proj: Path) -> list[str]:
        """Return the optional Docker Compose command prefix."""
        if not self._fs.exists(proj / TEST_COMPOSE):
            return []
        return ["docker", "compose", "-f", TEST_COMPOSE, "run", "--rm", "--build", "tests"]

    def run_js(self, projects: list[str], tier: str | None) -> tuple[int, bool]:
        """Return (exit_code, ran_any)."""
        script = js_script_for_tier(tier)
        rc, ran_any = 0, False
        for rel in projects:
            proj = self._root / rel
            if script not in self._scripts(proj / "package.json"):
                continue
            ran_any = True
            log.info("==> %s : npm run %s", rel, script)
            if not self._commands.run(["npm", "ci"], cwd=proj).ok:
                rc = 1
                continue
            if not self._commands.run(["npm", "run", script], cwd=proj).ok:
                rc = 1
        return rc, ran_any


class SuiteRunner:

    def __init__(
        self,
        suites: AppSuites,
        catalog: UnitCatalog,
        commands: CommandRunner,
        repo_root: str | Path = ".",
    ) -> None:
        self._suites = suites
        self._catalog = catalog
        self._commands = commands
        self._root = str(repo_root)

    def changed_files(self, base: str) -> list[str]:
        return self._commands.run(
            ["git", "-C", self._root, "diff", "--name-only", f"{base}...HEAD"],
            capture=True, check=True,
        ).stdout.split()

    def affected_projects(self, projects: list[str], changed: list[str]) -> list[str]:
        """Select projects reached through build contexts or direct file changes."""
        contexts = {entry["context"] for entry in self._catalog.matrix(changed)}
        by_context = {p for c in contexts for p in select_projects(projects, c)}
        by_path = {p for p in projects if any(f == p or f.startswith(f"{p}/") for f in changed)}
        return sorted(by_context | by_path)

    def run(
        self, selector: str | None = None, tier: str | None = None,
        affected: bool = False, base: str = "origin/main",
    ) -> int:
        changed = self.changed_files(base) if affected else None

        def pick(projects: list[str]) -> list[str]:
            if changed is None:
                return select_projects(projects, selector)
            return self.affected_projects(projects, changed)

        py_rc, py_ran = self._suites.run_python(
            pick(self._suites.python_projects()), tiers_to_run(tier), gated=tier is None
        )
        js_rc, js_ran = self._suites.run_js(pick(self._suites.js_projects()), tier)
        if not (py_ran or js_ran):
            log.info("No matching test suites.")
        return py_rc or js_rc
