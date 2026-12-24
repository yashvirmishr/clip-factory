"""Request checks that keep the loopback API private to the local app.

The API has no login: it binds to 127.0.0.1 and trusts the user's own machine.
Two web attacks still reach a loopback port from the browser:

* DNS rebinding: a public site points its own name at 127.0.0.1 and then talks
  to the API as same-origin. A strict Host check stops it.
* Cross-site request forgery: another page sends a bodyless POST (install the
  editor, start or stop the runner, ...) straight to the port. Unsafe methods
  must carry an Origin header for the app itself (or the Vite dev server) and
  no cross-site fetch metadata. GET stays open so OAuth callbacks can land.

The FilmCraft editor is served from the app's own origin because its parent
bridge only works same-origin (upstream requirement). It gets a
Content-Security-Policy of its own that allows only files under /editor/ for
scripts, images, media and network reads, and blocks every other fetch,
form, frame and plugin. Its document therefore cannot read /api even though
the origin is shared.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
DEV_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}


def _forbidden(detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=403)


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def host_allowed(host_header: str) -> bool:
    """True when the Host header names this machine (any port)."""
    host = (host_header or "").strip().lower()
    if not host or any(ch in host for ch in "@ /\\"):
        return False
    try:
        parsed = urlsplit("//" + host)
        parsed.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError:
        return False
    return parsed.hostname in LOCAL_HOSTS


def origin_allowed(origin: str, host_header: str) -> bool:
    """True for the app's own origin or the Vite dev server."""
    value = (origin or "").strip().lower().rstrip("/")
    if not value:
        return False
    if value in DEV_ORIGINS:
        return True
    return value == f"http://{(host_header or '').strip().lower()}"


def editor_csp(host_header: str) -> str:
    """Content-Security-Policy for documents served under /editor/."""
    base = f"http://{(host_header or '').strip().lower()}/editor/"
    return "; ".join(
        [
            "default-src 'none'",
            f"script-src {base} 'unsafe-inline' 'wasm-unsafe-eval'",
            f"style-src {base} 'unsafe-inline'",
            f"img-src {base} data: blob:",
            f"font-src {base} data:",
            f"media-src {base} data: blob:",
            f"connect-src {base} blob: data:",
            f"worker-src {base} blob:",
            "frame-src 'none'",
            "child-src 'none'",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'self'",
        ]
    )


class LocalGuard:
    """ASGI middleware: Host/Origin checks for the API and CSP for /editor."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        path = scope.get("path", "")
        host = headers.get("host", "")
        method = scope.get("method", "GET").upper()
        api = _under(path, "/api")
        editor = _under(path, "/editor")

        if (api or editor) and not host_allowed(host):
            await _forbidden("This server only answers to localhost.")(scope, receive, send)
            return

        if api and method in UNSAFE_METHODS:
            origin = headers.get("origin")
            cross_site = headers.get("sec-fetch-site", "").lower() == "cross-site"
            if (origin is not None and not origin_allowed(origin, host)) or (
                origin is None and cross_site
            ):
                await _forbidden("Cross-origin requests are not allowed.")(scope, receive, send)
                return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out.setdefault("x-content-type-options", "nosniff")
                if editor:
                    out.setdefault("content-security-policy", editor_csp(host))
                    out.setdefault("referrer-policy", "no-referrer")
            await send(message)

        await self.app(scope, receive, send_with_headers)
