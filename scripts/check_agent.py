import asyncio
from time import perf_counter
from playwright.async_api import async_playwright, expect


async def check():
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.goto("http://127.0.0.1:8016/")
        await expect(page.locator("#welcome")).to_be_visible()
        await page.locator("#typeInstead").click()
        for text, expected in [("Create Ava Example with ava@example.com","Ava"),
                               ("Change first name to Maya","Maya")]:
            started = perf_counter()
            await page.locator("input").fill(text)
            await page.locator("#send").click()
            try:
                await expect(page.locator("#draft")).to_contain_text(expected, timeout=35000)
                await expect(page.locator("#save")).to_be_enabled(timeout=150000)
                await expect(page.locator("#activity")).to_contain_text("Contact form opened")
                print("Input to verified draft (ms)",round((perf_counter()-started)*1000))
            finally:
                print(await page.locator("#provider").inner_text(), await page.locator("#status").inner_text())
                print(await page.locator("#history").inner_text())
        await page.locator("#cancel").click()
        await expect(page.locator("#draft")).to_be_empty()
        await page.locator("#end").click()
        await browser.close()


if __name__ == "__main__":
    asyncio.run(check())
