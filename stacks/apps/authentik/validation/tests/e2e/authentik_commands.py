"""Executed by `ak shell` ONLY inside the temporary Authentik server."""
import json
import hashlib
import os
from pathlib import Path
import time

from django.conf import settings
from django.test import RequestFactory

from authentik.blueprints.models import BlueprintInstance
from authentik.blueprints.v1.importer import Importer
from authentik.core.models import Application, Group, Provider, Token, TokenIntents, User, UserTypes
from authentik.flows.models import Flow
from authentik.outposts.models import Outpost
from authentik.policies.engine import PolicyEngine
from authentik.policies.models import PolicyBinding
from authentik.providers.ldap.models import LDAPProvider
from authentik.providers.oauth2.models import OAuth2Provider, RedirectURI, RedirectURIMatchingMode
from authentik.providers.proxy.models import ProxyProvider
from authentik.tasks.models import Task, TaskLog

assert os.environ.get("AUTHENTIK_TEST") == "disposable"
assert settings.DATABASES["default"]["NAME"] == "authentik_test"
STATE = Path("/tmp/authentik-test-state.json")
NATIVE_SLUGS = ("grafana", "ldap", "immich", "mealie", "vaultwarden", "forgejo", "kolibri",
                "komga", "freshrss", "librechat", "openwebui", "paperless", "nextcloud")
USER_NAMES = ("human", "display", "both", "outsider", "legacy")


def provider_identity(provider):
    return [provider.pk, provider.client_id, provider.client_secret, provider.cookie_secret]


def existing_settings_digest():
    slugs = ("forward-auth", *NATIVE_SLUGS)
    provider_ids = Application.objects.filter(slug__in=slugs).values_list("provider_id", flat=True)
    pieces = [json.dumps(list(model.objects.filter(pk__in=provider_ids).order_by("pk").values()),
                         default=str, sort_keys=True)
              for model in (Provider, ProxyProvider, OAuth2Provider, LDAPProvider)]
    mappings = {p.pk: sorted(str(pk) for pk in p.property_mappings.values_list("pk", flat=True))
                for p in Provider.objects.filter(pk__in=provider_ids)}
    pieces.append(json.dumps(mappings, sort_keys=True))
    apps = [{k: v for k, v in app.items() if k != "policy_engine_mode"}
            for app in Application.objects.filter(slug__in=slugs).order_by("slug").values()]
    pieces.append(json.dumps(apps, default=str, sort_keys=True))
    return hashlib.sha256("\n".join(pieces).encode()).hexdigest()


def allowed(app, user):
    request = RequestFactory().get("/")
    request.user = user
    engine = PolicyEngine(app, user, request)
    engine.use_cache = False
    return engine.build().result.passing


def verify_existing_access(users, enrolled):
    checks = 0
    for app in Application.objects.filter(slug__in=("forward-auth", *NATIVE_SLUGS)):
        assert app.policy_engine_mode == "all"
        for name, user in users.items():
            expected = name not in ({"display", "both", "legacy"} if enrolled else {"legacy"})
            assert allowed(app, user) == expected, f"Existing-app access mismatch: {app.slug}/{name}/{enrolled}"
            checks += 1
    assert checks == 14 * len(users)
    return checks


