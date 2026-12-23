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
    db[("<b>db</b><br/><i>mariadb:10.11</i><br/>💾 Datastore")]:::datastore
    web["<b>web</b><br/><i>postal:3.3.7</i>"]:::internal
    smtp["<b>smtp</b><br/><i>postal:3.3.7</i>"]:::internal
    worker["<b>worker</b><br/><i>postal:3.3.7</i>"]:::internal
    relay["<b>relay</b><br/><i>postfix:v5.1.0</i>"]:::internal
    web --> db
    smtp --> db
    worker --> db
    worker --> relay
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant db as db
    participant web as web
    participant smtp as smtp
    participant worker as worker
    participant relay as relay
    web->>db: Connection / Init
    smtp->>db: Connection / Init
    worker->>db: Connection / Init
    worker->>relay: Connection / Init
```

---

## Services


### db

**Image:** `mariadb:10.11`


| Property | Value |
|----------|-------|
| **Networks** | postal-internal, backups |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ:-UTC}
MYSQL_ROOT_PASSWORD=${POSTAL_DB_PASSWORD}
MYSQL_DATABASE=postal
```


**Volumes:**

- `db:/var/lib/mysql`


---

### web

**Image:** `ghcr.io/postalserver/postal:3.3.7`


**Command:** `['sh', '-c', '[ -f /config/signing.key ] || openssl genrsa -out /config/signing.key 2048; exec postal web-server']`


| Property | Value |
|----------|-------|
| **Networks** | postal-internal, traefik-public |
| **Depends on** | db |


**Environment:**

```
MAIN_DB_HOST=db
MAIN_DB_USERNAME=root
MAIN_DB_PASSWORD=${POSTAL_DB_PASSWORD}
MAIN_DB_DATABASE=postal
MESSAGE_DB_HOST=db
MESSAGE_DB_USERNAME=root
MESSAGE_DB_PASSWORD=${POSTAL_DB_PASSWORD}
POSTAL_WEB_HOSTNAME=postal.${BASE_DOMAIN}
POSTAL_WEB_PROTOCOL=https
POSTAL_SMTP_HOSTNAME=postal.${BASE_DOMAIN}
POSTAL_SMTP_RELAYS=smtp://relay:587?ssl_mode=None
POSTAL_SIGNING_KEY_PATH=/config/signing.key
RAILS_SECRET_KEY=${POSTAL_SECRET_KEY}
WEB_SERVER_DEFAULT_BIND_ADDRESS=0.0.0.0
SMTP_SERVER_DEFAULT_PORT=2525
SMTP_SERVER_DEFAULT_BIND_ADDRESS=0.0.0.0
POSTAL_USE_LOCAL_NS_FOR_DOMAIN_VERIFICATION=true
DNS_HELO_HOSTNAME=postal.${BASE_DOMAIN}
DNS_SPF_INCLUDE=spf.postal.${BASE_DOMAIN}
DNS_RETURN_PATH_DOMAIN=rp.postal.${BASE_DOMAIN}
DNS_DKIM_IDENTIFIER=postal
```


**Volumes:**

- `config:/config`


---

### smtp

**Image:** `ghcr.io/postalserver/postal:3.3.7`


**Command:** `postal smtp-server`


| Property | Value |
|----------|-------|
| **Networks** | postal-internal, traefik-public |
| **Depends on** | db |


**Environment:**

```
MAIN_DB_HOST=db
MAIN_DB_USERNAME=root
MAIN_DB_PASSWORD=${POSTAL_DB_PASSWORD}
MAIN_DB_DATABASE=postal
MESSAGE_DB_HOST=db
MESSAGE_DB_USERNAME=root
MESSAGE_DB_PASSWORD=${POSTAL_DB_PASSWORD}
POSTAL_WEB_HOSTNAME=postal.${BASE_DOMAIN}
POSTAL_WEB_PROTOCOL=https
POSTAL_SMTP_HOSTNAME=postal.${BASE_DOMAIN}
POSTAL_SMTP_RELAYS=smtp://relay:587?ssl_mode=None
POSTAL_SIGNING_KEY_PATH=/config/signing.key
RAILS_SECRET_KEY=${POSTAL_SECRET_KEY}
WEB_SERVER_DEFAULT_BIND_ADDRESS=0.0.0.0
SMTP_SERVER_DEFAULT_PORT=2525
SMTP_SERVER_DEFAULT_BIND_ADDRESS=0.0.0.0
POSTAL_USE_LOCAL_NS_FOR_DOMAIN_VERIFICATION=true
DNS_HELO_HOSTNAME=postal.${BASE_DOMAIN}
DNS_SPF_INCLUDE=spf.postal.${BASE_DOMAIN}
DNS_RETURN_PATH_DOMAIN=rp.postal.${BASE_DOMAIN}
DNS_DKIM_IDENTIFIER=postal
```


**Volumes:**

- `config:/config`


---

### worker

**Image:** `ghcr.io/postalserver/postal:3.3.7`


**Command:** `postal worker`


| Property | Value |
|----------|-------|
| **Networks** | postal-internal |
| **Depends on** | db, relay |


**Environment:**

```
MAIN_DB_HOST=db
MAIN_DB_USERNAME=root
MAIN_DB_PASSWORD=${POSTAL_DB_PASSWORD}
MAIN_DB_DATABASE=postal
MESSAGE_DB_HOST=db
MESSAGE_DB_USERNAME=root
MESSAGE_DB_PASSWORD=${POSTAL_DB_PASSWORD}
POSTAL_WEB_HOSTNAME=postal.${BASE_DOMAIN}
POSTAL_WEB_PROTOCOL=https
POSTAL_SMTP_HOSTNAME=postal.${BASE_DOMAIN}
POSTAL_SMTP_RELAYS=smtp://relay:587?ssl_mode=None
POSTAL_SIGNING_KEY_PATH=/config/signing.key
RAILS_SECRET_KEY=${POSTAL_SECRET_KEY}
WEB_SERVER_DEFAULT_BIND_ADDRESS=0.0.0.0
SMTP_SERVER_DEFAULT_PORT=2525
SMTP_SERVER_DEFAULT_BIND_ADDRESS=0.0.0.0
POSTAL_USE_LOCAL_NS_FOR_DOMAIN_VERIFICATION=true
DNS_HELO_HOSTNAME=postal.${BASE_DOMAIN}
DNS_SPF_INCLUDE=spf.postal.${BASE_DOMAIN}
DNS_RETURN_PATH_DOMAIN=rp.postal.${BASE_DOMAIN}
DNS_DKIM_IDENTIFIER=postal
```


**Volumes:**

- `config:/config`


---

### relay

**Image:** `boky/postfix:v5.1.0`


| Property | Value |
|----------|-------|
| **Networks** | postal-internal |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ:-UTC}
RELAYHOST=[mail.smtp2go.com]:587
RELAYHOST_USERNAME=${SMTP2GO_USERNAME}
RELAYHOST_PASSWORD=${SMTP2GO_PASSWORD}
ALLOW_EMPTY_SENDER_DOMAINS=true
```



---


## Network Flow

```mermaid
sankey-beta
    Net: backups, db, 1
    Net: postal-internal, db, 1
    Net: postal-internal, relay, 1
    Net: postal-internal, smtp, 1
    Net: postal-internal, web, 1
    Net: postal-internal, worker, 1
    Net: traefik-public, smtp, 1
    Net: traefik-public, web, 1
```
<!-- DOCKUMENTOR END -->
