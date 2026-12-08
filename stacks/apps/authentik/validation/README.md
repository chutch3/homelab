# Authentik validation

This Python project owns the tests for the Authentik stack and blueprints. It is
not installed into the production image and does not modify Ansible or the CI
runner. The generic `dashboard-clients` group covers TVs, kiosks, wall displays,
and other unattended dashboard clients.

## Fast checks

From the homelab repo root:

```sh
uv run ci test authentik
```

The unit tier contains seven repository safeguards: approved object types,
create/update-only operations, unconditional entries, approved environment reads,
domain placeholders, create-only groups without admin privileges, and exclusion
of managed credentials or membership lists. Registration, provider settings,
reapplication, and access behavior are checked through Authentik in the end-to-end
test.

The shared YAML loader and URL validation live in `tests/blueprint_yaml.py`.
They preserve Authentik tags without reading the host environment. Helpers used
only by one test module stay at the bottom of that module.

Offline integration tests compare the blueprint with tracked Compose routes,
check callback configuration, and run the copy script against temporary local
directories. Neither fast tier starts Docker containers or contacts live Authentik.

## End-to-end test structure

The Python files for the migration scenario live together in `tests/e2e/`:

| File | Responsibility |
| --- | --- |
| `conftest.py` | Pytest fixtures for the Docker endpoint, network, certificate, containers, and command functions; teardown uses context managers. |
| `test_forward_auth.py` | The explicit sequence: baseline, callback checks, blueprint application and verification, outpost switch, dashboard access, and browser SSO. |
| `authentik_commands.py` | Commands executed through `ak shell` inside the temporary Authentik server. |
| `authentication_checks.py` | HTTP and browser assertions executed inside the browser container. |

Each test gets a fresh network and stack. Setup seeds the original configuration
and stages files without importing the blueprint. The migration is one test so
its state changes do not depend on test collection order. The two command
fixtures fail the test when a container command fails; checks do not return
cached pass/fail summaries. Only the seed command returns configuration needed
to connect the test components.

Each service has its own fixture and context manager. Fixture arguments declare
startup dependencies: the Authentik worker needs PostgreSQL and Redis, the server
waits for its image's health check, `seeded_authentik` provides the outpost token,
and Traefik and the browser follow the services they use. Pytest tears resources
down in reverse dependency order, including when a later fixture fails during
setup. `authentik_stack` only collects the container handles for the test.

Static test routing is in `tests/e2e/traefik.yml`; callback rules are read from
the actual stack Compose file. The browser image is in `tests/e2e/browser/`.
No base test class, mixins, or custom environment lifecycle class are used.

## Running the isolated Testcontainers test

Prerequisites: Python/uv, access to a Linux Docker engine, enough capacity for
roughly 6 GiB of container memory limits, and access to the public image registries.
For an SSH endpoint, the account must already have working SSH and Docker access.
Docker-in-Docker is not required: a Swarm node can run these standalone containers.

Run explicitly, selecting the approved engine rather than inheriting a Docker
CLI context. Set the endpoint locally to a Docker engine you have approved for
temporary containers, for example `ssh://user@docker-host.example.test`:

```sh
: "${AUTHENTIK_TEST_DOCKER_HOST:?Set an approved Docker endpoint locally}"
uv run ci test authentik --tier e2e
```

For a local engine, use `unix:///var/run/docker.sock` instead. Omitting the
endpoint is an error, not a skipped/passing test. The suite temporarily sets
`DOCKER_HOST` inside its pytest process; it does not change Docker CLI contexts.
The existing GitHub E2E job explicitly selects `unix:///var/run/docker.sock` on its
disposable runner. It does not use a homelab endpoint or deployment credentials.

The fixture creates uniquely named standalone containers on an internal bridge
network with no published application ports. It never joins production networks,
deploys a Swarm service, mounts host/shared storage, or mounts the Docker socket
into Authentik, Traefik or the browser. Traefik uses only a file provider.
Files are transferred through the Docker API, so the checkout need not exist on
the Docker host. The containers have memory and CPU limits; the engine and host
resources are still shared with other workloads. This is not a security boundary
equivalent to a separate VM.

Testcontainers' Ryuk resource reaper is an exception: it uses the Docker socket
and a temporary published control port for cleanup. Do not disable it for normal
runs. If a firewall blocks that control connection, configure connectivity before
retrying. The harness also explicitly tears down its containers and network.

Authentik server and proxy use the production 2026.5.2 image digests through the
official Docker Hub mirror because GHCR denied the initial pull. Supporting
images are PostgreSQL 16, Redis 7, Traefik 3.6.1, Python 3.12 and Playwright 1.56.0.
The browser image is built from `tests/e2e/browser/Dockerfile`; its temporary tag
is removed at teardown. Downloaded base images and Docker build cache may remain.
No host-wide image or volume prune is performed.

