"""The pages in a real browser: nothing wider than the screen, no script errors, and the filters, links and buttons work.
Skipped when Playwright or a browser is not installed: pip install -e ".[ui]" && playwright install chromium"""
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

PAGES = ["/", "/overview", "/sales", "/purchases", "/bank", "/receivables", "/receivables?tab=suppliers", "/vat", "/findings",
         "/findings?rule=S01", "/assistant?tool=daily_brief", "/how-it-works", "/assumptions", "/made-to-fit", "/search?q=Δούκας",
         "/doc/1", "/partner/1", "/month/2026-11", "/chase", "/entries", "/deliveries", "/clients"]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    d = tmp_path_factory.mktemp("ui")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, TALLY_DATABASE_URL=f"sqlite:///{d / 'ui.db'}", TALLY_AUDIT_LOG=str(d / "a.jsonl"), DEMO_MODE="0")
    cli = [sys.executable, "-m", "tally.cli"]
    subprocess.run([*cli, "seed"], env=env, check=True, capture_output=True)
    p = subprocess.Popen([*cli, "serve", "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url + "/assumptions", timeout=2)
                break
            except OSError:
                time.sleep(0.1)
        yield url
    finally:
        p.terminate()
        p.wait(10)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        for kw in ({}, {"channel": "chrome"}):
            try:
                b = p.chromium.launch(**kw)
                break
            except sync_api.Error:
                continue
        else:
            pytest.skip("no browser: playwright install chromium")
        yield b
        b.close()


@pytest.fixture
def page(browser, server):
    ctx = browser.new_context(base_url=server, viewport={"width": 1366, "height": 850})
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    yield pg
    ctx.close()


@pytest.mark.parametrize("width", [1366, 820, 390])
def test_no_page_is_wider_than_the_screen(page, width):
    page.set_viewport_size({"width": width, "height": 850})
    for path in PAGES:
        assert page.goto(path, wait_until="domcontentloaded").status == 200, path
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0, path
    assert page.errors == []


def test_bank_search_and_account_filter(page):
    page.goto("/bank")
    page.fill("input[name=q]", "1.840,00")
    page.click(".filters button")
    assert page.locator("tr[id^=t]").count() >= 1
    page.goto("/bank?status=issues")
    page.select_option("select[name=account]", "3")  # submits by itself
    page.wait_for_url("**account=3**")
    accounts = set(page.locator("tr[id^=t] td:nth-child(2)").all_inner_texts())
    assert accounts == {"Επιταγών"} and page.locator("main .tabs [aria-current]").inner_text() == "Με εύρημα"


def test_language_switch_stays_on_the_filtered_list(page):
    page.goto("/sales?status=issues")
    rows = page.locator("table").last.locator("tbody tr").count()
    page.click(".lang a[lang=en]")
    assert page.locator("h1").inner_text() == "Sales" and "status=issues" in page.url
    assert page.locator("table").last.locator("tbody tr").count() == rows


def test_from_a_finding_to_the_document_and_the_customer(page):
    page.goto("/findings?rule=S01")
    link = page.locator("main td a[href*='/doc/']").first
    code = link.inner_text()
    link.click()
    assert page.locator("h1").inner_text().startswith(code)
    page.click(".page-head a[href*='/partner/']")
    assert code in page.content()


def test_excel_download_follows_the_filter(page):
    page.goto("/findings?area=bank")
    with page.expect_download() as d:
        page.click("a:text-is('Excel')")
    lines = d.value.path().read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) > 1 and all(ln.startswith("B") for ln in lines[1:])


def test_assistant_tool_runs(page):
    page.goto("/assistant")
    page.select_option("select[name=tool]", "obligations")
    page.click(".filters button")
    assert "VAT return" in page.locator("pre.tool-out").last.inner_text()


def test_run_and_new_data_buttons(page):
    page.goto("/")
    before = page.locator(".figure .v").first.inner_text()
    page.click("text=Εκτέλεση συμφωνίας")
    page.wait_for_load_state()
    assert page.locator(".figure .v").first.inner_text() == before
    page.click("text=Νέα δεδομένα")
    page.wait_for_load_state()
    page.goto("/how-it-works")
    found, planted = page.locator(".verified").inner_text().split(":")[1].split("/")
    assert found.strip() == planted.strip()


def test_descriptions_show_on_hover_and_keyboard_only(page):
    page.goto("/findings?rule=S01")
    tip = page.locator("#tip")
    host = page.locator("td .about").first
    assert not tip.is_visible()
    host.hover()
    tip.wait_for(state="visible")
    assert "MARK" in tip.inner_text() and host.get_attribute("aria-describedby") == "tip"
    page.keyboard.press("Escape")
    assert not tip.is_visible()
    page.mouse.move(0, 0)
    page.locator(".filters select").last.focus()
    for _ in range(3):  # the table, then the first finding
        page.keyboard.press("Tab")
        if tip.is_visible():
            break
    assert tip.is_visible()


def test_descriptions_stay_inside_the_screen_on_a_phone(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto("/findings?area=bank")
    page.locator("td .about").first.click()
    box = page.locator("#tip").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
