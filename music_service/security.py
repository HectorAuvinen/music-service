"""Protect all private routes, including uploads and audio responses."""
import base64
import binascii
import secrets
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import PlainTextResponse
from starlette.middleware.base import BaseHTTPMiddleware


class PrivateAccess(BaseHTTPMiddleware):
    def __init__(self, app, *, username: str, password: str | None) -> None:
        super().__init__(app)
        self.username = username
        self.password = password

    def authorized(self, value: str) -> bool:
        scheme, _, encoded = value.partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            supplied = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return False
        expected = f"{self.username}:{self.password}".encode("utf-8")
        return secrets.compare_digest(supplied, expected)

    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/healthz":
            return await call_next(request)
        if self.password == "":
            return PlainTextResponse("Music admin password is not configured.", status_code=503)
        if self.password is not None and not self.authorized(request.headers.get("authorization", "")):
            return PlainTextResponse("Authentication required.", status_code=401, headers={
                "WWW-Authenticate": 'Basic realm="Private music library", charset="UTF-8"',
                "Cache-Control": "no-store",
            })
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if request.headers.get("sec-fetch-site") == "cross-site" or (
                origin and (urlsplit(origin).scheme not in {"https", "http"}
                            or urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower())
            ):
                return PlainTextResponse("Cross-origin write rejected.", status_code=403)
        if request.method in {"POST", "PUT"}:
            length = request.headers.get("content-length")
            if length:
                try:
                    if int(length) > 102 * 1024 * 1024:
                        return PlainTextResponse("Request too large.", status_code=413)
                except ValueError:
                    return PlainTextResponse("Invalid content length.", status_code=400)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response
