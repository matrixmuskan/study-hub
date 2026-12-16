#!/usr/bin/env python3
"""Proof test that tools/sh_browsercheck.py and tools/sh_netguard.py block all outside network requests.

Serves a throwaway fixture content page on 127.0.0.1 that mimics a decrypted page with a fake scores token
and the real score logger (assets/js/shlog.js + assets/js/sh.js), then:
  1. Unit-checks sh_netguard.is_local_url and host-only redaction (no full URLs, query strings, or tokens).
  2. Runs tools/sh_browsercheck.py against the served fixture and asserts exit 0, page check status 'ok',
     outside requests to api.github.com aborted and counted, and no token or query string printed.
  3. Runs an in-process guarded Playwright context on the same fixture and asserts 0 score writes succeeded
     (SHLog.flush returns sent=0, stopped=0; queue item remains unsent) and all outside requests were aborted.
  4. Runs a negative self-test WITHOUT the guard against an RFC 2606 .invalid host, proving that without
     sh_netguard the score logger actually attempts the outside PUT request on the network.

Uses only a made-up fake token string; never reads STUDY_HUB_SCORES_TOKEN or any secret.
Browser: Playwright's Chromium, else google-chrome. Usage: python3 tools/test_browsercheck_net.py
"""
import json, os, shutil, subprocess, sys, tempfile
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sh_browsercheck as BC
import sh_lib as L
import sh_netguard as NG

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE_TOKEN = "sh_fake_test_token_do_not_use_0000"
FAKE_QUERY_SECRET = "FAKE_QUERY_SECRET_9999"
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, (": " + info) if info and not ok else ""))


def build_fixture(rel, api_host=None):
    """Build a throwaway decrypted-like content page with real shlog.js + sh.js and a fake token."""
    data = {
        "grade": "G3",
        "subject": "WW",
        "id": "NetGuardFixture",
        "log": True,
        "token": "__SH_SCORES_TOKEN__",
        "quizzes": [{
            "kind": "mock",
            "mode": "test",
            "questions": [{
                "id": "q1-1",
                "q": "2 + 2 = ?",
                "options": ["3", "4"],
                "answer": 1,
            }],
        }],
    }
    trigger = (
        "<script>"
        "window.__flushDone = new Promise(function(resolve){"
        "  document.addEventListener('DOMContentLoaded', function(){"
        "    try { localStorage.removeItem('shlog_queue'); } catch(e) {}"
        "    SHLog.record({kind:'mock', score:1, total:1, missed:[]});"
        "    fetch('https://example.invalid/leak-check?token=" + FAKE_QUERY_SECRET + "').catch(function(){});"
        "    Promise.resolve(SHLog.flush()).then(resolve);"
        "  });"
        "});"
        "</script>"
    )
    body = '<section class="sh-wrap"><h1>NetGuard Fixture</h1><div id="quiz-0" data-sh-quiz="0"></div></section>'
    html = L.page(rel, "NetGuard Fixture", body, code="WW", data=data, log=True)
    html = html.replace("__SH_SCORES_TOKEN__", FAKE_TOKEN)
    if api_host:
        html = html.replace("https://api.github.com/", "https://%s/" % api_host)
    html = html.replace("</body>", trigger + "\n</body>", 1)
    return html


def run_unit_checks():
    check("is_local_url allows http://127.0.0.1 with port",
          NG.is_local_url("http://127.0.0.1:8123/G3/WW/Test/", allow_loopback=True, allow_file=False))
    check("is_local_url allows https://localhost with port",
          NG.is_local_url("https://localhost:8443/index.html", allow_loopback=True, allow_file=False))
    check("is_local_url allows data: and blob:",
          NG.is_local_url("data:image/png;base64,AAAA", allow_loopback=False, allow_file=False)
          and NG.is_local_url("blob:http://127.0.0.1:8000/abc", allow_loopback=False, allow_file=False))
    check("is_local_url respects allow_file flag",
          NG.is_local_url("file:///tmp/a.html", allow_loopback=False, allow_file=True)
          and not NG.is_local_url("file:///tmp/a.html", allow_loopback=False, allow_file=False))
    check("is_local_url respects allow_loopback flag",
          not NG.is_local_url("http://127.0.0.1:8000/", allow_loopback=False, allow_file=True))
    check("is_local_url blocks outside hosts and spoofing lookalikes",
          not any(NG.is_local_url(u, allow_loopback=True, allow_file=True) for u in (
              "https://api.github.com/repos/matrixmuskan/study-hub-scores/contents/x",
              "http://localhost.evil.com/",
              "http://127.0.0.1.evil.com/",
              "http://127.0.0.1@evil.com/",
              "https://example.invalid/?token=" + FAKE_QUERY_SECRET,
          )))
    g = NG.NetGuard()
    g.record_abort("https://api.github.com/repos/x/y?token=" + FAKE_TOKEN)
    g.record_abort("https://example.invalid/secret?token=" + FAKE_QUERY_SECRET)
    fmt = g.format_hosts()
    check("NetGuard stores and formats only counts and hosts (no query strings or tokens)",
          g.total == 2
          and g.hosts == {"api.github.com": 1, "example.invalid": 1}
          and FAKE_TOKEN not in fmt
          and FAKE_QUERY_SECRET not in fmt
          and "?" not in fmt
          and "/repos/" not in fmt,
          fmt)


