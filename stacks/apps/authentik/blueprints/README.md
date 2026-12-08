# Forward-auth application blueprints

`forward-auth-applications.yaml` is native Authentik YAML for the proposed move
from domain-level forward auth to per-application authorization on the existing
Proxy Outpost. It is configuration, not a generator or a new service.

**Status: isolated rehearsal passed; production deployment pending.** The worker mount and standalone copy script
are defined, but have not been deployed or run against shared storage. No live
blueprint application, Traefik changes or outpost reassignment has occurred.
Ansible roles and native OAuth/OIDC provider settings are unchanged. The blueprint
also adds dashboard-client access restrictions to existing native applications.

On 2026-12-08, the [end-to-end migration test](../validation/README.md) passed
against Authentik 2026.5.2 on an isolated Docker host, including automatic
application with `!Env`/`!Format`, 250 policy decisions, the actual Compose callback
rules on all 23 registered hosts, credential/membership preservation, native
provider preservation, and browser login/SSO. Tests use a reserved domain rather
than the deployment domain. All temporary containers and the network were removed afterward.

## What it defines

- Two non-admin groups: `homelab-users` and `dashboard-clients`.
- One single-application proxy provider and application for each of the 22
  deployed forward-auth hostnames confirmed by the 2026-12-08 audit.
- Explicit group bindings on every application. Build Monitor permits either
  group. Other applications require `homelab-users` AND reject `dashboard-clients`,
  so accidental membership in both groups cannot give a dashboard client wider access.
- A dashboard-client exclusion on 13 existing OAuth/LDAP applications and the
  legacy Forward Auth gate. Existing bindings remain in place and each application
  uses `all` mode, so every existing check and the new exclusion must pass.

Groups use `state: created`: they are created empty if absent, and later
blueprint applications preserve their membership and settings. Accounts,
passwords, tokens, and group membership are not managed by this file.

**Before cutover, populate and review membership.** Moving from a shared gate
to explicit groups requires enrolling all intended existing users and reviewing
any machine clients. Empty groups deny access. Do not assume group creation preserves the
current users' effective access by itself. Enroll dashboard client accounts only in
`dashboard-clients` before issuing credentials. Verify the native-application
exclusions as well as forward-auth access before adding more dashboard clients.

All providers use host-only cookies and a consistent 24-hour access-token
validity, matching the old shared provider's lifetime. This would change the
currently detached Build Monitor provider from one hour to 24 hours. The isolated
rehearsal verified cookie attributes and lifetime; repeat those checks during the
live cutover because production routes and existing browser sessions differ.

Build Monitor is matched by its existing provider name (`Build Monitor`) and
application slug (`build-monitor`). Its generated client ID, secret, and cookie
secret are omitted so they are preserved. Other provider names start with
`Homelab -`. Verify identifier uniqueness and existing policy bindings again
before applying: blueprints do not automatically remove unspecified bindings.

## Inventory

| Application slug | Hostname |
| --- | --- |
| archivebox | archivebox.${BASE_DOMAIN} |
| claudecodeui | ai.${BASE_DOMAIN} |
| code-server | code.${BASE_DOMAIN} |
| disktracker | disktracker.${BASE_DOMAIN} |
| deluge | deluge.${BASE_DOMAIN} |
| kenku | kenku.${BASE_DOMAIN} |
| nzbget | nzbget.${BASE_DOMAIN} |
| qbittorrent | qbittorrent.${BASE_DOMAIN} |
| sabnzbd | sabnzbd.${BASE_DOMAIN} |
| fiber | fiber.${BASE_DOMAIN} |
| freecad | freecad.${BASE_DOMAIN} |
| gamarr | gamarr.${BASE_DOMAIN} |
| homepage | homepage.${BASE_DOMAIN} |
| kopia | backup.${BASE_DOMAIN} |
| mermaid | mermaid.${BASE_DOMAIN} |
| node-red | nodered.${BASE_DOMAIN} |
| piskel | piskel.${BASE_DOMAIN} |
| build-monitor | projectmonitor.${BASE_DOMAIN} |
| searxng | search.${BASE_DOMAIN} |
| tor-browser | tor.${BASE_DOMAIN} |
| tor-ip-check | tor-check.${BASE_DOMAIN} |
| warden | warden.${BASE_DOMAIN} |

The Tor desktop and audio routes share one hostname/provider. The untracked,
undeployed Companion stack is deliberately excluded; register it before deployment.
The table uses `${BASE_DOMAIN}` as documentation shorthand. The native YAML
uses `!Env`/`!Format`, as described below. Application names, subdomain labels,
and access rules remain in Git; deployment domains and personal identifiers do not.

