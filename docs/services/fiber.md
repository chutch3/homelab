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
    fiber["<b>fiber</b><br/><i>fiber:${IMAGE_TAG:-3.24.0}</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant fiber as fiber
```

---

## Services


### fiber

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/fiber:${IMAGE_TAG:-3.24.0}`


| Property | Value |
|----------|-------|
| **Networks** | backups, traefik-public |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ:-UTC}
FIBER_BOWL_PATH=/backups
FIBER_DB_PATH=/state/fiber.db
FIBER_DOCKER_HOST=unix:///var/run/docker.sock
FIBER_METRICS_PORT=9090
```


**Volumes:**

- `fiber_bowl:/backups`
- `fiber_state:/state`
- `/var/run/docker.sock:/var/run/docker.sock:ro`


---


## Network Flow

```mermaid
sankey-beta
    Net: backups, fiber, 1
    Net: traefik-public, fiber, 1
```
<!-- DOCKUMENTOR END -->
