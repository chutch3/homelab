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
TLS = ssl.create_default_context(cafile="/tmp/rehearsal.crt")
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


def baseline():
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
            return {"domain_cookie": True, "redirect": response.status}
        time.sleep(2)
    raise AssertionError("Domain-provider baseline did not become ready")


def callback_checks():
    for host in CONFIG["callback_hosts"]:
        response = fetch(opener(), f"https://{host}/outpost.goauthentik.io/ping")
        assert response.status == 204, f"Callback route for {host}: HTTP {response.status}"
        assert not response.headers.get("Location"), "Callback route re-entered forward authentication"
    # Use a valid TLS endpoint while selecting an unregistered virtual host.
    for host in ("unregistered.example.test", "archivebox.example.test.attacker.invalid"):
        response = fetch(opener(), AUTH + "/outpost.goauthentik.io/ping", headers={"Host": host})
        assert response.status != 204, "Callback route accepted an unregistered host"
    response = fetch(opener(), BUILD + "/outpost.goauthentik.io-application/ping")
    assert response.status == 302, "Callback path prefix swallowed an application path"
    return {"registered_hosts": len(CONFIG["callback_hosts"]), "unregistered_hosts_rejected": True,
            "application_path_protected": True}


def http_checks():
    jar = http.cookiejar.CookieJar()
    client = opener(jar)
    credential = CONFIG["users"]["display"]
    token_response = fetch(client, AUTH + "/application/o/token/", data=urllib.parse.urlencode({
        "grant_type": "client_credentials", "client_id": CONFIG["build_client_id"],
        "username": credential["username"], "password": credential["password"],
        "scope": "openid profile email ak_proxy",
    }).encode())
    assert token_response.status == 200, f"Credential exchange: HTTP {token_response.status}"
    access_token = json.load(token_response)["access_token"]
    response = fetch(client, BUILD, headers={"Authorization": f"Bearer {access_token}"})
    assert response.status == 200, f"Display dashboard: HTTP {response.status}"
    assert b"dashboard-rehearsal-backend" in response.read()
    repeated = fetch(client, BUILD + "/dashboard-data", headers={"Authorization": f"Bearer {access_token}"})
    assert repeated.status == 200, "Repeated bearer authentication failed"
    # Header authentication does not establish a browser session. The client
    # must authenticate each request; browser cookie behavior is tested below.
    assert fetch(client, BUILD).status == 302, "A request without credentials was unexpectedly allowed"
    # Present the same valid app-password to another provider: it must be denied.
    import base64
    basic = base64.b64encode(f"{credential['username']}:{credential['password']}".encode()).decode()
    allowed_basic = fetch(opener(), BUILD, headers={"Authorization": f"Basic {basic}"})
    assert allowed_basic.status == 200, f"Valid app-password: HTTP {allowed_basic.status}"
    denied = fetch(opener(), OTHER, headers={"Authorization": f"Basic {basic}"})
    assert denied.status in (302, 401, 403), f"Display reached another app: HTTP {denied.status}"
    assert b"dashboard-rehearsal-backend" not in denied.read()
    invalid = fetch(opener(), BUILD, headers={"Authorization": "Bearer invalid"})
    assert invalid.status in (302, 401, 403), f"Invalid bearer: HTTP {invalid.status}"
    assert b"dashboard-rehearsal-backend" not in invalid.read()
    anonymous = fetch(opener(), BUILD)
    assert anonymous.status == 302
    return {"display_login": True, "bearer_reuse": True, "per_request_authentication": True,
            "other_app_denied": denied.status, "invalid_credential_denied": invalid.status,
            "anonymous_redirect": anonymous.status}


def browser_checks():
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
        assert "dashboard-rehearsal-backend" in page.content()
        # SSO to the other app must complete without another password prompt.
        page.goto(OTHER)
        page.wait_for_url(OTHER + "/", timeout=60000)
        assert "dashboard-rehearsal-backend" in page.content()
        assert not callback_errors, "A login callback returned an error"
        cookies = [c for c in context.cookies() if c["name"].startswith("authentik_proxy_")]
        assert {"projectmonitor.example.test", "archivebox.example.test"} <= {c["domain"] for c in cookies}
        assert all(c["secure"] and c["httpOnly"] and c["sameSite"] == "Lax" and c["path"] == "/"
                   and 86300 <= c["expires"] - time.time() <= 86500 for c in cookies)
        browser.close()
    return {"human_login": True, "cross_app_sso": True, "callback_errors": 0,
            "cookie_attributes": True}


import sys
result = {"baseline": baseline, "callbacks": callback_checks,
          "http": http_checks, "browser": browser_checks}[sys.argv[1]]()
print("REHEARSAL_RESULT=" + json.dumps(result))
