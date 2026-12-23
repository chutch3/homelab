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
    beholder["<b>beholder</b><br/><i>beholder:${IMAGE_TAG:-3.33.1}</i>"]:::internal
```

---

## Startup Sequence

```mermaid
sequenceDiagram
    autonumber
    participant beholder as beholder
```

---

## Services


### beholder

**Image:** `${REGISTRY:-ghcr.io}/${REGISTRY_NAMESPACE:-chutch3}/beholder:${IMAGE_TAG:-3.33.1}`


| Property | Value |
|----------|-------|
| **Networks** | traefik-public |
| **Depends on** | — |


**Environment:**

```
TZ=${TZ:-UTC}
ACTUAL_SERVER_URL=http://actual_server:5006
ACTUAL_PASSWORD=${ACTUAL_PASSWORD}
ACTUAL_BUDGET_SYNC_ID=${ACTUAL_BUDGET_SYNC_ID}
BEHOLDER_BUDGET_URL=https://budget.${BASE_DOMAIN}
BEHOLDER_POSTAL_URL=https://postal.${BASE_DOMAIN}
BEHOLDER_POSTAL_API_KEY=${BEHOLDER_POSTAL_API_KEY}
BEHOLDER_ALERT_FROM=budget@${BASE_DOMAIN}
BEHOLDER_ALERT_TO=${BEHOLDER_ALERT_TO}
BEHOLDER_CHECKING_ACCOUNT=${BEHOLDER_CHECKING_ACCOUNT}
BEHOLDER_CARD_ACCOUNTS=${BEHOLDER_CARD_ACCOUNTS}
BEHOLDER_SAVINGS_CATEGORY=${BEHOLDER_SAVINGS_CATEGORY}
BEHOLDER_RUN_AT=${BEHOLDER_RUN_AT:-07:00}
BEHOLDER_DRIFT_THRESHOLD_CENTS=${BEHOLDER_DRIFT_THRESHOLD_CENTS:-20000}
BEHOLDER_DUPLICATE_LOOKBACK_DAYS=${BEHOLDER_DUPLICATE_LOOKBACK_DAYS:-90}
BEHOLDER_DUPLICATE_WINDOW_DAYS=${BEHOLDER_DUPLICATE_WINDOW_DAYS:-3}
BEHOLDER_DUPLICATE_MAX_INCREASE_PERCENT=${BEHOLDER_DUPLICATE_MAX_INCREASE_PERCENT:-30}
BEHOLDER_DUPLICATE_HOLD_MAX_CENTS=${BEHOLDER_DUPLICATE_HOLD_MAX_CENTS:-100}
```


**Volumes:**

- `beholder_state:/state`


---


## Network Flow

```mermaid
sankey-beta
    Net: traefik-public, beholder, 1
```
<!-- DOCKUMENTOR END -->
