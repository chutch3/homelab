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

Unit tests inspect the native YAML and its access rules. Integration tests run
the copy script only against temporary local directories. Neither starts Docker
containers nor connects to live Authentik.

## Isolated Testcontainers rehearsal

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
The browser image is built from `fixtures/browser/Dockerfile`; its temporary tag
is removed at teardown. Downloaded base images and Docker build cache may remain.
No host-wide image or volume prune is performed.

### What the rehearsal checks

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
4. Reapply using Authentik's native importer. Verify all 22 providers, preservation
   of generated credentials and group memberships, native provider settings,
   original exclusions, and unchanged outpost assignment. A missing native
   application must fail validation without creating a placeholder.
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
host-only cookies and are tested separately.

## Results and troubleshooting

Verified on 2026-12-08 using an isolated Docker engine: **21 offline tests and
4 end-to-end tests passed**. The expanded end-to-end run took 228 seconds and
included native `!Env`/`!Format` resolution, 250 policy decisions, all 23 callback
hosts, native provider preservation, and browser login/SSO. YAML parsing and
Swarm Compose rendering passed. ShellCheck passed for the unchanged copy script.
The offline suite checks that `BASE_DOMAIN` is declared as
required in the stack's `pre-flight.yml` and forwarded to both Authentik services.
Missing/empty values are rejected by the normal deployment preflight; direct
`docker stack config` does not enforce that requirement. Cleanup was confirmed:
no rehearsal containers or networks remained. This validates the
disposable environment; no production cutover or shared-storage copy occurred.

The reviewed shareable files passed Gitleaks and checks for the deployment
domain and private IPv4 addresses. Application names and access rules intentionally
remain in Git; this is not a privacy audit of the whole repository or its history.

Sanitized result booleans and container exit/OOM states are written to
`.artifacts/latest.json` (Git-ignored). Only a passing pytest run is a successful
rehearsal. Partial summaries from failed setup are not a pass. Raw logs, passwords,
tokens, cookies, and OAuth callback URLs are not saved by the harness.

On failure, the fixture closes its resources. Ryuk also covers interrupted runs.
To inspect this harness's resources on the explicitly chosen engine:

```sh
docker --host "$AUTHENTIK_TEST_DOCKER_HOST" ps -a \
  --filter label=io.homelab.authentik-rehearsal
docker --host "$AUTHENTIK_TEST_DOCKER_HOST" network ls \
  --filter label=io.homelab.authentik-rehearsal
```

If cleanup was interrupted, remove only resources matching the specific failed
run ID label. Never use a global prune or delete production resources.

The live cutover remains a separate reviewed operation. Test success never
triggers a shared-storage copy, production deployment or outpost reassignment.
