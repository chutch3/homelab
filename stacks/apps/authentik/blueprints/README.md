# Authentik forward auth

The [blueprint](forward-auth-applications.yaml) grants TVs access to Build Monitor and
agents access to SearXNG and Crawl4AI through the existing Proxy Outpost. People keep their usual login.

[Run the checks](../tests/README.md) · [Add agents](#agent-access) · [Initial deployment](#deployment) · [Roll back](#rollback)

> [!CAUTION]
> Never mix `forward_domain` and `forward_single` providers on one outpost.
> Conflicting cookie settings can break login callbacks across every protected app.

## How it works

After cutover, Traefik asks the outpost to check access for the requested hostname.
Each provider uses a host-only cookie with a 24-hour lifetime.

```mermaid
sequenceDiagram
    participant Client as Browser, TV or agent
    Client->>Traefik: Request a page
    Traefik->>Outpost: Check session or token for this host
    alt Access granted
        Outpost-->>Traefik: Allow
        Traefik->>App: Forward request
        App-->>Traefik: Page
        Traefik-->>Client: Page
    else Login required or access denied
        Outpost-->>Traefik: Redirect or deny
        Traefik-->>Client: Login or error
    end
```

## Access control

| Group membership | Build Monitor | SearXNG, Crawl4AI | Other forward-auth apps |
| --- | --- | --- | --- |
| `homelab-users` | Allow | Allow | Allow |
| `dashboard-clients` | Allow | Deny | Deny |
| `ai-agents` | Deny | Allow | Deny |
| Both device and agent groups | Deny | Deny | Deny |
| None | Deny | Deny | Deny |

Device and agent restrictions apply even to members of `homelab-users`.
The listed OAuth/LDAP apps and the legacy gate keep their existing rules and
require the exclusion at order 100 in `all` mode. Check for order conflicts
before import. Add the exclusion to new native apps separately.

## Agent access

On an existing single-app installation, back up the current bindings, apply the
[blueprint](forward-auth-applications.yaml) using the copy script in step 4 below,
and verify the table above. Leave the outpost assignment unchanged.

Deploy the [SearXNG route](../../searxng/docker-compose.yml) and the
[Crawl4AI route](../../crawl4ai/docker-compose.yml) before issuing credentials.
Traefik checks access with Authentik first, then removes the caller's
`Authorization` header before forwarding to SearXNG. For Crawl4AI it replaces the
header with the service's own `CRAWL4AI_API_TOKEN`, because Crawl4AI refuses to
serve without a token. Callers never hold that token, and presenting it directly
does not help because Authentik rejects the request before the header is replaced. Review LAN restrictions
and internal callers such as Open WebUI. Direct Docker connections bypass this route.

1. Create one service account per harness in Authentik. Add it only to `ai-agents`.
   Generate a separate app password for each account. Keep credentials in the
   integration's secret store. Reapplying the blueprint preserves memberships.
2. Exchange the account credentials at `/application/o/token/` using
   [client credentials](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/machine_to_machine/),
   the target provider's client ID (SearXNG or Crawl4AI) and scope
   `openid profile email ak_proxy`. A token only works for the provider it was issued for.
3. Send the access token as a bearer token: to `/search` with `format=json` on SearXNG,
   or to `/md` on Crawl4AI. Verify the request succeeds and a request to Build Monitor is denied.

### Retire an agent

Disable the [service account](https://docs.goauthentik.io/users-sources/user/account-types/service-accounts/),
revoke its app passwords and tokens, and terminate its sessions. Remove the
stored secrets from the harness. Verify that new sign-ins and existing sessions fail.
Keep the account in `ai-agents` while it exists. Removing it from the group
also removes its exclusion from other apps.

## Configuration

Set `BASE_DOMAIN=example.org` in the repository's ignored `.env`, using your domain.
The [stack](../docker-compose.yml) passes it to the server and worker. Authentik resolves
`!Env` during import. After a domain change, redeploy and reapply the blueprint.

## Adding a forward-auth app

This example limits `notes.example.org` to people in `homelab-users`.

1. In [the blueprint](forward-auth-applications.yaml), copy the four ArchiveBox entries
   together (provider, application and both bindings). In the copy, replace `archivebox`
   with `notes` and `ArchiveBox` with `Notes`. Keep `all` mode and the
   `exclude-devices-and-agents` policy. Both URLs should use the same hostname.

   ```yaml
   external_host: !Format ["https://notes.%s", !Env BASE_DOMAIN]
   ```

2. Follow the [ArchiveBox stack](../../archivebox/docker-compose.yml). Include
   `authentik` and `reverse-proxy` in `x-homelab.requires`. Set these router labels
   alongside the service's TLS and port labels. The callback router already covers
   single-level subdomains.

   ```yaml
   - "traefik.http.routers.notes.rule=Host(`notes.${BASE_DOMAIN}`)"
   - "traefik.http.routers.notes.middlewares=authentik@swarm"
   ```

3. Stage the new Compose file so the route check sees it. [Run the tests](#testing).
   After approval, import the blueprint. Attach the new provider only once the
   outpost uses single-app providers exclusively. Verify both allowed and denied access.

## Deployment

```mermaid
flowchart TD
    A[Back up and verify login] --> B[Deploy empty mount and routes]
    B --> C[Import blueprint and enroll accounts]
    C --> D{Access verified?}
    D -->|No| E[Stop and review policy rollback]
    D -->|Yes| F[Replace provider list and restart proxy]
    F --> G[Test login, SSO and device access]
```

1. **Prepare recovery.** Verify admin access and a fresh database backup. Save the
   current outpost assignment, routes, cookie attributes, policies and Build Monitor
   settings privately. Keep recovery instructions accessible without SSO.
2. **Deploy with an empty directory.** Verify OCFS2 with `findmnt -T /mnt/iscsi/app-data`
   on every eligible worker node. Create `/mnt/iscsi/app-data/authentik/blueprints`
   on shared storage (0755). Check deployment credentials against the running services.
   Review `task deploy:plan -- authentik`, then run `task deploy -- authentik` after
   approval. Keep only the domain provider attached.
3. **Check routing.** Confirm service health, normal login and existing API exceptions.
   On each protected host and the auth host, `/outpost.goauthentik.io/ping` must
   return HTTP 204 without a redirect.
4. **Import.** The worker watches this directory at `/blueprints/homelab/`. Review
   all YAML there, including old files the script leaves in place. Preview the copy
   from the repository root on a host with shared storage.

   ```sh
   stacks/apps/authentik/copy-blueprints.sh --dry-run
   ```

   **Applying can change existing access rules immediately.** When ready, run
   `stacks/apps/authentik/copy-blueprints.sh --apply`. Wait for import tasks to finish
   and confirm success in Authentik. Verify existing credentials and exclusions.
5. **Enroll and verify.** Add people to `homelab-users` and device accounts to
   `dashboard-clients` only. Check effective policies against the table and verify
   native logins. Import leaves the outpost assignment unchanged.
6. **Switch providers.** In the maintenance window, replace the entire list in one
   update with only the reviewed single-app providers. Retain the detached domain
   provider for rollback. Restart the proxy with `docker service update --force authentik_proxy`.
7. **Verify before updating TVs.** Test fresh and existing sessions, full callbacks,
   cross-app SSO, cookie scope, flags and lifetime, OAuth/LDAP, API and WebSocket
   access. Verify a device can load Build Monitor and its data but cannot open other
   protected apps. Check session renewal on a TV.

## Rollback

For an agent policy update, revoke agent credentials and sessions first.
Restore the previous binding targets, negation flags and policy modes from backup.
Check human and TV access before removing unused policies.

Restoring the outpost leaves imported policies in place. Reverting Git or removing
the YAML alone cannot undo database changes.

<details>
<summary>Recover from a failed switch or import</summary>

- **Login broke after switching providers.** Restore the saved domain-only assignment
  and callback routes. Restart the proxy. Verify a full login and the original shared
  cookie domain and lifetime.
- **Import changed access unexpectedly.** Even before cutover, disable the Blueprint
  Instance, move the YAML outside all watched directories and wait for queued imports
  to finish. Restore the saved policy modes and Build Monitor settings. Remove only
  the new bindings, preserve existing exclusions and retest access.
- Keep detached providers and groups until recovery is verified. Check active
  sessions separately when revoking credentials.

</details>

## Testing

Run `uv run ci test stacks/apps/authentik` from the repository root.
Follow the [test guide](../tests/README.md) to rehearse the migration in Docker before rollout.
