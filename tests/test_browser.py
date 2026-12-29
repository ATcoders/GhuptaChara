"""Opt-in browser acceptance test (run with GC_BROWSER_TEST=1)."""
import csv
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session

from app.db import Base, make_engine
from test_analyst_workflow import seed

pytestmark = pytest.mark.skipif(os.environ.get("GC_BROWSER_TEST") != "1",
                                reason="opt-in Chromium acceptance test")


def test_desktop_and_mobile_analyst_flow(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    db_url = f"sqlite:///{tmp_path / 'browser.db'}"
    engine = make_engine(db_url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session)
    engine.dispose()
    with socket.socket() as soc:
        soc.bind(("127.0.0.1", 0))
        port = soc.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    password = "test-only-" + "a" * 32
    env = {**os.environ, "GC_DATABASE_URL": db_url, "GC_ACCESS_TOKEN": password, "GC_PRODUCTION": "true"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
                               "--host", "127.0.0.1", "--port", str(port)],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if httpx.get(url + "/health", timeout=0.5, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            pytest.fail("Local server did not start")

        assert httpx.get(url + "/dashboard", trust_env=False).status_code == 401
        with sync_playwright() as p:
            executable = os.environ.get("GC_CHROMIUM_PATH")
            browser = p.chromium.launch(executable_path=executable, headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 900},
                                          http_credentials={"username": "analyst", "password": password},
                                          accept_downloads=True)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/dashboard")
            page.locator("#as-of").fill("2024-01-14")
            page.get_by_role("button", name="Generate brief").click()
            expect(page.locator("#brief-status")).to_have_text("Report ready · 28 dated articles in both windows")
            expect(page.locator("#brief-result")).to_contain_text("+40 pp")
            expect(page.locator("#brief-result")).to_contain_text("Related headline coverage")
            page.get_by_text("Read 5 links", exact=True).first.click()
            expect(page.locator("#brief-result details[open] a").first).to_be_visible()
            expect(page.locator("#sources")).to_contain_text("ReadTimeout")
            expect(page.locator("#sources")).to_contain_text("not collected")
            expect(page.locator("#article-status")).to_have_text("Showing 1–20 collected articles")
            page.get_by_role("button", name="Next").click()
            expect(page.locator("#page-number")).to_have_text("2")
            expect(page.locator("#article-status")).to_have_text("Showing 21–31 collected articles")
            page.locator("#query").fill("copper")
            page.get_by_role("button", name="Search", exact=True).click()
            expect(page.locator("#article-status")).to_have_text("Showing 1–12 collected articles")
            with page.expect_download() as downloaded:
                page.locator("#csv-export").click()
            with Path(downloaded.value.path()).open() as handle:
                assert len(list(csv.DictReader(handle))) == 12
            with page.expect_download() as downloaded:
                page.locator("#json-export").click()
            assert json.loads(Path(downloaded.value.path()).read_text())["current_total"] == 18
            page.locator("#brief-query").fill("unknown-search-term")
            page.get_by_role("button", name="Generate brief").click()
            expect(page.locator("#brief-result")).to_contain_text("No dated articles match")
            page.locator("#brief-query").fill("")
            page.get_by_role("button", name="Generate brief").click()
            expect(page.locator("#brief-status")).to_contain_text("28 dated articles")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            expect(page.locator("#source-health")).to_be_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
