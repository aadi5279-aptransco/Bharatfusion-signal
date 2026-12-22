"""Exercise navigation, charts, filings and a full Swing Lab run through the built interface."""
from contextlib import ExitStack
from pathlib import Path
from browser_runtime import executable
from tempfile import TemporaryDirectory
from threading import Thread
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from insights.api import create_app
from insights.service import InsightsService
from insights.ai_dashboard import market, company
from insights.tests.test_ai_dashboard import history, quote
from insights.tests.test_traps_levels import with_trap


def run():
    with TemporaryDirectory() as root, ExitStack() as fixtures:
        svc = InsightsService(root=root)
        app = create_app(svc)
        for name, result in {
            "watch": {"stocks":{"RELIANCE":quote("RELIANCE",1.9), "INFY":quote("INFY",-2.)},"as_of":"08-Dec-2026 09:45 IST"},
            "history":with_trap(history()), "constituents":{"RELIANCE":{"Industry":"Energy"}},
            "indices":{"NIFTY 50":{"today":1,"week":0,"month":2}, "NIFTY IT":{"today":2,"week":3,"month":5}},
            "index_quote":{"last":100,"today":2.5,"as_of":"2026-12-08T09:45:00+05:30"},
        }.items():
            fixtures.enter_context(patch.object(market,name,return_value=result))
        fixtures.enter_context(patch.object(company,"note",return_value={"name":"Reliance Industries","symbol":"RELIANCE",
            "business":"Reported company context","results":[],"balance":{},"peers":[],"strengths":[],"weaknesses":[],"economy":[],"news":[]}))
        server=make_server("127.0.0.1",0,app,threaded=True)
        handle=Thread(target=server.serve_forever,daemon=True);handle.start()
        try:
            with sync_playwright() as driver:
                browser=driver.chromium.launch(executable_path=executable(),args=["--no-sandbox"])
                page=browser.new_page()
                errors=[];page.on("pageerror",lambda exc:errors.append(str(exc)))
                page.on('console',lambda msg: errors.append(msg.text) if msg.type=='error' else None)
                page.on('response',lambda res: errors.append(f'HTTP {res.status} {res.url.split("?")[0]}') if res.status>=500 else None)
                page.goto("http://127.0.0.1:"+str(server.server_port))
                assert "ai_dashboard" not in app.extensions
                sidebar=page.locator(".sidebar nav")
                buttons=sidebar.get_by_role("button").all_text_contents()
                assert "Dashboard" in buttons[0] and "AI Dash board" in buttons[1],buttons
                sidebar.get_by_role("button",name="AI Dash board").click()
                view=page.get_by_role("region",name="AI Dash board research")
                expect(view.get_by_text("2 ranked / 2 quoted")).to_be_visible()
                nav=view.get_by_role("navigation")
                nav.get_by_role("button",name="Sector Map").click()
                view.get_by_role("button",name="IT ",exact=False).first.click()
                expect(view.get_by_role("heading",name="NIFTY IT constituents")).to_be_visible()
                view.get_by_role("button",name="RELIANCE",exact=True).click()
                expect(view.get_by_role("img",name="Completed candlesticks for RELIANCE")).to_be_visible()
                expect(view.locator(".ai-chart canvas").first).to_be_visible()
                layer=view.get_by_role("region",name="Traps and key levels")
                expect(layer.get_by_role("heading",name="Smart money traps")).to_be_visible()
                expect(layer.get_by_role("cell",name="Bull trap",exact=True).first).to_be_visible()
                expect(layer.get_by_role("cell",name="Resistance",exact=True).first).to_be_visible()
                expect(layer.get_by_role("cell",name="Support",exact=True).first).to_be_visible()
                for name in ("Bull and bear traps","Support, resistance and buy/sell zones"):
                    box=view.get_by_label(name);expect(box).to_be_checked();box.uncheck();box.check()
                view.get_by_text("Structure events and price zones").click()
                view.get_by_role("button",name="Load company filings and research").click()
                expect(view.get_by_text("Reported company context")).to_be_visible()
                nav.get_by_role("button",name="Swing Lab").click()
                expect(view.get_by_text("Show all 23 strategies")).to_be_visible()
                view.get_by_role("button",name="Run historical study").click()
                expect(view.get_by_role("heading",name="Last completed study")).to_be_visible(timeout=15000)
                page.reload()
                sidebar.get_by_role("button",name="AI Dash board").click()
                view.get_by_role("navigation").get_by_role("button",name="Swing Lab").click()
                expect(view.get_by_role("heading",name="Last completed study")).to_be_visible()
                sidebar.get_by_role("button",name="Track Record").click()
                expect(page.get_by_role("heading",name="Track Record",exact=True).first).to_be_visible()
                assert not errors,errors
                browser.close()
        finally:
            svc.stop();server.shutdown();handle.join();server.server_close()
    print("AI Dash board: navigation, market breadth, sector drill-down, chart, filings, study, persistence and tab isolation passed.")


if __name__=="__main__":
    run()
