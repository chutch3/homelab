import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Surface redirects as responses so a login redirect is visible, not followed."""

    def redirect_request(self, *args, **kwargs):
        return None


def main() -> int:
    """Checks an ai-agents account against the Crawl4AI route end to end.

    Reads AGENT_USERNAME, AGENT_PASSWORD (the account's app password),
    CRAWL_CLIENT_ID and BASE_DOMAIN from the environment. Secrets are never
    printed.

    Returns:
        0 when every check passes, 1 otherwise.
    """
    domain = require("BASE_DOMAIN")
    client_id = require("CRAWL_CLIENT_ID")
    credentials = {
        "username": require("AGENT_USERNAME"),
        "password": require("AGENT_PASSWORD"),
    }
    crawl = f"https://crawl.{domain}"
    results = []

    token = exchange_token(f"https://auth.{domain}", client_id, credentials)
    results.append(
        (
            "token exchange",
            token is not None,
            "got an access token" if token else "no token",
        )
    )
    if token is None:
        return report(results)
    bearer = {"Authorization": f"Bearer {token}"}

    status, body = request(
        f"{crawl}/md", bearer, {"url": "https://example.com", "f": "fit"}
    )
    results.append(
        ("authorized /md", status == 200, f"HTTP {status}, {len(body)} bytes")
    )
    results.append(
        ("markdown returned", "example" in body.lower(), body[:80].replace("\n", " "))
    )

    status, _ = request(f"{crawl}/md", None, {"url": "https://example.com"})
    results.append(
        ("anonymous is redirected to login", status == 302, f"HTTP {status}")
    )

    status, _ = request(
        f"{crawl}/md",
        {"Authorization": "Bearer invalid"},
        {"url": "https://example.com"},
    )
    results.append(
        ("invalid token is rejected", status in (302, 401, 403), f"HTTP {status}")
    )

    status, _ = request(f"https://projectmonitor.{domain}/", bearer)
    results.append(
        (
            "crawl token is rejected on another app",
            status in (302, 401, 403),
            f"HTTP {status}",
        )
    )
    if len(sys.argv) > 2 and sys.argv[1] == "--query":
        results.extend(
            search_and_crawl(
                domain, require("SEARCH_CLIENT_ID"), bearer, credentials, sys.argv[2]
            )
        )
    return report(results)


def search_and_crawl(
    domain: str,
    search_client_id: str,
    crawl_bearer: dict[str, str],
    credentials: dict[str, str],
    query: str,
) -> list[tuple[str, bool, str]]:
    """Searches through SearXNG, then crawls the top hit through Crawl4AI.

    Each app issues its own token, so the search call and the crawl call use
    different bearer tokens for the same account.

    Args:
        domain: Base domain of the homelab.
        search_client_id: Client ID of the SearXNG proxy provider.
        crawl_bearer: Authorization header already valid for Crawl4AI.
        credentials: Service-account username and app password.
        query: Search terms.

    Returns:
        Check results to append to the report.
    """
    search_token = exchange_token(
        f"https://auth.{domain}", search_client_id, credentials
    )
    if search_token is None:
        return [("search token exchange", False, "no token")]
    search = f"https://search.{domain}/search?" + urllib.parse.urlencode(
        {"q": query, "format": "json"}
    )
    status, body = request(search, {"Authorization": f"Bearer {search_token}"})
    hits = json.loads(body).get("results", []) if status == 200 else []
    results = [
        ("search through SearXNG", bool(hits), f"HTTP {status}, {len(hits)} results")
    ]
    for hit in hits[:3]:
        emit(f"      hit: {hit.get('title', '')[:70]} <{hit.get('url', '')}>")
    if not hits:
        return results
    target = hits[0]["url"]
    status, body = request(
        f"https://crawl.{domain}/md", crawl_bearer, {"url": target, "f": "fit"}
    )
    markdown = json.loads(body).get("markdown", "") if status == 200 else ""
    results.append(
        (
            "crawl the top hit through Crawl4AI",
            bool(markdown),
            f"HTTP {status}, {len(markdown)} chars from {target}",
        )
    )
    emit("      excerpt: " + " ".join(markdown.split())[:300])
    return results


def require(name: str) -> str:
    """Returns a required environment variable or exits with a clear message.

    Args:
        name: Environment variable to read.

    Returns:
        The variable's non-empty value.
    """
    value = os.environ.get(name, "")
    if not value:
        sys.exit(f"Set {name} in the environment.")
    return value


def exchange_token(
    auth: str, client_id: str, credentials: dict[str, str]
) -> str | None:
    """Exchanges service-account credentials for an access token.

    Args:
        auth: Base URL of the Authentik server.
        client_id: Client ID of the target proxy provider.
        credentials: Service-account username and app password.

    Returns:
        The access token, or None when the exchange fails.
    """
    form = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": client_id,
            **credentials,
            "scope": "openid profile email ak_proxy",
        }
    ).encode()
    status, body = request(f"{auth}/application/o/token/", None, form=form)
    if status != 200:
        return None
    return json.loads(body).get("access_token")


def request(
    url: str,
    headers: dict[str, str] | None,
    payload: dict | None = None,
    form: bytes | None = None,
) -> tuple[int, str]:
    """Sends one request without following redirects.

    Args:
        url: Target URL.
        headers: Extra request headers, if any.
        payload: JSON body; the request becomes a POST.
        form: Pre-encoded form body; the request becomes a POST.

    Returns:
        The HTTP status and the response body text.
    """
    data, merged = form, dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode()
        merged["Content-Type"] = "application/json"
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(
            urllib.request.Request(url, data=data, headers=merged), timeout=60
        ) as response:
            return response.status, response.read().decode(errors="replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")


def emit(line: str) -> None:
    """Writes one line of output.

    Args:
        line: Text to print, without a trailing newline.
    """
    sys.stdout.write(line + "\n")


def report(results: list[tuple[str, bool, str]]) -> int:
    """Prints one line per check and returns the process exit code.

    Args:
        results: Tuples of check name, whether it passed, and a detail string.

    Returns:
        0 when all checks passed, 1 otherwise.
    """
    for name, passed, detail in results:
        emit(f"{'PASS' if passed else 'FAIL'}  {name}: {detail}")
    return 0 if all(passed for _, passed, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
