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
    homeassistant["<b>homeassistant</b><br/><i>home-assistant:stable</i>"]:::internal
    ha_mcp["<b>ha-mcp</b><br/><i>ha-mcp:7.7.0</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant homeassistant as homeassistant
    participant ha_mcp as ha-mcp
```

---

## Services


### homeassistant

**Image:** `ghcr.io/home-assistant/home-assistant:stable`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |



**Volumes:**

- `homeassistant:/config`
- `/etc/localtime:/etc/localtime:ro`


---

### ha-mcp

**Image:** `ghcr.io/homeassistant-ai/ha-mcp:7.7.0`


**Command:** `['ha-mcp-web']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
HOMEASSISTANT_URL=http://homeassistant:8123
HOMEASSISTANT_TOKEN=${HA_MCP_TOKEN}
MCP_SECRET_PATH=${HA_MCP_SECRET_PATH}
HA_MCP_CONFIG_DIR=/data
ENABLE_TOOL_SEARCH=false
DISABLED_TOOLS=${HA_MCP_DISABLED_TOOLS}
ha-mcp:/data=
```



---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, ha_mcp, 1
    Net: traefik-public, homeassistant, 1
```
<!-- DOCKUMENTOR END -->
