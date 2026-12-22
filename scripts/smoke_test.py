"""API smoke test for a deployed Flipr stack. Needs no secrets and creates no jobs.

It checks the things that should be true for a visitor who is NOT signed in:
the page loads, protected routes answer 401, the sign-in redirect points at
Cognito, unknown jobs are 404, and the demo session route rejects bad input.

Usage (the base URL is the DemoUrl stack output, no trailing slash):
    python scripts/smoke_test.py https://dxxxx.cloudfront.net

Exit code 0 means every check passed, 1 means at least one failed.
"""
import argparse
import sys
import uuid
from urllib.parse import parse_qs, urlparse

import httpx


def run_checks(client: httpx.Client, base: str) -> list[tuple[str, bool, str]]:
    """Run every check and return (name, passed, detail) for each. Never raises on a bad answer."""
    results: list[tuple[str, bool, str]] = []

    def check(name: str, fn) -> None:
        try:
            ok, detail = fn()
        except Exception as e:  # network trouble counts as a failed check, not a crash
            ok, detail = False, f"{type(e).__name__}: {e}"
        results.append((name, ok, detail))

    def expect_status(method: str, path: str, status: int, **kwargs):
        def run():
            r = client.request(method, f"{base}{path}", **kwargs)
            return r.status_code == status, f"expected {status}, got {r.status_code}"
        return run

    def page_loads():
        r = client.get(f"{base}/")
        return r.status_code == 200 and "text/html" in r.headers.get("content-type", ""), (
            f"status {r.status_code}, content-type {r.headers.get('content-type')}"
        )

    def http_redirects_to_https():
        if not base.startswith("https://"):
            return True, "skipped (base URL is not https)"
        r = client.get("http://" + base[len("https://"):] + "/")
        return r.status_code in (301, 302) and r.headers.get("location", "").startswith("https://"), (
            f"status {r.status_code}, location {r.headers.get('location')}"
        )

    def login_redirects_to_cognito():
        r = client.get(f"{base}/api/auth/login")
        loc = r.headers.get("location", "")
        parsed = urlparse(loc)
        q = parse_qs(parsed.query)
        ok = (
            r.status_code == 302
            and "amazoncognito.com" in parsed.netloc
            and parsed.path == "/oauth2/authorize"
            and q.get("code_challenge_method") == ["S256"]
            and bool(q.get("state"))
            and q.get("redirect_uri", [""])[0] == f"{base}/api/auth/callback"
        )
        return ok, f"status {r.status_code}, location {loc[:120]}"

    def google_login_skips_chooser():
        r = client.get(f"{base}/api/auth/login", params={"provider": "Google"})
        q = parse_qs(urlparse(r.headers.get("location", "")).query)
        return r.status_code == 302 and q.get("identity_provider") == ["Google"], f"status {r.status_code}"

    def callback_rejects_bad_state():
        r = client.get(f"{base}/api/auth/callback", params={"code": "x", "state": "not-a-real-state"})
        loc = r.headers.get("location", "")
        return r.status_code == 302 and "auth=error" in loc, f"status {r.status_code}, location {loc}"

    def forged_cookie_rejected():
        r = client.get(f"{base}/api/auth/me", headers={"Cookie": "flipr_session=not.a.real.token"})
        return r.status_code == 401, f"expected 401, got {r.status_code}"

    def logout_clears_cookie():
        r = client.post(f"{base}/api/auth/logout")
        cookie = r.headers.get("set-cookie", "")
        return r.status_code == 200 and "flipr_session=" in cookie and ("Max-Age=0" in cookie or "expires" in cookie.lower()), (
            f"status {r.status_code}, set-cookie {cookie[:80]}"
        )

    def session_rejects_bad_invite():
        r = client.post(f"{base}/api/session", json={"invite_code": "definitely-wrong-" + uuid.uuid4().hex})
        return r.status_code == 401, f"expected 401, got {r.status_code}"

    def session_rejects_bad_json():
        r = client.post(f"{base}/api/session", content=b"{not json", headers={"Content-Type": "application/json"})
        return r.status_code == 400, f"expected 400, got {r.status_code}"

    check("page loads over HTTPS", page_loads)
    check("plain HTTP redirects to HTTPS", http_redirects_to_https)
    check("GET /api/auth/me without sign-in is 401", expect_status("GET", "/api/auth/me", 401))
    check("forged session cookie is 401", forged_cookie_rejected)
    check("GET /api/auth/login redirects to Cognito with PKCE", login_redirects_to_cognito)
    check("?provider=Google goes straight to Google", google_login_skips_chooser)
    check("callback with a made-up state redirects to ?auth=error", callback_rejects_bad_state)
    check("POST /api/auth/logout clears the cookie", logout_clears_cookie)
    check("GET /api/marketplaces without sign-in is 401", expect_status("GET", "/api/marketplaces", 401))
    check("POST /api/marketplaces/ebay/connect without sign-in is 401",
          expect_status("POST", "/api/marketplaces/ebay/connect", 401))
    check("POST /api/jobs without sign-in is 401", expect_status("POST", "/api/jobs", 401, json={"marketplace": "ebay"}))
    check("GET /api/jobs/<unknown id> is 404", expect_status("GET", f"/api/jobs/{uuid.uuid4()}", 404))
    check("POST /api/session with a wrong invite code is 401", session_rejects_bad_invite)
    check("POST /api/session with malformed JSON is 400", session_rejects_bad_json)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base_url", help="The site address, like https://dxxxx.cloudfront.net (the DemoUrl output)")
    args = parser.parse_args(argv)
    base = args.base_url.rstrip("/")

    # follow_redirects=False so we can inspect the 302s ourselves
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        results = run_checks(client, base)

    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"  ({detail})"))
        failed += not ok
    print(f"\n{len(results) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
