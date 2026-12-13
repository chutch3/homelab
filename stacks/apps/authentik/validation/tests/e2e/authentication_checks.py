"""Runs inside the isolated browser container; never on the host network."""
import http.cookiejar
from http.cookies import SimpleCookie
import json
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request


CONFIG = json.loads(Path("/tmp/client-config.json").read_text())
TLS = ssl.create_default_context(cafile="/tmp/test.crt")
BUILD = "https://projectmonitor.example.test"
OTHER = "https://archivebox.example.test"
AUTH = "https://auth.example.test"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def opener(jar=None):
    handlers = [urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=TLS), NoRedirect()]
    if jar is not None:
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    return urllib.request.build_opener(*handlers)


def fetch(client, url, data=None, headers=None):
    try:
        return client.open(urllib.request.Request(url, data=data, headers=headers or {}), timeout=20)
    except urllib.error.HTTPError as response:
        return response


def check_domain_cookie_baseline():
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            response = fetch(opener(), BUILD)
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2)
            continue
        cookies = response.headers.get_all("Set-Cookie", [])
        if response.status == 302 and any("Domain=example.test" in cookie for cookie in cookies):
            parsed = SimpleCookie()
            for cookie in cookies:
                parsed.load(cookie)
            sessions = [value for name, value in parsed.items() if name.startswith("authentik_proxy_")]
            assert sessions and all(value["path"] == "/" and value["secure"] and value["httponly"]
                                    and value["samesite"].lower() == "lax"
                                    and 86400 <= int(value["max-age"]) <= 86401 for value in sessions)
            return
        time.sleep(2)
    raise AssertionError("Domain-provider baseline did not become ready")


def check_callback_routes():
    for host in CONFIG["callback_hosts"]:
        response = fetch(opener(), f"https://{host}/outpost.goauthentik.io/ping")
        assert response.status == 204, f"Callback route for {host}: HTTP {response.status}"
        assert not response.headers.get("Location"), "Callback route re-entered forward authentication"
    response = fetch(opener(), AUTH + "/outpost.goauthentik.io/ping",
                     headers={"Host": "unregistered.example.test"})
    assert response.status == 204, "A new subdomain needs no callback-router edit"
    # Keep TLS valid while testing Host headers outside the allowed domain.
    for host in ("example.test", "nested.app.example.test", "unrelated.invalid",
                 "archivebox.example.test.attacker.invalid", "archivebox.exampleXtest"):
        response = fetch(opener(), AUTH + "/outpost.goauthentik.io/ping", headers={"Host": host})
        assert response.status == 404, f"Callback route accepted {host}: HTTP {response.status}"
    response = fetch(opener(), BUILD + "/outpost.goauthentik.io-application/ping")
    assert response.status == 302, "Callback path prefix swallowed an application path"
    assert len(CONFIG["callback_hosts"]) == 23


def dashboard_token(credential):
    token_response = fetch(opener(), AUTH + "/application/o/token/", data=urllib.parse.urlencode({
        "grant_type": "client_credentials", "client_id": CONFIG["build_client_id"],
        "username": credential["username"], "password": credential["password"],
        "scope": "openid profile email ak_proxy",
    }).encode())
    assert token_response.status == 200, f"Credential exchange: HTTP {token_response.status}"
    return json.load(token_response)["access_token"]


