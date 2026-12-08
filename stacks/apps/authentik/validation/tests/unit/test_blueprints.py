"""Offline safety checks for the static forward-auth migration blueprint.

These do not execute Authentik, change its database, or validate live login flows.
"""

from pathlib import Path
import re
import subprocess

import pytest
import yaml

from blueprint_data import Reference, load_blueprint, resolve_url


APP_ROOT = Path(__file__).resolve().parents[3]
ROOT = APP_ROOT.parents[2]
BLUEPRINT = APP_ROOT / "blueprints/forward-auth-applications.yaml"
# Audited scope, kept independent of the YAML so additions/omissions require review.
DASHBOARD_CLIENT_DENY_APPS = {
    "forward-auth", "grafana", "ldap", "immich", "mealie", "vaultwarden", "forgejo",
    "kolibri", "komga", "freshrss", "librechat", "openwebui", "paperless", "nextcloud",
}


@pytest.fixture(scope="module")
def blueprint():
    return load_blueprint(BLUEPRINT.read_text())


def entries_of(blueprint, model):
    return [entry for entry in blueprint["entries"] if entry["model"] == model]


def forward_apps(blueprint):
    return [entry for entry in entries_of(blueprint, "authentik_core.application")
            if "provider" in entry["attrs"]]


def references(value):
    if isinstance(value, Reference):
        yield value
        yield from references(value.value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from references(item)
    elif isinstance(value, list):
        for item in value:
            yield from references(item)


def test_references_resolve_in_order_and_models_are_scoped(blueprint):
    assert blueprint["version"] == 1
    assert blueprint["metadata"]["labels"]["blueprints.goauthentik.io/instantiate"] == "true"
    allowed = {
        "authentik_core.group",
        "authentik_core.application",
        "authentik_providers_proxy.proxyprovider",
        "authentik_policies.policybinding",
    }
    seen = set()
    for entry in blueprint["entries"]:
        assert entry["model"] in allowed  # No outposts, users, OAuth providers, or tokens.
        assert entry.get("state", "present") in {"present", "created"}
        assert not entry.get("conditions")
        for ref in references(entry):
            if ref.tag == "KeyOf":
                assert ref.value in seen
            elif ref.tag == "Find":
                assert ref.value in [
                    ["authentik_flows.flow", ["slug", "default-provider-authorization-implicit-consent"]],
                    ["authentik_flows.flow", ["slug", "default-provider-invalidation-flow"]],
                    *[["authentik_core.application", ["slug", slug]] for slug in DASHBOARD_CLIENT_DENY_APPS],
                ]
            elif ref.tag == "Env":
                assert ref.value == "BASE_DOMAIN"
            else:
                assert ref.tag == "Format"
                resolve_url(ref, "example.test")
        if "id" in entry:
            assert entry["id"] not in seen
            seen.add(entry["id"])


def test_groups_do_not_reset_membership_or_grant_admin(blueprint):
    groups = entries_of(blueprint, "authentik_core.group")
    assert {entry["identifiers"]["name"] for entry in groups} == {"homelab-users", "dashboard-clients"}
    for group in groups:
        assert group["state"] == "created"
        assert group["attrs"] == {"is_superuser": False}


def test_provider_hosts_cover_tracked_forward_auth_routes(blueprint):
    paths = subprocess.check_output(
        ["git", "ls-files", "stacks/**/docker-compose.yml"], cwd=ROOT, text=True
    ).splitlines()
    hosts = set()
    for path in paths:
        compose = yaml.safe_load((ROOT / path).read_text())
        for service in compose.get("services", {}).values():
            labels = service.get("deploy", {}).get("labels", {})
            if isinstance(labels, list):
                labels = dict(label.split("=", 1) for label in labels if "=" in label)
            for key, value in labels.items():
                if key.endswith(".middlewares") and "authentik@swarm" in value.split(","):
                    rule = labels[key.rsplit(".", 1)[0] + ".rule"]
                    found = re.findall(r"Host\(`([^`]+)`\)", rule)
                    assert found, f"Review hostname matching for {path}: {rule}"
                    hosts.update(host.replace("${BASE_DOMAIN}", "example.test") for host in found)
    providers = entries_of(blueprint, "authentik_providers_proxy.proxyprovider")
    urls = [resolve_url(provider["attrs"]["external_host"], "example.test") for provider in providers]
    assert len(urls) == len(set(urls))
    assert set(urls) == {f"https://{host}" for host in hosts}
    for provider in providers:
        attrs = provider["attrs"]
        assert attrs["mode"] == "forward_single"
        assert attrs["cookie_domain"] == ""
        assert attrs["access_token_validity"] == "hours=24"
        assert attrs["skip_path_regex"] == ""
        assert not {"client_id", "client_secret", "cookie_secret"} & attrs.keys()


@pytest.mark.parametrize(
    "groups, human_allowed, client_allowed",
    [
        (set(), False, False),
        ({"homelab-users"}, True, True),
        ({"dashboard-clients"}, False, True),
        ({"homelab-users", "dashboard-clients"}, False, True),
    ],
)
def test_access_matrix(blueprint, groups, human_allowed, client_allowed):
    """Evaluate declared group membership rules, including accidental dual membership."""
    bindings = entries_of(blueprint, "authentik_policies.policybinding")
    applications = forward_apps(blueprint)
    providers = {
        entry["id"]: entry for entry in entries_of(blueprint, "authentik_providers_proxy.proxyprovider")
    }
    targets = {Reference("KeyOf", app["id"]) for app in applications}
    bindings = [binding for binding in bindings if binding["identifiers"]["target"] in targets]
    for app in applications:
        attached = [b for b in bindings if b["identifiers"]["target"] == Reference("KeyOf", app["id"])]
        assert len(attached) == 2
        assert {b["identifiers"]["order"] for b in attached} == {10, 20}
        assert {b["attrs"]["group"].value for b in attached} == {"homelab-users", "dashboard-clients"}
        results = []
        for binding in attached:
            attrs = binding["attrs"]
            assert attrs["enabled"] is True
            assert attrs["failure_result"] is False
            assert "user" not in attrs and "policy" not in attrs
            member = attrs["group"].value in groups
            results.append(not member if attrs["negate"] else member)
        mode = app["attrs"]["policy_engine_mode"]
        assert mode in {"all", "any"}
        allowed = all(results) if mode == "all" else any(results)
        is_dashboard_app = app["identifiers"]["slug"] == "build-monitor"
        assert allowed == (client_allowed if is_dashboard_app else human_allowed), app["id"]
        provider = providers[app["attrs"]["provider"].value]
        assert app["attrs"]["meta_launch_url"] == provider["attrs"]["external_host"]


def test_existing_build_monitor_identity_is_preserved(blueprint):
    providers = entries_of(blueprint, "authentik_providers_proxy.proxyprovider")
    build = next(p for p in providers
                 if resolve_url(p["attrs"]["external_host"], "example.test") == "https://projectmonitor.example.test")
    assert build["identifiers"] == {"name": "Build Monitor"}
    applications = forward_apps(blueprint)
    assert len(applications) == len(providers)
    assert len({a["identifiers"]["slug"] for a in applications}) == len(applications)
    assert any(a["identifiers"] == {"slug": "build-monitor"} for a in applications)


def test_existing_app_guards_preserve_provider_settings_and_old_bindings(blueprint):
    apps = [a for a in entries_of(blueprint, "authentik_core.application")
            if "provider" not in a["attrs"]]
    assert {a["identifiers"]["pk"].value[1][1] for a in apps} == DASHBOARD_CLIENT_DENY_APPS
    assert len(apps) == len(DASHBOARD_CLIENT_DENY_APPS)
    for app in apps:
        assert set(app["identifiers"]) == {"pk"}
        assert app["identifiers"]["pk"].tag == "Find"  # Missing app must fail, not create one.
        assert app["attrs"] == {"policy_engine_mode": "all"}
        bindings = [b for b in entries_of(blueprint, "authentik_policies.policybinding")
                    if b["identifiers"]["target"] == Reference("KeyOf", app["id"])]
        assert len(bindings) == 1
        guard = bindings[0]
        assert guard["identifiers"]["order"] == 100  # Existing exclusion at 0 remains unmanaged.
        assert guard["attrs"] == {"group": Reference("KeyOf", "dashboard-clients"),
                                  "user": None, "policy": None, "enabled": True,
                                  "negate": True, "failure_result": False}
    assert not any(e.get("state") == "absent" for e in blueprint["entries"])


def test_callback_routes_cover_only_registered_hosts(blueprint):
    compose = yaml.safe_load((APP_ROOT / "docker-compose.yml").read_text())
    labels = dict(label.split("=", 1) for label in compose["services"]["proxy"]["deploy"]["labels"])
    app_prefix = "traefik.http.routers.authentik-outpost"
    rule = labels[app_prefix + ".rule"]
    hosts = re.findall(r"Host\(`([^`]+)`\)", rule)
    expected = {resolve_url(e["attrs"]["external_host"], "${BASE_DOMAIN}").removeprefix("https://")
                for e in entries_of(blueprint, "authentik_providers_proxy.proxyprovider")}
    assert set(hosts) == expected and len(hosts) == len(expected)
    assert rule == "(" + " || ".join(f"Host(`{host}`)" for host in hosts) + ") && PathPrefix(`/outpost.goauthentik.io/`)"
    for prefix in (app_prefix, "traefik.http.routers.authentik-outpost-callback"):
        assert labels[prefix + ".service"] == "authentik-outpost"
        assert int(labels[prefix + ".priority"]) == 200
        assert prefix + ".middlewares" not in labels
    assert labels["traefik.http.routers.authentik-outpost-callback.rule"] == (
        "Host(`auth.${BASE_DOMAIN}`) && PathPrefix(`/outpost.goauthentik.io/`)"
    )


def test_domain_is_required_and_explicitly_forwarded_to_authentik():
    preflight = yaml.safe_load((APP_ROOT / "pre-flight.yml").read_text())
    assert "BASE_DOMAIN" in preflight["validate"]["env"]
    compose = yaml.safe_load((APP_ROOT / "docker-compose.yml").read_text())
    for name in ("server", "worker"):
        service = compose["services"][name]
        assert service["environment"]["BASE_DOMAIN"] == "${BASE_DOMAIN}"
        assert "env_file" not in service  # Do not expose the entire private .env.


def test_blueprint_contains_no_embedded_credentials(blueprint):
    forbidden = {"client_secret", "cookie_secret", "password", "token", "private_key", "users"}

    def check(value):
        if isinstance(value, dict):
            assert not forbidden.intersection(value)
            for child in value.values():
                check(child)
        elif isinstance(value, list):
            for child in value:
                check(child)
        elif isinstance(value, Reference):
            check(value.value)

    check(blueprint)
