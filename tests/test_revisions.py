import unittest
from unittest.mock import AsyncMock, patch
from playwright.async_api import async_playwright, Error as BrowserError

from app.browser.contacts import DEMO, DraftChanged, check_form
from app.main import Session
from app.form_questions import NAMES


class DraftCases(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.session = Session()
        self.session.open_browser = AsyncMock()
        self.chat = self.session.chat
        self.fill = self.enterContext(patch("app.agent.fill",new_callable=AsyncMock))
        self.model = self.enterContext(patch("app.agent.interpret",side_effect=AssertionError("unexpected model call")))
        self.submit = self.enterContext(patch("app.agent.submit"))
        await self.say("Create Ava Example with ava@example.com")

    async def say(self,text):
        await self.chat.respond(text,self.session)

    async def asyncTearDown(self):
        self.model.assert_not_called()
        self.submit.assert_not_called()

    async def test_multiple_edits_are_atomic(self):
        original = self.chat.fields.copy()
        await self.say("Change first name to Maya and set birthday to 01/02/2000")
        self.assertEqual(self.chat.fields,original)
        self.assertIsNone(self.chat.ticket)
        await self.say("Change first name to Maya and set birthday to April 3 2000 and update city to Boston")
        self.assertEqual(self.chat.fields,original | {"first":"Maya","birthday":"2000-04-03","city":"Boston"})
        ticket = self.chat.ticket
        await self.say("What birthday did you enter?")
        await self.say("Undo that")
        self.assertEqual(self.chat.fields,original)
        self.assertNotEqual(ticket,self.chat.ticket)
        await self.say("Redo")
        self.assertEqual(self.chat.draft.first,"Maya")
        await self.say("Change it back")
        await self.say("Change city to Austin")
        await self.say("Redo")
        self.assertEqual(self.chat.fields,original | {"city":"Austin"})
        self.assertIsNone(self.chat.ticket)

    async def test_correct_field_after_unrelated_turn(self):
        await self.say("Set city to Leeds")
        await self.say("Set city to York")
        await self.say("Change first name to May")
        await self.say("Use the previous city")
        self.assertEqual(self.chat.draft.city,"Leeds")
        self.assertEqual(self.chat.draft.first,"May")
        await self.say("Clear last name")
        self.assertEqual(self.chat.fields["last"],"Example")
        self.assertIsNone(self.chat.ticket)
        await self.say("Create a new contact")
        await self.say("Yes, New Person")
        await self.say("Undo")
        self.assertEqual(self.chat.fields,{"first":"New","last":"Person"})

    async def test_same_value_during_prompt_preserves_unrelated_change(self):
        await self.say("Set city to York")
        await self.say("Set country to UK")
        await self.say("Change city")
        await self.say("Same as before")
        self.assertEqual(self.chat.draft.city,"York")
        self.assertEqual(self.chat.draft.country,"UK")
        self.assertIsNone(self.chat.pending_field)
        await self.say("Clear address")
        self.assertIn("Which part",self.chat.history[-1][1])
        self.assertIsNone(self.chat.ticket)

    async def test_browser_failure_one_retry(self):
        self.fill.reset_mock()
        self.fill.side_effect=[BrowserError("connection closed"), None]
        await self.say("Change first name to June")
        self.assertEqual(self.fill.await_count,2)
        self.assertTrue(self.chat.ticket)
        self.fill.side_effect=BrowserError("offline")
        await self.say("Change first name to April")
        self.assertEqual(self.fill.await_count,4)
        self.assertIsNone(self.chat.ticket)
        self.assertEqual(self.chat.fields["first"],"April")

    async def test_history_is_bounded(self):
        for n in range(25):
            await self.say(f"Set description to Draft {n}")
        self.assertEqual(len(self.chat.revisions.past),20)
        self.chat.locked=True
        await self.say("Undo")
        self.assertEqual(self.chat.fields["description"],"Draft 24")


def reversal(key, label, command):
    async def run(self):
        value={"phone":"123456","birthday":"2000-02-29","teams":("Sales",),"accounts":("Example",)}.get(key,"Sample")
        self.chat.fields[key]=value
        before=self.chat.fields.copy()
        await self.say(command.format(label))
        self.assertFalse(self.chat.fields[key])
        self.assertTrue(self.chat.ticket)
        await self.say("Undo the last change")
        self.assertEqual(self.chat.fields,before)
        await self.say("Redo")
        self.assertFalse(self.chat.fields[key])
        await self.say("Restore the "+label)
        self.assertEqual(self.chat.fields,before)
    return run


for key,label in NAMES.items():
    if key!="last":
        for index,command in enumerate(("Clear {}","Remove my {}","Please erase the {}","Leave {} blank","Can you clear the {} field")):
            setattr(DraftCases,f"test_clear_{key}_{index}",reversal(key,label,command))


def mixed_edit(command, phrase, field, expected):
    async def run(self):
        before=self.chat.fields.copy()
        await self.say(f"{command} first name to Mia and {phrase}")
        self.assertEqual(self.chat.fields, before | {"first":"Mia",field:expected})
        self.assertTrue(self.chat.ticket)
        await self.say("What else is missing?")
        self.assertIsNone(self.chat.ticket)
        await self.say("Change that back")
        self.assertEqual(self.chat.fields,before)
        self.assertTrue(self.chat.ticket)
    return run


for phrase, field, expected in [
    ("set city to London","city","London"),
    ("change surname to Miller","last","Miller"),
    ("set country to India","country","India"),
    ("set date of birth to 15 August 1998","birthday","1998-08-15"),
    ("set postal code to 00123","postal","00123"),
    ("set mobile to zero double five one","phone","0551"),
    ("change email to mia at example dot com","email","mia@example.com"),
    ("set teams to Sales and Marketing","teams",("Sales","Marketing")),
    ("set street address to 9 Test Lane","street","9 Test Lane"),
    ("set description to Interested in training","description","Interested in training"),
    ("set assigned user to Alex Example","assigned","Alex Example"),
    ("set account to Example","accounts",("Example",)),
]:
    for i, command in enumerate(("Change","Please set","Could you update","Actually correct")):
        setattr(DraftCases,f"test_batch_{field}_{i}",mixed_edit(command,phrase,field,expected))


class LiveControls(unittest.IsolatedAsyncioTestCase):
    async def test_removal_validation_and_recovery(self):
        async with async_playwright() as driver:
            browser=await driver.chromium.launch()
            session=Session()
            async def open_form():
                page=session.page=await browser.new_page()
                page.set_default_timeout(2000)
                html="""<main id="main"><input placeholder="First Name"><input placeholder="Last Name">
                <div class="field" data-name="emailAddress"><input type=email></div>
                <div class="field" data-name="phoneNumber"><select><option>Mobile</option><option>Work</option></select>
                <input class="phone-number"></div>
                <input data-name="addressCity" maxlength="10"><textarea data-name="description"></textarea>
                <div class="field" data-name="assignedUser">
                <input data-name="assignedUserName"><input type=hidden data-name="assignedUserId">
                <button data-action="clearLink" onclick="this.parentNode.querySelectorAll('input').forEach(i=>i.value='')">Clear</button></div>
                </main>"""
                await page.route("**/*",lambda route: route.fulfill(content_type="text/html",body=html))
                await page.goto(DEMO+"#Contact/create")
            session.open_browser=AsyncMock(side_effect=open_form)
            chat=session.chat
            async def say(text):
                await chat.respond(text,session)
            with patch("app.agent.interpret",side_effect=AssertionError("unexpected model call")):
                await say("What phone types are available?")
                self.assertIn("Mobile, Work",chat.history[-1][1])
                await say("List the fields on this form")
                self.assertIn("city",chat.history[-1][1])
                await say("Create Ava Example with ava@example.com")
                await say("Set city to Paris and change phone to 123456")
                self.assertTrue(chat.ticket)
                page=session.page
                await say("Clear phone")
                self.assertEqual(await page.locator(".phone-number").input_value(),"")
                await say("Clear city")
                self.assertTrue(chat.ticket)
                city=page.locator('[data-name=addressCity]')
                self.assertEqual(await city.input_value(),"")
                await city.fill("Injected")
                with self.assertRaises(DraftChanged):
                    await check_form(page,chat.draft)
                await say("Undo")
                self.assertEqual(await city.input_value(),"Paris")
                await say("Change city to A very long city name")
                self.assertIsNone(chat.ticket)
                self.assertIn("10 characters",chat.history[-1][1])
                self.assertEqual(await city.input_value(),"Paris")
                await say("Undo")
                await page.close()
                await chat.review(session)
                self.assertTrue(chat.ticket)
                self.assertEqual(session.open_browser.await_count,2)
                await check_form(session.page,chat.draft)
            await browser.close()
