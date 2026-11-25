"""Playwright E2E (black-box, RFC AC02-chain): upload -> review -> change
category -> approve -> archive -> download. Requires running stack
(BASE_URL, default http://localhost:8080) with fixtures present.
"""
import os
import re
import tempfile
import time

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
        uniq = f"e2e_{int(time.time())}.docx"
        tmp = os.path.join(tempfile.gettempdir(), uniq)
        from docx import Document
        d = Document()
        d.add_heading(f"Договор E2E {uniq}", level=1)
        d.add_paragraph(f"Уникальный текст E2E-проверки {time.time()}.")
        d.save(tmp)
        pg.set_input_files("#fileInput", [tmp])
        pg.get_by_role("button", name=re.compile(r"На согласовании")).click()
        pg.wait_for_selector(f"text={uniq}", timeout=90000)
        row = pg.locator("tr", has_text=uniq)
        row.locator("select[data-cat]").select_option("finance")
        row.locator("input[data-title]").fill("Договор Smoke E2E")
        row.get_by_role("button", name="Подтвердить", exact=True).click()
        import httpx
        for _ in range(30):
            docs = httpx.get(f"{BASE}/api/documents").json()["documents"]
            mine = [d for d in docs if d["original_name"] == uniq]
            if mine and mine[0]["status"] == "archived":
                break
            pg.wait_for_timeout(1000)
        else:
            raise AssertionError("doc never archived")
        pg.get_by_role("button", name="Архив", exact=True).click()
        pg.get_by_placeholder("Поиск").fill("Smoke E2E")
        pg.get_by_role("button", name="Найти").click()
        pg.wait_for_selector("text=Договор Smoke E2E", timeout=15000)
        with pg.expect_download() as dl:
            pg.get_by_text("оригинал").first.click()
        assert os.path.getsize(dl.value.path()) > 0
        b.close()
