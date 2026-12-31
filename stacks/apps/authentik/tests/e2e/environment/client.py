"""Runs inside the isolated browser container; never on the host network."""

import base64
import http.cookiejar
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from pathlib import Path

CONFIG = json.loads(Path("/tmp/client-config.json").read_text())
TLS = ssl.create_default_context(cafile="/tmp/test.crt")
BUILD = "https://projectmonitor.example.test"
OTHER = "https://archivebox.example.test"
SEARCH = "https://search.example.test"
CRAWL = "https://crawl.example.test"
AUTH = "https://auth.example.test"


def baseline():
    return {"cookies": wait_for_outpost(), "routes": callback_routes()}


def wait_for_outpost():
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            response = fetch(opener(), BUILD)
            if response.status == 302:
                cookies = SimpleCookie()
                for line in response.headers.get_all("Set-Cookie", []):
                    cookies.load(line)
                return [
                    dict(value)
                    for name, value in cookies.items()
                    if name.startswith("authentik_proxy_")
                ]
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(2)
    raise AssertionError("Outpost did not redirect an anonymous request")


def callback_routes():
    ping = "/outpost.goauthentik.io/ping"
    hosts = CONFIG["callback_hosts"]
    routes = {}
    for host in hosts:
        response = fetch(opener(), f"https://{host}" + ping)
        routes[host] = {
            "status": response.status,
            "redirect": bool(response.headers.get("Location")),
        }
    unknown = fetch(opener(), AUTH + ping, headers={"Host": "unregistered.example.test"})
    outside = (
        "example.test",
        "nested.app.example.test",
        "unrelated.invalid",
        "archivebox.example.test.attacker.invalid",
        "archivebox.exampleXtest",
    )
    return {
        "hosts": routes,
        "unregistered": unknown.status,
        "outside": {
            host: fetch(opener(), AUTH + ping, headers={"Host": host}).status for host in outside
        },
        "sibling": fetch(opener(), BUILD + "/outpost.goauthentik.io-application/ping").status,
    }


def dashboard_access():
    client = opener(http.cookiejar.CookieJar())
    display = CONFIG["display"]
    bearer = bearer_header(display)
    basic = base64.b64encode(f"{display['username']}:{display['password']}".encode()).decode()
    password = {"Authorization": "Basic " + basic}
    return {
        "bearer": page_result(fetch(client, BUILD, headers=bearer)),
        "repeat": fetch(client, BUILD + "/dashboard-data", headers=bearer).status,
        "without_token": fetch(client, BUILD).status,
        "password": fetch(opener(), BUILD, headers=password).status,
        "anonymous": fetch(opener(), BUILD).status,
        "other": page_result(fetch(opener(), OTHER, headers=password)),
        "invalid": page_result(fetch(opener(), BUILD, headers={"Authorization": "Bearer invalid"})),
        "unregistered": {
            kind: page_result(
                fetch(
                    opener(),
                    BUILD,
                    headers={"Host": "unregistered.example.test", **headers},
                )
            )
            for kind, headers in (
                ("anonymous", {}),
                ("token", bearer),
                ("password", password),
            )
        },
    }


def agent_access():
    agent = bearer_header(CONFIG["agent"])
    search = SEARCH + "/search?q=example&format=json"
    response = fetch(opener(), search, headers=agent)
    return {
        "search": page_result(response),
        "authorization_at_backend": response.headers.get("X-Test-Authorization"),
        "build": page_result(fetch(opener(), BUILD, headers=agent)),
        "other": page_result(fetch(opener(), OTHER, headers=agent)),
        "display": page_result(fetch(opener(), search, headers=bearer_header(CONFIG["display"]))),
        "anonymous": page_result(fetch(opener(), search)),
    }


def crawl_access():
    agent = bearer_header({**CONFIG["agent"], "client_id": CONFIG["crawl_client_id"]})
    response = fetch(opener(), CRAWL + "/md", headers=agent)
    return {
        "crawl": page_result(response),
        "authorization_at_backend": response.headers.get("X-Test-Authorization-Value"),
        "search": page_result(
            fetch(opener(), SEARCH + "/search?q=example&format=json", headers=agent)
        ),
        "build": page_result(fetch(opener(), BUILD, headers=agent)),
        "display": page_result(
            fetch(opener(), CRAWL + "/md", headers=bearer_header(CONFIG["display"]))
        ),
        "anonymous": page_result(fetch(opener(), CRAWL + "/md")),
        "forged": page_result(
            fetch(
                opener(),
                CRAWL + "/md",
                headers={"Authorization": "Bearer e2e-crawl-token"},
            )
        ),
    }


