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
    archivebox["<b>archivebox</b><br/><i>archivebox:latest</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant archivebox as archivebox
```

---

## Services


### archivebox

**Image:** `archivebox/archivebox:latest`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
ALLOWED_HOSTS=archivebox.${BASE_DOMAIN}
CSRF_TRUSTED_ORIGINS=https://archivebox.${BASE_DOMAIN}
PUBLIC_INDEX=False
PUBLIC_SNAPSHOTS=False
PUBLIC_ADD_VIEW=False
ADMIN_USERNAME=${ARCHIVEBOX_ADMIN_USERNAME}
ADMIN_PASSWORD=${ARCHIVEBOX_ADMIN_PASSWORD}
DEFAULT_ARCHIVEBOX_UID=1000
DEFAULT_ARCHIVEBOX_GID=1000
TZ=${TZ}
```


**Volumes:**

- `archivebox_data:/data`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, archivebox, 1
```
<!-- DOCKUMENTOR END -->
