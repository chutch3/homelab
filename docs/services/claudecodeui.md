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
    claudecodeui["<b>claudecodeui</b><br/><i>homelab-devbox:${IMAGE_TAG:-3.34.1}</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant claudecodeui as claudecodeui
```

---

## Services


### claudecodeui

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/homelab-devbox:${IMAGE_TAG:-3.34.1}`


**Command:** `['cloudcli', 'start']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ:-America/New_York}
CLAUDE_CONFIG_DIR=/home/coder/.claude
PORT=3001
DATABASE_PATH=/home/coder/.cloudcli/auth.db
VITE_IS_PLATFORM=true
WORKSPACES_ROOT=/home/coder/workspace
OPENROUTER_KEY=${OPENROUTER_KEY}
```


**Volumes:**

- `workspace:/home/coder/workspace`
- `claude_config:/home/coder/.claude`
- `codex_config:/home/coder/.codex`
- `gemini_config:/home/coder/.config/gemini`
- `cloudcli_config:/home/coder/.cloudcli`
- `shared_ssh:/home/coder/.ssh`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, claudecodeui, 1
```
<!-- DOCKUMENTOR END -->
