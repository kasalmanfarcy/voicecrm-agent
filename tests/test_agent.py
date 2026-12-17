import unittest
from unittest.mock import patch, AsyncMock, Mock
from app.agent import Conversation
from app.providers import Turn, interpret, reconcile


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def test_incomplete_tool_arguments(self):
        partial = Turn(action="draft", email="ava@example.com")
        result = reconcile(partial, "Create Ava Example with ava@example.com")
        self.assertEqual((result.first, result.last), ("Ava", "Example"))
        self.assertEqual(reconcile(partial, "Change first name to Maya").first, "Maya")
        self.assertEqual(reconcile(partial, "Create a contact with ava@example.com").first, "")

    async def test_failover(self):
        with patch("app.providers.groq", side_effect=TimeoutError), patch("app.providers.decide", return_value={
            "answers":{"draft":{"probabilities":{"yes":.9,"no":.1}}}}):
            turn, provider = await interpret("Change first name to Maya", {}, [])
            self.assertEqual((provider, turn.first), ("NVIDIA", "Maya"))

    async def test_draft(self):
        chat = Conversation()
        session = Mock(page=None, chat=chat)
        session.open_browser = AsyncMock()
        with patch("app.agent.interpret", side_effect=[
            (Turn(action="draft",first="Ava",last="Example"),"Groq"),
            # Explicit first-name corrections are handled locally.
            TimeoutError()
        ]), patch("app.agent.fill", new_callable=AsyncMock):
            await chat.respond("Ava Example",session)
            self.assertIsNone(chat.ticket)
            await chat.respond("ava@example.com",session)
            first = chat.ticket
            self.assertTrue(first)
            await chat.respond("Change first name to Maya",session)
            self.assertNotEqual(first,chat.ticket)
            self.assertEqual(chat.draft.email,"ava@example.com")
            await chat.respond("What is Accounts?",session)
            self.assertIsNone(chat.ticket)
            await chat.respond("retry",session)
            self.assertEqual(chat.provider,"Offline")
            self.assertEqual(chat.draft.first,"Maya")

    async def test_incomplete_request_with_sample(self):
        from app.main import Session
        from app.browser.contacts import Contact
        session = Session()
        chat = session.chat
        chat.draft = Contact.synthetic()
        chat.fields = vars(chat.draft).copy()
        chat.ticket = "old"
        original = chat.fields.copy()
        with patch("app.agent.interpret") as model:
            session.pending = ["Hey can you create…"]
            await session.process_turns()
            self.assertIn("new contact", chat.history[-1][1])
            self.assertNotIn("review", chat.history[-1][1])
            self.assertIsNone(chat.ticket)
            self.assertEqual(chat.fields, original)
            session.pending = ["No"]
            await session.process_turns()
            self.assertEqual(chat.fields, original)
            session.pending = ["Hey, can you create", "Yes, John Smith."]
            await session.process_turns()
            self.assertEqual(chat.fields, {"first":"John", "last":"Smith"})
            self.assertIn("email", chat.history[-1][1])
            self.assertIsNone(chat.draft)
            model.assert_not_called()

    async def test_fragment_and_clarification(self):
        from app.main import Session
        session = Session()
        chat = session.chat
        await chat.respond("Hey can you create", session)
        await chat.respond("Yes, John Smith", session)
        self.assertEqual(chat.fields, {"first":"John", "last":"Smith"})
        for question in ("Which part of the name?", "Confirm save?"):
            with patch("app.agent.interpret", return_value=(Turn(action="clarify",question=question),"Groq")):
                await chat.respond("Change that", session)
                self.assertNotIn("save", chat.history[-1][1])
                if question.startswith("Which"):
                    self.assertEqual(chat.history[-1][1],question)
                self.assertNotIn("question",chat.fields)

    async def test_spoken_email(self):
        from app.main import Session
        session = Session()
        chat = session.chat
        chat.fields = {"email":"original@example.com"}
        with patch("app.agent.interpret") as model:
            session.pending = ["Update the email to Salman example.com", "No"]
            await session.process_turns()
            self.assertEqual(chat.fields["email"],"original@example.com")
            self.assertIsNone(chat.pending_email)
            await chat.respond("Change email to Salman at example dot com", session)
            self.assertEqual(chat.fields["email"], "salman@example.com")
            await chat.respond("Update the email to Salman", session)
            self.assertIn("full email",chat.history[-1][1])
            model.assert_not_called()

    async def test_repeated_spoken_creation(self):
        from app.main import Session
        session = Session()
        chat = session.chat
        with patch("app.agent.interpret") as model, patch("app.agent.fill", new_callable=AsyncMock) as fill:
            await chat.respond("Uh create Example with avoartexample.com",session)
            self.assertEqual(chat.fields,{"first":"Example"})
            self.assertIsNone(chat.pending_email)
            self.assertIn("repeat the email", chat.history[-1][1])
            await chat.respond("We would like to create a new contact our name would be Salman even would be Salman parsi.com",session)
            self.assertEqual(chat.pending_email,"salman@parsi.com")
            await chat.respond("Create a new contact name would be Salman and then email would be Salman salman.com",session)
            self.assertEqual(chat.fields,{"first":"Salman"})
            self.assertEqual(chat.pending_email,"salman@salman.com")
            await chat.respond("Yes",session)
            self.assertIn("last name",chat.history[-1][1])
            self.assertIsNone(chat.ticket)
            fill.assert_not_awaited()
            session.open_browser = AsyncMock()
            await chat.respond("Example",session)
            self.assertEqual(chat.draft.email,"salman@salman.com")
            self.assertEqual(chat.draft.last,"Example")
            fill.assert_awaited_once()
            model.assert_not_called()

    async def test_salman_multi_turn_replay(self):
        from app.main import Session
        session = Session()
        session.open_browser = AsyncMock()
        chat = session.chat
        with patch("app.agent.interpret") as model, patch("app.agent.fill",new_callable=AsyncMock), patch("app.agent.check_form",new_callable=AsyncMock), patch("app.agent.submit") as submit:
            session.pending = ["Hi create a new contact", "His name would be Salman last name would be Farsi",
                               "Ml Salman at varsi.com"]
            await session.process_turns()
            self.assertEqual(chat.fields,dict(first="Salman",last="Farsi",email="salman@varsi.com"))
            session.pending = ["First and last name is same Salman and varsi","And then submit"]
            await session.process_turns()
            self.assertIsNone(chat.ticket)
            self.assertIn("Farsi or Varsi",chat.history[-1][1])
            session.pending = ["Farsi","And then submit"]
            await session.process_turns()
            self.assertEqual(chat.draft.last,"Farsi")
            self.assertTrue(chat.ticket)
            submit.assert_not_called()
            model.assert_not_called()

    async def test_mobile_transcript(self):
        from app.main import Session
        session = Session()
        session.open_browser = AsyncMock()
        chat = session.chat
        with patch("app.agent.interpret") as model, patch("app.agent.fill",new_callable=AsyncMock):
            session.pending = ["Hi create a new contact",
                "Our first name is first name is Salman and then last name is parsi",
                "Email would be Salman at varsi.com",
                "Can you please add a mobile number our number is 235467"]
            await session.process_turns()
            self.assertEqual(chat.draft.phone, "235467")
            first_ticket = chat.ticket
            await chat.respond("I want to change phone", session)
            self.assertIsNone(chat.ticket)
            self.assertTrue(chat.awaiting_phone)
            await chat.respond("Mobile a number is five four six three two seven", session)
            self.assertEqual(chat.fields, dict(first="Salman",last="parsi",email="salman@varsi.com", phone="546327"))
            self.assertNotEqual(first_ticket, chat.ticket)
            self.assertTrue(chat.ticket)
            await chat.respond("change mobile", session)
            await chat.respond("plus one two zero two five five five zero one four three",session)
            self.assertEqual(chat.draft.phone,"+12025550143")
            model.assert_not_called()

    async def test_last_name_only(self):
        from app.main import Session
        s = Session()
        s.open_browser = AsyncMock()
        with patch("app.agent.fill",new_callable=AsyncMock):
            s.pending=["Create a contact","Last name is Example","skip email"]
            await s.process_turns()
            self.assertEqual(s.chat.draft.first,"")
            self.assertEqual(s.chat.draft.last,"Example")
            self.assertTrue(s.chat.ticket)

    async def test_name_then_email_and_phone(self):
        from app.main import Session
        session = Session()
        session.open_browser = AsyncMock()
        chat = session.chat
        with patch("app.agent.interpret") as model, patch("app.agent.fill",new_callable=AsyncMock) as fill:
            session.pending=["I want to create a contact","Salman and last name is varsi",
                             "Email addresses salmon atexample.com phone number is 345652"]
            await session.process_turns()
            self.assertEqual(chat.fields,dict(first="Salman",last="Varsi",phone="345652"))
            self.assertEqual(chat.pending_email,"salmon@example.com")
            self.assertIsNone(chat.ticket)
            fill.assert_not_awaited()
            await chat.respond("Yes",session)
            self.assertEqual(chat.draft.email,"salmon@example.com")
            self.assertEqual(chat.draft.phone,"345652")
            await chat.respond("Phone number is zero five six seven eight nine and email is salman at example dot com",session)
            self.assertEqual(chat.draft.email,"salman@example.com")
            self.assertEqual(chat.draft.phone,"056789")
            model.assert_not_called()
