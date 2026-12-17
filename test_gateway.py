import secrets

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway import Bucket, create_app

BASE = "http://127.0.0.1:8877"
KEY = secrets.token_hex(32)
AUTH = {"Authorization": "Bearer " + KEY}


def local(handler, **kwargs):
    return TestClient(
        create_app([KEY], transport=httpx.MockTransport(handler), **kwargs),
        base_url=BASE,
        client=("127.0.0.1", 1234),
    )


def unexpected(request):
    pytest.fail("unexpected upstream request")


def test_default_closed():
    with pytest.raises(ValueError):
        create_app()
    with pytest.raises(ValueError):
        create_app(["short"])
    with local(unexpected) as c:
        assert c.get("/healthz").status_code == 200
        for path in ("/mcp", "/v1/verify"):
            assert c.post(path, json={}).status_code == 401
            assert c.post(path + "?x=y", json={}, headers=AUTH).status_code == 403
            assert (
                c.post(
                    path, json={}, headers=AUTH | {"Origin": "https://other.example"}
                ).status_code
                == 403
            )
            assert (
                c.post(
                    path, json={}, headers=AUTH | {"Host": "other.example"}
                ).status_code
                == 403
            )
            assert c.post(path, content=b"x", headers=AUTH).status_code == 415
            headers = AUTH | {"Content-Type": "application/json"}
            assert (
                c.post(path, content=b"x" * 131073, headers=headers).status_code == 413
            )
            assert c.post(path, content=b"{", headers=headers).status_code == 400


def test_identity_and_protocol():
    def handler(req):
        assert req.url.host == "127.0.0.1" and req.url.port == 8765
        assert req.url.path in ("/v1/verify", "/mcp")
        assert not set(req.headers).intersection(
            {"authorization", "cookie", "x-forwarded-for"}
        )
        return httpx.Response(200, json={"ok": True})

    with local(handler, anonymous=True) as c:
        assert (
            c.post("/mcp", json={}, headers={"Authorization": "bad"}).status_code == 401
        )
        for i in range(10):
            assert c.post("/mcp" if i % 2 else "/v1/verify", json={}).status_code == 200
        assert c.post("/mcp", json={}).status_code == 429
        assert c.post(
            "/mcp",
            json={},
            headers=AUTH | {"Cookie": "foo=bar", "X-Forwarded-For": "other"},
        ).json() == {"ok": True}


def test_redirects_and_failures():
    def redirect(req):
        assert req.url.host == "127.0.0.1"
        return httpx.Response(302, headers={"Location": "https://other.example"})

    def failed(req):
        raise httpx.ConnectError("sensitive")

    for handler in [redirect, failed]:
        with local(handler) as c:
            r = c.post(
                "/v1/verify", json={"url": "https://other.example"}, headers=AUTH
            )
            assert (
                r.status_code == 503 and not r.content and "location" not in r.headers
            )


def test_refill():
    clock = [0]
    bucket = Bucket(1, 1, lambda: clock[0])
    assert bucket.take() and not bucket.take()
    clock[0] += 1
    assert bucket.take()
