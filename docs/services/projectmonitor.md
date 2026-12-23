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
    projectmonitor["<b>projectmonitor</b><br/><i>projectmonitor:${IMAGE_TAG:-latest}</i>"]:::internal
    worker["<b>worker</b><br/><i>projectmonitor:${IMAGE_TAG:-latest}</i>"]:::internal
    poller["<b>poller</b><br/><i>projectmonitor:${IMAGE_TAG:-latest}</i>"]:::internal
    housekeeping["<b>housekeeping</b><br/><i>projectmonitor:${IMAGE_TAG:-latest}</i>"]:::internal
    database[("<b>database</b><br/><i>mariadb:10.11.14</i><br/>💾 Datastore")]:::datastore
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant projectmonitor as projectmonitor
    participant worker as worker
    participant poller as poller
    participant housekeeping as housekeeping
    participant database as database
```

---

## Services


### projectmonitor

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/projectmonitor:${IMAGE_TAG:-latest}`


**Command:** `['web']`


| Property | Value |
|----------|-------|
| **Networks** | backend, traefik-public |
| **Depends on** | — |


**Environment:**

```
RAILS_ENV=production
RAILS_SERVE_STATIC_FILES=true
RAILS_ALLOWED_HOSTS=projectmonitor.${BASE_DOMAIN},localhost,127.0.0.1
DATABASE_HOST=database
DATABASE_NAME=projectmonitor
DATABASE_USER=projectmonitor
DATABASE_PASSWORD_FILE=/run/secrets/projectmonitor_database_password
SECRET_KEY_BASE_FILE=/run/secrets/projectmonitor_secret_key_base
password_auth_pepper_FILE=/run/secrets/projectmonitor_password_pepper
certificate_bundle=/etc/ssl/certs/ca-certificates.crt
TZ=${TZ:-UTC}
```



---

### worker

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/projectmonitor:${IMAGE_TAG:-latest}`


**Command:** `['worker']`


| Property | Value |
|----------|-------|
| **Networks** | backend, traefik-public |
| **Depends on** | — |


**Environment:**

```
RAILS_ENV=production
RAILS_SERVE_STATIC_FILES=true
RAILS_ALLOWED_HOSTS=projectmonitor.${BASE_DOMAIN},localhost,127.0.0.1
DATABASE_HOST=database
DATABASE_NAME=projectmonitor
DATABASE_USER=projectmonitor
DATABASE_PASSWORD_FILE=/run/secrets/projectmonitor_database_password
SECRET_KEY_BASE_FILE=/run/secrets/projectmonitor_secret_key_base
password_auth_pepper_FILE=/run/secrets/projectmonitor_password_pepper
certificate_bundle=/etc/ssl/certs/ca-certificates.crt
TZ=${TZ:-UTC}
```



---

### poller

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/projectmonitor:${IMAGE_TAG:-latest}`


**Command:** `['poller']`


| Property | Value |
|----------|-------|
| **Networks** | backend, traefik-public |
| **Depends on** | — |


**Environment:**

```
RAILS_ENV=production
RAILS_SERVE_STATIC_FILES=true
RAILS_ALLOWED_HOSTS=projectmonitor.${BASE_DOMAIN},localhost,127.0.0.1
DATABASE_HOST=database
DATABASE_NAME=projectmonitor
DATABASE_USER=projectmonitor
DATABASE_PASSWORD_FILE=/run/secrets/projectmonitor_database_password
SECRET_KEY_BASE_FILE=/run/secrets/projectmonitor_secret_key_base
password_auth_pepper_FILE=/run/secrets/projectmonitor_password_pepper
certificate_bundle=/etc/ssl/certs/ca-certificates.crt
TZ=${TZ:-UTC}
```



---

### housekeeping

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/projectmonitor:${IMAGE_TAG:-latest}`


**Command:** `['housekeeping']`


| Property | Value |
|----------|-------|
| **Networks** | backend, traefik-public |
| **Depends on** | — |


**Environment:**

```
RAILS_ENV=production
RAILS_SERVE_STATIC_FILES=true
RAILS_ALLOWED_HOSTS=projectmonitor.${BASE_DOMAIN},localhost,127.0.0.1
DATABASE_HOST=database
DATABASE_NAME=projectmonitor
DATABASE_USER=projectmonitor
DATABASE_PASSWORD_FILE=/run/secrets/projectmonitor_database_password
SECRET_KEY_BASE_FILE=/run/secrets/projectmonitor_secret_key_base
password_auth_pepper_FILE=/run/secrets/projectmonitor_password_pepper
certificate_bundle=/etc/ssl/certs/ca-certificates.crt
TZ=${TZ:-UTC}
```



---

### database

**Image:** `mariadb:10.11.14`


| Property | Value |
|----------|-------|
| **Networks** | backend |
| **Depends on** | — |


**Environment:**

```
MARIADB_DATABASE=projectmonitor
MARIADB_USER=projectmonitor
MARIADB_PASSWORD_FILE=/run/secrets/projectmonitor_database_password
MARIADB_ROOT_PASSWORD_FILE=/run/secrets/projectmonitor_database_root_password
```


**Volumes:**

- `database:/var/lib/mysql`


---


## Network Flow

```mermaid
sankey-beta
    Net: backend, database, 1
    Net: backend, housekeeping, 1
    Net: backend, poller, 1
    Net: backend, projectmonitor, 1
    Net: backend, worker, 1
    Net: traefik-public, housekeeping, 1
    Net: traefik-public, poller, 1
    Net: traefik-public, projectmonitor, 1
    Net: traefik-public, worker, 1
```
<!-- DOCKUMENTOR END -->
