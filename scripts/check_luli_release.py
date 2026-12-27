"""Exercise the staged and public reader with real HTTP and check the exact index."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import urlencode, urljoin

from playwright.sync_api import expect, sync_playwright


def check(base):
    payload = Path("_site/data/qing-luli.json").read_bytes()
    rows = {r["id"]: r for r in json.loads(payload)}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("google-chrome") or shutil.which("chromium"))
        page = browser.new_page()
        problems = []
        page.on("pageerror", lambda error: problems.append(str(error)))
        # DevTools can evict large responses before Playwright calls body().
        # Hash a clone of the reader's own first fetch, including on cache hits.
        page.add_init_script("""
          const originalFetch = window.fetch.bind(window);
          window.fetch = async (...args) => {
            const response = await originalFetch(...args);
            if (!window.luliDigest && new URL(response.url, location.href).pathname.endsWith('/data/qing-luli.json')) {
              window.luliDigest = response.clone().arrayBuffer()
                .then(bytes => crypto.subtle.digest('SHA-256', bytes))
                .then(hash => Array.from(new Uint8Array(hash)));
            }
            return response;
          };
        """)
        query = urlencode({"q": next(iter(rows.values()))["name"]})
        with page.expect_response(lambda r: r.url.split("?")[0].endswith("/data/qing-luli.json"), timeout=90000) as req:
            page.goto(urljoin(base, "luli.html") + "?" + query, timeout=90000)
        assert req.value.ok, req.value.status
        page.wait_for_function("() => !!window.luliDigest", timeout=90000)
        actual = bytes(page.evaluate("() => window.luliDigest"))
        assert actual == hashlib.sha256(payload).digest(), "Reader loaded a different Lüli index"
        expect(page.locator("#results .witness").first).to_be_visible(timeout=30000)
        for key in ("jc-285-213", "jc-292-295", "jc-415-173", "jc-026-107"):
            row = rows.get(key)
            if not row or not row.get("short_place"):
                continue
            page.fill("#q", row["name"] + " " + row["short_place"])
            expect(page.locator("#results #" + key)).to_be_visible(timeout=15000)
            expect(page.locator("#results")).to_contain_text(row["short_place"])
        assert not problems, problems
        browser.close()
    print("Checked", len(rows), "Lüli records and reader search at", base)


if __name__ == "__main__":
    check(sys.argv[1])
