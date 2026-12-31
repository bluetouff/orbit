#!/usr/bin/env python3
"""Loopback-only development preview using Orbit's public snapshot and logos.

No provider credentials or API requests. Existing timestamps are preserved.
Only web assets are served, never repository files or environment files.
"""
import argparse
import http.server
import json
import mimetypes
import os
from pathlib import Path
import re
import ssl
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict

WEB = Path(__file__).resolve().parents[1] / "web"
ORIGIN = "https://orbit.l0g.fr"


def read_regular(file, limit):
    fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected a regular file")
        body = stream.read(limit + 1)
        if len(body) > limit:
            raise ValueError("File too large")
        return body


def web_asset(relative):
    name = Path(relative.lstrip("/"))
    if any(part.startswith(".") for part in name.parts):
        return None
    file = WEB / name
    if file.is_dir():
        file = file / "index.html"
    # Check the final entry page as well as every intermediate directory.
    if file.resolve(strict=True) != file:
        return None
    screenshot = file.parent == WEB / "screens" and file.suffix == ".webp"
    if not screenshot and file.suffix not in {".html", ".js", ".css", ".svg"}:
        return None
    content_type = "image/webp" if screenshot else mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    return read_regular(file, 6_000_000), content_type


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PublicCache:
    def __init__(self, snapshot_file=None, logo_dir=None):
        self.snapshot_file = snapshot_file
        self.logo_dir = logo_dir
        self.lock = threading.Lock()
        self.snapshot_lock = threading.Lock()
        self.downloads = threading.BoundedSemaphore(6)
        self.snapshot = None
        self.attempted = 0
        self.logos = OrderedDict()
        self.opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def fetch(self, path, limit):
        request = urllib.request.Request(ORIGIN + path, headers={"User-Agent": "Orbit2-local-preview/1.0"})
        with self.opener.open(request, timeout=10) as response:
            body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("Response too large")
        return body

    def get(self, path):
        if path == "/data.json":
            if self.snapshot_file:
                try:
                    raw = read_regular(self.snapshot_file, 6_000_000)
                    if not isinstance(json.loads(raw).get("coins"), list):
                        raise ValueError("Invalid snapshot")
                    return raw, "application/json"
                except (OSError, ValueError, AttributeError, RecursionError):
                    return None, "application/json"
            with self.snapshot_lock:
                if time.monotonic() - self.attempted > 30:
                    self.attempted = time.monotonic()
                    try:
                        raw = self.fetch(path, 6_000_000)
                        if not isinstance(json.loads(raw).get("coins"), list):
                            raise ValueError("Invalid snapshot")
                        self.snapshot = raw
                    except (OSError, ValueError, AttributeError, RecursionError):
                        pass
                return self.snapshot, "application/json"
        if re.fullmatch(r"/logos/[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}\.png", path):
            if self.logo_dir:
                file = self.logo_dir / path.rsplit("/", 1)[-1]
                try:
                    return read_regular(file, 2_000_000), "image/png"
                except (OSError, ValueError):
                    return None, "image/png"
            with self.downloads:
                with self.lock:
                    if path in self.logos:
                        return self.logos[path], "image/png"
                try:
                    raw = self.fetch(path, 250_000)
                except (OSError, ValueError):
                    raw = None
                with self.lock:
                    self.logos[path] = raw
                    if len(self.logos) > 100:
                        self.logos.popitem(last=False)
                return raw, "image/png"
        return None, "text/plain"


class Handler(http.server.BaseHTTPRequestHandler):
    cache = PublicCache()
    slinky = False
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
            self.send_error(403)
            return
        try:
            url = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(url.path, errors="strict")
            if url.scheme or url.netloc or "\0" in path:
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/web/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not path.startswith("/web/"):
            self.send_error(404)
            return
        relative = path[4:]
        if self.slinky and relative in ("/slinky_bubbles.js", "/slinky_bubbles.css", "/slinky_tao.js"):
            body = read_regular(Path(__file__).with_name(relative[1:]), 50_000)
            content_type = "text/javascript" if relative.endswith(".js") else "text/css"
        elif relative == "/data.json" or relative.startswith("/logos/"):
            body, content_type = self.cache.get(relative)
        else:
            try:
                asset = web_asset(relative)
            except (OSError, ValueError, RuntimeError):
                asset = None
            if asset is None:
                self.send_error(404)
                return
            body, content_type = asset
            if self.slinky and relative in ("/", "/index.html"):
                body = body.replace(b"</head>", b'<link rel="stylesheet" href="slinky_bubbles.css">'
                                    b'<script src="slinky_tao.js" defer></script>'
                                    b'<script src="slinky_bubbles.js" defer></script></head>', 1)
        if body is None:
            self.send_error(503, "Public source unavailable")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *_):
        pass


class PreviewServer(http.server.ThreadingHTTPServer):
    request_queue_size = 128


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--snapshot", type=Path, help="Read a real local snapshot instead of the public feed")
    parser.add_argument("--logos", type=Path, help="Directory of local provider logos")
    parser.add_argument("--slinky", action="store_true", help="Enable browser-only import of a private spread report")
    args = parser.parse_args()
    Handler.slinky = args.slinky
    Handler.cache = PublicCache(args.snapshot.resolve() if args.snapshot else None, args.logos.resolve() if args.logos else None)
    server = PreviewServer(("127.0.0.1", args.port), Handler)
    print(f"Orbit2 preview: http://127.0.0.1:{server.server_port}/web/", flush=True)
    print("Data: local snapshot; original timestamps preserved." if args.snapshot else "Data: public orbit.l0g.fr snapshot, cached for 30s. No direct provider requests.", flush=True)
    server.serve_forever()
