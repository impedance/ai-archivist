"""Playwright E2E (black-box, RFC AC02-chain): upload -> review -> change
category -> approve -> archive -> download. Requires running stack
(BASE_URL, default http://localhost:8080) with fixtures present.
"""
import os
import re

import pytest

pytestmark = pytest.mark.e2e
BASE = os.environ.get("BASE_URL", "http://localhost:8080")
PW = pytest.importorskip("playwright.sync_api")


def test_upload_review_approve_archive_download():
    with PW.sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(BASE)
        assert "Архивариус" in pg.title()
        pg.set_input_files("#fileInput", ["fixtures/contract.docx"])
        pg.get_by_role("button", name=re.compile(r"На согласовании")).click()
        pg.wait_for_selector("text=contract.docx", timeout=90000)
        pg.select_option("select[data-cat]", value="finance")
        title_box = pg.locator("input[data-title]").first
        title_box.fill("Договор Smoke E2E")
        pg.get_by_role("button", name="Подтвердить", exact=True).first.click()
        pg.wait_for_selector("text=Нет документов в работе", timeout=15000)
        pg.get_by_role("button", name="Архив", exact=True).click()
        pg.get_by_placeholder("Поиск").fill("Smoke E2E")
        pg.get_by_role("button", name="Найти").click()
        pg.wait_for_selector("text=Договор Smoke E2E", timeout=15000)
        with pg.expect_download() as dl:
            pg.get_by_text("оригинал").first.click()
        assert os.path.getsize(dl.value.path()) > 0
        b.close()
