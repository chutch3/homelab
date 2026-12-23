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
    prometheus["<b>prometheus</b><br/><i>prometheus:v2.55.0</i>"]:::internal
    alertmanager["<b>alertmanager</b><br/><i>alertmanager:v0.27.0</i>"]:::internal
    grafana["<b>grafana</b><br/><i>grafana:11.1.4</i>"]:::internal
    cadvisor(["<b>cadvisor</b><br/><i>cadvisor:v0.49.1</i><br/>🔌 8080->8080"]):::exposed
    node_exporter(["<b>node-exporter</b><br/><i>node-exporter:v1.8.2</i><br/>🔌 9100->9100"]):::exposed
    loki["<b>loki</b><br/><i>loki:3.0.0</i>"]:::internal
    promtail["<b>promtail</b><br/><i>promtail:3.0.0</i>"]:::internal
    nvidia_gpu_exporter(["<b>nvidia-gpu-exporter</b><br/><i>dcgm-exporter:3.3.8-3.6.0-ubuntu22.04</i><br/>🔌 9400->9400"]):::exposed
    speedtest_exporter(["<b>speedtest-exporter</b><br/><i>speedtest-exporter:latest</i><br/>🔌 9798->9798"]):::exposed
    iperf3_server["<b>iperf3-server</b><br/><i>iperf3-server:${IMAGE_TAG:-3.20.0}</i>"]:::internal
    iperf3_exporter(["<b>iperf3-exporter</b><br/><i>iperf3-exporter:${IMAGE_TAG:-3.20.0}</i><br/>🔌 9579->9579"]):::exposed
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant prometheus as prometheus
    participant alertmanager as alertmanager
    participant grafana as grafana
    participant cadvisor as cadvisor
    participant node_exporter as node-exporter
    participant loki as loki
    participant promtail as promtail
    participant nvidia_gpu_exporter as nvidia-gpu-exporter
    participant speedtest_exporter as speedtest-exporter
    participant iperf3_server as iperf3-server
    participant iperf3_exporter as iperf3-exporter
```

---

## Services


### prometheus

**Image:** `prom/prometheus:v2.55.0`


**Command:** `['mkdir -p /tmp/targets && if [ "$${STATUS_PIPELINE_MINIO_ENABLED}" = "true" ] && [ -n "$${STATUS_PIPELINE_MINIO_HOST}" ]; then printf \'[{"targets":["%s"],"labels":{"instance":"nas"}}]\' "$${STATUS_PIPELINE_MINIO_HOST}" > /tmp/targets/minio.json; else echo \'[]\' > /tmp/targets/minio.json; fi && exec /bin/prometheus --config.file=/etc/prometheus/prometheus.yml --storage.tsdb.path=/prometheus --web.console.libraries=/usr/share/prometheus/console_libraries --web.console.templates=/usr/share/prometheus/consoles\n']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
STATUS_PIPELINE_MINIO_ENABLED=${STATUS_PIPELINE_MINIO_ENABLED:-false}
STATUS_PIPELINE_MINIO_HOST=${STATUS_PIPELINE_MINIO_HOST:-}
```


**Volumes:**

- `prometheus_data:/prometheus`
- `/var/run/docker.sock:/var/run/docker.sock:ro`


---

### alertmanager

**Image:** `prom/alertmanager:v0.27.0`


**Command:** `['sed -e "s|BASE_DOMAIN_PLACEHOLDER|$${BASE_DOMAIN}|g" -e "s|SMTP_USERNAME_PLACEHOLDER|$${ALERTMANAGER_SMTP_USERNAME}|g" -e "s|SMTP_PASSWORD_PLACEHOLDER|$${ALERTMANAGER_SMTP_PASSWORD}|g" -e "s|ALERT_TO_PLACEHOLDER|$${ALERTMANAGER_ALERT_TO}|g" -e "s|SMTP2GO_USERNAME_PLACEHOLDER|$${SMTP2GO_USERNAME}|g" -e "s|SMTP2GO_PASSWORD_PLACEHOLDER|$${SMTP2GO_PASSWORD}|g" /etc/alertmanager/alertmanager.tmpl.yml > /tmp/alertmanager.yml && exec /bin/alertmanager --config.file=/tmp/alertmanager.yml --storage.path=/alertmanager --web.external-url=https://alertmanager.$${BASE_DOMAIN}\n']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
BASE_DOMAIN=${BASE_DOMAIN}
ALERTMANAGER_SMTP_USERNAME=${ALERTMANAGER_SMTP_USERNAME}
ALERTMANAGER_SMTP_PASSWORD=${ALERTMANAGER_SMTP_PASSWORD}
ALERTMANAGER_ALERT_TO=${ALERTMANAGER_ALERT_TO}
SMTP2GO_USERNAME=${SMTP2GO_USERNAME}
SMTP2GO_PASSWORD=${SMTP2GO_PASSWORD}
```


**Volumes:**

- `alertmanager_data:/alertmanager`


---

### grafana

**Image:** `grafana/grafana:11.1.4`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
GF_SECURITY_ADMIN_USER=admin
GF_SECURITY_ADMIN_PASSWORD=${GRAFANA_ADMIN_PASSWORD}
GF_AUTH_GENERIC_OAUTH_ENABLED=true
GF_AUTH_GENERIC_OAUTH_NAME=Authentik
GF_AUTH_GENERIC_OAUTH_CLIENT_ID=${GRAFANA_OAUTH_CLIENT_ID}
GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET=${GRAFANA_OAUTH_CLIENT_SECRET}
GF_AUTH_GENERIC_OAUTH_SCOPES=openid profile email
GF_AUTH_GENERIC_OAUTH_AUTH_URL=https://auth.${BASE_DOMAIN}/application/o/authorize/
GF_AUTH_GENERIC_OAUTH_TOKEN_URL=https://auth.${BASE_DOMAIN}/application/o/token/
GF_AUTH_GENERIC_OAUTH_API_URL=https://auth.${BASE_DOMAIN}/application/o/userinfo/
GF_AUTH_GENERIC_OAUTH_ROLE_ATTRIBUTE_PATH=contains(groups, 'Grafana Admins') && 'Admin' || contains(groups, 'Grafana Editors') && 'Editor' || 'Viewer'
GF_AUTH_SIGNOUT_REDIRECT_URL=https://auth.${BASE_DOMAIN}/application/o/grafana/end-session/
GF_SERVER_ROOT_URL=https://grafana.${BASE_DOMAIN}
```


