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
    freecad["<b>freecad</b><br/><i>freecad:1.1.4-ls155</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant freecad as freecad
```

---

## Services


### freecad

**Image:** `lscr.io/linuxserver/freecad:1.1.4-ls155`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
PUID=1000
PGID=1000
TZ=${TZ:-America/New_York}
AUTO_GPU=false
LIBGL_ALWAYS_SOFTWARE=1
FILE_MANAGER_PATH=/config/Projects
```


**Volumes:**

- `freecad_data:/config`
- `{'type': 'tmpfs', 'target': '/dev/shm', 'tmpfs': {'size': 1073741824}}`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, freecad, 1
```
<!-- DOCKUMENTOR END -->
