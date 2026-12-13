import pytest


@pytest.fixture(scope="module")
def dashboard_access(client):
    return client("dashboard_access")


def test_domain_cookie_before_migration(baseline):
    assert baseline["cookies"]
    for cookie in baseline["cookies"]:
        assert cookie["domain"].lstrip(".") == "example.test"
        assert cookie["secure"] and cookie["httponly"]
        assert cookie["path"] == "/" and cookie["samesite"].lower() == "lax"
        assert 86400 <= int(cookie["max-age"]) <= 86401


def test_callbacks_before_migration(baseline, callback_hosts):
    assert_callback_routes(baseline["routes"], callback_hosts)


def test_import_preserves_credentials_settings_and_existing_exclusions(migration):
    assert len(migration["before"]["legacy_bindings"]) == len(migration["existing"])
    assert migration["imported"]["settings"] == migration["before"]


def test_reapplication_preserves_credentials_memberships_and_bindings(migration):
    assert migration["reapplied"] == migration["imported"]
    assert migration["guards"] == dict.fromkeys(migration["existing"], 1)


def test_missing_application_rejects_import(migration):
    assert migration["missing_rejected"]


def test_existing_access_before_enrollment(migration):
    assert migration["groups_empty"]
    assert migration["initial_access"] == {
        slug: ["both", "display", "human", "outsider"] for slug in migration["existing"]
    }


def test_existing_access_after_enrollment(migration):
    assert migration["existing_modes"] == dict.fromkeys(migration["existing"], "all")
    assert migration["existing_access"] == {
        slug: ["human", "outsider"] for slug in migration["existing"]
    }


def test_outpost_uses_only_registered_single_app_providers(migration, application_urls):
    providers = migration["providers"]
    urls = {p["pk"]: p["external_host"] for p in providers}
    assert sorted(urls.values()) == sorted(application_urls.values())
    assert len(set(urls.values())) == len(urls)
    assert sorted(migration["attached"]) == sorted(urls)
    assert sorted(app["provider_id"] for app in migration["apps"]) == sorted(urls)
    for app in migration["apps"]:
        assert app["meta_launch_url"] == urls[app["provider_id"]] == application_urls[app["slug"]]
    for provider in providers:
        assert provider["mode"] == "forward_single", provider["external_host"]
        assert provider["cookie_domain"] == ""
        assert provider["access_token_validity"] == "hours=24"
        assert provider["skip_path_regex"] == ""


def test_only_build_monitor_accepts_dashboard_clients(migration, application_urls):
    expected = {slug: ["human"] for slug in application_urls}
    expected["build-monitor"] = ["both", "display", "human", "legacy"]
    assert migration["access"] == expected


def test_callbacks_after_migration(client, callback_hosts):
    assert_callback_routes(client("callback_routes"), callback_hosts)


def test_dashboard_credentials_are_required_on_each_request(dashboard_access):
    assert dashboard_access["bearer"] == {"status": 200, "reached_backend": True}
    assert dashboard_access["repeat"] == 200
    assert dashboard_access["password"] == 200
    assert dashboard_access["without_token"] == dashboard_access["anonymous"] == 302


@pytest.mark.parametrize("request_type", ["other", "invalid"])
def test_other_apps_and_invalid_tokens_are_denied(dashboard_access, request_type):
    response = dashboard_access[request_type]
    assert response["status"] in (302, 401, 403)
    assert not response["reached_backend"]


@pytest.mark.parametrize("credential", ["anonymous", "token", "password"])
def test_unregistered_hosts_are_denied(dashboard_access, credential):
    response = dashboard_access["unregistered"][credential]
    assert response["status"] in (400, 401, 403, 404)
    assert not response["reached_backend"]


def test_dashboard_session_is_host_scoped(client):
    session = client("dashboard_session")
    assert session["exchange"] == 200
    assert session["sessions"]
    for cookie in session["sessions"]:
        assert cookie == {"secure": True, "host_only": True, "path": "/"}
    assert session["pages"] == dict.fromkeys(("/", "/dashboard-data"), {"status": 200, "reached_backend": True})
    assert session["other"] == 302


def test_human_login_and_sso(client):
    login = client("human_login")
    assert login["dashboard"] and login["other"]
    assert login["callback_errors"] == []
    assert {"projectmonitor.example.test", "archivebox.example.test"} <= set(login["domains"])
    assert login["secure"]


def assert_callback_routes(routes, hosts):
    assert routes["hosts"] == dict.fromkeys(hosts, {"status": 204, "redirect": False})
    assert routes["unregistered"] == 204
    assert set(routes["outside"].values()) == {404}
    assert routes["sibling"] == 302
