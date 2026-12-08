"""Inspect native tags without reading the host environment or executing Authentik.

URL resolution here is only for assertions and the disposable network's DNS
aliases. The deployed YAML is copied verbatim and interpreted by Authentik.
"""
from dataclasses import dataclass
import re

import yaml


@dataclass(frozen=True)
class Reference:
    tag: str
    value: object


class BlueprintLoader(yaml.SafeLoader):
    """Preserve only the native tags used by this blueprint as inert data."""


for tag in ("KeyOf", "Env"):
    BlueprintLoader.add_constructor(
        "!" + tag,
        lambda loader, node, tag=tag: Reference(tag, loader.construct_scalar(node)),
    )
for tag in ("Find", "Format"):
    BlueprintLoader.add_constructor(
        "!" + tag,
        lambda loader, node, tag=tag: Reference(tag, loader.construct_sequence(node, deep=True)),
    )


def load_blueprint(text):
    return yaml.load(text, Loader=BlueprintLoader)


def references(value):
    if isinstance(value, Reference):
        yield value
        yield from references(value.value)
    elif isinstance(value, dict):
        for child in value.values():
            yield from references(child)
    elif isinstance(value, list):
        for child in value:
            yield from references(child)


def resolve_url(value, base_domain):
    if not isinstance(value, Reference) or value.tag != "Format":
        raise ValueError("Blueprint URLs must use !Format with !Env BASE_DOMAIN")
    if not isinstance(value.value, list) or len(value.value) != 2:
        raise ValueError("Unexpected URL format arguments")
    template, variable = value.value
    if variable != Reference("Env", "BASE_DOMAIN"):
        raise ValueError("Blueprint URLs must read BASE_DOMAIN without a default")
    if not isinstance(template, str) or not re.fullmatch(r"https://[a-z0-9-]+\.%s", template):
        raise ValueError("Blueprint URL must contain only a subdomain and a domain placeholder")
    if not base_domain:
        raise ValueError("A domain must be supplied explicitly for offline checks")
    return template % base_domain
