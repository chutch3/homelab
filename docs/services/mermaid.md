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
    mermaid_editor["<b>mermaid-editor</b><br/><i>mermaid-live-editor:latest</i>"]:::internal
    mermaid_ink["<b>mermaid-ink</b><br/><i>mermaid.ink:latest</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant mermaid_editor as mermaid-editor
    participant mermaid_ink as mermaid-ink
```

---

## Services


### mermaid-editor

**Image:** `ghcr.io/mermaid-js/mermaid-live-editor:latest`


**Command:** `['-c', 'echo "--- Patching renderer URL to $$RENDERER_URL ---"\nif [ -z "$$RENDERER_URL" ]; then\n  echo "FATAL: RENDERER_URL is empty - BASE_DOMAIN missing from deploy environment" >&2\n  exit 1\nfi\n# Guard: the upstream string must exist, or fail loudly\nif ! grep -rlqF "https://mermaid.ink" /usr/share/nginx/html; then\n  echo "FATAL: \'https://mermaid.ink\' not found in assets - upstream image changed, patch is broken" >&2\n  exit 1\nfi\nfind /usr/share/nginx/html -name \'*.js\' | while read -r f; do\n  sed -i "s|https://mermaid\\.ink|$$RENDERER_URL|g" "$$f"\ndone\n# Verify: no occurrence may remain anywhere (not just .js)\nif grep -rlqF "https://mermaid.ink" /usr/share/nginx/html; then\n  echo "FATAL: patch incomplete - \'https://mermaid.ink\' still present after sed" >&2\n  exit 1\nfi\n# Delete precompressed files so nginx serves the patched versions\nfind /usr/share/nginx/html \\( -name \'*.gz\' -o -name \'*.br\' \\) -delete\nif find /usr/share/nginx/html \\( -name \'*.gz\' -o -name \'*.br\' \\) | grep -q .; then\n  echo "FATAL: precompressed assets still present after delete" >&2\n  exit 1\nfi\necho "--- Patching complete ---"\nnginx -g \'daemon off;\'\n']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
RENDERER_URL=https://mermaid-ink.${BASE_DOMAIN}
```



---

### mermaid-ink

**Image:** `ghcr.io/jihchi/mermaid.ink:latest`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
CI=1
```


**Volumes:**

- `{'type': 'tmpfs', 'target': '/dev/shm', 'tmpfs': {'size': 536870912}}`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, mermaid_editor, 1
    Net: traefik-public, mermaid_ink, 1
```
<!-- DOCKUMENTOR END -->
