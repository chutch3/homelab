from pathlib import Path
import re
import subprocess

import pytest
import yaml

from blueprint_data import load_blueprint, resolve_url


APP_ROOT = Path(__file__).resolve().parents[3]
ROOT = APP_ROOT.parents[2]
CALLBACK_ROUTERS = ("authentik-outpost", "authentik-outpost-callback")


@pytest.fixture(scope="module")
def provider_hosts():
    blueprint = load_blueprint((APP_ROOT / "blueprints/forward-auth-applications.yaml").read_text())
    providers = [entry for entry in blueprint["entries"]
                 if entry["model"] == "authentik_providers_proxy.proxyprovider"]
    return {resolve_url(provider["attrs"]["external_host"], "${BASE_DOMAIN}").removeprefix("https://")
            for provider in providers}


@pytest.fixture(scope="module")
def authentik_compose():
    return yaml.safe_load((APP_ROOT / "docker-compose.yml").read_text())


@pytest.fixture(scope="module")
def callback_labels(authentik_compose):
    return labels_for(authentik_compose["services"]["proxy"])


@pytest.fixture(scope="module")
def protected_hosts():
    paths = subprocess.check_output(
        ["git", "ls-files", "stacks/**/docker-compose.yml"], cwd=ROOT, text=True
    ).splitlines()
    hosts = set()
    for path in paths:
        compose = yaml.safe_load((ROOT / path).read_text())
        for service in compose.get("services", {}).values():
            labels = labels_for(service)
            for key, value in labels.items():
                if key.endswith(".middlewares") and "authentik@swarm" in value.split(","):
                    rule = labels[key.rsplit(".", 1)[0] + ".rule"]
                    matched = hosts_in(rule)
                    assert matched, f"Review hostname matching for {path}: {rule}"
                    hosts.update(matched)
    return hosts


def test_providers_cover_tracked_forward_auth_routes(provider_hosts, protected_hosts):
    assert provider_hosts == protected_hosts


def test_callback_hosts_match_registered_applications(callback_labels, provider_hosts):
    rule = callback_labels["traefik.http.routers.authentik-outpost.rule"]
    assert set(hosts_in(rule)) == provider_hosts


def test_callback_hosts_are_unique(callback_labels):
    rule = callback_labels["traefik.http.routers.authentik-outpost.rule"]
    hosts = hosts_in(rule)
    assert len(hosts) == len(set(hosts))


def test_auth_callback_host_is_registered(callback_labels):
    rule = callback_labels["traefik.http.routers.authentik-outpost-callback.rule"]
    assert hosts_in(rule) == ["auth.${BASE_DOMAIN}"]


@pytest.mark.parametrize("router", CALLBACK_ROUTERS)
def test_callback_routes_are_scoped_to_outpost_paths(callback_labels, router):
    rule = callback_labels[f"traefik.http.routers.{router}.rule"]
    prefixes = re.findall(r"PathPrefix\(`([^`]+)`\)", rule)
    assert prefixes == ["/outpost.goauthentik.io/"]


@pytest.mark.parametrize("router", CALLBACK_ROUTERS)
def test_callback_routes_use_the_outpost_service(callback_labels, router):
    assert callback_labels[f"traefik.http.routers.{router}.service"] == "authentik-outpost"


@pytest.mark.parametrize("router", CALLBACK_ROUTERS)
def test_callback_routes_take_priority(callback_labels, router):
    assert int(callback_labels[f"traefik.http.routers.{router}.priority"]) == 200


@pytest.mark.parametrize("router", CALLBACK_ROUTERS)
def test_callback_routes_do_not_reenter_authentication(callback_labels, router):
    assert f"traefik.http.routers.{router}.middlewares" not in callback_labels


def test_domain_is_required_by_preflight():
    preflight = yaml.safe_load((APP_ROOT / "pre-flight.yml").read_text())
    assert "BASE_DOMAIN" in preflight["validate"]["env"]


@pytest.mark.parametrize("service", ["server", "worker"])
def test_authentik_receives_the_blueprint_domain(authentik_compose, service):
    assert authentik_compose["services"][service]["environment"]["BASE_DOMAIN"] == "${BASE_DOMAIN}"


@pytest.mark.parametrize("service", ["server", "worker"])
def test_authentik_does_not_receive_the_whole_env_file(authentik_compose, service):
    assert "env_file" not in authentik_compose["services"][service]


def labels_for(service):
    labels = service.get("deploy", {}).get("labels", {})
    if isinstance(labels, list):
        return dict(label.split("=", 1) for label in labels if "=" in label)
    return labels


def hosts_in(rule):
    return re.findall(r"Host\(`([^`]+)`\)", rule)
