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
    open_webui["<b>open-webui</b><br/><i>open-webui:0.11.0</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant open_webui as open-webui
```

---

## Services


### open-webui

**Image:** `ghcr.io/open-webui/open-webui:0.11.0`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
ENABLE_OLLAMA_API=false
ENABLE_OPENAI_API=true
OPENAI_API_BASE_URL=http://llama-cpp_llama-cpp:8080/v1
OPENAI_API_KEY=sk-local
WEBUI_SECRET_KEY=${OPENWEBUI_SECRET_KEY}
WEBUI_URL=https://openwebui.${BASE_DOMAIN}
DEFAULT_USER_ROLE=pending
ENABLE_OAUTH_SIGNUP=true
OAUTH_PROVIDER_NAME=Authentik
OPENID_PROVIDER_URL=https://auth.${BASE_DOMAIN}/application/o/openwebui/.well-known/openid-configuration
OAUTH_CLIENT_ID=${OPENWEBUI_OAUTH_CLIENT_ID}
OAUTH_CLIENT_SECRET=${OPENWEBUI_OAUTH_CLIENT_SECRET}
OAUTH_SCOPES=openid email profile groups
```


**Volumes:**

- `open-webui:/app/backend/data`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, open_webui, 1
```
<!-- DOCKUMENTOR END -->
