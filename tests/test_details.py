import unittest
from unittest.mock import AsyncMock, patch
from playwright.async_api import async_playwright

from app.contact_fields import validate, parse_details, DetailError, TEXT
from app.browser.contacts import DEMO, check_form, fill, Contact, DraftChanged
from app.main import Session


class SpokenDetails(unittest.IsolatedAsyncioTestCase):
    def test_dates(self):
        for text in ("15th of August 1998","August 15, 1998","1998-08-15","15/08/1998","08/15/1998"):
            self.assertEqual(validate("birthday",text),"1998-08-15")
        for text in ("February 29 2023","12/01/2000","May 3000","2000","2100-01-01"):
            with self.assertRaises(DetailError):
                validate("birthday",text)

    def test_address(self):
        self.assertEqual(parse_details("Set street to 24 Example Road, city Bangalore, state Karnataka, country India, postal code 00123"),
                         dict(street="24 Example Road",city="Bangalore",state="Karnataka",country="India",postal="00123"))
        self.assertEqual(parse_details("Assign him to the Sales team"),{"teams":"Sales"})
        self.assertEqual(parse_details("Assign this contact to Jack Adams"),{"assigned":"Jack Adams"})
        self.assertEqual(validate("teams","Sales and Marketing"),("Sales","Marketing"))
        self.assertEqual(parse_details("Change his birthday to January 12th 1998 and add a description saying interested in training"),
                         dict(birthday="January 12th 1998",description="interested in training"))

    async def test_correction(self):
        session=Session()
        session.open_browser=AsyncMock()
        c=session.chat
        c.fields={"first":"Ava","last":"Example","email":"ava@example.com"}
        with patch("app.agent.fill",new_callable=AsyncMock):
            await c.respond("Set birthday to February 29 2000",session)
            old=c.ticket
            self.assertTrue(old)
            await c.respond("Change birthday to 02/03/2000",session)
            self.assertIsNone(c.ticket)
            self.assertEqual(c.fields["birthday"],"2000-02-29")
            await c.respond("Change birthday to March 2 2000",session)
            self.assertNotEqual(c.ticket,old)
            self.assertEqual(c.draft.birthday,"2000-03-02")
            await c.respond("Set description to Interested in training",session)
            self.assertEqual(c.draft.description,"Interested in training")
            self.assertEqual(c.draft.email,"ava@example.com")

    async def test_fields_and_identity(self):
        async with async_playwright() as driver:
            browser=await driver.chromium.launch()
            page=await browser.new_page()
            page.set_default_timeout(3000)
            form='<main id="main"><input placeholder="First Name"><input placeholder="Last Name"><div class="field" data-name="emailAddress"><input type=email></div>'
            form+=''.join(f'<input data-name="{key}">' for key in TEXT.values())
            form+='<div class="field" data-name="teams"><div class="list-group-item" data-id="1">Sales</div></div></main>'
            await page.route('**/*',lambda route:route.fulfill(content_type='text/html',body=form))
            await page.goto(DEMO+'#Contact/create')
            session = Session()
            session.page = page
            chat = session.chat
            with patch("app.agent.interpret", side_effect=AssertionError("unexpected model call")) as model:
                for text in ("Hi I want to create a contact", "First name is Salman last name is f-a-r-c-y-frc",
                             "Can you hear me", "Melodby Salman at the rightfarsi.com", "Farsi.com",
                             "Nothing can you show me the contact page form"):
                    await chat.respond(text, session)
                self.assertEqual(chat.fields, {"first":"Salman"})
                self.assertEqual(await page.get_by_placeholder("First Name").input_value(), "Salman")
                self.assertIsNone(chat.ticket)
                for text in ("His name is Salman last name is Farsi", "Hey open the FRM page",
                             "I want to create a contact so open the page", "Uh email would be Salman at varsi.com",
                             "Okay open I want to see", "Show me my contact page"):
                    await chat.respond(text, session)
                self.assertTrue(chat.ticket)
                await chat.respond("You have those right", session)
                self.assertIn("salman@varsi.com", chat.history[-1][1])
                self.assertIn("mobile number", chat.history[-1][1])
                await chat.respond("Uh can you add birthday", session)
                self.assertIsNone(chat.pending_create)
                self.assertTrue(chat.awaiting_birthday)
                chat.pending_create = "birthday"
                await chat.respond("No I want to add birthday", session)
                await chat.respond("02/03/2000", session)
                await chat.review(session)
                self.assertIsNone(chat.ticket)
                await chat.respond("March 2 2000", session)
                self.assertTrue(chat.ticket)
                self.assertEqual(chat.draft, Contact("Salman","Farsi","salman@varsi.com",birthday="2000-03-02"))
                await check_form(page, chat.draft)
                model.assert_not_called()
            draft=Contact("Ava","Example","",birthday="2000-02-29",teams=("Sales",),street="Example",postal="00123",city="Boston",state="MA",country="USA",description="Check this")
            await fill(page,draft)
            await page.locator('[data-id]').evaluate("e=>e.dataset.id='2'")
            with self.assertRaises(DraftChanged):
                await check_form(page,draft)
            await page.locator('[data-id]').evaluate("e=>e.dataset.id='1'")
            await page.locator('[data-name=addressCity]').fill('Changed')
            with self.assertRaises(DraftChanged):
                await check_form(page,draft)
            await browser.close()

    async def test_uncertain_selection(self):
        session=Session()
        session.open_browser=AsyncMock()
        chat=session.chat
        chat.fields={"first":"Test","last":"Example","email":"test@example.com"}
        with patch("app.agent.fill",new_callable=AsyncMock) as fill_form:
            await chat.respond("Set teams to Sales",session)
            self.assertTrue(chat.ticket)
            fill_form.side_effect=DetailError("No unique team match.")
            await chat.respond("Set teams to Unknown",session)
            self.assertIsNone(chat.ticket)
            self.assertIsNone(chat.draft)
            self.assertIn("unique",chat.history[-1][1])
            await chat.review(session)
            self.assertIsNone(chat.ticket)
            fill_form.side_effect=None
            await chat.respond("Set teams to Sales",session)
            await chat.respond("Add team Marketing",session)
            self.assertEqual(chat.draft.teams,("Sales","Marketing"))

    def test_combined_tool_call(self):
        import json
        from app.providers import groq
        arguments=dict(action="draft", first="Ava", last="Example",birthday="January 10th, 1998",city="Bangalore",teams=["Sales team"])
        call={"function":{"name":"route","arguments":json.dumps(arguments)}}
        with patch("app.providers.groq_api_key",return_value="fixture"),patch("app.providers.post",return_value={
                "choices":[{"message":{"tool_calls":[call]}}]}):
            turn=groq("Create Ava Example. Birthday January 10th, 1998. Lives in Bangalore. Assign to the Sales team.",{},[])
        self.assertEqual(turn.teams,("Sales",))
        self.assertEqual(turn.details()["city"],"Bangalore")
