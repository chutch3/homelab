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
    paperless_broker["<b>paperless-broker</b><br/><i>valkey:9-alpine</i>"]:::internal
    paperless_db[("<b>paperless-db</b><br/><i>postgres:16-alpine</i><br/>💾 Datastore")]:::datastore
    paperless_webserver["<b>paperless-webserver</b><br/><i>paperless-ngx:3.4.1</i>"]:::internal
    paperless_webserver --> paperless_broker
    paperless_webserver --> paperless_db
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant paperless_broker as paperless-broker
    participant paperless_db as paperless-db
    participant paperless_webserver as paperless-webserver
    paperless_webserver->>paperless_db: Connection / Init
    paperless_webserver->>paperless_broker: Connection / Init
```

---

## Services


### paperless-broker

**Image:** `docker.io/valkey/valkey:9-alpine`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |



**Volumes:**

- `paperless_broker:/data`


---

### paperless-db

**Image:** `postgres:16-alpine`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public, backups |
| **Depends on** | — |


**Environment:**

```
POSTGRES_USER=${PAPERLESS_DB_USER:-paperless}
POSTGRES_PASSWORD=${PAPERLESS_DB_PASSWORD}
POSTGRES_DB=${PAPERLESS_DB_NAME:-paperless}
```


**Volumes:**

- `paperless_db:/var/lib/postgresql/data`


---

### paperless-webserver

**Image:** `ghcr.io/paperless-ngx/paperless-ngx:3.4.1`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | paperless-db, paperless-broker |


**Environment:**

```
PAPERLESS_REDIS=redis://paperless-broker:6379
PAPERLESS_DBHOST=paperless-db
PAPERLESS_DBPORT=5432
PAPERLESS_DBNAME=${PAPERLESS_DB_NAME:-paperless}
PAPERLESS_DBUSER=${PAPERLESS_DB_USER:-paperless}
PAPERLESS_DBPASS=${PAPERLESS_DB_PASSWORD}
PAPERLESS_SECRET_KEY=${PAPERLESS_SECRET_KEY}
PAPERLESS_URL=https://paperless.${BASE_DOMAIN}
PAPERLESS_TIME_ZONE=${TZ}
PAPERLESS_OCR_LANGUAGE=eng
USERMAP_UID=1000
USERMAP_GID=1000
PAPERLESS_ADMIN_USER=${PAPERLESS_ADMIN_USERNAME}
PAPERLESS_ADMIN_PASSWORD=${PAPERLESS_ADMIN_PASSWORD}
PAPERLESS_APPS=allauth.socialaccount.providers.openid_connect
PAPERLESS_SOCIAL_AUTO_SIGNUP=true
PAPERLESS_SOCIALACCOUNT_PROVIDERS={"openid_connect":{"SCOPE":["openid","profile","email","groups"], "APPS":[{"provider_id":"authentik","name":"Authentik","client_id":"${PAPERLESS_OAUTH_CLIENT_ID}","secret":"${PAPERLESS_OAUTH_CLIENT_SECRET}","settings":{"server_url":"https://auth.${BASE_DOMAIN}/application/o/paperless/.well-known/openid-configuration"}}]}}
PAPERLESS_DISABLE_REGULAR_LOGIN=true
PAPERLESS_REDIRECT_LOGIN_TO_SSO=true
PAPERLESS_SOCIAL_ACCOUNT_SYNC_GROUPS=true
```


**Volumes:**

- `paperless_data:/usr/src/paperless/data`
- `paperless_media:/usr/src/paperless/media`
- `paperless_consume:/usr/src/paperless/consume`


---


## Network Flow

```mermaid
sankey-beta
    Net: backups, paperless_db, 1
    Net: traefik-public, paperless_broker, 1
    Net: traefik-public, paperless_db, 1
    Net: traefik-public, paperless_webserver, 1
```
<!-- DOCKUMENTOR END -->
