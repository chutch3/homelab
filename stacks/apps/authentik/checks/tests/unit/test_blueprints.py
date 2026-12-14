"""Repository safeguards; Authentik validates registration and access behavior."""

from collections import defaultdict
from pathlib import Path

import pytest

from blueprint_yaml import Reference, load_blueprint, resolve_url


APP_ROOT = Path(__file__).resolve().parents[3]
BLUEPRINT = load_blueprint((APP_ROOT / "blueprints/forward-auth-applications.yaml").read_text())
GROUPS = [entry for entry in BLUEPRINT["entries"] if entry["model"] == "authentik_core.group"]


@pytest.fixture(scope="module")
def blueprint_references():
    grouped = defaultdict(list)
    for reference in references(BLUEPRINT):
        grouped[reference.tag].append(reference)
    return grouped


def test_blueprint_only_manages_approved_model_types():
    models = {entry["model"] for entry in BLUEPRINT["entries"]}
    assert models <= {
        "authentik_core.group",
        "authentik_core.application",
        "authentik_providers_proxy.proxyprovider",
        "authentik_policies.policybinding",
        "authentik_policies_expression.expressionpolicy",
    }


def test_entries_only_create_or_update_objects():
    states = {entry.get("state", "present") for entry in BLUEPRINT["entries"]}
    assert states <= {"present", "created"}


def test_entries_are_unconditional():
    for entry in BLUEPRINT["entries"]:
        assert not entry.get("conditions"), entry["identifiers"]


def test_environment_references_only_read_base_domain(blueprint_references):
    for reference in blueprint_references["Env"]:
        assert reference.value == "BASE_DOMAIN"


def test_formatted_urls_use_the_domain_placeholder(blueprint_references):
    for reference in blueprint_references["Format"]:
        resolve_url(reference, "example.test")


def test_groups_are_create_only_without_admin_privileges():
    for group in GROUPS:
        assert group["state"] == "created"
        assert group["attrs"] == {"is_superuser": False}


def test_blueprint_does_not_manage_secret_fields_or_group_members():
    forbidden = {"client_id", "client_secret", "cookie_secret", "password", "token", "private_key", "users"}
    assert forbidden.intersection(field_names(BLUEPRINT)) == set()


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


def field_names(value):
    if isinstance(value, dict):
        yield from value
        for child in value.values():
            yield from field_names(child)
    elif isinstance(value, list):
        for child in value:
            yield from field_names(child)
    elif isinstance(value, Reference):
        yield from field_names(value.value)
