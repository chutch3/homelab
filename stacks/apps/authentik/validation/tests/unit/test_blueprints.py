"""Static blueprint contracts; Authentik policy behavior is checked end to end."""

from collections import Counter
from pathlib import Path

import pytest

from blueprint_data import Reference, load_blueprint, references, resolve_url


APP_ROOT = Path(__file__).resolve().parents[3]
BLUEPRINT = load_blueprint((APP_ROOT / "blueprints/forward-auth-applications.yaml").read_text())
REFERENCES = list(references(BLUEPRINT))
# Audited scope, kept independent of the YAML so additions/omissions require review.
DASHBOARD_CLIENT_DENY_APPS = {
    "forward-auth", "grafana", "ldap", "immich", "mealie", "vaultwarden", "forgejo",
    "kolibri", "komga", "freshrss", "librechat", "openwebui", "paperless", "nextcloud",
}
HUMAN_GROUP_RULE = {
    "group": Reference("KeyOf", "homelab-users"),
    "enabled": True,
    "negate": False,
    "failure_result": False,
}
DASHBOARD_ALLOW_RULE = {
    "group": Reference("KeyOf", "dashboard-clients"),
    "enabled": True,
    "negate": False,
    "failure_result": False,
}
DASHBOARD_DENY_RULE = {**DASHBOARD_ALLOW_RULE, "negate": True}


GROUPS = [entry for entry in BLUEPRINT["entries"] if entry["model"] == "authentik_core.group"]
PROVIDERS = [entry for entry in BLUEPRINT["entries"] if entry["model"] == "authentik_providers_proxy.proxyprovider"]
APPLICATIONS = [entry for entry in BLUEPRINT["entries"] if entry["model"] == "authentik_core.application"]
FORWARD_APPS = [app for app in APPLICATIONS if "provider" in app["attrs"]]
EXISTING_APPS = [app for app in APPLICATIONS if "provider" not in app["attrs"]]
OTHER_APPS = [app for app in FORWARD_APPS if app["identifiers"]["slug"] != "build-monitor"]


def test_blueprint_version():
    assert BLUEPRINT["version"] == 1


def test_blueprint_is_automatically_instantiated():
    assert BLUEPRINT["metadata"]["labels"]["blueprints.goauthentik.io/instantiate"] == "true"


@pytest.mark.parametrize("entry", BLUEPRINT["entries"], ids=lambda entry: entry_id(entry))
def test_blueprint_only_manages_approved_model_types(entry):
    assert entry["model"] in {
        "authentik_core.group",
        "authentik_core.application",
        "authentik_providers_proxy.proxyprovider",
        "authentik_policies.policybinding",
    }


@pytest.mark.parametrize("entry", BLUEPRINT["entries"], ids=lambda entry: entry_id(entry))
def test_entries_only_create_or_update_objects(entry):
    assert entry.get("state", "present") in {"present", "created"}


@pytest.mark.parametrize("entry", BLUEPRINT["entries"], ids=lambda entry: entry_id(entry))
def test_entries_are_unconditional(entry):
    assert not entry.get("conditions")


def test_entry_ids_are_unique():
    counts = Counter(entry["id"] for entry in BLUEPRINT["entries"] if "id" in entry)
    duplicates = {name for name, count in counts.items() if count > 1}
    assert duplicates == set()


@pytest.mark.parametrize(
    "entry_index", range(len(BLUEPRINT["entries"])),
    ids=lambda index: entry_id(BLUEPRINT["entries"][index]),
)
def test_keyof_references_point_to_earlier_entries(entry_index):
    entry = BLUEPRINT["entries"][entry_index]
    earlier_ids = {earlier["id"] for earlier in BLUEPRINT["entries"][:entry_index] if "id" in earlier}
    referenced_ids = {reference.value for reference in references(entry) if reference.tag == "KeyOf"}
    assert referenced_ids <= earlier_ids


@pytest.mark.parametrize(
    "reference", [ref for ref in REFERENCES if ref.tag == "Find"],
    ids=lambda reference: str(reference.value),
)
def test_find_references_only_use_approved_existing_objects(reference):
    allowed = [
        Reference("Find", ["authentik_flows.flow", ["slug", "default-provider-authorization-implicit-consent"]]),
        Reference("Find", ["authentik_flows.flow", ["slug", "default-provider-invalidation-flow"]]),
    ]
    allowed.extend(Reference("Find", ["authentik_core.application", ["slug", slug]])
                   for slug in DASHBOARD_CLIENT_DENY_APPS)
    assert reference in allowed


@pytest.mark.parametrize(
    "reference", [ref for ref in REFERENCES if ref.tag == "Env"],
    ids=lambda reference: str(reference.value),
)
def test_environment_references_only_read_base_domain(reference):
    assert reference.value == "BASE_DOMAIN"


@pytest.mark.parametrize(
    "reference", [ref for ref in REFERENCES if ref.tag == "Format"],
    ids=lambda reference: str(reference.value),
)
def test_formatted_urls_use_the_domain_placeholder(reference):
    resolve_url(reference, "example.test")


def test_groups_match_the_access_roles():
    names = [group["identifiers"]["name"] for group in GROUPS]
    assert sorted(names) == ["dashboard-clients", "homelab-users"]


@pytest.mark.parametrize("group", GROUPS, ids=lambda entry: entry_id(entry))
def test_groups_do_not_reset_membership_or_grant_admin(group):
    assert group["state"] == "created"
    assert group["attrs"] == {"is_superuser": False}


