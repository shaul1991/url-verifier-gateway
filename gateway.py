"""Local REST and stateless JSON MCP gateway. Never dereference a user URL."""

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from time import monotonic

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

CORE = "http://127.0.0.1:8765"
MAX_BYTES = 128 * 1024
HOSTS = {"localhost:8877", "127.0.0.1:8877"}


class Bucket:
    def __init__(self, burst, rate, clock=monotonic):
        self.clock = clock
        self.last = clock()
        self.tokens = self.burst = burst
        self.rate = rate

    def take(self):
        now = self.clock()
        self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


def create_app(keys=(), anonymous=False, transport=None):
    if not keys and not anonymous:
        raise ValueError("Configure GATEWAY_KEYS or explicitly enable anonymous mode")
    if any(
        len(k) < 32 or not k.isascii() or not k.isprintable() or " " in k for k in keys
    ):
        raise ValueError("Use at least 32 printable ASCII characters per key")
    buckets = {k: Bucket(60, 1) for k in keys}
    guest = Bucket(10, 1 / 6)
    slots = asyncio.Semaphore(10)

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            base_url=CORE,
            trust_env=False,
            follow_redirects=False,
            timeout=8,
            transport=transport,
        ) as client:
            app.state.core = client
            yield

    app = FastAPI(
        title="URL Verifier Gateway",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.get("/healthz")
    async def health():
        return {"gateway": "ok"}

    async def relay(request: Request, path: str):
        def deny(code, **headers):
            return Response(
                status_code=code,
                headers={"Cache-Control": "no-store", "Connection": "close", **headers},
            )

        h = request.headers
        if (
            not request.client
            or request.client.host != "127.0.0.1"
            or len(h.getlist("host")) != 1
            or h["host"] not in HOSTS
            or "origin" in h
            or request.scope["query_string"]
        ):
            return deny(403)
        auth = h.getlist("authorization")
        bucket = guest if anonymous and not auth else None
        if len(auth) == 1 and auth[0].isascii():
            for key, candidate in buckets.items():
                if secrets.compare_digest(auth[0], "Bearer " + key):
                    bucket = candidate
        if bucket is None:
            return deny(401, **{"WWW-Authenticate": "Bearer"})
        if not bucket.take() or slots.locked():
            return deny(429, **{"Retry-After": "6" if bucket is guest else "1"})
        if (
            "content-encoding" in h
            or len(h.getlist("content-type")) != 1
            or h["content-type"].split(";")[0].strip().lower() != "application/json"
        ):
            return deny(415)
        async with slots:
            body = bytearray()
            try:
                async with asyncio.timeout(5):
                    async for part in request.stream():
                        if len(body) + len(part) > MAX_BYTES:
                            return deny(413)
                        body.extend(part)
            except TimeoutError:
                return deny(408)
            try:
                data = json.loads(body.decode("utf-8"))
                if not isinstance(data, dict):
                    return deny(400)
            except (ValueError, RecursionError):
                return deny(400)
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
            if path == "/mcp" and "mcp-protocol-version" in h:
                version = h["mcp-protocol-version"]
                if (
                    not version.isascii()
                    or len(version) > 32
                    or not version.isprintable()
                ):
                    return deny(400)
                headers["mcp-protocol-version"] = version
            try:
                async with asyncio.timeout(10):
                    result = await request.app.state.core.post(
                        path, content=bytes(body), headers=headers
                    )
                if result.status_code == 429:
                    return deny(429, **{"Retry-After": "1"})
                if result.status_code in (202, 204):
                    return Response(
                        status_code=result.status_code,
                        headers={"Cache-Control": "no-store"},
                    )
                if result.status_code not in (200, 400, 422):
                    return deny(503)
                payload = result.json()
                if not isinstance(payload, dict):
                    return deny(502)
                return JSONResponse(
                    payload,
                    status_code=result.status_code,
                    headers={"Cache-Control": "no-store"},
                )
            except (httpx.HTTPError, TimeoutError):
                return deny(503)
            except (ValueError, RecursionError):
                return deny(502)

    @app.post("/v1/verify")
    async def verify(request: Request):
        return await relay(request, "/v1/verify")

    @app.post("/mcp")
    async def mcp(request: Request):
        return await relay(request, "/mcp")

    return app


def configured():
    raw = os.environ.get("GATEWAY_KEYS", "")
    return create_app(
        raw.split(",") if raw else (), os.environ.get("ALLOW_ANONYMOUS") == "1"
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        configured(),
        host="127.0.0.1",
        port=8877,
        proxy_headers=False,
        access_log=False,
        limit_concurrency=32,
    )
