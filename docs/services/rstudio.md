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
    rstudio["<b>rstudio</b><br/><i>rstudio:4.5.1</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant rstudio as rstudio
```

---

## Services


### rstudio

**Image:** `rocker/rstudio:4.5.1`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
PASSWORD=${RSTUDIO_PASSWORD}
R_LIBS_USER=/home/rstudio/R/library
USERID=1000
GROUPID=1000
```


**Volumes:**

- `rstudio:/home/rstudio`
- `dev_env_workspace:/home/rstudio/workspace`
- `dev_env_ssh:/home/rstudio/.ssh`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, rstudio, 1
```
<!-- DOCKUMENTOR END -->