def check_dashboard_access():
    client = opener(http.cookiejar.CookieJar())
    credential = CONFIG["users"]["display"]
    access_token = dashboard_token(credential)
    deadline = time.monotonic() + 150
    while True:
        try:
            response = fetch(client, BUILD, headers={"Authorization": f"Bearer {access_token}"})
            if response.status == 200:
                break
        except (urllib.error.URLError, TimeoutError):
            pass
        assert time.monotonic() < deadline, "Dashboard access did not become ready after outpost restart"
        time.sleep(2)
    assert b"authenticated-test-backend" in response.read()
    repeated = fetch(client, BUILD + "/dashboard-data", headers={"Authorization": f"Bearer {access_token}"})
    assert repeated.status == 200, "Repeated bearer authentication failed"
    assert fetch(client, BUILD).status == 302, "A request without credentials was unexpectedly allowed"
    check_dashboard_session(dashboard_token(credential))
    import base64
    basic = base64.b64encode(f"{credential['username']}:{credential['password']}".encode()).decode()
    allowed_basic = fetch(opener(), BUILD, headers={"Authorization": f"Basic {basic}"})
    assert allowed_basic.status == 200, f"Valid app-password: HTTP {allowed_basic.status}"
    for headers in ({}, {"Authorization": f"Bearer {access_token}"}, {"Authorization": f"Basic {basic}"}):
        unregistered = fetch(opener(), BUILD, headers={"Host": "unregistered.example.test", **headers})
        assert unregistered.status in (400, 401, 403, 404), f"Unregistered application: HTTP {unregistered.status}"
        assert b"authenticated-test-backend" not in unregistered.read()
    denied = fetch(opener(), OTHER, headers={"Authorization": f"Basic {basic}"})
    assert denied.status in (302, 401, 403), f"Display reached another app: HTTP {denied.status}"
    assert b"authenticated-test-backend" not in denied.read()
    invalid = fetch(opener(), BUILD, headers={"Authorization": "Bearer invalid"})
    assert invalid.status in (302, 401, 403), f"Invalid bearer: HTTP {invalid.status}"
    assert b"authenticated-test-backend" not in invalid.read()
    anonymous = fetch(opener(), BUILD)
    assert anonymous.status == 302


def check_dashboard_session(access_token):
    jar = http.cookiejar.CookieJar()
    client = opener(jar)
    response = fetch(client, BUILD + "/outpost.goauthentik.io/auth/traefik", headers={
        "Authorization": f"Bearer {access_token}",
        "X-Forwarded-Host": urllib.parse.urlsplit(BUILD).hostname,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Uri": "/",
        "X-Forwarded-Method": "GET",
    })
    assert response.status == 200, f"Session exchange: HTTP {response.status}"
    sessions = [c for c in jar if c.name.startswith("authentik_proxy_")]
    assert sessions, "Session exchange returned no proxy cookie"
    assert all(c.secure and not c.domain_specified and c.path == "/" for c in sessions)
    for path in ("/", "/dashboard-data"):
        page = fetch(client, BUILD + path)
        assert page.status == 200, f"Cookie-only request to {path}: HTTP {page.status}"
        assert b"authenticated-test-backend" in page.read()
    assert fetch(client, OTHER).status == 302, "Dashboard session reached another application"


def check_human_login_and_sso():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-proxy-server"])
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()
        callback_errors = []
        page.on("response", lambda response: callback_errors.append(response.status)
                if "/outpost.goauthentik.io/callback" in response.url and response.status >= 400 else None)
        page.goto(BUILD)
        page.locator('input[name="uidField"]').fill(CONFIG["users"]["human"]["username"])
        page.locator('button[type="submit"]').click()
        page.locator('input[name="uidField"]').wait_for(state="hidden")
        password_input = page.locator('input[name="password"]')
        password_input.press_sequentially(CONFIG["human_password"], delay=20)
        password_input.press("Tab")
        assert password_input.input_value() == CONFIG["human_password"], "Password form did not retain input"
        page.locator('button[type="submit"]').click()
        try:
            page.wait_for_url(BUILD + "/", timeout=30000)
        except Exception as error:
            location = urllib.parse.urlsplit(page.url)
            raise AssertionError(f"Human callback failed at {location.hostname}{location.path}; "
                                 f"callback errors={callback_errors}") from error
        assert "authenticated-test-backend" in page.content()
        page.goto(OTHER)
        page.wait_for_url(OTHER + "/", timeout=60000)
        assert "authenticated-test-backend" in page.content()
        assert not callback_errors, "A login callback returned an error"
        cookies = [c for c in context.cookies() if c["name"].startswith("authentik_proxy_")]
        assert {"projectmonitor.example.test", "archivebox.example.test"} <= {c["domain"] for c in cookies}
        assert all(c["secure"] and c["httpOnly"] and c["sameSite"] == "Lax" and c["path"] == "/"
                   and 86300 <= c["expires"] - time.time() <= 86500 for c in cookies)
        browser.close()


import sys
{
    "domain_cookie_baseline": check_domain_cookie_baseline,
    "callback_routes": check_callback_routes,
    "dashboard_access": check_dashboard_access,
    "human_login_and_sso": check_human_login_and_sso,
}[sys.argv[1]]()
