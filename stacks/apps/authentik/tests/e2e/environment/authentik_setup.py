"""Executed by `ak shell` ONLY inside the temporary Authentik server."""

import hashlib
import json
import os
import time
from pathlib import Path

from authentik.blueprints.models import BlueprintInstance
from authentik.blueprints.v1.importer import Importer
from authentik.core.models import (
    Application,
    Group,
    Provider,
    Token,
    TokenIntents,
    User,
    UserTypes,
)
from authentik.flows.models import Flow
from authentik.outposts.models import Outpost
from authentik.policies.engine import PolicyEngine
from authentik.policies.models import PolicyBinding
from authentik.providers.ldap.models import LDAPProvider
from authentik.providers.oauth2.models import (
    OAuth2Provider,
    RedirectURI,
    RedirectURIMatchingMode,
)
from authentik.providers.proxy.models import ProxyProvider
from authentik.tasks.models import Task
from django.conf import settings
from django.db import transaction
from django.test import RequestFactory

assert os.environ.get("AUTHENTIK_TEST") == "disposable"
assert settings.DATABASES["default"]["NAME"] == "authentik_test"
NATIVE_SLUGS = (
    "grafana",
    "ldap",
    "immich",
    "mealie",
    "vaultwarden",
    "forgejo",
    "kolibri",
    "komga",
    "freshrss",
    "librechat",
    "openwebui",
    "paperless",
    "nextcloud",
)
EXISTING = ("forward-auth", *NATIVE_SLUGS)
USER_NAMES = (
    "human",
    "display",
    "human-tv",
    "outsider",
    "legacy",
    "agent",
    "agent-human",
    "agent-tv",
)


def seed():
    deadline = time.monotonic() + 180
    required_flows = [
        "default-provider-invalidation-flow",
        "default-provider-authorization-implicit-consent",
        "default-authentication-flow",
    ]
    while Flow.objects.filter(slug__in=required_flows).count() != len(required_flows):
        assert time.monotonic() < deadline, "Default flows did not become ready"
        time.sleep(2)
    authorization = Flow.objects.get(slug="default-provider-authorization-implicit-consent")
    invalidation = Flow.objects.get(slug="default-provider-invalidation-flow")
    assert not Application.objects.filter(slug="build-monitor").exists()
    providers = {}
    for name, slug, host, mode, domain in [
        ("Forward Auth", "forward-auth", "auth", "forward_domain", "example.test"),
        ("Build Monitor", "build-monitor", "projectmonitor", "forward_single", ""),
        ("Homelab - SearXNG", "searxng", "search", "forward_single", ""),
    ]:
        provider = ProxyProvider.objects.create(
            name=name,
            external_host=f"https://{host}.example.test",
            mode=mode,
            cookie_domain=domain,
            authorization_flow=authorization,
            invalidation_flow=invalidation,
            access_token_validity="hours=24",
        )
        provider.set_oauth_defaults()
        provider.save()
        Application.objects.create(name=name, slug=slug, provider=provider)
        providers[slug] = provider
    outpost = Outpost.objects.create(
        name="Test Proxy",
        type="proxy",
        service_connection=None,
        _config={
            "authentik_host": "https://auth.example.test",
            "authentik_host_insecure": True,
            "log_level": "warning",
            "refresh_interval": "seconds=10",
        },
    )
    outpost.providers.set([providers["forward-auth"]])
    users = {}
    for name in USER_NAMES:
        user = User.objects.create_user(
            username=f"test-{name}",
            password=os.environ["TEST_PASSWORD"],
            type=UserTypes.INTERNAL if name == "human" else UserTypes.SERVICE_ACCOUNT,
        )
        users[name] = user
    credentials = {}
    for name, slug in [("display", "build-monitor"), ("agent", "searxng")]:
        token = Token.objects.create(
            identifier=f"test-{name}",
            user=users[name],
            expiring=False,
            intent=TokenIntents.INTENT_APP_PASSWORD,
        )
        credentials[name] = {
            "username": users[name].username,
            "password": token.key,
            "client_id": providers[slug].client_id,
        }
    for slug in NATIVE_SLUGS:
        attrs = {
            "name": f"Test {slug}",
            "authorization_flow": authorization,
            "invalidation_flow": invalidation,
        }
        if slug == "ldap":
            provider = LDAPProvider.objects.create(**attrs, base_dn="dc=example,dc=test")
        else:
            provider = OAuth2Provider.objects.create(
                **attrs,
                redirect_uris=[
                    RedirectURI(
                        matching_mode=RedirectURIMatchingMode.STRICT,
                        url=f"https://{slug}.example.test/oauth/callback",
                    )
                ],
            )
        Application.objects.create(
            name=f"Test {slug}",
            slug=slug,
            provider=provider,
            policy_engine_mode="any",
            group="Existing native apps",
            meta_launch_url=f"https://{slug}.example.test",
            meta_description="Preserve me",
        )
    for app in Application.objects.filter(slug__in=EXISTING):
        PolicyBinding.objects.create(
            target=app,
            user=users["legacy"],
            order=0,
            enabled=True,
            negate=True,
            failure_result=False,
        )
    seed_previous_bindings()
    return {
        "outpost_token": outpost.token.key,
        "client": {"human": users["human"].username, **credentials},
        "existing": list(EXISTING),
        "before": preserved_settings(),
    }