Native OIDC applications such as Immich and Paperless retain their existing
provider credentials, redirect URIs, claims, group mappings, and account-linking
configuration. Their application access checks change as described below. Uptime
Kuma retains its native authentication and is outside this blueprint.
Existing unauthenticated URL exceptions are not copied into these providers.
Audit current routes and exceptions privately before retiring the domain-level
provider; do not put account-specific exceptions in this shared documentation.

## Existing application restrictions

The blueprint requires these existing application slugs: `forward-auth`, `grafana`,
`ldap`, `immich`, `mealie`, `vaultwarden`, `forgejo`, `kolibri`, `komga`, `freshrss`,
`librechat`, `openwebui`, `paperless`, and `nextcloud`. Each application is resolved
with `!Find`; a missing application fails the transaction rather than creating a
placeholder. Only its `policy_engine_mode` is managed, alongside a negated
`dashboard-clients` binding at order 100. No native provider is created or edited.

The production audit found one user-specific exclusion at order 0 on each of
these applications, with `any` mode. That exclusion remains unmanaged and is
preserved. Switching to `all` mode means the existing exclusion and the new group
exclusion must both pass. Adding a second deny while retaining `any` would permit
a client whenever either check passed. Keeping the existing exclusion also
prevents an access gap before the new group has members.

Review existing bindings again before application, including whether order 100
has been used since the audit. Changing an application with additional OR-based
rules to `all` can restrict human access. The rehearsal covers the audited
single-exclusion configuration, empty groups, original/new clients, dual
membership, and reapplication. Membership in `homelab-users` is not required by
these native-application guards; existing human access is preserved.
New OAuth/LDAP applications do not inherit this exclusion automatically. Include
an appropriate dashboard-client restriction when adding each application.

## Domain configuration

Keep the deployment domain in the Git-ignored root `.env`, using the existing
`BASE_DOMAIN` variable. For example, a different installation might use:

```dotenv
BASE_DOMAIN=example.org
```

The existing Task/CI deployment tooling loads `.env`. This addition explicitly
passes `BASE_DOMAIN` to both the Authentik server (validation/import) and worker
(automatic application), without importing the whole `.env` file:

```yaml
environment:
  BASE_DOMAIN: ${BASE_DOMAIN}
```

The stack's existing `pre-flight.yml` requires `BASE_DOMAIN` through `validate.env`,
so the normal deployment process rejects a missing or empty value using the repo's
existing validation mechanism. Direct `docker stack deploy` bypasses preflight
and does not automatically load this repo's `.env`; use the existing deployment
tooling, or explicitly validate and provide the required environment. Avoid
sharing expanded Compose output because it includes other service secrets.

The blueprint itself uses Authentik's native tags:

```yaml
external_host: !Format ["https://projectmonitor.%s", !Env BASE_DOMAIN]
meta_launch_url: !Format ["https://projectmonitor.%s", !Env BASE_DOMAIN]
```

Authentik reads the container environment when loading/applying the blueprint.
No `envsubst`, generator, whole-file `.env` mount, or Ansible role changes are needed.
The copy script transfers the unexpanded YAML verbatim, so neither Git nor the
shared blueprint file contains the deployment domain. Authentik's database and
container environment necessarily contain the resolved configuration.

Changing `.env` alone does not update a running container. Redeploy with the new
environment and explicitly reapply the blueprint; coordinate DNS/routing separately.

## Callback routing

The Compose outpost router explicitly lists the 22 registered application hosts
using `Host(...) || Host(...)` and limits requests to the
`/outpost.goauthentik.io/` path prefix. The existing auth-host callback has its
own route. Both select the outpost service at priority 200, without forward-auth
middleware. This replaces the old Traefik v2 named-placeholder wildcard.

When adding a forward-auth application, update both its blueprint and the host
list. Offline checks compare these inventories. The isolated rehearsal reads the
actual Compose rules and tests all 23 hosts (22 apps plus auth), rejection of
unregistered hosts, and protection of similarly named application paths.

## Shared-directory mount and copy

The worker's Compose definition mounts
`/mnt/iscsi/app-data/authentik/blueprints/` read-only at `/blueprints/homelab/`,
preserving Authentik's bundled blueprint directories. Before deploying this
mount, create the host directory on mounted OCFS2 storage with directory mode
0755. It must be available on every node eligible to run the worker. Check
`findmnt -T /mnt/iscsi/app-data` before creating it; do not create a local fallback
directory when shared storage is unavailable. The copy script does not provision
the directory; no Ansible role changes were made.