def dashboard_session():
    jar = http.cookiejar.CookieJar()
    client = opener(jar)
    response = fetch(
        client,
        BUILD + "/outpost.goauthentik.io/auth/traefik",
        headers={
            **bearer_header(CONFIG["display"]),
            "X-Forwarded-Host": urllib.parse.urlsplit(BUILD).hostname,
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Uri": "/",
            "X-Forwarded-Method": "GET",
        },
    )
    sessions = [c for c in jar if c.name.startswith("authentik_proxy_")]
    pages = {path: page_result(fetch(client, BUILD + path)) for path in ("/", "/dashboard-data")}
    return {
        "exchange": response.status,
        "sessions": [
            {"secure": c.secure, "host_only": not c.domain_specified, "path": c.path}
            for c in sessions
        ],
        "pages": pages,
        "other": fetch(client, OTHER).status,
    }


def human_login():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-proxy-server"])
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()
        callback_errors = []
        page.on(
            "response",
            lambda response: (
                callback_errors.append(response.status)
                if "/outpost.goauthentik.io/callback" in response.url and response.status >= 400
                else None
            ),
        )
        page.goto(BUILD)
        page.locator('input[name="uidField"]').fill(CONFIG["human"])
        page.locator('button[type="submit"]').click()
        page.locator('input[name="uidField"]').wait_for(state="hidden")
        password_input = page.locator('input[name="password"]')
        password_input.press_sequentially(CONFIG["human_password"], delay=20)
        password_input.press("Tab")
        assert password_input.input_value() == CONFIG["human_password"], (
            "Password form did not retain input"
        )
        page.locator('button[type="submit"]').click()
        try:
            page.wait_for_url(BUILD + "/", timeout=30000)
        except Exception as error:
            location = urllib.parse.urlsplit(page.url)
            raise AssertionError(
                f"Human callback failed at {location.hostname}{location.path}; "
                f"callback errors={callback_errors}"
            ) from error
        dashboard = "authenticated-test-backend" in page.content()
        page.goto(OTHER)
        page.wait_for_url(OTHER + "/", timeout=60000)
        other = "authenticated-test-backend" in page.content()
        page.goto(SEARCH)
        page.wait_for_url(SEARCH + "/", timeout=60000)
        search = "authenticated-test-backend" in page.content()
        cookies = [c for c in context.cookies() if c["name"].startswith("authentik_proxy_")]
        browser.close()
        return {
            "dashboard": dashboard,
            "other": other,
            "search": search,
            "callback_errors": callback_errors,
            "domains": [c["domain"] for c in cookies],
            "secure": all(
                c["secure"]
                and c["httpOnly"]
                and c["sameSite"] == "Lax"
                and c["path"] == "/"
                and 86300 <= c["expires"] - time.time() <= 86500
                for c in cookies
            ),
        }


def bearer_header(credentials):
    token_response = fetch(
        opener(),
        AUTH + "/application/o/token/",
        data=urllib.parse.urlencode(
            {
                "grant_type": "client_credentials",
                **credentials,
                "scope": "openid profile email ak_proxy",
            }
        ).encode(),
    )
    assert token_response.status == 200, f"Credential exchange: HTTP {token_response.status}"
    return {"Authorization": "Bearer " + json.load(token_response)["access_token"]}


def page_result(response):
    return {
        "status": response.status,
        "reached_backend": b"authenticated-test-backend" in response.read(),
    }


def opener(jar=None):
    handlers = [
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=TLS),
        NoRedirect(),
    ]
    if jar is not None:
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    return urllib.request.build_opener(*handlers)


def fetch(client, url, data=None, headers=None):
    try:
        return client.open(
            urllib.request.Request(url, data=data, headers=headers or {}), timeout=20
        )
    except urllib.error.HTTPError as response:
        return response


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
