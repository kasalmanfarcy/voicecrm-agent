import asyncio
import socket
import unittest
from pathlib import Path
from unittest.mock import patch

import uvicorn
from playwright.async_api import async_playwright, expect

from app import main
from app.browser.contacts import DEMO
from app.providers import Turn

HERE = Path(__file__).parent


async def fixture(page):
    await page.context.route("**/*", lambda route: route.fulfill(
        content_type="text/html", body=(HERE / "contact_fixture.html").read_text()))
    await page.goto(DEMO+"#Contact/create")


class CrudTest(unittest.IsolatedAsyncioTestCase):
    async def test_spoken_lifecycle(self):
        creation = Turn(action="draft",first="Ava",last="Example",email="ava@example.com")
        with socket.socket() as sock, patch.object(main, "open_form", fixture), patch(
                "app.agent.interpret", return_value=(creation, "fixture")) as model:
            sock.bind(("127.0.0.1",0))
            url=f"http://127.0.0.1:{sock.getsockname()[1]}"
            server=uvicorn.Server(uvicorn.Config(main.app,log_level="warning"))
            task=asyncio.create_task(server.serve(sockets=[sock]))
            try:
                async with asyncio.timeout(15):
                    while not server.started:
                        await asyncio.sleep(.05)
                async with async_playwright() as driver:
                    browser=await driver.chromium.launch()
                    viewer=await browser.new_page()
                    await viewer.add_init_script(path=HERE/"voice_fixture.js")
                    await viewer.goto(url)
                    await viewer.locator("#audioMode").select_option("headset")
                    await viewer.locator("#mic").click()
                    session=list(main.sessions.values())[0]

                    async def say(text, status):
                        await viewer.evaluate("text=>say(text)",text)
                        await expect(viewer.locator("#status")).to_have_text(status,timeout=9000)

                    await say("Create Ava Example with ava@example.com","Draft verified · Unsaved")
                    await viewer.evaluate("say('Set birthday to February 29 2000 and set city to Bangalore')")
                    await expect(viewer.locator("#draft")).to_contain_text("Birthday · 2000-02-29")
                    await expect(viewer.locator("#save")).to_be_enabled()
                    await say("Confirm save","Saved and verified")
                    await say("Read this contact","Contact opened")
                    await say("Change birthday to March 15 2000","Review update")
                    await say("Change email to maya example.com","Waiting for details")
                    await say("Yes","Review update")
                    self.assertEqual(session.chat.draft.email,"maya@example.com")
                    await viewer.evaluate("say('Change first name to Maya')")
                    await expect(viewer.locator("#draft")).to_contain_text("Maya Example")
                    await expect(viewer.locator("#save")).to_be_enabled()
                    await expect(viewer.locator("#save")).to_have_text("Confirm update")
                    await say("Confirm update","Update verified")
                    await say("Find Maya Example","Contact opened")
                    await say("Delete this contact","Review delete")
                    old_ticket=session.chat.ticket
                    await viewer.evaluate("say('Confirm save')")
                    await viewer.wait_for_function("t=>ticket && ticket!==t", arg=old_ticket)
                    await expect(viewer.locator("#history")).to_contain_text("Remove Maya")
                    self.assertEqual(await session.page.evaluate("localStorage.writes"),"2")
                    other=await browser.new_page()
                    await other.goto(url)
                    await other.locator("input").fill("Delete Maya Example")
                    await other.locator("#send").click()
                    await expect(other.locator("#history")).to_contain_text("created and verified in this session")
                    await expect(other.locator("#save")).to_be_disabled()
                    await other.close()
                    await say("Cancel","Ready")
                    self.assertEqual(len(session.owned),1)
                    async def restored(page):
                        await fixture(page)
                        await page.evaluate("""localStorage.data=JSON.stringify(['Maya','Example','maya@example.com','','03/15/2000','Bangalore',''])""")
                    with patch.object(main,"open_list",restored):
                        await say("Delete Maya Example","Review delete")
                        await say("Confirm delete","Deletion verified")
                    self.assertFalse(session.owned)
                    model.assert_not_awaited()
                    await browser.close()
            finally:
                server.should_exit=True
                await task

    async def test_duplicate_and_stale_record(self):
        from app.browser.contacts import Contact, DraftChanged
        from app.browser.records import check_original
        from app.contact_commands import resolve
        a = Contact("Ada","Example","ada@example.com")
        b = Contact("Ada","Example","other@example.com")
        session = main.Session()
        session.owned = {"first":a, "second":b}
        self.assertEqual(len(resolve(session,"Ada Example")),2)
        self.assertEqual(resolve(session,b.email),["second"])
        with patch("app.browser.records.read",return_value=b):
            with self.assertRaises(DraftChanged):
                await check_original(None,"first",a)
