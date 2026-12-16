#!/usr/bin/env python3
"""Headless Chromium check for hub page filters and .sh-row[hidden] computed CSS display.

Builds a throwaway subject hub page fixture using tools/build_index.py and tools/sh_lib.py (inlining the real
assets/css/sh.css and assets/js/sh.js), loads it in headless Chromium, applies each filter, and asserts that every
row with the hidden attribute has computed display 'none' (and every non-hidden row is visible).

Also runs negative self-tests proving the check fails if .sh-row[hidden]{display:none} is removed or overridden by
a later CSS rule.
Browser: Playwright's Chromium, else google-chrome. Usage: python3 tools/test_hub_browser.py
"""
import datetime as dt, os, re, shutil, sys, tempfile
from urllib.parse import urlparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_index as B
import sh_lib as L

bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, (": " + info) if info and not ok else ""))


def build_hub_fixture():
    today = dt.date.today()
    past = (today - dt.timedelta(days=30)).isoformat()
    soon = (today + dt.timedelta(days=30)).isoformat()
    items = [
        {"grade": "G3", "subject": "LA", "title": "Past Chapter", "path": "G3/LA/Past/", "test_date": past},
        {"grade": "G3", "subject": "LA", "title": "Upcoming Chapter", "path": "G3/LA/Soon/", "test_date": soon},
        {"grade": "G3", "subject": "LA", "title": "Undated Chapter", "path": "G3/LA/None/", "test_date": ""},
    ]
    s = L.subject("LA")
    lid = "list"
    seg = ('<div class="sh-tabsbar"><div class="sh-wrap"><div class="sh-seg" role="group" aria-label="Show" data-sh-filter="%s">'
           '<button type="button" data-f="all" aria-selected="true">All</button>'
           '<button type="button" data-f="soon" aria-selected="false">Coming up</button>'
           '<button type="button" data-f="past" aria-selected="false">Done</button>'
           '<button type="button" data-f="none" aria-selected="false">Any time</button></div></div></div>') % lid
    body = B.hero(L.grade_name("G3"), s["name"], "3 pages.", s["mono"])
    body += seg + ('<section class="sh-wrap sh-section"><ul class="sh-list" id="%s">%s</ul>'
                   '<p class="sh-empty" hidden>Nothing here.</p></section>') % (
        lid, "".join(B.row(x, "../../") for x in items)
    )
    return L.page("G3/LA/index.html", s["name"], body, code="LA")


def inspect_filters(pg):
    """Apply each filter and return a list of problems if any hidden row does not have computed display 'none'."""
    problems = []
    for flt in ("soon", "past", "none", "all"):
        pg.locator('[data-sh-filter="list"] button[data-f="%s"]' % flt).click()
        rows = pg.evaluate("""() => Array.from(document.querySelectorAll('#list .sh-row')).map(r => ({
          title: (r.querySelector('.sh-row__title') || {}).textContent || '',
          when: r.getAttribute('data-when'),
          hasHidden: r.hasAttribute('hidden'),
          display: getComputedStyle(r).display
        }))""")
        if len(rows) != 3:
            problems.append("filter %s: expected 3 rows, got %d" % (flt, len(rows)))
            continue
        hidden_rows = [r for r in rows if r["hasHidden"]]
        visible_rows = [r for r in rows if not r["hasHidden"]]
        if flt == "all":
            if hidden_rows:
                problems.append("filter all: expected 0 hidden rows, got %d" % len(hidden_rows))
        else:
            if len(hidden_rows) != 2 or len(visible_rows) != 1:
                problems.append("filter %s: expected 2 hidden and 1 visible row, got %d hidden and %d visible" % (
                    flt, len(hidden_rows), len(visible_rows)))
        for r in hidden_rows:
            if r["display"] != "none":
                problems.append("filter %s: hidden row '%s' has computed display '%s' (expected 'none')" % (
                    flt, r["title"], r["display"]))
        for r in visible_rows:
            if r["display"] == "none":
                problems.append("filter %s: visible row '%s' has computed display 'none'" % (flt, r["title"]))
    return problems


