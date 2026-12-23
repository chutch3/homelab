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
    traefik(["<b>traefik</b><br/><i>traefik:v3.6.1</i><br/>🔌 80->80 | 443->443 | 8181->8181 | 2222->2222"]):::exposed
    error_pages["<b>error-pages</b><br/><i>error-pages:4.2.4</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant traefik as traefik
    participant error_pages as error-pages
```

---

## Services


### traefik

**Image:** `traefik:v3.6.1`


**Command:** `['--log.level=DEBUG', '--accesslog=true', '--accesslog.format=json', '--accesslog.bufferingsize=100', '--providers.swarm.endpoint=unix:///var/run/docker.sock', '--providers.swarm.exposedbydefault=false', '--providers.swarm.refreshSeconds=15', '--entrypoints.web.address=:80', '--entrypoints.web.http.redirections.entryPoint.to=websecure', '--entrypoints.web.http.redirections.entryPoint.scheme=https', '--entrypoints.websecure.address=:443', '--entrypoints.metrics.address=:9100', '--entrypoints.hubitat.address=:8181', '--entrypoints.ssh.address=:2222', '--certificatesresolvers.dns.acme.caServer=https://acme-v02.api.letsencrypt.org/directory', '--certificatesresolvers.dns.acme.storage=/letsencrypt/acme.json', '--certificatesresolvers.dns.acme.dnschallenge.provider=cloudflare', '--certificatesresolvers.dns.acme.dnschallenge.resolvers=${ACME_DNS_RESOLVERS}', '--certificatesresolvers.dns.acme.dnschallenge.propagation.delayBeforeChecks=120', '--metrics.prometheus=true', '--metrics.prometheus.addEntryPointsLabels=true', '--metrics.prometheus.addServicesLabels=true', '--metrics.prometheus.entryPoint=metrics', '--serversTransport.insecureSkipVerify=true', '--api.dashboard=true', '--ping=true', '--entrypoints.websecure.transport.respondingtimeouts.readtimeout=600s', '--entrypoints.websecure.transport.respondingtimeouts.writetimeout=600s', '--entrypoints.websecure.transport.respondingtimeouts.idletimeout=600s']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |
| **Ports** | External: 80->80 External: 443->443 External: 8181->8181 External: 2222->2222 |


**Environment:**

```
CF_DNS_API_TOKEN=${CLOUDFLARE_DNS_API_TOKEN}
```


**Volumes:**

- `/var/run/docker.sock:/var/run/docker.sock:ro`
- `ssl_certs:/letsencrypt`


---

### error-pages

**Image:** `ghcr.io/tarampampam/error-pages:4.2.4`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
TEMPLATE_NAME=${ERROR_PAGES_THEME:-shuffle}
SEND_SAME_HTTP_CODE=true
```



---


## Network Flow

```mermaid
sankey-beta
    External Scope, traefik, 1
    Net: traefik-public, error_pages, 1
```
<!-- DOCKUMENTOR END -->
