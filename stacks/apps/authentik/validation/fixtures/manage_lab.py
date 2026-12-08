"""Executed by `ak shell` ONLY inside the disposable rehearsal server."""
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

assert os.environ.get("AUTHENTIK_REHEARSAL") == "disposable"
assert settings.DATABASES["default"]["NAME"] == "ak_rehearsal"
STATE = Path("/tmp/rehearsal-state.json")
NATIVE_SLUGS = ("grafana", "ldap", "immich", "mealie", "vaultwarden", "forgejo", "kolibri",
                "komga", "freshrss", "librechat", "openwebui", "paperless", "nextcloud")
USER_NAMES = ("human", "display", "both", "outsider", "legacy")


def provider_identity(provider):
    return [provider.pk, provider.client_id, provider.client_secret, provider.cookie_secret]


def native_settings_digest():
    """Include parent/child provider fields and mappings, plus application metadata."""
    provider_ids = Application.objects.filter(slug__in=NATIVE_SLUGS).values_list("provider_id", flat=True)
    pieces = [json.dumps(list(model.objects.filter(pk__in=provider_ids).order_by("pk").values()),
                         default=str, sort_keys=True)
              for model in (Provider, OAuth2Provider, LDAPProvider)]
    mappings = {p.pk: sorted(str(pk) for pk in p.property_mappings.values_list("pk", flat=True))
                for p in Provider.objects.filter(pk__in=provider_ids)}
    pieces.append(json.dumps(mappings, sort_keys=True))
    apps = [{k: v for k, v in app.items() if k != "policy_engine_mode"}
            for app in Application.objects.filter(slug__in=NATIVE_SLUGS).order_by("slug").values()]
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
        name="Rehearsal Proxy", type="proxy", service_connection=None,
        _config={"authentik_host": "https://auth.example.test", "authentik_host_insecure": True,
                 "log_level": "warning", "refresh_interval": "seconds=10"},
    )
    outpost.providers.set([providers[0]])
    users = {}
    for name in USER_NAMES:
        user = User.objects.create_user(
            username=f"rehearsal-{name}", password=os.environ["REHEARSAL_PASSWORD"],
            type=UserTypes.INTERNAL if name == "human" else UserTypes.SERVICE_ACCOUNT,
        )
        token = Token.objects.create(
            identifier=f"rehearsal-{name}", user=user, expiring=False,
            intent=TokenIntents.INTENT_APP_PASSWORD,
        )
        users[name] = {"username": user.username, "password": token.key}
    for slug in NATIVE_SLUGS:
        attrs = {"name": f"Rehearsal {slug}", "authorization_flow": authorization,
                 "invalidation_flow": invalidation}
        if slug == "ldap":
            provider = LDAPProvider.objects.create(**attrs, base_dn="dc=example,dc=test")
        else:
            provider = OAuth2Provider.objects.create(**attrs, redirect_uris=[RedirectURI(
                matching_mode=RedirectURIMatchingMode.STRICT,
                url=f"https://{slug}.example.test/oauth/callback",
            )])
        Application.objects.create(name=f"Rehearsal {slug}", slug=slug, provider=provider,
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
             "native_settings_digest": native_settings_digest(), "legacy_bindings": old_bindings,
             "legacy_user_id": legacy.pk}
    STATE.write_text(json.dumps(state))
    STATE.chmod(0o600)
    return {"users": users, "outpost_token": outpost.token.key,
            "build_client_id": providers[1].client_id}