def launch_chrome(pw):
    try:
        return pw.chromium.launch()
    except Exception:
        chrome = shutil.which("google-chrome") or "/usr/bin/google-chrome"
        return pw.chromium.launch(executable_path=chrome)


def offline_context(br, **kwargs):
    blocked = []
    ctx = br.new_context(**kwargs)

    def handle(route):
        url = route.request.url
        if urlparse(url).scheme in ("file", "data", "blob"):
            route.continue_()
        else:
            blocked.append(url)
            route.abort()

    ctx.route("**/*", handle)
    return ctx, blocked


def main():
    from playwright.sync_api import sync_playwright
    d = tempfile.mkdtemp(prefix="sh-hub-browser.")
    try:
        html = build_hub_fixture()
        good_path = os.path.join(d, "hub.html")
        open(good_path, "w", encoding="utf-8").write(html)

        removed_html, count = re.subn(r"\.sh-row\[hidden\]\s*\{[^}]*\}", "", html)
        check("negative fixture removes .sh-row[hidden] rule from sh.css", count >= 1, "removed %d" % count)
        removed_path = os.path.join(d, "hub-removed.html")
        open(removed_path, "w", encoding="utf-8").write(removed_html)

        override_html = html.replace("</head>", "<style>.sh-row[hidden]{display:flex}</style></head>", 1)
        override_path = os.path.join(d, "hub-override.html")
        open(override_path, "w", encoding="utf-8").write(override_html)

        net_path = os.path.join(d, "net-check.html")
        open(net_path, "w", encoding="utf-8").write(
            '<!doctype html><meta charset="utf-8"><script>'
            'window.__fetchResult = fetch("https://example.invalid/").then(() => "ok", () => "aborted");'
            '</script>'
        )

        with sync_playwright() as pw:
            br = launch_chrome(pw)
            ctx, blocked = offline_context(br)

            pg = ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto("file://" + good_path)
            pg.wait_for_selector("#list .sh-row", state="attached")
            probs = inspect_filters(pg)
            check("built hub fixture: filtered-out .sh-row[hidden] rows have computed display 'none' for all filters",
                  not probs, "; ".join(probs[:3]))
            check("built hub fixture: no script errors", not errs, "; ".join(errs[:3]))
            pg.close()

            pg_rem = ctx.new_page()
            pg_rem.goto("file://" + removed_path)
            pg_rem.wait_for_selector("#list .sh-row", state="attached")
            rem_probs = inspect_filters(pg_rem)
            check("negative self-test: check fails when .sh-row[hidden]{display:none} is removed",
                  bool(rem_probs) and any("computed display 'flex'" in p for p in rem_probs),
                  "; ".join(rem_probs[:3]) or "no problems reported")
            pg_rem.close()

            pg_ov = ctx.new_page()
            pg_ov.goto("file://" + override_path)
            pg_ov.wait_for_selector("#list .sh-row", state="attached")
            ov_probs = inspect_filters(pg_ov)
            check("negative self-test: check fails when .sh-row[hidden] is overridden by a later rule",
                  bool(ov_probs) and any("computed display 'flex'" in p for p in ov_probs),
                  "; ".join(ov_probs[:3]) or "no problems reported")
            pg_ov.close()

            pg_net = ctx.new_page()
            pg_net.goto("file://" + net_path)
            fetch_res = pg_net.evaluate("() => window.__fetchResult")
            check("offline context self-check: non-local https request is aborted and counted",
                  fetch_res == "aborted" and "https://example.invalid/" in blocked,
                  "result=%r blocked=%r" % (fetch_res, blocked))
            pg_net.close()

            ctx.close()
            br.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("hub browser tests: %d failed" % bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
