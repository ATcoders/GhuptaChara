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
        from app.connectors import gdelt_url
        from app.models import Source
        from app.collector import collect_source
        src = Source(name="Discovery fixture", url=gdelt_url("trade"), connector_kind="gdelt",
                     review_status="approved", permission_url="https://example.org/terms", permission_note="Fixture")
        session.add(src)
        session.commit()
        collect_source(session, src, payload=json.dumps({"articles": [
            {"title": "India and IMF trade notice", "url": "https://example.org/discovery", "language": "English",
             "seendate": "20240114T120000Z"}]}).encode())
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
            page.locator("#brief-result .metric").first.get_by_role("link").click()
            expect(page.locator("#drill-status")).to_have_text("Showing 1–18 of 18 matching stored records")
            expect(page.locator("#drill-records article")).to_have_count(18)
            page.locator("#drill-close").click()
            expect(page.locator("#drilldown")).not_to_be_visible()
            expect(page.locator("#discovery-status")).to_have_text("1 discovery leads")
            expect(page.locator("#discovery-records")).to_contain_text("Publication date unknown")
            expect(page.locator("#discovery-records")).to_contain_text("International Monetary Fund (organization)")
            expect(page.locator("#sources")).to_contain_text("ReadTimeout")
            expect(page.locator("#sources")).to_contain_text("skipped")
            expect(page.locator("#sources")).to_contain_text("Manual only")
            expect(page.locator("#sources")).to_contain_text("Failures:")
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
            page.locator("#discovery-query").fill("unmatched")
            page.get_by_role("button", name="Search leads").click()
            expect(page.locator("#discovery-status")).to_have_text("0 discovery leads")
            page.locator("#discovery-query").fill("IMF")
            page.get_by_role("button", name="Search leads").click()
            expect(page.locator("#discovery-status")).to_have_text("1 discovery leads")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator("#days").select_option("90")
            page.get_by_role("button", name="Generate brief").click()
            expect(page.locator("#brief-status")).to_contain_text("Report ready")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator("#days").select_option("7")
            page.get_by_role("button", name="Generate brief").click()
            expect(page.locator("#brief-status")).to_contain_text("28 dated articles")
            expect(page.locator("#source-health")).to_be_visible()
            assert not errors, errors
            # New dashboard analytics and permission review controls.
            expect(page.locator("#brief-result")).to_contain_text("Coverage diagnostics")
            expect(page.locator("#brief-result")).to_contain_text("Geographic and institutional mentions")
            page.locator("#source-review summary").click()
            page.locator("#review-source-id").select_option("1")
            page.locator("#review-publisher").fill("Fixture publisher")
            page.locator("#review-status").select_option("approved")
            page.locator("#review-url").fill("https://alpha.example/terms")
            page.locator("#review-note").fill("Fictional acceptance-test permission documentation")
            page.locator("#confirm-rights").check()
            page.get_by_role("button", name="Save source review").click()
            expect(page.locator("#review-message")).to_have_text("Source review saved.")
            expect(page.get_by_role("button", name="Collect Alpha")).to_be_visible()
            # Install without network, filter catalog, and use the reviewed-only bulk UI.
            from app.source_catalog import CATALOG
            page.get_by_role("button", name="Install built-in catalog").click()
            expect(page.locator("#catalog-message")).to_contain_text(f"{len(CATALOG)} new sources registered")
            page.get_by_role("button", name="Install built-in catalog").click()
            expect(page.locator("#catalog-message")).to_contain_text("0 new sources registered")
            page.locator("#source-query").fill("Yonhap")
            expect(page.locator("#source-filter-status")).to_have_text(f"Showing 2 of {len(CATALOG)+5} registered sources")
            expect(page.locator("#sources")).to_contain_text("Korean peninsula")
            page.get_by_role("button", name="Review Yonhap News", exact=True).click()
            expect(page.locator("#review-url")).to_have_value("https://en.yna.co.kr/channel/index")
            expect(page.locator("#review-note")).to_have_value("")
            expect(page.locator("#confirm-rights")).not_to_be_checked()
            page.locator("#source-query").fill("")
            page.locator("#source-filter").select_option("approved")
            # Stub only the network-facing collection response; actual endpoint and
            # persisted articles are tested in test_source_catalog.py.
            calls = []
            def collect_fixture(route):
                calls.append(route.request.url)
                if route.request.url.endswith("/1/collect"):
                    route.fulfill(json={"status": "completed", "new_articles": 1, "found_articles": 1, "skipped_articles": 0})
                else:
                    route.fulfill(status=429, json={"detail": "Source cooling down"})
            page.route("**/api/v1/sources/*/collect", collect_fixture)
            page.get_by_role("button", name="Collect approved sources", exact=True).click()
            expect(page.locator("#collection-message")).to_contain_text("1 completed · 1 failed/deferred · 1 new articles")
            assert len(calls) == 2
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
            # Do not fetch fictional URLs. API fixture tests cover collection.
            page.get_by_role("link", name="Research desk").click()
            expect(page.get_by_role("heading", name="Research desk")).to_be_visible()
            page.locator("#title").fill("Copper coverage fixture")
            page.locator("#question").fill("Has coverage changed?")
            page.locator("#hypothesis").fill("Coverage share increased.")
            page.locator("#query").fill("copper")
            page.locator("#as-of").fill("2024-01-14")
            page.locator("#judgment").fill("Fixture-only descriptive assessment.")
            page.locator("#confidence").select_option("low")
            page.locator("#rationale").fill("Source completeness is unknown.")
            page.locator("#gaps").fill("Seek alternative reports.")
            page.get_by_role("button", name="Save dossier").click()
            expect(page.locator("#case-message")).to_have_text("Dossier saved.")
            page.locator("#find-query").fill("copper")
            page.get_by_role("button", name="Find evidence").click()
            expect(page.locator("#find-status")).to_contain_text("12 matching articles")
            page.get_by_role("button", name="Select article").first.click()
            page.locator("#assessment").select_option("context")
            page.locator("#evidence-note").fill("This is a controlled fixture.")
            page.get_by_role("button", name="Capture evidence").click()
            expect(page.locator("#evidence-message")).to_have_text("Evidence captured.")
            page.get_by_role("button", name="Freeze reviewed report").click()
            expect(page.locator("#review-message")).to_contain_text("frozen")
            expect(page.locator("#snapshot-detail")).to_contain_text("Payload checksum matches")
            with page.expect_download() as frozen:
                page.get_by_role("link", name="Export JSON").click()
            snapshot = json.loads(Path(frozen.value.path()).read_text())
            assert snapshot["integrity_matches"] and snapshot["payload"]["case"]["confidence"] == "low"
            page.reload()
            page.get_by_role("button", name="Copper coverage fixture · reviewed").click()
            expect(page.locator("#evidence-list")).to_contain_text("This is a controlled fixture.")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


