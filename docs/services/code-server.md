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
    code_server(["<b>code-server</b><br/><i>homelab-devbox:${IMAGE_TAG:-3.23.1}</i><br/>🔌 2200->22"]):::exposed
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant code_server as code-server
```

---

## Services


### code-server

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/homelab-devbox:${IMAGE_TAG:-3.23.1}`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |
| **Ports** | External: 2200->22 |


**Environment:**

```
TZ=${TZ:-America/New_York}
CLAUDE_CONFIG_DIR=/home/coder/.claude
NVIDIA_VISIBLE_DEVICES=all
NVIDIA_DRIVER_CAPABILITIES=compute,utility
GIT_AUTHOR_NAME=${GIT_AUTHOR_NAME}
GIT_AUTHOR_EMAIL=${GIT_AUTHOR_EMAIL}
GIT_COMMITTER_NAME=${GIT_AUTHOR_NAME}
GIT_COMMITTER_EMAIL=${GIT_AUTHOR_EMAIL}
```


**Volumes:**

- `code_server_config:/home/coder/.config/code-server`
- `workspace:/home/coder/workspace`
- `shared_ssh:/home/coder/.ssh`
- `claude_config:/home/coder/.claude`


---


## Network Flow

```mermaid
sankey-beta
    External Scope, code_server, 1
```
<!-- DOCKUMENTOR END -->
