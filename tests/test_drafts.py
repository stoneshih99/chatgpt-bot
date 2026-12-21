"""Run with --with playwright and a local Chromium or Chrome. All HTTP goes to TestClient."""
from pathlib import Path

import pytest

from app.main import ORIGIN
from test_workspace import change, detail, enable, roster


@pytest.fixture
def page(web):
    pw = pytest.importorskip("playwright.sync_api")
    client = web[0]

    def serve(route):
        req = route.request
        if not req.url.startswith(ORIGIN + "/"):
            return route.abort()
        if req.url == ORIGIN + "/login":
            # Simulate a project change from another tab during the round trip.
            bot = roster(client)[0]
            assert change(client, "bots/" + bot["id"], project="Beta").is_success
            response = client.get("/")
        else:
            headers = {k: v for k, v in req.headers.items() if k in ("content-type", "origin", "x-csrf")}
            response = client.request(req.method, req.url, headers=headers, content=req.post_data_buffer)
        route.fulfill(status=response.status_code, body=response.content,
                      content_type=response.headers.get("content-type", "text/plain"))

    with pw.sync_playwright() as driver:
        channel = "chromium" if Path(driver.chromium.executable_path).exists() else "chrome"
        try:
            browser = driver.chromium.launch(channel=channel)
        except pw.Error as exc:
            if "not found" in str(exc) or "doesn't exist" in str(exc):
                pytest.skip("Requires a locally installed Chromium or Chrome")
            raise
        tab = browser.new_page(viewport={"width": 1440, "height": 900})
        tab.set_default_timeout(5000)
        tab.route("**/*", serve)
        tab.goto(ORIGIN)
        tab.locator('#text[placeholder*="Primary"]').wait_for()
        yield tab
        browser.close()


def project(page, name):
    if not page.locator('#details').is_visible():
        page.locator('#panel-btn').click()
    page.locator('#details [data-action="edit"]').click()
    page.locator('#editor input[name="project"]').fill(name)
    page.locator('#editor button[type="submit"]').click()
    page.locator('#modal').wait_for(state="hidden")


def test_drafts_follow_bot_and_exact_project(page, web):
    text = page.locator("#text")
    text.fill("unassigned")
    project(page, "Alpha")
    assert text.input_value() == ""
    text.fill("first")
    project(page, "alpha")
    assert text.input_value() == ""
    text.fill("second")
    for name, expected in [("Research", ""), ("Primary", "second")]:
        page.locator("#roster strong").get_by_text(name, exact=True).click()
        page.locator(f'#text[placeholder*="{name}"]').wait_for()
        assert text.input_value() == expected
    project(page, "Alpha")
    assert text.input_value() == "first"
    project(page, "")
    assert text.input_value() == "unassigned"
    assert not web[1].calls


def test_login_return_never_moves_a_draft_to_another_project(page, web):
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator("#details").wait_for(state="hidden")
    project(page, "Alpha")
    page.locator("#text").fill("alpha only")
    page.locator("#connect").click()
    with page.expect_navigation():
        page.locator('#editor button[type="submit"]').click()
    page.locator('#text[placeholder*="Primary"]').wait_for()
    assert page.locator("#text").input_value() == ""
    project(page, "Alpha")
    assert page.locator("#text").input_value() == "alpha only"
    assert not web[1].calls


def test_send_clears_only_the_current_project_draft(page, web):
    c, provider, _, _, login = web
    login()
    c.app.state.check.welcome = False
    enable(c)
    page.reload()
    page.locator('#text[placeholder*="Primary"]').wait_for()
    text = page.locator("#text")
    project(page, "Alpha")
    text.fill("alpha only")
    project(page, "Beta")
    text.fill("beta only")
    provider.replies = ["received"]
    page.locator("#send").click()
    page.locator("#chat .answer", has_text="received").wait_for()
    page.locator('#send[title="送出訊息"]').wait_for()
    project(page, "Alpha")
    assert text.input_value() == "alpha only"
    project(page, "Beta")
    assert text.input_value() == ""
    assert len(provider.calls) == 1 and b"alpha only" not in provider.calls[0].content
    turns = detail(c, roster(c)[0]["id"])["turns"]
    assert [(t["project"], t["prompt"]) for t in turns] == [("Beta", "beta only")]