def seed_previous_bindings():
    humans = Group.objects.create(name="homelab-users")
    displays = Group.objects.create(name="dashboard-clients")
    search = Application.objects.get(slug="searxng")
    build = Application.objects.get(slug="build-monitor")
    grafana = Application.objects.get(slug="grafana")
    PolicyBinding.objects.create(target=search, group=humans, order=10)
    PolicyBinding.objects.create(target=build, group=displays, order=20)
    PolicyBinding.objects.create(target=grafana, group=displays, order=100, negate=True)


def migrate():
    wait_for_import()
    users = {name: User.objects.get(username=f"test-{name}") for name in USER_NAMES}
    existing = Application.objects.filter(slug__in=EXISTING)
    human_group = Group.objects.get(name="homelab-users")
    display_group = Group.objects.get(name="dashboard-clients")
    agent_group = Group.objects.get(name="ai-agents")
    result = {
        "groups_empty": not any(
            group.users.exists() for group in (human_group, display_group, agent_group)
        ),
        "initial_access": access(existing, users),
    }
    users["human"].groups.add(human_group)
    users["display"].groups.add(display_group)
    users["human-tv"].groups.add(human_group, display_group)
    users["legacy"].groups.add(display_group)
    users["agent"].groups.add(agent_group)
    users["agent-human"].groups.add(agent_group, human_group)
    users["agent-tv"].groups.add(agent_group, display_group)
    result["imported"] = snapshot(users)
    text = Path("/tmp/native-blueprint.yaml").read_text()
    importer = Importer.from_string(text)
    importer.validate(raise_validation_errors=True)
    if not importer.apply():
        raise AssertionError("Blueprint reapplication failed")
    result["reapplied"] = snapshot(users)

    domain = ProxyProvider.objects.get(name="Forward Auth", mode="forward_domain")
    providers = ProxyProvider.objects.exclude(pk=domain.pk)
    apps = Application.objects.filter(provider__in=providers)
    result["providers"] = list(
        providers.values(
            "pk",
            "external_host",
            "mode",
            "cookie_domain",
            "access_token_validity",
            "skip_path_regex",
        )
    )
    result["apps"] = list(apps.values("slug", "provider_id", "meta_launch_url"))
    result["access"] = access(apps, users)
    result["existing_access"] = access(existing, users)
    result["existing_modes"] = dict(existing.values_list("slug", "policy_engine_mode"))
    result["guards"] = {
        app.slug: PolicyBinding.objects.filter(target=app, order=100).count() for app in existing
    }

    outpost = Outpost.objects.get(name="Test Proxy")
    assert list(outpost.providers.values_list("pk", flat=True)) == [domain.pk], (
        "Domain assignment changed"
    )
    assert providers.exists() and not providers.exclude(mode="forward_single").exists(), (
        "Unsafe provider mix"
    )
    outpost.providers.set(providers)
    outpost.save()
    result["attached"] = list(outpost.providers.values_list("pk", flat=True))
    # note: Created by the blueprint, so its credentials only exist after the import.
    result["crawl_client_id"] = ProxyProvider.objects.get(application__slug="crawl4ai").client_id
    return result


