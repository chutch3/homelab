import pytest


@pytest.fixture(scope="module")
def dashboard_access(client):
    return client("dashboard_access")


def test_missing_application_rejects_import(missing_application_validation):
    assert not missing_application_validation["valid"]
    assert not missing_application_validation["placeholder"]


def test_domain_cookie_before_migration(baseline):
    assert baseline["cookies"]
    for cookie in baseline["cookies"]:
        assert cookie["domain"].lstrip(".") == "example.test"
        assert cookie["secure"] and cookie["httponly"]
        assert cookie["path"] == "/" and cookie["samesite"].lower() == "lax"
        assert 86400 <= int(cookie["max-age"]) <= 86401


def test_callback_routes_survive_migration(baseline, client, callback_hosts):
    before = baseline["routes"]
    assert before["hosts"] == {host: {"status": 204, "redirect": False} for host in callback_hosts}
    assert before["unregistered"] == 204
    assert set(before["outside"].values()) == {404}
    assert before["sibling"] == 302
    assert client("callback_routes") == before


def test_import_and_reapplication_preserve_existing_configuration(migration):
    assert len(migration["before"]["legacy_bindings"]) == len(migration["existing"])
    assert migration["imported"]["settings"] == migration["before"]
    assert migration["reapplied"] == migration["imported"]
    assert migration["guards"] == dict.fromkeys(migration["existing"], 1)


def test_existing_apps_exclude_dashboard_clients_and_agents(migration):
    apps = migration["existing"]
    assert migration["groups_empty"]
    unenrolled = [
        "agent",
        "agent-human",
        "agent-tv",
        "display",
        "human",
        "human-tv",
        "outsider",
    ]
    assert migration["initial_access"] == {app: list(unenrolled) for app in apps}
    assert migration["existing_modes"] == dict.fromkeys(apps, "all")
    assert migration["existing_access"] == {app: ["human", "outsider"] for app in apps}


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


def test_dashboard_clients_and_agents_are_limited_to_their_own_apps(migration, application_urls):
    expected = {slug: ["human"] for slug in application_urls}
    expected["build-monitor"] = ["display", "human", "human-tv", "legacy"]
    expected["searxng"] = expected["crawl4ai"] = ["agent", "agent-human", "human"]
    assert migration["access"] == expected


def test_dashboard_credentials_only_work_for_build_monitor(dashboard_access):
    assert dashboard_access["bearer"] == {"status": 200, "reached_backend": True}
    assert dashboard_access["repeat"] == 200
    assert dashboard_access["password"] == 200
    assert dashboard_access["without_token"] == dashboard_access["anonymous"] == 302
    assert_denied(dashboard_access["other"], (302, 401, 403))
    assert_denied(dashboard_access["invalid"], (302, 401, 403))


def test_agent_credentials_only_work_for_search(client):
    access = client("agent_access")
    assert access["search"] == {"status": 200, "reached_backend": True}
    assert access["authorization_at_backend"] == "absent"
    assert_denied(access["build"], (302, 401, 403))
    assert_denied(access["other"], (302, 401, 403))
    assert_denied(access["display"], (302, 401, 403))
    assert_denied(access["anonymous"], (302,))


def test_agent_credentials_reach_crawl_with_the_service_token_not_their_own(client):
    access = client("crawl_access")
    assert access["crawl"] == {"status": 200, "reached_backend": True}
    assert access["authorization_at_backend"] == "Bearer e2e-crawl-token"
    assert access["search"] == {"status": 200, "reached_backend": True}
    assert_denied(access["build"], (302, 401, 403))
    assert_denied(access["display"], (302, 401, 403))
    assert_denied(access["anonymous"], (302,))
    assert_denied(access["forged"], (302,))


def test_unregistered_hosts_reject_all_credentials(dashboard_access):
    responses = dashboard_access["unregistered"]
    denied = (400, 401, 403, 404)
    assert_denied(responses["anonymous"], denied)
    assert_denied(responses["token"], denied)
    assert_denied(responses["password"], denied)


def test_dashboard_session_is_host_scoped(client):
    session = client("dashboard_session")
    assert session["exchange"] == 200
    assert session["sessions"]
    for cookie in session["sessions"]:
        assert cookie == {"secure": True, "host_only": True, "path": "/"}
    assert session["pages"] == {
        path: {"status": 200, "reached_backend": True} for path in ("/", "/dashboard-data")
    }
    assert session["other"] == 302


def test_human_login_and_sso(client):
    login = client("human_login")
    assert login["dashboard"] and login["other"] and login["search"]
    assert login["callback_errors"] == []
    assert {
        "projectmonitor.example.test",
        "archivebox.example.test",
        "search.example.test",
    } <= set(login["domains"])
    assert login["secure"]


def assert_denied(response, statuses):
    assert response["status"] in statuses
    assert not response["reached_backend"]
