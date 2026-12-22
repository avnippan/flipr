"""The smoke-test script reports PASS for a well-behaved site and FAIL for a misbehaving one."""
import importlib.util
import pathlib

import httpx

_spec = importlib.util.spec_from_file_location(
    "smoke_test", pathlib.Path(__file__).resolve().parents[2] / "scripts" / "smoke_test.py"
)
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)

BASE = "https://site.example"


def _good_site(request: httpx.Request) -> httpx.Response:
    url, path = request.url, request.url.path
    if url.scheme == "http":
        return httpx.Response(301, headers={"location": "https://site.example/"})
    if path == "/":
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<html></html>")
    if path == "/api/auth/login":
        q = "client_id=c&code_challenge=x&code_challenge_method=S256&state=s&redirect_uri=" + BASE + "/api/auth/callback"
        if url.params.get("provider") == "Google":
            q += "&identity_provider=Google"
        return httpx.Response(302, headers={"location": f"https://p.auth.us-east-1.amazoncognito.com/oauth2/authorize?{q}"})
    if path == "/api/auth/callback":
        return httpx.Response(302, headers={"location": BASE + "/?auth=error"})
    if path == "/api/auth/logout":
        return httpx.Response(200, headers={"set-cookie": "flipr_session=; Max-Age=0; Path=/"})
    if path == "/api/session":
        try:
            import json
            json.loads(request.content)
        except ValueError:
            return httpx.Response(400)
        return httpx.Response(401)
    if path.startswith("/api/jobs/"):
        return httpx.Response(404)
    return httpx.Response(401)


def _run(handler):
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False) as client:
        return smoke.run_checks(client, BASE)


def test_all_checks_pass_on_a_well_behaved_site():
    results = _run(_good_site)
    assert results and all(ok for _, ok, _ in results), [r for r in results if not r[1]]


def test_open_protected_route_is_reported_as_failure():
    def leaky(request):
        if request.url.path == "/api/marketplaces":
            return httpx.Response(200, json={"marketplaces": []})
        return _good_site(request)

    failed = [name for name, ok, _ in _run(leaky) if not ok]
    assert failed == ["GET /api/marketplaces without sign-in is 401"]


def test_network_error_is_a_failure_not_a_crash():
    def down(request):
        raise httpx.ConnectError("boom")

    assert all(not ok for _, ok, _ in _run(down))
