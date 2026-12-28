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
    gamarr["<b>gamarr</b><br/><i>gamarr:main-vimmregion-d365af9</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant gamarr as gamarr
```

---

## Services


### gamarr

**Image:** `ghcr.io/chutch3/gamarr:main-vimmregion-d365af9`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ}
GAMARR_PORT=5001
DATA_DIR=/data/gamarr
GAMARR_SOURCES_PATH=/data/gamarr/sources.json
WATCHER_ENABLED=false
QB_SAVE_PATH=/data/staging
GAMES_VAULT_PATH=/data/games/vault
GAMES_ROMS_PATH=/data/games/roms
EXTRACT_ARCHIVES=true
RAWG_API_KEY=${GAMARR_RAWG_API_KEY}
ROMM_URL=https://romm.${BASE_DOMAIN}
```


**Volumes:**

- `gamarr_config:/data/gamarr`
- `games:/data/games`
- `gamarr_staging:/data/staging`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, gamarr, 1
```
<!-- DOCKUMENTOR END -->
