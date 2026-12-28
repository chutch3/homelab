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
    disktracker["<b>disktracker</b><br/><i>disktracker:${IMAGE_TAG:-latest}</i>"]:::internal
    disktracker_collector["<b>disktracker-collector</b><br/><i>disktracker-collector:${IMAGE_TAG:-latest}</i>"]:::internal
    disktracker_db[("<b>disktracker-db</b><br/><i>postgres:16-alpine</i><br/>💾 Datastore")]:::datastore
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant disktracker as disktracker
    participant disktracker_collector as disktracker-collector
    participant disktracker_db as disktracker-db
```

---

## Services


### disktracker

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/disktracker:${IMAGE_TAG:-latest}`


| Property | Value |
|----------|-------|
| **Networks** | disktracker-internal, traefik-public |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ}
DISKTRACKER_DATABASE_URL=postgresql+psycopg://disktracker:${DISKTRACKER_DB_PASSWORD}@disktracker-db:5432/disktracker
DISKTRACKER_COLLECTOR_URL=http://disktracker-collector:8100
```



---

### disktracker-collector

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/disktracker-collector:${IMAGE_TAG:-latest}`


| Property | Value |
|----------|-------|
| **Networks** | disktracker-internal, traefik-public |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ}
DISKTRACKER_URL=http://disktracker:8000
COLLECTOR_API_PORT=8100
FLARESOLVERR_URL=${DISKTRACKER_FLARESOLVERR_URL:-http://flaresolverr:8191}
COLLECTOR_PROXY_URL=${DISKTRACKER_PROXY_URL:-}
COLLECTOR_MIN_DELAY_SECONDS=${DISKTRACKER_MIN_DELAY_SECONDS:-2}
LOG_LEVEL=${DISKTRACKER_LOG_LEVEL:-INFO}
```



---

### disktracker-db

**Image:** `postgres:16-alpine`


| Property | Value |
|----------|-------|
| **Networks** | disktracker-internal, backups |
| **Depends on** | — |


**Environment:**

```
POSTGRES_USER=disktracker
POSTGRES_PASSWORD=${DISKTRACKER_DB_PASSWORD}
POSTGRES_DB=disktracker
```


**Volumes:**

- `disktracker_pgdata:/var/lib/postgresql/data`


---


## Network Flow

```mermaid
sankey-beta
    Net: backups, disktracker_db, 1
    Net: disktracker-internal, disktracker, 1
    Net: disktracker-internal, disktracker_collector, 1
    Net: disktracker-internal, disktracker_db, 1
    Net: traefik-public, disktracker, 1
    Net: traefik-public, disktracker_collector, 1
```
<!-- DOCKUMENTOR END -->