@pytest.mark.parametrize("provider", PROVIDERS, ids=lambda entry: entry_id(entry))
def test_providers_use_single_application_mode(provider):
    assert provider["attrs"]["mode"] == "forward_single"


@pytest.mark.parametrize("provider", PROVIDERS, ids=lambda entry: entry_id(entry))
def test_provider_cookies_are_host_only_with_a_24_hour_lifetime(provider):
    assert provider["attrs"]["cookie_domain"] == ""
    assert provider["attrs"]["access_token_validity"] == "hours=24"


@pytest.mark.parametrize("provider", PROVIDERS, ids=lambda entry: entry_id(entry))
def test_providers_have_no_authentication_bypass(provider):
    assert provider["attrs"]["skip_path_regex"] == ""


@pytest.mark.parametrize("provider", PROVIDERS, ids=lambda entry: entry_id(entry))
def test_provider_credentials_are_not_overridden(provider):
    managed_credentials = {"client_id", "client_secret", "cookie_secret"}.intersection(provider["attrs"])
    assert managed_credentials == set()


def test_provider_urls_are_unique():
    urls = [resolve_url(provider["attrs"]["external_host"], "example.test") for provider in PROVIDERS]
    assert len(urls) == len(set(urls))


def test_every_provider_has_one_application():
    assigned = [app["attrs"]["provider"].value for app in FORWARD_APPS]
    expected = [provider["id"] for provider in PROVIDERS]
    assert sorted(assigned) == sorted(expected)


def test_forward_application_slugs_are_unique():
    slugs = [app["identifiers"]["slug"] for app in FORWARD_APPS]
    assert len(slugs) == len(set(slugs))


@pytest.mark.parametrize("application", FORWARD_APPS, ids=lambda entry: entry_id(entry))
def test_application_launch_url_matches_its_provider(application):
    provider_id = application["attrs"]["provider"].value
    provider = next(provider for provider in PROVIDERS if provider["id"] == provider_id)
    assert application["attrs"]["meta_launch_url"] == provider["attrs"]["external_host"]


@pytest.mark.parametrize("application", FORWARD_APPS, ids=lambda entry: entry_id(entry))
def test_forward_application_bindings_have_distinct_orders(application):
    orders = [binding["identifiers"]["order"] for binding in bindings_for(application)]
    assert orders == [10, 20]


def test_build_monitor_accepts_either_access_group():
    matches = [app for app in FORWARD_APPS if app["identifiers"] == {"slug": "build-monitor"}]
    assert len(matches) == 1
    application = matches[0]
    assert application["attrs"]["policy_engine_mode"] == "any"
    rules = [binding["attrs"] for binding in bindings_for(application)]
    assert rules == [HUMAN_GROUP_RULE, DASHBOARD_ALLOW_RULE]


@pytest.mark.parametrize("application", OTHER_APPS, ids=lambda entry: entry_id(entry))
def test_other_apps_require_humans_and_exclude_dashboard_clients(application):
    assert application["attrs"]["policy_engine_mode"] == "all"
    rules = [binding["attrs"] for binding in bindings_for(application)]
    assert rules == [HUMAN_GROUP_RULE, DASHBOARD_DENY_RULE]


def test_build_monitor_matches_the_existing_provider_name():
    matches = [provider for provider in PROVIDERS
               if resolve_url(provider["attrs"]["external_host"], "example.test") == "https://projectmonitor.example.test"]
    assert len(matches) == 1
    assert matches[0]["identifiers"] == {"name": "Build Monitor"}


def test_existing_application_update_count_matches_audited_scope():
    assert len(EXISTING_APPS) == len(DASHBOARD_CLIENT_DENY_APPS)


@pytest.mark.parametrize("slug", sorted(DASHBOARD_CLIENT_DENY_APPS))
def test_existing_application_updates_only_change_policy_mode(slug):
    lookup = Reference("Find", ["authentik_core.application", ["slug", slug]])
    matches = [app for app in EXISTING_APPS if app["identifiers"] == {"pk": lookup}]
    assert len(matches) == 1
    assert matches[0]["attrs"] == {"policy_engine_mode": "all"}


@pytest.mark.parametrize("application", EXISTING_APPS, ids=lambda entry: entry_id(entry))
def test_existing_application_guards_preserve_the_original_exclusion_order(application):
    orders = [binding["identifiers"]["order"] for binding in bindings_for(application)]
    assert orders == [100]  # Existing user exclusions occupy order 0.


@pytest.mark.parametrize("application", EXISTING_APPS, ids=lambda entry: entry_id(entry))
def test_existing_application_guards_only_deny_the_dashboard_group(application):
    rules = [binding["attrs"] for binding in bindings_for(application)]
    expected = {**DASHBOARD_DENY_RULE, "user": None, "policy": None}
    assert rules == [expected]


def test_blueprint_does_not_manage_secret_fields_or_group_members():
    forbidden = {"client_secret", "cookie_secret", "password", "token", "private_key", "users"}
    assert forbidden.intersection(field_names(BLUEPRINT)) == set()


def entries_of(model):
    return [entry for entry in BLUEPRINT["entries"] if entry["model"] == model]


def entry_id(entry):
    return entry.get("id", str(entry["identifiers"]))


def bindings_for(application):
    target = Reference("KeyOf", application["id"])
    bindings = [binding for binding in entries_of("authentik_policies.policybinding")
                if binding["identifiers"]["target"] == target]
    return sorted(bindings, key=lambda binding: binding["identifiers"]["order"])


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