def validate_missing_application():
    text = Path("/tmp/native-blueprint.yaml").read_text()
    with transaction.atomic():
        grafana = Application.objects.get(slug="grafana")
        Application.objects.filter(pk=grafana.pk).update(slug="hidden-grafana")
        valid, _ = Importer.from_string(text).validate()
        placeholder = Application.objects.filter(slug="grafana").exists()
        transaction.set_rollback(True)
    Importer.from_string(text).validate(raise_validation_errors=True)
    return {"valid": valid, "placeholder": placeholder}


def wait_for_import():
    deadline = time.monotonic() + 600
    while True:
        instance = BlueprintInstance.objects.filter(
            name="Homelab - Forward auth applications"
        ).first()
        pending = (
            Task.objects.filter(actor_name__startswith="authentik.blueprints.v1.tasks.")
            .exclude(state__in=["done", "rejected"])
            .exists()
        )
        if instance and instance.status == "successful" and not pending:
            break
        if instance and instance.status == "error" and not pending:
            Importer.from_string(Path("/tmp/native-blueprint.yaml").read_text()).validate(
                raise_validation_errors=True
            )
            raise AssertionError("Blueprint import failed in the worker")
        assert time.monotonic() < deadline, "Blueprint was not automatically applied"
        time.sleep(2)


def snapshot(users):
    providers = ProxyProvider.objects.exclude(mode="forward_domain").order_by("pk")
    return {
        "credentials": [provider_identity(p) for p in providers],
        "memberships": {
            name: sorted(str(pk) for pk in user.groups.values_list("pk", flat=True))
            for name, user in users.items()
        },
        "settings": preserved_settings(),
    }


def preserved_settings():
    return {
        "build_identity": provider_identity(ProxyProvider.objects.get(name="Build Monitor")),
        "search_identity": provider_identity(ProxyProvider.objects.get(name="Homelab - SearXNG")),
        "native_settings": existing_settings_digest(),
        "legacy_bindings": legacy_bindings(),
        "outpost": list(
            Outpost.objects.get(name="Test Proxy").providers.values_list("pk", flat=True)
        ),
    }


def provider_identity(provider):
    values = [
        provider.pk,
        provider.client_id,
        provider.client_secret,
        provider.cookie_secret,
    ]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def existing_settings_digest():
    provider_ids = Application.objects.filter(slug__in=EXISTING).values_list(
        "provider_id", flat=True
    )
    pieces = [
        json.dumps(
            list(model.objects.filter(pk__in=provider_ids).order_by("pk").values()),
            default=str,
            sort_keys=True,
        )
        for model in (Provider, ProxyProvider, OAuth2Provider, LDAPProvider)
    ]
    mappings = {
        p.pk: sorted(str(pk) for pk in p.property_mappings.values_list("pk", flat=True))
        for p in Provider.objects.filter(pk__in=provider_ids)
    }
    pieces.append(json.dumps(mappings, sort_keys=True))
    apps = [
        {k: v for k, v in app.items() if k != "policy_engine_mode"}
        for app in Application.objects.filter(slug__in=EXISTING).order_by("slug").values()
    ]
    pieces.append(json.dumps(apps, default=str, sort_keys=True))
    return hashlib.sha256("\n".join(pieces).encode()).hexdigest()


def legacy_bindings():
    bindings = PolicyBinding.objects.filter(
        target__in=Application.objects.filter(slug__in=EXISTING),
        order=0,
        user__username="test-legacy",
        group=None,
        policy=None,
        enabled=True,
        negate=True,
        failure_result=False,
    )
    return sorted(str(pk) for pk in bindings.values_list("pk", flat=True))


def access(apps, users):
    return {
        app.slug: sorted(name for name, user in users.items() if allowed(app, user)) for app in apps
    }


def allowed(app, user):
    request = RequestFactory().get("/")
    request.user = user
    engine = PolicyEngine(app, user, request)
    engine.use_cache = False
    return engine.build().result.passing
