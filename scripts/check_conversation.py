"""Exercise simulated speech on the real viewer and CRM. Never request submission."""
import asyncio
import os
from pathlib import Path
from time import monotonic

from playwright.async_api import async_playwright, expect


async def check():
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.add_init_script(path=Path(__file__).resolve().parents[1]/"tests/voice_fixture.js")
        started = monotonic()

        async def say(text, expected):
            await page.evaluate("text => say(text)", text)
            await expect(page.locator("#history .message:not(.mine)").last).to_contain_text(expected, timeout=65000)
            print(round(monotonic()-started,1), text, flush=True)

        try:
            await page.goto(os.environ.get("VIEWER_URL","http://127.0.0.1:8016/"))
            await page.select_option("#audioMode","headset")
            await page.click("#mic")
            await say("I want to create a contact","first and last name")
            await say("Ava Example","skip email")
            await say("What is Accounts for","organization")
            await say("ava at example dot com","ava@example.com")
            await expect(page.locator("#save")).to_be_enabled()
            await say("Uh can you add birthday","month")
            await expect(page.locator("#save")).to_be_disabled()
            await say("August 15 1998","1998-08-15")
            await say("Could we use Maya as the first name instead","Maya Example")
            await expect(page.locator("#save")).to_be_enabled()
            if os.environ.get("CHECK_REVISIONS") == "1":
                await say("What phone types are available", "The form offers")
                await say("Change first name to June and set city to Leeds", "June Example")
                await say("Undo that", "Maya Example")
                await say("Redo", "June Example")
                await say("Clear city", "Ready to save")
                await expect(page.locator("#draft")).not_to_contain_text("Leeds")
                await say("Use the previous first name", "Maya Example")
                await expect(page.locator("#save")).to_be_enabled()
            await page.reload()
            await expect(page.locator("#draft")).to_contain_text("Maya Example")
            await expect(page.locator("#draft")).to_contain_text("1998-08-15")
            await expect(page.locator("#save")).to_be_disabled()
            await page.click("#cancel")
            await expect(page.locator("#draft")).to_be_empty()
            print("Refresh preserved details, revoked approval and allowed cancellation.")
        finally:
            if await page.locator("#end").is_enabled():
                await page.click("#end")
                await expect(page.locator("#connection")).to_have_text("Session ended")
            await browser.close()


if __name__=="__main__":
    asyncio.run(check())
