# Authentik tests

Check the blueprint, stack configuration, and login flow before deployment.
Tests use temporary files and containers; production rollout is a separate step.

## Run tests

Run these commands from the repository root with `uv` installed.

**Fast checks — no Docker needed:**

```sh
uv run ci test stacks/apps/authentik/validation
```

**Full migration test — Docker needed, roughly 3–4 minutes:**

```sh
uv run ci test stacks/apps/authentik/validation --tier e2e
```

Allow about 6 GiB of memory for the test containers. The fixture uses the local
Docker socket by default, including in GitHub Actions.

**Use a remote Docker host instead:**

```sh
export AUTHENTIK_TEST_DOCKER_HOST=ssh://user@docker-host.example.test
uv run ci test stacks/apps/authentik/validation --tier e2e
```

The override needs working SSH and Docker access. Existing Docker contexts are ignored.

## What gets checked?

| Suite | Purpose | Docker? |
| --- | --- | --- |
| [Unit](tests/unit/test_blueprints.py) | Repository safeguards: allowed configuration, credentials, and group privileges. | No |
| [Integration](tests/integration/) | Run the Bash copy script; check Compose routes and domain settings. | No |
| [E2E](tests/e2e/test_forward_auth.py) | Import into real Authentik; verify providers, permissions, cookies, and login. | Yes |

## How the full test works

```mermaid
flowchart LR
    A["Start temporary stack"] --> B["Import and reapply<br/>Check policies"]
    B --> C["Replace providers<br/>Restart outpost"]
    C --> D["Check login<br/>and SSO"]
    D --> E["Clean up"]
```

The test uses generated accounts on a private Docker network. It verifies that
existing credentials and settings survive the migration. Provider modes are
never mixed on one outpost.

Fixtures remove the test containers, network, and browser image, including after
a failed check. Downloaded base images and build cache may remain.

## Find the code

- [Setup and cleanup](tests/e2e/conftest.py)
- [Authentik checks](tests/e2e/authentik_commands.py) and [browser checks](tests/e2e/authentication_checks.py)
- [Shared YAML helper](tests/blueprint_yaml.py)
- [Production rollout and rollback](../blueprints/README.md#future-application-and-cutover)

<details>
<summary>Inspect leftovers after an interrupted run</summary>

Use the same Docker host as the test. These commands list only this suite's resources:

```sh
docker --host "${AUTHENTIK_TEST_DOCKER_HOST:-unix:///var/run/docker.sock}" ps -a \
  --filter label=io.homelab.authentik-test
docker --host "${AUTHENTIK_TEST_DOCKER_HOST:-unix:///var/run/docker.sock}" network ls \
  --filter label=io.homelab.authentik-test
```

Remove only resources belonging to that interrupted run; avoid a global prune.

</details>