def seed():
    deadline = time.monotonic() + 180
    required_flows = ["default-provider-invalidation-flow",
                      "default-provider-authorization-implicit-consent", "default-authentication-flow"]
    while Flow.objects.filter(slug__in=required_flows).count() != len(required_flows):
        assert time.monotonic() < deadline, "Default flows did not become ready"
        time.sleep(2)
    authorization = Flow.objects.get(slug="default-provider-authorization-implicit-consent")
    invalidation = Flow.objects.get(slug="default-provider-invalidation-flow")
    assert not Application.objects.filter(slug="build-monitor").exists()
    providers = []
    for name, slug, host, mode, domain in [
        ("Forward Auth", "forward-auth", "auth", "forward_domain", "example.test"),
        ("Build Monitor", "build-monitor", "projectmonitor", "forward_single", ""),
    ]:
        provider = ProxyProvider.objects.create(
            name=name, external_host=f"https://{host}.example.test", mode=mode,
            cookie_domain=domain, authorization_flow=authorization,
            invalidation_flow=invalidation, access_token_validity="hours=24",
        )
        provider.set_oauth_defaults()
        provider.save()
        Application.objects.create(name=name, slug=slug, provider=provider)
        providers.append(provider)
    outpost = Outpost.objects.create(
        name="Test Proxy", type="proxy", service_connection=None,
        _config={"authentik_host": "https://auth.example.test", "authentik_host_insecure": True,
                 "log_level": "warning", "refresh_interval": "seconds=10"},
    )
    outpost.providers.set([providers[0]])
    users = {}
    for name in USER_NAMES:
        user = User.objects.create_user(
            username=f"test-{name}", password=os.environ["TEST_PASSWORD"],
            type=UserTypes.INTERNAL if name == "human" else UserTypes.SERVICE_ACCOUNT,
        )
        token = Token.objects.create(
            identifier=f"test-{name}", user=user, expiring=False,
            intent=TokenIntents.INTENT_APP_PASSWORD,
        )
        users[name] = {"username": user.username, "password": token.key}
    for slug in NATIVE_SLUGS:
        attrs = {"name": f"Test {slug}", "authorization_flow": authorization,
                 "invalidation_flow": invalidation}
        if slug == "ldap":
            provider = LDAPProvider.objects.create(**attrs, base_dn="dc=example,dc=test")
        else:
            provider = OAuth2Provider.objects.create(**attrs, redirect_uris=[RedirectURI(
                matching_mode=RedirectURIMatchingMode.STRICT,
                url=f"https://{slug}.example.test/oauth/callback",
            )])
        Application.objects.create(name=f"Test {slug}", slug=slug, provider=provider,
                                   policy_engine_mode="any", group="Existing native apps",
                                   meta_launch_url=f"https://{slug}.example.test", meta_description="Preserve me")
    # Reproduce production's original user-specific exclusion on ANY-mode apps.
    legacy = User.objects.get(username=users["legacy"]["username"])
    old_bindings = []
    for app in Application.objects.filter(slug__in=("forward-auth", *NATIVE_SLUGS)):
        binding = PolicyBinding.objects.create(target=app, user=legacy, order=0,
                                               enabled=True, negate=True, failure_result=False)
        old_bindings.append(str(binding.pk))
    state = {"build_identity": provider_identity(providers[1]),
             "domain_id": providers[0].pk, "outpost_id": str(outpost.pk),
             "existing_settings_digest": existing_settings_digest(), "legacy_bindings": old_bindings,
             "legacy_user_id": legacy.pk}
    STATE.write_text(json.dumps(state))
    STATE.chmod(0o600)
    return {"users": users, "outpost_token": outpost.token.key,
            "build_client_id": providers[1].client_id}


