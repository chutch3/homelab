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
    searxng["<b>searxng</b><br/><i>searxng:latest</i>"]:::internal
    valkey["<b>valkey</b><br/><i>valkey:9-alpine</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant searxng as searxng
    participant valkey as valkey
```

---

## Services


### searxng

**Image:** `docker.io/searxng/searxng:latest`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
SEARXNG_SECRET=${SEARXNG_SECRET}
SEARXNG_VALKEY_URL=valkey://searxng_valkey:6379/0
SEARXNG_BASE_URL=https://search.${BASE_DOMAIN}/
SEARXNG_BIND_ADDRESS=0.0.0.0
```


**Volumes:**

- `searxng-config:/etc/searxng`
- `searxng-cache:/var/cache/searxng`


---

### valkey

**Image:** `docker.io/valkey/valkey:9-alpine`


**Command:** `valkey-server --save 30 1 --loglevel warning`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |



**Volumes:**

- `searxng-valkey-data:/data`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, searxng, 1
    Net: traefik-public, valkey, 1
```
<!-- DOCKUMENTOR END -->
