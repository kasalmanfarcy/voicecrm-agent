import unittest
from playwright.async_api import async_playwright
from app.browser.contacts import Contact, DEMO, fill, submit, verify, require_route


class ContactTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        driver = await async_playwright().start()
        self.addAsyncCleanup(driver.stop)
        browser = await driver.chromium.launch(channel="chromium")
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page()
        self.page.set_default_timeout(3000)
        self.draft = Contact.synthetic()
        self.approval = "save " + self.draft.email
        await self.page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="""
        <main id="main">
        <input placeholder="First Name"><input placeholder="Last Name">
        <div class="field" data-name="emailAddress"><input type="email"></div>
        <button onclick="localStorage.saved=JSON.stringify([...document.querySelectorAll('input')].map(x=>x.value));location.hash='Contact/view/123'">Save</button>
        </main>
        <script>
        if(localStorage.saved){
          const [first,last,email]=JSON.parse(localStorage.saved);
          document.querySelector('main').innerHTML='<h1>'+first+' '+last+'</h1><span>'+email+'</span>';
        }
        </script>"""))
        await self.page.goto(DEMO + "#Contact/create")
        await fill(self.page, self.draft)

    async def test_cancel(self):
        self.assertFalse(await submit(self.page, self.draft, ""))
        self.assertIsNone(await self.page.evaluate("localStorage.getItem('saved')"))

    async def test_edit(self):
        await self.page.get_by_placeholder("First Name").fill("Changed")
        with self.assertRaisesRegex(RuntimeError, "Draft changed"):
            await submit(self.page, self.draft, self.approval)
        self.assertIsNone(await self.page.evaluate("localStorage.getItem('saved')"))

    async def test_save_and_reopen(self):
        self.assertTrue(await submit(self.page, self.draft, self.approval))
        self.assertEqual(await verify(self.page, self.draft), DEMO + "#Contact/view/123")
        with self.assertRaises(RuntimeError):
            require_route("https://example.com/#Contact/create", "Contact/create")