def verify_blueprint_and_reapplication():
    state = json.loads(STATE.read_text())
    deadline = time.monotonic() + 600
    while True:
        instance = BlueprintInstance.objects.filter(name="Homelab - Forward auth applications").first()
        pending = Task.objects.filter(actor_name__startswith="authentik.blueprints.v1.tasks.").exclude(
            state__in=["done", "rejected"]).exists()
        if instance and instance.status == "successful" and not pending:
            break
        if instance and instance.status == "error" and not pending:
            # Re-run validation because asynchronous task logs may not be flushed yet.
            Importer.from_string(Path("/tmp/native-blueprint.yaml").read_text()).validate(
                raise_validation_errors=True)
            time.sleep(2)
            messages = list(TaskLog.objects.filter(task__rel_obj_id=str(instance.pk),
                                                   log_level__in=["warning", "error"])
                            .values_list("event", flat=True))
            for task in Task.objects.filter(rel_obj_id=str(instance.pk)):
                messages.extend(str(log.get("event", "")) for log in task._messages
                                if log.get("log_level") in {"warning", "error"})
            raise AssertionError("Blueprint discovery/application failed: " + " | ".join(messages))
        assert time.monotonic() < deadline, "Blueprint was not automatically applied"
        time.sleep(2)
    build = ProxyProvider.objects.get(name="Build Monitor")
    assert provider_identity(build) == state["build_identity"], "Existing credentials changed"
    outpost = Outpost.objects.get(pk=state["outpost_id"])
    assert list(outpost.providers.values_list("pk", flat=True)) == [state["domain_id"]]
    users = {name: User.objects.get(username=f"test-{name}") for name in USER_NAMES}
    human_group = Group.objects.get(name="homelab-users")
    display_group = Group.objects.get(name="dashboard-clients")
    assert not human_group.users.exists() and not display_group.users.exists()
    empty_group_checks = verify_existing_access(users, enrolled=False)
    assert existing_settings_digest() == state["existing_settings_digest"], "Existing application/provider settings changed"
    users["human"].groups.add(human_group)
    users["display"].groups.add(display_group)
    users["both"].groups.add(human_group, display_group)
    users["legacy"].groups.add(display_group)
    providers = list(ProxyProvider.objects.exclude(pk=state["domain_id"]).order_by("pk"))
    assert len(providers) == 22
    identities = [provider_identity(p) for p in providers]
    memberships = {name: set(user.groups.values_list("pk", flat=True)) for name, user in users.items()}
    importer = Importer.from_string(Path("/tmp/native-blueprint.yaml").read_text())
    valid, _ = importer.validate()
    assert valid, "Native importer rejected reapplication"
    assert importer.apply(), "Native reapplication failed"
    providers = list(ProxyProvider.objects.exclude(pk=state["domain_id"]).order_by("pk"))
    assert [provider_identity(p) for p in providers] == identities
    assert os.environ["BASE_DOMAIN"] == "example.test"
    for provider in providers:
        assert provider.mode == "forward_single", provider.name
        assert provider.cookie_domain == "", provider.name
        assert provider.access_token_validity == "hours=24", provider.name
        assert provider.skip_path_regex == "", provider.name
        assert provider.external_host.startswith("https://") and provider.external_host.endswith(".example.test"), provider.name
    provider_urls = {p.pk: p.external_host for p in providers}
    assert len(set(provider_urls.values())) == len(providers), "Provider URLs are not unique"
    applications = list(Application.objects.filter(provider__in=providers))
    assert sorted(app.provider_id for app in applications) == sorted(provider_urls), "Each provider needs one application"
    for app in applications:
        assert app.meta_launch_url == provider_urls[app.provider_id], app.slug
    for name, user in users.items():
        assert set(user.groups.values_list("pk", flat=True)) == memberships[name]
    assert list(outpost.providers.values_list("pk", flat=True)) == [state["domain_id"]]
    assert existing_settings_digest() == state["existing_settings_digest"], "Existing application/provider settings changed"
    old_bindings = PolicyBinding.objects.filter(pk__in=state["legacy_bindings"])
    assert old_bindings.count() == 14
    assert all(b.user_id == state["legacy_user_id"] and b.group_id is None and b.policy_id is None
               and b.order == 0 and b.negate and b.enabled and not b.failure_result for b in old_bindings)
    native_checks = verify_existing_access(users, enrolled=True)
    assert PolicyBinding.objects.filter(target__in=Application.objects.filter(
        slug__in=("forward-auth", *NATIVE_SLUGS)), order=100).count() == 14, "Reapplication duplicated guards"
    application_count = Application.objects.count()
    invalid_text = Path("/tmp/native-blueprint.yaml").read_text().replace(
        "[slug, grafana]", "[slug, missing-native-app]")
    valid, _ = Importer.from_string(invalid_text).validate()
    assert not valid and Application.objects.count() == application_count
    checks = 0
    for app in applications:
        for name, user in users.items():
            actual = allowed(app, user)
            expected = name == "human" or (app.slug == "build-monitor" and name in {"display", "both", "legacy"})
            assert actual == expected, f"Policy mismatch: {app.slug}/{name}"
            checks += 1
    assert checks == 110
    assert empty_group_checks == 70
    assert native_checks == 70


def switch_to_single_app_providers():
    # Mixing provider modes can contaminate the outpost's session-cookie settings.
    state = json.loads(STATE.read_text())
    outpost = Outpost.objects.get(pk=state["outpost_id"])
    outpost.providers.set(ProxyProvider.objects.filter(mode="forward_single"))
    outpost.save()
    attached = ProxyProvider.objects.filter(pk__in=outpost.providers.all())
    assert attached.count() == outpost.providers.count()
    assert set(attached.values_list("mode", flat=True)) == {"forward_single"}
    assert outpost.providers.count() == 22


try:
    command = os.environ["TEST_COMMAND"]
    result = {
        "seed": seed,
        "verify_blueprint_and_reapplication": verify_blueprint_and_reapplication,
        "switch_to_single_app_providers": switch_to_single_app_providers,
    }[command]()
    if command == "seed":
        print("AUTHENTIK_CONFIG=" + json.dumps(result))
except Exception as error:
    print(f"RuntimeError: {type(error).__name__}: {error}", flush=True)
    raise
