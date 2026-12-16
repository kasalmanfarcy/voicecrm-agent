import asyncio
from playwright.async_api import async_playwright, expect


async def check():
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        page = await browser.new_page()
        await page.goto("http://127.0.0.1:8003/")
        for text, expected in [("Create Ava Example with ava@example.com","Ava"),
                               ("Change first name to Maya","Maya")]:
            await page.locator("input").fill(text)
            await page.locator("#send").click()
            try:
                await expect(page.locator("#draft")).to_contain_text(expected, timeout=35000)
                await expect(page.locator("#save")).to_be_enabled(timeout=150000)
            finally:
                print(await page.locator("#provider").inner_text(), await page.locator("#status").inner_text())
                print(await page.locator("#history").inner_text())
        await page.locator("#cancel").click()
        await expect(page.locator("#draft")).to_be_empty()
        await page.locator("#end").click()
        await browser.close()


if __name__ == "__main__":
    asyncio.run(check())
