"""Issue #3: document preview follows processing and survives polling."""
import json
from pathlib import Path

import pytest


@pytest.fixture()
def review_page():
    pw = pytest.importorskip("playwright.sync_api")
    html = (Path(__file__).resolve().parents[1] / "backend/app/static/index.html").read_text()
    document = {"id": "sample", "original_name": "sample.pdf", "size": 1024,
                "status": "queued", "llm_mode": "manual", "warnings": []}
    with pw.sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            page = browser.new_page()

            def serve(route):
                path = route.request.url.split("?", 1)[0].split("demo.test", 1)[1]
                if path == "/":
                    route.fulfill(content_type="text/html", body=html)
                    return
                if path == "/api/documents":
                    response = {"documents": [document]}
                elif path == "/api/categories":
                    response = {"categories": [{"id": "contracts", "name_ru": "Договоры"},
                                               {"id": "projects", "name_ru": "Проекты"}],
                                "llm_mode": "manual"}
                else:
                    response = {"worker_alive": True}
                route.fulfill(content_type="application/json", body=json.dumps(response))

            page.route("**/*", serve)
            page.goto("http://demo.test/")
            page.get_by_role("button", name="На согласовании").click()
            page.locator("#reviewList").get_by_text("sample.pdf", exact=True).wait_for()
            yield page, document, pw.expect


def test_queued_document_has_no_empty_preview(review_page):
    page, _, expect = review_page
    expect(page.locator("#reviewList details")).to_have_count(0)


def test_open_preview_survives_worker_refresh(review_page):
    page, document, expect = review_page
    document.update(status="awaiting_review", preview="Recognized text")
    page.locator("#reviewList summary").click()
    expect(page.get_by_text("Recognized text", exact=True)).to_be_visible()
    document["preview"] = "Updated recognized text"
    expect(page.get_by_text("Updated recognized text", exact=True)).to_be_visible(timeout=7000)

def test_manual_review_requires_folder_and_keeps_choice_during_refresh(review_page):
    """RFC AC05: only the intentionally chosen folder is submitted."""
    page, document, expect = review_page
    requests = []
    page.on("request", lambda r: requests.append(r.post_data_json)
            if r.method == "POST" and r.url.endswith("/approve") else None)
    document.update(status="awaiting_review", preview="First preview")
    folder = page.get_by_label("Папка для sample.pdf")
    expect(folder).to_have_value("", timeout=7000)
    page.get_by_role("button", name="Подтвердить", exact=True).click()
    page.locator("#reviewList input[type=checkbox]").check()
    page.get_by_role("button", name="Подтвердить выбранные").click()
    assert requests == []

    folder.select_option("projects")
    title = page.get_by_placeholder("Название")
    title.fill("Проект отопления")
    document["preview"] = "Updated preview"
    page.locator("#reviewList summary").click()
    expect(page.get_by_text("Updated preview", exact=True)).to_be_visible(timeout=7000)
    expect(folder).to_have_value("projects")
    expect(title).to_have_value("Проект отопления")
    expect(page.locator("#reviewList input[type=checkbox]")).to_be_checked()
    with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/approve")):
        page.get_by_role("button", name="Подтвердить выбранные").click()
    assert requests == [{"category_id": "projects", "title": "Проект отопления", "summary": ""}]


def test_review_shows_model_suggestion_before_confirming(review_page):
    """RFC AC04/AC05: the suggestion is visible before human confirmation."""
    page, document, expect = review_page
    document.update(status="awaiting_review", suggestion={"category_id": "projects"})
    expect(page.get_by_label("Папка для sample.pdf")).to_have_value("projects", timeout=7000)
