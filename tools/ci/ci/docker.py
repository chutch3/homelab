"""The Swarm as the docker CLI describes it.

Everything that knows docker exists is here: the argv, the format templates, and
the JSON they come back as. Every read asks for JSON, so nothing parses
formatted text. Nothing here writes — a plan that mutated the thing it is
describing would be a lie, and nothing here decides what the answers *mean*.

Only services are read. `docker stack ls` is a grouping of the namespace label
every service already carries, so asking for it would be a second, weaker source
for something the first read already knows.
"""

from __future__ import annotations

import json
from collections import defaultdict

from ci.ports import CommandRunner
from ci.stackstate import Service

SERVICE_LS = ["docker", "service", "ls", "--format", "{{json .}}"]
STACK_LABEL = "com.docker.stack.namespace"
INSPECT_FORMAT = (
    '{"Name":{{json .Spec.Name}},"ID":{{json .ID}},'
    f'"Stack":{{{{json (index .Spec.Labels "{STACK_LABEL}")}}}},'
    '"Update":{{if .UpdateStatus}}{{json .UpdateStatus.State}}{{else}}"none"{{end}},'
    '"Started":{{if .UpdateStatus}}{{json .UpdateStatus.StartedAt}}{{else}}null{{end}}}'
)
SERVICE_INSPECT = ["docker", "service", "inspect", "--format", INSPECT_FORMAT]
RUNNING_TASKS = ["docker", "service", "ps", "--filter", "desired-state=running", "--format", '{"ID":{{json .ID}}}']
TASK_INSPECT = ["docker", "inspect", "--format", '{"Service":{{json .ServiceID}},"Created":{{json .CreatedAt}}}']


class ClusterUnreachable(Exception):
    """The cluster could not be read, so no state can be reported."""


class Docker:
    """Reads the Swarm through the docker CLI."""

    def __init__(self, commands: CommandRunner) -> None:
        self._commands = commands

    def inspect(self, names: list[str]) -> list[dict[str, str]]:
        """Inspects the given services, returning their details."""
        return self._objects(SERVICE_INSPECT + names)

    def ls(self) -> list[dict[str, str]]:
        """Lists all services, returning their details."""
        return self._objects(SERVICE_LS)

    def _objects(self, argv: list[str]) -> list[dict[str, str]]:
        """One JSON object per output line. A failed read raises: a dead daemon
        is not an empty cluster, and treating it as one would plan every stack."""
        outcome = self._commands.run(argv, capture=True)
        if not outcome.ok:
            raise ClusterUnreachable(f"{' '.join(argv[:3])} failed: {outcome.stderr.strip()}")
        return [json.loads(line) for line in outcome.stdout.splitlines() if line.strip()]

    def services(self) -> list[Service]:
        """Every service the cluster holds, with the stack it belongs to."""
        listed = self.ls()
        if not listed:
            return []  # `docker service inspect` with no names is an error, not an empty answer
        # Joined by name, never by position: `ci plan` is polled during a deploy
        # that prunes, so a service can vanish between the two reads. One missing
        # from the inspect keeps no stack rather than inheriting its neighbour's.
        inspected = {row["Name"]: row for row in self.inspect([row["Name"] for row in listed])}
        # Only an updated service can have tasks from an older spec, so only those cost a read.
        updated = [name for name, row in inspected.items() if row.get("Started")]
        ids = [task["ID"] for task in self._objects(RUNNING_TASKS + updated)] if updated else []
        created: dict[str, list[str]] = defaultdict(list)
        for task in self._objects(TASK_INSPECT + ids) if ids else []:
            created[task["Service"]].append(task["Created"])
        return [
            Service.from_row(
                name=row["Name"],
                stack=inspected.get(row["Name"], {}).get("Stack") or "",
                update=inspected.get(row["Name"], {}).get("Update", "none"),
                started=inspected.get(row["Name"], {}).get("Started"),
                created=tuple(created.get(inspected.get(row["Name"], {}).get("ID", ""), [])),
                replicas=row["Replicas"],
            )
            for row in listed
        ]