Run `copy-blueprints.sh` on a host that has both the homelab checkout and the
shared filesystem mounted. It is a standalone command, not an entrypoint or
deployment hook. It does not SSH, deploy a stack, or restart Authentik.

From the repo root, preview changes (the default):

```sh
stacks/apps/authentik/copy-blueprints.sh --dry-run
```

After validation and when applying configuration is intended:

```sh
stacks/apps/authentik/copy-blueprints.sh --apply
```

If host permissions require elevated access, run the reviewed copy command with
appropriate privileges. The script checks OCFS2 for destinations under
`/mnt/iscsi`, copies only `.yaml`/`.yml` files, writes them with mode 0644, skips
identical content, and serializes concurrent copies with `flock`. Each changed
file is staged under a temporary non-YAML name in the destination and atomically
renamed. A temporary hidden marker then emits a creation event so Authentik's
watcher discovers the completed file; a paired rename alone can be missed.
Atomicity is per file, not across multiple blueprints. Destination-only
files are retained; review stale YAML explicitly because Authentik may still
discover it. The script does not validate Authentik model semantics.

For a local rehearsal using an existing temporary directory:

```sh
blueprint_test_dir=$(mktemp -d)
stacks/apps/authentik/copy-blueprints.sh --destination "$blueprint_test_dir" --apply
```

The blueprint enables automatic instantiation: copying it into a watched
directory can create/update objects immediately, including the detached Build
Monitor provider and access checks on existing native applications. Do not copy
draft files there for storage or testing.
If the files are copied before the worker mount is deployed, they can be applied
when the mount becomes active. Check blueprint status/logs after discovery;
copy success is not proof of successful application. File notifications on
shared storage may not arrive immediately; Authentik also periodically scans.
Wait for discovery/application tasks to finish before evaluating the final status;
overlapping tasks produced a transient error status during the isolated rehearsal
before converging successfully. Require a final successful status and the access
checks below. OCFS2 notification delivery has not been tested by this rehearsal.

## Future application and cutover

Groups, providers, applications and bindings are in a single file so Authentik
can apply them in one database transaction, without cross-file discovery-order
dependencies. This transaction does not include Traefik or outpost restarts.

No `authentik_outposts.outpost` entry is present. Applying the blueprint cannot
attach its providers to the outpost or complete the migration. Keep the existing
Proxy Outpost assigned to its domain-level provider until cutover, and any
pre-existing single-app provider detached. Never attach these `forward_single`
providers alongside a `forward_domain` provider.

Review the PR before any production action. After rollout is authorized, use the
following sequence; neither PR creation nor a successful rehearsal performs it.

1. **Refresh the private baseline.** Recheck live versions, hostname coverage,
   provider/application matches, group membership, and existing bindings (including
   the new order 100). Confirm an administrator login. Record cookie attributes,
   the exact domain-only outpost assignment, callback routes, application policy
   modes/bindings, and Build Monitor settings in private storage. Compare local
   deployment credentials with running services. The stale local LDAP token was
   reconciled without rotation; sync the corrected private configuration through
   the existing secrets workflow before a vault pull can overwrite it.
2. **Back up and prepare recovery.** Take a fresh database backup, verify its
   checksum/archive index, and confirm a restore procedure. The audit verified an
   existing archive, not a full restore. Keep the private baseline and rollback
   procedure available independently of forward-auth-protected applications.
   Confirm the approved revision matches the isolated rehearsal; rerun it if
   authentication behavior or the deployed Authentik version has changed.
3. **Deploy the mount and callback routes first.** Create an empty shared
   blueprint directory on mounted OCFS2 and check it on every eligible worker
   node. Review the Authentik deployment plan for unintended image, dependency,
   or credential changes before executing it. Deploy the environment, read-only
   mount, and callback rules while the outpost still has its domain-level provider
   only. Do not put YAML in the watched directory yet. Confirm server, worker,
   proxy, and LDAP health, unchanged outpost assignment, and a normal human login.
4. **Verify routing before import.** Every registered host plus the auth host must
   return HTTP 204 from `/outpost.goauthentik.io/ping` without a login redirect.
   Check that application roots remain protected, the repaired domain cookie
   baseline still holds, and existing API/health-check exceptions are preserved.
   A ping alone does not replace the full login checks after cutover.
