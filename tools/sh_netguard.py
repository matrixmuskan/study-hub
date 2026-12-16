"""Playwright network guard: allow only local requests and abort everything else.

Used by tools/sh_browsercheck.py and the headless Chromium tests so pages with
embedded score tokens or external references never reach the network during
local checks or tests. Records only counts and hostnames (never full URLs,
query strings, or tokens).
"""
from urllib.parse import urlparse

LOOPBACK_HOSTS = frozenset(("127.0.0.1", "localhost"))


def _safe_host(url):
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if host:
        return host
    return (u.scheme or "unknown").lower()


def is_local_url(url, allow_loopback=True, allow_file=True, allow_origins=None):
    u = urlparse(url)
    scheme = (u.scheme or "").lower()
    if scheme in ("data", "blob"):
        return True
    if allow_file and scheme == "file":
        return True
    if scheme in ("http", "https"):
        host = (u.hostname or "").lower()
        if allow_loopback and host in LOOPBACK_HOSTS:
            return True
        if allow_origins and (scheme, host, u.port) in allow_origins:
            return True
    return False


class NetGuard:
    """Counter for aborted non-local requests. Stores only counts and hostnames."""

    def __init__(self):
        self.total = 0
        self.hosts = {}
        self.page_total = 0
        self.page_hosts = {}

    def record_abort(self, url):
        host = _safe_host(url)
        self.total += 1
        self.hosts[host] = self.hosts.get(host, 0) + 1
        self.page_total += 1
        self.page_hosts[host] = self.page_hosts.get(host, 0) + 1

    def reset_page(self):
        self.page_total = 0
        self.page_hosts = {}

    def snapshot_page(self):
        return self.page_total, dict(self.page_hosts)

    def format_hosts(self, hosts=None):
        h = self.hosts if hosts is None else hosts
        return ", ".join("%s=%d" % (k, h[k]) for k in sorted(h))


def install_local_only(context, allow_loopback=True, allow_file=True, allow_origins=None):
    """Route '**/*' on a Playwright context to allow only local URLs and abort all others.

    Returns a NetGuard counter tracking total and per-page aborted requests (counts and hosts only).
    """
    origins = None
    if allow_origins:
        origins = frozenset((s.lower(), (h or "").lower(), p) for s, h, p in allow_origins)
    guard = NetGuard()

    def handle(route):
        url = route.request.url
        if is_local_url(url, allow_loopback=allow_loopback, allow_file=allow_file, allow_origins=origins):
            try:
                route.continue_()
            except Exception:
                pass
        else:
            guard.record_abort(url)
            try:
                route.abort()
            except Exception:
                pass

    context.route("**/*", handle)
    return guard
