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
    llama_cpp["<b>llama-cpp</b><br/><i>llama.cpp:server-cuda</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant llama_cpp as llama-cpp
```

---

## Services


### llama-cpp

**Image:** `ghcr.io/ggml-org/llama.cpp:server-cuda`


**Command:** `['--host', '0.0.0.0', '--port', '8080', '--jinja', '--models-preset', '/config/models-preset.ini', '--models-max', '1']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
NVIDIA_VISIBLE_DEVICES=all
NVIDIA_DRIVER_CAPABILITIES=compute,utility
```


**Volumes:**

- `llama-cpp-models:/models`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, llama_cpp, 1
```
<!-- DOCKUMENTOR END -->
