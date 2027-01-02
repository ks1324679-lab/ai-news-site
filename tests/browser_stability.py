"""Local Chromium regression tests; no API calls, no external page requests.

Run after generating docs/index.html:
    python tests/browser_stability.py
Set CHROMIUM_EXECUTABLE if using a system Chromium instead of Playwright's.
"""
import functools
import http.server
import json
import os
from pathlib import Path
import threading
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DATES = json.loads((DOCS / "data/index.json").read_text())["dates"]
assert len(DATES) >= 3
latest, older, oldest = DATES[:3]


def data(date):
    return json.loads((DOCS / f"data/news_{date}.json").read_text())


def check_date(page, date):
    from datetime import datetime
    expected = sorted(data(date)["articles"], key=lambda a: datetime.fromisoformat(a["published"]), reverse=True)
    expect(page.locator("#date-select")).to_have_value(date)
    expect(page.locator("#article-count")).to_have_text(f"📰 {len(expected)}件の記事")
    ids = page.locator(".news-card").evaluate_all("(cards) => cards.map(card => card.id)")
    assert ids == ["card-" + a["id"] for a in expected], (date, ids[:3])


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def main():
    handler = functools.partial(QuietHandler, directory=str(DOCS))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/"
    try:
        with sync_playwright() as p:
            args = {"headless": True}
            if os.getenv("CHROMIUM_EXECUTABLE"):
                args["executable_path"] = os.environ["CHROMIUM_EXECUTABLE"]
            browser = p.chromium.launch(**args)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            page.goto(base, wait_until="domcontentloaded")
            check_date(page, latest)
            print("PASS: initial archive sorted by UTC time")

            # Hold the older request until the newer request has rendered.
            waiting = []
            page.route(f"**/data/news_{older}.json", lambda route: waiting.append(route))
            page.select_option("#date-select", older)
            page.wait_for_timeout(150)
            assert waiting
            page.select_option("#date-select", oldest)
            check_date(page, oldest)
            waiting.pop().fulfill(json=data(older))
            page.wait_for_timeout(150)
            check_date(page, oldest)
            print("PASS: stale successful response cannot overwrite current date")

            # An old request returning 404 must not overwrite a valid current grid either.
            page.select_option("#date-select", older)
            page.wait_for_timeout(150)
            assert waiting
            page.select_option("#date-select", latest)
            check_date(page, latest)
            waiting.pop().fulfill(status=404, body="missing")
            page.wait_for_timeout(150)
            check_date(page, latest)
            print("PASS: stale error cannot overwrite current date")
            page.unroute(f"**/data/news_{older}.json")

            # Repeated date switches cannot accumulate filter listeners.
            for date in (older, oldest, latest, older, latest):
                page.select_option("#date-select", date)
                check_date(page, date)
            page.evaluate("""() => {
                window.badgeWrites = 0;
                new MutationObserver(records => window.badgeWrites += records.length)
                    .observe(document.getElementById('article-count'), {childList: true});
            }""")
            category = data(latest)["articles"][0]["category"]
            page.locator(".filter-btn").filter(has_text=category).first.click()
            expected = sum(a["category"] == category for a in data(latest)["articles"])
            expect(page.locator("#article-count")).to_have_text(f"📰 {expected}件の記事")
            assert page.locator(".news-card:not(.hidden)").count() == expected
            assert page.evaluate("window.badgeWrites") == 1
            page.locator("#filter-all").click()
            check_date(page, latest)
            print("PASS: filtering shows correct count with one handler after multiple date changes")

            page.select_option("#date-select", oldest)
            check_date(page, oldest)
            assert urlsplit(page.url).query == f"date={oldest}"
            page.reload(wait_until="domcontentloaded")
            check_date(page, oldest)
            page.select_option("#date-select", latest)
            check_date(page, latest)
            page.go_back(wait_until="domcontentloaded")
            check_date(page, oldest)
            page.go_forward(wait_until="domcontentloaded")
            check_date(page, latest)
            from datetime import datetime, timedelta, timezone
            stamp = datetime.fromisoformat(data(latest)["generated_at"]).astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
            expect(page.locator("#updated-at")).to_have_text("🕐 更新: " + stamp)
            print("PASS: shareable date, reload, back/forward, selected edition timestamp")

            # Current failure clears count, and next selection recovers.
            page.route(f"**/data/news_{older}.json", lambda route: route.fulfill(status=404))
            page.select_option("#date-select", older)
            expect(page.locator(".empty-state")).to_contain_text("データが見つかりません")
            expect(page.locator("#article-count")).to_have_text("📰 0件の記事")
            page.select_option("#date-select", latest)
            check_date(page, latest)
            page.unroute(f"**/data/news_{older}.json")
            print("PASS: current failure clears stale count and recovers")

            fixture = {"date": older, "generated_at": "2027-01-01T00:00:00Z", "articles": [{
                "id": "safe", "title": "<img src=x onerror=alert(1)>", "summary": 'raw <script>alert(1)</script>',
                "category": "その他", "source": 'bad" source', "published": "2027-01-01T19:38:00+00:00",
                "summary_status": "fallback", "url": "javascript:alert(1)", "thumbnail": "javascript:alert(1)"
            }]}
            page.route(f"**/data/news_{older}.json", lambda route: route.fulfill(json=fixture))
            page.select_option("#date-select", older)
            expect(page.locator(".summary-warning")).to_contain_text("日本語要約未取得")
            expect(page.locator(".card-date")).to_have_text("2027-01-02")
            assert page.locator(".card-title img").count() == 0
            assert page.locator(".news-card a").count() == 0
            assert not errors, errors
            print("PASS: fallback warning, JST date and unsafe content treated as text")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
