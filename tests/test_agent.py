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
        session = Mock(page=None)
        session.open_browser = AsyncMock()
        with patch("app.agent.interpret", side_effect=[
            (Turn(action="draft",first="Ava",last="Example"),"Groq"),
            (Turn(action="draft",email="ava@example.com"),"Groq"),
            (Turn(action="draft",first="Maya"),"NVIDIA"),
            (Turn(action="accounts"),"Groq"),TimeoutError()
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