def test_monitor_desktop_and_mobile(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from test_phase3 import NOW, EXCERPT, add, seed_burst
    from app.models import Source
    from app.monitor import run_analysis
    db_url = f"sqlite:///{tmp_path / 'monitor-browser.db'}"
    engine = make_engine(db_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        _, ids = seed_burst(s)
        add(s, s.get(Source, ids[0]), "India coastal trade ministers approve tariff agreement", NOW, "story1", EXCERPT)
        add(s, s.get(Source, ids[1]), "India coastal trade ministers approve tariff agreement today", NOW, "story2", EXCERPT)
        s.commit()
        run_analysis(s, now=NOW)
    engine.dispose()
    with socket.socket() as soc:
        soc.bind(("127.0.0.1", 0))
        port = soc.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    password = "test-only-" + "b"*32
    env = {**os.environ, "GC_DATABASE_URL": db_url, "GC_ACCESS_TOKEN": password, "GC_PRODUCTION": "true"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                               "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if httpx.get(url+"/health", timeout=.5, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(.1)
        else:
            pytest.fail("Server did not start")
        assert httpx.get(url+"/monitor", trust_env=False).status_code == 401
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get("GC_CHROMIUM_PATH"), headless=True)
            for viewport in ({"width":1366,"height":900}, {"width":390,"height":844}):
                context = browser.new_context(viewport=viewport, http_credentials={"username":"analyst","password":password})
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                page.goto(url+"/monitor")
                expect(page.get_by_role("heading", name="Monitoring desk")).to_be_visible()
                page.get_by_role("button",name="Read story evidence").first.click()
                expect(page.locator("#detail a", has_text="Original source").first).to_be_visible()
                page.get_by_role("button",name="Watchlists",exact=True).click()
                page.get_by_role("button",name="Inspect watchlist matches").click()
                expect(page.locator("#detail-status")).to_contain_text("evidence records")
                page.get_by_role("button",name="Alert inbox").click()
                page.get_by_role("button",name="Inspect alert evidence").click()
                expect(page.locator("#detail")).to_contain_text("Frozen rule")
                page.get_by_role("button",name="Baseline evidence").click()
                expect(page.locator("#detail-status")).to_have_text("Showing 1–3 of 3 evidence records")
                expect(page.locator("#detail a",has_text="Original source")).to_have_count(3)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert errors == []
                context.close()
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


def test_named_workflow_desktop_review_mobile_release(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from test_phase4 import seed, PASSWORD
    db_url=f"sqlite:///{tmp_path/'workflow-browser.db'}"
    engine=make_engine(db_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        _, articles, sources=seed(s)
    engine.dispose()
    with socket.socket() as soc:
        soc.bind(("127.0.0.1",0))
        port=soc.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    env={**os.environ,"GC_DATABASE_URL":db_url,"GC_AUTH_MODE":"accounts","GC_ACCESS_TOKEN":"","GC_PRODUCTION":"true"}
    server=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(port)],
                            env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if httpx.get(url+"/health",timeout=.5,trust_env=False).status_code==200:
                    break
            except httpx.HTTPError:
                time.sleep(.1)
        else:
            pytest.fail("Named-account server did not start")
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get("GC_CHROMIUM_PATH"),headless=True)
            analyst=browser.new_context(viewport={"width":1366,"height":900},
                  http_credentials={"username":"analyst1","password":PASSWORD})
            page=analyst.new_page()
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(url+"/workflow")
            expect(page.locator("#case-summary")).to_contain_text("Trade dossier")
            page.get_by_role("button",name="Reliability & credibility").click()
            page.locator("#source-id").fill(str(sources[0]))
            page.get_by_role("button",name="Load history").first.click()
            expect(page.locator("#source-grade-history")).to_contain_text("Pub 0")
            page.locator("#source-rating").select_option("B")
            page.locator("#source-reason").fill("Synthetic reliability rationale")
            page.get_by_role("button",name="Record reliability").click()
            expect(page.locator("#source-grade-history")).to_contain_text("Grade B")
            page.get_by_role("button",name="Cases & claims").click()
            expect(page.locator("#case-summary")).to_contain_text("Trade dossier")
            page.locator("#statement").fill("Trade report reviewed")
            page.get_by_role("button",name="Add claim").click()
            expect(page.locator("#claims-list")).to_contain_text("Trade report reviewed")
            page.get_by_role("button",name="View history / assess").click()
            page.locator("#claim-reason").fill("Unconfirmed in fixture")
            page.get_by_role("button",name="Record assessment").click()
            expect(page.locator("#claim-history")).to_contain_text("Unconfirmed",ignore_case=True)
            page.locator("#known").fill("Source records report changes.")
            page.locator("#known-ids").fill(str(articles[0]))
            page.locator("#assess").fill("A change is plausible.")
            page.locator("#assess-ids").fill(",".join(map(str,articles)))
            page.locator("#missing").fill("Independent verification.")
            page.get_by_role("button",name="Submit frozen brief").click()
            expect(page.locator("#report-detail")).to_contain_text("submitted")
            assert page.get_by_text("Download approved report").count()==0
            assert errors==[]
            analyst.close()
            review=browser.new_context(viewport={"width":390,"height":844},
                        http_credentials={"username":"reviewer1","password":PASSWORD})
            page=review.new_page()
            page.goto(url+"/workflow")
            page.get_by_role("button",name="Report review & release").click()
            page.get_by_role("button",name="Inspect frozen brief").click()
            expect(page.locator("#report-detail")).to_contain_text("Source records report changes.")
            page.locator("#decision-reason").fill("Synthetic review verified citations.")
            page.locator("#confirmed").check()
            page.get_by_role("button",name="Record decision").click()
            expect(page.get_by_text("Download approved report")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            review.close()
            viewer=browser.new_context(viewport={"width":390,"height":844}, accept_downloads=True,
                        http_credentials={"username":"viewer1","password":PASSWORD})
            page=viewer.new_page()
            page.goto(url+"/workflow")
            page.get_by_role("button",name="Inspect frozen brief").click()
            with page.expect_download() as download:
                page.get_by_text("Download approved report").click()
            data=json.loads(Path(download.value.path()).read_text())
            assert data["status"]=="approved" and data["integrity_matches"]
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            viewer.close()
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


def test_visual_desk_desktop_and_mobile(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from test_phase4 import PASSWORD
    from test_phase6 import seed_visual, image_bytes
    db_url = f"sqlite:///{tmp_path/'visual-browser.db'}"
    engine = make_engine(db_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        _, ids = seed_visual(s)
    engine.dispose()
    with socket.socket() as soc:
        soc.bind(("127.0.0.1", 0))
        port = soc.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ, "GC_DATABASE_URL": db_url, "GC_AUTH_MODE": "accounts", "GC_ACCESS_TOKEN": "", "GC_PRODUCTION": "true"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if httpx.get(url+"/health", timeout=.5, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(.1)
        else:
            pytest.fail("Visual server failed to start")
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get("GC_CHROMIUM_PATH"), headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 900},
                                         http_credentials={"username": "analyst1", "password": PASSWORD})
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url+"/visual")
            expect(page.get_by_role("heading", name="Visual intelligence", exact=True)).to_be_visible()
            page.locator("#as-of").fill("2024-01-15")
            page.get_by_role("button", name="Load evidence").click()
            expect(page.locator("#locations")).to_contain_text("India")
            page.locator("#locations button").first.click()
            expect(page.locator("#detail")).to_contain_text("Original article")
            page.locator("#detail select").select_option("medium")
            page.locator("#detail textarea").fill("The reviewed public meeting article mentions the region.")
            page.locator("#detail input[type=checkbox]").first.check()
            page.get_by_role("button", name="Save location judgment").click()
            expect(page.locator("#detail-status")).to_contain_text("Assessment saved")
            page.get_by_role("button", name="Relationship graph").click()
            expect(page.locator("#edges")).to_contain_text("World Bank")
            page.get_by_role("button", name="Inspect edge evidence").first.click()
            expect(page.locator("#detail")).to_contain_text("Stored record")
            page.get_by_role("button", name="Publishing clues").click()
            expect(page.locator("#flags")).to_contain_text("3 reviewed publisher labels")
            page.get_by_role("button", name="Inspect publishing evidence").click()
            expect(page.locator("#detail")).to_contain_text("Original article")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_role("button", name="Image checks").click()
            expect(page.locator("#image-form")).to_be_visible()
            page.locator("#image-article").fill(str(ids[0]))
            page.locator("#image-file").set_input_files({"name": "public-fixture.png", "mimeType": "image/png", "buffer": image_bytes()})
            page.locator("#image-confirm").check()
            page.get_by_role("button", name="Inspect image", exact=True).click()
            expect(page.locator("#image-status")).to_contain_text("Inspection saved")
            expect(page.locator("#detail")).to_contain_text("Photoshop")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
            context.close()
            viewer = browser.new_context(viewport={"width": 390, "height": 844},
                                         http_credentials={"username": "viewer1", "password": PASSWORD})
            page = viewer.new_page()
            page.goto(url+"/visual")
            page.get_by_role("button", name="Image checks").click()
            expect(page.locator("#image-access")).to_contain_text("Named analyst or reviewer")
            expect(page.locator("#image-form")).not_to_be_visible()
            viewer.close()
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


def test_coverage_signals_desktop_and_mobile(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from test_signals import seed_signals
    db_url = f"sqlite:///{tmp_path/'signals-browser.db'}"
    engine = make_engine(db_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        seed_signals(s)
    engine.dispose()
    with socket.socket() as soc:
        soc.bind(("127.0.0.1",0))
        port=soc.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    password="test-only-"+"s"*32
    env={**os.environ,"GC_DATABASE_URL":db_url,"GC_AUTH_MODE":"legacy","GC_ACCESS_TOKEN":password,"GC_PRODUCTION":"true"}
    server=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(port)],
                            env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if httpx.get(url+"/health",timeout=.5,trust_env=False).status_code==200:
                    break
            except httpx.HTTPError:
                time.sleep(.1)
        else:
            pytest.fail("Signals server did not start")
        assert httpx.get(url+"/signals",trust_env=False).status_code==401
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get("GC_CHROMIUM_PATH"),headless=True)
            context=browser.new_context(viewport={"width":1366,"height":900},
                                        http_credentials={"username":"analyst","password":password})
            page=context.new_page()
            errors=[]
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.goto(url+"/signals")
            page.locator("#asof").fill("2024-01-15")
            page.locator("#days").select_option("1")
            page.locator("#history").select_option("4")
            page.get_by_role("button",name="Screen coverage").click()
            expect(page.locator("#status")).to_contain_text("2 topic shift flags")
            page.get_by_role("button",name="Inspect security evidence").click()
            expect(page.locator("#detail")).to_contain_text("80.0%")
            page.get_by_role("button",name="Topic records",exact=True).last.click()
            expect(page.locator("#detail-status")).to_contain_text("of 24 stored records")
            expect(page.locator("#detail a",has_text="Stored record")).to_have_count(20)
            page.get_by_role("button",name="More records").click()
            expect(page.locator("#detail a",has_text="Stored record")).to_have_count(4)
            page.set_viewport_size({"width":390,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors,errors
            context.close()
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


def test_command_desktop_mobile_and_evidence_failure(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from test_phase3 import NOW, add, seed_burst
    from app.models import Source, Watchlist
    from app.monitor import run_analysis
    from app.watchlists import Rules

    db_url = f"sqlite:///{tmp_path/'command-browser.db'}"
    engine = make_engine(db_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        _, ids = seed_burst(s)
        s.add(Watchlist(name="Japan warning", rules=Rules(
            places=["Japan"], official_sources=[ids[3]], official_phrases=["official warning"]
        ).model_dump()))
        add(s, s.get(Source, ids[3]), "Japan official warning for coastal flooding", NOW, "warning")
        s.commit()
        assert run_analysis(s, now=NOW)["alerts_created"] == 2
    engine.dispose()
    with socket.socket() as soc:
        soc.bind(("127.0.0.1", 0))
        port = soc.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    password = "test-only-" + "c"*32
    env = {**os.environ, "GC_DATABASE_URL": db_url, "GC_AUTH_MODE": "legacy",
           "GC_ACCESS_TOKEN": password, "GC_PRODUCTION": "true"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                               "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if httpx.get(url+"/health", timeout=.5, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(.1)
        else:
            pytest.fail("Command server did not start")
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get("GC_CHROMIUM_PATH"), headless=True)
            for width in (1366, 390, 360):
                context = browser.new_context(viewport={"width": width, "height": 900},
                                              http_credentials={"username": "analyst", "password": password})
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                page.goto(url+"/command")
                expect(page.locator("#alert-list .alert-card")).to_have_count(2)
                expect(page.locator("#land path").first).to_be_attached()
                page.locator("#alert-list button", has_text="Trade coverage").click()
                expect(page.locator("#brief-title")).to_have_text("Trade coverage")
                expect(page.locator("#brief-fields")).to_contain_text("Configured coverage threshold met")
                expect(page.locator("#unmapped")).to_be_visible()
                page.get_by_role("button", name="India, 1 report mentions, severity not assessed").click()
                expect(page.locator("#brief-title")).to_have_text("India · Trade coverage")
                expect(page.locator("#timeline")).to_contain_text("India trade council")
                page.locator("#show-evidence").click()
                expect(page.locator("#evidence-list")).to_contain_text("India trade council")
                expect(page.locator("#evidence-list a", has_text="Original source")).to_have_count(1)
                page.locator("#alert-list button", has_text="Japan warning").click()
                expect(page.locator("#brief-fields")).to_contain_text("Japan official warning")
                expect(page.locator("#markers .marker")).to_have_count(1)
                page.locator("#map-regions button", has_text="Japan").click()
                expect(page.locator("#brief-title")).to_have_text("Japan · Japan warning")
                expect(page.locator("#brief-fields")).to_contain_text("1 captured record(s) / 1 reviewed publisher label(s)")
                expect(page.locator("#timeline")).to_contain_text("Japan official warning")
                expect(page.locator("#threat")).to_have_text("Threat level: Not assessed")
                expect(page.get_by_text("Client sites not available")).to_be_visible()
                page.locator("#command-query").fill("India trade council")
                page.get_by_role("button", name="Search evidence").click()
                page.get_by_role("button", name="Inspect stored report").click()
                expect(page.locator("#brief-title")).to_have_text("India trade council examines new export rules")
                page.route("**/api/v1/alerts/*/evidence?**", lambda r: r.fulfill(status=503, json={}))
                page.locator("#alert-list button", has_text="Trade coverage").click()
                expect(page.locator("#brief-kind")).to_have_text("EVIDENCE UNAVAILABLE")
                expect(page.locator("#markers .marker")).to_have_count(0)
                expect(page.locator("#show-evidence")).to_be_disabled()
                page.unroute("**/api/v1/alerts/*/evidence?**")
                page.locator("#alert-list button", has_text="Trade coverage").click()
                expect(page.locator("#brief-fields")).to_contain_text("Configured coverage threshold met")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert page.evaluate("document.fonts.ready.then(() => [...document.fonts].some(f => f.family === 'Rajdhani' && f.status === 'loaded'))")
                assert not errors, errors
                page.get_by_role("link", name="Open alert inbox").click()
                expect(page.locator("#list-title")).to_have_text("Alert inbox")
                context.close()
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