### What the migration test checks

1. Pass the reserved test domain as `BASE_DOMAIN` to the disposable Authentik
   containers, independently of the real deployment's `.env`. Create a fresh
   database, temporary accounts, a domain-level provider, a detached Build Monitor
   provider, and native OAuth/LDAP applications with the audited user-specific
   exclusions. No production credentials/data are imported.
2. Establish a domain-provider redirect/cookie baseline using the disposable outpost.
   Read callback rules from the stack Compose file and verify all 22 application
   hosts plus the auth host. Reject unregistered hosts and keep similarly named
   application paths protected.
3. Run the real copy script against the test worker's watched directory and wait
   for automatic discovery/application to succeed, including its post-rename
   discovery notification.
4. Reapply using Authentik's native importer. Check single-app mode, host-only
   cookies, 24-hour token lifetime, and absence of authentication bypasses on all
   22 providers. Verify unique provider URLs and one matching application per
   provider. Check preservation of generated credentials, group memberships,
   native and domain-level provider settings, original exclusions, and outpost
   assignment. A missing native application must fail validation without creating
   a placeholder.
5. Evaluate 250 real Authentik policy decisions: 110 across 22 forward-auth apps
   and five identities, plus 70 across 14 existing apps with empty groups and
   another 70 after enrollment. Identities cover a human, a new dashboard client,
   dual membership, an unassigned account, and the originally excluded device.
6. Replace the test outpost's provider list with single-app providers only and
   restart that test process. Never combine provider modes.
7. Exercise dashboard client credential exchange, repeated bearer authentication, invalid credentials
   and denial on another application through HTTPS/Traefik.
8. Use Chromium to complete human login and an SSO transition between two apps,
   checking callbacks and cookie attributes.

The reserved `*.example.test` names resolve to the disposable Traefik
container only inside the internal test network. Its self-signed test certificate
is used only there; HTTP checks trust that certificate explicitly and Chromium
accepts it in its ephemeral browser context. Real DNS and trust stores are unchanged.

The dummy backend confirms passage through the authentication gate. These tests
do not establish read-only authorization within Build Monitor itself or validate
every production application's API clients, native OIDC integration or WebSockets.

Header authentication does not create a browser session in this Authentik build.
An unattended client must send its bearer credential on each protected request,
including subresources/API calls, and renew it when it expires. A token on the
initial WebView navigation alone is insufficient. Human browser sessions use
host-only cookies and are checked through Chromium.

## Results and troubleshooting

Verified on 2026-12-08: **33 offline test cases passed** (7 repository safeguards
and 26 integration checks). Ten unsafe in-memory blueprint mutations were rejected
by the safeguards without changing repository files. The end-to-end migration
test passed against an isolated Docker engine in 190 seconds and
included native `!Env`/`!Format` resolution, 250 policy decisions, all 23 callback
hosts, security settings on all 22 providers, preservation of existing native and
domain-level settings, and browser login/SSO. YAML parsing and
Swarm Compose rendering passed. ShellCheck passed for the unchanged copy script.
The offline suite checks that `BASE_DOMAIN` is declared as
required in the stack's `pre-flight.yml` and forwarded to both Authentik services.
Missing/empty values are rejected by the normal deployment preflight; direct
`docker stack config` does not enforce that requirement. Cleanup was confirmed:
no test containers, networks, or temporary browser image remained. This validates the
disposable environment; no production cutover or shared-storage copy occurred.
An intentional fixture setup failure after creating the test database also left
no containers or networks behind.

The reviewed shareable files passed Gitleaks and checks for the deployment
domain and private IPv4 addresses. Application names and access rules intentionally
remain in Git; this is not a privacy audit of the whole repository or its history.

Pytest reports the result directly; no custom result-summary file is generated.
Container command failures report filtered errors with known credentials and
URLs redacted. Raw container logs and generated credentials are not saved.

On failure, the fixture closes its resources. Ryuk also covers interrupted runs.
To inspect this harness's resources on the explicitly chosen engine:

```sh
docker --host "$AUTHENTIK_TEST_DOCKER_HOST" ps -a \
  --filter label=io.homelab.authentik-test
docker --host "$AUTHENTIK_TEST_DOCKER_HOST" network ls \
  --filter label=io.homelab.authentik-test
```

If cleanup was interrupted, inspect the listed resources and remove only the
containers and network belonging to that failed test. Never use a global prune
or delete production resources.

The live cutover remains a separate reviewed operation. Test success never
triggers a shared-storage copy, production deployment or outpost reassignment.
