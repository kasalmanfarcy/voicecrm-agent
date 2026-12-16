import asyncio
from pathlib import Path
from contextlib import suppress

from playwright.async_api import async_playwright
from app.browser.contacts import Contact, open_form, fill, submit, verify


async def main():
    draft = Contact.synthetic()
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(headless=False)
        page = await browser.new_page()
        page.set_default_timeout(120000)
        try:
            print("Opening the public EspoCRM form")
            await open_form(page)
            await fill(page, draft)
            print("Verified draft:", draft)
            approval = input(f"Type save {draft.email} to submit once, or Enter to cancel: ")
            if not await submit(page, draft, approval):
                print("Cancelled before saving.")
                return
            print("Save clicked. Checking persisted details.")
            print("Verified record:", await verify(page, draft))
            input("Press Enter to close Chromium.")
        except Exception:
            with suppress(Exception):
                await page.screenshot(path=Path("artifacts") / f"{draft.email}.png", timeout=5000)
            print("Run interrupted. If Save was attempted, check the CRM before retrying.")
            raise
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
