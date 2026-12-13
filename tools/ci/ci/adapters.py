from __future__ import annotations

import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class CommandResult:
    """What a subprocess did, without exposing subprocess to callers."""

    returncode: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class Subprocess:
    def run(
        self,
        argv: list[str],
        cwd: Path | None = None,
        capture: bool = False,
        check: bool = False,
    ) -> CommandResult:
        completed = subprocess.run(
            argv, cwd=cwd, capture_output=capture, text=True, check=check
        )
        return CommandResult(
            completed.returncode, completed.stdout or "", completed.stderr or ""
        )


class SystemClock:
    def now_timestamp(self) -> float:
        return datetime.now(tz=timezone.utc).timestamp()
