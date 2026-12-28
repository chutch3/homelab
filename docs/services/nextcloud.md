<!-- DOCKUMENTOR START -->
# Architecture

---

## Service Topology

```mermaid
%%{init: {"flowchart": {"defaultRenderer": "elk", "nodeSpacing": 40, "rankSpacing": 50}}}%%
flowchart TD
    classDef exposed fill:#2d3748,stroke:#4299e1,stroke-width:2px,color:#fff,rx:5px,ry:5px;
    classDef internal fill:#1a202c,stroke:#718096,stroke-width:1px,color:#e2e8f0,rx:5px,ry:5px;
    classDef datastore fill:#2b6cb0,stroke:#63b3ed,stroke-width:2px,color:#fff,rx:8px,ry:8px;
    nextcloud_redis[("<b>nextcloud-redis</b><br/><i>valkey:9-alpine</i><br/>💾 Datastore")]:::datastore
    nextcloud_db[("<b>nextcloud-db</b><br/><i>postgres:16-alpine</i><br/>💾 Datastore")]:::datastore
    nextcloud_app["<b>nextcloud-app</b><br/><i>nextcloud:apache</i>"]:::internal
    nextcloud_cron["<b>nextcloud-cron</b><br/><i>nextcloud:apache</i>"]:::internal
    nextcloud_app --> nextcloud_redis
    nextcloud_app --> nextcloud_db
    nextcloud_cron --> nextcloud_redis
    nextcloud_cron --> nextcloud_db
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant nextcloud_redis as nextcloud-redis
    participant nextcloud_db as nextcloud-db
    participant nextcloud_app as nextcloud-app
    participant nextcloud_cron as nextcloud-cron
    nextcloud_app->>nextcloud_db: Connection / Init
    nextcloud_app->>nextcloud_redis: Connection / Init
    nextcloud_cron->>nextcloud_db: Connection / Init
    nextcloud_cron->>nextcloud_redis: Connection / Init
```

---

## Services


### nextcloud-redis

**Image:** `docker.io/valkey/valkey:9-alpine`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |



**Volumes:**

- `nextcloud_redis:/data`


---

### nextcloud-db

**Image:** `postgres:16-alpine`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public, backups |
| **Depends on** | — |


**Environment:**

```
POSTGRES_USER=${NEXTCLOUD_DB_USER:-nextcloud}
POSTGRES_PASSWORD=${NEXTCLOUD_DB_PASSWORD}
POSTGRES_DB=${NEXTCLOUD_DB_NAME:-nextcloud}
```


**Volumes:**

- `nextcloud_db:/var/lib/postgresql/data`


---

### nextcloud-app

**Image:** `nextcloud:apache`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | nextcloud-db, nextcloud-redis |


**Environment:**

```
POSTGRES_HOST=nextcloud-db
POSTGRES_DB=${NEXTCLOUD_DB_NAME:-nextcloud}
POSTGRES_USER=${NEXTCLOUD_DB_USER:-nextcloud}
POSTGRES_PASSWORD=${NEXTCLOUD_DB_PASSWORD}
REDIS_HOST=nextcloud-redis
NEXTCLOUD_ADMIN_USER=${NEXTCLOUD_ADMIN_USERNAME}
NEXTCLOUD_ADMIN_PASSWORD=${NEXTCLOUD_ADMIN_PASSWORD}
NEXTCLOUD_TRUSTED_DOMAINS=nextcloud.${BASE_DOMAIN}
OVERWRITEPROTOCOL=https
OVERWRITECLIURL=https://nextcloud.${BASE_DOMAIN}
OVERWRITEHOST=nextcloud.${BASE_DOMAIN}
TRUSTED_PROXIES=10.0.0.0/8
TZ=${TZ}
```


**Volumes:**

- `nextcloud_html:/var/www/html`
- `nextcloud_data:/var/www/html/data`


---

### nextcloud-cron

**Image:** `nextcloud:apache`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | nextcloud-db, nextcloud-redis |


**Environment:**

```
POSTGRES_HOST=nextcloud-db
POSTGRES_DB=${NEXTCLOUD_DB_NAME:-nextcloud}
POSTGRES_USER=${NEXTCLOUD_DB_USER:-nextcloud}
POSTGRES_PASSWORD=${NEXTCLOUD_DB_PASSWORD}
REDIS_HOST=nextcloud-redis
TZ=${TZ}
```


**Volumes:**

- `nextcloud_html:/var/www/html`
- `nextcloud_data:/var/www/html/data`


---


## Network Flow

```mermaid
sankey-beta
    Net: backups, nextcloud_db, 1
    Net: traefik-public, nextcloud_app, 1
    Net: traefik-public, nextcloud_cron, 1
    Net: traefik-public, nextcloud_db, 1
    Net: traefik-public, nextcloud_redis, 1
```
<!-- DOCKUMENTOR END -->
