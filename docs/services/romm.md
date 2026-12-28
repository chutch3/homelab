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
    romm["<b>romm</b><br/><i>romm:5.0.0</i>"]:::internal
    romm_db[("<b>romm-db</b><br/><i>mariadb:11</i><br/>💾 Datastore")]:::datastore
    romm --> romm_db
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant romm as romm
    participant romm_db as romm-db
    romm->>romm_db: Connection / Init
```

---

## Services


### romm

**Image:** `rommapp/romm:5.0.0`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | romm-db |


**Environment:**

```
DB_HOST=romm-db
DB_NAME=romm
DB_USER=romm
DB_PASSWD=${ROMM_DB_PASSWORD}
ROMM_AUTH_SECRET_KEY=${ROMM_AUTH_SECRET_KEY}
HASHEOUS_API_ENABLED=true
SCREENSCRAPER_USER=${ROMM_SCREENSCRAPER_USER}
SCREENSCRAPER_PASSWORD=${ROMM_SCREENSCRAPER_PASSWORD}
STEAMGRIDDB_API_KEY=${ROMM_STEAMGRIDDB_API_KEY}
RETROACHIEVEMENTS_API_KEY=${ROMM_RETROACHIEVEMENTS_API_KEY}
```


**Volumes:**

- `romm_library:/romm/library`
- `romm_resources:/romm/resources`
- `romm_assets:/romm/assets`
- `romm_config:/romm/config`
- `romm_redis:/redis-data`


---

### romm-db

**Image:** `mariadb:11`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public, backups |
| **Depends on** | — |


**Environment:**

```
MARIADB_DATABASE=romm
MARIADB_USER=romm
MARIADB_PASSWORD=${ROMM_DB_PASSWORD}
MARIADB_ROOT_PASSWORD=${ROMM_DB_ROOT_PASSWORD}
```


**Volumes:**

- `romm_db:/var/lib/mysql`


---


## Network Flow

```mermaid
sankey-beta
    Net: backups, romm_db, 1
    Net: traefik-public, romm, 1
    Net: traefik-public, romm_db, 1
```
<!-- DOCKUMENTOR END -->
