"""Smoke test a running local viewer against the real demo without saving."""
import asyncio

from playwright.async_api import async_playwright, expect


async def check():
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.goto("http://127.0.0.1:8016/")
        await page.locator("#start").click()
        try:
            await expect(page.locator("#status")).to_contain_text("Draft verified", timeout=240000)
            await page.wait_for_function("document.querySelector('img').naturalWidth === 1280")
            print("Live draft verified and viewport received")
            await page.reload()
            await expect(page.locator("#status")).to_contain_text("Draft verified", timeout=10000)
            print("Session recovered on refresh")
        finally:
            if await page.locator("#end").is_enabled():
                await page.locator("#end").click()
                await expect(page.locator("#connection")).to_have_text("Session ended")
            await browser.close()


if __name__ == "__main__":
    asyncio.run(check())
