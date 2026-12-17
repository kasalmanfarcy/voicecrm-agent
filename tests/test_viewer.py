import asyncio
import socket
import unittest
from unittest.mock import patch, AsyncMock
from pathlib import Path

import uvicorn
from playwright.async_api import async_playwright, expect
from app import main
from app.providers import Turn


async def fixture(page):
    await page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="""
        <main id="main"><input placeholder="First Name"><input placeholder="Last Name">
        <div class="field" data-name="emailAddress"><input type="email"></div></main>"""))
    await page.goto("https://demo.us.espocrm.com/#Contact/create")


class ViewerTests(unittest.IsolatedAsyncioTestCase):
    async def test_isolation_reconnect_and_end(self):
        with socket.socket() as sock, patch.object(main, "open_form", fixture):
            sock.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{sock.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(main.app, log_level="warning"))
            task = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                async with asyncio.timeout(15):
                    while not server.started:
                        if task.done():
                            await task
                            self.fail("Server did not start")
                        await asyncio.sleep(.05)
                async with async_playwright() as driver:
                    browser = await driver.chromium.launch()
                    a, b = await browser.new_page(), await browser.new_page()
                    # Link previews and basic HTTP probes never connect a socket.
                    for _ in range(main.LIMIT + 1):
                        response = await a.request.get(url, headers={"Cookie":"voicecrm=unused"})
                        self.assertEqual(response.status, 200)
                    self.assertFalse(main.sessions)
                    for viewer in (a, b):
                        await viewer.goto(url)
                        await expect(viewer.locator("#status")).to_have_text("Ready")
                        await expect(viewer.locator("#welcome")).to_be_visible()
                        await viewer.locator("#typeInstead").click()
                        await expect(viewer.locator("input")).to_be_focused()
                        await viewer.locator("#start").click()
                        await expect(viewer.locator("#status")).to_contain_text("Draft verified")
                        await viewer.wait_for_function("document.querySelector('img').naturalWidth === 1280")
                    first, second = main.sessions.values()
                    self.assertIsNot(first.context, second.context)
                    email = lambda session: session.page.locator('input[type=email]').input_value()
                    original = await email(first)
                    self.assertNotEqual(original, await email(second))
                    await a.reload()
                    await expect(a.locator("#status")).to_contain_text("Draft verified")
                    self.assertEqual(original, await email(first))
                    async def respond(text, fields, history):
                        await asyncio.sleep(.3)
                        return {"Ava": Turn(action="draft", first="Ava"),
                                "Maya": Turn(action="draft", first="Maya"),
                                "Accounts?": Turn(action="accounts")}[text], "Test"

                    with patch("app.agent.interpret", respond):
                        for text in ("Ava", "Maya", "Accounts?"):
                            await a.locator("input").fill(text)
                            await a.locator("input").press("Enter")
                        await expect(a.locator("#history")).to_contain_text("Ready to review Maya")
                        await expect(a.locator("#history")).to_contain_text("form for Ava")
                        await expect(a.locator("#save")).to_be_disabled()
                        await a.locator("input").fill("continue")
                        await a.locator("input").press("Enter")
                        await expect(a.locator("#save")).to_be_enabled()
                        self.assertEqual(first.chat.draft.first, "Maya")
                        self.assertEqual(first.chat.draft.email, original)
                    await a.locator("input").fill("Update the email to Salman example.com")
                    await a.locator("input").press("Enter")
                    await expect(a.locator("#history")).to_contain_text("Did you mean salman@example.com?")
                    await expect(a.locator("#save")).to_be_disabled()
                    self.assertEqual(await email(first), original)
                    await a.locator("input").fill("Yes")
                    await a.locator("input").press("Enter")
                    await expect(a.locator("#save")).to_be_enabled()
                    self.assertEqual(await email(first), "salman@example.com")
                    self.assertEqual(first.chat.draft.first, "Maya")
                    for width in (1440, 640, 375):
                        await a.set_viewport_size({"width": width, "height": 850})
                        self.assertTrue(await a.evaluate("document.body.scrollWidth <= innerWidth"))
                        await a.locator("#expand").click()
                        await expect(a.locator("section")).to_have_class("full")
                        await a.keyboard.press("Escape")
                        await expect(a.locator("#expand")).to_have_attribute("aria-pressed", "false")
                    await a.locator("#undo").click()
                    await expect(a.locator("#draft")).to_contain_text(original)
                    await a.locator("#redo").click()
                    await expect(a.locator("#draft")).to_contain_text("salman@example.com")
                    await expect(a.locator("#save")).to_be_enabled()
                    await a.evaluate("socket.close()")
                    await expect(a.locator("#connection")).to_have_text("Reconnecting…")
                    await expect(a.locator("#connection")).to_have_text("Connected")
                    await expect(a.locator("#save")).to_be_disabled()
                    self.assertEqual(await email(first), "salman@example.com")
                    await a.add_init_script(path=Path(__file__).with_name("voice_fixture.js"))
                    await a.reload()
                    await a.locator("#mic").click()
                    await a.evaluate("say('Review')")
                    await expect(a.locator("#save")).to_be_enabled()
                    await a.wait_for_function("replies.length > 0")
                    # Simulate delayed callbacks from the mic that heard the speaker.
                    self.assertTrue(await a.evaluate("rec.aborted"))
                    before = list(first.chat.history)
                    await a.evaluate("say('Confirm save'); rec.onend(); say(reply.text)")
                    await expect(a.locator("#voiceNote")).to_contain_text("Mic paused")
                    await a.evaluate("reply.onend({type:'end'})")
                    await a.wait_for_function("!rec.aborted")
                    self.assertEqual(first.chat.history, before)
                    await a.evaluate("say('Review')")
                    await a.wait_for_function("replies.length===2")
                    await a.locator("#stop").click()
                    await a.wait_for_function("!rec.aborted")
                    await a.evaluate("say('Review')")
                    await a.wait_for_function("replies.length===3")
                    await a.evaluate("reply.onend({type:'end'})")
                    await a.wait_for_function("!rec.aborted")
                    with patch("app.agent.submit", new_callable=AsyncMock, return_value=True) as submit, \
                         patch("app.agent.verify", new_callable=AsyncMock) as verify, \
                         patch("app.agent.interpret", return_value=(Turn(action="draft",first="Zoe"),"Test")):
                        await a.evaluate("""()=>{
                            rec.onspeechstart();
                            rec.onresult({resultIndex:0,results:[
                                {0:{transcript:'Confirm save',confidence:.22},isFinal:true}]});
                        }""")
                        await a.wait_for_function("rec.aborted")
                        await a.evaluate("reply.onend({type:'end'})")
                        await a.wait_for_function("!rec.aborted")
                        submit.assert_not_awaited()
                        await a.evaluate("say('Confirm save.')")
                        await expect(a.locator("#voiceNote")).to_contain_text("2 seconds")
                        self.assertGreater(await a.evaluate("cancelCount"), 0)
                        await a.evaluate("say('Change first name to Zoe')")
                        await expect(a.locator("#draft")).to_contain_text("Zoe")
                        await expect(a.locator("#save")).to_be_enabled()
                        await a.wait_for_function("rec.aborted")
                        await a.evaluate("reply.onend({type:'end'})")
                        await a.wait_for_function("!rec.aborted")
                        await asyncio.sleep(2.1)
                        submit.assert_not_awaited()
                        await a.evaluate("say('Confirm save')")
                        await expect(a.locator("#status")).to_have_text("Saved and verified")
                        submit.assert_awaited_once()
                        verify.assert_awaited_once()
                        self.assertEqual(submit.await_args.args[1].first, "Zoe")
                    await b.add_init_script(path=Path(__file__).with_name("voice_fixture.js"))
                    await b.reload()
                    await b.locator("#mic").click()
                    await b.evaluate("rec.onerror({error:'not-allowed'})")
                    await expect(b.locator("#voiceNote")).to_contain_text("blocked")
                    await expect(b.locator("#send")).to_be_enabled()
                    await b.locator("#audioMode").select_option("headset")
                    await b.locator("#mic").click()
                    await b.evaluate("say('Review')")
                    await b.wait_for_function("replies.length > 0")
                    self.assertFalse(await b.evaluate("!!rec.aborted"))
                    await b.evaluate("say('Stop')")
                    self.assertGreater(await b.evaluate("cancelCount"), 0)
                    await b.evaluate("rec.onerror({error:'network'})")
                    await expect(b.locator("#voiceNote")).to_contain_text("Retrying")
                    await b.wait_for_function("!rec.aborted")
                    await b.evaluate("say('Hey can you create')")
                    await asyncio.sleep(.5)
                    self.assertFalse(any("Hey can you create" in text for _, text in second.chat.history))
                    await b.evaluate("say('a contact')")
                    await expect(b.locator("#history")).to_contain_text("Hey can you create a contact")
                    await expect(b.locator("#history")).to_contain_text("discard the unsaved draft")
                    await b.evaluate("say('Yes, John Smith')")
                    await expect(b.locator("#draft")).to_have_text("John Smith")
                    await expect(b.locator("#save")).to_be_disabled()
                    await b.evaluate("""()=>{
                        rec.onspeechstart();
                        const first={0:{transcript:'Change first name to'}, isFinal:true};
                        rec.onresult({resultIndex:0,results:[first,{0:{transcript:'May'},isFinal:false}]});
                        rec.onresult({resultIndex:1,results:[first,{0:{transcript:'Maya'},isFinal:true}]});
                    }""")
                    await expect(b.locator("#draft")).to_have_text("Maya Smith")
                    await b.evaluate("""()=>{
                        rec.onspeechstart();
                        rec.onresult({resultIndex:0,results:[
                            {0:{transcript:'Confirm save'},isFinal:true},
                            {0:{transcript:'wait'},isFinal:false}]});
                        rec.onend();
                    }""")
                    await expect(b.locator("#status")).to_have_text("Paused")
                    self.assertEqual(second.chat.fields, {"first":"Maya","last":"Smith"})
                    await a.locator("#end").click()
                    await expect(a.locator("#connection")).to_have_text("Session ended")
                    await expect(a.locator("#history")).to_be_empty()
                    await expect(a.locator("#draft")).to_be_empty()
                    await expect(a.locator("input")).to_be_disabled()
                    self.assertEqual(list(main.sessions.values()), [second])
                    await browser.close()
            finally:
                server.should_exit = True
                await task