def main():
    from playwright.sync_api import sync_playwright

    run_unit_checks()

    d = tempfile.mkdtemp(prefix="sh-netguard-test.")
    srv = None
    try:
        site = os.path.join(d, "site")
        rel = "G3/WW/NetGuardFixture/index.html"
        page_path = os.path.join(site, rel)
        os.makedirs(os.path.dirname(page_path), exist_ok=True)
        open(page_path, "w", encoding="utf-8").write(build_fixture(rel))

        # Minimal hub pages so breadcrumb links in the fixture return HTTP 200 during sh_browsercheck
        for hub in ("index.html", "G3/index.html", "G3/WW/index.html"):
            hp = os.path.join(site, hub)
            os.makedirs(os.path.dirname(hp), exist_ok=True)
            open(hp, "w", encoding="utf-8").write("<!doctype html><title>Hub</title>")

        # Negative self-test fixture targeting RFC 2606 .invalid host (never contacts real internet)
        neg_rel = "G3/WW/NetGuardNeg/index.html"
        neg_path = os.path.join(site, neg_rel)
        os.makedirs(os.path.dirname(neg_path), exist_ok=True)
        open(neg_path, "w", encoding="utf-8").write(build_fixture(neg_rel, api_host="scores-sink.invalid"))

        # 1. Run tools/sh_browsercheck.py on the fixture with real api.github.com logger target
        report = os.path.join(d, "bc.json")
        r = subprocess.run(
            [sys.executable, os.path.join(HERE, "sh_browsercheck.py"),
             "--root", site, "--pages", rel, "--json", report],
            capture_output=True, text=True, timeout=120,
        )
        combined = r.stdout + "\n" + r.stderr
        rows = json.load(open(report, encoding="utf-8")) if os.path.exists(report) else []
        page_rows = [x for x in rows if x["type"] == "page"]
        broken = [x for x in rows if x["status"] != "ok"]
        check("sh_browsercheck exits 0 with page status 'ok' and 0 broken checks",
              r.returncode == 0 and len(page_rows) == 1 and page_rows[0]["status"] == "ok" and not broken,
              combined[-500:])
        check("sh_browsercheck prints per-page and summary aborted counts with host names",
              "netguard G3/WW/NetGuardFixture/:" in r.stderr
              and "api.github.com=" in r.stderr
              and "example.invalid=" in r.stderr
              and "outside requests aborted" in r.stdout
              and "api.github.com=" in r.stdout,
              combined[-500:])
        check("sh_browsercheck output never prints tokens, paths, or query strings",
              FAKE_TOKEN not in combined
              and FAKE_QUERY_SECRET not in combined
              and "/repos/matrixmuskan/study-hub-scores/" not in combined
              and "/leak-check" not in combined,
              combined[-500:])

        # 2. In-process verification: 0 score writes succeeded with guard, and negative self-test without guard
        base, srv = BC.serve(site)
        with sync_playwright() as pw:
            br, _ = BC.launch(pw)

            # 2a. Guarded context on the real api.github.com fixture
            ctx = br.new_context(viewport={"width": 1280, "height": 900})
            guard = NG.install_local_only(ctx, allow_loopback=True, allow_file=False)
            pg = ctx.new_page()
            failed_guarded = []
            pg.on("requestfailed", lambda req: failed_guarded.append((urlparse(req.url).hostname, req.failure or "")))
            pg.goto(base + rel, wait_until="load", timeout=60000)
            flush_res = pg.evaluate("() => window.__flushDone")
            q_len = pg.evaluate("() => JSON.parse(localStorage.getItem('shlog_queue') || '[]').length")
            check("guarded context: all outside requests aborted and counted (api.github.com and example.invalid)",
                  guard.total >= 2
                  and guard.hosts.get("api.github.com", 0) >= 1
                  and guard.hosts.get("example.invalid", 0) >= 1,
                  "total=%d hosts=%r" % (guard.total, guard.hosts))
            check("guarded context: 0 score writes succeeded (sent=0, stopped=0, item stays queued)",
                  isinstance(flush_res, dict) and flush_res.get("sent") == 0 and flush_res.get("stopped") == 0 and q_len >= 1,
                  "flush=%r queue=%d" % (flush_res, q_len))
            check("guarded context: api.github.com request failed via route abort (ERR_FAILED)",
                  any(h == "api.github.com" and "ERR_FAILED" in f for h, f in failed_guarded),
                  str(failed_guarded))
            pg.close()
            ctx.close()

            # 2b. Negative self-test: WITHOUT the guard, the outside PUT request IS attempted
            ctx_open = br.new_context(viewport={"width": 1280, "height": 900})
            pg_open = ctx_open.new_page()
            attempted = []
            failed_open = []
            pg_open.on("request", lambda req: attempted.append((req.method, urlparse(req.url).hostname))
                       if urlparse(req.url).hostname == "scores-sink.invalid" else None)
            pg_open.on("requestfailed", lambda req: failed_open.append((urlparse(req.url).hostname, req.failure or ""))
                       if urlparse(req.url).hostname == "scores-sink.invalid" else None)
            pg_open.goto(base + neg_rel, wait_until="load", timeout=60000)
            pg_open.evaluate("() => window.__flushDone")
            check("negative self-test (no guard): outside PUT request to scores-sink.invalid is attempted on the network",
                  ("PUT", "scores-sink.invalid") in attempted
                  and any(h == "scores-sink.invalid" and "ERR_FAILED" not in f for h, f in failed_open),
                  "attempted=%r failed=%r" % (attempted, failed_open))
            pg_open.close()
            ctx_open.close()

            br.close()
    finally:
        if srv is not None:
            srv.shutdown()
        shutil.rmtree(d, ignore_errors=True)

    print("browsercheck netguard tests: %d failed" % bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
