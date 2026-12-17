"""Repeatable transcript stress cases without network access or public writes."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from app.config import public_origin
from app.main import Session


class ConversationMatrix(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.session = Session()
        self.session.open_browser = AsyncMock()
        self.chat = self.session.chat
        self.fill = self.enterContext(patch("app.agent.fill", new_callable=AsyncMock))
        self.model = self.enterContext(patch("app.agent.interpret", side_effect=AssertionError("unexpected provider call")))
        self.submit = self.enterContext(patch("app.agent.submit"))
        await self.chat.respond("Create Ava Example with ava@example.com", self.session)
        self.assertTrue(self.chat.ticket)
        self.original = self.chat.fields.copy()

    async def asyncTearDown(self):
        self.submit.assert_not_called()
        self.model.assert_not_called()

    async def test_cancelled_fill_resumes_from_fields(self):
        started = asyncio.Event()
        async def stall(*args):
            started.set()
            await asyncio.Event().wait()
        self.fill.side_effect = stall
        self.session.job = asyncio.create_task(self.chat.respond("set city to Paris", self.session))
        await asyncio.wait_for(started.wait(), 1)
        await self.session.pause()
        self.assertIsNone(self.chat.ticket)
        self.fill.side_effect = None
        await self.chat.respond("resume", self.session)
        self.assertEqual(self.chat.draft.city, "Paris")
        self.assertTrue(self.chat.ticket)

    async def test_inferred_email_survives_interruption(self):
        for text in ("email is ava atdemo.com","Can you hear me", "Which fields are required?", "Yes"):
            await self.chat.respond(text, self.session)
        self.assertEqual(self.chat.draft.email, "ava@demo.com")

    async def test_typed_question_cannot_become_description(self):
        await self.chat.respond("Add description", self.session)
        await self.chat.respond("What do you have so far?", self.session)
        await self.chat.review(self.session)
        self.assertEqual(self.chat.fields, self.original)
        self.assertIsNone(self.chat.ticket)

    async def test_overlap_navigation_with_conversation(self):
        from unittest.mock import Mock
        session = Session()
        started, ready = asyncio.Event(), asyncio.Event()
        async def load(background=False):
            self.assertTrue(background)
            started.set()
            await ready.wait()
            session.page = Mock(url="https://demo.us.espocrm.com/#Contact/create")
            session.page.is_closed.return_value = False
        session.open_browser = AsyncMock(side_effect=load)
        async with session.available:
            session.pending = ["Create a contact"]
            await session.process_turns()
            await asyncio.wait_for(started.wait(),1)
            session.pending = ["Ava Example", "Can you hear me"]
            await session.process_turns()
            self.assertEqual(session.chat.fields, {"first":"Ava","last":"Example"})
            self.assertIsNone(session.chat.ticket)
            ready.set()
            session.pending = ["ava at example dot com"]
            await session.process_turns()
            self.assertTrue(session.chat.ticket)
            session.open_browser.assert_awaited_once()
            self.assertIsNone(session.warming)

    async def test_relative_corrections(self):
        await self.chat.respond("Could we use Maya as the first name instead?", self.session)
        self.assertEqual(self.chat.draft.first, "Maya")
        await self.chat.respond("Wait, change Maya to May", self.session)
        self.assertEqual(self.chat.draft.first, "May")
        self.assertEqual(self.chat.draft.email, self.original["email"])

    async def test_confirmed_restart_clears_old_questions(self):
        for text in ("Add birthday","Create another contact","Yes, Maya Example"):
            await self.chat.respond(text, self.session)
        self.assertEqual(self.chat.fields, {"first":"Maya","last":"Example"})
        self.assertIsNone(self.chat.pending_field)
        self.assertIsNone(self.chat.ticket)

    async def test_host_and_limits(self):
        self.assertEqual(public_origin("https://demo.example.org/"), "https://demo.example.org")
        for bad in ("http://example.org", "https://*", "https://name:password@host", "https://example.org/a"):
            with self.assertRaises(ValueError):
                public_origin(bad)
        for i in range(45):
            self.assertTrue(self.session.allow_action(i))
        self.assertFalse(self.session.allow_action(45))
        self.assertTrue(self.session.allow_action(60))


def scenario(label, reply, key, expected, intro):
    async def run(self):
        old = self.chat.ticket
        await self.chat.respond(intro + label, self.session)
        self.assertIsNone(self.chat.ticket)
        self.assertIsNone(self.chat.pending_create)
        self.assertEqual(self.chat.fields, self.original)
        await self.chat.respond("Which fields are required?", self.session)
        await self.chat.review(self.session)
        self.assertIsNone(self.chat.ticket)
        await self.chat.respond(reply, self.session)
        self.assertEqual(self.chat.fields, self.original | {key:expected})
        self.assertTrue(self.chat.ticket)
        self.assertNotEqual(old, self.chat.ticket)
    return run


for label, reply, key, expected in [
    ("birthday", "February 29 2000", "birthday", "2000-02-29"),
    ("date of birth", "15th August 1998", "birthday", "1998-08-15"),
    ("city", "Bangalore", "city", "Bangalore"),
    ("state", "New York", "state", "New York"),
    ("postal code", "00123", "postal", "00123"),
    ("country", "United Kingdom", "country", "United Kingdom"),
    ("street address", "15 Test Street", "street", "15 Test Street"),
    ("description", "Interested in training", "description", "Interested in training"),
    ("assigned user", "Alex Example", "assigned", "Alex Example"),
    ("teams", "Sales and Marketing", "teams", ("Sales","Marketing")),
    ("account", "Acme", "accounts", ("Acme",)),
    ("email", "maya at example dot com", "email", "maya@example.com"),
    ("first name", "M a y a", "first", "Maya"),
    ("last name", "F-A-R-S-I", "last", "Farsi"),
    ("mobile number", "zero double five two", "phone", "0552"),
]:
    for i, intro in enumerate(("Uh can you add ", "I want to change the ", "Actually, please set ", "Could you update my ")):
        setattr(ConversationMatrix, f"test_{label.replace(' ', '_')}_{i}", scenario(label, reply, key, expected, intro))
