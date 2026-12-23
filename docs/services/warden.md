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
    warden["<b>warden</b><br/><i>warden:${IMAGE_TAG:-3.22.2}</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant warden as warden
```

---

## Services


### warden

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/warden:${IMAGE_TAG:-3.22.2}`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ}
WARDEN_DB_PATH=/state/warden.db
WARDEN_RADARR_URL=${WARDEN_RADARR_URL:-}
WARDEN_RADARR_API_KEY=${WARDEN_RADARR_API_KEY:-}
WARDEN_SONARR_URL=${WARDEN_SONARR_URL:-}
WARDEN_SONARR_API_KEY=${WARDEN_SONARR_API_KEY:-}
WARDEN_RESERVE_PCT=${WARDEN_RESERVE_PCT:-20}
WARDEN_FALLBACK_SEARCHES_PER_DAY=${WARDEN_FALLBACK_SEARCHES_PER_DAY:-200}
WARDEN_RESET_AT_LOCAL=${WARDEN_RESET_AT_LOCAL:-00:00}
WARDEN_POLL_INTERVAL_SEC=${WARDEN_POLL_INTERVAL_SEC:-300}
WARDEN_MIN_FREE_GB=${WARDEN_MIN_FREE_GB:-}
WARDEN_PROWLARR_URL=${WARDEN_PROWLARR_URL:-}
WARDEN_PROWLARR_API_KEY=${WARDEN_PROWLARR_API_KEY:-}
WARDEN_DEFAULT_QUERY_LIMIT=${WARDEN_DEFAULT_QUERY_LIMIT:-100}
WARDEN_TZ=${WARDEN_TZ:-}
WARDEN_PROWLARR_FALLBACK_ON_ERROR=${WARDEN_PROWLARR_FALLBACK_ON_ERROR:-true}
```


**Volumes:**

- `warden_state:/state`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, warden, 1
```
<!-- DOCKUMENTOR END -->