5. **Apply the blueprint deliberately.** Preview the copy, then apply the reviewed
   YAML to the watched directory. This immediately changes existing application
   access rules, even with the new providers detached. Wait for discovery/import
   tasks to settle and require final successful blueprint status. Check provider
   credentials and native settings remain unchanged, original exclusions remain,
   and only the intended bindings/modes changed. Keep the outpost domain-only.
6. **Enroll and verify access.** Populate `homelab-users` with the reviewed human
   accounts and `dashboard-clients` with each intended device account. Do not
   enroll all service accounts as humans. Check effective policies for humans,
   original/new clients, unassigned accounts, and dual membership. Confirm human
   native OAuth/LDAP access before proceeding. Live dashboard access through the
   new providers is tested after attachment; the old gate still governs traffic.
7. **Switch the complete outpost assignment.** In the agreed maintenance window,
   replace the provider list with the reviewed 22 single-app providers in one
   update, excluding the domain-level provider, then restart the proxy process.
   Never append single-app providers to the existing domain-provider list. Retain
   the old provider/application for rollback.
8. **Accept the migration before updating TVs.** Test fresh and existing human
   browser sessions, full login callbacks, SSO between apps, and cookie
   Domain/Path/Secure/HttpOnly/SameSite/lifetime. Test a dashboard client on Build
   Monitor and rejection on the other forward-auth and native applications.
   Check native OAuth login/account linking, LDAP consumers, API/WebSocket routes,
   and preserved exceptions. Update TV apps separately only after these checks;
   their credentials must cover subrequests and renewal as described in the
   validation README.

### Rollback

If the outpost switch fails, restore the recorded domain-provider-only assignment
and callback routing, then restart the proxy. Never restore a mixed provider list.
Verify full human login and the old cookie baseline after recovery.

Restoring routing/assignment does **not** undo application policy changes from
blueprint import. Before restoring those, disable its Blueprint Instance, move the
custom YAML out of every watched blueprint directory, and wait for queued import
tasks to settle. Otherwise automatic reapplication can overwrite the restoration.
Use the private baseline to restore affected policy modes, remove only the newly
added bindings, and restore changed Build Monitor settings. Preserve original
exclusions, credentials, and unrelated configuration. The same policy rollback
applies if import causes a problem before the outpost switch.

Reverting Git or deleting the YAML alone does not revert database objects. Keep
new detached providers/groups until recovery has been verified; removing objects
is a separate cleanup decision. A full database restore is a separate recovery
operation with its own maintenance plan. Revoking an app password alone must not
be assumed to revoke an established client session; test session termination too.

## Local validation

From the repo root:

```sh
uv run ci test authentik
uv run yamllint stacks/apps/authentik/blueprints/forward-auth-applications.yaml
uv run shellcheck stacks/apps/authentik/copy-blueprints.sh
```

The Python project lives in `stacks/apps/authentik/validation/`, separate from
the stack definition and deployable blueprints. Its tests are in `tests/unit/`
and `tests/integration/`, with the migration scenario and pytest fixtures in `tests/e2e/`,
with dependencies declared in its `pyproject.toml`. Offline checks use pytest and
PyYAML; the opt-in rehearsal also uses Docker, Testcontainers and cryptography.
The existing `ci test` runner discovers this layout without any CI-tool changes.
These dependencies are local validation tools, not additions to Authentik's image
or production startup. To run the suite directly from the `validation/` directory, use
`uv run pytest`.

Unit tests check reference ordering, permitted model types, omitted credential
fields, explicit access-group bindings, and the scope of existing-application
restrictions. Offline integration tests check tracked forward-auth hostname and
callback coverage. Actual access decisions, including dual group membership,
are checked by the end-to-end test using Authentik's policy engine.
The offline tests do not contact Authentik or prove live schema compatibility,
session behavior or deployment readiness. The YAML
pre-commit hook parses native tags without executing them.
The integration tests execute the copy script only against temporary directories,
checking preview behavior, idempotence, atomic replacement, failure cleanup and
the worker mount definition. They do not copy files to shared storage.

Edit the blueprint in Git, then review and copy it when deployment is intended.
Reapplication overwrites specified attributes, while omitted attributes and
unmanaged objects remain. Removing an entry/file does not delete its objects;
deletion and provider detachment require explicit review.

References: [Blueprint lifecycle](https://docs.goauthentik.io/customize/blueprints/),
[managing blueprint instances](https://version-2026-5.goauthentik.io/customize/blueprints/working_with_blueprints/),
[file structure](https://docs.goauthentik.io/customize/blueprints/v1/structure/),
[forward auth](https://docs.goauthentik.io/add-secure-apps/providers/proxy/forward_auth).
