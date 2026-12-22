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

PAGES = ["/", "/overview", "/sales", "/purchases", "/bank", "/triple", "/receivables", "/receivables?tab=suppliers", "/vat", "/findings",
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
    accounts = set(page.locator("tr[id^=t] td:nth-child(3)").all_inner_texts())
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
    page.locator("thead .about").first.click()
    box = page.locator("#tip").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390


def _open_count(page) -> int:
    return int(page.locator("[data-count=findings]").inner_text())


def test_decide_beside_the_list_and_undo(page):
    page.goto("/findings")
    width = page.evaluate("[...document.querySelectorAll('main thead th')].map(t => t.offsetWidth)")
    page.locator(".row-main").first.click()
    page.locator("#drawer form").wait_for()
    page.keyboard.press("d")
    page.locator(".chip.fixed").first.wait_for()
    assert page.evaluate("[...document.querySelectorAll('main thead th')].map(t => t.offsetWidth)") == width  # the table holds still
    page.click("#toast button")
    page.locator(".chip").first.wait_for(state="detached")
    page.goto("/findings?rule=S01")
    before, rows = _open_count(page), page.locator("tr[data-key]")
    first, second = (rows.nth(i).get_attribute("data-key") for i in (0, 1))
    page.locator(".row-main").first.click()
    page.locator("#drawer form textarea").fill("Δοκιμή")
    assert "/findings" in page.url
    page.keyboard.press("Escape")  # a note not saved yet is still there when the finding opens again
    page.locator("#drawer").wait_for(state="hidden")
    page.locator(".row-main").first.click()
    assert page.locator("#drawer form textarea").input_value() == "Δοκιμή"
    page.locator("#drawer .seg label", has_text="Εξηγήθηκε").click()
    page.click("#drawer button[value=next]")
    page.locator(f"#drawer form[action$='{second}']").wait_for()
    assert page.locator(f"tr[data-key='{first}'] .chip.explained").is_visible() and _open_count(page) == before - 1
    page.click("#toast button")
    page.locator(f"tr[data-key='{first}'] .chip").wait_for(state="detached")
    assert _open_count(page) == before and page.errors == []


def test_several_findings_at_once(page):
    page.goto("/findings?area=bank")
    before = _open_count(page)
    page.locator("tbody .pick input").nth(0).click()
    page.locator("tbody .pick input").nth(2).click(modifiers=["Shift"])
    assert page.locator("#sel-n").inner_text().startswith("3 ")
    page.fill("#sel-act input", "Μαρία")
    page.click("#sel-act button[value=waiting]")
    page.locator(".chip.waiting").nth(2).wait_for()
    assert page.locator(".st .who").all_inner_texts()[:3] == ["Μαρία"] * 3 and _open_count(page) == before - 3
    page.keyboard.press("u")
    page.locator(".chip").first.wait_for(state="detached")
    assert _open_count(page) == before and page.errors == []


def test_sort_and_sum(page):
    page.goto("/sales?status=issues")
    head = page.locator("thead th", has_text="Σύνολο")
    head.locator(".about").click()
    i = head.evaluate("e => e.cellIndex + 1")

    def column():
        return [round(float(t.replace("€", "").strip().replace(".", "").replace(",", ".")) * 100) for t in page.locator(f"tbody td:nth-child({i})").all_inner_texts()]
    v = column()
    assert v == sorted(v, reverse=True) and head.get_attribute("aria-sort") == "descending"
    head.locator(".about").click()
    assert column() == sorted(v)
    page.click("thead .pick input")
    assert int(page.locator("#sel-sums button", has_text="Σύνολο").get_attribute("data-sum")) == sum(v)


def test_keyboard_with_the_greek_layout(page):
    page.goto("/findings")

    def greek(code, key):  # what the browser sends while the keyboard is Greek
        page.evaluate("([code, key]) => document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {code, key, bubbles: true, cancelable: true}))", [code, key])
    greek("KeyJ", "ξ")
    greek("KeyJ", "ξ")
    assert page.locator("tbody tr").nth(1).get_attribute("class") == "is-at"
    page.keyboard.press("Enter")
    page.locator("#drawer form").wait_for()
    greek("KeyG", "γ")
    greek("KeyB", "β")
    page.wait_for_url("**/bank")


def test_search_everything(page):
    page.goto("/vat")
    page.keyboard.press("Control+k")
    page.keyboard.type("1.840,00")
    page.locator("#palette-list a[href*='/bank?']").first.wait_for()
    page.fill("#palette-q", "απαιτ")
    page.keyboard.press("Enter")
    page.wait_for_url("**/receivables")
    assert page.errors == []


def test_the_menu_opens_on_a_phone(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto("/")
    assert not page.locator("#side").is_visible()
    page.click("#menu")
    page.click("#side a[href$='/bank']")
    page.wait_for_url("**/bank")


def test_two_companies_in_two_tabs(page):
    page.goto("/entries")
    assert page.url.endswith("/c/1/entries")  # a bare address takes the company's own at once
    other = page.context.new_page()
    other.goto("/c/2/")
    names = [p.locator("#side .client span").inner_text() for p in (page, other)]
    page.click("text=Έγκριση των έτοιμων")
    page.locator(".chip.approved").first.wait_for()
    assert "/c/1/" in page.url and page.locator("#side .client span").inner_text() == names[0] != names[1]
    other.goto("/c/2/entries")
    assert other.locator(".chip.approved").count() == 0


def test_export_brings_the_file_once_and_can_be_cancelled(page):
    page.goto("/c/2/entries")
    page.click("text=Έγκριση των έτοιμων")
    with page.expect_download() as d:
        page.click("text=Εξαγωγή για το ERP")
    assert len(d.value.path().read_text(encoding="utf-8-sig").splitlines()) > 2
    page.locator("#exports").wait_for()
    assert "made=" not in page.url and page.locator(".chip.exported").count() > 0
    assert page.locator("button", has_text="Εξαγωγή για το ERP").is_disabled()
    page.on("dialog", lambda x: x.accept())
    page.click("text=Ακύρωση εξαγωγής")
    page.locator("#exports").wait_for(state="detached")
    assert page.locator("button", has_text="Εξαγωγή για το ERP").is_enabled() and page.errors == []


def test_choose_the_customer_and_record_the_invoice_beside_the_list(page):
    page.goto("/c/2/entries")
    page.click("a:text-is('να οριστεί')")
    page.locator("#drawer select[name=partner]").select_option(index=3)
    page.locator("#drawer .seg label", has_text="Εγκρίθηκε").click()
    page.click("#drawer button[value=stay]")
    page.locator(".chip.approved").first.wait_for()
    page.locator("a:text-is('να οριστεί')").wait_for(state="detached")
    page.keyboard.press("Escape")
    page.goto("/c/2/findings?rule=P01")
    page.locator(".row-main").first.click()
    page.locator("#drawer form").wait_for()
    page.keyboard.press("a")  # refused, with the reason
    page.locator("#toast", has_text="παραληφθεί").wait_for()
    assert page.locator("tr .chip").count() == 0
    page.locator("#drawer input[type=checkbox][name=received]").check()
    page.locator("#drawer .seg label", has_text="Εγκρίθηκε").click()
    page.click("#drawer button[value=stay]")
    page.locator("tr .chip.approved").wait_for()
    assert page.errors == []


def test_the_three_way_match_fits_a_laptop_and_opens_findings_beside_it(page):
    page.goto("/triple")
    assert page.evaluate("(w => w.scrollWidth - w.clientWidth)(document.querySelector('.table-wrap'))") <= 0
    page.click(".link a:has-text('λείπουν από το myDATA')")
    assert "at=mydata-missing" in page.url
    page.click("main table a.tag")
    page.wait_for_selector(".drawer.is-open .fresh")
    assert page.errors == []
