# Architecture

---

## Service Topology

```mermaid
{{ mermaid_flowchart }}
```

---

## Startup Sequence

```mermaid
{{ mermaid_sequence }}
```

---

## Services

{% for name, service in services.items() %}
### {{ name }}

**Image:** `{{ service.image }}`

{% if service.command != 'Default entrypoint' %}
**Command:** `{{ service.command }}`

{% endif %}
| Property | Value |
|----------|-------|
| **Networks** | {{ service.networks | join(', ') | default('—', true) }} |
| **Depends on** | {{ service.depends_on | join(', ') | default('—', true) }} |
{% if service.ports %}| **Ports** | {{ service.ports | join(' ') }} |
{% endif %}
{% if service.environment %}
**Environment:**

```
{% for key, val in service.environment.items() %}{{ key }}={{ val }}
{% endfor %}```
{% endif %}
{% if service.volumes %}
**Volumes:**

{% for vol in service.volumes %}- `{{ vol }}`
{% endfor %}{% endif %}

---
{% endfor %}

## Network Flow

```mermaid
{{ mermaid_sankey }}
```