**Volumes:**

- `grafana_data:/var/lib/grafana`
- `grafana_dashboards:/etc/grafana/provisioning/dashboards`


---

### cadvisor

**Image:** `gcr.io/cadvisor/cadvisor:v0.49.1`


**Command:** `['--docker_only=true', '--housekeeping_interval=30s']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |
| **Ports** | External: 8080->8080 |



**Volumes:**

- `/:/rootfs:ro`
- `/var/run:/var/run:ro`
- `/sys:/sys:ro`
- `/var/lib/docker/:/var/lib/docker:ro`
- `/dev/disk/:/dev/disk:ro`


---

### node-exporter

**Image:** `prom/node-exporter:v1.8.2`


**Command:** `['--path.procfs=/host/proc', '--path.sysfs=/host/sys', '--path.rootfs=/rootfs', '--collector.filesystem.mount-points-exclude=^/(sys|proc|dev|host|etc)($$$$|/)']`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |
| **Ports** | External: 9100->9100 |



**Volumes:**

- `/proc:/host/proc:ro`
- `/sys:/host/sys:ro`
- `/:/rootfs:ro`


---

### loki

**Image:** `grafana/loki:3.0.0`


**Command:** `-config.file=/etc/loki/config.yml`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |



**Volumes:**

- `loki_data:/loki`


---

### promtail

**Image:** `grafana/promtail:3.0.0`


**Command:** `-config.file=/etc/promtail/config.yml`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |



**Volumes:**

- `/var/lib/docker/containers:/var/lib/docker/containers:ro`
- `/var/run/docker.sock:/var/run/docker.sock:ro`
- `/var/log/journal:/var/log/journal:ro`
- `/run/log/journal:/run/log/journal:ro`
- `/etc/machine-id:/etc/machine-id:ro`
- `promtail_positions:/run/promtail`


---

### nvidia-gpu-exporter

**Image:** `nvcr.io/nvidia/k8s/dcgm-exporter:3.3.8-3.6.0-ubuntu22.04`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |
| **Ports** | External: 9400->9400 |


**Environment:**

```
NVIDIA_VISIBLE_DEVICES=all
NVIDIA_DRIVER_CAPABILITIES=compute,utility
```



---

### speedtest-exporter

**Image:** `miguelndecarvalho/speedtest-exporter:latest`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |
| **Ports** | External: 9798->9798 |


**Environment:**

```
SPEEDTEST_INTERVAL=1800
```



---

### iperf3-server

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/iperf3-server:${IMAGE_TAG:-3.20.0}`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |




---

### iperf3-exporter

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/iperf3-exporter:${IMAGE_TAG:-3.20.0}`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |
| **Ports** | External: 9579->9579 |




---


## Network Flow

```mermaid
sankey-beta
    External Scope, cadvisor, 1
    External Scope, iperf3_exporter, 1
    External Scope, node_exporter, 1
    External Scope, nvidia_gpu_exporter, 1
    External Scope, speedtest_exporter, 1
    Net: traefik-public, alertmanager, 1
    Net: traefik-public, grafana, 1
    Net: traefik-public, iperf3_server, 1
    Net: traefik-public, loki, 1
    Net: traefik-public, prometheus, 1
    Net: traefik-public, promtail, 1
```
<!-- DOCKUMENTOR END -->
