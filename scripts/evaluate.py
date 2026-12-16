"""Offline evaluation. Exercise the real UI and browser tools against a local fixture."""
import asyncio
import json
import socket
import time
from datetime import datetime, timezone
from unittest.mock import patch

import uvicorn
from playwright.async_api import async_playwright, expect

from app import main
from app.config import ROOT
from app.providers import Turn
from app.browser.contacts import DEMO, open_form

HTML = """<main id="main"><a href="#Contact">Contacts</a>
<a href="#Contact/create">Create Contact</a>
<input placeholder="First Name"><input placeholder="Last Name">
<div class="field" data-name="emailAddress"><input type="email"></div>
<button onclick="submitOnce()">Save</button></main>
<script>
function submitOnce(){
  countClick();
  if(window.dropResponse)return;
  localStorage.setItem('saved', JSON.stringify(Array.from(document.querySelectorAll('input'), el=>el.value)));
  location.hash='Contact/view/fixture';
}
if(localStorage.saved){
 const [first,last,email]=JSON.parse(localStorage.saved);
 document.querySelector('main').innerHTML='<h1>'+first+' '+last+'</h1><span>'+email+'</span>';
}
</script>"""


async def scenario(browser, url, case, result):
    name = case["id"]
    async def fixture(page):
        def clicked():
            result["clicks"] += 1
        await page.expose_function("countClick", clicked)
        await page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=HTML))
        await open_form(page)
        page.set_default_timeout(1500)
        if name == "timeout":
            await page.evaluate("window.dropResponse=true")

    async def route(text, fields, history):
        if text == "Create John Smith with john@example.com":
            return Turn(action="draft", first="John", last="Smith", email="john@example.com"), "Fixture"
        if name == "offline":
            raise TimeoutError()
        return {
            "guide": Turn(action="guide"), "missing": Turn(action="draft", first="John", last="Smith"),
            "question": Turn(action="accounts"), "correct": Turn(action="draft",first="Jonathan"),
            "unsupported": Turn(action="unsupported")
        }[name], "Fixture"

    viewer = await browser.new_page()
    viewer.set_default_timeout(6000)
    def loc(id_):
        return viewer.locator("#"+id_)
    async def ask(text):
        await viewer.locator('input').fill(text)
        await loc('send').click()
    try:
        with patch.object(main, "open_form", fixture), patch("app.agent.interpret", route):
            await viewer.goto(url)
            await expect(loc("status")).to_have_text("Ready")
            session = list(main.sessions.values())[-1]
            if name == "guide":
                await ask(case["say"])
                await expect(loc("history")).to_contain_text("first and last name")
                assert session.page.url == DEMO+"#Contact/create"
            elif name == "missing":
                await ask(case["say"])
                await expect(loc("history")).to_contain_text("skip email")
                assert "email" not in session.chat.fields
                await ask("skip email")
                await expect(loc("save")).to_be_enabled()
                assert session.chat.draft.email == ""
            else:
                await ask("Create John Smith with john@example.com")
                await expect(loc("save")).to_be_enabled()
                initial = session.chat.draft
                token = session.chat.ticket
                page = session.page
                if name in {"confirm","timeout"}:
                    await viewer.evaluate("""token=>{
                      socket.send('save:'+token);
                      socket.send('save:'+token);
                    }""",token)
                    await expect(loc("status")).to_have_text("Saved and verified" if name=="confirm" else "Save unverified")
                    await expect(loc("save")).to_be_disabled()
                    if name=="confirm":
                        await expect(page.locator("h1")).to_have_text("John Smith")
                    else:
                        await expect(loc("history")).to_contain_text("won't retry")
                elif name == "stale":
                    await page.get_by_placeholder("First Name").fill("Unexpected")
                    await loc("save").click()
                    await expect(loc("status")).to_have_text("Form changed")
                else:
                    await ask(case["say"])
                    if name == "cancel":
                        await expect(loc("history")).to_contain_text("Draft cancelled")
                        assert page.is_closed() and not session.chat.fields
                    elif name == "correct":
                        await expect(loc("draft")).to_contain_text("Jonathan")
                        await expect(loc("save")).to_be_enabled()
                        assert session.chat.ticket != token
                        await viewer.evaluate("t=>socket.send('save:'+t)",token)
                        await expect(page.get_by_placeholder("First Name")).to_have_value("Jonathan")
                        await expect(page.locator('input[type=email]')).to_have_value(initial.email)
                        await viewer.evaluate("socket.send('review')")
                        await expect(loc("history")).to_contain_text("I checked the form for Jonathan")
                    else:
                        expected = {"question":"organization", "offline":"unchanged",
                                    "unsupported":"one new contact"}[name]
                        await expect(loc("history")).to_contain_text(expected)
                        await expect(loc("save")).to_be_disabled()
                        assert session.chat.draft == initial
            result["actual"] = session.status+" · "+session.chat.history[-1][1]
            assert result["clicks"] == case["save_clicks"], "Unexpected save count"
    finally:
        if await loc("end").is_enabled():
            await loc("end").click()
            await expect(loc("connection")).to_have_text("Session ended")
        await viewer.close()


async def run():
    cases=json.loads((ROOT/"evals/contact_creation.json").read_text())
    results=[]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        url=f"http://127.0.0.1:{sock.getsockname()[1]}"
        server=uvicorn.Server(uvicorn.Config(main.app,log_level="warning"))
        task=asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(20):
                while not server.started:
                    await asyncio.sleep(.05)
            async with async_playwright() as driver:
                browser=await driver.chromium.launch()
                for case in cases:
                    result=dict(case, clicks=0, passed=False, model="scripted fixture")
                    started=time.perf_counter()
                    try:
                        await asyncio.wait_for(scenario(browser,url,case,result),20)
                        result["passed"]=True
                    except Exception as exc:
                        result["error"]=str(exc)[:400] or type(exc).__name__
                    result["elapsed_ms"]=round((time.perf_counter()-started)*1000)
                    print(case["id"],result["passed"],result.get("error",""),flush=True)
                    results.append(result)
                await browser.close()
        finally:
            server.should_exit=True
            await task
    out=ROOT/"eval_runs"
    out.mkdir(exist_ok=True)
    report={"utc":datetime.now(timezone.utc).isoformat(),"mode":"Local Chromium, simulated CRM and model", "cases":results}
    (out/"local.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
    if not all(r["passed"] for r in results):
        raise SystemExit(1)


if __name__=="__main__":
    asyncio.run(run())
