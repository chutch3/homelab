# Authentik checks

Run from the repository root with `uv`. Tests use a temporary environment.
See [deployment](../blueprints/README.md#deployment) for production changes.

## Run tests

**Fast checks** run the unit and integration suites without Docker.

```sh
uv run ci test stacks/apps/authentik/checks
```

**Migration rehearsal** needs Docker, about 6 GiB of available memory and 3–4 minutes.

```sh
uv run ci test stacks/apps/authentik/checks --tier e2e
```

**TV session only**

```sh
uv run ci test stacks/apps/authentik/checks --tier e2e --python-opts="-k dashboard_session_is_host_scoped"
```

<details>
<summary>Run on a remote Docker host</summary>

The suite defaults to the local socket and ignores Docker contexts. The SSH user needs Docker access.

```sh
AUTHENTIK_TEST_DOCKER_HOST=ssh://user@docker-host.example.test \
  uv run ci test stacks/apps/authentik/checks --tier e2e
```

</details>

## What gets checked?

| Suite | Coverage |
| --- | --- |
| [Unit](tests/unit/test_blueprints.py) | Allowed blueprint objects, secret fields and group privileges |
| [Integration](tests/integration/) | Copy script, protected routes, domain settings and [image versions](tests/e2e/environment/images.py) |
| [E2E](tests/e2e/test_forward_auth.py) | Access policies, login callbacks, SSO and device cookies |

```mermaid
flowchart LR
    A[Start stack] --> B[Import twice]
    B --> C[Switch providers]
    C --> D[Test login and access]
    D --> E[Clean up]
```

The agent test uses the SearXNG router labels and a temporary backend to verify
that the Search token grants access and the backend receives no `Authorization` header.
The TV test loads the dashboard and its data with a host-only cookie.
Check WebView rendering and session renewal on a physical TV.

<details>
<summary>Inspect leftovers after an interrupted run</summary>

For remote runs, set `AUTHENTIK_TEST_DOCKER_HOST` to the same SSH address first.

```sh
host="${AUTHENTIK_TEST_DOCKER_HOST:-unix:///var/run/docker.sock}"
docker --host "$host" ps -a --filter label=io.homelab.authentik-test
docker --host "$host" network ls --filter label=io.homelab.authentik-test
```

Remove only resources from the interrupted run. Other tests may share the host.

</details>