def verify():
    state = json.loads(STATE.read_text())
    deadline = time.monotonic() + 600
    while True:
        instance = BlueprintInstance.objects.filter(name="Homelab - Forward auth applications").first()
        pending = Task.objects.filter(actor_name__startswith="authentik.blueprints.v1.tasks.").exclude(
            state__in=["done", "rejected"]).exists()
        if instance and instance.status == "successful" and not pending:
            break
        if instance and instance.status == "error" and not pending:
            # Reproduce validation transactionally to obtain the exact model
            # error, even before the asynchronous task has flushed its logs.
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
    users = {name: User.objects.get(username=f"rehearsal-{name}") for name in USER_NAMES}
    human_group = Group.objects.get(name="homelab-users")
    display_group = Group.objects.get(name="dashboard-clients")
    assert not human_group.users.exists() and not display_group.users.exists()
    # Empty new groups must not lift the original exclusion or block existing people.
    empty_group_checks = verify_existing_access(users, enrolled=False)
    assert native_settings_digest() == state["native_settings_digest"]
    users["human"].groups.add(human_group)
    users["display"].groups.add(display_group)
    users["both"].groups.add(human_group, display_group)
    users["legacy"].groups.add(display_group)
    providers = list(ProxyProvider.objects.filter(mode="forward_single").order_by("pk"))
    assert len(providers) == 22
    assert os.environ["BASE_DOMAIN"] == "example.test"
    assert all(p.external_host.startswith("https://") and p.external_host.endswith(".example.test")
               for p in providers), "Native environment resolution produced unexpected provider URLs"
    provider_urls = {p.pk: p.external_host for p in providers}
    assert all(app.meta_launch_url == provider_urls[app.provider_id]
               for app in Application.objects.filter(provider__in=providers)), "Launch URLs differ from provider URLs"
    identities = [provider_identity(p) for p in providers]
    memberships = {name: set(user.groups.values_list("pk", flat=True)) for name, user in users.items()}
    importer = Importer.from_string(Path("/tmp/native-blueprint.yaml").read_text())
    valid, _ = importer.validate()
    assert valid, "Native importer rejected reapplication"
    assert importer.apply(), "Native reapplication failed"
    assert [provider_identity(p) for p in ProxyProvider.objects.filter(mode="forward_single").order_by("pk")] == identities
    for name, user in users.items():
        assert set(user.groups.values_list("pk", flat=True)) == memberships[name]
    assert list(outpost.providers.values_list("pk", flat=True)) == [state["domain_id"]]
    assert native_settings_digest() == state["native_settings_digest"], "Native provider settings changed"
    old_bindings = PolicyBinding.objects.filter(pk__in=state["legacy_bindings"])
    assert old_bindings.count() == 14
    assert all(b.user_id == state["legacy_user_id"] and b.group_id is None and b.policy_id is None
               and b.order == 0 and b.negate and b.enabled and not b.failure_result for b in old_bindings)
    native_checks = verify_existing_access(users, enrolled=True)
    assert PolicyBinding.objects.filter(target__in=Application.objects.filter(
        slug__in=("forward-auth", *NATIVE_SLUGS)), order=100).count() == 14, "Reapplication duplicated guards"
    # !Find must fail if a native application is missing, instead of inventing a placeholder.
    application_count = Application.objects.count()
    invalid_text = Path("/tmp/native-blueprint.yaml").read_text().replace(
        "[slug, grafana]", "[slug, missing-native-app]")
    valid, _ = Importer.from_string(invalid_text).validate()
    assert not valid and Application.objects.count() == application_count
    checks = 0
    for app in Application.objects.filter(provider__in=providers):
        for name, user in users.items():
            actual = allowed(app, user)
            expected = name == "human" or (app.slug == "build-monitor" and name in {"display", "both", "legacy"})
            assert actual == expected, f"Policy mismatch: {app.slug}/{name}"
            checks += 1
    return {"automatic_application": True, "credential_preservation": True,
            "membership_preservation": True, "outpost_unchanged": True, "policy_checks": checks,
            "empty_group_checks": empty_group_checks, "native_policy_checks": native_checks,
            "native_settings_preserved": True, "legacy_exclusions_preserved": True,
            "missing_native_app_rejected": True}


def cutover():
    # This is the disposable outpost only. Replace, never mix, provider modes.
    state = json.loads(STATE.read_text())
    outpost = Outpost.objects.get(pk=state["outpost_id"])
    outpost.providers.set(ProxyProvider.objects.filter(mode="forward_single"))
    outpost.save()
    attached = ProxyProvider.objects.filter(pk__in=outpost.providers.all())
    assert attached.count() == outpost.providers.count()
    assert set(attached.values_list("mode", flat=True)) == {"forward_single"}
    return {"single_app_providers": outpost.providers.count()}


try:
    result = {"seed": seed, "verify": verify, "cutover": cutover}[os.environ["LAB_ACTION"]]()
except Exception as error:
    print(f"RuntimeError: {type(error).__name__}: {error}", flush=True)
    raise
print("REHEARSAL_RESULT=" + json.dumps(result))
